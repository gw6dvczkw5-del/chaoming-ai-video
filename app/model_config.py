"""Admin-only model choices. Provider credentials never travel with a project."""
import re

from customer_store import Error

DEFAULTS = {
    'copy_mode': 'legacy', 'copy_model': '', 'copy_key': '', 'copy_base_url': '', 'copy_guide': '',
    'vision_local_model': '', 'promo_vision_follow': False,
    'review_mode': 'standard', 'promo_voice_provider': 'minimax',
}
MODES = ('legacy', 'local_codex', 'dashscope', 'deepseek')
FIELDS = ('copy_model', 'copy_key', 'copy_base_url', 'copy_guide')


def _profile(data, name):
    if name == data['copy_mode']:
        return {field: data[field] for field in FIELDS}
    profile = data.get('saved_copy_profiles', {}).get(name, {})
    return {field: profile.get(field, '') for field in FIELDS}


def public(data):
    import assistant_chat
    profiles = {}
    for mode in MODES:
        profile = _profile(data, mode)
        profile['copy_key_configured'] = bool(profile.pop('copy_key'))
        profiles[mode] = profile
    try:
        status = assistant_chat.operator_text_status(data)
    except (OSError, ValueError, KeyError, TypeError, Error):
        status = {'ready': False, 'active_mode': '', 'active_model': '', 'reason': '请核对本机写作配置。'}
    return {'copy_profiles': profiles, 'copy_mode': data['copy_mode'], 'copy_status': status,
            'local_models': assistant_chat.local_model_ids(), 'vision_models': assistant_chat.local_model_ids(images=True)}


def _local_model(model, *, images=False):
    import assistant_chat
    if not isinstance(model, str) or (model and model not in assistant_chat.local_model_ids(images=images)):
        raise Error('本机没有这个型号或它不支持该任务，请刷新列表后重选。')
    return model


def _patch_copy(data, p):
    import customer_services as services
    current = data['copy_mode']
    mode = p.get('copy_mode', current)
    if mode not in MODES:
        raise Error('请选择已接入的文案服务。')
    if p.get('expected_copy_mode', current) != current:
        raise Error('文案服务已更改，请重新载入后再保存。', 409)
    target = _profile(data, mode)
    profiles = dict(data.get('saved_copy_profiles', {}))
    if p.get('clear_copy_key') is True:
        if mode not in ('dashscope', 'deepseek'):
            raise Error('请指定要移除密钥的云端文案服务。')
        if mode == current:
            # Do not silently reroute potentially private input after revoking a key.
            data['copy_key'] = ''
        else:
            profiles[mode] = {**target, 'copy_key': ''}
            data['saved_copy_profiles'] = profiles
        return
    guide = p.get('copy_guide', target['copy_guide'])
    if not isinstance(guide, str) or len(guide)>300:
        raise Error('文案风格请控制在 300 字内。')
    model = p.get('copy_model', target['copy_model'])
    base = key = ''
    if mode in ('dashscope', 'deepseek'):
        if not isinstance(model, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}', model):
            raise Error('请填写文案服务商的有效模型 ID。')
        if mode == 'dashscope':
            base = services.validate_writer_base(p.get('copy_base_url', target['copy_base_url']))
            if not base:
                raise Error('请填写文案模型对应的百炼兼容接口地址。')
        previous = target['copy_key'] if base == target['copy_base_url'] else ''
        key = services._key(p.get('copy_api_key',''), previous, False)
        if not key:
            raise Error('这个平台或地址还没有文案密钥，请填写后再切换。')
    else:
        if p.get('copy_api_key'):
            raise Error('本机写作不接受云端密钥。')
        model = _local_model(model) if mode == 'local_codex' else ''
    if current != mode:
        profiles[current] = _profile(data, current)
        profiles.pop(mode, None)
    data.update(copy_mode=mode, copy_model=model, copy_key=key, copy_base_url=base,
                copy_guide=guide.strip(), saved_copy_profiles=profiles)


def promo_ready(data, provider):
    import customer_services as services
    from customer_cosyvoice import DEFAULT_VOICE
    profile = services._voice_profile(data, provider)
    if not profile['tts_key'] or profile['tts_rate_fen_per_1000_chars'] is None:
        return False
    if provider == 'minimax':
        return profile['tts_model'] == 'speech-2.8-hd'
    return (profile['tts_model'] == services.COSY_MODEL
            and any(v['id'] == DEFAULT_VOICE for v in profile['tts_voices']))


def patch(data, p):
    if any(k.startswith('copy_') or k=='clear_copy_key' for k in p):
        if 'copy_key' in p:
            raise Error('请使用文案配置表单填写密钥。')
        _patch_copy(data, p)
    if 'vision_local_model' in p:
        data['vision_local_model'] = _local_model(p['vision_local_model'], images=True)
    if 'promo_vision_follow' in p:
        if type(p['promo_vision_follow']) is not bool:
            raise Error('实拍识图开关无效。')
        if p['promo_vision_follow'] and data['writer_mode']=='dashscope' and not (
                data['writer_key'] and data['writer_base_url'] and data['writer_budget_fen'] is not None):
            raise Error('请补齐百炼视觉接口、密钥和单次预算后再用于制作端实拍。')
        data['promo_vision_follow'] = p['promo_vision_follow']
    if 'review_mode' in p:
        if p['review_mode'] not in ('standard','detailed'):
            raise Error('请选择原片质检精度。')
        data['review_mode'] = p['review_mode']
    if 'promo_voice_provider' in p:
        name = p['promo_voice_provider']
        if name not in ('cosyvoice', 'minimax') or not promo_ready(data, name):
            raise Error('该方案尚未就绪，请先在云端旁白中核对模型、密钥、预算和预设音色。')
        data['promo_voice_provider'] = name
    return data
