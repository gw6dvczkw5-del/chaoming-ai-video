// Operator talk editor. Text stays in the project; shared presets contain presentation settings only.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const core = window.FangxinCreator, room = $('talkWorkspace'), video = $('mainPreview'), preview = $('projectPreview');
  if (!core || !video || !room) return;
  const supports = s => [1,4].includes(s.step) && Boolean(s.effective_video) && !room.hidden && templates().length>0;
  const templates = () => core.options().templates || [];
  const clamp = (n,min,max) => Math.max(min,Math.min(max,n));
  const text = (el, value) => { if (el.textContent !== value) el.textContent = value; };
  const tag = (kind,cls,value) => {
    const el=document.createElement(kind);
    if (cls) el.className=cls;
    if (value) el.textContent=value;
    if (kind==='button') el.type='button';
    return el;
  };
  const clock = n => Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0');
  const currentFrame = () => preview.hasAttribute('data-live');
  const sliders = [['main_size','主标题',24,110],['second_size','副标题',20,95],['caption_size','字幕',20,95]];
  const stage = tag('div','le-stage');
  stage.id='leStage';
  video.before(stage);
  stage.innerHTML='<div id="leFrame"><div id="leTitle" class="le-text" role="button" tabindex="0" aria-label="移动标题，方向键微调"></div><div id="leCaption" class="le-text" role="button" tabindex="0" aria-label="移动字幕，方向键微调"></div></div>';
  $('leFrame').prepend(video);
  const controls=tag('section','le-controls');
  controls.id='leControls';
  controls.hidden=true;
  controls.innerHTML='<div class="le-transport"><button type="button" id="lePlay" aria-label="播放预览">▶</button><input type="range" id="leSeek" aria-label="定位原片时间" step=".01" min="0" value="0"><output id="leTime"></output><button id="leFull" type="button" aria-label="全屏编辑" title="全屏编辑">⛶</button></div>'+
    '<div class="le-tools"><span id="leHint"></span><button type="button" id="leReset">还原排版</button></div>'+
    '<div class="le-sizes">'+sliders.map(([k,label,min,max])=>'<label>'+label+'<output id="leValue_'+k+'"></output><input id="le_'+k+'" aria-label="'+label+'字号" type="range" min="'+min+'" max="'+max+'" step="1"></label>').join('')+'</div>'+
    '<div class="le-cue" id="leCue" hidden><button type="button" id="lePrev" aria-label="上一句">‹</button><button type="button" id="leLine" title="定位到逐句校对"></button><button type="button" id="leNext" aria-label="下一句">›</button></div>';
  stage.after(controls);
  const liveButton=tag('button','','实时编辑');
  liveButton.id='leLive';liveButton.hidden=true;
  liveButton.onclick=()=>core.showLive();
  $('resultPreviewChoices').prepend(liveButton);
  const templateButton=tag('button','','模板中心');
  templateButton.id='leBrowse';templateButton.hidden=true;templateButton.onclick=openTemplates;
  $('talkHistory').before(templateButton);
  // Keep editable fields in sight beside the video. Recommendation tools stay below.
  const assist=room.querySelector('[data-panel="1"] .title-assist');
  if(assist)assist.before(...['title','subtitle','tags'].map(id=>$(id).closest('label')));
  const mute=tag('button','','原声');
  mute.id='leMute';mute.title='预览静音';
  mute.setAttribute('aria-pressed',String(video.muted));
  mute.onclick=()=>{video.muted=!video.muted;};
  video.addEventListener('volumechange',()=>{
    text(mute,video.muted?'静音':'原声');
    mute.title=video.muted?'恢复原声':'预览静音';
    mute.setAttribute('aria-pressed',String(video.muted));
  });
  $('leFull').before(mute);
  const leCaption=$('leCaption'), leTitle=$('leTitle'), frame=$('leFrame');
  const hint=$('leHint'), seek=$('leSeek');
  let state, draft, dragging, pointerCue, lineIndex=-1, geom, active=false, requestId=0, pending=null;
  const ranges = Object.fromEntries(sliders.map(([k,,lo,hi])=>[k,[lo,hi]]));
  const units = value => Array.from(value).reduce((n,c)=>n+(/\s/u.test(c) ? .34:/[\u1100-\u11ff\u2e80-\ud7ff\uf900-\ufaff\uff01-\uff60]|\p{Extended_Pictographic}/u.test(c)?1:.62),0);
  const fit = (p, length, extent) => {const edge=Math.min(.5,.05+extent/length/2);return clamp(p/1000,edge,1-edge)*length;};
  function split(value,max){
    const chars=Array.from(value), count=Math.min(3,Math.ceil(chars.length/Math.max(4,max)));
    if(count<=1)return [value];
    const per=Math.ceil(chars.length/count), rows=[];
    while(chars.length&&rows.length<count){
      let cut=per;
      if(chars.length>per)for(let i=Math.min(chars.length-1,per+3);i>Math.max(3,per-3);i--){
        if('，。！？；、,.!?;'.includes(chars[i-1])){cut=i;break;}
      }
      rows.push(chars.splice(0,cut).join(''));
    }
    if(chars.length)rows[rows.length-1]+=chars.join('');
    return rows;
  }
  function defaults(s, tpl, W, H) {
    const T=tpl.title, sub=tpl.sub;
    const clear=s.captions_enabled && s.talk_caption_layout!=='template', large=s.talk_caption_layout==='large';
    const wide=clear&&W>H&&!tpl.decor?.length;
    const main_size=Math.round(T.secondary_scale?T.size*1000:wide?76:T.size*1000);
    return {
      main_size,second_size:Math.round(T.secondary_scale?main_size*T.secondary_scale:wide?53:main_size),
      caption_size:clear?(W>H?(large?84:67):(large?53:44)):Math.round(sub.size*1000),
      title_x:500,title_y:wide?19:Math.round(T.y*1000),caption_x:500,
      caption_y:clear?(W>H?810:785):Math.round(sub.y*1000)
    };
  }
  function titleBox(s,tpl,W,H,params) {
    const width=.89*W, rows=[], T=tpl.title;
    const edited=Object.keys(draft).some(k=>!k.startsWith('caption_'));
    const wide=s.captions_enabled&&s.talk_caption_layout!=='template'&&W>H&&!tpl.decor?.length;
    const compact=wide||T.secondary_scale||edited;
    const labels=[s.title,s.subtitle].map(v=>String(v||'').trim().slice(0,80));
    const legacySize=Math.max(Math.floor(H*.03),Math.min(Math.max(26,Math.floor(T.size*H)),Math.floor((W-2*(W*T.margin||60)-40)/Math.max(1,...labels.map(v=>v.length)))));
    for (const [i,value] of labels.entries()) {
      if(!value)continue;
      const nominal=compact?Math.max(1,Math.floor(H*(i?params.second_size:params.main_size)/1000)):legacySize;
      const cap=Math.max(4,Math.floor(width/(nominal*1.06)));
      const lines=compact&&units(value)>cap/.8?split(value,Math.max(cap,Math.ceil(value.length/2))):[value];
      const size=compact?Math.min(nominal,Math.floor(width/(Math.max(...lines.map(units))*1.06))):nominal;
      const line=size*(edited?1.12:wide ? .96:compact?1.12:1.2);
      for(const content of lines)rows.push({content,size,line,color:i?T.c2:T.c1,secondary:i});
    }
    const h=rows.reduce((n,r)=>n+r.line,0),w=Math.max(0,...rows.map(r=>units(r.content)*r.size*1.06));
    const left=!edited&&!wide&&T.align===7;
    const x=left?W*T.margin+w/2:fit(params.title_x,W,w);
    const y=edited?clamp(H*params.title_y/1000,.015*H,.96*H-h):H*params.title_y/1000;
    return {x,y,rows,left};
  }
  function captionBox(value,tpl,W,H,params) {
    const custom=Object.keys(draft).some(k=>k.startsWith('caption_')), clear=state.talk_caption_layout!=='template';
    const nominal=Math.max(custom?1:22,Math.floor(H*params.caption_size/1000)), scale=Math.max(1,tpl.kw?.scale||1);
    const pad=Math.max(3,Math.round(nominal*.14)), boxed=tpl.sub_bg;
    const cap=custom||clear?Math.max(5,Math.floor((W-2*Math.floor(W*.055)-2*pad)/(nominal*scale+1))):tpl.sub.chars||14;
    const lines=split(value,cap), width=Math.max(1,...lines.map(units));
    const size=custom?Math.max(1,Math.min(nominal,Math.floor(((W*.89-2*pad)/width-1)/scale))):nominal;
    const line=size*(boxed||tpl.badge?1.4:1.18);
    const left=!custom&&!clear&&tpl.sub.align===1;
    const x=left?W*tpl.sub.margin+width*size/2:fit(params.caption_x,W,width*(size*scale+1)+2*pad);
    const y=custom?fit(params.caption_y,H,lines.length*line):H*params.caption_y/1000;
    return {x,y,left,rows:lines.map((content,i)=>({content,size,line,color:i===1&&tpl.double_c||tpl.sub.c,boxed}))};
  }
  function place(el,box,base){
    const {W,H,scale}=geom;
    el.hidden=!box.rows.length;
    if(el.hidden)return;
    const scalar=100;
    el.style.left=(box.x/W*scalar)+'%';el.style.top=(box.y/H*scalar)+'%';
    el.style.textAlign=box.left?'left':'center';
    el.style.fontFamily=base.font?.includes('Serif')?'LeSerif, "Songti SC", SimSun, serif':'LeSans, "Microsoft YaHei", sans-serif';
    el.style.setProperty('--le-outline',base.stroke||'#141311');
    while(el.children.length>box.rows.length)el.lastElementChild.remove();
    box.rows.forEach((row,i)=>{
      const line=el.children[i]||el.appendChild(tag('span'));
      text(line,row.content);
      line.style.fontSize=Math.max(.5,row.size*scale)+'px';
      line.style.lineHeight=row.line*scale+'px';
      line.style.color=row.color;line.style.backgroundColor=row.boxed||'transparent';
      line.style.webkitTextStrokeWidth=Math.min((base.ow||2)*scale*2,.15*row.size*scale)+'px';
      line.style.fontFamily=base.secondary_scale?(row.secondary?'LePuBold, sans-serif':'LePuHeavy, sans-serif'):'';
    });
  }
  function paint(){
    if(!active||!currentFrame())return;
    const tpl=templates().find(t=>t.id===(state.template||'wg-visit'))||templates()[0];
    if(!tpl)return;
    const [W,H]=({'9:16':[1080,1920],'16:9':[1920,1080],'1:1':[1080,1080]})[state.ratio]||[video.videoWidth||1080,video.videoHeight||1920];
    const scale=Math.min(stage.clientWidth/W, Math.max(215,window.innerHeight*(document.fullscreenElement===preview ? .78:innerWidth<760 ? .42:.55))/H);
    if(!scale)return;
    frame.style.width=(W*scale)+'px';frame.style.height=(H*scale)+'px';
    const params={...defaults(state,tpl,W,H),...draft};
    geom={W,H,scale,tpl,params};
    geom.title=titleBox(state,tpl,W,H,params);
    place(leTitle,geom.title,tpl.title);
    for(const [key] of sliders){
      const control=$('le_'+key);
      control.disabled=key==='caption_size'?!state.captions_enabled:!String(key==='main_size'?state.title:state.subtitle).trim();
      control.value=params[key];
      text($('leValue_'+key),(Number(params[key])/10).toFixed(1)+'%');
    }
    $('leReset').disabled=!Object.keys(draft).length;
    lineIndex=-2;
    tick();
  }
  function tick(){
    if(!active||!currentFrame()||!geom)return;
    const t=video.currentTime||0, duration=Number.isFinite(video.duration)?video.duration:0;
    seek.max=duration;seek.value=t;
    text($('leTime'),clock(t)+' / '+clock(duration));
    const index=state.captions_enabled?(pointerCue??state.cues.findIndex(c=>c.start<=t&&t<c.end)):-1;
    if(index===lineIndex)return;
    lineIndex=index;
    const cue=state.cues[index], content=String(cue?.text||'').replace(/[【\[](.+?)[】\]]|\*\*(.+?)\*\*/g,'$1$2');
    geom.caption=content?captionBox(content,geom.tpl,geom.W,geom.H,geom.params):null;
    if(geom.caption)place(leCaption,geom.caption,geom.tpl.sub);
    else leCaption.hidden=true;
    $('leCue').hidden=!state.captions_enabled||!state.cues.length;
    text($('leLine'),cue?(index+1)+' / '+state.cues.length+'  '+content:'定位到下一句字幕');
    $('lePrev').disabled=index===0; $('leNext').disabled=index===state.cues.length-1;
    text(hint,!state.title&&!state.subtitle&&!state.captions_enabled?'填写标题后，这里实时显示排版':state.captions_enabled&&!state.cues.length?'先识别人声或导入字幕，即可逐句预览':'拖动画面中的文字调整位置');
  }
  function loop(){
    tick();requestId=video.paused||!active||!currentFrame()?0:requestAnimationFrame(loop);
  }
  function transport(){
    const b=$('lePlay');text(b,video.paused?'▶':'Ⅱ');
    b.setAttribute('aria-label',video.paused?'播放预览':'暂停预览');
    if(!requestId)loop();
  }
  function play(){
    if(!video.paused)video.pause();
    else video.play().catch(()=>text(hint,'原片暂时无法播放，请切换到看原片重试'));
  }
  video.addEventListener('click',()=>{if(active&&currentFrame())play();});
  for(const event of ['play','pause','ended'])video.addEventListener(event,transport);
  for(const event of ['timeupdate','seeked'])video.addEventListener(event,tick);
  video.addEventListener('loadedmetadata',paint);
  window.addEventListener('resize',paint);
  new ResizeObserver(paint).observe(stage);
  $('lePlay').onclick=play;
  seek.oninput=()=>{if(Number.isFinite(video.duration))video.currentTime=Number(seek.value);};
  $('leFull').onclick=async()=>{
    try{
      if(document.fullscreenElement)await document.exitFullscreen();else await preview.requestFullscreen();
    }catch{ text(hint,'当前窗口不支持全屏。'); }
  };
  document.addEventListener('fullscreenchange',paint);
  function selectCue(dir){
    const cues=state.cues;
    let i=lineIndex;
    if(i<0){
      i=cues.findIndex(c=>c.start>video.currentTime);
      if(i<0)i=cues.length;
      if(dir<0)i--;
    }else i+=dir;
    i=clamp(i,0,cues.length-1);
    const cue=cues[i];
    if(!cue)return;
    video.pause();video.currentTime=cue.start+Math.min(.06,(cue.end-cue.start)/2);
    tick();
  }
  $('lePrev').onclick=()=>selectCue(-1);$('leNext').onclick=()=>selectCue(1);
  $('leLine').onclick=()=>{
    if(lineIndex<0)return selectCue(1);
    const n=lineIndex;
    video.pause();
    if(document.fullscreenElement===preview)document.exitFullscreen().catch(()=>{});
    if(state.step!==4)window.TalkStudio.go(4);
    $('tkCuePanel').open=true;
    const row=$('cueEditor').querySelectorAll('.cue-row')[n];
    row?.querySelector('input[type=radio]')?.click();
    row?.querySelector('textarea')?.focus();
  };
  function commit(){
    if(!core.setTalkDesign(draft)) {
      draft={...state.talk_overlay};paint();
      text(hint,'请等当前制作任务结束后再调整排版');
    }
  }
  for(const [key] of sliders){
    const input=$('le_'+key);
    input.oninput=()=>{draft[key]=Number(input.value);paint();};
    input.onchange=commit;
  }
  $('leReset').onclick=()=>{draft={};commit();};
  for(const [el,name] of [[leTitle,'title'],[leCaption,'caption']]){
    function position(x,y){
      draft[name+'_x']=Math.round(clamp(x,0,1)*1000);
      draft[name+'_y']=Math.round(clamp(y,0,1)*1000);
      paint();
    }
    el.addEventListener('pointerdown',event=>{
      if(event.button!==0||dragging||!geom?.[name])return;
      video.pause();event.preventDefault();
      const box=geom[name];
      pointerCue=lineIndex;
      dragging={x:event.clientX,y:event.clientY,u:box.x/geom.W,v:box.y/geom.H,id:event.pointerId,owner:el};
      el.setPointerCapture(event.pointerId);el.classList.add('moving');
    });
    el.addEventListener('pointermove',e=>{
      if(!dragging||dragging.owner!==el||e.pointerId!==dragging.id)return;
      const dx=e.clientX-dragging.x,dy=e.clientY-dragging.y;
      if(!dragging.moved&&Math.hypot(dx,dy)<2)return;
      dragging.moved=true;
      position(dragging.u+dx/frame.clientWidth,dragging.v+dy/frame.clientHeight);
    });
    el.addEventListener('lostpointercapture',()=>{
      if(dragging?.owner!==el)return;
      const moved=dragging.moved;
      dragging=pointerCue=undefined;el.classList.remove('moving');
      if(moved)commit();
    });
    el.addEventListener('keydown',e=>{
      const dir={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!dir||!geom?.[name])return;
      e.preventDefault();
      const box=geom[name], amount=e.shiftKey ? .05:.005;
      position(box.x/geom.W+dir[0]*amount,box.y/geom.H+dir[1]*amount);
      commit();
    });
  }

  // The template gallery captures one current frame locally. Only the hovered card plays a muted video.
  const gallery=tag('dialog','le-gallery');gallery.id='leGallery';gallery.setAttribute('aria-labelledby','leGalleryTitle');
  gallery.innerHTML='<div class="le-gallery-top"><div><h2 id="leGalleryTitle">口播模板中心</h2><p id="leGalleryHint"></p></div><button type="button" id="leClose" aria-label="关闭模板中心">×</button></div>'+
    '<div class="le-filter"><nav aria-label="模板分类" id="leTypes"></nav><input id="leQuery" placeholder="搜索样式" aria-label="搜索样式" type="search"></div>'+
    '<section id="leList" aria-label="口播模板列表"></section>'+
    '<div class="le-gallery-foot"><span id="leStatus" role="status"></span><form id="leSaveForm"><input type="text" id="leName" maxlength="24" placeholder="给当前样式取个名字" aria-label="专属模板名称" required><button type="submit">保存专属模板</button></form></div>';
  document.body.append(gallery);
  const storeKey='chaoming.talk.styles.v1';
  const storage=()=>{
    let value;
    try{ value=JSON.parse(localStorage.getItem(storeKey)||'{}'); }catch{}
    const strings=key=>Array.isArray(value?.[key])?value[key].filter(x=>typeof x==='string').slice(0,100):[];
    return {stars:strings('stars'), recent:strings('recent'), own:(Array.isArray(value?.own)?value.own:[]).filter(item=>{
      if(typeof item?.name!=='string'||typeof item?.id!=='string'||typeof item?.template!=='string'||!['large','clear','template'].includes(item.layout))return false;
      return item.edit&&Object.entries(item.edit).every(([k,v])=>{
        const bounds=ranges[k]||(/^(caption|title)_[xy]$/.test(k)?[0,1000]:null);
        return bounds&&Number.isInteger(v)&&v>=bounds[0]&&v<=bounds[1];
      });
    }).slice(0,40)};
  };
  let bank=storage(), listFilter='推荐', galleryState, galleryPoster='', gallerySource='', hovering;
  function persist(){
    try{localStorage.setItem(storeKey,JSON.stringify(bank));return true;}
    catch{bank=storage();text($('leStatus'),'当前浏览器未能保存偏好');return false;}
  }
  function remember(id){
    if(!id)return;
    bank=storage();bank.recent=[id,...bank.recent.filter(x=>x!==id)].slice(0,12);persist();
  }
  const frameImage=(clip=video)=>{
    if(clip.readyState<2||!clip.videoWidth)return '';
    const canvas=tag('canvas');
    canvas.width=420;canvas.height=250;
    const fit=Math.max(canvas.width/clip.videoWidth,canvas.height/clip.videoHeight);
    const w=fit*clip.videoWidth,h=fit*clip.videoHeight;
    try{
      canvas.getContext('2d').drawImage(clip,(canvas.width-w)/2,(canvas.height-h)/2,w,h);
      return canvas.toDataURL('image/jpeg',.83);
    }catch{return '';}
  };
  function short(v,len){const chars=Array.from((v||'').trim());return chars.length>len?chars.slice(0,len-1).join('')+'…':chars.join('');}
  function samples(s,t=0){
    const line=s.cues?.find(c=>c.start<=t&&c.end>t)?.text||s.cues?.[0]?.text||s.speech?.split(/[，。！？\n]/)[0];
    return [short(s.title||s.merchant||'来店里坐坐',14),short(s.subtitle||s.goal||'看看今天的新鲜事',16),short(line||'带你认识我的小店',17)];
  }
  function stopHover(){
    if(!hovering)return;
    const {clip,target,original}=hovering;
    if(clip){clip.pause();clip.removeAttribute('src');clip.load();clip.remove();}
    target.classList.remove('le-moving');text(target.querySelector('span'),original);
    hovering=null;
  }
  function motion(target,s,source){
    stopHover();
    const label=target.querySelector('span');
    hovering={target,original:label.textContent};
    if(window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
    target.classList.add('le-moving');
    if(!source)return;
    const clip=tag('video','le-roll');
    hovering.clip=clip;
    clip.muted=true;clip.loop=true;clip.playsInline=true;clip.preload='metadata';
    clip.onloadedmetadata=()=>{if(hovering?.clip===clip&&video.currentTime<clip.duration-.3)clip.currentTime=video.currentTime;};
    clip.ontimeupdate=()=>{if(hovering?.clip===clip)text(label,samples(s,clip.currentTime)[2]);};
    target.prepend(clip);clip.src=source;clip.play().catch(()=>{if(hovering?.clip===clip)clip.remove();});
  }
  function styleCards(){
    if(!supports(state||{})||$('tkStyleOptions').hidden)return;
    const bg=currentFrame()?frameImage():'';
    const labels=samples(state,video.currentTime);
    for(const card of $('templateCards').querySelectorAll('[data-template]')){
      const demo=card.querySelector('.template-demo');
      demo.style.backgroundImage=bg?'linear-gradient(#0006,#0004),url('+bg+')':'';
      ['b','em','span'].forEach((k,i)=>text(demo.querySelector(k),labels[i]));
      card.onpointerenter=()=>motion(demo,state,sourceUrl(state));
      card.onpointerleave=stopHover;
    }
  }
  $('tkStyleToggle').addEventListener('click',stopHover);
  $('templateCards').addEventListener('click',e=>{
    const id=e.target.closest('[data-template]')?.dataset.template;
    if(id){stopHover();remember(id);}
  });
  $('template').addEventListener('change',()=>remember($('template').value));
  const sourceUrl=s=>s.effective_video?window.WorkbenchMediaPlayback.previewUrl(s.effective_video):'';
  function recommended(s){
    const industry=s.industry||'';
    if(/餐|饮|美食|小吃|生鲜/.test(industry))return ['wg-visit','wg-shop-offer','wg-shop-clean','wg-014','wg-002','wg-027'];
    if(/教|课|科技|企业|法|财|金融/.test(industry))return ['wg-018','wg-shop-clean','wg-015','wg-019','wg-000','wg-014'];
    if(/美业|美甲|婚|花|服|珠宝|摄影|美发/.test(industry))return ['wg-shop-story','wg-016','wg-023','wg-020','wg-015','wg-shop-clean'];
    if(/酒店|休闲|游|民宿|体验/.test(industry))return ['wg-023','wg-visit','wg-000','wg-shop-story','wg-020','wg-016'];
    return ['wg-shop-clean','wg-shop-story','wg-visit','wg-018','wg-shop-offer','wg-014'];
  }
  function choose(item){
    const preset={template:item.template,talk_caption_layout:item.layout||galleryState.talk_caption_layout||'clear',
                  talk_overlay:{...(item.edit||{})}};
    if(!room.hidden){
      const same=galleryState.template===preset.template&&(!item.edit||
        galleryState.talk_caption_layout===item.layout&&JSON.stringify(item.edit)===JSON.stringify(galleryState.talk_overlay||{}));
      if(same){remember(item.id);gallery.close();return;}
      if(core.isBusy()||!core.setTalkDesign(preset.talk_overlay,preset.template,preset.talk_caption_layout)){
        text($('leStatus'),'当前正在制作或保存，请稍后再应用');return;
      }
      remember(item.id);
      gallery.close();
      if(state.effective_video&&![1,4].includes(state.step))window.TalkStudio.go(4);
      $('operationStatus').textContent='已应用「'+item.name+'」，字幕开关和配乐保持不变。';
    }else{
      pending={preset,id:item.id};
      gallery.close();
      $('startTalk').click();
      if(!$('talkMerchantDialog').open)pending=null;
    }
  }
  function renderList(){
    stopHover();
    const root=$('leList'),query=$('leQuery').value.trim().toLowerCase();
    root.replaceChildren();
    for (const b of $('leTypes').children)b.setAttribute('aria-pressed',String(listFilter===b.dataset.tab));
    const system=templates().map(t=>({id:t.id,name:t.name,template:t.id,t}));
    const own=bank.own.map(item=>({...item,t:templates().find(t=>t.id===(item.template||'wg-visit'))})).filter(item=>item.t);
    const all=[...own,...system];
    const ids=({'推荐':recommended(galleryState),'我的收藏':bank.stars,'最近使用':bank.recent})[listFilter];
    const list=ids?ids.map(id=>all.find(t=>t.id===id)).filter(Boolean):listFilter==='专属模板'?own:system;
    const labels=samples(galleryState,video.currentTime);
    for(const item of list.filter(item=>[item.name,item.t.name,item.t.desc].join('').toLowerCase().includes(query))){
      const {t,id}=item;
      const tile=tag('article','le-card'), visual=tag('div','le-art'), apply=tag('button','le-use');
      const custom=!!item.edit;
      const activeItem=!room.hidden&&item.template===galleryState.template&&(!custom||
        item.layout===galleryState.talk_caption_layout&&JSON.stringify(item.edit)===JSON.stringify(galleryState.talk_overlay||{}));
      if(activeItem)tile.classList.add('current');
      apply.setAttribute('aria-label',(room.hidden?'用此模板新建口播 ':'应用模板 ')+item.name);
      apply.dataset.styleId=id;
      apply.onclick=()=>choose(item);
      if(galleryPoster)visual.style.backgroundImage='url('+galleryPoster+')';
      if(t.title.font.includes('Serif'))visual.classList.add('serif');
      const title=tag('b','',labels[0]),second=tag('em','',labels[1]),sub=tag('span','',labels[2]);
      title.style.color=t.title.c1;second.style.color=t.title.c2;sub.style.color=t.sub.c;
      title.style.fontSize=clamp((item.edit?.main_size||t.title.size*1000)*.33,15,26)+'px';
      second.style.fontSize=clamp((item.edit?.second_size||t.title.size*1000*(t.title.secondary_scale||.86))*.31,12,21)+'px';
      sub.style.fontSize=clamp((item.edit?.caption_size||40)*.27,10,15)+'px';
      if(t.sub_bg)sub.style.background=t.sub_bg;
      visual.append(title,second,sub);
      const meta=tag('div','le-meta');
      meta.append(tag('strong','',item.name),tag('small','',activeItem?'当前样式':custom?'专属模板':(room.hidden?'用此模板新建口播':'应用到当前口播')));
      apply.append(visual,meta);tile.append(apply);
      const star=tag('button','le-star');
      function refreshStar(){
        const on=bank.stars.includes(id);
        text(star,on?'★':'☆');star.setAttribute('aria-pressed',String(on));
        star.title=(on?'取消收藏 ':'收藏 ')+item.name;star.setAttribute('aria-label',star.title);
      }
      refreshStar();star.onclick=()=>{
        bank.stars=bank.stars.includes(id)?bank.stars.filter(x=>x!==id):[id,...bank.stars];
        persist();refreshStar();if(listFilter==='我的收藏')renderList();
      };
      tile.append(star);
      if(custom){
        const remove=tag('button','le-remove','移除');remove.title='移除专属模板';
        remove.onclick=()=>{
          if(!confirm('移除专属模板「'+item.name+'」？已经套用的作品会保留。'))return;
          bank.own=bank.own.filter(t=>t.id!==id);bank.stars=bank.stars.filter(v=>v!==id);bank.recent=bank.recent.filter(v=>v!==id);persist();renderList();
        };tile.append(remove);
      }
      tile.onpointerenter=()=>motion(visual,galleryState,gallerySource);
      tile.onpointerleave=stopHover;
      apply.onfocus=()=>motion(visual,galleryState,gallerySource);
      apply.onblur=stopHover;
      root.append(tile);
    }
    if(!root.children.length)root.append(tag('p','le-empty',query?'没找到匹配样式，换个关键词试试。':
      listFilter==='我的收藏'?'点模板右下角的星星，即可收藏。':listFilter==='专属模板'?'打开口播作品，调整字号和位置后保存专属模板。':
      listFilter==='最近使用'?'应用过的样式会出现在这里。':'样式加载中…'));
  }
  function openTemplates(){
    if(gallery.open)return;
    stopHover();video.pause();bank=storage();
    galleryState=room.hidden?{}:core.state();
    galleryPoster=room.hidden||!currentFrame()?'':frameImage();gallerySource=sourceUrl(galleryState);
    listFilter='推荐';
    $('leQuery').value='';$('leName').value='';
    $('leSaveForm').hidden=room.hidden;
    text($('leGalleryHint'),room.hidden?'选一种样式，开始制作照片口播。':'悬停预览画面和文案，点击套用。保留台词、字幕开关和配乐。');
    text($('leStatus'),room.hidden?'收藏和个人偏好保存在本机浏览器':'专属模板只保存样式和排版，保存在本机浏览器。');
    $('leTypes').replaceChildren();
    for (const name of ['推荐','全部样式','我的收藏','最近使用','专属模板']){
      const tab=tag('button','',name==='推荐'&&galleryState.industry?short(galleryState.industry,7)+'推荐':name);
      tab.dataset.tab=name;tab.onclick=()=>{listFilter=name;$('leQuery').value='';renderList();};
      $('leTypes').append(tab);
    }
    renderList();gallery.showModal();
    if(!galleryPoster&&gallerySource){
      const clip=tag('video');clip.muted=true;clip.playsInline=true;
      const snapshot=()=>{
        if(gallery.open&&galleryState&&gallerySource===sourceUrl(galleryState)){
          galleryPoster=frameImage(clip);
          if(galleryPoster)for(const art of $('leList').querySelectorAll('.le-art'))art.style.backgroundImage='url('+galleryPoster+')';
        }
        clip.removeAttribute('src');clip.load();
      };
      clip.addEventListener('loadeddata',snapshot,{once:true});clip.src=gallerySource;
    }
  }
  $('leClose').onclick=()=>gallery.close();$('leQuery').oninput=renderList;
  gallery.onclose=()=>{stopHover();galleryPoster=gallerySource='';galleryState=undefined;$('leList').replaceChildren();};
  $('leSaveForm').onsubmit=e=>{
    e.preventDefault();
    const name=$('leName').value.trim();
    if(!name){$('leName').focus();return;}
    if(bank.own.some(t=>t.name===name)){text($('leStatus'),'名称已用过，请换个名字。');return;}
    if(bank.own.length>=40){text($('leStatus'),'已有 40 个专属模板，请先移除不需要的样式。');return;}
    bank.own.unshift({id:'own-'+crypto.randomUUID(),name,template:galleryState.template||'',
      layout:galleryState.talk_caption_layout||'clear',edit:{...galleryState.talk_overlay}});
    if(persist()){
      listFilter='专属模板';$('leQuery').value=$('leName').value='';renderList();
      text($('leStatus'),'已在本机保存「'+name+'」');
    }
  };
  function refresh(s){
    state=s;active=supports(s);
    room.classList.toggle('live-editing',active);
    templateButton.hidden=liveButton.hidden=!active;
    const edit=active&&currentFrame();
    controls.hidden=!edit;
    video.controls=!edit;
    if(!active){
      geom=undefined;
      $('showPackagedResult').hidden=false;
      stopHover();frame.style.width=frame.style.height='';
      return;
    }
    const packaged=!!(s.rendered||s.preview_video);
    $('resultPreviewChoices').hidden=false;
    liveButton.setAttribute('aria-pressed',String(edit));
    $('showOriginalResult').setAttribute('aria-pressed',String(!edit&&$('showPackagedResult').getAttribute('aria-pressed')!=='true'));
    $('showPackagedResult').hidden=!packaged;
    if(edit){
      text($('previewLabel'),'实时排版 · 原片声音');
      if(!dragging)draft={...s.talk_overlay};
      paint();transport();
    }else frame.style.width=frame.style.height='';
    if(gallery.open&&!$('leList').querySelector('article')&&templates().length)renderList();
  }
  function optionsReady(){
    if(gallery.open)renderList();
    if(!room.hidden&&supports(core.state()))core.showLive();
  }
  // A canceled merchant picker must not change the next separately created project.
  $('talkMerchantDialog').addEventListener('close',()=>{pending=null;});
  function takePreset(){
    if(!pending)return;
    const chosen=pending;
    pending=null;
    remember(chosen.id);
    return chosen.preset;
  }
  window.LiveEditor={supports,refresh,styleCards,openTemplates,optionsReady,takePreset};
  if(!room.hidden)core.showLive();
})();
