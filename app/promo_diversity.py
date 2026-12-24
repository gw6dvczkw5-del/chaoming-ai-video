"""Avoid recent shop cuts before sampling frames. Never re-pair generated lines and pictures."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import hashlib
import math
from pathlib import Path
import re
import unicodedata


def clip_key(path):
    """A bounded, rename-independent match hint, never an asset ID or authorization check."""
    try:
        path = Path(path)
        size = path.stat().st_size
        if not size:
            return ''
        block = 32768
        digest = hashlib.blake2b(str(size).encode(), digest_size=20)
        with path.open('rb') as stream:
            for start in sorted({0, max(0, (size-block)//2), max(0, size-block)}):
                stream.seek(start)
                digest.update(stream.read(block))
        return digest.hexdigest()
    except OSError:
        return ''


def _merge(intervals):
    result = []
    for start, end in sorted(intervals):
        if result and start <= result[-1][1]:
            result[-1] = result[-1][0], max(result[-1][1], end)
        else:
            result.append((start, end))
    return result


def _overlap(spans, start, end):
    return sum(max(0., min(end, b) - max(start, a)) for a, b in spans)


def _gaps(spans, lo, hi):
    """Unused half-open intervals, rounded *inward* to the editor's milliseconds."""
    cursor = math.ceil(lo * 1000 - 1e-6)
    limit = math.floor(hi * 1000 + 1e-6)
    for a, b in spans:
        end = min(limit, math.floor(a * 1000 + 1e-6))
        if end > cursor:
            yield cursor / 1000, end / 1000
        cursor = max(cursor, math.ceil(b * 1000 - 1e-6))
        if cursor >= limit:
            return
    if cursor < limit:
        yield cursor / 1000, limit / 1000


def _unused_samples(group, spans, duration, minimum):
    """Keep clean cells, then look across former cell boundaries before sampling frames."""
    clean = [(a,b) for _,a,b in group if _overlap(spans,a,b) < 1e-6]
    gaps = list(_gaps(_merge([*spans, *clean]), 0, duration))
    # Use the same contact-sheet budget. Split long free runs evenly rather than
    # presenting a five-second row and a short leftover with little room for speech.
    counts = [0] * len(gaps)
    for _ in range(len(group)-len(clean)):
        choices = [(min(5., (b-a)/(counts[j]+1)), b-a, j) for j,(a,b) in enumerate(gaps)
                   if b-a > 5*counts[j] + 1e-6 and (not counts[j] or b-a >= 3*(counts[j]+1))]
        if not choices:
            break
        width, _, j = max(choices)
        if width < minimum:
            break
        counts[j] += 1
    for (a,b), count in zip(gaps, counts):
        # Compute a shared edge once to avoid a 1 ms collision at a half-ms.
        edges = [round((a+(b-a)*n/count)*1000) for n in range(count+1)] if count else []
        for n in range(count):
            width = min(edges[n+1]-edges[n],5000)
            start = (edges[n]+edges[n+1]-width)//2
            clean.append((start/1000,(start+width)/1000))
    # Associate the remaining IDs in source order, keeping a clean cell's ID
    # when it is the only one left. No model response exists at this stage.
    proposed, first = {}, 0
    for n,(a,b) in enumerate(sorted(clean)):
        last = len(group)-len(clean)+n
        j = min(range(first,last+1), key=lambda idx: abs(group[idx][1]+group[idx][2]-a-b))
        proposed[group[j][0]] = a,b
        first = j+1
    return proposed


def _plain(line):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', line)).casefold()


def _similar(value, previous):
    if not value:
        return False
    if value in previous:
        return True
    return len(value) >= 6 and any(
        .72 <= len(line)/len(value) <= 1.38 and SequenceMatcher(None, line, value).ratio() >= .84
        for line in previous)


def hint(line):
    # Exclude old offers from the writing request. They still participate in the local check.
    return '' if re.search(r'[\d￥¥%％]|限时|满减|[折券元]|赠送|免费|立减|买一送|优惠|套餐|周年', line) else line[:48]


class Recent:
    def __init__(self, clips, indices, history, batch, *, template=''):
        self.keys = [clip_key(c['path']) for c in clips]
        self.ids = dict(zip(indices, self.keys))
        self.used, self.first = defaultdict(list), defaultdict(list)
        self.previous, self.openings, self.titles = set(), set(), set()
        self.samples = []
        self.visual_history = []
        self.visual = {}
        self.visual_skipped = False
        self.excluded = self.shifted = 0
        self.count = 0
        seen, versions = set(), {}
        self.priority = defaultdict(list)
        for pos, item in enumerate([*reversed(batch), *history[:8]]):
            if not isinstance(item, dict):
                continue
            title, opening = item.get('title', ''), item.get('opening', '')
            lines = item.get('texts') or item.get('lines') or []
            lines = [s if isinstance(s, str) else s.get('text', '') for s in lines if isinstance(s,(str,dict))]
            lines = [s.strip() for s in lines if isinstance(s, str) and s.strip()][:80]
            opening = opening or (lines[0] if lines else '')
            order, segments = [], []
            for n, cut in enumerate(item.get('cuts') or []):
                if not isinstance(cut, dict):
                    continue
                key = cut.get('key') or self.ids.get(cut.get('clip'))
                start, seconds = cut.get('start'), cut.get('seconds')
                if (not key or type(start) not in (int,float)
                        or type(seconds) not in (int,float) or not 0 <= start < 86400 or not 0 < seconds <= 120):
                    continue
                self.visual_history.append((key, start, seconds, n, pos,
                                            pos < len(batch) or bool(template and item.get('template') == template)))
                if key not in self.keys:
                    continue
                segment = (start, start + seconds)
                self.used[key].append(segment)
                segments.append((key, segment))
                if n == 0:
                    self.first[key].append(segment)
                order.append(('C'+str(self.keys.index(key)+1), round(start, 2)))
            if not (title or opening or lines or order or item.get('cuts')):
                continue
            if segments:
                if pos < len(batch):
                    for key, segment in segments:
                        self.priority[key].append(segment)
                else:
                    versions.setdefault(tuple(segments), bool(template and item.get('template') == template))
            signature = (title, opening, tuple(segments))
            if signature in seen:
                continue
            seen.add(signature)
            self.count += 1
            self.titles.add(_plain(title))
            self.openings.add(_plain(opening))
            self.previous.update(_plain(s) for s in [opening, *lines] if s)
            self.samples.append(dict(title=hint(title), opening=hint(opening),
                                     phrases=[v for s in lines[1:4] if (v := hint(s))],
                                     order=[tag for tag,_ in order[:8]]))
        self.used = {k: _merge(v) for k,v in self.used.items()}
        self.first = {k: _merge(v) for k,v in self.first.items()}
        # All batch siblings and the two newest matching edits take precedence.
        # Older projects may have no template, so fall back to recency for those.
        ordered = sorted(versions, key=versions.get, reverse=True)
        for segments in ordered[:2]:
            for key, segment in segments:
                self.priority[key].append(segment)
        self.priority = {k: _merge(v) for k,v in self.priority.items()}
        # If there is room, keep the third and fourth same-topic versions out too.
        topic = defaultdict(list, {k:list(v) for k,v in self.priority.items()})
        for segments in ordered[2:4]:
            if versions[segments]:
                for key, segment in segments:
                    topic[key].append(segment)
        self.topic = {k: _merge(v) for k,v in topic.items()}

    def _best_start(self, key, lo, hi, start, size):
        """Find the least reused crop of this length; keep the original on ties."""
        spans = [v.get(key, []) for v in (self.priority, self.topic, self.first, self.used)]
        lower, upper = math.ceil(lo*1000-1e-6), math.floor((hi-size)*1000+1e-6)
        if upper < lower:
            return start
        choices = {lower, upper, round(start*1000)}
        for layer in spans:
            for a,b in layer:
                choices.update((math.floor((a-size)*1000+1e-6), math.ceil(b*1000-1e-6)))
        def cost(x):
            return (*[round(_overlap(s,x,x+size),6) for s in spans], abs(x-start))
        return min((x/1000 for x in choices if lower <= x <= upper), key=cost)

    def prepare(self, windows, clips, seconds):
        """Prefer complete unused ranges, retaining enough footage for the target."""
        result = dict(windows)
        cells = defaultdict(list)
        for tag, (i,a,b) in windows.items():
            cells[i].append((tag, a, b))
        desired = max(1, round(seconds/3.1))
        minimum = max(1.5, min(2.5, seconds/desired*.65))
        for i, group in cells.items():
            key = self.keys[i]
            spans = self.used.get(key, [])
            if not spans:
                continue
            for j, (tag, a, b) in enumerate(group):
                if not _overlap(spans, a, b):
                    continue
                # Full-length fallback for a short or heavily reused source.
                lo = (a + group[j-1][2])/2 if j else 0.
                hi = (b + group[j+1][1])/2 if j+1 < len(group) else clips[i]['duration']
                span = b-a
                x = self._best_start(key, lo, hi, a, span)
                if abs(x-a) >= .0005:
                    result[tag] = (i, x, round(x+span,3))

        # Try a new partition of each source. If there is not enough truly fresh
        # footage, spend the available slack on the largest overlaps first.
        baseline = result.copy()
        layers = [self.priority]
        if self.topic != self.priority:
            layers.append(self.topic)
        for layer in [*layers, self.used]:
            proposals, fresh = [], {}
            for i,tags in cells.items():
                spans = layer.get(self.keys[i], [])
                group = [(tag,*baseline[tag][1:]) for tag,_,_ in tags]
                clean = _unused_samples(group, spans, clips[i]['duration'],
                                        min(1.65, minimum) if layer is self.topic else minimum)
                fresh.update({tag:(i,a,b) for tag,(a,b) in clean.items()})
                current = [(a,b) for j,a,b in result.values() if j == i]
                saved = sum(_overlap(spans,a,b) for a,b in current)
                if not clean or saved < 1e-6:
                    continue
                cost = sum(b-a for a,b in current) - sum(b-a for a,b in clean.values())
                proposals.append((saved/max(.001,cost),i,clean))
            # An exhausted take may be omitted altogether when the remaining
            # clean shots cover the brief at the requested pace.
            longest = sorted((b-a for _,a,b in fresh.values()), reverse=True)[:desired]
            if len(longest) >= min(len(windows),desired) and sum(longest) >= seconds-.001:
                result = fresh
                continue
            for _, i, clean in sorted(proposals, reverse=True):
                other = [b-a for j,a,b in result.values() if j != i]
                sizes = sorted(other+[b-a for a,b in clean.values()], reverse=True)
                if sum(sizes) < seconds-.001 or len(sizes) < min(len(result), desired):
                    continue
                # Avoid replacing usable three-second slots with many tiny
                # fragments just to dodge a much older, unrelated version.
                if layer is self.used and sum(sizes[:desired]) < seconds+min(2.,seconds*.12)-.001:
                    continue
                for tag,_,_ in cells[i]:
                    if tag in clean:
                        result[tag] = (i, *clean[tag])
                    else:
                        result.pop(tag, None)

        result = {tag:result[tag] for tag in windows if tag in result}
        candidates = []
        for tag,(i,a,b) in result.items():
            key = self.keys[i]
            overlap = _overlap(self.used.get(key, []),a,b)
            if overlap > 1e-6:
                candidates.append((_overlap(self.priority.get(key, []),a,b)/(b-a),
                                   _overlap(self.first.get(key, []),a,b), overlap/(b-a), tag))
        coverage = sum(b-a for i,a,b in result.values())
        counts = Counter(i for i,a,b in result.values())
        for _, opening_overlap, _, tag in sorted(candidates, reverse=True):
            i, a, b = result[tag]
            reserve = seconds+min(2.,seconds*.12)
            other = sorted((y-x for k,(_,x,y) in result.items() if k != tag), reverse=True)
            if (sum(other[:desired]) < reserve-.001 and len(other) >= desired
                    and b-a > other[desired-1]+.001):
                continue
            # Two complete four-second shots are enough for an eight-second draft if
            # the alternative is a third shot which repeats the previous opening.
            keep = int(seconds/3.1) if opening_overlap > .15 else desired
            if (counts[i] <= 1 or coverage - (b-a) < seconds-.001
                    or len(result) <= max(1, keep)):
                continue
            del result[tag]
            counts[i] -= 1
            coverage -= b-a
        self.excluded = len(windows)-len(result)
        self.shifted = sum(window != windows[tag] for tag,window in result.items())
        return result

    def hints(self, windows):
        def matches(layer):
            return [tag for tag,(i,a,b) in windows.items()
                    if _overlap(layer.get(self.keys[i], []),a,b) > 1e-6]
        used = matches(self.used)
        return dict(recent=self.samples, used_segments=used, **self.visual,
                    fresh_segments=[tag for tag in windows if tag not in used],
                    priority_used_segments=matches(self.priority),
                    recent_opening_segments=matches(self.first))

    def fit(self, result, rows, windows):
        """Only trim inside the selected contact-sheet row and keep its focal frame.

        The editor can use shot_windows while fitting measured speech. Do not
        expose file identifiers or other projects' edit histories to the client.
        """
        bounds = []
        for cut,row in zip(result['cuts'], rows):
            i,a,b = windows[row['window']]
            key = self.keys[i]
            start,size = cut['start'],cut['seconds']
            if (cut.get('locked') or cut.get('manual') or self.ids[cut['clip']] != key
                    or start < a-1e-6 or start+size > b+1e-6):
                bounds.append(dict(start=start, end=round(start+size,3)))
                continue
            if _overlap(self.used.get(key, []),start,start+size) > 1e-6:
                margin = min(.65, (b-a)*.2)  # reference_content.contact_sheet
                focus = {'early':a+margin, 'middle':(a+b)/2, 'late':b-margin}[row['focus']]
                # Very short shots may already end just before a sampled frame.
                anchor = min(max(focus,start),start+size-.001)
                start = self._best_start(key, max(a,anchor-size+.001), min(b,anchor+size), start, size)
                cut['start'] = start
            for layer in (self.used, self.topic, self.priority):
                gap = next(((lo,hi) for lo,hi in _gaps(layer.get(key, []),a,b)
                            if lo <= start+1e-6 and hi >= start+size-1e-6), None)
                if gap:
                    a,b = gap
                    break
            bounds.append(dict(start=a, end=b))
        result['shot_windows'] = bounds

    def review(self, result):
        repeated, priority, total, opening = 0., 0., 0., False
        reused, primary = [], []
        for n, cut in enumerate(result['cuts']):
            key = self.ids[cut['clip']]
            start, end = cut['start'], cut['start'] + cut['seconds']
            total += cut['seconds']
            overlap = _overlap(self.used.get(key, []), start, end)
            recent = _overlap(self.priority.get(key, []), start, end)
            repeated += overlap
            priority += recent
            if overlap > 1e-6:
                reused.append(n+1)
            if recent > 1e-6:
                primary.append(n+1)
            if n == 0:
                opening = _overlap(self.first.get(key, []), start, end) > .15
        lines = [_plain(line['text']) for line in result['lines']]
        copies = sum(_similar(line, self.previous) for line in lines)
        same_hook = bool(lines and _similar(lines[0], self.openings))
        check = result.get('phrase_check') or {}
        copies = check.get('repeats', copies)
        same_hook = check.get('opening', same_hook)
        same_title = _similar(_plain(result['title']), self.titles)
        notes = [f'已对照 {self.count} 条近期作品']
        if self.visual:
            notes.append('已比对实拍画面')
        elif self.visual_skipped:
            notes.append('画面比对未完成，已按取段时间筛选')
        if check.get('alternates'):
            notes.append(f'已替换 {check["alternates"]} 句相似旁白')
        if self.excluded + self.shifted:
            notes.append(f'已避开或调整 {self.excluded + self.shifted} 个旧片段')
        if opening:
            notes.append('开场画面有重叠')
        if same_hook:
            notes.append('开头台词相似')
        if same_title:
            notes.append('标题相似')
        if copies > int(same_hook):
            notes.append(f'{copies} 句台词相似')
        if reused:
            shots = '、'.join(map(str,reused[:6])) + ('等' if len(reused)>6 else '')
            notes.append(f'第 {shots} 镜预计沿用约 {repeated:.2f} 秒画面')
        return dict(history_count=self.count, excluded_windows=self.excluded, shifted_windows=self.shifted,
                    reused_seconds=round(repeated,3), reused_shots=reused,
                    priority_reused_seconds=round(priority,3), priority_reused_shots=primary,
                    fresh_seconds=round(total-repeated,3), repeat_lines=copies, repeat_title=same_title,
                    repeat_opening=opening or same_hook, message='，'.join(notes)+'。')
