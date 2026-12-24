"""Local, bounded shot comparison. The caller scopes asset access and history."""
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
import math
from pathlib import Path
import shutil
import subprocess
import threading
import time

import numpy as np


SIMILAR = .70
_RATE, _SPAN, _SIDE = 4, 8, 64
_cache = OrderedDict()
_lock = threading.Lock()
_workers = ThreadPoolExecutor(max_workers=3, thread_name_prefix='promo-visual')


def _unit(x):
    v = x.reshape(-1)
    return v / max(np.linalg.norm(v), 1.e-6)


def _descriptor(frame):
    # Spatial layout of light, colours and details, plus a colour distribution
    # less sensitive to a small pan. The vector is unit length for a dot product.
    rgb = frame.astype(np.float32)
    red, green, blue = rgb.transpose(2, 0, 1)
    y = .299 * red + .587 * green + .114 * blue
    if y.std() < 4 and (rgb.std(axis=(0, 1)) < 6).all():
        return None
    # Quantize luma and two colour differences in each part of the frame.
    u = ((red-y) / 24 + 2.5).clip(0, 4).astype(np.int32)
    v = ((blue-y) / 24 + 2.5).clip(0, 4).astype(np.int32)
    bins = (y / 43).astype(np.int32) * 25 + u * 5 + v
    global_colour = np.sqrt(np.bincount(bins.ravel(), minlength=150))
    regions = bins.reshape(2, 32, 2, 32).transpose(0, 2, 1, 3).reshape(4, -1)
    local_colour = np.sqrt(np.bincount((regions + np.arange(4)[:, None]*150).ravel(), minlength=600))
    thumb = y.reshape(8, 8, 8, 8).mean(axis=(1, 3))
    edges = np.abs(np.diff(y, axis=1, prepend=y[:, :1])) + np.abs(np.diff(y, axis=0, prepend=y[:1]))
    detail = edges.reshape(8, 8, 8, 8).mean(axis=(1, 3))
    blocks = [(.25, global_colour), (.30, local_colour), (.30, thumb - thumb.mean()),
              (.15, detail - detail.mean())]
    return _unit(np.concatenate([math.sqrt(w)*_unit(x) for w, x in blocks]).astype(np.float32))


def _decode(ffmpeg, path, start, timeout):
    # A single seek covers a block of nearby sample times. Avoid native
    # in-process video decoders for untrusted user files and enforce a deadline.
    cmd = [ffmpeg, '-v', 'error', '-nostdin', '-threads', '2', '-filter_threads', '1',
           '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mov,matroska,webm,avi,flv,mpeg,mpegts',
           '-ss', str(start), '-i', str(path), '-t', str(_SPAN), '-map', '0:V:0',
           '-an', '-sn', '-dn', '-vf', f'fps={_RATE},scale={_SIDE}:{_SIDE}:flags=area',
           '-frames:v', str(_RATE*_SPAN), '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1']
    raw = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, check=True, timeout=timeout,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    return tuple(_descriptor(frame) for frame in np.frombuffer(raw, np.uint8).reshape(-1, _SIDE, _SIDE, 3))


def _block(ffmpeg, key, deadline):
    with _lock:
        features = _cache.get(key)
        if features is not None:
            _cache.move_to_end(key)
            return features
    remaining = deadline - time.monotonic()
    if remaining < .05:
        return ()
    try:
        features = _decode(ffmpeg, key[0], key[-1]*_SPAN, min(4., remaining))
    except (OSError, ValueError, subprocess.SubprocessError):
        return ()
    with _lock:
        _cache[key] = features
        if len(_cache) > 64:
            _cache.popitem(last=False)
    return features


def signatures(items, ffmpeg=None, *, budget=8.0):
    """Return one opaque multi-frame signature per (local path, start, duration).

    Missing, timed-out and uninformative video yields (). The cache contains
    only low-resolution descriptors, never images, and is bounded in memory.
    """
    items = list(items)
    result = [[] for _ in items]
    executable = ffmpeg or shutil.which('ffmpeg')
    if not executable:
        return [()] * len(result)
    deadline = time.monotonic() + budget
    groups = defaultdict(list)
    for index, item in enumerate(items):
        try:
            path, start, duration = item
            if not (0 <= start < 86400 and 0 < duration <= 120):
                continue
            if str(path).startswith(('\\\\', '//')) or '://' in str(path):
                continue
            path = Path(path).absolute()
            stat = path.stat()
            if not stat.st_size or not path.is_file():
                continue
            # (mtime, size, inode) avoids stale reuse after local replacement.
            for tick in sorted({int((start + duration*f) * _RATE) for f in (.16, .5, .84)}):
                chunk, offset = divmod(tick, _RATE*_SPAN)
                groups[path, stat.st_mtime_ns, stat.st_size, stat.st_ino, chunk].append((index, offset))
        except (OSError, ValueError, TypeError, OverflowError):
            continue
    # Bound parallelism across all requests. Process blocks in input order when
    # reassembling clips that straddle chunk boundaries.
    pending = {key: _workers.submit(_block, executable, key, deadline) for key in groups}
    finished, late = wait(pending.values(), timeout=max(0., deadline - time.monotonic()))
    for task in late:
        task.cancel()
    for key, requests in groups.items():
        task = pending[key]
        if task not in finished or task.exception() is not None:
            continue
        features = task.result()
        for index, offset in requests:
            if offset < len(features) and features[offset] is not None:
                result[index].append(features[offset])
    return [tuple(seq) for seq in result]


def similarity(left, right):
    """Symmetric best-frame coverage tolerates different cut points and speed."""
    if not left or not right:
        return 0.
    matrix = np.stack(left) @ np.stack(right).T
    value = .5 * (matrix.max(axis=1).mean() + matrix.max(axis=0).mean())
    return min(1., max(0., float(value)))


def closest(signature, others):
    return max((similarity(signature, other) for other in others), default=0.)
