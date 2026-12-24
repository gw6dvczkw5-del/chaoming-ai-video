"""Reference speech -> H3 guides. Only the reference mix is heard in the export."""
from array import array
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import wave


_RATE = 24000
_FPS = 24
_LOCAL_VIDEO = ['-protocol_whitelist', 'file', '-format_whitelist', 'mov,matroska,webm']


def validate_scene(key):
    if not isinstance(key, str) or key not in ('original', 'rain', 'studio', 'office', 'garden', 'coast'):
        raise ValueError('请选择一个可用的口播场景。')
    return key


def _run(cmd, error, timeout=30, **kwargs):
    try:
        return subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=timeout, **kwargs).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError(error) from None


def _seconds(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _metadata(video, ffprobe):
    if not ffprobe:
        raise ValueError('无法检查视频，请联系制作方配置 ffprobe。')
    message = '视频无法读取，请上传可以播放的 MP4、MOV 或 WebM 视频。'
    raw = _run([ffprobe, '-v', 'error', *_LOCAL_VIDEO, '-show_entries',
                'format=duration,start_time:stream=codec_type,codec_name,duration,start_time,width,height:stream_disposition=attached_pic',
                '-of', 'json', '-i', str(Path(video).resolve())], message)
    try:
        info = json.loads(raw)
    except ValueError:
        raise ValueError(message) from None
    streams = info.get('streams', [])
    image = next((s for s in streams if s.get('codec_type') == 'video'
                  and not s.get('disposition', {}).get('attached_pic')), None)
    if not image or not image.get('width') or not image.get('height'):
        raise ValueError('未找到视频画面，请上传视频文件。')
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    container = info.get('format', {})
    duration = _seconds(image.get('duration')) or _seconds(container.get('duration'))
    return duration, audio, _seconds(container.get('start_time'))


def probe(video_path, ffprobe):
    duration, audio, start = _metadata(video_path, ffprobe)
    if not audio:
        raise ValueError('参考视频没有音轨，请换一条带清晰人声的视频。')
    if not 4 <= duration <= 60:
        raise ValueError('请将参考视频剪到 4～60 秒，再上传。')
    offset = _seconds(audio.get('start_time')) - start
    if offset >= duration or abs(offset) > 60:
        raise ValueError('音轨与画面不同步，请重新导出参考视频再上传。')
    seconds = math.ceil(duration)
    return {'duration': duration, 'seconds': seconds, 'count': math.ceil(seconds / 15)}


def _recognize(model_path, wav):
    """Runs inside the configured offline media Python, never downloads weights."""
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import get_speech_timestamps

    audio = decode_audio(wav, sampling_rate=16000)
    speech = get_speech_timestamps(audio, min_silence_duration_ms=280, speech_pad_ms=45)
    if not speech:
        return [], []
    spans = [(s['start'] / 16000, s['end'] / 16000) for s in speech]
    model = WhisperModel(model_path, device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)
    segments, _ = model.transcribe(audio, language='zh', word_timestamps=True, beam_size=5,
                                   condition_on_previous_text=False)
    words = [(float(w.start), float(w.end), w.word) for s in segments for w in (s.words or [])]
    return spans, words


def _analyze(wav):
    import creator
    engines = creator.engines()
    if not engines.get('model') or not engines.get('python'):
        raise ValueError('本机语音识别未就绪，请制作方检查口播识别模型。尚未提交生成。')
    message = '无法分析参考视频的对白，请检查本机语音识别服务。尚未提交生成。'
    raw = _run([engines['python'], '-X', 'utf8', str(Path(__file__).resolve()), engines['model'], str(wav)],
               message, timeout=240, env=dict(os.environ, HF_HUB_OFFLINE='1'))
    try:
        spans, words = json.loads(raw)
    except ValueError:
        raise ValueError(message) from None
    if not spans:
        raise ValueError('未检测到清晰人声，请换一条以单人说话为主的视频。尚未提交生成。')
    return spans, words


def _phrases(spans, words, duration):
    # Keep speech detected without a transcript. Ignore ASR hallucinations in music.
    groups = []
    for begin, finish in spans:
        # Closely spaced syllables share one guide. Never emit a boundary word
        # twice when the VAD dropped out in the middle of a phrase.
        if groups and begin - groups[-1][1] < .5:
            groups[-1] = (groups[-1][0], finish)
        else:
            groups.append((begin, finish))
    phrases = []
    for begin, finish in groups:
        nearby = [(a, b, w) for a, b, w in words if begin - .32 <= (a + b) / 2 < finish + .18]
        start = max(0, min([begin - .20] + [max(begin - .45, a) for a, _, _ in nearby]))
        end = min(duration, max([finish + .22] + [min(finish + .32, b) for _, b, _ in nearby]))
        phrases.append((start, end, nearby))
    return phrases


def _plan(quote, phrases, pcm):
    """Integer clip boundaries keep reference time, guides and H3 billing in sync."""
    total, count = quote['seconds'], quote['count']

    @lru_cache(None)
    def cost(t):
        margin = min(max(a - t, t - b) for a, b, _ in phrases)
        if margin >= .17:
            return 0
        if margin >= 0:
            return 1
        # Long unbroken speech forces a cut. Prefer word boundaries and low energy.
        crosses = any(a + .03 < t < b - .03 for _, _, words in phrases for a, b, _ in words)
        samples = pcm[_RATE * t - 1200:_RATE * t + 1200]
        return 5 + 2 * crosses + sum(map(abs, samples)) / (len(samples) * 8000)

    @lru_cache(None)
    def best(start, left):
        if not left:
            return 0, []
        options = []
        for duration in range(4, 16):
            end = start + duration
            if 4 * (left - 1) <= total - end <= 15 * (left - 1):
                score, tail = best(end, left - 1)
                score += .01 * (duration - total / count) ** 2
                options.append((score + (cost(end) if end < total else 0), [duration] + tail))
        return min(options)

    start = 0
    result = []
    for duration in best(0, count)[1]:
        end = start + duration
        cues = []
        for a, b, words in phrases:
            if a >= end or b <= start:
                continue
            text = ''.join(w for lo, hi, w in words if start <= (lo + hi) / 2 < end).strip()
            cues.append({'start': round(max(0, a - start), 3),
                         'end': round(min(duration, b - start), 3), 'text': text})
        text = ' '.join(c['text'] for c in cues).strip()
        # Blend only during a pause, never double-expose a speaking mouth.
        dissolve = end < total and cost(end) == 0
        result.append(dict(start=start, duration=duration, cues=cues, text=text, transcript=text,
                           dissolve=dissolve))
        start = end
    return result


def _prepare(srv, video, directory, quote):
    # Decode on the media clock, retaining initial audio delay (common on phones).
    wav = directory / 'reference-dialogue.wav'
    _run([srv.FFMPEG, '-nostdin', '-v', 'error', '-n', *_LOCAL_VIDEO, '-i', str(video),
          '-map', '0:a:0', '-af', f'aresample={_RATE}:async=1:first_pts=0,apad',
          '-t', str(quote['duration']), '-ac', '1', '-c:a', 'pcm_s16le', str(wav)],
         '无法提取参考视频原声，请检查声音是否可播放。', timeout=90)
    with wave.open(str(wav), 'rb') as source:
        pcm = array('h', source.readframes(source.getnframes()))
    if max(map(abs, pcm), default=0) < 16:
        raise ValueError('参考视频没有可听声音，请上传有清晰对白的视频。')
    spans, words = _analyze(wav)
    phrases = _phrases(spans, words, quote['duration'])
    segments = _plan(quote, phrases, pcm)
    # This temporary, gated track is only sent as the model's guide. The final
    # video uses the uninterrupted original audio, including music and pauses.
    guide = array('h', [0]) * (_RATE * quote['seconds'])
    fade = round(.055 * _RATE)
    for a, b, _ in phrases:
        begin, finish = round(a * _RATE), round(b * _RATE)
        for i in range(max(0, begin - fade), min(len(pcm), finish + fade)):
            gain = min(1, (i - begin + fade) / fade, (finish + fade - i) / fade)
            sample = int(pcm[i] * .65 * gain)
            if abs(sample) > abs(guide[i]):
                guide[i] = sample
    guides = []
    for index, segment in enumerate(segments):
        path = directory / f'guide-{index + 1:02d}.wav'
        first = segment['start'] * _RATE
        with wave.open(str(path), 'wb') as target:
            target.setparams((1, 2, _RATE, 0, 'NONE', ''))
            target.writeframes(guide[first:first + segment['duration'] * _RATE].tobytes())
        guides.append(path)
    return segments, guides


def _assemble(srv, video, directory, segments, shots, duration):
    args = [srv.FFMPEG, '-nostdin', '-n', '-v', 'error', '-filter_complex_threads', '4']
    graph = []
    for i, (shot, segment) in enumerate(zip(shots, segments)):
        args += ['-threads', '3', *_LOCAL_VIDEO, '-i', str(shot)]
        # Some H3 responses include a few extra frames. The transition consumes
        # those frames, or a held last frame, not time from the next shot.
        frames = segment['duration'] * _FPS + (4 if segment['dissolve'] else 0)
        # The bundled FFmpeg 7.1 resets frame_rate on setpts, so fps must
        # follow the last timestamp edit on every input to xfade.
        graph.append(f'[{i}:V:0]setpts=PTS-STARTPTS,fps={_FPS},setsar=1,'
                     f'tpad=stop_mode=clone:stop_duration=1,trim=end_frame={frames},'
                     f'format=yuv444p,settb=1/{_FPS},setpts=N,fps={_FPS}[s{i}]')
    current = 's0'
    for i in range(1, len(shots)):
        if segments[i - 1]['dissolve']:
            join = f"xfade=transition=fade:duration={4 / _FPS:.8f}:offset={segments[i]['start']}"
        else:
            join = 'concat=n=2:v=1:a=0'
        graph.append(f'[{current}][s{i}]{join},settb=1/{_FPS},setpts=N,fps={_FPS}[j{i}]')
        current = f'j{i}'
    graph.append(f'[{current}]trim=end_frame={math.ceil(duration * _FPS - .0001)},format=yuv420p[v]')
    # Stream-copy AAC whenever possible. For incompatible codecs preserve the
    # source channel layout and clock in a single high-quality AAC encode.
    _, audio, _ = _metadata(video, srv.FFPROBE)
    codec = ['-c:a', 'copy'] if audio['codec_name'] == 'aac' else ['-c:a', 'aac', '-b:a', '256k']
    output = directory / 'reference-sync.mp4'
    args += [*_LOCAL_VIDEO, '-i', str(video), '-filter_complex', ';'.join(graph),
             '-map', '[v]', '-map', f'{len(shots)}:a:0', '-t', str(duration),
             '-map_metadata', '-1', '-map_chapters', '-1', '-c:v', 'libx264', '-threads:v', '6',
             '-crf', '16', '-preset', 'fast', '-pix_fmt', 'yuv420p', *codec,
             '-movflags', '+faststart', str(output)]
    _run(args, '原声合成失败，已保留回片，请联系制作方检查。', timeout=900)
    length, sound, _ = _metadata(output, srv.FFPROBE)
    if not sound or abs(length - duration) > .06:
        raise ValueError('合成后时长或原声音轨异常，已保留回片，请联系制作方检查。')
    return output


def produce(srv, photo, video, directory, scene, render, report):
    from photo_motion import validate_h3_photo
    directory, video = Path(directory).resolve(), Path(video).resolve()
    validate_scene(scene)
    validate_h3_photo(Path(photo))
    if not srv.FFMPEG:
        raise ValueError('请联系制作方配置 FFmpeg。')
    quote = probe(video, srv.FFPROBE)
    report(6, '正在提取原声，识别对白与停顿…')
    segments, guides = _prepare(srv, video, directory, quote)
    shots = []
    for i, segment in enumerate(segments):
        report(14 + 76 * i // len(segments), f'正在生成第 {i + 1} / {len(segments)} 镜，按原声对口型…')
        shot = Path(render(i, segment, guides[i]))
        length, _, _ = _metadata(shot, srv.FFPROBE)
        if length < min(segment['duration'], quote['duration'] - segment['start']) - .25:
            raise ValueError(f'第 {i + 1} 镜回片过短，已停止后续生成，请核对回片。')
        shots.append(shot)
    report(91, '正在合成画面，保留参考视频的完整原声与配乐…')
    return _assemble(srv, video, directory, segments, shots, quote['duration'])


if __name__ == '__main__':
    print(json.dumps(_recognize(*sys.argv[1:]), ensure_ascii=True))
