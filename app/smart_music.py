"""Select continuous musical passages for the hook and story beats of a promo."""
import collections
import functools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
from pathlib import Path

import music_catalog


# 40 ms frames; broadband, bass and treble envelopes are measured inside ffmpeg.
FPS = 25
WINDOW = 2
PROFILE_VERSION = 1
PROFILE_LOCK = threading.Lock()
AUDIO_FILTER = (
    'aformat=sample_rates=8000:channel_layouts=mono,asplit=3[full][bass][high];'
    '[bass]lowpass=f=180[lo];[high]highpass=f=1500[hi];'
    '[full][lo][hi]join=inputs=3:channel_layout=2.1:map=0.0-FL|1.0-FR|2.0-LFE,'
    'asetnsamples=n=320:p=0,astats=metadata=1:reset=1:measure_perchannel=RMS_level:'
    'measure_overall=none,ametadata=mode=print:file=pipe\\\\:1'
)
RMS_ROW = re.compile(rb'lavfi\.astats\.[123]\.RMS_level=([^\r\n]+)')


def unit(x):
    return max(0., min(1., x))


def audio_profile(path, executable):
    command = [executable, '-nostdin', '-v', 'error', '-t', '600', '-i', str(path),
               '-filter_complex', AUDIO_FILTER, '-f', 'null', '-']
    try:
        proc = subprocess.run(command, capture_output=True, timeout=80)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('无法分析曲库音频，请检查工作台的 FFmpeg。') from exc
    values = [max(-80., float(x)) for x in RMS_ROW.findall(proc.stdout)]
    if proc.returncode or len(values) < FPS * 3 // 2 or len(values) % 3:
        raise ValueError('这首音乐未能解码，无法匹配节奏。')
    level, bass, treble = values[::3], values[1::3], values[2::3]
    if max(level) < -55.:
        raise ValueError('这首音乐没有可用的有声音频。')
    attacks = [0.] * len(level)
    for i in range(1, len(level)):
        if level[i] > -46:
            attacks[i] = (.50 * max(0, bass[i] - bass[i-1])
                          + .35 * max(0, treble[i] - treble[i-1])
                          + .15 * max(0, level[i] - level[i-1]))
    # Locate a repeating beat by onset-envelope autocorrelation (75–167 BPM).
    avg = statistics.mean(attacks)
    env = [min(13., v) - avg for v in attacks]
    variance = max(.001, sum(v*v for v in env))
    scores = []
    for lag in range(9, 21):
        corr = sum(a * b for a, b in zip(env[lag:], env)) / variance
        scores.append((corr, lag))
    confidence, lag = max(scores)
    tempo = 60 * FPS / lag if confidence > .09 else 0.
    bins = []
    for j in range(0, len(level), WINDOW * FPS):
        stop = min(len(level), j + WINDOW * FPS)
        # A strong, audible onset near the window start is the musical in-point.
        onset = max(range(j, min(stop, j + FPS)), key=lambda i: attacks[i])
        body = level[j:stop]
        brightness = [hi - vol for hi, vol in zip(treble[j:stop], body) if vol > -46]
        bins.append([round(onset / FPS, 2), round(statistics.mean(body), 2),
                     round(statistics.mean(min(12., a) for a in attacks[j:stop]), 3),
                     round(statistics.mean(brightness) if brightness else -35., 2),
                     round(sum(v < -43 for v in body) / len(body), 3)])
    return {'tempo': round(tempo), 'bins': bins}


@functools.lru_cache(maxsize=96)
def cached_profile(path, size, modified_ns, cache_dir, ffmpeg):
    cache_file = cache_dir / (path.stem + '.json')
    stamp = [PROFILE_VERSION, size, modified_ns, str(path)]
    with PROFILE_LOCK:
        try:
            saved = json.loads(cache_file.read_text(encoding='utf-8'))
            if saved.get('stamp') == stamp and saved.get('profile', {}).get('bins'):
                return saved['profile']
        except (ValueError, OSError, AttributeError):
            pass
        profile = audio_profile(path, ffmpeg)
        temp = None
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', dir=cache_dir, encoding='utf-8', delete=False) as writer:
                temp = Path(writer.name)
                json.dump({'stamp': stamp, 'profile': profile}, writer, separators=(',', ':'))
            os.replace(temp, cache_file)
        except OSError:
            pass  # The in-memory cache remains usable on read-only installations.
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return profile


# These groups cover visual shot tags as well as what the narrator actually says.
# Unknown scenes keep a general role and use edit pace to adjust the score.
SCENES = {
    '制作过程': ('process', 'action', 'cooking', 'workshop', '工序', '制作', '翻炒', '翻锅',
             '爆炒', '热锅', '锅气', '猛火', '刀工', '手工', '拉花', '施工', '快切', '冲刺', '操作'),
    '成品展示': ('product', 'dish', 'showcase', '成品', '菜品', '上桌', '出锅', '摆盘',
             '装盘', '成盘', '产品', '搭配', '陈列', '成色', '招牌菜', '细节', '特写', '材质',
             '转盘', '菜色', '汤品', '点心', '蒸笼', '盛汤', '配饰', '货架', '样品'),
    '空间氛围': ('environment', 'space', 'ambience', 'interior', '门头', '院子', '环境', '庭院',
             '氛围', '灯光', '风景', '慢慢', '夜景', '店内', '全景', '餐厅', '落座', '坐下来',
             '用餐', '聚餐', '顾客体验', '休息区', '客座', '会客', '围坐', '闲聊'),
    '人物讲述': ('person', 'service', 'talking', '口播', '讲述', '介绍', '老板', '接待', '人物',
             '采访', '讲解', '服务', '团队', '探访'),
    '到店邀约': ('invite', 'offer', '到店', '来试', '来尝', '想见的人', '预约', '评论',
             '进店', '约上', '下单', '想尝', '想先尝', '团购', '收藏', '欢迎你'),
}
TARGET = {
    '开场钩子': (.86, .75), '制作过程': (.76, .65), '成品展示': (.56, .60),
    '空间氛围': (.33, .43), '人物讲述': (.40, .42), '到店邀约': (.50, .55),
    '场景展开': (.58, .50), '结尾收束': (.39, .47),
}


def category(text):
    ranked = [(sum(text.count(word) for word in words), name) for name, words in SCENES.items()]
    count, name = max(ranked, key=lambda item: item[0])
    return name if count else ''


def number(value, label):
    try:
        n = float(value)
        if isinstance(value, bool) or not math.isfinite(n) or abs(n) > 3600:
            raise ValueError()
        return n
    except (TypeError, ValueError):
        raise ValueError(f'{label}无效。') from None


def timeline(shots, narration, duration):
    if not isinstance(shots, list) or len(shots) > 512:
        raise ValueError('镜头列表无效。')
    events, starts, cursor = [], [], 0.
    for row in shots:
        if not isinstance(row, dict):
            raise ValueError('镜头信息无效。')
        length = number(row.get('duration'), '镜头时长')
        start = number(row.get('timeline_start', cursor), '镜头起点')
        if length <= 0 or start < 0 or (starts and start < starts[-1]):
            raise ValueError('镜头时间顺序无效。')
        text = ' '.join(str(row.get(key) or '')[:500] for key in
                        ('scene', 'name', 'source', 'category', 'role', 'title', 'caption', 'narration', 'speech'))
        events.append((start, start + length, category(text.lower())))
        starts.append(start)
        cursor = start + length
    total = round(number(duration, '成片时长') if duration is not None else cursor, 3)
    if not 0 < total <= 180.5:
        raise ValueError('请先安排 180 秒以内的实拍画面。')
    cue_starts = []
    if isinstance(narration, str):
        sentences = [s for s in re.split(r'[。！？!?；;\n]+', narration[:12000]) if s.strip()]
        count = sum(len(s) for s in sentences) or 1
        char = 0
        for sentence in sentences:
            start = total * char / count
            char += len(sentence)
            events.append((start, total * char / count, category(sentence.lower())))
    elif isinstance(narration, list) and len(narration) <= 600:
        for cue in narration:
            if not isinstance(cue, dict):
                raise ValueError('旁白时间轴无效。')
            start, end = number(cue.get('start'), '旁白起点'), number(cue.get('end'), '旁白终点')
            if start < 0 or end <= start:
                raise ValueError('旁白时间轴无效。')
            events.append((start, end, category(str(cue.get('text') or '')[:1000].lower())))
            cue_starts.append(start)
    else:
        raise ValueError('旁白格式无效。')
    return total, sorted(set(t for t in starts if 0 < t < total)), cue_starts, events


def scene_mix(events, left, right):
    weights = collections.Counter()
    for start, stop, scene in events:
        if scene and start < right and stop > left:
            weights[scene] += min(stop, right) - max(start, left)
    total = sum(weights.values()) or 1
    return {key: weight / total for key, weight in weights.items()}


def sections(shots, narration, duration):
    total, cuts, cues, events = timeline(shots, narration, duration)
    visuals = events[:len(shots)]
    count = 1
    if total >= 19:
        count = 2 if total < 41 else min(6, 3 + int((total-41) // 24))
    elif total >= 15 and len(shots) >= 4:
        # Short store promos can still turn from a hook to a visit/invitation.
        # Talk cue rows have no footage locations. Keep their existing pacing.
        scenes = {str(s['scene']).strip() for s in shots if 'source_start' in s and s.get('scene')}
        if len(scenes) >= 3:
            count = 2
    # Keep long takes intact unless the spoken story supplies real section starts.
    candidates = cuts or sorted(set(t for t in cues if 0 < t < total))
    boundaries = [0.]
    for part in range(1, count):
        target = total * (part / count + (.105 if count == 2 else .025))
        min_span = min(6., total / (count + 1))
        possible = [t for t in candidates if boundaries[-1] + min_span <= t <= total - min_span * (count-part)]
        if not possible:
            continue
        def cut_score(t):
            before, after = scene_mix(events, t-4.2, t), scene_mix(events, t, t+4.2)
            change = (1 - sum(min(v, after.get(k, 0)) for k, v in before.items())
                      if before and after else 0)
            distance = abs(t-target) / (total/count)
            speech_cut = any(abs(c-t) < .45 for c in cues)
            # A transition from a demonstration to people's experience (or an
            # invitation) deserves a new musical chapter. Award the first shot
            # that *shows* it, and require it to last beyond a single cutaway.
            previous = scene_mix(visuals, t-.15, t)
            current = scene_mix(visuals, t, t+.15)
            following = scene_mix(visuals, t, t+3.)
            arrival = 0.
            if previous and current:
                old = max(previous, key=previous.get)
                new = max(current, key=current.get)
                experiential = {'空间氛围', '人物讲述', '到店邀约'}
                if old != new and ((old in experiential) != (new in experiential)):
                    arrival = following.get(new, 0.)
            return .84 * change + .82 * arrival + .12 * speech_cut - 1.55 * distance
        boundaries.append(max(possible, key=cut_score))
    boundaries.append(total)
    result = []
    for idx, (left, right) in enumerate(zip(boundaries, boundaries[1:])):
        mix = scene_mix(events, left, right)
        dominant = max(mix, key=mix.get) if mix else ''
        role = '开场钩子' if idx == 0 else (dominant or ('结尾收束' if right == total else '场景展开'))
        energy, brightness = TARGET[role]
        if idx == 0 and dominant:
            # A quiet courtyard reveal can still hook without a hard beat.
            energy = .69 * energy + .31 * TARGET[dominant][0]
        density = sum(left < t < right for t in cuts) / (right - left)
        energy = unit(energy + .14 * (unit(density) - .45))
        result.append((round(left, 3), round(right, 3), role, energy, brightness))
    return result


def best_passage(profile, length, track_duration, energy, brightness):
    bins = profile['bins']
    available = min(track_duration, len(bins) * WINDOW)
    scores = []
    for i, part in enumerate(bins):
        offset = part[0]
        if offset + length + .65 > available:
            continue
        region = bins[i:min(len(bins), math.ceil((offset + length) / WINDOW))]
        level, drive, color, quiet = (statistics.mean(bin_[k] for bin_ in region) for k in (1, 2, 3, 4))
        pulse = unit((drive - .70) / 2.7)
        level_energy = unit((level + 29.) / 19.)
        tempo = unit((profile['tempo'] - 65) / 92) if profile['tempo'] else .45
        region_energy = .42 * pulse + .32 * level_energy + .26 * tempo
        region_color = unit((color + 27) / 20)
        # Give quiet trailing bars, silent intros and unstable levels a cost.
        variation = statistics.pstdev(bin_[1] for bin_ in region)
        cost = (1.5 * abs(region_energy-energy) + .50 * abs(region_color-brightness)
                + quiet * 2.4 + .018 * max(0., variation - 3.)
                + .02 * min(1., offset / max(1., available)))
        scores.append((cost, offset))
    if scores:
        return min(scores)
    # Prefer sufficiently long tracks; if the pool only has short jingles the
    # mixer can repeat one from its beginning.
    return (3 + max(0., length - available) / max(1., length), 0.)


def plan_music(shots, *, include_operator=False, customer=False, narration='', duration=None, ffmpeg=None):
    structure = sections(shots, narration, duration)
    catalog = music_catalog.customer_presets() if customer else music_catalog.list_presets(include_operator=include_operator)
    tracks = catalog['tracks']
    if not tracks:
        raise ValueError('当前可用曲库为空，请先添加背景音乐。')
    executable = ffmpeg or os.getenv('FFMPEG_PATH') or os.getenv('FFMPEG') or shutil.which('ffmpeg')
    if not executable:
        try:
            import imageio_ffmpeg
            executable = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            raise ValueError('分析背景音乐需要 FFmpeg。') from None
    cache = music_catalog.operator_folder().parent.parent / '.runtime' / 'smart-music-analysis'
    candidates = []
    for track in tracks:
        try:
            path = music_catalog.catalog_audio(track) if customer else music_catalog.resolve_preset(
                track['id'], public_only=not include_operator)
            stat = path.stat()
            profile = cached_profile(path, stat.st_size, stat.st_mtime_ns, cache, executable)
            candidates.append((track['id'], track['duration'], profile))
        except (OSError, ValueError):
            continue
    if not candidates:
        raise ValueError('可用曲目均未能分析，请检查曲库文件和 FFmpeg。')
    segments, used = [], []
    for start, end, role, energy, brightness in structure:
        ranked = []
        for track_id, length, profile in candidates:
            cost, offset = best_passage(profile, end - start, float(length), energy, brightness)
            if used and track_id == used[-1] and len(candidates) > 1:
                cost += 1.8
            cost += .18 * used.count(track_id)
            ranked.append((cost, track_id, offset))
        options = [{'track_id': track_id, 'offset': offset} for _, track_id, offset in sorted(ranked)]
        segments.append({'start': start, 'end': end, 'role': role, **options[0], 'alternatives': options[1:]})
        used.append(options[0]['track_id'])
    return {'version': 1, 'duration': structure[-1][1], 'segments': segments}
