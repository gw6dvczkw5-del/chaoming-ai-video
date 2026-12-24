"""Local-only HTTP application for the Chaoming merchant video workbench."""
import hashlib, json, mimetypes, os, re, shutil, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from email.message import Message

CODE_ROOT = Path(__file__).resolve().parent
STATIC = CODE_ROOT / 'static'
ROOT = Path(os.environ.get('MERCHANT_APP_DATA') or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'ChaomingAI'/'VideoOpen'/'data').expanduser().resolve()
if ROOT.is_relative_to(CODE_ROOT.parent):
    raise RuntimeError('请把 MERCHANT_APP_DATA 设置在源码目录之外。')
os.environ['MERCHANT_APP_DATA'] = str(ROOT)
UPLOADS, RESULTS, VOICES, IMAGES, LOG_DIR = [ROOT / name for name in ('uploads','results','voices','images','logs')]
for folder in (UPLOADS, RESULTS, VOICES, IMAGES, LOG_DIR):
    folder.mkdir(parents=True, exist_ok=True)
JOBS = {}
PORT = int(os.environ.get('PORT') or 8836)
HOST, LOCAL_ONLY = '127.0.0.1', True


def external_allowed(path):
    return False


def is_writing_brief(prompt):
    labels = re.findall(r"(?:^|\n)\s*(?:主题|受众|目标时长|重点或行动目标)[：:]", prompt)
    return len(labels) >= 2 and bool(re.search(r"请帮我.*(?:写|润色|压缩).*口播", prompt))


def split_photo_speech(prompt):
    # Both versions of the maker form wrap optional delivery notes separately.
    prefix = re.match(r"^口播台词(?:（人物只说以下文字）)?[：:]\s*", prompt)
    if not prefix:
        return prompt.strip(), ""
    parts = re.split(r"\n\s*表达要求(?:（只控制说话方式，不读出）)?[：:]\s*", prompt[prefix.end():], maxsplit=1)
    return parts[0].strip(), parts[1].strip() if len(parts) == 2 else ""


def photo_scene_plan(app, photo, motion_notes, speech_notes, *, walk=False):
    import photo_motion
    # Common camera notes already have a literal translation and need no model output.
    notes = {}
    if walk:
        notes["walk"] = True
    if motion_notes and motion_notes not in PHOTO_NOTE_TRANSLATIONS:
        notes["motion_notes"] = motion_notes
    if speech_notes and speech_notes not in PHOTO_NOTE_TRANSLATIONS:
        notes["speech_notes"] = speech_notes
    return photo_motion.plan_for(app, photo, **notes)


PHOTO_NOTE_TRANSLATIONS = {"像户外真实拍摄": "Keep the appearance of an outdoor location recording."}


def video_payload(prompt, photo_id, voice_id, duration, resolution="768P", ratio="adaptive", performance="natural", background_motion="still", motion_notes="", scene_direction="", speech_direction="", continuation_photo_id=None, walk_route=None, face_reference_id=None):
    """Compile one continuous H3 shot. Number pictures and audio within their own media types."""
    line, delivery = split_photo_speech(prompt)
    delivery = speech_direction or PHOTO_NOTE_TRANSLATIONS.get(delivery, delivery)
    # A typed literal cannot terminate the dialogue field or introduce a reference tag.
    line = line.replace("<", "＜").replace(">", "＞")
    gaze = ("At a thought break the speaker briefly glances aside, then meets the lens again."
            if performance in {"natural", "lively"} else "The speaker looks mostly into the lens, with restrained head movement.")
    voice_reference = "preserve vocal timbre and conversational cadence for the new words."
    if performance == "lively":
        voice_reference = "match this speaker's timbre and accent. Set the tempo and inflection from the new line."
        delivery_style = ("Speak to one listener with bright, conversational energy. Start on the first beat, join words "
                          "in quick thought groups, lean on one meaningful word in each phrase and let the rest flow. "
                          "Take short breaths at sense breaks. Keep names distinct and soften the landing of the last word.")
        if "？" in line or "?" in line:
            delivery_style += " Let the question sound genuinely curious; pick up the answer promptly."
    else:
        delivery_style = "Let phrasing follow the meaning of the line."
    from photo_story import delivery_guide
    delivery_style += delivery_guide(line, performance)
    original_definition = "<Picture 1> identifies the original speaker, wardrobe and real location."
    framing = ("Use an eye-level upper-body shot from the very first frame. Include the whole head with a little "
               "headroom and both shoulders. Frame down to the chest, or at most the waist. Keep face size steady "
               "through the last word. A wider reference photo supplies details outside the finished shot.")
    if continuation_photo_id:
        retained_setting = ("<Picture 1> ([Shot 1]): partially_preserved - identity of the location, wardrobe and visible landmarks.\n"
                            "<Picture 2> ([Shot 1]): opening continuity reference - match gaze, posture, lighting, "
                            "landmark geometry and current positions of living subjects; keep the scene moving.")
        continuation = ("<Picture 2> shows the final visible frame of the immediately preceding take of the same speaker.\n")
        framing += (" Continue the previous upper-body composition and eye line from <Picture 2>. "
                    "Start the next phrase on the same breath and carry the shoulder motion across the cut.")
    else:
        retained_setting = ("<Picture 1> ([Shot 1]): partially_preserved - the speaker, clothing, lighting and real "
                            "setting visible behind the shoulders. Keep recognizable surroundings within this crop.")
        continuation = ""
    face_reference = ""
    if face_reference_id is not None:
        picture = "<Picture 3>" if continuation_photo_id else "<Picture 2>"
        face_reference = (
            f"{picture} is a smile reference of the same <Subject 1>. "
            "When teeth become visible during speech, match their real shape, spacing, alignment, "
            "visible gaps and color across the take. Use this reference for the mouth and teeth only. "
            "Keep the original framing, clothes and setting; let the lips and jaw follow the spoken words.\n"
        )
    motion = (scene_direction if background_motion in {"auto", "subtle"} else
              "The surroundings stay quiet; only the speaker moves naturally.")
    body_action = "The speaker breathes, blinks irregularly and shifts weight slightly."
    landmarks = "Fixed landmarks stay registered to the same frame; preserve their geometry."
    if walk_route is not None:
        from photo_motion import WALK_ROUTES
        path_direction = WALK_ROUTES[walk_route]
        body_action = (f"From the first spoken phrase, have <Subject 1> {path_direction}. "
                       "The camera travels at the speaker's pace and stays the same distance from their face, "
                       "with a steady focal length. Let the shoulders shift gently with the stride and the arms move "
                       "loosely within the crop. Let scenery pass behind the shoulders as the speaker keeps talking.")
        landmarks = ("As the speaker passes visible landmarks, nearby objects travel across the frame faster than distant ones. "
                     "Keep the original scene geometry and the walking surface intact.")
    note = PHOTO_NOTE_TRANSLATIONS.get(motion_notes, motion_notes)
    if note and background_motion != "still":
        motion += " For visible elements this preference overrides the suggested direction or speed: " + note
    delivery = (" Delivery direction: " + delivery + ".") if delivery else ""
    clean_picture = ("Clean camera image throughout: no subtitles, captions, karaoke text, titles, "
                     "lower thirds, or other text overlays in any frame. Preserve existing physical signage. "
                     "Disregard any superimposed text in a reference image.")
    instructions = (
        clean_picture + "\n\n"
        "subject_definitions:\n"
        f"{original_definition}\n"
        "<Subject 1> is the principal speaker in <Picture 1>, in the original clothes and accessories.\n"
        + continuation + face_reference + "<Audio 1> provides the voice timbre of <Subject 1> (S1).\n\n"
        "summary:\n[reference generation + audio reference] A single continuous on-location address to camera. "
        "Use the pictured setting and the recorded speaker's voice for the new line.\n\n"
        "retention_analysis:\n"
        "<Subject 1> ([Shot 1]): fully_preserved - facial identity, age, hair, eyewear if present, clothing and proportions.\n"
        f"{retained_setting}\n"
        f"<Audio 1>: reference - {voice_reference}\n\n"
        "detailed_description:\n"
        f"[Shot 1] One uninterrupted {duration}-second take. {framing} "
        f"Keep realistic light, shadows, skin texture and eye reflections. {body_action} {gaze} {motion} {landmarks} "
        "<Subject 1> (S1) speaks naturally in Mandarin, using the voice from <Audio 1>, lips matching the words."
        + " " + delivery_style + delivery + " Speak this exact line as audio only: <d>[Chinese] " + line + "</d>. "
        "Keep the picture clean through the final frame and never write any of the spoken words on screen.\n\n"
        "overall_soundscape:\nClear foreground speech and quiet, continuous location ambience.\n\n"
        "non_diegetic_music:\nN/A"
    )
    content = [
        {"type": "text", "text": instructions},
        {"type": "image_url", "image_url": {"url": f"mm_file://{photo_id}"}, "role": "reference_image"},
    ]
    if continuation_photo_id:
        content.append({"type": "image_url", "image_url": {"url": f"mm_file://{continuation_photo_id}"}, "role": "reference_image"})
    if face_reference_id is not None:
        content.append({"type": "image_url", "image_url": {"url": f"mm_file://{face_reference_id}"}, "role": "reference_image"})
    content.append({"type": "audio_url", "audio_url": {"url": f"mm_file://{voice_id}"}, "role": "reference_audio"})
    # The Metaso v2 API spells this resolution with a lowercase p.
    wire_resolution = "1080p" if resolution == "1080P" else resolution
    return {"model": "MiniMax-H3", "content": content, "resolution": wire_resolution, "ratio": ratio, "duration": duration}



# 录音库：麦克风录下的声音在本机留一份，下次直接复用，不必重录。
VOICE_INDEX = VOICES / "index.json"
VOICE_KEEP = 20
VOICE_EXTS = {".webm", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".aac", ".wav",
              ".mp3", ".flac", ".amr", ".wma", ".mov", ".mkv", ".m4v", ".avi"}
PLATFORMS = {
    "minimax": {
        "label": "MiniMax 官方",
        "upload": "https://api.minimaxi.com/v1/files/upload",
        "api": "https://api.minimaxi.com/v2",
        "key_hint": "sk-",
    },
    "metaso": {
        "label": "秘塔 metaso.cn",
        "upload": "https://metaso.cn/api/minimax/v1/files/upload",
        "api": "https://metaso.cn/api/minimax/v2",
        "key_hint": "mk-",
    },
}
DEFAULT_PLATFORM = "minimax"
# Metaso standard channel, CNY fen/second. The long rate applies to the whole take.
METASO_STANDARD_FEN_PER_SECOND = {"768P": 9, "1080P": 14, "1080P_long": 28, "2K": 15}


def validate_h3_shot(platform, resolution, duration):
    if resolution not in {"768P", "1080P", "2K"}:
        raise ValueError("照片口播画质无效。")
    if resolution == "1080P" and platform != "metaso":
        raise ValueError("1080P 单镜需要秘塔 H3。请在客户管理切换服务商，或选用当前服务的画质。")
    maximum = 30 if resolution == "1080P" else 15
    if type(duration) is not int or not 4 <= duration <= maximum:
        raise ValueError(f"{resolution} 单镜时长须为 4～{maximum} 秒整数。")



class H3RedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        source = urllib.parse.urlsplit(req.full_url)
        target = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if target.scheme != "https" or (source.scheme, source.netloc) != (target.scheme, target.netloc):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


H3_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), H3RedirectHandler())


KEY_HINT = "照片口播服务鉴权失败。请在客户管理检查服务配置。"
VIDEO_LIKE = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".flv"}
AUDIO_CONVERT = {".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".amr", ".wma"}
PHOTO_HARD_MAX = 5760
PHOTO_MAX_SIDE = 4096
PHOTO_MIN_SIDE = 256


import filecmp
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from email import policy
from email.parser import BytesHeaderParser
from pathlib import Path
from tempfile import NamedTemporaryFile


def platform_of(name):
    requested = str(name or '').strip().casefold()
    return PLATFORMS[requested if requested in PLATFORMS else DEFAULT_PLATFORM]


def _find_ffmpeg():
    """Use explicit overrides first, then a local installation."""
    def locate(*choices):
        for choice in choices:
            if choice:
                path = shutil.which(str(choice).strip().strip('"'))
                if path:
                    return str(Path(path).resolve())
        return ''

    encoder = locate(os.getenv('FFMPEG_PATH'), os.getenv('FFMPEG'), 'ffmpeg')
    if not encoder:
        try:
            import imageio_ffmpeg
            encoder = locate(imageio_ffmpeg.get_ffmpeg_exe())
        except (ImportError, OSError, RuntimeError):
            pass
    sibling = Path(encoder).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe') if encoder else None
    probe = locate(os.getenv('FFPROBE_PATH'), os.getenv('FFPROBE'), sibling, 'ffprobe')
    return dict(ffmpeg=encoder, ffprobe=probe)


_TOOLS = _find_ffmpeg()
FFMPEG, FFPROBE = _TOOLS['ffmpeg'], _TOOLS['ffprobe']


def parse_multipart(raw, boundary):
    """Parse only MIME headers as text. Keep file payloads byte-exact."""
    if isinstance(boundary, str):
        boundary = boundary.encode('utf-8')
    if not boundary or len(boundary) > 200 or b'\n' in boundary or b'\r' in boundary:
        return None, None
    marker = re.compile(rb'(?:\A|\r\n)--' + re.escape(boundary) + rb'(--)?[ \t]*(?:\r\n|\Z)')
    fields, uploads = {}, {}
    parser = BytesHeaderParser(policy=policy.default)
    start = None
    for end in marker.finditer(raw):
        if start is not None:
            split = raw.find(b'\r\n\r\n', start, min(end.start(), start + 65536))
            if split < 0:
                return None, None
            headers = parser.parsebytes(raw[start:split] + b'\r\n\r\n')
            if headers.get_content_disposition() != 'form-data':
                return None, None
            field = headers.get_param('name', header='content-disposition')
            if not field:
                return None, None
            data = raw[split + 4:end.start()]
            filename = headers.get_filename()
            if filename is None:
                fields[field] = data.decode('utf-8', errors='replace')
            else:
                uploads[field] = (filename, data)
        if end.group(1):
            return fields, uploads
        start = end.end()
    return None, None


def safe_name(value):
    leaf = str(value or '').replace('\\', '/').rsplit('/', 1)[-1]
    clean = re.sub(r'[^\w.-]+', '_', leaf).strip('.')
    if not clean:
        return 'file'
    if re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])', clean.split('.')[0], re.I):
        clean = '_' + clean
    ext = Path(clean).suffix
    if len(clean) > 80 and 0 < len(ext) < 20:
        return clean[:80-len(ext)] + ext
    return clean[:80].rstrip('.') or 'file'


_export_lock = threading.Lock()
_recording_lock = threading.RLock()
_job_state_lock = threading.RLock()


def export_dirs():
    configured = [p.strip() for p in os.getenv('VOICE_EXPORT_DIR', '').split(';')]
    return list(dict.fromkeys(Path(p) for p in configured if p)) or [ROOT / 'exports']


def export_video(src):
    """Save independent exports. Same-size, different videos get distinct names."""
    source = Path(src)
    try:
        if source.is_symlink() or not source.is_file() or not source.stat().st_size:
            return []
        prefix = time.strftime('口播-%Y%m%d-%H%M%S', time.localtime(source.stat().st_mtime))
    except OSError:
        return []
    written = []
    with _export_lock:
        for parent in export_dirs():
            try:
                parent.mkdir(parents=True, exist_ok=True)
                for version in range(1, 10001):
                    stem = prefix if version == 1 else f'{prefix}-{version}'
                    candidate = parent / (stem + source.suffix)
                    if candidate.is_symlink():
                        continue
                    if candidate.exists():
                        if not candidate.is_file() or not filecmp.cmp(source, candidate, shallow=False):
                            continue
                    else:
                        with source.open('rb') as original, candidate.open('xb') as copy:
                            shutil.copyfileobj(original, copy, length=1024 * 1024)
                    written.append(str(candidate))
                    break
            except OSError:
                continue
    return written


def sync_results_to_export():
    try:
        for result in RESULTS.glob('*.mp4'):
            export_video(result)
    except OSError:
        return


def set_job(job_id, **changes):
    with _job_state_lock:
        if job_id not in JOBS:
            JOBS[job_id] = {}
        current = JOBS[job_id]
        current.update(changes, updated_at=time.time())
        if job_id.startswith(('photo-', 'series-')):
            from h3_history import remember
            remember(sys.modules[__name__], job_id, current)


def _local_media_tool(command, *, timeout=30, check=False):
    return subprocess.run(command, capture_output=True, check=check, timeout=timeout,
                          stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace',
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _local_metadata(path):
    if FFPROBE:
        try:
            result = _local_media_tool([FFPROBE, '-v', 'error', '-protocol_whitelist', 'file',
                                        '-show_entries', 'format=duration:stream=codec_type,width,height,duration',
                                        '-of', 'json', str(path)], check=True)
            return json.loads(result.stdout)
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
    return {}


def _local_description(path):
    if FFMPEG:
        try:
            return _local_media_tool([FFMPEG, '-nostdin', '-hide_banner',
                                      '-protocol_whitelist', 'file', '-i', str(path)]).stderr
        except (OSError, subprocess.SubprocessError):
            pass
    return ''


def media_duration(path):
    data = _local_metadata(path)
    for item in [data.get('format', {}), *data.get('streams', [])]:
        try:
            value = float(item['duration'])
            if math.isfinite(value) and value > 0:
                return value
        except (KeyError, TypeError, ValueError):
            continue
    match = re.search(r'\bDuration:\s*([\d:]+\.\d+|[\d:]+)', _local_description(path))
    if match and match[1].count(':') == 2:
        try:
            return sum(float(unit) * multiplier for unit, multiplier in zip(match[1].split(':'), (3600, 60, 1)))
        except ValueError:
            pass
    return 0.0


def auto_trim_voice(path):
    source = Path(path)
    seconds = media_duration(source)
    convert = source.suffix.casefold() in (AUDIO_CONVERT | VIDEO_LIKE)
    if not FFMPEG and convert:
        raise RuntimeError('此音频格式需要 FFmpeg，请设置 FFMPEG_PATH。')
    if not FFMPEG or (not convert and seconds <= 15.5):
        return source, False, seconds
    out = source.with_name(f'voice-reference-{uuid.uuid4().hex}.mp3')
    try:
        _local_media_tool([FFMPEG, '-n', '-nostdin', '-v', 'error', '-protocol_whitelist', 'file',
                           '-i', str(source), '-map', '0:a:0', '-vn', '-t', '15', '-q:a', '2',
                           '-c:a', 'libmp3lame', str(out)], timeout=120, check=True)
        if not out.stat().st_size:
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError('无法提取参考音轨，请确认素材含有可播放的人声。') from None
    length = media_duration(out) or min(seconds, 15.0)
    clipped = seconds > 15.5 if seconds else length >= 14.9
    return out, clipped, length


def probe_image_size(path):
    for stream in _local_metadata(path).get('streams', []):
        if stream.get('width') and stream.get('height'):
            return int(stream['width']), int(stream['height'])
    match = re.search(r'\bVideo:[^\n]*?\b(\d{1,6})x(\d{1,6})\b', _local_description(path))
    return tuple(map(int, match.groups())) if match else (0, 0)


def fit_photo(path, output_dir=None):
    """Read camera orientation once and preserve the submitted file."""
    from PIL import Image, ImageOps
    from photo_motion import open_h3_photo

    photo = Path(path)
    destination = Path(output_dir) if output_dir else photo.parent
    destination.mkdir(parents=True, exist_ok=True)
    if photo.suffix.casefold() in ('.heic', '.heif'):
        from photo_upload import convert_heic_photo
        converted = convert_heic_photo(photo.name, photo.read_bytes())[1]
        photo = destination / f'heic-{uuid.uuid4().hex}.jpg'
        with photo.open('xb') as stream:
            stream.write(converted)

    with open_h3_photo(photo) as image:
        mpo = image.format == 'MPO'
        angle = image.getexif().get(274)
        small, large = sorted(image.size)
        resize = small < PHOTO_MIN_SIDE or large > PHOTO_HARD_MAX
        if not resize and not mpo and angle not in range(2, 9):
            return photo, ''
        pixels = ImageOps.exif_transpose(image)
        if resize:
            lower = PHOTO_MIN_SIDE / small
            upper = PHOTO_HARD_MAX / large
            factor = max(lower, PHOTO_MAX_SIDE / large) if lower <= upper else PHOTO_MAX_SIDE / large
            if large <= PHOTO_HARD_MAX and lower <= upper:
                factor = lower
            size = tuple(max(1, round(d * factor)) for d in pixels.size)
            pixels = pixels.resize(size, Image.Resampling.LANCZOS)
        fmt = 'JPEG' if mpo else image.format
        if fmt == 'JPEG' and pixels.mode not in ('L', 'RGB', 'CMYK'):
            pixels = pixels.convert('RGB')
        options = {'quality': 94} if fmt in ('JPEG', 'WEBP') else {}
        if image.info.get('icc_profile'):
            options['icc_profile'] = image.info['icc_profile']
        pixels.info.clear()
        suffix = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}[fmt]
        result = destination / f'h3fit-{uuid.uuid4().hex}{suffix}'
        with result.open('xb') as stream:
            pixels.save(stream, format=fmt, **options)
        dimensions = f'{pixels.width}x{pixels.height}'
        if min(pixels.size) < PHOTO_MIN_SIDE or max(pixels.size) > PHOTO_HARD_MAX:
            return result, f'（调整到 {dimensions} 后仍超出 H3 尺寸要求，请换一张常规比例的照片。）'
        action = '已自动缩放' if resize else ('已提取主图' if mpo else '已校正照片方向')
        return result, f'（{action}，{dimensions}）'


def _voice_filename(name):
    """Only allow addresses within this application's recording library."""
    return (isinstance(name, str) and name.startswith('voice-') and
            not re.search(r'[\\/:@\x00-\x1f]', name) and
            Path(name).suffix.casefold() in VOICE_EXTS)


def voice_index_read():
    with _recording_lock:
        try:
            if VOICE_INDEX.is_symlink():
                return []
            with VOICE_INDEX.open(encoding='utf-8-sig') as stream:
                rows = json.load(stream)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict) and _voice_filename(row.get('name'))]
        except (OSError, ValueError):
            pass
    return []


def _commit_voice_rows(rows):
    """Never expose a partially written index to readers."""
    pending = None
    try:
        VOICE_INDEX.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', dir=VOICE_INDEX.parent, prefix='.recordings-',
                               delete=False, encoding='utf-8') as temp:
            pending = Path(temp.name)
            json.dump(rows, temp, ensure_ascii=False, allow_nan=False)
            temp.flush()
            os.fsync(temp.fileno())
        pending.replace(VOICE_INDEX)
        return True
    except (OSError, TypeError, ValueError):
        if pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def voice_index_write(items):
    with _recording_lock:
        _commit_voice_rows(items)


def voice_save(filename, blob, duration):
    if not blob:
        return None
    try:
        seconds = float(duration)
        if not math.isfinite(seconds) or seconds < 0:
            seconds = 0.
    except (ValueError, TypeError, OverflowError):
        seconds = 0.
    suffix = Path(safe_name(filename)).suffix.casefold()
    stamp = time.strftime('%Y%m%d-%H%M%S')
    detail = f'-{seconds:.1f}s' if seconds else ''
    name = f'voice-{stamp}{detail}-{uuid.uuid4().hex[:8]}'
    name += suffix if suffix in VOICE_EXTS else '.webm'
    with _recording_lock:
        try:
            VOICES.mkdir(exist_ok=True, parents=True)
            with (VOICES / name).open('xb') as recording:
                recording.write(blob)
        except OSError:
            return None
        row = dict(name=name, size=len(blob), duration=round(seconds, 1),
                   created=time.time(), url=f'/voices/{name}')
        updated = [row, *voice_index_read()]
        if not _commit_voice_rows(updated[:VOICE_KEEP]):
            return None
        # Only retire previously indexed microphone recordings after committing.
        for expired in updated[VOICE_KEEP:]:
            old = VOICES / expired['name']
            try:
                if not old.is_symlink() and old.is_file():
                    old.unlink()
            except OSError:
                continue
        return row


def voice_delete(name):
    if not _voice_filename(name):
        return False
    with _recording_lock:
        before = voice_index_read()
        retained = [item for item in before if item['name'] != name]
        if len(before) == len(retained):
            return False
        file = VOICES / name
        try:
            if file.is_symlink():
                return False
            file.unlink(missing_ok=True)
        except OSError:
            return False
        return _commit_voice_rows(retained)



"""H3 adapter. Included in server.py so the billing guard can wrap request_json."""


def _h3_exchange(url, api_key, method, encoded, content_type, timeout):
    # Credentials are only valid for the endpoints configured by the application.
    allowed = any(url == config['upload'] or url.startswith(config['api'].rstrip('/') + '/')
                  for config in PLATFORMS.values())
    if not allowed or not url.startswith('https://'):
        return dict(error=True, code=400, message='invalid endpoint')
    if not api_key or '\n' in api_key or '\r' in api_key:
        return dict(error=True, code=401, message='missing credentials')
    limit = 4 * 1024 * 1024
    code = 0
    try:
        request = urllib.request.Request(url, method=method, data=encoded)
        request.add_header('Accept', 'application/json')
        request.add_header('Content-Type', content_type)
        request.add_header('Authorization', 'Bearer ' + api_key)
        with H3_HTTP.open(request, timeout=timeout) as stream:
            raw = stream.read(limit + 1)
        if len(raw) <= limit:
            response = json.loads(raw)
            if isinstance(response, (dict, list)):
                return response
    except urllib.error.HTTPError as error:
        code = error.code
        # Classify locally. The remote response may echo a signed URL or a prompt.
        try:
            detail = error.read(8192).decode('utf-8', 'replace')
            return dict(error=True, code=code, message=translate_remote_error(detail))
        except OSError:
            pass
        finally:
            error.close()
    except (OSError, ValueError, RecursionError):
        pass
    return dict(error=True, code=code, message='unconfirmed response')


def request_json(url, api_key, method='GET', payload=None):
    encoded = None
    if payload is not None:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return _h3_exchange(url, api_key, method, encoded, 'application/json', 90)


def upload_file(path, api_key, upload_url):
    source = Path(path)
    kind = mimetypes.guess_type(source.name)[0] or 'application/octet-stream'
    suffix = source.suffix.lower()
    if not re.fullmatch(r'\.[a-z0-9]{1,10}', suffix):
        suffix = '.bin'
    # Do not send the user's file name, path, or local project identifier.
    boundary = uuid.uuid4().hex
    body = bytearray()
    for part in (
        '--' + boundary,
        'Content-Disposition: form-data; name="purpose"',
        '',
        'video_generation_input',
        '--' + boundary,
        'Content-Disposition: form-data; name="file"; filename="input' + suffix + '"',
        'Content-Type: ' + kind,
        '',
    ):
        body.extend(part.encode('ascii') + b'\r\n')
    body.extend(source.read_bytes())
    body.extend(('\r\n--' + boundary + '--\r\n').encode('ascii'))
    return _h3_exchange(upload_url, api_key, 'POST', bytes(body),
                        'multipart/form-data; boundary=' + boundary, 240)


def _h3_fields(value):
    """Walk JSON in document order, including arrays of output records."""
    work = [('', value)]
    while work:
        name, item = work.pop()
        if isinstance(item, dict):
            work.extend(reversed(list(item.items())))
        elif isinstance(item, list):
            work.extend((name, child) for child in reversed(item))
        elif item is not None and not isinstance(item, bool):
            yield name, item


def _h3_identifier(value, names):
    if isinstance(value, dict):
        base = value.get('base_resp')
        if (value.get('error') or value.get('errCode') not in (0, '0', None, '')
                or isinstance(base, dict) and base.get('status_code') not in (0, '0', None, '')):
            return ''
    fallback = ''
    for name, raw in _h3_fields(value):
        if not isinstance(raw, (str, int)):
            continue
        candidate = str(raw).strip()
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,200}', candidate) or candidate in ('.', '..', '0'):
            continue
        if name in names:
            return candidate
        if name == 'id' and not fallback:
            fallback = candidate
    return fallback


def find_id(value):
    return _h3_identifier(value, {'file_id', 'fileId'})


def find_task(value):
    return _h3_identifier(value, {'task_id', 'taskId'})


def find_status(value):
    for name, item in _h3_fields(value):
        if name in ('state', 'status') and isinstance(item, str):
            state = item.strip().lower()
            if re.fullmatch(r'[a-z][a-z_-]{0,40}', state) and state != 'unknown':
                return state
    return 'unknown'


def find_url(value):
    fallback = ''
    for name, item in _h3_fields(value):
        if not isinstance(item, str) or not item.startswith('https://') or re.search(r'\s', item):
            continue
        try:
            link = urllib.parse.urlsplit(item)
        except ValueError:
            continue
        if not link.hostname or link.username is not None or link.password is not None:
            continue
        if name in ('video_url', 'videoUrl', 'download_url', 'downloadUrl', 'file_url'):
            return item
        if not fallback and ('.mp4' in item.lower() or 'video' in link.path.lower()):
            fallback = item
    return fallback


def translate_remote_error(message):
    """Only return local messages. Never echo untrusted provider data."""
    text = str(message or '')[:8192].casefold()
    if any(term in text for term in ('unauthorized', 'invalid api key', 'valid api key', 'authentication failed')):
        return KEY_HINT
    if 'image size' in text:
        return '照片尺寸不符合服务要求，请检查原图的宽度和高度。'
    if 'invalid audio' in text or 'ffprobe' in text:
        return '服务无法读取参考音频，请检查文件格式和音轨。'
    if 'duration' in text:
        return '请核对所选画质支持的时长，并按整数秒设置。'
    if 'insufficient' in text or 'balance' in text:
        return '请在服务商后台核对账户余额和可用额度。'
    if 'rate limit' in text:
        return '请求过于频繁，请先确认当前任务的状态。'
    return '请核对服务设置和服务商任务记录。'


def explain_api_error(resp):
    if isinstance(resp, dict):
        code = str(resp.get('code', ''))
        if code == '401':
            return KEY_HINT
        if code == '429':
            return translate_remote_error('rate limit')
        if code == '0' and resp.get('error'):
            return '未收到有效响应，请先核对服务商任务记录。'
        message = resp.get('message')
        if isinstance(message, str) and message in {
            KEY_HINT, *(translate_remote_error(label) for label in
                        ('image size', 'invalid audio', 'duration', 'balance', 'rate limit'))
        }:
            return message
    return translate_remote_error(resp)


def worker(job_id, key, prompt, photo, voice, duration,
           platform_name=DEFAULT_PLATFORM, resolution='768P', ratio='adaptive',
           performance='natural', background_motion='still', motion_notes='',
           export_result=True, scene_plan=None, continuation_photo=None,
           actor_motion='present', face_reference_photo=None,
           reference_scene=None, reference_cues=None):
    """Prepare the inputs and submit one shot. Only collect_h3 polls a receipt."""
    submitting = False

    def report(percent, message, **extra):
        set_job(job_id, progress=percent, message=message, **extra)

    def send_asset(source, label):
        result = upload_file(source, key, service['upload'])
        identifier = find_id(result)
        if not identifier:
            raise ValueError(label + '上传未成功。' + explain_api_error(result))
        return identifier

    def plan_motion():
        import photo_motion
        auto_route = actor_motion == 'auto' and background_motion != 'still'
        walk = actor_motion == 'walk'
        plan = scene_plan
        if plan is None and (walk or background_motion in ('auto', 'subtle')):
            report(4, '正在根据照片安排人物动作。', status='analyzing')
            options = {'walk': True} if auto_route or walk else {}
            speech_note = split_photo_speech(prompt)[1]
            plan = photo_scene_plan(sys.modules[__name__], photo, motion_notes, speech_note, **options)
        if plan is None:
            if walk:
                raise ValueError('请检查照片中是否有合适的行走路线。')
            return None, None
        if auto_route:
            walk = plan.get('walk_route') in photo_motion.WALK_ROUTES
            if not walk:
                visible = [dict(subject=obs['subject'], region=obs['region'])
                           for obs in plan.get('observations', ())]
                stationary = photo_motion.compile_plan(dict(observations=visible))
                plan = dict(plan, direction=stationary['direction'])
        if walk:
            photo_motion.walk_check(plan)
            return plan, plan['walk_route']
        return plan, None

    try:
        if platform_name not in ('metaso', 'minimax') or not key:
            raise ValueError('请先配置当前口播服务。')
        service = platform_of(platform_name)
        validate_h3_shot(platform_name, resolution, duration)
        if reference_scene is None:
            plan, route = plan_motion()
        else:
            from reference_lipsync import validate_scene
            validate_scene(reference_scene)
            if (resolution, ratio) != ('2K', '9:16'):
                raise ValueError('对口型镜头需要选择 2K 和 9:16 竖屏。')
            plan, route = None, None

        report(8, '正在检查人物照片。', status='uploading', scene_plan=plan)
        images = [
            ('main', photo, 8, '人物照片'),
            ('last', continuation_photo, 12, '上段末帧'),
            ('face', face_reference_photo, 13, '面部参考图'),
        ]
        image_ids = {}
        with TemporaryDirectory(prefix='h3-shot-') as scratch:
            for role, source, percent, label in images:
                if source is None and role != 'main':
                    continue
                fitted, note = fit_photo(source, scratch)
                report(percent, '正在上传' + label + '。' + (note or ''))
                image_ids[role] = send_asset(fitted, label)
        report(14, '正在核对声音素材时长。')
        sound, trimmed, length = auto_trim_voice(voice)
        if not length >= 2:
            raise ValueError('声音参考至少需要 2 秒。')
        report(18, '正在上传截取的前 15 秒参考声音。' if trimmed else '正在上传声音参考。')
        sound_id = send_asset(sound, '声音参考')
        if reference_scene is None:
            details = plan or {}
            payload = video_payload(
                prompt, image_ids['main'], sound_id, duration,
                resolution=resolution, ratio=ratio, performance=performance,
                background_motion=background_motion,
                motion_notes=details.get('motion_note_en') or motion_notes,
                scene_direction=details.get('direction', ''),
                speech_direction=details.get('speech_note_en', ''),
                continuation_photo_id=image_ids.get('last'),
                walk_route=route, face_reference_id=image_ids.get('face'))
        else:
            from reference_sync_prompt import timed_payload
            payload = timed_payload(image_ids['main'], sound_id, duration,
                                    reference_scene, reference_cues, bool(prompt.strip()))
        if platform_name == 'metaso':
            payload.update(fast_mode=False)

        report(28, '正在向服务商提交当前镜头。')
        # Customer jobs wrap request_json to check the confirmed quote before billing.
        # Never turn a missing receipt into a second POST.
        submitting = True
        response = request_json(service['api'].rstrip('/') + '/video_generation', key, 'POST', payload)
        receipt = find_task(response)
        if not receipt:
            data = response if isinstance(response, dict) else {}
            status = str(data.get('code') or '')
            base = data.get('base_resp')
            rejected = (status.isdigit() and 400 <= int(status) < 500 and status != '408')
            rejected |= (isinstance(base, dict) and base.get('status_code') not in (0, '0', None, ''))
            rejected |= data.get('errCode') not in (0, '0', None, '')
            if rejected:
                report(0, explain_api_error(data), status='failed')
            else:
                set_job(job_id, status='interrupted', message='尚未确认服务商是否接单。请先核对原任务，避免重复扣费。')
            return
        report(35, '已收到任务号，正在查询进度。', status='queued', task_id=receipt)
        collect_h3(job_id, key, prompt, platform_name, receipt, export_result)
    except Exception as exc:
        if submitting:
            set_job(job_id, status='interrupted', message='提交或查询中断。请核对原任务和回执，暂勿再次提交。')
            return
        message = '未能准备镜头，请检查本机素材和当前服务设置。'
        if isinstance(exc, ValueError):
            hint = str(exc).replace(key, '') if key else str(exc)
            if hint and not re.search(r'[/\\]|https?:|bearer|[a-z0-9_-]{30}', hint, re.I):
                message = hint[:240]
        report(0, message, status='failed')


def result_request(url,key,api_base):
    target=urllib.parse.urlparse(url)
    provider=urllib.parse.urlparse(api_base)
    if target.scheme!='https' or not target.hostname or target.username or target.password:
        raise ValueError('成片下载地址无效，请核对云端任务结果。')
    headers={"Authorization":f"Bearer {key}"} if target.netloc==provider.netloc else {}
    return urllib.request.Request(url,headers=headers)


class ResultRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        target=urllib.parse.urlparse(newurl)
        if target.scheme!='https' or not target.hostname or target.username or target.password:
            raise ValueError('成片重定向地址无效。')
        redirect=super().redirect_request(req,fp,code,msg,headers,newurl)
        if redirect and target.netloc!=urllib.parse.urlparse(req.full_url).netloc:
            redirect.remove_header('Authorization')
        return redirect


def collect_h3(job_id, key, prompt, platform_name, task_id, export_result):
    """Reconnect to an existing receipt. This function never uploads or creates a task."""
    api_base = platform_of(platform_name)["api"]
    definitive_failure = False
    try:
        started = time.time()
        while time.time() - started < 1800:
            time.sleep(8)
            result = request_json(api_base + "/query/video_generation/" + urllib.parse.quote(task_id), key)
            status = find_status(result)
            if status == "unknown" and job_id.startswith(("series-", "photo-")):
                raise RuntimeError("云端状态未知，保留原任务编号。")
            if status in {"completed", "success", "succeeded", "done"}:
                url = find_url(result)
                if not url: raise RuntimeError("任务已完成，但未找到视频地址")
                set_job(job_id, status="downloading", progress=92, message="生成完成，正在下载视频…")
                req = result_request(url,key,api_base)
                downloader=urllib.request.build_opener(urllib.request.ProxyHandler({}),ResultRedirect())
                with downloader.open(req, timeout=180) as response:
                    out = RESULTS / f"{job_id}.mp4"; out.write_bytes(response.read())
                import photo_caption_check
                set_job(job_id, progress=96, message="正在本机检查画面里有没有字幕…")
                caption_check = photo_caption_check.inspect(out, split_photo_speech(prompt)[0], FFMPEG, FFPROBE)
                if caption_check == "detected":
                    review = out.with_name(out.stem + "-subtitle-review.mp4")
                    out.replace(review)
                    set_job(job_id, status="failed", progress=100, caption_check=caption_check,
                            review_url=f"/results/{review.name}",
                            message="云端回片疑似自带字幕。可下载云原片核对，工作台未将它作为无字幕成片导出。")
                    print(f"[{time.strftime('%H:%M:%S')}] job {job_id} requires subtitle review", flush=True)
                    return
                saved = export_video(out) if export_result else []
                message = (f"视频已完成，成片已保存到 {saved[0]}" if saved
                           else "片段已完成，正在准备后续镜头。" if not export_result
                           else "视频已完成。另存到目标文件夹失败，可用下方按钮手动下载")
                if caption_check == "unchecked" and export_result:
                    message += "。本机未能完成字幕检查，请先播放核对画面。"
                set_job(job_id, status="completed", progress=100, message=message,
                        caption_check=caption_check,
                        preview_url=f"/results/{out.name}", download_url=f"/results/{out.name}",
                        saved_path=saved[0] if saved else "")
                print(f"[{time.strftime('%H:%M:%S')}] job {job_id} completed", flush=True)
                return
            if status in {"failed", "error", "canceled", "cancelled"}:
                definitive_failure = True
                raise RuntimeError("H3 任务失败：" + explain_api_error(result))
            set_job(job_id, status=status, progress=min(90, JOBS[job_id].get("progress", 35) + 3), message=f"H3 生成中：{status}")
        raise RuntimeError("等待超过 30 分钟，任务仍未完成")
    except Exception as exc:
        if not definitive_failure and job_id.startswith(("series-", "photo-")):
            set_job(job_id, status="interrupted", message="已收到云端任务号。查询或下载暂时中断，请继续查询原任务。")
            return
        message = str(exc).replace(key, "[已隐藏]") if key else str(exc)
        print("视频任务失败，请在工作台中查看状态。", flush=True)
        set_job(job_id, status="failed", progress=0, message=message)


class ThreadingHTTPServer(_ThreadingHTTPServer):
    # A cold editor opens multiple parallel script, stylesheet and media connections.
    # Accommodate the browser burst without changing job concurrency.
    request_queue_size = 64


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # URLs can carry private download and recovery identifiers.
        return

    def _local_request(self):
        if not self.is_local():
            self.send_data(403, dict(ok=False, message="仅允许本机请求。"))
            return False
        if urllib.parse.urlsplit(self.path).path.startswith(('/c/', '/api/c/', '/share-files/', '/api/share/')):
            self.send_data(410, dict(ok=False, message="开源版仅支持本机使用。"))
            return False
        if not self.operator_origin_allowed():
            return False
        import open_runtime
        return open_runtime.allow(sys.modules[__name__], self)

    def send_data(self, status, data, content_type="application/json; charset=utf-8",
                  cache=0, download="", extra_headers=None):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (extra_headers or {}).items():
                for item in (value if isinstance(value, (list, tuple)) else [value]):
                    self.send_header(key, item)
            if cache > 0:
                # 缩略图这类不变资源允许缓存，手机端翻模板才不卡
                self.send_header("Cache-Control", f"public, max-age={int(cache)}")
            else:
                self.send_header("Cache-Control", "no-store")
            if download:
                name = urllib.parse.quote(download)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{name}")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 手机端切后台、锁屏会直接断连，属正常现象，不刷栈
            self.close_connection = True

    def serve(self, path, cache=0, download=""):
        if not path.exists() or not path.is_file():
            return self.send_data(404, {"ok": False, "message": "文件不存在"})
        if not cache and path.suffix.lower() in {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".m4a", ".mp3", ".wav", ".zip"}:
            import customers
            try:
                # A filename on an inline response overrides the workbench's
                # download attribute. Keep preview and project URLs unchanged.
                name = download or path.name
                if not download and self.is_local() and path.suffix.lower() in {'.mp4','.mov','.mkv','.m4v','.webm','.zip'}:
                    name = None
                return customers.send_asset(self, path, name, download=bool(download))
            except customers.Error as exc:
                headers = {"Content-Range": f"bytes */{path.stat().st_size}"} if exc.status == 416 else {}
                return self.send_data(exc.status, {"ok": False, "message": str(exc)}, extra_headers=headers)
        return self.send_data(200, path.read_bytes(),
                              mimetypes.guess_type(str(path))[0] or "application/octet-stream",
                              cache=cache, download=download)

    def is_local(self):
        ip = (self.client_address or ("",))[0]
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost")

    def operator_origin_allowed(self):
        import customers
        try:
            customers.safe_origin(self)
        except customers.Error as error:
            self.send_data(error.status, {"ok": False, "message": str(error)})
            return False
        return True

    def handle_creator(self, path, payload=None):
        promo_library = path == "/api/creator/promo-library" or path.startswith("/api/creator/promo-library/")
        library = path == "/api/creator/library" or path.startswith("/api/creator/library/")
        if (promo_library or library or path == "/api/creator/promo-narration") and not self.operator_origin_allowed():
            return
        app = sys.modules[__name__]
        if promo_library:
            import promo_library as shops
            return shops.handle_operator(app, self, path, payload)
        try:
            import creator
        except ModuleNotFoundError as exc:
            if exc.name != "PIL":
                raise
            return self.send_data(503, {"ok": False, "message": "工作台缺少图像处理组件 Pillow，请修复安装后重试。"})
        return creator.handle(app, self, path, payload)

    def do_GET(self):
        if not self._local_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        q = {k: (v[0] if v else "") for k, v in query.items()}
        if path == "/customer/studio" or path.startswith("/customer/studio/"):
            import customer_studio
            return customer_studio.handle(sys.modules[__name__], self, path, q)
        import customers
        import music_catalog
        operator_music_list = path == "/api/music-presets" and q.get("scope") == "operator"
        if (path == "/api/music-presets" or path == music_catalog.URL_PREFIX + "catalog.json") and not operator_music_list:
            try:
                return self.send_data(200, music_catalog.list_presets())
            except ValueError as exc:
                return self.send_data(503, {"ok": False, "message": str(exc)})
        if path.startswith(music_catalog.URL_PREFIX):
            name = path[len(music_catalog.URL_PREFIX):]
            if not name.endswith(".mp3"):
                return self.send_data(404, {"ok": False, "message": "曲目不存在。"})
            try:
                audio = music_catalog.resolve_preset(name[:-4], public_only=True)
                return customers.send_asset(self, audio, audio.name)
            except ValueError as exc:
                return self.send_data(404, {"ok": False, "message": str(exc)})
            except customers.Error as exc:
                return self.send_data(exc.status, {"ok": False, "message": str(exc)})
        if customers.is_route(path):
            return customers.handle(sys.modules[__name__], self, path, q)
        if customers.cookie(self) and path not in {"/favicon.ico", "/api/health"}:
            return customers.block_legacy(self, path)
        if not self.is_local() and not external_allowed(path):
            return self.send_data(403, {"ok": False, "message": "这个地址只对本机开放"})
        if self.is_local() and path.startswith(("/api/creator/library/media/", "/results/lipsync-", "/uploads/customer-")):
            import projects
            moved = projects.retired_avatar_links(sys.modules[__name__]).get("media", {}).get(path)
            if moved:
                self.send_response(307)
                self.send_header("Location", "http://127.0.0.1:8827/media/" + moved)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        if path == "/api/creator/promo-director/mix-track":
            import promo_levels
            return promo_levels.operator_http(sys.modules[__name__], self, 'mix-track', q)
        if path in {"/api/creator/reference-guide", "/api/creator/reference-guide/media"}:
            import promo_reference
            return promo_reference.shop_guide(sys.modules[__name__], self, q)
        if operator_music_list or path.startswith(music_catalog.OPERATOR_URL_PREFIX):
            if not self.operator_origin_allowed():
                return
            try:
                catalog = music_catalog.list_presets(include_operator=True)
                if operator_music_list:
                    return self.send_data(200, catalog)
                track = next((row for row in catalog["tracks"] if row["preview_url"] == path), None)
                if track is None:
                    return self.send_data(404, {"ok": False, "message": "曲目不存在。"})
                return self.serve(music_catalog.resolve_preset(track["id"]))
            except ValueError as exc:
                return self.send_data(503, {"ok": False, "message": str(exc)})
        if path == "/favicon.ico":
            return self.send_data(204, b"", "image/x-icon", cache=86400)
        if path == "/api/h3/capabilities":
            settings = customers.store_for(sys.modules[__name__]).settings()
            provider = settings.get("provider")
            configured = bool(settings.get("key_configured"))
            return self.send_data(200, {"ok": True, "provider": provider, "configured": configured,
                                        "single_1080p": configured and provider == "metaso",
                                        "metaso_standard_fen_per_second": METASO_STANDARD_FEN_PER_SECOND if provider == "metaso" else {}})
        if path == "/api/health":
            import assistant_chat
            current_store=customers.store_for(sys.modules[__name__])
            customer_active=current_store.active_count()
            assistant_active=assistant_chat.active_count(current_store)
            return self.send_data(200, {"ok": True, "version": "1.1.0", "edition": "chaoming-video-open", "host": HOST,
                                        "customer_api":customers.API_VERSION,"customer_active_jobs":customer_active,
                                        "assistant_active_jobs":assistant_active,
                                        "active_jobs": customer_active+assistant_active+sum(j.get("status") not in {"completed", "failed", "unknown", "canceled", "interrupted"} for j in JOBS.values())})
        if path == "/api/projects" or path.startswith("/api/projects/"):
            import projects
            return projects.handle_get(self, sys.modules[__name__], path)
        if path in ("/", "/create"): return self.serve(STATIC / "creator.html")
        if path == "/classic": return self.serve(STATIC / "index.html")
        if path.startswith("/api/promo-script/"):
            import promo_script
            return promo_script.handle(sys.modules[__name__], self, path)
        if path.startswith("/api/natural-voice/"):
            import natural_voice
            return natural_voice.handle(sys.modules[__name__], self, path)
        if path.startswith("/api/creator/"):
            return self.handle_creator(path)
        if path in ("/lab", "/lab.html"): return self.serve(STATIC / "lab.html")
        if path.startswith("/static/"):
            target=(STATIC / urllib.parse.unquote(path[8:])).resolve()
            if target.is_relative_to(STATIC.resolve()):return self.serve(target,cache=3600)
            return self.send_data(404,{"ok":False,"message":"文件不存在"})
        if path.startswith("/results/"):
            rel = urllib.parse.unquote(path[9:])
            target = (RESULTS / rel).resolve()
            root = RESULTS.resolve()
            if target == root or root in target.parents:
                if rel.startswith('promo-') and rel.endswith('.zip') and not target.exists():
                    import promo_delivery
                    return promo_delivery.serve(sys.modules[__name__], self, rel)
                return self.serve(target)
            return self.send_data(404, {"ok": False, "message": "文件不存在"})
        if path.startswith("/images/"): return self.serve(IMAGES / Path(path[8:]).name)
        if path == "/api/voice/list": return self.send_data(200, {"ok": True, "items": voice_index_read()})
        if path == "/api/llm/config":
            import llm
            return llm.handle_get(sys.modules[__name__], self, path)
        if path.startswith("/uploads/"):
            return self.serve(UPLOADS / Path(path[9:]).name)
        if path == '/api/export-dir':
            return self.send_data(200,dict(dirs=list(map(str,export_dirs())),ok=True))
        if path.startswith('/voices/'):
            clip = path.removeprefix('/voices/')
            if clip in {item['name'] for item in voice_index_read()}:
                return self.serve(VOICES / clip)
            return self.send_data(404,dict(ok=False,message="录音已失效。"))
        if path == "/api/h3/parts":
            if not self.operator_origin_allowed():
                return
            import h3_history
            return h3_history.parts(sys.modules[__name__], self, q)
        if path.startswith("/api/status/"):
            import h3_history
            job_id = path.rsplit("/", 1)[-1]
            recover = q.get("recover") == "1" and bool(h3_history.ID.fullmatch(job_id))
            if recover and not self.operator_origin_allowed():
                return
            return self.send_data(200, {"ok": True, **h3_history.status(sys.modules[__name__], job_id, recover)})
        # 新增工作台：渲染 / 封面 / 发布 / 队列
        srv = sys.modules[__name__]
        if path in ("/studio", "/studio.html") or path.startswith("/api/studio/"):
            import studio
            return studio.handle_get(srv, self, path)
        if path.startswith("/api/queue/"):
            import taskqueue
            return taskqueue.handle_get(srv, self, path)
        if path.startswith("/api/cover/"):
            import cover
            return cover.handle_get(srv, self, path)
        if path.startswith("/api/publish/"):
            import publish
            return publish.handle_get(srv, self, path)
        return self.send_data(404, {"ok": False, "message": "未找到页面"})

    def do_POST(self):
        if not self._local_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        q = {k: (v[0] if v else "") for k, v in query.items()}
        if path == "/customer/studio" or path.startswith("/customer/studio/"):
            import customer_studio
            return customer_studio.handle(sys.modules[__name__], self, path, q)
        import customers
        if customers.is_route(path):
            return customers.handle(sys.modules[__name__], self, path, q)
        if customers.cookie(self):
            self.close_connection = True
            return customers.block_legacy(self, path)
        if not self.is_local() and not external_allowed(path):
            return self.send_data(403, {"ok": False, "message": "这个地址只对本机开放"})
        if path in ("/api/creator/hub/list", "/api/creator/hub/reuse", "/api/creator/hub/rates"):
            import studio_hub
            return studio_hub.handle(sys.modules[__name__], self, path.rsplit("/", 1)[1])
        if path.startswith("/api/creator/delivery/"):
            import studio_delivery
            return studio_delivery.handle(sys.modules[__name__], self, path.rsplit("/", 1)[1])
        if path == "/api/creator/promo-check":
            import promo_final_check
            return promo_final_check.operator_http(sys.modules[__name__], self)
        if path == "/api/creator/download-location":
            import creator_downloads
            return creator_downloads.handle(self)
        if path in {"/api/creator/promo-library/upload", "/api/creator/footage-upload"}:
            import phone_video_upload
            return phone_video_upload.operator_request(sys.modules[__name__], self, path, q)
        if path.startswith("/api/creator/promo-director/"):
            if path in {"/api/creator/promo-director/mix-info", "/api/creator/promo-director/mix-save"}:
                import promo_levels
                return promo_levels.operator_http(sys.modules[__name__], self, path.rsplit("/", 1)[1])
            import promo_director
            return promo_director.handle(sys.modules[__name__], self, path.rsplit("/", 1)[1])
        if path.startswith("/api/creator/talk/sync/"):
            import reference_creator
            return reference_creator.handle(sys.modules[__name__], self, path.rsplit("/", 1)[1])
        if path in {"/api/creator/talk/reference", "/api/creator/talk/check",
                    "/api/creator/talk/history", "/api/creator/talk/restore", "/api/creator/talk/export"}:
            import talk_studio
            return talk_studio.handle(sys.modules[__name__], self, path.rsplit("/", 1)[1])
        if path == "/api/creator/promo-music-plan":
            if not self.operator_origin_allowed():
                self.close_connection = True
                return
            try:
                from smart_music import plan_music
                body = customers.json_body(self)
                plan = plan_music(body.get("shots"), duration=body.get("duration"),
                                  narration=body.get("narration", ""), include_operator=True)
                return self.send_data(200, {"ok": True, "plan": plan})
            except customers.Error as exc:
                self.close_connection = True
                return self.send_data(exc.status, {"ok": False, "message": str(exc)})
            except ValueError as exc:
                return self.send_data(400, {"ok": False, "message": str(exc)})
            except OSError:
                return self.send_data(503, {"ok": False, "message": "暂时无法读取配乐，请检查曲库后重试。"})
        if path in {"/api/creator/reference-guide", "/api/creator/reference-guide/narration", "/api/creator/reference-guide/footage"}:
            import promo_reference
            return promo_reference.shop_guide(sys.modules[__name__], self, q)
        if path == "/api/creator/reference-edit":
            import promo_reference
            return promo_reference.handle(sys.modules[__name__], self)
        if int(self.headers.get("Content-Length", "0")) > 350 * 1024 * 1024:
            self.close_connection = True
            return self.send_data(413, {"ok": False, "message": "单次上传总量请控制在 350 MB 内。"})
        if path.startswith("/api/creator/"):
            payload = None if path == "/api/creator/upload" else self.read_json()
            return self.handle_creator(path, payload)
        if path.startswith("/api/promo-script/"):
            import promo_script
            return promo_script.handle(sys.modules[__name__], self, path, self.read_json())
        if path.startswith("/api/natural-voice/"):
            import natural_voice
            return natural_voice.handle(sys.modules[__name__], self, path, self.read_json())
        if path == "/api/projects/save":
            import projects
            return projects.handle_save(self, sys.modules[__name__])
        if path in ("/api/projects/delete", "/api/projects/restore", "/api/projects/purge"):
            import projects
            return projects.handle_deleted(self, sys.modules[__name__], path.rsplit("/", 1)[-1])
        if path == "/api/merchant/compose":
            import merchant
            return merchant.handle(self, sys.modules[__name__])
        if path == "/api/promo/compose":
            import promo
            return promo.handle(self, sys.modules[__name__])
        if path == "/api/photo-story":
            if not self.operator_origin_allowed():
                self.close_connection = True
                return
            import photo_story
            return photo_story.handle(self, sys.modules[__name__])
        if path == "/api/h3/remake":
            if not self.operator_origin_allowed():
                self.close_connection = True
                return
            import h3_history
            return h3_history.remake(sys.modules[__name__], self, self.read_json())
        if path in {"/api/generate", "/api/generate/series"}:
            if not self.operator_origin_allowed():
                self.close_connection = True
                return
            if path == "/api/generate":
                return self.handle_generate()
            import series
            return series.handle(self, sys.modules[__name__])
        if path.startswith("/api/llm/") or path.startswith("/api/fetch/"):
            payload = self.read_json()
            if payload is None:
                return self.send_data(400, {"ok": False, "message": "请求体不是合法 JSON"})
            srv = sys.modules[__name__]
            if path.startswith("/api/fetch/"):
                import fetch
                return fetch.handle_post(srv, self, payload)
            import llm
            return llm.handle_post(srv, self, payload)
        if path == "/api/background/import": return self.handle_background_import()
        if path in ('/api/voice/save', '/api/voice/delete'):
            return self.recording(path.endswith('/save'))
        if path == "/api/studio/upload": return self.handle_studio_upload()
        if path.startswith(("/api/studio/", "/api/queue/", "/api/cover/", "/api/publish/")):
            payload = self.read_json()
            if payload is None:
                return self.send_data(400, {"ok": False, "message": "请求体不是合法 JSON"})
            srv = sys.modules[__name__]
            if path.startswith("/api/studio/"):
                import studio
                return studio.handle_post(srv, self, payload)
            if path.startswith("/api/queue/"):
                import taskqueue
                if isinstance(payload, dict) and payload.get('action') == 'retry' and not self.operator_origin_allowed():
                    return
                return taskqueue.handle_post(srv, self, payload)
            if path.startswith("/api/cover/"):
                import cover
                return cover.handle_post(srv, self, payload)
            import publish
            return publish.handle_post(srv, self, payload)
        return self.send_data(404, {"ok": False, "message": "接口不存在"})

    def read_json(self):
        """读 JSON 请求体，解析不了返回 None，由调用方回 400。"""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except Exception:
            return None
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8", "ignore") or "{}")
        except Exception:
            return None


    def read_multipart(self):
        mime = Message()
        mime["Content-Type"] = self.headers.get("Content-Type", "")
        boundary = mime.get_boundary()
        length = int(self.headers.get("Content-Length") or 0)
        if not boundary or not 0 < length <= 350 * 1024**2:
            return None, None
        return parse_multipart(self.rfile.read(length), boundary)

    def recording(self, save):
        result = {}
        if save:
            fields, files = self.read_multipart()
            audio = (files or {}).get('audio')
            if audio and audio[1]:
                try:
                    seconds = float(fields.get('duration') or 0)
                except (ValueError, TypeError):
                    seconds = 0.
                result["item"] = voice_save(audio[0],audio[1],seconds)
            if not result.get("item"):
                return self.send_data(400,dict(ok=False,message="录音未保存，请检查文件。"))
        else:
            payload = self.read_json()
            name = payload.get("name") if isinstance(payload,dict) else None
            if not name or not isinstance(name,str):
                return self.send_data(400,dict(ok=False,message="请选择要移除的录音。"))
            voice_delete(name)
        return self.send_data(200,dict(ok=True,items=voice_index_read(),**result))

    def handle_generate(self):
        import customers

        fields, files = self.read_multipart()
        if fields is None:
            return self.send_data(400,dict(ok=False,message='未收到有效的口播表单。'))
        if fields.get("photo_layout", "single") != "single" or any(name.startswith("shot_photo_") for name in files):
            return self.send_data(400, {"ok": False, "message": "多照片分镜请使用分段口播入口。"})
        prompt = fields.get("prompt", "").strip()
        resolution = fields.get("resolution", "768P")
        ratio = fields.get("ratio", "adaptive")
        performance = fields.get("performance", "lively")
        actor_motion = fields.get("actor_motion", "present")
        if actor_motion not in {"walk", "present", "auto"}:
            return self.send_data(400, {"ok": False, "message": "请选择边走边说或原地讲述。"})
        background_motion = fields.get("background_motion", "auto")
        motion_notes = fields.get("motion_notes", "").strip()
        if background_motion not in {"auto", "subtle", "still"}:
            return self.send_data(400, {"ok": False, "message": "请选择有效的背景动态模式"})
        if len(motion_notes) > 200:
            return self.send_data(400, {"ok": False, "message": "环境动作说明请控制在 200 字以内"})
        if background_motion == "still":
            motion_notes = ""
        if performance not in {"lively", "natural", "steady"}:
            return self.send_data(400, {"ok": False, "message": "请选择有效的人物表现风格"})
        if is_writing_brief(prompt):
            return self.send_data(400, {"ok": False, "message": "文案中包含给 AI 的创作任务，请换成已经写好的口播台词，不要粘贴主题、受众和目标时长等整段要求。"})
        mode = fields.get("mode", "original")
        if ratio not in {"adaptive", "9:16", "16:9", "1:1"}:
            return self.send_data(400, {"ok": False, "message": "画面比例无效"})
        if mode not in {"original", "background"}:
            return self.send_data(400, {"ok": False, "message": "请选择原图出片或更换背景"})
        background_name = fields.get("background_image", "")
        prepared_photo = None
        if mode == "background":
            if not background_name or Path(background_name).name != background_name:
                return self.send_data(400, {"ok": False, "message": "请先生成并确认新背景图片"})
            prepared_photo = IMAGES / background_name
            if not prepared_photo.is_file():
                return self.send_data(400, {"ok": False, "message": "新背景图片不存在，请重新生成"})
        try:
            duration = int(fields.get("duration", "10"))
        except ValueError:
            return self.send_data(400, {"ok": False, "message": "单镜时长请填写整数秒数。"})
        photo_item = files.get("photo"); voice_item = files.get("voice")
        for item, title in ((prompt,'台词'), (photo_item,'人物照片'), (voice_item,'参考录音')):
            if not item or not item[0]:
                return self.send_data(400, dict(ok=False,message='请提供'+title+'。'))
        try:
            platform_name, key = customers.store_for(sys.modules[__name__]).operator_h3_credentials()
            validate_h3_shot(platform_name, resolution, duration)
        except customers.Error as exc:
            return self.send_data(exc.status, {"ok": False, "message": str(exc)})
        except ValueError as exc:
            return self.send_data(400, {"ok": False, "message": str(exc)})
        from photo_upload import save_face_reference

        import h3_history
        token = fields.get("client_request_id", "") or uuid.uuid4().hex
        if not re.fullmatch(r"[a-f0-9]{32}", token):
            return self.send_data(400, {"ok": False, "message": "口播任务编号无效。"})
        job_id = "photo-" + token
        job_dir = UPLOADS / job_id
        if job_dir.exists():
            return self.send_data(200, {"ok": True, "job_id": job_id, "reused": True})
        photo_name = "confirmed-background" + prepared_photo.suffix if prepared_photo else safe_name(photo_item[0])
        voice_name = safe_name(voice_item[0])
        try:
            with TemporaryDirectory(prefix="h3-inputs-", dir=UPLOADS) as scratch:
                inputs = Path(scratch) / "inputs"
                inputs.mkdir()
                reference = save_face_reference(inputs, files.get("face_reference"))
                if prepared_photo:
                    shutil.copyfile(prepared_photo, inputs / photo_name)
                else:
                    (inputs / photo_name).write_bytes(photo_item[1])
                (inputs / voice_name).write_bytes(voice_item[1])
                reference = job_dir / reference.relative_to(inputs) if reference else None
                h3_history.record_inputs(inputs, settings={"platform": platform_name}, prompt=prompt)
                inputs.rename(job_dir)
        except FileExistsError:
            if job_dir.exists():
                return self.send_data(200, {"ok": True, "job_id": job_id, "reused": True})
            return self.send_data(400, {"ok": False, "message": "素材名称冲突，请重新选择。"})
        except (ValueError, OSError) as exc:
            return self.send_data(400, {"ok": False, "message": str(exc)})
        photo, voice = job_dir / photo_name, job_dir / voice_name
        set_job(job_id, status="starting", progress=3, message="已接收素材，准备生成…",
                parts=1, duration_request=duration, resolution=resolution)
        worker_options = {"actor_motion": actor_motion} if actor_motion in {"walk", "auto"} else {}
        if reference is not None:
            worker_options["face_reference_photo"] = reference
        try:
            threading.Thread(target=worker, args=(job_id, key, prompt, photo, voice, duration, platform_name, resolution, ratio, performance, background_motion, motion_notes),
                             daemon=True, kwargs=worker_options).start()
        except RuntimeError:
            set_job(job_id, status="failed", progress=0, message="本机未能启动任务，请稍后重试。")
        print(f"[{time.strftime('%H:%M:%S')}] accepted job {job_id} ({platform_name}, duration={duration})", flush=True)
        return self.send_data(200, {"ok": True, "job_id": job_id, "status": "starting", "progress": 3, "message": "已接收素材，准备生成…"})

    def handle_studio_upload(self):
        """工作台用的素材上传：BGM 音频与通用附件，落到 uploads 下。"""
        fields, files = self.read_multipart()
        if not files:
            return self.send_data(400, {"ok": False, "message": "没有收到文件"})
        name, blob = next(iter(files.values()))
        if not blob:
            return self.send_data(400, {"ok": False, "message": "文件是空的"})
        kind = (fields.get("kind") or "bgm").strip()
        folder = UPLOADS / ("bgm" if kind == "bgm" else "assets")
        folder.mkdir(parents=True, exist_ok=True)
        ext = Path(safe_name(str(name))).suffix.lower() or (".mp3" if kind == "bgm" else ".bin")
        target = folder / (kind + "-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4] + ext)
        try:
            target.write_bytes(blob)
        except Exception as exc:
            return self.send_data(500, {"ok": False, "message": f"写入失败：{exc}"})
        print(f"[{time.strftime('%H:%M:%S')}] 上传 {kind}: {target.name} ({len(blob)} bytes)", flush=True)
        return self.send_data(200, {"ok": True, "file": target.relative_to(ROOT).as_posix(),
                                    "name": name, "bytes": len(blob)})

    def handle_background_import(self):
        fields, files = self.read_multipart()
        if fields is None:
            return self.send_data(400, {"ok": False, "message": "图片上传格式错误"})
        item = files.get("image")
        if not item or not item[0] or not item[1]:
            return self.send_data(400, {"ok": False, "message": "请选择聊天中生成的新背景图片"})
        data = item[1]
        suffix = ".png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if data.startswith(b"\xff\xd8") else ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else ""
        if not suffix:
            return self.send_data(400, {"ok": False, "message": "请导入 PNG、JPG 或 WEBP 图片"})
        name = "bg-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8] + suffix
        target = IMAGES / name
        target.write_bytes(data)
        width, height = probe_image_size(target)
        if not width or not height:
            target.unlink(missing_ok=True)
            return self.send_data(400, {"ok": False, "message": "图片无法读取，请重新下载原图后导入"})
        return self.send_data(200, {"ok": True, "image_name": name, "image_url": "/images/" + name, "width": width, "height": height})


def main():
    import customers, customer_jobs
    with ThreadingHTTPServer((HOST, PORT), Handler) as http:
        customer_jobs.start(customers.store_for(sys.modules[__name__]))
        print(f"朝明AI 商家视频开源版  http://{HOST}:{http.server_port}/", flush=True)
        print(f"本地数据目录  {ROOT}", flush=True)
        if not (FFMPEG and FFPROBE):
            print("未检测到完整的 FFmpeg 和 ffprobe，视频功能需要这两个工具。",flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
