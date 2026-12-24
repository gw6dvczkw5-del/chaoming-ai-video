/* Operator promotion flow. Share the original controls and submissions. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const shell=window.StudioPromo, view=$('promoView');
  if(!shell||!view||window.PromoUpgrade)return;
  const element=(tag,cls,text)=>{
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!==undefined)node.textContent=text;
    return node;
  };
  const button=(text,run,cls='')=>{
    const node=element('button',cls,text);
    node.type='button';node.onclick=run;
    return node;
  };
  const notice=text=>{
    const label=$('puNotice');
    label.textContent=text;
    if(text)label.scrollIntoView({block:'nearest'});
  };
  const focus=node=>{
    if(!node)return;
    for(let parent=node.parentElement;parent;parent=parent.parentElement)
      if(parent.localName==='details')parent.open=true;
    node.scrollIntoView({block:'center'});node.focus({preventScroll:true});
  };
  // The reference clock and the shop clock are independent. Only playback
  // previews use these two ranges. Neither video changes the edit plan.
  const pauseIn=root=>root.querySelectorAll('video').forEach(v=>v.pause());
  function loadVideo(v){
    if(!v.hasAttribute('src'))v.src=v.dataset.url;
  }
  const previews=new IntersectionObserver(entries=>{
    for(const {target:v,isIntersecting} of entries){
      if(!isIntersecting){v.pause();continue;}
      if(v.isConnected)loadVideo(v);
    }
  },{rootMargin:'80px'});
  function clip(url,label,start,end){
    const box=element('div','pu-thumb');
    const v=element('video');
    v.dataset.url=url;v.dataset.inPoint=String(start);
    v.muted=true;v.playsInline=true;v.preload='metadata';
    v.setAttribute('aria-label',label);
    const play=button('▶',()=>{
      const pair=v.closest('.pu-pair');
      if(pair)pair.removeAttribute('data-playback-group');
      loadVideo(v);
      v.play().catch(error=>{if(v.error||error.name==='AbortError')return;v.controls=true;play.hidden=true;});
    },'pu-play');
    play.setAttribute('aria-label','预览'+label);
    let frame;
    const finish=()=>{
      if(v.currentTime>=end || v.ended){
        v.pause();
        v.currentTime=start;
      }else if(!v.paused)frame=requestAnimationFrame(finish);
    };
    v.onloadedmetadata=()=>{
      if(start>=v.duration){unavailable();return;}
      v.currentTime=Math.min(start+.02,(start+Math.min(end,v.duration))/2);
    };
    v.onseeking=()=>{
      if(v.currentTime<start-.01||v.currentTime>=end)v.currentTime=start;
    };
    v.onplay=()=>{
      if(v.paused)return;
      play.hidden=true;v.controls=true;
      if(v.readyState && (v.currentTime<start||v.currentTime>=end-.02))v.currentTime=start;
      const group=v.closest('[data-playback-group]');
      for(const other of $('shopReference').querySelectorAll('video')){
        if(v!==other&&!group?.contains(other))other.pause();
      }
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(finish);
    };
    v.onpause=()=>{cancelAnimationFrame(frame);play.hidden=false;v.controls=false;};
    v.onended=()=>{v.currentTime=start;};
    function unavailable(){
      const pair=v.closest('.pu-pair');
      const together=pair?.querySelector('.pu-both');
      if(together)together.hidden=true;
      v.pause();previews.unobserve(v);
      box.classList.add('pu-empty');
      box.textContent='片段暂时无法播放';
    }
    v.onerror=unavailable;
    box.append(v,play);
    return box;
  }
  function shopRange(row){
    const start=Number(row.sourceStart||0);
    return [start,Math.min(Number(row.asset.duration),start+Number(row.duration??row.asset.duration))];
  }
  function shotVideo(row){
    const label=row.shotLabel || '第 '+row.item.shot+' 镜';
    return clip(window.WorkbenchMediaPlayback.previewUrl(row.asset.url),label+' 实拍片段',...shopRange(row));
  }
  function shotTime(start,end){
    return Number(start.toFixed(2))+'–'+Number(end.toFixed(2))+' 秒';
  }
  function together(pair){
    const players=[...pair.querySelectorAll('video')];
    const control=button('一起播放',()=>{
      if(pair.hasAttribute('data-playback-group')){
        pauseIn(pair);
        return;
      }
      pair.setAttribute('data-playback-group','');
      control.textContent='暂停对比';
      for(const v of players){
        loadVideo(v);
        v.muted=true;
        if(v.readyState)v.currentTime=Number(v.dataset.inPoint);
        v.play().catch(error=>{
          if(error.name==='AbortError')return;
          pauseIn(pair);reset();
          control.textContent='重试一起播放';
        });
      }
    },'pu-both');
    const reset=()=>{
      if(players.every(v=>v.paused)){
        pair.removeAttribute('data-playback-group');
        control.textContent='一起播放';
      }
    };
    for(const v of players){
      v.addEventListener('pause',reset);
      v.addEventListener('error',reset);
    }
    return control;
  }
  function buildPair(row,source,group,compact){
    const {item,asset,plan,verified}=row;
    const pair=element('div','pu-pair');
    pair.dataset.shot=String(item.shot);
    const start=Number(item.start),end=Number(item.end);
    function side(key,title,time){
      const section=element('section','pu-side'),label=element('div','pu-side-label');
      section.dataset.side=key;
      label.append(element('b','',title),element('time','',time));
      section.append(label);
      pair.append(section);
      return section;
    }
    const left=side('reference','参考第 '+item.shot+' 镜',shotTime(start,end));
    const right=side('shop',row.playIndex?'本店实拍 · 播放 '+row.playIndex:'本店实拍',asset?shotTime(...shopRange(row)):'');
    const visual=item.visual||item.role||item.title;
    if(source){
      left.append(clip(source,'参考 '+item.shot+' 原片片段',start,end),element('div','pu-caption',visual));
    }else{
      const fallback=element('div','pu-thumb pu-empty');
      fallback.append(element('b','','参考描述'),element('div','',visual));
      left.append(fallback,element('div','pu-caption','旧清单未保存原片'));
    }
    if(asset){
      const match=verified?(plan.status==='adapt'?'替代画面':'实拍匹配'):row.manual?'手动选择':'待核对';
      const caption=element('div','pu-caption');
      const badge=element('b',match==='实拍匹配'?'pu-match':'pu-check',match);
      caption.append(badge,document.createTextNode((verified&&plan.visual)||asset.name));
      right.append(shotVideo(row),caption);
    }else{
      const empty=element('div','pu-thumb pu-empty');
      const status={missing:'待补拍',review:'待核对',skip:'已略过'}[group];
      empty.append(element('b','',status),element('div','',row.unavailable?'原素材不可用，请重新选择。':
        row.manual?'本镜未指定素材。':plan?.reason||(group==='skip'?'本版暂不使用这镜。':'可先按下方提示拍摄。')));
      right.append(empty);
    }
    const bar=element('div','pu-pair-actions');
    if(source&&asset)bar.append(together(pair));
    if(!source){
      const pick=button('补选原片',()=>$('shopReferenceLocalFile').click());
      pick.title='仅在本页预览，不上传、不重新分析';
      bar.append(pick);
    }
    if(!compact)bar.append(button(asset?'换素材或改旁白':'为这镜选素材',()=>editShot(item.shot)));
    if(bar.childElementCount)pair.append(bar);
    return pair;
  }
  function shootingTip(item){
    const tip=element('div','pu-shoot-tip');
    tip.append(element('b','','这镜怎么拍'+(item.seconds?' · 建议拍 '+item.seconds+' 秒':'')),
      element('div','',item.instruction||item.visual||item.title));
    return tip;
  }
  const list=$('shopReferenceRows'), guide=$('shopReferenceGuide');
  const filters=element('div','pu-filters');
  filters.setAttribute('role','group');filters.setAttribute('aria-label','按镜头状态查看');
  const strip=element('div','pu-strip'), overview=element('div','pu-overview');
  const description=element('summary','pu-description');
  const sequence=element('details','pu-sequence');
  const modes={overview:'逐镜对比',used:'已选',missing:'待补拍',review:'待核对',skip:'已略过',all:'逐镜编辑'};
  const seconds=$('shopReferenceSeconds');
  seconds.parentNode.firstChild.textContent='目标秒数';
  seconds.placeholder='留空跟随参考节奏';
  let mode='overview',currentGuide='',ref={},flowState={};
  const notes=element('details','pu-reference-info');
  notes.append(element('summary','','分析依据与旁白说明'),$('shopReferenceMode'),$('shopReferenceNarrationBasis'));
  $('shopReferenceFilter').before(filters,overview,notes);
  const nav=element('div','pu-compare-nav'),comparison=element('div','pu-compare-stage');
  const previous=button('上一镜',()=>showPair(position-1));
  const nextShot=button('下一镜',()=>showPair(position+1));
  const jump=element('select');
  jump.setAttribute('aria-label','选择要对比的参考镜头');
  jump.onchange=()=>showPair(jump.selectedIndex);
  nav.append(jump,previous,nextShot);
  comparison.setAttribute('aria-live','polite');
  sequence.append(description,strip);
  sequence.ontoggle=()=>{if(!sequence.open)pauseIn(strip);};
  overview.append(nav,comparison,sequence);
  const top=element('div','pu-reference-top');
  $('shopReference').prepend(top);
  top.append($('shopReferenceHeading').parentElement.parentElement,$('shopReferenceSource'));
  let byShot=[],position=0,sourceUrl='';
  const findRow=shot=>list.querySelector('li[data-reference-shot="'+Number(shot)+'"]');
  function editShot(shot){
    applyFilter('all');
    const li=findRow(shot);
    if(li)focus(li.querySelector('select'));
  }
  function showPair(index){
    const row=byShot[index];
    if(!row)return;
    position=jump.selectedIndex=index;
    previous.disabled=index===0;
    nextShot.disabled=index===byShot.length-1;
    pauseIn(comparison);
    for(const v of comparison.querySelectorAll('video'))previews.unobserve(v);
    const pair=buildPair(row,sourceUrl,findRow(row.item.shot)?.dataset.group,false);
    const tips=element('div','pu-coach');
    tips.append(shootingTip(row.item));
    if(row.item.role && row.item.role!==row.item.visual)
      tips.append(element('div','pu-shot-role',row.item.role));
    comparison.replaceChildren(pair,tips);
    pair.querySelectorAll('video').forEach(v=>previews.observe(v));
  }
  function applyFilter(next){
    mode=next;
    for(const b of filters.children)b.setAttribute('aria-pressed',String(b.dataset.mode===mode));
    list.hidden=mode==='overview';
    overview.hidden=!list.hidden;
    for(const li of list.children){
      li.hidden=mode!=='all'&&mode!==li.dataset.group;
      if(li.hidden)pauseIn(li);
    }
    if(!list.hidden)pauseIn(overview);
  }
  function rows(id,data,source){
    const previousShot=id===currentGuide?byShot[position]?.item.shot:null;
    if(id!==currentGuide){mode='overview';currentGuide=id;sequence.open=false;}
    previews.disconnect();pauseIn(strip);strip.replaceChildren();filters.replaceChildren();
    const counts={all:data.length,used:0,missing:0,review:0,skip:0};
    for(const li of list.children)counts[li.dataset.group]++;
    if(!counts[mode])mode='overview';
    for(const [key,title] of Object.entries(modes)){
      if(key==='review'&&!counts.review)continue;
      const b=button(title+(key==='overview'||key==='all'?'':' '+counts[key]),()=>applyFilter(key));
      b.dataset.mode=key;b.disabled=key!=='overview'&&!counts[key];
      b.setAttribute('aria-controls',key==='overview'?'puOverview':'shopReferenceRows');
      filters.append(b);
    }
    overview.id='puOverview';
    // Teaching follows the original reference. Editing still follows play_order.
    sourceUrl=source;
    byShot=[...data].sort((a,b)=>a.item.shot-b.item.shot);
    jump.replaceChildren(...byShot.map(({item})=>new Option('第 '+item.shot+' 镜 · '+item.title,item.shot)));
    showPair(Math.max(0,byShot.findIndex(row=>row.item.shot===previousShot)));
    const picked=data.filter(r=>r.asset);
    for(const row of picked.slice(0,4)){
      const card=element('article'),item=row.item;
      const title=row.verified&&row.plan?.visual||row.asset.name;
      const text=button((row.shotLabel||item.shot)+' · '+title,()=>{
        showPair(byShot.indexOf(row));
        nav.scrollIntoView({block:'center'});
      });
      text.title=text.textContent;card.append(shotVideo(row),text);strip.append(card);
    }
    sequence.hidden=!picked.length;
    const length=picked.reduce((total,r)=>total+(r.duration||0),0);
    description.textContent='按成片顺序预览'+(picked.length>4?'前 4 镜':'')+' · 已选 '+picked.length+' 镜'+
      (length&&picked.every(r=>r.duration)?'，约 '+Number(length.toFixed(1))+' 秒':'');
    applyFilter(mode);
    guide.querySelectorAll('.pu-thumb video').forEach(v=>previews.observe(v));
  }
  function row(li,data,source){
    const details=li.firstElementChild;
    details.className='pu-row-content';
    li.lastElementChild.className='pu-picker';
    li.prepend(buildPair(data,source,li.dataset.group,true));
    details.prepend(shootingTip(data.item));
  }
  const promoDock=element('footer','pu-dock');
  const info=element('div','pu-dock-text'), headline=element('strong'),hint=element('small');
  const actions=element('div','pu-dock-actions');
  const alert=element('p','pu-notice');
  alert.id='puNotice';alert.setAttribute('role','status');
  info.append(headline,hint,alert);
  promoDock.append(info,actions);view.append(promoDock);
  const selection=$('shopFlowEdit'),counter=$('shopFlowCount');
  const manualFooter=selection.parentElement;
  // Keep the native edit handler (including ownership checks) in the media panel.
  const refButton=button('',()=>window.FangxinShopFlow.continueGuide(),'primary pu-primary');
  const upload=button('上传实拍',()=>focus($('shopFlowConsent').checked?$('shopFlowFiles'):$('shopFlowConsent')));
  const director=button('智能导演',()=>window.ShopDirector?.open());
  const auto=button('一键出片 →',()=>window.PromoAutopilot.open(),'primary');
  auto.id='promoAutoOpen';
  director.id='shopDirectorOpen';
  const batch=button('批量出片',()=>batchDialog());
  batch.title='同一套实拍，按不同的模板分别选镜、写旁白和配乐';
  const primary=button('',()=>{},'primary pu-primary');
  // Move the original buttons so keyboard and pointer users get one set of actions.
  const fine=$('quickMixFineTune'), quickGenerate=$('quickMixGenerate'), summary=quickGenerate.parentElement;
  fine.textContent='逐镜调整';
  quickGenerate.classList.add('pu-primary');
  hint.setAttribute('role','status');
  const stageButton=id=>$('shopFlowNav').querySelector('[data-shop-stage="'+id+'"]');
  let docking='';
  function dock(next,...buttons){
    if(docking===next)return;
    if(docking==='quick')summary.append(quickGenerate,fine);
    docking=next;
    if(next==='media')$('shopFlowMedia').append(promoDock);
    else view.append(promoDock);
    if(next==='media'){
      manualFooter.hidden=true;
      info.prepend(counter);actions.replaceChildren(...buttons);
    }else{
      if(promoDock.contains(counter))manualFooter.append(counter,selection);
      manualFooter.hidden=false;
      actions.replaceChildren(...buttons);
    }
    alert.textContent='';
  }
  function updateDock(){
    const state=shell.state();
    window.PromoAutopilot?.sync();
    if(!running&&!progress.hidden&&!current.some(job=>job.projectId===state.id))progress.hidden=true;
    promoDock.hidden=view.hidden||state.stage==='profile'||view.dataset.shopCatalog==='true';
    if(promoDock.hidden){if(!view.hidden)dock('none');return;}
    if(state.stage==='media'){
      dock('media',upload,refButton,selection,director,auto);
      const byReference=$('shopFlowMedia').dataset.mode==='reference';
      const busy=flowState.activeLock||ref.busy||state.busy;
      const canGuide=!!(ref.id&&ref.available);
      const needsAI=canGuide&&(!ref.reviewed||ref.stale);
      counter.hidden=byReference;
      headline.textContent=byReference ? (ref.id?'清单可用 '+ref.used+' 镜':'添加参考视频'):'';
      guide.classList.toggle('pu-ready',canGuide&&!needsAI);
      $('shopReferenceAdd').hidden=!ref.missing;
      refButton.hidden=!byReference||!canGuide;
      refButton.disabled=busy||(!needsAI&&!ref.used);
      refButton.textContent=ref.task==='footage'?'正在智能选镜…':needsAI?'智能选镜并剪辑 →':'按已选 '+ref.used+' 镜剪辑 →';
      upload.hidden=!!flowState.total||byReference;upload.disabled=!!busy;
      selection.hidden=byReference;
      director.hidden=byReference||!window.ShopDirector;
      auto.hidden=byReference||!state.merchantId;
      auto.title=flowState.count?'按模板自动选镜、配音和配乐':'先勾选门店实拍';
      auto.textContent='一键出片 →';
      auto.disabled=!!busy||!flowState.count||running;
      director.disabled=!!busy||!flowState.count;
      selection.textContent='手动剪辑';
      selection.classList.remove('primary');
      const error=$('shopFlowStatus');
      if(!error.hidden&&error.textContent&&!error.textContent.startsWith('本次已入库')){
        hint.textContent=error.textContent;
      }else if(byReference){
        hint.textContent=ref.task==='footage'?'正在按参考视频选镜…':
          ref.task==='analyze'?'正在拆解参考视频…':
          !ref.id?'粘贴链接或上传视频，生成拍摄清单。':
          !flowState.total?'请先上传本店实拍。':
          needsAI?(window.CustomerStudio?'按参考节奏重新选镜，提交前确认用量。':'按参考节奏选镜，会使用本机 Codex 额度。'):
          !$('shopReferenceSaveNarration').hidden?'进入剪辑时会保存刚改的旁白。':
          !ref.used?'请补拍或在「逐镜编辑」里指定素材。':
          ref.review?'还有 '+ref.review+' 镜待核对，可先剪已选镜头。':'按清单顺序剪辑，进入后可以调整。';
      }else{
        hint.textContent=flowState.count?'想先看分镜，选「智能导演」。':
          flowState.total?'先在本店素材库勾选视频，即可一键出片。':'先确认使用权，再上传本店实拍。';
      }
      return;
    }
    counter.hidden=false;
    const step=state.step;
    const ready=state.clips>0,busy=state.busy||!!state.job;
    if(step===0&&ready&&!state.job){
      dock('quick',batch,fine,quickGenerate);
      const heading=$('quickMixTitle').parentElement;
      if(auto.parentElement!==heading)heading.append(auto);
      auto.hidden=!state.merchantId;
      auto.title='按模板另做一条，保留原稿';
      auto.textContent='一键出片 →';
      auto.disabled=busy||running;
    }else dock('edit'+step,batch,primary);
    headline.textContent=ready?state.clips+' 镜 · '+Number(state.duration.toFixed(1))+' 秒':'添加门店实拍';
    hint.textContent=busy?'正在处理，请勿关闭本页。':step===0?$('quickMixStatus').textContent:step===1?'确认画面、台词与配乐后合成。':$('promoJobStatus').textContent;
    batch.hidden=!ready;batch.disabled=busy;
    fine.disabled=busy;quickGenerate.disabled=busy;primary.disabled=state.busy;
    primary.textContent=state.job?'查看进度':!ready?'选择素材 →':step===1?'合成视频 →':state.video?'下载成片':'返回调整';
    primary.onclick=()=>{
      if(state.job){$('promoResume').click();return;}
      if(!ready){if(!stageButton('media').disabled)stageButton('media').click();else focus($('promoClipInput'));return;}
      if(step===2&&state.video){$('promoFinalDownload').click();return;}
      $(step===1?'promoCompose':'promoBackPlan').click();
    };
  }
  const schedule=()=>{
    if(schedule.pending)return;
    schedule.pending=true;
    requestAnimationFrame(()=>{schedule.pending=false;updateDock();});
  };
  const mutation=new MutationObserver(schedule);
  mutation.observe(view,{attributes:true,attributeFilter:['hidden','data-shop-stage','data-promo-stage','data-shop-catalog']});
  for(const id of ['quickMixStatus','promoOverviewRuntime','promoJobStatus','shopFlowStatus','shopReferenceNarrationStatus'])
    mutation.observe($(id),{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['hidden']});
  mutation.observe($('promoSave'),{attributes:true,attributeFilter:['disabled']});
  mutation.observe($('shopReferenceSaveNarration'),{attributes:true,attributeFilter:['hidden']});

  // Versioning. A saved copy never points at an old render or an old queue job.
  function copyState(source,suffix){
    const state=structuredClone(source);
    state.results={};
    state.values.projectName=(state.values.projectName||state.values.merchantName||'门店宣传片').slice(0,100)+' · '+suffix;
    const c=state.creator;
    if(c){
      Object.assign(c,{step:0,job_id:'',job_binding:'',voice_job:'',script_job:'',rendered:'',srt_url:'',caption_source:''});
      // The caption editor's timing key decides whether exact cues are still reusable.
      try{
        const basis=JSON.parse(c.caption_basis);
        if(basis?.kind==='promo-captions-v1'){
          Object.assign(basis,{job:'',stage:'',packagingBinding:''});
          c.caption_basis=JSON.stringify(basis);
        }
      }catch{delete c.caption_basis;}
    }
    return state;
  }
  const key='studio:promo-batch:v2:'+encodeURIComponent(window.CustomerStudio?.account||'operator')+':';
  const pending=new Map();
  const labels={queued:'排队中',running:'处理中',completed:'已完成',failed:'未完成',canceled:'已停止',interrupted:'待核对'};
  const tasks=()=>{
    const jobs=new Map(pending);
    try{
      for(let i=0;i<localStorage.length;i++){
        const name=localStorage.key(i);
        if(!name?.startsWith(key))continue;
        const data=JSON.parse(localStorage.getItem(name));
        if(data?.id&&name===key+data.id&&!pending.has(data.id))jobs.set(data.id,data);
      }
    }catch{/* Activity remains visible for this session. */}
    return Array.from(jobs.values(),job=>{
      if(!pending.has(job.id)&&['running','queued'].includes(job.status)&&Date.now()-job.updatedAt>120000)
        return {...job,status:'interrupted',message:'上次页面未报告完成。请先核对作品和任务状态。'};
      return {...job};
    }).sort((a,b)=>b.createdAt-a.createdAt).slice(0,30);
  };
  const progress=element('section','pu-progress');
  const stage=element('div','pu-jobs');
  const intro=element('div','pu-progress-head');
  const caption=element('strong');
  let current=[],cancelNext=false,running=false;
  const stop=button('完成当前版后停止',()=>{cancelNext=true;stop.disabled=true;stop.textContent='已安排停止';});
  const close=button('收起',()=>{progress.hidden=true;});
  intro.append(caption,stop,close);progress.append(intro,stage);
  progress.hidden=true;
  $('promoView').querySelector('.promo-columns').before(progress);
  function drawProgress(){
    const done=current.filter(job=>job.status==='completed').length;
    caption.textContent=current[0]?.auto?(done?'一键出片 · 已完成':'一键出片'):'批量出片 · '+done+' / '+current.length+' 版已完成';
    stop.hidden=!running||!current.some(job=>job.status==='queued');
    close.hidden=running;
    stage.replaceChildren(...current.map(job=>{
      const item=element('div','pu-job');
      const open=button(job.name,()=>shell.open(job.projectId));
      open.disabled=running||!job.projectId;
      const bar=element('progress');bar.max=100;bar.value=job.progress;
      bar.setAttribute('aria-label',job.name);
      const text=element('small','',labels[job.status]+' · '+job.message);
      item.append(open,bar,text);
      if(job.diversity)item.append(element('small','pu-diversity',job.diversity));
      return item;
    }));
  }
  function update(job,change){
    Object.assign(job,change,{updatedAt:Date.now()});
    pending.set(job.id,job);
    try {localStorage.setItem(key+job.id,JSON.stringify(job));}catch{}
    drawProgress();
    window.dispatchEvent(new CustomEvent('studio:promo-jobs',{detail:tasks()}));
  }
  const versionTypes=['A 版','B 版','C 版'];
  async function generate(versions,multi=false,autoMode=false){
    if(running)return;
    running=true;cancelNext=false;
    stop.disabled=false;stop.textContent='完成当前版后停止';
    let started=false,overlay;
    try{
      const run=multi?work=>shell.runThemes(work,autoMode?versions[0].materials:null):shell.runCopies;
      await run(async (source,render)=>{
        started=true;
        current=versions.map((v,i)=>{
          const date=Date.now();
          const name=multi?shell.themeName(source,v.preset):source.values.projectName+' · '+versionTypes[i];
          return {id:crypto.randomUUID(),auto:autoMode,status:'queued',name,message:'等待合成',
            progress:0,projectId:'',jobId:'',createdAt:date,updatedAt:date,video:''};
        });
        for(const job of current)update(job,{});
        progress.hidden=false;
        if(multi){
          overlay=element('dialog','pu-multi-progress');
          overlay.setAttribute('aria-label',autoMode?'一键出片进度':'批量制作进度');
          overlay.addEventListener('cancel',event=>event.preventDefault());
          overlay.append(progress,element('p','',autoMode?'请保留本页。成片会自动保存到「我的作品」。':'请保留本页。已完成的版本会分别保存在「我的作品」。'));
          view.append(overlay);
          overlay.showModal();
        }
        for(const [index,v] of versions.entries()){
          const job=current[index];
          if(cancelNext){update(job,{status:'canceled',message:'未提交'});continue;}
          update(job,{status:'running',message:'正在另存新作品'});
          try{
            if(multi){
              const video=await render(v,change=>update(job,change));
              update(job,{status:'completed',progress:100,message:'在我的作品中查看',video});
              continue;
            }
            const state=copyState(source,versionTypes[index]);
            const c=state.creator;
            if(v.music)Object.assign(state.values,{promoMusicMode:'single',promoMusicPlan:'',promoMusicPreset:v.music,promoMusicChoice:'manual'});
            c.promo_title=v.title;
            if(v.transition){
              const speech=JSON.parse(c.promo_speech||'[]');
              for(const [i,shot] of state.shots.entries()){
                if(!i||speech[i]?.locked)continue;
                // Keep very short clips as clean cuts and never change timing.
                if(Math.min(Number(shot.duration),Number(state.shots[i-1].duration))>=1)shot.transition=v.transition;
              }
            }
            const video=await render(state,change=>update(job,change));
            update(job,{status:'completed',progress:100,message:'可在我的作品中查看',video});
          }catch(e){
            update(job,{status:autoMode&&/^已取消/.test(e.message)?'canceled':'failed',message:e.message});
            cancelNext=true;
          }
        }
      });
    }catch(e){notice(e.message);}
    finally{
      running=false;
      if(overlay){
        overlay.close();
        view.querySelector('.promo-columns').before(progress);
        overlay.remove();
      }
      if(started){drawProgress();(autoMode&&current[0]?.status==='completed'?$('promoResultTitle'):progress).scrollIntoView({block:'nearest'});}
      schedule();
    }
  }
  async function batchDialog(){
    if(running||shell.busy()||batch.disabled)return;
    batch.disabled=true;
    try{
      const response=await fetch('/static/creative-presets.json',{cache:'no-store'});
      if(!response.ok)throw Error('暂时读不到剪辑模板，请稍后重试。');
      const {presets,groups}=await response.json();
      if(shell.busy()||shell.state().active!=='promo')return;
      window.PromoMultiPicker.open({presets,groups,...shell.multiOptions(),
        onClassic:classicDialog,
        onStart:choices=>generate(choices.map(({id,fields})=>({preset:presets.find(p=>p.id===id),fields})),true)
      });
    }catch(e){notice(e.message);}
    finally{schedule();}
  }
  function classicDialog(){
    if(running||!shell.readyForCopies())return;
    const cuts=shell.versionCuts();
    const dialog=element('dialog','pu-batch');
    dialog.setAttribute('aria-label','批量出片');
    const title=element('h2','','同一批素材，做几个版本');
    const top=element('header'),close=button('关闭',()=>dialog.close());
    top.append(title,close);
    const info=element('p','','每版另存为新作品。保留镜头顺序、时长、锁定镜头和已采用的旁白，单独调整主标题、转场和配乐。');
    const form=element('form');
    const tracks=[...$('promoMusicPreset').options].filter(o=>o.value&&o.value!=='__upload__'&&!o.disabled);
    const choices=tracks.filter(o=>o.value!==$('promoMusicPreset').value);
    const cards=element('div','pu-variants');
    const variants=versionTypes.map((name,index)=>{
      const section=element('fieldset'),legend=element('legend','',name);
      section.append(legend);
      const fields={};
      for(const [field,text] of Object.entries({title:'主标题',music:'配乐',transition:'转场'})){
        const label=element('label','',text),control=element(field==='title'?'input':'select');
        control.setAttribute('aria-label',name+text);
        if(field==='title'){
          control.value=$('studioTitle').value;
          control.maxLength=$('studioTitle').maxLength;control.placeholder='留空不加主标题';
        }else{
          control.add(new Option('保持当前',''));
          if(field==='music'){
            tracks.forEach(o=>control.add(new Option(o.textContent,o.value)));
            if(index)control.value=choices[index-1]?.value||'';
          }else{
            for(const [k,v] of Object.entries({cut:'直接切换',dissolve:'柔和叠化',wipeleft:'向左擦除',fadeblack:'淡入淡出'}))
              control.add(new Option(v,k));
            control.value=['','dissolve','wipeleft'][index];
            if(!cuts.some(c=>c.editable)){control.value='';control.disabled=true;control.title='当前没有可应用转场的接点。';}
          }
        }
        fields[field]=control;label.append(control);section.append(label);
      }
      section.hidden=index===2;cards.append(section);
      return {section,fields};
    });
    const error=element('p','pu-notice');
    error.setAttribute('role','alert');
    const add=button('＋ 再加一版',()=>{
      const c=variants[2].section;c.hidden=!c.hidden;
      add.textContent=c.hidden?'＋ 再加一版':'移除 C 版';
      submit.textContent=c.hidden?'生成 2 版':'生成 3 版';
    });
    const submit=element('button','primary','生成 2 版');submit.type='submit';
    const footer=element('footer');footer.append(add,submit);
    const reminder=element('p','pu-tip','依次在本机合成，请保持此页面打开。不会重新生成配音。');
    form.append(cards,reminder,error,footer);
    form.onsubmit=e=>{
      e.preventDefault();
      const versions=variants.filter(v=>!v.section.hidden).map(v=>Object.fromEntries(Object.entries(v.fields).map(([k,f])=>[k,f.value.trim()])));
      const music=$('promoMusicSingle').getAttribute('aria-pressed')==='true'?$('promoMusicPreset').value:'';
      const unique=new Set(versions.map(v=>JSON.stringify([v.title,v.music||music,cuts.map(c=>c.editable&&v.transition?v.transition:c.transition)])));
      if(unique.size!==versions.length){error.textContent='两个版本效果相同，请换一首配乐或修改主标题。';return;}
      dialog.close();generate(versions);
    };
    dialog.append(top,info,form);view.append(dialog);
    dialog.onclose=()=>dialog.remove();
    dialog.showModal();
  }
  window.PromoUpgrade={row,rows,tasks,copyState,
    auto:choice=>generate([choice],true,true),
    flow(value){flowState=value;ref=value.reference;schedule();},
    reference(value){
      ref=value;
      if(!value.id&&currentGuide){
        currentGuide='';byShot=[];sourceUrl='';
        previews.disconnect();pauseIn(overview);
        comparison.replaceChildren();strip.replaceChildren();jump.replaceChildren();
      }
      schedule();
    }
  };
  schedule();
})();
