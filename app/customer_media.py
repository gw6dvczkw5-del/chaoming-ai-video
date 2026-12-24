"""Owner-scoped media adapters for the durable customer job queue.

Every task stages only already-authorized assets inside its private workspace.
Outputs never return filesystem paths or operator-project URLs to customers.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
from types import SimpleNamespace

from customer_store import Error, dump
import customer_services

KINDS = {'script','captions','caption_render','cloud_narration','voice_clone'}
VIDEO = {'.mp4','.mov','.webm','.mkv'}


def promo_inputs(store, owner, payload):
    with store.connect() as db:
        clean = store.clean_payload(owner, 'promo', payload, db)
        def path(asset_id):
            return store.asset_path(store.asset(owner, asset_id, clean['project'], db))
        clips = [path(clip['asset']) for clip in clean['clips']]
        voice = path(clean['voice']) if clean.get('voice') else None
        if clean.get('music_preset'):
            from music_catalog import resolve_customer_preset
            music = resolve_customer_preset(clean['music_preset'])
        else:
            music = path(clean['music']) if clean.get('music') else None
    specs = [dict(source_start=c['start'], duration=c['seconds'], caption=c['caption'],
                  transition=c.get('transition','cut')) for c in clean['clips']]
    return clean, clips, specs, voice, music


def check_promo_timing(store, owner, payload, ffprobe):
    import promo
    if not ffprobe:
        raise Error('本机缺少视频检测组件，请联系制作方。', 503)
    clean, clips, specs, voice, _ = promo_inputs(store, owner, payload)
    try:
        # Use the render plan so that quote and render agree, without holding a DB lock.
        _, duration = promo.make_plan('footage', None, clips, specs, 0, voice, ffprobe)
    except (promo.ClipTimingError, promo.NarrationTimingError) as exc:
        raise Error(str(exc)) from None
    except (ValueError, OSError, subprocess.TimeoutExpired):
        raise Error('无法读取所选视频或旁白的时长，请确认素材可播放，或更换素材。') from None
    if clean.get('music_plan'):
        import customer_score
        customer_score.check(clean['music_plan'], duration)


def _number(value, lo, hi, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise Error(label+'超出允许范围。')
    return round(float(value), 3)


def _string(value, limit, label, empty=False):
    if not isinstance(value, str) or len(value)>limit or (not empty and not value.strip()):
        raise Error(label+'格式无效。')
    return value.strip()


def _hash(path):
    import creator
    return creator.fingerprint(path)


def _bound_caption(store, owner, project, payload, db):
    row = db.execute("SELECT result FROM jobs WHERE id=? AND owner=? AND project=? AND kind='captions' AND status='completed'",
                     (payload.get('caption_job'), owner, project)).fetchone()
    result = json.loads(row['result']) if row else {}
    if result.get('source') != payload.get('source') or result.get('source_hash') != payload.get('source_hash'):
        raise Error('字幕须来自本作品已完成的识别任务，请重新识别当前视频。', 409)


def clean_packaging(payload):
    import wanggan
    title=_string(payload.get('promo_title',''),80,'主标题',True)
    subtitle=_string(payload.get('promo_subtitle',''),80,'副标题',True)
    template=payload.get('promo_template','')
    if not isinstance(template,str) or template and template not in wanggan.TEMPLATES:
        raise Error('请选择当前可用的字幕与标题风格。')
    for value in (title,subtitle):
        if any(ord(char)<32 for char in value):raise Error('标题不支持控制字符或换行。')
    return {'promo_title':title,'promo_subtitle':subtitle,'promo_template':template}


def draft_clip_plan(draft,plan,asset_ids):
    lines=draft.get('lines',[])
    if not isinstance(lines,list) or len(lines)!=len(plan) or len(asset_ids)!=len(plan):
        raise Error('推荐逐镜文案与素材数量不一致，请重新推荐；原稿保留。')
    return [{'asset':asset_id,'start':line['source_start'],
             'seconds':planned['duration'],'speech':line['text'],'delivery':line['delivery']}
            for line,planned,asset_id in zip(lines,plan,asset_ids)]


def clean_payload(store, owner, kind, p, db):
    if kind == 'voice_clone':
        import customer_avatar
        return customer_avatar.clean_payload(store,owner,kind,p,db)
    if kind not in KINDS or not isinstance(p, dict):
        raise Error('制作参数无效。')
    project = p.get('project')
    store.project(owner, project, db)
    clean = {'project':project}
    def media(aid):
        row = store.asset(owner, aid, project, db)
        path = store.asset_path(row)
        if row['ext'] not in VIDEO or not path.is_file():
            raise Error('请选择当前作品中可播放的视频。')
        return row['id']
    if kind == 'caption_render' and 'studio_action' in p:
        import customer_studio_jobs
        return customer_studio_jobs.packaging(store, owner, p, db)
    if kind == 'script':
        if 'studio_action' in p:
            import customer_studio_writer
            return customer_studio_writer.validate(store,owner,p,db)
        clips = p.get('clips')
        if not isinstance(clips, list) or not clips:
            raise Error('请先选择视频素材。')
        clean['clips'] = []
        for clip in clips:
            if not isinstance(clip, dict):
                raise Error('镜头参数无效。')
            item={'asset':media(clip.get('asset')),
                  'start':_number(clip.get('start',0),0,3600,'片段起点'),
                  'seconds':_number(clip.get('seconds',3),.5,30,'片段时长')}
            if 'category' in clip:
                import promo_library
                if clip['category'] not in {c['id'] for c in promo_library.CATEGORIES}:raise Error('素材类别无效。')
                item['category']=clip['category']
            clean['clips'].append(item)
        if sum(c['seconds'] for c in clean['clips'])>180:
            raise Error('本次推荐素材不超过180秒。')
        clean['merchant'] = _string(p.get('merchant',''),100,'商家名称',True)
        clean['facts'] = _string(p.get('facts',''),2000,'商家资料',True)
        target=p.get('target_seconds',0)
        clean['target_seconds'] = 0 if type(target) in (int,float) and target==0 else _number(target,4,180,'目标时长')
        strategy=p.get('promo_strategy',p.get('strategy'))
        if strategy is not None:
            if strategy not in {'visit','product','offer','story','service'}:raise Error('宣传目的无效。')
            clean['strategy']=strategy
        if 'creative_template' in p:
            import creative_presets
            try:
                clean['creative_template'] = creative_presets.validate(p['creative_template'])
                if 'creative_roles' in p:
                    clean['creative_roles'] = creative_presets.recipe(p['creative_roles'])
            except ValueError as exc:
                raise Error(str(exc)) from None
        clean['scope'] = p.get('scope','full')
        if clean['scope'] not in {'full','selected'}:
            raise Error('素材参考范围无效。')
    elif kind in {'captions','caption_render'}:
        clean['source'] = media(p.get('source'))
        if kind=='captions':
            clean['reference_text'] = _string(p.get('reference_text',''),500,'旁白原稿',True)
            if not clean['reference_text'] and p.get('promo_word_times') is True:
                clean['promo_word_times']=True
        else:
            import creator
            if p.get('confirmed') is not True:
                raise Error('请先试听并确认字幕文字和时间，再加入成片。')
            source_hash = p.get('source_hash')
            if not isinstance(source_hash,str) or not re.fullmatch(r'[a-f0-9]{64}',source_hash):
                raise Error('字幕来源校验无效，请重新识别。')
            clean.update(source_hash=source_hash,caption_job=p.get('caption_job'),confirmed=True)
            _bound_caption(store,owner,project,clean,db)
            cues = p.get('cues')
            if not isinstance(cues,list) or not 1<=len(cues)<=500:
                raise Error('请提供1～500句已校对的字幕。')
            try:
                clean['cues'] = creator.validate_cues(cues)
            except (ValueError,TypeError,OverflowError):
                raise Error('字幕起止时间、顺序或文字无效，请检查后重试。') from None
            # Cue text is content, never an ASS event/section. Rendering wraps
            # lines itself, so fold incoming physical newlines to plain spaces.
            for cue in clean['cues']:
                cue['text']=' '.join(cue['text'].splitlines()).replace('\t',' ')
                if any(ord(char)<32 for char in cue['text']):
                    raise Error('字幕包含不支持的控制字符。')
            if len(dump(clean['cues']))>180000:
                raise Error('字幕内容过长。')
            clean.update(clean_packaging(p))
            clean['ratio'] = p.get('ratio','9:16')
            if clean['ratio'] not in {'9:16','16:9','1:1'}:
                raise Error('画幅无效。')
    else:
        clean['text'] = _string(p.get('text'),500,'人物台词')
        if p.get('voice_profile_id'):
            if p.get('voice_id'):raise Error('请选择预设音色或本人音色中的一种。')
            import customer_avatar
            profile=customer_avatar.voice_entry(store,owner,p.get('voice_profile_id'))
            clean['voice_profile_id']=profile['id']
        else:
            clean['voice_id'] = _string(p.get('voice_id'),120,'云音色ID')
        clean['speed'] = _number(p.get('speed',1),.5,2,'语速')
        if 'provider' in p:
            import customer_studio_jobs
            customer_studio_jobs.voice_options(clean,p)
    return clean


def quote_metadata(store, kind, clean):
    return customer_services.quote_metadata(store, kind, clean)


def capabilities(store, app):
    import creator
    import music_catalog
    import promo_script
    import wanggan
    config = customer_services.settings(store)
    local_writer = config['writer_mode']=='local_codex'
    writing = bool(promo_script.executable()) if local_writer else bool(config['writer_key'] and config['writer_base_url'] and config['writer_budget_fen'] is not None)
    if writing and local_writer:
        try:
            promo_script.local_vision_options(config)
        except ValueError:
            writing = False
    engine = creator.available_engines()
    asr = bool(engine.get('python') and engine.get('model')) or creator.windows_asr_ready()
    media = bool(getattr(app,'FFMPEG',None) and getattr(app,'FFPROBE',None))
    cloud = bool(config['tts_enabled'] and config['tts_key'] and config['tts_rate_fen_per_1000_chars'] is not None)
    try:
        music = music_catalog.customer_presets()
    except ValueError:
        music = {'tracks': [], 'error': '内置曲库暂不可用，可上传自己的配乐。'}
    import customer_avatar
    return {**customer_avatar.capabilities(config,media),
        'promo_music': music,
        'script':{'ready':writing and media,'provider':'本机写作服务' if local_writer else '百炼独立接口',
                  'reason':('使用当前电脑的已登录写作服务；登录与额度由制作方维护。' if local_writer else '使用制作方配置的百炼视觉写作接口。') if writing and media else '写作服务或视频读取组件尚未配置，可先手动填写台词。'},
        'captions':{'ready':asr and media,'reason':'识别实际声音后校对字幕与时间。' if asr and media else '本机字幕识别组件未就绪，请联系制作方。'},
        'caption_render':{'ready':media,'templates':[{'id':key,'name':value['name'],'desc':value.get('desc','')} for key,value in wanggan.TEMPLATES.items()],'reason':'将已确认的字幕加入视频，原片保留。' if media else '视频处理组件未就绪。'},
        'cloud_narration':{'ready':cloud and media,'provider':config['tts_provider'],'model':config['tts_model'],'voices':config['tts_voices'] if cloud and media else [],
                           'reason':('使用阿里云百炼 CosyVoice 配音。' if config['tts_provider']=='cosyvoice' else '使用独立MiniMax语音接口。') if cloud and media else '制作方尚未配置独立云配音或音频处理组件。'},
    }


class _Progress(dict):
    def __init__(self, jid, report):
        super().__init__(id=jid); self.report=report
    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        if 'progress' in self or 'message' in self:
            self.report(self.get('progress',5), self.get('message','正在处理素材。'))
    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        if key in {'progress','message'}:
            self.report(self.get('progress',5),self.get('message','正在处理素材。'))


def _workspace(store,row,app):
    if not re.fullmatch(r'[a-f0-9]{32}',str(row['id'])):
        raise Error('任务编号无效。')
    # Keep Windows paths below MAX_PATH: owner/project are still checked on
    # every asset lookup; a globally unique job ID is sufficient on disk.
    root=(store.root/'media-work'/row['id']).resolve()
    expected=(store.root/'media-work').resolve()
    if not root.is_relative_to(expected):
        raise Error('任务工作目录无效。')
    for name in ('uploads','results','projects'):
        (root/name).mkdir(parents=True,exist_ok=True)
    return SimpleNamespace(ROOT=root,UPLOADS=root/'uploads',RESULTS=root/'results',
                           STATIC=getattr(app,'STATIC',Path(__file__).parent/'static'),FFMPEG=app.FFMPEG,FFPROBE=app.FFPROBE)


def _stage(store,row,aid,app):
    original=store.asset(row['owner'],aid,row['project'])
    source=store.asset_path(original)
    if not source.is_file():
        raise Error('原始素材已丢失，请重新上传。')
    fingerprint=_hash(source)
    target=app.ROOT/'projects'/row['project']/'assets'/(fingerprint+original['ext'])
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(source,target)
    if _hash(target)!=fingerprint:
        raise Error('素材在读取时发生变化，请重新提交。',409)
    return target,'/api/projects/'+row['project']+'/assets/'+target.name,fingerprint


def _letters(value):
    return ''.join(c.lower() for c in unicodedata.normalize('NFKC',value) if c.isalnum())


def align_reference(cues, reference):
    """Conservative text correction; preserve measured ASR cue times."""
    letters=[(c.lower(),i) for i,c in enumerate(reference) if c.isalnum()]
    heard=[(c,index) for index,cue in enumerate(cues) for c in _letters(cue['text'])]
    n,m=len(letters),len(heard)
    if not n or not m or n>1000 or m>1500:
        return cues,False
    from array import array
    dp=[array('H',range(m+1))]+[array('H',[i]+[0]*m) for i in range(1,n+1)]
    for i in range(1,n+1):
        for j in range(1,m+1):
            dp[i][j]=min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(letters[i-1][0]!=heard[j-1][0]))
    if 1-dp[n][m]/max(n,m)<.72:
        return cues,False
    mapping=[0]*n; i,j=n,m
    while i or j:
        if i and j and dp[i][j]==dp[i-1][j-1]+(letters[i-1][0]!=heard[j-1][0]):
            i-=1;j-=1;mapping[i]=heard[j][1]
        elif i and dp[i][j]==dp[i-1][j]+1:
            i-=1;mapping[i]=heard[max(0,j-1)][1]
        else:
            j-=1
    output=[];start=0
    for index,cue in enumerate(cues):
        following=next((k for k,value in enumerate(mapping) if value>index),None)
        end=len(reference) if following is None else letters[following][1]
        text=reference[start:end].strip()
        if text:output.append({**cue,'text':text})
        start=end
    if _letters(''.join(c['text'] for c in output))!=_letters(reference):
        return cues,False
    return output,True


def execute(store,row,app,report,mark_submitted):
    import creator
    import promo_script
    kind=row['kind']; payload=json.loads(row['payload'])
    if kind == 'voice_clone':
        import customer_avatar
        return customer_avatar.execute(store,row,app,report,mark_submitted)
    # Recheck ownership, source binding and types at execution; never trust a
    # stored job to bypass later account deletion or project changes.
    with store.connect() as db:
        clean=clean_payload(store,row['owner'],kind,payload,db)
    if 'service_fingerprint' in payload:
        clean['service_fingerprint']=payload['service_fingerprint']
    workspace=_workspace(store,row,app)
    job=_Progress(row['id'],report)
    if kind=='caption_render' and 'studio_action' in clean:
        import customer_studio_jobs
        return customer_studio_jobs.finish(store,row,workspace,job,clean)
    if kind=='script':
        config=customer_services.check_current(store,'script',clean)
        if 'studio_action' in clean:
            import customer_studio_writer
            return customer_studio_writer.run(store,row,workspace,job,clean,config,mark_submitted)
        sources=[]
        asset_ids=[clip['asset'] for clip in clean['clips']]
        for clip in clean['clips']:
            _,url,_=_stage(store,row,clip['asset'],workspace)
            sources.append({'url':url,'start':clip['start'],'duration':clip['seconds'],**({'category':clip['category']} if 'category' in clip else {})})
        data={**clean,'sources':sources}
        data=promo_script.validate(data)
        work=workspace.RESULTS/'script';work.mkdir(exist_ok=True)
        images,facts=promo_script.evidence(workspace,job,data,work)
        seconds,plan=promo_script.timing(data,facts)
        budget=max(8,min(500,int(seconds*4.5)));minimum=max(4,min(int(budget*.9),int(seconds*3.4)))
        report(65,'画面与原声已准备，正在推荐两版可直接朗读的台词。')
        if config['writer_mode']=='local_codex':
            # CLI may dispatch a billed remote text call; no automatic retry
            # when acknowledgement or validated output is lost.
            options=promo_script.local_vision_options(config)
            mark_submitted()
            raw=promo_script.call_writer(images,facts,data,work,budget,minimum,seconds,**options)
        else:
            raw=customer_services.cloud_writer(store,clean,images,promo_script.writer_clips(facts,plan),promo_script.schema(len(facts),budget,minimum),seconds,budget,minimum,mark_submitted)
        result=promo_script.draft_plans(promo_script.clean_result(raw,data,budget,minimum),plan,facts)
        for draft in result['drafts']:
            draft['clip_plan']=draft_clip_plan(draft,plan,asset_ids)
        result.update(seconds=seconds,clip_plan=[{'asset':asset_id,'start':c['start'],'seconds':c['duration']} for c,asset_id in zip(plan,asset_ids)],
                      source_key=hashlib.sha256(dump(clean).encode()).hexdigest(),minimum_chars=minimum,maximum_chars=budget,
                      basis=f'根据{len(facts)}段素材的实际抽样画面、可识别原声与商家资料写作；并非逐帧完整观看。请核对店名与事实后采用。')
        return {'type':'data','result':result}
    if kind=='captions':
        source,url,fingerprint=_stage(store,row,clean['source'],workspace)
        info=creator.probe(workspace,source)
        if not info['has_video'] or not info['has_audio'] or not 0<info['duration']<=600:
            raise Error('请选择10分钟以内、带清晰人声的视频。')
        report(15,'正在识别实际人声与字幕时间，请稍候。')
        params={'source':url}
        if clean.get('promo_word_times') is True:
            params['promo_word_times']=True
        result=creator.task_asr(workspace,job,params)
        cues=creator.validate_cues(result['cues'],info['duration'])
        if not 1<=len(cues)<=500:
            raise Error('字幕超过500句或没有清晰人声，请缩短本次视频后重新识别。')
        corrected=False
        if clean['reference_text']:
            cues,corrected=align_reference(cues,clean['reference_text'])
        cues=creator.validate_cues(cues,info['duration'])
        timing={'promo_word_times':result['promo_word_times']} if params.get('promo_word_times') and result.get('promo_word_times') else {}
        return {'type':'data','result':{'source':clean['source'],'source_hash':fingerprint,'cues':cues,**timing,
                'duration':info['duration'],'srt_text':creator.srt(cues),'corrected_from_reference':corrected,
                'reference_mismatch':bool(clean['reference_text']) and not corrected,'requires_review':True,
                'basis':result.get('basis','实际人声识别')+'；'+('文字按相近原稿校正，时间沿用识别结果。' if corrected else '请逐句试听校对，未按文本均分时间。')}}
    if kind=='caption_render':
        source,url,fingerprint=_stage(store,row,clean['source'],workspace)
        if fingerprint!=clean['source_hash']:
            raise Error('字幕对应的视频已变化，请重新识别；原片保留。',409)
        info=creator.probe(workspace,source)
        if not info['has_video'] or not 0<info['duration']<=600:
            raise Error('视频内容或时长不支持。')
        cues=creator.validate_cues(clean['cues'],info['duration'])
        report(20,'正在将已确认的字幕加入成片，原片会保留。')
        result=creator.task_render(workspace,job,{'main':url,'cues':cues,'caption_source_hash':fingerprint,
                 'ratio':clean['ratio'],'title':clean['promo_title'],'subtitle':clean['promo_subtitle'],'template':clean['promo_template'],'sfx':False})
        if not result.get('ok'):
            raise Error('字幕合成未完成，请检查字幕和视频格式。')
        output=creator.media_path(workspace,result.get('url'),VIDEO)
        return {'type':'file','path':output,'name':'字幕成片.mp4','result':{'source':clean['source'],'source_hash':fingerprint,'caption_job':clean['caption_job'],'srt_text':creator.srt(cues)}}
    if kind=='cloud_narration':
        report(15,'正在提交已选音色的独立云配音。')
        resolved=None
        if clean.get('voice_profile_id'):
            import customer_avatar
            resolved=customer_avatar.voice_entry(store,row['owner'],clean['voice_profile_id'])['voice_id']
        source_audio=customer_services.cloud_audio(store,clean,workspace.RESULTS/'provider-voice.mp3',mark_submitted,resolved)
        output=workspace.RESULTS/'voice.wav'
        report(85,'语音已返回，正在保存和检查音频。')
        subprocess.run([app.FFMPEG,'-v','error','-nostdin','-protocol_whitelist','file,pipe','-y','-i',str(source_audio),'-vn','-ac','1','-ar','32000','-c:a','pcm_s16le',str(output)],check=True,capture_output=True,timeout=90)
        info=creator.probe(workspace,output)
        if not info['has_audio'] or not .2<=info['duration']<=600:
            raise Error('返回音频没有有效时长，请制作方核对云任务。')
        voice={'voice_profile_id':clean['voice_profile_id']} if clean.get('voice_profile_id') else {'voice_id':clean['voice_id']}
        return {'type':'file','path':output,'name':'云端旁白.wav','result':{'duration':info['duration'],'speech_text':clean['text'],**voice}}
    raise Error('不支持的制作类型。')
