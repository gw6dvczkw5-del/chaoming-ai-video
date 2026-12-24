"""Bounded, local receipt of a single phone video, optionally transcoded on request."""
from contextlib import contextmanager
import errno
import hashlib
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

import browser_preview
from customer_store import Error


MAX_BYTES = 2 * 1024**3
_uploads = threading.BoundedSemaphore(4)


def inspect_video(app, source):
    import creator
    try:
        info = creator.probe(app, source)
    except ValueError:
        raise Error('无法读取视频，请选择可正常播放的原文件。', 422) from None
    duration = info.get('video_duration') or info['duration']
    if not info.get('has_video') or not math.isfinite(duration) or not .5 <= duration <= 1800:
        raise Error('请选择 0.5 秒至 30 分钟的门店实拍视频。', 422)
    return {**info, 'duration': duration, 'width': info.get('display_width', info.get('width', 0)),
            'height': info.get('display_height', info.get('height', 0))}


@contextmanager
def staged(app, handler, directory, filename, mode='original'):
    """Yield a validated, private temporary video. The caller may atomically move it."""
    extension = Path(filename).suffix.lower()
    if extension not in browser_preview.VIDEO:
        raise Error('请上传 MP4、MOV、M4V、MKV 或 WebM 视频。', 415)
    if mode not in ('original', 'compress'):
        raise Error('请选择保留原画质或压缩视频。')
    try:
        length = int(handler.headers.get('Content-Length', ''))
    except ValueError:
        raise Error('请发送带有文件大小的视频。', 411) from None
    if handler.headers.get('Transfer-Encoding') or not 0 < length <= MAX_BYTES:
        raise Error('每段视频请控制在 2 GB 以内，并选择非空的本地文件。', 413)
    if not _uploads.acquire(blocking=False):
        raise Error('同时上传的视频较多，请待其他文件完成后重试。', 429)
    try:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(directory).free < length:
            raise Error('工作台磁盘空间不足，请联系制作方清理后重试。', 507)
        with tempfile.TemporaryDirectory(dir=directory, prefix='incoming-video-') as folder:
            source = Path(folder) / ('original' + extension)
            received_hash = hashlib.sha256()
            connection = getattr(handler, 'connection', None)
            if connection is not None:
                previous_timeout = connection.gettimeout()
                connection.settimeout(120)
            try:
                with source.open('xb') as dst:
                    remaining = length
                    while remaining:
                        chunk = handler.rfile.read(min(remaining, 1024 * 1024))
                        if not chunk:
                            raise Error('原视频上传中断，请重新选择该文件。')
                        dst.write(chunk)
                        received_hash.update(chunk)
                        remaining -= len(chunk)
            except TimeoutError:
                raise Error('视频上传已中断，请检查连接后重试。', 408) from None
            finally:
                if connection is not None:
                    connection.settimeout(previous_timeout)
            handler._customer_body_read = True
            info = inspect_video(app, source)
            output = source
            if mode == 'compress':
                compact = source.with_name('compact.mp4')
                browser_preview.encode_store_copy(app, source, compact)
                if 0 < compact.stat().st_size < length:
                    compact_info = inspect_video(app, compact)
                    if (info.get('has_audio') and not compact_info.get('has_audio')
                        or abs(info['duration'] - compact_info['duration']) > .5):
                        raise Error('压缩后的声音或时长不完整，请选择保留原画质。', 422)
                    output, info = compact, compact_info
            import creator
            stored_hash = received_hash.hexdigest() if output == source else creator.fingerprint(output)
            yield output, {**info, 'source_hash': stored_hash, 'storage_mode': 'original' if output == source else 'compress',
                           'original_size': length, 'size': output.stat().st_size, 'ext': output.suffix,
                           'compression_skipped': mode == 'compress' and output == source}
    except subprocess.TimeoutExpired:
        raise Error('视频处理超时，请重试或选择保留原画质。', 422) from None
    except OSError as exc:
        if exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) == 112:
            raise Error('工作台磁盘空间不足，请联系制作方清理后重试。', 507) from None
        raise
    finally:
        _uploads.release()


def operator_request(app, handler, path, query):
    import avatar_library
    import creator
    import customers
    import promo_library
    import projects
    try:
        customers.safe_origin(handler)
        if path == '/api/creator/promo-library/upload':
            item = promo_library.upload_customer_video(app, avatar_library.operator_store(app),
                                                       avatar_library.OPERATOR, query, handler)
            return customers.reply(handler, {'item': item})
        filename = Path(query.get('name', '')).name
        with staged(app, handler, Path(app.ROOT) / '.runtime', filename, query.get('mode', 'original')) as (source, meta):
            # A retried upload gets the same immutable reference if its response was lost.
            target = Path(app.UPLOADS) / ('promo-footage-' + meta['source_hash'][:32] + source.suffix)
            if target.exists():
                if target.stat().st_size != meta['size'] or creator.fingerprint(target) != meta['source_hash']:
                    raise Error('已有的工作台素材校验异常，请联系制作方核对。', 409)
            else:
                projects.link_footage(source, target)
        return customers.reply(handler, {**meta, 'name': filename, 'url': creator.ref(app, target)})
    except (Error, OSError, ValueError) as exc:
        customers.discard_rejected_small_body(handler)
        handler.close_connection = True
        return handler.send_data(getattr(exc, 'status', 400), {'ok':False,'message':str(exc)[:250]})
