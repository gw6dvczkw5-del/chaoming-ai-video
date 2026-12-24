"""Burn the shop director's two-line opener, dialogue and closing name into a portrait cut."""
import math
from pathlib import Path
from font_support import chinese_font
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import creator
from customer_store import Error

FONTS = Path(__file__).resolve().parent / 'fonts'
SERIF = 'SourceHanSerifCN-Heavy.otf'
SANS = 'SourceHanSansCN-Bold.otf'
GOLD = '#ffe3a7'
WHITE = '#fffefa'


def _write(layer, text, y, face, size, width, color, stroke):
    """Measure ink bounds, including the stroke. Work on a 1080-wide transparent strip."""
    text = ' '.join(str(text).split())
    if not text:
        return 0
    while True:
        font = chinese_font(str(FONTS / face), size)
        x0, y0, x1, y1 = font.getbbox(text, stroke_width=stroke)
        if x1 - x0 <= width:
            break
        size = min(size - 1, int(size * width / (x1 - x0)))
        if size < 20:
            raise Error('文字过长，请缩短标题或门店名称。')
    xy = (round((1080 - x1 - x0) / 2), round(y - (y1 + y0) / 2))
    ImageDraw.Draw(layer).text(xy, text, font=font, fill=color, stroke_width=stroke,
                               stroke_fill=(19, 15, 12, 200))
    return x1 - x0


def _shadow(layer, blur=5):
    shadow = Image.new('RGBA', layer.size, (6, 4, 2, 0))
    mask = layer.getchannel('A').filter(ImageFilter.GaussianBlur(blur))
    shadow.putalpha(mask.transform(mask.size, Image.Transform.AFFINE, (1, 0, 0, 0, 1, -4)))
    return Image.alpha_composite(shadow, layer)


def _banner(title, subtitle=''):
    # A feathered wash protects white lettering against sky without adding an opaque panel.
    shade = Image.new('RGBA', (1080, 560), (16, 10, 5, 0))
    # Pillow's radial gradient reaches ~179 at the middle of an edge. Fade to
    # fully transparent before that point to avoid a seam across bright skies.
    radial = Image.radial_gradient('L').resize(shade.size)
    shade.putalpha(radial.point(lambda i: 75 * (1 + math.cos(math.pi * min(i, 176) / 176))))
    layer = Image.new('RGBA', shade.size)
    if subtitle:
        _write(layer, title, 225, SERIF, 113, 900, WHITE, 2)
        width = _write(layer, subtitle, 355, SANS, 55, 750, GOLD, 1)
    else:
        width = _write(layer, title, 280, SERIF, 57, 750, GOLD, 1)
    draw = ImageDraw.Draw(layer)
    y = 355 if subtitle else 280
    for sign in (-1, 1):
        x = 540 + sign * (width // 2 + 26)
        draw.line((x, y, x + sign * 61, y), fill=GOLD, width=2)
        draw.polygon([(x, y - 5), (x + 5, y), (x, y + 5), (x - 5, y)], fill=GOLD)
    return Image.alpha_composite(shade, _shadow(layer, 8))


def _split(text, limit):
    # Divide evenly near punctuation, keeping commas and sentence endings with the preceding text.
    parts = []
    stops = '，。？！、；：,.!?;:》」）”'
    while len(text) > limit:
        rows = math.ceil(len(text) / limit)
        target = round(len(text) / rows)
        # A comma near the start must not leave a third, clipped line.
        minimum = len(text) - (rows - 1) * limit
        options = range(max(minimum, target - 3), min(target + 3, limit) + 1)
        cut = min(options, key=lambda n: (text[n] in stops, text[n-1] not in stops, abs(n - target)))
        parts.append(text[:cut])
        text = text[cut:]
    return parts + [text]


def _captions(work, cues):
    # FFconcat carries sparse presentation timestamps. A transparent frame explicitly
    # clears every pause, and text never enters a command, filename or ASS override.
    blank = Image.new('RGBA', (1080, 202))
    blank.save(work / 'clear.png')
    entries = ['ffconcat version 1.0']
    def add(filename, milliseconds):
        if milliseconds > 0:
            entries.extend([f"file '{filename}'", 'option framerate 1000',
                            f'duration {milliseconds / 1000:.3f}'])

    cursor = 0
    for cue in cues:
        text = ' '.join(cue['text'].split())
        if not text:
            continue
        start, end = (round(cue[k] * 1000) for k in ('start', 'end'))
        if start < cursor or end <= start:
            raise Error('字幕时间重叠或时长无效，请检查旁白。')
        add('clear.png', start - cursor)
        cursor = start
        count = 0
        for part in _split(text, 28):
            count += len(part)
            stop = start + round((end - start) * count / len(text))
            layer = blank.copy()
            rows = _split(part, 15)
            for i, row in enumerate(rows):
                _write(layer, row, 101 + (2*i-len(rows)+1)*36, SANS, 61, 868, WHITE, 4)
            name = f'cue{cursor}.png'
            _shadow(layer).save(work / name)
            add(name, stop - cursor)
            cursor = stop
    add('clear.png', 1)
    (work / 'cues.ffconcat').write_text('\n'.join(entries) + '\n', encoding='ascii')


def finish(srv, raw, destination, directory, plan, cues, shop, seconds):
    raw, destination = Path(raw).resolve(), Path(destination).resolve()
    if raw == destination or destination.exists():
        raise Error('请为包装成片选择新的文件名。')
    source = creator.probe(srv, raw)
    width, height = source['display_width'], source['display_height']
    if width < 2 or abs(width*16 - height*9) > 16 or not source['has_audio']:
        raise Error('请使用带声音的 9:16 竖屏原片。')
    seconds = min(float(seconds), source['video_duration'] or source['duration'])
    opening = min(3., seconds * .75)
    closing = min(2.5, seconds - opening)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory, prefix='finish-') as temp:
        work = Path(temp)
        _banner(plan['title'], plan['subtitle']).save(work / 'opening.png')
        _banner(shop).save(work / 'closing.png')
        _captions(work, cues)
        scale = f'scale={width}:-2:flags=lanczos,format=rgba'
        graph = (
            f'[1:v]{scale},fade=t=out:st={max(0,opening-.26):.3f}:d=0.26:alpha=1[title];'
            f'[2:v]{scale},fade=t=in:st=0:d=0.25:alpha=1,setpts=PTS+{seconds-closing:.3f}/TB[name];'
            f'[3:v]{scale}[words];'
            '[0:v][title]overlay=0:0:eof_action=pass[first];'
            '[first][name]overlay=0:0:eof_action=pass[last];'
            '[last][words]overlay=0:(H-h)*0.81[out]'
        )
        command = [srv.FFMPEG, '-nostdin', '-v', 'error', '-n', '-i', str(raw),
                   '-loop', '1', '-t', f'{opening:.3f}', '-i', 'opening.png',
                   '-loop', '1', '-t', f'{closing:.3f}', '-i', 'closing.png',
                   '-f', 'concat', '-safe', '0', '-i', 'cues.ffconcat',
                   '-filter_complex', graph, '-map', '[out]', '-map', '0:a:0',
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p',
                   '-c:a', 'copy', '-movflags', '+faststart', str(destination)]
        import promo_encoder
        result = promo_encoder.run_finish(command, cwd=work, capture_output=True, timeout=max(180, seconds * 12),
                                          width=width, height=height, seconds=seconds)
        if result.returncode or not destination.is_file():
            raise Error('包装成片导出失败，原片仍可保留。', 502)
