"""Owner-only shop promo narration. Reuse the operator's MiniMax quotes and receipts."""
import hashlib
import math
from pathlib import Path
import shutil
import subprocess
import uuid
import wave

import creator
import creator_minimax as mini
from customer_store import Error, dump


RATE = 48000
# A brighter hook, conversational details, a slower observation and a smiling close.
DELIVERY = {
    'opening': ('bright', 1.12),
    'experience': ('warm', 1.03),
    'detail': ('conversation', 1.07),
    'invite': ('happy', 1.06),
}


def _plan(srv, lines, voice_id):
    if voice_id not in ('', mini.DEFAULT_VOICE_KEY, mini.PRESET['id']):
        raise Error('智能导演目前支持 MiniMax「温润男声」。使用其他音色请进入精细调整。')
    if not isinstance(lines, list) or not 1 <= len(lines) <= 80:
        raise Error('请提供 1～80 行旁白和现场声。')
    rows, requests = [], {}
    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict) or not isinstance(line.get('text', ''), str):
            raise Error(f'请检查第 {index} 行旁白。')
        text = line.get('text', '').strip()
        tone = line.get('tone', 'experience')
        pause = line.get('pause', .16)
        if len(text) > 200 or len(text.splitlines()) > 1:
            raise Error(f'第 {index} 行请按句拆开，每行最多 200 字。')
        if not isinstance(tone, str) or tone not in DELIVERY:
            raise Error(f'请检查第 {index} 行的语气。')
        if type(pause) not in (int, float) or not 0 <= pause <= 4 or not math.isfinite(pause):
            raise Error(f'第 {index} 行的停顿应在 0～4 秒之间。')
        frames = round(pause * RATE)
        if not text and not frames:
            raise Error(f'第 {index} 行没有旁白，请留出现场声时长。')
        key = (text, tone)
        if text and key not in requests:
            style, speed = DELIVERY[tone]
            requests[key] = mini.parameters({'text': text, 'style': style, 'speed': speed,
                                             'voice_id': mini.PRESET['id']})
        rows.append((key, frames))
    if not requests:
        raise Error('请至少填写一句旁白。')

    # Each underlying quote binds text, model, voice, rate, account and retained audio.
    # Also bind the approved sequence and pauses, including silent shots.
    offers = {key: mini.quote(srv, request) for key, request in requests.items()}
    sequence = [(key, frames, offers[key]['quote_revision'] if key in offers else None)
                for key, frames in rows]
    estimate = {
        'ok': True, 'provider': 'minimax', 'model': mini.MODEL,
        'voice_id': mini.DEFAULT_VOICE_KEY, 'voice_name': mini.PRESET['name'],
        'amount_fen': sum(o['amount_fen'] for o in offers.values()),
        'reused': all(o['reused'] for o in offers.values()),
        'quote_revision': hashlib.sha256(dump(sequence).encode()).hexdigest(),
    }
    for key, request in requests.items():
        request['quote_revision'] = offers[key]['quote_revision']
    return estimate, rows, requests


def quote(srv, lines, voice_id=''):
    return _plan(srv, lines, voice_id)[0]


def _decode(srv, url):
    path = creator.media_path(srv, url, {'.mp3'})
    result = subprocess.run([srv.FFMPEG, '-nostdin', '-v', 'error', '-xerror',
                             '-protocol_whitelist', 'file,pipe', '-i', str(path),
                             '-vn', '-ac', '1', '-ar', str(RATE), '-f', 's16le', 'pipe:1'],
                            capture_output=True, timeout=60)
    if result.returncode or not result.stdout:
        raise Error('无法解码这句旁白，请先检查已生成的音频。', 502)
    # Cut only quiet edges. Leave margins for soft consonants and natural phrase endings.
    samples = memoryview(result.stdout).cast('h')
    head = next((i for i, sample in enumerate(samples) if abs(sample) > 80), None)
    if head is None or len(samples) < RATE // 20:
        raise Error('这句旁白过短或没有声音，请检查已生成的音频。', 502)
    tail = next(i for i, sample in enumerate(reversed(samples)) if abs(sample) > 80)
    start = max(0, head - round(.04 * RATE))
    end = len(samples) - max(0, tail - round(.06 * RATE))
    return samples[start:end].cast('B')


def render(srv, lines, directory, voice_id='', report=lambda p, m: None, *, quote_revision=None):
    estimate, rows, requests = _plan(srv, lines, voice_id)
    if quote_revision != estimate['quote_revision']:
        raise Error('请先核对并确认当前逐句旁白的预算。', 409)
    if not all(shutil.which(str(getattr(srv, tool, ''))) for tool in ('FFMPEG', 'FFPROBE')):
        raise Error('音频工具未就绪，暂未提交配音。', 503)

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'director-voice-{uuid.uuid4().hex}.wav'
    urls, cues, starts, durations = {}, [], [], []
    cursor = 0
    try:
        with wave.open(str(path), 'wb') as track:
            track.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
            for index, (key, gap) in enumerate(rows, 1):
                text, tone = key
                start = cursor
                starts.append(start / RATE)
                if text:
                    report(round((index - 1) * 100 / len(rows)), f'准备第 {index}/{len(rows)} 句旁白')
                    # run_job performs its own per-line quote and claim checks. Never retry on error.
                    if key not in urls:
                        urls[key] = mini.run_job(srv, None, requests[key])['url']
                    pcm = _decode(srv, urls[key])
                    track.writeframesraw(pcm)
                    cursor += len(pcm) // 2
                    cues.append({'start': start / RATE, 'end': cursor / RATE, 'text': text})
                track.writeframesraw(bytes(gap * 2))
                cursor += gap
                durations.append((cursor - start) / RATE)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    report(100, '旁白已按实际语速和停顿对齐')
    return path, cues, {**estimate, 'starts': starts, 'durations': durations,
                        'total_seconds': cursor / RATE}
