"""Local delivery tools for the operator. Originals, saved projects and customer assets stay untouched."""
import base64
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import uuid

import avatar_library
import browser_preview
import customers
import promo_library

_WORKER = threading.BoundedSemaphore(1)
_WRITE = threading.Lock()
_POSITIONS = {'tl': ('W*0.04', 'H*0.04'), 'tr': ('W*0.96-w', 'H*0.04'),
              'bl': ('W*0.04', 'H*0.96-h'), 'br': ('W*0.96-w', 'H*0.96-h')}


def _read(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Account directories plus a report's 64-character key can exhaust Windows
    # path length. Keep the temporary file in the same directory for os.replace.
    temporary = path.with_name(uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _home(srv):
    return Path(srv.ROOT) / 'studio-delivery'


def _shop(srv, key):
    if not re.fullmatch('[a-f0-9]{32}', str(key or '')):
        raise customers.Error('请先选择门店。', 400)
    if hasattr(srv,'OWNER'):
        return promo_library.get_merchant(srv.STORE, srv.OWNER, key)
    return promo_library.get_merchant(avatar_library.operator_store(srv), avatar_library.OPERATOR, key)


def _shops(srv):
    store,owner = (srv.STORE,srv.OWNER) if hasattr(srv,'OWNER') else (avatar_library.operator_store(srv),avatar_library.OPERATOR)
    with store.connect() as db:
        rows = db.execute("SELECT id, name, body FROM promo_merchants WHERE owner=? "
                          "AND status='active' ORDER BY updated DESC", (owner,)).fetchall()
    return {'shops': [{'id':r['id'], 'name':r['name'], 'industry':json.loads(r['body']).get('industry', '')}
                      for r in rows]}


def _source(srv, url):
    if hasattr(srv,'OWNER') and isinstance(url,str):
        url=url.removeprefix('/customer/studio')
    if not isinstance(url, str) or not re.fullmatch(
        r'(?:/results/[\w.-]+|/uploads/[\w.-]+|/api/projects/[a-f0-9]{32}/assets/[a-f0-9]{64})'
        r'\.(?i:mp4|mov|webm|mkv|m4v)', url) or url.lower().startswith(
            ('/uploads/customer-', '/results/lipsync-', '/results/customer-')):
        raise customers.Error('请选择当前作品的原片或包装成片。', 400)
    if hasattr(srv,'OWNER'):
        from customer_studio_projects import source
        path=source(srv,url)
    else:
        path = browser_preview.operator_source(srv, url)
    if not path.is_relative_to(Path(srv.ROOT).resolve()):
        raise customers.Error('素材不可用。', 404)
    stat = path.stat()
    key = hashlib.sha256(f'{url}|{stat.st_size}|{stat.st_mtime_ns}'.encode()).hexdigest()
    return path, key


def _ffmpeg(srv, *args, timeout=120):
    result = subprocess.run([srv.FFMPEG, '-hide_banner', '-nostdin', '-nostats', '-filter_threads', '2',
                             '-filter_complex_threads', '2', '-threads', '2', '-protocol_whitelist', 'file,pipe',
                             *map(str, args)], capture_output=True, timeout=timeout,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise customers.Error('视频处理失败，请确认文件可播放、磁盘空间充足。原片已保留。', 422)
    return result.stderr.decode(errors='replace')


def _number(x, fallback=0):
    try:
        n = float(x)
        return n if math.isfinite(n) else fallback
    except (ValueError, TypeError):
        return fallback


def _probe(srv, source, uploaded=False):
    cmd = [srv.FFPROBE, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_entries',
           'stream=duration,start_time,width,height,codec_type,avg_frame_rate:stream_tags=rotate:'
           'stream_side_data=rotation:format=duration', '-of', 'json']
    if uploaded:
        cmd.extend(['-f', 'mov'])
    p = subprocess.run([*cmd, str(source)], capture_output=True, timeout=20,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if p.returncode:
        raise customers.Error('无法读取视频，请检查文件格式。', 422)
    data = json.loads(p.stdout)
    streams = data.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'), {})
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
    w, h = video.get('width', 0), video.get('height', 0)
    angle = next((item['rotation'] for item in video.get('side_data_list', []) if 'rotation' in item),
                 video.get('tags', {}).get('rotate', 0))
    if round(_number(angle)) % 180 == 90:
        w, h = h, w
    duration = _number(video.get('duration')) or _number(data.get('format', {}).get('duration'))
    if not w or not h or duration <= 0 or w * h > 16777216:
        raise customers.Error('视频轨或时长不可用，请换一条视频。', 422)
    a, _, b = (video.get('avg_frame_rate') or '0/1').partition('/')
    fps = _number(a) / (_number(b) or 1)
    return {'width': w, 'height': h, 'seconds': duration, 'fps': fps if 1 <= fps <= 60 else 30,
            'audio': bool(audio), 'audioSeconds': _number(audio.get('duration')),
            'videoSeconds': _number(video.get('duration')),
            'offset': _number(audio.get('start_time')) - _number(video.get('start_time'))}


def _inspect(srv, source, key, still_from=None):
    saved = _home(srv) / 'reports' / (key + '.json')
    if saved.exists():
        return _read(saved)
    meta = _probe(srv, source)
    seconds = meta['seconds']
    starts = [0] if seconds <= 90 else [0, seconds/2-6, seconds-12]
    warnings = []
    if not meta['audio']:
        warnings.append('未检测到音轨')
    elif not meta['audioSeconds'] or not meta['videoSeconds']:
        warnings.append('音画时长需手动核对')
    elif abs(meta['offset']) > .35 or abs(meta['audioSeconds']-meta['videoSeconds']) > .55:
        warnings.append('音画起点或时长有差异，请核对首尾')
    for start in starts:
        args = ['-ss', start, '-i', source, '-t', seconds if len(starts) == 1 else 12,
                '-vf', 'fps=3,scale=160:-2,blackdetect=d=0.65:pic_th=0.99:pix_th=0.05']
        if meta['audio']:
            args += ['-af', 'silencedetect=noise=-45dB:d=1.5']
        log = _ffmpeg(srv, *args, '-f', 'null', '-', timeout=90)
        for marker, label in [('black_start', '疑似黑屏'), ('silence_start', '连续静音')]:
            hit = re.search(marker + r':\s*([0-9.]+)', log)
            if hit and marker == 'silence_start' and still_from is not None and start + _number(hit[1]) >= still_from - .2:
                continue
            if hit:
                warnings.append(f'{start+_number(hit[1]):.1f} 秒附近{label}')
    report = {**meta, 'warnings': warnings, 'partial': len(starts) > 1}
    _write(saved, report)
    return report


def _thumb(path):
    from PIL import Image
    stream = io.BytesIO()
    with Image.open(path) as image:
        image.thumbnail((220, 120))
        image.save(stream, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()


def _profile(folder):
    data = _read(folder / 'active.json')
    if not data:
        return {}
    base = folder / data['version']
    return {**data, 'logoThumb': _thumb(base/'logo.png') if data['logo'] else '',
            'endingThumb': _thumb(base/'ending.png') if data['ending'] else ''}


def _image(path, raw, logo):
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as pic:
            if pic.width * pic.height > 24000000 or max(pic.size) > 12000:
                raise customers.Error('图片太大，请选择 2400 万像素以内的图片。', 422)
            image = ImageOps.exif_transpose(pic).convert('RGBA')
            image.thumbnail((1000, 1000) if logo else (3840, 3840))
            if not image.getbbox():
                raise customers.Error('图片完全透明，请重新选择。', 422)
            image.save(path, 'PNG')
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise customers.Error('请上传可打开的 PNG、JPG 或 WebP 图片。', 422) from exc


def _save(srv, fields, files):
    shop = _shop(srv, fields.get('shop'))
    folder = _home(srv) / 'profiles' / shop['id']
    folder.mkdir(parents=True, exist_ok=True)
    position, seconds = fields.get('position'), _number(fields.get('seconds'))
    if position not in _POSITIONS or seconds not in (1, 2, 3, 4, 5):
        raise customers.Error('请选择 Logo 位置和片尾时长。', 400)
    previous = _read(folder/'active.json')
    if fields.get('version', '') != previous.get('version', ''):
        raise customers.Error('品牌设置已更新，请重新打开后修改。', 409)
    version = uuid.uuid4().hex
    profile = {'version': version, 'position': position, 'seconds': int(seconds), 'logo': '', 'ending': ''}
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        tmp = Path(temporary)
        for kind in ('logo', 'ending'):
            name, raw = files.get(kind, ('', b''))
            if raw and kind == 'ending' and name.lower().endswith('.mp4'):
                if raw[4:8] != b'ftyp':
                    raise customers.Error('请上传标准 MP4 片尾。', 422)
                path = tmp/'ending.mp4'
                path.write_bytes(raw)
                info = _probe(srv, path, uploaded=True)
                if not .25 <= info['seconds'] <= 15.05 or info['width']*info['height'] > 8294400:
                    raise customers.Error('请选择 0.25 到 15 秒、最高 4K 的 MP4 片尾。', 422)
                _ffmpeg(srv, '-v', 'error', '-f', 'mov', '-i', path, '-frames:v', '1',
                        '-vf', 'scale=220:-2', tmp/'ending.png', timeout=30)
                profile.update(ending='mp4', videoSeconds=info['seconds'])
            elif raw:
                if len(raw) > 10*1024**2:
                    raise customers.Error('每张图片请控制在 10 MB 以内。', 413)
                _image(tmp/(kind+'.png'), raw, kind == 'logo')
                profile[kind] = 'png'
            elif fields.get('remove_' + kind) != '1' and previous.get(kind):
                profile[kind] = previous[kind]
                for ext in (('png', 'mp4') if previous[kind] == 'mp4' else ('png',)):
                    item = kind+'.'+ext
                    os.link(folder/previous['version']/item, tmp/item)
                if profile[kind] == 'mp4':
                    profile['videoSeconds'] = previous['videoSeconds']
        if not previous and not profile['logo'] and not profile['ending']:
            raise customers.Error('请先选择 Logo 或固定片尾。', 400)
        # Immutable inputs allow an export to finish while another tab edits the profile.
        with _WRITE:
            if _read(folder/'active.json') != previous:
                raise customers.Error('品牌设置已更新，请重新打开。', 409)
            os.replace(tmp, folder/version)
            _write(folder/'active.json', profile)
    return {'profile': _profile(folder)}


def _render(srv, source, profile, folder, dest):
    meta = _probe(srv, source)
    w, h = (max(2, meta[k] // 2 * 2) for k in ('width', 'height'))
    fps = meta['fps']
    args = ['-v', 'error', '-i', source]
    filters = [f'[0:v:0]scale={w}:{h},setsar=1,format=yuv420p,setpts=PTS-STARTPTS[base]']
    current = 'base'
    if profile['logo']:
        args += ['-i', folder/'logo.png']
        x, y = _POSITIONS[profile['position']]
        filters.extend([f'[1:v:0]scale={max(4,round(w*.15))}:{max(4,round(h*.08))}:'
                        'force_original_aspect_ratio=decrease,format=rgba[logo]',
                        f'[base][logo]overlay=x={x}:y={y}:eof_action=repeat[main]'])
        current = 'main'
    audio = '0:a:0?'
    if profile['ending']:
        index = 2 if profile['logo'] else 1
        video = profile['ending'] == 'mp4'
        ending = folder / ('ending.' + profile['ending'])
        tail = _probe(srv, ending, uploaded=True) if video else {'seconds':profile['seconds'], 'audio':False}
        length = tail['seconds']
        args += ['-protocol_whitelist', 'file,pipe', '-threads', '2']
        args += (['-f', 'mov'] if video else ['-loop', '1', '-framerate', fps, '-t', length])
        args += ['-i', ending]
        filters.extend([
            f'[{current}]fps={fps},format=yuv420p[v0]',
            f'[{index}:v:0]trim=duration={length},setpts=PTS-STARTPTS,fps={fps},scale={w}:{h}:'
            f'force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,'
            'setsar=1,format=yuv420p[v1]'])
        for tag, i, info in [(0, 0, meta), (1, index, tail)]:
            lane = f'[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo' if info['audio'] else 'anullsrc=r=48000:cl=stereo'
            delay = round(info.get('offset', 0)*1000)
            if info['audio'] and delay > 0:
                lane += f',adelay={delay}:all=1'
            elif info['audio'] and delay < 0:
                lane += f',atrim=start={-delay/1000}'
            filters.append(f"{lane},apad,atrim=duration={info['seconds']},asetpts=PTS-STARTPTS[a{tag}]")
        filters.append('[v0][a0][v1][a1]concat=n=2:v=1:a=1[finished][track]')
        current, audio = 'finished', '[track]'
    _ffmpeg(srv, *args, '-filter_complex', ';'.join(filters), '-map', f'[{current}]', '-map', audio,
            '-c:v', 'libx264', '-threads', '3', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', dest, timeout=900)
    rendered = _probe(srv, dest)
    expected = meta['seconds'] + (length if profile['ending'] else 0)
    if abs(rendered['seconds']-expected) > .5 or (meta['audio'] and not rendered['audio']):
        raise customers.Error('品牌版音轨或时长异常，请检查片尾后重试。原片已保留。', 422)
    return meta['seconds']


def _copies(srv, key):
    records = _read(_home(srv)/'copies'/(key+'.json')).get('items', [])
    return [r for r in records if (srv.RESULTS/'studio-brand'/r['name']).is_file()]


def _export(srv, source, key, data):
    shop = _shop(srv, data.get('shop'))
    folder = _home(srv)/'profiles'/shop['id']
    profile = _read(folder/'active.json')
    if not profile or not (profile['logo'] or profile['ending']):
        raise customers.Error('请先保存 Logo 或片尾。', 400)
    if profile['version'] != data.get('version'):
        raise customers.Error('品牌设置有更新，请重新选择后再导出。', 409)
    items = _copies(srv, key)
    existing = next((row for row in items if row['version'] == profile['version']), None)
    if existing:
        return {'copies': [existing] + [item for item in items if item != existing]}
    name = uuid.uuid4().hex + '.mp4'
    target = srv.RESULTS / 'studio-brand' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=_home(srv)) as temp:
        tmp = Path(temp) / name
        main_duration = _render(srv, source, profile, folder/profile['version'], tmp)
        try:
            report = _inspect(srv, tmp, name[:-4], main_duration if profile['ending']=='png' else None)
        except (OSError, customers.Error, subprocess.TimeoutExpired, ValueError):
            report = None
        os.replace(tmp, target)
    items.insert(0, {'version':profile['version'], 'shop':shop['id'], 'merchant':shop['name'],
                     'name':name, 'url':'/results/studio-brand/'+name, 'at':int(time.time()), 'report':report,
                     'picture':profile['ending']=='png', 'logo':bool(profile['logo'])})
    _write(_home(srv)/'copies'/(key+'.json'), {'items':items})
    return {'copies':items}


def _dispatch(srv, handler, action):
    if action == 'save':
        n = int(handler.headers.get('Content-Length', '0'))
        if not 0 < n <= 55*1024**2:
            handler.close_connection = True
            raise customers.Error('Logo 和片尾合计请控制在 55 MB 以内。', 413)
        fields, files = handler.read_multipart()
        if fields is None:
            raise customers.Error('未收到品牌文件，请重试。', 400)
        return _save(srv, fields, files)
    data = customers.json_body(handler)
    if action == 'shops':
        return _shops(srv)
    if action == 'profile':
        shop = _shop(srv, data.get('shop'))
        return {'profile':_profile(_home(srv)/'profiles'/shop['id'])}
    if action not in ('inspect', 'export', 'copies'):
        raise customers.Error('接口不存在。', 404)
    source, key = _source(srv, data.get('source'))
    if action != 'inspect' and data.get('project'):
        project = data['project']
        if not re.fullmatch('[a-f0-9]{32}', str(project)):
            raise customers.Error('作品编号无效。', 400)
        key = hashlib.sha256((key + project).encode()).hexdigest()
    if action == 'copies':
        return {'copies':_copies(srv, key)}
    if not _WORKER.acquire(blocking=False):
        raise customers.Error('正在处理另一条成片，请稍后再试。', 409)
    try:
        if action == 'inspect':
            return {'report':_inspect(srv, source, key)}
        return _export(srv, source, key, data)
    finally:
        _WORKER.release()


def handle(srv, handler, action):
    if not handler.is_local() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host',''):
        handler.close_connection = True
        return handler.send_data(403, {'ok':False, 'message':'仅支持本机制作端。'})
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        result = _dispatch(srv, handler, action.rsplit('/', 1)[-1])
        return handler.send_data(200, {'ok':True, **result})
    except customers.Error as exc:
        return handler.send_data(exc.status, {'ok':False, 'message':str(exc)})
    except subprocess.TimeoutExpired:
        return handler.send_data(408, {'ok':False, 'message':'视频处理超时。可以稍后重试，原片已保留。'})
    except (OSError, ValueError, TypeError, ImportError, KeyError):
        return handler.send_data(422, {'ok':False, 'message':'请检查品牌文件、视频格式和本机处理环境。'})
