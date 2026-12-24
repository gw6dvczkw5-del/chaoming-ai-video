"""Producer dashboard. Read existing local receipts only, never submit/recover a job."""
import json
import re
import time
import uuid

import customers
import projects
import h3_history

KEEP = set("""route merchant industry facts audience goal speech auto_seconds seconds
voice_id voice_profile_id voice_sample voice_sample_id tts_provider speed talk_voice_style
music_preset music music_volume talk_music_mode sfx template cover_template
talk_caption_layout talk_overlay captions_enabled ratio""".split())


def _local(app, url):
    if isinstance(url, str) and re.fullmatch(r'/(?:results|uploads)/[\w.-]+\.(?:mp4|mov|webm|jpg|png|webp|jpeg)', url, re.I):
        path = app.ROOT / url[1:]
        if path.is_file() and not path.is_symlink():
            return url
    return ''


def _asset(folder, record, key):
    for item in record.get('media', {}).get(key) or []:
        name = item.get('file', '')
        if re.fullmatch(r'[0-9a-f]{64}\.[a-z0-9]+', name) and (folder/'assets'/name).is_file():
            return f'/api/projects/{folder.name}/assets/{name}'
    return ''


def _job(app, flow):
    for key in ('photo_job', 'job_id', 'voice_job', 'script_job'):
        job_id = flow.get(key)
        if key == 'photo_job' and isinstance(job_id, dict):
            job_id = job_id.get('id')
        if not job_id or not isinstance(job_id, str):
            continue
        job = h3_history.status(app, job_id) if h3_history.ID.fullmatch(job_id) else app.JOBS.get(job_id)
        if not job:
            import taskqueue
            job = taskqueue.get(app, job_id)
        return job or {'status':'unknown', 'message':'尚未取得任务回执，请打开作品核对，避免重复提交。'}
    return {}


def summary(app, folder, data):
    state = data['state']
    c = state.get('creator') or {}
    if data.get('deleted_at') is not None or c.get('route') == 'lipsync' or data.get('id') != folder.name:
        return
    v = state['values']
    promo = state.get('workflow') == 'promo'
    job = _job(app, c)
    # The editor clears a terminal job before saving. Look at the immediate predecessor
    # only, so a later user edit or a successful retry retires an old failure.
    if not job and data['revision']>1:
        prior = folder / f"revision-{data['revision']-1:04}.json"
        try:
            old = json.loads(prior.read_text(encoding='utf8')) if prior.is_file() else {}
            if old.get('id')==data['id'] and not old.get('deleted_at'):
                last = _job(app,old['state'].get('creator') or {})
                if last.get('status') in ('failed','canceled','interrupted'):
                    job=last
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            pass
    results = state.get('results') or {}
    final = _local(app, c.get('rendered') or (results.get('promoVideo') if promo else ''))
    original = _local(app, c.get('effective_video') or c.get('photo_generated') or c.get('video')
                      or results.get('seriesVideo') or results.get('video'))
    photo = _asset(folder, data, 'photo') if not promo else ''
    clip = _asset(folder, data, 'promoClips') if promo else ''
    cover = _local(app, c.get('cover'))
    ready = final or original
    pending = []
    if not ready:
        if promo:
            if not clip and c.get('promo_library_ids') in ('[]', '', None):
                pending.append('门店实拍')
        elif c.get('route') == 'photo':
            if not c.get('speech','').strip():
                pending.append('台词')
            if not photo:
                pending.append('人物照片')
            if not _asset(folder, data, 'voice'):
                pending.append('参考录音')
    status = 'completed' if final else 'original' if original else 'missing' if pending else 'draft'
    message = '待补充' + '、'.join(pending) if pending else ''
    if job:
        flag = job.get('status')
        if flag in ('failed', 'canceled', 'cancelled'):
            status = 'failed'
        elif flag in ('interrupted', 'unknown', 'paused'):
            status = 'check'
        elif flag == 'completed':
            # The editor still needs to verify the binding before adopting the result.
            status = 'check'
        else:
            status = 'running'
        message = '任务已返回，打开作品核对结果。' if flag=='completed' else str(job.get('message') or '')[:160]
    elif not ready and (c.get('rendered') or c.get('effective_video')):
        status, message = 'check', '原文件当前不可用，请打开作品检查素材。'
    return dict(id=data['id'], updated=data['updated_at'], revision=data['revision'], status=status,
                name=v.get('projectName') or v.get('merchantName') or c.get('merchant') or '未命名作品',
                kind='promo' if promo else 'talk', merchant=c.get('merchant') or v.get('merchantName',''),
                final=final, original=original, thumbnail=cover or photo or final or original or clip,
                progress=max(0,min(100, int(float(job.get('progress') or 0)))), message=message,
                reusable=(c.get('draft_version')=='promo-ui-v1' if promo else c.get('route')=='photo')
                and status not in ('running','check'))


def listing(app):
    rows = []
    errors = 0
    for path in (app.ROOT/'projects').glob('*/project.json'):
        if not re.fullmatch(r'[a-f0-9]{32}', path.parent.name):
            continue
        try:
            item = summary(app, path.parent, json.loads(path.read_text(encoding='utf8')))
            if item:
                rows.append(item)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError):
            errors += 1
    return {'items':sorted(rows,key=lambda r:r['updated'],reverse=True), 'errors':errors}


def clone_talk(app, body):
    from talk_studio import _read
    folder = projects.folder(app,body.get('id'))
    with projects.LOCK:
        data, c = _read(folder)
        if data['revision'] != body.get('revision'):
            raise projects.ProjectError('作品已更新，请刷新列表再复制。',409)
        if c.get('route')!='photo':
            raise ValueError('请选择照片口播作品。')
        projects.require_idle(app,data)
        pid = uuid.uuid4().hex
        target = projects.folder(app,pid)
        v = data['state']['values']
        values = {k:v[k] for k in ('duration','resolution','ratio','performance','actorMotion',
                                      'backgroundMotion','motionNotes','merchantName') if k in v}
        values['projectName'] = (v.get('projectName') or c.get('merchant') or '人物口播')[:80] + ' · 副本'
        flow = {k:c[k] for k in KEEP if k in c}
        flow['step'] = 0
        # Scene marks belong to the old movie. Keep the music preference, rebuild timing later.
        state = projects.clean_state(dict(values=values, creator=flow, workflow='talk'))
        media, files = {}, set()
        for field in ('photo','faceReferencePhoto','voice'):
            for item in data.get('media',{}).get(field,[]):
                entry = dict(item)
                for prefix in ('','source_'):
                    key = prefix+'file'
                    if key not in entry:
                        continue
                    name = entry[key]
                    source = folder/'assets'/name
                    if (not re.fullmatch(r'[a-f0-9]{64}\.[a-z0-9]+',name) or not source.is_file()
                            or not source.resolve().is_relative_to(folder.resolve())):
                        raise ValueError('有原始素材暂时不可用，请先核对原作。')
                    entry[prefix+'url'] = f'/api/projects/{pid}/assets/{name}'
                    files.add(source)
                media.setdefault(field,[]).append(entry)
        target.mkdir()
        try:
            assets = target/'assets'
            assets.mkdir()
            for source in files:
                projects.link_footage(source,assets/source.name)
            projects.write_revision(target,dict(schema='fangxin-project-v1', id=pid, revision=1,
                                    updated_at=time.time(),state=state,media=media))
        except Exception:
            # Only the new, unpublished directory can be rolled back.
            import shutil
            shutil.rmtree(target,ignore_errors=True)
            raise
    return {'id':pid}


def handle(app,handler,action):
    if not handler.operator_origin_allowed():
        handler.close_connection=True
        return
    try:
        body = customers.json_body(handler)
        if action=='list':
            result = listing(app)
        elif action=='reuse':
            result = clone_talk(app,body)
        elif action=='rates':
            result = customers.store_for(app).wallet_pricing()
        else:
            raise ValueError('操作不存在。')
        return handler.send_data(200,{'ok':True, **result})
    except (ValueError, customers.Error) as error:
        return handler.send_data(getattr(error,'status',400),{'ok':False,'message':str(error)[:150]})
    except OSError:
        return handler.send_data(409,{'ok':False,'message':'读取作品失败，请确认文件仍在本机。'})
