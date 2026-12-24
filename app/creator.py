"""Unified merchant creation: real footage, separate voice, measured subtitles and handoff."""
import hashlib
import importlib.util
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import render
import taskqueue
import wanggan
from customer_store import Error as ServiceError
from customer_store import protect

VIDEO = {'.mp4','.mov','.mkv','.m4v','.webm'}
AUDIO = {'.wav','.mp3','.m4a','.aac','.ogg','.flac','.webm','.mp4'}


def media_path(srv, value, extensions=None):
    value = str(value or '')
    if re.fullmatch(r'/api/creator/library/media/[a-f0-9]{32}',value):
        import avatar_library
        path=avatar_library.resolve_path(avatar_library.operator_store(srv),avatar_library.OPERATOR,value.rsplit('/',1)[-1],True)
        if extensions and path.suffix.lower() not in extensions:raise ValueError('素材库类型不适合当前操作。')
        return path
    if not value or '\\' in value or '?' in value or '#' in value:
        raise ValueError('请先选择本项目素材。')
    if value.startswith('/api/projects/'):
        match=re.fullmatch(r'/api/projects/([a-f0-9]{32})/assets/([a-f0-9]{64}\.[a-z0-9]+)',value)
        if not match:raise ValueError('项目素材路径无效。')
        value='/projects/'+match[1]+'/assets/'+match[2]
    relative = Path(value.lstrip('/'))
    if relative.is_absolute() or '..' in relative.parts or relative.parts[0] not in {'uploads','results','projects'}:
        raise ValueError('素材路径无效。')
    root = Path(srv.ROOT).resolve(); path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file() or (extensions and path.suffix.lower() not in extensions):
        raise ValueError('素材不存在或格式不支持，请重新上传。')
    return path


def ref(srv, path):
    library=(Path(srv.ROOT)/'customer-data/library-media/operator').resolve()
    resolved=Path(path).resolve()
    if resolved.is_relative_to(library) and re.fullmatch(r'[a-f0-9]{32}\.[a-z0-9]+',resolved.name):
        return '/api/creator/library/media/'+resolved.stem
    return '/' + Path(path).resolve().relative_to(Path(srv.ROOT).resolve()).as_posix()


def probe(srv, path):
    p = subprocess.run([srv.FFPROBE,'-v','error','-protocol_whitelist','file,pipe','-show_format','-show_streams','-of','json',str(path)],capture_output=True,timeout=45)
    if p.returncode: raise ValueError('无法读取媒体，请换一个可播放的文件。')
    data = json.loads(p.stdout); streams = data.get('streams',[])
    v = next((s for s in streams if s['codec_type']=='video'),{})
    audio = next((s for s in streams if s['codec_type']=='audio'),{})
    def positive(value):
        try:
            number=float(value)
            return number if math.isfinite(number) and number>0 else None
        except (TypeError,ValueError,OverflowError):return None
    def ratio(value):
        try:
            parts=str(value).split('/')
            return positive(float(parts[0])/float(parts[1])) if len(parts)==2 else positive(value)
        except (ValueError,ZeroDivisionError,OverflowError):return None
    video_fps=ratio(v.get('avg_frame_rate')) or ratio(v.get('r_frame_rate'))
    video_duration=positive(v.get('duration'))
    if video_duration is None and positive(v.get('duration_ts')) and ratio(v.get('time_base')):
        video_duration=positive(v['duration_ts'])*ratio(v['time_base'])
    if video_duration is None and positive(v.get('nb_frames')) and video_fps:
        video_duration=positive(v['nb_frames'])/video_fps
    # Phones can store landscape pixels with a 90-degree presentation matrix.
    rotation=next((s['rotation'] for s in v.get('side_data_list',[]) if 'rotation' in s),v.get('tags',{}).get('rotate',0))
    try:
        quarter_turn=round(float(rotation)) % 360 in (90,270)
    except (TypeError, ValueError, OverflowError):
        quarter_turn=False
    display_width,display_height=v.get('width',0),v.get('height',0)
    if quarter_turn:
        display_width,display_height=display_height,display_width
    return {'duration': float(data.get('format',{}).get('duration') or 0), 'width':v.get('width',0),'height':v.get('height',0),
            'display_width':display_width,'display_height':display_height,
            'has_audio':bool(audio), 'audio_sample_rate':positive(audio.get('sample_rate')), 'has_video':bool(v),
            'video_duration':video_duration,'video_fps':video_fps}


def fingerprint(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()


def validate_cues(items, duration=None):
    if not isinstance(items,list) or len(items)>2000: raise ValueError('字幕格式无效或超过2000句。')
    out=[]; previous=0
    for i,item in enumerate(items):
        if not isinstance(item,dict): raise ValueError('字幕行无效。')
        start,end=float(item.get('start',-1)),float(item.get('end',-1)); text=item.get('text','')
        if not all(math.isfinite(v) for v in (start,end)) or start<previous-.015 or start<0 or end<=start:
            raise ValueError(f'第{i+1}句起止时间无效或与上一句重叠。')
        if duration is not None and end>duration+.08: raise ValueError(f'第{i+1}句超出成片时长。')
        if not isinstance(text,str) or not text.strip() or len(text)>500: raise ValueError(f'第{i+1}句文字无效。')
        out.append({'start':round(start,3),'end':round(end,3),'text':text.strip()});previous=end
    return out


def srt(cues):
    def stamp(t):
        ms=round(t*1000);return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'
    return '\n\n'.join(f'{i+1}\n{stamp(c["start"])} --> {stamp(c["end"])}\n{c["text"]}' for i,c in enumerate(cues))+'\n'


def parse_srt(text):
    if not isinstance(text,str) or len(text)>200000: raise ValueError('字幕文件过大。')
    out=[]
    for block in re.split(r'\n\s*\n',text.replace('\r','').strip().lstrip('\ufeff')):
        lines=block.splitlines()
        if lines and re.fullmatch(r'\d+',lines[0].strip()):lines=lines[1:]
        if not lines:continue
        m=re.fullmatch(r'(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})',lines[0].strip())
        if not m or len(lines)<2:raise ValueError('SRT时间格式错误。')
        x=list(map(int,m.groups()))
        if any(x[i]>=60 for i in (1,2,5,6)):raise ValueError('SRT分秒范围错误。')
        out.append({'start':x[0]*3600+x[1]*60+x[2]+x[3]/1000,'end':x[4]*3600+x[5]*60+x[6]+x[7]/1000,'text':' '.join(lines[1:])})
    return validate_cues(out)


def engines():
    cache=Path.home()/'.cache/huggingface/hub'
    models=[]
    runtime_python=''
    runtime=Path(__file__).resolve().parent.parent/'promo-script-runtime.json'
    if runtime.is_file():
        try:
            configured=json.loads(runtime.read_text(encoding='utf-8'));candidate=Path(configured['asr_model']);runtime_python=str(configured['asr_python'])
            if all((candidate/f).is_file() for f in ('model.bin','config.json','tokenizer.json','vocabulary.txt')) and (candidate/'model.bin').stat().st_size>10000000:models.append(candidate)
        except (KeyError,TypeError,ValueError,OSError):runtime_python=''
    for name in ('small','base','tiny'):
        for candidate in (cache/f'models--Systran--faster-whisper-{name}'/'snapshots').glob('*'):
            if all((candidate/f).is_file() for f in ('model.bin','config.json','tokenizer.json','vocabulary.txt')) and (candidate/'model.bin').stat().st_size>10000000:
                models.append(candidate)
    candidates=[runtime_python,sys.executable,os.environ.get('FX_MEDIA_PYTHON',''),str(Path.home()/'AppData/Local/Programs/Python/Python312/python.exe')]
    worker=None
    for candidate in dict.fromkeys(candidates):
        if not candidate or not Path(candidate).is_file():continue
        try:
            p=subprocess.run([candidate,'-c','import faster_whisper'],capture_output=True,timeout=20)
            if not p.returncode:worker=candidate;break
        except (OSError,subprocess.TimeoutExpired):pass
    return {'python':worker,'model':str(models[0]) if models else None}


_WINDOWS_ASR=None
def windows_asr_ready():
    global _WINDOWS_ASR
    if _WINDOWS_ASR is None:
        try:
            p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"Add-Type -AssemblyName System.Speech; [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | ForEach-Object {$_.Culture.Name}"],capture_output=True,timeout=20)
            _WINDOWS_ASR=b'zh-CN' in p.stdout
        except (OSError,subprocess.TimeoutExpired):_WINDOWS_ASR=False
    return _WINDOWS_ASR


_LOCAL_TTS=None
def local_tts_ready():
    global _LOCAL_TTS
    if _LOCAL_TTS is None:
        if os.name!='nt':_LOCAL_TTS=False
        else:
            try:
                p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; try {$s.GetInstalledVoices() | ForEach-Object {$_.VoiceInfo.Name}} finally {$s.Dispose()}"],capture_output=True,timeout=20)
                _LOCAL_TTS=b'Microsoft Huihui Desktop' in p.stdout
            except (OSError,subprocess.TimeoutExpired):_LOCAL_TTS=False
    return _LOCAL_TTS


_ENGINES=None
def available_engines():
    global _ENGINES
    if _ENGINES is None:_ENGINES=engines()
    return _ENGINES


def worker(srv, job, request, python=None, *, timeout=900):
    directory=Path(srv.UPLOADS)/'creator-work';directory.mkdir(exist_ok=True)
    source=directory/(job['id']+'-request.json');result=directory/(job['id']+'-response.json')
    source.write_text(json.dumps(request,ensure_ascii=False),encoding='utf-8')
    p=subprocess.run([python or sys.executable,str(Path(__file__).with_name('creator_media_worker.py')),str(source),str(result)],capture_output=True,timeout=timeout)
    if p.returncode or not result.exists():raise ValueError('媒体引擎运行失败，请检查本机依赖。')
    data=json.loads(result.read_text(encoding='utf-8'))
    if not data.get('ok'):raise ValueError(data.get('message') or '媒体引擎失败。')
    return data


def multipart(fields, files):
    boundary='fx-'+uuid.uuid4().hex;body=bytearray()
    for k,v in fields.items():body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k,p in files.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="input{p.suffix}"\r\nContent-Type: {mimetypes.guess_type(str(p))[0] or "application/octet-stream"}\r\n\r\n'.encode());body.extend(p.read_bytes());body.extend(b'\r\n')
    body.extend(f'--{boundary}--\r\n'.encode());return bytes(body),f'multipart/form-data; boundary={boundary}'


def remote_json(url, headers, payload=None, raw=None, content_type=None):
    data=raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
    headers=dict(headers)
    if data is not None:headers['Content-Type']=content_type or 'application/json'
    try:
        with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers),timeout=180) as r:return json.load(r)
    except urllib.error.HTTPError as exc:raise ValueError(f'服务返回HTTP {exc.code}，请检查专用Key、额度和模型权限；未自动重试。') from None
    except (OSError,ValueError):raise ValueError('服务响应失败或超时；如已返回任务编号，请继续查询，勿重复提交。') from None


def minimax_check(data):
    base=data.get('base_resp') or {}
    if base.get('status_code'):raise ValueError(f'MiniMax拒绝请求（{base["status_code"]}），请检查账户权限和额度。')


def task_tts(srv, job, p, key=''):
    text=str(p.get('text') or '').strip()
    if not text or len(text)>8000:raise ValueError('请填写1～8000字的实际旁白。')
    provider=p.get('provider','local');speed=float(p.get('speed',1))
    if not .5<=speed<=2:raise ValueError('语速须为0.5～2。')
    name='voice-'+job['id']+('.wav' if provider=='local' else '.mp3');output=Path(srv.RESULTS)/name
    if provider=='natural':
        import natural_voice
        if speed!=1:raise ValueError('本机自然配音当前使用原始语速，请将语速设为1。')
        speaker=p.get('voice_id','Serena')
        if speaker not in {'Serena','Vivian','Uncle_fu','Dylan'}:raise ValueError('请选择已配置的四种本机音色。')
        engine=natural_voice.runtime(srv)
        if not engine or engine.get('mode')!='local-qwen':raise ValueError('本机自然配音未就绪，未转交其他服务。')
        payload=natural_voice.validate({'text':text,'speaker':speaker,'style':p.get('style','natural')})
        return natural_voice.execute(srv,job,payload)
    if provider=='local':
        data=worker(srv,job,{'action':'tts_local','text':text,'rate':max(-5,min(5,round((speed-1)*6))),'output':str(output)})
    elif provider=='minimax':
        if not key:raise ValueError('请填写MiniMax官方语音Key。')
        voice=str(p.get('voice_id') or 'female-shaonv')
        if p.get('voice_profile_id'):
            import avatar_library
            profile=avatar_library.get_entry(avatar_library.operator_store(srv),avatar_library.OPERATOR,p['voice_profile_id'])
            if profile['kind']!='voice_clone' or profile.get('provider')!='minimax':raise ValueError('请选择已完成克隆的客户音色。')
            fingerprint=hashlib.sha256(('minimax:'+key).encode()).hexdigest()
            if profile.get('provider_key_fingerprint') and profile['provider_key_fingerprint']!=fingerprint:
                raise ValueError('此音色属于另一份语音服务配置，请使用创建时的同一账户。')
            voice=profile['voice_id']
        response=remote_json('https://api.minimax.cn/v1/t2a_v2',{'Authorization':'Bearer '+key},{'model':'speech-2.8-hd','text':text,'stream':False,'voice_setting':{'voice_id':voice,'speed':speed,'vol':1,'pitch':0},'audio_setting':{'sample_rate':32000,'format':'mp3','channel':1}})
        minimax_check(response)
        try:audio=bytes.fromhex(response['data']['audio'])
        except (KeyError,ValueError,TypeError):raise ValueError('语音服务未返回音频。')
        output.write_bytes(audio);data={'engine':'MiniMax语音：'+voice}
    else:raise ValueError('语音服务无效。')
    duration=probe(srv,output)['duration']
    if provider=='minimax' and p.get('voice_profile_id'):
        avatar_library.mark_activated(avatar_library.operator_store(srv),avatar_library.OPERATOR,p['voice_profile_id'])
    return {'ok':True,'url':ref(srv,output),'duration':duration,'text_hash':hashlib.sha256(text.encode()).hexdigest(),'engine':data['engine']}


def task_clone(srv, job, p, key=''):
    if not key:raise ValueError('请填写MiniMax官方语音Key。')
    sample=media_path(srv,p.get('sample'),AUDIO);seconds=probe(srv,sample)['duration']
    if not 10<=seconds<=300 or sample.stat().st_size>20*1024*1024 or sample.suffix.lower() not in {'.wav','.mp3','.m4a'}:
        raise ValueError('克隆样本须为10秒～5分钟的MP3/M4A/WAV，且不超过20MB。')
    if p.get('consent') is not True:raise ValueError('请确认已获得客户声音使用授权。')
    raw,ct=multipart({'purpose':'voice_clone'},{'file':sample})
    uploaded=remote_json('https://api.minimax.cn/v1/files/upload',{'Authorization':'Bearer '+key},raw=raw,content_type=ct);minimax_check(uploaded)
    file_id=(uploaded.get('file') or {}).get('file_id')
    if not file_id:raise ValueError('声音样本上传未返回文件编号。')
    voice_id='FxVoice'+uuid.uuid4().hex
    data=remote_json('https://api.minimax.cn/v1/voice_clone',{'Authorization':'Bearer '+key},{'file_id':file_id,'voice_id':voice_id,'need_noise_reduction':True,'need_volume_normalization':True});minimax_check(data)
    return {'ok':True,'voice_id':voice_id,'provider':'minimax','sample_hash':fingerprint(sample),
            'provider_key_fingerprint':hashlib.sha256(('minimax:'+key).encode()).hexdigest(),
            'message':'音色已创建，请生成新台词试听并核对相似度；创建成功不等于音质合格。'}


def task_asr(srv, job, p):
    source=media_path(srv,p.get('source'),AUDIO|VIDEO)
    if not probe(srv,source)['has_audio']:raise ValueError('这段素材没有声音。')
    engine=available_engines()
    job['message']='正在本机识别人声与逐句时间…'
    duration=probe(srv,source)['duration']
    if engine['python'] and engine['model']:
        request={'action':'asr','input':str(source),'model':engine['model']}
        if p.get('promo_word_times') is True:
            request['promo_word_times']=True
        data=worker(srv,job,request,engine['python'])
    elif windows_asr_ready():
        wave=Path(srv.UPLOADS)/('asr-'+job['id']+'.wav')
        subprocess.run([srv.FFMPEG,'-v','error','-i',str(source),'-vn','-ar','16000','-ac','1','-c:a','pcm_s16le',str(wave)],check=True,capture_output=True,timeout=120)
        out=Path(srv.UPLOADS)/('asr-'+job['id']+'-windows.json')
        data=worker(srv,job,{'action':'asr_windows','input':str(wave),'output':str(out)})
    else:raise ValueError('本机字幕识别模型未就绪，可导入SRT或手动编辑时间表。')
    cues=validate_cues(data['cues'],duration)
    if not cues:raise ValueError('未识别到清晰人声，请换清晰录音或导入SRT。')
    out=Path(srv.RESULTS)/('captions-'+job['id']+'.srt');out.write_text(srt(cues),encoding='utf-8-sig')
    result={'ok':True,'cues':cues,'url':ref(srv,out),'basis':data['basis'],'source_hash':fingerprint(source),'source':ref(srv,source)}
    times=data.get('promo_word_times')
    if p.get('promo_word_times') is True and isinstance(times,list) and len(times)==len(cues):
        result['promo_word_times']=times
    return result


def match_talk_cues(cues, speech):
    """Offer small text fixes against the written script, never change ASR times."""
    from customer_media import align_reference
    from difflib import SequenceMatcher
    cues = validate_cues(cues)
    if not isinstance(speech, str) or not speech.strip() or len(speech) > 4000 or not cues:
        raise ValueError('请先填写原台词，并识别当前视频的人声。')
    def letters(text):
        return ''.join(ch.lower() for ch in text if ch.isalnum())
    spoken = letters(''.join(cue['text'] for cue in cues))
    script = letters(speech)
    mismatch = '台词与录音差异较大，请逐句试听校对。已保留现有字幕。'
    if (not script or len(script)>1000 or len(spoken)>1500 or
            SequenceMatcher(None, spoken, script, autojunk=False).ratio() < (.85 if len(script)<=25 else .90)):
        raise ValueError(mismatch)
    result, ok = align_reference(cues, speech.strip())
    if not ok or len(result)!=len(cues):
        raise ValueError(mismatch)
    for before, after in zip(cues, result):
        if not letters(after['text']) or abs(len(letters(before['text']))-len(letters(after['text'])))>2:
            raise ValueError(mismatch)
    # When Whisper ended one character into the next phrase, keep that word together.
    for first, second in zip(result, result[1:]):
        if second['start']-first['end'] > .12:
            continue
        tail = re.search(r'(?<=[，。；！？、,!?])([\u4e00-\u9fff])$',first['text'])
        if tail:
            second['text']=tail[1]+second['text']
            first['text']=first['text'][:-1]
    return validate_cues(result)


def task_render(srv,job,p):
    main=media_path(srv,p.get('main'),VIDEO);info=probe(srv,main)
    cues=validate_cues(p.get('cues',[]),info['duration'])
    if not info['has_audio']:raise ValueError('主视频没有音轨；请先生成带声音的视频或上传已有口播。')
    if cues and p.get('caption_source_hash')!=fingerprint(main):raise ValueError('字幕对应的视频已变化，请重新识别或试听后重新确认字幕。')
    # Ignore caller output paths and unknown render options.
    payload={'main':str(main),'ratio':p.get('ratio') or 'source','layout':'full','keep_framing':True,'title':str(p.get('title',''))[:80],
             'subtitle':str(p.get('subtitle',''))[:80],'wanggan':str(p.get('template','')),'sfx':bool(p.get('sfx',False)),
             'captions':{'enabled':bool(cues),'cues':cues,'timing_basis':'verified_cues'},'creator_strict_cues':True,'no_auto_translate':True}
    if 'talk_overlay' in p:
        payload['talk_overlay'] = wanggan.talk_overlay(p['talk_overlay'])
        if not payload['wanggan'] and (payload['talk_overlay'] or payload['title'].strip() or payload['subtitle'].strip()):
            payload['wanggan'] = 'wg-visit'
    if 'talk_caption_layout' in p:
        if p['talk_caption_layout'] not in ('clear','large','template'):
            raise ValueError('请选择已有的口播字幕版式。')
        if p['talk_caption_layout']!='template':
            payload['talk_caption_layout']=p['talk_caption_layout']
    if 'caption_look' in p:
        render.caption_look(p['caption_look'])
        payload['creator_caption_look'] = p['caption_look']
    if 'title_look' in p:
        payload['creator_title_look'] = wanggan.title_typography({}, p['title_look'])
    if (not cues or 'title_look' in p) and not payload['wanggan'] and (payload['title'].strip() or payload['subtitle'].strip()):
        payload['wanggan'] = 'wg-visit'
    if p.get('preview'):
        payload['trim']=min(3,info['duration']);payload['captions']['cues']=[{**c,'end':min(c['end'],payload['trim'])} for c in cues if c['start']<payload['trim']]
    score = p.get('talk_music_plan')
    if bool(p.get('music')) + bool(p.get('music_preset')) + (score is not None) > 1:
        raise ValueError('请只选一种配乐方式。')
    if p.get('music') or p.get('music_preset'):
        from music_catalog import resolve_preset
        source = resolve_preset(p['music_preset']) if p.get('music_preset') else media_path(srv,p['music'],AUDIO)
        volume = float(p.get('music_volume', .14))
        if not 0 <= volume <= .5:
            raise ValueError('音乐音量须为 0～50%。')
        if volume > 0:
            payload.update(bgm=str(source), bgm_volume=volume)
    from contextlib import ExitStack
    with ExitStack() as stack:
        if score is not None:
            import promo_score
            volume = float(p.get('music_volume', .14))
            if not 0 <= volume <= .5:
                raise ValueError('音乐音量须为 0～50%。')
            if volume > 0:
                job['message']='正在拼接分段配乐…'
                folder = stack.enter_context(tempfile.TemporaryDirectory(prefix='talk-score-'))
                bed = Path(folder) / 'mix.wav'
                promo_score.render_music_bed(score, info['duration'], bed, srv.FFMPEG)
                payload.update(bgm=str(bed), bgm_volume=volume)
        r=render.RenderJob(srv,payload,job)
        try: result=r.run()
        finally: r.cleanup()
    if result.get('ok'):
        result['source_hash']=fingerprint(main)
        if cues and not p.get('preview'):
            path=Path(srv.RESULTS)/('captions-'+job['id']+'.srt');path.write_text(srt(cues),encoding='utf-8-sig')
            result['srt_url']=ref(srv,path)
    return result


def task_cover(srv,job,p):
    import cover
    main=media_path(srv,p.get('main'),VIDEO)
    if not 0<=float(p.get('frame_at',1))<probe(srv,main)['duration']:raise ValueError('封面取帧时间超出成片，请调整。')
    ratio = p.get('ratio') or 'source'
    size = render.source_canvas(render.probe(srv.FFPROBE, srv.FFMPEG, main)) if ratio == 'source' else None
    data=cover.render(srv,{'source':'frame','main':str(main),'frame_at':float(p.get('frame_at',1)),
                         'template':p.get('template') or 'ink-gold-bl','title':str(p.get('title',''))[:80],
                         'subtitle':str(p.get('subtitle',''))[:120],'ratio':ratio,'fmt':'jpg'}, size=size)
    data['source_hash']=fingerprint(main);return data


def clean_flow(raw):
    if not isinstance(raw,dict):raise ValueError('制作流程格式无效。')
    names={'step','route','speech','title','subtitle','tags','goal','audience','seconds','industry','merchant','facts','voice_id','tts_provider','speed','ratio','template','music_volume','sfx','audio','audio_text_hash','video','effective_video','rendered','cover','srt_url','caption_source_hash','caption_source','caption_basis','remote_id','job_id','job_action','job_binding','draft_version','music','video_has_audio','preview_video','remote_binding','cover_template','frame_at','voice_text','voice_speaker','voice_style','voice_job','voice_binding','voice_audio_binding','script_job','script_binding','script_source_binding','script_drafts','script_selected','script_seconds','script_fit_timing'}
    names.update({'title_suggestions','title_binding','title_basis','title_transcript','title_source_hash','title_request_mode','title_observations','auto_seconds'})
    names.update({'promo_reference_summary', 'promo_reference_guidance'})
    names.update({'avatar_id','voice_profile_id','voice_sample','voice_sample_id','clone_job_id','audio_reviewed_binding','talk_voice_style','talk_audio_style',
                  'remote_provider','remote_job_id','lip_uncertain_binding'})
    names.update({'promo_merchant_id','promo_strategy','quickmix_goal','quickmix_audio_mode','promo_voice_source','promo_library_ids','promo_categories','promo_title','promo_subtitle','promo_template','promo_voice_review','promo_speech'})
    names.update({'music_preset','script_mode','voice_performance','promo_caption_look','promo_title_look','photo_generated','photo_generated_ready','captions_enabled'})
    names.update({'talk_music_plan','talk_music_mode','talk_caption_layout'})
    if raw.get('talk_caption_layout','clear') not in ('clear','large','template'):
        raise ValueError('口播字幕版式无效。')
    out={}
    for k in names:
        if k in raw:
            if isinstance(raw[k],(str,int,float,bool)) and len(str(raw[k]))<=16000:out[k]=raw[k]
            else:raise ValueError('制作字段格式无效。')
    for k in ('audio','video','effective_video','rendered','cover','srt_url','caption_source','music','preview_video','voice_sample'):
        if out.get(k) and (not str(out[k]).startswith(('/uploads/','/results/','/api/projects/','/api/creator/library/media/')) or '..' in str(out[k]) or '\\' in str(out[k])):raise ValueError('制作素材路径无效。')
    if out.get('photo_generated') and not re.fullmatch(r'/results/[\w-]+\.mp4', str(out['photo_generated'])):
        raise ValueError('生成原片路径无效。')
    if out.get('photo_generated_ready') is not None and type(out['photo_generated_ready']) is not bool:
        raise ValueError('生成原片状态无效。')
    if 'captions_enabled' in out and type(out['captions_enabled']) is not bool:
        raise ValueError('人声字幕开关状态无效。')
    if raw.get('photo_job') is not None:
        pending = raw['photo_job']
        if (not isinstance(pending, dict)
            or not re.fullmatch(r'(?:series|photo)-[0-9a-f]{32}', str(pending.get('id', '')))
            or not re.fullmatch(r'[0-9a-f]{64}', str(pending.get('fingerprint', '')))
            or type(pending.get('startedAt')) is not int):
            raise ValueError('照片口播任务记录无效。')
        out['photo_job'] = {field: pending[field] for field in ('id', 'startedAt', 'fingerprint')}
    if 'talk_overlay' in raw:
        out['talk_overlay'] = wanggan.talk_overlay(raw['talk_overlay'])
    if 'promo_angle' in raw:
        import promo_angles
        if angle := promo_angles.valid(raw.get('promo_angle')):
            out['promo_angle'] = angle
    if 'creative_template' in raw:
        import creative_presets
        out['creative_template'] = creative_presets.validate(raw['creative_template'])
    if 'creative_roles' in raw:
        import creative_presets
        out['creative_roles'] = creative_presets.recipe(raw['creative_roles'])
    if 'promo_template_fields' in raw:
        import creative_presets
        # Each template has its own draft, including named copies of a base template.
        drafts = raw['promo_template_fields']
        if not isinstance(drafts, dict) or len(drafts) > 100:
            raise ValueError('请检查本片的模板资料。')
        saved = {}
        for slot, answers in drafts.items():
            if not isinstance(slot, str) or not re.fullmatch(r'[a-z0-9-]+(?::[^\x00\r\n]{1,36})?', slot):
                raise ValueError('模板名称无效。')
            clean = creative_presets.template_fields(slot.partition(':')[0], answers)
            if clean:
                saved[slot] = clean
        if saved:
            out['promo_template_fields'] = saved
    out['cues']=validate_cues(raw.get('cues',[]));return out


def script_writer_status(store):
    import assistant_chat
    provider = assistant_chat.provider(store, assistant_chat.OPERATOR)
    label = ('本机 AI · 使用当前 Codex 账号额度' if provider['mode'] == 'local_codex'
             else provider['provider_label'])
    return {'ready':provider['ready'],'mode':provider['mode'],'label':label,'reason':provider['reason']}


def script_brief(raw):
    brief = {}
    for field, limit in (('topic', 4000), ('merchant', 200), ('industry', 100), ('audience', 500),
                         ('style', 100), ('facts', 8000)):
        value = raw.get(field, '')
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError('口播资料过长或格式无效，请精简后再试。')
        brief[field] = value.strip()
    seconds = raw.get('seconds') or 30
    if type(seconds) is not int or not 4 <= seconds <= 180:
        raise ValueError('目标时长请填 4～180 秒的整数。')
    brief['seconds'] = seconds
    return brief


def script_prompt(brief):
    import llm
    brief = dict(brief)
    if brief['merchant']:
        brief['facts'] = ('门店或账号名：' + brief['merchant'] + '\n' + brief['facts']).strip()
    return llm.SYSTEM + '\n\n' + llm.build_prompt(brief)


def write_script(store, raw):
    import assistant_chat
    import llm
    brief = script_brief(raw)
    provider = assistant_chat.provider(store, assistant_chat.OPERATOR)
    if not provider['ready']:
        raise ServiceError(provider['reason'], 409)
    reply = assistant_chat.generate(store, assistant_chat.OPERATOR, {
        'messages': [],
        'message': script_prompt(brief),
        'service_fingerprint':provider['fingerprint'],
    })
    return script_result(llm.to_json(reply))


def script_result(draft):
    script = draft.get('script') if isinstance(draft, dict) else None
    if not isinstance(script, str) or not script.strip() or len(script) > 4000:
        raise ServiceError('AI 未返回可直接朗读的文案，原稿已保留。可稍后重试。', 502)
    title, tags = draft.get('title'), draft.get('tags')
    return {'script':script.strip(),
            'title':title.strip()[:80] if isinstance(title, str) else '',
            'tags':[tag.strip()[:40] for tag in tags[:10] if isinstance(tag, str) and tag.strip()]
                   if isinstance(tags, list) else []}


def options(srv):
    import cover,wanggan,customers
    import creator_titles,promo_script
    import natural_voice,avatar_library,promo_library
    natural=natural_voice.runtime(srv)
    engine=available_engines()
    writer = script_writer_status(customers.store_for(srv))
    return {'ok':True,'preview_instance':os.environ.get('FX_CREATOR_PREVIEW')=='1','asr_ready':bool(engine['model'] and engine['python']) or windows_asr_ready(),'asr_engine':'Whisper' if engine['model'] and engine['python'] else 'Windows系统中文识别' if windows_asr_ready() else '未就绪','local_tts_ready':local_tts_ready(),
            'llm_ready':writer['ready'],'script_writer':writer,'templates':wanggan.templates(),'covers':cover.templates(),
            'caption_fonts':[{'id':key,'name':font[0],'bold':font[3]} for key,font in render.CAPTION_FONTS.items()
                             if (wanggan.FONTS / font[2]).is_file()],
            'title_fonts':[{'id':key,'name':font[0],'weight':font[3]} for key,font in wanggan.TITLE_FONTS.items()
                           if (wanggan.FONTS / font[2]).is_file()],
            'title_recommendations_version':creator_titles.VERSION,'title_recommendations_ready':bool(promo_script.executable()),
            'avatar_library_version':avatar_library.VERSION,'natural_tts_ready':bool(natural and natural.get('mode')=='local-qwen'),
            'promo_library_version':promo_library.VERSION,'promo_workflow_version':'20261118-2',
            'natural_voices':[{'id':key,'name':natural_voice.SPEAKERS[key][0],'preview_url':'/static/voice-previews/'+key+'.wav'} for key in ('Serena','Vivian','Uncle_fu','Dylan')] if natural and natural.get('mode')=='local-qwen' else [],
            'voice_clone':{'provider':'MiniMax官方','configured':bool(os.environ.get('MINIMAX_API_KEY')),'requires_key':True}}


def task_titles(srv,job,p):
    import creator_titles
    return creator_titles.run(srv,job,p)


def register():
    for kind in ('tts','asr','creator-render','creator-cover','voice-clone'):
        taskqueue.KINDS[kind]={'label':{'tts':'旁白生成','asr':'语音字幕','creator-render':'字幕包装','creator-cover':'项目封面','voice-clone':'客户音色'}[kind],'concurrency':1,'retry':0}
        # No recovered paid task is resubmitted without its transient key.
        taskqueue.register(kind,lambda srv,job,p:{'ok':False,'message':'请在制作项目中重新提供服务Key；保留远程编号可继续查询，勿重发。'})
    import creator_cosyvoice
    taskqueue.KINDS['promo-cosy-tts']={'label':'门店宣传片 · 百炼旁白','concurrency':1,'retry':0}
    taskqueue.register('promo-cosy-tts', creator_cosyvoice.run_job)
    import creator_cosyvoice_clone
    taskqueue.KINDS['promo-cosy-clone']={'label':'门店宣传片 · 创建我的音色','concurrency':1,'retry':0}
    taskqueue.register('promo-cosy-clone', creator_cosyvoice_clone.run_job)
    import creator_minimax
    taskqueue.KINDS[creator_minimax.KIND]={'label':creator_minimax.LABEL,'concurrency':1,'retry':0}
    taskqueue.register(creator_minimax.KIND, creator_minimax.run_job)
    taskqueue.KINDS['creator-titles']={'label':'口播标题推荐','concurrency':1,'retry':0}
    taskqueue.register('creator-titles',task_titles)
    import promo_template_writer
    taskqueue.KINDS[promo_template_writer.KIND]={'label':promo_template_writer.LABEL,'concurrency':1,'retry':0}
    taskqueue.register(promo_template_writer.KIND,promo_template_writer.run_job)


register()
def handle(srv,handler,path,p=None):
    try:
        if handler.command == 'GET' and path == '/api/creator/media-preview':
            import browser_preview
            import customers
            customers.safe_origin(handler)
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
            source = browser_preview.operator_source(srv, query.get('source', [''])[0])
            return browser_preview.send(srv, handler, source, source.name)
        if path=='/api/creator/assistant' or path.startswith('/api/creator/assistant/'):
            return handler.send_data(410, {'ok':False, 'message':'AI 对话功能已移除。'})
        if path == '/api/creator/promo-narration':
            import creator_cosyvoice
            return creator_cosyvoice.handle(srv, handler, p)
        if path=='/api/creator/library' or path.startswith('/api/creator/library/'):
            import avatar_library
            return avatar_library.handle_operator(srv,handler,path,p)
        if path=='/api/creator/options':return handler.send_data(200,options(srv))
        if handler.command == 'GET' and path.startswith('/api/creator/caption-font/'):
            key = path.rsplit('/', 1)[-1]
            font = render.CAPTION_FONTS.get(key) or wanggan.TITLE_FONTS.get(key)
            if font and (file := wanggan.FONTS / font[2]).is_file():
                return handler.send_data(200, file.read_bytes(), 'font/otf', cache=86400)
            return handler.send_data(404, {'ok':False,'message':'此字体不可用。'})
        if path=='/api/creator/upload':
            fields,files=handler.read_multipart();item=(files or {}).get('file')
            if not item:raise ValueError('请选择素材文件。')
            name,blob=item;ext=Path(name).suffix.lower()
            if ext in {'.heic', '.heif'}:
                from photo_upload import convert_heic_photo
                converted_name, converted, width, height = convert_heic_photo(name, blob)
                uploads = Path(srv.UPLOADS)
                original = uploads / ('photo-' + hashlib.sha256(blob).hexdigest() + ext)
                target = uploads / ('photo-' + hashlib.sha256(converted).hexdigest() + '.jpg')
                if not original.exists():original.write_bytes(blob)
                if not target.exists():target.write_bytes(converted)
                return handler.send_data(200, {'ok':True, 'url':ref(srv,target), 'name':converted_name,
                                               'hash':fingerprint(target), 'width':width, 'height':height,
                                               'original_url':ref(srv,original), 'original_name':Path(name).name,
                                               'converted':True})
            if ext not in AUDIO|VIDEO or not blob:raise ValueError('请上传可播放的视频或音频。')
            out=Path(srv.UPLOADS)/('customer-'+uuid.uuid4().hex+ext);out.write_bytes(blob)
            data=probe(srv,out)
            if not 0<data['duration']<=1800:raise ValueError('素材须为30分钟以内。')
            return handler.send_data(200,{'ok':True,'url':ref(srv,out),'name':Path(name).name,'hash':fingerprint(out),**data})
        if not isinstance(p,dict):raise ValueError('请求内容无效。')
        action=p.get('action')
        if action=='lipsync':
            return handler.send_data(410,{'ok':False,'message':'数字人换词已迁入独立数字人工作台。'})
        if action=='rewrite_promo_template' and path=='/api/creator/action' and handler.command=='POST':
            import promo_template_writer
            return promo_template_writer.handle(srv,handler,p)
        if action=='draft_script' and path=='/api/creator/action' and handler.command=='POST':
            import customers
            customers.safe_origin(handler)
            return handler.send_data(200,{'ok':True,'data':write_script(customers.store_for(srv),p)})
        if action == 'tts' and p.get('provider') == 'cosyvoice':
            raise ValueError('请从门店宣传片的配音步骤使用百炼。')
        if action=='inspect':
            source=media_path(srv,p.get('source'),VIDEO|AUDIO)
            return handler.send_data(200,{'ok':True,'source_hash':fingerprint(source),**probe(srv,source)})
        if action=='parse_srt':return handler.send_data(200,{'ok':True,'cues':parse_srt(p.get('text',''))})
        if action in ('talk_music', 'talk_look') and path=='/api/creator/action' and handler.command=='POST':
            import customers, talk_score
            customers.safe_origin(handler)
            if action == 'talk_music':
                source=media_path(srv,p.get('source'),VIDEO)
                duration=probe(srv,source)['duration']
                cues=validate_cues(p.get('cues',[]),duration)
                if cues and p.get('caption_source_hash')!=fingerprint(source):cues=[]
                return handler.send_data(200,{'ok':True,'plan':talk_score.arrange(srv,duration,p,cues)})
            return handler.send_data(200,{'ok':True,'look':talk_score.recommend(p)})
        if action=='match_talk_cues' and path=='/api/creator/action' and handler.command=='POST':
            import customers
            customers.safe_origin(handler)
            return handler.send_data(200,{'ok':True,'cues':match_talk_cues(p.get('cues'),p.get('speech'))})
        if action=='verify_cues':
            source=media_path(srv,p.get('source'),VIDEO|AUDIO)
            return handler.send_data(200,{'ok':True,'cues':validate_cues(p.get('cues'),probe(srv,source)['duration']),'source_hash':fingerprint(source)})
        functions={'tts':task_tts,'clone':task_clone,'asr':task_asr,'render':task_render,'render_preview':task_render,'cover':task_cover,'titles':task_titles}
        if action not in functions:raise ValueError('未知制作操作。')
        keys={'tts':'MINIMAX_API_KEY','clone':'MINIMAX_API_KEY'}
        key=str(p.pop('api_key','') or os.environ.get(keys.get(action,''),'')).strip()
        # Explicit allowlists prevent credentials and output path injection in persisted jobs.
        if action=='render_preview':p['preview']=True
        allowed={'tts':{'text','provider','voice_id','voice_profile_id','speed','style'},'clone':{'sample','consent'},'asr':{'source'},
                 'render':{'main','cues','caption_source_hash','ratio','title','subtitle','template','music','music_preset','music_volume','sfx','preview','caption_look','title_look'},'render_preview':{'main','cues','caption_source_hash','ratio','title','subtitle','template','music','music_preset','music_volume','sfx','preview','caption_look','title_look'},'cover':{'main','title','subtitle','ratio','template','frame_at'},'titles':{'mode','source','text','merchant','facts','goal','audience','cues','caption_source_hash'}}[action]
        if action in ('render','render_preview'):
            allowed.update({'talk_music_plan','talk_caption_layout','talk_overlay'})
            if 'talk_overlay' in p:
                wanggan.talk_overlay(p['talk_overlay'])
        clean={k:v for k,v in p.items() if k in allowed}
        if action=='asr' and p.get('promo_word_times') is True:
            clean['promo_word_times']=True
        if action=='titles':
            import creator_titles
            clean=creator_titles.validate(clean)
        if action=='clone' or (action=='tts' and clean.get('provider')=='minimax'):
            if not key:raise ValueError('请填写所选服务的专用API Key；本次不会自动提交或计费。')
        fn=functions[action]
        def execute(app,job,params):
            try:return fn(app,job,params,key) if action in {'tts','clone'} else fn(app,job,params)
            except Exception as exc:
                message=str(exc).replace(key,'[已隐藏]') if key else str(exc)
                return {'ok':False,'message':message[:350]}
        kind={'clone':'voice-clone','render':'creator-render','render_preview':'creator-render','cover':'creator-cover','titles':'creator-titles'}.get(action,action)
        job=taskqueue.submit(srv,kind,clean,execute,title=taskqueue.KINDS[kind]['label'])
        return handler.send_data(200,{'ok':True,**job})
    except (ServiceError,ValueError,TypeError,OSError,KeyError,subprocess.SubprocessError) as exc:
        return handler.send_data(getattr(exc,'status',400),{'ok':False,'message':str(exc)[:250]})
