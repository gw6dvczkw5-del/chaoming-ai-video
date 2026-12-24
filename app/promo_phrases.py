"""Compare reusable wording locally. Only the current shop and batch enter this call."""
from collections import Counter
import re
import unicodedata

from customer_store import Error
from promo_diversity import hint


_BREAK = re.compile(r'[，,。.!！?？、；;：:\n…]+')
_FILLERS = re.compile(r'[呀啊啦嘛呢吧哦哟哈呗噢诶嗯]+')
_LOCKS = re.compile(r'[「“‘"](.*?)[」”’"]')


def _records(payload, history):
    for item in [*reversed(payload.get('previous_versions', [])), *history]:
        lines = item.get('texts') or item.get('lines') or [item.get('opening')]
        words = [s.get('text') if isinstance(s, dict) else s for s in lines]
        if clean := [s.strip() for s in words if isinstance(s, str) and s.strip()]:
            yield clean


def enabled(payload, history):
    return (not payload.get('music_only') and payload.get('template') != 'reference-video'
            and any(_records(payload, history)))


def _plain(value):
    text = re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', value)).casefold()
    return _FILLERS.sub('', text)


def _locked(payload, shop):
    fields = payload.get('template_fields', {})
    return [x for x in (shop.get('name'), shop.get('address'), shop.get('offer_conditions'),
                        *(fields.get(k) for k in ('dish','product','quote','price','conditions',
                                                 'condition','dates','location','hours','budget')),
                        *_LOCKS.findall(payload.get('direction', ''))) if x]


def _phrases(text):
    # Index complete short clauses, and fragments independent of punctuation or shot breaks.
    for part in _BREAK.split(text):
        if len(phrase := _plain(part)) >= 4:
            yield phrase
    plain = _plain(text)
    if 4 <= len(plain) <= 5:
        yield plain
    for i in range(len(plain) - 5):
        yield plain[i:i+6]


def _previous(payload, shop, history, locks):
    # Separate mandatory names before indexing. "Shop + dish" may span a line break.
    previous = set()
    for lines in _records(payload, history):
        script = '\n'.join(lines)
        for word in sorted(locks, key=len, reverse=True):
            script = script.replace(word, '\x00')
        for part in script.split('\x00'):
            previous.update(_phrases(part))
    for text in [*locks, payload.get('facts', ''), shop.get('facts', ''),
                 *payload.get('template_fields', {}).values()]:
        previous.difference_update(_phrases(text or ''))
    return previous


def guidance(context, payload, history):
    if not enabled(payload, history):
        return ''
    # Discard old offers before splitting. Don't leak a portion of a price or condition.
    shop = context.get('confirmed_shop', {})
    previous = _previous(payload, shop, history, _locked(payload, shop))
    counts = Counter()
    for lines in _records(payload, history):
        parts = []
        for text in lines:
            if clean := hint(text):
                for raw in [clean, *_BREAK.split(clean)]:
                    key = _plain(raw)
                    if 4 <= len(key) <= 20 and (key in previous or set(_phrases(raw)) & previous):
                        parts.append(key)
        counts.update(dict.fromkeys(parts, 1))
    context['avoid_phrases'] = [p for p, _ in counts.most_common(16)]
    return ('avoid_phrases 是以前常说的短句，只供避让。开头、中段、结尾都避开旧措辞，'
            '不要拼接以前的半句、只换标点、加语气词或调换语序。尝试新的具体说法。'
            '同一镜同时写 text 和 alternate_text 两种不同说法。备选必须能单独替换本镜，'
            '承上启下、主语、意思、语气、事实、专名和句长保持一致，不能靠别镜也换词才说得通。'
            '两种写法都遵守本次要求，店名、品名、指定原话、数字和活动条件要保留，不为求变化添减事实。')


def _repeats(lines, previous):
    matched = []
    for i, line in enumerate(lines):
        hits = set(_phrases(line)) & previous
        if i:
            # A reused expression may now straddle two shots.
            tail, head = _plain(lines[i-1])[-5:], _plain(line)[:5]
            joined = tail + head
            hits.update(joined[j:j+6] for j in range(len(joined)-5) if joined[j:j+6] in previous)
        matched.append(len(hits))
    return matched


def _swappable(original, alt, locks):
    if not isinstance(alt, str) or not alt.strip() or len(alt) > 60 or '\x00' in alt:
        return False
    from promo_template_writer import claim_signature
    if claim_signature(original) != claim_signature(alt):
        return False
    if any((word in original) != (word in alt) for word in locks):
        return False
    return abs(len(_plain(alt)) - len(_plain(original))) <= max(3, len(_plain(original)) // 3)


def select(output, payload, shop, history, parse):
    """Keep shot identities. Run the full script validation and timing on any changed take."""
    result = parse(output)
    if not enabled(payload, history):
        return result
    locks = _locked(payload, shop)
    previous = _previous(payload, shop, history, locks)
    lines = [line['text'] for line in result['lines']]
    hits = _repeats(lines, previous)
    count = 0
    for i, row in enumerate(output['lines']):
        if not any(hits[i:i+2]):
            continue
        alt = row.get('alternate_text')
        if lines[i] in payload.get('direction', '') or not _swappable(lines[i], alt, locks):
            continue
        candidate = lines.copy()
        candidate[i] = ' '.join(alt.split())
        next_hits = _repeats(candidate, previous)
        if any(b > a for a,b in zip(hits, next_hits)) or next_hits == hits:
            continue
        if any(i != j and _plain(candidate[i]) == _plain(text) for j,text in enumerate(lines)):
            continue
        try:
            result = parse(dict(output, lines=[dict(r, text=t) for r,t in zip(output['lines'], candidate)]))
        except Error:
            continue  # An optional alternate must never invalidate a good draft.
        count += 1
        lines, hits = candidate, next_hits
    result['phrase_check'] = dict(repeats=sum(bool(n) for n in hits), alternates=count,
                                  opening=bool(hits and hits[0]))
    return result
