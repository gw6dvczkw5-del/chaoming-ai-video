"""Customer music plans: only authorized tracks, no client-supplied paths."""
import json
import time

from customer_store import Error
import music_catalog
import promo_score


def check(plan, duration):
    try:
        if not isinstance(plan, dict) or type(plan.get('version')) is not int:
            raise Error('请重新选择智能分段配乐。')
        return promo_score.checked_segments(plan, duration, public_only=True)
    except ValueError as exc:
        raise Error(str(exc)) from None
    except (OverflowError, TypeError, OSError):
        raise Error('分段配乐不可用，请重新选择。') from None


def _options(row, catalog):
    """Keep valid choices in ranked order for reopening a hand-edited draft."""
    options = row.get('alternatives', [])
    if not isinstance(options, list):
        raise Error('备选曲目格式无效，请重新选曲。')
    seen = {row['track_id']}
    result = []
    for option in options:
        if not isinstance(option, dict):
            raise Error('备选曲目格式无效，请重新选曲。')
        key = option.get('track_id')
        if not isinstance(key, str) or key in seen or key not in catalog:
            continue
        try:
            offset = promo_score.seconds(option.get('offset'))
        except (OverflowError, ValueError):
            continue
        if 0 <= offset < catalog[key]:
            result.append(dict(track_id=key, offset=offset))
            seen.add(key)
    return result


def apply(payload, clean, *, draft=False):
    """Called after clip validation. Only drafts may await automatic planning."""
    if 'music_mode' not in payload and 'music_plan' not in payload:
        return
    plan = payload.get('music_plan')
    mode = payload.get('music_mode', 'smart' if plan is not None else 'single')
    if mode not in ('single', 'smart'):
        raise Error('请选择智能分段配乐或手动选曲。')
    if ((mode == 'single' and plan is not None)
            or (mode == 'smart' and (clean.get('music') or clean.get('music_preset')))):
        raise Error('只能使用一种配乐方式，请重新选择。')
    if draft:
        clean.update(music_mode=mode, music_plan=None)
    if mode == 'single':
        return
    if plan is None:
        if draft:
            return
        raise Error('请等待智能分段配乐完成，或切换至手动选曲。')
    duration = sum(c['seconds'] for c in clean['clips'] if c.get('selected', True))
    if draft and isinstance(plan, dict) and type(plan.get('duration')) in (int, float):
        # A clip edit may have raced the planner. Preserve the edit, never an
        # outdated arrangement. Quotes always require a fully current plan.
        if not 4 <= duration <= 180 or not duration - .09 <= plan['duration'] <= duration + .09:
            return
    rows = check(plan, duration)
    saved = dict(version=1, duration=duration, segments=[])
    if draft:
        catalog = {t['id']:float(t['duration']) for t in music_catalog.customer_presets()['tracks']}
        signature = plan.get('signature')
        if isinstance(signature, str) and 0 < len(signature) <= 100:
            saved['signature'] = signature
    for row, raw in zip(rows, plan['segments']):
        part = {k:row[k] for k in ('start', 'end', 'role', 'track_id', 'offset')}
        if draft:
            part['alternatives'] = _options(raw, catalog)
        saved['segments'].append(part)
    clean.update(music_mode='smart', music_plan=saved)


def _key(data):
    plan = data.get('music_plan') or {}
    sections = [(s['start'], s['end'], s['track_id'], s['offset']) for s in plan.get('segments', [])]
    clips = [(c['asset'], c.get('start', 0), c.get('seconds', 3))
             for c in data.get('clips', []) if c.get('selected', True)] if sections else []
    return (data.get('music_mode', 'single'), data.get('music', ''), data.get('music_preset', ''),
            data.get('music_volume', 12), sections, clips)


def retire_changed_quotes(db, owner, project, previous, current):
    if 'smart' not in (previous.get('music_mode'), current.get('music_mode')):
        return
    now = _key(current)
    if _key(previous) == now:
        return
    quotes = db.execute("SELECT id,payload FROM quotes WHERE owner=? AND project=? "
                        "AND kind='promo' AND expires>=?", (owner,project,time.time())).fetchall()
    for quote in quotes:
        if _key(json.loads(quote['payload'])) != now:
            db.execute('UPDATE quotes SET expires=0 WHERE id=?', (quote['id'],))
