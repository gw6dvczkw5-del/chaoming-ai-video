"""Local FFmpeg export of an already validated cut list and independent audio tracks."""
import json
import math
import subprocess
import tempfile
from pathlib import Path

import merchant

FPS = 30
# Match the half-window sizes of the transition preview in promo-transitions.js.
TRANSITIONS = {'cut': 0, 'dissolve': 5, 'fadeblack': 6, 'wipeleft': 4}
_VIDEO = ['-c:v', 'libx264', '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p']
_AUDIO = ['-c:a', 'aac', '-b:a', '192k', '-ar', '48000']
_LOCAL = ['-protocol_whitelist', 'file']
VIDEO_EXTS = merchant.VIDEO_EXTENSIONS
AUDIO_EXTS = {'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.webm', '.mp4', '.mov'}
RATIOS = {'9:16': (1080, 1920), '16:9': (1920, 1080), '1:1': (1080, 1080)}


def number(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError
        result = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f'{label}须为有效数字。') from None
    if not math.isfinite(result):
        raise ValueError(f'{label}须为有效数字。')
    return result


def _audio_stream(path, ffprobe):
    raw = merchant.run([ffprobe, '-v', 'error', '-protocol_whitelist', 'file',
                        '-show_streams', '-show_format', '-of', 'json', str(path)])
    data = json.loads(raw)
    stream = next((s for s in data.get('streams', []) if s.get('codec_type') == 'audio'), None)
    if not stream:
        raise ValueError('音频素材没有可用的声音。')
    raw_duration = stream.get('duration')
    if raw_duration in (None, '', 'N/A'):
        raw_duration = data.get('format', {}).get('duration')
    duration = number(raw_duration, '音频时长')
    if duration <= 0:
        raise ValueError('无法读取音频时长。')
    return duration, int(stream.get('channels', 1))


def audio_duration(path, ffprobe):
    return _audio_stream(path, ffprobe)[0]


def srt_time(seconds):
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    seconds, ms = divmod(ms, 1000)
    return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'


def write_captions(folder, shots, intro_text, outro_text):
    for text in (intro_text, outro_text):
        if not isinstance(text, str) or len(text) > 80 or '\n' in text or '\r' in text:
            raise ValueError('人物字幕最多 80 字且不能换行。')
    if shots[0]['kind'] == 'speaker':
        shots[0]['caption'], shots[-1]['caption'] = intro_text.strip(), outro_text.strip()
    blocks = []
    for shot in shots:
        if shot['caption']:
            a, b = shot['timeline_start'], shot['timeline_start'] + shot['duration']
            blocks.append(f'{len(blocks)+1}\n{srt_time(a)} --> {srt_time(b)}\n{shot["caption"]}\n')
    if blocks:
        (folder/'captions.srt').write_text('\n'.join(blocks), encoding='utf-8-sig')
    return bool(blocks)


def size_for(mode, speaker, clips, ratio, ffprobe):
    if isinstance(ratio, str) and ratio in RATIOS:
        return RATIOS[ratio]
    if ratio != 'source':
        raise ValueError('画面比例无效。')
    _, width, height, _ = merchant.probe(speaker if mode == 'speaker' else clips[0], ffprobe)
    scale = min(1, 1920 / max(width, height))
    return max(2, int(width*scale)//2*2), max(2, int(height*scale)//2*2)


def _command(ffmpeg):
    return [str(ffmpeg), '-hide_banner', '-v', 'error', '-nostdin', '-n']


def _frame_plan(shots, duration):
    """Round cumulative boundaries, never independently rounded shot lengths."""
    cursor = 0.
    previous = 0
    for index, shot in enumerate(shots):
        cursor += shot['duration']
        end = math.floor(cursor * FPS + .5)
        if index == len(shots) - 1:
            # One extra partial frame can contain the last syllable.
            end = math.ceil(duration * FPS - 1e-8)
        frames = end - previous
        if frames < 1:
            raise ValueError('两个画面之间的间隔不足一帧，请调整切入时间。')
        shot['frames'] = frames
        shot['file'] = f'cut-{index + 1:02d}.mp4'
        half = TRANSITIONS[shot.get('transition', 'cut')]
        if index:
            half = min(half, frames // 4, shots[index - 1]['frames'] // 4)
        shot['transition_frames'] = half * 2
        previous = end


def _transition_command(ffmpeg, parts, destination):
    """Extend both sides of each join by half its overlap to keep the cut centered."""
    cmd = _command(ffmpeg) + ['-filter_complex_threads', '2']
    graph = []
    frames = 0
    for i, (path, count, style, window) in enumerate(parts):
        cmd += [*_LOCAL, '-threads', '1', '-i', str(path)]
        before = window // 2 if i else 0
        after = parts[i + 1][3] // 2 if i + 1 < len(parts) else 0
        graph.append(f'[{i}:v]format=yuv444p,setsar=1,'
                     f'tpad=start_mode=clone:start={before}:stop_mode=clone:stop={after},'
                     f'settb=1/{FPS},setpts=N[v{i}]')
        if i:
            if window:
                effect = 'fade' if style == 'dissolve' else style
                operation = (f'xfade=transition={effect}:duration={window / FPS:.9f}:'
                             f'offset={(frames - before) / FPS:.9f}')
            else:
                operation = 'concat=n=2:v=1:a=0'
            graph.append(f'[{last}][v{i}]{operation},settb=1/{FPS},setpts=N[j{i}]')
        last = f'j{i}' if i else 'v0'
        frames += count
    graph.append(f'[{last}]format=yuv420p[out]')
    return [*cmd, '-filter_complex', ';'.join(graph), '-map', '[out]', '-an',
            '-r', str(FPS), '-frames:v', str(frames), *_VIDEO, str(destination)]


def join_pictures(folder, shots, ffmpeg):
    visual = folder / 'visual.mp4'
    if not any(s['transition_frames'] for s in shots):
        listing = ''.join(f"file '{s['file']}'\n" for s in shots)
        (folder / 'cuts.txt').write_text(listing, encoding='utf-8')
        merchant.run([*_command(ffmpeg), *_LOCAL, '-f', 'concat', '-safe', '1',
                      '-i', 'cuts.txt', '-c:v', 'copy', '-an', str(visual)], cwd=folder)
        return visual

    parts = [(folder / s['file'], s['frames'], s.get('transition', 'cut'),
              s['transition_frames']) for s in shots]
    # Bound the number of simultaneous decoders and the Windows command length.
    with tempfile.TemporaryDirectory(dir=folder, prefix='.joins-') as scratch:
        batch = 16
        generation = 0
        while len(parts) > batch:
            merged = []
            for start in range(0, len(parts), batch):
                group = parts[start:start + batch]
                path = Path(scratch) / f'group-{generation}-{start}.mp4'
                merchant.run(_transition_command(ffmpeg, group, path))
                merged.append((path, sum(item[1] for item in group), *group[0][2:]))
            parts = merged
            generation += 1
        merchant.run(_transition_command(ffmpeg, parts, visual))
    return visual


def music_ducking_enabled(value):
    if isinstance(value, bool):
        return value
    if value in ('true', '1', 'on'):
        return True
    if value in ('false', '0', 'off'):
        return False
    raise ValueError('请选择是否在旁白出现时降低配乐音量。')


def narration_level(path, ffmpeg):
    """Measure the complete take without modifying the independent stem."""
    try:
        result = subprocess.run(
            [str(ffmpeg), '-nostdin', '-hide_banner', '-nostats', *_LOCAL, '-i', str(path),
             '-map', '0:a:0', '-af', 'loudnorm=print_format=json', '-f', 'null', '-'],
            capture_output=True, check=True, timeout=90,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        text = result.stderr.decode('utf-8', 'replace')
        stats = json.loads(text[text.rindex('{'):text.rindex('}') + 1])
        level, peak = float(stats['input_i']), float(stats['input_tp'])
        if not all(map(math.isfinite, (level, peak))):
            raise ValueError
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError):
        return dict(input_lufs=None, input_dbtp=None, gain_db=0.)
    # Leave silence and the noise floor alone. Limit gain using true peak headroom.
    gain = max(0., min(12., -18. - level, -1.5 - peak)) if level > -50 else 0.
    return dict(input_lufs=level, input_dbtp=peak, gain_db=round(gain, 2))


def audio_mix_filter(ducking, gain_db=0., stereo=False):
    """Only the bed is compressed. Preserve mono when both sources are mono."""
    voice = f'[0:a:0]aresample=48000:first_pts=0,volume={gain_db:.2f}dB'
    music = '[1:a:0]aresample=48000:first_pts=0'
    if ducking:
        graph = (f'{voice},asplit=2[voice][key];{music}[bed];'
                 '[bed][key]sidechaincompress=threshold=0.04:ratio=6:attack=15:release=300:'
                 'makeup=1:detection=rms:link=maximum[music];')
    else:
        graph = f'{voice}[voice];{music}[music];'
    if stereo:
        graph += '[voice]aformat=channel_layouts=stereo[v];[music]aformat=channel_layouts=stereo[m];[v][m]'
    else:
        graph += '[voice][music]'
    return (graph + 'amix=inputs=2:duration=first:dropout_transition=0:normalize=0,'
            'alimiter=limit=0.95:attack=5:release=50:level=0:latency=1[a]')


def _soundtrack(folder, voice, music, duration, volume, ducking, ffmpeg, ffprobe):
    spoken = folder / 'narration.m4a' if voice else None
    bed = folder / 'music.m4a' if music else None
    command = _command(ffmpeg)
    options = ['-vn', '-t', f'{duration:.9f}', *_AUDIO]
    processing = dict(music_ducking_applied=bool(spoken and bed and ducking),
                      amix_normalize=False, limiter=None, narration_level=None)
    if spoken:
        _, voice_channels = _audio_stream(voice, ffprobe)
        merchant.run([*command, *_LOCAL, '-i', str(voice), '-map', '0:a:0',
                      '-af', 'aresample=48000:async=1:first_pts=0,apad',
                      *options, str(spoken)])
        processing['narration_level'] = narration_level(spoken, ffmpeg)
        gain = processing['narration_level']['gain_db']
    if bed:
        _, music_channels = _audio_stream(music, ffprobe)
        merchant.run([*command, *_LOCAL, '-stream_loop', '-1', '-i', str(music),
                      '-map', '0:a:0', '-af', f'aresample=48000:first_pts=0,volume={volume}',
                      *options, str(bed)])
    soundtrack = spoken or bed
    if spoken and bed:
        processing['limiter'] = dict(auto_level=False, latency_compensated=True, limit=.95)
        soundtrack = folder / 'soundtrack.m4a'
        filters = audio_mix_filter(ducking, gain, max(voice_channels, music_channels) > 1)
        merchant.run([*command, *_LOCAL, '-i', str(spoken), *_LOCAL, '-i', str(bed),
                      '-filter_complex', filters, '-map', '[a]', *options, str(soundtrack)])
    elif spoken and gain:
        # Keep raw narration available for the volume sliders and downloadable kit.
        soundtrack = folder / 'soundtrack.m4a'
        merchant.run([*command, *_LOCAL, '-i', str(spoken), '-af', f'volume={gain:.2f}dB',
                      *options, str(soundtrack)])
    return soundtrack, dict(narration=spoken.name if spoken else None,
                            music=bed.name if bed else None, music_volume=volume,
                            music_ducking=ducking, audio_processing=processing)


def compose(folder, mode, speaker, clips, specs, narration, music, intro_seconds,
            intro_text, outro_text, ratio, music_volume, facts, ffmpeg, ffprobe,
            progress, *, plan, caption_size=16, music_ducking=True):
    """Render the plan checked by promo.make_plan, without re-probing the cut list."""
    folder = Path(folder).resolve()
    shots, duration = plan
    caption_size = number(caption_size, '字幕字号')
    if not 10 <= caption_size <= 24:
        raise ValueError('字幕字号须为 10～24。')
    volume = number(music_volume, '配乐音量')
    if not 0 <= volume <= .5:
        raise ValueError('配乐音量须为 0～50%。')
    ducking = music_ducking_enabled(music_ducking)
    width, height = size_for(mode, speaker, clips, ratio, ffprobe)
    _frame_plan(shots, duration)
    captions = write_captions(folder, shots, intro_text, outro_text)
    for i, shot in enumerate(shots, 1):
        source = speaker if shot['kind'] == 'speaker' else clips[shot['source_index']]
        length = shot.get('source_duration', shot['duration'])
        # Hold the last frame for fractional cuts and short audio codec padding.
        filters = (f'trim=duration={length:.9f},setpts=PTS-STARTPTS,'
                   f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                   f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},'
                   'format=yuv420p,tpad=stop_mode=clone:stop=-1')
        merchant.run([*_command(ffmpeg), *_LOCAL, '-ss', str(shot['source_start']),
                      '-i', str(source), '-map', '0:V:0', '-an', '-vf', filters,
                      '-frames:v', str(shot['frames']), *_VIDEO, str(folder / shot['file'])])
        progress(5 + int(65*i/len(shots)), f'已处理 {i}/{len(shots)} 个画面')

    visual = join_pictures(folder, shots, ffmpeg)
    progress(76, '正在处理声音…')
    voice = speaker if mode == 'speaker' else narration
    soundtrack, audio = _soundtrack(folder, voice, music, duration, volume, ducking, ffmpeg, ffprobe)
    output = folder / 'promo-final.mp4'
    command = [*_command(ffmpeg), *_LOCAL, '-i', str(visual)]
    if soundtrack:
        command += [*_LOCAL, '-i', str(soundtrack), '-map', '0:v:0', '-map', '1:a:0', '-c:a', 'copy']
    else:
        command += ['-map', '0:v:0', '-an']
    if captions:
        style = (f'FontName=Microsoft YaHei,Fontsize={caption_size:g},'
                 'Outline=1,Shadow=0,MarginV=28')
        command += ['-vf', f"subtitles=captions.srt:force_style='{style}'", *_VIDEO]
    else:
        command += ['-c:v', 'copy']
    progress(87, '正在导出宣传片…')
    merchant.run([*command, '-movflags', '+faststart', str(output)], cwd=folder)

    manifest = dict(version=2, mode=mode, duration=duration, width=width, height=height,
                    ratio=ratio, fps=FPS, shots=shots, merchant=facts,
                    captions='captions.srt' if captions else None, caption_size=caption_size, **audio)
    (folder / 'edit.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    details = ''.join(f'{key}：{value}\n' for key, value in facts.items() if value)
    (folder / '商家信息.txt').write_text(details, encoding='utf-8')
    (folder / '剪辑说明.txt').write_text(
        '用 promo-final.mp4 预览成片。按 edit.json 的顺序和时间在剪辑软件中排列 cut-*.mp4。\n'
        '这些镜头不带声音和字幕。如有旁白、配乐和字幕，请分别导入 narration.m4a、music.m4a 和 captions.srt。\n'
        '含转场的项目可直接使用 visual.mp4 作为无字幕画面。\n', encoding='utf-8')
    progress(95, '宣传片已合成，正在保存结果…')
    return output
