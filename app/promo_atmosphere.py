"""Optional shot-synchronous ambience and export inspection for store promos only.

All media paths come from already resolved project assets. Nothing is uploaded.
An uncertain recording stays out of the mix. Explicit action cues may use
procedural foley when the actual recording is unsuitable.
"""
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import wave

try:
    import numpy as np
except ImportError:
    np = None

RATE = 48000
BLOCK = RATE // 25
_EFFECTS = {'water', 'pour', 'fire', 'fry', 'knife', 'door', 'serve'}
_EVENTS = _EFFECTS | {'crowd', 'ambient', 'none'}


def _run(exe, args, timeout):
    return subprocess.run([str(exe), *args], capture_output=True, timeout=timeout,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _decode(srv, path, start, duration):
    args = ['-nostdin', '-v', 'error', '-protocol_whitelist', 'file', '-ss', str(start),
            '-i', str(Path(path).resolve()), '-t', str(duration), '-map', '0:a:0',
            '-vn', '-ac', '1', '-af', 'aresample=48000:async=1:first_pts=0', '-f', 'f32le', '-']
    result = _run(srv.FFMPEG, args, 60)
    if result.returncode or not result.stdout:
        return None
    data = np.frombuffer(result.stdout, '<f4')
    return data if np.isfinite(data).all() else None


def _rms(x):
    return float(np.sqrt(np.mean(x * x)))


def _speech(x):
    # Silero VAD comes with faster-whisper. Never infer that a failed detector
    # means "silent". Only this on-device detector sees the recording.
    from faster_whisper.vad import get_speech_timestamps
    pcm = x[:len(x)//3*3].reshape(-1, 3).mean(axis=1)
    # Test both the original level and boosted quiet voices. The slightly
    # higher threshold after amplification avoids isolated water transients.
    boosted = np.clip(pcm / max(.0001, 8 * _rms(pcm)), -1., 1.)
    return any(get_speech_timestamps(signal, threshold=threshold, min_silence_duration_ms=130,
                                     speech_pad_ms=40) for signal, threshold in ((pcm,.22), (boosted,.28)))


def _reject(x):
    if x is None or len(x) < BLOCK * 5:
        return '没有可用音轨'
    if _rms(x) < .001 or np.max(np.abs(x)) < .005:
        return '原声太轻'
    if (np.abs(x) >= .995).mean() >= .0005:
        return '原声有削波'
    # Exclude tonal beds, a common source of double background music. Measure
    # active 40 ms windows only. Keep noisy textures such as a running fountain.
    blocks = x[:len(x)//BLOCK*BLOCK].reshape(-1, BLOCK)
    energy = np.mean(blocks * blocks, axis=1)
    active = blocks[energy > max(1.e-7, float(energy.max()) * .0008)]
    if len(active) < 3:
        return '有效声音太短'
    spectrum = np.abs(np.fft.rfft(active * np.hanning(BLOCK)))[:, 13:160] ** 2 + 1.e-18
    flatness = np.exp(np.log(spectrum).mean(axis=1)) / spectrum.mean(axis=1)
    concentration = spectrum.max(axis=1) / spectrum.sum(axis=1)
    if np.median(flatness) < .068 or np.median(concentration) > .17 or (concentration > .32).mean() > .18:
        return '疑似音乐或持续音调'
    try:
        if _speech(x):
            return '检测到现场人声'
    except Exception:
        return '人声检测暂不可用'
    return ''


def _foley(event, n, index):
    """Small non-vocal textures, reproducible for the same edit; never synthesize crowds."""
    rng = np.random.default_rng(index * 37 + n)
    t = np.arange(n) / RATE
    out = np.zeros(n)
    def noise(cutoff, low):
        f = np.fft.rfftfreq(n, 1 / RATE)
        envelope = (1 - np.exp(-(f/low)**2)) / (1 + (f/cutoff)**2)
        y = np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) * envelope, n=n)
        return y / max(_rms(y), 1e-6)

    def strike(at, hz, decay, gain, bend=0., attack=.001):
        start = round(at * RATE)
        if start >= n:
            return
        u = t[:min(n - start, int(6 * RATE * decay))]
        env = np.minimum(1, u / attack) * np.exp(-u / decay)
        out[start:start + len(u)] += gain * env * np.sin(2 * math.pi * hz * u * (1 + bend * u))

    if event in ('water', 'pour'):
        # Continuous runoff under a sprinkling of short, rising bubble tones.
        out += .85 * noise(2300, 340) + .32 * noise(6900, 1900)
        for at in rng.uniform(0, t[-1], round(t[-1] * 115)):
            strike(at, rng.uniform(440,3300), rng.uniform(.002,.011), rng.uniform(.2,2.5), 7)
        flow = np.interp(t, np.linspace(0,t[-1],int(18*t[-1])+3), rng.uniform(.65,1.15,int(18*t[-1])+3))
        out *= flow
        if event == 'pour':
            out *= np.minimum(1, t * 3) * np.clip((min(t[-1], 1.7) - t) * 4, 0, 1)
    elif event in ('fire','fry'):
        frying = event == 'fry'
        out += noise(5800, 1050) * (.83 if frying else .14) + noise(460, 110) * (.22 if frying else .86)
        for at in rng.uniform(0, t[-1], round(t[-1] * (95 if frying else 22))):
            strike(at, rng.uniform(490, 5500), .002, rng.uniform(1, 6), -13, .00015)
        out *= (.25 + np.exp(-np.abs(t - .18) / (.72 if frying else .38)))
    else:
        # One gesture per cue. Pair a brief contact sound with the resonances
        # of the object. No repeated clacks when the camera lingers.
        at = min(.35, .30*t[-1])
        modes = {'knife': [(460,.018,2), (1360,.009,1.6), (3200,.009,.8)],
                 'serve': [(210,.041,1.2), (1250,.076,1.6), (2792,.065,1.2)],
                 'door': [(115,.044,2), (194,.034,1.1), (650,.022,.6)]}
        for hz, decay, amp in modes[event]:
            strike(at, hz, decay, amp)
        impact = np.clip(t-at, 0, 2)
        out += noise(2400,200) * (impact > 0) * np.exp(-impact/.016)
        if event == 'door':
            strike(at-.06, 841,.008,.7)
    return out.astype(np.float32)


def checked_scenes(scenes, count):
    if (not isinstance(scenes, list) or len(scenes) != count
            or any(not isinstance(s, str) or len(s) > 256 for s in scenes)):
        raise ValueError('环境音提示与镜头不一致，请重新选择镜头。')
    return scenes


# Only explicit actions get a sound. A door sign, a still pond or an empty
# kitchen does not imply a door opening, running water or a hot pan.
_CUES = (
    ('pour', r'倒[茶水酒]|斟[茶酒]|冲茶|注水|倒入杯'),
    ('water', r'流水(?!账)|水流(?!量)|流动的水|水.{0,4}(?:流淌|流动|潺潺)|喷泉|瀑布|水花'),
    ('fry', r'翻炒|爆炒|颠锅|油炸|油锅冒泡|煎炸'),
    ('fire', r'明火|炉火|火苗|火焰升起'),
    ('knife', r'切[菜肉丝片]|剁[肉菜]|刀切'),
    ('serve', r'端菜上桌|菜品上桌|放下[杯碗盘]|摆上餐桌'),
    ('door', r'推开.{0,3}门|拉开.{0,3}门|打开.{0,3}门|推门而入'),
)


def immersive_bed(shots, scenes, music, folder, ffmpeg):
    """Add shot-synchronous, non-vocal effects to the score. Never decode camera audio."""
    if np is None:
        return music, []
    cues, last = [], {}
    for i, (shot, scene) in enumerate(zip(shots, scenes), 1):
        if re.search(r'没有|并未|未见|看不|无|不含|静止|未拍|未出现|不确定', scene):
            continue
        event = next((key for key, pattern in _CUES if re.search(pattern, scene)), None)
        start = shot['timeline_start']
        if event and start - last.get(event, -10.) >= 2.5:
            cues.append(dict(index=i, start=start, duration=shot['duration'], event=event, source='synth'))
            last[event] = start
    if not cues:
        return music, []
    duration = sum(s['duration'] for s in shots)
    samples = np.zeros(round(duration * RATE), dtype='<i2')
    for cue in cues:
        start = round(cue['start'] * RATE)
        end = min(len(samples), round((cue['start'] + cue['duration']) * RATE))
        x = _foley(cue['event'], end - start, cue['index'])
        fade = min(len(x)//4, int(.095 * RATE))
        edge = np.sin(np.linspace(0, np.pi/2, fade))**2
        x[:fade] *= edge
        x[-fade:] *= edge[::-1]
        # A quiet layer below the music, limiting brief clicks separately.
        x *= .036 / max(_rms(x), np.max(abs(x)) / 7., .0001)
        samples[start:end] = np.rint(x * 32767).astype('<i2')
    with tempfile.TemporaryDirectory(prefix='.atmosphere-', dir=folder) as tmp:
        mixed = Path(tmp) / 'mixed.wav'
        args = [str(ffmpeg), '-nostdin', '-v', 'error', '-protocol_whitelist', 'file',
                '-stream_loop', '-1', '-i', str(music), '-f', 's16le', '-ar', str(RATE), '-ac', '1',
                '-i', 'pipe:0', '-filter_complex',
                '[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo[bg];'
                '[1:a:0]pan=stereo|c0=c0|c1=c0[fx];'
                '[bg][fx]amix=inputs=2:duration=shortest:normalize=0,'
                'alimiter=limit=0.96:level=0:latency=1[out]',
                '-map', '[out]', '-t', str(duration), '-c:a', 'pcm_s16le', str(mixed)]
        try:
            result = subprocess.run(args, input=samples.tobytes(), capture_output=True, timeout=90,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode or mixed.stat().st_size < len(samples) * 4:
                return music, []
            # Replace only our private score, never a catalog entry or upload.
            target = Path(folder) / 'score-source.wav'
            mixed.replace(target)
            return target, cues
        except (subprocess.TimeoutExpired, OSError):
            return music, []


def _duck(voice):
    """Reduce the foley when speech enters and relax over about a quarter second."""
    frames = np.sqrt(np.mean(np.pad(voice, (0, (-len(voice)) % BLOCK)).reshape(-1,BLOCK)**2, axis=1))
    active = frames[frames > .007]
    body = float(np.percentile(active, 70)) if len(active) else .105
    voiced = np.clip(frames / max(.01, body*.27), 0, 1)
    smooth = np.convolve(np.pad(voiced,(4,3),mode='edge'), [.06,.12,.14,.19,.22,.15,.09,.03], 'valid')
    return np.interp(np.arange(len(voice))/BLOCK, np.arange(len(smooth))+.5,
                     min(body,.13) * .22 * (1 - .66*smooth))


def mix(srv, shots, voice, destination, *, enabled=True):
    """Lay ambience under narration, retaining source boundaries at sample accuracy."""
    if Path(voice).resolve() == Path(destination).resolve():
        raise ValueError('请单独保存现场声混音，避免覆盖原旁白。')
    if not enabled or np is None:
        shutil.copyfile(voice, destination)
        why = '已关闭现场声' if not enabled else '本机未安装音效处理组件，保留原旁白'
        start = 0.
        rows = []
        for j, s in enumerate(shots, 1):
            secs = float(s['duration'])
            rows.append(dict(index=j, event=s.get('event','none'), start=round(start,4),
                             duration=secs, source='silence', reason=why))
            start += secs
        return rows

    total = sum(float(s['duration']) for s in shots)
    if not .5 <= total <= 180.01:
        raise ValueError('现场声时间轴长度异常。')
    dry = _decode(srv, voice, 0, total+.10)
    n = round(total * RATE)
    if dry is None or _rms(dry) < .00005:
        raise ValueError('旁白无法读取或没有可听声音，请检查配音。')
    if len(dry) > n + round(.03*RATE):
        raise ValueError('画面短于旁白，请留出完整的说话时间。')
    dry = np.pad(dry[:n], (0,max(0,n-len(dry))))
    gain = _duck(dry)
    rows, cursor, last = [], 0., {}
    for j, s in enumerate(shots, 1):
        duration = float(s['duration'])
        start = round(cursor * RATE)
        cursor += duration
        stop = round(cursor * RATE)
        size = stop - start
        if not .49 <= duration <= 30.01:
            raise ValueError('现场声镜头时长异常。')
        event = s.get('event')
        if event not in _EVENTS:
            event = 'none'
        src, why = 'silence', '无明确声音动作'
        if event != 'none':
            try:
                x = _decode(srv, s['path'], float(s.get('source_start', 0)), duration)
            except (subprocess.TimeoutExpired, OSError):
                x = None
            why = _reject(x)
            if not why:
                src, why = 'original', '沿用实拍原声'
                x = np.pad(x[:size], (0,max(0,size-len(x))))
            elif event in _EFFECTS and start/RATE - last.get(event, -10) >= 2.5:
                src = 'synth'
                x = _foley(event, size, j)
                why += '，按动作配音效'
            if src != 'silence':
                last[event] = start/RATE
                fade = min(size//4, int(.095*RATE))
                edge = np.sin(np.linspace(0, np.pi/2, fade))**2
                env = gain[start:stop].copy()
                env[:fade] *= edge
                env[-fade:] *= edge[::-1]
                if event in ('crowd','ambient'):
                    env *= .52
                if src == 'synth':
                    env *= .78
                peak = np.max(abs(x))
                scale = max(_rms(x), peak / 6., .0001)
                dry[start:stop] += x * env / scale
        rows.append(dict(index=j, event=event, start=round(start/RATE,4), duration=duration,
                         source=src, reason=why))
    dry *= min(1., .966 / float(max(.001,np.max(np.abs(dry)))))
    with wave.open(str(destination), 'wb') as target:
        target.setparams((1,2,RATE,0,'NONE',''))
        target.writeframes(np.rint(dry * 32767).astype('<i2').tobytes())
    return rows


def check(srv, path, expected_seconds):
    """Inspect the exported file (not the plan). Warnings never trigger another render."""
    issues = []
    source = ['-protocol_whitelist','file','-i',str(Path(path).resolve())]
    try:
        probe = _run(srv.FFPROBE, ['-v','error','-of','json','-show_entries',
                               'format=duration:stream=codec_type,duration,width,height', *source], 25)
        if probe.returncode:
            return ['无法读取导出文件，请检查成片。']
        meta = json.loads(probe.stdout)
        streams = {s['codec_type']:s for s in meta['streams']}
        duration = float(meta['format']['duration'])
        if abs(duration - expected_seconds) > .18:
            issues.append(f'成片 {duration:.2f} 秒，与计划 {expected_seconds:.2f} 秒不一致。')
        if 'video' not in streams:
            issues.append('成片缺少画面。')
        if 'audio' not in streams:
            issues.append('成片缺少音轨。')
        if not {'video','audio'} <= streams.keys():
            return issues
        times = [float(streams[k].get('duration',duration)) for k in ('video','audio')]
        if abs(times[0] - times[1]) > .18:
            issues.append('画面与声音长度不一致，请检查片尾。')
        args = ['-nostdin','-hide_banner','-nostats','-xerror','-threads','3',*source,
                '-map','0:v:0','-map','0:a:0','-vf',
                'fps=6,scale=256:256:flags=fast_bilinear,blackdetect=d=0.4:pic_th=0.97:pix_th=0.07,freezedetect=n=-55dB:d=2.25',
                '-af','silencedetect=n=-48dB:d=1.5,volumedetect','-f','null','-']
        scan = _run(srv.FFMPEG, args, 240)
        if scan.returncode:
            issues.append('成片存在无法完整解码的片段，请核对。')
            return issues
        log = scan.stderr.decode('utf8','replace')
        for name,label in [('black_start','黑场'),('freeze_start','画面长时间静止'),('silence_start','静音')]:
            match = re.search(r'\b'+name+r'[:=]\s*([0-9.]+)',log)
            if match:
                issues.append(f'{float(match[1]):.1f} 秒附近检测到{label}，请核对。')
        peak = re.search(r'max_volume:\s*([-\d.]+) dB',log)
        if peak and float(peak[1]) <= -38:
            issues.append('成片整体音量过低，请检查旁白。')
    except (ValueError, KeyError, OSError, subprocess.TimeoutExpired, TypeError):
        issues.append('技术检查未能完成，请手动检查成片。')
    return issues
