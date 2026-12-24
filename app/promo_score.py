"""Render a shot-aligned score from the workbench music library."""
import math
import os
from pathlib import Path
import subprocess
import tempfile

import music_catalog


def seconds(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('配乐时间无效，请重新智能选曲。')
    return float(value)


def checked_segments(plan, duration, *, public_only=False):
    if not isinstance(plan, dict) or plan.get('version') != 1:
        raise ValueError('分段配乐方案无效，请重新智能选曲。')
    rows = plan.get('segments')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError('分段配乐方案无效，请重新智能选曲。')
    total = seconds(duration)
    declared = seconds(plan.get('duration'))
    # The picture renderer can keep up to 80 ms of narration at the tail.
    if not 0 < total <= 180.1 or abs(declared - total) > .09:
        raise ValueError('镜头总时长已经改变，请重新智能选曲。')
    library = music_catalog.customer_presets() if public_only else music_catalog.list_presets(include_operator=True)
    catalog = {t['id']: t for t in library['tracks']}
    segments = []
    previous_end = 0.
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError('分段配乐格式无效。')
        start, end, offset = (seconds(row.get(key)) for key in ('start', 'end', 'offset'))
        if abs(start - previous_end) > .012 or end - start < .25 or end > declared + .012:
            raise ValueError('配乐段落必须按顺序完整覆盖时间轴，请重新智能选曲。')
        key = row.get('track_id')
        track = catalog.get(key) if isinstance(key, str) else None
        if not track:
            raise ValueError(f'第 {index + 1} 段的配乐已移除，请单独换一首。')
        if not 0 <= offset < float(track['duration']):
            raise ValueError(f'第 {index + 1} 段的歌曲起点超出原曲。')
        path = music_catalog.catalog_audio(track) if public_only else music_catalog.resolve_preset(key)
        segments.append({'start': previous_end, 'end': end, 'offset': offset, 'track_id': key,
                         'name': track['name'], 'role': str(row.get('role', ''))[:60], 'path': path})
        previous_end = end
    if abs(previous_end - declared) > .012:
        raise ValueError('配乐段落尚未覆盖片尾，请重新智能选曲。')
    segments[-1]['end'] = total
    return segments


def render_music_bed(plan, duration, destination, ffmpeg, *, public_only=False):
    """Create a stereo WAV; incoming music starts at the displayed scene boundary.

    The old song plays briefly past the boundary so crossfades never shorten or
    shift the video. The main promo mixer handles narration ducking.
    """
    segments = checked_segments(plan, duration, public_only=public_only)
    command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    filters = []
    for index, segment in enumerate(segments):
        length = segment['end'] - segment['start']
        fade = 0.
        if index + 1 < len(segments):
            after = segments[index + 1]
            fade = min(.5, length / 2, (after['end'] - after['start']) / 2)
        segment['fade_to_next'] = fade
        needed = length + fade
        command.extend(['-protocol_whitelist', 'file,pipe', '-stream_loop', '-1', '-ss',
                        f"{segment['offset']:.6f}", '-t', f'{needed:.6f}', '-i', str(segment['path'])])
        # Consistent playback level between differently mastered MP3 excerpts.
        filters.append(f'[{index}:a:0]asetpts=PTS-STARTPTS,aformat=channel_layouts=stereo,'
                       f'loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,'
                       f'apad,atrim=end_sample={round(needed*48000)},asetpts=N/SR/TB[s{index}]')
    current = 's0'
    for index in range(1, len(segments)):
        fade = segments[index - 1]['fade_to_next']
        joined = f'join{index}'
        filters.append(f'[{current}][s{index}]acrossfade=d={fade:.6f}:c1=qsin:c2=qsin[{joined}]')
        current = joined
    tail = min(.35, duration / 4)
    filters.append(f'[{current}]apad,atrim=end_sample={round(duration*48000)},asetpts=N/SR/TB,'
                   f'afade=t=in:d=0.025,afade=t=out:st={duration-tail:.6f}:d={tail:.6f}[bed]')
    destination = Path(destination)
    with tempfile.NamedTemporaryFile(prefix='.score-', suffix='.wav', dir=destination.parent, delete=False) as out:
        temporary = Path(out.name)
    try:
        command.extend(['-filter_complex_threads', '1', '-filter_complex', ';'.join(filters),
                        '-map', '[bed]', '-ac', '2', '-ar', '48000', '-c:a', 'pcm_s16le', str(temporary)])
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            message = result.stderr.decode('utf-8', 'replace').strip()
            raise ValueError('分段配乐合成失败：' + message[-450:])
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {'version': 1, 'duration': duration, 'segments': [
        {k: v for k, v in segment.items() if k != 'path'} for segment in segments
    ]}
