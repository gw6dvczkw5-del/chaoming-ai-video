"""Check photo-talk footage for subtitles before making it available as a finished video."""

from difflib import SequenceMatcher
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock


_ocr = None
_ocr_lock = Lock()


def _words(text):
    return re.sub(r'[^\w]', '', text.casefold()).replace('_', '')


def inspect(path, dialogue, ffmpeg, ffprobe):
    """Remove separately stored subtitle tracks and sample pixels for likely spoken captions."""
    if not ffmpeg or not ffprobe:
        return 'unchecked'
    source = str(path)
    video_input = [ffmpeg, '-v', 'error', '-nostdin', '-protocol_whitelist', 'file,pipe', '-i', source]
    execution = {'capture_output': True, 'check': True, 'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)}
    with TemporaryDirectory(prefix='h3-caption-check-', dir=path.parent) as temp:
        try:
            tracks = subprocess.run([
                ffprobe, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-select_streams', 's',
                '-show_entries', 'stream=index', '-of', 'csv=p=0', source,
            ], timeout=15, **execution)
            if tracks.stdout.strip():
                clean = Path(temp) / 'picture-and-sound.mp4'
                subprocess.run(video_input + ['-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy',
                                              '-movflags', '+faststart', str(clean)],
                               timeout=30, **execution)
                clean.replace(path)
            subprocess.run(video_input + [
                '-map', '0:v:0', '-an', '-sn', '-dn', '-vf', 'fps=2:start_time=0,scale=672:-2',
                '-frames:v', '60', '-c:v', 'mjpeg', '-q:v', '3', '-threads', '1', str(Path(temp) / '%03d.jpg'),
            ], timeout=40, **execution)
            frames = sorted(Path(temp).glob('*.jpg'))
            return _scan(frames, _words(dialogue)) if frames else 'unchecked'
        except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return 'unchecked'


def _scan(frames, dialogue):
    from rapidocr_onnxruntime import RapidOCR
    from PIL import Image
    import numpy as np

    global _ocr
    occurrences = {}
    with _ocr_lock:
        if _ocr is None:
            _ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        for frame in frames:
            with Image.open(frame) as image:
                width, height = image.size
                band = image.crop((0, int(height * .46), width, int(height * .97)))
                lines, _ = _ocr(np.array(band.convert('RGB'))[:, :, ::-1].copy(), use_cls=False)
            matched = set()
            for corners, text, confidence in lines or ():
                key = _words(text)
                if confidence < .76 or len(key) < 5:
                    continue
                xs = [x for x, _ in corners]
                if not (.34 * width <= (min(xs) + max(xs)) / 2 <= .66 * width):
                    continue
                # A centered line that repeats the dialogue is stronger evidence than text on signs.
                run = SequenceMatcher(None, key, dialogue, autojunk=False).find_longest_match()
                if run.size >= 5 and run.size / len(key) >= .75:
                    matched.add(dialogue[run.b:run.b + run.size])
            for phrase in matched:
                occurrences[phrase] = occurrences.get(phrase, 0) + 1
            if (sum(count >= 2 for count in occurrences.values()) >= 2
                    or any(len(text) >= 8 and count >= 3 for text, count in occurrences.items())):
                return 'detected'
    return 'clear'
