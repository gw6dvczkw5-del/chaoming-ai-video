"""Compare actual footage before the model sees its contact sheets.

All changes happen inside disjoint time windows before writing. A returned
caption is never silently moved to a different picture after generation.
"""
from collections import defaultdict

from promo_diversity import _overlap


def _history(recent, clips, sources):
    # Only resolved files from this request's authorised clips and shop.
    # Batch records carry indices, never paths supplied by a browser.
    files = dict(sources)
    files.update((key, c['path']) for key, c in zip(recent.keys, clips) if key)
    seen, records = set(), []
    # Sample across versions rather than exhausting the budget on one long cut.
    for key, a, length, idx, rank, topic in sorted(recent.visual_history, key=lambda v: (v[3],v[4])):
        if key not in files or (key,a,length) in seen:
            continue
        seen.add((key,a,length))
        records.append(((files[key], a, length), idx == 0, rank, topic))
        if len(records) >= 80:
            break
    return records


def _options(windows):
    # Compare the whole scene and both ends. Trimming can drop an old
    # composition at one end of a pan without crossing a scene boundary.
    for tag, (i, a, b) in windows.items():
        yield tag, (i,a,b)
    for tag, (i, a, b) in windows.items():
        if b-a >= 2.6:
            for fraction in (.14, .29):
                trim = round((b-a)*fraction, 3)
                yield tag, (i,a,round(b-trim,3))
                yield tag, (i,round(a+trim,3),b)


def _capacity(windows, count):
    return sum(sorted((b-a for _,a,b in windows.values()), reverse=True)[:count])


def screen(recent, clips, windows, seconds, sources, ffmpeg):
    try:
        import promo_visual as vision
    except ImportError:
        recent.visual_skipped = True
        return windows
    history = _history(recent, clips, sources)
    if not history or not windows:
        return windows
    variants = list(_options(windows))
    samples = [(clips[i]['path'],a,b-a) for _,(i,a,b) in variants]
    vectors = vision.signatures(samples + [r[0] for r in history], ffmpeg=ffmpeg)
    topics = set(sorted({rank for _,_,rank,topic in history if topic})[:4])
    prior = [(v, first, rank) for v,(_,first,rank,_) in zip(vectors[len(samples):],history) if v]
    if not prior or not any(vectors[:len(samples)]):
        recent.visual_skipped = True
        return windows
    all_old = [v for v,*_ in prior]
    preferred = [v for v,_,rank in prior if rank < 2 or rank in topics] or all_old
    latest = [v for v,_,rank in prior if rank < 2]
    openings = [v for v,first,_ in prior if first]
    recent.visual_skipped = len(prior) < len(history) or not all(vectors[:len(windows)])
    choices = defaultdict(list)
    for (tag, region), signature in zip(variants, vectors):
        if not signature:
            continue
        i,a,b = region
        key = recent.keys[i]
        similarity = vision.closest(signature, preferred)
        opening = vision.closest(signature, openings)
        overall = vision.closest(signature, all_old)
        last = vision.closest(signature, latest)
        # A hard match is more important than a small difference in colour.
        # Penalise older material too, but allow it if the store has few shots.
        cost = (max(0., similarity-.58) + .20*(similarity >= vision.SIMILAR)
                + max(0., last-.58) + .16*(last >= vision.SIMILAR)
                + .32*max(0., overall-.62) + .28*max(0., opening-.60)
                + .10*_overlap(recent.used.get(key, []),a,b)/(b-a)
                + .04*((windows[tag][2]-windows[tag][1])-(b-a)))
        choices[tag].append((cost,region,signature,similarity,opening))
    selected = dict(windows)
    target = min(len(windows), max(1, round(seconds/3.1)))
    reserve = min(_capacity(windows,target),seconds+min(2.,seconds*.06))
    # Prioritise the largest actual improvement. Never trade away the time
    # needed for the requested pace, even if every frame matches an old film.
    picks, changes = {}, []
    for tag, options in choices.items():
        if options[0][1] != windows[tag]:
            continue
        picks[tag] = options[0]
        for index, opt in enumerate(options[1:],1):
            gain = options[0][0]-opt[0]
            if gain >= .055:
                changes.append((gain,tag,index))
    for _,tag,index in sorted(changes, reverse=True):
        if selected[tag] != windows[tag]:
            continue
        opt = choices[tag][index]
        if _capacity({**selected,tag:opt[1]},target) >= reserve-.0001:
            selected[tag],picks[tag] = opt[1],opt

    # Drop the worst redundant rows first while retaining the safest option
    # for each pair. Pairs that cannot be removed are flagged for the model.
    # Keep undetected rows available instead of calling them unique.
    ordered = sorted(picks, key=lambda t:(picks[t][0], selected[t][1]-selected[t][2]))
    redundant, kept = [], []
    for tag in ordered:
        near = [other for other in kept
                if vision.similarity(picks[tag][2], picks[other][2]) >= vision.SIMILAR]
        if near or picks[tag][3] >= vision.SIMILAR:
            redundant.append(tag)
        if not near:
            kept.append(tag)
    for tag in reversed(redundant):
        trial = {t:w for t,w in selected.items() if t != tag}
        if len(trial) >= target and _capacity(trial,target) >= reserve-.0001:
            selected = trial
    kept = [t for t in ordered if t in selected]
    pairs = [[a,b] for i,a in enumerate(kept) for b in kept[i+1:]
             if vision.similarity(picks[a][2],picks[b][2]) >= vision.SIMILAR]
    similar = [t for t in kept if picks[t][3] >= vision.SIMILAR]
    hooks = [t for t in kept if picks[t][4] >= vision.SIMILAR]
    recent.visual = dict(visual_choices=[t for t in kept if t not in similar and t not in hooks],
                         similar_scenes=similar, similar_openings=hooks, lookalikes=pairs[:36])
    return selected


def describe(recent, report, rows):
    if not recent.visual:
        return
    tags = [row['window'] for row in rows]
    similar = set(recent.visual['similar_scenes'])
    repeated = [i+1 for i,t in enumerate(tags) if t in similar]
    report['similar_shots'] = repeated
    report['partial_visual'] = recent.visual_skipped
    if repeated:
        report['message'] += '第 ' + '、'.join(map(str,repeated)) + ' 镜和旧片画面相近。'
    if recent.visual_skipped:
        report['message'] += '部分片段未取得清晰画面，按取段时间判断。'
