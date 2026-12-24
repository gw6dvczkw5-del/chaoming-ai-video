"""First-run component setup for the local Windows distribution."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile

FF_URL = "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"
FF_HASH = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
FF_LENGTH = 119467219
_lock = threading.RLock()
_progress = {"state": "waiting", "percent": 0}


def _install(media_root):
    media_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=media_root) as td:
        archive = Path(td) / "media.zip"
        sha = hashlib.sha256()
        with urllib.request.urlopen(urllib.request.Request(FF_URL,headers={"User-Agent":"ChaomingVideo/1.1"}), timeout=45) as src, archive.open('xb') as out:
            if urllib.parse.urlsplit(src.url).scheme != 'https':
                raise ValueError("invalid transport")
            while data := src.read(1048576):
                if out.tell() + len(data) > FF_LENGTH:
                    raise ValueError("invalid length")
                out.write(data)
                sha.update(data)
                _progress["percent"] = int(out.tell() * 90 / FF_LENGTH)
        if sha.hexdigest() != FF_HASH or archive.stat().st_size != FF_LENGTH:
            raise ValueError("unexpected archive")
        with zipfile.ZipFile(archive) as zf:
            for name in ('ffmpeg.exe', 'ffprobe.exe', 'LICENSE', 'README.txt'):
                path = 'ffmpeg-9.1-essentials_build/' + ('bin/' if name.endswith('.exe') else '') + name
                if zf.getinfo(path).file_size > 350*1024**2:
                    raise ValueError("invalid file size")
                with zf.open(path) as source, (Path(td)/name).open("xb") as target:
                    shutil.copyfileobj(source, target)
            for name in ('ffmpeg.exe','ffprobe.exe','LICENSE','README.txt'):
                os.replace(Path(td)/name, media_root/name)


def _media_worker(app):
    try:
        folder = app.ROOT / 'tools' / '9.1'
        _install(folder)
        app.FFMPEG = os.environ["FFMPEG_PATH"] = str(folder/'ffmpeg.exe')
        app.FFPROBE = os.environ["FFPROBE_PATH"] = str(folder/'ffprobe.exe')
        os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH','')
        _progress.update(state="ready",percent=100)
    except Exception:
        _progress.update(state="failed",percent=0)


def _show(handler, path):
    return handler.send_data(200,path.read_bytes(),"text/html; charset=utf-8",
        extra_headers={"X-Frame-Options":"DENY","Content-Security-Policy":
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})


def allow(app, handler):
    """Called after host/origin checks and before serving files, APIs or uploads."""
    path = urllib.parse.urlsplit(handler.path).path
    method = handler.command
    if path == '/api/open/media' and method in ('GET','POST'):
        with _lock:
            if app.FFMPEG and app.FFPROBE:
                _progress.update(state="ready",percent=100)
            elif method == 'POST' and handler.headers.get('X-Chaoming-Setup')=='install' and _progress["state"] != 'working':
                handler.close_connection = True
                _progress.update(state="working",percent=0)
                threading.Thread(target=_media_worker,args=(app,),daemon=True).start()
            handler.send_data(200,dict(_progress))
        return False
    if path in ('/','/create','/classic') and method=='GET' and not (app.FFMPEG and app.FFPROBE):
        _show(handler,app.STATIC/'open-media.html')
        return False
    return True
