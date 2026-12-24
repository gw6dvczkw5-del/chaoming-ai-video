"""Measure a reference video's pacing and fit it to the producer's selected clips."""
import itertools
import json
import math
import re
import statistics
import subprocess
import time
from pathlib import Path


FPS = 6
WIDTH, HEIGHT = 12, 8
FRAME_BYTES = WIDTH * HEIGHT * 3
MAX_SECONDS = 300
INPUT_LIMITS = ['-protocol_whitelist', 'file', '-format_whitelist', 'mov,matroska,webm,avi']


def _run(tool, options, deadline):
    if not tool:
        raise ValueError('工作台缺少 FFmpeg 或 ffprobe，无法分析参考视频。')
    try:
        result = subprocess.run([str(tool), *options], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=max(.1, min(75, deadline - time.monotonic())),
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('视频读取超时或解码器不可用，请换一段较短的 MP4 重试。') from exc
    if result.returncode:
        raise ValueError('视频无法解码，请选择可以正常播放的 MP4、MOV、WebM 或 AVI。')
    return result


def _seconds(value):
    try:
        result = float(value)
        return result if math.isfinite(result) and result > 0 else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def _probe(srv, path, deadline):
    result = _run(srv.FFPROBE, ['-v', 'error', *INPUT_LIMITS, '-show_entries',
                  'format=duration:stream=index,codec_type,duration,width,height:stream_disposition=attached_pic',
                  '-of', 'json', '-i', str(path)], deadline)
    metadata = json.loads(result.stdout)
    streams = metadata.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'
                  and not s.get('disposition', {}).get('attached_pic')), None)
    if not video or not video.get('width') or not video.get('height'):
        raise ValueError('文件没有可分析的视频画面。')
    if video['width'] * video['height'] > 36_000_000:
        raise ValueError('视频分辨率过高，请换一份较小的文件后重试。')
    duration = _seconds(video.get('duration')) or _seconds(metadata.get('format', {}).get('duration'))
    if not duration:
        raise ValueError('无法读取视频时长。')
    return duration, any(s.get('codec_type') == 'audio' for s in streams), video['index']


def _read_frames(srv, path, stream_index, fps, start, length, deadline):
    args = ['-v', 'error', '-nostdin', '-threads', '2', *INPUT_LIMITS, '-ss', str(start),
            '-i', str(path), '-map', f'0:{stream_index}', '-t', str(length),
            '-frames:v', str(max(1, math.ceil(length * fps))), '-an', '-sn', '-dn',
            '-vf', f'fps={fps}:round=up,scale={WIDTH}:{HEIGHT}:flags=area',
            '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1']
    raw = _run(srv.FFMPEG, args, deadline).stdout
    return [raw[i:i + FRAME_BYTES] for i in range(0, len(raw) - FRAME_BYTES + 1, FRAME_BYTES)]


def _difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255)


def _fade_shoulder(frames, levels, dark, direction):
    """Walk out of black while the same image gets progressively brighter."""
    pos = dark
    steps = []
    while 0 <= pos + direction < len(frames):
        other = pos + direction
        dim, bright = levels[pos], levels[other]
        gain = bright - dim
        if gain < 1 or (len(steps) >= 2 and gain > max(15, 2.8 * max(steps[-2:]))):
            break
        # A cut into another colour or composition can also raise the mean.
        # Compare at equal brightness before including that edge in a fade.
        scale = dim / bright
        residual = sum(abs(a - b * scale) for a, b in zip(frames[pos], frames[other])) / FRAME_BYTES
        if residual > max(4, dim * .3):
            break
        steps.append(gain)
        pos = other
    # Require a lit shot and an intermediate exposure on each accepted ramp.
    if levels[pos] < 32 or len(steps) < 2 or max(steps) > .76 * sum(steps):
        return dark
    return pos


def _fade_boundaries(frames, duration):
    levels = [sum(frame) / FRAME_BYTES for frame in frames]

    def near_black(i):
        return levels[i] <= 7 and max(frames[i]) <= 24

    cuts, ramp_edges = [], set()
    for black, indices in itertools.groupby(range(len(frames)), key=near_black):
        if not black:
            continue
        run = list(indices)
        first, last = run[0], run[-1]
        left = _fade_shoulder(frames, levels, first, -1)
        right = _fade_shoulder(frames, levels, last, 1)
        if left < first and right > last:
            midpoint = round((first + last) / (2 * FPS), 3)
            if .45 <= midpoint <= duration - .45:
                cuts.append(midpoint)
        elif first != 0 and last != len(frames) - 1:
            continue
        # Includes a fade at the start or end, which makes no new shot.
        ramp_edges.update(range(left + 1, right + 1))
    return cuts, ramp_edges


def _shot_boundaries(frames, duration, *, ramp_edges=()):
    changes = [0.0]
    for previous, current in zip(frames, frames[1:]):
        brightness = (sum(previous) + sum(current)) / (2 * len(current) * 255)
        # Preserve differences in dark footage while limiting gain on sensor noise.
        changes.append(_difference(previous, current) / min(.36, max(.17, brightness)))
    cuts = []
    for i in range(1, len(changes)):
        if i in ramp_edges:
            continue
        at = i / FPS
        floor = statistics.median(changes[max(0, i - 6):i] + changes[i + 1:i + 7])
        if changes[i] < max(.31, floor * 2.4) or duration - at < .45:
            continue
        impact = _difference(frames[i - 1], frames[i])
        if i + 1 < len(frames) and _difference(frames[i - 1], frames[i + 1]) < impact * .35:
            continue  # A single-frame flash returns to the same image.
        if i > 1 and _difference(frames[i - 2], frames[i]) < impact * .35:
            continue
        if at - (cuts[-1] if cuts else 0) >= .45:
            cuts.append(round(at, 3))
    return cuts


def _content_end(frames, duration, cuts, source_info):
    if not source_info or source_info.get('platform') != 'douyin':
        return duration
    advertised = _seconds(source_info.get('platform_duration'))
    if not advertised or not 1.5 <= duration - advertised <= 5.0:
        return duration
    if not any(abs(at - advertised) <= .25 for at in cuts):
        return duration
    # Allow a brief animated logo entrance, then require a stable last second.
    tail = frames[math.ceil((advertised + (duration - advertised) * .5) * FPS):]
    if len(tail) < 5 or max(_difference(tail[0], frame) for frame in tail) > .018:
        return duration
    return round(advertised, 3)


def _pauses(srv, path, duration, deadline):
    result = _run(srv.FFMPEG, ['-hide_banner', '-nostats', '-nostdin', *INPUT_LIMITS,
                  '-i', str(path), '-map', '0:a:0', '-t', str(duration), '-vn',
                  '-af', 'silencedetect=noise=-35dB:d=0.45', '-f', 'null', '-'], deadline)
    start, pauses = None, []
    for kind, stamp in re.findall(rb'silence_(start|end):\s*(-?[\d.]+)', result.stderr):
        stamp = round(max(0.0, min(duration, float(stamp))), 3)
        if kind == b'start':
            start = stamp
        elif start is not None and stamp > start:
            pauses.append({'start': start, 'end': stamp})
            start = None
    if start is not None and duration > start:
        pauses.append({'start': start, 'end': duration})
    return pauses


def _slots(boundaries, count):
    spans = list(zip(boundaries, boundaries[1:]))
    if len(spans) > count:
        edges = [boundaries[round(i * len(spans) / count)] for i in range(count + 1)]
        return list(zip(edges, edges[1:]))
    pieces = [1] * len(spans)
    for _ in range(count - len(spans)):
        i = max(range(len(spans)), key=lambda j: (spans[j][1] - spans[j][0]) / pieces[j])
        pieces[i] += 1
    slots = []
    for (start, end), n in zip(spans, pieces):
        edges = [round(start + (end - start) * i / n, 3) for i in range(n + 1)]
        slots.extend(zip(edges, edges[1:]))
    return slots


def _pick_samples(srv, clip, deadline):
    path = clip.get('_path')
    if not isinstance(path, Path):
        return []
    actual, _, stream_index = _probe(srv, path, deadline)
    clip['duration'] = min(actual, clip['duration']) if clip['duration'] else actual
    samples = []
    for fraction in (.15, .5, .85):
        at = round(max(0, min(clip['duration'] * fraction, clip['duration'] - .5)), 3)
        if samples and at - samples[-1][0] < .25:
            continue
        frames = _read_frames(srv, path, stream_index, 4, at, .51, deadline)
        if frames:
            samples.append((at, frames[0], _difference(frames[0], frames[-1])))
    if not samples:
        raise ValueError('未能读取所选门店素材的画面，请从素材库重新选取。')
    return samples


def _validated(clips):
    if not isinstance(clips, list) or not clips:
        raise ValueError('请先选择本店实拍素材。')
    keys, result = set(), []
    for clip in clips:
        if not isinstance(clip, dict):
            raise ValueError('素材信息无效，请重新选择。')
        key = clip.get('key')
        if not isinstance(key, str) or not key or len(key) > 200 or key in keys:
            raise ValueError('所选素材标识重复或无效，请重新选择。')
        keys.add(key)
        result.append({**clip, 'duration': _seconds(clip.get('duration'))})
    return result


def _make_plan(spans, ordered, centers):
    caps = [min(3000, math.floor(c['duration'] * 100 + .00001)) for c in ordered]
    if min(caps) < 50 or sum(caps) < 400:
        raise ValueError('每段实拍至少需 0.5 秒，所选素材合计至少需 4 秒。请补充素材后重试。')
    lengths = [min(cap, max(50, round((end - start) * 100))) for cap, (start, end) in zip(caps, spans)]
    # Keep the reference running time wherever other selected shots have room.
    target = max(400, min(sum(caps), round(spans[-1][1] * 100)))
    remaining = target - sum(lengths)
    if remaining > 0:
        for i in sorted(range(len(caps)), key=lambda j: caps[j] - lengths[j], reverse=True):
            extra = min(remaining, caps[i] - lengths[i])
            lengths[i] += extra
            remaining -= extra
    elif remaining < 0:
        for i in sorted(range(len(caps)), key=lambda j: lengths[j], reverse=True):
            trim = min(-remaining, lengths[i] - 50)
            lengths[i] -= trim
            remaining += trim
    plan = []
    for i, (clip, span, center) in enumerate(zip(ordered, spans, centers)):
        length = lengths[i] / 100
        last = math.floor(max(0, clip['duration'] - length) * 100 + .00001) / 100
        start = min(last, max(0.0, round(center - length / 2, 2)))
        plan.append({'key': clip['key'], 'name': str(clip.get('name', ''))[:255],
                     'start': start, 'duration': length, 'source_duration': clip['duration'], 'reference_start': span[0],
                     'reference_end': span[1]})
    return plan


def reorder_plan(plan, clips, keys):
    existing = {item['key']: item for item in plan}
    by_key = {item['key']: item for item in _validated(clips)}
    if len(keys) != len(existing) or set(keys) != set(existing) or set(keys) != set(by_key):
        raise ValueError('建议顺序与本片所选素材不一致。')
    for key in keys:
        by_key[key]['duration'] = existing[key]['source_duration']
    return _make_plan([(item['reference_start'], item['reference_end']) for item in plan],
                      [by_key[key] for key in keys],
                      [existing[key]['start'] + existing[key]['duration'] / 2 for key in keys])


def measure_reference(srv, path, *, source_info=None, deadline=None):
    """Read and measure only the reference. The editor also uses the decoded frames for matching."""
    if deadline is None:
        deadline = time.monotonic() + 150
    duration, has_audio, stream_index = _probe(srv, path, deadline)
    if not .5 <= duration <= MAX_SECONDS + 5:
        raise ValueError('请选择 0.5 秒到 5 分钟的参考视频。')
    duration = round(duration, 3)
    frames = _read_frames(srv, path, stream_index, FPS, 0, duration, deadline)
    if len(frames) < max(1, math.floor(duration * FPS) - 2):
        raise ValueError('参考视频未能完整读取，请检查文件或重新上传。')
    all_cuts = _shot_boundaries(frames, duration)
    content_end = _content_end(frames, duration, all_cuts, source_info)
    if content_end > MAX_SECONDS:
        raise ValueError('请选择 5 分钟以内的参考视频。')
    content_frames = frames[:math.ceil(content_end * FPS)]
    fade_cuts, ramp_edges = _fade_boundaries(content_frames, content_end)
    hard_cuts = _shot_boundaries(content_frames, content_end, ramp_edges=ramp_edges) if ramp_edges else all_cuts
    cuts = sorted([at for at in hard_cuts if at < content_end - .4] + fade_cuts)
    boundaries = [0.0, *cuts, content_end]
    pauses = _pauses(srv, path, content_end, deadline) if has_audio else []
    notes = ['按每秒 6 帧估算画面切点，快速动作与很短的转场可能影响判断。']
    if content_end < duration:
        notes.append(f'抖音标注主片 {content_end:g} 秒，片末切换后画面静止，排镜已略过约 {duration - content_end:.1f} 秒的片尾。')
    shots = [{'start': a, 'end': b, 'duration': round(b - a, 3)}
             for a, b in zip(boundaries, boundaries[1:])]
    return {'reference_duration': duration, 'content_duration': content_end, 'has_audio': has_audio,
            'cuts': cuts, 'fade_cuts': fade_cuts, 'pauses': pauses, 'shots': shots, 'notes': notes}, frames


def _assignment(pairings):
    """Return the lowest total shot cost without enumerating large permutations."""
    n = len(pairings)
    if n <= 6:  # Preserve the exact tie order of the original short edits.
        return min(itertools.permutations(range(n)),
                   key=lambda seq: sum(pairings[i][j][0] for i, j in enumerate(seq)))
    # Hungarian assignment. Index 0 denotes the unmatched column.
    row_price, col_price = [0.] * (n + 1), [0.] * (n + 1)
    matched, previous = [0] * (n + 1), [0] * (n + 1)
    for row in range(1, n + 1):
        matched[0] = row
        slack, used = [math.inf] * (n + 1), [False] * (n + 1)
        col = 0
        while matched[col]:
            used[col] = True
            i = matched[col]
            delta, next_col = math.inf, 0
            for j in range(1, n + 1):
                if used[j]:
                    continue
                cost = pairings[i - 1][j - 1][0] - row_price[i] - col_price[j]
                if cost < slack[j]:
                    slack[j], previous[j] = cost, col
                if slack[j] < delta:
                    delta, next_col = slack[j], j
            if not math.isfinite(delta):
                raise ValueError('镜头配对数据无效，请检查实拍素材。')
            for j in range(n + 1):
                if used[j]:
                    row_price[matched[j]] += delta
                    col_price[j] -= delta
                else:
                    slack[j] -= delta
            col = next_col
        while col:
            matched[col] = matched[previous[col]]
            col = previous[col]
    order = [0] * n
    for j in range(1, n + 1):
        order[matched[j] - 1] = j - 1
    return tuple(order)


def analyze(srv, path, clips, *, source_info=None):
    deadline = time.monotonic() + 150
    clips = _validated(clips)
    measured, frames = measure_reference(srv, path, source_info=source_info, deadline=deadline)
    content_end = measured['content_duration']
    spans = _slots([0.0, *measured['cuts'], content_end], len(clips))
    samples = [_pick_samples(srv, clip, deadline) for clip in clips]
    pairings = []
    for slot, (a, b) in enumerate(spans):
        index = min(len(frames) - 1, round((a + b) / 2 * FPS))
        target = frames[index]
        motion = _difference(target, frames[min(index + 2, len(frames) - 1)])
        pairs = []
        for j, (clip, options) in enumerate(zip(clips, samples)):
            desired = b - a
            mismatch = max(0, desired - min(30, clip['duration'])) / desired
            if options:
                score, center = min((_difference(frame, target) + .4 * abs(change - motion), at)
                                    for at, frame, change in options)
            else:
                score, center = 0.0, _seconds(clip.get('start')) + desired / 2
            pairs.append((score + .35 * mismatch + .008 * abs(slot - j), center))
        pairings.append(pairs)
    order = _assignment(pairings)
    plan = _make_plan(spans, [clips[j] for j in order],
                      [pairings[i][j][1] for i, j in enumerate(order)])
    total = round(sum(item['duration'] for item in plan), 2)
    notes = measured['notes']
    if all(samples):
        notes.append('本店素材已按抽样画面的色彩、明暗分布、运动变化及可用时长匹配。')
    else:
        notes.append('缺少取样画面的素材按可用时长与原有顺序安排。')
    if len(spans) != len(measured['shots']):
        notes.append(f'按本片 {len(clips)} 段素材重新分配了参考镜头的时间。')
    if abs(total - content_end) > .1:
        notes.append(f'按素材长度和制作时长调整，本片预计 {total:g} 秒。')
    return {**measured, 'plan': plan, 'total_duration': total}
