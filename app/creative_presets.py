from functools import lru_cache
import json
from pathlib import Path

CATALOG = Path(__file__).with_name('static') / 'creative-presets.json'


@lru_cache(maxsize=1)
def catalog():
    return json.loads(CATALOG.read_text(encoding='utf-8-sig'))


def validate(value):
    if value == 'reference-video':
        return value
    if not isinstance(value, str) or (value and not any(item['id'] == value for item in catalog()['presets'])):
        raise ValueError('请选择工作台中的创作模板。')
    return value


def field_labels(template):
    """Only expose labels from this preset. Examples never become business facts."""
    validate(template)
    if not template or template == 'reference-video':
        return {}
    preset = next(item for item in catalog()['presets'] if item['id'] == template)
    return {item['key']: item['label'] for item in preset['guide'].get('fields', [])}


def template_fields(template, values):
    labels = field_labels(template)
    if not isinstance(values, dict) or values.keys() - labels.keys():
        raise ValueError('补充资料与所选模板不符，请重新选择模板。')
    clean = {}
    for key, label in labels.items():
        value = values.get(key, '')
        if not isinstance(value, str) or '\x00' in value:
            raise ValueError(f'请检查「{label}」的内容。')
        value = value.strip()
        try:
            length = len(value.encode('utf-16-le')) // 2
        except UnicodeError:
            raise ValueError(f'「{label}」有无效文字，请重新填写。') from None
        if length > 160:
            raise ValueError(f'「{label}」请控制在 160 字以内。')
        if value:
            clean[key] = value
    return clean


def recipe(keys):
    if keys is None:
        return []
    data = catalog()
    if not isinstance(keys, list) or any(
            not isinstance(key, str) or key not in data['roles'] for key in keys):
        raise ValueError('请使用已有的镜头类型。')
    return keys


def brief(value, keys=None):
    if not value:
        return None
    data = catalog()
    if value == 'reference-video':
        roles = [data['roles'][key]['label'] for key in recipe(keys)]
        return {'name': '参考视频', 'purpose': '按参考片的节奏，用本店实拍讲清楚这条内容。',
                'suggested_roles': roles or ['本店实拍']}
    item = next(preset for preset in data['presets'] if preset['id'] == validate(value))
    guide = item.get('guide') or {}
    return {
        'name': item['name'],
        'purpose': item['summary'],
        'topic': guide.get('title',item['name']),
        'opening_example': guide.get('opening',''),
        'optional_steps': guide.get('steps',[]) if not keys else [data['roles'][k]['label'] for k in recipe(keys)],
        'suggested_roles': [data['roles'][key]['label'] for key in recipe(keys) or item['shots']],
    }
