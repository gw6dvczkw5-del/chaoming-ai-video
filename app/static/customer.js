(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  const yuan=fen=>'¥'+(fen/100).toFixed(2);
  const defaults={kind:'narration',script_source:'manual',performance_lines:[],performance_enabled:false,text:'',speaker:'Serena',style:'natural',photo:'',face_reference:'',actor_motion:'auto',background_motion:'auto',performance:'lively',voice:'',seconds:10,resolution:'768P',ratio:'9:16',merchant:'',facts:'',target_seconds:0,cloud_voice:'',voice_profile_id:'',voice_sample_id:'',music:'',music_preset:'',music_volume:12,promo_title:'',promo_subtitle:'',promo_template:'',promo_strategy:'visit',creative_template:'',creative_roles:[],promo_merchant_id:'',clips:[]};
  const fields=['kind','script_source','text','speaker','style','photo','face_reference','actor_motion','background_motion','performance','voice','seconds','resolution','ratio','merchant','facts','target_seconds','cloud_voice','voice_profile_id','voice_sample_id','music','music_volume','promo_title','promo_subtitle','promo_template','promo_strategy','promo_merchant_id'];
  const voiceDirections = window.FangxinVoicePerformance.create($('customerPerformance'), {
    onChange:()=>changed({target:$('customerPerformance')})
  });
  for(const [key,name] of Object.entries(window.FangxinVoicePerformance.STYLES))$('style').add(new Option(name,key));
  function syncPerformance(){voiceDirections.sync($('text').value,$('style').value);}
  const referenceMode=()=>$('kind').value==='h3_reference';
  function usesVisualScript(){return !referenceMode()&&($('kind').value==='h3'?$('h3UseFootage').checked:$('script_source').value==='visual');}
  let state=null,owner='',activeProject='',quote=null,pending=null,jobsSignature='',jobsContext='',assetsSignature='';
  let generation=0,refreshSequence=0,busy=false,creating=false,submitting=false,estimating=false,draftTimer=null;
  const drafts=new Map(),captionEdits=new Map();
  let transitionPanel=null,transitionSignature='';
  const projectRecordings=new Map();
  let conflictReview=null, transitioning=false;
  let currentCaptionEdit=null,capabilities=null,jobsPage=1,jobsTotal=0,jobsHasMore=false,historyItems=[],historyProject='',historySequence=0;
  let libraryItems=[],librarySignature='',librarySequence=0,libraryBusy=false,libraryMode='',libraryTarget='',libraryUpload=null,cloneSample='',sampleRecorder=null,sampleStream=null,sampleBlob=null,sampleUrl='',sampleTimer=null,sampleStarted=0,sampleSession=0;
  let promoLibraryData={merchants:[],items:[],categories:[],strategies:[]},promoLibrarySequence=0,promoLibraryShown=12,promoLibrarySignature='',promoLibraryBusy=false,promoMerchantEditing='',projectPromoIds=[],promoSelectedIds=new Set(),promoUploadCache=new Map();
  let ledgerPage=1,ledgerHasMore=false,captionTask=null,recorder=null,recordStream=null,recordBlob=null,recordUrl='',recordProject='',recordStarted=0,recordClock=null,recordOwner='',recordGeneration=0;
  const kindNames={narration:'自然旁白',cloud_narration:'云端旁白',promo:'实拍宣传片',h3:'照片人物口播',script:'推荐台词',assistant_chat:'AI对话',captions:'识别字幕',caption_render:'添加字幕',voice_clone:'创建本人音色',avatar_lipsync:'数字人口播'};
  kindNames.h3_reference='参考视频对口型';
  const audioRecording=a=>a.ext==='.webm'&&/^(录音旁白_|声音参考_)/.test(a.name);
  const videoAsset=a=>['.mp4','.mov','.m4v','.webm','.mkv'].includes(a.ext)&&!audioRecording(a);
  const videoPreviewUrl=url=>window.WorkbenchMediaPlayback.previewUrl(url);
  let materialMerchantId='';
  let retainPromoMusic=false;
  let manualPromoMusic=false;
  $('music').addEventListener('change',()=>{manualPromoMusic=true;});
  const smartMusic=window.FangxinSmartMusic.create({
    endpoint:'/api/customer/promo-music-plan',externalCatalog:true,
    manualPlayer:'musicPreview',manualSelect:'music',volumeInput:'music_volume',volumeScale:0.01,
    snapshot:scoreSnapshot,isLocked:()=>!activeProject||busy||estimating||submitting,
    onChange:()=>changed(),
    onPlan(){
      // A completed arrangement can arrive while a separate voice quote is open.
      rememberDraft();scheduleDraftSave();updateReady();
    }
  });
  const pointText=n=>Number(n||0).toLocaleString('zh-CN')+' 积分';
  function status(message,error=false){$('status').textContent=message;$('status').classList.toggle('error',error);}
  function stale(){const e=new Error('');e.stale=true;return e;}
  async function api(path,body,headers={},expected=generation){
    const response=await fetch('/api/customer/'+path,{method:body===undefined?'GET':'POST',headers:{...(body===undefined?{}:{'Content-Type':'application/json'}),...headers},body:body===undefined?undefined:JSON.stringify(body)});
    const data=await response.json();if(expected!==generation)throw stale();
    if(!response.ok||!data.ok){const e=new Error((data.message||'操作未完成')+(data.request_id?'\n错误编号：'+data.request_id:''));e.status=response.status;e.code=data.code||'';e.request_id=data.request_id||'';throw e;}return data;
  }
  function pendingKey(id=owner){return 'fx-customer-pending-'+id;}
  let quoteEpoch=0;
  function invalidate(){quoteEpoch++;quote=null;$('quote').hidden=true;}
  function savePending(value){
    pending=value;
    try{if(value)sessionStorage.setItem(pendingKey(),JSON.stringify(value));else sessionStorage.removeItem(pendingKey());}catch{}
    $('recover').hidden=!value;
    $('abandonQuote').hidden=true;
    if(value)$('receiptStatus').textContent='';
  }
  function options(select,items,label){const selected=select.value;select.replaceChildren();select.append(new Option('请选择'+label,''));items.forEach(a=>select.append(new Option(a.name,a.id)));if(items.some(a=>a.id===selected))select.value=selected;}
  function stopMedia(container){container.querySelectorAll('audio,video').forEach(m=>m.pause());}
  function resetEditor(){currentCaptionEdit=null;projectPromoIds=[];fields.forEach(key=>$(key).value=String(defaults[key]));$('clips').replaceChildren();voiceDirections.sync('','natural',[],false);showKind();}
  function clearContext(){
    releaseMixers();
    retainPromoMusic=false;
    smartMusic.restore({},false);
    smartMusic.setCatalog(null);
    $('promoTrackCount').textContent='';
    const cover=document.querySelector('.customer-hero-scene');
    cover.replaceChildren();delete cover.dataset.source;cover.hidden=true;materialMerchantId='';
    customerGuide.update('', null, [], false);
    $('customerProjectTitle').textContent='我的创作空间';$('customerProjectMeta').textContent='';$('greeting').textContent='';
    $('abandonQuote').hidden=true;
    $('receiptStatus').textContent='';
    $('workspace').inert=false;
    projectRecordings.clear();window.CustomerShotEditor.close();
    if($('leaveDraftDialog').open)$('leaveDraftDialog').close('stay');
    if($('draftConflictDialog').open)$('draftConflictDialog').close();
    if($('previousScriptDialog').open)$('previousScriptDialog').close();
    $('previousScriptCuts').replaceChildren();$('previousScriptReason').textContent='';$('previousScriptUse').onclick=null;
    conflictReview=null;
    $('reviewDraftConflict').hidden=true;
    resetTestRecharge();
    clearTimeout(draftTimer);draftTimer=null;stopMedia($('workspace'));discardRecording();discardSampleRecording();librarySequence++;promoLibrarySequence++;promoLibraryShown=12;promoLibraryData={merchants:[],items:[],categories:[],strategies:[]};promoLibrarySignature='';projectPromoIds=[];promoSelectedIds.clear();promoUploadCache.clear();$('promoLibraryConsent').checked=false;$('promoLibraryCards').replaceChildren();$('promoMerchantSelect').replaceChildren();if($('promoMerchantDialog').open)$('promoMerchantDialog').close();libraryItems=[];librarySignature='';$('voiceLibrary').replaceChildren();for(const id of ['libraryDialog','cloneDialog'])if($(id).open)$(id).close();capabilities=null;historyItems=[];historyProject='';historySequence++;jobsPage=1;ledgerPage=1;captionTask=null;captionEdits.clear();if($('captionDialog').open)$('captionDialog').close();$('capabilityStatus').replaceChildren();$('ledger').replaceChildren();state=null;owner='';activeProject='';pending=null;drafts.clear();
    jobsSignature=jobsContext=assetsSignature='';invalidate();$('assets').replaceChildren();$('jobs').replaceChildren();$('project').replaceChildren();$('projectName').value='';$('recover').hidden=true;
    resetEditor();renderPromoLibrary();$('workspace').hidden=true;$('login').hidden=false;$('upload').disabled=true;$('estimate').disabled=true;
    $('logout').hidden=false;$('logout').textContent='清除登录';$('returnToStudio').hidden=true;$('draftStatus').textContent='';
  }
  function expire(){const hadSession=!!state;generation++;clearContext();$('logout').hidden=!hadSession;status(hadSession?'登录已失效，请重新使用手机号和密码登录。':'',hadSession);}
  function media(a){const url='/api/customer/assets/'+a.id;let m;
    if(['.png','.jpg','.jpeg','.webp'].includes(a.ext)){m=el('img');m.alt=a.name;m.loading='lazy';}
    else if(videoAsset(a)){m=el('video');m.controls=true;m.playsInline=true;m.preload='metadata';}
    else{m=el('audio');m.controls=true;m.preload='none';}m.src=videoAsset(a)?videoPreviewUrl(url):url;return m;
  }
  let creativePanel=null, creativeTemplate='', creativeRecipe=[], creativeDecks=[];
  let extraPhotoIds=[];
  function shotPhotos(){
    const first=$('photo').value;
    if(!first)return [];
    return $('resolution').value==='1080P'?[first]:[first,...extraPhotoIds];
  }
  function actorForShots(count){
    const choice=$('actor_motion').value;
    return choice==='auto'?(count>1?'walk':'present'):choice;
  }
  function shotPhotoName(id){
    return Array.from($('photo').options).find(option=>option.value===id)?.text || '照片已移出';
  }
  function updatePhotoPlan(){
    const list=$('h3ShotLines'), ids=shotPhotos();
    const warning=$('h3PaceWarning');
    warning.textContent='';warning.hidden=true;
    list.replaceChildren();
    const walking=actorForShots(ids.length)==='walk', needsVision=walking||$('background_motion').value==='auto';
    $('h3WalkHint').hidden=!walking;
    const hint=$('h3MotionHint');
    hint.hidden=!needsVision;
    hint.textContent=capabilities?.script?.ready===false
      ?'当前未开通画面识别。可以选择原地讲述和安静背景继续制作。'
      :'画面识别计入本次报价，确认后才会开始。';
    const count=[...$('text').value.replace(/\s/gu,'')].length;
    const estimate=Math.max(4*Math.max(1,ids.length),window.H3DurationPlan.estimateSeconds(count,$('performance').value));
    const suggested=$('h3SuggestedLength');
    suggested.hidden=!count||estimate>60;
    suggested.textContent='用建议时长 · '+estimate+' 秒';
    suggested.onclick=()=>{
      $('seconds').value=String(estimate);
      if($('resolution').value==='1080P'&&estimate>30)$('resolution').value='2K';
      else if($('resolution').value==='2K'&&ids.length===1&&estimate>15&&estimate<=30)$('resolution').value='1080P';
      syncPhotoChoices();changed();
    };
    $('h3DraftHint').textContent=count?count+' 字，按当前语气约 '+estimate+' 秒。'+(estimate>60?'单条最长 60 秒，可以拆成两条或保留当前时长。':''):'先填写人物要说的台词，可自动估算时长。';
    if(!ids.length||!count)return;
    try{
      const plan=window.H3DurationPlan.plan($('text').value,Number($('seconds').value),ids.length,$('resolution').value,{allowFastSpeech:true});
      const pace=window.H3DurationPlan.fastSpeechWarning(plan);
      warning.textContent=pace?pace+' 可延长时长，也可确认后按原稿制作。':'';
      warning.hidden=!pace;
      for(const [index,part] of plan.entries()){
        const name=shotPhotoName(ids[index]||ids[0]);
        list.append(el('li',name+' · '+part.duration+' 秒 · '+part.text));
      }
    }catch(error){
      list.append(el('li',error.message,'muted'));
    }
  }
  function editPhotoOrder(ids){
    $('photo').value=ids[0]||'';
    extraPhotoIds=ids.slice(1);
    syncPhotoChoices();
    changed();
  }
  function syncPhotoChoices(){
    const first=$('photo').value,next=$('h3NextPhoto'),single=$('resolution').value==='1080P';
    const candidates=Array.from($('photo').options).filter(o=>o.value&&o.value!==first&&!extraPhotoIds.includes(o.value));
    next.replaceChildren(new Option('添加下一张照片',''),...candidates.map(o=>new Option(o.text,o.value)));
    next.disabled=single||!first||extraPhotoIds.length>=3||!candidates.length;
    $('seconds').max=single?'30':'60';
    const list=$('h3PhotoOrder'), ids=shotPhotos();
    list.replaceChildren();
    list.hidden=!ids.length;
    ids.forEach((id,index)=>{
      const row=el('li'), actions=el('div',undefined,'actions');
      const photo=el('img');photo.src='/api/customer/assets/'+encodeURIComponent(id);photo.alt='第 '+(index+1)+' 镜';photo.draggable=false;
      const caption=el('span',(index+1)+' · '+shotPhotoName(id));caption.title=caption.textContent;
      row.append(photo,caption);
      row.draggable=ids.length>1;
      row.ondragstart=e=>{e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('application/x-talk-photo',id);};
      row.ondragover=e=>{if(e.dataTransfer.types.includes('application/x-talk-photo')){e.preventDefault();row.classList.add('drop-here');}};
      row.ondragleave=()=>row.classList.remove('drop-here');
      row.ondrop=e=>{
        e.preventDefault();row.classList.remove('drop-here');
        const other=ids.indexOf(e.dataTransfer.getData('application/x-talk-photo'));
        if(other<0||other===index)return;
        const order=ids.slice();order.splice(index,0,order.splice(other,1)[0]);editPhotoOrder(order);
      };
      if(ids.length===1){list.append(row);return;}
      for(const [delta,label] of [[-1,'前移'],[1,'后移']]){
        const target=index+delta;
        const button=el('button',label);button.type='button';
        button.setAttribute('aria-label',label+'第 '+(index+1)+' 镜照片');
        button.disabled=target<0||target>=ids.length;
        button.onclick=()=>{
          const order=ids.slice();
          [order[target],order[index]]=[order[index],order[target]];
          editPhotoOrder(order);
          const focusRow=list.children[target];
          focusRow?.querySelector('button:not(:disabled)')?.focus();
        };
        actions.append(button);
      }
      const remove=el('button','移除');remove.type='button';
      remove.setAttribute('aria-label','移除第 '+(index+1)+' 镜照片');
      remove.onclick=()=>editPhotoOrder(ids.filter(item=>item!==id));
      actions.append(remove); row.append(actions); list.append(row);
    });
    updatePhotoPlan();
  }
  $('h3NextPhoto').addEventListener('change',()=>{
    const id=$('h3NextPhoto').value;
    if(id&&!extraPhotoIds.includes(id)&&extraPhotoIds.length<3){extraPhotoIds.push(id);syncPhotoChoices();changed();}
  });
  for(const id of ['actor_motion','background_motion','performance'])$(id).addEventListener('change',updatePhotoPlan);
  for(const id of ['text','seconds'])$(id).addEventListener('input',updatePhotoPlan);
  $('resolution').addEventListener('change',syncPhotoChoices);
  $('photo').addEventListener('change',()=>{extraPhotoIds=extraPhotoIds.filter(id=>id!==$('photo').value);syncPhotoChoices();});
  function editorDraft(){
    const draft={};fields.forEach(key=>draft[key]=['seconds','target_seconds','music_volume'].includes(key)?Number($(key).value):$(key).value);
    if(draft.kind==='h3'&&draft.photo&&draft.resolution!=='1080P'&&extraPhotoIds.length)draft.photo_ids=[draft.photo,...extraPhotoIds];
    if(referenceMode())Object.assign(draft,{kind:'h3',reference_scene:$('referenceScene').value,
      reference_photo:$('referencePhoto').value,reference_video:$('referenceVideo').value});
    const reading=voiceDirections.getState();
    const keepRows=reading.enabled||reading.rows.some(row=>row.style!==draft.style);
    Object.assign(draft,selectedMusic(),{performance_enabled:reading.enabled,performance_lines:keepRows?reading.rows:[]});
    if(retainPromoMusic||draft.kind==='promo'){
      const score=smartMusic.state();
      draft.music_mode=score.promoMusicMode;
      draft.music_plan=score.promoMusicPlan?JSON.parse(score.promoMusicPlan):null;
      if(draft.music_mode==='smart')draft.music=draft.music_preset='';
    }
    draft.creative_template=creativeTemplate;
    draft.creative_roles=creativeRecipe;
    draft.clips=Array.from($('clips').children).map(box=>({key:box.dataset.key,asset:box.querySelector('[data-asset]').dataset.asset,selected:box.querySelector('[data-asset]').checked,...(box.querySelector('[data-field=locked]').checked?{locked:true}:{}),start:Number(box.querySelector('[data-field=start]').value),seconds:Number(box.querySelector('[data-field=seconds]').value),caption:box.querySelector('[data-field=caption]').value,speech:box.querySelector('[data-field=speech]').value,delivery:box.querySelector('[data-field=delivery]').value,category:box.dataset.category||'other',...(box.dataset.transition&&box.dataset.transition!=='cut'?{transition:box.dataset.transition}:{})}));draft.promo_library_ids=[...projectPromoIds];draft.caption_edit=currentCaptionEdit;return draft;
  }
  function rememberDraft(){
    if(!owner||!activeProject)return;const entry=drafts.get(activeProject);if(!entry)return;
    const draft=editorDraft(),signature=JSON.stringify(draft);
    if(signature===entry.editorSnapshot)return;
    entry.editorSnapshot=signature;
    if(signature===JSON.stringify(entry.draft))return;
    entry.draft=draft;entry.dirty=true;entry.changed++;entry.failed=false;$('draftStatus').textContent='草稿尚未保存…';
  }
  async function flushDraft(project=activeProject,expected=generation){
    const entry=drafts.get(project);
    if(!entry)return;
    if(entry.conflict)throw new Error('这份草稿存在两个版本，请先点“处理草稿冲突”。');
    if(!entry.dirty)return;
    if(entry.saving){await entry.saving;if(expected!==generation)throw stale();return flushDraft(project,expected);}
    const saved=JSON.parse(JSON.stringify(entry.draft)),changed=entry.changed;
    entry.saving=(async()=>{
      try{const result=await api('draft',{project,revision:entry.revision,draft:saved},{},expected);entry.revision=result.revision;entry.dirty=entry.changed!==changed;entry.failed=false;if(!entry.dirty&&saved.caption_edit){const edit=captionEdits.get(saved.caption_edit.caption_job);if(edit)edit.dirty=false;}if(project===activeProject)$('draftStatus').textContent=entry.dirty?'草稿尚未保存…':'草稿已自动保存';}
      catch(e){if(!e.stale){entry.failed=true;entry.conflict=e.status===409;if(project===activeProject){$('reviewDraftConflict').hidden=!entry.conflict;$('draftStatus').textContent=entry.conflict?'另一页面已保存新版，本页改动仍保留。':'草稿未保存，请检查输入后点“保存草稿”重试。';}}throw e;}
      finally{entry.saving=null;}
    })();await entry.saving;if(entry.dirty&&!entry.failed)return flushDraft(project,expected);
  }
  function scheduleDraftSave(){
    clearTimeout(draftTimer);draftTimer=setTimeout(()=>act(()=>flushDraft()),800);
  }
  function changed(event){
    const target=event?.target;
    if(target?.closest('#customerTransitions,#customerCreativePresets'))return;
    if(target!==$('customerPerformance') && target?.closest('#customerPerformance'))return;
    let scriptChanged = target === $('text');
    if (event?.shotsChanged || target?.matches('#clips [data-field=speech], #clips [data-asset]')) {
      const previous = drafts.get(activeProject)?.draft?.clips || [];
      const was = previous.filter(clip => clip.selected).map(clip => clip.speech || '').join('');
      if (was === $('text').value) {
        const next = editorDraft().clips.filter(clip => clip.selected).map(clip => clip.speech).join('');
        if (next.length <= $('text').maxLength && next !== was) {
          $('text').value = next;
          scriptChanged = true;
        } else if (next.length > $('text').maxLength) status('分镜台词合计超过 500 字。缩短分镜台词后再核对旁白总稿。',true);
      }
    }
    syncPerformance();
    if(scriptChanged || ['speaker','style','customerPerformance'].includes(target?.id)){
      const adopted=state?.assets.find(a=>a.id===$('voice').value);
      if(adopted?.origin==='result'&&['.wav','.mp3','.m4a'].includes(adopted.ext)){
        $('voice').value='';status('声音设置已修改。生成并试听新的旁白后，再用于宣传片。');
      }
    }
    if(event?.target?.id==='cloudNarrationVoice')return;invalidate();syncReadingScript();renderVoiceChoices();syncPromo();updateReady();rememberDraft();scheduleDraftSave();}
  function visibilityButton(asset,remove){
    const button=el('button',remove?'移出作品':'恢复到作品');button.type='button';
    const cancel=el('button','取消');cancel.type='button';cancel.hidden=true;
    let keepCaption=false,closeQuotes=false;
    cancel.onclick=()=>{
      keepCaption=false;closeQuotes=false;cancel.hidden=true;
      button.textContent='移出作品';$('projectAssetStatus').textContent='已取消，素材和报价均已保留。';button.focus();
    };
    button.onclick=()=>act(async()=>{
      const project=activeProject,expected=generation,message=$('projectAssetStatus');
      if(asset.project!==project)return;
      button.disabled=true;cancel.disabled=true;
      try{
        if(remove){rememberDraft();await flushDraft(project,expected);}
        if(project!==activeProject||expected!==generation)throw stale();
        const result=await api('project-assets/'+(remove?'remove':'restore'),
          {project,asset:asset.id,keep_caption:keepCaption,close_quotes:closeQuotes},{},expected);
        if(project!==activeProject||expected!==generation)throw stale();
        if(result.closed_quotes?.includes(quote?.id))invalidate();
        await refresh();
        if(project!==activeProject||expected!==generation)throw stale();
        const count=result.closed_quotes?.length||0;
        message.textContent=asset.name+(remove?' 已移出，可在下方恢复。':' 已恢复，可以重新选用。')+(count?'已关闭 '+count+' 份未提交报价。':'');
        if(remove)$('removedProjectAssets').open=true;
      }catch(error){
        if(project!==activeProject||expected!==generation)throw stale();
        message.textContent=error.message;
        if(error.code==='asset_caption_in_use'){keepCaption=true;button.textContent='保留字幕并移出';cancel.hidden=false;return;}
        if(error.code==='asset_quote_in_use'){closeQuotes=true;button.textContent='关闭未提交报价并移出';cancel.hidden=false;return;}
        throw error;
      }finally{button.disabled=false;cancel.disabled=false;}
    });
    const controls=document.createDocumentFragment();controls.append(button,cancel);return controls;
  }
  function syncShotMoves(){
    for(const box of $('clips').children){
      box.querySelector('[data-shot-move="up"]').disabled=!box.previousElementSibling;
      box.querySelector('[data-shot-move="down"]').disabled=!box.nextElementSibling;
    }
  }
  function assetViews(force=false,draftOverride=null){
    if(!state)return;const all=state.assets.filter(a=>a.project===activeProject);
    const signature=activeProject+JSON.stringify(all);if(!force&&signature===assetsSignature)return;assetsSignature=signature;
    const assets=all.filter(a=>!a.removed),removed=all.filter(a=>a.removed&&a.origin==='upload');
    const list=$('removedProjectAssetList'),details=$('removedProjectAssets'),message=$('projectAssetStatus');
    if(message.dataset.project!==activeProject){message.textContent='';message.dataset.project=activeProject;details.open=false;}
    details.hidden=!removed.length;$('removedProjectAssetCount').textContent=String(removed.length);list.replaceChildren();
    for(const item of removed){const row=el('div',undefined,'asset');row.append(el('small',item.name),visibilityButton(item,false));list.append(row);}
    const draft=draftOverride||editorDraft(),currentClips=draft.clips||[];
    const serverClips=state.projects.find(p=>p.id===activeProject)?.draft?.clips||[];
    const previous=new Map(serverClips.map(c=>[c.asset,c])),shown=new Set(currentClips.map(c=>c.asset));
    stopMedia($('assets'));$('assets').replaceChildren();$('clips').replaceChildren();
    const uploads=assets.filter(a=>a.origin!=='result');
    if(!uploads.length)$('assets').append(el('p',removed.length?'当前没有可用素材。可以上传新文件，或恢复下方已移出的素材。':'还没有上传素材，先放入门店实拍或客户录音。','empty'));
    const previews=new Map();
    uploads.forEach(a=>{const card=el('div',undefined,'asset'),preview=media(a);if(videoAsset(a))previews.set(a.id,preview);card.append(preview,el('small',a.name));const actions=el('div',undefined,'asset-actions');
      if(videoAsset(a)){const b=el('button','识别这段视频字幕');b.type='button';b.dataset.requiresCaptions='';b.disabled=!capabilities?.captions?.ready;b.onclick=()=>act(()=>requestQuote({kind:'captions',payload:{project:activeProject,source:a.id,reference_text:$('text').value}},'识别字幕 · '+a.name));actions.append(b);const save=el('button','存入门店素材库');save.type='button';save.onclick=()=>act(()=>saveExistingPromoAsset(a));actions.append(save);}
      if(['.wav','.mp3','.m4a','.ogg','.aac'].includes(a.ext)||audioRecording(a)){const b=el('button','用作本片旁白');b.type='button';b.dataset.useVoice='';b.onclick=()=>{$('voice').value=a.id;adoptCustomerVoice();};actions.append(b);}
      if(a.origin==='upload'&&!a.library_copy)actions.append(visibilityButton(a,true));card.append(actions);$('assets').append(card);});
    const portraits=uploads.filter(a=>['.png','.jpg','.jpeg','.webp'].includes(a.ext));
    options($('photo'),portraits,'照片');
    options($('face_reference'),portraits,'笑脸参考图');
    $('face_reference').options[0].textContent='不使用笑脸参考图';
    $('face_reference').value=draft.face_reference||'';
    renderMusicChoices(draft);
    options($('voice'),assets.filter(a=>['.wav','.mp3','.m4a','.ogg','.mp4','.mov','.webm'].includes(a.ext)),'声音素材');
    const videos=uploads.filter(videoAsset);
    options($('referencePhoto'),portraits,'人物照片');
    options($('referenceVideo'),videos,'参考视频');
    $('referencePhoto').value=draft.reference_photo||'';
    $('referenceVideo').value=draft.reference_video||'';
    syncReferencePreview();
    const videosById=new Map(videos.map(a=>[a.id,a]));
    const ordered=[...currentClips.filter(c=>videosById.has(c.asset)).map(c=>[videosById.get(c.asset),c]),
      ...videos.filter(a=>!shown.has(a.id)).map(a=>[a,previous.get(a.id)])];
    ordered.forEach(([a,saved])=>{
      const box=el('div',undefined,'asset'),label=el('label'),check=el('input');check.type='checkbox';check.dataset.asset=a.id;label.append(check,document.createTextNode(a.name));box.append(label);
      const initialSeconds=videos.length===1?'4':'3';
      const row=el('div',undefined,'row');[['起点（秒）','start','0'],['使用时长（秒）','seconds',initialSeconds]].forEach(([name,key,value])=>{const l=el('label',name),input=el('input');input.type='number';input.step=key==='seconds'?'.001':'.1';input.min=key==='start'?'0':'.5';input.max=key==='start'?'3600':'30';input.value=value;input.dataset.field=key;l.append(input);row.append(l);});box.append(row);
      const l=el('label','画面短标题（可选，不是逐句口播字幕）'),caption=el('input');caption.maxLength=80;caption.dataset.field='caption';l.append(caption);const spoken=el('label','此镜要说的话'),speech=el('textarea');speech.rows=2;speech.maxLength=500;speech.dataset.field='speech';spoken.append(speech);const tone=el('label','说话提示（用于核对表达）'),delivery=el('input');delivery.maxLength=100;delivery.dataset.field='delivery';tone.append(delivery);box.append(spoken);const detail=el('details',undefined,'shot-notes');detail.append(el('summary','画面标题与语气'),l,tone);box.append(detail);
      box.dataset.key=saved?.key||crypto.randomUUID();
      box.dataset.category=saved?.category||'other';box.dataset.transition=saved?.transition||'cut';if(saved){check.checked=saved.selected;box.querySelector('[data-field=start]').value=saved.start;box.querySelector('[data-field=seconds]').value=saved.seconds;caption.value=saved.caption||'';speech.value=saved.speech||'';delivery.value=saved.delivery||'';}
      const preview=previews.get(a.id),lengthInput=box.querySelector('[data-field=seconds]');
      let edited=false;
      lengthInput.addEventListener('input',()=>{edited=true;});
      const applyDuration=()=>{
        if(!box.isConnected||!Number.isFinite(preview.duration)||preview.duration<=0)return;
        box.dataset.duration=String(preview.duration);
        if(!saved&&!edited&&Number(lengthInput.value)>preview.duration){
          lengthInput.value=String(Math.max(0.5,Math.floor(preview.duration*10)/10));
          if(check.checked){changed();return;}
        }
        syncPromo();updateReady();
      };
      const lockLabel=el('label',undefined,'shot-lock'),lock=el('input');lock.type='checkbox';lock.dataset.field='locked';lock.checked=!!(saved?.locked&&check.checked);lockLabel.append(lock,document.createTextNode('固定这段画面'));box.append(lockLabel);
      const review=el('button','预览 / 换这一镜');review.type='button';review.className='shot-review';review.onclick=()=>act(()=>openShotReview(box));
      const refreshLock=()=>{if(!check.checked)lock.checked=false;lock.disabled=!check.checked;lockLabel.hidden=!check.checked;review.hidden=!check.checked;box.classList.toggle('shot-selected',check.checked);
        row.querySelectorAll('input').forEach(field=>field.readOnly=lock.checked);box.classList.toggle('shot-is-fixed',lock.checked);};
      check.addEventListener('change',refreshLock);lock.addEventListener('change',refreshLock);refreshLock();
      box.insertBefore(review,row);
      for(const [direction,label] of [['up','↑ 上移'],['down','↓ 下移']]){
        const move=el('button',label);
        move.type='button';move.dataset.shotMove=direction;
        move.onclick=()=>{
          const up=direction==='up',other=up?box.previousElementSibling:box.nextElementSibling;
          if(!other)return;
          box.parentNode.insertBefore(up?box:other,up?other:box);
          syncShotMoves();
          changed({shotsChanged:true});
        };
        box.append(move);
      }
      const again=el('button','用此素材再截一镜');again.type='button';
      again.onclick=()=>{const draft=editorDraft(),i=Array.from($('clips').children).indexOf(box),source=draft.clips[i];
        const start=Number(source.start)+Number(source.seconds),duration=Number(box.dataset.duration)||30;
        if(duration-start<.5){status('这段素材已到结尾，请调整新镜头的起点。',true);return;}
        draft.clips.splice(i+1,0,{...source,key:crypto.randomUUID(),selected:true,locked:false,start,seconds:Math.min(3,duration-start),speech:'',caption:''});
        assetViews(true,draft);changed({shotsChanged:true});
      };box.append(again);$('clips').append(box);
      if(preview.readyState>=1)applyDuration();else preview.addEventListener('loadedmetadata',applyDuration,{once:true});
    });
    syncShotMoves();
    for(const key of ['photo','voice'])if(assets.some(a=>a.id===draft[key]))$(key).value=draft[key];
    if($('kind').value==='h3'){
      extraPhotoIds=extraPhotoIds.filter(id=>portraits.some(a=>a.id===id));
      syncPhotoChoices();
      for(const b of $('assets').querySelectorAll('[data-use-voice]'))b.textContent='用作参考声音';
    }
  }
  function openShotReview(box){
    const getIndex=()=>Array.from($('clips').children).indexOf(box);
    const current=editorDraft(),index=getIndex(),selected=current.clips.filter(c=>c.selected);
    if(index<0||!current.clips[index]?.selected)return;
    const shot=current.clips[index],project=activeProject,expected=generation;
    const timelineStart=current.clips.slice(0,index).filter(c=>c.selected).reduce((sum,c)=>sum+c.seconds,0);
    const candidates=state.assets.filter(a=>a.project===project&&!a.removed&&a.origin==='upload'&&videoAsset(a));
    window.CustomerShotEditor.open({shot,candidates,timelineStart,number:selected.indexOf(shot)+1,voice:current.voice,
      apply(change){
        if(expected!==generation||activeProject!==project||!box.isConnected||index!==getIndex())throw new Error('作品或素材已更新，请重新打开这一镜。');
        const draft=editorDraft(),before=draft.clips[index];
        if(before.locked||JSON.stringify(before)!==JSON.stringify(shot))throw new Error('这段画面设置已更新，请重新打开。');
        if(!state.assets.some(a=>a.project===project&&a.id===change.asset&&!a.removed&&a.origin==='upload'&&videoAsset(a)))throw new Error('这段视频已移出本作品，请重新选择。');
        const category=draft.clips.find(c=>c.asset===change.asset)?.category||'other';
        draft.clips[index]={...before,...change,category};
        draft.clips=draft.clips.filter((c,i)=>i===index||c.asset!==change.asset||c.selected);
        if(!draft.clips.some(c=>c.asset===before.asset))draft.clips.push({...before,locked:false,selected:false,speech:'',caption:'',delivery:''});
        assetViews(true,draft);changed({shotsChanged:true});status('已更新第 '+(selected.indexOf(shot)+1)+' 镜，其他已选镜头保留。');
        $('clips').children[index]?.querySelector('.shot-review')?.focus();
      }});
  }
  const jobMixers=new Set();
  function releaseMixers(){
    for(const mixer of jobMixers)mixer.destroy();
    jobMixers.clear();
  }
  function promoMixer(box,job,actions,download){
    const player=box.querySelector('video');
    if(!player||!window.PromoLevels)return;
    const toggle=el('button','调节音量','pl-open');
    toggle.type='button';
    const link=actions.querySelector('a');
    const result=job.result;
    const original=()=>download('下载调音前原片',result.original_asset);
    if(result.original_asset){
      link.textContent='下载调音版';
      original();
    }
    toggle.onclick=()=>{
      toggle.remove();
      const mix=window.PromoLevels.mount({
        container:box,player,customer:true,params:()=>({job:job.id,asset:result.asset}),
        onChange(dirty){
          link.textContent=dirty?'下载已保存版':result.original_asset?'下载调音版':'下载原片';
        },
        onSaved(data){
          const first=!result.original_asset;
          Object.assign(result,data.result);
          link.href=result.url+'?download=1';
          link.textContent='下载调音版';
          if(first)original();
          const latest=historyItems.find(item=>item.id===job.id);
          if(latest)latest.result=result;
        }
      });
      jobMixers.add(mix);
      box.insertBefore(box.querySelector('.promo-levels'),actions);
    };
    box.append(toggle);
  }
  function jobViews(force=false){
    if(!state)return;
    const context=owner+'/'+activeProject+'/'+jobsPage,jobs=historyProject===activeProject?historyItems:[],signature=JSON.stringify(jobs);
    if(!force&&context===jobsContext&&(signature===jobsSignature||Array.from($('jobs').querySelectorAll('audio,video')).some(m=>!m.paused&&!m.ended)))return;
    if(!force&&context===jobsContext&&Array.from(jobMixers).some(m=>m.dirty||m.saving))return;
    releaseMixers();
    jobsContext=context;jobsSignature=signature;stopMedia($('jobs'));$('jobs').replaceChildren();
    $('jobProject').textContent=activeProject?(state.projects.find(p=>p.id===activeProject)?.name||'当前作品')+' · '+jobsTotal+' 条任务':'先选择一个作品';
    $('jobsPage').textContent='第 '+jobsPage+' 页';$('jobsPrev').disabled=jobsPage<=1;$('jobsNext').disabled=!jobsHasMore;
    $('jobsPrev').closest('.pager').hidden=jobsPage===1&&!jobsHasMore;
    if(!jobs.length)$('jobs').append(el('p','这个作品还没有制作任务。上传素材、确认内容后即可开始。','empty'));
    const labels={queued:'排队中',running:'制作中',completed:'已完成',failed:'未完成',needs_review:'等待制作方核对',closed:'已结案',canceled:'已取消'};
    jobs.forEach(j=>{const box=el('div',undefined,'job'),cost=j.billing_mode==='points'?pointText(j.points):yuan(j.amount);box.append(el('span',labels[j.status]||j.status,'tag'),el('p',j.result?.reference_sync?kindNames.h3_reference:kindNames[j.kind]||'制作任务','job-kind'),el('p',j.message));
      const result=j.result||{},actions=el('div',undefined,'actions');
      const folded=j.status==='completed' && Boolean(result.asset);
      const info=folded?el('details',undefined,'job-info'):box;
      if(folded)info.append(el('summary','费用与任务编号'));
      const progress=el('progress');progress.max=100;progress.value=j.progress;
      if(!folded)info.append(progress);
      info.append(el('small',cost+(j.accounting==='held'?' · 冻结中':j.accounting==='released'?' · 已返还/释放':' · 已记用量')),el('small','任务编号：'+j.id,'job-id'));
      if(j.kind==='assistant_chat'&&typeof result.reply==='string')box.append(el('p',result.reply,'suggestion'));
      if(result.asset&&j.kind!=='assistant_chat'){const a=state.assets.find(a=>a.id===result.asset)||{id:result.asset,ext:['narration','cloud_narration','voice_clone'].includes(j.kind)?'.wav':'.mp4',name:'制作结果'};box.append(media(a));
        const download=(label,id)=>{const link=el('a',label,'button');link.href='/api/customer/assets/'+encodeURIComponent(id)+'?download=1';link.download='';actions.append(link);};
        const videoResult=['h3','avatar_lipsync','promo'].includes(j.kind);
        download(j.kind==='caption_render'?'下载包装成片':videoResult?'下载原片':'下载结果',result.asset);
        if(j.kind==='promo'&&j.status==='completed'&&!a.removed)promoMixer(box,j,actions,download);
        if(j.kind==='caption_render'&&/^[a-f0-9]{32}$/.test(result.source||'')){
          const source=state.assets.find(asset=>asset.id===result.source&&asset.project===j.project);
          if(!source?.removed){
            download('下载包装前视频',result.source);
            const original=el('details',undefined,'job-info');original.append(el('summary','看包装前视频'));
            original.addEventListener('toggle',()=>{
              if(!original.open)stopMedia(original);
              else if(original.children.length===1)original.append(media(source||{id:result.source,ext:'.mp4',name:'包装前视频'}));
            });
            box.append(original);
          }
        }
        if(['narration','cloud_narration'].includes(j.kind)){const use=el('button','用于宣传片');use.type='button';use.onclick=()=>usePromoVoice(j,use);actions.append(use);}
        if(['promo','h3','caption_render','avatar_lipsync'].includes(j.kind)){const captions=el('button','识别并校对字幕');captions.type='button';captions.dataset.requiresCaptions='1';captions.disabled=!capabilities?.captions?.ready;captions.onclick=()=>act(()=>requestQuote({kind:'captions',payload:{project:activeProject,source:result.asset,reference_text:$('text').value}},'识别成片字幕'));actions.append(captions);}}
      if(j.kind==='script'&&j.status==='completed'&&Array.isArray(result.drafts)){result.drafts.forEach((draft,index)=>{const card=el('div',undefined,'suggestion');card.append(el('strong',draft.label||'推荐稿 '+(index+1)),el('p',draft.speech||''));const use=el('button','采用这份台词');use.type='button';use.textContent='采用台词与镜头安排';use.onclick=()=>act(()=>adoptScriptPlan(j,draft));card.append(use);box.append(card);});if(result.basis)box.append(el('p',String(result.basis),'muted'));}
      if(j.kind==='captions'&&j.status==='completed'&&Array.isArray(result.cues)){const review=el('button','打开字幕校对');review.type='button';review.onclick=()=>act(()=>openCaptions(j));actions.append(review);box.append(el('p',result.cues.length+' 句识别结果，校对确认后再添加到视频。','muted'));}
      if(j.status==='queued'){const button=el('button','取消排队');button.type='button';button.onclick=()=>act(async()=>{button.disabled=true;try{await api('cancel',{id:j.id});await refresh();}finally{button.disabled=false;}});actions.append(button);}
      if(['failed','canceled'].includes(j.status))box.append(el('p','已返还或释放本次占用。检查内容后，可重新估算再提交。','muted'));
      if(j.status==='needs_review')box.append(el('p','请将任务编号发给制作方核对。当前保留占用，不会自动重复生成。','muted'));
      box.append(actions);if(folded)box.append(info);$('jobs').append(box);
    });
  }
  async function loadJobs(page=jobsPage){
    const project=activeProject,expected=generation,sequence=++historySequence;if(!project){historyItems=[];historyProject='';jobViews(true);return;}
    const data=await api('jobs?project='+encodeURIComponent(project)+'&page='+page+'&page_size=10',undefined,{},expected);
    if(activeProject!==project||sequence!==historySequence)return;historyProject=project;historyItems=data.items||[];jobsPage=data.page||page;jobsTotal=data.total||0;jobsHasMore=!!data.has_more;jobViews();
  }
  function savedDraft(project){
    return {draft:project.draft||{},revision:project.draft_revision||0,dirty:false,changed:0,saving:null,conflict:false,failed:false};
  }
  function restoreDraftEditor(){
    invalidate();resetEditor();
    $('h3UseFootage').checked=false;
    const entry=drafts.get(activeProject),draft={...defaults,...entry?.draft};
    if(draft.kind==='h3'&&draft.reference_scene)draft.kind='h3_reference';
    $('referenceScene').value=draft.reference_scene||'original';
    $('referenceRights').checked=false;
    $('referenceStatus').textContent='';
    // Saved drafts from before the delivery selector used natural delivery.
    if(entry?.revision && !entry.draft.performance)draft.performance='natural';
    extraPhotoIds=Array.isArray(draft.photo_ids)?draft.photo_ids.slice(1,4):[];
    creativeTemplate=draft.creative_template;
    creativeRecipe=draft.creative_roles;
    retainPromoMusic=!!draft.music_mode;
    manualPromoMusic=!!(draft.music||draft.music_preset||(entry?.revision&&draft.music_mode!=='smart'));
    const newScore=!entry?.revision&&!draft.music_mode&&!draft.music&&!draft.music_preset;
    smartMusic.restore({promoMusicMode:draft.music_mode,promoMusicPlan:JSON.stringify(draft.music_plan||null)},newScore);
    fields.forEach(key=>$(key).value=String(draft[key]));voiceDirections.sync(draft.text,draft.style,draft.performance_lines,draft.performance_enabled);projectPromoIds=Array.isArray(draft.promo_library_ids)?[...draft.promo_library_ids]:[];if(draft.promo_merchant_id)$('promoMerchantSelect').value=draft.promo_merchant_id;currentCaptionEdit=draft.caption_edit||null;assetViews(true,draft);syncPhotoChoices();showKind();syncReadingScript();
    if(entry)entry.editorSnapshot=JSON.stringify(editorDraft());
    $('reviewDraftConflict').hidden=!entry?.conflict;
    $('draftStatus').textContent=entry?.conflict?'另一页面已保存新版，本页改动仍保留。':entry?.dirty?'草稿尚未保存…':activeProject?'草稿已载入':'';
  }
  function applyUpdatedDraft(){
    if(currentCaptionEdit)captionEdits.delete(currentCaptionEdit.caption_job);
    if(captionTask)captionEdits.delete(captionTask.id);
    if($('captionDialog').open)$('captionDialog').close();
    captionTask=null;restoreDraftEditor();
  }
  function draftDifferences(local,remote){
    const names={reference_scene:'出镜场景',reference_photo:'对口型照片',reference_video:'参考视频',script_source:'台词来源',performance_lines:'逐句语气',performance_enabled:'逐句语气',text:'台词',clips:'镜头',caption_edit:'校对字幕',merchant:'门店名称',facts:'门店资料',kind:'视频类型',
      voice:'配音',music:'配乐',music_preset:'配乐',music_mode:'配乐方式',music_plan:'分段配乐',music_volume:'配乐音量',photo:'照片',face_reference:'笑脸参考图',promo_title:'主标题',promo_subtitle:'副标题'};
    const result=new Set();
    for(const key of new Set([...Object.keys(local),...Object.keys(remote)])){
      const fallback=key==='promo_library_ids'?[]:defaults[key]??null;
      if(JSON.stringify(local[key]??fallback)!==JSON.stringify(remote[key]??fallback))result.add(names[key]||'其他制作设置');
    }
    return [...result].join('、')||'两份内容相同';
  }
  $('reviewDraftConflict').onclick=()=>act(async()=>{
    const project=activeProject, expected=generation;
    rememberDraft();
    const data=await api('state',undefined,{},expected);
    if(activeProject!==project||!drafts.get(project)?.conflict)return;
    const remote=data.projects.find(item=>item.id===project);
    if(!remote)throw new Error('未找到这份作品，请刷新作品列表。');
    conflictReview={project,remote,expected};
    const local=drafts.get(project).draft;
    $('draftDifferences').textContent='两份草稿的差异：'+draftDifferences(local,remote.draft||{});
    $('localDraftPreview').value=local.text||'';
    $('remoteDraftPreview').value=remote.draft?.text||'';
    if(!$('draftConflictDialog').open)$('draftConflictDialog').showModal();
  });
  $('keepDraftEditing').onclick=()=>$('draftConflictDialog').close();
  $('draftConflictDialog').addEventListener('close',()=>{conflictReview=null;});
  function reviewedDraft(){
    const review=conflictReview;
    $('draftConflictDialog').close();
    if(!review||review.expected!==generation||review.project!==activeProject||!drafts.get(activeProject)?.conflict)throw stale();
    return review;
  }
  $('useRemoteDraft').onclick=()=>act(async()=>{
    const {project,remote}=reviewedDraft();
    drafts.set(project,savedDraft(remote));applyUpdatedDraft();
    $('draftStatus').textContent='已采用刚刚核对的已保存草稿。';
  });
  $('saveLocalDraft').onclick=()=>act(async()=>{
    const {project,remote,expected}=reviewedDraft(),entry=drafts.get(project);
    entry.revision=remote.draft_revision;entry.conflict=false;entry.dirty=true;
    $('reviewDraftConflict').hidden=true;
    await flushDraft(project,expected);
  });
  function showProjectOverview(){
    $('startReference').hidden=referenceMode();
    const project=state?.projects.find(item=>item.id===activeProject);
    const uploads=(state?.assets||[]).filter(item=>item.project===activeProject && !item.removed && item.origin!=='result');
    $('customerProjectTitle').textContent=project?.name||'我的创作空间';
    $('customerProjectMeta').textContent=project
      ? (kindNames[$('kind').value]||'视频作品')+' · '+uploads.length+' 份素材'
      : '';
    const hasProject=Boolean(project);
    $('project').closest('label').hidden=!state?.projects?.length;
    $('customerMaterialControls').hidden=!hasProject;
    $('customerGoEditor').hidden=!uploads.length;
    $('editor').hidden=!hasProject;
    $('resultStep').hidden=!hasProject;
    const scene=document.querySelector('.customer-hero-scene');
    const visual=uploads.find(item=>videoAsset(item)||['.jpg','.jpeg','.png','.webp'].includes(item.ext));
    if(scene.dataset.source===(visual?.id||''))return;
    scene.dataset.source=visual?.id||'';
    scene.replaceChildren();
    scene.hidden=!visual;
    if(!visual)return;
    const url='/api/customer/assets/'+encodeURIComponent(visual.id);
    const preview=el(videoAsset(visual)?'video':'img');
    if(videoAsset(visual)){
      preview.preload='metadata';preview.muted=true;preview.playsInline=true;
      preview.addEventListener('loadedmetadata',()=>{if(Number.isFinite(preview.duration))preview.currentTime=Math.min(.08,preview.duration/2);},{once:true});
      preview.src=videoPreviewUrl(url);
    }else{preview.alt='';preview.src=url;}
    preview.addEventListener('error',()=>{if(preview.parentElement===scene)scene.hidden=true;},{once:true});
    scene.append(preview);
  }

  const workflowNav=document.querySelector('.workflow-nav');
  function markWorkspaceSection(id){
    for(const link of workflowNav.querySelectorAll('a')){
      if(link.hash==='#'+id)link.setAttribute('aria-current','location');
      else link.removeAttribute('aria-current');
    }
  }
  const workspaceSections=Array.from(workflowNav.querySelectorAll('a'),link=>$(link.hash.slice(1)));
  let preferredSection='promoLibraryPanel',navigationFrame=0,followScroll=false;
  function selectWorkspaceSection(id){
    followScroll=false;
    preferredSection=id;
    markWorkspaceSection(id);
  }
  function trackWorkspaceSection(){
    navigationFrame=0;
    if($('workspace').hidden||!followScroll)return;
    const probe=workflowNav.offsetHeight+110;
    const visible=workspaceSections.filter(section=>{
      const rect=section.getBoundingClientRect();
      return rect.top<=probe && rect.bottom>probe;
    });
    const current=visible.find(section=>section.id===preferredSection)||visible[0];
    if(current){preferredSection=current.id;markWorkspaceSection(current.id);}
  }
  function scheduleNav(){
    if(!navigationFrame)navigationFrame=requestAnimationFrame(trackWorkspaceSection);
  }
  window.addEventListener('scroll',scheduleNav,{passive:true});
  window.addEventListener('resize',scheduleNav);
  window.addEventListener('wheel',()=>{followScroll=true;},{passive:true});
  window.addEventListener('touchmove',()=>{followScroll=true;},{passive:true});
  window.addEventListener('keydown',event=>{
    if(!event.target.closest('input,textarea,select,button,dialog')&&['ArrowDown','ArrowUp','PageDown','PageUp','Home','End',' '].includes(event.key))followScroll=true;
  });
  workflowNav.addEventListener('click',event=>{
    const link=event.target.closest('a');
    if(!link)return;
    const id=link.hash.slice(1);
    event.preventDefault();
    if($(id).hidden){status('先创建作品，或从门店选择素材进入剪辑。');goToCustomerSection('promoLibraryPanel');return;}
    goToCustomerSection(id);
    try{sessionStorage.setItem('fx-customer-section-'+owner,id);}catch{}
  });
  function selectInteractionSection(event){
    const section=event.target.closest('#promoLibraryPanel,#materialStep,#editor,#resultStep,#customerResources');
    if(section)selectWorkspaceSection(section.id);
  }
  for(const event of ['focusin','pointerdown','change'])$('workspace').addEventListener(event,selectInteractionSection);
  function goToCustomerSection(id){
    if(id==='promoLibraryPanel')$('promoLibraryPanel').open=true;
    selectWorkspaceSection(id);
    $(id).scrollIntoView({block:'start'});
  }
  $('customerGoEditor').onclick=event=>{event.preventDefault();goToCustomerSection('editor');};
  function showNewProjectKind(){
    const promo=$('newProjectKind').value==='promo';
    $('customerNewProjectName').hidden=promo;
    $('projectName').disabled=promo;
    $('customerCreateProject').textContent=promo?'选择门店 →':'创建作品';
  }
  $('newProjectKind').addEventListener('change',showNewProjectKind);
  $('startReference').onclick=()=>{
    $('customerNewProject').open=true;
    $('newProjectKind').value='h3_reference';showNewProjectKind();
    goToCustomerSection('materialStep');$('projectName').focus();
  };
  showNewProjectKind();
  markWorkspaceSection('promoLibraryPanel');
  function openProject(project,restoreNavigation=false){
    if(activeProject!==project){window.CustomerShotEditor.close();switchRecording(project);}
    activeProject=project;historyItems=[];historyProject='';historySequence++;jobsPage=1;jobsTotal=0;jobsHasMore=false;if(owner&&project)try{sessionStorage.setItem('fx-customer-project-'+owner,project);}catch{}
    $('customerNewProject').open=!project;
    $('promoLibraryPanel').open=!project;
    $('customerPromoOptions').open=false;
    selectWorkspaceSection(project?'materialStep':'promoLibraryPanel');
    restoreDraftEditor();showProjectOverview();jobViews(true);act(()=>loadJobs(1));
    $('upload').disabled=!project||busy;updateReady();
    if(restoreNavigation){
      let saved='';
      try{saved=sessionStorage.getItem('fx-customer-section-'+owner)||'';}catch{}
      if(workspaceSections.some(section=>section.id===saved&&!section.hidden))goToCustomerSection(saved);
    }
  }
  async function refresh(preferredProject=''){
    const expected=generation,sequence=++refreshSequence;
    try{
      const data=await api('state',undefined,{},expected);if(sequence!==refreshSequence)return;
      const params=new URLSearchParams(location.search);
      if(data.studio_url==='/customer/studio' && params.get('history')!=='1'){
        location.replace(data.studio_url);
        return;
      }
      if(data.studio_url){
        const records=params.get('records')==='1';
        document.body.classList.toggle('studio-records',records);
        if(records){
          document.title='历史作品与任务 · 朝明AI';
          $('materialStep').querySelector('h2').textContent=data.projects.length?'历史作品与任务':'还没有历史作品，返回工作台开始创作。';
        }
        if(!owner&&!preferredProject)preferredProject=params.get('project')||'';
      }
      const accountChanged=owner!==data.account_id;if(accountChanged){if(owner)generation++;clearContext();owner=data.account_id;try{pending=JSON.parse(sessionStorage.getItem(pendingKey())||'null');}catch{pending=null;}}
      $('returnToStudio').hidden=!data.studio_url;
      const current=activeProject;state=data;
      let reloadEditor=false;
      for(const project of data.projects){
        const old=drafts.get(project.id);
        if(old&&(old.saving||project.draft_revision<=old.revision))continue;
        if(old?.dirty){
          old.conflict=true;
          if(project.id===current){$('reviewDraftConflict').hidden=false;$('draftStatus').textContent='另一页面已保存新版，本页改动仍保留。';}
        }else{
          drafts.set(project.id,savedDraft(project));
          if(old&&project.id===current)reloadEditor=true;
        }
      }
      $('login').hidden=true;$('workspace').hidden=false;$('logout').hidden=false;$('logout').textContent='退出账号';
      $('greeting').textContent=data.name+' · 创作空间';renderWallet(data);
      options($('project'),data.projects,'作品');let remembered='';try{remembered=sessionStorage.getItem('fx-customer-project-'+owner)||'';}catch{}const preferred=preferredProject||current||remembered;const selected=data.projects.some(p=>p.id===preferred)?preferred:(data.projects[0]?.id||'');$('project').value=selected;
      if(accountChanged||selected!==current)openProject(selected,accountChanged);else{if(reloadEditor)applyUpdatedDraft();else assetViews();await loadJobs(jobsPage);}
      showProjectOverview();
      if(accountChanged&&params.get('history')==='1'&&params.has('project')&&selected)goToCustomerSection('resultStep');
      $('upload').disabled=!selected||busy;updateReady();$('recover').hidden=!pending;await loadCapabilities();await loadLibrary();await loadPromoLibrary();updateReady();
    }catch(e){if(e.stale)return;if(e.status===401){if(expected===generation)expire();}else throw e;}
  }
  async function act(fn){try{await fn();}catch(e){if(e.stale)return;if(e.status===401)expire();else status(e.message||'网络连接中断，请稍后重试。',true);}}
  function localNarration(){
    const error=voiceDirections.validationMessage();
    if(error)throw new Error(error);
    const request={project:activeProject,text:$('text').value,speaker:$('speaker').value,style:$('style').value};
    const lines=voiceDirections.getLines();
    if(lines.length)request.performance_lines=lines;
    return request;
  }
  function payload(){
    if(referenceMode()){
      if(!$('referencePhoto').value||!$('referenceVideo').value)throw Error('请先选好人物照片和参考视频。');
      if(!$('referenceRights').checked)throw Error('请先确认素材使用权和云端生成授权。');
      return {kind:'h3',payload:{project:activeProject,reference_scene:$('referenceScene').value,
        photo:$('referencePhoto').value,voice:$('referenceVideo').value,reference_authorized:true}};
    }
    const kind=$('kind').value;const p={project:activeProject};if(kind!=='promo')p.text=$('text').value;
    if(kind==='narration')Object.assign(p,localNarration());else if(kind==='cloud_narration')Object.assign(p,cloudSpeechVoice($('cloudNarrationVoice').value));else Object.assign(p,{voice:$('voice').value,ratio:$('ratio').value});
    if(kind==='h3'){
      Object.assign(p,{photo:$('photo').value,seconds:Number($('seconds').value),resolution:$('resolution').value});
      const ids=p.resolution==='1080P'?[p.photo]:[p.photo,...extraPhotoIds];
      if(!p.photo||!p.voice)throw Error('请先选好人物照片和参考声音。');
      const plan=window.H3DurationPlan.plan(p.text,p.seconds,ids.length,p.resolution,{allowFastSpeech:true});
      const pace=window.H3DurationPlan.fastSpeechWarning(plan);
      if(pace){
        if(!window.confirm(pace+'\n\n仍按当前时长和完整台词查看报价吗？点取消可返回修改。'))return null;
        p.fast_speech_confirmed=true;
      }
      if(ids.length>1)p.photo_ids=ids;
      if($('face_reference').value)p.face_reference=$('face_reference').value;
      p.actor_motion=actorForShots(ids.length);
      p.background_motion=$('background_motion').value;
      p.performance=$('performance').value;
      if(plan.length>1)p.segments=plan;
    }
    if(kind==='promo'){
      p.clips=editorDraft().clips.filter(c=>c.selected).map(({selected,...clip})=>clip);
      if(smartMusic.active()){
        p.music_mode='smart';p.music_plan=smartMusic.renderPlan();
        if(!p.music_plan)throw Error('请先完成分段选配，或切换到手动选曲。');
      }else Object.assign(p,selectedMusic());
      Object.assign(p,{music_volume:Number($('music_volume').value),...packaging(),promo_strategy:$('promo_strategy').value});
    }
    return {kind,payload:p};
  }
  function authView(register){$('customerAuthTitle').textContent=register?'申请商家账号':'登录创作空间';$('customerAuthHint').textContent=register?'用手机号提交申请，制作方审核后即可登录。':'用审核通过的手机号，进入你的作品和素材库。';$('loginForm').hidden=register;$('registerForm').hidden=!register;$('showLogin').setAttribute('aria-pressed',String(!register));$('showRegister').setAttribute('aria-pressed',String(register));}
  $('showLogin').onclick=()=>authView(false);$('showRegister').onclick=()=>authView(true);
  async function signIn(form,payload){const button=form.querySelector('button');if(button.disabled)return;generation++;clearContext();button.disabled=true;try{await api('login',payload);$('password').value='';$('code').value='';await refresh();if(state)status('已进入你的创作空间。');}catch(e){if(!e.stale)status(e.message||'登录未完成，请重试。',true);}finally{button.disabled=false;}}
  $('loginForm').onsubmit=e=>{e.preventDefault();signIn($('loginForm'),{phone:$('phone').value.trim(),password:$('password').value});};
  $('legacyLoginForm').onsubmit=e=>{e.preventDefault();signIn($('legacyLoginForm'),{code:$('code').value.trim()});};
  $('registerForm').onsubmit=async e=>{e.preventDefault();const button=$('registerForm').querySelector('button');if(button.disabled)return;generation++;button.disabled=true;try{const phone=$('registerPhone').value.trim(),result=await api('register',{phone,password:$('registerPassword').value,name:$('registerName').value.trim()});$('phone').value=phone;$('password').value='';$('registerPassword').value='';authView(false);status(result.message||(result.status==='existing'?'该手机号已经提交过申请，请登录查看审核状态；无需重复注册。':'注册申请已提交，请等待制作方审核通过后登录。'));}catch(error){if(!error.stale)status(error.message||'申请未提交，请稍后重试。',true);}finally{button.disabled=false;}};
  function allowDiscardOnLogout(message){
    const dialog=$('leaveDraftDialog');
    $('leaveDraftMessage').textContent=message;
    dialog.returnValue='stay';
    return new Promise(resolve=>{
      dialog.addEventListener('close',()=>resolve(dialog.returnValue==='discard'),{once:true});
      dialog.showModal();
    });
  }
  $('stayDraft').onclick=()=>$('leaveDraftDialog').close('stay');
  $('discardDraftAndLogout').onclick=()=>$('leaveDraftDialog').close('discard');
  $('logout').onclick=()=>act(async()=>{
    if($('logout').disabled||transitioning)return;
    if(busy||libraryBusy||promoLibraryBusy||creating){status('素材正在保存，请完成后再退出。',true);return;}
    const expected=generation;
    $('logout').disabled=true;$('workspace').inert=true;
    try{
      const warnings=[];
      if(state){
        clearTimeout(draftTimer);rememberDraft();
        try{for(const project of drafts.keys())await flushDraft(project,expected);}
        catch(error){
          if(error.stale||error.status===401)throw error;
          warnings.push('草稿还没有保存成功。返回作品可以重试或处理版本冲突。');
        }
        if(hasUnsavedRecording())warnings.push('还有未采用的录音。退出会丢失这些录音，返回所属作品可以试听和采用。');
      }
      if(warnings.length&&!await allowDiscardOnLogout(warnings.join(' ')))return;
      if(generation!==expected)throw stale();
      await api('logout',{}, {},expected);
      generation++;clearContext();status('已清除客户登录。');
    }finally{$('workspace').inert=false;$('logout').disabled=false;}
  });
  $('projectForm').onsubmit=e=>{e.preventDefault();act(async()=>{
    if(creating||transitioning||busy||libraryBusy||promoLibraryBusy)return;
    const initialKind=$('newProjectKind').value,expected=generation;
    if(initialKind==='promo'){goToCustomerSection('promoLibraryPanel');$('promoMerchantSelect').focus();return;}
    creating=true;$('workspace').inert=true;$('logout').disabled=true;updateReady();
    try{
      requireRecordingStopped();rememberDraft();await flushDraft();
      const created=await api('projects',{name:$('projectName').value,kind:initialKind},{},expected);
      $('projectName').value='';await refresh(created.id);
      if(generation!==expected)throw stale();
      if(activeProject!==created.id)throw new Error('作品已创建，请刷新后在作品列表中打开。');
      status('作品已创建。'+(initialKind==='promo'?'上传门店实拍，再选择想用的镜头。':'请继续准备本条作品的内容。'));
    }finally{creating=false;$('workspace').inert=false;$('logout').disabled=false;updateReady();}
    if(initialKind==='promo')$('upload').focus();
    if(initialKind==='h3_reference')goToCustomerSection('editor');
  });};
  $('project').onchange=()=>act(async()=>{
    const target=$('project').value,old=activeProject,expected=generation;
    $('project').value=old;
    if(target===old||transitioning)return;
    if(busy||libraryBusy||promoLibraryBusy||creating)throw new Error('素材正在保存，请完成后再切换作品。');
    transitioning=true;
    try{
      requireRecordingStopped();rememberDraft();await flushDraft(old,expected);
      if(generation!==expected||activeProject!==old)throw stale();
      requireRecordingStopped();$('project').value=target;openProject(target);
    }finally{transitioning=false;}
  });
  $('upload').onchange=()=>act(async()=>{
    const files=Array.from($('upload').files),project=activeProject,expected=generation;
    const photoMode=$('kind').value==='h3',useOriginal=referenceMode(),portraits=[],audio=[],videos=[];
    if(!project)throw new Error('请先创建或选择作品。');
    busy=true;invalidate();updateReady();
    try{
      for(const file of files){
        if(!/\.(mp4|mov|m4v|mkv|webm)$/i.test(file.name) && file.size>100*1024*1024)throw new Error(file.name+' 超过 100 MB。');
        status((/\.(heic|heif)$/i.test(file.name)?'正在上传并转换手机照片为 JPG：':'正在上传：')+file.name);
        if(/\.(mp4|mov|m4v|mkv|webm)$/i.test(file.name)){
          const mode=useOriginal?'original':$('customerUploadMode').value;
          const query=new URLSearchParams({project,name:file.name,mode});
          const uploaded=await window.PromoVideoUpload.send('/api/customer/upload?'+query,file,mode);
          if(uploaded.id)videos.push(uploaded.id);
          if(expected!==generation||project!==activeProject)throw stale();
        } else {
          const saved=await uploadBlob(file,file.name,project,expected);
          if((photoMode||useOriginal)&&saved.id){
            if(/\.(heic|heif|jpg|jpeg|png|webp)$/i.test(file.name))portraits.push(saved.id);
            else if(/\.(wav|mp3|m4a|ogg)$/i.test(file.name))audio.push(saved.id);
          }
        }
      }
      status('素材已保存，可以在下方播放和选择。');
    }finally{
      $('upload').value='';
      try{
        if(expected===generation)await refresh();
        if(useOriginal&&expected===generation&&activeProject===project&&referenceMode()){
          if(portraits.length===1)$('referencePhoto').value=portraits[0];
          if(videos.length===1)$('referenceVideo').value=videos[0];
          syncReferencePreview();changed();
        }
        if(photoMode&&expected===generation&&activeProject===project&&$('kind').value==='h3'){
          const applied=[];
          if(!$('photo').value&&portraits.length===1&&[...$('photo').options].some(o=>o.value===portraits[0])){
            $('photo').value=portraits[0];applied.push('人物照片');
          }
          if(!$('voice').value&&audio.length===1&&[...$('voice').options].some(o=>o.value===audio[0])){
            $('voice').value=audio[0];applied.push('参考声音');
          }
          if(applied.length){syncPhotoChoices();changed();status('已选用刚上传的'+applied.join('和')+'，可在制作区更换。');}
        }
      }
      finally{busy=false;updateReady();}
    }
  });
  function syncReferencePreview(){
    for(const [selector,preview] of [['referencePhoto','referencePortrait'],['referenceVideo','referencePreview']]){
      const media=$(preview),id=referenceMode()?$(selector).value:'';
      if((media.dataset.id||'')===id)continue;
      $('referenceRights').checked=false;
      media.dataset.id=id;media.hidden=!id;
      if(media.tagName==='VIDEO')media.pause();
      if(id)media.src='/api/customer/assets/'+encodeURIComponent(id);
      else{media.removeAttribute('src');if(media.tagName==='VIDEO')media.load();}
    }
  }
  function referenceStatus(message,error=false){
    $('referenceStatus').textContent=message;
    $('referenceStatus').dataset.error=String(error);
  }
  for(const type of ['Photo','Video']){
    const select=$('reference'+type),input=$('reference'+type+'File');
    select.onchange=()=>{syncReferencePreview();referenceStatus('');};
    $('chooseReference'+type).onclick=()=>input.click();
    input.onchange=()=>act(async()=>{
      const file=input.files[0],project=activeProject,expected=generation;
      input.value='';
      if(!file||busy||!project||!referenceMode())return;
      const current=()=>expected===generation&&project===activeProject&&referenceMode();
      const isVideo=type==='Video';
      if(!(isVideo?/\.(mp4|mov|m4v|mkv|webm)$/i:/\.(heic|heif|jpg|jpeg|png|webp)$/i).test(file.name)){
        referenceStatus(isVideo?'请选择带声音的视频文件。':'请选择清晰的人物照片。',true);return;
      }
      busy=true;invalidate();updateReady();referenceStatus('正在上传 '+file.name);
      try{
        const query=new URLSearchParams({project,name:file.name,mode:'original'});
        const asset=isVideo?await window.PromoVideoUpload.send('/api/customer/upload?'+query,file,'original',
          progress=>{if(current())referenceStatus(progress.percent==null?'正在检查视频…':'正在上传视频 '+progress.percent+'%');})
          :await uploadBlob(file,file.name,project,expected);
        if(!current())throw stale();
        await refresh();
        if(!current())throw stale();
        select.value=asset.id;
        if(!select.value)throw Error('素材已保存，请检查格式后从列表中选择。');
        syncReferencePreview();changed();referenceStatus('已选用 '+file.name);
      } catch(error){
        if(current())referenceStatus(error.message,true);
        throw error;
      } finally{busy=false;updateReady();}
    });
  }
  function adoptCustomerVoice(){
    const photo=$('kind').value==='h3';
    if(!photo)$('kind').value='promo';
    showKind();changed();
    status(photo?'已采用这段参考声音。照片中的人物会读你填写的台词。':'已采用这段声音，请勾选镜头后查看制作费用。');
  }
  function showKind(){const kind=$('kind').value;$('promoMusicPanel').hidden=kind!=='promo';
    if(kind==='promo')retainPromoMusic=true;
    else{$('musicPreview').pause();smartMusic.suspend();}
    $('speechFields').hidden=false;const local=kind==='narration'||kind==='promo';
    $('speechTextLabel').textContent=['promo','cloud_narration','narration'].includes(kind)?'旁白台词（可修改）':'人物要说的话';
    $('narrationFields').hidden=!local;$('promoNarrationQuote').hidden=kind!=='promo';
    voiceDirections.setAvailable(local);syncPerformance();
    $('cloudPerformanceHint').hidden=kind!=='cloud_narration'||!voiceDirections.getState().enabled;$('cloudNarrationFields').hidden=kind!=='cloud_narration';$('h3Fields').hidden=kind!=='h3';$('videoFields').hidden=['narration','cloud_narration'].includes(kind);$('promoFields').hidden=false;$('scriptChoice').hidden=kind==='h3';
    $('scriptAssist').hidden=!usesVisualScript();
    const photoMode=kind==='h3';
    $('h3ScriptOptions').hidden=!photoMode;
    $('promoFields').hidden=photoMode&&!usesVisualScript();
    $('h3RecordingSummary').textContent=photoMode?'录制参考声音':'用自己的声音录这条旁白';
    $('h3RecordingHelp').textContent=photoMode?'用平时聊天的语气数到 20，建议录 4～15 秒。成片会按本条台词说话。':'找一个安静的地方，手机或麦克风距嘴约一拳。先在下面写好台词，再自然地读完整段；这段录音会直接作为本片旁白使用。';
    $('recordUse').textContent=photoMode?'采用这段参考声音':'采用这段旁白';
    $('voiceLabel').firstChild.nodeValue=photoMode?'参考声音':'声音素材';
    for(const b of $('assets').querySelectorAll('[data-use-voice]'))b.textContent=photoMode?'用作参考声音':'用作本片旁白';
    syncReadingScript();
    if(photoMode)syncPhotoChoices();
    $('promoStrategyFields').hidden=kind!=='promo'&&$('scriptAssist').hidden;
    $('customerPromoOptions').hidden=$('promoStrategyFields').hidden;
    $('scriptSourceHint').textContent=usesVisualScript()?'选好实拍后，点击推荐并确认费用才开始分析。':'直接输入台词，跳过视频画面分析。';
    $('referenceFields').hidden=!referenceMode();
    $('startReference').hidden=referenceMode();
    $('recordToggle').closest('details').hidden=referenceMode()&&!hasUnsavedRecording();
    $('customerUploadMode').closest('label').hidden=referenceMode();
    if(referenceMode()){
      for(const id of ['scriptChoice','speechFields','videoFields','promoFields'])$(id).hidden=true;
    }
    syncReferencePreview();
    $('estimate').textContent=referenceMode()?'查看对口型费用 →':'查看费用，准备制作 →';
    renderVoiceChoices();syncPromo();updateReady();}
  $('script_source').onchange=showKind;
  $('h3UseFootage').onchange=showKind;
  $('h3GoRecord').onclick=()=>{const panel=$('recordToggle').closest('details');panel.open=true;$('recordToggle').focus();panel.scrollIntoView({block:'center'});};
  $('h3GoUpload').onclick=()=>$('upload').click();
  $('promoNarrationQuote').onclick=()=>act(()=>requestQuote({kind:'narration',payload:localNarration()},'生成本机旁白'));
  $('kind').onchange=showKind;$('editor').addEventListener('input',changed);$('editor').addEventListener('change',changed);$('saveDraft').onclick=()=>act(async()=>{rememberDraft();await flushDraft();});
  async function requestQuote(request,label=''){
    if(estimating)return;if(pending)throw new Error('请先点击“核对上次提交结果”，确认上一条请求的状态。');if(!activeProject)throw new Error('请先创建或选择作品。');
    invalidate();
    $('receiptStatus').textContent='';
    const quoteSignature=()=>{
      const draft=editorDraft();
      if(request.kind!=='promo')delete draft.music_plan;
      return JSON.stringify(draft);
    };
    const expected=generation,project=activeProject,epoch=quoteEpoch,signature=quoteSignature();
    function checkContent(){
      if(expected!==generation)throw stale();
      if(project!==activeProject||epoch!==quoteEpoch||quoteSignature()!==signature)
        throw new Error('制作内容已变更，请按当前内容重新估算。');
    }
    estimating=true;updateReady();try{
      rememberDraft();await flushDraft();checkContent();
      const data=await api('quote',request,{},expected);checkContent();quote=data.quote;
      $('quoteAmount').textContent=(label||kindNames[request.kind]||'本次制作')+' · '+(quote.billing_mode==='points'?pointText(quote.points):'预估 '+yuan(quote.amount_fen));$('quoteNote').textContent=(quote.note||'')+' 本次报价5分钟内有效。';$('billingExplanation').textContent=quote.billing_mode==='points'?'提交时冻结积分，完成后记为消费；确认未完成会返还。云端状态不明确时先保留，交由制作方核对。':'当前使用制作方分配的预算额度，不是在线充值或支付。';$('quote').hidden=false;$('quote').scrollIntoView({block:'nearest'});status('请核对本次内容和费用，再开始。');
    }finally{estimating=false;updateReady();}
  }
  $('estimate').onclick=()=>act(async()=>{
    if($('kind').value==='promo'&&smartMusic.active()){
      const expected=generation,project=activeProject,epoch=quoteEpoch;
      try{await smartMusic.ensure();}
      catch(error){
        if(error.name==='AbortError'||expected!==generation||project!==activeProject||epoch!==quoteEpoch)return;
        throw error;
      }
      if(expected!==generation||project!==activeProject||epoch!==quoteEpoch||!smartMusic.active())return;
    }
    const request=payload();if(!request)return;
    if(!referenceMode())return requestQuote(request);
    referenceStatus('正在核对原声时长和费用…');
    const project=activeProject;
    try{await requestQuote(request,'参考视频对口型');if(activeProject===project)referenceStatus('');}
    catch(error){if(activeProject===project)referenceStatus(error.message,true);throw error;}
  });
  async function submit(){
    if(submitting||estimating||pending)return;
    if(!quote)throw new Error('请先查看本次制作费用。');
    const expected=generation;
    const intent={quote_id:quote.id,key:crypto.randomUUID(),project:activeProject};
    savePending(intent);invalidate();submitting=true;smartMusic.setLocked();$('submit').disabled=true;$('recover').disabled=true;
    try{
      const data=await api('jobs',{quote_id:intent.quote_id},{'Idempotency-Key':intent.key},expected);
      savePending(null);showSubmissionReceipt({state:'received',project:data.job.project,kind:data.job.kind});
      await refresh();
    }catch(e){
      if(!e.stale&&expected===generation){
        if(e.status&&e.status<500&&e.status!==429&&e.status!==401)savePending(null);
        else $('receiptStatus').textContent='还没有取得提交回执。点击“核对上次提交结果”查看。';
      }
      throw e;
    }finally{submitting=false;smartMusic.setLocked();$('submit').disabled=false;$('recover').disabled=false;}
  }
  function showSubmissionReceipt(receipt){
    const name=state?.projects.find(item=>item.id===receipt.project)?.name||'原作品';
    let message;
    if(receipt.state==='received')message='《'+name+'》的'+(kindNames[receipt.kind]||'制作')+'任务已接收。请在该作品的“制作进度与成片”查看。';
    else if(receipt.state==='pending')message='《'+name+'》暂未查到任务。可以稍后再查，或关闭这份未使用的报价，再按当前内容估算。';
    else if(receipt.state==='expired')message='《'+name+'》的报价已过期，暂未查到任务。关闭旧报价后可重新估算。';
    else message='《'+name+'》的旧报价已关闭，可以按当前内容重新估算。';
    $('receiptStatus').textContent=message;status(message);
  }
  async function recoverSubmission(retire=false){
    if(submitting||!pending)return;
    const expected=generation,request=pending;
    submitting=true;smartMusic.setLocked();$('recover').disabled=true;$('abandonQuote').disabled=true;
    try{
      const receipt=retire
        ?await api('retire-quote',{quote_id:request.quote_id},{},expected)
        :await api('submission-receipt?quote='+encodeURIComponent(request.quote_id),undefined,{},expected);
      if(pending!==request)throw stale();
      if(receipt.state==='received'||receipt.state==='retired')savePending(null);
      // Explicitly retire even an expired quote under the submit transaction lock
      // before allowing a replacement when a previous submission was delayed.
      else $('abandonQuote').hidden=false;
      showSubmissionReceipt(receipt);
      if(receipt.state==='received')await refresh();
    }catch(e){
      if(expected===generation&&e.status===404){savePending(null);$('receiptStatus').textContent='旧报价已不存在，可在作品任务中核对后重新估算。';}
      throw e;
    }finally{submitting=false;smartMusic.setLocked();$('recover').disabled=false;$('abandonQuote').disabled=false;}
  }
  $('submit').onclick=()=>act(submit);
  $('recover').onclick=()=>act(()=>recoverSubmission());
  $('abandonQuote').onclick=()=>act(()=>recoverSubmission(true));
  $('refresh').onclick=()=>act(refresh);

  window.addEventListener('beforeunload',e=>{if(hasUnsavedRecording()||Array.from(captionEdits.values()).some(entry=>entry.dirty)||Array.from(drafts.values()).some(entry=>entry.dirty||entry.saving)){e.preventDefault();e.returnValue='';}});
  function usePromoVoice(job,button){
    if(job.project!==activeProject||job.status!=='completed')return status('请先打开这条旁白所属的作品。',true);
    const result=job.result,local=job.kind==='narration',text=result.speech_text;
    const comparable=lines=>JSON.stringify((lines||[]).map(row=>[row.text.trim(),row.style]));
    if(typeof text==='string'&&$('text').value.trim()){
      const signature=JSON.stringify(editorDraft());
      const plan=voiceDirections.getState();
      const differentVoice=local&&result.style&&(result.voice_id!==$('speaker').value||result.style!==$('style').value||
        comparable(result.performance_lines)!==comparable(plan.enabled?plan.rows:[]));
      if((text.trim()!==$('text').value.trim()||differentVoice)&&button.dataset.approved!==signature){
        button.dataset.approved=signature;button.textContent='确认采用这个版本';
        return status('这段声音与现在的台词或本机配音设置不同。再次点击将采用它对应的台词与声音。');
      }
    }
    if(typeof text==='string')$('text').value=text;
    if(local&&result.style){
      $('speaker').value=result.voice_id;$('style').value=result.style;
      voiceDirections.sync($('text').value,result.style,result.performance_lines||[],!!result.performance_lines?.length);
    }
    $('voice').value=result.asset;$('kind').value='promo';showKind();
    const shots=Array.from($('clips').children).filter(box=>box.querySelector('[data-asset]').checked);
    const lengths=result.line_seconds;
    const fit=Array.isArray(lengths)&&lengths.length===shots.length&&shots.length>0&&shots.every((box,i)=>{
      const start=box.querySelector('[data-field=start]').valueAsNumber;
      return !box.querySelector('[data-field=locked]').checked&&lengths[i]>=.5&&lengths[i]<=30&&start+lengths[i]<=Number(box.dataset.duration)+.001;
    });
    if(fit)shots.forEach((box,i)=>{
      box.querySelector('[data-field=seconds]').value=String(Number(lengths[i].toFixed(3)));
      box.querySelector('[data-field=speech]').value=result.performance_lines[i].text;
      box.querySelector('[data-field=delivery]').value=window.FangxinVoicePerformance.STYLES[result.performance_lines[i].style];
    });
    changed();button.textContent='用于宣传片';delete button.dataset.approved;
    status(fit?'已采用旁白，并按每句实际时长对齐所选镜头。':'已采用旁白。请核对所选镜头的顺序和时长。');
    $('editor').scrollIntoView({block:'start'});
  }
  function syncReadingScript(){ $('recordScript').textContent=$('kind').value==='h3'?'1　2　3　4　5　　6　7　8　9　10　　11　12　13　14　15　　16　17　18　19　20':$('text').value.trim()||'先填写“人物要说的话”，这里会显示你的朗读稿。'; }
  function selectedShotStatus(){
    const boxes=Array.from($('clips').children).filter(box=>box.querySelector('[data-asset]').checked);
    let total=0,problem='';
    for(const box of boxes){
      const start=box.querySelector('[data-field=start]').valueAsNumber;
      const seconds=box.querySelector('[data-field=seconds]').valueAsNumber;
      if(!Number.isFinite(start)||!Number.isFinite(seconds)||start<0||start>3600||seconds<0.5||seconds>30){
        problem='请把已选镜头的起点设在 0～3600 秒、时长设在 0.5～30 秒之间。';break;
      }
      const duration=Number(box.dataset.duration);
      if(duration>0&&start+seconds>duration+0.03){
        const remaining=Math.max(0,duration-start);
        problem='第 '+(boxes.indexOf(box)+1)+' 段“'+box.querySelector('label').textContent.trim()+'”超出原视频。原片 '+duration.toFixed(2)+' 秒，从 '+start+' 秒开始还可用 '+(Math.floor(remaining*100)/100).toFixed(2)+' 秒，请缩短选段或提前起点。';break;
      }
      total+=seconds;
    }

    return {count:boxes.length,total,problem};
  }
  $('chooseScriptShots').onclick=()=>{
    if(!activeProject){$('customerNewProject').open=true;$('projectName').focus();return;}
    const first=$('clips').querySelector('[data-asset]');
    if(first)first.focus();else $('upload').focus();
  };
  $('returnToScript').onclick=()=>($('recommendScript').disabled?$('chooseScriptShots'):$('recommendScript')).focus();
  function updateReady(){
    smartMusic.setLocked();
    $('upload').disabled=!activeProject||creating||busy;
    for(const id of ['chooseReferencePhoto','chooseReferenceVideo','referencePhoto','referenceVideo','referenceScene','referenceRights'])
      $(id).disabled=$('upload').disabled;
    $('h3GoUpload').disabled=$('upload').disabled;
    $('h3GoRecord').disabled=!activeProject||busy;
    $('project').disabled=busy||libraryBusy||promoLibraryBusy;const createButton=$('projectForm').querySelector('button');if(createButton)createButton.disabled=creating||busy||libraryBusy||promoLibraryBusy;
    const kind=$('kind').value,cap=capabilities?.[kind],allowed=cap?!!cap.ready:!['cloud_narration','script','captions','caption_render','voice_clone'].includes(kind);
    const shots=selectedShotStatus();
    let next='';
    if(!activeProject)next='先创建或选择作品。';
    else if(!shots.count)next=$('clips').children.length?'请勾选要使用的实拍镜头。':'请先上传门店实拍视频。';
    else if(shots.problem)next=shots.problem;
    else if(shots.total<4)next='已选 '+shots.total.toFixed(1)+' 秒，成片最少 4 秒。请再选一段镜头，或延长当前镜头。';
    else if(shots.total>180.0001)next='已选镜头超过 180 秒，请缩短时长再制作。';
    else if(!$('voice').value)next='请选择已有旁白，或先录制、试配一段旁白。';
    else if(smartMusic.active()&&!capabilities?.promo_music?.tracks?.length)next=capabilities?'曲库暂不可用，请切换到手动选曲。':'正在载入曲库…';
    else if(!smartMusic.active()&&selectedMusic().music_preset&&!selectedPreset())next='所选配乐尚未就绪，可重新选择一首或不加音乐。';
    const canSpeak=!!$('cloudNarrationVoice').value&&!!$('text').value.trim();
    $('cloudSampleText').disabled=!activeProject||busy||!!$('text').value.trim();
    $('estimate').disabled=(kind==='cloud_narration'&&!canSpeak)||!activeProject||busy||libraryBusy||promoLibraryBusy||estimating||!allowed||(kind==='promo'&&!!next);
    const canNarrate=!!activeProject&&!busy&&!estimating&&!!capabilities?.narration?.ready&&!!$('text').value.trim()&&!voiceDirections.validationMessage();
    $('promoNarrationQuote').disabled=!canNarrate;
    if(kind==='narration'&&!canNarrate)$('estimate').disabled=true;
    $('recommendScript').disabled=!usesVisualScript()||!activeProject||busy||estimating||!capabilities?.script?.ready||!shots.count||!!shots.problem;
    $('chooseScriptShots').disabled=busy||estimating;
    $('chooseScriptShots').textContent=!activeProject?'先创建作品':!$('clips').children.length?'先上传实拍视频':shots.count?'调整已选的 '+shots.count+' 段镜头':'去选择实拍镜头';
    $('returnToScript').hidden=!usesVisualScript()||!shots.count;
    $('recordToggle').disabled=!activeProject||busy;$('kindReady').textContent=cap&&!cap.ready?(cap.reason||'制作方尚未配置此能力。'):kind==='promo'?next:kind==='cloud_narration'?'使用正式云配音接口，台词将交给制作方配置的服务。':'';
    if(kind==='h3'&&allowed){
      const missing=[!$('text').value.trim()&&'台词',!$('photo').value&&'人物照片',!$('voice').value&&'参考声音'].filter(Boolean);
      $('kindReady').textContent=missing.length?'还需准备'+missing.join('、')+'，再查看本次报价。':'台词、照片和声音已准备好。先核对分镜与费用，再提交。';
    }
    if(referenceMode()){
      const ready=capabilities?.h3?.tiers?.['2k'];
      const missing=[!$('referencePhoto').value&&'人物照片',!$('referenceVideo').value&&'参考视频'].filter(Boolean);
      $('estimate').disabled=$('estimate').disabled||!ready||!!missing.length||!$('referenceRights').checked;
      $('kindReady').textContent=!capabilities?'正在核对服务状态…':!ready?'制作方尚未开通 2K 照片口播或设置价格。'
        :missing.length?'请选择'+missing.join('和')+'。':!$('referenceRights').checked?'请勾选素材使用授权。':'按参考视频时长核价，确认费用后开始生成。';
    }
    $('scriptReady').textContent=capabilities?.script?.ready?(shots.problem||(!shots.count?'先选择要用于推荐的实拍镜头。':'已选 '+shots.count+' 段，可查看推荐费用。')):capabilities?.script?.reason||'正在检查台词推荐服务。';
    for(const id of ['addVoice','libraryRefresh'])$(id).disabled=libraryBusy;
    $('cloudVoiceState').textContent=capabilities?.cloud_narration?.ready?(capabilities.cloud_narration.provider==='cosyvoice'?'阿里云百炼 · CosyVoice v3 Flash。':'')+'选择音色，输入台词后查看费用。生成的音频可以在任务结果里播放。':capabilities?.cloud_narration?.reason||'云配音尚未配置，请使用本机音色或客户录音。';
  }
  async function loadCapabilities(){
    const data=await api('capabilities'),next=data.capabilities||{};
    const catalogChanged=!capabilities||JSON.stringify(next.promo_music)!==JSON.stringify(capabilities.promo_music);
    const different=JSON.stringify(next)!==JSON.stringify(capabilities);capabilities=next;
    if(different){$('capabilityStatus').replaceChildren();['script','cloud_narration','captions','voice_clone'].forEach(kind=>{const cap=next[kind]||{},chip=el('span',(kindNames[kind]||kind)+' · '+(cap.ready?'可用':'待配置'),'capability-chip'+(cap.ready?'':' unavailable'));chip.title=cap.reason||'';$('capabilityStatus').append(chip);});

      renderMusicChoices(selectedMusic());renderVoiceChoices();renderPackaging();
      if(catalogChanged){
        const tracks=next.promo_music?.tracks||[];
        $('promoTrackCount').textContent=tracks.length?'曲库 · '+tracks.length+' 首':'暂无共享音乐，可上传配乐';
        $('promoMusicSmart').dataset.unavailable=String(!tracks.length);
        smartMusic.setCatalog(tracks);
        syncPromo();
      }
      for(const button of document.querySelectorAll('#assets [data-requires-captions], #jobs [data-requires-captions]')){
        button.disabled=!next.captions?.ready;
      }
    }updateReady();
  }
  function renderWallet(data){
    $('openTestRecharge').hidden=false;
    const wallet=data.wallet||{},points=wallet.enabled&&wallet.mode==='points';$('balanceTitle').textContent=points?'我的可用积分':'我的可用预算';$('balance').textContent=points?pointText(wallet.available_points):yuan(data.available_fen);
    $('usage').textContent=(points?'冻结 '+pointText(wallet.held_points)+' · 已消费 '+pointText(wallet.spent_points):'预占 '+yuan(data.held_fen)+' · 已用预估 '+yuan(data.estimated_used_fen))+'\n有效任务 '+data.task_count+' / '+data.task_limit;
    $('balanceHelp').textContent=points?'这里显示可用于制作的积分。在线充值正在测试，模拟到账请在“测试充值”中查看。':'这里显示制作方分配的预算额度。你也可以体验测试充值，测试积分单独记录。';$('ledgerPanel').hidden=!points;
  }
  let pointValueFen=0, rechargeBusy=false, rechargeLoaded=false, rechargePage=1, rechargeMore=false, rechargeOrders=[];
  const rechargeKeys=new Map();
  function resetTestRecharge(){
    if($('testRechargeDialog').open)$('testRechargeDialog').close();
    $('openTestRecharge').hidden=true;
    rechargeBusy=false;
    rechargeLoaded=false;
    rechargePage=1;
    rechargeMore=false;
    rechargeOrders=[];
    rechargeKeys.clear();
    $('testRechargeOrders').replaceChildren();
    $('testRechargeAmount').replaceChildren();
    $('testRechargeBalance').textContent='—';
    $('testRechargeStatus').textContent='';
    $('testRechargePager').hidden=true;
    syncRechargeControls();
  }
  function rechargeMessage(message,error=false){
    $('testRechargeStatus').textContent=message;
    $('testRechargeStatus').classList.toggle('error',error);
  }
  function selectedPendingOrder(){
    const amount=Number($('testRechargeAmount').value);
    return rechargeOrders.find(order=>order.amount_fen===amount&&order.status==='pending');
  }
  function syncRechargeControls(){
    const amount=Number($('testRechargeAmount').value);
    $('testRechargeAmount').disabled=rechargeBusy||!rechargeLoaded;
    $('testRechargeCreate').disabled=$('testRechargeAmount').disabled||!amount;
    $('testRechargeCreate').textContent=selectedPendingOrder()?'前往待支付订单':'创建测试订单';
    $('testRechargePreview').textContent=amount && pointValueFen>0?'本单预计到账 '+pointText(Math.floor(amount/pointValueFen))+'，每积分 '+yuan(pointValueFen)+'。':'选择订单金额后显示积分。';
    $('testRechargeRefresh').disabled=rechargeBusy;
    $('testRechargePrev').disabled=rechargeBusy||rechargePage===1;
    $('testRechargeNext').disabled=rechargeBusy||!rechargeMore;
    $('testRechargeOrders').querySelectorAll('[data-confirm-recharge]').forEach(button=>button.disabled=rechargeBusy);
  }
  function renderRechargeOrders(){
    const list=$('testRechargeOrders');
    list.replaceChildren();
    for(const order of rechargeOrders){
      const pending=order.status==='pending';
      const card=el('article',undefined,'test-recharge-order');
      const heading=el('div',undefined,'test-recharge-heading');
      const statusLabel={pending:'待模拟支付',credited:'已到账'}[order.status]||'状态待核对';
      heading.append(el('strong',yuan(order.amount_fen)+' · '+pointText(order.points)),el('span',statusLabel,order.status==='credited'?'credited':'pending'));
      card.append(heading,el('small','测试单号 '+order.id));
      const timestamp=order.credited_at||order.created;
      if(timestamp)card.append(el('small',(order.status==='credited'?'到账时间 ':'下单时间 ')+new Date(timestamp*1000).toLocaleString('zh-CN',{hour12:false})));
      if(pending){
        const confirm=el('button','模拟支付','primary');
        confirm.type='button';
        confirm.dataset.confirmRecharge=order.id;
        confirm.onclick=()=>runRecharge(()=>submitTestRecharge(order.id));
        card.append(confirm);
      }
      list.append(card);
    }
    if(!rechargeOrders.length)list.append(el('p','还没有测试订单。选好金额后，点击“创建测试订单”。','muted'));
    $('testRechargePager').hidden=rechargePage===1&&!rechargeMore;
    $('testRechargePage').textContent='第 '+rechargePage+' 页';
    syncRechargeControls();
  }
  async function runRecharge(action){
    if(!state||rechargeBusy)return;
    const expected=generation;
    rechargeBusy=true;
    syncRechargeControls();
    try{await action();}
    catch(error){
      if(error.stale||expected!==generation)return;
      if(error.status===401){expire();return;}
      const message=error instanceof TypeError?'暂时无法连接工作台。':(error.message||'操作未完成。');
      rechargeMessage(message+' 可以刷新订单核对结果后重试。',true);
    }finally{
      if(expected===generation){rechargeBusy=false;syncRechargeControls();}
    }
  }
  async function loadTestRecharges(page){
    const result=await api('test-recharges?page='+page+'&page_size=10');
    if(result.mode!=='test'||result.payment_enabled!==false)throw new Error('测试充值暂不可用。');
    const amount=$('testRechargeAmount');
    const selected=Number(amount.value);
    amount.replaceChildren(...result.amount_options_fen.map(fen=>new Option(yuan(fen),String(fen))));
    if(result.amount_options_fen.includes(selected))amount.value=String(selected);
    pointValueFen=Number(result.point_value_fen);
    rechargeLoaded=true;
    rechargePage=result.page;
    rechargeMore=result.has_more;
    rechargeOrders=result.orders;
    $('testRechargeBalance').textContent=pointText(result.test_balance_points);
    renderRechargeOrders();
  }
  function showRechargePage(page){
    return runRecharge(async()=>{
      rechargeMessage('正在读取测试订单…');
      await loadTestRecharges(page);
      rechargeMessage('');
    });
  }
  function openTestRecharge(){
    if(!state||$('testRechargeDialog').open)return;
    $('testRechargeDialog').showModal();
    showRechargePage(1);
  }
  function rechargeKeyName(amount){
    return 'fx-test-recharge-'+owner+'-'+amount;
  }
  function rechargeKey(amount){
    const name=rechargeKeyName(amount);
    let key=rechargeKeys.get(name);
    if(!key)try{key=sessionStorage.getItem(name);}catch{}
    if(!key){
      key=Array.from(crypto.getRandomValues(new Uint32Array(4)),part=>part.toString(16).padStart(8,'0')).join('');
      try{sessionStorage.setItem(name,key);}catch{}
    }
    rechargeKeys.set(name,key);
    return key;
  }
  async function submitTestRecharge(id){
    const amount=Number($('testRechargeAmount').value);
    const token=id?null:rechargeKey(amount);
    rechargeMessage(id?'正在确认模拟支付…':'正在创建测试订单…');
    const result=id
      ?await api('test-recharges/'+encodeURIComponent(id)+'/confirm',{})
      :await api('test-recharges',{amount_fen:amount},{'Idempotency-Key':token});
    if(result.mode!=='test'||result.payment_enabled!==false||!['pending','credited'].includes(result.order?.status))throw new Error('测试订单状态异常。');
    const order=result.order;
    const keyName=rechargeKeyName(order.amount_fen);
    rechargeKeys.delete(keyName);
    try{sessionStorage.removeItem(keyName);}catch{}
    const message=order.status==='credited'?yuan(order.amount_fen)+' 测试订单已到账 '+pointText(order.points)+'。':'测试订单已创建，点击下方“模拟支付”即可体验到账。';
    $('testRechargeBalance').textContent=pointText(result.test_balance_points);
    if(!id&&rechargePage>1)rechargeOrders=[];
    rechargeOrders=[order,...rechargeOrders.filter(row=>row.id!==order.id)];
    renderRechargeOrders();
    rechargeMessage(message);
    try{await loadTestRecharges(id?rechargePage:1);}
    catch(error){
      if(error.stale||error.status===401)throw error;
      rechargeMessage(message+' 订单列表暂未更新，可以点“刷新订单”。',true);
    }
  }
  $('openTestRecharge').onclick=$('walletTestRecharge').onclick=openTestRecharge;
  $('testRechargeClose').onclick=()=>$('testRechargeDialog').close();
  $('testRechargeAmount').onchange=syncRechargeControls;
  $('testRechargeRefresh').onclick=()=>showRechargePage(rechargePage);
  $('testRechargePrev').onclick=()=>showRechargePage(Math.max(1,rechargePage-1));
  $('testRechargeNext').onclick=()=>showRechargePage(rechargePage+1);
  $('testRechargeForm').onsubmit=event=>{
    event.preventDefault();
    if(!rechargeLoaded||rechargeBusy)return;
    const pendingOrder=selectedPendingOrder();
    if(pendingOrder){
      const button=Array.from($('testRechargeOrders').querySelectorAll('[data-confirm-recharge]')).find(node=>node.dataset.confirmRecharge===pendingOrder.id);
      button?.focus();
      return;
    }
    runRecharge(()=>submitTestRecharge());
  };
  function ledgerEntry(row){
    const event=row.event,amount=Number(event==='consume'?row.spent_delta:event==='hold'?row.held_delta:row.available_delta)||0;
    const names={credit:'入账',hold:'冻结',consume:'消费',release:'返还'},details={credit:'已增加到可用积分。',hold:'从可用积分转入冻结，等待任务结算。',consume:'从已冻结积分结算，本次不会再次扣减可用积分。',release:'已解除冻结，退回可用积分。'};
    return {title:(names[event]||'积分变动')+' '+Math.abs(amount).toLocaleString('zh-CN')+' 积分',detail:details[event]||'',positive:event==='credit'||event==='release'};
  }
  async function loadLedger(page=ledgerPage){const data=await api('ledger?page='+page+'&page_size=10');ledgerPage=data.page||page;ledgerHasMore=!!data.has_more;$('ledger').replaceChildren();
    (data.items||[]).forEach(row=>{const box=el('div',undefined,'ledger-row'),entry=ledgerEntry(row);box.append(el('strong',entry.title,entry.positive?'positive':'negative'),el('p',entry.detail,'muted'),el('small',new Date(row.created*1000).toLocaleString('zh-CN')));if(row.note)box.append(el('p',row.note));if(row.reference)box.append(el('small','单号：'+row.reference,'ledger-reference'));if(row.job_id)box.append(el('small','任务：'+row.job_id,'ledger-reference'));$('ledger').append(box);});
    if(!(data.items||[]).length)$('ledger').append(el('p','还没有积分流水。','muted'));$('ledgerPage').textContent='第 '+ledgerPage+' 页';$('ledgerPrev').disabled=ledgerPage<=1;$('ledgerNext').disabled=!ledgerHasMore;
  }
  $('ledgerPanel').addEventListener('toggle',()=>{if($('ledgerPanel').open&&state)act(()=>loadLedger(1));});$('ledgerPrev').onclick=()=>act(()=>loadLedger(Math.max(1,ledgerPage-1)));$('ledgerNext').onclick=()=>act(()=>loadLedger(ledgerPage+1));
  $('jobsPrev').onclick=()=>act(async()=>{stopMedia($('jobs'));await loadJobs(Math.max(1,jobsPage-1));});$('jobsNext').onclick=()=>act(async()=>{stopMedia($('jobs'));await loadJobs(jobsPage+1);});
  $('recommendScript').onclick=()=>act(async()=>{
    if(!usesVisualScript())throw new Error('当前使用自己的台词。');
    const selected=editorDraft().clips.filter(c=>c.selected);
    if(!selected.length)throw new Error('请先勾选实拍视频。');
    const keepRange=selected.some(c=>c.locked);
    const clips=selected.map(({asset,start,seconds,category})=>({asset,start,seconds,category}));
    await requestQuote({kind:'script',payload:{project:activeProject,script_source:'visual',clips,merchant:$('merchant').value.trim(),facts:$('facts').value.trim(),target_seconds:keepRange?0:Number($('target_seconds').value),promo_strategy:$('promo_strategy').value,...(creativeTemplate?{creative_template:creativeTemplate,...(creativeRecipe.length?{creative_roles:creativeRecipe}:{})}:{}),scope:keepRange?'selected':'full'}},keepRange?'按当前选段推荐两份台词':'推荐两份口播台词');
  });
  async function uploadBlob(blob,name,project=activeProject,expected=generation){
    const response=await fetch('/api/customer/upload?project='+encodeURIComponent(project)+'&name='+encodeURIComponent(name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:blob}),data=await response.json();if(expected!==generation||project!==activeProject)throw stale();if(!response.ok||!data.ok){const e=new Error((data.message||'上传未完成')+(data.request_id?'\n错误编号：'+data.request_id:''));e.status=response.status;throw e;}return data.asset||data;
  }
  function releaseMicrophone(){if(recordStream)recordStream.getTracks().forEach(t=>t.stop());recordStream=null;clearInterval(recordClock);recordClock=null;}
  function requireRecordingStopped(){
    if(recorder&&!recordBlob)throw new Error('请先停止本作品的录音。停止后可切换作品，回来继续试听。');
  }
  function hasUnsavedRecording(){
    return !!((recorder&&!recordBlob)||recordBlob?.size||projectRecordings.size||sampleRecorder?.state==='recording'||sampleBlob?.size);
  }
  function switchRecording(nextProject){
    requireRecordingStopped();
    if(recordProject===activeProject&&recordOwner===owner&&recordBlob?.size){
      projectRecordings.set(activeProject,{blob:recordBlob,label:$('recordStatus').textContent});
    }
    discardRecording();
    const take=projectRecordings.get(nextProject);
    if(!take)return;
    projectRecordings.delete(nextProject);
    recordBlob=take.blob;recordProject=nextProject;recordOwner=owner;
    recordUrl=URL.createObjectURL(recordBlob);
    $('recordPreview').src=recordUrl;$('recordPreview').hidden=false;
    $('recordUse').hidden=false;$('recordToggle').textContent='重新录音';
    $('recordStatus').textContent=take.label;
  }
  function discardRecording(){const old=recorder;recorder=null;recordGeneration++;if(old){old.ondataavailable=null;old.onstop=null;if(old.state==='recording')old.stop();}releaseMicrophone();recordBlob=null;recordProject='';recordOwner='';if(recordUrl)URL.revokeObjectURL(recordUrl);recordUrl='';$('recordPreview').pause();$('recordPreview').removeAttribute('src');$('recordPreview').hidden=true;$('recordUse').hidden=true;$('recordToggle').textContent='开始录音';$('recordToggle').classList.remove('recording');$('recordStatus').textContent='最长3分钟；录音只会在你点击采用后上传。';}
  $('recordToggle').onclick=()=>act(async()=>{
    if(recorder?.state==='recording'){recorder.stop();releaseMicrophone();return;}if(creating||transitioning||busy||libraryBusy||promoLibraryBusy)throw new Error('请等当前作品操作完成后再录音。');if(!activeProject)throw new Error('先选择一个作品，再开始录音。');if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw new Error('当前浏览器不支持录音，请用系统浏览器打开，或上传录好的声音。');
    discardRecording();const project=activeProject,expected=generation,session=recordGeneration;let stream;try{stream=await navigator.mediaDevices.getUserMedia({audio:true});}catch{throw new Error('没有取得麦克风权限。请允许麦克风后重试，或上传已有录音。');}if(expected!==generation||project!==activeProject||session!==recordGeneration){stream.getTracks().forEach(t=>t.stop());return;}
    recordStream=stream;recordProject=project;recordOwner=owner;const chunks=[],mime=MediaRecorder.isTypeSupported('audio/webm;codecs=opus')?'audio/webm;codecs=opus':MediaRecorder.isTypeSupported('audio/mp4')?'audio/mp4':'';recorder=new MediaRecorder(stream,mime?{mimeType:mime}:{});const active=recorder;recordStarted=performance.now();
    active.ondataavailable=e=>{if(session===recordGeneration&&e.data.size)chunks.push(e.data);};active.onstop=()=>{if(session!==recordGeneration)return;releaseMicrophone();$('recordToggle').textContent='重新录音';$('recordToggle').classList.remove('recording');recordBlob=new Blob(chunks,{type:active.mimeType||'audio/webm'});if(!recordBlob.size){$('recordStatus').textContent='没有录到声音，请重新录音。';return;}recordUrl=URL.createObjectURL(recordBlob);$('recordPreview').src=recordUrl;$('recordPreview').hidden=false;$('recordUse').hidden=false;$('recordStatus').textContent='已录 '+Math.max(1,Math.round((performance.now()-recordStarted)/1000))+' 秒。先试听，满意后采用到本作品。';};active.onerror=()=>{if(session!==recordGeneration)return;discardRecording();status('录音中断，请检查麦克风后重新录音。',true);};
    active.start(1000);$('recordToggle').textContent='停止录音';$('recordToggle').classList.add('recording');recordClock=setInterval(()=>{const seconds=Math.round((performance.now()-recordStarted)/1000);$('recordStatus').textContent='正在录音 '+seconds+' 秒，读完后点击停止。';if(seconds>=180&&active.state==='recording'){active.stop();releaseMicrophone();}},500);
  });
  $('recordUse').onclick=()=>act(async()=>{if(!recordBlob||recordProject!==activeProject||recordOwner!==owner)throw new Error('请在当前作品重新录音。');const blob=recordBlob,project=activeProject,expected=generation;busy=true;$('recordUse').disabled=true;updateReady();try{const ext=blob.type.includes('mp4')?'m4a':'webm',uploaded=await uploadBlob(blob,'录音旁白_'+new Date().toISOString().replace(/[:.]/g,'-')+'.'+ext,project,expected);await refresh();if(expected!==generation||project!==activeProject)throw stale();if(uploaded.id)$('voice').value=uploaded.id;adoptCustomerVoice();discardRecording();}finally{busy=false;$('recordUse').disabled=false;updateReady();}});
  function captionValues(){return Array.from($('captionRows').children).map(row=>({start:Number(row.querySelector('[data-cue=start]').value),end:Number(row.querySelector('[data-cue=end]').value),text:row.querySelector('[data-cue=text]').value.trim()}));}
  function rememberCaptions(){if(!captionTask)return;const cues=captionValues();captionEdits.set(captionTask.id,{cues,dirty:true});currentCaptionEdit={caption_job:captionTask.id,source:captionTask.result.source,source_hash:captionTask.result.source_hash,cues};$('captionConfirmed').checked=false;changed();}
  async function openCaptions(job){if(state.assets.some(a=>a.id===job.result?.source&&a.removed))throw new Error('这段原片已移出。请在本作品的“已移出的素材”恢复原片，再继续校对字幕。');const expected=generation,project=activeProject;rememberDraft();await flushDraft();if(expected!==generation||project!==activeProject)throw stale();captionTask=job;const result=job.result||{},persisted=currentCaptionEdit?.caption_job===job.id&&currentCaptionEdit?.source===result.source&&currentCaptionEdit?.source_hash===result.source_hash?currentCaptionEdit:null,saved=captionEdits.get(job.id),cues=saved?.cues||persisted?.cues||result.cues||[];$('captionRows').replaceChildren();$('captionSource').textContent='识别任务：'+job.id;$('captionConfirmed').checked=false;$('captionError').textContent='';$('captionPromoTitle').value=$('promo_title').value;$('captionPromoSubtitle').value=$('promo_subtitle').value;$('captionPromoTemplate').value=$('promo_template').value;
    for(const sync of creativeDecks)sync();
    cues.forEach(cue=>{const row=el('div',undefined,'caption-row');[['开始（秒）','start'],['结束（秒）','end'],['字幕','text']].forEach(([label,key])=>{const l=el('label',label),input=el(key==='text'?'textarea':'input');input.dataset.cue=key;if(key==='text'){input.rows=2;input.maxLength=120;}else{input.type='number';input.min='0';input.step='.01';}input.value=cue[key];input.addEventListener('input',rememberCaptions);l.append(input);row.append(l);});const remove=el('button','删除');remove.type='button';remove.onclick=()=>{row.remove();rememberCaptions();};row.append(remove);$('captionRows').append(row);});$('captionDialog').showModal();}
  function checkedCues(){const cues=captionValues();if(!cues.length)throw new Error('请至少保留一句字幕。');let end=0;for(const cue of cues){if(!Number.isFinite(cue.start)||!Number.isFinite(cue.end)||cue.start<end||cue.end<=cue.start||!cue.text)throw new Error('请检查字幕文字和时间：开始要早于结束，相邻字幕不能重叠。');end=cue.end;}return cues;}
  $('captionClose').onclick=()=>act(async()=>{rememberDraft();await flushDraft();$('captionDialog').close();});$('captionQuote').onclick=()=>act(async()=>{try{if(!captionTask||!$('captionConfirmed').checked)throw new Error('请先核对字幕并勾选确认。');const cues=checkedCues(),result=captionTask.result,job=captionTask;currentCaptionEdit={caption_job:job.id,source:result.source,source_hash:result.source_hash,cues};rememberDraft();await flushDraft();captionEdits.set(job.id,{cues,dirty:false});$('captionDialog').close();await requestQuote({kind:'caption_render',payload:{project:activeProject,caption_job:job.id,source:result.source,source_hash:result.source_hash,cues,confirmed:true,ratio:$('ratio').value,...packaging()}},'把校对后的字幕添加到视频');}catch(e){$('captionError').textContent=e.message;throw e;}});
  $('captionDownload').onclick=()=>act(async()=>{const cues=checkedCues(),stamp=n=>{const ms=Math.round(n*1000),h=Math.floor(ms/3600000),m=Math.floor(ms/60000)%60,s=Math.floor(ms/1000)%60;return [h,m,s].map(v=>String(v).padStart(2,'0')).join(':')+','+String(ms%1000).padStart(3,'0');};const content=cues.map((cue,i)=>(i+1)+'\n'+stamp(cue.start)+' --> '+stamp(cue.end)+'\n'+cue.text+'\n').join('\n'),url=URL.createObjectURL(new Blob(['\uFEFF'+content],{type:'application/x-subrip;charset=utf-8'})),a=el('a');a.href=url;a.download='校对字幕_'+captionTask.id+'.srt';a.hidden=true;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);currentCaptionEdit={caption_job:captionTask.id,source:captionTask.result.source,source_hash:captionTask.result.source_hash,cues};changed();await flushDraft();});
  function packaging(){return {promo_title:$('promo_title').value.trim(),promo_subtitle:$('promo_subtitle').value.trim(),promo_template:$('promo_template').value};}
  function renderPackaging(){const entries=capabilities?.caption_render?.templates||[];for(const id of ['promo_template','captionPromoTemplate']){const select=$(id),saved=select.value||drafts.get(activeProject)?.draft.promo_template||'',signature=JSON.stringify(entries);if(select.dataset.signature!==signature){options(select,entries,'字幕与标题风格');select.children[0].textContent='简洁字幕 · 不套模板';select.dataset.signature=signature;}if(entries.some(item=>item.id===saved))select.value=saved;}syncPromo();}
  function scoreSnapshot(){
    const draft=editorDraft(),names=new Map((state?.assets||[]).map(a=>[a.id,a.name]));
    let duration=0;
    const shots=draft.clips.filter(c=>c.selected).map((clip,index)=>{
      const start=duration;
      duration+=clip.seconds;
      return {timeline_start:+start.toFixed(3),duration:clip.seconds,source_start:clip.start,
        name:names.get(clip.asset)||'',category:clip.category,asset:clip.asset,
        title:creativeRecipe[index]||'',narration:clip.speech,caption:clip.caption};
    });
    return {shots,duration:+duration.toFixed(3),narration:draft.text.trim()};
  }
  function selectedMusic(){
    const value=$('music').value;
    return value.startsWith('preset:')?{music:'',music_preset:value.slice(7)}:{music:value,music_preset:''};
  }
  function selectedPreset(){
    return capabilities?.promo_music?.tracks?.find(track=>track.id===selectedMusic().music_preset);
  }
  function renderMusicChoices(draft){
    const select=$('music'),tracks=capabilities?.promo_music?.tracks||[];
    const own=(state?.assets||[]).filter(a=>a.project===activeProject&&!a.removed&&['.wav','.mp3','.m4a','.ogg'].includes(a.ext));
    select.replaceChildren(new Option('不加背景音乐',''));
    if(tracks.length){
      const group=el('optgroup');group.label='工作台配乐';
      tracks.forEach(track=>group.append(new Option(track.name,'preset:'+track.id)));
      select.append(group);
    }
    if(own.length){
      const group=el('optgroup');group.label='本作品的音频';
      own.forEach(asset=>group.append(new Option(asset.name,asset.id)));
      select.append(group);
    }
    if(draft.music_preset&&!tracks.some(track=>track.id===draft.music_preset)){
      const unavailable=new Option(capabilities?'原配乐已移除':'正在载入已选配乐…','preset:'+draft.music_preset);
      unavailable.disabled=true;
      unavailable.hidden=true;
      select.append(unavailable);
    }
    select.value=draft.music_preset?'preset:'+draft.music_preset:draft.music||'';
  }
  function syncTransitions(selected){
    const host=$('customerTransitions');
    const visible=$('kind').value==='promo'&&selected.length>=2;
    host.hidden=!visible;
    if(!visible){
      transitionPanel?.stop();
      transitionPanel=null;transitionSignature='';host.replaceChildren();
      return;
    }
    const clips=selected.map(shot=>({asset:shot.asset,category:shot.category,speech:shot.speech,caption:shot.caption,start:shot.start,locked:!!shot.locked,name:state?.assets.find(a=>a.id===shot.asset)?.name||'',
      use:shot.seconds,url:'/api/customer/assets/'+encodeURIComponent(shot.asset),transition:shot.transition||'cut'}));
    const signature=()=>JSON.stringify([activeProject,clips]);
    if(transitionSignature===signature())return;
    const wasOpen=host.querySelector('details')?.open===true;
    transitionPanel?.stop();
    transitionSignature=signature();
    const project=activeProject;
    transitionPanel=window.FangxinTransitions.mount(host,{clips,onChange(index,id){
      const boxes=Array.from($('clips').children).filter(box=>box.querySelector('[data-asset]').checked);
      const box=boxes[index];
      if(project!==activeProject||!index||!box||box.querySelector('[data-field=locked]').checked||
        box.querySelector('[data-asset]').dataset.asset!==clips[index].asset)return false;
      box.dataset.transition=id;
      clips[index].transition=id;
      transitionSignature=signature();
      changed();
    }});
    const details=host.querySelector('details');
    if(details&&wasOpen)details.open=true;
  }
  function syncPromo(){
    const {music,music_preset}=selectedMusic(),preset=selectedPreset(),preview=$('musicPreview');
    const src=preset?.preview_url||(music?'/api/customer/assets/'+encodeURIComponent(music):'');
    if((preview.getAttribute('src')||'')!==src){
      preview.pause();
      if(src)preview.src=src;else preview.removeAttribute('src');
      preview.load();
    }
    preview.hidden=!src;$('musicLevel').hidden=!src&&!smartMusic.active();
    if(activeProject&&$('kind').value==='promo'&&capabilities?.promo_music?.tracks?.length)smartMusic.refresh();
    $('musicVolumeValue').textContent=$('music_volume').value+'%';
    $('musicHint').textContent=src?[preset?.scene,'点播放试听原曲。下方音量用于成片，旁白响起时音乐会自动放轻。'].filter(Boolean).join(' · '):music_preset?(capabilities?'所选曲目暂不可用，请换一首。':'正在载入所选配乐。'):(capabilities?.promo_music?.error||(capabilities&&!capabilities.promo_music?.tracks?.length?'可上传自己的配乐，或选择不加背景音乐。':'按门店场景挑一首，选好后可以试听。'));
    const clips=editorDraft().clips.filter(c=>c.selected),seconds=clips.reduce((sum,c)=>sum+c.seconds,0),spoken=clips.map(c=>c.speech||'').join('');$('shotPlanHint').textContent=clips.length?'已选 '+clips.length+' 段，共 '+seconds.toFixed(1)+' 秒。'+(spoken&&spoken!==$('text').value?'逐镜文案与总稿不同，请核对后重新配音。':'生成推荐后采用，会同时更新镜头顺序、起点、时长和逐镜文案。'):'勾选素材后推荐，采用时同步镜头安排。';
    const names={visit:'突出真实到店体验与环境，邀请顾客了解。',product:'围绕实际产品特点与使用场景，不虚构效果。',offer:'只使用已确认的价格、期限与条件；缺资料就不编优惠。',story:'围绕主理人的真实经历和门店日常。',service:'展示真实服务过程、细节与适合的人群。'};$('strategyGuide').textContent=names[$('promo_strategy').value]||'';
    let number=0;for(const box of $('clips').children){const checked=box.querySelector('[data-asset]').checked;box.firstElementChild.dataset.shot=checked?'第 '+(++number)+' 镜':'';}
    if(clips.some(c=>c.locked))$('shotPlanHint').textContent='已固定画面。推荐台词按这 '+clips.length+' 镜当前顺序和取景时长写，共 '+seconds.toFixed(1)+' 秒。';
    if(!usesVisualScript())$('shotPlanHint').textContent=clips.length?'已选 '+clips.length+' 段，共 '+seconds.toFixed(1)+' 秒。按当前顺序和取景时长剪辑。':'勾选本次要使用的门店实拍。';
    $('target_seconds').disabled=clips.some(c=>c.locked);
    syncTransitions(clips);
    creativePanel?.refresh();
    for(const sync of creativeDecks)sync();
    $('creativeCloudVoice').hidden=$('kind').value!=='promo';
    window.FangxinShootGuide?.update($('strategyGuide'),$('promo_strategy').value,promoMerchant($('promo_merchant_id').value)?.industry||'',clips.map(c=>c.category),activeProject,$('kind').value==='promo');
  }
  function reviewPreviousScript(job,draft,current,selected,plan,assets){
    const input=job.result?.input_plan;
    const reasons=[];
    if(!input?.clips||!('merchant' in input)||!('scope' in input)||!('strategy' in input)){
      reasons.push('这份早期推荐缺少完整的制作设置。');
    }else{
      const cuts=['asset','start','seconds','category'];
      const differentCuts=selected.length!==input.clips.length||selected.some((clip,i)=>cuts.some(key=>
        (clip[key]??'other')!==(input.clips[i][key]??'other')));
      if(differentCuts)reasons.push('镜头顺序、素材或取景已调整。');
      const locked=selected.some(c=>c.locked);
      if((input.merchant||'')!==current.merchant.trim()||(input.facts||'')!==current.facts.trim()||
          input.strategy!==current.promo_strategy||(input.creative_template||'')!==current.creative_template||
          JSON.stringify(input.creative_roles||[])!==JSON.stringify(current.creative_roles)||Number(input.target_seconds||0)!==(locked?0:current.target_seconds)||
          input.scope!==(locked?'selected':'full'))reasons.push('门店资料、宣传目的或目标时长与推荐时不同。');
    }
    if((current.text.trim()&&current.text!==draft.speech)||selected.some((clip,i)=>clip.speech&&clip.speech!==plan[i]?.speech)){
      reasons.push('已有台词将被这份稿件替换。');
    }
    if(!reasons.length)return false;
    const signature=JSON.stringify(current);
    $('previousScriptReason').textContent=reasons.join(' ');
    const clips=$('previousScriptCuts');clips.replaceChildren();
    for(const [index,shot] of plan.entries()){
      const name=assets.find(a=>a.id===shot.asset).name;
      clips.append(el('li',name+' · '+shot.start+' 至 '+Number((shot.start+shot.seconds).toFixed(3))+' 秒'+(shot.speech?' · '+shot.speech:'')));
    }
    $('previousScriptUse').onclick=()=>act(()=>{
      $('previousScriptDialog').close();
      if(job.project!==activeProject||JSON.stringify(editorDraft())!==signature)throw new Error('作品内容已更新，请重新核对推荐。');
      adoptScriptPlan(job,draft,true);
    });
    $('previousScriptCancel').onclick=()=>$('previousScriptDialog').close();
    $('previousScriptDialog').showModal();$('previousScriptCancel').focus();return true;
  }
  function adoptScriptPlan(job,draft,reviewed=false){if(job.project!==activeProject||job.kind!=='script'||job.status!=='completed')throw new Error('推荐稿不属于当前作品，请先打开对应作品。');const source=Array.isArray(draft.clip_plan)?draft.clip_plan:job.result?.clip_plan;if(!Array.isArray(source)||!source.length)throw new Error('这份旧推荐没有可恢复的镜头安排，请重新推荐；当前内容未改动。');const assets=state.assets.filter(a=>a.project===activeProject&&!a.removed&&a.origin!=='result'&&videoAsset(a)),seen=new Set(),current=editorDraft(),selected=current.clips.filter(c=>c.selected),previous=new Map(current.clips.map(c=>[c.asset,c]));
    const plan=source.map((item,index)=>{const line=draft.lines?.[index]||{},start=Number(line.source_start??item.start),seconds=Number(item.seconds),speech=item.speech??line.text??'',delivery=item.delivery??line.delivery??'';if(!assets.some(a=>a.id===item.asset)||!Number.isFinite(start)||start<0||start>3600||!Number.isFinite(seconds)||seconds<.5||seconds>30||typeof speech!=='string'||speech.length>500||typeof delivery!=='string'||delivery.length>100)throw new Error('推荐的镜头或时长不适合当前素材，未修改台词与镜头。');seen.add(item.asset);const old=selected[index]?.asset===item.asset?selected[index]:previous.get(item.asset);return {asset:item.asset,selected:true,start,seconds,speech,delivery,category:old?.category||'other',caption:old?.caption||'',...(old?.transition?{transition:old.transition}:{})};});const total=plan.reduce((sum,c)=>sum+c.seconds,0);if(total<4||total>180||typeof draft.speech!=='string'||draft.speech.length>500)throw new Error('推荐文案或总时长无效，当前内容未改动。');if(plan.some(c=>c.speech)&&plan.map(c=>c.speech).join('')!==draft.speech)throw new Error('逐镜文案与总稿不一致，未采用。');
    for(const [i,old] of selected.entries()){if(!old.locked)continue;const shot=plan[i];if(!shot||old.asset!==shot.asset||Math.abs(old.start-shot.start)>.001||Math.abs(old.seconds-shot.seconds)>.001)throw new Error('这份推荐会改变第 '+(i+1)+' 镜已固定的画面。请按当前选段重新推荐，或先取消固定。');shot.locked=true;}
    if(!reviewed&&reviewPreviousScript(job,draft,current,selected,plan,assets))return;
    const voiceChanged=$('text').value!==draft.speech;$('text').value=draft.speech;$('script_source').value='visual';showKind();if(voiceChanged)$('voice').value='';const override={...current,text:draft.speech,voice:voiceChanged?'':current.voice,clips:[...plan,...current.clips.filter(c=>!seen.has(c.asset)).map(c=>({...c,selected:false}))]};assetViews(true,override);changed();status('台词与镜头安排已采用：'+plan.length+' 段，'+total.toFixed(1)+' 秒。'+(voiceChanged?'原旁白文件与成片保留，新稿请重新配音或录音。':'请试听并核对各镜内容。'));$('clips').scrollIntoView({block:'start'});
  }
  $('musicUpload').onchange=()=>act(async()=>{const file=$('musicUpload').files[0];if(!file)return;if(!activeProject)throw new Error('先选择一个作品，再上传配乐。');if(file.size>100*1024*1024)throw new Error('配乐文件超过100MB。');if(!/\.(mp3|wav|m4a|ogg)$/i.test(file.name))throw new Error('配乐支持MP3、WAV、M4A、OGG，请选择这些格式的音乐文件。');const project=activeProject,expected=generation;busy=true;$('musicUpload').disabled=true;$('project').disabled=true;updateReady();try{const uploaded=await uploadBlob(file,file.name,project,expected);await refresh();if(expected!==generation||project!==activeProject)throw stale();$('music').value=uploaded.id;changed();status('配乐已保存并选中。建议先以较低音量试听，避免盖住旁白。');}finally{busy=false;$('musicUpload').disabled=false;$('project').disabled=false;$('musicUpload').value='';updateReady();}});
  for(const [modal,field] of [['captionPromoTitle','promo_title'],['captionPromoSubtitle','promo_subtitle'],['captionPromoTemplate','promo_template']])$(modal).addEventListener('input',()=>{$(field).value=$(modal).value;changed();});
  function promoMerchant(id=$('promoMerchantSelect').value){return promoLibraryData.merchants.find(item=>item.id===id);}
  function showMerchantMaterials(){
    const merchant=promoMerchant();
    if(!merchant||merchant.status==='removed')return;
    materialMerchantId=merchant.id;
    selectWorkspaceSection('promoLibraryPanel');
    renderPromoLibrary();
    $('customerStoreMaterialStep').scrollIntoView({block:'start'});
  }
  $('customerGoMaterials').onclick=showMerchantMaterials;
  $('customerChangeStore').onclick=()=>{
    materialMerchantId='';
    renderPromoLibrary();
    $('promoMerchantSelect').focus();
  };
  const customerGuide = window.CustomerReferenceGuide.mount({read:api,
    use:rows=>act(()=>promoOperation(()=>createPromoFromLibrary(rows)))});
  function promoCategoryName(id){return promoLibraryData.categories.find(item=>item.id===id)?.name||'其他实拍';}
  async function loadPromoLibrary(force=false){
    const sequence=++promoLibrarySequence;
    const data=await api('promo-library/list?include_removed=1');
    if(sequence!==promoLibrarySequence)return;
    promoLibraryData={merchants:data.merchants||[],items:data.items||[],categories:data.categories||[],strategies:data.strategies||[]};
    const signature=JSON.stringify(promoLibraryData);
    if(!force&&signature===promoLibrarySignature)return;
    if(!force&&Array.from($('promoLibraryCards').querySelectorAll('video')).some(m=>!m.paused&&!m.ended))return;
    promoLibrarySignature=signature;
    renderPromoLibrary();syncPromo();
  }
  function renderPromoLibrary(){
    const showRemoved=$('promoShowRemoved').checked,select=$('promoMerchantSelect');
    const selected=select.value||$('promo_merchant_id').value,merchants=promoLibraryData.merchants.filter(m=>showRemoved||m.status!=='removed');
    options(select,merchants.map(m=>({...m,name:m.name+(m.status==='removed'?' · 已移除':'')})),'门店');
    if(merchants.some(m=>m.id===selected))select.value=selected;
    else if(merchants.length)select.value=merchants[0].id;
    else select.options[0].textContent='暂无可选门店，请先新建';
    select.disabled=promoLibraryBusy||!merchants.length;
    for(const id of ['promoUploadCategory','promoCategoryFilter']){const value=$(id).value;options($(id),promoLibraryData.categories,'素材类别');if(id==='promoCategoryFilter')$(id).children[0].textContent='全部类别';if(promoLibraryData.categories.some(c=>c.id===value))$(id).value=value;else if(id==='promoUploadCategory')$(id).value='other';}
    const merchant=promoMerchant(),active=merchant&&merchant.status!=='removed';$('promoMerchantFacts').textContent=merchant?[merchant.name,merchant.industry,merchant.facts,merchant.address,merchant.offer_conditions].filter(Boolean).join(' · '):'先建立门店档案，再分类保存实拍视频。';$('promoMerchantEdit').disabled=promoLibraryBusy||!active;$('promoMerchantRemove').disabled=promoLibraryBusy||!merchant;$('promoMerchantRemove').textContent=merchant?.status==='removed'?'恢复门店':'移除门店';$('promoLibraryUpload').disabled=promoLibraryBusy||!active||!$('promoLibraryConsent').checked;$('customerGoMaterials').disabled=promoLibraryBusy||!active;
    const showingMaterials=Boolean(active&&materialMerchantId===merchant.id);
    $('promoMerchantEdit').hidden=!active;
    $('promoMerchantRemove').hidden=!merchant;
    $('customerProfileStep').hidden=showingMaterials;
    $('customerStoreMaterialStep').hidden=!showingMaterials;
    customerGuide.update(owner, showingMaterials ? merchant : null, promoLibraryData.items, promoLibraryBusy);
    $('customerMaterialMerchant').textContent=showingMaterials?merchant.name:'';
    $('promoLibraryUse').disabled=promoLibraryBusy||!active||!promoSelectedIds.size;
    stopMedia($('promoLibraryCards'));$('promoLibraryCards').replaceChildren();const items=promoLibraryData.items.filter(item=>item.merchant_id===merchant?.id&&(showRemoved||item.status!=='removed')&&(!$('promoCategoryFilter').value||item.category===$('promoCategoryFilter').value));
    $('promoLibraryMore').hidden=items.length<=promoLibraryShown;$('promoLibraryMore').textContent='显示更多素材（已显示 '+Math.min(promoLibraryShown,items.length)+' / '+items.length+'）';for(const item of items.slice(0,promoLibraryShown)){const card=el('article',undefined,'asset promo-library-asset'),video=el('video');video.controls=true;video.playsInline=true;video.preload='metadata';video.src=videoPreviewUrl(item.media_url||item.url);const label=el('label'),check=el('input');check.type='checkbox';check.checked=promoSelectedIds.has(item.id);check.disabled=promoLibraryBusy||!active||item.status==='removed';check.onchange=()=>{if(check.checked){promoSelectedIds.add(item.id);}else promoSelectedIds.delete(item.id);$('promoLibraryUse').disabled=!promoSelectedIds.size;$('promoLibraryStatus').textContent='已选 '+promoSelectedIds.size+' 段素材。';};label.append(check,document.createTextNode(item.name));card.append(video,label,el('small',promoCategoryName(item.category)+' · '+Number(item.duration||0).toFixed(1)+' 秒'+(item.status==='removed'?' · 已移除':'')));
      if(item.status!=='removed'&&active){const details=el('details'),summary=el('summary','修改名称与分类'),name=el('input'),category=el('select'),save=el('button','保存资料');name.value=item.name;name.maxLength=100;name.setAttribute('aria-label','素材名称');options(category,promoLibraryData.categories,'素材类别');category.value=item.category;category.setAttribute('aria-label','素材类别');save.type='button';save.disabled=promoLibraryBusy;save.onclick=()=>act(()=>promoOperation(async()=>{await api('promo-library/update',{id:item.id,name:name.value.trim(),category:category.value});await loadPromoLibrary(true);}));details.append(summary,name,category,save);card.append(details);}
      const action=el('button',item.status==='removed'?'恢复素材':'移除素材');action.type='button';action.disabled=promoLibraryBusy||!active;action.onclick=()=>act(()=>promoOperation(async()=>{await api('promo-library/'+(item.status==='removed'?'restore':'remove'),{id:item.id});promoSelectedIds.delete(item.id);await loadPromoLibrary(true);status('素材库已更新，原作品保留。');}));card.append(action);$('promoLibraryCards').append(card);
    }if(!items.length)$('promoLibraryCards').append(el('p',active?'这个分类还没有视频，可上传真实素材。':'先新建或恢复门店档案。','empty'));
    if(!$('promoLibraryStatus').textContent||/^已选 \d+ 段素材。$/.test($('promoLibraryStatus').textContent))$('promoLibraryStatus').textContent='已选 '+promoSelectedIds.size+' 段素材。';
  }
  function promoContext(){return {generation,owner,project:activeProject};}
  function requirePromoContext(context,allowedProject=''){if(context.generation!==generation||context.owner!==owner||(activeProject!==context.project&&(!allowedProject||activeProject!==allowedProject)))throw stale();}
  async function preservePromoDraft(context){requirePromoContext(context);requireRecordingStopped();rememberDraft();await flushDraft(context.project,context.generation);requirePromoContext(context);const draft=drafts.get(context.project);if(draft&&(draft.dirty||draft.conflict))throw new Error('当前作品的草稿尚未保存，请先保存或处理草稿冲突，再创建新作品。');}
  async function promoOperation(fn){if(promoLibraryBusy)return;promoLibraryBusy=true;for(const id of ['promoMerchantSelect','promoMerchantNew','promoMerchantEdit','promoMerchantRemove','promoLibraryUpload','promoLibraryUse','promoMerchantSave','promoMerchantCancel'])$(id).disabled=true;updateReady();try{return await fn();}finally{promoLibraryBusy=false;$('promoMerchantSelect').disabled=false;$('promoMerchantNew').disabled=false;$('promoMerchantSave').disabled=false;$('promoMerchantCancel').disabled=false;renderPromoLibrary();updateReady();}}
  function openPromoMerchant(item=null){promoMerchantEditing=item?.id||'';$('promoMerchantName').value=item?.name||'';$('promoMerchantIndustry').value=item?.industry||'';$('promoMerchantDetails').value=item?.facts||'';$('promoMerchantAddress').value=item?.address||'';$('promoMerchantOffer').value=item?.offer_conditions||'';$('promoMerchantError').textContent='';$('promoMerchantDialog').showModal();$('promoMerchantName').focus();}
  $('promoMerchantNew').onclick=()=>openPromoMerchant();$('promoMerchantEdit').onclick=()=>{const item=promoMerchant();if(item&&item.status!=='removed')openPromoMerchant(item);};$('promoMerchantCancel').onclick=()=>{if(!promoLibraryBusy)$('promoMerchantDialog').close();};$('promoMerchantDialog').addEventListener('cancel',e=>{if(promoLibraryBusy)e.preventDefault();});
  $('promoMerchantForm').onsubmit=e=>{e.preventDefault();act(()=>promoOperation(async()=>{try{const body={name:$('promoMerchantName').value.trim(),industry:$('promoMerchantIndustry').value.trim(),facts:$('promoMerchantDetails').value.trim(),address:$('promoMerchantAddress').value.trim(),offer_conditions:$('promoMerchantOffer').value.trim()};if(promoMerchantEditing)body.id=promoMerchantEditing;const data=await api('promo-library/merchant/save',body);promoSelectedIds.clear();await loadPromoLibrary(true);$('promoMerchantSelect').value=data.merchant.id;$('promoMerchantDialog').close();showMerchantMaterials();status('门店档案已保存，可以上传或选择这家店的素材。');}catch(error){$('promoMerchantError').textContent=error.message;throw error;}}));};
  $('promoMerchantRemove').onclick=()=>act(()=>promoOperation(async()=>{const item=promoMerchant();if(!item)return;await api('promo-library/merchant/'+(item.status==='removed'?'restore':'remove'),{id:item.id});promoSelectedIds.clear();await loadPromoLibrary(true);status('门店库已更新。移除的档案可勾选“查看已移除”恢复，旧作品保留。');}));
  $('promoLibraryConsent').onchange=()=>{$('promoLibraryUpload').disabled=promoLibraryBusy||!promoMerchant()||promoMerchant().status==='removed'||!$('promoLibraryConsent').checked;};
  $('promoMerchantSelect').onchange=()=>{materialMerchantId='';promoSelectedIds.clear();promoLibraryShown=12;renderPromoLibrary();};$('promoCategoryFilter').onchange=()=>{promoLibraryShown=12;renderPromoLibrary();};$('promoShowRemoved').onchange=()=>{promoSelectedIds.clear();promoLibraryShown=12;renderPromoLibrary();};$('promoLibraryMore').onclick=()=>{promoLibraryShown+=12;renderPromoLibrary();};
  async function saveExistingPromoAsset(asset){const merchant=promoMerchant();if(!merchant||merchant.status==='removed'||!$('promoLibraryConsent').checked){$('promoLibraryPanel').open=true;$('promoLibraryPanel').scrollIntoView({block:'start'});throw new Error('先在门店素材区选门店、类别，并确认有权保存这些素材，再点视频卡的“存入门店素材库”。');}if(asset.project!==activeProject)throw new Error('请在视频所属作品内保存。');const context=promoContext(),category=$('promoUploadCategory').value||'other';await promoOperation(async()=>{requirePromoContext(context);await api('promo-library/register',{merchant_id:merchant.id,name:asset.name.replace(/\.[^.]+$/,''),category,asset:asset.id,consent:true},{},context.generation);requirePromoContext(context);await loadPromoLibrary(true);requirePromoContext(context);status('当前视频已存入门店素材库，没有再次上传。以后可从库里挑选新作品。');});}
  $('promoLibraryUpload').onchange=()=>act(()=>promoOperation(async()=>{
    const merchant=promoMerchant(),files=Array.from($('promoLibraryUpload').files);
    if(!merchant||merchant.status==='removed')throw new Error('先选择可用的门店档案。');
    if(!files.length)return;
    if(!$('promoLibraryConsent').checked)throw new Error('请确认有权保存并使用这些素材。');
    const context=promoContext(),mode=$('libraryUploadMode').value,category=$('promoUploadCategory').value;
    for(const file of files){
      requirePromoContext(context);
      const query=new URLSearchParams({merchant_id:merchant.id,category,consent:'1',name:file.name,mode});
      const saved=await window.PromoVideoUpload.send('/api/customer/promo-library/upload?'+query,file,mode,event=>{
        if(context.generation!==generation)return;
        $('promoLibraryStatus').textContent=event.phase==='uploading'?'正在上传 '+file.name+' · '+event.percent+'%':'正在保存素材…';
      });
      requirePromoContext(context);
      if(saved.item?.id)promoSelectedIds.add(saved.item.id);
    }
    $('promoLibraryUpload').value='';
    await loadPromoLibrary(true);
    requirePromoContext(context);
    $('promoLibraryStatus').textContent='素材已保存，已选 '+promoSelectedIds.size+' 段。';
  }));
  function merchantFacts(item){const facts=[item.facts,item.address?'地址：'+item.address:'',item.offer_conditions?'活动完整条件：'+item.offer_conditions:''].filter(Boolean).join('\n');if(facts.length>2000)throw new Error('该门店卖点、地址和活动条件合计超过本条文案的2000字上限，请先精简档案；不会截掉优惠条件。');return facts;}
  async function createPromoFromLibrary(guideRows=null){const merchant=promoMerchant();if(!merchant||merchant.status==='removed')throw new Error('请选择可用的门店档案。');const ids=guideRows ? [...new Set(guideRows.map(row=>row.asset.id))] : promoLibraryData.items.filter(item=>promoSelectedIds.has(item.id)).map(item=>item.id);
    const available=new Map(promoLibraryData.items.filter(item=>item.merchant_id===merchant.id&&item.status!=='removed').map(item=>[item.id,item]));
    const selected=ids.map(id=>available.get(id));if(!ids.length||(!guideRows&&ids.length!==promoSelectedIds.size)||selected.some(item=>!item))throw new Error('请选择当前门店可用实拍。');

    const guideText=(guideRows||[]).map(row=>row.item.narration||'').join('');
    if(guideText.length>500)throw new Error('所选镜头的旁白合计超过 500 字，请缩短本版台词后再进入剪辑。');
    const facts=merchantFacts(merchant),name=$('promoNewProjectName').value.trim()||merchant.name+' · 宣传片',strategy=$('promo_strategy').value,context=promoContext(),expected=context.generation;await preservePromoDraft(context);const created=await api('projects',{name},{},expected);requirePromoContext(context);const used=await api('promo-library/use',{ids:selected.map(item=>item.id),project:created.id},{},expected);requirePromoContext(context);await refresh();requirePromoContext(context,context.project?'':created.id);if(context.project)await preservePromoDraft(context);$('project').value=created.id;openProject(created.id);$('kind').value='promo';$('promo_merchant_id').value=merchant.id;projectPromoIds=selected.map(item=>item.id);$('merchant').value=merchant.name;$('facts').value=facts;$('promo_title').value=merchant.name.length<=80?merchant.name:'';$('promo_strategy').value=strategy||'visit';
    const imported=new Map((used.items||[]).map(item=>[item.id,item]));
    const plan=(guideRows||used.items||[]).map(entry=>{
      const cut=guideRows?entry:null;
      const item=cut?imported.get(cut.asset.id):entry;
      if(!item)throw new Error('门店素材未完整加入作品。');
      const seconds=cut?.duration ?? Math.max(.5,Math.min(5,Number(item.duration)||3));
      return {asset:item.asset,selected:true,start:cut?.sourceStart ?? 0,seconds,caption:'',speech:cut?.item.narration||'',delivery:'',category:item.category||'other'};
    });
    if(plan.length!==(guideRows?.length??selected.length))throw new Error('门店素材未完整加入新作品，请刷新核对，原素材保留。');
    if(guideRows){$('text').value=guideText;$('script_source').value='manual';}
    assetViews(true,{...editorDraft(),clips:plan});showKind();changed();await flushDraft(created.id,expected);requirePromoContext({...context,project:created.id});$('promoNewProjectName').value='';promoSelectedIds.clear();renderPromoLibrary();status(guideRows?'已按拍摄清单建立剪辑草稿。核对本版台词，再点「选音色，用 AI 配旁白」。':'已创建独立宣传片作品，门店资料和所选实拍已带入。选择宣传目的后推荐台词。');$('customerPromoOptions').open=true;goToCustomerSection('editor');
  }
  $('promoLibraryUse').onclick=()=>act(()=>promoOperation(createPromoFromLibrary));

  function libraryItem(id,kind){return libraryItems.find(item=>item.id===id&&item.status!=='removed'&&(!kind||item.kind===kind));}
  function libraryMedia(item){if(!item.media_url)return el('p','暂没有可播放的样音','muted');const m=el('audio');m.controls=true;m.preload='metadata';m.src=item.media_url;return m;}
  async function loadLibrary(force=false){
    const expected=generation,sequence=++librarySequence;const data=await api('library/list?include_removed=1',undefined,{},expected);if(sequence!==librarySequence)return;const next=data.items||[],signature=JSON.stringify(next);libraryItems=next;
    if(force||signature!==librarySignature){const playing=Array.from($('digitalLibrary').querySelectorAll('audio,video')).some(m=>!m.paused&&!m.ended);if(!playing||force){librarySignature=signature;renderLibrary();}}renderVoiceChoices();
  }
  function renderLibrary(){
    stopMedia($('voiceLibrary'));$('voiceLibrary').replaceChildren();const visible=libraryItems.filter(item=>$('showRemovedLibrary').checked||item.status!=='removed');
    for(const item of visible){const card=el('article',undefined,'library-card'+(item.status==='removed'?' removed':'')),actions=el('div',undefined,'actions');card.append(libraryMedia(item),el('strong',item.name),el('span',item.status==='removed'?'已移除 · 可恢复':item.kind==='voice_sample'?'声音参考 · 尚未克隆':item.kind==='voice_clone'?(item.activation_status==='expired'?'音色已过期':item.activation_status==='pending'?'音色待激活':'已创建音色 · 请先试听'):'可重复创作','tag'));
      const button=(text,fn)=>{const b=el('button',text);b.type='button';b.disabled=libraryBusy;b.onclick=()=>act(fn);return b;};
      if(item.status==='removed')actions.append(button('恢复',()=>mutateLibrary('restore',item.id)));
      else{
        if(item.kind==='voice_sample'){const b=button('创建本人音色',()=>openClone(item));b.disabled=!capabilities?.voice_clone?.ready;actions.append(b);if(!capabilities?.voice_clone?.ready)card.append(el('p','制作方尚未开通声音克隆。参考已保存，开通后可继续。','muted'));}
        actions.append(button('改名',()=>openLibraryDialog('rename',item)),button('移除',()=>mutateLibrary('remove',item.id)));}
      if(item.activation_message)card.append(el('p',item.activation_message,'muted'));if(item.duration)card.append(el('p','素材时长：'+Number(item.duration).toFixed(1)+' 秒','muted'));card.append(actions);$('voiceLibrary').append(card);
    }
    if(!$('voiceLibrary').children.length)$('voiceLibrary').append(el('p','还没有本人音色。先保存声音参考，也可以在制作时选预设音色。','empty'));
  }
  async function mutateLibrary(action,id){if(libraryBusy)return;libraryBusy=true;updateReady();try{await api('library/'+action,{id});await loadLibrary(true);status(action==='remove'?'已从库中移除。原作品保留，可勾选“查看已移除”恢复。':'已恢复，可以继续复用。');}finally{libraryBusy=false;renderLibrary();updateReady();}}
  function openLibraryDialog(mode,item=null){discardSampleRecording();libraryMode=mode;libraryTarget=item?.id||'';libraryUpload=null;$('libraryName').value=item?.name||'';$('libraryFile').value='';$('libraryConsent').checked=false;$('libraryError').textContent='';const upload=mode==='voice_sample';$('libraryUploadLabel').hidden=!upload;$('libraryConsentLabel').hidden=!upload;$('sampleRecorder').hidden=mode!=='voice_sample';$('libraryFile').accept='audio/*';$('libraryTitle').textContent={voice_sample:'保存本人声音参考',rename:'修改名称'}[mode];$('librarySave').textContent=mode==='rename'?'保存名称':'保存到我的库';$('libraryHelp').textContent=mode==='voice_sample'?(capabilities?.voice_clone?.provider==='cosyvoice'?'请上传10～60秒的单人干声，或在下面录音。建议读10～20秒，录制时避开音乐和其他人声。保存后点击「创建本人音色」。':'上传10秒～5分钟、20MB以内的清晰本人声音，或在下面录音。保存后还需单独创建音色并试听。'):'修改显示名称，不改变已制作的内容。';$('libraryDialog').showModal();$('libraryName').focus();}
  async function ensureLibraryProject(){if(activeProject)return activeProject;const expected=generation,account=owner;const created=await api('projects',{name:'我的声音素材'},{},expected);await refresh();if(expected!==generation||account!==owner)throw stale();$('project').value=created.id;openProject(created.id);return created.id;}
  $('libraryForm').onsubmit=e=>{e.preventDefault();act(async()=>{if(libraryBusy)return;const name=$('libraryName').value.trim();if(!name){$('libraryError').textContent='先给它起个名字。';return;}libraryBusy=true;$('librarySave').disabled=true;$('project').disabled=true;updateReady();try{
      if(libraryMode==='rename'){await api('library/rename',{id:libraryTarget,name});await loadLibrary(true);}
      else{if(!$('libraryConsent').checked)throw new Error('请先确认声音的使用授权。');if(sampleRecorder?.state==='recording')throw new Error('请先停止录音并试听。');const source=libraryMode==='voice_sample'&&sampleBlob?sampleBlob:$('libraryFile').files[0];if(!source)throw new Error('请选择文件，或先录一段声音。');const maxMB=20;if(source.size>maxMB*1024*1024)throw new Error('文件超过'+maxMB+'MB，请选择较短的清晰素材。');const project=await ensureLibraryProject(),expected=generation;
        if(!libraryUpload||libraryUpload.source!==source||libraryUpload.project!==project){const ext=source.type?.includes('mp4')?'m4a':'webm',filename=source.name||'声音参考_'+new Date().toISOString().replace(/[:.]/g,'-')+'.'+ext;const asset=await uploadBlob(source,filename,project,expected);libraryUpload={source,project,asset:asset.id};}
        await api('library/register',{kind:libraryMode,name,asset:libraryUpload.asset,consent:true},{},expected);await refresh();status('声音参考已保存。创建音色成功后，才可用它朗读新台词。');}
      $('libraryDialog').close();discardSampleRecording();libraryUpload=null;
    }catch(error){$('libraryError').textContent=error.message;throw error;}finally{libraryBusy=false;$('librarySave').disabled=false;$('project').disabled=false;renderLibrary();updateReady();}});};
  $('addVoice').onclick=()=>openLibraryDialog('voice_sample');$('libraryRefresh').onclick=()=>act(()=>loadLibrary(true));$('showRemovedLibrary').onchange=renderLibrary;
  $('libraryCancel').onclick=()=>{if(!libraryBusy){discardSampleRecording();$('libraryDialog').close();}};$('libraryDialog').addEventListener('cancel',e=>{if(libraryBusy)e.preventDefault();else discardSampleRecording();});
  function renderVoiceChoices(){
    const current=$('voice_profile_id').value?'clone:'+$('voice_profile_id').value:'preset:'+$('cloud_voice').value;
    const provider=capabilities?.cloud_narration?.provider?.toLowerCase();
    const items=(capabilities?.cloud_narration?.voices||[]).map(v=>({id:'preset:'+v.id,name:'预设 · '+v.name}));
    for(const voice of libraryItems){
      if(voice.kind!=='voice_clone'||voice.status==='removed'||voice.can_narrate===false)continue;
      if(provider&&provider!==(voice.provider||'minimax').toLowerCase())continue;
      if(voice.activation_status?voice.activation_status!=='active':!voice.activated_at)continue;
      items.push({id:'clone:'+voice.id,name:'本人音色 · '+voice.name});
    }
    const signature=JSON.stringify(items);
    const select=$('cloudNarrationVoice');
    if(select.dataset.signature!==signature){options(select,items,'音色');select.dataset.signature=signature;}
    select.value=items.some(v=>v.id===current)?current:'';
  }
  function cloudSpeechVoice(value){
    if(value.startsWith('clone:'))return {voice_profile_id:value.slice(6),speed:1};
    if(value.startsWith('preset:'))return {voice_id:value.slice(7),speed:1};
    throw new Error('请选择当前可用的预设或本人音色。');
  }
  $('cloudNarrationVoice').onchange=()=>{
    const value=$('cloudNarrationVoice').value;
    $('voice_profile_id').value=value.startsWith('clone:')?value.slice(6):'';
    $('cloud_voice').value=value.startsWith('preset:')?value.slice(7):'';
    changed();
  };
  $('cloudSampleText').onclick=()=>{
    if($('text').value.trim())return;
    $('text').value='欢迎光临！今天路上辛苦了，先进来坐一会儿。想了解什么，慢慢聊。';
    changed();$('text').focus();
  };
  function openClone(item){cloneSample=item.id;$('voice_sample_id').value=item.id;$('cloneSampleName').textContent='声音参考：'+item.name;$('cloneName').value=(item.name+' · 我的音色').slice(0,60);$('cloneConsent').checked=false;$('cloneError').textContent='';$('cloneQuote').disabled=!capabilities?.voice_clone?.ready;$('cloneReady').textContent=capabilities?.voice_clone?.ready?(capabilities.voice_clone.provider==='cosyvoice'?'百炼创建音色免费，生成试听按台词字符收费。确认后会将所选录音交给百炼。':'下一步先查看费用，确认后才创建音色。'):'制作方尚未开通声音克隆。';$('cloneDialog').showModal();}
  $('cloneCancel').onclick=()=>$('cloneDialog').close();$('cloneQuote').onclick=()=>act(async()=>{try{if(!$('cloneConsent').checked)throw new Error('请先确认你有权克隆此声音。');if(!libraryItem(cloneSample,'voice_sample'))throw new Error('声音参考已移除，请先恢复。');if(!$('cloneName').value.trim())throw new Error('请填写音色名称。');await ensureLibraryProject();$('cloneDialog').close();await requestQuote({kind:'voice_clone',payload:{project:activeProject,sample_id:cloneSample,name:$('cloneName').value.trim(),consent:true}},'创建本人音色并生成试听');}catch(error){$('cloneError').textContent=error.message;throw error;}});
  function discardSampleRecording(){sampleSession++;const recorder=sampleRecorder;sampleRecorder=null;if(recorder){recorder.ondataavailable=null;recorder.onstop=null;recorder.onerror=null;if(recorder.state==='recording')recorder.stop();}if(sampleStream)sampleStream.getTracks().forEach(t=>t.stop());sampleStream=null;clearInterval(sampleTimer);sampleTimer=null;sampleBlob=null;if(sampleUrl)URL.revokeObjectURL(sampleUrl);sampleUrl='';$('sampleRecordPreview').pause();$('sampleRecordPreview').removeAttribute('src');$('sampleRecordPreview').hidden=true;$('sampleRecordToggle').textContent='开始录声音参考';$('sampleRecordStatus').textContent=capabilities?.voice_clone?.provider==='cosyvoice'?'建议自然朗读10～20秒，读完点击停止。':'建议自然朗读20～40秒，读完点击停止。';}
  $('sampleRecordToggle').onclick=()=>act(async()=>{
    if(sampleRecorder?.state==='recording'){sampleRecorder.stop();sampleStream?.getTracks().forEach(t=>t.stop());clearInterval(sampleTimer);return;}if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw new Error('当前浏览器无法录音。请用系统浏览器打开，或上传已有录音。');discardSampleRecording();const session=sampleSession,expected=generation;let stream;
    try{stream=await navigator.mediaDevices.getUserMedia({audio:true});if(expected!==generation||session!==sampleSession||!$('libraryDialog').open){stream.getTracks().forEach(t=>t.stop());return;}sampleStream=stream;const mime=MediaRecorder.isTypeSupported('audio/webm;codecs=opus')?'audio/webm;codecs=opus':MediaRecorder.isTypeSupported('audio/mp4')?'audio/mp4':'',chunks=[],recorder=new MediaRecorder(stream,mime?{mimeType:mime}:{});sampleRecorder=recorder;sampleStarted=performance.now();
      recorder.ondataavailable=e=>{if(session===sampleSession&&e.data.size)chunks.push(e.data);};recorder.onerror=()=>{if(session!==sampleSession)return;discardSampleRecording();$('libraryError').textContent='录音中断，请检查麦克风后再试。';};recorder.onstop=()=>{if(session!==sampleSession)return;stream.getTracks().forEach(t=>t.stop());sampleStream=null;clearInterval(sampleTimer);sampleBlob=new Blob(chunks,{type:recorder.mimeType||'audio/webm'});$('sampleRecordToggle').textContent='重新录声音参考';if(!sampleBlob.size){sampleBlob=null;$('sampleRecordStatus').textContent='没有录到声音，请重新录音。';return;}sampleUrl=URL.createObjectURL(sampleBlob);$('sampleRecordPreview').src=sampleUrl;$('sampleRecordPreview').hidden=false;$('libraryFile').value='';$('sampleRecordStatus').textContent='已录 '+Math.round((performance.now()-sampleStarted)/1000)+' 秒。先试听，再保存声音参考。';};recorder.start(1000);$('sampleRecordToggle').textContent='停止录音';sampleTimer=setInterval(()=>{const seconds=Math.round((performance.now()-sampleStarted)/1000);$('sampleRecordStatus').textContent='正在录声音参考 '+seconds+' 秒';if(seconds>=(capabilities?.voice_clone?.provider==='cosyvoice'?59:120)&&recorder.state==='recording'){recorder.stop();stream.getTracks().forEach(t=>t.stop());}},500);
    }catch(error){if(stream)stream.getTracks().forEach(t=>t.stop());discardSampleRecording();throw new Error('无法开始录音，请允许麦克风，或上传录好的声音。');}
  });
  $('libraryFile').onchange=()=>{discardSampleRecording();libraryUpload=null;};

  const creativeUI=window.FangxinCreativePresets;
  function creativeClips(draft){
    const available=draft.clips.filter(c=>c.selected);
    return (available.length?available:draft.clips.slice(0,30)).map(c=>({
      key:c.key||c.asset,name:state?.assets.find(a=>a.id===c.asset)?.name||'',category:c.category,
      locked:c.locked,speech:c.speech,
    }));
  }
  creativePanel=creativeUI.mount($('customerCreativePresets'),{
    catalog:'/customer-ui/creative-presets.json',
    snapshot(){
      const draft=editorDraft(),clips=creativeClips(draft);
      const awaitingSelection=clips.length>0&&!draft.clips.some(c=>c.selected);
      return {awaitingSelection,visible:$('kind').value==='promo',context:activeProject,scope:owner,chosen:creativeTemplate,recipe:creativeRecipe,clips,busy:!activeProject||submitting||estimating,
        canArrange:!awaitingSelection&&!$('voice').value&&!clips.some(c=>c.locked||c.speech)};
    },
    apply(preset,previous,matchedKeys){
      if(!activeProject||submitting||estimating)throw Error('请先打开作品，或等待正在处理的操作完成。');
      const draft=editorDraft();
      if(!draft.clips.some(c=>c.selected)&&draft.clips.length){
        const byId=new Map(draft.clips.map(c=>[c.asset,c]));
        const chosen=[...new Set([...matchedKeys.filter(id=>byId.has(id)),...byId.keys()])].slice(0,preset.shots.length);
        const picked=new Set(chosen);
        assetViews(true,{...draft,clips:[
          ...chosen.map(id=>({...byId.get(id),selected:true})),...draft.clips.filter(c=>!picked.has(c.asset)),
        ]});
      }
      creativeTemplate=preset.id;
      creativeRecipe=preset.custom?[...preset.shots]:[];
      const choose=creativeUI.choose;
      $('promo_strategy').value=preset.goal;
      if(!smartMusic.active()&&!manualPromoMusic&&(!$('music').value||$('music').value.startsWith('preset:'))){
        if(choose($('music'),'preset:'+preset.music))manualPromoMusic=false;
      }
      if(!$('voice').value&&!draft.text.trim()&&!draft.performance_enabled){
        choose($('speaker'),preset.voice);
        choose($('style'),preset.tone);
      }
      if(!$('promo_title').value.trim()||$('promo_title').value===previous?.headline)$('promo_title').value=preset.headline;
      if(!$('promo_subtitle').value.trim())$('promo_subtitle').value=$('merchant').value.trim().slice(0,80);
      choose($('promo_template'),preset.style);
      changed();
    },
    arrange(order){
      const draft=editorDraft();
      const selected=draft.clips.filter(c=>c.selected);
      if(!activeProject||submitting||estimating||draft.voice||selected.some(c=>c.locked||c.speech))
        throw Error('本片已配音、写逐镜台词或锁定镜头，请逐镜调整。');
      const lookup=new Map(selected.map(c=>[c.key||c.asset,c]));
      if(order.length!==lookup.size||!order.every(key=>lookup.has(key)))throw Error('素材已改变，请重新核对。');
      assetViews(true,{...draft,clips:[...order.map(key=>lookup.get(key)),...draft.clips.filter(c=>!c.selected)]});
      changed();
    }
  });
  $('creativeCloudVoice').onclick=()=>{$('kind').value='cloud_narration';showKind();changed();$('cloudNarrationVoice').focus();};
  creativeDecks=[
    creativeUI.deck({select:$('speaker'),kind:'voice',title:'配音音色',max:4,cardsOnly:true,
      url:key=>['Serena','Vivian','Uncle_fu','Dylan'].includes(key)?'/customer-ui/voice-previews/'+key+'.wav':''}),
    creativeUI.deck({select:$('music'),kind:'music',title:'曲库试听',max:19,filter:o=>o.value.startsWith('preset:'),
      preview:()=>{
        const player=$('musicPreview');
        return player&&!player.hidden&&player.getAttribute('src')?player.play():false;
      }}),
    creativeUI.deck({select:$('promo_template'),kind:'style',title:'标题与字幕预览',max:14}),
    creativeUI.deck({select:$('captionPromoTemplate'),kind:'style',title:'成片包装预览',max:14})
  ];
  showKind();act(refresh);setInterval(()=>{if(state&&!creating&&!busy&&!promoLibraryBusy&&!document.hidden)act(refresh);},5000);
})();
