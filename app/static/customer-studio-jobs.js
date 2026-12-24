/* Bridge shared editor actions to the authenticated customer queue.
   All generation, including previews, keeps the original server quote,
   explicit customer confirmation, idempotency, receipt and settlement. */
(() => {
  'use strict';
  const studio='/customer/studio/api/', client='/api/customer/';
  const names={script:'分析实拍并推荐台词',promo:'合成门店宣传片',captions:'识别人声字幕',
    cloud_narration:'生成云端旁白',narration:'制作旁白',voice_clone:'创建本人音色',h3:'制作照片口播'};
  const idPattern=/^[a-f0-9]{32}$/;
  const uid=()=>crypto.randomUUID().replaceAll('-','');
  const fail=(message,status=422)=>Object.assign(new Error(message),{status});
  const asJSON=(obj,status=200)=>new Response(JSON.stringify(obj),{status,headers:{'Content-Type':'application/json'}});
  const options=payload=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const price=q=>q.billing_mode==='points'?q.points+' 积分':'使用预算 ¥'+(q.amount_fen/100).toFixed(2);
  const estimates=new Map(), references=new Map(), uploads=new WeakMap(), active=new Set();
  const namespace=(ctx,key)=>'customerStudio:'+ctx.account+':'+key;
  const read=(ctx,key)=>JSON.parse(localStorage.getItem(namespace(ctx,key))||'null');
  const write=(ctx,key,value)=>{
    if(value)localStorage.setItem(namespace(ctx,key),JSON.stringify(value));
    else localStorage.removeItem(namespace(ctx,key));
  };
  const notify=()=>window.dispatchEvent(new CustomEvent('customer:jobs'));
  const project=async ctx=>{
    const id=ctx.project()||await ctx.ensureProject();
    if(!idPattern.test(id))throw fail('请先保存当前作品，再继续制作。');
    return id;
  };
  const post=(ctx,url,payload)=>ctx.request(url,options(payload));
  const caps=async ctx=>(await ctx.request(client+'capabilities')).capabilities;
  const ids=async(ctx,pid,sources)=>(await post(ctx,studio+'creator/asset-ids',{project:pid,sources})).ids;
  async function upload(ctx,pid,file){
    if(!file?.size)throw fail('请先准备有效的素材文件。');
    const old=uploads.get(file);
    if(old?.project===pid)return old.id;
    const query=new URLSearchParams({project:pid,name:file.name});
    const item=await ctx.request(client+'upload?'+query,{method:'POST',body:file});
    uploads.set(file,{project:pid,id:item.id});
    return item.id;
  }
  async function receipt(ctx,record,retire=false){
    return retire?post(ctx,client+'retire-quote',{quote_id:record.quote}):
      ctx.request(client+'submission-receipt?quote='+record.quote);
  }
  function accept(ctx,key,record,id){
    if(!idPattern.test(id))throw fail('未能确认任务回执。请从任务记录核对。',502);
    if(record.alias)write(ctx,'alias:'+record.alias,{...record,job:id});
    if(read(ctx,key)?.quote===record.quote)write(ctx,key,null);
    notify();
    return id;
  }
  // Never submit a replacement while the server may have received the old one.
  async function recover(ctx,key){
    const old=read(ctx,key);
    if(!old)return;
    const state=await receipt(ctx,old);
    if(state.state==='received'){
      accept(ctx,key,old,state.job_id);
      throw fail('上次提交已收到，请先在作品的任务记录查看结果。本次没有重复提交。');
    }
    if(state.state!=='retired'){
      const final=await receipt(ctx,old,true);
      if(final.state==='received'){
        accept(ctx,key,old,final.job_id);
        throw fail('上次提交已收到，请先查看原任务。');
      }
    }
    write(ctx,key,null);
    if(old.alias)write(ctx,'alias:'+old.alias,null);
  }
  async function quote(ctx,kind,payload){
    return (await post(ctx,client+'quote',{kind,payload})).quote;
  }
  async function submit(ctx,kind,payload,{label,alias,name,quoted}={}){
    const key='pending:'+payload.project+':'+kind;
    if(active.has(key))throw fail('上一次操作还在提交中，请稍等。');
    active.add(key);
    try{
      await recover(ctx,key);
      const q=quoted||await quote(ctx,kind,payload);
      if(!idPattern.test(q?.id)||!Number.isInteger(q.amount_fen)||
          (q.billing_mode==='points'&&!Number.isInteger(q.points)))throw fail('未能读取本次报价，请重新查看。');
      if(!name&&ctx.project()&&payload.project!==ctx.project())throw fail('已切换作品，本次未提交。');
      const message=[label||names[kind],price(q),'',q.note||'', '确认后将占用一次制作额度。是否继续？'].join('\n');
      if(!window.confirm(message)){
        await post(ctx,client+'retire-quote',{quote_id:q.id}).catch(()=>{});
        throw fail('已取消，本次未提交、未扣费。');
      }
      const record={quote:q.id,key:uid(),project:payload.project,alias,name,kind};
      write(ctx,key,record);
      if(alias)write(ctx,'alias:'+alias,record);
      const request=options({quote_id:q.id});
      request.headers['Idempotency-Key']=record.key;
      try{
        const data=await ctx.request(client+'jobs',request);
        return accept(ctx,key,record,data.job?.id);
      }catch(error){
        if(error.status>=400&&error.status<500&&error.status!==401){
          write(ctx,key,null);
          if(alias)write(ctx,'alias:'+alias,null);
          throw error;
        }
        let state;
        try{state=await receipt(ctx,record);}catch{}
        if(state?.state==='received')return accept(ctx,key,record,state.job_id);
        throw fail('尚未取得提交回执。请登录原账号查询任务，暂勿重复生成。',502);
      }
    }finally{active.delete(key);}
  }

  function timing(plan,clips){
    if(!Array.isArray(plan)||plan.length!==clips.length)throw fail('镜头数量已改变，请重新推荐台词。');
    return plan.map((item,i)=>({...item,url:clips[i].url,duration:item.seconds}));
  }
  async function status(ctx,alias){
    const rec=read(ctx,'alias:'+alias);
    let id=rec?.job||alias;
    if(rec&&!rec.job){
      const state=await receipt(ctx,rec);
      if(state.state==='received')id=accept(ctx,'pending:'+rec.project+':'+rec.kind,rec,state.job_id);
      else if(state.state==='retired'||state.state==='expired')
        return {ok:true,status:'failed',message:'上次报价已失效，未找到任务。请按现有内容重新估算。'};
      else throw fail('正在等待原任务回执。请稍后再查询。',502);
    }
    if(!idPattern.test(id))throw fail('暂未找到这次任务，请在客户任务记录核对。',404);
    const {job}=await ctx.request(studio+'creator/job?id='+id);
    if(!job||job.id!==id||(rec&&job.project!==rec.project))throw fail('此任务不可用。',404);
    const result={...job.result,ok:job.status==='completed'};
    const view={...job,result,ok:true,job_id:alias};
    if(['canceled','needs_review','closed','interrupted'].includes(job.status))view.status='failed';
    if(['failed','completed'].includes(view.status))notify();
    if(job.status!=='completed')return view;
    if(result.asset||result.srt_text){
      const output=await ctx.request(studio+'creator/result?job='+id);
      Object.assign(result,output);
      if(job.kind==='captions'){
        result.url=output.srt_url;
        write(ctx,'asr:'+job.project+':'+result.source_hash,{id,asset:result.source});
      }
      if(['cloud_narration','narration'].includes(job.kind))result.engine='所选音色';
      if(['promo','h3'].includes(job.kind)){
        view.preview_url=view.download_url=output.url;
        view.package_url='';
        view.name=rec?.name||'原片';
        view.work_url='/customer?history=1&project='+job.project;
      }
    }
    if(job.kind==='script'&&!result.studio_action){
      const clips=read(ctx,'plan:'+id);
      if(!clips)throw fail('推荐结果已保存，请在该作品的任务记录查看。');
      result.clip_plan=timing(result.clip_plan,clips);
      result.drafts=result.drafts.map(d=>({...d,clip_plan:timing(d.clip_plan,clips)}));
    }
    return view;
  }

  async function promo(ctx,fd){
    const pid=fd.get('project_id'),refs=JSON.parse(fd.get('promo_clip_refs')),plan=JSON.parse(fd.get('clip_plan'));
    if(!pid||!refs?.length||refs.length!==plan.length)throw fail('保存后再合成，请先核对所有镜头。');
    const hasVoice=!!fd.get('narration')?.size,hasMusic=!!fd.get('music')?.size;
    const {project:work}=await ctx.request(studio+'projects/'+pid);
    const urls=refs.map(c=>c.source);
    if(hasVoice)urls.push(work.media.promoVoice?.[0]?.url);
    if(hasMusic)urls.push(work.media.promoMusic?.[0]?.url);
    if(urls.some(s=>!s))throw fail('旁白或配乐尚未保存，请重新保存作品。');
    const assets=await ids(ctx,pid,urls);
    const payload={project:pid,ratio:fd.get('ratio'),music_volume:Math.round(Number(fd.get('music_volume'))*100),
      clips:plan.map((clip,i)=>({asset:assets[i],start:clip.source_start,seconds:clip.duration,
        caption:clip.caption||'',...(clip.transition?{transition:clip.transition}:{})}))};
    if(hasVoice)payload.voice=assets[plan.length];
    else payload.music_only=true;
    if(hasMusic)payload.music=assets.at(-1);
    if(fd.get('music_preset'))payload.music_preset=fd.get('music_preset');
    if(fd.get('music_plan'))payload.music_plan=JSON.parse(fd.get('music_plan'));
    if(!hasVoice && fd.has('immersive_scenes'))payload.immersive_scenes=JSON.parse(fd.get('immersive_scenes'));
    return {job_id:await submit(ctx,'promo',payload)};
  }

  async function recommend(ctx,p){
    if(!p.sources?.length)throw fail('请先上传拍摄的视频。');
    const pid=await project(ctx);
    const assets=await ids(ctx,pid,p.sources.map(s=>s.url));
    const clips=p.sources.map((s,i)=>({asset:assets[i],start:s.start,seconds:s.duration,category:s.category||'other'}));
    const {merchant,facts,scope,target_seconds,strategy,creative_template,creative_roles}=p;
    const id=await submit(ctx,'script',{project:pid,script_source:'visual',clips,merchant,facts,scope,target_seconds,
      strategy,creative_template,creative_roles});
    write(ctx,'plan:'+id,p.sources.map(s=>({url:s.url})));
    return {id};
  }

  async function render(ctx,p){
    const pid=await project(ctx), cover=p.action==='cover';
    const [source,music]=await ids(ctx,pid,p.music?[p.main,p.music]:[p.main]);
    const payload={project:pid,source,confirmed:true,studio_action:p.action,
      ratio:p.ratio||'source',promo_title:p.title||'',promo_subtitle:p.subtitle||''};
    if(cover)Object.assign(payload,{cover_template:p.template,frame_at:p.frame_at});
    else{
      const previous=read(ctx,'asr:'+pid+':'+p.caption_source_hash);
      Object.assign(payload,{cues:p.cues||[],source_hash:p.caption_source_hash,
        caption_job:previous?.asset===source?previous.id:undefined,promo_template:p.template||'',sfx:p.sfx,
        caption_look:p.caption_look,title_look:p.title_look,talk_overlay:p.talk_overlay,
        talk_caption_layout:p.talk_caption_layout,music,music_preset:p.music_preset,talk_music_plan:p.talk_music_plan,
        music_volume:Math.round(Number(p.music_volume??.12)*100)});
    }
    const label=cover?'制作封面（按成片包装计费）':p.action==='render_preview'?'制作预览（按成片包装计费）':'合成字幕与包装';
    return {id:await submit(ctx,'caption_render',payload,{label})};
  }

  async function voice(ctx,p){
    const clone=['quote_clone','clone'].includes(p.action);
    const estimate=p.action.startsWith('quote_');
    const pid=ctx.project()||(!estimate||clone?await project(ctx):'');
    const local=p.provider==='natural';
    const kind=clone?'voice_clone':local?'narration':'cloud_narration';
    if(p.api_key)throw fail('请使用制作方为账号开通的配音服务。');
    const payload=clone?{project:pid,sample_id:p.sample_id||p.sample?.split('/').pop(),name:p.name,consent:estimate||p.consent===true}:
      local?{project:pid,text:p.text,speaker:p.voice_id,style:p.style||'natural'}:
      {project:pid,provider:p.provider,voice_id:p.voice_id,voice_profile_id:p.voice_profile_id,
        text:p.text,speed:p.speed,style:p.style};
    const signature=JSON.stringify(payload);
    if(estimate){
      if(!pid)return {amount_fen:0,quote_revision:'on-submit',customer_estimate:'生成前会显示本次报价，确认后再提交。'};
      const q=await quote(ctx,kind,payload);
      estimates.set(q.id,{signature,q});
      if(estimates.size>24)estimates.delete(estimates.keys().next().value);
      return {amount_fen:q.amount_fen,quote_revision:q.id,customer_estimate:'预计'+price(q)+'，确认后再提交。'};
    }
    const cache=estimates.get(p.quote_revision);
    if(cache&&cache.signature!==signature)throw fail('配音内容已变化，请重新核对报价。');
    // A cancelled confirmation retires the quote. Do not retry using it,
    // even when the voice selector still has the previous revision.
    estimates.delete(p.quote_revision);
    const quoted=cache?.q?.expires*1000>Date.now()+30000?cache.q:undefined;
    const id=await submit(ctx,kind,payload,{quoted});
    return {id,status:'queued'};
  }

  async function generate(ctx,path,fd){
    const remake=path.endsWith('/remake');
    const token=remake?fd.client_request_id:fd.get('client_request_id');
    if(!idPattern.test(token))throw fail('缺少提交编号，请重新检查素材。');
    const alias=(path.endsWith('/generate')?'photo-':'series-')+token;
    if(read(ctx,'alias:'+alias))return status(ctx,alias);
    const pid=await project(ctx);
    if(remake){
      const match=/^promo-([a-f0-9]{32})$/.exec(fd.source||'');
      if(!match||fd.project_id!==pid)throw fail('请在原作品中选择要重做的分镜。');
      await submit(ctx,'h3',{project:pid,retake_source:match[1],retake_part:fd.number},
        {alias,label:'只重做第 '+fd.number+' 镜'});
      return {job_id:alias};
    }
    const segments=JSON.parse(fd.get('segments')||'null');
    const speech=(fd.get('prompt')||'').trim();
    const text=segments?segments.map(s=>s.text).join(''):/^口播台词[：:]/.test(speech)?
      speech.replace(/^口播台词[：:]\s*/,'').split(/\n\s*表达要求[：:]\s*/)[0].trim():speech;
    const photos=[await upload(ctx,pid,fd.get('photo'))];
    for(let i=2;i<=4&&fd.get('shot_photo_'+i);i++)photos.push(await upload(ctx,pid,fd.get('shot_photo_'+i)));
    const payload={project:pid,photo:photos[0],text,seconds:Number(fd.get('duration')),
      ratio:fd.get('ratio'),resolution:fd.get('resolution'),actor_motion:fd.get('actor_motion'),
      performance:fd.get('performance'),background_motion:fd.get('background_motion'),
      motion_notes:fd.get('motion_notes')||'',
      fast_speech_confirmed:fd.get('fast_speech_confirmed')==='1',voice:await upload(ctx,pid,fd.get('voice'))};
    if(photos.length>1)payload.photo_ids=photos;
    if(segments)payload.segments=segments;
    if(fd.get('face_reference')?.size)payload.face_reference=await upload(ctx,pid,fd.get('face_reference'));
    await submit(ctx,'h3',payload,{alias});
    return {job_id:alias};
  }

  async function reference(ctx,action,p){
    if(action==='prepare'){
      const file=p.get('reference'),photo=p.get('photo');
      if(!file?.size||!photo?.size)throw fail('请选择参考视频和人物照片。');
      const info=await caps(ctx);
      if(!info.h3?.tiers?.['2k'])throw fail('请联系制作方开通 2K 照片口播。');
      // Probe only in this account's private folder, without starting a job
      // or creating a work until explicit source consent is given.
      const form=new FormData();
      form.set('file',file);
      const source=await ctx.request(studio+'creator/upload',{method:'POST',body:form});
      const duration=source.duration;
      if(!source.has_audio||!source.has_video||!Number.isFinite(duration)||duration<4||duration>60)
        throw fail('请选择 4～60 秒且带声音的参考视频。');
      const seconds=Math.ceil(duration),count=Math.ceil(seconds/15),token=uid();
      references.set(token,{url:source.url,photo});
      return {token,seconds,count,duration,customer_estimate:
        '原片 '+duration.toFixed(2)+' 秒 · '+count+' 镜 · 保留原声和配乐。确认授权后可核对 '+seconds+' 秒的报价，再决定是否生成。'};
    }
    if(!idPattern.test(p.token))throw fail('请重新选择参考视频。');
    if(action==='discard'){references.delete(p.token);return {};}
    const alias='reference-'+p.token;
    if(action==='status'||read(ctx,'alias:'+alias)){
      if(!read(ctx,'alias:'+alias))return {status:'missing',message:'请在原账号的作品或任务记录中查看。'};
      return status(ctx,alias);
    }
    const pair=references.get(p.token);
    if(action!=='start'||!pair||!p.consent)throw fail('请核对参考视频及照片并确认使用授权。');
    const name=p.name||'参考视频对口型';
    pair.pid ||= (await post(ctx,client+'projects',{name,kind:'h3_reference'})).id;
    const [voice]=await ids(ctx,pair.pid,[pair.url]);
    const photo=await upload(ctx,pair.pid,pair.photo);
    await submit(ctx,'h3',{project:pair.pid,photo,voice,reference_authorized:true,reference_scene:p.scene},
      {alias,name,label:'参考视频对口型'});
    references.delete(p.token);
    return {status:'queued',message:'任务已接收，正在排队。',progress:0};
  }

  async function writing(ctx,p){
    const {action,...fields}=p;
    const pid=await project(ctx);
    const labels={draft_script:'按资料起草口播',rewrite_promo_template:'按模板逐镜改写',
      titles:p.mode==='visual'?'按视频画面推荐标题':'按口播内容推荐标题'};
    if(action==='titles'&&fields.source)[fields.source]=await ids(ctx,pid,[fields.source]);
    if(action==='rewrite_promo_template'&&fields.auto_cut){
      labels[action]=fields.music_only?'沉浸式探店 · AI 排镜，不生成旁白':'按模板逐镜改写 · AI 排镜并写旁白';
      fields.sources=await ids(ctx,pid,fields.sources);
    }
    const input=action==='rewrite_promo_template'?{template_input:fields}:fields;
    const id=await submit(ctx,'script',{...input,project:pid,studio_action:action},{label:labels[action]});
    if(action!=='draft_script')return {id};
    return waitFor(ctx,id);
  }
  async function waitFor(ctx,id){
    // The shared one-click speech form expects a synchronous response. Keep
    // only the status loop here; the customer queue owns retries and charging.
    for(;;){
      const job=await status(ctx,id);
      if(job.status==='completed')return job.result;
      if(job.status==='failed')throw fail(job.message||'本次任务未完成，请核对任务记录。');
      await new Promise(resolve=>setTimeout(resolve,1200));
    }
  }

  async function dispatch(ctx,path,body){
    if(path==='/api/photo-story'){
      const pid=await project(ctx), lines=JSON.parse(body.get('lines')), photos=[];
      if(!Array.isArray(lines)||lines.length<2||lines.length>4)throw fail('请先选择 2～4 张照片，核对每段台词。');
      for(let i=0;i<lines.length;++i)photos.push(await upload(ctx,pid,body.get('photo_'+i)));
      const id=await submit(ctx,'script',{project:pid,studio_action:'photo_story',lines,photos},
        {label:'按台词匹配照片（本次不生成视频）'});
      return waitFor(ctx,id);
    }
    if(path==='/api/h3/capabilities'){
      const info=await caps(ctx);
      const {tiers,reason,ready}=info.h3||{};
      return {configured:!!ready,tiers,reason,vision:!!info.script?.ready,
        single_1080p:!!(tiers?.['1080']||tiers?.['1080_long']),customer:true};
    }
    if(['/api/generate','/api/generate/series','/api/h3/remake'].includes(path))return generate(ctx,path,body);
    if(path.startsWith('/api/status/')||path.startsWith('/api/queue/job/'))
      return status(ctx,decodeURIComponent(path.split('/').pop()));
    if(path.startsWith('/api/creator/talk/sync/'))return reference(ctx,path.split('/').pop(),body);
    if(path==='/api/promo/compose')return promo(ctx,body);
    if(path==='/api/promo-script/capabilities'){
      const {script}=await caps(ctx);
      const local=script?.provider==='本机写作服务';
      return {...script,mode:local?'local_codex':'dashscope',vision_fingerprint:'customer-'+script?.provider};
    }
    if(path==='/api/promo-script/recommend')return recommend(ctx,body);
    if(path==='/api/creator/promo-narration'&&body)return voice(ctx,body);
    if(['/api/creator/action','/api/creator/task'].includes(path)&&body){
      if(path==='/api/creator/task'&&['parse_srt','verify_cues','inspect'].includes(body.action))
        return post(ctx,studio+'creator/action',body);
      if(['tts','clone'].includes(body.action))return voice(ctx,body);
      if(['draft_script','rewrite_promo_template','titles'].includes(body.action))return writing(ctx,body);
      if(['render','render_preview','cover'].includes(body.action))return render(ctx,body);
      if(body.action==='asr'){
        const pid=await project(ctx),[source]=await ids(ctx,pid,[body.source]);
        const payload={project:pid,source};
        if(body.promo_word_times===true)payload.promo_word_times=true;
        return {id:await submit(ctx,'captions',payload)};
      }
    }
    return null;
  }
  window.CustomerStudioJobs={submit,status,async route(raw,init,ctx){
    const path=raw.split('?')[0];
    if(!/^\/api\/(?:photo-story$|h3\/(?:capabilities|remake)$|generate(?:\/series)?$|status\/|queue\/job\/|promo\/compose$|promo-script\/|creator\/(?:action$|task$|promo-narration$|talk\/sync\/))/.test(path))return null;
    try{
      const body=typeof init?.body==='string'?JSON.parse(init.body):init?.body;
      const data=await dispatch(ctx,path,body);
      return data===null?null:asJSON({ok:true,...data});
    }catch(e){
      const code=Number(e.status)||422;
      const h3=path.startsWith('/api/generate')||path==='/api/h3/remake';
      return asJSON({ok:false,message:e.message||'暂时无法完成该操作，请稍后查看任务记录。'},
        h3&&code!==502?422:code);
    }
  }};
})();
