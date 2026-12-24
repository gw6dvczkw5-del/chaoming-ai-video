"""Build a new, independently editable 9:16 promo from approved lines."""
import json
import math
from pathlib import Path
import shutil
import subprocess
import uuid
import wave

from customer_store import Error
import creator
import h3_history
import music_catalog
import projects
import promo
import promo_delivery
import promo_atmosphere
import promo_director_finish
import promo_director_review
import promo_director_voice
import smart_music


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',',':'))


def arrange(lines,clips,durations):
    """Snap each cut to the next sentence. Prefer fresh footage inside the analysed take."""
    if len(lines)!=len(durations):
        raise Error('配音分句和画面数量不一致，请检查分镜。')
    taken = {}
    shots = []
    for i,(line,length) in enumerate(zip(lines,durations)):
        clip = clips[line['clip']]
        maximum = float(clip['duration'])
        if not math.isfinite(length) or length < .5 or length > min(maximum,30):
            raise Error(f'第 {i+1} 镜配音长 {length:.1f} 秒，原片可用 {maximum:.1f} 秒，请调整这一句。')
        anchor = {'early':0.,'middle':.5,'late':1.}[line.get('focus','middle')]
        left = float(line['source_start'])
        width = float(line.get('source_end',left+length))-left
        wanted = max(0.,min(left+anchor*(width-length),maximum-length))
        previous = taken.setdefault(clip['id'],[])
        candidates = {wanted}
        for a,b in previous:
            candidates.update((b,a-length))
        def cost(start):
            overlap=sum(max(0,min(b,start+length)-max(a,start)) for a,b in previous)
            return overlap*4+abs(start-wanted)
        start = min((x for x in candidates if 0<=x<=maximum-length and abs(x-wanted)<=1.4),key=cost)
        previous.append((start,start+length))
        transition = 'dissolve' if i and line['tone']=='experience' and length>=2.5 and durations[i-1]>2 else 'cut'
        shots.append(dict(path=clip['path'],source_start=round(start,4),duration=length,
                          label=line['label'],event=line['event'],transition=transition,caption=''))
    return shots


def _save(app,state,shots,clips,cues,mixed,score,video,clean,subtitles):
    plan,brief = state['plan'],state['brief']
    chosen = [clips[line['clip']] for line in plan['lines']]
    title = brief['name']+' · '+plan['title']
    speech = [{'key':f'director-{i}','text':line['text'],'locked':False} for i,line in enumerate(plan['lines'])]
    basis = dict(kind='promo-captions-v1',enabled=True,source=clean,video=video,srt=subtitles,
                 corrected=True,renderedWithSubtitles=True,needsReview=False,cues=cues)
    flow = dict(draft_version='promo-ui-v1',step=2,promo_voice_source='upload',quickmix_audio_mode='upload',
                voice_text='\n'.join(x['text'] for x in speech),promo_merchant_id=state['shop_id'],
                promo_categories=encode([c['category'] for c in chosen]),
                promo_library_ids=encode([c['id'] for c in chosen]),promo_speech=encode(speech),
                promo_title=plan['title'],promo_subtitle=plan['subtitle'],promo_strategy=brief['goal'],
                quickmix_goal=brief['goal'],script_mode='own',job_action='promo',rendered=video,
                cues=cues,caption_source=clean,srt_url=subtitles,caption_basis=encode(basis),
                promo_reference_summary='智能导演 · '+plan['audience'])
    values=dict(projectName=title,merchantName=brief['name'],merchantFacts=brief['facts'],promoRatio='9:16',
                promoMusicMode='smart' if score else 'single',promoMusicPlan=encode(score) if score else '',
                promoMusicVolume='25')
    specs = [{k:s[k] for k in ('source_start','duration','caption','transition')} for s in shots]
    saved=dict(workflow='promo',promoMode='footage',values=values,creator=flow,shots=specs,
               results=dict(promoVideo=video,promoDownload=video))
    refs,links=[],{}
    try:
        for c in chosen:
            if c['id'] not in links:
                link=app.UPLOADS/('promo-library-'+uuid.uuid4().hex+c['path'].suffix)
                projects.link_footage(c['path'],link)
                links[c['id']]=link
            refs.append(dict(name=c['name'],source='/uploads/'+links[c['id']].name))
        fields=dict(state=encode(saved),media_fields=encode(['promoClips','promoVoice']),promo_clip_refs=encode(refs))
        if state.get('parent'):
            fields.update(project_id=state['project_id'],revision=state['revision'])
        record=projects.save(app,fields,{'promoVoice_0':('温润男声与现场声.wav',mixed.read_bytes())})
    finally:
        for link in links.values():
            link.unlink(missing_ok=True)
    return record['id'],title,record['revision']


def _breath(wav, info, cues, clips, lines):
    # Let an opening action speak first and leave the invitation on screen at the end.
    if not 4 <= info['total_seconds'] <= 175:
        return wav
    lengths=info['durations']
    def spare(i):
        return max(0.,min(29.,clips[lines[i]['clip']]['duration'])-lengths[i]-.04)
    lead=min(spare(0), .58 if lines[0]['event'] not in ('none','ambient') else .16)
    tail=min(spare(-1), .55) if len(lines)>1 else 0.
    dest=wav.with_name('narration.wav')
    with wave.open(str(wav),'rb') as src, wave.open(str(dest),'wb') as out:
        out.setparams(src.getparams())
        rate=src.getframerate()
        size=src.getsampwidth()*src.getnchannels()
        out.writeframesraw(bytes(round(lead*rate)*size))
        out.writeframesraw(src.readframes(src.getnframes()))
        out.writeframesraw(bytes(round(tail*rate)*size))
    lengths[0]+=lead
    lengths[-1]+=tail
    info['total_seconds']+=lead+tail
    for cue in cues:
        cue['start']+=lead
        cue['end']+=lead
    return dest


def _foreground(app, dry, destination):
    """Level the dry take once, before ambience and music ducking. Keep the original for recuts."""
    try:
        level = float(promo.narration_level(dry, app.FFMPEG)['input_lufs'])
        if not math.isfinite(level):
            raise ValueError
        gain = round(min(10., max(0., -15.7 - level)), 2)
        if gain < .1:
            return dry, dict(input_lufs=level, gain_db=0.)
        # Lookahead limits only peaks. Compensate its latency to preserve every cue.
        chain = f'volume={gain}dB:precision=float,alimiter=limit=0.76:level=0:attack=4:release=68:latency=1'
        subprocess.run([str(app.FFMPEG), '-nostdin', '-v', 'error', '-y', '-i', str(dry),
                        '-af', chain, '-c:a', 'pcm_s16le', str(destination)],
                       capture_output=True, check=True, timeout=45)
        with wave.open(str(dry),'rb') as before, wave.open(str(destination),'rb') as after:
            if (before.getframerate(),before.getnframes()) != (after.getframerate(),after.getnframes()):
                raise ValueError
        return destination, dict(input_lufs=level, gain_db=gain)
    except (KeyError, TypeError, ValueError, OSError, wave.Error, EOFError, subprocess.SubprocessError):
        return dry, dict(gain_db=0., warning='人声增强未完成，已保留原配音，请试听。')


def produce(app,directory,state,clips,report):
    plan,brief=state['plan'],state['brief']
    lines=plan['lines']
    render=directory/'mix'
    render.mkdir(exist_ok=True)
    for i,line in enumerate(lines):
        clip=clips[line['clip']]
        if clip['duration'] < max(.5, len(line['text'].strip())/7+line['pause']):
            raise Error(f'第 {i+1} 镜画面偏短，请缩短台词再试。')
    if state.get('parent'):
        previous=directory.parent/state.get('voice_source',state['parent'])
        retained=h3_history.read(previous/'voice.json')
        if not retained:
            raise Error('原配音文件未找到，未重新提交配音。')
        wav=directory/Path(retained['wav']).name
        projects.link_footage(previous/wav.name,wav)
        cues,info=retained['cues'],retained['info']
    else:
        wav,cues,info=promo_director_voice.render(app,lines,directory,
            report=lambda p,m:report(2+p*.32,m),quote_revision=state['quote']['quote_revision'])
    h3_history.write(directory/'voice.json',dict(cues=cues,info=info,wav=wav.name))
    wav=_breath(wav,info,cues,clips,lines)
    wav,level=_foreground(app,wav,render/'foreground.wav')
    shots=arrange(lines,clips,info['durations'])
    seconds=info['total_seconds']
    report(36,'按动作筛选现场声，给旁白留出空间')
    mixed=render/'voice.wav'
    sounds=promo_atmosphere.mix(app,shots,wav,mixed)
    report(41,'按开场、体验和邀约挑选配乐')
    score=None
    notes=[level['warning']] if 'warning' in level else []
    try:
        score=smart_music.plan_music([dict(duration=s['duration'],scene=s['label'],speech=l['text'],role=l['tone'])
                    for l,s in zip(lines,shots)],include_operator=True,narration='\n'.join(l['text'] for l in lines),
                    duration=seconds,ffmpeg=app.FFMPEG)
    except ValueError:
        notes.append('没有可用配乐，保留旁白和现场声。')
    names={t['id']:t.get('title') or t.get('name') or '曲库配乐' for t in music_catalog.list_presets(include_operator=True)['tracks']}
    selections=[dict(start=s['start'],end=s['end'],title=names[s['track_id']]) for s in (score or {}).get('segments',[])]
    sources=[]
    specs=[]
    for i,s in enumerate(shots,1):
        target=render/f'real-{i}{s["path"].suffix}'
        projects.link_footage(s['path'],target)
        sources.append(target)
        specs.append({k:s[k] for k in ('source_start','duration','caption','transition')})
    h3_history.write(directory/'cut.json',dict(shots=specs,sounds=sounds,score=score,foreground=level))
    report(45,'按实际语速剪辑画面')
    output=promo.compose(render,'footage',None,sources,specs,mixed,None,'2','','','9:16','.25',{},
                         app.FFMPEG,app.FFPROBE,lambda p,m:report(45+int(p)*.29,m),
                         caption_size='16',music_ducking='true',music_plan=score)
    stem='promo-'+state['request_id']
    raw=app.RESULTS/(stem+'-clean.mp4')
    final=app.RESULTS/(stem+'.mp4')
    srt=app.RESULTS/(stem+'.srt')
    if state.get('mix_levels'):
        from promo_levels import use_saved_levels
        use_saved_levels(app,directory,output,raw,state['mix_levels'])
    else:
        shutil.copyfile(output,raw)
    srt.write_text(creator.srt(cues),encoding='utf-8')
    report(75,'添加开场标题和逐句字幕')
    promo_director_finish.finish(app,raw,final,directory,plan,cues,brief['name'],seconds)
    report(83,'检查画面、音量和时长')
    technical=False
    try:
        notes.extend(promo_atmosphere.check(app,final,seconds))
        technical=True
    except Exception:
        notes.append('音画检查未完成，请播放核对。')
    video,clean,subtitle=('/results/'+p.name for p in (final,raw,srt))
    pid,title,revision=_save(app,state,shots,clips,cues,mixed,score,video,clean,subtitle)
    report(90,'作品已保存，正在抽查成片和到店理由')
    review=None
    try:
        review=promo_director_review.review(app,final,plan,brief,shots,score or {},sounds)
        notes.extend(review['warnings'])
    except Exception:
        notes.append('AI 成片抽查未完成，可先播放检查，无需重新配音。')
    for link in sources:
        link.unlink(missing_ok=True)
    promo_delivery.cleanup(render)
    return dict(project_id=pid,revision=revision,name=title,video=video,clean=clean,subtitle=subtitle,
                seconds=round(seconds,2),music=selections,sounds=sounds,technical=technical,
                review=review,warnings=notes,status='completed',progress=100,message='已保存到我的作品')
