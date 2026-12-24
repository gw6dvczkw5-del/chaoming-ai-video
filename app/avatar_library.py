"""Private reusable source media, separate from model training and generation.

Operator and customer entries share a database, never an owner or public URL.
Only server-verified completed clone jobs can create a reusable voice profile.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import parse_qs, urlparse

from customer_store import Error

VERSION='20261118-1'
OPERATOR='operator'
VIDEO={'.mp4','.mov','.mkv','.m4v','.webm'}
AUDIO={'.wav','.mp3','.m4a','.aac','.ogg','.flac','.webm','.mp4','.mov'}
SCHEMA='''CREATE TABLE IF NOT EXISTS avatar_library(
 id TEXT PRIMARY KEY,owner TEXT NOT NULL,kind TEXT NOT NULL,name TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'active',body TEXT NOT NULL,ext TEXT NOT NULL,size INTEGER NOT NULL,
 created REAL NOT NULL,updated REAL NOT NULL);
 CREATE INDEX IF NOT EXISTS avatar_library_owner ON avatar_library(owner,kind,status);'''
_ready=set()
_lock=threading.Lock()


def ensure(store):
    key=str(store.path)
    with _lock:
        if key not in _ready:
            with store.connect() as db:db.executescript(SCHEMA)
            _ready.add(key)


def _owner(owner):
    if owner!=OPERATOR and not re.fullmatch(r'[a-f0-9]{32}',str(owner or '')):
        raise Error('素材库归属无效。',403)
    return owner


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{32}',value):
        raise Error('素材库条目不存在。',404)
    return value


def _name(value):
    if not isinstance(value,str) or not 1<=len(value.strip())<=100 or any(c in value for c in '\x00\r\n'):
        raise Error('请填写1～100字的素材名称。')
    return value.strip()


def _decode(row):
    return {**json.loads(row['body']),**{k:row[k] for k in ('id','owner','kind','name','status','ext','size','created','updated')}}


def get_entry(store,owner,entry_id,include_removed=False,db=None,include_pending=False,job_id=None):
    _owner(owner);_id(entry_id)
    if db is None:
        with store.connect() as connection:
            return get_entry(store,owner,entry_id,include_removed,connection,include_pending,job_id)
    row=db.execute('SELECT * FROM avatar_library WHERE id=? AND owner=?',(entry_id,owner)).fetchone()
    if not row or (row['status']!='active' and not include_removed):
        raise Error('素材库条目不存在或已移除。',404)
    entry=_decode(row)
    if entry['kind']=='voice_clone' and owner!=OPERATOR:
        completed=db.execute("SELECT id,status FROM jobs WHERE id=? AND owner=? AND kind='voice_clone'",
                             (entry.get('source_job'),owner)).fetchone()
        if not completed or (completed['status']!='completed' and not (include_pending and job_id==completed['id'] and completed['status'] in {'running','needs_review'})):
            raise Error('这份客户音色尚未完成，请等待任务结果。',409)
    return entry


def _path(store,entry):
    if entry['ext'] not in VIDEO|AUDIO:
        raise Error('这份音色尚无生成试听文件。',404)
    root=store.root/'library-media'
    path=(root/_owner(entry['owner'])/(_id(entry['id'])+entry['ext']))
    if path.resolve()!=path.absolute() or not path.is_relative_to(root):raise Error('素材库路径无效。',403)
    return path


def resolve_path(store,owner,entry_id,include_removed=False):
    entry=get_entry(store,owner,entry_id,include_removed)
    path=_path(store,entry)
    if not path.exists() and not include_removed:
        import customer_vault
        customer_vault.fetch(store,owner,path)
    if not path.is_file():raise Error('素材库原件丢失，请重新保存素材。',404)
    return path


def _url(owner,entry_id):
    return ('/api/creator/library/media/' if owner==OPERATOR else '/api/customer/library/media/')+entry_id


def public(entry):
    names=('id','kind','name','status','duration','has_audio','has_video','source_hash','source_asset','source_project',
           'source_job','provider','provider_model','sample_id','activated_at','created','updated','ext','size','preview_kind')
    out={key:entry.get(key) for key in names}
    out['media_url']=_url(entry['owner'],entry['id']) if entry.get('ext') else ''
    out['url']=out['media_url']
    if entry['kind']=='voice_clone':
        activated=bool(entry.get('activated_at'))
        deadline=entry['created']+7*86400
        out['activation_status']='active' if activated else 'expired' if time.time()>deadline else 'pending'
        out['activation_deadline']=0 if activated else deadline
        out['activation_message']=('已完成首次语音合成，后续可用性以服务账户为准。' if activated else
            '创建后尚未完成首次语音合成；请在7天内生成新台词激活，逾期可能需重新克隆。')
    return out


def mark_activated(store,owner,entry_id):
    """Internal only: called after this profile actually produced valid TTS audio."""
    with store.connect(True) as db:
        entry=get_entry(store,owner,entry_id,True,db)
        if entry['kind']!='voice_clone':raise Error('音色类型无效。')
        body=json.loads(db.execute('SELECT body FROM avatar_library WHERE id=? AND owner=?',(entry_id,owner)).fetchone()[0])
        body['activated_at']=body.get('activated_at') or time.time()
        db.execute('UPDATE avatar_library SET body=?,updated=? WHERE id=? AND owner=?',
                   (json.dumps(body,ensure_ascii=False),time.time(),entry_id,owner))


def list_entries(store,owner,include_removed=False):
    ensure(store);_owner(owner)
    with store.connect() as db:
        rows=db.execute('SELECT * FROM avatar_library WHERE owner=? AND kind IN (\'voice_sample\',\'voice_clone\')'+('' if include_removed else " AND status='active'")+' ORDER BY updated DESC LIMIT 500',(owner,)).fetchall()
        entries=[]
        config=None
        credential_mark=''
        for row in rows:
            try:entry=get_entry(store,owner,row['id'],include_removed,db)
            except Error as exc:
                if exc.status!=409:raise
                continue
            info=public(entry)
            if owner!=OPERATOR and entry['kind']=='voice_clone':
                import customer_avatar
                import customer_services
                if config is None:
                    config=customer_services._read_settings(db)
                    try:credential_mark=customer_avatar.key_fingerprint(config)
                    except Error:credential_mark=''
                info['can_narrate']=customer_avatar.usable_voice(entry, config, credential_mark)
            entries.append(info)
    return {'items':entries,'videos':[],
            'samples':[e for e in entries if e['kind']=='voice_sample'],
            'voices':[e for e in entries if e['kind']=='voice_clone'],'version':VERSION}


def _copy_entry(store,owner,kind,name,source,metadata,ext=None):
    ensure(store);_owner(owner);name=_name(name)
    if kind not in {'voice_sample','voice_clone'}:raise Error('素材库类型无效。')
    source=Path(source) if source is not None else None
    ext=ext if ext is not None else source.suffix.lower() if source else ''
    now=time.time();entry_id=uuid.uuid4().hex
    entry={**metadata,'id':entry_id,'owner':owner,'kind':kind,'name':name,'status':'active',
           'ext':ext,'size':source.stat().st_size if source else 0,'created':now,'updated':now}
    target=_path(store,entry) if source else None
    with store.connect(True) as db:
        existing=None
        if metadata.get('source_job'):
            existing=db.execute("SELECT id FROM avatar_library WHERE owner=? AND kind=? AND json_extract(body,'$.source_job')=?",
                                (owner,kind,metadata['source_job'])).fetchone()
        elif metadata.get('original_hash'):
            existing=db.execute("SELECT id FROM avatar_library WHERE owner=? AND kind=? AND json_extract(body,'$.original_hash')=?",
                                (owner,kind,metadata['original_hash'])).fetchone()
        if existing:
            return get_entry(store,owner,existing['id'],True,db,True,metadata.get('source_job'))
        used=db.execute('SELECT count(*),coalesce(sum(size),0) FROM avatar_library WHERE owner=?',(owner,)).fetchone()
        if used[0]>=500 or used[1]+entry['size']>2*1024**3:raise Error('素材库已达500份或2GB上限，请联系制作方整理。')
        if target:
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
        try:
            body=json.dumps(metadata,ensure_ascii=False,allow_nan=False)
            db.execute('INSERT INTO avatar_library VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (entry_id,owner,kind,name,'active',body,ext,entry['size'],now,now))
        except BaseException:
            if target:target.unlink(missing_ok=True)
            raise
    return entry


def register_media(app,store,owner,payload,*,studio_source=None):
    import creator
    if payload.get('consent') is not True:raise Error('请确认有权保存并复用这份人物或声音素材。')
    kind=payload.get('kind')
    if kind != 'voice_sample':raise Error('请选择声音参考。客户音色须由克隆任务成功后登记。')
    name=_name(payload.get('name'))
    if owner==OPERATOR:
        source=creator.media_path(app,payload.get('source'),AUDIO)
        origin={'source_asset':'','source_project':''}
    elif studio_source is not None:
        # Supplied by the customer studio handler only. A sample may predate the first work.
        source=Path(studio_source).resolve()
        if (not source.is_relative_to(store.root/'studios'/_owner(owner)) or
                source.suffix not in AUDIO or not source.is_file()):
            raise Error('请重新选择本账号上传的录音。')
        origin={'source_asset':'','source_project':''}
    else:
        row=store.asset(owner,payload.get('asset'))
        source=store.asset_path(row)
        if row['ext'] not in (AUDIO) or not source.is_file():raise Error('素材类型不适合保存到此库。')
        origin={'source_asset':row['id'],'source_project':row['project']}
    info=creator.probe(app,source);duration=info['duration']
    if not math.isfinite(duration):raise Error('无法读取素材时长。')
    original_hash=creator.fingerprint(source)
    min_duration=10
    if owner!=OPERATOR:
        import customer_services
        if customer_services.settings(store)['tts_provider']=='cosyvoice':min_duration=5
    if not info.get('has_audio') or not min_duration<=duration<=300 or source.stat().st_size>20*1024*1024:
        raise Error(f'声音参考须为{min_duration}秒～5分钟、20MB以内且有清晰人声的录音。')
    # Normalize the container, not the voice: no denoise, pitch or speed changes.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='fx-library-sample-') as temporary:
        wave=Path(temporary)/'reference.wav'
        result=subprocess.run([app.FFMPEG,'-v','error','-nostdin','-y','-protocol_whitelist','file,pipe','-i',str(source),'-vn','-ac','1','-ar','24000',
                               '-c:a','pcm_s16le',str(wave)],capture_output=True,timeout=120)
        if result.returncode or not wave.is_file():raise Error('录音转换失败，请重新录制或上传可播放的音频。')
        normalized=creator.probe(app,wave)
        if not normalized['has_audio'] or not min_duration-.1<=normalized['duration']<=300.1 or wave.stat().st_size>20*1024*1024:
            raise Error('转换后的声音参考不满足时长或大小要求。')
        return _copy_entry(store,owner,kind,name,wave,{**origin,'duration':normalized['duration'],'has_audio':True,
            'original_sample_rate':info.get('audio_sample_rate'),
            'has_video':False,'source_hash':creator.fingerprint(wave),'original_hash':original_hash})


def change_entry(store,owner,entry_id,action,name=None):
    ensure(store)
    with store.connect(True) as db:
        entry=get_entry(store,owner,entry_id,True,db)
        if entry['kind']=='avatar':raise Error('人物素材已移至独立数字人工作台。',410)
        if action=='rename':
            db.execute('UPDATE avatar_library SET name=?,updated=? WHERE id=? AND owner=?',(_name(name),time.time(),entry_id,owner))
        elif action in {'remove','restore'}:
            db.execute('UPDATE avatar_library SET status=?,updated=? WHERE id=? AND owner=?',
                       ('removed' if action=='remove' else 'active',time.time(),entry_id,owner))
        else:raise Error('素材库操作无效。')
        return public(get_entry(store,owner,entry_id,True,db))


def use_entry(store,owner,entry_id,project=None):
    entry=get_entry(store,owner,entry_id)
    if entry['kind']=='avatar':raise Error('人物素材已移至独立数字人工作台。',410)
    if entry['kind']=='voice_clone':return {'item':public(entry),'voice_profile_id':entry['id']}
    path=resolve_path(store,owner,entry_id)
    if owner==OPERATOR:
        return {'item':public(entry),'source':_url(owner,entry_id),'url':_url(owner,entry_id),
                'duration':entry['duration'],'has_audio':entry['has_audio'],'has_video':entry['has_video']}
    aid=store.upload(owner,project,entry['name']+entry['ext'],path.read_bytes(),from_library=True)
    return {'item':public(entry),'asset':aid,'url':'/api/customer/assets/'+aid}


def record_clone(store,owner,sample_id,job_id,provider,voice_id,name,provider_key_fingerprint='',activated_at=None,preview_path=None,provider_model='',*,voice_reference='',voice_settings=None):
    ensure(store);sample=get_entry(store,owner,sample_id,True)
    if sample['kind']!='voice_sample':raise Error('请选择已保存的声音参考。')
    if voice_reference:
        if (owner!=OPERATOR or provider!='cosyvoice' or voice_id or not isinstance(voice_reference,str)
                or not re.fullmatch(r'AQAAANCMnd8[A-Za-z0-9+/=]{50,3000}',voice_reference)):
            raise Error('制作方音色凭据无效。')
    elif provider not in ('minimax','cosyvoice') or not isinstance(voice_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,150}',voice_id):
        raise Error('声音服务结果无效。')
    if voice_settings is not None and (not voice_reference or not isinstance(voice_settings,dict)):
        raise Error('制作方音色设置无效。')
    if provider=='cosyvoice' and (provider_model!='cosyvoice-v3-flash' or not activated_at or not preview_path or not provider_key_fingerprint):
        raise Error('百炼音色缺少对应模型、试听或服务归属信息。')
    if provider_key_fingerprint and not re.fullmatch(r'[a-f0-9]{64}',provider_key_fingerprint):raise Error('声音服务归属标记无效。')
    if owner!=OPERATOR:
        with store.connect() as db:
            job=db.execute("SELECT * FROM jobs WHERE id=? AND owner=? AND kind='voice_clone' AND status IN ('running','needs_review','completed')",(job_id,owner)).fetchone()
            if not job or json.loads(job['payload']).get('sample_id')!=sample_id:raise Error('音色结果不属于本客户的克隆任务。',403)
    source=Path(preview_path) if preview_path else None
    if source and (not source.is_file() or source.suffix.lower()!='.wav'):raise Error('客户音色试听文件无效。')
    metadata={'provider':provider,'provider_key_fingerprint':provider_key_fingerprint,
        'activated_at':activated_at or 0,'sample_id':sample_id,'sample_hash':sample['source_hash'],'source_job':job_id,
        'source_asset':sample.get('source_asset',''),'source_project':sample.get('source_project',''),
        'duration':0,'has_audio':bool(source),'has_video':False,'preview_kind':'generated' if source else 'none'}
    if voice_reference:
        metadata['voice_reference']=voice_reference
        if voice_settings is not None:metadata['voice_settings']=voice_settings
    else:
        metadata['voice_id']=voice_id
    if provider_model:metadata['provider_model']=provider_model
    if source:
        import creator
        import wave
        metadata['source_hash']=creator.fingerprint(source)
        with wave.open(str(source),'rb') as audio:metadata['duration']=audio.getnframes()/audio.getframerate()
    return _copy_entry(store,owner,'voice_clone',name,source,metadata,ext='.wav' if source else '')


def operator_store(app):
    import customers
    return customers.store_for(app)


def register_operator_voice(app,store,payload):
    import taskqueue
    sample=get_entry(store,OPERATOR,payload.get('sample_id'))
    job=taskqueue.get(app,str(payload.get('job_id','')))
    result=job.get('result') or {} if job else {}
    if not job or job.get('kind')!='voice-clone' or job.get('status')!='completed' or not result.get('ok') or result.get('sample_hash')!=sample.get('source_hash'):
        raise Error('请选择已成功完成且对应此声音样本的克隆任务。',409)
    return record_clone(store,OPERATOR,sample['id'],job['id'],result.get('provider'),result.get('voice_id'),payload.get('name'),
                        result.get('provider_key_fingerprint',''),result.get('activated_at'))


def handle_operator(app,handler,path,payload=None):
    import customers
    store=operator_store(app);method=handler.command
    try:
        if method=='GET' and path in {'/api/creator/library','/api/creator/library/list'}:
            query=parse_qs(urlparse(handler.path).query)
            entries=list_entries(store,OPERATOR,query.get('include_removed')==['1'])
            for group in ('items','voices'):
                entries[group]=[item for item in entries[group] if item.get('provider')!='cosyvoice']
            return handler.send_data(200,{'ok':True,**entries})
        if method=='GET' and path.startswith('/api/creator/library/media/'):
            entry=get_entry(store,OPERATOR,path.rsplit('/',1)[-1],True)
            return customers.send_asset(handler,resolve_path(store,OPERATOR,entry['id'],True),entry['name']+entry['ext'])
        if method!='POST' or not isinstance(payload,dict):raise Error('素材库请求无效。',405)
        action=payload.get('action') if path.endswith('/action') else path.rsplit('/',1)[-1]
        if action in {'save_sample','register'}:
            kind='voice_sample' if action=='save_sample' else payload.get('kind')
            result={'item':public(register_media(app,store,OPERATOR,{**payload,'kind':kind}))}
        elif action=='register_voice':result={'item':public(register_operator_voice(app,store,payload))}
        elif action=='use':result=use_entry(store,OPERATOR,payload.get('id'))
        elif action in {'rename','remove','restore'}:result={'item':change_entry(store,OPERATOR,payload.get('id'),action,payload.get('name'))}
        else:raise Error('素材库接口不存在。',404)
        return handler.send_data(200,{'ok':True,**result})
    except (Error,ValueError,TypeError,OSError,subprocess.SubprocessError) as exc:
        return handler.send_data(getattr(exc,'status',400),{'ok':False,'message':str(exc)[:250]})


def handle_customer(app,handler,store,owner,path,query,payload=None):
    import customers
    method=handler.command
    if method=='GET' and path in {'/api/customer/library','/api/customer/library/list'}:
        return customers.reply(handler,list_entries(store,owner,query.get('include_removed')=='1'))
    if method=='GET' and path.startswith('/api/customer/library/media/'):
        entry=get_entry(store,owner,path.rsplit('/',1)[-1],True)
        return customers.send_requested_asset(app,handler,resolve_path(store,owner,entry['id'],True),entry['name']+entry['ext'],query)
    if method!='POST' or not isinstance(payload,dict):raise Error('素材库请求无效。',405)
    action=path.rsplit('/',1)[-1]
    if action=='register':result={'item':public(register_media(app,store,owner,payload))}
    elif action=='use':result=use_entry(store,owner,payload.get('id'),payload.get('project'))
    elif action in {'rename','remove','restore'}:result={'item':change_entry(store,owner,payload.get('id'),action,payload.get('name'))}
    else:raise Error('素材库接口不存在。',404)
    return customers.reply(handler,result)
