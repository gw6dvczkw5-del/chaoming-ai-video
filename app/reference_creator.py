"""Owner-only reference performance. Quote the actual file, submit once, save as a separate talk."""
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import threading
import time
import uuid

import customers
import h3_history
import projects
import reference_lipsync as sync
from customer_store import h3_config_stamp
from photo_motion import validate_h3_photo

_PENDING = {}
_LOCK = threading.RLock()
_TTL = 1800


def _expire(token):
    with _LOCK:
        entry = _PENDING.pop(token, None)
    if entry:
        entry['scratch'].cleanup()


def _prepare(app, handler):
    if not 0 < int(handler.headers.get('Content-Length', '0')) <= 350 * 1024**2:
        handler.close_connection = True
        raise customers.Error('参考片和照片合计请控制在 350 MB 以内。', 413)
    _, files = handler.read_multipart()
    if not files or not all(files.get(k) and files[k][1] for k in ('photo', 'reference')):
        raise ValueError('请同时选择参考视频和人物照片。')
    photo_name, photo = files['photo']
    video_name, video = files['reference']
    ext = Path(video_name).suffix.lower()
    if ext not in {'.mov', '.mp4', '.webm', '.m4v', '.mkv'}:
        raise ValueError('请选择 MP4、MOV、M4V、MKV 或 WebM 参考视频。')
    if Path(photo_name).suffix.lower() in {'.heic', '.heif'}:
        from photo_upload import convert_heic_photo
        photo_name, photo, _, _ = convert_heic_photo(photo_name, photo)
    suffix = Path(photo_name).suffix.lower()
    if suffix not in {'.png', '.jpg', '.jpeg', '.webp', '.mpo'}:
        raise ValueError('请使用 JPG、PNG、WebP 或 HEIC 人物照片。')
    scratch = TemporaryDirectory(dir=app.UPLOADS, prefix='sync-input-')
    try:
        root = Path(scratch.name)
        image, clip = root / ('photo' + suffix), root / ('reference' + ext)
        image.write_bytes(photo)
        try:
            validate_h3_photo(image)
        except (OSError, ValueError) as exc:
            raise ValueError('照片无法读取，请换清晰的正面人物照片。') from exc
        clip.write_bytes(video)
        info = sync.probe(clip, app.FFPROBE)
        config = customers.store_for(app).settings(internal=True)
        if not config.get('key') or config.get('rate_2k') is None:
            raise ValueError('请先在客户管理中配置照片口播服务和 2K 预算单价。')
        token = uuid.uuid4().hex
        with _LOCK:
            _PENDING[token] = dict(scratch=scratch, photo=image.name, clip=clip.name, info=info,
                                   expires=time.monotonic() + _TTL, stamp=h3_config_stamp(config, '2K'))
            timer = threading.Timer(_TTL, _expire, args=(token,))
            timer.daemon = True
            timer.start()
        return dict(token=token, **info, amount_fen=config['rate_2k'] * info['seconds'])
    except Exception:
        scratch.cleanup()
        raise


def _publish(app, job, title, spoken, length, path, image):
    import json
    target = app.RESULTS / (job + '.mp4')
    path.replace(target)
    url = '/results/' + target.name
    state = {'workflow': 'talk', 'values': {'projectName': title, 'ratio': '9:16', 'resolution': '2K'},
             'creator': {'route': 'photo', 'step': 6, 'speech': spoken, 'seconds': str(length),
                         'effective_video': url, 'photo_generated': url, 'photo_generated_ready': True,
                         'video_has_audio': True, 'captions_enabled': False}}
    try:
        record = projects.save(app, {'state': json.dumps(state)}, {'photo_0': (image.name, image.read_bytes())})
        h3_history.write(app.UPLOADS / job / '.h3' / 'sync.json', {'project':record['id'], 'name':title})
        message = '已保存到「我的作品」，可下载原片或继续编辑。'
    except (OSError, ValueError):
        message = '视频已生成，作品登记失败。请先下载原片。'
    app.set_job(job, status='completed', progress=100, message=message, preview_url=url, download_url=url)


def _run(app, job, offer, scene, title, provider, key):
    root = app.UPLOADS / job
    image, clip = root / offer['photo'], root / offer['clip']
    seconds, count = offer['info']['seconds'], offer['info']['count']
    words, receipts = [], []
    def report(progress, message):
        app.set_job(job, status='generating', progress=progress, message=message)

    def render(index, segment, guide):
        child = f'{job}-part{index + 1}'
        duration, text = segment['duration'], segment['text']
        if (index != len(receipts) or type(duration) is not int or not 4 <= duration <= 15 or
                index >= count or sum(receipts) + duration > seconds):
            raise ValueError('镜头与已确认时长不符，已停止提交。')
        app.worker(child, key, text, image, guide, duration, platform_name=provider,
                   resolution='2K', ratio='9:16', export_result=False, reference_scene=scene,
                   reference_cues=segment.get('cues'))
        part = app.JOBS[child]
        if part.get('caption_check') == 'detected':
            app.set_job(job, review_url=part.get('review_url', ''))
            raise ValueError('回片疑似含字幕，已停止后续生成，请下载该镜核对。')
        if part.get('status') == 'interrupted':
            raise InterruptedError('云端回执暂未确认，请先核对服务商任务，避免重复付费。')
        if part.get('status') != 'completed':
            raise ValueError(part.get('message') or '分镜生成失败，后续镜头已停止。')
        words.append(text)
        receipts.append(duration)
        return app.RESULTS / (child + '.mp4')

    try:
        video = sync.produce(app, image, clip, root, scene, render, report)
        if len(receipts) != count or sum(receipts) != seconds:
            raise ValueError('镜头与已确认时长不符，请核对素材。')
        _publish(app, job, title, '\n'.join(words), seconds, video, image)
    except InterruptedError as exc:
        app.set_job(job, status='interrupted', message=str(exc))
    except (ValueError, customers.Error) as exc:
        app.set_job(job, status='failed', message=str(exc).replace(key, '***')[:260])
    except Exception as exc:
        print('reference performance', job, type(exc).__name__, flush=True)
        app.set_job(job, status='failed', message='本次合成未完成，请先检查已生成的镜头和磁盘空间。')


def _status(app, job):
    meta = h3_history.read(app.UPLOADS / job / '.h3' / 'sync.json')
    if not meta:
        return {'status':'missing', 'message':'尚未找到生成记录，请检查网络后重新核对。'}
    record = app.JOBS.get(job)
    if not record:
        record = h3_history.read(h3_history.receipt(app, job))
        if record.get('status') not in {'failed', 'completed', 'interrupted'}:
            record = dict(record, status='interrupted', message='服务已重启，请先核对已提交的镜头，避免重复付费。')
    result = {k: record[k] for k in ('status','message','progress','preview_url','review_url') if k in record}
    if meta.get('project'):
        try:
            saved = h3_history.read(projects.folder(app, meta['project']) / 'project.json')
        except ValueError:
            saved = {}
        if not saved or saved.get('deleted_at'):
            return {'status':'deleted','message':'作品已移到回收站或已删除。'}
    return {**result, **meta}


def _dispatch(app, body, action):
    token = body.get('token')
    if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{32}', token):
        raise ValueError('请先选好视频与照片。')
    job = 'series-' + token
    with _LOCK:
        if action == 'discard':
            _expire(token)
            return {}
        if action == 'status':
            return _status(app, job)
        if action != 'start' or body.get('consent') is not True:
            raise ValueError('请确认照片、原片声音和配乐的使用授权。')
        folder = app.UPLOADS / job
        if folder.exists():
            return _status(app, job)
        scene = sync.validate_scene(body.get('scene'))
        offer = _PENDING.get(token)
        if not offer or time.monotonic() >= offer['expires']:
            raise ValueError('素材预检已过期，请重新检查。')
        store = customers.store_for(app)
        config = store.settings(internal=True)
        if offer['stamp'] != h3_config_stamp(config, '2K'):
            raise ValueError('视频服务或预算已变更，请重新检查。')
        platform, key = store.operator_h3_credentials()
        title = str(body.get('name', '')).strip()[:60] or '原声口播'
        folder.mkdir()
        history = folder / '.h3'
        history.mkdir()
        h3_history.write(history / 'sync.json', {'name': title})
        try:
            for field in ('photo','clip'):
                name = offer[field]
                (Path(offer['scratch'].name) / name).rename(folder / name)
            _expire(token)
            app.set_job(job, status='starting', progress=2, message='已收到素材，正在检查原声…',
                        duration_request=offer['info']['seconds'], parts=offer['info']['count'], resolution='2K')
            threading.Thread(target=_run, args=(app,job,offer,scene,title,platform,key), daemon=True).start()
        except (OSError, RuntimeError):
            app.set_job(job, status='failed', message='本机未能启动视频任务，请检查磁盘空间。')
        return _status(app,job)


def handle(app, handler, action):
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        data = _prepare(app,handler) if action == 'prepare' else _dispatch(app,customers.json_body(handler),action)
        return handler.send_data(200, {'ok':True, **data})
    except (ValueError, customers.Error) as exc:
        return handler.send_data(getattr(exc,'status',400), {'ok':False,'message':str(exc)[:200]})
    except OSError:
        return handler.send_data(409, {'ok':False,'message':'文件读写失败，请检查磁盘空间和视频格式。'})
