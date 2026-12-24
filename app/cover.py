#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""封面生成：24 套本地模板，可选三种底图来源。

底图三选一：
  template  纯本地绘制，不联网不出钱，秒出
  frame     从成片里截一帧当底图，人物质感真实，最常用
  ai        调方舟 Seedream 生成背景，再压字

文字永远在本机用真实字体排，不交给模型画，
所以不会出现 AI 画中文字的错字和糊字。
"""
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

FONT_BOLD = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyhbd.ttc"
FONT_HEI = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "simhei.ttf"

SIZES = {"9:16": (1080, 1920), "3:4": (1080, 1440), "16:9": (1920, 1080),
         "1:1": (1080, 1080), "4:3": (1440, 1080)}

CONFIG = Path(__file__).resolve().parent / "cover_config.json"
DEFAULT_CFG = {
    "ark_api_key": "",
    "model": "doubao-seedream-4-0-250828",
    "ai_size": "1024x1536",
}

# 八套配色，每套配三种版式 = 24 张模板
PALETTES = [
    ("ink-gold", "黑金", "#0B0B0D", "#241B0B", "#D9A441", False),
    ("forest", "墨绿", "#050F0B", "#0E2A1F", "#52F0A0", False),
    ("ocean", "深海", "#050912", "#12233F", "#4AA3FF", False),
    ("wine", "酒红", "#12060A", "#2E0B14", "#FF6B78", False),
    ("paper", "白纸", "#FFFFFF", "#EDEDED", "#141414", True),
    ("cream", "奶油", "#FBF5E9", "#EFE2CC", "#B05F30", True),
    ("mono", "黑白", "#0E0E0E", "#1E1E1E", "#F2F2F2", False),
    ("violet", "紫夜", "#08050F", "#1C0F33", "#A78BFA", False),
]

LAYOUTS3 = [("bl", "左下压边"), ("ct", "居中留白"), ("tb", "顶部色带")]
BG_KINDS = ["gradient", "blocks", "grid", "dots", "rays", "rings", "stripes", "halftone"]


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [封面] {msg}", flush=True)


def hex2rgb(v):
    v = (v or "").lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return (0, 0, 0)


_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+")


def clean_text(value, limit=120):
    """把商家填的文字洗成能安全上画的字符串。

    字体里没有 emoji 字形，直接画会出豆腐块，比不画更难看，所以先剔掉；
    控制字符与零宽字符一并清除，多余空白压成一个。
    """
    s = str(value or "")
    s = _EMOJI_RE.sub("", s)
    s = "".join(ch for ch in s if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:limit]


def resolve_media(srv, value):
    """把前端传来的相对路径落到 uploads / results / 项目根三者之一。"""
    if not value:
        return None
    cand = Path(str(value))
    if cand.is_absolute():
        return cand if cand.exists() else None
    for base in (Path(srv.UPLOADS), Path(srv.RESULTS), Path(srv.ROOT)):
        target = base / cand
        if target.exists():
            return target
    return None


def bg_from_image(path, size):
    """门店照片铺满画幅，居中裁切，顺带纠正手机照片的 EXIF 方向。"""
    W, H = size
    try:
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    except Exception as exc:
        log(f"照片读取失败 {exc}")
        return None
    if img.width < 8 or img.height < 8:
        return None
    k = max(W / img.width, H / img.height)
    if abs(k - 1) > 0.01:
        img = img.resize((max(1, int(img.width * k + 0.5)), max(1, int(img.height * k + 0.5))),
                         Image.LANCZOS)
    left = max(0, (img.width - W) // 2)
    top = max(0, (img.height - H) // 2)
    return img.crop((left, top, left + W, top + H))


def read_config():
    cfg = dict(DEFAULT_CFG)
    if CONFIG.exists():
        try:
            cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def write_config(patch):
    cfg = read_config()
    for k in ("ark_api_key", "model", "ai_size", "text_model"):
        if k in patch and isinstance(patch[k], str):
            cfg[k] = patch[k].strip()
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    return cfg


def public_config():
    cfg = read_config()
    key = cfg.get("ark_api_key") or ""
    return {"has_key": bool(key), "key_tail": ("…" + key[-4:]) if len(key) > 8 else "",
            "model": cfg.get("model") or "", "text_model": cfg.get("text_model") or ""}


def templates():
    out = []
    for i, (pid, pname, c1, c2, accent, _light) in enumerate(PALETTES):
        for j, (lid, lname) in enumerate(LAYOUTS3):
            kind = BG_KINDS[(i * 3 + j) % len(BG_KINDS)]
            out.append({
                "id": f"{pid}-{lid}",
                "name": f"{pname}·{lname}",
                "palette": pid, "layout": lid, "bg": kind,
                "colors": {"c1": c1, "c2": c2, "accent": accent},
            })
    return out


# ---------------------------------------------------------------- 底图

def _gradient(size, c1, c2, diagonal=True):
    W, H = size
    img = Image.new("RGB", (W, H), c1)
    dr = ImageDraw.Draw(img)
    if diagonal:
        steps = W + H
        for i in range(steps):
            k = i / max(1, steps - 1)
            col = tuple(int(c1[c] + (c2[c] - c1[c]) * k) for c in range(3))
            dr.line([(i, 0), (0, i)], fill=col, width=2)
    else:
        for y in range(H):
            k = y / max(1, H - 1)
            col = tuple(int(c1[c] + (c2[c] - c1[c]) * k) for c in range(3))
            dr.line([(0, y), (W, y)], fill=col)
    return img


def bg_draw(kind, size, c1, c2, accent, light=False):
    W, H = size
    img = _gradient((W, H), c1, c2, diagonal=(kind in ("gradient", "rays")))
    dr = ImageDraw.Draw(img, "RGBA")
    a = hex2rgb(accent)

    if kind == "blocks":
        dr.rectangle([0, H * 0.62, W, H], fill=c2)
        dr.rectangle([W * 0.08, H * 0.10, W * 0.08 + 8, H * 0.72], fill=a + (220,))
    elif kind == "grid":
        step = max(40, W // 14)
        for x in range(0, W, step):
            dr.line([(x, 0), (x, H)], fill=a + (26,), width=1)
        for y in range(0, H, step):
            dr.line([(0, y), (W, y)], fill=a + (26,), width=1)
    elif kind == "dots":
        step = max(28, W // 24)
        for y in range(step, H, step):
            for x in range(step, W, step):
                r = 2
                dr.ellipse([x - r, y - r, x + r, y + r], fill=a + (60,))
    elif kind == "rays":
        cx, cy = W * 0.5, H * 0.28
        for i in range(28):
            ang = i * (360 / 28)
            import math
            x2 = cx + math.cos(math.radians(ang)) * W * 1.5
            y2 = cy + math.sin(math.radians(ang)) * W * 1.5
            dr.line([(cx, cy), (x2, y2)], fill=a + (16,), width=10)
    elif kind == "rings":
        cx, cy = W * 0.5, H * 0.3
        for i in range(8):
            r = W * (0.12 + i * 0.11)
            dr.ellipse([cx - r, cy - r, cx + r, cy + r], outline=a + (34,), width=3)
    elif kind == "stripes":
        step = max(24, W // 18)
        for i in range(-H, W + H, step * 2):
            dr.polygon([(i, H), (i + step, H), (i + step + H, 0), (i + H, 0)], fill=a + (18,))
    elif kind == "halftone":
        step = max(16, W // 60)
        for y in range(0, H, step):
            for x in range(0, W, step):
                k = 1 - (y / H)
                r = max(0.6, step * 0.55 * k)
                dr.ellipse([x - r, y - r, x + r, y + r], fill=a + (46,))

    # 暗角，让中间的文字更稳
    if not light:
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        md.ellipse([-W * 0.3, -H * 0.15, W * 1.3, H * 1.15], fill=90)
        mask = mask.filter(ImageFilter.GaussianBlur(W // 8))
        img = Image.composite(img, Image.new("RGB", (W, H), c1), mask)
    else:
        img = Image.blend(img, Image.new("RGB", (W, H), c1), 0.10)
    return img


def bg_from_video(ffmpeg, video, size, at=1.0):
    W, H = size
    tmp = Path(os.environ.get("TEMP", ".")) / ("cover_" + uuid.uuid4().hex[:8] + ".png")
    try:
        subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{max(0, at):.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                        str(tmp)],
                       timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if tmp.exists():
            img = Image.open(tmp).convert("RGB")
            tmp.unlink(missing_ok=True)
            return img
    except Exception as exc:
        log(f"截帧失败 {exc}")
    return None


def bg_from_ai(prompt, size, cfg):
    key = (cfg.get("ark_api_key") or "").strip()
    if not key:
        return None, "还没有配置方舟 Key"
    W, H = size
    ai_size = cfg.get("ai_size") or "1024x1536"
    payload = {"model": cfg.get("model"), "prompt": prompt, "size": ai_size,
               "response_format": "url", "watermark": False}
    req = urllib.request.Request(
        "https://ark.cn-beijing.volces.com/api/v3/images/generations",
        data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        url = data["data"][0]["url"]
        tmp = Path(os.environ.get("TEMP", ".")) / ("ai_" + uuid.uuid4().hex[:8] + ".png")
        with opener.open(url, timeout=90) as resp:
            tmp.write_bytes(resp.read())
        img = Image.open(tmp).convert("RGB")
        tmp.unlink(missing_ok=True)
        return img.resize((W, H), Image.LANCZOS), ""
    except Exception as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:
            pass
        return None, f"生成失败：{type(exc).__name__} {str(exc)[:80]} {body}"


# ---------------------------------------------------------------- 文字

def load_font(size):
    for p in (FONT_BOLD, FONT_HEI):
        try:
            if p.exists():
                return ImageFont.truetype(str(p), size)
        except Exception:
            continue
    return ImageFont.load_default()


def wrap_to_width(text, font, max_w):
    """按像素宽度断行，优先在空格与标点处断，避免把词拆开。"""
    text = str(text or "").replace("\n", " ").strip()
    lines, buf = [], ""
    for ch in text:
        trial = buf + ch
        if font.getlength(trial) > max_w and buf:
            cut = -1
            for i in range(len(buf) - 1, max(0, len(buf) - 6), -1):
                if buf[i] in " ，,、。！？!?-—":
                    cut = i
                    break
            if cut > 0 and len(buf) - cut <= 5:
                lines.append(buf[:cut].rstrip(" ，,、"))
                buf = buf[cut + 1:] + ch
            else:
                lines.append(buf.rstrip(" ，,、"))
                buf = ch
        else:
            buf = trial
    if buf:
        lines.append(buf.strip(" ，,、"))
    return [l for l in lines if l]


def fit_title(text, max_w, max_h, size_start, min_size=36, max_lines=4):
    """从大往小试，直到行数和总高度都放得下。

    返回 truncated 标记：字号已经压到最小、行数还是超出时，
    文字会被截断，界面上必须提示，不能让商家以为字都上去了。
    """
    size = size_start
    while size >= min_size:
        font = load_font(size)
        lines = wrap_to_width(text, font, max_w)
        line_h = int(size * 1.28)
        if len(lines) <= max_lines and len(lines) * line_h <= max_h:
            return font, lines, line_h, False
        size -= 4
    font = load_font(min_size)
    lines = wrap_to_width(text, font, max_w)
    truncated = len(lines) > max_lines or len(lines) * int(min_size * 1.28) > max_h
    if truncated:
        # 最后一行留出省略号位置，避免出现半句子
        lines = lines[:max_lines]
        if lines:
            lines[-1] = lines[-1][:-1] + "…" if len(lines[-1]) > 1 else lines[-1]
    return font, lines, int(min_size * 1.28), truncated


def draw_text_block(img, lines, font, line_h, x, y, fill, stroke, stroke_w, align="left", max_w=0):
    dr = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        lx = x
        if align == "center" and max_w:
            lx = x + (max_w - font.getlength(line)) / 2
        dr.text((lx, y + i * line_h), line, font=font, fill=fill,
                stroke_width=stroke_w, stroke_fill=stroke)
    return y + len(lines) * line_h


def draw_chip(img, text, x, y, font, bg, fg, max_w=0, pad_x=22, pad_y=10):
    """圆角角标。文字比可用宽度长就缩字号，缩到底还不行才截断加省略号。"""
    label = str(text or "")
    if max_w:
        limit = max(24, max_w - pad_x * 2)
        while label and font.getlength(label) > limit and font.size > 12:
            font = load_font(font.size - 2)
        while label and font.getlength(label) > limit:
            label = label[:-1]
        if label and label != str(text or ""):
            label = label[:-1] + "…" if len(label) > 1 else label
    dr = ImageDraw.Draw(img)
    w = font.getlength(label) + pad_x * 2
    h = font.size + pad_y * 2
    dr.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg)
    dr.text((x + pad_x, y + pad_y - font.size * 0.08), label, font=font, fill=fg)
    return w, h


# ---------------------------------------------------------------- 主流程

def render(srv, payload, *, size=None):
    p = dict(payload or {})
    tpl_id = p.get("template") or "ink-gold-bl"
    all_tpl = {t["id"]: t for t in templates()}
    tpl = all_tpl.get(tpl_id) or all_tpl["ink-gold-bl"]
    ratio = p.get("ratio") or "9:16"
    W, H = size or SIZES.get(ratio, SIZES["9:16"])
    # 预览时整体等比缩小，所有尺寸都按 W 推，字不会显得比成图更大
    preview_w = int(p.get("preview_width") or 0)
    if 0 < preview_w < W:
        k = preview_w / float(W)
        W, H = max(120, int(W * k)), max(160, int(H * k))
    u = W / 1080.0
    size = (W, H)
    colors = tpl["colors"]
    c1, c2, accent = colors["c1"], colors["c2"], colors["accent"]
    light = any(pid == tpl["palette"] and is_light for pid, _, _, _, _, is_light in PALETTES)

    title = clean_text(p.get("title"), 80) or "标题写在这里"
    subtitle = clean_text(p.get("subtitle"), 120)
    tag = clean_text(p.get("tag"), 16)
    source = (p.get("source") or "template").lower()
    if source not in ("template", "frame", "ai", "image"):
        source = "template"

    bg = None
    note = ""
    if source == "frame":
        path = resolve_media(srv, p.get("main"))
        if path is not None:
            bg = bg_from_video(srv.FFMPEG, path, size, float(p.get("frame_at") or 1.0))
        if bg is None:
            note = "没取到素材画面，已退回模板底图"
    elif source == "image":
        path = resolve_media(srv, p.get("image"))
        if path is not None:
            bg = bg_from_image(path, size)
        if bg is None:
            note = "照片读取失败，已退回模板底图"
    elif source == "ai":
        prompt = clean_text(p.get("prompt"), 300) or (
            f"professional vertical poster background, {title[:20]}, cinematic lighting, "
            "clean space at the bottom for text, no text, no watermark")
        bg, err = bg_from_ai(prompt, size, read_config())
        if bg is None:
            note = err or "AI 底图失败，已退回模板底图"

    if bg is None:
        bg = bg_draw(tpl["bg"], size, hex2rgb(c1), hex2rgb(c2), accent, light)

    photo = source in ("frame", "ai", "image") and bg is not None
    if photo:
        # 照片底图统一压黑渐变配白字，比按模板配色硬顶可靠得多
        scrim = Image.new("RGBA", size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        for y in range(int(H * 0.30), H):
            k = (y - H * 0.30) / max(1, H * 0.70)
            sd.line([(0, y), (W, y)], fill=(0, 0, 0, int(215 * (k ** 1.35))))
        sd.rectangle([0, 0, W, int(H * 0.14)], fill=(0, 0, 0, 110))
        bg = Image.alpha_composite(bg.convert("RGBA"), scrim).convert("RGB")

    img = bg.convert("RGBA")
    dr = ImageDraw.Draw(img, "RGBA")
    margin = int(W * 0.085)
    max_w = W - margin * 2
    layout = tpl["layout"]
    white_text = photo or not light
    fg_color = (255, 255, 255) if white_text else (20, 20, 20)
    stroke_color = (0, 0, 0) if white_text else (255, 255, 255)
    stroke_w = max(1, int(W * 0.004)) if white_text else 0
    accent_rgb = hex2rgb(accent)
    # 深色强调色压照片时读不出来，副标题改用浅色
    lum = (0.299 * accent_rgb[0] + 0.587 * accent_rgb[1] + 0.114 * accent_rgb[2]) / 255
    sub_color = (255, 255, 255) if (photo and lum < 0.6) else accent_rgb
    truncated = False
    shrunk = False

    # 顶部小角标
    if tag:
        tag_font = load_font(max(int(24 * u), int(W * 0.036)))
        if layout == "tb":
            # 顶部色带版式的标签用反色，避免和色带糊在一起
            draw_chip(img, tag, margin, int(H * 0.07), tag_font,
                      hex2rgb(c1), accent_rgb, max_w=max_w)
        else:
            chip_fg = hex2rgb(c1) if light else (10, 15, 20)
            draw_chip(img, tag, margin, int(H * 0.07), tag_font, accent_rgb, chip_fg, max_w=max_w)

    if layout == "bl":
        title_size = int(W * 0.135)
        font, lines, line_h, truncated = fit_title(title, max_w, int(H * 0.40), title_size,
                                                   max(24, int(36 * u)))
        shrunk = font.size < title_size * 0.62
        y0 = H - margin - int(H * 0.10) - len(lines) * line_h
        # 强调色竖线
        dr.rectangle([margin - int(W * 0.028), y0 + 4, margin - int(W * 0.012), y0 + len(lines) * line_h],
                     fill=accent_rgb)
        y = draw_text_block(img, lines, font, line_h, margin, y0, fg_color, stroke_color,
                            stroke_w, "left")
        if subtitle:
            sf = load_font(max(int(26 * u), int(W * 0.046)))
            slines = wrap_to_width(subtitle, sf, max_w)[:2]
            draw_text_block(img, slines, sf, int(sf.size * 1.35), margin,
                            y + int(H * 0.018), sub_color, stroke_color, 0, "left")

    elif layout == "ct":
        title_size = int(W * 0.145)
        font, lines, line_h, truncated = fit_title(title, max_w, int(H * 0.42), title_size,
                                                   max(24, int(36 * u)))
        shrunk = font.size < title_size * 0.62
        block_h = len(lines) * line_h
        y0 = (H - block_h) / 2 - (H * 0.04 if subtitle else 0)
        for i, line in enumerate(lines):
            lx = (W - font.getlength(line)) / 2
            dr.text((lx, y0 + i * line_h), line, font=font, fill=fg_color,
                    stroke_width=stroke_w, stroke_fill=stroke_color)
        # 上方一条短横线，做出中轴感
        line_w = int(W * 0.16)
        dr.rectangle([(W - line_w) / 2, y0 - int(H * 0.035), (W + line_w) / 2,
                      y0 - int(H * 0.035) + max(2, int(W * 0.004))], fill=accent_rgb)
        if subtitle:
            sf = load_font(max(int(26 * u), int(W * 0.048)))
            slines = wrap_to_width(subtitle, sf, max_w)[:2]
            sy = y0 + block_h + int(H * 0.03)
            for i, line in enumerate(slines):
                dr.text(((W - sf.getlength(line)) / 2, sy + i * sf.size * 1.35), line,
                        font=sf, fill=sub_color, stroke_width=0)

    else:  # tb 顶部色带
        band_h = int(H * 0.30)
        dr.rectangle([0, 0, W, band_h], fill=accent_rgb)
        dark_on_band = hex2rgb(c1)
        title_size = int(W * 0.125)
        font, lines, line_h, truncated = fit_title(title, max_w, int(band_h * 0.78), title_size,
                                                   max(24, int(36 * u)), max_lines=3)
        shrunk = font.size < title_size * 0.62
        block_h = len(lines) * line_h
        y0 = (band_h - block_h) / 2
        for i, line in enumerate(lines):
            lx = (W - font.getlength(line)) / 2
            dr.text((lx, y0 + i * line_h), line, font=font, fill=dark_on_band, stroke_width=0)
        if subtitle:
            sf = load_font(max(int(28 * u), int(W * 0.052)))
            slines = wrap_to_width(subtitle, sf, max_w)[:3]
            sy = band_h + int(H * 0.06)
            draw_text_block(img, slines, sf, int(sf.size * 1.4), margin, sy,
                            fg_color, stroke_color, max(1, int(W * 0.003)), "left")

    if truncated:
        note = (note + "；" if note else "") + "标题过长，已自动截断，建议精简到 20 字内"
    elif shrunk:
        note = (note + "；" if note else "") + "标题偏长，字号已自动缩小，建议精简到 20 字内"

    fmt = (p.get("fmt") or "png").lower()
    if fmt not in ("png", "jpg"):
        fmt = "png"
    raw_name = Path(str(p.get("out_name") or
                        ("cover-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]))).name
    stem = Path(raw_name).stem or "cover"
    want = ".jpg" if fmt == "jpg" else ".png"
    suffix = Path(raw_name).suffix.lower()
    out_name = stem + (suffix if suffix in (".png", ".jpg", ".jpeg") and
                       ((fmt == "jpg" and suffix in (".jpg", ".jpeg")) or
                        (fmt == "png" and suffix == ".png")) else want)
    if out_name.lower().endswith(".jpeg") and fmt == "jpg":
        out_name = out_name[:-5] + ".jpg"
    out_dir = Path(str(p.get("out_dir") or (Path(srv.RESULTS) / "covers")))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / out_name
    if fmt == "jpg":
        img.convert("RGB").save(out_path, "JPEG", quality=92, subsampling=0,
                                optimize=True, progressive=True)
    else:
        img.convert("RGB").save(out_path, "PNG", optimize=True)

    log(f"封面完成 {out_name} 模板={tpl['name']} 底图={source} {W}x{H}")
    return {"ok": True, "file": out_name, "path": str(out_path),
            "url": "/results/covers/" + out_name, "template": tpl_id,
            "template_name": tpl["name"], "source": source, "note": note,
            "truncated": truncated, "fmt": fmt,
            "width": W, "height": H}


def handle_post(srv, handler, payload):
    action = (payload.get("action") or "render").strip()
    if action == "list":
        return handler.send_data(200, {"ok": True, "items": templates()})
    if action == "config":
        if any(k in payload for k in ("ark_api_key", "model", "ai_size")):
            write_config(payload)
        return handler.send_data(200, {"ok": True, **public_config()})
    if action != "render":
        return handler.send_data(400, {"ok": False, "message": "未知操作"})
    return handler.send_data(200, render(srv, payload))


def handle_get(srv, handler, path):
    if path == "/api/cover/templates":
        return handler.send_data(200, {"ok": True, "items": templates()})
    if path == "/api/cover/config":
        return handler.send_data(200, {"ok": True, **public_config()})
    return handler.send_data(404, {"ok": False, "message": "接口不存在"})
