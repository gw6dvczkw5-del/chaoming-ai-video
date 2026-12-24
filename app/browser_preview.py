"""Local, seekable browser previews. Only callers with access to the source may serve them."""
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import unquote

from customer_store import Error


VIDEO = {'.mp4', '.mov', '.mkv', '.m4v', '.webm'}
HDR = {'arib-std-b67', 'smpte2084'}
_locks = [threading.Lock() for _ in range(32)]
_encoders = threading.BoundedSemaphore(2)


def operator_source(app, url):
    import avatar_library
    import promo_library

    library = re.fullmatch(r'/api/creator/(library|promo-library)/media/([a-f0-9]{32})', url)
    if library:
        store = avatar_library.operator_store(app)
        module = avatar_library if library[1] == 'library' else promo_library
        return module.resolve_path(store, avatar_library.OPERATOR, library[2], True)
    url = unquote(url)
    if any(ch in url for ch in ('\\', '\x00', ':', '#', '?')):
        raise Error('请选择本作品的视频。', 400)
    if re.fullmatch(r'/uploads/[^/]+', url):
        root, name = Path(app.UPLOADS), url[len('/uploads/'):]
    elif url.startswith('/results/'):
        root, name = Path(app.RESULTS), url[len('/results/'):]
    else:
        asset = re.fullmatch(r'/api/projects/([a-f0-9]{32})/assets/([a-f0-9]{64}\.[a-z0-9]+)', url)
        if not asset:
            raise Error('请选择本作品的视频。', 400)
        root, name = Path(app.ROOT) / 'projects' / asset[1] / 'assets', asset[2]
    if any(part in {'', '.', '..'} for part in name.split('/')):
        raise Error('视频地址无效。', 400)
    source = (root / name).resolve()
    if not source.is_relative_to(root.resolve()) or not source.is_file():
        raise Error('视频文件不存在。', 404)
    return source


@functools.lru_cache(maxsize=512)
def _streams(ffprobe, source, size, mtime):
    # Size and nanosecond mtime invalidate inspection if this path is reused.
    result = subprocess.run(
        [ffprobe, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_streams', '-show_format',
         '-of', 'json', str(source)], capture_output=True, timeout=35)
    if result.returncode:
        raise Error('无法读取这段视频的编码信息。', 422)
    data = json.loads(result.stdout)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video' and
                  not s.get('disposition', {}).get('attached_pic')), None)
    if video is None:
        raise Error('素材中没有可播放的视频轨。', 422)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
    return video, audio, data.get('format', {})


def _native(source, video, audio, container):
    formats = container.get('format_name', '').split(',')
    codec = video.get('codec_name')
    if video.get('pix_fmt') not in {'yuv420p', 'yuvj420p'} or video.get('color_transfer') in HDR:
        return False
    if source.suffix.lower() == '.mp4' and 'mp4' in formats:
        return codec == 'h264' and audio.get('codec_name') in {None, 'aac', 'mp3'}
    return (source.suffix.lower() == '.webm' and 'webm' in formats and codec in {'vp8', 'vp9'}
            and audio.get('codec_name') in {None, 'opus', 'vorbis'})


@functools.lru_cache(maxsize=8)
def _hdr_encoder(configured):
    # Some packaged builds lack zimg. Prefer the configured FFmpeg when it supports HDR.
    for candidate in dict.fromkeys((configured, shutil.which('ffmpeg'))):
        if candidate:
            result = subprocess.run([candidate, '-hide_banner', '-filters'], capture_output=True, timeout=12)
            filters = result.stdout.splitlines()
            if all(any(name in line.split()[1:2] for line in filters) for name in (b'zscale', b'tonemap')):
                return candidate
    raise Error('HDR 兼容预览需要带 zscale 和 tonemap 滤镜的 FFmpeg。', 503)


def _encode(app, source, target, video, audio, *, store_copy=False):
    ffmpeg = app.FFMPEG
    bounds = ("w='min(iw,if(gte(iw,ih),1920,1080))':h='min(ih,if(gte(iw,ih),1080,1920))'"
              if store_copy else "w='min(iw,1280)':h='min(ih,1280)'")
    filters = ['scale=' + bounds + ':force_original_aspect_ratio=decrease:force_divisible_by=2']
    color = []
    if video.get('color_transfer') in HDR:
        ffmpeg = _hdr_encoder(ffmpeg)
        filters.extend(['zscale=transfer=linear:npl=100', 'format=gbrpf32le', 'zscale=primaries=bt709',
                        'tonemap=tonemap=hable:desat=0', 'zscale=transfer=bt709:matrix=bt709:range=limited'])
        color = ['-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-color_range', 'tv']
    filters.append('format=yuv420p')
    args = [ffmpeg, '-v', 'error', '-nostdin', '-y', '-protocol_whitelist', 'file,pipe', '-i', str(source),
            '-map', f"0:{video['index']}"]
    if audio:
        args.extend(['-map', f"0:{audio['index']}", '-c:a', 'aac', '-b:a', '128k', '-ac', '2'])
    args.extend(['-map_metadata', '-1', '-map_chapters', '-1', '-vf', ','.join(filters), '-c:v', 'libx264',
                 '-preset', 'veryfast', '-crf', '24' if store_copy else '22', '-threads', '4', *color, '-movflags', '+faststart', str(target)])
    result = subprocess.run(args, capture_output=True, timeout=1800)
    if result.returncode or target.stat().st_size == 0:
        raise Error('视频转换失败，请检查源视频和 FFmpeg 编码组件。', 422)


def encode_store_copy(app, source, target):
    if not app.FFMPEG or not app.FFPROBE:
        raise Error('工作台暂不能压缩视频，可选择保留原画质。', 503)
    stat = source.stat()
    video, audio, _ = _streams(app.FFPROBE, source, stat.st_size, stat.st_mtime_ns)
    with _encoders:
        _encode(app, source, target, video, audio, store_copy=True)


def playable_path(app, source):
    source = Path(source).resolve()
    if source.suffix.lower() not in VIDEO:
        raise Error('此素材格式不支持视频预览。', 415)
    if not source.is_file():
        raise Error('视频文件不存在。', 404)
    stat = source.stat()
    key = hashlib.sha256(f'v1:{source}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()
    cache = Path(app.ROOT) / '.runtime' / 'video-previews'
    target = cache / (key + '.mp4')
    if target.is_file():
        return target
    if not app.FFPROBE:
        raise Error('本机缺少 ffprobe，无法检查视频编码。', 503)
    video, audio, container = _streams(app.FFPROBE, source, stat.st_size, stat.st_mtime_ns)
    if _native(source, video, audio, container):
        return source
    if not app.FFMPEG:
        raise Error('本机缺少 FFmpeg，无法准备兼容预览。', 503)
    with _locks[int(key[:2], 16) % len(_locks)]:
        if target.is_file():
            return target
        cache.mkdir(parents=True, exist_ok=True)
        with _encoders, tempfile.NamedTemporaryFile(dir=cache, suffix='.mp4', delete=False) as staging:
            temporary = Path(staging.name)
            staging.close()  # On Windows the encoder needs its own writable handle.
            try:
                _encode(app, source, temporary, video, audio)
                current = source.stat()
                if (current.st_size, current.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
                    raise Error('源视频已更新，请重新打开预览。', 409)
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return target


def send(app, handler, source, name):
    import customers
    path = playable_path(app, source)
    try:
        return customers.send_asset(handler, path, Path(name).stem + path.suffix)
    except Error as exc:
        if exc.status != 416:
            raise
        return handler.send_data(416, {'ok': False, 'message': str(exc)},
                                 extra_headers={'Content-Range': f'bytes */{path.stat().st_size}'})
