"""Merchant-scoped preferences and manually reported performance for saved promo edits.

Only an active merchant's own completed versions can contribute history. The customer
studio has a separate project tree per account, in addition to database ownership.
"""
import hashlib
import json
import math
import re
import time
from pathlib import Path

import creative_presets
import promo_library
from customer_store import Error, dump

_DEPTH = 8
_FIELDS = ('style', 'audience', 'avoid')
_ID = re.compile('[a-f0-9]{32}')
_VIDEO = re.compile(r'/results/([\w.-]+\.mp4)')
_CLIP = re.compile(r'[a-f0-9]{64}\.(?:mov|mp4|mkv|m4v|webm)')


def _setup(db):
    # Additive upgrade on first write. Reading old projects never mutates the database.
    db.execute('''CREATE TABLE IF NOT EXISTS promo_shop_memory(
        owner TEXT NOT NULL,merchant TEXT NOT NULL,revision INTEGER NOT NULL,
        prefs TEXT NOT NULL,PRIMARY KEY(owner,merchant))''')
    db.execute('''CREATE TABLE IF NOT EXISTS promo_shop_reports(
        owner TEXT NOT NULL,merchant TEXT NOT NULL,project TEXT NOT NULL,
        result_id TEXT NOT NULL,body TEXT NOT NULL,updated REAL NOT NULL,
        PRIMARY KEY(owner,merchant,project,result_id))''')


def _text(value, limit, label):
    if not isinstance(value, str) or len(value.strip()) > limit or '\x00' in value:
        raise Error(f'{label}请填写不超过 {limit} 字的内容。')
    return value.strip()


def _metric(value, label, percent=False):
    if value in (None, ''):
        return None
    raw = str(value).strip()
    if percent:
        if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,2})?', raw) or float(raw) > 100:
            raise Error('完播率请填 0 到 100 之间的百分数，最多两位小数。')
        return float(raw)
    if not re.fullmatch('[0-9]{1,12}', raw):
        raise Error(label + '请填写不超过 12 位的非负整数。')
    return int(raw)


def _metrics(data):
    views = _metric(data.get('views'), '播放量')
    if views is None:
        raise Error('请填写发布平台显示的实际播放量。')
    completion = _metric(data.get('completion'), '完播率', True)
    interactions = _metric(data.get('interactions'), '互动数')
    if not views and (completion or interactions):
        raise Error('播放量为 0，请核对完播率和互动数。')
    return dict(views=views, completion=completion, interactions=interactions,
                notes=_text(data.get('notes', ''), 200, '复盘备注'))


def _active(app, store, owner, mid, db):
    operator = owner == promo_library.OPERATOR
    root = Path(app.ROOT) if operator else store.root / 'studios' / owner
    if not operator and root.resolve() != root.absolute():
        raise Error('账号目录不可用。', 403)
    root = root.resolve()
    ids = None if operator else {r[0] for r in db.execute('SELECT id FROM projects WHERE owner=?', (owner,))}
    items = {}
    profiles = {p['id']: p.get('guide', {}).get('title') or p['name']
                for p in creative_presets.catalog()['presets']}
    for source in (root / 'projects').glob('*/project.json'):
        pid = source.parent.name
        if not _ID.fullmatch(pid) or (ids is not None and pid not in ids):
            continue
        try:
            if source.resolve() != source:
                continue
            data = json.loads(source.read_text(encoding='utf-8'))
            if data['id'] != pid or data.get('deleted_at') is not None:
                continue
            state = data['state']
            c = state.get('creator') or {}
            if state.get('workflow') != 'promo' or c.get('promo_merchant_id') != mid:
                continue
            target = _VIDEO.fullmatch(state.get('results', {}).get('promoVideo') or '')
            if not target:
                continue
            rendered = root / 'results' / target[1]
            if rendered.resolve() != rendered or not rendered.is_file() or rendered.stat().st_size == 0:
                continue
            fields = state.get('values', {})
            template = c.get('creative_template', '')
            name = '参考视频' if template == 'reference-video' else profiles.get(template, '自选剪辑')
            info = dict(project=pid, name=str(fields.get('projectName') or '门店宣传片')[:120],
                        template=name, template_id=template if template in profiles else '',
                        voice=c.get('voice_speaker', ''), voice_style=c.get('voice_style', ''),
                        music=fields.get('promoMusicMode', ''))
            result_id = hashlib.sha256(target[1].encode()).hexdigest()[:24]
            items[pid] = dict(info=info, result_id=result_id, data=data, assets=source.parent / 'assets',
                              updated=rendered.stat().st_mtime)
        except (AttributeError, KeyError, ValueError, TypeError, OSError):
            # A missing or damaged file must not make other projects unusable.
            continue
    return dict(sorted(items.items(), key=lambda i: i[1]['updated'], reverse=True))


def _opening_duration(entry):
    """Retain the saved opening length with this version, even after a new edit."""
    try:
        seconds = float(entry['data']['state']['shots'][0]['duration'])
        return round(seconds, 1) if math.isfinite(seconds) and seconds >= .1 else None
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _opening_tip(item):
    seconds = item.get('opening_seconds')
    return f'首镜可保留约 {seconds:g} 秒' if seconds else '可沿用相似的开场节奏'


def _hint(reports):
    """Use supplied observations only. A testable suggestion, not an attribution."""
    measured = [item for item in reports if item['views']]
    if not measured:
        return '有播放后再填入后台数据，以便比较下一条。' if reports else ''
    complete = [r for r in measured if r['completion'] is not None]
    engaged = [r for r in measured if r['interactions'] is not None]
    if len(complete) >= 2:
        best = max(complete, key=lambda r: r['completion'])
        if best['completion'] > min(r['completion'] for r in complete):
            return (f"近 {len(complete)} 条有完播数据的作品中，「{best['template']}」的一条完播率最高"
                    f"（{best['completion']:g}%，{best['views']} 次播放）。下条{_opening_tip(best)}，换一个开场细节试试。")
    if len(engaged) >= 2:
        best = max(engaged, key=lambda r: r['interactions'] / r['views'])
        if best['interactions']/best['views'] > min(r['interactions']/r['views'] for r in engaged):
            return (f"近 {len(engaged)} 条有互动数据的作品中，「{best['template']}」的一条每百次播放互动数靠前"
                    f"（{best['views']} 次播放，{best['interactions']} 次互动）。下条{_opening_tip(best)}，换一个结尾提问做对照。")
    recent = measured[0]
    if complete:
        return (f"「{complete[0]['template']}」完播率 {complete[0]['completion']:g}%。"
                "下条保持主题和时长，换最有特色的实拍细节开场，比较相同发布时长的完播率。")
    if engaged:
        recent = engaged[0]
        return (f"「{recent['template']}」{recent['views']} 次播放，{recent['interactions']} 次互动。"
                "下条可在结尾问一个简短的问题，比较同等播放量的互动次数。")
    return (f"「{recent['template']}」有 {recent['views']} 次播放。"
            "下条先换开头，记录相同发布时长的播放量和完播率。")


def _snapshot(app, store, owner, mid, pid='', *, action=None, body=None):
    with store.connect(bool(action)) as db:
        promo_library.get_merchant(store, owner, mid, db=db)
        items = _active(app, store, owner, mid, db)
        current = items.get(pid)
        revision, prefs, reports = 0, dict.fromkeys(_FIELDS, ''), []
        if action:
            _setup(db)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='promo_shop_memory'").fetchone():
            row = db.execute('SELECT revision,prefs FROM promo_shop_memory WHERE owner=? AND merchant=?',
                             (owner, mid)).fetchone()
            if row:
                revision = row['revision']
                prefs.update(json.loads(row['prefs']))
            if action:
                version = body.get('revision', revision)
                if type(version) is not int or version != revision:
                    raise Error('本店记忆或复盘已在其他页面修改，请刷新后再保存。', 409)
                if action == '/memory':
                    for key, label in zip(_FIELDS, ('说话风格', '主要顾客', '避免内容')):
                        if key in body:
                            prefs[key] = _text(body[key], 160, label)
                elif action == '/feedback':
                    if not current:
                        raise Error('请先保存本店已完成的宣传片，再记录发布数据。', 409)
                    if body.get('result_id', current['result_id']) != current['result_id']:
                        raise Error('当前成片已更换，请刷新核对后再填写。', 409)
                    key = (owner, mid, pid, current['result_id'])
                    if body.get('remove') is True:
                        db.execute('DELETE FROM promo_shop_reports WHERE owner=? AND merchant=? AND project=? AND result_id=?', key)
                    else:
                        report = dict(_metrics(body), project=pid, name=current['info']['name'],
                                      template=current['info']['template'], opening_seconds=_opening_duration(current))
                        db.execute('INSERT OR REPLACE INTO promo_shop_reports VALUES(?,?,?,?,?,?)',
                                   (*key, dump(report), time.time()))
                revision += 1
                db.execute('INSERT OR REPLACE INTO promo_shop_memory VALUES(?,?,?,?)',
                           (owner, mid, revision, dump(prefs)))
            for row in db.execute('''SELECT project,result_id,body,updated FROM promo_shop_reports
                                     WHERE owner=? AND merchant=? ORDER BY updated DESC''', (owner, mid)):
                if row['project'] in items:
                    reports.append(dict(json.loads(row['body']), updated=row['updated'], result_id=row['result_id']))
        rid = current['result_id'] if current else ''
        feedback = next((r for r in reports if r['project'] == pid and r['result_id'] == rid), None)
        public = dict(merchant_id=mid, revision=revision, preferences=prefs, count=len(items),
                      last=next((i['info'] for i in items.values()), None), result_id=rid,
                      reports=reports[:_DEPTH], report_count=len(reports), feedback=feedback,
                      suggestion=_hint(reports[:_DEPTH]), can_report=bool(current))
        return public, items


def _cut_entry(entry, cache, source_paths=None):
    import promo_angles
    from promo_diversity import clip_key
    data, folder = entry['data'], entry['assets']
    creator = data['state']['creator']
    shots = data['state'].get('shots', [])
    cuts = []
    for idx, asset in enumerate(data['media'].get('promoClips', [])):
        if idx >= len(shots):
            break
        shot = shots[idx]
        filename = asset.get('file') or ''
        if not _CLIP.fullmatch(filename):
            continue
        path = folder / filename
        try:
            if path.resolve() != path or not path.is_file():
                continue
            if filename not in cache:
                cache[filename] = clip_key(path)
            start, length = float(shot.get('source_start') or 0), float(shot.get('duration') or 0)
            if math.isfinite(start) and math.isfinite(length) and start >= 0 and length > 0:
                cuts.append(dict(key=cache[filename], start=start, seconds=length))
                if source_paths is not None and cache[filename]:
                    source_paths.setdefault(cache[filename], path)
        except (OSError, ValueError, TypeError):
            continue
    try:
        lines = [str(s.get('text') or '').strip()[:180] for s in json.loads(creator.get('promo_speech') or '[]')
                 if isinstance(s, dict) and str(s.get('text') or '').strip()]
    except (TypeError, ValueError):
        lines = []
    if not lines and creator.get('quickmix_audio_mode') != 'music':
        lines = [line.strip()[:180] for line in str(creator.get('voice_text') or '').splitlines() if line.strip()]
    return dict(title=str(creator.get('promo_title') or '')[:80],
                template=creator.get('creative_template', ''), angle=promo_angles.valid(creator.get('promo_angle')),
                opening=lines[0] if lines else '', lines=lines[:45], cuts=cuts)


class _CutMemory(dict):
    """The file index stays on this request, outside the serializable writing context."""
    __slots__ = ('source_paths',)


def for_cut(app, store, owner, shop_id):
    """Internal context only. Never pass library paths or private notes to the writer."""
    if not shop_id:
        return dict(history=[], preferences={}, insight='')
    public, items = _snapshot(app, store, owner, shop_id)
    history, cache, paths = [], {}, {}
    for entry in list(items.values())[:_DEPTH]:
        try:
            history.append(_cut_entry(entry, cache, paths))
        except (KeyError, TypeError, ValueError, AttributeError, OSError):
            continue
    suggestion = public['suggestion'] if any(r['views'] for r in public['reports']) else ''
    context = _CutMemory(history=history, preferences=public['preferences'], insight=suggestion)
    context.source_paths = paths
    return context


def handle(app, handler, store, owner, tail, query, payload):
    import customers
    save = handler.command == 'POST' and tail in ('/memory', '/feedback')
    if not save and not (handler.command == 'GET' and tail == '/memory'):
        raise Error('门店记忆请求方式不支持。', 405)
    data = payload if save else query
    if not isinstance(data, dict):
        raise Error('请检查门店记忆数据。')
    pid = data.get('project') or ''
    if pid and (not isinstance(pid, str) or not _ID.fullmatch(pid)):
        raise Error('请先选择已保存的门店作品。')
    summary, _ = _snapshot(app, store, owner, data.get('merchant_id'), pid,
                           action=tail if save else None, body=data)
    return customers.reply(handler, summary)
