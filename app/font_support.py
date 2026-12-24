"""Find usable local Chinese fonts without copying system fonts to the project."""
from pathlib import Path
import os
from PIL import ImageFont


def chinese_font(preferred, size):
    system = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    candidates = (
        preferred, os.environ.get('CHAOMING_FONT'), system / 'msyhbd.ttc',
        system / 'msyh.ttc', system / 'simhei.ttf',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
        '/System/Library/Fonts/PingFang.ttc',
    )
    for font in candidates:
        if font and Path(font).is_file():
            try:
                return ImageFont.truetype(str(font), size)
            except OSError:
                continue
    raise ValueError('请安装中文字体，或通过 CHAOMING_FONT 指定有权使用的本机中文字体路径。')
