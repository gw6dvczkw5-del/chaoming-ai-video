"""Quick promo delivery. Stream editing kits only when requested, never stage a second ZIP."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile

import projects

PACKAGE = re.compile(r'promo-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}\.zip')
_CUT = re.compile(r'cut-[0-9]+\.mp4')


def stage_clips(folder, referenced, uploaded):
    """One immutable media file per original, while preserving every shot / position."""
    paths, clips = {}, []
    for _, source in referenced:
        # Project assets are content-addressed. Avoid re-reading a phone original for each cut.
        if source not in paths:
            target = folder / f'real-{len(paths)+1}{source.suffix}'
            projects.link_footage(source, target)
            paths[source] = target
        clips.append(paths[source])
    for name, blob in uploaded:
        ext = Path(name).suffix.lower()
        key = (ext, hashlib.sha256(blob).digest()) if len(uploaded) > 1 else None
        if key not in paths:
            target = folder / f'real-{len(paths)+1}{ext}'
            target.write_bytes(blob)
            paths[key] = target
        clips.append(paths[key])
    return clips


def cleanup(folder, *, keep_kit=False, transitions=False):
    """Called only on the just-rendered private work folder after committing the result."""
    try:
        for file in folder.iterdir():
            if (file.name == 'cuts.txt' or (file.name == 'visual.mp4' and not (keep_kit and transitions))
                    or (not keep_kit and (_CUT.fullmatch(file.name) or file.name in
                        {'promo-final.mp4', 'score-source.wav', 'soundtrack.m4a'}))):
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass  # A busy temp file must not turn a completed job into a failure.
    except OSError:
        pass


def publish(app, job, folder, output, specs):
    result = app.RESULTS / (job + '.mp4')
    # Neither of these internal paths is edited in place. Keep the user's desktop copy independent.
    projects.link_footage(output, result)
    cleanup(folder, keep_kit=True, transitions=any(s.get('transition', 'cut') != 'cut' for s in specs))
    # Snapshot only the flat files this render produced, never unrelated preview caches
    # created later. A failed kit must not hide a completed MP4.
    package_url = ''
    try:
        files = {p.name:p.stat().st_size for p in sorted(folder.iterdir())
                 if p.is_file() and not p.is_symlink() and p.name not in ('cuts.txt','package.json')}
        if 'edit.json' in files and 'promo-final.mp4' in files:
            (folder/'package.json').write_text(json.dumps(files, ensure_ascii=False), encoding='utf8')
            package_url = '/results/' + job + '.zip'
    except OSError:
        pass
    saved = app.export_video(result)
    app.set_job(job, status='completed', progress=100, message='商家宣传片完成，请播放核对。',
                preview_url='/results/'+result.name, download_url='/results/'+result.name,
                package_url=package_url, saved_path=saved[0] if saved else '')


def _archived(app, name):
    # This optional operator-only index is provisioned locally during a verified relocation.
    index = app.ROOT/'.runtime'/'promo-archives.json'
    if not index.is_file():
        return None
    data = json.loads(index.read_text(encoding='utf8'))
    if name not in data['files']:
        return None
    root = Path(data['folder'])
    file = root/name
    if (not root.is_absolute() or root.resolve() != root or file.resolve().parent != root
            or not file.is_file() or file.is_symlink() or file.stat().st_size != data['files'][name]):
        raise OSError('Archive unavailable')
    return file


def _kit_files(uploads, name):
    folder = uploads / Path(name).stem
    index = folder / 'package.json'
    if (not folder.is_dir() or folder.resolve() != uploads.resolve()/folder.name
            or index.is_symlink() or not index.is_file()):
        raise FileNotFoundError
    files = json.loads(index.read_text(encoding='utf8'))
    if not isinstance(files, dict) or not {'edit.json','promo-final.mp4'} <= files.keys():
        raise ValueError
    ready = []
    for key, size in files.items():
        if (not key or key in ('.','..') or any(c in key for c in '/\\:\0') or Path(key).name != key):
            raise ValueError
        path = folder/key
        if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
            raise FileNotFoundError
        ready.append(path)
    return ready


def serve(app, handler, name):
    if not PACKAGE.fullmatch(name):
        return handler.send_data(404, {'ok':False, 'message':'未找到素材包。'})
    if not handler.is_local():
        return handler.send_data(403, {'ok':False, 'message':'素材包仅限本机下载。'})
    if not handler.operator_origin_allowed():
        return
    try:
        archived = _archived(app, name)
        if archived is not None:
            return handler.serve(archived)
        files = _kit_files(app.UPLOADS, name)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        return handler.send_data(404, {'ok':False, 'message':'素材包文件不完整或归档盘未连接，请检查原素材。'})

    # HTTP/1.0 close-delimited download. zipfile uses ZIP64 + data descriptors on a socket.
    # Streaming already-compressed video verbatim saves both space and CPU on the host.
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header('Content-Type','application/zip')
    handler.send_header('Cache-Control','no-store')
    handler.send_header('X-Content-Type-Options','nosniff')
    handler.send_header('Connection','close')
    handler.end_headers()
    try:
        with zipfile.ZipFile(handler.wfile, 'w', compression=zipfile.ZIP_STORED, strict_timestamps=False) as kit:
            for path in files:
                info = zipfile.ZipInfo.from_file(path, path.name, strict_timestamps=False)
                with path.open('rb') as source, kit.open(info, 'w') as dest:
                    shutil.copyfileobj(source, dest, length=1024*1024)
    except (OSError, zipfile.LargeZipFile):
        # Browser cancellation leaves no persistent archive, no job status change.
        return
