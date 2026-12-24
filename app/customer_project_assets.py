"""Reversible visibility of original uploads within a single customer's project."""
import json
import time

from customer_store import Error


def asset_roles(payload):
    roles = {}
    for field, label in (('photo', '人物照片'), ('face_reference', '笑脸参考图'), ('voice', '旁白'), ('music', '背景音乐'),
                         ('reference_photo', '对口型照片'), ('reference_video', '对口型参考视频'),
                         ('source', '字幕原片'), ('audio_asset', '数字人旁白'), ('digital_audio_asset', '数字人旁白')):
        if payload.get(field):
            roles.setdefault(payload[field], []).append(label)
    for clip in payload.get('clips', []):
        if clip.get('selected', True):
            roles.setdefault(clip['asset'], []).append('已勾选镜头')
    for index, aid in enumerate(payload.get('photo_ids', []), 1):
        roles.setdefault(aid, []).append(f'第 {index} 镜照片')
    return roles


def require_available(db, owner, project, payload, previous_caption=None):
    references = set(asset_roles(payload))
    caption = payload.get('caption_edit')
    if caption and caption != previous_caption:
        references.add(caption['source'])
    if not references:
        return
    hidden = db.execute('SELECT id FROM assets WHERE owner=? AND project=? AND removed=1', (owner, project))
    if any(row['id'] in references for row in hidden):
        raise Error('这项素材已移出本作品。请先在“已移出的素材”中恢复，再选用或编辑。', 422)


def preserve_draft(db, owner, project, clean, previous):
    require_available(db, owner, project, clean, previous.get('caption_edit'))
    hidden = {row['id'] for row in db.execute(
        'SELECT id FROM assets WHERE owner=? AND project=? AND removed=1', (owner, project))}
    if hidden:
        # Older editors and filtered grids omit hidden rows on the next autosave.
        clean['clips'] = ([clip for clip in clean['clips'] if clip['asset'] not in hidden] +
                          [clip for clip in previous.get('clips', []) if clip['asset'] in hidden])


def set_removed(store, owner, project, asset_id, removed, keep_caption=False, close_quotes=False):
    if not isinstance(project, str) or not isinstance(asset_id, str):
        raise Error('请选择本作品中的上传素材。')
    closed_quotes = []
    with store.connect(write=True) as db:
        work = store.project(owner, project, db)
        asset = store.asset(owner, asset_id, project, db)
        library_copy = db.execute('SELECT 1 FROM promo_media_uses WHERE owner=? AND project=? AND asset=?',
                                  (owner, project, asset_id)).fetchone()
        if asset['origin'] != 'upload' or asset['from_library'] or library_copy:
            raise Error('只有本作品的原始上传素材可以移出或恢复。', 409)
        if bool(asset['removed']) == removed:
            return {'id': asset_id, 'removed': removed, 'closed_quotes': []}
        if removed:
            draft = json.loads(work['draft'])
            roles = asset_roles(draft).get(asset_id, [])
            if roles:
                raise Error('素材正在用于' + '、'.join(dict.fromkeys(roles)) +
                            '。请在制作区取消勾选或清空相应选项，保存草稿后再移出。', 409)
            caption = draft.get('caption_edit') or {}
            if caption.get('source') == asset_id and keep_caption is not True:
                raise Error('这段视频有已校对的字幕。选择“保留字幕并移出”将保存校对稿，恢复原片后可继续编辑。',
                            409, 'asset_caption_in_use')
            quotes = db.execute('SELECT id,payload FROM quotes q WHERE owner=? AND project=? AND expires>=? '
                                'AND NOT EXISTS (SELECT 1 FROM requests r WHERE r.owner=q.owner AND r.quote_id=q.id)',
                                (owner, project, time.time()))
            closed_quotes = [q['id'] for q in quotes if asset_id in asset_roles(json.loads(q['payload']))]
            if closed_quotes and close_quotes is not True:
                raise Error(f'这项素材用于 {len(closed_quotes)} 份尚未提交的有效报价。关闭这些报价后可以移出；'
                            '也可以取消，保留原报价。', 409, 'asset_quote_in_use')
            # submit() uses the same write lock; a recorded request always wins protection.
            db.executemany('UPDATE quotes SET expires=0 WHERE id=? AND owner=? AND project=?',
                           [(qid, owner, project) for qid in closed_quotes])
        db.execute('UPDATE assets SET removed=? WHERE id=? AND owner=? AND project=?',
                   (int(removed), asset_id, owner, project))
    return {'id': asset_id, 'removed': removed, 'closed_quotes': closed_quotes}
