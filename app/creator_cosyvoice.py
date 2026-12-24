"""Beijing CosyVoice narration for the operator's merchant promo workflow."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import uuid

import avatar_library
import customer_avatar
import customer_cosyvoice as cosy
import customer_services as services
from customer_store import Error, dump, protect


CLONE_DELIVERY = {
    'conversation': '像和面前的人聊天。铺垫轻快带过，重点稍放慢，转折前短停，问句带点好奇，句尾自然收住。',
    'bright': '用本人声线说普通话，像在招呼眼前的客人。含笑开场，讲到味道或体验时稍慢重读，结尾停半拍轻声邀请。',
    'steady': '用本人声线说普通话，像面对面给客人介绍。语气沉稳亲切，重点轻轻放慢，句尾自然收住。',
}
ORIGINAL_VOICE_MAP = 'operator-original-voice-profiles.json'


def parameters(raw):
    text = raw.get('text')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000:
        raise Error('请填写 1～8000 字的新台词。')
    selected = [field for field in ('voice_id', 'voice_profile_id') if raw.get(field)]
    if raw.get('api_key') or len(selected) != 1 or not isinstance(raw[selected[0]], str):
        raise Error('请选择一个后台配置的百炼预设或制作方已授权的本人音色。')
    try:
        speed = float(raw.get('speed', 1))
    except (ValueError, TypeError):
        raise Error('百炼语速范围为 0.5～2。') from None
    if isinstance(raw.get('speed'), bool) or not math.isfinite(speed) or not .5 <= speed <= 2:
        raise Error('百炼语速范围为 0.5～2。')
    payload = {'provider': 'cosyvoice', selected[0]: raw[selected[0]],
               'text': text.strip(), 'speed': speed}
    style = raw.get('style', 'natural')
    if style != 'natural':
        if not isinstance(style, str) or style not in CLONE_DELIVERY or selected[0] != 'voice_profile_id':
            raise Error('请选择本人音色支持的说话方式。')
        payload['style'] = style
    return payload


def configured_profile(store):
    return services._voice_profile(services.settings(store), 'cosyvoice') | {'tts_provider': 'cosyvoice'}


def original_voice_profiles(store):
    from natural_voice import CLOUD_SPEAKERS, MATRIX_VOICES, SPEAKERS

    try:
        configured = json.loads((store.root / ORIGINAL_VOICE_MAP).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    if not isinstance(configured, dict):
        return {}

    originals = (SPEAKERS.keys() - CLOUD_SPEAKERS) | MATRIX_VOICES.keys()
    profiles = {}
    duplicates = set()
    for original_id, mapping in configured.items():
        if original_id not in originals or not isinstance(mapping, dict):
            continue
        profile_id = mapping.get('profile_id')
        source_hash = mapping.get('source_sha256')
        if (not isinstance(profile_id, str) or not re.fullmatch(r'[a-f0-9]{32}', profile_id)
                or not isinstance(source_hash, str) or not re.fullmatch(r'[a-f0-9]{64}', source_hash)):
            continue
        if original_id in MATRIX_VOICES and source_hash != MATRIX_VOICES[original_id]['sha256']:
            continue
        if profile_id in profiles:
            duplicates.add(profile_id)
        profiles[profile_id] = (original_id, source_hash)
    return {profile_id: binding for profile_id, binding in profiles.items() if profile_id not in duplicates}


def original_voice_id(store, db, entry, binding):
    if binding is None or not entry.get('sample_id') or not entry.get('voice_reference'):
        return None
    voice_id, source_hash = binding
    try:
        sample = avatar_library.get_entry(store, avatar_library.OPERATOR, entry['sample_id'], include_removed=True, db=db)
    except Error:
        return None
    if (sample['kind'] == 'voice_sample' and sample.get('original_hash') == source_hash
            and sample.get('source_hash') == entry.get('sample_hash')):
        return voice_id
    return None


def catalog(srv):
    import creator_minimax

    store = avatar_library.operator_store(srv)
    # Both providers and the new-project preference must reflect one settings snapshot.
    settings = services.settings(store)
    minimax_catalog = creator_minimax.catalog(srv, store, settings=settings)
    config = services._voice_profile(settings, 'cosyvoice') | {'tts_provider': 'cosyvoice'}
    if settings.get('promo_voice_provider', 'minimax') == 'cosyvoice':
        # Keep the requested ID even if its preset or credentials are later removed.
        # An unavailable preset must never select the other provider or a private clone.
        minimax_catalog['default_voice_key'] = 'bailian-' + cosy.DEFAULT_VOICE
    if not config.get('tts_key') or config['tts_model'] != cosy.MODEL or config.get('tts_rate_fen_per_1000_chars') is None:
        return {'ok': True, 'cosyvoice_presets': [], 'voices': [], **minimax_catalog}
    credential = customer_avatar.key_fingerprint(config)
    originals = original_voice_profiles(store)
    voices = []
    with store.connect() as db:
        rows = db.execute("SELECT id FROM avatar_library WHERE owner=? AND kind='voice_clone' AND status='active' "
                          "AND json_extract(body,'$.provider')='cosyvoice' ORDER BY updated DESC", (avatar_library.OPERATOR,))
        for row in rows:
            entry = avatar_library.get_entry(store, avatar_library.OPERATOR, row['id'], db=db)
            if customer_avatar.usable_voice(entry, config, credential):
                public = avatar_library.public(entry)
                voice = {key: public[key] for key in ('id','kind','name','status','provider','provider_model',
                                                      'duration','activated_at','activation_status','media_url')}
                original_id = original_voice_id(store, db, entry, originals.get(entry['id']))
                if original_id:
                    voice['original_voice_id'] = original_id
                voices.append(voice)
    return {'ok': True, 'cosyvoice_presets': [{'id': v['id'], 'name': v['name']} for v in config['tts_voices']],
            'voices': voices, **minimax_catalog}


def handle(srv, handler, raw):
    import taskqueue
    if handler.command == 'GET':
        return handler.send_data(200, catalog(srv))
    if handler.command == 'POST' and isinstance(raw, dict) and raw.get('provider') == 'minimax':
        import creator_minimax
        return creator_minimax.handle(srv, handler, raw)
    if handler.command != 'POST' or not isinstance(raw, dict) or raw.get('provider') != 'cosyvoice':
        raise Error('门店宣传片旁白请求无效。')
    action = raw.get('action')
    if action in ('quote_clone', 'clone'):
        import creator_cosyvoice_clone
        return creator_cosyvoice_clone.handle(srv, handler, raw)
    if action not in ('quote_tts', 'tts'):
        raise Error('请选择预估费用或生成门店旁白。')
    payload = parameters(raw)
    estimate = quote(srv, payload)
    if action == 'quote_tts':
        return handler.send_data(200, estimate)
    if raw.get('quote_revision') != estimate['quote_revision']:
        raise Error('请先查看并确认当前音色和台词的配音预算。', 409)
    payload['quote_revision'] = estimate['quote_revision']
    job = taskqueue.submit(srv, 'promo-cosy-tts', payload, run_job, title='门店宣传片 · 百炼旁白')
    return handler.send_data(200, {'ok': True, **job})


def run_job(srv, job, payload):
    if not payload.get('quote_revision'):
        raise Error('请从门店宣传片重新确认本次配音预算。', 409)
    return generate(srv, payload)


def resolve(srv, payload):
    store = avatar_library.operator_store(srv)
    config = configured_profile(store)
    if config['tts_model'] != cosy.MODEL or not config.get('tts_key'):
        raise Error('请在客户管理的云端旁白中配置北京百炼 CosyVoice v3 Flash。', 409)
    credential = customer_avatar.key_fingerprint(config)
    if 'voice_profile_id' in payload:
        entry = avatar_library.get_entry(store, avatar_library.OPERATOR, payload['voice_profile_id'])
        if entry['kind'] != 'voice_clone' or not customer_avatar.usable_voice(entry, config, credential):
            raise Error('该音色尚未启用或不属于当前百炼配置，请核对所选音色和工作空间。', 409)
        voice = protect(entry['voice_reference'], decrypt=True) if entry.get('voice_reference') else entry.get('voice_id')
        if not isinstance(voice, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,255}', voice):
            raise Error('本人音色记录缺失，请检查制作方音色库。', 409)
        settings = entry.get('voice_settings') or {}
        if 'style' in payload:
            settings = {**settings, 'instruction': CLONE_DELIVERY[payload['style']]}
        name = entry['name']
    else:
        voice = payload['voice_id']
        names = {entry['id']: entry['name'] for entry in config['tts_voices']}
        if voice not in names:
            raise Error('该百炼预设未在客户管理的云端旁白中配置，请重新选择。', 409)
        name = names[voice]
        settings = {}
    if config.get('tts_rate_fen_per_1000_chars') is None:
        raise Error('请先在客户管理中填写百炼旁白的供应商预算单价。', 409)
    budget = services.speech_budget_fen(config, payload['text'])
    digest = hashlib.sha256(dump({'kind': 'operator-cosyvoice-v1', 'input': payload, 'settings': settings,
                                  'model': cosy.MODEL, 'account': credential}).encode()).hexdigest()
    output = Path(srv.RESULTS) / ('natural-' + digest + '.wav')
    receipt = store.root / 'operator-speech-receipts' / (digest + '.ref')
    return name, config, voice, settings, budget, output, receipt


def quote_revision(output, budget, amount):
    return hashlib.sha256(f'{output.stem}:{budget}:{amount}'.encode()).hexdigest()


def quote(srv, payload):
    *_, budget, output, receipt = resolve(srv, payload)
    retained = output.is_file() or (receipt.is_file() and bool(receipt.read_text(encoding='ascii')))
    if receipt.is_file() and not retained:
        raise Error('这段台词已提交，结果尚未确认。请先查看原任务及百炼记录。', 409)
    amount = 0 if retained else budget
    return {'ok': True, 'provider': 'cosyvoice', 'amount_fen': amount, 'reused': retained,
            'quote_revision': quote_revision(output, budget, amount)}


def generate(srv, payload):
    import creator
    expected_revision = payload.get('quote_revision')
    payload = parameters(payload)
    name, config, voice, settings, budget, output, receipt = resolve(srv, payload)
    free_revision = quote_revision(output, budget, 0)
    paid_revision = quote_revision(output, budget, budget)
    if expected_revision and expected_revision not in {free_revision, paid_revision}:
        raise Error('百炼服务配置或报价已变化，请重新查看预算。', 409)
    output.parent.mkdir(parents=True, exist_ok=True)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    if not output.is_file():
        if receipt.is_file():
            reference = receipt.read_text(encoding='ascii')
            if not reference:
                raise Error('相同台词已提交，结果待核对。请查看原任务及百炼记录，避免重复计费。', 409)
            cosy.download_result(protect(reference, decrypt=True), output)
        else:
            if budget and expected_revision == free_revision:
                raise Error('已报价复用的音频和下载凭证已失效，请重新查看合成预算。', 409)
            claimed = False
            def mark_submitted():
                nonlocal claimed
                try:
                    with receipt.open('x', encoding='ascii'):
                        claimed = True
                except FileExistsError:
                    raise Error('相同台词已在处理中，请查看原任务。', 409) from None

            def save_result(url):
                temporary = receipt.with_suffix('.' + uuid.uuid4().hex + '.tmp')
                try:
                    temporary.write_text(protect(url), encoding='ascii')
                    os.replace(temporary, receipt)
                finally:
                    temporary.unlink(missing_ok=True)

            try:
                cosy.synthesize(protect(config['tts_key'], decrypt=True), voice, payload['text'], output, mark_submitted,
                                speed=payload['speed'], workspace_id=config.get('cosy_workspace_id', ''),
                                instruction=settings.get('instruction', ''), language_hints=settings.get('language_hints'),
                                pronunciation=settings.get('pronunciation'), persist_result=save_result)
            except cosy.RequestDenied:
                # A known 401/403/429 refusal can be retried after the account is fixed.
                # Timeouts and unknown upstream responses keep the submission reservation.
                if claimed:
                    receipt.unlink(missing_ok=True)
                raise
    duration = creator.probe(srv, output)['duration']
    return {'ok': True, 'url': creator.ref(srv, output), 'duration': duration, 'voice_name': name,
            'engine': '阿里云百炼 CosyVoice v3 Flash', 'text_hash': hashlib.sha256(payload['text'].encode()).hexdigest()}
