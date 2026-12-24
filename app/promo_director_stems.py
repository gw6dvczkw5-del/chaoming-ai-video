"""Local, reusable 48 kHz PCM for the preview faders and the saved AAC mix."""
import json
import math
from pathlib import Path
import statistics
import subprocess
import tempfile
import threading
import wave

from customer_store import Error

_RATE = 48000
_LOCKS = tuple(threading.Lock() for _ in range(23))


def _data(file):
    return json.loads(file.read_text(encoding='utf-8')) if file.is_file() else {}


def _input(path):
    return ['-protocol_whitelist', 'file', '-i', str(path)]


def _run(app, args):
    subprocess.run([str(app.FFMPEG), '-v', 'error', '-nostdin', '-xerror', '-y', *args],
                   check=True, timeout=120, capture_output=True,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _dry(directory, mix, cut):
    # Follow _breath and _foreground, not the unpadded original on a long take.
    if (cut.get('foreground') or {}).get('gain_db', 0) > 0:
        return mix/'foreground.wav'
    if (directory/'narration.wav').is_file():
        return directory/'narration.wav'
    name = Path(_data(directory/'voice.json').get('wav', '')).name
    if not name.lower().endswith('.wav'):
        raise Error('这版没有保存独立旁白，仍可播放原成片。', 409)
    return directory/name


def _scale(dry, mixed):
    """Recover the one whole-take peak correction, if applied by promo_atmosphere."""
    with wave.open(str(dry), 'rb') as d, wave.open(str(mixed), 'rb') as m:
        if any((w.getframerate(), w.getnchannels(), w.getsampwidth()) != (_RATE,1,2) for w in (d,m)):
            raise ValueError
        if abs(d.getnframes()-m.getnframes()) > round(.03*_RATE):
            raise ValueError
        # The atmosphere pass only scales down. Robustly estimate its ratio on
        # high-signal samples so showers, water, etc. stay on the ambience stem.
        ratios = []
        while d.tell() < d.getnframes():
            x = memoryview(d.readframes(_RATE)).cast('h')
            y = memoryview(m.readframes(_RATE)).cast('h')
            if not x:
                raise ValueError
            ratios.extend(b/a for a,b in zip(x[::79],y[::79]) if abs(a)>2500)
    ratio = statistics.median(ratios) if ratios else 1.
    if not .4 < ratio < 1.2:
        raise ValueError
    return ratio if ratio < .995 else 1.


def _write(app, folder, out, paths, n, directory, edit, cut, producer):
    mixed = folder/'voice.wav'
    spoken = folder/'narration.m4a'
    music = folder/'music.m4a'
    processing = edit.get('audio_processing') or {}
    gain = float((processing.get('narration_level') or {}).get('gain_db', 0))
    if not math.isfinite(gain) or abs(gain) > 30:
        raise ValueError
    lev = f'volume={gain:.2f}dB'
    sync = f'aresample=48000:async=1:first_pts=0,apad=whole_len={n},atrim=end_sample={n}'
    def pcm(key):
        return ['-c:a', 'pcm_s16le', str(out/(key+'.wav'))]
    if producer:
        dry = _dry(directory, folder, cut)
        scale = _scale(dry, mixed)
        # Mono WebAudio buffers are copied to both speakers, whereas the
        # original amix pans centered speech by -3 dB over a stereo score.
        center = math.sqrt(.5) if 'music' in paths else 1.
        graph = (f'[0:a]{sync},volume={scale:.9f}:precision=float,asplit[speech][subtract];'
                 f'[speech]{lev},volume={center}[v];[subtract]volume=-1[invert];'
                 f'[1:a]{sync}[both];[both][invert]amix=inputs=2:normalize=0,'
                 f'{lev},volume={center}[a]')
        _run(app, [*_input(dry), *_input(mixed), '-filter_complex', graph,
                   '-map','[v]',*pcm('voice'),'-map','[a]',*pcm('ambient')])
    elif 'voice' in paths:
        # Plain promo jobs already keep the uncombined narration and bed.
        _run(app, [*_input(spoken), '-vn', '-af', f'{lev},{sync}', *pcm('voice')])
    if 'music' not in paths:
        return
    if 'voice' in paths and processing.get('music_ducking_applied', producer):
        # Freeze the original speech-triggered dips. Changing either fader
        # must never change the gain envelope of the other track.
        side = spoken if spoken.is_file() else mixed
        # Keep both inputs available until the exact PCM cut. Otherwise the
        # compressor can stop as soon as either AAC decoder reports EOF.
        graph = (f'[0:a]{lev},aresample=48000:first_pts=0,apad[s];'
                 '[1:a]aresample=48000:first_pts=0,apad[bed];'
                 '[bed][s]sidechaincompress=threshold=0.04:ratio=6:'
                 f'attack=15:release=300:makeup=1:detection=rms:link=maximum,atrim=end_sample={n}[m]')
        _run(app, [*_input(side), *_input(music), '-filter_complex', graph, '-map', '[m]', *pcm('music')])
    else:
        _run(app, [*_input(music), '-vn', '-af', sync, *pcm('music')])
    if not producer and 'voice' in paths:
        # Customer uploads may be two mono streams. Center-pan only when the
        # other stream is stereo, matching the original mixer's channel layout.
        with wave.open(str(out/'voice.wav')) as v, wave.open(str(out/'music.wav')) as m:
            channels = {'voice':v.getnchannels(), 'music':m.getnchannels()}
        if set(channels.values()) == {1,2}:
            mono = next(k for k,c in channels.items() if c == 1)
            original = (out/(mono+'.wav')).rename(out/'mono.wav')
            _run(app, [*_input(original), '-af', 'aformat=channel_layouts=stereo', *pcm(mono)])


def _valid(file, n):
    try:
        with wave.open(str(file),'rb') as w:
            return (w.getnchannels() in (1,2) and w.getframerate()==_RATE and w.getnframes()==n
                    and w.getsampwidth()==2 and file.stat().st_size >= 44+n*w.getnchannels()*2)
    except (OSError, wave.Error, EOFError):
        return False


def prepare(app, source_dir):
    """Only called after the application resolves an authorized immutable render."""
    directory = Path(source_dir).resolve()
    cache = directory/'preview-stems'
    try:
        with _LOCKS[hash(directory) % len(_LOCKS)]:
            producer = not (directory/'edit.json').exists()
            folder = directory/'mix' if producer else directory
            edit = _data(folder/'edit.json')
            cut = _data(directory/'cut.json') if producer else {}
            paths = {}
            if producer:
                with wave.open(str(folder/'voice.wav'),'rb') as w:
                    n = w.getnframes()
                paths.update(voice=cache/'voice.wav', ambient=cache/'ambient.wav')
            else:
                n = round(float(edit['duration'])*_RATE)
                if (folder/'narration.m4a').is_file():
                    paths['voice'] = cache/'voice.wav'
                elif edit.get('narration'):
                    raise ValueError
            if (folder/'music.m4a').is_file():
                paths['music'] = cache/'music.wav'
            elif edit.get('music') or cut.get('score'):
                raise ValueError
            if not paths or n <= 0:
                raise ValueError
            if all(_valid(p,n) for p in paths.values()):
                return paths
            cache.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                out = Path(tmp)
                _write(app, folder, out, paths, n, directory, edit, cut, producer)
                if not all(_valid(out/p.name,n) for p in paths.values()):
                    raise ValueError
                for p in paths.values():
                    (out/p.name).replace(p)
            return paths
    except (ValueError, KeyError, TypeError, OverflowError, OSError, EOFError, wave.Error,
            subprocess.SubprocessError) as exc:
        raise Error('这版的独立音轨暂时不可用，仍可播放原成片。', 409) from exc


def render(app, tracks, voice, music, destination):
    """Use exactly the preview buffers, including its fixed ambient gain."""
    if not tracks or any(type(v) is not int or not 0 <= v <= 200 for v in (voice,music)):
        raise Error('人声和背景音乐的音量应为 0 到 200 的整数。')
    args, filters, labels = [], [], []
    try:
        for key, value in (('voice',voice), ('music',music), ('ambient',100)):
            if key not in tracks:
                continue
            path = tracks[key]
            with wave.open(str(path),'rb') as w:
                stereo = 'pan=stereo|c0=c0|c1=c0,' if w.getnchannels()==1 else ''
            args.extend(_input(path))
            filters.append(f'[{len(labels)}:a]{stereo}volume={value/100:.2f}[{key}]')
            labels.append(f'[{key}]')
        filters.append(''.join(labels)+f'amix=inputs={len(labels)}:normalize=0:duration=first,'
                       'alimiter=limit=0.89125:attack=5:release=50:level=0:latency=1[out]')
        _run(app, [*args, '-filter_complex', ';'.join(filters), '-map', '[out]',
                   '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(destination)])
    except (OSError, wave.Error, EOFError, subprocess.SubprocessError) as exc:
        raise Error('保存音量失败，原成片仍可使用。', 409) from exc
