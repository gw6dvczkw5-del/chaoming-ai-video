"""Request-local acceleration for the installed promo renderer and its final titles."""
import ctypes
import os
import subprocess
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType


_parallel_slot = threading.Lock()
_retry_after = {}


def _enabled():
    return os.environ.get('CHAOMING_PROMO_ACCEL', 'auto').strip().lower() not in ('off', '0', 'false')


def _parallel_ok():
    """Allow a single extra CPU encoder on well provisioned Windows hosts."""
    if os.name != 'nt' or (os.cpu_count() or 1) < 16:
        return False
    try:
        # MEMORYSTATUSEX starts with two DWORDs followed by total and available RAM.
        status = (ctypes.c_ulonglong * 8)()
        status[0] = ctypes.sizeof(status)
        return bool(ctypes.windll.kernel32.GlobalMemoryStatusEx(status) and status[2] >= 4 * 1024**3)
    except (AttributeError, OSError):
        return False


def _nvenc(command, width, height, seconds):
    # CUDA context setup costs more than encoding a small or short clip here.
    if (not _enabled() or min(width, height) < 360 or max(width, height) > 4096
            or width % 2 or height % 2 or width * height * seconds < 8_000_000
            or _retry_after.get(str(command[0]), 0) > time.monotonic()
            or command.count('-c:v') != 1 or '-y' in command):
        return None
    i = command.index('-c:v')
    options = command[i+1:i+6]
    if options == ['libx264', '-preset', 'fast', '-crf', '20']:
        quality = '18'
    elif options == ['libx264', '-preset', 'veryfast', '-crf', '17']:
        quality = '16'
    else:
        return None
    encoder = ['h264_nvenc', '-preset', 'p5', '-tune', 'hq', '-rc', 'vbr',
               '-cq', quality, '-b:v', '0']
    if '-pix_fmt' not in command:
        encoder.extend(['-pix_fmt', 'yuv420p'])
    elif command[command.index('-pix_fmt') + 1] != 'yuv420p':
        return None
    return command[:i+1] + encoder + command[i+6:]


def _encode(run, command, width, height, seconds, **kwargs):
    """Try the actual export, retaining the unmodified CPU command as fallback."""
    gpu = _nvenc(command, width, height, seconds)
    if gpu is not None:
        destination = (Path(kwargs.get('cwd') or '.') / command[-1]).absolute()
        if not destination.exists() and destination.suffix.lower() == '.mp4':
            try:
                # A failed encoder may have written half an MP4. Keep the actual target
                # absent so the original no-overwrite FFmpeg invocation can still run.
                with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.nvenc-') as work:
                    scratch = Path(work) / destination.name
                    gpu[-1] = str(scratch)
                    result = run(gpu, **kwargs)
                    if not getattr(result, 'returncode', 0) and scratch.stat().st_size > 0:
                        if os.name == 'nt':
                            scratch.rename(destination)  # fails if already present on Windows
                        else:
                            os.link(scratch, destination)
                        return result
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            # Avoid retrying a missing encoder, busy device or incompatible driver on each pass.
            _retry_after[str(command[0])] = time.monotonic() + 60
    return run(command, **kwargs)


def run_finish(command, *, width=0, height=0, seconds=0, **kwargs):
    return _encode(subprocess.run, command, width, height, seconds, **kwargs)


class _Session:
    def __init__(self, run, report, pool):
        self.original = run
        self.report = report
        self.pool = pool
        self.pending = deque()
        self.width = self.height = self.frames = 0

    def _complete_one(self):
        future, message = self.pending.popleft()
        future.result()
        if message:
            self.report(*message)

    def progress(self, *message):
        # The renderer emits one update immediately after each cut. Report only
        # completed files, in timeline order, even if the second process finishes first.
        if self.pending:
            self.pending[-1][1] = message
            if len(self.pending) == 2:
                self._complete_one()
        else:
            self.report(*message)

    def run(self, command, **kwargs):
        name = Path(command[-1]).name
        if name.startswith('cut-') and name.endswith('.mp4') and '-frames:v' in command:
            self.frames += int(command[command.index('-frames:v') + 1])
            # All cuts keep the same x264 settings for stream-copy concatenation.
            if self.pool:
                self.pending.append([self.pool.submit(self.original, command, **kwargs), None])
                return
        while self.pending:
            self._complete_one()
        if name in ('visual.mp4', 'promo-final.mp4'):
            return _encode(self.original, command, self.width, self.height, self.frames / 30, **kwargs)
        return self.original(command, **kwargs)


def _bind(function, scope):
    local = FunctionType(function.__code__, scope, function.__name__, function.__defaults__, function.__closure__)
    local.__kwdefaults__ = function.__kwdefaults__
    return local


def compose(renderer, folder, mode, speaker, clips, specs, narration, music, intro_seconds,
            intro_text, outro_text, ratio, music_volume, facts, ffmpeg, ffprobe, progress, **kwargs):
    args = (folder, mode, speaker, clips, specs, narration, music, intro_seconds, intro_text,
            outro_text, ratio, music_volume, facts, ffmpeg, ffprobe)
    if mode != 'footage' or not _enabled() or not isinstance(renderer.compose, FunctionType):
        return renderer.compose(*args, progress, **kwargs)
    parallel = isinstance(specs, list) and len(specs) > 1 and _parallel_ok() and _parallel_slot.acquire(False)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            session = _Session(renderer.merchant.run, progress, pool if parallel else None)

            def size_for(*values):
                session.width, session.height = renderer.size_for(*values)
                return session.width, session.height

            # The renderer uses merchant.run in both functions. Bind private
            # copies for this request only, leaving the shared module and other jobs alone.
            scope = dict(vars(renderer), merchant=session, size_for=size_for)
            scope['join_pictures'] = _bind(renderer.join_pictures, scope)
            return _bind(renderer.compose, scope)(*args, session.progress, **kwargs)
    finally:
        if parallel:
            _parallel_slot.release()
