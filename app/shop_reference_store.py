"""Save shooting instructions and a private, reusable reference with their shop."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

import promo_library
import reference_continuity
from customer_store import Error
from reference_source import extract_link, reference_source
from reference_guide import upgrade_guide


_writing = set()
_lock = threading.Lock()
_footage_slots = threading.BoundedSemaphore(2)


def _source_path(store, owner, digest):
    if not re.fullmatch(r'[a-f0-9]{64}', str(digest or '')):
        raise Error('这份旧清单未保存参考原片。', 404)
    scope = hashlib.sha256(owner.encode()).hexdigest()
    path = store.root / 'reference-media' / scope / (digest + '.mp4')
    if path.resolve()!=path.absolute():
        raise Error('参考片目录不可用。',403)
    return path


def _archive_source(store, owner, path):
    with Path(path).open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    dest = _source_path(store, owner, digest)
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Keep the atomic replacement in this account's directory without appending
        # another 32 characters to an already long Windows path.
        temporary = dest.with_name(uuid.uuid4().hex + '.tmp')
        try:
            shutil.copyfile(path, temporary)
            os.replace(temporary, dest)
        finally:
            temporary.unlink(missing_ok=True)
    return digest


def reference_media(store, owner, shop_id, guide_id):
    with store.connect() as db:
        promo_library.get_merchant(store, owner, shop_id, db=db)
        rows = db.execute('SELECT body FROM promo_reference_guides WHERE owner=? AND merchant_id=?',
                          (owner, shop_id)).fetchall()
    guide = next((g for row in rows if (g := json.loads(row['body'])).get('id') == guide_id), None)
    if not guide:
        raise Error('参考清单不存在。', 404)
    path = _source_path(store, owner, guide.get('source_media_ref'))
    if not path.exists():
        import customer_vault
        customer_vault.fetch(store,owner,path)
    if not path.is_file():
        raise Error('参考原片文件暂不可用，已保存的拆解仍可使用。', 404)
    return path


def _source_view(guide, owner):
    if not guide.get('source_media_ref'):
        return guide
    from urllib.parse import urlencode
    maker = owner == 'operator'
    route = '/api/creator/reference-guide/media' if maker else '/api/customer/promo-library/reference-guide/media'
    query = {'shop_id' if maker else 'merchant_id': guide['shop_id'], 'guide_id': guide['id']}
    url = route + '?' + urlencode(query)
    return {**guide, 'source_media_url': url, 'source_download_url': url + '&download=1'}


def _footage_rows(db, owner, shop_id):
    return db.execute("SELECT * FROM promo_media WHERE owner=? AND merchant_id=? AND status='active' "
                      "ORDER BY updated DESC,id", (owner, shop_id)).fetchall()


def _footage_signature(rows, shop, target=0):
    facts = [shop.get(k, '') for k in ('name', 'industry', 'facts', 'address', 'offer_conditions')]
    sources = [(r['id'], r['updated'], r['size']) for r in rows]
    return hashlib.sha256(json.dumps(['multi-range-v3', facts, sources, target], ensure_ascii=False).encode()).hexdigest()


def _present(db, owner, shop, guide):
    guide = _source_view(guide, owner)
    plan = guide.get('footage_plan')
    if not plan:
        return guide
    if plan['signature'] != _footage_signature(_footage_rows(db, owner, shop['id']), shop, guide.get('target_seconds', 0)):
        visible = dict(guide)
        del visible['footage_plan']
        return {**visible, 'footage_plan_stale': True}
    # Derive playback for existing measured guides in memory. Opening a saved
    # project never regenerates footage or overwrites its timeline.
    plan = reference_continuity.arrange(plan, guide['items'])
    lines = {r['shot']: r['narration'] for r in plan['rows']}
    items = [dict(i, narration=lines[i['shot']])
             if i['shot'] in lines and not i.get('narration_edited') else i for i in guide['items']]
    edits = {i['shot']: i['narration'] for i in items if i.get('narration_edited')}
    if edits:
        plan = {**plan, 'rows': [dict(r, narration=edits[r['shot']])
                                if r['shot'] in edits and r['asset_id'] else r for r in plan['rows']]}
    return {**guide, 'items': items, 'footage_plan': plan}


def get(store, owner, shop_id):
    with store.connect() as db:
        shop = promo_library.public_merchant(promo_library.get_merchant(store, owner, shop_id, db=db))
        row = db.execute('SELECT body FROM promo_reference_guides WHERE owner=? AND merchant_id=? '
                         'ORDER BY last_used DESC LIMIT 1', (owner, shop_id)).fetchone()
        return _present(db, owner, shop, upgrade_guide(json.loads(row['body']), shop)) if row else None


def save_narration(store, owner, shop_id, payload):
    """Apply line edits atomically against the guide and wording the shop actually saw."""
    edits = payload.get('edits')
    if not isinstance(edits, list) or not edits:
        raise Error('请选择要保存的镜头台词。')
    with _lock, store.connect(True) as db:
        shop = promo_library.public_merchant(promo_library.get_merchant(store, owner, shop_id, db=db))
        if (str(store.root), owner, shop_id) in _writing:
            raise Error('正在分析这家门店的视频，请稍后再保存台词。', 409)
        latest = db.execute('SELECT signature,body FROM promo_reference_guides WHERE owner=? AND merchant_id=? '
                            'ORDER BY last_used DESC LIMIT 1', (owner, shop_id)).fetchone()
        if not latest:
            raise Error('这家门店还没有拍摄清单。', 404)
        guide = upgrade_guide(json.loads(latest['body']), shop)
        if guide['id'] != payload.get('guide_id'):
            raise Error('这家门店的拍摄清单已更换，请重新打开后再改稿。', 409)
        items = {item['shot']: item for item in guide['items']}
        presented = _present(db, owner, shop, guide)
        if 'footage_plan' in presented:
            guide['footage_plan'] = presented['footage_plan']
        shown = {i['shot']: i['narration'] for i in presented['items']}
        seen = set()
        for edit in edits:
            if not isinstance(edit, dict) or type(edit.get('shot')) is not int:
                raise Error('台词的镜号格式不对。')
            shot, original, text = edit['shot'], edit.get('from'), edit.get('text')
            if shot not in items or shot in seen:
                raise Error('台词镜号重复或已不在当前清单。')
            seen.add(shot)
            if not isinstance(original, str) or not isinstance(text, str) or max(len(original), len(text)) > 500 or '\x00' in text:
                raise Error('每镜的台词最多可写 500 字。')
            item = items[shot]
            text = text.strip()
            if shown[shot] not in (original, text):
                raise Error(f'第 {shot} 镜的台词已在其他页面修改。请复制你的改稿，重新打开清单核对。', 409)
            if shown[shot] != text:
                item.update(narration=text, narration_edited=True)
                planned = next((r for r in guide.get('footage_plan', {}).get('rows', []) if r['shot'] == shot), None)
                if planned and planned['asset_id'] and len(text) > planned['duration'] * 5:
                    guide['footage_plan']['signature'] = ''
        db.execute('UPDATE promo_reference_guides SET body=? WHERE owner=? AND merchant_id=? AND signature=?',
                   (json.dumps(guide, ensure_ascii=False), owner, shop_id, latest['signature']))
        return _present(db, owner, shop, guide)


def _checked_plan(result, guide, assets):
    """Only the current shop's measured clips may be sent to the editor."""
    sources = {a['id']: a['duration'] for a in assets}
    shots = [i['shot'] for i in guide['items']]
    if [r.get('shot') for r in result['rows']] != shots:
        raise Error('选镜结果与当前参考分镜不一致，请重试。', 422)
    selected = {}
    rows = []
    for row in result['rows']:
        status = row.get('status')
        if status not in ('match', 'adapt', 'skip', 'missing'):
            raise Error('未能确认镜头的匹配状态，请重试。', 422)
        asset_id, start, duration = '', 0, 0
        if status in ('match', 'adapt'):
            asset_id = row.get('asset_id')
            start, duration = row.get('source_start'), row.get('duration')
            if (asset_id not in sources
                    or type(start) not in (int, float) or type(duration) not in (int, float)
                    or not math.isfinite(start) or not math.isfinite(duration)
                    or start < 0 or not 0.5 <= duration <= 30 or start+duration > sources[asset_id]+0.011):
                raise Error('选镜时段与原素材不一致，请重新匹配。', 422)
            if any(start < end - .005 and start + duration > begin + .005 for begin, end in selected.get(asset_id, [])):
                raise Error('同一素材的两个镜头重复使用了相同区间，请重新选镜。', 422)
            selected.setdefault(asset_id, []).append((start, start + duration))
        rows.append(dict(shot=row['shot'], status=status, asset_id=asset_id, source_start=start,
                         duration=duration, visual=str(row.get('visual') or '')[:500],
                         narration=str(row.get('narration') or '')[:500],
                         reason=str(row.get('reason') or '')[:500],
                         needs_review=status == 'missing' and row.get('needs_review') is True))
    order = result.get('play_order')
    if order is not None and (not isinstance(order, list) or not all(type(n) is int for n in order)
                              or sorted(order) != sorted(r['shot'] for r in rows if r['asset_id'])):
        raise Error('播放顺序与入选镜头不一致，请重新选镜。', 422)
    return {k: result[k] for k in ('info','analysis_mode','review_mode','inspected_assets','unrecognized_assets','play_order',
                                    'unchecked_assets','analysis_fallback','review_fallback')
            if k in result} | {'rows': rows}


def match_footage(app, store, owner, shop_id, payload, *, operator):
    import reference_footage_plan
    scope = (str(store.root), owner, shop_id)
    guide_id = payload.get('guide_id')
    with _lock, store.connect() as db:
        shop = promo_library.public_merchant(promo_library.get_merchant(store, owner, shop_id, db=db))
        latest = db.execute('SELECT signature,body FROM promo_reference_guides WHERE owner=? AND merchant_id=? '
                            'ORDER BY last_used DESC LIMIT 1', (owner, shop_id)).fetchone()
        if not latest:
            raise Error('请先拆解一条参考视频。', 404)
        guide = upgrade_guide(json.loads(latest['body']), shop)
        if guide.get('id') != guide_id or scope in _writing:
            raise Error('门店清单已更新或正在处理，请稍后重新打开。', 409)
        rows = _footage_rows(db, owner, shop_id)
        if not rows:
            raise Error('请先上传本店的实拍视频。')
        target = payload.get('target_seconds', guide.get('target_seconds', 0))
        if type(target) not in (int, float) or not math.isfinite(target) or (target != 0 and not 4 <= target <= 180):
            raise Error('目标时长可留空，或填写 4～180 秒。')
        signature = _footage_signature(rows, shop, target)
        saved = guide.get('footage_plan', {})
        retry_ai = operator and payload.get('retry_ai') is True and (
            saved.get('analysis_mode') == 'local_visual' or saved.get('review_mode') == 'local_visual')
        if saved.get('signature') == signature and not retry_ai:
            return _present(db, owner, shop, guide)
        if not _footage_slots.acquire(blocking=False):
            raise Error('其他素材正在选镜，请稍后重试。', 429)
        _writing.add(scope)
    try:
        assets = []
        for row in rows:
            entry = promo_library._decode(row)
            assets.append(dict(id=entry['id'], name=entry['name'], duration=entry.get('duration') or 0,
                               category=entry['category'], _path=promo_library._path(store, entry)))
        planning = {**guide, 'target_seconds': target}
        if target:
            total = sum(i['end']-i['start'] for i in guide['items'])
            if total > 0:
                factor = target / total
                planning = {**planning, 'items':[{**i, 'start':i['start']*factor, 'end':i['end']*factor}
                                            for i in guide['items']]}
        result = reference_footage_plan.build(app, planning, shop, assets, operator=operator)
        plan = _checked_plan(result, guide, assets)
        with store.connect(True) as db:
            current = promo_library.public_merchant(promo_library.get_merchant(store, owner, shop_id, db=db))
            newest = db.execute('SELECT signature,body FROM promo_reference_guides WHERE owner=? AND merchant_id=? '
                                'ORDER BY last_used DESC LIMIT 1', (owner, shop_id)).fetchone()
            if (not newest or newest['signature'] != latest['signature']
                    or _footage_signature(_footage_rows(db, owner, shop_id), current, target) != signature):
                raise Error('选镜期间门店资料、素材或参考片有变动，请按最新内容重新选镜。', 409)
            updated = upgrade_guide(json.loads(newest['body']), current)
            updated['target_seconds'] = target
            updated['footage_plan'] = {**plan, 'signature':signature}
            db.execute('UPDATE promo_reference_guides SET body=? WHERE owner=? AND merchant_id=? AND signature=?',
                       (json.dumps(updated, ensure_ascii=False), owner, shop_id, newest['signature']))
            return _present(db, owner, current, updated)
    finally:
        with _lock:
            _writing.discard(scope)
        _footage_slots.release()


def create(app, store, owner, shop_id, link, upload, *, understand, local_visual=False):
    import reference_guide
    shop = promo_library.public_merchant(promo_library.get_merchant(store, owner, shop_id))
    if bool(upload) == bool(link and link.strip()):
        raise ValueError('请粘贴一条参考链接，或选择一个视频文件。')
    source_key = hashlib.sha256(upload[1]).hexdigest() if upload else extract_link(link)
    settings = [shop[name] for name in ('name', 'industry', 'facts', 'address', 'offer_conditions')]
    signature = hashlib.sha256(json.dumps([bool(upload), source_key, settings, understand, local_visual],
                                          ensure_ascii=False).encode()).hexdigest()
    scope = (str(store.root), owner, shop_id)
    with _lock:
        if scope in _writing:
            raise Error('这家门店正在拆解参考片，完成后可查看清单。', 409)
        _writing.add(scope)
    try:
        with store.connect(True) as db:
            promo_library.get_merchant(store, owner, shop_id, db=db)
            params = (owner, shop_id, signature)
            row = db.execute('SELECT body FROM promo_reference_guides WHERE owner=? AND merchant_id=? AND signature=?',
                             params).fetchone()
            if row:
                guide = json.loads(row['body'])
                has_edits = any(item.get('narration_edited') for item in guide['items'])
                if (guide.get('source_media_ref') and _source_path(store, owner, guide['source_media_ref']).is_file()
                        and guide.get('narration_version') == 1 and (not understand or guide['analysis_mode'] == 'ai' or has_edits)):
                    db.execute('UPDATE promo_reference_guides SET last_used=? WHERE owner=? AND merchant_id=? AND signature=?',
                               (time.time(), *params))
                    return _present(db, owner, shop, guide)
        info = {}
        with reference_source(app, link, upload, details=info) as path:
            cached = json.loads(row['body']) if row else None
            if cached and cached.get('narration_version') == 1 and (not understand or cached['analysis_mode'] == 'ai' or any(i.get('narration_edited') for i in cached['items'])):
                guide = cached
            else:
                guide = reference_guide.build(app, path, shop, source_info=info, understand=understand, local_visual=local_visual)
            guide.update(source_media_ref=_archive_source(store, owner, path),
                         source_url=source_key if not upload else '',
                         source_file=Path(upload[0]).name if upload else '')
        guide = upgrade_guide(guide, shop)
        guide.update(id=json.loads(row['body'])['id'] if row else uuid.uuid4().hex, shop_id=shop_id)
        with store.connect(True) as db:
            current = promo_library.get_merchant(store, owner, shop_id, db=db)
            if any(current.get(k, '') != shop[k] for k in ('name','industry','facts','address','offer_conditions')):
                raise Error('门店档案已更新，请按新资料重新拆解。', 409)
            db.execute('INSERT INTO promo_reference_guides(owner,merchant_id,signature,body,last_used) VALUES(?,?,?,?,?) '
                       'ON CONFLICT(owner,merchant_id,signature) DO UPDATE SET body=excluded.body,last_used=excluded.last_used',
                       (*params, json.dumps(guide, ensure_ascii=False), time.time()))
        return _source_view(guide, owner)
    finally:
        with _lock:
            _writing.discard(scope)
