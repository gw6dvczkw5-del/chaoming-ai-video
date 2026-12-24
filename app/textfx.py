#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字特效层：把一行字渲染成带透明通道的 PNG 序列。

十种特效全部在本机用 Pillow 逐帧算出来，不依赖任何外部素材包，
所以没有版权问题，也不吃显卡。ffmpeg 只负责把序列叠到画面上。

设计上有两个取舍：
  1. 每个特效都是「逐帧重画整张画布」，而不是靠 ffmpeg 滤镜动画。
     这样弹跳、粒子、破碎这类需要逐字符运动的才做得出来。
  2. 画布尺寸按文字实际大小收紧，只留必要的阴影边距。
     一次渲染几百帧也只有几十兆，叠上去的边缘也更干净。
"""
import math
import os
import random
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
FONT_BOLD = FONT_DIR / "msyhbd.ttc"
FONT_HEI = FONT_DIR / "simhei.ttf"
FONT_KAI = FONT_DIR / "simkai.ttf"
FONT_XING = FONT_DIR / "STXINGKA.TTF"

# 十种特效，id 与参数都会在界面上暴露出来
EFFECTS = {
    "typewriter": {"name": "打字机", "desc": "逐字敲出，末尾带光标"},
    "bounce":     {"name": "弹跳", "desc": "逐字落位，带回弹"},
    "rotate3d":   {"name": "3D 翻转", "desc": "横向压扁后展开"},
    "glitch":     {"name": "故障艺术", "desc": "RGB 错位加切片抖动"},
    "neon":       {"name": "霓虹灯", "desc": "双层辉光，随机闪断"},
    "flame":      {"name": "火焰", "desc": "橙红渐变，火星上浮"},
    "particles":  {"name": "粒子消散", "desc": "停顿后碎成粒子飘散"},
    "handwrite":  {"name": "手写", "desc": "逐行描出，带笔尖"},
    "shatter":    {"name": "文字破碎", "desc": "分块炸开并淡出"},
    "shine":      {"name": "流光", "desc": "高光扫过字面"},
}

DEFAULT_STYLE = {
    "size": 76,
    "color": "#FFFFFF",
    "accent": "#52F0A0",
    "stroke": "#0A0F14",
    "stroke_width": 6,
    "shadow": 1,
    "line_gap": 18,
    "max_width": 950,
    "letter_spacing": 2,
    "bold": True,
}


def log(msg):
    print(f"[textfx] {msg}", flush=True)


def hex2rgb(value):
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if len(v) != 6:
        return (255, 255, 255)
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return (255, 255, 255)


def hex2rgba(value, alpha=255):
    r, g, b = hex2rgb(value)
    return (r, g, b, alpha)


def load_font(size, bold=True, family=""):
    """字体按顺序回退，任何一台机器都不至于没字可用。"""
    fam = (family or "").lower()
    picks = []
    if fam in ("kai", "楷体", "手写"):
        picks = [FONT_KAI, FONT_XING]
    elif fam in ("hei", "黑体"):
        picks = [FONT_HEI, FONT_BOLD]
    else:
        picks = [FONT_BOLD, FONT_HEI] if bold else [FONT_BOLD, FONT_HEI]
    picks = list(picks) + [FONT_BOLD, FONT_HEI]
    for path in picks:
        try:
            if Path(path).exists():
                return ImageFont.truetype(str(path), size)
        except Exception:
            continue
    return ImageFont.load_default()


def _ease_out_cubic(p):
    p = max(0.0, min(1.0, p))
    return 1 - (1 - p) ** 3


def _ease_out_back(p, s=1.9):
    p = max(0.0, min(1.0, p))
    return 1 + (s + 1) * (p - 1) ** 3 + s * (p - 1) ** 2


def wrap_lines(text, font, max_width):
    """按像素宽度断行。中文没有空格可切，只能逐字量。"""
    lines = []
    for raw in re.split(r"[\n\r]+", str(text or "")):
        raw = raw.strip()
        if not raw:
            continue
        buf = ""
        for ch in raw:
            trial = buf + ch
            try:
                w = font.getlength(trial)
            except Exception:
                w = len(trial) * font.size
            if w > max_width and buf:
                lines.append(buf)
                buf = ch
            else:
                buf = trial
        if buf:
            lines.append(buf)
    return lines


class Glyph:
    __slots__ = ("img", "x", "y", "w", "h", "line", "idx")

    def __init__(self, img, x, y, line, idx):
        self.img = img
        self.x = x
        self.y = y
        self.w = img.width
        self.h = img.height
        self.line = line
        self.idx = idx


class TextArt:
    """一次排版，多次出帧。字形的相对位置只算一次。"""

    def __init__(self, text, style=None):
        st = dict(DEFAULT_STYLE)
        st.update(style or {})
        self.style = st
        self.text = str(text or "").strip()
        self.font = load_font(int(st["size"]), bool(st["bold"]), st.get("family", ""))
        self.max_width = int(st["max_width"])
        self.lines = wrap_lines(self.text, self.font, self.max_width)
        self.glyphs = []
        self.base = None
        self._build()

    def _draw_glyph(self, ch):
        pad = int(self.style["stroke_width"]) + 6
        size = self.font.size
        box = int(size * 1.5) + pad * 2
        canvas = Image.new("RGBA", (box, box), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, pad), ch, font=self.font, fill=hex2rgba(self.style["color"]),
                  stroke_width=int(self.style["stroke_width"]),
                  stroke_fill=hex2rgba(self.style["stroke"]))
        bbox = canvas.getbbox()
        if not bbox:
            return Image.new("RGBA", (2, size // 2), (0, 0, 0, 0))
        return canvas.crop(bbox)

    def _build(self):
        if not self.lines:
            return
        gap = int(self.style["line_gap"])
        spacing = int(self.style["letter_spacing"])
        asc, desc = self.font.getmetrics()
        line_h = asc + desc
        width = 0
        for line in self.lines:
            try:
                w = self.font.getlength(line) + spacing * max(0, len(line) - 1)
            except Exception:
                w = len(line) * self.font.size
            width = max(width, int(w))
        width = min(width + 8, self.max_width + 20)
        canvas_w = max(8, width)
        canvas_h = line_h * len(self.lines) + gap * (len(self.lines) - 1)
        self.base = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(self.base)
        idx = 0
        for li, line in enumerate(self.lines):
            try:
                line_w = self.font.getlength(line) + spacing * max(0, len(line) - 1)
            except Exception:
                line_w = len(line) * self.font.size
            x = (canvas_w - line_w) / 2
            y = li * (line_h + gap)
            draw.text((x, y), line, font=self.font, fill=hex2rgba(self.style["color"]),
                      stroke_width=int(self.style["stroke_width"]),
                      stroke_fill=hex2rgba(self.style["stroke"]))
            self.glyphs.append(("__line__", li, x, y, line_w))
            cursor = x
            for ch in line:
                gi = self._draw_glyph(ch)
                try:
                    cw = self.font.getlength(ch)
                except Exception:
                    cw = self.font.size
                self.glyphs.append(Glyph(gi, int(cursor), int(y), li, idx))
                idx += 1
                cursor += cw + spacing
        # 阴影单独一层，逐帧贴在最底下，保证任何特效下面都有落影
        if int(self.style["shadow"]) and self.base.getbbox():
            shadow = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
            alpha = self.base.getchannel("A").point(lambda v: int(v * 0.55))
            solid = Image.new("RGBA", self.base.size, (0, 0, 0, 255))
            solid.putalpha(alpha)
            shadow = solid.filter(ImageFilter.GaussianBlur(6))
            self.shadow = shadow
        else:
            self.shadow = None

    @property
    def width(self):
        return self.base.width if self.base else 0

    @property
    def height(self):
        return self.base.height if self.base else 0

    def _blank(self, pad=60):
        w = self.base.width + pad * 2
        h = self.base.height + pad * 2
        return Image.new("RGBA", (w, h), (0, 0, 0, 0)), pad

    def _with_shadow(self, canvas, base, pad):
        if self.shadow is not None:
            canvas.alpha_composite(self.shadow, (pad + 3, pad + 5))
        canvas.alpha_composite(base, (pad, pad))
        return canvas

    # ---------- 十种特效 ----------

    def f_typewriter(self, i, t, dur):
        canvas, pad = self._blank()
        chars = [g for g in self.glyphs if isinstance(g, Glyph)]
        n = max(1, len(chars))
        type_time = max(0.4, min(dur * 0.55, n * 0.06))
        k = int(round(n * min(1.0, t / type_time)))
        for g in chars[:k]:
            canvas.alpha_composite(g.img, (pad + g.x, pad + g.y))
        if k < n:
            g = chars[k]
            x = pad + g.x - 4
            y = pad + g.y + int(self.font.size * 0.15)
            if int(t * 3) % 2 == 0:
                ImageDraw.Draw(canvas).rectangle(
                    [x, y, x + max(6, int(self.font.size * 0.09)), y + int(self.font.size * 0.82)],
                    fill=hex2rgba(self.style["accent"]))
        return canvas

    def f_bounce(self, i, t, dur):
        canvas, pad = self._blank()
        chars = [g for g in self.glyphs if isinstance(g, Glyph)]
        step = 0.045
        for idx, g in enumerate(chars):
            local = t - idx * step
            if local <= 0:
                continue
            p = min(1.0, local / 0.55)
            dy = -int(80 * (1 - _ease_out_back(p)))
            a = min(1.0, local / 0.16)
            im = g.img if a >= 1 else _with_alpha(g.img, a)
            canvas.alpha_composite(im, (pad + g.x, pad + g.y + dy))
        return canvas

    def f_rotate3d(self, i, t, dur):
        canvas, pad = self._blank()
        p = min(1.0, t / 0.5)
        sx = max(0.02, abs(math.cos((1 - p) * math.pi / 2)))
        sy = 0.9 + 0.1 * p
        w = max(2, int(self.base.width * sx))
        h = max(2, int(self.base.height * sy))
        img = self.base.resize((w, h), Image.LANCZOS)
        x = pad + (self.base.width - w) // 2
        y = pad + (self.base.height - h) // 2
        if self.shadow is not None:
            canvas.alpha_composite(self.shadow.resize((max(2, int(self.shadow.width * sx)), h), Image.BILINEAR),
                                   (x + 3, y + 5))
        canvas.alpha_composite(img, (x, y))
        return canvas

    def f_glitch(self, i, t, dur):
        rnd = random.Random(i * 7919)
        canvas, pad = self._blank()
        amp = 1.0 if t < 0.6 else (0.35 if t < 1.4 else 0.16)
        red = _tint(self.base, (255, 60, 60), 0.55)
        cyan = _tint(self.base, (60, 220, 255), 0.55)
        canvas.alpha_composite(red, (pad + int(rnd.uniform(-14, 14) * amp), pad + int(rnd.uniform(-3, 3))))
        canvas.alpha_composite(cyan, (pad + int(rnd.uniform(-14, 14) * amp), pad + int(rnd.uniform(-3, 3))))
        base = self.base.copy()
        slices = 7
        sh = max(1, base.height // slices)
        for s in range(slices):
            top = s * sh
            bottom = min(base.height, top + sh)
            if rnd.random() < 0.45 * amp:
                dx = int(rnd.uniform(-30, 30) * amp)
                piece = base.crop((0, top, base.width, bottom))
                base.paste(piece, (dx, top))
        canvas.alpha_composite(base, (pad, pad))
        if t < 0.35 and rnd.random() < 0.5:
            band_y = pad + int(rnd.uniform(0, max(1, base.height - 4)))
            ImageDraw.Draw(canvas).rectangle(
                [0, band_y, canvas.width, band_y + 3], fill=(255, 255, 255, 60))
        return canvas

    def f_neon(self, i, t, dur):
        rnd = random.Random(i // 3 * 131)
        canvas, pad = self._blank()
        accent = hex2rgb(self.style["accent"])
        flicker = 1.0
        if rnd.random() < 0.12:
            flicker = rnd.uniform(0.35, 0.7)
        core = _tint(self.base, accent, 0.92)
        for blur, boost in ((26, 1.0), (14, 0.85), (6, 0.6)):
            glow = _tint(self.base.filter(ImageFilter.GaussianBlur(blur)), accent, boost)
            glow = _with_alpha(glow, flicker)
            canvas.alpha_composite(glow, (pad, pad))
        canvas.alpha_composite(_with_alpha(_tint(self.base, (255, 255, 255), 0.9), max(0.6, flicker)),
                               (pad, pad))
        canvas.alpha_composite(_with_alpha(core, max(0.5, flicker) * 0.35), (pad, pad))
        return canvas

    def f_flame(self, i, t, dur):
        canvas, pad = self._blank()
        top = (255, 236, 140)
        bottom = (255, 70, 20)
        grad = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for y in range(self.base.height):
            k = y / max(1, self.base.height - 1)
            col = tuple(int(top[c] + (bottom[c] - top[c]) * k) for c in range(3))
            gd.line([(0, y), (self.base.width, y)], fill=col + (255,))
        grad.putalpha(self.base.getchannel("A"))
        jitter = int(math.sin(t * 22) * 2)
        if self.shadow is not None:
            canvas.alpha_composite(self.shadow, (pad + 2, pad + 6))
        canvas.alpha_composite(grad, (pad, pad + jitter))
        rnd = random.Random(i * 37)
        embers = int(12 + 10 * math.sin(t))
        for _ in range(max(6, embers)):
            ex = pad + rnd.uniform(0, self.base.width)
            ey = pad + self.base.height * rnd.uniform(0.1, 1.0) - (t * 120 * rnd.uniform(0.3, 1.0)) % (self.base.height + 40)
            r = rnd.uniform(1.2, 3.4)
            a = int(rnd.uniform(70, 190))
            ImageDraw.Draw(canvas).ellipse([ex - r, ey - r, ex + r, ey + r],
                                           fill=(255, int(rnd.uniform(140, 220)), 60, a))
        return canvas

    def f_particles(self, i, t, dur):
        canvas, pad = self._blank()
        chars = [g for g in self.glyphs if isinstance(g, Glyph)]
        hold = max(1.2, dur * 0.45)
        if t < hold:
            for g in chars:
                canvas.alpha_composite(g.img, (pad + g.x, pad + g.y))
            return canvas
        p = min(1.0, (t - hold) / max(0.6, dur - hold))
        e = _ease_out_cubic(p)
        for idx, g in enumerate(chars):
            rnd = random.Random(idx * 977)
            ang = rnd.uniform(-math.pi, math.pi)
            dist = rnd.uniform(60, 260) * e
            dx = math.cos(ang) * dist
            dy = math.sin(ang) * dist - 40 * e
            a = max(0.0, 1 - e * 1.15)
            if a <= 0.02:
                continue
            im = _with_alpha(g.img, a)
            canvas.alpha_composite(im, (pad + g.x + int(dx), pad + g.y + int(dy)))
        return canvas

    def f_handwrite(self, i, t, dur):
        canvas, pad = self._blank()
        chars = [g for g in self.glyphs if isinstance(g, Glyph)]
        per_line = {}
        for g in chars:
            per_line.setdefault(g.line, []).append(g)
        lines = sorted(per_line)
        if not lines:
            return canvas
        span = max(1.0, dur * 0.62)
        each = span / len(lines)
        for order, li in enumerate(lines):
            local = t - order * each
            if local <= 0:
                continue
            group = per_line[li]
            width = max(g.x + g.w for g in group) - min(g.x for g in group)
            p = min(1.0, local / each * 1.35)
            cut = min(g.x for g in group) + width * p
            for g in group:
                if g.x + 6 < cut:
                    canvas.alpha_composite(g.img, (pad + g.x, pad + g.y))
                elif g.x < cut:
                    part = g.img.crop((0, 0, max(1, int(g.w * (cut - g.x) / max(1, g.w))), g.h))
                    canvas.alpha_composite(part, (pad + g.x, pad + g.y))
            if p < 0.999:
                py = pad + group[0].y + group[0].h * 0.55
                ImageDraw.Draw(canvas).ellipse([cut - 5, py - 5, cut + 5, py + 5],
                                               fill=hex2rgba(self.style["accent"]))
        return canvas

    def f_shatter(self, i, t, dur):
        canvas, pad = self._blank()
        start = max(0.8, dur * 0.3)
        if t < start:
            if self.shadow is not None:
                canvas.alpha_composite(self.shadow, (pad + 3, pad + 5))
            canvas.alpha_composite(self.base, (pad, pad))
            return canvas
        p = min(1.0, (t - start) / max(0.5, dur - start))
        e = _ease_out_cubic(p)
        strips = 9
        sw = max(1, self.base.width // strips)
        for s in range(strips):
            left = s * sw
            right = min(self.base.width, left + sw + 1)
            piece = self.base.crop((left, 0, right, self.base.height))
            rnd = random.Random(s * 61)
            dx = (s - strips / 2) * 22 * e + rnd.uniform(-18, 18) * e
            dy = rnd.uniform(-40, 60) * e
            rot = rnd.uniform(-24, 24) * e * (s % 2 * 2 - 1)
            piece = piece.rotate(rot, resample=Image.BICUBIC, expand=True)
            piece = _with_alpha(piece, max(0.0, 1 - e))
            canvas.alpha_composite(piece, (pad + left + int(dx), pad + int(dy)))
        return canvas

    def f_shine(self, i, t, dur):
        canvas, pad = self._blank()
        if self.shadow is not None:
            canvas.alpha_composite(self.shadow, (pad + 3, pad + 5))
        canvas.alpha_composite(self.base, (pad, pad))
        band_w = max(90, int(self.base.width * 0.22))
        cycle = max(1.6, dur * 0.7)
        travel = (self.base.width + band_w * 2)
        x = -band_w + travel * ((t % cycle) / cycle)
        band = Image.new("RGBA", self.base.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(band)
        for dx in range(band_w):
            k = dx / band_w
            a = int(210 * math.sin(math.pi * k))
            bd.line([(x + dx, 0), (x + dx, self.base.height)], fill=(255, 255, 255, a))
        band.putalpha(ImageChops.multiply(band.getchannel("A"), self.base.getchannel("A")))
        canvas.alpha_composite(band, (pad, pad))
        return canvas

    def frame(self, effect, i, t, dur):
        fn = getattr(self, "f_" + effect, None)
        if fn is None:
            fn = self.f_typewriter
        return fn(i, t, dur)


def _with_alpha(img, factor):
    if factor >= 0.999:
        return img
    out = img.copy()
    out.putalpha(_mul_alpha(img.getchannel("A"), factor))
    return out


def _mul_alpha(channel, factor):
    if isinstance(factor, int):
        f = factor
        return channel.point(lambda v: int(v * f / 255))
    scale = max(0.0, min(1.0, float(factor)))
    return channel.point(lambda v: int(v * scale))


def _tint(img, color, amount=0.8):
    """把文字染成某个颜色，保留原透明度与笔画形状。"""
    rgb = Image.new("RGBA", img.size, tuple(color) + (255,))
    rgb.putalpha(img.getchannel("A"))
    if amount >= 0.999:
        return rgb
    out = Image.blend(img, rgb, amount)
    out.putalpha(img.getchannel("A"))
    return out


def render_sequence(effect, text, outdir, duration=5.0, fps=20, style=None):
    """把文字渲染成 PNG 序列，返回序列信息。

    outdir 必须是空目录，帧文件名 frame_0001.png 起。
    """
    art = TextArt(text, style)
    if not art.lines or art.base is None:
        return {"ok": False, "message": "没有可渲染的文字"}
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    duration = max(0.4, float(duration))
    fps = max(6, min(30, int(fps)))
    total = max(2, int(round(duration * fps)))
    pad = 60
    for i in range(total):
        t = i / fps
        img = art.frame(effect, i, t, duration)
        img.save(outdir / f"frame_{i + 1:04d}.png")
    return {
        "ok": True,
        "effect": effect,
        "frames": total,
        "fps": fps,
        "width": art.width + pad * 2,
        "height": art.height + pad * 2,
        "content_height": art.height,
        "pad": pad,
        "duration": round(duration, 2),
    }


def list_effects():
    return [{"id": k, "name": v["name"], "desc": v["desc"]} for k, v in EFFECTS.items()]
