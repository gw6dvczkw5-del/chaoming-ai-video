"""Order verified cuts across analysis batches without changing their reference IDs."""
from collections import defaultdict
from itertools import groupby
import re


POSES = ('seated', 'upright', 'transition', 'unknown')
_PERSON = re.compile(r'男子|女士|女子|男士|男生|女生|小伙|姑娘|男孩|女孩|店主|店员|老板|人物|主播')
_CLOTHES = re.compile(r'([黑白灰红蓝黄绿紫粉橙棕])(?:色)?(?:的)?(?:衣|短袖|上衣|外套|衬衫|T恤|卫衣|裙|西装)')
_PLACE = re.compile(r'湖[畔边面里水岸]|海[边岸面]|河[岸边面]|室内|店内|门口|院子|厨房|餐厅|柜台|客厅|办公室|公园|山顶|草地')
_BRIDGE = re.compile(r'起身|坐下|落座|站起|起立|由坐|由站|从椅|起坐|转场|多人|两[位名个]|一男一女')
_STORY = re.compile(r'首先|接下来|紧接着|然后|最后|第[一二三四五六七八九十\d]+[步骤道]|刚才|回到')
_VIEW = re.compile(r'俯拍|仰拍|背面|背影|侧面|侧身|特写|远景|近景|全景|中景')


def motion(data):
    """Bound optional evidence. Unknown, cutaways and actual sit/stand movements are barriers."""
    if not isinstance(data, dict) or data.get('pose') not in POSES:
        return {}
    return {'pose': data['pose'], **{k: data[k].strip()[:40] if isinstance(data.get(k), str) else ''
                                     for k in ('subject', 'setting', 'framing')}}


def _describe(row):
    text = row.get('visual') or ''
    if _BRIDGE.search(text):
        return {}
    evidence = motion(row.get('motion'))
    if evidence:
        return evidence if evidence['pose'] in ('seated', 'upright') and evidence['subject'] else {}
    # Old guides only have an actual-cut description. Never read a filename, the
    # reference script or a merchant's claims as evidence of what the camera saw.
    person = _PERSON.search(text)
    if not person:
        return {}
    clothes = _CLOTHES.search(text)
    places = _PLACE.findall(text)
    place = next((p for p in places if p[0] in '湖海河'), places[0] if places else '')
    view = _VIEW.search(text)
    seated = re.search(r'坐在|坐着|坐于|坐姿|端坐|就坐', text)
    upright = re.search(r'站在|站着|站立|站姿|直立|行走|走[来向过近路动]|慢跑|奔跑|跑步|摆臂', text)
    if seated and upright:
        return {}
    return {'subject': (clothes[1] if clothes else '') + person[0],
            'setting': re.sub(r'^([湖海河]).$', r'\1', place),
            'framing': view[0] if view else '',
            'pose': 'seated' if seated else 'upright' if upright else '', 'legacy': True}


def _evidence(rows, anchors):
    observations = [_describe(r) for r in rows]
    # A saved description may omit posture/background on the next fragment of
    # a continuous take. Only infer within the same unambiguous subject/source.
    known = defaultdict(set)
    for r, obs in zip(rows, observations):
        if obs.get('legacy'):
            for field in ('pose', 'setting'):
                if obs[field]:
                    known[r['asset_id'], obs['subject'], field].add(obs[field])
    for r, obs in zip(rows, observations):
        if obs.get('legacy'):
            for field in ('pose', 'setting'):
                values = known[r['asset_id'], obs['subject'], field]
                if not obs[field] and len(values) == 1:
                    obs[field] = next(iter(values))
        if (not obs.get('pose') or r['shot'] in anchors or r.get('locked')
                or _STORY.search(r.get('narration') or '')):
            yield None, r, {}
        else:
            yield (obs['subject'], obs['setting']), r, obs


def _touching(a, b):
    # Small gaps from trimming a gesture do not justify reversing it. Preserve
    # both exact ranges; never extend them into the unreviewed gap.
    return (a['asset_id'] == b['asset_id'] and
            -.011 <= b['source_start'] - a['source_start'] - a['duration'] <= .35)


def _reconnect(group):
    """Reunite adjacent source ranges, preserving the first appearance of each take."""
    chains = []
    for index, row in sorted(enumerate(group), key=lambda pair: (pair[1]['asset_id'], pair[1]['source_start'])):
        if not chains or not _touching(chains[-1][1][-1], row):
            chains.append([index, []])
        chain = chains[-1]
        chain[0] = min(chain[0], index)
        chain[1].append(row)
    return [row for _, chain in sorted(chains) for row in chain]


def skip_repeats(rows, items, target_seconds):
    """A redundant pickup can be omitted only when no timing or dialogue depends on it."""
    selected = [r for r in rows if r.get('asset_id')]
    protected = {i['shot'] for i in items if i.get('narration_edited') or i.get('locked')}
    remaining = sum(r['duration'] for r in selected)
    seen, removed = {}, 0
    for index, row in enumerate(selected):
        duplicate = row.pop('duplicate_of', None)
        earlier = seen.get(duplicate) if type(duplicate) is int and duplicate > 0 else None
        evidence = row.get('motion') or {}
        if (earlier and not target_seconds and 0 < index < len(selected)-1
                and row['status'] == 'adapt' and not row.get('narration') and not row.get('locked')
                and row['shot'] not in protected and remaining - row['duration'] >= 4
                and evidence.get('pose') in ('upright', 'seated') and evidence.get('subject')
                and evidence.get('framing') and evidence.get('setting') and evidence == earlier.get('motion')
                and not any(_touching(other, row) or _touching(row, other)
                            for other in selected if other is not row and other['asset_id'])):
            remaining -= row['duration']
            removed += 1
            row.update(status='skip', asset_id='', source_start=0, duration=0, visual='', narration='',
                       reason=f'与参考第 {duplicate} 镜的实拍构图和动作重复，已略过。')
        else:
            seen[row['shot']] = row
    return removed


def _sequence(run):
    original = [row for _, row, _ in run]
    if len(run) < 3 or not run[0][0]:
        return original
    # A return to the same setup, not alternating poses alone, triggers a repair.
    # A different view in the same source is still a legitimate new shot.
    groups, seen, repeat = {}, {}, False
    switches, previous = 0, None
    for _, row, obs in run:
        pose = obs['pose']
        if previous and previous != pose:
            switches += 1
        previous = pose
        groups.setdefault(pose, []).append(row)
        view = obs['framing']
        if not view and not obs.get('legacy'):
            continue
        setup = (pose, view, row['asset_id'] if not view or view.startswith('local-') else '')
        if setup in seen and seen[setup] < switches:
            repeat = True
        seen[setup] = switches
    if not repeat:
        return original
    result = [r for group in groups.values() for r in _reconnect(group)]
    # Keep the opening hook intact even when the model picked a later source moment first.
    if result[0] is not original[0]:
        result.remove(original[0])
        result.insert(0, original[0])
    return result


def arrange(plan, items):
    """Return a presentation copy. A saved line edit must not reshuffle a reviewed cut."""
    original = [r for r in plan['rows'] if r.get('asset_id') and r.get('status') in ('match', 'adapt')]
    ids = [r['shot'] for r in original]
    prior = plan.get('play_order')
    if (isinstance(prior, list) and all(type(n) is int for n in prior)
            and sorted(prior) == sorted(ids)):
        return plan
    anchors = {i['shot'] for i in items if i.get('narration_edited') or i.get('locked')}
    order = []
    for _, group in groupby(_evidence(original, anchors), key=lambda entry: entry[0]):
        order.extend(_sequence(list(group)))
    result = {**plan, 'play_order': [r['shot'] for r in order]}
    if result['play_order'] != ids:
        result['info'] = (plan.get('info') or '') + '已按人物动作调整播放顺序，减少相似机位的坐站跳切。'
    return result
