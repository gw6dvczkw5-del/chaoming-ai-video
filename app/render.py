#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""成片渲染：12 套排版 + 文字特效层 + ASS 字幕 + BGM，一次编码出片。

整条链路只调用一次 ffmpeg。中间不落半成品视频，避免二次压缩掉画质，
也避免十几 G 的临时文件把 D 盘塞满。

排版和字幕的坐标全部按画布比例算，换 9:16 / 16:9 / 1:1 都不用改代码。
"""
import json
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import textfx
import wanggan

RATIOS = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "3:4": (1080, 1440),
    "4:3": (1440, 1080),
}

# need_broll 的排版在没有第二条素材时自动退回满屏
LAYOUTS = {
    "full":     {"name": "满屏", "desc": "素材铺满画幅，超出裁掉", "need_broll": False},
    "blur":     {"name": "模糊底", "desc": "原图放大模糊，主体居中完整", "need_broll": False},
    "color":    {"name": "纯色底", "desc": "深色底衬托主体，下方留字幕区", "need_broll": False},
    "card":     {"name": "卡片", "desc": "画面缩成卡片，四周留白加细边", "need_broll": False},
    "peek":     {"name": "人像出框", "desc": "主体放大偏下，头顶留出标题位", "need_broll": False},
    "push":     {"name": "缓推", "desc": "镜头缓慢推近，增加画内运动", "need_broll": False},
    "mirror":   {"name": "镜像叠层", "desc": "上半正放，下半倒影虚化", "need_broll": False},
    "pip-br":   {"name": "画中画右下", "desc": "主画面加右下角小窗", "need_broll": True},
    "pip-bl":   {"name": "画中画左下", "desc": "主画面加左下角小窗", "need_broll": True},
    "split-v":  {"name": "上下分屏", "desc": "主画面在上，素材在下", "need_broll": True},
    "split-h":  {"name": "左右分屏", "desc": "主画面在左，素材在右", "need_broll": True},
    "stack":    {"name": "三格叠加", "desc": "中间主画面，上下窄条素材", "need_broll": True},
}

SUB_STYLE = {
    "font": "Microsoft YaHei",
    "size_ratio": 0.040,
    "color": "#FFFFFF",
    "outline": "#0A0F14",
    "outline_w": 4,
    "shadow": 1,
    "margin_ratio": 0.10,
    "max_chars": 14,
    "bold": True,
}

CAPTION_FONTS = {
    "sans": ("思源黑体 · 中等", wanggan.SANS, "SourceHanSansCN-Medium.otf", False),
    "sans-bold": ("思源黑体 · 粗体", wanggan.SANS_BOLD, "SourceHanSansCN-Bold.otf", True),
    "serif": ("思源宋体 · 粗体", wanggan.SERIF, "SourceHanSerifCN-Bold.otf", True),
    "serif-heavy": ("思源宋体 · 特粗", wanggan.SERIF_HEAVY, "SourceHanSerifCN-Heavy.otf", True),
}


def caption_look(raw):
    if not isinstance(raw, dict) or raw.keys() != {"font", "size", "fill", "stroke"}:
        raise ValueError("字幕外观设置无效。")
    font = raw["font"]
    size = raw["size"]
    if not isinstance(font, str) or font not in CAPTION_FONTS or type(size) is not int or not 28 <= size <= 60:
        raise ValueError("请选择已有的字幕字体，字号须在 28～60 之间。")
    for color in (raw["fill"], raw["stroke"]):
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError("字幕颜色须为六位十六进制色值。")
    _, family, filename, bold = CAPTION_FONTS[font]
    return {"font": family, "size_ratio": size / 1000, "color": raw["fill"],
            "outline": raw["stroke"], "bold": bold}, filename

TEXT_POSITIONS = {"top": 0.10, "center": 0.40, "bottom": 0.70}

# 字幕三个高度档位。素材本身带硬字幕时往上挪一档可以避开。
CAPTION_POS = {"low": 0.10, "mid": 0.22, "high": 0.34}

TEXT_FPS = 20


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [渲染] {msg}", flush=True)


# ---------------------------------------------------------------- 探测

def probe(ffprobe, ffmpeg, path):
    """拿时长、分辨率、帧率、有没有音轨。ffprobe 缺失时退回 ffmpeg -i。"""
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "has_audio": False}
    if ffprobe:
        try:
            out = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json",
                 "-show_format", "-show_streams", str(path)],
                capture_output=True, timeout=40,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads((out.stdout or b"{}").decode("utf-8", "ignore") or "{}")
            info["duration"] = float((data.get("format") or {}).get("duration") or 0)
            for st in data.get("streams") or []:
                if st.get("codec_type") == "video" and not info["width"]:
                    info["width"] = int(st.get("width") or 0)
                    info["height"] = int(st.get("height") or 0)
                    sar = re.fullmatch(r'([1-9]\d*):([1-9]\d*)', st.get('sample_aspect_ratio') or '')
                    display_width = round(info['width'] * int(sar[1]) / int(sar[2])) if sar else info['width']
                    display_height = info['height']
                    rotation = next((item['rotation'] for item in st.get('side_data_list', []) if 'rotation' in item), 0)
                    if int(rotation) % 180 == 90:
                        display_width, display_height = display_height, display_width
                    info['display_size'] = (display_width, display_height)
                    rate = st.get("avg_frame_rate") or "0/1"
                    if "/" in rate:
                        try:
                            n, d = rate.split("/")
                            if float(d):
                                info["fps"] = max(1.0, float(n) / float(d))
                        except Exception:
                            pass
                elif st.get("codec_type") == "audio":
                    info["has_audio"] = True
            return info
        except Exception:
            pass
    if ffmpeg:
        try:
            out = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                                 capture_output=True, timeout=40, text=True,
                                 encoding="utf-8", errors="replace",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            text = (out.stderr or "") + (out.stdout or "")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", text)
            if m:
                info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
            if m:
                info["width"], info["height"] = int(m.group(1)), int(m.group(2))
            info["has_audio"] = "Audio:" in text
        except Exception:
            pass
    return info


def source_canvas(info):
    width, height = info.get('display_size') or (info['width'], info['height'])
    if min(width, height) <= 0:
        raise ValueError('无法读取原片画幅。')
    return max(2, width // 2 * 2), max(2, height // 2 * 2)


# ---------------------------------------------------------------- 字幕

PUNCT = "。！？!?"
SOFT = "，,、"


def split_captions(script, max_chars=14):
    """按标点切句，再按字数合并成适合一屏的短句。

    中文没有空格，libass 的自动折行在长句上并不可靠，
    所以这里就把每句压到一屏放得下，宁可多切几刀。
    """
    text = re.sub(r"\s+", "", str(script or ""))
    if not text:
        return []
    limit = max(6, int(max_chars))
    chunks, buf = [], ""
    for ch in text:
        buf += ch
        if ch in PUNCT and len(buf) >= 4:
            chunks.append(buf.strip("。！？!?；;"))
            buf = ""
        elif ch in SOFT and len(buf) >= limit * 0.6:
            chunks.append(buf.strip("，,、"))
            buf = ""
        elif len(buf) >= limit * 1.6:
            chunks.append(buf.strip("，,、。！？!?；;"))
            buf = ""
    if buf:
        chunks.append(buf.strip("。！？!?；;"))
    out = []
    for c in chunks:
        c = (c or "").strip()
        while len(c) > limit:
            out.append(c[:limit])
            c = c[limit:]
        if c:
            out.append(c)
    return out


def caption_timing(lines, duration, start=0.0, end_pad=0.3):
    """按字数分配时间，字数多的那句停留久一点。"""
    lines = [l for l in lines if l]
    if not lines:
        return []
    span = max(0.6, duration - start - end_pad)
    weights = [max(4, len(l)) for l in lines]
    total = sum(weights)
    out, cursor = [], start
    for line, w in zip(lines, weights):
        step = span * w / total
        out.append({"text": line, "start": cursor, "end": min(duration, cursor + step)})
        cursor += step
    return out


def _ass_time(t):
    t = max(0.0, float(t))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_color(hex_value):
    r, g, b = textfx.hex2rgb(hex_value)
    return f"&H00{b:02X}{g:02X}{r:02X}"


def wrap_cue(text, line_chars):
    """把一句字幕按字数折成最多两行。CJK 一个字约等于字号宽。"""
    text = str(text or "")
    if line_chars <= 0 or len(text) <= line_chars:
        return text
    if len(text) <= line_chars * 2:
        mid = (len(text) + 1) // 2
        # 尽量在标点后断，读起来更顺
        for i in range(mid, min(len(text), mid + 3)):
            if text[i - 1] in SOFT + PUNCT:
                return text[:i] + r"\N" + text[i:]
        return text[:mid] + r"\N" + text[mid:]
    rows = [text[i:i + line_chars] for i in range(0, len(text), line_chars)]
    return r"\N".join(rows)


def build_ass(cues, W, H, style=None):
    st = dict(SUB_STYLE)
    st.update(style or {})
    size = max(24, int(H * float(st["size_ratio"])))
    v_margin = max(40, int(H * float(st["margin_ratio"])))
    h_margin = max(24, int(W * 0.06))
    # 左右各留一个边距后，按字号换算每行能放几个字
    line_chars = max(6, int((W - h_margin * 2) / (size * 1.0)))
    color = _ass_color(st["color"])
    outline = _ass_color(st["outline"])
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{st['font']},{size},{color},&H000000FF,{outline},&H80000000,{-1 if st['bold'] else 0},0,0,0,100,100,1,0,1,{int(st['outline_w'])},{int(st['shadow'])},2,{h_margin},{h_margin},{v_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = []
    for cue in cues:
        text = (cue.get("text") or "").replace("\\", "").replace("{", "(").replace("}", ")")
        # Keep the entire cue on one ASS Dialogue line, including manual breaks.
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        text = r"\N".join(wrap_cue(line, line_chars) for line in lines)
        if len(lines) > 1 and text.count(r"\N") >= 3:
            text = wrap_cue(" ".join(lines), line_chars)
        body.append(f"Dialogue: 0,{_ass_time(cue['start'])},{_ass_time(cue['end'])},Main,,0,0,0,,"
                    f"{{\\fad(120,120)}}{text}")
    return head + "\n".join(body) + "\n"


# ---------------------------------------------------------------- 排版

def _cover(W, H):
    return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"


def _contain(W, H):
    return f"scale={W}:{H}:force_original_aspect_ratio=decrease"


def layout_graph(layout, W, H, has_broll, fps, bg="0x0B0F14"):
    """返回 (滤镜串, 输出标签, 中文名)。broll 输入固定用 [1:v]。"""
    if layout not in LAYOUTS:
        layout = "full"
    if LAYOUTS[layout]["need_broll"] and not has_broll:
        layout = "full"

    if layout == "blur":
        return (
            f"[0:v]split=2[m0][m1];"
            f"[m0]{_cover(W, H)},gblur=sigma=26,eq=brightness=-0.10:saturation=0.85[bg0];"
            f"[m1]{_contain(int(W * 0.94), int(H * 0.62))},setsar=1[fg0];"
            f"[bg0][fg0]overlay=(W-w)/2:(H-h)/2[p0]",
            "[p0]", "模糊底")

    if layout == "color":
        return (
            f"color=c={bg}:s={W}x{H}:r={fps}[bg1];"
            f"[0:v]{_contain(int(W * 0.92), int(H * 0.62))},setsar=1[fg1];"
            f"[bg1][fg1]overlay=(W-w)/2:{int(H * 0.12)}[p0]",
            "[p0]", "纯色底")

    if layout == "card":
        cw, ch = int(W * 0.86), int(H * 0.68)
        x, y = (W - cw) // 2, int(H * 0.07)
        return (
            f"color=c={bg}:s={W}x{H}:r={fps},"
            f"drawbox=x={x}:y={y}:w={cw}:h={ch}:color=0x52F0A0@0.35:t=3[bg2];"
            f"[0:v]{_cover(cw, ch)},setsar=1[fg2];"
            f"[bg2][fg2]overlay={x}:{y}[p0]",
            "[p0]", "卡片")

    if layout == "peek":
        return (
            f"[0:v]scale={int(W * 1.18)}:{int(H * 1.18)}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:x=(iw-{W})/2:y=(ih-{H})*0.42,setsar=1[p0]",
            "[p0]", "人像出框")

    if layout == "push":
        return (
            f"[0:v]{_cover(W, H)},setsar=1,"
            f"zoompan=z='min(1.0+0.00055*on,1.09)':d=1:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={fps}[p0]",
            "[p0]", "缓推")

    if layout == "mirror":
        top = int(H * 0.62)
        bot = H - top
        return (
            f"[0:v]{_cover(W, top)},setsar=1[m0];"
            f"[0:v]{_cover(W, top)},setsar=1,hflip,crop={W}:{bot}:0:0,"
            f"gblur=sigma=10,eq=brightness=-0.18:saturation=0.7[m1];"
            f"[m0][m1]vstack=inputs=2[p0]",
            "[p0]", "镜像叠层")

    if layout in ("pip-br", "pip-bl"):
        pw = int(W * 0.34)
        ph = int(pw * 9 / 16)
        x = W - pw - 36 if layout == "pip-br" else 36
        y = H - ph - int(H * 0.16)
        return (
            f"[0:v]{_cover(W, H)},setsar=1[bg3];"
            f"[1:v]{_cover(pw, ph)},setsar=1,"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.9:t=4[pin];"
            f"[bg3][pin]overlay={x}:{y}[p0]",
            "[p0]", "画中画")

    if layout == "split-v":
        h1 = int(H * 0.56)
        return (
            f"[0:v]{_cover(W, h1)},setsar=1[s0];"
            f"[1:v]{_cover(W, H - h1)},setsar=1[s1];"
            f"[s0][s1]vstack=inputs=2[p0]",
            "[p0]", "上下分屏")

    if layout == "split-h":
        w1 = int(W * 0.5)
        return (
            f"[0:v]{_cover(w1, H)},setsar=1[s0];"
            f"[1:v]{_cover(W - w1, H)},setsar=1[s1];"
            f"[s0][s1]hstack=inputs=2[p0]",
            "[p0]", "左右分屏")

    if layout == "stack":
        band = int(H * 0.13)
        mid = H - band * 2
        return (
            f"[1:v]{_cover(W, band)},setsar=1[s0];"
            f"[0:v]{_cover(W, mid)},setsar=1[s1];"
            f"[1:v]{_cover(W, band)},setsar=1[s2];"
            f"[s0][s1][s2]vstack=inputs=3[p0]",
            "[p0]", "三格叠加")

    return f"[0:v]{_cover(W, H)},setsar=1,fps={fps}[base]", "[base]", "满屏"


# ---------------------------------------------------------------- 渲染

class RenderJob:
    def __init__(self, srv, payload, job=None):
        self.srv = srv
        self.payload = dict(payload or {})
        self.job = job if job is not None else {}
        self.ffmpeg = srv.FFMPEG
        self.ffprobe = srv.FFPROBE
        self.tmp = None

    def say(self, msg, progress=None):
        if progress is not None:
            self.job["progress"] = max(0, min(100, int(progress)))
        self.job["message"] = msg
        log(msg)

    def _translate_for(self, wg_id, cues):
        """英文副译：只有模板明确要英文才翻，一次请求翻完整段。
        没有 Key 或接口失败就静默跳过，绝不因为英文卡住出片。"""
        if self.payload.get('no_auto_translate'):return {}
        _, tpl = wanggan.pick(wg_id)
        if not (tpl.get("en") or {}).get("on"):
            return {}
        try:
            import cover
            cfg = cover.read_config()
        except Exception:
            return {}
        lines = [wanggan.strip_marks(c.get("text") or "") for c in cues]
        outs = wanggan.translate_lines(lines, (cfg.get("ark_api_key") or "").strip(),
                                       cfg.get("text_model") or None)
        if not outs:
            self.say("英文副译跳过")
            return {}
        self.say(f"英文副译 {len(outs)} 句")
        return dict(zip(lines, outs))

    def resolve(self, value):
        if not value:
            return None
        p = Path(str(value))
        if p.is_absolute():
            return p if p.exists() else None
        # 素材可能落在 uploads（采集/上传）、results（已出片）或 app 根目录
        for base in (Path(self.srv.UPLOADS), Path(self.srv.RESULTS), Path(self.srv.ROOT)):
            cand = base / p
            if cand.exists():
                return cand
        return None

    def run(self):
        p = self.payload
        if not self.ffmpeg:
            return {"ok": False, "message": "没找到 ffmpeg，无法渲染"}
        main = self.resolve(p.get("main"))
        if not main:
            return {"ok": False, "message": "找不到主素材，请先上传或采集一段视频"}

        ratio = p.get("ratio") or "9:16"
        fps = int(p.get("fps") or 30)
        layout = p.get("layout") or "full"

        self.say("正在读取素材", 6)
        info = probe(self.ffprobe, self.ffmpeg, main)
        duration = float(info.get("duration") or 0)
        if duration <= 0:
            return {"ok": False, "message": "读不出素材时长，文件可能损坏"}
        W, H = source_canvas(info) if ratio == 'source' else RATIOS.get(ratio, RATIOS['9:16'])
        keep_framing = p.get('keep_framing') or ratio == 'source'
        # 只截前 N 秒。素材常是几分钟的整段，不截就得整段渲，白等时间。
        limit = float(p.get("trim") or p.get("limit") or 0)
        if limit > 0:
            duration = min(duration, limit)

        broll = self.resolve(p.get("broll"))
        has_broll = bool(broll) and (p.get("layout") in LAYOUTS) and LAYOUTS[p["layout"]]["need_broll"]
        if keep_framing:
            base, layout_name = '[base]', '保留完整画面'
            # Fit the displayed source inside the delivery canvas, including non-square source pixels.
            graph = (f"[0:v]scale=w='max(2,trunc(min({W},{H}*dar)/2)*2)':"
                     f"h='max(2,trunc(min({H},{W}/dar)/2)*2)',setsar=1,"
                     f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,fps={fps}{base}")
        else:
            graph, base, layout_name = layout_graph(layout, W, H, has_broll, fps,
                                                    p.get('bg_color') or '0x0B0F14')

        # 网感模板：人物裁切、缓推、暗角依次接在主画面之后，字幕与装饰也走它
        wg_id = str(p.get("wanggan") or "").strip()
        titles = [str(p.get(key) or "").strip() for key in ("title", "subtitle")]
        title_look = p.get("creator_title_look")
        talk_layout = p.get("talk_caption_layout")
        talk_edit = p.get("talk_overlay")
        if talk_layout and wg_id and W>H and not title_look and not wanggan.decor_spec(wg_id):
            # Fit both title lines separately, so a long description cannot shrink the headline.
            title = wanggan.pick(wg_id)[1]["title"]
            family = 'serif-heavy' if 'Serif' in title['font'] else 'sans-bold'
            title_look = wanggan.title_typography(title) or dict(
                main_font=family, second_font=family, main_size=76, second_size=53)
        typography = wanggan.title_typography(wanggan.pick(wg_id)[1]["title"], title_look) if wg_id else None
        title_lines = titles if typography or talk_edit else [line for line in titles if line]
        wg_chain = ""
        wg_base = base
        if wg_id and not keep_framing:
            segs = []
            lbl = base
            cz = wanggan.crop_zoom(wg_id, W, H, lbl, "[wc]")
            if cz:
                segs.append(cz)
                lbl = "[wc]"
            mf = wanggan.motion_filter(wg_id, W, H, fps, in_label=lbl,
                                       out_label="[wm]", frames=int(duration * fps))
            if mf:
                segs.append(mf)
                lbl = "[wm]"
            fx = wanggan.fx_filters(wg_id, W, H, lbl, "[wx]")
            if fx:
                segs.append(fx)
                lbl = "[wx]"
            if segs:
                wg_chain = ";".join(segs)
                wg_base = lbl

        job_id = str(self.job.get("id") or uuid.uuid4().hex[:8])
        self.tmp = Path(self.srv.RESULTS) / (".tmp-" + job_id)
        if self.tmp.exists():
            shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True, exist_ok=True)
        self._sweep_stale()

        # 输入编号：0 主素材，1 副素材（可选），随后文字序列，最后 BGM
        inputs = ["-i", str(main)]
        next_idx = 1
        if has_broll:
            inputs += ["-stream_loop", "-1", "-i", str(broll)]
            next_idx += 1

        text_cfg = p.get("text") or {}
        content = str(text_cfg.get("content") or "").strip()
        text_idx = None
        text_h = 0
        text_start = 0.0
        text_dur = 0.0
        if content and text_cfg.get("enabled", True):
            effect = text_cfg.get("effect") or "typewriter"
            text_start = max(0.0, float(text_cfg.get("start") or 0.4))
            text_dur = float(text_cfg.get("duration") or min(6.0, max(2.0, duration - text_start)))
            text_dur = max(0.6, min(text_dur, max(0.6, duration - text_start)))
            style = dict(text_cfg.get("style") or {})
            style.setdefault("max_width", int(W * 0.86))
            style.setdefault("size", max(20, int(W * 0.070)))
            self.say("正在生成文字特效", 12)
            seq = textfx.render_sequence(effect, content, self.tmp / "text",
                                        duration=text_dur, fps=TEXT_FPS, style=style)
            if seq.get("ok"):
                text_h = int(seq["height"])
                text_idx = next_idx
                inputs += ["-framerate", str(TEXT_FPS), "-i", str(self.tmp / "text" / "frame_%04d.png")]
                next_idx += 1
            else:
                self.say("文字层跳过：" + str(seq.get("message")))

        sub_cfg = p.get("captions") or {}
        ass_name = ""
        custom_ass = ""
        cues = []
        if sub_cfg.get("enabled", True):
            script = str(sub_cfg.get("script") or "").strip() or content
            if script or sub_cfg.get('cues'):
                sub_style = dict(sub_cfg.get("style") or {})
                if talk_layout and not wg_id:
                    sub_style.update(size_ratio=wanggan.talk_size(talk_layout,W,H),margin_ratio=.17)
                pos = (sub_cfg.get("position") or "low").lower()
                sub_style.setdefault("margin_ratio", CAPTION_POS.get(pos, CAPTION_POS["low"]))
                size = max(24, int(H * float(sub_style.get("size_ratio", SUB_STYLE["size_ratio"]))))
                fit_chars = max(6, int((W - W * 0.12) / (size * 1.0)))
                max_chars = int(sub_cfg.get("max_chars") or fit_chars)
                if 'cues' in sub_cfg:
                    from creator import validate_cues
                    cues = validate_cues(sub_cfg['cues'], duration)
                elif p.get('creator_strict_cues'):
                    raise ValueError('新流程字幕需要实际时间表，请识别或导入字幕。')
                else:
                    cues = caption_timing(split_captions(script, max_chars), duration,
                                          start=float(sub_cfg.get("start") or 0.25))
                if cues:
                    if p.get("creator_caption_look") is not None:
                        look, filename = caption_look(p["creator_caption_look"])
                        fonts = self.tmp / "fonts"
                        fonts.mkdir(exist_ok=True)
                        if (wanggan.FONTS / filename).is_file():
                            shutil.copyfile(wanggan.FONTS / filename, fonts / filename)
                        custom_ass = "caption-look.ass"
                        (self.tmp / custom_ass).write_text(
                            build_ass(cues, W, H, {**sub_style, **look}), encoding="utf-8")
                        self.say(f"自定义字幕 {len(cues)} 句", 16)
                    elif wg_id:
                        tr = self._translate_for(wg_id, cues)
                        (self.tmp / "subs.ass").write_text(
                            wanggan.build_ass(cues, W, H, wg_id, title_lines=title_lines,
                                              duration=duration,
                                              translate=lambda s: tr.get(s, ""),
                                              title_look=title_look, talk_layout=talk_layout, talk_edit=talk_edit),
                            encoding="utf-8")
                        self.say(f"网感字幕 {len(cues)} 句", 16)
                    else:
                        (self.tmp / "subs.ass").write_text(
                            build_ass(cues, W, H, sub_style), encoding="utf-8")
                        self.say(f"字幕 {len(cues)} 句", 16)
                    if not custom_ass:
                        ass_name = "subs.ass"

        if not ass_name and wg_id and any(title_lines):
            (self.tmp / "subs.ass").write_text(
                wanggan.build_ass([], W, H, wg_id, title_lines=title_lines, duration=duration,
                                  title_look=title_look, talk_layout=talk_layout, talk_edit=talk_edit),
                encoding="utf-8",
            )
            ass_name = "subs.ass"

        selection = p.get("bgm") or ""
        if isinstance(selection, str) and selection.startswith("music-preset:"):
            import music_catalog
            bgm = music_catalog.resolve_preset(selection.removeprefix("music-preset:"))
        else:
            bgm = self.resolve(selection)
        bgm_idx = None
        if bgm:
            bgm_idx = next_idx
            inputs += ["-stream_loop", "-1", "-i", str(bgm)]
            next_idx += 1

        # 网感模板的音效点：每句字幕起点一记轻「咔」，没有素材也能做出来
        sfx_idx = None
        if wg_id and cues:
            hits = wanggan.sfx_times(cues, wg_id)
            if hits and p.get("sfx", True) is not False:
                try:
                    wanggan.write_sfx_wav(self.tmp / "sfx.wav", duration, hits,
                                          gain=float(p.get("sfx_gain") or 0.72))
                    sfx_idx = next_idx
                    inputs += ["-i", str(self.tmp / "sfx.wav")]
                    next_idx += 1
                    self.say(f"音效 {len(hits)} 点")
                except Exception as e:
                    self.say("音效跳过：" + str(e))

        # 网感模板的装饰素材（笔刷条、分隔线、印章框、问号），透明 PNG 叠在画面上
        decor_items = []
        if wg_id:
            wg_titles = [str(p.get("title") or "").strip(),
                         str(p.get("subtitle") or "").strip()]
            wg_titles = [t for t in wg_titles if t]
            for d in wanggan.build_decor(wg_id, W, H, self.tmp, title_lines=titles if talk_edit else wg_titles,
                                         talk_edit=talk_edit):
                inputs += ["-loop", "1", "-framerate", str(fps), "-i", d["path"]]
                d["idx"] = next_idx
                next_idx += 1
                decor_items.append(d)

        # ---- 拼滤镜
        chain = [graph]
        cur = base
        if wg_chain:
            chain.append(wg_chain)
            cur = wg_base
        if text_idx is not None:
            ty = int(H * TEXT_POSITIONS.get((text_cfg.get("position") or "top").lower(), 0.10))
            ty = max(0, min(ty, H - text_h - 16))
            chain.append(
                f"[{text_idx}:v]setpts=PTS-STARTPTS+{text_start:.3f}/TB,format=rgba[txts];"
                f"{cur}[txts]overlay=x=(W-w)/2:y={ty}:eof_action=pass:repeatlast=0:"
                f"enable='between(t,{text_start:.3f},{text_start + text_dur:.3f})'[vt]")
            cur = "[vt]"
        # 装饰分两批：under 的垫在字幕底下（毛笔刷痕），其余压在字幕之上
        unders = [d for d in decor_items if d.get("under")]
        overs = [d for d in decor_items if not d.get("under")]
        for i, d in enumerate(unders):
            out = "[vu%d]" % i
            chain.append("%s[%d:v]overlay=%d:%d:format=auto:eof_action=repeat%s"
                         % (cur, d["idx"], d["x"], d["y"], out))
            cur = out
        if ass_name:
            if wg_id:
                if (talk_layout and cues) or talk_edit:
                    fonts = self.tmp / "fonts"
                    fonts.mkdir(exist_ok=True)
                    for name in wanggan.talk_fonts(wg_id):
                        if (wanggan.FONTS / name).is_file():
                            shutil.copyfile(wanggan.FONTS / name, fonts / name)
                if typography and any(title_lines):
                    fonts = self.tmp / "fonts"
                    fonts.mkdir(exist_ok=True)
                    for key in {typography["main_font"], typography["second_font"]}:
                        source_font = wanggan.FONTS / wanggan.TITLE_FONTS[key][2]
                        if source_font.is_file() and not (fonts / source_font.name).exists():
                            shutil.copyfile(source_font, fonts / source_font.name)
                chain.append(f"{cur}ass={ass_name}:fontsdir=fonts[vs]")
            else:
                chain.append(f"{cur}ass={ass_name}[vs]")
            cur = "[vs]"
        if custom_ass:
            chain.append(f"{cur}ass={custom_ass}:fontsdir=fonts[vcaption]")
            cur = "[vcaption]"
        for i, d in enumerate(overs):
            out = "[vd%d]" % i
            chain.append("%s[%d:v]overlay=%d:%d:format=auto:eof_action=repeat%s"
                         % (cur, d["idx"], d["x"], d["y"], out))
            cur = out
        chain.append(f"{cur}format=yuv420p[vout]")

        # 音频统一混合：原声 + 背景乐 + 音效，有几路混几路
        audio_map = []
        mix_src = []
        if info.get("has_audio"):
            chain.append("[0:a]volume=1.0[am0]")
            mix_src.append("[am0]")
        if bgm_idx is not None:
            value = p.get("bgm_volume")
            vol = float(value) if value not in (None, "") else 0.18
            fade_out = max(0.0, duration - 1.6)
            chain.append(
                f"[{bgm_idx}:a]volume={vol:.3f},afade=t=in:st=0:d=0.8,"
                f"afade=t=out:st={fade_out:.2f}:d=1.6,atrim=0:{duration:.3f}[ab]")
            mix_src.append("[ab]")
        if sfx_idx is not None:
            chain.append(f"[{sfx_idx}:a]volume=1.0,atrim=0:{duration:.3f}[as]")
            mix_src.append("[as]")

        if len(mix_src) == 1:
            chain.append(f"{mix_src[0]}anull[aout]")
            audio_map = ["-map", "[aout]"]
        elif len(mix_src) > 1:
            chain.append("%samix=inputs=%d:duration=first:dropout_transition=0:"
                         "normalize=0[aout]" % ("".join(mix_src), len(mix_src)))
            audio_map = ["-map", "[aout]"]

        out_name = Path(str(p.get("out_name") or
                            ("render-" + time.strftime("%Y%m%d-%H%M%S") + "-" + job_id + ".mp4"))).name
        out_path = Path(self.srv.RESULTS) / out_name

        cmd = [self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stats", *inputs,
               "-filter_complex", ";".join(chain),
               "-map", "[vout]", *audio_map,
               "-t", f"{duration:.3f}",
               "-c:v", "libx264", "-preset", str(p.get("preset") or "veryfast"),
               "-crf", str(p.get("crf") or 20), "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
               str(out_path)]

        self.say(f"开始编码，{layout_name}，{duration:.1f} 秒", 20)
        (self.tmp / "cmd.json").write_text(json.dumps(cmd, ensure_ascii=False, indent=1), encoding="utf-8")
        ok, message = self._exec(cmd, duration)
        if not ok:
            return {"ok": False, "message": message}

        size = out_path.stat().st_size if out_path.exists() else 0
        self.say(f"渲染完成 {size // 1048576}MB", 100)
        return {
            "ok": True,
            "file": out_path.name,
            "path": str(out_path),
            "url": "/results/" + out_path.name,
            "size": size,
            "duration": round(duration, 2),
            "width": W, "height": H,
            "layout": layout,
            "layout_name": layout_name,
            "text_effect": (text_cfg.get("effect") if text_idx is not None else ""),
            "cues": len(cues),
        }

    def _sweep_stale(self, hours=3):
        """顺手清掉以前崩掉留下的临时帧目录，避免占盘。"""
        try:
            root = Path(self.srv.RESULTS)
            cutoff = time.time() - hours * 3600
            for item in root.glob(".tmp-*"):
                if item == self.tmp or not item.is_dir():
                    continue
                try:
                    if item.stat().st_mtime < cutoff:
                        shutil.rmtree(item, ignore_errors=True)
                except Exception:
                    continue
        except Exception:
            pass

    def _exec(self, cmd, duration):
        try:
            proc = subprocess.Popen(cmd, cwd=str(self.tmp), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                    errors="replace", bufsize=1,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            return False, f"启动 ffmpeg 失败：{exc}"
        tail = []
        with proc:
            for raw in proc.stdout:
                line = (raw or "").strip()
                if not line:
                    continue
                tail.append(line)
                if len(tail) > 40:
                    tail = tail[-40:]
                m = re.search(r"time=(\d+):(\d+):(\d+\.\d+)", line)
                if m and duration > 0:
                    done = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                    self.job["progress"] = min(98, 20 + int(min(1.0, done / duration) * 78))
                    self.job["message"] = f"编码中 {done:.1f}s / {duration:.1f}s"
        if proc.returncode != 0:
            return False, "ffmpeg 退出码 %s：%s" % (proc.returncode, " | ".join(tail[-4:]))
        return True, ""

    def cleanup(self):
        if self.tmp and self.tmp.exists():
            shutil.rmtree(self.tmp, ignore_errors=True)


def list_layouts():
    return [{"id": k, **v} for k, v in LAYOUTS.items()]
