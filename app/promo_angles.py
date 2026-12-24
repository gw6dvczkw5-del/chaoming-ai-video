"""Choose a narrative structure from this shop's completed cuts, without another AI request."""
import re


# These are directions, not a source of facts or canned narration.
ANGLES = {
    'occasion': ('从相约到店讲起', '先用一句陈述把听众带入和朋友相约的情境。让选择自然发生，再说为什么选它。结尾回到同行的人。'),
    'detail': ('从一个细节讲起', '选一个已确认的具体细节做主角，先说它带来的感受，再揭晓它属于什么，最后说这个细节对顾客的意义。'),
    'decision': ('帮顾客做选择', '从一种具体偏好出发，给一个明确建议，只用一个有依据的理由展开，收在如何做决定。'),
    'arrival': ('跟着顾客进店', '用第二人称从实拍中的某个动作或地点开始，让主推内容出现在顾客眼前的选择里，最后落在体验。'),
    'answer': ('替顾客解惑', '先说顾客可能关心的一个实际问题，立即给有依据的答案，再用细节印证。不伪造顾客对话。'),
    'contrast': ('讲两种感受的反差', '选一对有依据的不同感受，用前后反差串起卖点。若没有两个卖点，可对照实拍氛围和主推内容。'),
    'owner': ('店主说推荐理由', '以店主第一人称开门见山说想推荐什么，再把最看重的一个理由讲透，收在与听众的交流。不要虚构经历。'),
    'reverse': ('从结果往回讲', '先讲可以期待的体验，倒回一个能解释它的具体细节，再点出选择它的理由，不承诺效果。'),
    'pause': ('留住一个瞬间', '从实拍里挑一个有记忆点的瞬间，用短句留白，再把主题与当下感受连在一起，结尾回扣那个瞬间。'),
}


def valid(value):
    return value if isinstance(value, str) and value in ANGLES else ''


def _question(text):
    return bool(re.search(r'[?？]|怎么|哪[个一里儿]|为什么|要不要|吗[。！]?$|如何', text))


def choose(payload, history):
    if payload.get('music_only') or payload.get('template') == 'reference-video':
        return ''
    # Newest first. A same-batch result may also have just reached the store.
    recent = [*reversed(payload.get('previous_versions', [])), *history[:8]]
    if not recent:
        return ''
    ranks = {}
    for rank, item in enumerate(recent):
        angle = valid(item.get('angle'))
        if not angle and _question(item.get('opening') or ''):
            angle = 'answer'  # legacy drafts have no angle metadata
        if angle:
            ranks.setdefault(angle, rank)
    # Prefer unused structures and, once exhausted, the least recent one.
    order = list(ANGLES)
    if payload.get('template') != 'restaurant':
        order.append(order.pop(0))
    return max(order, key=lambda k: ranks.get(k, len(recent)))


def guidance(context, payload, history, angle):
    if not angle:
        return ''
    import promo_phrases
    name, outline = ANGLES[angle]
    previous = [*reversed(payload.get('previous_versions', [])), *history[:8]]
    relevant = [p for p in previous if p.get('template') == payload['template'] or 'clips' in p]
    latest = (relevant or previous)[0]
    context['story_plan'] = {'angle': name, 'structure': outline}
    if _question(latest.get('opening') or '') and angle != 'answer':
        context['story_plan']['opening'] = '上一条用提问，这次用短陈述或邀请开头，不要反问。'
    if payload['template'] == 'restaurant' and (payload.get('template_fields') or {}).get('dish'):
        context['story_plan']['topic'] = ('前半段完整说出菜名。切入点可以是一次点菜选择，不要照着资料逐项念。'
                                          '换一个卖点先讲，用它带出另一个卖点，有因果才说因果。')
    return ('story_plan 是本次叙事安排，替换模板示例的讲述顺序。保留模板主题，本次用户明确要求优先。'
            '要改变听众情境、说话的出发点和卖点顺序，收尾回扣开头，不只替换形容词。'
            '用条件或邀请表达设想，不编故事，不声称发生过，不添加未经核实的信息。不要念出结构名称。'
            + promo_phrases.guidance(context, payload, history))
