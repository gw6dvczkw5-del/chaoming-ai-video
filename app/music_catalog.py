"""Shared presets and the local operator's imported music."""
import json
import os
import re
from pathlib import Path


FOLDER = Path(__file__).resolve().parent / 'static' / 'merchant-music'
URL_PREFIX = '/static/merchant-music/'
OPERATOR_URL_PREFIX = '/api/creator/music-assets/'
CUSTOMER_URL_PREFIX = '/api/customer/music-assets/'
TRACK_ID = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def operator_folder():
    root = Path(os.environ.get('MERCHANT_APP_DATA', str(FOLDER.parent.parent)))
    return root / 'uploads' / 'operator-music'


def customer_folder():
    # The isolated render worker switches MERCHANT_APP_DATA to a private job directory.
    return Path(os.environ.get('MERCHANT_CUSTOMER_MUSIC_DIR') or operator_folder())


def read_catalog(folder, preview_prefix, seen, *, shared_imports=False):
    manifest = json.loads((folder / 'catalog.json').read_text(encoding='utf-8-sig'))
    tracks = []
    for row in manifest['tracks']:
        if shared_imports and row.get('customer_shared') is not True:
            continue
        key = row['id']
        if not TRACK_ID.fullmatch(key) or row['file'] != key + '.mp3' or key in seen:
            raise ValueError('Invalid music catalog entry')
        if shared_imports:
            audio = folder / row['file']
            if not audio.is_file() or audio.is_symlink():
                continue
        seen.add(key)
        tracks.append({
            'id': key, 'name': row['name'], 'scene': row['scene'],
            'duration': row['duration'], 'preview_url': preview_prefix + row['file'],
        })
    return {'ok': True, 'version': manifest['version'], 'tracks': tracks}


def list_presets(*, include_operator=False):
    try:
        seen = set()
        shared = read_catalog(FOLDER, URL_PREFIX, seen)
        if include_operator and (operator_folder() / 'catalog.json').is_file():
            operator = read_catalog(operator_folder(), OPERATOR_URL_PREFIX, seen)
            return {**operator, 'tracks': operator['tracks'] + shared['tracks']}
        return shared
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError('内置配乐库未能加载，请刷新后重试。') from exc


def customer_presets():
    """Include only explicitly shared imports. No source filenames or creator-only URLs."""
    shared = list_presets()
    folder = customer_folder()
    if not (folder / 'catalog.json').is_file():
        return shared
    try:
        customer = read_catalog(folder, CUSTOMER_URL_PREFIX, {t['id'] for t in shared['tracks']},
                                shared_imports=True)
    except (KeyError, OSError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError('客户配乐库暂时不可用，请联系制作方。') from exc
    return {**customer, 'tracks': customer['tracks'] + shared['tracks']}


def resolve_customer_preset(preset):
    return _resolve(preset, customer_presets())


def resolve_preset(preset, *, public_only=False):
    return _resolve(preset, list_presets(include_operator=not public_only))


def _resolve(preset, catalog):
    if not isinstance(preset, str) or not TRACK_ID.fullmatch(preset):
        raise ValueError('请选择列表中的内置配乐。')
    tracks = catalog['tracks']
    selected = next((track for track in tracks if track['id'] == preset), None)
    if selected is None:
        raise ValueError('这首内置配乐不在曲库中，请重新选择。')
    return catalog_audio(selected)


def catalog_audio(selected):
    """Use only a track from the server's validated catalog, never a request row."""
    folder = operator_folder() if selected['preview_url'].startswith(OPERATOR_URL_PREFIX) else FOLDER
    if selected['preview_url'].startswith(CUSTOMER_URL_PREFIX):
        folder = customer_folder()
    audio = folder / (selected['id'] + '.mp3')
    if not audio.is_file():
        raise ValueError('这首内置配乐文件缺失，请选择其他曲目。')
    return audio
