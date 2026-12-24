"""Read-only checks for finished shop promos. No render or cloud job is submitted."""
import functools
import json
import math
import re
import subprocess
import threading
import unicodedata

from customer_store import Error

# Keep disk I/O bounded and avoid rescanning a render when the preview is reopened.
# Only technical results are cached, never scripts or account access decisions.
_SLOTS = threading.BoundedSemaphore(2)
_QUICK = r'promo-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}'
_ASSET = r'/results/promo-([a-f0-9]{32})\.mp4'
_RENDER = r'/results/render-[a-zA-Z0-9_-]{6,96}\.mp4'


def _item(label, level, message, at=None):
    row = dict(label=label, level=level, message=message)
    if at is not None:
        row['at'] = round(max(0., at), 2)
    return row


def _run(args):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, encoding='utf-8', errors='replace', timeout=40,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise Error('暂时无法解码这条成片，请先播放确认，再重试质检。', 409)
    return result


def _duration(stream):
    try:
        value = float(stream['duration'])
        if math.isfinite(value) and value > 0:
            return value
    except (KeyError, TypeError, ValueError):
        pass
    return 0.


def _match(pattern, text):
    hit = re.search(pattern, text)
    return float(hit[1]) if hit else None


@functools.lru_cache(maxsize=64)
def _scan(ffprobe, ffmpeg, path, size, modified):
    probe = _run([ffprobe, '-v', 'error', '-show_entries',
                  'stream=codec_type,duration,width,height:format=duration', '-of', 'json',
                  '-protocol_whitelist', 'file', str(path)])
    info = json.loads(probe.stdout)
    streams = {s['codec_type']: s for s in info.get('streams', [])}
    video = streams.get('video', {})
    duration = _duration(video) or _duration(info.get('format', {}))
    if not video.get('width') or not video.get('height') or not duration:
        raise Error('没有读到有效视频画面，请检查预览。', 409)
    # Sample throughout the clip, keeping the full audio stream for gap detection.
    args = [ffmpeg, '-nostdin', '-hide_banner', '-nostats', '-xerror', '-threads', '2',
            '-protocol_whitelist', 'file', '-i', str(path), '-map', '0:v:0', '-filter_threads', '1',
            '-vf', 'fps=4,scale=160:-2,format=yuv420p,blackdetect=d=0.7:pic_th=0.985:pix_th=0.08,'
                   'freezedetect=n=-55dB:d=2.5']
    if 'audio' in streams:
        args.extend(['-map', '0:a:0', '-af', 'silencedetect=noise=-48dB:d=2,volumedetect'])
    log = _run([*args, '-f', 'null', '-']).stderr
    return {
        'duration': duration, 'width': video['width'], 'height': video['height'],
        'audio': 'audio' in streams, 'audio_seconds': _duration(streams.get('audio', {})),
        'black': _match(r'black_start:\s*(-?[\d.]+)', log),
        'frozen': _match(r'freeze_start:\s*(-?[\d.]+)', log),
        'silence': _match(r'silence_start:\s*(-?[\d.]+)', log),
        'mean': _match(r'mean_volume:\s*(-?[\d.]+)', log),
        'peak': _match(r'max_volume:\s*(-?[\d.]+)', log),
    }


def _visual(info):
    if info['black'] is not None:
        return _item('画面', 'warn', '抽检到连续黑画面，请核对转场或替换这一镜。', info['black'])
    if info['frozen'] is not None:
        return _item('画面', 'review', '画面静止超过 2.5 秒，请确认是有意定格。', info['frozen'])
    return _item('画面', 'ok', '每秒抽检 4 帧，未发现持续黑屏或长时间定格。')


def _audio(info, expected):
    label = '成片声音'
    if not info['audio'] or (info['peak'] is not None and info['peak'] < -48):
        if expected:
            return _item(label, 'warn', '成片没有可听声音，请核对旁白和配乐是否被静音。', 0)
        return _item(label, 'off', '未选择旁白和配乐，成片无声。')
    if info['audio_seconds'] and abs(info['duration'] - info['audio_seconds']) > .25:
        return _item(label, 'warn', '音轨和画面时长不同，请试听结尾。', min(info['audio_seconds'],info['duration']) - .6)
    if info['silence'] is not None:
        return _item(label, 'review', '有至少 2 秒接近无声，请试听是否为有意留白。', info['silence'] - .3)
    mean = info['mean']
    if mean is None or info['peak'] is None:
        return _item(label, 'review', '未取得音量读数，请试听确认。')
    if mean < -34:
        return _item(label, 'warn', '整体音量偏小，建议试听并调高音量。', 0)
    if mean > -10:
        return _item(label, 'warn', '整体音量偏高，建议稍微调低。', 0)
    return _item(label, 'ok', f"平均电平 {mean:g} dB，峰值 {info['peak']:g} dB。未发现长时间静音。")


def _balance(app, directory, levels, data, seconds):
    label = '人声与配乐'
    if not data.get('voice') or not data.get('music'):
        return _item(label, 'off', '未同时选择旁白和配乐，跳过音量对比。')
    if not directory:
        return _item(label, 'review', '分轨不可用，请试听人声是否清楚。')
    preview = directory / 'preview-stems'
    voice, music = preview / 'voice.wav', preview / 'music.wav'
    gain, duck = 0, False
    if not (voice.is_file() and music.is_file()):
        folder = directory if (directory/'edit.json').is_file() else directory/'mix'
        voice, music = folder/'narration.m4a', folder/'music.m4a'
        if not voice.is_file():
            voice = folder/'voice.wav'
        if not (voice.is_file() and music.is_file()):
            return _item(label, 'review', '分轨不完整，请试听人声是否清楚。')
        edit = json.loads((folder/'edit.json').read_text('utf-8-sig'))
        proc = edit.get('audio_processing', {})
        gain = float(proc.get('narration_level', {}).get('gain_db', 0))
        duck = proc.get('music_ducking_applied', folder != directory)
    # Reuse the same speech-triggered ducking as the mixer, read-only, no PCM files.
    graph = f'[0:a]volume={gain:.2f}dB,aresample=48000,apad,atrim=duration={seconds}[spoken];'
    graph += f'[1:a]aresample=48000,apad,atrim=duration={seconds}[bed];'
    if duck:
        graph += ('[spoken]asplit[v][side];[bed][side]sidechaincompress=threshold=0.04:ratio=6:'
                  'attack=15:release=300:makeup=1:detection=rms:link=maximum[m];')
    else:
        graph += '[spoken]anull[v];[bed]anull[m];'
    graph += '[v]volumedetect@voice[vs];[m]volumedetect@music[ms]'
    log = _run([app.FFMPEG, '-nostdin', '-hide_banner', '-nostats', '-i', str(voice),
                '-i', str(music), '-filter_complex', graph, '-map', '[vs]', '-map', '[ms]',
                '-f', 'null', '-']).stderr
    def db(track):
        rms = _match(r'volumedetect@' + track + r'[^\n]+mean_volume:\s*(-?[\d.]+)', log)
        return rms + 20*math.log10(max(.00001, levels.get(track, 100)/100))
    speech, bed = db('voice'), db('music')
    if speech < -46:
        return _item(label, 'warn', '人声几乎听不见，请检查人声音量。', 0)
    if bed < -52:
        return _item(label, 'review', '配乐很轻或已静音，请确认。', 0)
    if speech-bed < 5:
        return _item(label, 'review', '音乐可能盖过人声，建议边听边调低配乐。', 0)
    return _item(label, 'ok', f'按分轨估算，人声平均比配乐高 {speech-bed:.0f} dB。')


def _plain(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', text).casefold())


def _subtitles(data, seconds):
    if data.get('pending'):
        return _item('字幕与标题', 'review', '当前检查的是预览片。请确认字幕和标题是否需要更新。', 0)
    if not data.get('enabled'):
        return _item('字幕', 'off', '这版未启用旁白字幕。')
    cues = data.get('cues', [])
    if not cues:
        return _item('字幕', 'warn', '已开启字幕但没有字幕行，请更新字幕与包装。', 0)
    end, text = 0., ''
    for n, cue in enumerate(cues, 1):
        start, stop = float(cue['start']), float(cue['end'])
        if not (0 <= start < stop <= seconds+.12 and start >= end-.015):
            return _item('字幕', 'warn', f'第 {n} 句时间重叠或超出片长，请校对字幕。', min(end, seconds-.6))
        words = _plain(cue['text'])
        if not words:
            return _item('字幕', 'warn', f'第 {n} 句缺少文字，请补全或删除该行。', start)
        if stop-start < .28 or len(words) > max(6, 11*(stop-start)):
            return _item('字幕', 'review', f'第 {n} 句显示时间较短，请确认能看清。', start)
        end, text = stop, text + words
    expected = _plain(data.get('reference', ''))
    if not expected:
        return _item('字幕', 'review', f'{len(cues)} 句时间正常。缺少原稿，请对照声音确认文字。')
    if expected != text:
        index = next((i for i,(a,b) in enumerate(zip(expected, text)) if a != b), min(len(expected),len(text)))
        count = 0
        for n, cue in enumerate(cues, 1):
            count += len(_plain(cue['text']))
            if count > index:
                break
        return _item('字幕', 'review', f'第 {n} 句附近和配音稿不同，请检查是否漏字、漏句或有意改写。', cue['start']-.5)
    return _item('字幕', 'ok', f'{len(cues)} 句时间正常，文字与配音稿一致。')


# Only flag explicit visual claims. A shop owner can talk about their signature
# dish over a storefront shot without implying that the dish is on screen.
_OBJECTS = {
    '门头': '门头|门牌|招牌字|大门|木门|入口|店门|门口|牌匾',
    '庭院': '小院|院子|庭院|院落|天井',
    '绿植': '花草|花木|绿植|盆栽|树木|树叶|绿树|藤蔓|鲜花',
    '水景': '流水|水池|水景|水面|湖面|喷泉|池塘|瀑布',
    '烹饪': '后厨|灶台|爆炒|翻炒|下锅|切菜|炒菜|煎锅|锅里',
    '菜品': '菜品|这道菜|上桌|上菜|鸡肉|烧鸡|鱼肉|这盘|这碗|摆盘|菜肴',
    '人物': '店员|顾客|客人|服务员|厨师|男子|女子|小哥|老板娘',
    '客座': '桌椅|餐桌|座位|包间|包厢|用餐区|卡座',
}
_CLAIM = re.compile(r'看(?:看|这|那|见|到)|眼前|画面|镜头|这(?:道菜|盘|碗)|正在|现在.*(?:炒|锅|上菜)')


def _objects(text):
    return {key for key, pattern in _OBJECTS.items() if re.search(pattern, text)}


def _story(data, seconds):
    label = '文案与画面'
    if not data.get('voice'):
        return _item(label, 'off', '本片未选择旁白。')
    clips = data.get('clips', [])
    cues = data.get('cues', []) if data.get('enabled') else []
    known = ''.join(x.get('speech', '') for x in clips)
    if not cues and (not data.get('reference') or _plain(known) != _plain(data['reference'])):
        return _item(label, 'review', '没有与本版旁白对应的逐镜台词，请播放核对。', 0)
    offset, matches, missing = 0., 0, None
    for n, clip in enumerate(clips, 1):
        if offset >= seconds:
            break
        end = offset + max(0., float(clip['use']))
        if cues:
            line = ''.join(c['text'] for c in cues
                           if min(float(c['end']), end)-max(float(c['start']), offset) >= .24)
        else:
            line = clip.get('speech', '')
        if line:
            seen = _objects(clip.get('scene', ''))
            mentioned = _objects(line)
            if mentioned & seen:
                matches += 1
            elif seen and mentioned and _CLAIM.search(line):
                return _item(label, 'review', f'第 {n} 镜旁白提到{sorted(mentioned)[0]}，选镜记录未提及，请核对这句话或换镜。', offset)
            elif missing is None:
                missing = offset
        offset = end
    if not matches:
        scenes = _objects(''.join(c.get('scene','') for c in clips))
        if '菜品' in _objects(data.get('reference','')) and scenes & {'绿植','门头','庭院','水景'}:
            return _item(label, 'review', '用门店环境画面介绍菜品，请确认符合你的想法。', missing or 0)
        return _item(label, 'review', '选镜记录不足以核对文案，请确认画面符合旁白。', missing or 0)
    if missing is not None or abs(seconds-offset) > .65:
        return _item(label, 'review', f'{matches} 镜的旁白与选镜记录有相同要素，其余内容请播放确认。', missing or 0)
    return _item(label, 'ok', f'{matches} 镜的旁白与选镜记录有相同画面要素。')


def check(app, movie, data, directory=None, levels=None):
    if not movie.is_file():
        raise Error('找不到这条成片，请重新打开作品。', 404)
    if not _SLOTS.acquire(timeout=2):
        raise Error('其它成片正在质检，请稍后重试。', 429)
    try:
        stat = movie.stat()
        info = _scan(app.FFPROBE, app.FFMPEG, movie, stat.st_size, stat.st_mtime_ns)
        seconds = info['duration']
        items = [_visual(info), _audio(info, data.get('voice') or data.get('music'))]
        tests = [
            ('人声与配乐', lambda: _balance(app, directory, levels or {}, data, seconds)),
            ('字幕', lambda: _subtitles(data, seconds)),
            ('文案与画面', lambda: _story(data, seconds)),
        ]
        for label, test in tests:
            try:
                items.append(test())
            except (Error, OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
                items.append(_item(label, 'review', '检查信息不完整，请播放核对。'))
    finally:
        _SLOTS.release()
    warnings = sum(row['level'] == 'warn' for row in items)
    reviews = sum(row['level'] == 'review' for row in items)
    summary = ' · '.join(label for count,label in [(warnings, f'{warnings} 项建议调整'),
                                                   (reviews, f'{reviews} 项待确认')] if count)
    metadata = dict(width=info['width'],height=info['height'],seconds=seconds,audio=info['audio'])
    return dict(items=items, metadata=metadata, summary=summary or '抽检未发现明显问题')


def _maker(app, data):
    import h3_history
    import projects
    import promo_levels
    pid = data.get('project')
    current = h3_history.read(projects.folder(app, pid)/'project.json')
    if current.get('state', {}).get('workflow') != 'promo':
        raise Error('请从门店宣传片预览中检查成片。', 404)
    projects.require_active(current)
    url = data.get('video', '')
    source = data.get('source', '') if re.fullmatch(_RENDER, url) else url
    director = re.fullmatch(_ASSET, url)
    if not director and source != url:
        director = re.fullmatch(r'/results/promo-([a-f0-9]{32})(?:-clean)?\.mp4', source)
    directory, levels = None, {}
    if director:
        state, directory = promo_levels._source(app, director[1])
        if state.get('project_id') != pid:
            raise Error('未找到当前项目的成片。', 404)
        levels = state.get('mix_levels', {})
        lines = state.get('plan', {}).get('lines', [])
        if lines:
            clips = [dict(clip, scene=clip.get('scene') or line.get('label', ''))
                     for clip, line in zip(data.get('clips',[]), lines)]
            data = dict(data, clips=clips, reference=''.join(line['text'] for line in lines))
    else:
        match = re.fullmatch(r'/results/(' + _QUICK + r')\.mp4', source)
        if match:
            directory = app.UPLOADS/match[1]
        elif (current['state'].get('results', {}).get('promoVideo') != url or
              not re.fullmatch(r'/results/(?:render|promo)-[a-zA-Z0-9_-]{6,96}\.mp4', url)):
            raise Error('请在门店宣传片完成合成后检查。', 404)
    movie = app.RESULTS/url.split('/')[-1]
    if movie.resolve().parent != app.RESULTS.resolve():
        raise Error('未找到这条成片。', 404)
    return check(app, movie, data, directory, levels)


def _customer(app, store, owner, data):
    import promo_levels
    pid = data.get('project')
    asset = re.fullmatch(_ASSET, data.get('video', ''))
    if not asset or not isinstance(pid, str) or not re.fullmatch('[0-9a-f]{32}', pid):
        raise Error('请在门店宣传片完成合成后检查。', 404)
    with store.connect() as db:
        store.project(owner, pid, db)
        job = db.execute("SELECT id,kind,payload,result FROM jobs WHERE owner=? AND project=? AND status='completed' "
                         "AND kind IN ('promo','caption_render') AND json_extract(result,'$.asset')=? "
                         "LIMIT 1", (owner, pid, asset[1])).fetchone()
        source = job and promo_levels.customer_stems_job(db, owner, job['id'])
        if job and not source and job['kind'] == 'caption_render':
            # Older customer caption tasks predate the shared editor's studio_action.
            # Require a matching completed promo in this same account and project.
            payload = json.loads(job['payload'])
            raw = json.loads(job['result']).get('source')
            if raw and raw == payload.get('source') and not payload.get('studio_action'):
                base = db.execute("SELECT id FROM jobs WHERE owner=? AND project=? AND status='completed' "
                                  "AND kind='promo' AND json_extract(result,'$.asset')=? LIMIT 1",
                                  (owner, pid, raw)).fetchone()
                source = base and base['id']
                if source:
                    data = dict(data, enabled=True, cues=payload.get('cues', []), pending=False)
        if not source:
            raise Error('未找到本账号的宣传片。', 404)
        _, result, movie = promo_levels._owned(store, owner, job['id'], db)
        if result['asset'] != asset[1]:
            raise Error('此版本已经更新，请重新打开作品。', 409)
    return check(app, movie, data, store.root/'work'/owner/source, result.get('mix_levels', {}))


def operator_http(app, handler):
    import customers
    import projects
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        result = _maker(app, customers.json_body(handler))
    except (Error, projects.ProjectError) as exc:
        return handler.send_data(exc.status, dict(ok=False, message=str(exc)))
    except Exception:
        return handler.send_data(409, dict(ok=False, message='暂时无法检查成片，请稍后重试。'))
    return handler.send_data(200, dict(ok=True, **result))


def customer_http(app, store, owner, handler):
    import customers
    if handler.command != 'POST':
        raise Error('请从成片预览中检查。', 405)
    try:
        result = _customer(app, store, owner, customers.json_body(handler))
    except Error:
        raise
    except Exception:
        raise Error('暂时无法检查成片，请稍后重试。', 409) from None
    return customers.reply(handler, result)
