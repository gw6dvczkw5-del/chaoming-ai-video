"""One durable customer queue; a separate process owns each dispatched task.

Never retry a cloud POST automatically. A lost acknowledgement is needs_review.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from customer_store import Store, Error, dump, protect, execution_lock, check_h3_quote, h3_needs_vision
from customer_queue import (begin_worker, busy_workers, child_exited, claim, claim_unlocked,
                            limits, queue_status)

_managers = set()
_manager_lock = threading.Lock()


def update(store, jid, **changes):
    allowed = {'status','accounting','progress','message','result','remote_id','submitted'}
    if not changes or set(changes)-allowed:
        raise ValueError('invalid job update')
    changes['updated'] = time.time()
    with store.connect(True) as db:
        updated=db.execute('UPDATE jobs SET '+','.join(k+'=?' for k in changes)+
                   " WHERE id=? AND status NOT IN ('completed','closed','canceled','failed')",
                   (*changes.values(), jid)).rowcount
        if updated and 'accounting' in changes:
            store.settle_wallet(db,jid,changes['accounting'])


def stale(store):
    # An expired lease is ambiguous; never use it as permission to repeat a paid call.
    with store.connect(True) as db:
        now = time.time()
        db.execute("""UPDATE jobs SET status='needs_review',message=?,updated=?
                      WHERE status='running' AND updated<?""",
                   ('任务心跳中断，保留预算等待制作方核对；不会自动重复提交。', now, now-120))
        db.execute("""UPDATE jobs SET status='needs_review',message=?,updated=?
                      WHERE status='queued' AND (submitted!=0 OR remote_id!='' OR accounting!='held')""",
                   ('已有回执或预占记录异常，等待制作方核对；不会重复提交。', now))


def dispatch(store, jid):
    binary = Path(sys.executable)
    if binary.name.lower() == 'pythonw.exe':
        binary = binary.with_name('python.exe')
    options = {'creationflags':subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
    return subprocess.Popen([str(binary),str(Path(__file__).resolve()),str(store.root),jid],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        cwd=Path(__file__).parent,env={**os.environ,'PYTHONUTF8':'1'},**options)


def _pump(store, children):
    # Each Popen owns an isolated environment. Never wait for a long cloud
    # request here: other accounts and backup checks must continue to advance.
    for jid, process in list(children.items()):
        if process.poll() is not None:
            child_exited(store, jid)
            del children[jid]
    stale(store)
    total, _ = limits()
    for _ in range(total - len(children)):
        jid = claim(store)
        if not jid:
            break
        try:
            children[jid] = dispatch(store, jid)
        except OSError:
            child_exited(store, jid, launch_failed=True)


def _database_backup(store):
    try:
        import customer_backup
        customer_backup.database_backup(store)
    except Exception:
        print('[customers] local database backup unavailable',flush=True)


def manager(store):
    children = {}
    next_backup = 0
    backup = None
    while True:
        try:
            _pump(store, children)
        except (OSError,Error):
            pass
        except Exception:
            # No request bodies, API responses or credentials enter logs.
            print('[customers] queue maintenance failed',flush=True)
        try:
            if time.monotonic() >= next_backup and (backup is None or not backup.is_alive()):
                backup = threading.Thread(target=_database_backup, args=(store,), daemon=True,
                                          name='customer-database-backup')
                backup.start()
                next_backup = time.monotonic() + 3600
            import customer_backup
            customer_backup.tick(store)
        except Exception:
            print('[customers] backup scheduling unavailable',flush=True)
        time.sleep(2)


def start(store):
    with _manager_lock:
        key = str(store.root)
        if key not in _managers:
            _managers.add(key)
            threading.Thread(target=manager,args=(store,),daemon=True,name='customer-queue').start()


def run(store, jid):
    with execution_lock(store, jid) as own:
        if own and begin_worker(store, jid):
            run_owned(store, jid)


def mark_submitted(store,jid):
    with store.connect(True) as db:
        current=db.execute('SELECT owner FROM jobs WHERE id=?',(jid,)).fetchone()
        if not current:raise Error('任务不存在。',404)
        store.account(current['owner'],db)
        if not db.execute("UPDATE jobs SET submitted=1,updated=? WHERE id=? AND status='running' AND submitted=0",(time.time(),jid)).rowcount:
            raise Error('任务状态已改变，已阻止新的云端提交。',409)


def run_h3(store, row, p, srv, photo, voice, directory, report):
    jid = row['id']
    config = store.settings(True)
    check_h3_quote(config, p)
    reference = 'reference_scene' in p
    if not reference and srv.is_writing_brief(p['text']):
        raise Error('请填写人物直接说的台词，不要填写给AI的写作指令。')
    photo_ids = p.get('photo_ids', [])
    face_reference = None
    if p.get('face_reference'):
        row_ref = store.asset(row['owner'], p['face_reference'], row['project'])
        face_reference = store.asset_path(row_ref)
        if not face_reference.is_file():
            raise Error('笑脸参考图已丢失，请重新选择。')
    photos = [photo] + [store.asset_path(store.asset(row['owner'], aid, row['project'])) for aid in photo_ids[1:]]
    if photo_ids and any(not path.is_file() for path in [*photos, voice]):
        raise Error('有一张照片或参考声音已丢失，请补齐素材后重新制作。')
    if photo_ids:
        from photo_motion import validate_h3_photo
        for number, path in enumerate(photos, 1):
            try:
                validate_h3_photo(path)
            except (OSError, ValueError) as exc:
                raise Error(f'第 {number} 镜：{exc}', 422) from exc
    long_video = reference or bool(p.get('segments'))
    if reference:
        import reference_lipsync as sync
        plan = sync.probe(voice, srv.FFPROBE)
        if (p.get('reference_authorized') is not True or plan['seconds'] != p['seconds']
                or plan['count'] != p['reference_count']):
            raise Error('参考视频或授权已变更，请重新查看费用。', 409)
        total_parts = p['reference_count']
    elif long_video:
        import series
        segments = series.validate_segments(dump(p.get('segments')), srv.is_writing_brief,
                                            photo_count=len(photos) if photo_ids else None,
                                            allow_fast_speech=p.get('fast_speech_confirmed') is True)
        if not srv.FFMPEG or not srv.FFPROBE:
            raise Error('拼接服务未就绪，请联系制作方。')
    else:
        segments = [{'text': p['text'], 'duration': p['seconds']}]
    if not reference:
        total_parts = len(segments)
    key = protect(config['key'], decrypt=True)
    request, original_set = srv.request_json, srv.set_job
    safe_status = {'uploading': '正在准备云端素材。', 'queued': '云端已接单，等待生成。',
                   'downloading': '正在保存云端片段。', 'completed': '正在保存成片。',
                   'failed': '生成未完成，正在核对提交状态。'}
    receipts = []
    index, child = 0, jid
    plans = []
    vision_receipt = ''
    walk = p.get('actor_motion') == 'walk'
    if h3_needs_vision(p):
        import customer_services
        import photo_motion
        # Resolve the scene under the quoted customer service. Never let
        # the worker fall through to a separate, unquoted operator analysis.
        vision_options = {}
        if walk or p.get('actor_motion') == 'auto':
            vision_options['walk'] = True
        if p.get('motion_notes') and p['motion_notes'] not in srv.PHOTO_NOTE_TRANSLATIONS:
            vision_options['motion_notes'] = p['motion_notes']
        report(4, '正在识别照片中的人物和环境。')
        writer = customer_services.check_current(store, 'script', p)

        def confirm_vision_request():
            nonlocal vision_receipt
            with store.connect(True) as db:
                store.account(row['owner'], db)
                check_h3_quote(store._h3_settings(db), p)
                if customer_services.fingerprint(customer_services._read_settings(db), 'script') != p['service_fingerprint']:
                    raise Error('照片识别服务已变更，请重新估算。', 409)
                running = db.execute("SELECT 1 FROM jobs WHERE id=? AND owner=? AND status='running' AND submitted=? AND remote_id=?",
                                     (jid, row['owner'], int(bool(vision_receipt)), vision_receipt)).fetchone()
                if not running:
                    raise Error('任务状态已改变，已停止照片识别。', 409)
                if writer['writer_mode'] != 'local_codex':
                    next_receipt = (f'照片识别已提交 {photo_number}/{len(photos)}'
                                    if photo_ids else '照片识别已提交')
                    if vision_receipt == next_receipt:
                        raise Error('这张照片已经提交识别，请核对原任务。', 409)
                    vision_receipt = next_receipt
                    db.execute("UPDATE jobs SET submitted=1,remote_id=?,updated=? WHERE id=?",
                               (vision_receipt,time.time(),jid))

        for photo_number, image in enumerate(photos, 1):
            if photo_ids:
                report(4, f'正在识别第 {photo_number}/{len(photos)} 张分镜照片。')
            plan = photo_motion.plan_for(srv, image, store=store, expected_fingerprint=p['service_fingerprint'],
                                         mark_submitted=confirm_vision_request, **vision_options)
            if not isinstance(plan, dict):
                raise Error('未取得照片分析结果，已停止生成。', 422)
            if walk:
                try:
                    photo_motion.walk_check(plan)
                except ValueError as exc:
                    raise Error(f'第 {photo_number} 镜照片：{exc}', 422, 'h3_walk_unsuitable') from None
            plans.append(plan)

    def receipt_text():
        items = [f'第 {number} 段 {receipt}' for number, receipt in enumerate(receipts, 1)]
        return ' · '.join(([vision_receipt] if vision_receipt else []) + items)

    def guarded_request(url, api_key, method='GET', payload=None):
        if method == 'POST' and url.endswith('/video_generation'):
            # An unacknowledged POST can already have incurred a charge.
            if long_video or vision_receipt:
                previous = receipt_text()
                if len(receipts) != index:
                    raise Error('这一段已提交，已阻止重复生成。',409)
                receipts.append('回执待核对')
                with store.connect(True) as db:
                    store.account(row['owner'], db)
                    check_h3_quote(store._h3_settings(db), p)
                    if not db.execute("UPDATE jobs SET submitted=1,remote_id=?,updated=? WHERE id=? AND status='running' AND remote_id=?",
                                      (receipt_text(), time.time(), jid, previous)).rowcount:
                        raise Error('任务状态已改变，已阻止新的云端提交。',409)
            else:
                check_h3_quote(store.settings(True), p)
                mark_submitted(store, jid)
        return request(url, api_key, method, payload)

    def set_job(job_id, **changes):
        original_set(job_id, **changes)
        if job_id != child:
            return
        if changes.get('task_id'):
            remote_id = str(changes['task_id'])[:200]
            if long_video or vision_receipt:
                receipts[index] = remote_id
                remote_id = receipt_text()
            update(store, jid, remote_id=remote_id)
        message = safe_status.get(changes.get('status'), '云端正在处理，请稍候。')
        percent = changes.get('progress', 0)
        if long_video:
            percent = 3 + int((index + percent / 100) * 84 / total_parts)
            message = f'第 {index + 1}/{total_parts} 段 · {message}'
        report(percent, message)

    paths = []
    rendered_seconds = 0

    def render(number, segment, guide, image=photo, **options):
        nonlocal index, child, rendered_seconds
        index = number
        child = f'{jid}-part{index + 1}' if long_video else jid
        if reference:
            duration = segment['duration']
            if (number != len(paths) or number >= total_parts or type(duration) is not int
                    or not 4 <= duration <= 15 or rendered_seconds + duration > p['seconds']):
                raise Error('参考视频分段与报价不符，已停止提交。', 409)
            rendered_seconds += duration
            options['reference_scene'] = p['reference_scene']
            options['reference_cues'] = segment.get('cues')
        srv.set_job(child, status='starting', progress=3)
        srv.worker(child, key, segment['text'], image, guide, segment['duration'], p['provider'],
                   p['resolution'], p['ratio'], p.get('performance', 'natural'),
                   p.get('background_motion', 'still'), export_result=False, **options)
        path = srv.RESULTS / (child + '.mp4')
        result = srv.JOBS[child]
        if result.get('caption_check') == 'detected':
            raise Error(f'第 {index + 1} 段云端回片疑似自带字幕，已停止交付。', 422, 'h3_captions_in_picture')
        if result.get('status') != 'completed' or (long_video and not path.is_file()):
            raise Error('云端制作未完成。')
        paths.append(path)
        return path

    srv.request_json, srv.set_job = guarded_request, set_job
    try:
        if reference:
            try:
                output = sync.produce(srv, photo, voice, directory, p['reference_scene'], render, report)
            except ValueError as exc:
                # Only relay local, pre-submission guidance. Never expose provider errors.
                if not receipts and str(exc).startswith(('未检测到清晰人声', '参考视频没有可听声音',
                        '无法分析参考视频的对白', '本机语音识别未就绪', '无法提取参考视频原声')):
                    raise Error(str(exc), 422) from None
                raise
            if rendered_seconds != p['seconds'] or len(paths) != total_parts:
                raise Error('对口型成片与报价不符，请联系制作方核对。', 409)
            return output
        for index, segment in enumerate(segments):
            photo_index = index if photo_ids else 0
            options = {'scene_plan': plans[photo_index]} if plans else {}
            if p.get('actor_motion') in ('auto', 'walk'):
                options['actor_motion'] = p['actor_motion']
            if p.get('motion_notes'):
                options['motion_notes'] = p['motion_notes']
            if face_reference is not None:
                options['face_reference_photo'] = face_reference
            if paths and not photo_ids and p.get('use_continuation_frame'):
                report(3 + int(index * 84 / len(segments)), f'正在准备第 {index + 1} 段的衔接画面。')
                options['continuation_photo'] = series.continuation_frame(
                    paths[-1], directory / f'continuation-{index:02d}.jpg', srv.FFMPEG)
            render(index, segment, voice, photos[photo_index], **options)
    finally:
        srv.request_json, srv.set_job = request, original_set
    if not long_video:
        return paths[0]
    report(90, '各段已经完成，正在合成完整视频。')
    if photo_ids:
        return series.combine(paths, directory, srv.FFMPEG, srv.FFPROBE, dissolve=True)
    return series.combine(paths, directory, srv.FFMPEG, srv.FFPROBE)


def run_owned(store, jid):
    with store.connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=? AND status='running'",(jid,)).fetchone()
        if not row:
            return
        row = dict(row)
    done = threading.Event()
    def beat():
        while not done.wait(10):
            update(store,jid,progress=progress[0])
    progress = [3]
    threading.Thread(target=beat,daemon=True).start()
    owner, project = row['owner'], row['project']
    p = json.loads(row['payload'])
    directory = store.root/'work'/owner/jid
    directory.mkdir(parents=True,exist_ok=True)
    # Keep the catalog location across the per-job switch to private storage.
    import music_catalog
    os.environ['MERCHANT_CUSTOMER_MUSIC_DIR'] = str(music_catalog.operator_folder())
    os.environ['MERCHANT_APP_DATA'] = str(directory/'app')
    os.environ['VOICE_EXPORT_DIR'] = str(directory/'exports')
    def asset(aid):
        return store.asset_path(store.asset(owner,aid,project))
    def report(percent,message):
        progress[0] = max(progress[0],min(99,int(percent)))
        update(store,jid,progress=progress[0],message=message)
    try:
        import server as srv
        with store.connect() as db:
            store.account(owner,db)
        if row['kind']=='assistant_chat':
            import assistant_chat
            assistant_chat.run_customer(store,row,lambda:mark_submitted(store,jid))
            return
        elif row['kind']=='narration':
            import natural_voice
            runtime = natural_voice.runtime(SimpleNamespace(ROOT=Path(__file__).parent))
            if not runtime or runtime['mode']!='local-qwen':
                raise Error('本机自然配音组件未就绪，请联系制作方；不会改用在线服务。')
            natural_voice.runtime = lambda app: runtime
            state = {}
            result = natural_voice.execute(srv,state,p)
            if not result.get('ok'):
                raise Error('本机配音未完成，请联系制作方检查模型和显存。')
            output = srv.RESULTS/Path(result['url']).name
        elif row['kind']=='promo':
            import customer_media
            import promo
            p, clips, specs, voice, music = customer_media.promo_inputs(store, owner, p)
            options = {}
            if p.get('music_plan'):
                options.update(music_plan=p['music_plan'], music_public_only=True)
            if p.get('music_only') and p.get('immersive_scenes'):
                options['immersive_scenes'] = p['immersive_scenes']
            try:
                output = promo.compose(directory,'footage',None,clips,specs,voice,music,0,'','',
                                       p['ratio'],p.get('music_volume',12)/100,{},srv.FFMPEG,srv.FFPROBE,report,
                                       **options)
            except (promo.ClipTimingError, promo.NarrationTimingError) as exc:
                raise Error(str(exc)) from None
        elif row['kind']=='h3':
            def render_photo():
                return run_h3(store,row,p,srv,asset(p['photo']),asset(p['voice']),directory,report)
            if 'retake_source' in p:
                import customer_studio_retake
                output = customer_studio_retake.run(store,row,p,srv,directory,report,render_photo)
            else:
                output = render_photo()
        elif row['kind'] in {'script','captions','caption_render','cloud_narration','voice_clone'}:
            import customer_media
            submitted_here = False
            def note_cloud_call():
                nonlocal submitted_here
                if not submitted_here:
                    mark_submitted(store,jid)
                    submitted_here=True
                else:
                    with store.connect() as db:
                        current=db.execute("SELECT status FROM jobs WHERE id=?",(jid,)).fetchone()
                        store.account(owner,db)
                    if not current or current['status']!='running':
                        raise Error('任务状态已改变，已停止后续云端请求。',409)
            result=customer_media.execute(store,row,srv,report,note_cloud_call)
            if result.get('type')=='data':
                store.complete_data(jid,result['result'],'处理完成，请查看并确认内容。')
                return
            if result.get('type')!='file':
                raise Error('处理结果无效，请联系制作方检查。')
            store.register_result(jid,result['path'],result['name'],extra=result.get('result'))
            return
        else:
            raise Error('不支持的任务类型。')
        extra=None
        if row['kind']=='narration':
            extra={'speech_text':p['text'],'voice_id':p['speaker']}
            if p.get('performance_lines'):
                extra['line_seconds']=result.get('line_seconds',[])
        store.register_result(jid,output,'旁白.wav' if row['kind']=='narration' else '成片.mp4',extra=extra)
        if row['kind']=='promo':
            # The customer's result asset has committed. Retain the separate mix stems.
            import promo_delivery
            promo_delivery.cleanup(directory)
    except Exception as exc:
        with store.connect() as db:
            current = db.execute('SELECT submitted FROM jobs WHERE id=?',(jid,)).fetchone()
        uncertain = bool(current and current['submitted'])
        message = ('云端可能已接单，已保留预算；请制作方核对订单，不要重复生成。' if uncertain else
                   str(exc) if isinstance(exc,Error) else '制作未完成，请检查素材和服务配置后重新估算。')
        if isinstance(exc, Error) and exc.code == 'h3_walk_unsuitable':
            message = str(exc) + (' 仅已提交的识图费用待制作方核对，尚未提交视频。' if uncertain else ' 尚未提交视频。')
        if isinstance(exc, Error) and exc.code == 'h3_captions_in_picture':
            message = str(exc) + '已请制作方核对原任务，请勿重复生成。'
        update(store,jid,status='needs_review' if uncertain else 'failed',accounting='held' if uncertain else 'released',message=message)
    finally:
        done.set()


if __name__=='__main__':
    run(Store(sys.argv[1]),sys.argv[2])
