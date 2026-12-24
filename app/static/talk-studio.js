(() => {
  'use strict';
  const $=id=>document.getElementById(id), core=window.FangxinCreator;
  const room=$('talkWorkspace'), frame=$('photoFrame'), actual=s=>s.effective_video||s.video||'';
  const waiting=s=>s.route==='photo' && s.photo_generated_ready && s.photo_generated && s.photo_generated!==s.effective_video;
  const source=s=>waiting(s)?s.photo_generated:actual(s);
  const group=step=>({0:0,2:3,3:3,1:1,4:1,5:1,6:6})[step];
  const steps=[0,3,1,6];
  const captions=['商家与文案','人物与声音','生成与包装','预览与下载'];
  const panel=n=>room.querySelector('[data-panel="'+n+'"]');
  const error=message=>window.dispatchEvent(new CustomEvent('creator:error',{detail:message}));
  const notify=message=>{$('operationStatus').textContent=message;error(message);};
  const guard=fn=>async()=>{try{await fn();}catch(e){notify(e.message);}};
  let photo={}, epoch=-1, latestCheck='',reviewId=0, showingOld=false, actionInFlight=false;
  const talkUrl=action=>'/api/creator/talk/'+action;
  async function request(action, data, isExport=false){
    const response=await fetch(talkUrl(action),data instanceof FormData?{method:'POST',body:data}:
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    if(isExport&&response.ok&&response.headers.get('content-type')?.includes('zip'))return response.blob();
    const json=await response.json();
    if(!response.ok||!json.ok)throw Error(json.message||'操作未完成，请稍后重试。');
    return json;
  }
  const historyUrl=id=>{
    const url=new URL(location.href);
    url.searchParams.delete('view');
    if(id)url.searchParams.set('project',id);else url.searchParams.delete('project');
    url.hash='';
    history.replaceState(null,'',url);
  };
  const setVideo=(el,src)=>{
    const url=src?window.WorkbenchMediaPlayback.previewUrl(src):'';
    if((el.getAttribute('src')||'')!==url){
      el.pause();if(url)el.src=url;else{el.removeAttribute('src');el.load();}
    }
    el.parentElement.hidden=!src;
  };
  function updateBrief(){
    $('talkStoreBadge').textContent=[$('merchant').value||'商家资料',$('industry').value].filter(Boolean).join(' · ');
    $('editTalkBrief').textContent=$('tkBrief').hidden?'编辑资料':'收起资料';
    $('editTalkBrief').setAttribute('aria-expanded',String(!$('tkBrief').hidden));
  }
  $('editTalkBrief').onclick=()=>{
    $('tkBrief').hidden=!$('tkBrief').hidden;
    updateBrief();if(!$('tkBrief').hidden)$('merchant').focus();
  };
  for(const id of ['merchant','industry'])$(id).addEventListener('input',updateBrief);
  for(const id of ['draft','aiDraft'])$(id).addEventListener('click',()=>{
    if(!$('facts').value.trim()&&!$('speech').value.trim()){$('tkBrief').hidden=false;updateBrief();$('facts').focus();}
  },true);
  function showStyleOptions(open){
    $('tkStyleOptions').hidden=!open;
    $('tkStyleToggle').setAttribute('aria-expanded',String(open));
    $('tkStyleAction').textContent=open?'收起样式':'更换样式';
  }
  function syncStyle(){
    const select=$('template'), label=select.value?select.selectedOptions[0]?.textContent:'简洁原片';
    const current='当前 · '+(label||'已保存的包装样式');
    if($('tkStyleCurrent').textContent!==current)$('tkStyleCurrent').textContent=current;
    let selected;
    for(const card of $('templateCards').querySelectorAll('[data-template]')){
      const active=card.dataset.template===select.value;
      if(active)selected=card;
      card.classList.toggle('selected',active);
      if(card.getAttribute('aria-pressed')!==String(active))card.setAttribute('aria-pressed',String(active));
    }
    for(const tag of ['b','em']){
      $('tkStyleDemo').querySelector(tag).style.color=selected?.querySelector('.template-demo '+tag)?.style.color||'';
    }
  }
  function resetView(s){
    window.CreatorDownloads?.reset();
    showStyleOptions(false);
    photo={}; latestCheck='';reviewId++;showingOld=false;
    $('talkReview').dataset.busy='';
    $('talkCheckList').replaceChildren();
    $('talkRefLink').value=$('talkRefFile').value=$('talkRefStatus').textContent=$('talkRefScript').value='';
    $('talkRefResult').hidden=$('talkReference').hidden=true;
    $('openTalkReference').setAttribute('aria-expanded','false');
    $('talkAnalyze').disabled=false;
    $('tkBrief').hidden=Boolean(s.merchant&&s.facts);
    cuePanel.open=!s.caption_source_hash;
    $('talkPhotoThumb').removeAttribute('src');
    $('talkCheckNote').textContent='抽查构图、牙齿、口型、字幕与转场。';
    updateBrief();
  }
  function updatePlan(s){
    const generated=source(s);
    const count=[...(s.speech||'').replace(/\s/g,'')].length;
    const duration=Math.min(60,Math.max(4,Number(s.seconds)||15));
    const seconds=s.step===3&&photo.duration?photo.duration:duration;
    const long=seconds>15, shots=Math.ceil(seconds/15);
    const brief=long&&seconds<=30?'1080P 用 1 张，2K 用 2 张':('2K 需要 '+shots+' 张人物照片');
    $('talkTiming').textContent=s.route==='keep'?'真人原声':(count?count+' 字  ·  目标 '+seconds+' 秒':'写下台词，自动估算时长');
    $('talkNeed').textContent=s.route==='keep'?'保留已上传的声音和动作':s.step===3&&photo.count?
      photo.count+' 张人物照 · '+(photo.voice?'已选参考声音':'待选参考声音'):generated?'原片已保存，可随时下载':brief;
    const shoot=s.step===3&&s.route==='photo';
    const budget=waiting(s) ? photo.remakeCost : photo.cost;
    $('talkBudget').hidden=!shoot||!budget;
    $('talkBudget').textContent=budget||'';
    $('talkProduce').hidden=!shoot||!!waiting(s);
    $('talkProduce').disabled=!!photo.busy||!photo.action||core.isSaving();
    $('talkProduce').textContent=photo.busy?'处理中 · '+(photo.progress||0)+'%':s.photo_job?'继续查询原任务':photo.action?(generated?'重新生成整条 · '+seconds+' 秒':('生成口播原片 · '+seconds+' 秒')):'正在加载素材…';
    const job=photo.busy||s.photo_job?photo.message:(photo.missing||'');
    $('talkJobInfo').hidden=!shoot||!job;
    $('talkJobInfo').textContent=job||'';
    const thumb=shoot&&!generated&&photo.photoUrl?.startsWith('blob:');
    $('talkTalent').hidden=!thumb;
    if(thumb&&$('talkPhotoThumb').getAttribute('src')!==photo.photoUrl)$('talkPhotoThumb').src=photo.photoUrl;
  }
  room.addEventListener('input',event=>{
    if(!room.hidden&&['speech','seconds','auto_seconds'].includes(event.target.id))updatePlan(core.state());
  });
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.type!=='h3:studio'||room.hidden)return;
    photo=event.data;
    if(Number.isFinite(photo.height)&&photo.height>0)frame.style.height=Math.ceil(photo.height)+'px';
    const s=core.state();updatePlan(s);
    if(s.step===3){$('next').disabled=core.isBusy()||photo.busy;$('previous').disabled=core.isBusy()||photo.busy;}
  });
  $('talkProduce').onclick=()=>{
    if(!frame.contentWindow||photo.busy||room.hidden||core.state().step!==3)return;
    if(actual(core.state())&&!core.state().photo_job&&photo.ready&&!confirm(window.CustomerStudio?'将整条重新生成并按本次报价计费。继续吗？':'将整条重新生成并按方案计费。继续生成整条吗？'))return;
    frame.contentWindow.postMessage({type:'h3:submit'},location.origin);
  };
  function compareSize(wide){
    $('talkCompare').classList.toggle('wide',wide);
    $('tkCompareSize').textContent=wide?'并排对比':'放大成片';
  }
  let compareSelection='';
  $('tkCompareSize').onclick=()=>{
    compareSelection=$('compareDone').getAttribute('src')||'';
    compareSize(!$('talkCompare').classList.contains('wide'));
  };
  $('compareDone').addEventListener('loadedmetadata',event=>{
    const video=event.currentTarget;
    if(compareSelection!==video.getAttribute('src'))compareSize(video.videoWidth>video.videoHeight);
  });
  let exporting=false;
  function deliver(s){
    const compare=s.step===6;
    if(compare)window.CreatorDownloads?.prepare();
    if(compare)$('mainPreview').pause();
    setVideo($('compareRaw'),compare?actual(s):'');
    setVideo($('compareDone'),compare?s.rendered:'');
    if(compareSelection!==($('compareDone').getAttribute('src')||''))compareSelection='';
    $('talkCompare').classList.toggle('one',!s.rendered);
    $('tkCompareSize').hidden=!s.rendered;
    $('talkCoverFile').hidden=!s.cover;
    if(s.cover)$('talkCoverFile').href=s.cover;
    $('talkExport').textContent=exporting?'正在打包…':'打包下载 · '+[s.rendered?'成片':'原片',s.cover?'封面':'','文案'].filter(Boolean).join(' / ');
    $('talkExport').disabled=exporting||core.isBusy()||!actual(s);
    $('handoffPublish').disabled=!s.rendered;
    $('downloadScript').textContent='下载文案';
    if(compare)$('deliveryInfo').textContent=[s.rendered?'已生成包装成片':'当前可下载原片',s.captions_enabled&&s.rendered?s.cues.length+' 句字幕':'',s.cover?'已制作封面':''].filter(Boolean).join(' · ');
  }
  function refresh(s){
    if(room.hidden)return;
    const identity=core.identity();
    if(epoch!==identity.epoch){epoch=identity.epoch;resetView(s);}
    if(identity.id&&new URL(location.href).searchParams.get('project')!==identity.id)historyUrl(identity.id);
    const page=group(s.step),idx=steps.indexOf(page);
    room.dataset.stage=String(page);
    const legacy=s.route==='keep';
    $('tkSteps').querySelector('.tk-column-title').textContent=legacy?'真人口播':'照片口播';
    for(const [i,b] of [...room.querySelectorAll('[data-tk]')].entries()){
      b.hidden=legacy&&!i;
      b.setAttribute('aria-current',idx===i?'step':'false');
      b.classList.toggle('done',i<idx);
      b.querySelector('i').textContent=i<idx?'✓':String(i+(legacy?0:1)).padStart(2,'0');
    }
    $('talkPackTabs').hidden=page!==1;
    if(s.step===4)syncStyle();
    cuePanel.hidden=!s.captions_enabled;
    cueLabel.textContent='逐句校对'+(s.cues?.length?' · '+s.cues.length+' 句':' · 识别或导入字幕');
    room.querySelectorAll('[data-pack]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.pack===s.step)));
    const head=panel(s.step).querySelector('.section-head');
    head.querySelector('small').textContent=(legacy?'真人口播':'照片口播')+'   /   '+captions[idx];
    if(s.step===3){
      head.querySelector('h1').textContent=legacy?'人物视频':'人物与声音';
      head.querySelector('p').textContent=legacy?'保留原声与动作。':'上传同一人的照片，配一段参考声音。成片以上半身出镜。';
    }
    $('previous').disabled=core.isBusy()||(!legacy&&idx===0)||(legacy&&s.step===3);
    $('previous').hidden=legacy?s.step===3:!idx;
    $('next').hidden=s.step===6;
    $('stepCount').textContent=(idx+(legacy?0:1))+' / '+(legacy?3:4);
    const pending=waiting(s);
    $('next').textContent=({0:'下一步 · 人物与声音 →',1:'设置字幕与配乐 →',3:pending?'采用新版，去包装 →':s.effective_video?'下一步 · 生成与包装 →':legacy?'采用原片，去包装 →':'准备好后生成原片 →',4:s.rendered?'预览与下载 →':'生成包装成片 →',5:'预览与下载 →'})[s.step]||'下一步 →';
    $('next').disabled=core.isBusy()||!!s.photo_job||!!(s.step===3&&photo.busy);
    $('talkHistory').disabled=!identity.id||core.isBusy();
    $('takeDecide').hidden=!pending||s.step!==3;
    $('takeTitle').textContent=actual(s)?'已收到新版，请选择要包装的原片':'原片已生成，播放确认后采用';
    $('tkNew').parentElement.hidden=$('tkKeep').hidden=!actual(s);
    $('tkOld').setAttribute('aria-pressed',String(showingOld));
    $('tkNew').setAttribute('aria-pressed',String(!showingOld));
    $('tkChoose').disabled=$('tkKeep').disabled=core.isBusy();
    $('talkDockTitle').textContent=s.step===6?'交付检查':!source(s)?'拍摄计划':'视频预览';
    $('talkAudit').hidden=!source(s)||legacy;
    $('talkReview').disabled=!identity.id||core.isBusy()||$('talkReview').dataset.busy==='1';
    if(latestCheck&&source(s)!==latestCheck){
      reviewId++;latestCheck='';$('talkReview').dataset.busy='';$('talkReview').disabled=false;
      $('talkCheckList').replaceChildren();$('talkCheckNote').textContent='原片已更换，请重新抽查。';
    }
    updateBrief();updatePlan(s);deliver(s);
    window.LiveEditor?.refresh(s);
  }
  const blocked=()=>core.isBusy()||core.state().photo_job||actionInFlight;
  function go(target){
    if(room.hidden)return;
    const s=core.state();
    if(blocked()||photo.busy&&s.step===3)return notify('正在处理素材或保存作品，请稍后再切换。');
    if(target===3&&s.route==='photo'&&!s.speech.trim()){
      notify('先写一段人物要说的话。');$('speech').focus();return;
    }
    if([1,4,5,6].includes(target)&&(!actual(s)||waiting(s))){
      notify(waiting(s)?'先确认使用哪一版原片。':'请先在人物与声音中生成并采用原片。');
      if(waiting(s))$('tkChoose').focus();return;
    }
    if(target===5&&!s.rendered)return notify('先到「字幕与配乐」生成包装成片，再取画面做封面。');
    core.show(target);
    room.scrollIntoView({block:'start'});
    if(target===3)frame.contentWindow?.postMessage({type:'h3:inspect'},location.origin);
  }
  async function choose(prior){
    if(blocked())return;
    const s=core.state();
    if(!waiting(s))return;
    const chosen=prior?s.effective_video:s.photo_generated;
    actionInFlight=true;
    try{
      if(prior)await core.keepOriginal();else await $('adoptPhoto').onclick();
    }finally{actionInFlight=false;}
    if(core.state().effective_video===chosen&&!waiting(core.state()))go(1);
  }
  async function advance(s){
    if(s.step===3){
      if(waiting(s))return choose(false);
      if(!s.effective_video){
        if(s.route==='keep'){if(!await core.adoptSavedOriginal())return;}
        else return $('talkProduce').click();
      }
      go(1);
    }else if(s.step===4&&!s.rendered)$('renderVideo').click();
    else go(({0:3,1:4,4:6,5:6})[s.step]);
  }
  function back(s){go(({1:3,2:0,3:0,4:1,5:4,6:4})[s.step]);}
  room.querySelectorAll('[data-tk],[data-pack]').forEach(b=>b.onclick=()=>go(+(b.dataset.tk||b.dataset.pack)));
  $('tkOld').onclick=()=>{showingOld=true;core.seeTake(true);};
  $('tkNew').onclick=()=>{showingOld=false;core.seeTake(false);};
  $('tkKeep').onclick=guard(()=>choose(true));
  $('tkChoose').onclick=guard(()=>choose(false));
  window.addEventListener('talk:new-take',()=>{showingOld=false;});
  const cuePanel=document.createElement('details'),cueLabel=document.createElement('summary');
  cuePanel.id='tkCuePanel';
  $('captionEditing').before(cuePanel);
  cuePanel.append(cueLabel,$('captionEditing'));
  $('captions_enabled').addEventListener('change',()=>{if($('captions_enabled').checked)cuePanel.open=true;});
  $('tkStyleToggle').onclick=()=>{
    const open=$('tkStyleOptions').hidden;
    showStyleOptions(open);
    if(open){
      const list=$('templateCards'), current=list.querySelector('.selected');
      list.scrollTop=current?Math.max(0,current.offsetTop-3):0;
      window.LiveEditor?.styleCards();
    }
  };
  $('talkEstimate').after(room.querySelector('.talk-duration'));
  const dock=$('talkDock');
  const alignDock=()=>{dock.style.top=Math.min(14,innerHeight-dock.offsetHeight-10)+'px';};
  new ResizeObserver(alignDock).observe(dock);
  window.addEventListener('resize',alignDock);
  const parts=[0,1,3,4,5,6];
  function opened(){
    const {id}=core.identity();
    historyUrl(id);updateBrief();
    const url=new URL(location.href);
    const step=url.searchParams.get('talkStep');
    if(step!==null){
      url.searchParams.delete('talkStep');history.replaceState(null,'',url);
      if(parts.includes(+step)&&!waiting(core.state())&&!core.state().photo_job)go(+step);
    }
  }
  window.TalkStudio={go,advance,back,opened,refresh};
  if(!room.hidden)refresh(core.state());

  $('openTalkReference').onclick=()=>{
    const el=$('talkReference');el.hidden=!el.hidden;
    $('openTalkReference').setAttribute('aria-expanded',String(!el.hidden));
    if(!el.hidden)$('talkRefLink').focus();
  };
  $('talkRefAI').onchange=()=>$('talkAnalyze').textContent=$('talkRefAI').checked?'拆解并改写':'只分析节奏';
  $('talkAnalyze').onclick=async()=>{
    const key=epoch, input=$('talkRefFile'), button=$('talkAnalyze'), state=$('talkRefStatus');
    const link=$('talkRefLink').value.trim(), file=input.files[0];
    if(!!file===!!link){state.textContent='请只粘贴一个分享链接，或选一个本地视频。';return;}
    const data=new FormData();
    if(file)data.set('video',file);else data.set('link',link);
    data.set('ai',$('talkRefAI').checked?'1':'0');
    for(const field of ['merchant','facts','goal','speech','industry','audience','seconds'])data.set(field,$(field).value);
    button.disabled=true;state.textContent='正在读取参考片，分析开场和节奏…';
    $('talkRefResult').hidden=true;
    try{
      const r=await request('reference',data);
      if(key!==epoch)return;
      const box=$('talkRefRhythm');
      box.replaceChildren();
      for(const [name,value] of [['节奏',r.duration+' 秒 · 约 '+r.count+' 镜 · 首镜 '+r.opening+' 秒 · '+r.pauses+' 处停顿'],['开场',r.hook],['表达',r.style],['节拍',r.rhythm],['收尾',r.ending]]){
        if(!value)continue;
        const p=document.createElement('p'),b=document.createElement('b');b.textContent=name+'　';p.append(b,value);box.append(p);
      }
      $('talkRefScript').value=r.script||'';
      $('talkDraftLabel').hidden=$('talkRefUse').hidden=!r.script;
      $('talkRefResult').hidden=false;
      state.textContent=r.warning||(r.hook?(r.read_voice?'已结合抽样画面与人声转写。':'未取得转写，仅参考抽样画面和节奏。')+(r.script?'请核对门店事实。':'补充门店资料后可再改写。'):'已在本机测量节奏，没有调用 AI。');
    }catch(e){if(key===epoch)state.textContent=e.message;}
    finally{if(key===epoch)button.disabled=false;}
  };
  $('talkRefUse').onclick=()=>{
    const value=$('talkRefScript').value.trim();
    if(!value||blocked())return;
    if($('speech').value.trim()&&!confirm('替换当前台词？原片仍可下载，新稿需重新生成。'))return;
    $('speech').value=value;$('speech').dispatchEvent(new Event('input',{bubbles:true}));$('speech').focus();
    $('talkRefStatus').textContent='已采用改写稿，可继续编辑。';
  };
  $('talkExport').onclick=guard(async()=>{
    if(blocked()||exporting)return;
    const owner=core.identity().epoch;
    exporting=true;
    window.CreatorDownloads?.reset();
    deliver(core.state());
    try{
      if(core.isDirty()||!core.currentProject())await core.save(false);
      if(owner!==core.identity().epoch)return;
      const identity=core.identity(), name=window.WorkFilenames.current();
      const blob=await request('export',identity,true);
      if(owner!==core.identity().epoch)return;
      const since=Date.now();
      const a=document.createElement('a');a.href=URL.createObjectURL(blob);
      a.download=name+'-第'+identity.revision+'版.zip';a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      window.CreatorDownloads?.started(a.download,blob.size,since);
    }finally{exporting=false;deliver(core.state());}
  });
  $('talkHistory').onclick=async()=>{
    const dlg=$('talkHistoryDialog'),msg=$('talkHistoryStatus'),list=$('talkVersions');
    const id=core.identity();
    msg.textContent='正在读取历史…';list.replaceChildren();dlg.showModal();
    try{
      const result=await request('history',id);
      if(!dlg.open||epoch!==id.epoch)return;
      msg.textContent='恢复会另存为新版本。已保存的原片与成片都保留。';
      for(const item of result.versions){
        const row=document.createElement('article'),b=document.createElement('b'),title=document.createElement('p');
        b.textContent='第 '+item.revision+' 版 · '+new Date(item.time*1000).toLocaleString('zh-CN');
        title.textContent=item.title;row.append(b,title);
        for(const [label,url] of [['原片',item.original],['包装成片',item.packaged]]){
          if(!url||!/^\/(?:results|uploads|api\/projects)\/[\w./-]+$/.test(url)||url.includes('..'))continue;
          const link=document.createElement('a');link.textContent='查看'+label;link.href=window.WorkbenchMediaPlayback.previewUrl(url);
          link.target='_blank';link.rel='noopener';row.append(link);
        }
        const restore=document.createElement('button');restore.type='button';
        restore.disabled=item.revision>=id.revision||item.pending;
        restore.textContent=item.revision===id.revision?'当前版本':item.pending?'任务记录':'恢复此版';
        restore.onclick=async()=>{
          if(blocked()||core.isDirty()){msg.textContent='请先保存当前修改，等任务结束后再恢复。';return;}
          if(!confirm('将第 '+item.revision+' 版另存为最新版，继续编辑？'))return;
          restore.disabled=true;
          try{
            await request('restore',{...id,target:item.revision});dlg.close();await core.open(id.id);opened();
          }catch(e){msg.textContent=e.message;restore.disabled=false;}
        };
        row.append(restore);list.append(row);
      }
    }catch(e){msg.textContent=e.message;}
  };
  function seek(seconds){
    const s=core.state();
    if(s.step!==6){showingOld=false;core.seeTake(false);$('showOriginalResult').click();}
    const player=s.step===6?$('compareRaw'):$('mainPreview');
    player.currentTime=Math.max(0,seconds-.45);
    player.scrollIntoView({block:'nearest'});player.play().catch(()=>{});
  }
  async function check(url){
    const id=core.identity(),key=++reviewId,btn=$('talkReview'),list=$('talkCheckList'),note=$('talkCheckNote');
    latestCheck=url;btn.dataset.busy='1';btn.disabled=true;
    note.textContent='本机正在抽查原片，无需重新生成…';list.replaceChildren();
    try{
      const report=await request('check',{...id,source:url});
      if(key!==reviewId||id.epoch!==epoch||source(core.state())!==url)return;
      note.textContent=(report.mode==='detailed'?'精细检查 · ':'')+report.sampled+' 帧抽查 · 嘴部亮度和动作仅供筛查，请播放确认。';
      for(const flag of report.checks){
        const row=document.createElement('details'),summary=document.createElement('summary'),hint=document.createElement('p');
        row.dataset.state=flag.state;
        summary.textContent=flag.name+' · '+({review:'建议回看',limited:'需人工看',normal:'未见明显异常'})[flag.state];
        hint.textContent=flag.note;row.append(summary,hint);
        for(const time of flag.times){const b=document.createElement('button');b.textContent=time+' 秒';b.onclick=()=>seek(time);row.append(b);}
        list.append(row);
      }
    }catch(e){if(key===reviewId)note.textContent=e.message;}
    finally{if(key===reviewId){btn.dataset.busy='';btn.disabled=false;}}
  }
  $('talkReview').onclick=()=>check(source(core.state()));
  window.addEventListener('talk:check',e=>{if(!room.hidden&&source(core.state())===e.detail)check(e.detail);});
  new MutationObserver(()=>{
    if(room.hidden&&new URL(location.href).searchParams.get('project')===core.currentProject())historyUrl('');
  }).observe(room,{attributes:true,attributeFilter:['hidden']});
})();
