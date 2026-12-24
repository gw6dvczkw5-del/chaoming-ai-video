"""MiniMax TTS for the operator's merchant promo workflow."""
import hashlib
import math
import os
from pathlib import Path
import uuid

import avatar_library
import customer_avatar
import customer_services as services
from customer_store import Error, dump, protect


KIND = 'promo-minimax-tts'
LABEL = '门店宣传片 · MiniMax 旁白'
MODEL = 'speech-2.8-hd'
PRESET = {'id': 'Chinese (Mandarin)_Gentleman', 'name': '温润男声'}
PREVIEW_PATH = 'voice-previews/minimax-warm-mandarin-preview.mp3'
DEFAULT_VOICE_KEY = 'minimax-' + PRESET['id']
EMOTIONS = {'natural': 'calm', 'conversation': None, 'bright': 'happy',
            'steady': 'calm', 'happy': 'happy', 'excited': 'happy',
            'curious': None, 'warm': 'calm', 'relaxed': 'calm'}


def configured_profile(store):
    return services._voice_profile(services.settings(store), 'minimax') | {'tts_provider': 'minimax'}


def config_notice(config):
    if not config.get('tts_key') or config.get('tts_model') != MODEL:
        return '请在客户管理的云端旁白中配置 MiniMax Speech 2.8 HD 和专用 Key。'
    if config.get('tts_rate_fen_per_1000_chars') is None:
        return '请在客户管理中填写 MiniMax 旁白的供应商预算单价。'
    return ''


def catalog(srv, store, *, settings=None):
    profile = configured_profile(store) if settings is None else services._voice_profile(settings, 'minimax')
    notice = config_notice(profile)
    preset = PRESET.copy()
    if (Path(getattr(srv, 'STATIC', Path(srv.ROOT) / 'static')) / PREVIEW_PATH).is_file():
        preset['media_url'] = '/static/' + PREVIEW_PATH
    return {'default_voice_key': DEFAULT_VOICE_KEY, 'minimax_notice': notice,
            'minimax_presets': [] if notice else [preset]}


def parameters(raw):
    if raw.get('api_key') or raw.get('voice_profile_id') or raw.get('voice_id') != PRESET['id']:
        raise Error('请选择制作端的 MiniMax「温润男声」。')
    text = raw.get('text')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000:
        raise Error('请填写 1～8000 字的新台词。')
    try:
        speed = float(raw.get('speed', 1))
    except (ValueError, TypeError, OverflowError):
        raise Error('MiniMax 语速范围为 0.5～2。') from None
    if isinstance(raw.get('speed'), bool) or not math.isfinite(speed) or not .5 <= speed <= 2:
        raise Error('MiniMax 语速范围为 0.5～2。')
    style = raw.get('style', 'natural')
    if not isinstance(style, str) or style not in EMOTIONS:
        raise Error('请选择 MiniMax 音色支持的说话方式。')
    return {'provider': 'minimax', 'voice_id': PRESET['id'], 'text': text.strip(),
            'speed': speed, 'style': style}


def request_body(payload):
    voice = {'voice_id': payload['voice_id'], 'speed': payload['speed'], 'vol': 1, 'pitch': 0}
    emotion = EMOTIONS[payload['style']]
    if emotion:
        voice['emotion'] = emotion
    return {'model': MODEL, 'text': payload['text'], 'stream': False, 'output_format': 'hex',
            'voice_setting': voice, 'audio_setting': {'sample_rate': 32000, 'bitrate': 128000,
                                                      'format': 'mp3', 'channel': 1},
            'subtitle_enable': False}


def resolve(srv, payload):
    store = avatar_library.operator_store(srv)
    config = configured_profile(store)
    notice = config_notice(config)
    if notice:
        raise Error(notice, 409)
    body = request_body(payload)
    credential = customer_avatar.key_fingerprint(config)
    digest = hashlib.sha256(dump({'kind': KIND, 'request': body, 'account': credential}).encode()).hexdigest()
    budget = services.speech_budget_fen(config, payload['text'])
    output = Path(srv.RESULTS) / ('natural-minimax-' + digest + '.mp3')
    receipt = store.root / 'operator-speech-receipts' / ('minimax-' + digest + '.claim')
    return config, body, budget, output, receipt


def quote(srv, payload):
    from creator_cosyvoice import quote_revision

    _, _, budget, output, receipt = resolve(srv, payload)
    retained = output.is_file()
    if receipt.is_file() and not retained:
        raise Error('这段台词已提交 MiniMax，结果尚未确认。请先查看原任务及服务记录。', 409)
    amount = 0 if retained else budget
    return {'ok': True, 'provider': 'minimax', 'amount_fen': amount, 'reused': retained,
            'quote_revision': quote_revision(output, budget, amount)}


def handle(srv, handler, raw):
    import taskqueue

    action = raw.get('action')
    if action not in ('quote_tts', 'tts'):
        raise Error('请选择预估费用或生成门店旁白。')
    payload = parameters(raw)
    estimate = quote(srv, payload)
    if action == 'quote_tts':
        return handler.send_data(200, estimate)
    if raw.get('quote_revision') != estimate['quote_revision']:
        raise Error('请先查看并确认当前音色和台词的配音预算。', 409)
    payload['quote_revision'] = estimate['quote_revision']
    job = taskqueue.submit(srv, KIND, payload, run_job, title=LABEL)
    return handler.send_data(200, {'ok': True, **job})


def run_job(srv, job, raw):
    import creator
    from creator_cosyvoice import quote_revision

    payload = parameters(raw)
    config, body, budget, output, receipt = resolve(srv, payload)
    expected = raw.get('quote_revision')
    free_revision = quote_revision(output, budget, 0)
    paid_revision = quote_revision(output, budget, budget)
    if expected not in (free_revision, paid_revision):
        raise Error('MiniMax 服务配置或报价已变化，请重新查看预算。', 409)
    if not output.is_file():
        if receipt.is_file():
            raise Error('这段台词已提交 MiniMax，结果待核对，请查看原任务及服务记录。', 409)
        if budget and expected == free_revision:
            raise Error('已报价复用的音频已失效，请重新查看合成预算。', 409)

        output.parent.mkdir(parents=True, exist_ok=True)
        receipt.parent.mkdir(parents=True, exist_ok=True)

        def mark_submitted():
            try:
                receipt.touch(exist_ok=False)
            except FileExistsError:
                raise Error('相同台词已在处理中，请查看原任务。', 409) from None

        data = services.post_json(services.MINIMAX_URL, protect(config['tts_key'], decrypt=True),
                                  body, mark_submitted)
        base_response = data.get('base_resp')
        status = base_response.get('status_code') if isinstance(base_response, dict) else None
        # These explicit provider rejections occur before media generation. Unknown
        # failures keep their claim to avoid charging for a second submission.
        if type(status) is not int:
            raise Error('MiniMax 响应未能确认，请核对原任务。', 502)
        if status in {1004, 2013}:
            receipt.unlink(missing_ok=True)
        creator.minimax_check(data)
        try:
            audio = bytes.fromhex(data['data']['audio'])
            if not 100 <= len(audio) <= 10 * 1024 * 1024:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise Error('MiniMax 没有返回可用音频，请核对原任务。', 502) from None

        staged = output.with_name(output.stem + '-' + uuid.uuid4().hex + '.mp3')
        try:
            staged.write_bytes(audio)
            metadata = creator.probe(srv, staged)
            if not metadata['has_audio'] or metadata['duration'] <= 0:
                raise Error('MiniMax 返回的音频无法播放，请核对原任务。', 502)
            os.replace(staged, output)
        finally:
            staged.unlink(missing_ok=True)
    else:
        metadata = creator.probe(srv, output)
    return {'ok': True, 'url': creator.ref(srv, output), 'duration': metadata['duration'],
            'voice_name': PRESET['name'], 'engine': 'MiniMax Speech 2.8 HD',
            'text_hash': hashlib.sha256(payload['text'].encode()).hexdigest()}
