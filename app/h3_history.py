"""Producer H3 receipts. Reconnect only polls submitted cloud jobs, never creates one."""
import json
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path


ID = re.compile(r'(?:photo|series)-(?:[a-f0-9]{32}|\d{8}-\d{6}-[a-f0-9]{8})')
LOCK = threading.RLock()
PUBLIC = ('status', 'progress', 'message', 'preview_url', 'download_url', 'package_url',
          'review_url', 'completed_segments', 'resolution', 'parts', 'duration_request',
          'saved_path', 'caption_check', 'updated_at', 'retry_part')


def read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def write(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def receipt(app, job_id):
    main, _, segment = str(job_id).partition('-part')
    if not ID.fullmatch(main) or (segment and segment not in ('1', '2', '3', '4')):
        return None
    return app.UPLOADS / main / '.h3' / ('part' + segment + '.json' if segment else 'status.json')


def remember(app, job_id, state):
    path = receipt(app, job_id)
    if path and path.parent.is_dir():
        # Explicit allowlist. No service key, signed download URL, or HTTP payload.
        try:
            with LOCK:
                write(path, {k: state[k] for k in (*PUBLIC, 'task_id') if k in state})
        except OSError:
            # Never label a cloud submission failed just because the receipt disk filled up.
            state['receipt_warning'] = '任务记录暂时无法保存，请勿关闭此页。'


def record_inputs(folder, **kwargs):
    directory = folder / '.h3'
    directory.mkdir()
    write(directory / 'inputs.json', kwargs)


def status(app, job_id, recover=False):
    if not ID.fullmatch(job_id):
        return app.JOBS.get(job_id, {'status': 'unknown', 'progress': 0, 'message': '任务不存在'})
    with LOCK:
        live = app.JOBS.get(job_id)
        path = receipt(app, job_id)
        state = live or read(path)
        if not state:
            return {'status': 'unknown', 'progress': 0, 'message': '未收到任务回执，暂勿重新提交。'}
        if (not live and state.get('status') not in ('completed', 'failed', 'canceled')) or state.get('status') == 'interrupted':
            if recover:
                manifest = read(path.parent / 'inputs.json')
                if manifest:
                    state = {**state, 'status': 'checking', 'message': '正在查询原任务，不会重新提交…'}
                    app.JOBS[job_id] = state
                    threading.Thread(target=resume, args=(app, job_id, manifest), daemon=True).start()
            else:
                state = {**state, 'status': 'interrupted', 'message': '服务已重启，可继续查询原任务。'}
        return {k: state[k] for k in (*PUBLIC, 'receipt_warning') if k in state}


def resume(app, job_id, manifest):
    import customers
    import series
    try:
        settings = manifest['settings']
        platform, key = customers.store_for(app).operator_h3_credentials()
        if platform != settings['platform']:
            raise ValueError('服务商已切换，请先恢复原配置再查询。')
        if job_id.startswith('photo-'):
            task_id = app.JOBS[job_id].get('task_id')
            if not task_id:
                raise ValueError('尚无云端回执，无法确认是否计费，请先核对服务商任务记录。')
            app.collect_h3(job_id, key, manifest['prompt'], platform, task_id, True)
        else:
            folder = app.UPLOADS / job_id
            photos = [folder / name for name in manifest['photos']]
            series.run_series(app, job_id, key, manifest['segments'], photos[0], folder / manifest['voice'],
                              settings, shot_photos=photos if len(photos) > 1 else None, recover=True,
                              retry_part=manifest.get('retry_part'))
    except Exception as exc:
        app.set_job(job_id, status='interrupted', message=str(exc) if isinstance(exc, ValueError) else '暂时无法查询原任务，请检查生成服务。')


def source_data(app, source_id, project_id):
    """Use only local files belonging to a completed producer job, including pre-receipt works."""
    import projects
    if not isinstance(source_id, str) or not ID.fullmatch(source_id) or not source_id.startswith('series-'):
        raise ValueError('请选择原来的分镜口播。')
    folder = app.UPLOADS / source_id
    if not (app.RESULTS / (source_id + '.mp4')).is_file():
        raise ValueError('原片文件未找到。')
    items = read(folder / '分段台词.json')
    if not isinstance(items, list) or not 2 <= len(items) <= 4:
        raise ValueError('这版缺少分镜记录，仍可下载原片。')
    manifest = read(folder / '.h3' / 'inputs.json')
    if not manifest:
        # Earlier releases did not save request settings under the job. Recover only
        # when the producer draft contains this exact result and its shot settings.
        record = read(projects.folder(app, project_id) / 'project.json')
        projects.require_active(record)
        creator = record.get('state', {}).get('creator', {})
        if '/results/' + source_id + '.mp4' not in (creator.get('photo_generated'), creator.get('effective_video')):
            raise ValueError('请在原作品中打开这版分镜。')
        values = record['state']['values']
        if values.get('resolution') not in ('768P', '2K') or values.get('ratio') not in ('adaptive', '9:16', '16:9', '1:1'):
            raise ValueError('旧作品缺少生成规格，未按默认值重做。')
        settings = dict(resolution=values['resolution'], ratio=values['ratio'],
                        performance=values.get('performance', 'lively'),
                        actor_motion=values.get('actorMotion', 'present'),
                        background_motion=values.get('backgroundMotion', 'auto'),
                        motion_notes=values.get('motionNotes', ''), speech_notes='')
        photos = [next(folder.glob('photo.*'), None)]
        if items[0].get('photo_number'):
            photos += [next(folder.glob(f'photo-{i:02d}.*'), None) for i in range(2, len(items) + 1)]
        voice = next(folder.glob('voice.*'), None)
        if not all(photos) or not voice:
            raise ValueError('旧作品的照片或声音已找不到，原片仍保留。')
        ref = next(folder.glob('face-reference/portrait.*'), None)
        manifest = dict(photos=[p.name for p in photos], voice=voice.name, settings=settings,
                        reference=ref.relative_to(folder).as_posix() if ref else '',
                        segments=[dict(text=e['text'], duration=e['duration_request']) for e in items])
    if len(items) != len(manifest['segments']):
        raise ValueError('这版分镜清单不完整。')
    for name in [*manifest['photos'], manifest['voice'], manifest.get('reference')]:
        if name and not (folder / name).is_file():
            raise ValueError('这版使用的原始照片或录音已找不到。')
    urls = []
    for index in range(1, len(items) + 1):
        name = f'{source_id}-part{index}.mp4'
        saved = app.RESULTS / name
        if not saved.is_file() and not (folder / f'part-{index:02d}.mp4').is_file():
            raise ValueError('这版的部分原始镜头已找不到。')
        urls.append('/results/' + name if saved.is_file() else '')
    return manifest, urls


def parts(app, handler, query):
    try:
        source = query.get('clip', '')
        manifest, urls = source_data(app, source, query.get('project'))
        segments = [dict(number=i, text=s['text'], duration_request=s['duration'], download_url=urls[i - 1])
                    for i, s in enumerate(manifest['segments'], 1)]
        data = {'ok': True, 'completed_segments': segments, 'resolution': manifest['settings']['resolution']}
        retry = manifest.get('retry_part')
        if type(retry) is int and 1 <= retry <= len(segments):
            data['retry_part'] = retry
        if (app.RESULTS / (source + '.zip')).is_file():
            data['package_url'] = '/results/' + source + '.zip'
        return handler.send_data(200, data)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc) if isinstance(exc, ValueError) else '分镜文件暂不可用。'})


def remake(app, handler, data):
    import series
    import customers
    try:
        if not isinstance(data, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(data.get('client_request_id', ''))):
            raise ValueError('重做请求编号无效。')
        job_id = 'series-' + data['client_request_id']
        source_id = data.get('source')
        number = data.get('number')
        with series._SUBMISSION_LOCK:
            folder = app.UPLOADS / job_id
            if folder.exists():
                old = read(folder / '.h3' / 'inputs.json')
                if old.get('source') == source_id and old.get('retry_part') == number:
                    return handler.send_data(200, {'ok': True, 'job_id': job_id, 'reused': True})
                raise ValueError('任务编号已占用，请先查询原任务。')
            manifest, urls = source_data(app, source_id, data.get('project_id'))
            segments, settings = manifest['segments'], manifest['settings']
            if type(number) is not int or not 1 <= number <= len(segments):
                raise ValueError('重做的镜头编号无效。')
            if not app.FFMPEG or not app.FFPROBE:
                raise ValueError('缺少本机合成工具，未提交重做。')
            platform, key = customers.store_for(app).operator_h3_credentials()
            if settings.get('platform', platform) != platform:
                raise ValueError('当前服务商与原版不同，请恢复原配置再重做。')
            settings['platform'] = platform
            app.validate_h3_shot(platform, settings['resolution'], segments[number - 1]['duration'])
            manifest.update(source=source_id, retry_part=number)
            original = app.UPLOADS / source_id
            with tempfile.TemporaryDirectory(prefix='h3-remake-', dir=app.UPLOADS) as tmp:
                stage = Path(tmp) / 'staging'
                stage.mkdir()
                for name in [*manifest['photos'], manifest['voice'], manifest.get('reference')]:
                    if name:
                        target = stage / name
                        target.parent.mkdir(exist_ok=True)
                        shutil.copyfile(original / name, target)
                for index, url in enumerate(urls, 1):
                    if index != number:
                        filename = f'part-{index:02d}.mp4'
                        src = original / filename
                        shutil.copyfile(src if src.is_file() else app.RESULTS / Path(url).name, stage / filename)
                record_inputs(stage, **manifest)
                stage.rename(folder)
            photos = [folder / name for name in manifest['photos']]
            reference = manifest.get('reference')
            app.set_job(job_id, status='starting', progress=3, message=f'仅重做第 {number} 镜，其余镜头沿用原片。',
                        parts=len(segments), completed_segments=[], resolution=settings['resolution'],
                        retry_part=number, duration_request=segments[number - 1]['duration'])
            worker = app.threading.Thread(
                target=series.run_series, daemon=True,
                args=(app, job_id, key, segments, photos[0], folder / manifest['voice'], settings),
                kwargs=dict(shot_photos=photos if len(photos) > 1 else None, retry_part=number,
                            face_reference_photo=folder / reference if reference else None))
            try:
                worker.start()
            except RuntimeError:
                app.set_job(job_id, status='failed', progress=0, message='重做任务无法启动。')
            return handler.send_data(200, {'ok': True, 'job_id': job_id})
    except customers.Error as exc:
        return handler.send_data(exc.status, {'ok': False, 'message': str(exc)})
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc) if isinstance(exc, ValueError) else '未能准备分镜文件，原作品已保留。'})
