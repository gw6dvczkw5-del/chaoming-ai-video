(() => {
  const el = id => document.getElementById(id);
  const videoTypes = new Set(['mp4','mov','webm','mkv','m4v']);
  const mode = () => document.querySelector('input[name="promoMode"]:checked').value;
  const files = () => [...el('promoClips').files];
  const status = message => { el('promoStatus').textContent = message; };
  const facts = () => Object.fromEntries([
    ['merchantIndustry','行业'],['merchantRole','出镜身份'],['merchantName','门店名称'],
    ['merchantProduct','主推商品或服务'],['merchantFacts','已核实优势'],
    ['merchantPrice','价格或活动'],['merchantTerms','活动条件'],
    ['merchantAddress','地址'],['merchantContact','联系方式'],['merchantCTA','行动目标']
  ].map(([id,label]) => [label,el(id).value.trim()]));
  const resetChecks = () => document.querySelectorAll('.merchant-check input').forEach(input => {input.checked = false;});
  function syncMode() {
    const speaker = mode() === 'speaker';
    el('promoSpeakerFields').hidden = !speaker;
    el('promoVoiceField').hidden = speaker;
    el('promoSpeakerUploadField').hidden = !speaker || el('promoSource').value !== 'upload';
    document.querySelectorAll('[data-insert-field]').forEach(field => {field.hidden = !speaker;});
    el('promoResult').hidden = true;
    renderPlan();
  }
  function makeField(label, field, value, attrs={}) {
    const wrap = document.createElement('label');wrap.className='field';
    const title = document.createElement('span');title.textContent=label;wrap.append(title);
    const input = document.createElement('input');input.dataset.field=field;input.value=value;
    for (const [key,val] of Object.entries(attrs)) input.setAttribute(key,val);
    input.addEventListener('input',renderPlan);wrap.append(input);return wrap;
  }
  let previewUrls = [];
  function syncOrder() {
    const dt = new DataTransfer();
    el('promoShotList').querySelectorAll('.promo-shot').forEach((card, i) => { dt.items.add(card._file); card.querySelector('b').textContent = `镜头 ${i + 1}`; });
    el('promoClips').files = dt.files; renderPlan();
    el('promoClips').dispatchEvent(new Event('input', {bubbles:true}));
  }
  function renderShots() {
    previewUrls.forEach(url => URL.revokeObjectURL(url)); previewUrls = [];
    const list=el('promoShotList');list.replaceChildren();
    const chosen=files();
    chosen.forEach((file,index)=>{
      const card=document.createElement('div');card.className='promo-shot';card._file=file;
      const header=document.createElement('div');header.className='promo-shot-head';
      const number=document.createElement('b');number.textContent=`镜头 ${index+1}`;
      const name=document.createElement('small');name.textContent=file.name;header.append(number,name);card.append(header);
      const inputs=document.createElement('div');inputs.className='output-options';
      inputs.append(makeField('从素材第几秒开始','source_start','0',{type:'number',min:'0',step:'0.1'}));
      inputs.append(makeField('使用几秒','duration','3',{type:'number',min:'0.5',max:'30',step:'0.1'}));
      const insert=makeField('在口播第几秒切入','insert_at','',{type:'number',min:'1',step:'0.1',placeholder:index?'留空紧接上一段':'留空按上方开场秒数'});
      insert.dataset.insertField='';insert.hidden=mode()!=='speaker';
      card.append(inputs,insert,makeField('本镜字幕（可选，自己核对）','caption','',{type:'text',maxlength:'80',placeholder:'例如：现做现卖，食材以实际为准'}));
      const preview=document.createElement('video');preview.controls=true;preview.playsInline=true;preview.preload='metadata';preview.className='shot-preview';
      const url=URL.createObjectURL(file);previewUrls.push(url);preview.src=url;
      const meta=document.createElement('small');meta.className='shot-meta';meta.textContent='正在读取素材时长…';
      const refresh=()=>{const start=Number(card.querySelector('[data-field="source_start"]').value),seconds=Number(card.querySelector('[data-field="duration"]').value);const bad=start+seconds>preview.duration+.03;meta.textContent=`素材 ${preview.duration.toFixed(1)} 秒 · ${preview.videoWidth}×${preview.videoHeight}${bad?' · 所选片段超出素材，请缩短':''}${preview.videoWidth<720?' · 源素材清晰度较低':''}`;meta.classList.toggle('bad',bad);};
      preview.addEventListener('loadedmetadata',()=>{card.dataset.duration=preview.duration;const duration=card.querySelector('[data-field="duration"]');if(preview.duration<3&&duration.value==='3')duration.value=Math.max(.5,Math.floor(preview.duration*10)/10);refresh();renderPlan();});
      preview.addEventListener('error',()=>{meta.textContent='浏览器无法预览此格式，服务端会再次检查；可改用MP4。';});
      card.addEventListener('input',()=>{if(Number.isFinite(preview.duration))refresh();});
      const tools=document.createElement('div');tools.className='shot-tools';
      for(const [label,action] of [['上移',()=>{if(card.previousElementSibling)list.insertBefore(card,card.previousElementSibling);syncOrder();}],['下移',()=>{if(card.nextElementSibling)list.insertBefore(card.nextElementSibling,card);syncOrder();}],['预览选中片段',()=>{preview.currentTime=Number(card.querySelector('[data-field="source_start"]').value)||0;preview.play().catch(()=>{});} ]]){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=label;b.onclick=action;tools.append(b);}
      preview.addEventListener('timeupdate',()=>{const start=Number(card.querySelector('[data-field="source_start"]').value)||0,end=start+Number(card.querySelector('[data-field="duration"]').value);if(preview.currentTime>=end&&!preview.paused)preview.pause();});
      card.insertBefore(preview,inputs);card.insertBefore(meta,inputs);card.append(tools);list.append(card);
    });
    renderPlan();
  }
  function shotPlan() {
    return [...el('promoShotList').querySelectorAll('.promo-shot')].map((card,index) => {
      const shot=Object.fromEntries(['source_start','duration','insert_at','caption'].map(key=>[key,card.querySelector(`[data-field="${key}"]`).value.trim()]));
      if(index && card.dataset.transition)shot.transition=card.dataset.transition;
      return shot;
    });
  }
  function renderPlan() {
    const plan=shotPlan();
    const seconds=plan.reduce((sum,item)=>sum+(Number(item.duration)||0),0);
    el('promoPlan').textContent=plan.length
      ? `${plan.length} 段实拍，共 ${+seconds.toFixed(1)} 秒。${mode()==='speaker'?'人物口播原声贯穿整片；逐段选择切入秒数，留空则紧接上一段。':'旁白需覆盖这段时长；只上传音乐也可制作实拍宣传片。'} 每段字幕按当前镜头时长显示。`
      : '选择实拍后，可逐段设置从原素材第几秒开始、使用几秒和画面字幕。';
  }
  function generatedName(which) {
    const src=el(which==='series'?'seriesVideo':'video').getAttribute('src')||'';
    if(!/^\/results\/[^/]+\.mp4$/.test(src)) throw Error(which==='series'?'上方尚无本次多段口播结果。':'上方尚无本次单段口播结果。');
    return decodeURIComponent(src.split('/').pop());
  }
  document.querySelectorAll('input[name="promoMode"]').forEach(input=>input.addEventListener('change',syncMode));
  el('promoSource').addEventListener('change',syncMode);
  el('projectUseShotCaptions').onclick=()=>{
    const lines=el('projectShots').value.split('\n').map(x=>x.trim()).filter(Boolean).map(x=>x.split(/[|｜]/)[0].trim());
    const cards=[...el('promoShotList').children];
    if(!cards.length||lines.length!==cards.length){status('第2步镜头计划的行数须与已选实拍数量一致，请先逐镜对应。');return;}
    if(lines.some(x=>x.length>80)){status('有镜头台词超过80字，请先在第2步精简。');return;}
    cards.forEach((card,i)=>card.querySelector('[data-field="caption"]').value=lines[i]);renderPlan();
    el('promoShotList').dispatchEvent(new Event('input',{bubbles:true}));status('已逐镜填入字幕；每行按本镜时长显示，请试听核对切点。');
  };
  el('promoClips').addEventListener('change',renderShots);
  el('promoMusicVolume').addEventListener('input',()=>{el('promoMusicValue').textContent=el('promoMusicVolume').value+'%';});
  let preset = '', localMusicUrl = '';
  function releaseUpload() {
    if (localMusicUrl) URL.revokeObjectURL(localMusicUrl);
    localMusicUrl = '';
  }
  function clearMusicResult() {
    el('promoResult').hidden=true;
    el('promoVideo').removeAttribute('src');
    for(const id of ['promoDownload','promoPackage'])el(id).removeAttribute('href');
  }
  const musicPicker = window.FangxinMusicPicker.create({
    select:el('promoMusicPreset'), player:el('classicMusicPlayer'), message:el('classicMusicInfo'),
    volume:el('promoMusicVolume'), scale:100,
    change(id) {
      releaseUpload(); el('promoMusic').value=''; preset=id;
      clearMusicResult();
      el('promoMusicPreset').dispatchEvent(new Event('input',{bubbles:true}));
    }
  });
  el('promoMusic').addEventListener('change',event=>{
    releaseUpload();
    const file=el('promoMusic').files[0];
    if(file){
      preset='';
      localMusicUrl=URL.createObjectURL(file);
      musicPicker.restore('',{name:file.name,url:localMusicUrl});
    }else musicPicker.restore(preset);
    if(event.isTrusted)clearMusicResult();
  });
  function restoreMusic(id='') { releaseUpload(); preset=id; musicPicker.restore(id); }
  window.promoEditor={getMusic:()=>preset,restoreMusic,getPlan:shotPlan,setPlan(plan){[...el('promoShotList').children].forEach((card,i)=>{card.dataset.transition=plan[i]?.transition||'';for(const key of ['source_start','duration','insert_at','caption'])if(plan[i])card.querySelector(`[data-field="${key}"]`).value=plan[i][key]??'';});renderPlan();}};
  syncMode();
  el('promoForm').addEventListener('submit',async event=>{
    event.preventDefault();const button=el('promoSubmit');
    try{
      const chosen=files(), plan=shotPlan();
      if(!chosen.length)throw Error('请选择真实门店、商品或服务视频。');
      for(const [i,item] of plan.entries()){
        const start=Number(item.source_start),duration=Number(item.duration);
        if(!videoTypes.has(chosen[i].name.split('.').pop().toLowerCase()))throw Error(`第 ${i+1} 段文件格式不受支持。`);
        if(!Number.isFinite(start)||!Number.isFinite(duration)||start<0||duration<.5||duration>30)throw Error(`第 ${i+1} 段起点或时长无效。`);
        if(mode()==='speaker'&&item.insert_at!==''&&(!Number.isFinite(Number(item.insert_at))||Number(item.insert_at)<1))throw Error(`第 ${i+1} 段口播切入秒数无效。`);
      }
      [...el('promoShotList').children].forEach((card,i)=>{if(card.dataset.duration&&Number(plan[i].source_start)+Number(plan[i].duration)>Number(card.dataset.duration)+.03)throw Error(`第 ${i+1} 段超出素材时长，请先修改。`);});
      const data=new FormData();data.set('promo_mode',mode());
      data.set('caption_size',el('promoCaptionSize').value);
      chosen.forEach((file,i)=>data.set(`clip${i}`,file));
      data.set('clip_plan',JSON.stringify(plan));data.set('merchant_facts',JSON.stringify(facts()));
      data.set('ratio',el('promoRatio').value);
      data.set('music_volume',String(Number(el('promoMusicVolume').value)/100));
      const music=el('promoMusic').files[0];if(preset)data.set('music_preset',preset);else if(music)data.set('music',music);
      if(mode()==='speaker'){
        if(el('promoSource').value==='upload'){
          const speaker=el('promoSpeaker').files[0];if(!speaker)throw Error('请上传一段带人声的人物口播视频。');
          data.set('speaker',speaker);
        }else data.set('source_name',generatedName(el('promoSource').value));
        data.set('intro_seconds',el('promoIntro').value);
        data.set('intro_caption',el('promoIntroText').value.trim());
        data.set('outro_caption',el('promoOutroText').value.trim());
      }else{
        const voice=el('promoVoice').files[0];if(voice)data.set('narration',voice);
        if(!voice&&!music&&!preset)throw Error('实拍宣传片请添加旁白或选择背景音乐。');
      }
      const bytes=[...data.values()].reduce((sum,item)=>sum+(item instanceof File?item.size:0),0);
      if(bytes>345*1024*1024)throw Error('素材合计超过 345 MB，请先剪短或压缩。');
      button.disabled=true;el('promoResult').hidden=true;resetChecks();
      status('正在上传并开始本机合成…');
      const response=await fetch('/api/promo/compose',{method:'POST',body:data});
      const result=await response.json();if(!response.ok||!result.ok)throw Error(result.message||'提交失败');
      monitor(result.job_id);
    }catch(error){status(error.message);button.disabled=false;}
  });
  async function monitor(jobId){
    try{
      const response=await fetch('/api/status/'+encodeURIComponent(jobId),{cache:'no-store'});
      if(!response.ok)throw Error('读取合成状态失败');
      const job=await response.json();status(`${job.progress||0}% · ${job.message||'处理中'}`);
      if(job.status==='failed'||job.status==='unknown')throw Error(job.message||'任务已失效');
      if(job.status==='completed'){
        el('promoVideo').src=job.preview_url;el('promoDownload').href=job.download_url;
        el('promoPackage').href=job.package_url;el('promoResult').hidden=false;
        buttonDone();status(job.message+(job.saved_path?' 已保存到：'+job.saved_path:''));return;
      }
      setTimeout(()=>monitor(jobId),1500);
    }catch(error){status(error.message+'。请检查本机服务，不要立即重复提交。');buttonDone();}
  }
  function buttonDone(){el('promoSubmit').disabled=false;}
  new MutationObserver(()=>{
    if(el('merchantStatus').textContent.startsWith('商家资料已载入')){
      for(const id of ['promoClips','promoSpeaker','promoVoice','promoMusic'])el(id).value='';
      restoreMusic();el('promoResult').hidden=true;renderShots();
      status('已切换商家，请为当前客户重新选择实拍、口播和配乐素材。');
    }
  }).observe(el('merchantStatus'),{childList:true,subtree:true});
})();
