"""Cloud voice enrollment, audition and saved-voice binding for customer narration."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from types import SimpleNamespace
import urllib.request

from customer_store import Error, protect
import customer_services as services

KINDS={'voice_clone'}
CLONE_URL='https://api.minimax.cn/v1/voice_clone'
UPLOAD_URL='https://api.minimax.cn/v1/files/upload'


def key_fingerprint(config):
    # DPAPI encryption is randomized: the same API key may have different
    # ciphertext after saving. Bind voices to the actual provider credential,
    # using the same domain separation as the operator workflow.
    encrypted=config.get('tts_key')
    if not encrypted:return ''
    key=protect(encrypted,decrypt=True)
    scope = 'minimax:'
    if config.get('tts_provider') == 'cosyvoice':
        scope = f"cosyvoice:{config['tts_model']}:{config.get('cosy_workspace_id', '')}:"
    return hashlib.sha256((scope+key).encode()).hexdigest() if key else ''


def entry(store,owner,entry_id,kind):
    import avatar_library
    result=avatar_library.get_entry(store,owner,entry_id)
    if result.get('kind')!=kind:raise Error('请选择属于当前客户的对应素材。',409)
    return result


def usable_voice(result, config, credential_mark):
    provider = config.get('tts_provider', 'minimax')
    return bool(credential_mark and result.get('provider_key_fingerprint') == credential_mark
                and result.get('provider') == provider and result.get('activated_at')
                and (provider != 'cosyvoice' or result.get('provider_model') == config['tts_model']))


def voice_entry(store,owner,entry_id):
    result=entry(store,owner,entry_id,'voice_clone')
    config=services.settings(store)
    if not usable_voice(result, config, key_fingerprint(config)):
        raise Error('本人音色所属服务配置已变化或尚未首次使用，请联系制作方核对；不会调用其它账号的音色。',409)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{7,255}',result.get('voice_id','')):
        raise Error('本人音色记录不完整，请联系制作方。',409)
    return result


def probe(path,ffprobe=None):
    import creator
    executable=ffprobe or shutil.which('ffprobe')
    if not executable:raise Error('媒体时长读取组件未就绪，尚未上传云端。',409)
    return creator.probe(SimpleNamespace(FFPROBE=executable),path)


def clean_payload(store,owner,kind,p,db):
    import avatar_library
    import creator
    if kind not in KINDS or not isinstance(p,dict):raise Error('音色制作参数无效。')
    store.project(owner,p.get('project'),db)
    if p.get('consent') is not True:raise Error('请确认声音使用授权，并同意上传至所选云服务。')
    result={'project':p['project'],'consent':True}
    sample=entry(store,owner,p.get('sample_id'),'voice_sample')
    path=avatar_library.resolve_path(store,owner,sample['id'])
    info=probe(path)
    config=services._read_settings(db)
    if config.get('tts_provider')=='cosyvoice' and 0 < (sample.get('original_sample_rate') or 0) < 16000:
        raise Error('这份原录音采样率低于16kHz，请用工作台麦克风重新录音，或上传更清晰的原始录音。')
    validate_sample(config, path, info)
    name=p.get('name') or sample.get('name','我的声音')
    if not isinstance(name,str) or not 1<=len(name.strip())<=60 or any(ord(c)<32 for c in name):raise Error('请填写1～60字音色名称。')
    result.update(sample_id=sample['id'],name=name.strip(),sample_hash=creator.fingerprint(path))
    return result


def validate_sample(config, path, info):
    if config.get('tts_provider') == 'cosyvoice':
        if not info['has_audio'] or not 5 <= info['duration'] <= 60 or path.stat().st_size > 10*1024*1024:
            raise Error('百炼声音样本须为5～60秒、大小不超过10MB。请选一段清晰的单人说话录音。')
    elif not info['has_audio'] or not 10 <= info['duration'] <= 300 or path.stat().st_size > 20*1024*1024:
        raise Error('声音样本须为10秒～5分钟清晰人声、大小不超过20MB。')


def capabilities(config,media=True):
    tts=bool(config['tts_enabled'] and config['tts_key'] and config['tts_rate_fen_per_1000_chars'] is not None)
    clone=bool(tts and config['clone_enabled'] and config['clone_budget_fen'] is not None and media)
    provider='cosyvoice' if config.get('tts_provider')=='cosyvoice' else 'MiniMax'
    return {'voice_clone':{'ready':clone,'provider':provider,'model':config['tts_model'],
              'reason':'用已保存的本人样音创建音色，并生成首次使用试听；效果需本人核对，音色保存受服务商规则约束。' if clone else '制作方尚未配置本人音色克隆及首次使用预算。'}}


def request_json(url,headers,payload=None,raw=None,content_type=None,mark_submitted=None):
    body=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else raw
    request=urllib.request.Request(url,data=body,headers={**headers,**({'Content-Type':content_type or 'application/json'} if body is not None else {})})
    if body is not None:
        if not callable(mark_submitted):raise Error('云任务提交保护未就绪。',409)
        mark_submitted()
    try:
        with urllib.request.build_opener(services._NoRedirect()).open(request,timeout=180) as response:
            data=response.read(2*1024*1024+1)
        if len(data)>2*1024*1024:raise ValueError()
        value=json.loads(data)
        if not isinstance(value,dict):raise ValueError()
        return value
    except (OSError,ValueError):
        raise Error('云服务响应未能确认，请核对任务状态和费用；未自动重试。',502) from None


def _check_minimax(data):
    if not isinstance(data,dict) or data.get('base_resp',{}).get('status_code')!=0 or data.get('input_sensitive') is True:
        raise Error('MiniMax没有确认本次操作成功，请制作方核对；未自动重试。',502)


def _audio_bytes(data):
    _check_minimax(data)
    try:
        value=bytes.fromhex(data['data']['audio'])
        if not 100<=len(value)<=10*1024*1024:raise ValueError()
        return value
    except (KeyError,TypeError,ValueError):raise Error('MiniMax未返回有效试听音频，请核对服务任务。',502) from None


def _wav(mp3,output,ffmpeg,ffprobe):
    subprocess.run([ffmpeg,'-v','error','-nostdin','-protocol_whitelist','file,pipe','-y','-i',str(mp3),'-vn','-ac','1','-ar','32000','-c:a','pcm_s16le',str(output)],check=True,capture_output=True,timeout=120)
    info=probe(output,ffprobe)
    if not info['has_audio'] or not .2<=info['duration']<=600:raise Error('试听音频无有效时长，请核对云任务。',502)
    return info['duration']


def cloud_clone(config,sample,preview_path,job_id,mark_submitted,report,persist_remote,ffmpeg,ffprobe):
    import creator
    if not config.get('clone_enabled') or not config.get('tts_enabled') or not config.get('tts_key'):
        raise Error('音色克隆服务未启用。',409)
    prepared=Path(preview_path).with_name('clone-sample.wav')
    subprocess.run([ffmpeg,'-v','error','-nostdin','-protocol_whitelist','file,pipe','-y','-i',str(sample),'-vn','-ac','1','-ar','24000','-c:a','pcm_s16le',str(prepared)],check=True,capture_output=True,timeout=120)
    info=probe(prepared,ffprobe)
    validate_sample(config, prepared, info)
    if config.get('tts_provider') == 'cosyvoice':
        import customer_cosyvoice
        key=protect(config['tts_key'], decrypt=True)
        workspace=config.get('cosy_workspace_id','')
        report(20,'正在向阿里云百炼提交已授权的声音样本。')
        voice_id=customer_cosyvoice.enroll(key, prepared, mark_submitted, persist_remote, workspace_id=workspace)
        report(65,'正在用新音色朗读试听短句。')
        customer_cosyvoice.synthesize(key, voice_id, services.CLONE_PREVIEW_TEXT, preview_path, mark_submitted, workspace_id=workspace)
        audio=probe(preview_path,ffprobe)
        if not audio['has_audio'] or not .2<=audio['duration']<=600:
            raise Error('百炼试听音频无有效时长，请核对云任务。',502)
        return {'voice_id':voice_id, 'duration':audio['duration'], 'activated_at':time.time(),
                'provider_key_fingerprint':key_fingerprint(config)}
    headers={'Authorization':'Bearer '+protect(config['tts_key'],decrypt=True)}
    raw,content_type=creator.multipart({'purpose':'voice_clone'},{'file':prepared})
    report(20,'正在上传本次已授权的声音样本。')
    uploaded=request_json(UPLOAD_URL,headers,raw=raw,content_type=content_type,mark_submitted=mark_submitted)
    _check_minimax(uploaded)
    file_id=(uploaded.get('file') or {}).get('file_id')
    if type(file_id) not in (str,int) or not str(file_id).isdigit():raise Error('样本上传没有返回有效文件编号，请核对任务。',502)
    voice_id='FxVoice'+job_id
    persist_remote(voice_id)
    report(40,'正在创建本人音色，完成后生成首次使用试听。')
    result=request_json(CLONE_URL,headers,{'file_id':int(file_id),'voice_id':voice_id,'need_noise_reduction':True,'need_volume_normalization':True},mark_submitted=mark_submitted)
    _check_minimax(result)
    # The clone endpoint's demo is not the formal first TTS use. Explicitly
    # activate once here, with that cost already included in the quote.
    report(65,'正在用新音色朗读试听短句，首次使用费用已包含在本次预算。')
    audio=services.post_json(services.MINIMAX_URL,protect(config['tts_key'],decrypt=True),{
        'model':config['tts_model'],'text':services.CLONE_PREVIEW_TEXT,'stream':False,'output_format':'hex',
        'voice_setting':{'voice_id':voice_id,'speed':1,'vol':1,'pitch':0},
        'audio_setting':{'sample_rate':32000,'format':'mp3','bitrate':128000,'channel':1}},mark_submitted)
    mp3=Path(preview_path).with_suffix('.mp3');mp3.write_bytes(_audio_bytes(audio))
    duration=_wav(mp3,preview_path,ffmpeg,ffprobe)
    return {'voice_id':voice_id,'duration':duration,'activated_at':time.time(),'provider_key_fingerprint':key_fingerprint(config)}


def execute(store,row,app,report,mark_submitted):
    import avatar_library
    import customer_media
    kind=row['kind'];payload=json.loads(row['payload'])
    with store.connect() as db:clean=clean_payload(store,row['owner'],kind,payload,db)
    if clean['sample_hash'] != payload.get('sample_hash'):
        raise Error('素材或旁白在报价后发生变化，请重新确认和估算。',409)
    clean['service_fingerprint']=payload.get('service_fingerprint')
    config=services.check_current(store,kind,clean)
    workspace=customer_media._workspace(store,row,app)
    def persist(remote_id):
        from customer_jobs import update
        update(store,row['id'],remote_id=remote_id)
    source=avatar_library.resolve_path(store,row['owner'],clean['sample_id'])
    output=workspace.RESULTS/'clone-preview.wav'
    result=cloud_clone(config,source,output,row['id'],mark_submitted,report,persist,app.FFMPEG,app.FFPROBE)
    provider=config.get('tts_provider','minimax')
    saved=avatar_library.record_clone(store,row['owner'],clean['sample_id'],row['id'],provider,result['voice_id'],clean['name'],
         provider_key_fingerprint=result['provider_key_fingerprint'],activated_at=result['activated_at'],preview_path=output,
         provider_model=config['tts_model'] if provider=='cosyvoice' else '')
    return {'type':'file','path':output,'name':'本人音色试听.wav','result':{'duration':result['duration'],'voice_profile_id':saved['id'],'preview_text':services.CLONE_PREVIEW_TEXT}}
