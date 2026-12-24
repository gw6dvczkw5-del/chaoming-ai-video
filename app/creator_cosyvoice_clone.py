"""Register a reusable promo voice in the local producer's private library."""
import os
import time
import uuid
import wave

import avatar_library as library
import creator_cosyvoice as narration
import customer_avatar
import customer_cosyvoice as cosy
import customer_services as services
from customer_store import Error, digest, dump, protect


def parameters(raw):
    if raw.get('api_key'):
        raise Error('请使用后台已配置的百炼服务。')
    name = raw.get('name')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(c) < 32 for c in name):
        raise Error('请给音色起一个 1～60 字的名字。')
    return {'sample_id': library._id(raw.get('sample_id')), 'name': name.strip()}


def resolve(srv, payload):
    import creator
    store = library.operator_store(srv)
    library.ensure(store)
    sample = customer_avatar.entry(store, library.OPERATOR, payload['sample_id'], 'voice_sample')
    path = library.resolve_path(store, library.OPERATOR, sample['id'])
    cosy._checked_wav(path, sample=True)
    with wave.open(str(path), 'rb') as audio:
        duration = audio.getnframes() / audio.getframerate()
    if duration < 10 or 0 < (sample.get('original_sample_rate') or 0) < 16000:
        raise Error('请使用 10～60 秒、原始采样率至少 16 kHz 的清晰单人录音。')
    if creator.fingerprint(path) != sample['source_hash']:
        raise Error('这段录音已发生变化，请重新保存并试听。', 409)
    config = narration.configured_profile(store)
    # The producer opts in per request. Customer access remains under its own enable switch.
    if (not config.get('tts_key') or config.get('tts_model') != cosy.MODEL
            or config.get('clone_budget_fen') is None or config.get('tts_rate_fen_per_1000_chars') is None):
        raise Error('请先在客户管理中配置北京百炼 CosyVoice v3 Flash 密钥、克隆预算和旁白单价。', 409)
    credential = customer_avatar.key_fingerprint(config)
    identity = digest(dump(['operator-promo-clone-v1', credential, sample['source_hash']]))
    directory = store.root / 'operator-clone-receipts' / identity
    with store.connect() as db:
        row = db.execute("""SELECT id FROM avatar_library WHERE owner=? AND kind='voice_clone'
                AND json_extract(body,'$.provider')='cosyvoice'
                AND json_extract(body,'$.provider_key_fingerprint')=?
                AND json_extract(body,'$.sample_hash')=? AND json_extract(body,'$.provider_model')=?
                ORDER BY (status='active') DESC, updated DESC LIMIT 1""",
                (library.OPERATOR, credential, sample['source_hash'], cosy.MODEL)).fetchone()
    existing = library.get_entry(store, library.OPERATOR, row['id'], True) if row else None
    if existing and existing['status'] != 'active':
        raise Error('这段录音的音色已被移除，请先恢复原音色。', 409)
    return store, sample, path, config, credential, directory, existing


def receipt_value(file):
    if not file.is_file():
        return None
    value = file.read_text(encoding='ascii')
    if not value:
        raise Error('上次提交的云端结果尚未确认，请先查看原任务和百炼记录，避免重复计费。', 409)
    return value


def estimate(payload, context):
    _, _, _, config, _, directory, existing = context
    activation = services.speech_budget_fen(config, services.CLONE_PREVIEW_TEXT)
    maximum = config['clone_budget_fen'] + activation
    if existing:
        amount = 0
    else:
        enrolled = receipt_value(directory / 'enroll.ref')
        preview = receipt_value(directory / 'preview.ref')
        amount = (0 if enrolled else config['clone_budget_fen']) + (0 if preview else activation)
    def revision(cost):
        return digest(dump([directory.name, payload, config['clone_budget_fen'], config['tts_rate_fen_per_1000_chars'],
                            config.get('tts_count_mode'), maximum, cost, services.CLONE_PREVIEW_TEXT]))
    return {'ok': True, 'amount_fen': amount, 'reused': bool(existing), 'quote_revision': revision(amount)}, revision(maximum)


def quote(srv, raw):
    payload = parameters(raw)
    return estimate(payload, resolve(srv, payload))[0]


def handle(srv, handler, raw):
    import taskqueue
    if raw['action'] == 'quote_clone':
        return handler.send_data(200, quote(srv, raw))
    if raw.get('consent') is not True:
        raise Error('请确认已获录音本人授权，并同意将这段录音提交至阿里云百炼创建音色和试听。')
    payload = parameters(raw)
    estimate_now = quote(srv, payload)
    if raw.get('quote_revision') != estimate_now['quote_revision']:
        raise Error('音色或预算已变化，请重新查看本次报价再确认创建。', 409)
    payload.update(consent=True, quote_revision=estimate_now['quote_revision'])
    job = taskqueue.submit(srv, 'promo-cosy-clone', payload, run_job, title='门店宣传片 · 创建我的音色')
    return handler.send_data(200, {'ok': True, **job})


class Submission:
    """Claim each billable step before sending, then atomically retain its encrypted result."""
    def __init__(self, file):
        self.file = file
        self.claimed = False

    def claim(self):
        try:
            with self.file.open('x', encoding='ascii'):
                self.claimed = True
        except FileExistsError:
            raise Error('相同录音的任务已提交，请查看原任务。', 409) from None

    def persist(self, value):
        temporary = self.file.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_text(protect(value), encoding='ascii')
            os.replace(temporary, self.file)
        finally:
            temporary.unlink(missing_ok=True)

    def undo_refusal(self):
        # A known refusal may be retried; a polling or download failure keeps the returned ID or URL.
        if self.claimed and self.file.is_file() and self.file.stat().st_size == 0:
            self.file.unlink()


def run_job(srv, job, raw):
    if raw.get('consent') is not True:
        raise Error('请先确认授权录音提交至阿里云百炼。', 409)
    payload = parameters(raw)
    context = resolve(srv, payload)
    store, sample, path, config, credential, directory, saved = context
    estimate_now, full_revision = estimate(payload, context)
    if raw.get('quote_revision') not in (estimate_now['quote_revision'], full_revision):
        raise Error('音色或预算已变化，请重新确认创建。', 409)
    reused = bool(saved)
    if not saved:
        directory.mkdir(parents=True, exist_ok=True)
        enrollment = Submission(directory / 'enroll.ref')
        preview = Submission(directory / 'preview.ref')
        wav = directory / 'preview.wav'
        workspace = config.get('cosy_workspace_id', '')
        key = protect(config['tts_key'], decrypt=True)
        try:
            reference = receipt_value(enrollment.file)
            if reference:
                voice = cosy.wait_ready(key, protect(reference, decrypt=True), workspace_id=workspace)
            else:
                voice = cosy.enroll(key, path, enrollment.claim, enrollment.persist, workspace_id=workspace)
            if not wav.is_file():
                reference = receipt_value(preview.file)
                if reference:
                    cosy.download_result(protect(reference, decrypt=True), wav)
                else:
                    cosy.synthesize(key, voice, services.CLONE_PREVIEW_TEXT, wav, preview.claim,
                                    workspace_id=workspace, persist_result=preview.persist)
        except cosy.RequestDenied:
            enrollment.undo_refusal()
            preview.undo_refusal()
            raise
        cosy._checked_wav(wav)
        saved = library.record_clone(store, library.OPERATOR, sample['id'], 'promo-clone-' + directory.name,
                                     'cosyvoice', '', payload['name'], credential, time.time(), wav, cosy.MODEL,
                                     voice_reference=protect(voice))
        # record_clone has copied the preview into the private library.
        wav.unlink(missing_ok=True)
    public = library.public(saved)
    return {'ok': True, 'voice_profile_id': saved['id'], 'voice_name': saved['name'],
            'url': public['media_url'], 'reused': reused}
