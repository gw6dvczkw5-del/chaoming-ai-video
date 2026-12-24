"""Prepare phone HEIC photos locally for browser previews and H3 inputs."""
from io import BytesIO
from pathlib import Path

HEIC_EXTENSIONS = {'.heic', '.heif'}
MAX_BYTES = 100 * 1024 * 1024
MAX_PIXELS = 64_000_000
FACE_REFERENCE_MAX_BYTES = 30 * 1024 * 1024


def convert_heic_photo(name, blob):
    if Path(name).suffix.lower() not in HEIC_EXTENSIONS:
        raise ValueError('请选择 HEIC 或 HEIF 照片。')
    if not 0 < len(blob) <= MAX_BYTES:
        raise ValueError('每张照片须在 100 MB 以内。')
    try:
        from pillow_heif import open_heif
    except ImportError as exc:
        raise ValueError('HEIC 照片解码组件尚未安装，请先完成工作台图片组件配置。') from exc
    from PIL import ImageOps
    try:
        source = open_heif(BytesIO(blob), convert_hdr_to_8bit=True)
        width, height = source.size
        if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
            raise ValueError('照片尺寸过大或无效，请选择 6400 万像素以内的照片。')
        image = ImageOps.exif_transpose(source.to_pillow()).convert('RGB')
        output = BytesIO()
        image.save(output, format='JPEG', quality=95, subsampling=0,
                   icc_profile=source.info.get('icc_profile'))
        return Path(name).with_suffix('.jpg').name, output.getvalue(), *image.size
    except (OSError, RuntimeError, SyntaxError) as exc:
        raise ValueError('这张 HEIC 照片无法解码，请重新选择完整的原始照片。') from exc


def save_face_reference(directory, item):
    if item is None:
        return None
    from photo_motion import validate_h3_photo

    name, blob = item
    suffix = Path(name).suffix.lower()
    if suffix not in HEIC_EXTENSIONS | {'.jpg', '.jpeg', '.png', '.webp'}:
        raise ValueError('笑脸参考图请上传 JPG、PNG、WebP 或 HEIC 照片。')
    if not 0 < len(blob) <= FACE_REFERENCE_MAX_BYTES:
        raise ValueError('笑脸参考图须在 30 MB 以内。')
    if suffix in HEIC_EXTENSIONS:
        _, blob, _, _ = convert_heic_photo(name, blob)
        suffix = '.jpg'
    reference = directory / 'face-reference' / ('portrait' + suffix)
    reference.parent.mkdir()
    reference.write_bytes(blob)
    try:
        validate_h3_photo(reference)
    except ValueError as exc:
        raise ValueError('笑脸参考图：' + str(exc)) from exc
    return reference
