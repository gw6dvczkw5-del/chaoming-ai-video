# -*- coding: utf-8 -*-
"""网感剪辑模板引擎

把超级IP 那套"网感"拆成可配置的零件：顶部双行常驻标题、词条高亮、
英文副译、逐句入场、字卡弹出、缓推。文字全部用 ASS 交 libass 渲，
字体走 fontsdir 加载思源开源字体，不依赖系统安装。

这些是本地近似配方，名称/编号用于参考；不能据此保证与参考软件效果一致。
"""
import math
import re
from unicodedata import east_asian_width
from pathlib import Path
from font_support import chinese_font

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / "fonts"

# 字体名逐个实测过：Serif 的 Bold 文件只能靠裸家族名命中，写成 "...CN Bold"
# 会回退到系统雅黑；Sans 反而必须带字重后缀。别自作聪明统一格式。
SERIF_HEAVY = "Source Han Serif CN Heavy"
SERIF = "Source Han Serif CN"
SANS_BOLD = "Source Han Sans CN Bold"
SANS = "Source Han Sans CN Medium"

TITLE_FONTS = {
    "puhui-heavy": ("阿里巴巴普惠体 3.0 · Heavy", "AlibabaPuHuiTi_3_105_Heavy", "AlibabaPuHuiTi-3-105-Heavy.otf", 900),
    "puhui-bold": ("阿里巴巴普惠体 3.0 · Bold", "AlibabaPuHuiTi_3_85_Bold", "AlibabaPuHuiTi-3-85-Bold.otf", 700),
    "sans-bold": ("思源黑体 · 粗体", "SourceHanSansCN-Bold", "SourceHanSansCN-Bold.otf", 700),
    "serif-heavy": ("思源宋体 · 特粗", "SourceHanSerifCN-Heavy", "SourceHanSerifCN-Heavy.otf", 900),
}

# 关键词兜底识别：数字、百分比、强语气词
NUM_RE = re.compile(r"\d+(?:\.\d+)?[%％]?|[一二三四五六七八九十百千万亿]+[个条次天年元块]")
STRONG_WORDS = (
    "最", "第一", "千万", "必须", "一定", "免费", "暴涨", "秘诀", "核心", "关键",
    "记住", "千万别", "重点", "真相", "亏了", "赚了", "省钱", "翻倍", "立刻",
)
MARK_RE = re.compile(r"[【\[](.+?)[】\]]|\*\*(.+?)\*\*")

TEMPLATES = {
    "wg-visit": {
        "name": "门店探访 · 白黄双行标题",
        "desc": "顶部白色主标题、亮黄副标题，下方白字随解说出现，保留实拍构图。",
        "title": {"font": SANS_BOLD, "size": 0.049, "y": 0.052,
                  "c1": "#FFFFFF", "c2": "#FFDD36", "stroke": "#201B13", "ow": 5, "shadow": 1, "fade_ms": 0},
        "sub": {"font": SANS_BOLD, "size": 0.032, "y": 0.815, "c": "#FFFFFF",
                "stroke": "#191716", "ow": 3, "shadow": 1, "chars": 14},
        "kw": {}, "en": {"on": False}, "motion": {}, "decor": [], "sfx": False,
    },
    "wg-000": {
        "name": "酒红宋体重点",
        "desc": "白色宋体、酒红关键词、英文副译、重点章节推近",
        "title": {"font": SERIF_HEAVY, "size": 0.074, "y": 0.052,
                  "c1": "#FFFFFF", "c2": "#9E2233", "stroke": "#140306", "ow": 7, "shadow": 2},
        "sub": {"font": SERIF, "size": 0.047, "y": 0.50, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 3, "shadow": 1, "chars": 11},
        "kw": {"c": "#C42B3E", "scale": 1.04},
        "en": {"on": True, "size": 0.025, "c": "#C9C9C9", "stroke": "#000000", "ow": 1},
        "motion": {"zoom": 1.07},
        "decor": [{"type": "brush", "w": 0.40, "h": 0.010, "c": "#9E2233", "after_title": True}],
        "sfx": True,
    },
    "wg-014": {
        "name": "通用网感口播",
        "desc": "暖黄重点词、橙色笔刷、大字推近",
        "title": {"font": SANS_BOLD, "size": 0.072, "y": 0.048,
                  "c1": "#FFFFFF", "c2": "#FF8A1E", "stroke": "#2A1200", "ow": 7, "shadow": 2},
        "sub": {"font": SANS_BOLD, "size": 0.046, "y": 0.78, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 4, "shadow": 1, "chars": 13},
        "kw": {"c": "#FFC531", "scale": 1.05},
        "en": {"on": False},
        "motion": {"zoom": 1.09},
        "decor": [{"type": "brush", "w": 0.52, "h": 0.016, "c": "#FF8A1E", "after_title": True}],
        "sfx": True,
    },
    "wg-023": {
        "name": "薄荷绿宋楷口播",
        "desc": "双行常驻标题、薄荷绿重点词、叠字、印章强调",
        "title": {"font": SERIF_HEAVY, "size": 0.078, "y": 0.045,
                  "c1": "#C9F04A", "c2": "#FFFFFF", "stroke": "#8A2B0F", "ow": 8, "shadow": 2},
        "sub": {"font": SERIF, "size": 0.046, "y": 0.80, "c": "#FFFFFF",
                "stroke": "#123B2A", "ow": 4, "shadow": 1, "chars": 12},
        "kw": {"c": "#5BE0A8", "scale": 1.06},
        "en": {"on": False},
        "motion": {"zoom": 1.08},
        "decor": [{"type": "brush", "w": 0.46, "h": 0.013, "c": "#8A2B0F", "after_title": True}],
        "sfx": True,
    },
    # ---- 以下 9 套按官方预览逐帧反推 ----
    "wg-016": {
        "name": "粉白明朝体",
        "desc": "粉红明朝标题、全屏暗角、白色明朝字幕、渐显",
        "title": {"font": SERIF_HEAVY, "size": 0.060, "y": 0.040,
                  "c1": "#FFA8CC", "c2": "#FFA8CC", "stroke": "#3A0A1E", "ow": 5, "shadow": 2},
        "sub": {"font": SERIF, "size": 0.045, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 3, "shadow": 1, "chars": 12},
        "kw": {"c": "#FFA8CC", "scale": 1.03},
        "en": {"on": False},
        "motion": {"zoom": 1.04},
        "decor": [],
        "anim": "typewriter",
        "fx": {"vignette": True},
        "sfx": True,
    },
    "wg-017": {
        "name": "红白粗宋体",
        "desc": "红白粗宋体、人物放大裁切、大问号、深红重点词",
        "title": {"font": SERIF_HEAVY, "size": 0.056, "y": 0.026,
                  "c1": "#FFFFFF", "c2": "#C8161D", "stroke": "#120202", "ow": 6, "shadow": 2},
        "sub": {"font": SERIF_HEAVY, "size": 0.044, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 4, "shadow": 1, "chars": 10},
        "kw": {"c": "#B01218", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.03},
        "crop_zoom": 1.26,
        "decor": [{"type": "question", "x": 0.10, "y": 0.52, "size": 0.14, "c": "#C8161D"}],
        "sfx": True,
    },
    "wg-018": {
        "name": "克制律师风",
        "desc": "左对齐标题与字幕、灰底条、无彩色，只靠排版",
        "title": {"font": SANS_BOLD, "size": 0.052, "y": 0.026,
                  "c1": "#FFFFFF", "c2": "#DCDCDC", "stroke": "#000000", "ow": 3, "shadow": 1,
                  "align": 7, "margin": 0.055},
        "sub": {"font": SANS, "size": 0.036, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 0, "shadow": 0, "chars": 14,
                "align": 1, "margin": 0.055},
        "kw": {},
        "en": {"on": False},
        "motion": {"zoom": 1.02},
        "decor": [],
        "anim": "double",
        "sub_bg": "#5A5A5A",
        "sfx": True,
    },
    "wg-020": {
        "name": "月星楷薄荷绿",
        "desc": "薄荷绿实心块包关键词、单行白标题、缓推",
        "title": {"font": SANS, "size": 0.052, "y": 0.046,
                  "c1": "#FFFFFF", "c2": "#FFFFFF", "stroke": "#000000", "ow": 4, "shadow": 1},
        "sub": {"font": SANS, "size": 0.043, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 2, "shadow": 1, "chars": 11},
        "kw": {"c": "#5FD08A", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.06},
        "decor": [],
        "badge": {"c": "#6FD99B", "pad": 22},
        "sfx": True,
    },
    "wg-027": {
        "name": "红金大字口播",
        "desc": "白底金字双行标题、金色分隔线、金色重字弹出",
        "title": {"font": SERIF_HEAVY, "size": 0.054, "y": 0.026,
                  "c1": "#FFFFFF", "c2": "#F2C230", "stroke": "#1A1003", "ow": 6, "shadow": 2},
        "sub": {"font": SERIF, "size": 0.042, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 3, "shadow": 1, "chars": 9},
        "kw": {"c": "#FFD24A", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.05},
        "decor": [{"type": "rule", "w": 0.30, "h": 0.005, "c": "#E8B93A", "after_title": True}],
        "heavy": {"c": "#FFD24A", "scale": 3.1, "ratio": 0.55, "y": 0.33},
        "sfx": True,
    },
    "wg-015": {
        "name": "紫色双语口播",
        "desc": "紫白双语字幕、紫色重点词、逐字出现、缓推",
        "title": {"font": SANS_BOLD, "size": 0.058, "y": 0.032,
                  "c1": "#8B5CF6", "c2": "#FFFFFF", "stroke": "#1A0B33", "ow": 4, "shadow": 2},
        "sub": {"font": SANS, "size": 0.040, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 2, "shadow": 1, "chars": 13},
        "kw": {"c": "#A78BFA", "scale": 1.0},
        "en": {"on": True, "size": 0.021, "c": "#EDEDED", "stroke": "#000000", "ow": 1},
        "motion": {"zoom": 1.05},
        "decor": [],
        "anim": "typewriter",
        "sfx": True,
    },
    "wg-019": {
        "name": "荧光绿双拍",
        "desc": "白粗标题加绿色分隔线、双行字幕、第二行整行荧光绿",
        "title": {"font": SANS_BOLD, "size": 0.050, "y": 0.018,
                  "c1": "#FFFFFF", "c2": "#A6F04A", "stroke": "#0A1402", "ow": 5, "shadow": 1},
        "sub": {"font": SANS_BOLD, "size": 0.042, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 4, "shadow": 1, "chars": 9},
        "kw": {"c": "#A6F04A", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.03},
        "decor": [{"type": "rule", "w": 0.34, "h": 0.004, "c": "#8FE03A", "after_title": True}],
        "anim": "double",
        "double_c": "#A6F04A",
        "sfx": True,
    },
    "wg-025": {
        "name": "明朝笔刷强调",
        "desc": "金色重字、红色毛笔刷痕、金线副标",
        "title": {"font": SERIF_HEAVY, "size": 0.054, "y": 0.024,
                  "c1": "#FFFFFF", "c2": "#F2C230", "stroke": "#1A1003", "ow": 6, "shadow": 2},
        "sub": {"font": SERIF, "size": 0.041, "y": 0.44, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 3, "shadow": 1, "chars": 9},
        "kw": {"c": "#FFD24A", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.05},
        "decor": [
            {"type": "rule", "w": 0.30, "h": 0.005, "c": "#E8B93A", "after_title": True},
            {"type": "brush_heavy", "x": 0.5, "y": 0.335, "w": 0.64, "h": 0.042,
             "c": "#8B1010", "under": True},
        ],
        "heavy": {"c": "#FFD24A", "scale": 2.9, "ratio": 0.55, "y": 0.35},
        "sfx": True,
    },
    "wg-002": {
        "name": "金色卡拉 OK",
        "desc": "金色双行标题、金色逐字填充、金色重点词",
        "title": {"font": SANS_BOLD, "size": 0.052, "y": 0.020,
                  "c1": "#E8B93A", "c2": "#E8B93A", "stroke": "#2A1A00", "ow": 5, "shadow": 2},
        "sub": {"font": SANS_BOLD, "size": 0.040, "y": 0.46, "c": "#FFFFFF",
                "stroke": "#000000", "ow": 3, "shadow": 1, "chars": 12},
        "kw": {"c": "#F5C542", "scale": 1.0},
        "en": {"on": False},
        "motion": {"zoom": 1.07},
        "decor": [],
        "anim": "karaoke",
        "sfx": True,
    },
}

for _key, _name, _main, _secondary in (
    ("wg-shop-clean", "醒目双行 · 白字暖黄", "#FFFFFF", "#FFE36F"),
    ("wg-shop-offer", "醒目双行 · 橙字白字", "#FF9A56", "#FFFFFF"),
    ("wg-shop-story", "醒目双行 · 玫粉白字", "#FFA6C8", "#FFFFFF"),
):
    _visit = TEMPLATES["wg-visit"]
    TEMPLATES[_key] = {**_visit, "name": _name, "desc": "顶部主标题醒目，副标题紧凑，下方保留旁白字幕。",
                      "title": {**_visit["title"], "size": .073, "y": .060, "c1": _main, "c2": _secondary,
                                "ow": 7, "shadow": 2, "secondary_scale": .60}}

ALIASES = {
    "酒红宋体重点": "wg-000", "通用网感口播": "wg-014", "薄荷绿宋楷口播": "wg-023",
    "粉白明朝体": "wg-016", "红白粗宋体": "wg-017", "克制律师风": "wg-018",
    "月星楷薄荷绿": "wg-020", "红金大字口播": "wg-027", "紫色双语口播": "wg-015",
    "荧光绿双拍": "wg-019", "明朝笔刷强调": "wg-025", "金色卡拉OK": "wg-002",
}

# 官方模板序号 -> 内部 id，便于直接用 000/014 这种写法
for _k in list(TEMPLATES):
    ALIASES.setdefault(_k.split("-", 1)[1], _k)


def templates():
    ordered = sorted(TEMPLATES, key=lambda key: not key.startswith("wg-shop-"))
    return [{"id": key, **TEMPLATES[key]} for key in ordered]


def pick(tpl_id):
    tid = ALIASES.get(str(tpl_id or "").strip(), str(tpl_id or "").strip())
    if tid in TEMPLATES:
        return tid, TEMPLATES[tid]
    return "wg-014", TEMPLATES["wg-014"]


# ---------------------------------------------------------------- 文本

def split_text(text, chars):
    """按标点优先、字数均分切成最多三行，避免孤字行。"""
    text = str(text or "").strip()
    if not text:
        return []
    chars = max(4, int(chars))
    if len(text) <= chars:
        return [text]
    lines = min(3, int(math.ceil(len(text) / float(chars))))
    per = int(math.ceil(len(text) / float(lines)))
    rows, rest = [], text
    while rest and len(rows) < lines:
        if len(rest) <= per:
            rows.append(rest)
            rest = ""
            break
        cut = per
        for i in range(min(len(rest) - 1, per + 3), max(3, per - 3), -1):
            if rest[i - 1] in "，。！？；、,.!?;":
                cut = i
                break
        rows.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        rows[-1] += rest
    return rows


def parse_keywords(text, explicit=None):
    """优先用上游给的关键词，其次解析行内【】或 **，最后按强词与数字兜底。"""
    text = str(text or "")
    found = []

    def push(w):
        w = (w or "").strip()
        if 2 <= len(w) <= 8 and w in text and w not in found:
            found.append(w)

    for w in (explicit or []):
        push(w)
    for m in MARK_RE.finditer(text):
        push(m.group(1) or m.group(2))
    if not found:
        for w in STRONG_WORDS:
            if w in text:
                push(w)
                break
        if not found:
            m = NUM_RE.search(text)
            if m:
                push(m.group(0))
    return found


def strip_marks(text):
    return MARK_RE.sub(lambda m: m.group(1) or m.group(2) or "", str(text or ""))


def highlight(text, keywords, tpl):
    """给关键词套 ASS 内联换色与放大。"""
    kw = tpl.get("kw") or {}
    color = kw.get("c")
    scale = float(kw.get("scale") or 1.0)
    out = text
    for w in sorted(keywords, key=len, reverse=True):
        if not w or w not in out:
            continue
        tag = ""
        if color:
            r, g, b = _rgb(color)
            tag += "\\c&H%02X%02X%02X&" % (b, g, r)
        if abs(scale - 1.0) > 0.005:
            tag += "\\fscx%d\\fscy%d" % (int(scale * 100), int(scale * 100))
        out = out.replace(w, "{" + tag + "}" + w + "{\\r}")
    return out


def _rgb(hex_value):
    h = str(hex_value or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return 255, 255, 255


def _ass_c(hex_value, alpha=0):
    r, g, b = _rgb(hex_value)
    return "&H%02X%02X%02X%02X" % (alpha, b, g, r)


def _t(sec):
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return "%d:%02d:%05.2f" % (h, m, s)


# ---------------------------------------------------------------- ASS

def _kw_spans(text, kws):
    """关键词在句中的字符区间，用于逐字着色。"""
    spans = []
    for w in kws:
        i = text.find(w)
        while i >= 0:
            spans.append((i, i + len(w)))
            i = text.find(w, i + 1)
    return spans


def _k_char_text(text, start, end, kws, kw_color):
    """逐字打 \\k 时间轴。给 typewriter（未到时间全透明）与卡拉 OK 用。"""
    chars = list(text)
    n = max(1, len(chars))
    total_cs = max(1, int(round((float(end) - float(start)) * 100)))
    per = max(1, int(round(total_cs / float(n))))
    spans = _kw_spans(text, kws)
    out = []
    for i, ch in enumerate(chars):
        tag = "\\k%d" % per
        if kw_color and any(a <= i < b for a, b in spans):
            r, g, b = _rgb(kw_color)
            tag += "\\c&H%02X%02X%02X&" % (b, g, r)
        out.append("{%s}%s" % (tag, _esc(ch)))
    return "".join(out)


def _split_clauses(text):
    """按标点切成两个子句，给双拍用。没标点时切在四成六处，
    比正中间更贴近口语节奏，也不容易把「提前」这类词劈成两半。"""
    text = str(text or "").strip()
    if not text:
        return []
    for i, ch in enumerate(text):
        if ch in "，,。；;" and 2 <= i <= len(text) - 3:
            return [text[:i + 1], text[i + 1:]]
    if len(text) >= 8:
        mid = max(3, int(round(len(text) * 0.46)))
        return [text[:mid], text[mid:]]
    return [text]


def title_metrics(tpl, W, H, title_lines):
    """标题字号与边距。字号按最长行自适应，留出描边余量，避免顶格被裁。
    返回 (每行字号, 左右边距)。"""
    T = tpl["title"]
    base = max(26, int(H * T["size"]))
    margin = int(W * float(T.get("margin") or 0.0)) or 60
    avail = W - margin * 2 - 40
    longest = max([len(_esc(x)) for x in (title_lines or [])] or [1])
    fit = int(avail / max(1.0, longest * 1.0))
    size = max(int(H * 0.030), min(base, fit))
    return size, margin


def title_typography(title, override=None):
    if override is None:
        if not title.get("secondary_scale"):
            return None
        return {"main_font": "puhui-heavy", "second_font": "puhui-bold",
                "main_size": round(title["size"] * 1000),
                "second_size": round(title["size"] * title["secondary_scale"] * 1000)}
    if not isinstance(override, dict) or override.keys() != {"main_font", "second_font", "main_size", "second_size"}:
        raise ValueError("标题字体设置无效。")
    for key in ("main_font", "second_font"):
        if not isinstance(override[key], str) or override[key] not in TITLE_FONTS:
            raise ValueError("请选择已有的标题字体。")
    for key in ("main_size", "second_size"):
        if type(override[key]) is not int or not 24 <= override[key] <= 110:
            raise ValueError("标题字号须在 2.4%～11.0% 之间。")
    return override


def compact_title_events(title_lines, W, H, title, duration, typography):
    """Fit each top line independently and reserve space for wrapped text."""
    available = W * .89
    top = H * title["y"]
    events = []
    def units(text):
        return sum(.34 if char.isspace() else 1 if east_asian_width(char) in ("W", "F") else .62
                   for char in text)

    for i, text in enumerate(title_lines[:2]):
        if not text:
            continue
        prefix = "main" if i == 0 else "second"
        font = TITLE_FONTS[typography[prefix + "_font"]][1]
        nominal = int(H * typography[prefix + "_size"] / 1000)
        capacity = max(4, int(available / (nominal * 1.06)))
        rows = [text]
        if units(text) > capacity / .8:
            rows = split_text(text, max(capacity, math.ceil(len(text) / 2)))
        size = min(nominal, int(available / (max(map(units, rows)) * 1.06)))
        color = title["c1"] if i == 0 else title["c2"]
        stroke = title["ow"] if i == 0 else 5
        for row in rows:
            events.append("Dialogue: 1,0:00:00.00,%s,T,J,0,0,%d,,{\\fn%s\\b0\\fs%d\\bord%d\\c%s}%s"
                          % (_t(duration), round(top), font, size, stroke, _ass_c(color), _esc(row)))
            top += size * title.get("line_height",1.12)
        if i == 0:
            top += H * .005
    return events


def talk_size(layout, W, H):
    return (.084 if layout=='large' else .067) if W>H else (.053 if layout=='large' else .044)


def talk_fonts(tpl_id):
    _, tpl = pick(tpl_id)
    names = {SANS:'SourceHanSansCN-Medium.otf', SANS_BOLD:'SourceHanSansCN-Bold.otf',
             SERIF:'SourceHanSerifCN-Bold.otf', SERIF_HEAVY:'SourceHanSerifCN-Heavy.otf'}
    return {names[tpl[k]['font']] for k in ('title','sub') if tpl[k]['font'] in names}


# Edited talk layouts use thousandths of the output frame. Keep overrides sparse:
# unedited projects and promotional templates retain their original ASS output.
def talk_overlay(value):
    bounds = {'title_x': (0, 1000), 'title_y': (0, 1000),
              'caption_x': (0, 1000), 'caption_y': (0, 1000),
              'main_size': (24, 110), 'second_size': (20, 95), 'caption_size': (20, 95)}
    if not isinstance(value, dict) or any(
            key not in bounds or type(v) is not int or not bounds[key][0] <= v <= bounds[key][1]
            for key, v in value.items()):
        raise ValueError('口播画面位置或字号无效，请还原排版后重试。')
    return dict(value)


def _units(text):
    return sum(.34 if char.isspace() else 1 if east_asian_width(char) in ('W', 'F') else .62
               for char in text)


def _safe_center(requested, length, width):
    pad = min(length / 2, width / 2 + .05 * length)
    return round(max(pad, min(length - pad, length * requested / 1000)))


def _talk_title_box(lines, W, H, title, typography, edit):
    # Kept in sync with titleBox in live-editor.js. Use one anchor for both lines.
    available = .89 * W
    rows = []
    for i, text in enumerate(lines[:2]):
        if not text:
            continue
        prefix = 'second' if i else 'main'
        key = prefix + '_size'
        nominal = max(1, int(H * edit.get(key, (typography or {}).get(key, round(title['size'] * 1000))) / 1000))
        capacity = max(4, int(available / (nominal * 1.06)))
        parts = [text] if _units(text) <= capacity / .8 else split_text(text, max(capacity, math.ceil(len(text) / 2)))
        size = max(1, min(nominal, int(available / (max(map(_units, parts)) * 1.06))))
        for row in parts:
            rows.append((i, row, size))
    width = max((_units(row) * size * 1.06 for _, row, size in rows), default=0)
    height = sum(size * 1.12 for _, _, size in rows)
    x = _safe_center(edit.get('title_x', 500), W, width)
    y = round(max(.015 * H, min(H * .96 - height, H * edit.get('title_y', title['y'] * 1000) / 1000)))
    return x, y, height, rows


def _live_title_events(lines, W, H, title, dur, typography, edit):
    x, top, _, rows = _talk_title_box(lines, W, H, title, typography, edit)
    events = []
    for i, text, size in rows:
        font = TITLE_FONTS[typography['second_font' if i else 'main_font']][1] if typography else title['font']
        stroke = min(title['ow'] if not i else 5, max(1, round(size * .085)))
        color = _ass_c(title['c2' if i else 'c1'])
        tags = r'{\an8\pos(%d,%d)\fn%s\b0\fs%d\fsp0\bord%d\c%s}' % (x, round(top), font, size, stroke, color)
        events.append('Dialogue: 1,0:00:00.00,%s,T,J,0,0,0,,%s%s' % (_t(dur), tags, _esc(text)))
        top += size * 1.12
    return events


def build_ass(cues, W, H, tpl_id, title_lines=None, duration=None, translate=None, title_look=None, talk_layout=None, talk_edit=None):
    tid, tpl = pick(tpl_id)
    T, S, E = tpl["title"], tpl["sub"], tpl.get("en") or {}
    dur = float(duration or (cues[-1]["end"] if cues else 10.0))
    if talk_layout:
        # The talk editor wants the original composition with readable lower thirds.
        # Never mutate the shared preset used by the promotional video renderer.
        S = dict(S, size=talk_size(talk_layout,W,H), y=.81 if W>H else .785, align=2, margin=.055)
        if W>H and not tpl.get("decor"):
            T = dict(T, align=8, y=.019, line_height=.96)
    edit = talk_overlay(talk_edit) if talk_edit is not None else {}
    move_title = any(k in edit for k in ('title_x', 'title_y', 'main_size', 'second_size'))
    move_caption = any(k.startswith('caption_') for k in edit)
    sub_size = max(22, int(H * S["size"]))
    if move_caption:
        sub_size = max(1, int(H * edit.get('caption_size', round(S['size'] * 1000)) / 1000))
        S = dict(S, align=2, margin=.055, ow=min(S['ow'], max(1, round(sub_size * .08))))
    en_size = max(16, int(H * (E.get("size") or 0.025)))
    sub_chars = int(S.get("chars") or max(8, int(W / (sub_size * 1.02))))
    anim = tpl.get("anim") or "pop"
    badge = tpl.get("badge") or {}
    sub_bg = tpl.get("sub_bg")
    heavy = tpl.get("heavy") or {}
    dbl_c = tpl.get("double_c")

    title_lines = title_lines or []
    tid_size, t_margin = title_metrics(tpl, W, H, title_lines)
    t_align = int(T.get("align") or 8)
    s_align = int(S.get("align") or 2)
    s_margin = int(W * float(S.get("margin") or 0.0)) or 70

    # 未唱色：typewriter 全透明（逐字出现），karaoke 暗金（逐字镀金）
    if anim == "typewriter":
        sec = "&HFF000000"
    elif anim == "karaoke":
        sec = _ass_c(tpl.get("karaoke_sec") or "#6B4E00")
    else:
        sec = "&H000000FF"

    # 行级背景色：badge 用薄荷绿块，sub_bg 用灰条
    box_c = badge.get("c") or sub_bg or ""
    box_pad = int(badge.get("pad") or max(10, int(sub_size * 0.42)))
    if talk_layout or move_caption:
        box_pad = max(3, round(sub_size*.14))
        scale = max(1.0, float((tpl.get('kw') or {}).get('scale') or 1))
        sub_chars = max(5, int((W-2*s_margin-2*box_pad)/(sub_size*scale+1)))

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,{T['font']},{tid_size},{_ass_c(T['c1'])},&H000000FF,{_ass_c(T['stroke'])},&H96000000,-1,0,0,0,100,100,2,0,1,{T['ow']},{T['shadow']},{t_align},{t_margin},{t_margin},{int(H * T['y'])},1
Style: S,{S['font']},{sub_size},{_ass_c(S['c'])},{sec},{_ass_c(S['stroke'])},&H96000000,-1,0,0,0,100,100,1,0,1,{S['ow']},{S['shadow']},{s_align},{s_margin},{s_margin},0,1
Style: SB,{S['font']},{sub_size},{_ass_c('#FFFFFF')},{sec},{_ass_c(box_c or '#000000')},&H96000000,-1,0,0,0,100,100,1,0,3,{box_pad},0,{s_align},{s_margin},{s_margin},0,1
Style: E,{S['font']},{en_size},{_ass_c(E.get('c') or '#C9C9C9')},&H000000FF,{_ass_c(E.get('stroke') or '#000000')},&H96000000,0,0,0,0,100,100,0,0,1,{E.get('ow') or 1},0,{s_align},{s_margin},{s_margin},0,1
Style: HV,{S['font']},{max(30, int(sub_size * float(heavy.get('scale') or 1.0)))},{_ass_c(heavy.get('c') or '#FFD24A')},&H000000FF,{_ass_c(S['stroke'])},&H96000000,-1,0,0,0,100,100,3,0,1,{S['ow'] + 2},2,2,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = []

    # 顶部常驻标题。两行拆开单独定位，交给 \N 换行时行距会被描边挤在一起
    typography = title_typography(T, title_look)
    if title_lines and move_title:
        body.extend(_live_title_events(title_lines, W, H, T, dur, typography, edit))
    elif title_lines and typography:
        body.extend(compact_title_events(title_lines, W, H, T, dur, typography))
    elif title_lines:
        gap = tid_size * 1.20
        base_y = H * float(T["y"])
        for i, s in enumerate(title_lines[:2]):
            if not s:
                continue
            col = T["c1"] if i == 0 else T["c2"]
            body.append("Dialogue: 1,0:00:00.00,%s,T,J,0,0,%d,,{\\fad(%d,0)\\c%s}%s"
                        % (_t(dur), int(base_y + i * gap), T.get('fade_ms', 260), _ass_c(col), _esc(s)))

    for cue in cues:
        src = cue.get("text") or ""
        raw = strip_marks(src)
        if not raw.strip():
            continue
        start, end = float(cue.get("start", 0)), float(cue.get("end", 0))
        kws = parse_keywords(src, cue.get("keywords"))
        kw_c = (tpl.get("kw") or {}).get("c")

        # One physical newline ends an ASS event. Keep explicit cue breaks as
        # positioned rows, before adding any highlight or animation tags.
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        rows = [row for line in lines for row in split_text(line, sub_chars)]
        if len(rows) > 3:
            rows = split_text(" ".join(lines), sub_chars)
        if len(lines) == 1 and anim == "double" and not talk_layout and not move_caption:
            rows = _split_clauses(lines[0])

        block_h = sub_size * (1.44 if badge else 1.18)
        if (talk_layout or move_caption) and box_c:
            block_h = sub_size*1.12 + box_pad*2
        top_cy = H * float(S["y"]) - (len(rows) - 1) * block_h / 2.0
        if move_caption:
            width = max(map(_units, rows), default=1)
            font_size = max(1, min(sub_size, int(((W * .89 - 2 * box_pad) / max(width, 1) - 1) / scale)))
            block_h = font_size * (1.40 if box_c else 1.18)
            anchor = _safe_center(edit.get('caption_x', 500), W, width * (font_size * scale + 1) + 2 * box_pad)
            cy = _safe_center(edit.get('caption_y', S['y'] * 1000), H, len(rows) * block_h)
            top_cy = cy - (len(rows) - 1) * block_h / 2

        # 重字层：关键词以超大字号单独弹一次
        if heavy and rows:
            word = (kws[0] if kws else rows[0])[:8]
            if word:
                hv_end = start + (end - start) * float(heavy.get("ratio") or 0.55)
                hv_in = "{\\fad(120,180)\\fscx82\\fscy82\\t(0,150,\\fscx100\\fscy100)}"
                body.append("Dialogue: 2,%s,%s,HV,J,0,0,%d,,%s%s"
                            % (_t(start), _t(hv_end), int(H * (1.0 - float(heavy.get("y") or 0.40))),
                               hv_in, _esc(word)))

        for i, row in enumerate(rows):
            if not row.strip():
                continue
            style = "S"
            # 双拍第二行整行换色
            if anim == "double" and i == 1 and dbl_c:
                r_, g_, b_ = _rgb(dbl_c)
                text = "{\\c&H%02X%02X%02X&}%s" % (b_, g_, r_, _esc(row))
            elif anim in ("typewriter", "karaoke"):
                text = _k_char_text(row, start, end, kws, kw_c)
            else:
                text = highlight(_esc(row), kws, tpl)
            # 含关键词的行套实心块（月星楷），或整句套灰条（律师风）
            if box_c:
                if badge:
                    # 只给含关键词的那一行套块，否则两块上下相压，字会被盖住
                    if any(w in row for w in kws):
                        style = "SB"
                        # 块本身就是强调，块内不能再把关键词染成同色，会糊成一片
                        text = _esc(row)
                else:
                    style = "SB"
            mv = int(H - (top_cy + i * block_h) - sub_size * 0.5)
            pop = "{\\fad(90,90)\\blur0.4\\t(0,140,\\blur0)}"
            if anim == "karaoke":
                pop = "{\\fad(60,90)}"
            if move_caption:
                mv = 0
                pop = r'{\an5\pos(%d,%d)\fs%d}' % (anchor, round(top_cy + i * block_h), font_size) + pop
            body.append("Dialogue: 0,%s,%s,%s,J,0,0,%d,,%s%s"
                        % (_t(start), _t(end), style, mv, pop, text))

        # 英文副译，贴在中文块下方
        if E.get("on") and translate:
            en = translate(raw)
            if en:
                en_mv = int(H - (top_cy + len(rows) * block_h) - en_size * 0.3)
                body.append("Dialogue: 0,%s,%s,E,J,0,0,%d,,{\\fad(90,90)}%s"
                            % (_t(start), _t(end), en_mv, _esc(en)))

    return head + "\n".join(body) + "\n"


def _esc(text):
    return " ".join(str(text or "").splitlines()).replace("\\", "").replace("{", "（").replace("}", "）")


# ---------------------------------------------------------------- 运动

def motion_filter(tpl_id, W, H, fps, in_label="[0:v]", out_label="[pm]", frames=None):
    """按模板给缓推。frames 传总帧数时全程匀速，否则按 30 秒兜底。
    返回完整滤镜链片段，输入输出都带标签；不需要推近时返回空串。"""
    tid, tpl = pick(tpl_id)
    zoom = float((tpl.get("motion") or {}).get("zoom") or 1.0)
    if zoom <= 1.001:
        return ""
    total = float(frames or (30.0 * fps))
    step = (zoom - 1.0) / max(1.0, total)
    return ("%szoompan=z='min(1.0+%.7f*on,%.3f)':d=1:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=%dx%d:fps=%s,"
            "setsar=1%s"
            % (in_label, step, zoom, W, H, fps, out_label))


def decor_spec(tpl_id):
    tid, tpl = pick(tpl_id)
    return tpl.get("decor") or []


def build_decor(tpl_id, W, H, tmpdir, title_lines=None, talk_edit=None):
    """按模板生成装饰素材，返回 [{path, x, y, w, h, under}]，交给调用方 overlay。
    带 after_title 的装饰会自动贴到标题下方，不受标题行数影响。"""
    tid, tpl = pick(tpl_id)
    T = tpl["title"]
    t_size, _ = title_metrics(tpl, W, H, title_lines)
    n = len([x for x in (title_lines or []) if x]) or 1
    title_bottom = H * float(T["y"]) + (n - 1) * t_size * 1.20 + t_size
    anchor = None
    if talk_edit and any(k in talk_edit for k in ('title_x', 'title_y', 'main_size', 'second_size')):
        anchor, top, height, rows = _talk_title_box(title_lines or [], W, H, T, title_typography(T), talk_overlay(talk_edit))
        title_bottom = top + height
        if rows:
            t_size = rows[-1][2]

    out = []
    for i, spec in enumerate(decor_spec(tpl_id)):
        kind = spec.get("type") or "brush"
        path = Path(tmpdir) / ("_decor_%s_%d.png" % (str(tpl_id).replace("-", ""), i))
        try:
            _, w, h = make_decor_png(kind, W, H, spec, path)
        except Exception:
            continue
        if spec.get("after_title"):
            y_ratio = (title_bottom + t_size * 0.34) / float(H)
        else:
            y_ratio = float(spec.get("y") if spec.get("y") is not None else 0.14)
        out.append({
            "path": str(path),
            "x": (round(min(max(0, anchor - w / 2), W - w)) if spec.get("after_title") and anchor is not None
                  else int(W * float(spec.get("x", 0.5)) - w / 2)),
            "y": int(H * y_ratio),
            "w": w, "h": h,
            "under": bool(spec.get("under")),
        })
    return out


# ---------------------------------------------------------------- 装饰素材

def make_decor_png(kind, W, H, spec, out_path):
    """生成笔刷横条、分隔线、粗毛笔痕、印章框或大问号，透明底 PNG，交给 ffmpeg overlay。"""
    from PIL import Image, ImageDraw, ImageFont
    import random

    color = spec.get("c") or "#FF8A1E"
    r, g, b = _rgb(color)
    cmask = (r, g, b, 255)
    rnd = random.Random(hash(kind) & 0xFFFF)

    if kind == "question":
        # 大问号用宋体重字渲染，比手画更贴近原版
        size = max(60, int(H * float(spec.get("size") or 0.14)))
        font = chinese_font(str(FONTS / "SourceHanSerifCN-Heavy.otf"), size)
        canvas = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)
        d.text((size * 0.4, size * 0.2), "?", font=font, fill=cmask,
               stroke_width=max(2, size // 40), stroke_fill=(0, 0, 0, 200))
        box = canvas.getbbox()
        if box:
            canvas = canvas.crop(box)
        canvas.save(out_path)
        return out_path, canvas.width, canvas.height

    w = int(W * float(spec.get("w") or 0.5))
    h = max(6, int(H * float(spec.get("h") or 0.02)))

    if kind == "rule":
        # 标题下方的双短线：左右各一段，中间留白
        canvas = Image.new("RGBA", (w, h + 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)
        half = int(w * 0.32)
        d.rounded_rectangle([0, 4, half, h + 3], radius=h // 2, fill=cmask)
        d.rounded_rectangle([w - half, 4, w - 1, h + 3], radius=h // 2, fill=cmask)
        canvas.save(out_path)
        return out_path, w, h + 8

    if kind == "brush_heavy":
        # 粗毛笔刷痕：中间厚、两端飞白，边缘随机毛刺
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)
        for i in range(w):
            t = i / float(max(1, w - 1))
            thick = h * (0.30 + 0.70 * math.sin(math.pi * min(1.0, t * 1.06)))
            y0 = (h - thick) / 2 + rnd.uniform(-h * 0.05, h * 0.05)
            alpha = int(200 + 55 * math.sin(math.pi * t))
            d.line([(i, y0), (i, y0 + thick)], fill=(r, g, b, min(255, alpha)), width=1)
        # 两端飞白与上部毛刺
        for _ in range(60):
            x = rnd.choice([rnd.randint(0, w // 6), rnd.randint(w - w // 6, w - 1)])
            y = rnd.randint(0, h - 1)
            d.point((x, y), fill=(r, g, b, rnd.randint(60, 160)))
        canvas.save(out_path)
        return out_path, w, h

    canvas = Image.new("RGBA", (w, h + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)

    if kind == "brush":
        # 主条 + 若干错位细条，边缘做毛糙，模仿马克笔刷痕
        d.rounded_rectangle([0, 4, w - 1, h + 3], radius=h // 2, fill=cmask)
        for _ in range(14):
            y = rnd.randint(0, 6)
            x1 = rnd.randint(0, max(1, w // 5))
            x2 = rnd.randint(max(1, w // 5), w)
            d.line([(x1, y + 2), (x2, y + h + rnd.randint(0, 8))],
                   fill=(r, g, b, rnd.randint(90, 170)),
                   width=rnd.randint(1, max(2, h // 3)))
    else:
        # 印章式圆角框，四边粗细略有差异
        t = max(3, h // 12)
        d.rounded_rectangle([t, t, w - t, h + 6 - t], radius=max(6, h // 5),
                            outline=cmask, width=t)

    canvas.save(out_path)
    return out_path, w, h + 12


# ---------------------------------------------------------------- 画面特效

def fx_filters(tpl_id, W, H, in_label, out_label):
    """按模板给画面加暗角之类的整体效果。返回滤镜片段，不需要时给空串。"""
    tid, tpl = pick(tpl_id)
    fx = tpl.get("fx") or {}
    parts = []
    cur = in_label
    if fx.get("vignette"):
        parts.append("%svignette=angle=PI/4.4%s" % (cur, out_label))
    return ";".join(parts)


def crop_zoom(tpl_id, W, H, in_label, out_label):
    """人物放大裁切（红白粗宋体那种近景）。返回滤镜片段。"""
    tid, tpl = pick(tpl_id)
    z = float(tpl.get("crop_zoom") or 1.0)
    if z <= 1.001:
        return ""
    cw, ch = int(W / z), int(H / z)
    return ("%sscale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
            "scale=%d:%d,setsar=1%s" % (in_label, W, H, cw, ch, W, H, out_label))


# ---------------------------------------------------------------- 英文副译

# 方舟账户里实测存在的轻量文本模型，翻译这种短句够用且便宜。
# 想换别的在封面配置里写 text_model 即可，接口失败会自动跳过英文，不影响出片。
DEFAULT_TEXT_MODEL = "glm-5-3-flash-260828"

_SYS_PROMPT = ("你是短视频字幕翻译。把用户给的中文句子逐句译成简短地道的英文，"
               "每句不超过 7 个单词，可以意译，不要语气词。"
               "只输出 JSON 数组，元素数量必须与输入完全一致，不要任何解释。")


def translate_lines(lines, api_key, model=None, timeout=25):
    """一次请求翻完所有字幕，返回与输入等长的列表；失败返回空列表。
    走方舟的对话接口，不额外依赖翻译服务。"""
    import json as _json
    import urllib.request

    lines = [str(x or "").strip() for x in (lines or [])]
    if not lines or not any(lines) or not api_key:
        return []

    body = {
        "model": model or DEFAULT_TEXT_MODEL,
        "messages": [
            {"role": "system", "content": _SYS_PROMPT},
            {"role": "user", "content": _json.dumps(lines, ensure_ascii=False)},
        ],
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        data=_json.dumps(body).encode(), method="POST",
        headers={"Authorization": "Bearer " + api_key,
                 "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = _json.loads(resp.read().decode("utf-8", "ignore"))
        text = data["choices"][0]["message"]["content"]
        m = re.search(r"\[[\s\S]*\]", text)
        arr = _json.loads(m.group(0) if m else text)
        if isinstance(arr, list) and len(arr) == len(lines):
            return [str(x).strip() for x in arr]
    except Exception:
        return []
    return []


# ---------------------------------------------------------------- 音效

def sfx_times(cues, tpl_id):
    """音效落在每句字幕起点，也就是重字弹出的同一时刻。"""
    tid, tpl = pick(tpl_id)
    if not tpl.get("sfx"):
        return []
    return [max(0.0, float(c.get("start") or 0)) for c in cues]


def write_sfx_wav(path, duration, times, sr=44100, gain=0.72):
    """合成一条与成片等长的音效轨：每个时间点一记短促的「咔」。

    用衰减正弦叠两层谐波，听起来像硬物轻碰，比噪音干净，
    也不用额外带音效素材。纯标准库实现，不依赖音频库。
    音量按实测调过：太轻会被口播和环境音盖住，0.7 左右才听得出来。
    """
    import array
    import math
    import wave

    n = max(1, int(sr * max(0.2, float(duration))))
    buf = array.array("h", bytes(2 * n))
    hit = int(0.10 * sr)
    tau = 0.020 * sr

    for t in times:
        start = int(max(0.0, float(t)) * sr)
        if start >= n:
            continue
        for i in range(hit):
            k = start + i
            if k >= n:
                break
            env = math.exp(-i / tau)
            v = (math.sin(2.0 * math.pi * 1480.0 * i / sr) * 0.62
                 + math.sin(2.0 * math.pi * 740.0 * i / sr) * 0.28
                 + math.sin(2.0 * math.pi * 2960.0 * i / sr) * 0.10)
            s = int(v * env * gain * 32767)
            cur = buf[k] + s
            buf[k] = 32767 if cur > 32767 else (-32768 if cur < -32768 else cur)

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        # array('h') 在 Windows 上本身就是小端，直接取字节即可，别用 struct 逐个打包
        w.writeframes(buf.tobytes())
    return path
