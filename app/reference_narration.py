"""Read optional timed speech evidence and draft off-camera narration for a shop."""
import re
import math
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import creator
import reference_edit


_asr = threading.BoundedSemaphore(1)


def read_cues(srv, path, measured):
    """Use an embedded subtitle track first; keep local ASR and its intermediates bounded."""
    if not Path(path).is_file():
        return [], ''
    limits = ['-v', 'error', '-nostdin', *reference_edit.INPUT_LIMITS, '-i', str(path),
              '-t', str(measured['content_duration'])]
    failures = (OSError, ValueError, subprocess.SubprocessError)
    try:
        subs = reference_edit._run(srv.FFMPEG, [*limits, '-map', '0:s:0', '-f', 'srt', 'pipe:1'],
                                   time.monotonic() + 5).stdout
        cues = creator.parse_srt(subs.decode('utf-8-sig'))
        if cues:
            return cues, '参考片字幕'
    except failures:
        pass
    if not measured.get('has_audio') or not _asr.acquire(blocking=False):
        return [], ''
    try:
        engine = creator.available_engines()
        if not engine.get('model') or not engine.get('python'):
            return [], ''
        with tempfile.TemporaryDirectory(prefix='shop-reference-speech-') as folder:
            wave = Path(folder) / 'speech.wav'
            reference_edit._run(srv.FFMPEG, [*limits, '-map', '0:a:0', '-vn', '-ar', '16000',
                                '-ac', '1', '-c:a', 'pcm_s16le', str(wave)], time.monotonic() + 8)
            result = creator.worker(SimpleNamespace(UPLOADS=folder), {'id':'reference'},
                                    {'action':'asr', 'model':engine['model'], 'input':str(wave)},
                                    engine['python'], timeout=40)
            cues = creator.validate_cues(result.get('cues', []))
            if cues:
                return cues, '参考片人声识别'
    except failures:
        pass
    finally:
        _asr.release()
    return [], ''


def speech_by_shot(cues, selected):
    """Give each utterance to its most-overlapping selected shot, never to an unrelated cut."""
    result = {}
    for cue in cues:
        def overlap_with(number):
            shot = selected[number]
            return min(shot['end'], cue['end']) - max(shot['start'], cue['start'])
        number = max(selected, key=overlap_with)
        if overlap_with(number) > 0:
            texts = result.setdefault(number, [])
            if len(texts) < 10:
                texts.append(cue['text'][:160])
    return {number: ' '.join(texts)[:500] for number, texts in result.items()}


# Remove live speaking directions from older AI suggestions without sacrificing the
# surrounding framing or a separate physical action. Source observations are preserved.
_spoken = re.compile(r'说|开口|口播|话筒|念|朗读|读出|对白|台词|对话|交谈|聊|发言|采访|问答|回答|讲述|讲解|'
                     r'自我介绍|讲[一几两]|报(?:出|上)?(?:店名|菜名|价格|名字)|向.{0,8}介绍|对.{0,6}介绍|'
                     r'(?:店员|老板|顾客|客人|出镜者|主理人).{0,12}介绍|介绍(?:一下|自己|店名|菜名)|'
                     r'(?:做|发出|口头|进行).{0,4}(?:邀请|问候)|打招呼|推荐语|分享.{0,3}(?:感受|体验)')


def visual_only(item, ideas):
    category = item.get('category') or 'other'
    default_title, default_action = ideas.get(category, ideas['other'])
    title = item.get('title', '')
    if _spoken.search(title):
        title = default_title
    original = item.get('instruction', '')
    if not _spoken.search(original):
        return {**item, 'title': title}
    sentences = []
    for sentence in re.split(r'[。！？；;\n]+', original):
        fragments = [part.strip() for part in re.split(r'[，,]', sentence) if part.strip() and not _spoken.search(part)]
        if fragments:
            sentences.append('，'.join(fragments).rstrip('、：:'))
    action = '。'.join(sentences)
    if not action or len(action) < 8:
        action = default_action
    return {**item, 'title':title, 'instruction':action.rstrip('。') + '。'}


_CATEGORY_LINES = {
    'storefront': ('到了，就是这儿。', '抬头，看看这块招牌。'),
    'environment': ('往里走走。', '进来看看吧。', '这个角度也看得清。'),
    'product': ('再看看这一份。', '凑近看看。', '这一份呢？'),
    'process': ('看这双手。', '接着看这一步。', '这就做好了。'),
    'service': ('来，一起看看。', '这就递到你手里。'),
    'testimonial': ('你觉得怎么样？', '来，自己感受一下。'),
    'other': ('仔细看看。', '再看一眼。'),
}
_DETAIL_LINES = (
    ('舀|盛汤', '舀一勺。'), ('闻香|低头闻', '先闻闻香。'), ('挂汁|带汁', '看这点酱汁。'),
    ('蔬菜|时蔬', '来口蔬菜。'), ('盘面|盘沿|摆盘', '看这一盘。'), ('夹起|夹菜|夹主料', '夹起一口。'),
    ('满桌|整桌|全桌', '菜上桌了。'), ('翻拌|翻炒|下锅', '看，锅里翻起来了。'),
    ('试吃|品尝', '尝一口，慢慢吃。'), ('入口到|走进|通道', '往里走。'),
    ('出杯|冲泡', '这一杯好了。'), ('花束|扎花', '凑近看看花。'), ('整理床|铺床', '床铺也整理好了。'),
    ('装箱|包装', '最后包起来。'), ('试穿|试戴', '再试试看。'),
)

_SPEECH_INTENTS = (
    ('多少钱|价格|价钱|预算|人均', '想问价格？可以先问我们。'),
    ('怎么走|怎么去|在哪|路线', '从门口往里走。'),
    ('怎么选|选哪|适合谁|哪个好', '你会选哪一种？'),
    ('怎么做|做法|秘诀|工序|做出来', '想知道怎么做？一起看看。'),
    ('预约|订座|订房|订位', '想提前安排？先来问一声。'),
    ('第一次|头一回|初次', '头一回来？跟我看看。'),
    ('招牌|特色|主打', '你想先了解哪一样？'),
    ('打包|带走', '想带走，也可以先问问。'),
    ('口感|尝尝|味道|好不好吃', '先尝一口，你来评。'),
    ('近看|仔细|细节', '凑近一点，看个仔细。'),
    ('一起来|带你|转一圈|逛', '走，咱们一起看看。'),
    ('没来过|第一次来|没去过', '这儿你来过吗？'),
    ('在哪吃|吃什么|约饭|吃饭|下馆子', '今天去哪儿吃？'),
    ('环境|院子|氛围|安静|庭院|露台', '你喜欢什么样的环境？'),
    ('招待|接待|服务|流程', '进店后怎么安排？'),
    ('酒店|住宿|入住|客房', '住进来是什么样？'),
    ('吃辣|麻辣|川菜|清淡|口味', '平时爱吃什么口味？'),
    ('推荐|招牌|必点|点什么|特色|主打', '先看店里有什么。'),
    ('为什么|凭什么|到底', '到底有什么特别？'),
)

_TOPICS = (
    r'院子|院里|院中|庭院|露台|户外|绿植|树荫|花园', r'口味|味道|清淡|麻辣|辣椒|香辣|川菜',
    r'手艺|现做|手工|手作|制作|工序|做法', r'环境|空间|安静|舒适|座位|氛围',
    r'菜品|招牌菜|主菜|点菜|必点|食材', r'茶饮|咖啡|冲泡|手冲|拿铁',
    r'接待|招待|服务|接送|师傅', r'停车|车位|停车场', r'住宿|客房|房间|客栈|入住',
    r'交通|路线|地铁|门口|怎么走', r'挑选|选购|试穿|试戴|面料|款式',
)
_COMMON = set('这个 那个 今天 这里 我们 你们 他们 一下 一起 可以 店里 这条 一个 现在 怎么 看看 一口 喜欢 感觉'.split())


def related_facts(evidence, shop):
    """Select only short, confirmed shop facts that share a topic with this source shot."""
    if not evidence:
        return []
    def keywords(value):
        return {pair for word in re.findall(r'[\u3400-\u9fff]+', value)
                for pair in (word[i:i+2] for i in range(len(word)-1)) if pair not in _COMMON}
    source_words = keywords(evidence)
    ranked = []
    for fact in re.split(r'[。；;\n]', str(shop.get('facts') or '')[:1500]):
        # Do not split prices, discounts or their terms into isolated promises.
        if re.search(r'\d|[元折送赠免]|限时|优惠|买一',fact):
            continue
        for phrase in re.split(r'[、，,]', fact):
            phrase = phrase.strip().strip('：:')
            if not 2 <= len(phrase) <= 35:
                continue
            shared = len(source_words & keywords(phrase))
            synonyms = any(re.search(topic, evidence) and re.search(topic, phrase) for topic in _TOPICS)
            if shared or synonyms:
                ranked.append((shared, phrase))
    return [fact for _,fact in sorted(ranked, key=lambda row:-row[0])]


def fit_line(text, seconds):
    """Keep complete spoken clauses; subsecond cuts may have no dedicated narration."""
    if seconds < 1:
        return ''
    budget = max(4, math.ceil(seconds * 5))
    def fits(line):
        return 0 < len(re.findall(r'[\w]', line, re.UNICODE)) <= budget
    if fits(text):
        return text
    parts = re.findall(r'[^，,。！？!?；;：:]+[，,。！？!?；;：:]?',text)
    result = ''
    for part in parts:
        if not fits(result + part):
            break
        result += part
    return result.rstrip('，,；;：:') + '。' if result and result[-1] not in '。！？!?' else result


def local_line(item, shop, index, total, spoken, seen, seconds):
    """Return a line and its real source. A cut can carry picture alone."""
    subject = item.get('title', '') + ' ' + item.get('visual','')
    choices = []
    for evidence, basis in ((spoken, 'speech'), (subject, 'visual' if item.get('visual') else 'rhythm')):
        choices.extend((fact + '。', basis) for fact in related_facts(evidence, shop))
        if basis == 'speech':
            choices.extend((line, basis) for pattern, line in _SPEECH_INTENTS if re.search(pattern, evidence))
        else:
            choices.extend((line, basis) for pattern,line in _DETAIL_LINES if re.search(pattern, item.get('title','')))
    visual_basis = 'visual' if item.get('visual') else 'rhythm'
    if index == 0 and shop.get('name'):
        choices.append((f'今天来{shop["name"]}。', visual_basis))
        choices.append((f'{shop["name"]}，到了。', visual_basis))
    if index == total - 1 and total > 1:
        choices.append(('感兴趣的话，到店看看吧。', visual_basis))
    choices.extend((line, visual_basis) for line in _CATEGORY_LINES.get(item.get('category'), _CATEGORY_LINES['other']))
    for line, basis in choices:
        line = fit_line(line, seconds)
        if line and line not in seen:
            return line, basis
    return '', 'pause'
