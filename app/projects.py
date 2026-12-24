"""Versioned local customer projects; explicit field allowlists exclude credentials."""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

LOCK = threading.Lock()
FIELDS = set('merchantIndustry merchantRole merchantName merchantProduct merchantFacts merchantPrice merchantTerms merchantAddress merchantContact merchantCTA projectName projectGoal projectAudience projectSeconds projectSpeech projectShots prompt duration photoTiming resolution ratio performance actorMotion backgroundMotion motionNotes promoSource promoIntro promoIntroText promoOutroText promoRatio promoMusicVolume promoMusicPreset promoMusicMode promoMusicChoice promoMusicPlan promoCaptionSize'.split())
MEDIA = set('photo faceReferencePhoto voice promoClips promoSpeaker promoVoice promoMusic'.split())
EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.mp4', '.mov', '.webm', '.mkv', '.m4v', '.wav', '.mp3', '.m4a', '.ogg', '.aac', '.flac', '.opus', '.oga'}


def folder(app, project_id):
    if not isinstance(project_id, str) or not re.fullmatch(r'[a-f0-9]{32}', project_id):
        raise ValueError('项目编号无效。')
    directory = app.ROOT / 'projects' / project_id
    if getattr(app,'OWNER',None) and any(p.resolve()!=p.absolute()
            for p in (directory,directory/'assets',directory/'project.json')):
        raise ValueError('作品目录不可用。')
    return directory


class ProjectError(ValueError):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def require_active(record):
    if record.get('deleted_at') is not None:
        raise ProjectError('这部作品已删除，请在「我的作品」中恢复后再打开。', 410)


def write_revision(directory, record):
    encoded = json.dumps(record, ensure_ascii=False, indent=2)
    (directory / f"revision-{record['revision']:04}.json").write_text(encoded, encoding='utf-8')
    replace_current(directory, encoded)


def replace_current(directory, encoded):
    temporary = directory / 'project.tmp'
    temporary.write_text(encoded, encoding='utf-8')
    temporary.replace(directory / 'project.json')


def require_idle(app, record):
    flow = record['state'].get('creator') or {}
    if flow.get('photo_job'):
        import h3_history
        active = h3_history.status(app, flow['photo_job']['id'])
        if active.get('status') not in ('completed', 'failed', 'canceled', 'unknown'):
            raise ProjectError('这部作品的口播还在处理，请先打开作品核对任务结果。', 409)
    for key in ('job_id', 'voice_job', 'script_job'):
        job = app.JOBS.get(flow.get(key))
        if job and job.get('status') not in ('completed', 'failed', 'canceled', 'interrupted', 'unknown'):
            raise ProjectError('这部作品还有任务在运行，请等任务结束后再删除。', 409)


def set_deleted(app, project_id, revision, deleted):
    directory = folder(app, project_id)
    if type(revision) is not int or revision < 1:
        raise ProjectError('作品版本无效，请刷新作品列表。', 400)
    with LOCK:
        try:
            record = json.loads((directory / 'project.json').read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise ProjectError('作品不存在，请刷新列表。', 404) from None
        if record.get('purge_started'):
            raise ProjectError('这部作品已开始永久删除，请在回收站继续完成。', 409)
        current = record['revision']
        already = (record.get('deleted_at') is not None) == deleted
        if current != revision and not (already and current == revision + 1):
            raise ProjectError('作品已更新，请刷新列表后再操作。', 409)
        if not already:
            if deleted:
                require_idle(app, record)
                record['deleted_at'] = time.time()
            else:
                record.pop('deleted_at', None)
            record['revision'] = current + 1
            write_revision(directory, record)
        return {'id': project_id, 'revision': record['revision'], 'deleted': deleted}


def shared_project_assets(directory):
    """Other works can still refer to these files, including in saved revisions."""
    reference = re.compile(r'/api/projects/' + directory.name + r'/assets/([a-f0-9]{64}\.[a-z0-9]+)')
    shared = set()
    for sibling in directory.parent.iterdir():
        if (sibling == directory or not re.fullmatch(r'[a-f0-9]{32}', sibling.name) or
                not sibling.is_dir() or sibling.resolve() != sibling.absolute()):
            continue
        current = sibling / 'project.json'
        if not current.is_file():
            continue
        for record in (current, *sibling.glob('revision-*.json')):
            shared.update(reference.findall(record.read_text(encoding='utf-8', errors='replace')))
    return shared


def purge(app, project_id, revision):
    directory = folder(app, project_id)
    if type(revision) is not int or revision < 1:
        raise ProjectError('作品版本无效，请刷新作品列表。', 400)
    with LOCK:
        current = directory / 'project.json'
        assets = directory / 'assets'
        if any(path.resolve() != path.absolute() for path in (directory, current, assets)):
            raise ProjectError('作品文件路径异常，无法永久删除。', 409)
        try:
            record = json.loads(current.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'id': project_id, 'purged': True}
        if record['id'] != project_id or record.get('deleted_at') is None or record['revision'] != revision:
            raise ProjectError('请刷新回收站，选择仍在回收站里的作品。', 409)
        require_idle(app, record)
        shared = shared_project_assets(directory)
        # Keep the record visible for retry if a file is locked or removal is interrupted.
        if not record.get('purge_started'):
            record['purge_started'] = True
            replace_current(directory, json.dumps(record, ensure_ascii=False, indent=2))
        try:
            if assets.is_dir():
                for item in assets.iterdir():
                    if re.fullmatch(r'[a-f0-9]{64}\.[a-z0-9]+', item.name) and item.name not in shared:
                        item.unlink(missing_ok=True)
                if not any(assets.iterdir()):
                    assets.rmdir()
            for item in directory.glob('revision-*.json'):
                if re.fullmatch(r'revision-\d+\.json', item.name):
                    item.unlink(missing_ok=True)
            (directory / 'project.tmp').unlink(missing_ok=True)
            current.unlink()
        except OSError as exc:
            raise ProjectError('作品文件暂时无法删除。请关闭占用文件的窗口，再到回收站重试。', 409) from exc
        try:
            directory.rmdir()
        except OSError:
            # A remaining shared asset or unrelated file may still use this directory.
            pass
        return {'id': project_id, 'purged': True}


def clean_state(raw):
    if not isinstance(raw, dict):
        raise ValueError('项目内容无效。')
    values = raw.get('values', {})
    if not isinstance(values, dict):
        raise ValueError('项目字段无效。')
    clean = {}
    for key, value in values.items():
        if key not in FIELDS:
            continue
        limit = 65536 if key == 'promoMusicPlan' else 16000
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError('项目文字过长或格式错误。')
        clean[key] = value
    shots = raw.get('shots', [])
    if not isinstance(shots, list):
        raise ValueError('镜头计划无效。')
    cleaned_shots = []
    for shot in shots:
        if not isinstance(shot, dict):
            raise ValueError('镜头格式无效。')
        item = {k: str(shot.get(k, ''))[:500] for k in ('source_start', 'duration', 'insert_at', 'caption')}
        transition = shot.get('transition', 'cut')
        if transition not in ('cut', 'dissolve', 'fadeblack', 'wipeleft'):
            raise ValueError('镜头转场无效，请重新选择。')
        if cleaned_shots and transition != 'cut':
            item['transition'] = transition
        cleaned_shots.append(item)
    results = {}
    if not isinstance(raw.get('results', {}), dict):
        raise ValueError('项目结果格式错误。')
    segments = raw.get('segments', [])
    if not isinstance(segments, list) or len(segments) > 4 or any(not isinstance(x, dict) for x in segments):
        raise ValueError('多段口播格式错误。')
    segments = [{'text': str(x.get('text', ''))[:16000], 'duration': str(x.get('duration', '10'))[:10]} for x in segments]
    for key, value in raw.get('results', {}).items():
        if key in {'video', 'seriesVideo', 'promoVideo', 'download', 'seriesDownload', 'seriesPackage', 'promoDownload', 'promoPackage'} and isinstance(value, str) and re.fullmatch(r'/results/[\w.-]+\.(mp4|zip)', value):
            results[key] = value
    return {'values': clean, 'shots': cleaned_shots, 'results': results,
            'workflow': 'promo' if raw.get('workflow') == 'promo' else 'talk',
            'promoMode': 'footage' if raw.get('promoMode') == 'footage' else 'speaker', 'segments': segments, **({'creator': __import__('creator').clean_flow(raw['creator'])} if 'creator' in raw else {})}


def promo_clip_sources(app, encoded, project_id, allow_uploads=False):
    """Resolve the ordered clips the producer picked, scoped to this local project."""
    if not isinstance(encoded, str) or len(encoded) > 16000:
        raise ValueError('镜头素材引用过长。')
    items = json.loads(encoded)
    if not isinstance(items, list):
        raise ValueError('请选择有效的门店实拍列表。')
    assets = folder(app, project_id) / 'assets'
    prefix = f'/api/projects/{project_id}/assets/'
    sources = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('镜头素材信息无效。')
        url, name = item.get('source'), item.get('name')
        if not isinstance(url, str) or not isinstance(name, str) or not name.strip() or len(name) > 255:
            raise ValueError('镜头素材引用或文件名无效。')
        ext = r'\.(?:mp4|mov|m4v|mkv|webm)'
        if url.startswith(prefix) and re.fullmatch(r'[a-f0-9]{64}' + ext, url[len(prefix):]):
            path = assets / url[len(prefix):]
        elif allow_uploads and re.fullmatch(r'/uploads/promo-(?:library|footage)-[a-f0-9]{32}' + ext, url):
            path = Path(app.UPLOADS) / url.rsplit('/', 1)[1]
        else:
            raise ValueError('请选择本作品或门店库中已上传的实拍素材。')
        if not path.is_file() or path.resolve().parent != path.parent.resolve():
            raise ValueError('这段实拍未找到，请重新选择。')
        filename = Path(name).name
        display_name = Path(filename).stem[:190] + path.suffix
        sources.append((display_name, path))
    return sources


def link_footage(source, target):
    """Work with immutable originals on disk, including across different volumes."""
    try:
        os.link(source, target)
    except FileExistsError:
        return
    except OSError:
        temporary = target.with_name(uuid.uuid4().hex + '.part')
        try:
            shutil.copyfile(source, temporary)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def _promo_source(app, fields, state, selected):
    """Only new producer drafts may reuse the current revision's own promotion media."""
    source_id = fields['promo_source_project']
    if (fields.get('project_id') or state['workflow'] != 'promo' or state['promoMode'] != 'footage'
            or selected is None or set(selected) - {'promoClips', 'promoMusic', 'promoVoice', 'voice'}):
        raise ValueError('请另存为一条新的门店宣传片。')
    path = folder(app, source_id) / 'project.json'
    if not path.is_file():
        raise ProjectError('找不到原宣传片，请刷新作品列表。', 404)
    source = json.loads(path.read_text(encoding='utf-8'))
    require_active(source)
    old = source['state']
    if (source['id'] != source_id or old.get('workflow') != 'promo'
            or old.get('promoMode') != 'footage' or (old.get('creator') or {}).get('route') == 'lipsync'):
        raise ValueError('只能复用门店实拍宣传片。')
    if str(source['revision']) != fields.get('promo_source_revision'):
        raise ProjectError('原宣传片已有新版本，请重新打开后再制作。', 409)
    require_idle(app, source)
    return source


def _fork_promo_media(app, source, assets, selected):
    """Independent links also survive removal of the original project."""
    originals = folder(app, source['id']) / 'assets'
    media = {}
    for field in ('promoClips', 'promoMusic', 'promoVoice', 'voice'):
        if field in selected:
            continue
        entries = []
        for row in source['media'].get(field, []):
            name = row['file']
            path = originals / name
            if (not re.fullmatch(r'[a-f0-9]{64}\.[a-z0-9]+', name) or path.suffix not in EXTENSIONS
                    or not path.is_file() or path.resolve().parent != originals.resolve()):
                raise ValueError('原宣传片中有素材无法读取，请先核对原片。')
            link_footage(path, assets / name)
            entries.append(dict(row, url=f'/api/projects/{assets.parent.name}/assets/{name}'))
        if entries:
            media[field] = entries
    return media


def save(app, fields, files):
    raw = fields.get('state', '')
    if len(raw) > 225536:
        raise ValueError('项目内容过大。')
    state = clean_state(json.loads(raw))
    existing_id = fields.get('project_id')
    project_id = existing_id or uuid.uuid4().hex
    directory = folder(app, project_id)
    with LOCK:
        current = directory / 'project.json'
        if existing_id and not current.is_file():
            raise ProjectError('作品已不存在，请重新打开作品列表。', 404)
        old = json.loads(current.read_text(encoding='utf-8')) if current.exists() else {}
        require_active(old)
        if any((record.get('creator') or {}).get('route') == 'lipsync'
               for record in (state, old.get('state', {}))):
            raise ProjectError('请在独立数字人工作台编辑这份作品。', 410)
        if int(fields.get('revision', '0')) != old.get('revision', 0):
            raise ValueError('项目已被另一个页面更新，请重新打开项目再保存。')
        if old.get('state', {}).get('creator') and 'creator' not in state:
            state['creator'] = old['state']['creator']
        selected=json.loads(fields.get('media_fields','null'))
        if selected is not None and (not isinstance(selected,list) or any(x not in MEDIA for x in selected)):
            raise ValueError('项目素材字段无效。')
        source_record = _promo_source(app, fields, state, selected) if 'promo_source_project' in fields else None
        assets = directory / 'assets'
        clip_refs = None
        if 'promo_clip_refs' in fields:
            if (selected is None or 'promoClips' not in selected or
                    any(key.startswith('promoClips_') for key in files)):
                raise ValueError('请选择一种方式保存镜头素材。')
            ref_id = source_record['id'] if source_record else project_id
            clip_refs = promo_clip_sources(app, fields['promo_clip_refs'], ref_id, allow_uploads=True)
            if source_record:
                owned = {entry['file'] for entry in source_record['media'].get('promoClips', [])}
                if any(path.parent != Path(app.UPLOADS) and path.name not in owned for _, path in clip_refs):
                    raise ValueError('原作品已不再使用这段实拍，请重新选片。')
        assets.mkdir(parents=True, exist_ok=True)
        media = (_fork_promo_media(app, source_record, assets, selected) if source_record
                 else dict(old.get('media') or {}))
        for field in (selected if selected is not None else MEDIA):
            entries = []
            if field == 'promoClips' and clip_refs is not None:
                from creator import fingerprint
                targets = {}
                for name, source in clip_refs:
                    if source not in targets:
                        target = source if source.parent == assets else assets / (fingerprint(source) + source.suffix)
                        if not target.exists():
                            link_footage(source, target)
                        targets[source] = target
                    target = targets[source]
                    entries.append({'name': name, 'file': target.name, 'size': target.stat().st_size,
                                    'url': f'/api/projects/{project_id}/assets/{target.name}'})
                media[field] = entries
                continue
            limit = len(files) if field == 'promoClips' else {'photo': 4}.get(field, 1)
            if field == 'photo' and any(k.startswith('photo_') and not re.fullmatch(r'photo_[0-3]', k) for k in files):
                raise ValueError('每个照片口播作品最多保存 4 张照片。')
            for index in range(limit):
                item = files.get(f'{field}_{index}')
                if not item:
                    continue
                name, blob = item
                ext = Path(name).suffix.lower()
                original = None
                if field in {'photo', 'faceReferencePhoto'} and ext in {'.heic', '.heif'}:
                    from photo_upload import convert_heic_photo
                    original = (Path(name).name[:200], blob, ext)
                    name, blob, _, _ = convert_heic_photo(name, blob)
                    ext = '.jpg'
                if not blob or (ext not in EXTENSIONS and not (field == 'photo' and ext == '.mpo')):
                    raise ValueError('项目素材格式不支持。')
                digest = hashlib.sha256(blob).hexdigest() + ext
                target = assets / digest
                if not target.exists():
                    target.write_bytes(blob)
                entries.append({'name': Path(name).name[:200], 'file': digest, 'size': len(blob),
                                'url': f'/api/projects/{project_id}/assets/{digest}'})
                if original:
                    source_name, source_blob, source_ext = original
                    source_file = hashlib.sha256(source_blob).hexdigest() + source_ext
                    if not (assets / source_file).exists():
                        (assets / source_file).write_bytes(source_blob)
                    entries[-1].update({'source_name':source_name, 'source_file':source_file,
                                       'source_size':len(source_blob),
                                       'source_url':f'/api/projects/{project_id}/assets/{source_file}'})
            media[field] = entries
        revision = old.get('revision', 0) + 1
        record = {'schema': 'fangxin-project-v1', 'id': project_id, 'revision': revision,
                  'updated_at': time.time(), 'state': state, 'media': media}
        write_revision(directory, record)
    return record


def retired_avatar_links(app):
    path = app.ROOT / 'projects' / 'retired-avatar-links.json'
    if path.is_file():
        return json.loads(path.read_text(encoding='utf-8'))
    return {}


def handle_get(handler, app, path):
    try:
        if path in ('/api/projects', '/api/projects/trash'):
            trash = path == '/api/projects/trash'
            root = app.ROOT / 'projects'
            records = []
            for source in root.glob('*/project.json'):
                if getattr(app,'OWNER',None) and source.resolve()!=source.absolute():
                    continue
                try:
                    data = json.loads(source.read_text(encoding='utf-8'))
                    if (data.get('deleted_at') is not None) != trash:
                        continue
                    state = data['state']
                    values = state['values']
                    creator = state.get('creator') or {}
                    if creator.get('route') == 'lipsync':
                        continue
                    workflow = 'promo' if state.get('workflow') == 'promo' else 'talk'
                    merchant = values.get('merchantName') or ''
                    if workflow == 'talk' and isinstance(creator, dict):
                        merchant = creator.get('merchant') or merchant
                    records.append({
                        'id': data['id'],
                        'name': values.get('projectName') or values.get('merchantName') or '未命名项目',
                        'merchant': merchant,
                        'workflow': workflow,
                        'updated_at': data['updated_at'],
                        'revision': data['revision'],
                        **({'deleted_at': data['deleted_at'], 'purge_started': bool(data.get('purge_started'))}
                           if trash else {}),
                    })
                except (ValueError, KeyError, OSError):
                    continue
            sort_key = 'deleted_at' if trash else 'updated_at'
            return handler.send_data(200, {'ok': True, 'projects': sorted(records, key=lambda x: x[sort_key], reverse=True)})
        parts = path.strip('/').split('/')
        directory = folder(app, parts[2])
        if len(parts) == 5 and parts[3] == 'assets' and re.fullmatch(r'[a-f0-9]{64}\.[a-z0-9]+', parts[4]):
            return handler.serve(directory / 'assets' / parts[4])
        if len(parts) != 3:
            raise ValueError('项目路径无效。')
        if not (directory / 'project.json').is_file() and parts[2] in retired_avatar_links(app).get('projects', []):
            return handler.send_data(200, {'ok': True, 'project': {'id': parts[2], 'state': {'creator': {'route': 'lipsync'}}}})
        record = json.loads((directory / 'project.json').read_text(encoding='utf-8'))
        require_active(record)
        return handler.send_data(200, {'ok': True, 'project': record})
    except ProjectError as exc:
        return handler.send_data(exc.status, {'ok': False, 'message': str(exc)})
    except (ValueError, OSError, IndexError):
        return handler.send_data(404, {'ok': False, 'message': '项目或素材不存在。'})


def handle_save(handler, app):
    try:
        fields, files = handler.read_multipart()
        if fields is None:
            raise ValueError('项目上传格式错误。')
        record = save(app, fields, files)
        return handler.send_data(200, {'ok': True, 'id': record['id'], 'revision': record['revision']})
    except ProjectError as exc:
        return handler.send_data(exc.status, {'ok': False, 'message': str(exc)})
    except (ValueError, OSError, TypeError) as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc)})


def handle_deleted(handler, app, action):
    import customers
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        body = customers.json_body(handler)
        project_id, revision = body.get('id'), body.get('revision')
        if action == 'purge':
            if body.get('confirmed') is not True:
                raise ProjectError('请确认永久删除这部作品。', 400)
            result = purge(app, project_id, revision)
        else:
            result = set_deleted(app, project_id, revision, action == 'delete')
        return handler.send_data(200, {'ok': True, **result})
    except (customers.Error, ValueError, OSError) as exc:
        handler.close_connection = True
        return handler.send_data(getattr(exc, 'status', 400), {'ok': False, 'message': str(exc)})
