(() => {
'use strict';
const $=id=>document.getElementById(id), core=window.FangxinCreator;
let active='home',projects=[],toastTimer,promoTimer,promoBusy=false,promoDirty=false,promoLoad=0;
const promoDefaults=()=>({templateInputs:{},id:'',revision:0,base:{},step:0,clips:[],sample:null,voice:null,voiceSource:'',music:null,job:'',binding:'',video:'',package:'',changed:new Set(),urls:[],voiceAutoFit:false,quickMixGoal:'visit',quickMixAudioMode:'workbench'});
let P=promoDefaults(),promoEditVersion=0,libraryOperation=null,savingPromo=false,clipSerial=0;
let operatorCreative, shotFocus, quickMix, templateScript;
function projectGuard(){const target=P,ticket=promoLoad;return ()=>{if(P!==target||ticket!==promoLoad)throw Error('作品已切换，本次结果未应用。');};}
const promoMusic = window.FangxinMusicPicker.create({
  select:$('promoMusicPreset'), player:$('promoMusicPlayer'), message:$('promoMusicInfo'), volume:$('promoVolume'),
  change(id) {
    P.musicChoice = 'manual'; // Includes explicitly selecting “不加背景音乐”.
    P.musicPreset = id;
    P.music = null;
    $('promoMusicInput').value = '';
    P.changed.add('promoMusic');
    dirtyPromo();
    updatePlan();
  }
});
function clipKey(c){return c.key||(c.key='clip-'+Date.now().toString(36)+'-'+(++clipSerial));}
function usingNarration(){
  if(!P.voice||P.quickMixAudioMode==='music')return false;
  return P.quickMixAudioMode==='workbench'?P.voiceSource==='generated':P.voiceSource==='upload';
}
function voiceContext(){return JSON.stringify({merchant:P.merchantId||'',name:$('promoMerchant').value.trim(),facts:$('promoFacts').value.trim(),strategy:P.strategy||'visit',clips:P.clips.map(c=>[clipKey(c),c.speech||''])});}
function markVoiceReviewed(){P.voiceReview={binding:voiceContext(),required:false};refreshVoiceReview();}
function refreshVoiceReview(){const box=$('promoVoiceReview');if(!box)return;const stale=usingNarration()&&!!P.voiceReview&&(P.voiceReview.required||P.voiceReview.binding!==voiceContext());box.hidden=!stale;$('promoVoiceReuse').disabled=promoBusy;$('promoVoiceReviewText').textContent=stale?'门店、宣传目的、台词或画面顺序已经改变。原旁白仍保留，请重新试听并确认适用，或采用新的旁白。':'';}
const naturalVoice=window.FangxinNaturalVoices.create({onChange:({stateOnly}={})=>{if(stateOnly){promoEditVersion++;promoDirty=true;}else dirtyPromo();},
  onVoiceOptionsReady:()=>shotFocus?.refresh(),
  linesFor:text=>P.voiceAutoFit?promoScript.linesFor(text):null,
  onAdopt:voice=>{
    let note='';
    const manual=voice.scriptMode!=='visual';
    let manualShotLines=null;
    if(P.clips.length&&(manual||P.voiceAutoFit)){
      const timing=window.FangxinPromoTiming;
      const matched=!manual&&promoScript.isCurrent();
      if(!manual&&voice.lines && voice.lineSeconds){
        const plan=timing.scenePlan(P.clips,voice.lines,voice.lineSeconds);
        applyPromoTiming(plan);
        note=' · 已按每镜实测旁白切换画面';
      }else{
        try{
          if(manual&&voice.performanceLines?.length===P.clips.length){
            applyPromoTiming(timing.scenePlan(P.clips,voice.performanceLines,voice.lineSeconds));
            manualShotLines=voice.performanceLines;
            note=' · 已按你的句序和实测语音时长安排镜头';
          }else{
            applyPromoTiming(timing.plan(P.clips,voice.duration));
            note=' · 已匹配总长，逐镜内容请在第二步核对';
          }
        }
        catch(error){note=' · '+error.message;}
      }
      if(matched)promoScript.acceptTiming();
    }
    if(manual){
      const existingScript=P.clips.map(clip=>clip.speech||'').join('').replace(/\s+/gu,'');
      const sameScript=existingScript===$('naturalVoiceText').value.replace(/\s+/gu,'');
      P.clips.forEach((clip,i)=>{clip.speech=manualShotLines?.[i].text.trim()||(sameScript?clip.speech||'':'');});
      drawShots();
    }
    P.voice={...voice,url:localUrl(voice.file)};
    P.voiceSource='generated';
    markVoiceReviewed();
    P.changed.add('promoVoice');
    $('promoVoiceInput').value='';
    $('promoVoicePlayer').src=P.voice.url;
    $('promoVoicePlayer').hidden=false;
    $('promoVoiceInfo').textContent=voice.name+' · '+voice.duration.toFixed(1)+'秒'+note;
    dirtyPromo();
    updatePlan();
  }});
const promoRecorder=window.createPromoRecorder((file)=>{
  P.sample={file,name:file.name,url:localUrl(file)};
  P.changed.add('voice');
  promoEditVersion++;
  promoDirty=true;
},()=>P.sample,(profileId,canSelect)=>naturalVoice.enterPromo(profileId,canSelect));
const promoScript=window.FangxinPromoScript.create({canRecommend:()=>naturalVoice.getMode()==='visual',onChange:({stateOnly}={})=>{if(stateOnly){promoEditVersion++;promoDirty=true;}else dirtyPromo();},sourceSnapshot:scriptSources,prepare:async()=>{if(promoBusy)throw Error('请等当前制作完成后再推荐。');if(!P.clips.length)throw Error('先上传门店或商品实拍视频，再推荐人物台词。');setPromoBusy(true);try{await savePromo(true);return scriptSources();}finally{setPromoBusy(false);}},name:()=>$('promoMerchant').value.trim(),setDetectedName:name=>{$('promoMerchant').value=name;dirtyPromo();},adopt:(text,plan,lines)=>{if(plan?.length){if(plan.length!==P.clips.length)throw Error('素材已改变，请重新推荐。');const checked=plan.map((item,index)=>{const c=P.clips[index];if(item.url!==(c.savedUrl||c.url)||!Number.isFinite(item.duration)||item.duration<.5||item.duration>30||item.start<0||item.start+item.duration>c.duration+.04)throw Error('推荐时长超出素材，请重新推荐。');return item;});applyPromoTiming(checked,true);P.voiceAutoFit=true;}P.clips.forEach((c,i)=>c.speech=String(lines?.[i]?.text||plan?.[i]?.speech||''));if(P.voice&&P.voiceReview)P.voiceReview.required=true;naturalVoice.setText(text);drawShots();refreshVoiceReview();}});
function scriptSources(){
  const selected=P.clips.some(clip=>clip.locked);
  return {sources:P.clips.map(c=>({url:c.savedUrl||c.url,start:c.start,duration:c.use,category:c.category||'other'})),
    merchant:$('promoMerchant').value.trim(),facts:$('promoFacts').value.trim(),
    scope:selected?'selected':'full',target_seconds:selected?0:Number($('promoScriptSeconds').value)||0,strategy:P.strategy||'visit',...(P.creative?{creative_template:P.creative,...(P.creativeRoles?.length?{creative_roles:P.creativeRoles}:{})}:{})};
}
function applyPromoTiming(plan, recommendation=false){
  const changesLocked=plan.findIndex((item,i)=>P.clips[i].locked&&(Math.abs(P.clips[i].start-item.start)>.001||Math.abs(P.clips[i].use-item.duration)>.016));
  if(changesLocked>=0)throw Error('第 '+(changesLocked+1)+' 镜已锁定，'+(recommendation?'推荐稿采用了不同的时段，请按当前画面重新推荐。':'当前旁白需要改变它的时段，请解锁后再采用旁白。'));
  plan.forEach((item,i)=>{if(!P.clips[i].locked){P.clips[i].start=item.start;P.clips[i].use=item.duration;}});
  dirtyPromo();drawShots();
}
const routeSteps={keep:[3,1,4,5,6],photo:[0,3,1,4,5,6]};
async function captionTimingKey(){
  if(!usingNarration() || !window.crypto?.subtle) return '';
  const assetHash=url=>String(url||'').match(/\/assets\/([a-f0-9]{64})\.[a-z0-9]+$/i)?.[1];
  const audio=assetHash(P.voice?.savedUrl);
  const cuts=P.clips.map(c=>[assetHash(c.savedUrl),Number(c.start),Number(c.use)]);
  if(!audio || !cuts.length || cuts.some(c=>!c[0])) return '';
  const bytes=new TextEncoder().encode(JSON.stringify([audio,cuts]));
  const digest=await crypto.subtle.digest('SHA-256',bytes);
  return [...new Uint8Array(digest)].map(n=>n.toString(16).padStart(2,'0')).join('');
}
const promoCaptions=window.FangxinPromoCaptions.create({timingKey:captionTimingKey,packaging:()=>window.FangxinPromoStudio?.packaging()||{},persist:async()=>{promoDirty=true;await savePromo(true);},changed:()=>{promoEditVersion++;promoDirty=true;promoResult();},progress:text=>{if(P.step===2)$('promoJobStatus').textContent=text;}});
function scoreSnapshot(){
  const guidance=new Map((P.referenceGuidance||[]).map(row=>[row.key,row]));
  let seconds=0;
  const shots=P.clips.map((clip,index)=>{
    const row=guidance.get(clip.key), start=seconds, duration=Number(clip.use)||0;
    seconds+=duration;
    return {timeline_start:+start.toFixed(3),duration,source_start:Number(clip.start)||0,
      name:clip.name||'',category:clip.category||'other',scene:clip.scene||[row?.role,row?.suggestion].filter(Boolean).join(' '),
      title:P.creativeRoles?.[index]||'',narration:clip.speech||'',caption:clip.caption||''};
  });
  const narration=P.quickMixAudioMode==='music'?'':$('naturalVoiceText').value.trim();
  const cues=promoCaptions.getState().cues;
  const clean=text=>String(text||'').replace(/[^\p{L}\p{N}]/gu,'');
  const matchesText=narration && clean(cues.map(cue=>cue.text).join(''))===clean(narration);
  return {duration:+seconds.toFixed(3),shots,narration:usingNarration()&&cues.length&&matchesText?cues:narration};
}
const smartMusic=window.FangxinSmartMusic.create({
  snapshot:scoreSnapshot, isLocked:()=>promoBusy||savingPromo,
  onChange(){
    if(!smartMusic.active())applyTemplateMusic(selectedPromoPreset());
    dirtyPromo();updatePlan();
  },
  onPlan(){promoEditVersion++;promoDirty=true;updatePlan();}
});
function singleMusicChoice(){
  const saved=P.base.values||{};
  // Existing single-track projects predate the choice flag. Keep their song or silence.
  if(P.music)return 'manual';
  if(P.musicChoice||saved.promoMusicChoice)return P.musicChoice||saved.promoMusicChoice;
  return saved.promoMusicPreset||saved.promoMusicMode==='single'||
    (!saved.promoMusicMode&&'promoMusicPreset' in saved)?'manual':'template';
}
function applyTemplateMusic(preset){
  const owner=P, track=preset?.music;
  const eligible=()=>P===owner&&P.creative===preset?.id&&!smartMusic.active()&&
    singleMusicChoice()==='template'&&P.musicPreset!==track;
  if(!track||!eligible())return;
  const picker=$('promoMusicPreset');
  const available=()=>Array.from(picker.options).some(o=>o.value===track&&!o.disabled);
  function select(){
    P.musicPreset=track;
    promoMusic.restore(track);
  }
  if(available())return select();
  // A fast template click can precede the account-specific catalogue response.
  window.FangxinMusicPicker.catalog().then(()=>{
    if(eligible()&&available()&&!promoBusy){
      select();dirtyPromo();updatePlan();
    }
  }).catch(()=>{}); // The picker reports loading failures and offers a retry.
}
const stepNames={0:'写口播台词',1:'设置标题',2:'准备声音',3:'上传人物素材',4:'字幕与包装',5:'制作封面',6:'预览与下载'};
function toast(message){clearTimeout(toastTimer);$('toast').textContent=message;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,6500);}
async function api(path,payload){const res=await fetch(path,payload===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const data=await res.json();if(!res.ok||!data.ok)throw Error(data.message||'操作失败，请检查后重试。');return data;}
async function safe(fn){try{return await fn();}catch(e){toast(e.message);return false;}}
function focus(id,message){toast(message);const el=$(id);el.scrollIntoView({behavior:'smooth',block:'center'});el.classList.add('focus-error');el.focus();setTimeout(()=>el.classList.remove('focus-error'),2200);return false;}
function dialog(id){$(id).showModal();}
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close();}}));
function hasWork(){return active==='talk'?core.isDirty():active==='promo'?promoDirty:false;}
function canLeave(){if(core.isBusy()||promoBusy||savingPromo||copyingPromo){toast('制作任务正在处理，完成后再切换作品。');return false;}const changed=hasWork();if(changed&&!confirm('当前作品还有未保存的修改。要放弃这些修改并离开吗？'))return false;if(changed&&active==='talk')core.forgetDirty();return true;}
function view(kind){if(active==='talk'&&kind!=='talk'){$('talkWorkspace').querySelectorAll('video,audio').forEach(p=>p.pause());window.TalkScore?.show(false);closeTalkSteps();}if(active==='promo'&&kind!=='promo'){naturalVoice.leavePromo();promoRecorder.reset();pausePromoVideos();}active=kind;if(kind==='promo')naturalVoice.enterPromo();$('homeView').hidden=kind!=='home';$('talkProjectBar').hidden=kind!=='talk';$('talkWorkspace').hidden=kind!=='talk';$('promoView').hidden=kind!=='promo';$('homeButton').classList.toggle('active',kind==='home');if(kind==='home')$('homeButton').setAttribute('aria-current','page');else $('homeButton').removeAttribute('aria-current');document.title=(kind==='home'?'商家视频工作台':kind==='talk'?'人物口播创作':'门店宣传片创作')+' · 朝明AI';if(kind==='promo')window.FangxinShopFlow?.enter();window.scrollTo({top:0});}
function home(){if(!canLeave())return;view('home');safe(loadProjects);}
$('homeButton').onclick=home;$('brandHome').onclick=e=>{e.preventDefault();home();};$('talkBackHome').onclick=home;$('promoBackHome').onclick=home;
let talkMerchant = null;
async function startTalk() {
  if(core.isBusy()||promoBusy||savingPromo){toast('请等当前制作任务完成后再新建口播。');return;}
  talkMerchant = null;
  const merchant = await window.FangxinTalkMerchant.choose();
  if(!merchant)return;
  talkMerchant = merchant;
  $('talkMerchantSelected').textContent = '本次商家 · ' + merchant.name;
  document.querySelector('[data-route-start="photo"]').click();
}
$('startTalk').onclick=()=>safe(startTalk);
$('talkMerchantChange').onclick=()=>{$('talkModeDialog').close();safe(startTalk);};
$('settingsButton').onclick=()=>{$('serviceSummary').textContent=$('capabilities').textContent;dialog('settingsDialog');};$('howButton').onclick=()=>dialog('howDialog');
const navTools=$('studioNavTools');
const toolsSummary=navTools.querySelector('summary');
let toolDialogId='';
navTools.addEventListener('click', event=>{
  const trigger=event.target.closest('button');
  if(!trigger)return;
  toolDialogId=trigger.id==='settingsButton'?'settingsDialog':'avatarLibrary';
  navTools.open=false;
});
document.addEventListener('click',event=>{if(navTools.open&&!navTools.contains(event.target))navTools.open=false;});
navTools.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&navTools.open){event.preventDefault();navTools.open=false;toolsSummary.focus();}
});
document.addEventListener('close',event=>{
  if(toolDialogId&&event.target.id===toolDialogId){toolDialogId='';toolsSummary.focus({preventScroll:true});}
},true);
let showingTrash=false, trashedProjects=[], libraryLoad=0, workChanging=false, workToDelete=null;
function workDetails(project,trashed){
  const kind={promo:'门店宣传片',talk:'人物口播'}[project.workflow]||'';
  const when=new Date((trashed?project.deleted_at:project.updated_at)*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
  return [kind,project.merchant&&project.merchant!==project.name?project.merchant:'',(trashed?'已删除 ':'上次保存 ')+when].filter(Boolean).join(' · ');
}
function tile(project,trashed=false){
  const button=document.createElement(trashed?'div':'button');
  if(!trashed)button.type='button';
  button.className='project-tile';button.dataset.workId=project.id;
  const icon=document.createElement('i'), text=document.createElement('span'), name=document.createElement('b');
  const meta=document.createElement('small'), arrow=document.createElement('em');
  icon.textContent='▶';
  icon.setAttribute('aria-hidden','true');
  name.textContent=project.name;
  meta.textContent=workDetails(project,trashed);
  arrow.textContent='→';arrow.setAttribute('aria-hidden','true');
  text.append(name,meta);button.append(icon,text);
  if(!trashed){
    button.append(arrow);
    button.onclick=()=>safe(()=>openProject(project.id));
  }
  return button;
}
function drawProjects(){const recent=$('recentProjects');recent.replaceChildren();$('recentCount').textContent=projects.length?'('+projects.length+')':'';if(!projects.length){const empty=document.createElement('p');empty.className='empty-projects';empty.textContent='还没有保存的作品。选择上面的制作方式，开始你的第一条视频。';recent.append(empty);}else projects.slice(0,4).forEach(p=>recent.append(tile(p)));drawLibrary();window.dispatchEvent(new Event('studio:list'));}
function workAction(project, action, title){
  const button=document.createElement('button');
  button.type='button';
  button.className='work-'+action;
  button.setAttribute('aria-label',title+'「'+project.name+'」');
  button.disabled=workChanging;
  if(action!=='restore'){
    const icon=document.createElement('i');
    icon.className='work-bin';
    icon.setAttribute('aria-hidden','true');
    button.append(icon);
  }
  button.append(title);
  button.onclick=()=>action==='restore'?changeWork(project,action):confirmWorkRemoval(project,action);
  return button;
}
function drawLibrary(){
  const list=$('worksList'),query=$('projectSearch').value.trim().toLocaleLowerCase();
  const source=showingTrash?trashedProjects:projects;
  const rows=source.filter(project=>[project.name,project.merchant].some(value=>String(value||'').toLocaleLowerCase().includes(query)));
  $('showActiveWorks').setAttribute('aria-pressed',String(!showingTrash));
  $('showTrashedWorks').setAttribute('aria-pressed',String(showingTrash));
  list.replaceChildren();
  if(!rows.length){
    const empty=document.createElement('p');empty.className='empty-projects';
    empty.textContent=query?'没有找到匹配的作品，试试门店名或更短的关键词。':showingTrash?'回收站是空的。':'保存第一份作品后，就能在这里找到它。';
    list.append(empty);return;
  }
  for(const project of rows){
    const row=document.createElement('div');
    row.className='work-item';
    row.dataset.workId=project.id;
    row.append(tile(project,showingTrash));
    if(showingTrash){
      const actions=document.createElement('div');
      actions.className='work-trash-actions';
      if(!project.purge_started)actions.append(workAction(project,'restore','恢复作品'));
      actions.append(workAction(project,'purge',project.purge_started?'继续永久删除':'永久删除'));
      row.append(actions);
    }else row.append(workAction(project,'delete','删除作品'));
    list.append(row);
  }
}
async function loadProjects(){const data=await api('/api/projects');projects=data.projects;drawProjects();}
async function loadWorkList(trash){
  const ticket=++libraryLoad;
  const data=await api(trash?'/api/projects/trash':'/api/projects');
  if(ticket!==libraryLoad)return;
  showingTrash=trash;
  if(trash){trashedProjects=data.projects;drawLibrary();}
  else{projects=data.projects;drawProjects();}
}
function workBusy(id){
  return (P.id===id && (promoBusy||savingPromo||naturalVoice.isBusy()||promoScript.isBusy()||promoRecorder.isBusy())) ||
    (core.currentProject()===id && (core.isBusy()||core.isSaving()));
}
function confirmWorkRemoval(project,action){
  if(workChanging)return;
  if(workBusy(project.id)){
    $('worksFeedback').textContent='这份作品正在处理，请等本次操作完成后再删除。';
    return;
  }
  workToDelete={project,action};
  const permanent=action==='purge';
  $('workDeleteTitle').textContent=permanent?'永久删除这部作品？':'把这份作品移到回收站？';
  $('confirmWorkDelete').textContent=permanent?'确认永久删除':'确认删除';
  $('workDeleteName').textContent=project.name;
  $('workDeleteMeta').textContent=workDetails(project,permanent);
  const unsaved=(active==='promo'&&P.id===project.id&&promoDirty) ||
    (active==='talk'&&core.currentProject()===project.id&&core.isDirty());
  $('workDeleteNote').textContent=permanent
    ?'这部作品的草稿和历史版本将无法恢复。已导出的成片和素材库里的原件会保留。'
    :(unsaved?'当前编辑有未保存的修改，删除后只能恢复已保存的版本。':'')+'之后可在「我的作品 → 回收站」恢复。';
  dialog('workDeleteDialog');
  $('cancelWorkDelete').focus();
}
function releaseDeletedWork(id){
  const promo=P.id===id, talk=core.currentProject()===id;
  if((active==='promo'&&promo)||(active==='talk'&&talk))view('home');
  if(promo)resetPromo();
  if(talk){core.forgetDirty();core.reset('photo');}
  const url=new URL(location.href);
  if(url.searchParams.get('project')===id){
    url.searchParams.delete('project');url.searchParams.delete('view');
    history.replaceState(history.state,'',url);
  }
}
async function changeWork(project,action){
  if(workChanging||!project)return;
  const restore=action==='restore';
  const feedback=$('worksFeedback');
  if(!restore&&workBusy(project.id)){
    $('workDeleteDialog').close();
    feedback.textContent='这份作品正在处理，请完成后再删除。';
    return;
  }
  workChanging=true;
  const confirm=$('confirmWorkDelete');
  confirm.disabled=true;
  $('cancelWorkDelete').disabled=true;
  confirm.textContent='正在删除…';
  $('worksList').setAttribute('aria-busy','true');
  const oldIndex=[...$('worksList').children].findIndex(row=>row.dataset.workId===project.id);
  if(restore){
    const button=$('worksList').children[oldIndex]?.querySelector('.work-restore');
    if(button){button.disabled=true;button.textContent='正在恢复…';}
  }
  let message;
  try{
    ++libraryLoad;
    const payload={id:project.id,revision:project.revision};
    if(action==='purge')payload.confirmed=true;
    const result=await api('/api/projects/'+action,payload);
    if(restore){
      trashedProjects=trashedProjects.filter(p=>p.id!==project.id);
      projects=[...projects.filter(p=>p.id!==project.id),{...project,revision:result.revision}].sort((a,b)=>b.updated_at-a.updated_at);
    }else{
      if(action==='purge')trashedProjects=trashedProjects.filter(p=>p.id!==project.id);
      projects=projects.filter(p=>p.id!==project.id);
      releaseDeletedWork(project.id);
    }
    message='「'+project.name+'」'+({restore:'已恢复。',delete:'已移到回收站。',purge:'已永久删除。'}[action]);
  }catch(error){
    message=error.message;
    try{await loadWorkList(showingTrash);}catch{/* Keep the current list available for retry. */}
  }finally{
    workChanging=false;
    confirm.disabled=false;
    confirm.textContent='确认删除';
    $('cancelWorkDelete').disabled=false;
    if($('workDeleteDialog').open)$('workDeleteDialog').close();
    $('worksList').removeAttribute('aria-busy');
    drawProjects();
    feedback.textContent=message;
    const rows=$('worksList').querySelectorAll('.work-item');
    const next=rows[Math.min(oldIndex,rows.length-1)]?.querySelector('.work-delete,.work-restore,.work-purge');
    if($('worksDialog').open)(next||$('projectSearch')).focus({preventScroll:true});
  }
}
for(const [id,trash] of [['showActiveWorks',false],['showTrashedWorks',true]]){
  $(id).onclick=async()=>{
    if(workChanging)return;
    $('worksFeedback').textContent='';
    try{await loadWorkList(trash);}catch(error){$('worksFeedback').textContent=error.message;}
  };
}
$('cancelWorkDelete').onclick=()=>$('workDeleteDialog').close();
$('confirmWorkDelete').onclick=()=>{
  if(workToDelete)changeWork(workToDelete.project,workToDelete.action);
};
$('workDeleteDialog').addEventListener('close',()=>{workToDelete=null;});
$('workDeleteDialog').addEventListener('cancel',event=>{if(workChanging)event.preventDefault();});
$('workDeleteDialog').addEventListener('click',event=>{if(workChanging&&event.target===$('workDeleteDialog'))event.stopImmediatePropagation();},true);
$('projectSearch').oninput=drawLibrary;
$('worksDialog').addEventListener('keydown',event=>{
  if(event.key==='Escape'&&!event.isComposing&&event.keyCode!==229){
    event.preventDefault();
    $('worksDialog').close();
  }
});
async function library(){$('worksFeedback').textContent='';await loadWorkList(false);if(!$('worksDialog').open)dialog('worksDialog');}
$('worksButton').onclick=()=>safe(library);$('allWorks').onclick=()=>safe(library);
window.addEventListener('creator:projects',e=>{projects=e.detail;drawProjects();});
async function openProject(id){if(!canLeave())return;const from=P,ticket=promoLoad;const data=await api('/api/projects/'+id),project=data.project;if(window.CustomerStudio&&(project?.legacy||project?.state?.creator?.route==="lipsync"||project?.state?.promoMode==='speaker')){window.CustomerStudio.history(id);return;}if(project?.state?.creator?.route==="lipsync"){window.location.assign("http://127.0.0.1:8827/?project="+encodeURIComponent(id));return;}if(promoBusy||savingPromo||P!==from||ticket!==promoLoad)return;if(!project.state.creator&&project.state.workflow==='promo'&&project.state.promoMode==='speaker'){toast('这份作品使用口播＋实拍组合，将打开对应的完整编辑器。');window.location.assign('/classic?project='+encodeURIComponent(id)+'#promoTitle');return;}const isPromo=project.state.creator?.draft_version==='promo-ui-v1'||(!project.state.creator&&project.state.workflow==='promo');if(isPromo){loadPromo(project);view('promo');promoStep(P.step);if(P.job)pollPromo(P.job);}else{
  // Only expose the editor after the draft identity, values and media have been restored.
  if(!await core.open(id))throw Error('未能打开作品，请重新选择。');
  view('talk');talkUI();window.TalkStudio?.opened();
 }
 if($('worksDialog').open)$('worksDialog').close();
 return true;
}
document.querySelectorAll('[data-route-start]').forEach(b=>b.onclick=()=>{
  if(!talkMerchant){$('talkModeDialog').close();safe(startTalk);return;}
  if(!canLeave()||!core.reset(b.dataset.routeStart))return;
  core.useMerchant(talkMerchant);
  $('projectName').value=talkMerchant.name+' · 人物口播';
  talkMerchant=null;
  $('talkModeDialog').close();view('talk');core.show(routeSteps[b.dataset.routeStart][0]);talkUI();window.TalkStudio?.opened();
});
window.addEventListener('fangxin:reference-voice',e=>safe(async()=>{
 if(core.isBusy()||promoBusy){toast('请等当前制作任务完成后再使用人物口播声音。');return;}
 if(active==='promo'&&promoDirty)await savePromo(true);
 if(!canLeave())return;
 if(!core.reset('photo'))return;
 sessionStorage.setItem('fangxin:h3-reference',e.detail.id);
 $('speech').value=e.detail.text||'';
 $('speech').dispatchEvent(new Event('input',{bubbles:true}));
 view('talk');core.show(0);talkUI();window.TalkStudio?.opened();
 toast('已带上'+e.detail.name+'和当前台词。上传照片后使用H3生成。');
}));
const talkStepMenu=$('talkStepMenu'),talkStepToggle=$('talkStepToggle');
let displayedTalkRoute='';
function closeTalkSteps(){
  if(talkStepMenu.matches(':popover-open'))talkStepMenu.hidePopover();
}
talkStepMenu.addEventListener('beforetoggle',event=>{
  talkStepToggle.setAttribute('aria-expanded',String(event.newState==='open'));
});
talkStepMenu.addEventListener('toggle',event=>{
  if(event.newState==='open')$('steps').querySelector('[aria-current="step"]:not([hidden])')?.focus({preventScroll:true});
});
// Inside the embedded photo editor, pointer events belong to the child document.
$('photoFrame').addEventListener('load',()=>{
  $('photoFrame').contentDocument?.addEventListener('pointerdown',closeTalkSteps,{capture:true});
});
function talkUI(){$('serviceSummary').textContent=$('capabilities').textContent;if(active!=='talk')return;const s=core.state(),steps=routeSteps[s.route]||routeSteps.keep,idx=Math.max(0,steps.indexOf(s.step));$('flowName').textContent=s.route==='keep'?'真人口播 · 原声包装':'照片口播 · 原图出片';$('flowProgress').style.width=((idx+1)/steps.length*100)+'%';document.querySelectorAll('[data-step]').forEach(b=>{const step=+b.dataset.step,pos=steps.indexOf(step);b.hidden=pos<0;if(pos>=0){b.style.order=pos;b.querySelector('i').textContent=pos<idx?'✓':String(pos+1).padStart(2,'0');b.querySelector('span').firstChild.textContent=stepNames[step];b.classList.toggle('complete',pos<idx);}});
 if(displayedTalkRoute!==s.route){
   for(const step of steps)$('steps').append(document.querySelector(`[data-step="${step}"]`));
   displayedTalkRoute=s.route;
 }
 $('talkStepName').textContent=stepNames[steps[idx]];
 $('talkStepPosition').textContent=`${idx+1} / ${steps.length}`;
 $('previous').disabled=idx===0||core.isBusy();$('next').hidden=s.step===6;$('next').disabled=core.isBusy();$('stepCount').textContent=`${idx+1} / ${steps.length}`;
 let next=steps[idx+1];$('next').textContent=s.step===5?'跳过封面，去下载 →':'下一步：'+(stepNames[next]||'继续')+' →';if(s.step===3&&!s.effective_video)$('next').textContent=s.route==='keep'?'采用视频，设置标题 →':'完成视频后继续 →';if(s.step===4&&!s.rendered)$('next').textContent='先生成当前成片 →';
 syncNarrationNext(s);
 const head=document.querySelector(`[data-panel="${s.step}"] .section-head`);if(head)head.querySelector('small').textContent=`人物口播 · 第 ${idx+1} 步`;
 const sourceHead=document.querySelector('[data-panel="3"] .section-head');sourceHead.querySelector('h1').textContent=s.route==='keep'?'上传已经录好的口播视频。':s.route==='photo'?'用人物照片，制作口播视频。':'用这段真人视频，说新的台词。';sourceHead.querySelector('p').textContent=s.route==='keep'?'客户已经说好的视频，直接保留原声和现场动作。上传后点下方“下一步”。':s.route==='photo'?'上传同一人的 1–4 张原图和一段参考声音。每镜按上半身取景，台词从上一步带入。':'使用前面准备好的旁白处理口型；视频长度要覆盖旁白，需要专用服务。';
 $('openPhoto').hidden=true;
 if(s.step===3&&s.route==='photo')$('openPhoto').onclick();
 window.TalkStudio?.refresh(s);
 const hasCues=s.cues.length>0;$('cueEditor').hidden=!hasCues;$('cueReviewed').parentElement.hidden=!hasCues;$('verifyCues').parentElement.hidden=!hasCues;
 $('serviceSummary').textContent=$('capabilities').textContent;
}
function syncNarrationNext(s){
 if(active!=='talk'||s.step!==2)return;
 const next=$('next'),generate=$('generateVoice');
 if(!s.audio||core.needsNewDelivery()){next.textContent=generate.textContent;next.disabled=generate.disabled;}
 else{next.disabled=core.isBusy();next.textContent='下一步：准备人物素材 →';}
}
window.addEventListener('creator:narration-action',event=>syncNarrationNext(event.detail));
window.addEventListener('creator:refresh',talkUI);
window.addEventListener('creator:error',e=>toast(e.detail));
window.FangxinShowVoice=()=>{if(active!=='talk')throw Error('请先选一个人物，开始新口播。');core.show(2);talkUI();};
$('previous').onclick=()=>{const s=core.state();if(window.TalkStudio)return window.TalkStudio.back(s);const steps=routeSteps[s.route]||routeSteps.keep;core.show(steps[Math.max(0,steps.indexOf(s.step)-1)]);};
async function advance(){const s=core.state(),steps=routeSteps[s.route]||routeSteps.keep;if(core.isBusy())return false;
 if(window.TalkStudio&&s.step!==2)return window.TalkStudio.advance(s);
 if(s.step===0&&!s.speech.trim())return focus('speech','先写一段人物可以直接说出的台词。');
 if(s.step===2&&(!s.audio||core.needsNewDelivery())){$('generateVoice').click();return false;}
 if(s.step===3){if(s.route==='keep'&&!s.effective_video){if(!s.video)return focus('videoUpload','先上传客户录好的口播视频。');if(!await core.adoptSavedOriginal())return false;}else if(!s.effective_video)return focus('adoptPhoto','先完成视频制作，并采用结果后再继续。');}
 if(s.step===4&&!s.rendered)return focus('renderVideo','先按当前字幕设置生成包装成片。');
 const i=steps.indexOf(s.step);core.show(steps[Math.min(i+1,steps.length-1)]);document.querySelector('[data-panel]:not([hidden])')?.scrollIntoView({behavior:'smooth',block:'start'});return true;}
$('next').onclick=()=>safe(advance);
document.querySelectorAll('#steps [data-step]').forEach(button=>button.onclick=()=>{
  const s=core.state(),target=Number(button.dataset.step),steps=routeSteps[s.route]||routeSteps.keep;
  if(window.TalkStudio)return window.TalkStudio.go(target);
  if(target===s.step){closeTalkSteps();return;}
  if(core.isBusy()){toast('当前任务正在处理，请稍后切换步骤。');return;}
  if(steps.indexOf(target)>steps.indexOf(s.step)){
    if(!s.effective_video&&[1,4,5,6].includes(target)){toast('先完成当前素材步骤，再继续后面的制作。');return;}
    if([5,6].includes(target)&&!s.rendered){toast('先在“字幕与包装”生成成片。');return;}
  }
  closeTalkSteps();
  core.show(target);
  const heading=document.querySelector(`[data-panel="${target}"] .section-head h1`);
  heading.tabIndex=-1;
  heading.focus({preventScroll:true});
  heading.scrollIntoView({block:'start'});
});
// Customer-facing labels and optional controls; IDs and existing actions stay intact.
$('recognize').textContent='自动生成人声字幕';$('adoptPhoto').textContent='使用刚生成的视频';$('saveStatus').textContent='离开前保存作品，下次可以继续。';
// Three-step promo editor, backed by the existing /api/promo/compose and project APIs.
function revokePromo(){pausePromoVideos();for(const u of P.urls)URL.revokeObjectURL(u);P.urls=[];}
function restorePromoVolume(savedPercent){
  const select=$('promoVolume');
  select.querySelector('[data-saved-volume]')?.remove();
  const fallback=select.options[0];
  const savedVolume=Number(savedPercent)/100;
  if(!Number.isFinite(savedVolume)||savedVolume<0||savedVolume>0.5){
    select.value=fallback.value;
    return;
  }
  let option=[...select.options].find(item=>Number(item.value)===savedVolume);
  if(!option){
    // Preserve values already stored in drafts and their pending render bindings.
    const savedValue=savedVolume===.14?'.14':String(savedVolume);
    option=new Option('沿用上次音量',savedValue);
    option.dataset.savedVolume='';
    option.disabled=true;
    option.hidden=true;
    select.add(option);
  }
  select.value=option.value;
}
function resetPromo(){for(const details of document.querySelectorAll('.promo-plan details[open]'))details.open=false;promoRecorder.reset();promoCaptions.reset();promoScript.reset();naturalVoice.reset();promoEditVersion++;clearTimeout(promoTimer);revokePromo();P=promoDefaults();smartMusic.restore({},true);promoMusic.restore();promoRecorder.reset();promoDirty=false;promoLoad++;$('promoClipInput').disabled=promoBusy;$('promoClipStorage').value='original';['promoName','promoMerchant','promoFacts','promoClipInput','promoVoiceInput','promoMusicInput'].forEach(id=>$(id).value='');$('promoRatio').value='source';restorePromoVolume();$('promoScriptSeconds').value='0';$('promoVoiceInfo').textContent='';$('promoMusicInfo').textContent='';$('promoVoicePlayer').hidden=true;$('promoMusicPlayer').hidden=true;drawShots();promoResult();window.FangxinPromoStudio?.restore({});refreshVoiceReview();quickMix?.refresh();}
$('startPromo').onclick=()=>{if(!canLeave())return;resetPromo();view('promo');promoStep(0);};
function dirtyPromo(){promoEditVersion++;promoDirty=true;promoScript.sourcesChanged();smartMusic.refresh();P.video='';P.package='';refreshVoiceReview();promoResult();quickMix?.refresh();}
for(const id of ['promoRatio','promoVolume','promoMerchant','promoFacts','promoScriptSeconds'])$(id).addEventListener('input',dirtyPromo);$('promoName').oninput=()=>promoDirty=true;
function localUrl(file){const url=URL.createObjectURL(file);P.urls.push(url);return url;}
function fileMeta(file){return new Promise((resolve,reject)=>{const v=document.createElement('video'),url=URL.createObjectURL(file);v.preload='metadata';v.onloadedmetadata=()=>{URL.revokeObjectURL(url);if(!Number.isFinite(v.duration)||v.duration<=0)return reject(Error('无法读取素材时长'));resolve({duration:v.duration,width:v.videoWidth,height:v.videoHeight});};v.onerror=()=>{URL.revokeObjectURL(url);reject(Error('浏览器无法读取这段素材，请改用标准MP4。'));};v.src=url;});}
$('promoClipInput').onchange=()=>safe(async()=>{
  const input=$('promoClipInput'), files=[...input.files], ticket=promoLoad;
  input.value='';
  if(!files.length||promoBusy||savingPromo)return;

  const mode=$('promoClipStorage').value, errors=[];
  let keptSmaller=0;
  setPromoBusy(true);
  try {
    for(const [index,file] of files.entries()){
      const progress=message=>{if(ticket===promoLoad)$('promoClipInfo').textContent=(index+1)+' / '+files.length+' · '+file.name+' · '+message;};
      try{
        const item=await window.PromoDeviceVideo.upload(file,{mode,progress});
        if(ticket!==promoLoad)return;
        P.clips.push(footageClip(item,file.name));
        if(item.compression_skipped)keptSmaller++;
        P.voiceAutoFit=false;P.changed.add('promoClips');dirtyPromo();
      }catch(error){if(ticket!==promoLoad)return;errors.push(file.name+'：'+error.message);}
    }
  } finally {
    if(ticket===promoLoad){
      setPromoBusy(false);
      $('promoClipInfo').textContent='已选择 '+P.clips.length+' 段实拍。'+(keptSmaller?keptSmaller+' 段原片更小，已保留原片。':'')+errors.join('；');
    }
  }
});
function footageClip(item,filename){
  if(!/^\/uploads\/[a-zA-Z0-9_.-]+\.(mp4|mov|mkv|m4v|webm)$/i.test(item.url||''))throw Error('素材地址无效。');
  const duration=Number(item.duration);
  if(!Number.isFinite(duration)||duration<.5)throw Error('无法读取可用的视频时长。');
  return {name:window.PromoDeviceVideo.storedName(filename,item.ext||item.url.split('.').pop()),
    url:item.url,duration,start:0,use:Math.min(3,Math.floor(duration*10)/10),caption:'',
    category:item.category||'other',libraryId:item.library_id||item.id||''};
}
function clipReferences(clips){
  return JSON.stringify(clips.map(clip=>({source:clip.savedUrl||clip.url,name:clip.name})));
}
for(const [input,key,player,label,field] of [['promoVoiceInput','voice','promoVoicePlayer','promoVoiceInfo','promoVoice'],['promoMusicInput','music','promoMusicPlayer','promoMusicInfo','promoMusic']])$(input).onchange=()=>safe(async()=>{const file=$(input).files[0];if(!file)return;if(file.size>100*1024*1024)throw Error('声音文件过大，请先剪短。');const ticket=promoLoad;const meta=await fileMeta(file);if(ticket!==promoLoad||promoBusy||$(input).files[0]!==file)return;if(key==='voice')naturalVoice.detach();P[key]={file,name:file.name,url:localUrl(file),duration:meta.duration};if(key==='voice'){P.voiceSource='upload';markVoiceReviewed();}P.changed.add(field);dirtyPromo();if(key==='music'){P.musicPreset='';promoMusic.restore('',P.music);}else{$(player).src=P[key].url;$(player).hidden=false;$(label).textContent=file.name+' · '+meta.duration.toFixed(1)+'秒';}updatePlan();});
let transitionPanel;
function pausePromoVideos(){smartMusic.stop();transitionPanel?.stop();window.FangxinShotEditor?.stop();$('promoVoicePlayer').pause();$('promoMusicPlayer').pause();for(const box of [$('promoClipPreviews'),$('promoShots')])for(const video of box.querySelectorAll('video'))video.pause();}
function clearPromoPlayers(box){for(const video of box.querySelectorAll('video')){video.onloadedmetadata=null;video.onerror=null;video.pause();video.removeAttribute('src');video.load();}box.replaceChildren();}
function removePromoClip(clip){if(promoBusy||savingPromo||clip.locked)return;const index=P.clips.indexOf(clip);if(index<0)return;if(P.clips.slice(index+1).some(c=>c.locked)){toast('移除这一镜会改变后面锁定镜头的位置，请先解锁。');return;}P.clips.splice(index,1);P.voiceAutoFit=false;P.changed.add('promoClips');dirtyPromo();drawShots();if(clip.url.startsWith('blob:')&&!P.clips.some(other=>other.url===clip.url)){URL.revokeObjectURL(clip.url);P.urls=P.urls.filter(url=>url!==clip.url);}}
function drawSourceClips(){const box=$('promoClipPreviews');clearPromoPlayers(box);box.hidden=!P.clips.length;P.clips.forEach((clip,index)=>{const card=document.createElement('article');card.className='clip-preview-card';const head=document.createElement('div');head.className='clip-preview-top';const title=document.createElement('b');title.textContent='素材 '+String(index+1).padStart(2,'0');const remove=document.createElement('button');remove.type='button';remove.className='clip-remove';remove.textContent='移除';remove.setAttribute('aria-label','移除素材'+(index+1)+'：'+clip.name);remove.disabled=promoBusy||!!clip.locked;remove.onclick=()=>removePromoClip(clip);head.append(title,remove);const video=document.createElement('video');video.controls=true;video.playsInline=true;video.preload='metadata';video.setAttribute('aria-label','素材'+(index+1)+'：'+clip.name);const name=document.createElement('p');name.className='clip-preview-name';name.textContent=clip.name;name.title=clip.name;const meta=document.createElement('small');meta.textContent=clip.duration?'原片 '+clip.duration.toFixed(1)+' 秒':'正在读取视频…';video.onloadedmetadata=()=>{if(!P.clips.includes(clip))return;if(Number.isFinite(video.duration)&&video.duration>0){clip.duration=video.duration;meta.textContent='原片 '+video.duration.toFixed(1)+' 秒';try{video.currentTime=Math.min((Number(clip.start)||0)+.05,Math.max(0,video.duration-.05));}catch{}updatePlan();}};video.onerror=()=>{meta.textContent='此素材无法播放，请更换标准MP4视频。';};video.src=window.WorkbenchMediaPlayback.previewUrl(clip.savedUrl||clip.url);card.append(head,video,name,meta);box.append(card);});}
function drawTransitions(){
  transitionPanel?.stop();
  const host=$('operatorTransitions');
  transitionPanel=window.FangxinTransitions.mount(host,{
    clips:P.step===1?P.clips:[],disabled:promoBusy,
    onChange(index,id){
      const clip=P.clips[index];
      if(promoBusy||savingPromo||!clip||clip.locked)return false;
      clip.transition=id;
      promoEditVersion++;promoDirty=true;
      P.video='';P.package='';promoResult();
    }
  });
}
function promoMoveOrigin(clip,destination){
  if(promoBusy||savingPromo||P.step!==1||!Number.isInteger(destination)||destination<0||destination>=P.clips.length)return -1;
  const source=P.clips.indexOf(clip);
  if(source<0||source===destination)return -1;
  const first=Math.min(source,destination),last=Math.max(source,destination);
  return P.clips.slice(first,last+1).some(item=>item.locked)?-1:source;
}
function movePromoClip(clip,destination){
  const source=promoMoveOrigin(clip,destination);
  if(source<0)return false;
  P.clips.splice(source,1);
  P.clips.splice(destination,0,clip);
  P.voiceAutoFit=false;
  P.changed.add('promoClips');
  dirtyPromo();
  drawShots();
  return true;
}
shotFocus = window.FangxinShotFocus.create({
  canMove: (clip,destination) => promoMoveOrigin(clip,destination)>=0,
  move: movePromoClip,
  info(index) {
    const draft = naturalVoice.shotDraft(P.clips.map(clip => clip.speech || ''), index);
    return {canEdit: draft.matches && !promoBusy && !savingPromo, showTone: draft.showTone, canTone: draft.canTone && !promoBusy && !savingPromo,
      tone:draft.tone, cues:promoCaptions.previewCues(P.video), voice:P.voice,
      stale:P.voiceReview?.required || (P.voiceReview && P.voiceReview.binding !== voiceContext()) || !!naturalVoice.validate()};
  },
  editLine(index, text) {
    if (promoBusy || savingPromo) return false;
    const lines = P.clips.map(clip => clip.speech || '');
    if (!naturalVoice.editShotText(lines,index,text)) return false;
    P.clips[index].speech = text;
    P.voiceAutoFit = false;
    if (P.voiceReview) P.voiceReview.required = true;
    const card = $('promoShots').children[index];
    if (card) card.querySelector('.shot-speech').textContent = text || '这一镜还没有逐镜台词。';
    refreshVoiceReview();
    return true;
  },
  editTone(index,tone) {
    if (promoBusy || savingPromo) return;
    if (naturalVoice.editShotTone(P.clips.map(clip => clip.speech || ''),index,tone) && P.voiceReview) {
      P.voiceReview.required = true;
      refreshVoiceReview();
    }
  },
  openVoice:() => {if(P.quickMixAudioMode!=='workbench'){P.quickMixAudioMode='workbench';dirtyPromo();}document.querySelector('[data-promo-jump="voice"]').click();},
  report:toast
});
function drawShots(){
  drawTransitions();
  if(P.step===0)drawSourceClips();
  else clearPromoPlayers($('promoClipPreviews'));
  const box=$('promoShots');
  window.FangxinShotEditor.stop();
  clearPromoPlayers(box);
  $('promoClipInfo').textContent=P.clips.length?'已选择 '+P.clips.length+' 段实拍，可在下一步逐镜核对。':'还没有选择实拍视频';
  if(P.step===1)P.clips.forEach((clip,i)=>{const card=window.FangxinShotEditor.card(clip,i,{
    clips:P.clips,voice:P.voice,getVoice:()=>P.voice,update:updatePlan,report:toast,remove:removePromoClip,
    toggle(c){
      if(promoBusy||savingPromo)return;
      c.locked=!c.locked;
      if(c.locked)$('promoScriptSeconds').value='0';
      promoEditVersion++;promoDirty=true;promoScript.sourcesChanged();drawShots();
    },
    edit(c,field,value){
      if(promoBusy||(c.locked&&field!=='caption'))return;
      c[field]=value;
      if(field!=='caption')P.voiceAutoFit=false;
      dirtyPromo();updatePlan();transitionPanel?.refresh();
    },
    move(c,delta){movePromoClip(c,P.clips.indexOf(c)+delta);},
    openPicker:pickShotReplacement
  });
    const duplicate=document.createElement('button');duplicate.type='button';duplicate.textContent='用此素材再截一镜';
    duplicate.disabled=promoBusy||savingPromo;
    duplicate.onclick=()=>{
      if(promoBusy||savingPromo)return;
      const next=Math.min(clip.start+clip.use,Math.max(0,clip.duration-.5));
      const copy={...clip,key:'',start:next,use:Math.min(3,clip.duration-next),speech:'',caption:'',locked:false,transition:'cut'};
      clipKey(copy);P.clips.splice(i+1,0,copy);P.changed.add('promoClips');dirtyPromo();drawShots();
    };
    card.append(duplicate);box.append(card);
  });
  shotFocus.draw(P,P.step===1,box.querySelectorAll('.shot-review video'));
  updatePlan();window.FangxinPromoStudio?.refreshGuide?.();
}
function pickShotReplacement(target){
  if(promoBusy||savingPromo||target.locked)return;
  const project=P,merchant=P.merchantId||'',i=P.clips.indexOf(target);
  const current=()=>P===project&&P.clips[i]===target&&(P.merchantId||'')===merchant&&!target.locked&&!promoBusy&&!savingPromo;
  window.FangxinShotEditor.stop();
  window.FangxinShotEditor.replacementPicker({clips:P.clips,index:i,merchant,guard:current,
    replace:async (source,active,progress)=>{
      if(!active())throw Error('作品已经改变，请重新选片。');
      const src=source.clip;
      let next;
      if(src){
        next={url:src.savedUrl||src.url,name:src.name,duration:src.duration,category:src.category,libraryId:src.libraryId};
      }else if(source.file){
        const item=await window.PromoDeviceVideo.upload(source.file,{mode:source.mode,progress});
        next=footageClip(item,source.file.name);
      }else{
        const used=await api('/api/creator/promo-library/use',{ids:[source.id]});
        const item=used.items?.[0];
        if(!active()||!item||item.merchant_id!==merchant||item.id!==source.id)
          throw Error('门店或素材已经改变，请重新选择。');
        next=footageClip(item,item.name);
      }
      if(!active())throw Error('作品已经改变，请重新选片。');
      if(!Number.isFinite(next.duration)||next.duration<=0){
        const meta=await window.PromoDeviceVideo.metadata(next.url);
        if(!active())throw Error('作品已经改变，请重新选片。');
        next.duration=meta.duration;
      }
      if(!Number.isFinite(target.use)||target.use<.5||target.use>30)throw Error('先把这一镜使用时长设为 0.5～30 秒再换片。');
      if(next.duration+.015<target.use)throw Error('这段只有 '+next.duration.toFixed(1)+' 秒，当前镜头需要 '+target.use.toFixed(1)+' 秒。请选更长的素材，或先缩短这一镜。');
      const replacement={...next,scene:'',
        start:0,use:target.use,caption:target.caption,speech:target.speech||'',transition:target.transition,locked:false};
      P.clips[i]=replacement;P.changed.add('promoClips');P.voiceAutoFit=false;
      if(P.voice&&P.voiceReview)P.voiceReview.required=true;
      dirtyPromo();drawShots();
      if(target.url.startsWith('blob:')){URL.revokeObjectURL(target.url);P.urls=P.urls.filter(u=>u!==target.url);}
      toast('已换第 '+(i+1)+' 镜，台词和时长已保留。');
    }});
}
function updatePlan(){
  smartMusic.refresh();
  shotFocus.refresh();
  operatorCreative?.refresh();
  quickMix?.refresh();
  const available=P.clips.reduce((n,c)=>n+Math.min(30,Number(c.duration)||0),0);
  const total=P.clips.reduce((n,c)=>n+(Number(c.use)||0),0);
  const selected=P.clips.some(c=>c.locked),seconds=$('promoScriptSeconds');
  $('promoOverviewRuntime').firstChild.nodeValue=total.toFixed(1)+' ';
  $('promoOverviewCount').textContent=P.clips.length+' 镜';
  $('promoOverviewVoice').textContent=P.voice?.name||'未选择';
  const musicChoice=$('promoMusicPreset').selectedOptions[0];
  $('promoOverviewMusic').textContent=smartMusic.active()?smartMusic.summary():P.musicPreset?(musicChoice?.value===P.musicPreset?musicChoice.textContent.split(' · ')[0]:'已选配乐'):(P.music?.name||'未选择');
  const track=$('promoOverviewTrack');
  track.replaceChildren(...P.clips.map(clip=>{
    const segment=document.createElement('i');
    segment.style.flexGrow=String(Math.max(.01,Number(clip.use)||0));
    return segment;
  }));
  seconds.options[0].textContent=selected?'按已选时段 · 约'+total.toFixed(1)+'秒':available?'按完整素材 · 约'+available.toFixed(1)+'秒':'按完整素材匹配 · 推荐';
  seconds.disabled=promoBusy||selected;
}
function validSources(){if(!smartMusic.active()&&promoMusic.isMissing()){promoStep(0);return focus('promoMusicPreset','原配乐已移除。请重新选一首，或选择不加背景音乐。');}const narration=usingNarration();refreshVoiceReview();if(narration&&P.voiceReview&&(P.voiceReview.required||P.voiceReview.binding!==voiceContext())){promoStep(0);return focus('promoVoiceReuse','请先试听并确认原旁白仍适用，或采用新的旁白。');}if(P.quickMixAudioMode==='workbench'){const voiceError=naturalVoice.validate();if(voiceError){promoStep(0);return focus('naturalVoiceGenerate',voiceError);}}if(!P.clips.length){promoStep(0);return focus('promoClipInput','先上传至少一段门店或商品实拍。');}if(!narration&&!smartMusic.active()&&!P.music&&!P.musicPreset){promoStep(0);return focus('promoMusicPreset','请添加旁白，或在背景音乐中选择一首。');}return true;}
function validPlan(){const total=P.clips.reduce((n,c)=>n+Number(c.use),0);if(!validSources())return false;for(const [i,c] of P.clips.entries()){if(!Number.isFinite(c.start)||!Number.isFinite(c.use)||c.start<0||c.use<.5||c.use>30||c.duration&&c.start+c.use>c.duration+.03){toast(`画面${i+1}的起点或时长不正确，请对照原视频调整。`);return false;}}if(!Number.isFinite(total)||total<4||total>180){toast('整条宣传片需要4～180秒，请调整画面使用时长。');return false;}if(usingNarration()&&P.voice?.duration&&P.voice.duration>total+.35){toast('旁白长于当前画面，不能截断台词。请按旁白时长加长画面，或缩短台词。');return false;}if(usingNarration()&&P.voice?.duration&&P.voice.duration+.25<total){toast('旁白短于画面。请缩短画面时长，或换更长的完整旁白。');return false;}return true;}
function promoStep(step){
  const changed=P.step!==step;
  if(step!==0)promoRecorder.reset();
  pausePromoVideos();
  P.step=step;
  $('promoView').dataset.promoStage=step;
  const titleSlot=$(step===1?'studioTitleFieldsSlot':'quickMixTitleEditor');
  const titleFields=$('promoTitleFields');
  if(titleSlot&&titleFields.parentElement!==titleSlot)titleSlot.append(titleFields);
  document.querySelector('.promo-shortcuts').hidden=step!==0;
  document.querySelectorAll('[data-promo-panel]').forEach(p=>p.hidden=+p.dataset.promoPanel!==step);
  if(changed){drawShots();promoResult();}
  document.querySelectorAll('[data-promo-step]').forEach(b=>{
    const here=+b.dataset.promoStep===step;
    b.classList.toggle('on',here);
    if(here)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');
  });
  $('promoResume').hidden=!P.job;
  window.scrollTo({top:0});
}
$('promoToPlan').onclick=()=>{if(P.clips.length)promoStep(1);else focus('promoClipInput','先上传至少一段门店或商品实拍。');};
$('promoBackPlan').onclick=()=>{if(promoBusy){toast('正在合成，请完成后再修改。');return;}promoStep(1);};
document.querySelectorAll('[data-promo-step]').forEach(b=>b.onclick=()=>{
  const n=+b.dataset.promoStep;
  if(promoBusy&&n!==2)return toast('正在合成，请稍后再改素材。');
  if(n===P.step){
    window.scrollTo({top:0});
    return toast('当前步骤为「'+['快速混剪','精细调整','预览与下载'][n]+'」。');
  }
  if(n===1&&!P.clips.length)return focus('promoClipInput','先上传至少一段门店或商品实拍。');
  if(n===2&&!P.video&&!P.job)return toast('请在“安排画面”点击“合成视频”。');
  promoStep(n);
});
async function asFile(item){if(item.file)return item.file;if(!/^\/api\/projects\/[a-f0-9]{32}\/assets\/[a-f0-9]{64}\.[a-z0-9]+$/.test(item.url||''))throw Error('已保存素材路径无效，请重新上传。');const res=await fetch(item.url);if(!res.ok)throw Error('保存的素材找不到，请重新上传。');return new File([await res.blob()],item.name);}
const promoJumps={
  title:{step:0,section:'quickMixTitleEditor'},
  voice:{step:0,section:'naturalVoicePanel'},
  music:{step:0,section:'promoMusicArea'},
  captions:{step:1,section:'promoPackaging'},
};
for(const button of document.querySelectorAll('[data-promo-jump]')){
  button.addEventListener('click',()=>{
    if(promoBusy||savingPromo){toast('当前作品正在处理，请稍后切换。');return;}
    const {step,section}=promoJumps[button.dataset.promoJump];
    if(step===1&&!P.clips.length){
      if(P.step!==0)promoStep(0);
      focus('promoClipInput','先上传至少一段实拍，再设置标题与字幕。');
      return;
    }
    if(P.step!==step)promoStep(step);
    if(section==='promoPackaging')$('promoPackagingOptions').open=true;
    const target=$(section==='naturalVoicePanel'&&P.quickMixAudioMode==='upload'?'promoVoiceUploadCard':section);
    if(target instanceof HTMLDetailsElement)target.open=true;
    if(section==='quickMixTitleEditor')$('studioTitle').focus({preventScroll:true});
    else {
      target.tabIndex=-1;
      target.focus({preventScroll:true});
    }
    target.scrollIntoView({block:'start'});
  });
}
function incomingTransition(clip,index){
  return index>0?window.FangxinTransitions.normalize(clip.transition):'cut';
}
function transitionField(clip,index){
  const transition=incomingTransition(clip,index);
  return transition==='cut'?{}:{transition};
}
function promoBinding(){return JSON.stringify({clips:P.clips.map((c,i)=>[c.savedUrl||c.url,c.start,c.use,c.caption,...Object.values(transitionField(c,i))]),voice:usingNarration()?(P.voice?.savedUrl||P.voice?.url||''):'',music:smartMusic.active()?smartMusic.renderPlan():P.musicPreset||P.music?.savedUrl||P.music?.url||'',ratio:$('promoRatio').value,volume:$('promoVolume').value,merchant:$('promoMerchant').value,facts:$('promoFacts').value,packaging:window.FangxinPromoStudio?.packaging()||{}});}
function promoState(){const values={...(P.base.values||{}),projectName:$('promoName').value.trim()||'门店宣传片',merchantName:$('promoMerchant').value.trim(),merchantFacts:$('promoFacts').value.trim(),promoRatio:$('promoRatio').value,promoMusicPreset:P.musicPreset||'',...smartMusic.state(),promoMusicChoice:singleMusicChoice(),promoMusicVolume:String(Number($('promoVolume').value)*100)};return {...P.base,workflow:'promo',promoMode:'footage',values,shots:P.clips.map((c,i)=>({source_start:String(c.start),duration:String(c.use),insert_at:'',caption:c.caption,...transitionField(c,i)})),results:{...(P.base.results||{}),promoVideo:P.video,promoDownload:P.video,promoPackage:P.package},creator:{...naturalVoice.getState(),...promoScript.getState(),script_seconds:Number($('promoScriptSeconds').value)||0,script_fit_timing:P.voiceAutoFit,promo_merchant_id:P.merchantId||'',promo_strategy:P.strategy||'visit',quickmix_goal:P.quickMixGoal||'visit',quickmix_audio_mode:P.quickMixAudioMode||'workbench',promo_voice_source:P.voiceSource||'',promo_reference_summary:P.referenceSummary||'',promo_reference_guidance:JSON.stringify(P.referenceGuidance||[]),creative_template:P.creative||'',promo_angle:P.angle||'',promo_template_fields:P.templateInputs,creative_roles:P.creativeRoles||[],promo_library_ids:JSON.stringify(P.clips.map(c=>c.libraryId||'')),promo_categories:JSON.stringify(P.clips.map(c=>c.category||'other')),promo_speech:JSON.stringify(P.clips.map(c=>({key:clipKey(c),text:c.speech||'',locked:!!c.locked,...(c.scene?{scene:c.scene}:{})}))),promo_voice_review:JSON.stringify(P.voiceReview||null),...(window.FangxinPromoStudio?.getState()||{}),draft_version:'promo-ui-v1',step:P.step,job_id:P.job,job_action:'promo',job_binding:P.binding,rendered:P.video,...promoCaptions.getState()}};}
async function savePromo(silent=false){
 if(savingPromo)throw Error('作品正在保存，请稍候。');
 const guard=projectGuard(),target=P,saveVersion=promoEditVersion,clips=[...P.clips],media={sample:P.sample,voice:P.voice,music:P.music},changed=new Set(P.changed),fd=new FormData();
 fd.set('state',JSON.stringify(promoState()));fd.set('project_id',P.id);fd.set('revision',String(P.revision));fd.set('media_fields',JSON.stringify([...changed]));savingPromo=true;
 try{
  if(changed.has('promoClips'))fd.set('promo_clip_refs',clipReferences(clips));
  for(const[key,field]of [['sample','voice'],['voice','promoVoice'],['music','promoMusic']])if(changed.has(field)&&media[key]){const file=await asFile(media[key]);guard();fd.set(field+'_0',file);}
  const res=await fetch('/api/projects/save',{method:'POST',body:fd});guard();const saved=await res.json();guard();if(!res.ok||!saved.ok)throw Error(saved.message||'保存失败');
  target.id=saved.id;target.revision=saved.revision;
  const {project}=await api('/api/projects/'+saved.id);guard();target.base=project.state;
  for(const[i,c]of clips.entries()){const asset=project.media.promoClips?.[i];if(asset&&target.clips.includes(c))c.savedUrl=asset.url;}
  for(const[key,field]of [['voice','promoVoice'],['music','promoMusic']])if(target[key]===media[key]&&media[key]&&project.media[field]?.[0])media[key].savedUrl=project.media[field][0].url;
  if(saveVersion===promoEditVersion){
    target.changed.clear();promoDirty=false;
    if(target.sample?.file&&project.media.voice?.[0]){
      Object.assign(target.sample,project.media.voice[0]);
      delete target.sample.file;
      promoRecorder.refresh();
    }
  }
  await loadProjects();guard();if(!silent)toast(promoDirty?'已保存本次提交；新修改请再保存一次。':'作品已保存，下次从“我的作品”继续。');
 }finally{savingPromo=false;smartMusic.setLocked();shotFocus.refresh();templateScript?.refresh();operatorCreative?.refresh();}
}
$('promoSave').onclick=()=>safe(()=>savePromo());
// Navigation and duplicate drafts use the producer's native save/open paths.
let copyingPromo=false;
function studioPromoBusy(){
  return copyingPromo||promoBusy||savingPromo||!!libraryOperation||promoRecorder.isBusy()||templateScript?.isPending()||
    promoScript.isBusy()||naturalVoice.isBusy()||promoCaptions.isBusy()||
    (active==='promo'&&!!window.FangxinShopFlow?.status().busy);
}
function studioPromoState(){
  const flow=window.FangxinShopFlow?.status();
  return {active,id:P.id,revision:P.revision,name:$('promoName').value,merchantId:flow?.merchantId||P.merchantId||'',
    busy:studioPromoBusy(),dirty:promoDirty,job:P.job,video:P.video,step:P.step,stage:flow?.stage||'',
    version:promoEditVersion,clips:P.clips.length,duration:P.clips.reduce((sum,c)=>sum+(Number(c.use)||0),0)};
}
async function copyPromoDraft(source,state,changed=new Set(),attachments=[]) {
  const fd=new FormData();
  if(source.id){
    fd.set('promo_source_project',source.id);
    fd.set('promo_source_revision',String(source.revision));
  }
  for(const [name,file] of attachments)fd.set(name,file);
  fd.set('state',JSON.stringify(state));
  fd.set('media_fields',JSON.stringify([...changed]));
  const res=await fetch('/api/projects/save',{method:'POST',body:fd}),saved=await res.json();
  if(!res.ok||!saved.ok)throw Error(saved.message||'新版本保存失败。');
  return (await api('/api/projects/'+saved.id)).project;
}
function openPromoCopy(project){
  loadPromo(project);view('promo');promoStep(P.step);
  if($('worksDialog').open)$('worksDialog').close();
}
async function reusePromo(id){
  if(studioPromoBusy()||!canLeave())return false;
  const guard=projectGuard();
  copyingPromo=true;setPromoBusy(true);
  try{
    const {project}=await api('/api/projects/'+id);guard();
    if(project.state.workflow!=='promo'||project.state.promoMode!=='footage')throw Error('请选择门店实拍宣传片。');
    const state=window.PromoUpgrade.copyState(project.state,'副本');
    const copy=await copyPromoDraft(project,state);
    guard();setPromoBusy(false);openPromoCopy(copy);
    await loadProjects();
  }finally{copyingPromo=false;if(promoBusy)setPromoBusy(false);}
  return studioPromoState();
}
function readyForCopies(){
  if(active!=='promo'||studioPromoBusy()||P.job)return false;
  if(!usingNarration()&&P.quickMixAudioMode!=='music'){
    promoStep(0);
    if(P.quickMixAudioMode==='upload')return focus('promoVoiceInput','先上传完整旁白，或选择「只用音乐」。');
    $('naturalVoicePanel').open=true;
    return focus($('naturalVoiceText').value.trim()?'naturalVoiceGenerate':'naturalVoiceText','先采用一段旁白，或选择「只用音乐」。多个版本共用同一段声音。');
  }
  return validPlan();
}
async function runPromoCopies(work){
  if(active!=='promo'||studioPromoBusy()||P.job)throw Error('请等当前任务完成再制作多个版本。');
  if(!readyForCopies())throw Error($('toast').textContent||'请先核对镜头与配音。');
  copyingPromo=true;
  const source={id:P.id,revision:P.revision},guard=projectGuard();
  const changed=new Set(P.changed),attachments=[];
  const initialVersion=promoEditVersion;
  setPromoBusy(true);
  try{
    const state=structuredClone(promoState());
    if(changed.has('promoClips'))attachments.push(['promo_clip_refs',clipReferences(P.clips)]);
    for(const [key,field] of [['sample','voice'],['voice','promoVoice'],['music','promoMusic']]){
      if(changed.has(field)&&P[key])attachments.push([field+'_0',await asFile(P[key])]);
    }
    let opened=false;
    const checkSource=()=>{
      if(!opened){guard();if(initialVersion!==promoEditVersion)throw Error('内容有变化，请重新核对并开始。');}
    };
    await work(state,async (variant,report)=>{
      checkSource();
      setPromoBusy(true);
      const project=await copyPromoDraft(source,variant,changed,attachments);
      report({projectId:project.id,message:'已另存，正在合成'});
      checkSource();opened=true;
      setPromoBusy(false);openPromoCopy(project);
      await submitPromo(report);
      if(!P.video||P.job)throw Error('成片尚未完成，请打开该版本查看。');
      return P.video;
    });
  }finally{
    copyingPromo=false;
    if(promoBusy)setPromoBusy(false);
    safe(loadProjects);
  }
}
function themeName(state,preset){
  return (state.values.merchantName||state.values.projectName||'门店宣传片').slice(0,56)+' · '+(preset.guide?.title||preset.name);
}
function themeDraft(state,preset,fields){
  // Only the source footage, merchant facts and selected voice belong to the new brief.
  const base=state.creator;
  return {
    workflow:'promo',promoMode:'footage',results:{},
    values:{projectName:themeName(state,preset),merchantName:state.values.merchantName,
      merchantFacts:state.values.merchantFacts,promoRatio:state.values.promoRatio,
      promoMusicMode:'smart',promoMusicChoice:'template',promoMusicVolume:state.values.promoMusicVolume},
    shots:state.shots.map(s=>({source_start:'0',duration:s.duration,insert_at:'',caption:''})),
    creator:{draft_version:'promo-ui-v1',step:0,job_action:'promo',
      promo_merchant_id:base.promo_merchant_id,promo_strategy:preset.goal,quickmix_goal:preset.goal,
      quickmix_audio_mode:preset.musicOnly?'music':'workbench',creative_template:preset.id,creative_roles:[],
      promo_template:preset.style,promo_template_fields:{[preset.id]:fields},
      promo_library_ids:base.promo_library_ids,promo_categories:base.promo_categories,
      script_mode:'template',voice_speaker:base.voice_speaker,voice_style:base.voice_style}
  };
}
async function planTheme(previous,guard,report,brief={}){
  const initial=templateScript.snapshot();
  const data=await api('/api/creator/action',{action:'rewrite_promo_template',...initial.payload,
    auto_cut:true,sources:P.clips.map(c=>c.savedUrl),target_seconds:brief.seconds||0,previous_versions:previous,
    ...(brief.direction?{direction:brief.direction}:{}),
    music_only:P.creative==='immersive-visit'&&P.quickMixAudioMode==='music'});
  guard();
  if(!data.id)throw Error('未取得排镜任务，已停止后续版本。');
  const until=Date.now()+600000;
  while(true){
    const job=await api('/api/queue/job/'+encodeURIComponent(data.id));
    guard();
    if(['queued','running'].includes(job.status)){
      if(Date.now()>until)throw Error('排镜任务还没有返回，已暂停后续制作。');
      report({progress:Math.round(4+.3*(job.progress||0)),message:job.message||'正在查看实拍，安排镜头'});
      await new Promise(resolve=>setTimeout(resolve,1200));
      continue;
    }
    const result=job.result;
    if(job.status!=='completed'||!Array.isArray(result?.cuts)||!result.cuts.length||
       result.cuts.length!==result.lines?.length||result.lines.some(row=>!row.label?.trim()||
         (P.quickMixAudioMode!=='music'&&!row.text?.trim())))
      throw Error(result?.message||job.message||'未能完成排镜，请打开该作品查看。');
    if(previous.some(v=>v.title===result.title))result.title=selectedPromoPreset().headline;
    setPromoBusy(false);
    templateScript.applyCut(result,initial);
    if(result.diversity?.message)report({diversity:result.diversity.message});
    previous.push({title:result.title,angle:result.angle||'',opening:result.lines[0].text.slice(0,60),clips:result.cuts.slice(0,6).map(c=>c.clip),
      cuts:result.cuts.slice(0,80),texts:result.lines.slice(0,80).map(row=>row.text)});
    return;
  }
}
function merchantFacts(item){
  return [item.industry&&'行业：'+item.industry,item.facts,item.address&&'地址：'+item.address,
    item.offer_conditions&&'活动条件：'+item.offer_conditions].filter(Boolean).join('\n').slice(0,2000);
}
async function runPromoThemes(work,materials=null){
  const extra=(materials?.items||[]).map(item=>footageClip(item,item.name));
  if(active!=='promo'||studioPromoBusy()||P.job||!(P.clips.length||extra.length))throw Error('请先选好实拍，等当前任务完成。');
  copyingPromo=true;
  try{
    setPromoBusy(true);
    // Keep pending edits in their own draft before the editor switches to the first variant.
    if((P.id||P.clips.length)&&(!P.id||promoDirty||P.changed.size))await savePromo(true);
    const clips=P.clips.concat(extra), state=structuredClone(promoState()),durations=clips.map(c=>c.duration);
    const source={id:P.id,revision:P.revision},changed=new Set(['voice','promoVoice','promoMusic']);
    const attachments=[];
    if(materials){
      const shop=materials.merchant;
      if(P.merchantId&&P.merchantId!==shop.id)throw Error('请确认本次选择的门店。');
      state.values.merchantName=shop.name;
      if(!P.id||shop.industry!==undefined)state.values.merchantFacts=merchantFacts(shop);
      state.creator.promo_merchant_id=shop.id;
      state.creator.promo_library_ids=JSON.stringify(clips.map(c=>c.libraryId||''));
      state.creator.promo_categories=JSON.stringify(clips.map(c=>c.category||'other'));
      state.shots=clips.map(c=>({duration:String(c.use)}));
      if(extra.length){
        changed.add('promoClips');
        attachments.push(['promo_clip_refs',clipReferences(clips)]);
      }
    }
    const previous=[],music=new Set();
    let guard=projectGuard();
    await work(state,async ({preset,fields,brief={}},report)=>{
      guard();
      const speaker=brief.voice||state.creator.voice_speaker;
      if(!preset.musicOnly&&!speaker)throw Error('请先选择一个可用的云端音色。');
      setPromoBusy(true);
      const draft=themeDraft(state,preset,fields);
      draft.creator.voice_speaker=speaker;
      const project=await copyPromoDraft(source,draft,changed,attachments);
      guard();
      report({projectId:project.id,progress:4,message:'正在查看实拍，按模板选镜'});
      setPromoBusy(false);
      openPromoCopy(project);
      guard=projectGuard();
      P.clips.forEach((clip,i)=>{if(durations[i])clip.duration=durations[i];});
      if(P.creative!==preset.id||!P.clips.length)throw Error('未能恢复本版的模板和实拍。');
      setPromoBusy(true);
      await planTheme(previous,guard,report,brief);
      await savePromo(true);
      guard();
      if(!preset.musicOnly){
        report({progress:36,message:'正在按这版台词生成旁白'});
        await naturalVoice.generateForBatch(speaker,()=>savePromo(true));
        guard();
        if(!usingNarration())throw Error('本版配音未就绪，已保留排镜和台词。');
        // The next version must avoid what was actually put on the timeline.
        previous[previous.length-1].cuts.forEach((cut,i)=>{
          cut.start=Number(P.clips[i].start);
          cut.seconds=Number(P.clips[i].use);
        });
      }
      report({progress:50,message:'正在按场景搭配音乐'});
      const first=await smartMusic.chooseDistinct(music);
      guard();
      if(!first)throw Error('未能取得智能配乐，请在本作品中检查曲库。');
      music.add(first);
      await savePromo(true);
      await submitPromo(change=>report({...change,progress:52+Math.round(.47*change.progress)}));
      guard();
      if(!P.video||P.job)throw Error('成片尚未完成，请打开本版查看进度。');
      return P.video;
    });
  }finally{
    copyingPromo=false;
    if(promoBusy)setPromoBusy(false);
    safe(loadProjects);
  }
}
window.StudioPromo={
  async ensureCustomerProject(){
    if(!window.CustomerStudio||active!=='promo')throw Error('请先进入门店宣传片。');
    if(!P.id)await savePromo(true);
    return P.id;
  },
  state:studioPromoState,busy:studioPromoBusy,
  start(name='profile',id=''){
    if(!canLeave())return false;
    window.FangxinShopFlow?.startAt(name,id);resetPromo();view('promo');promoStep(0);return true;
  },
  async save(){
    if(active!=='promo'||studioPromoBusy()||$('promoView').dataset.shopStage!=='edit')return false;
    await savePromo(true);return studioPromoState();
  },
  open:id=>safe(()=>openProject(id)),
  reuse:id=>safe(()=>reusePromo(id)),
  tasks:()=>window.PromoUpgrade?.tasks()||[],
  runCopies:runPromoCopies,readyForCopies,runThemes:runPromoThemes,themeName,
  cloudChoices:()=>naturalVoice.cloudChoices(),
  multiOptions:()=>({current:P.creative,inputs:P.templateInputs,customer:!!window.CustomerStudio,
    voice:$('naturalVoiceSelect').selectedOptions[0]?.textContent||''}),
  versionCuts:()=>P.clips.map((c,i)=>({transition:incomingTransition(c,i),
    editable:i>0&&!c.locked&&Math.min(Number(c.use),Number(P.clips[i-1].use))>=1}))
};
function loadPromo(project){resetPromo();P.id=project.id;P.revision=project.revision;P.base=project.state;P.templateInputs=project.state.creator?.promo_template_fields||{};P.creative=project.state.creator?.creative_template||'';P.angle=project.state.creator?.promo_angle||'';P.creativeRoles=project.state.creator?.creative_roles||[];P.referenceSummary=project.state.creator?.promo_reference_summary||'';try{const guidance=JSON.parse(project.state.creator?.promo_reference_guidance||'[]');P.referenceGuidance=Array.isArray(guidance)?guidance.filter(row=>row&&typeof row.key==='string'):[];}catch{P.referenceGuidance=[];}P.sample=project.media?.voice?.[0]||null;promoRecorder.reset();P.step=project.state.creator?.draft_version==='promo-ui-v1'?Number(project.state.creator.step)||0:0;const values=project.state.values||{},media=project.media||{},shots=project.state.shots||[];$('promoName').value=values.projectName||values.merchantName||'门店宣传片';$('promoMerchant').value=values.merchantName||'';$('promoFacts').value=values.merchantFacts||'';$('promoScriptSeconds').value=String(project.state.creator?.script_seconds||0);P.voiceAutoFit=project.state.creator?.script_fit_timing===true;$('promoRatio').value=values.promoRatio||'source';restorePromoVolume(values.promoMusicVolume||14);P.clips=(media.promoClips||[]).map((a,i)=>({name:a.name,url:a.url,savedUrl:a.url,start:Number(shots[i]?.source_start)||0,use:Number(shots[i]?.duration)||3,caption:shots[i]?.caption||'',transition:window.FangxinTransitions.normalize(shots[i]?.transition),duration:0}));for(const[key,field,player,label]of [['voice','promoVoice','promoVoicePlayer','promoVoiceInfo'],['music','promoMusic','promoMusicPlayer','promoMusicInfo']])if(media[field]?.[0]){const a=media[field][0];P[key]={name:a.name,url:a.url,savedUrl:a.url,duration:0};$(player).src=a.url;$(player).hidden=false;$(player).onloadedmetadata=()=>{if(P[key]){P[key].duration=$(player).duration;updatePlan();}};$(label).textContent='已恢复：'+a.name;}P.musicPreset=values.promoMusicPreset||'';if(P.musicPreset)P.music=null;promoMusic.restore(P.musicPreset,P.music);P.video=project.state.results?.promoVideo||'';P.package=project.state.results?.promoPackage||'';P.job=project.state.creator?.draft_version==='promo-ui-v1'?project.state.creator.job_id||'':'';P.binding=project.state.creator?.job_binding||'';P.merchantId=project.state.creator?.promo_merchant_id||'';P.strategy=project.state.creator?.promo_strategy||'visit';P.quickMixGoal=project.state.creator?.quickmix_goal||({visit:'visit',product:'product',offer:'offer',story:'story',service:'service'}[P.strategy]||'visit');P.quickMixAudioMode=project.state.creator?.quickmix_audio_mode||(P.voice?'upload':'workbench');try{const ids=JSON.parse(project.state.creator?.promo_library_ids||'[]'),cats=JSON.parse(project.state.creator?.promo_categories||'[]');P.clips.forEach((c,i)=>{c.libraryId=ids[i]||'';c.category=cats[i]||'other';});}catch{}try{const speech=JSON.parse(project.state.creator?.promo_speech||'[]');P.clips.forEach((c,i)=>{c.key=typeof speech[i]?.key==='string'?speech[i].key:clipKey(c);c.speech=String(speech[i]?.text||'');c.locked=speech[i]?.locked===true;c.scene=String(speech[i]?.scene||'').slice(0,48);});}catch{}try{const review=JSON.parse(project.state.creator?.promo_voice_review||'null');P.voiceReview=review&&typeof review.binding==='string'?review:null;}catch{}if(P.voice&&!P.voiceReview)P.voiceReview={binding:voiceContext(),required:false};promoScript.restore(project.state.creator||{});naturalVoice.restore(project.state.creator||{},!!P.voice&&project.state.creator?.promo_voice_source==='generated');const savedSource=project.state.creator?.promo_voice_source;const savedBinding=String(project.state.creator?.voice_audio_binding||'');P.voiceSource=['generated','upload'].includes(savedSource)?savedSource:(P.voice?(savedBinding&&savedBinding!=='[]'?'generated':'upload'):'' );if(!project.state.creator?.quickmix_audio_mode)P.quickMixAudioMode=P.voiceSource==='generated'?'workbench':P.voice?'upload':'workbench';promoCaptions.restore(project.state.creator||{});window.FangxinPromoStudio?.restore(project.state.creator||{});smartMusic.restore(values,false);if(!P.voiceReview?.required)promoCaptions.rememberCompleted(P.video,promoReference());drawShots();refreshVoiceReview();promoResult();promoDirty=false;quickMix?.refresh();}
function promoHasTitle(){const p=window.FangxinPromoStudio?.packaging();return !!(p?.title||p?.subtitle);}
function promoResult(){
 if(window.CustomerStudio){
   const original=P.video, draft=P;
   window.CustomerStudio.mix(P.step===2?original:'',async url=>{
     if(P!==draft||P.video!==original)return;
     await promoCaptions.remixed(original,url);
     if(P!==draft||P.video!==original)return;
     P.video=url;promoDirty=true;promoEditVersion++;
     promoResult();await savePromo(true);
     toast('音量已保存，原片仍可在任务记录中下载。');
   },()=>promoBusy||P!==draft||P.video!==original?'请等当前操作完成，再保存音量。':'');
 }else window.ShopDirector?.result(P.video);
 const titlePending=!!P.video&&promoHasTitle()&&!promoCaptions.hasPackaging(P.video,usingNarration()&&promoCaptions.isEnabled());
 const captionReady=promoCaptions.isReady(P.video);
 const captionMissing=!!P.video&&usingNarration()&&promoCaptions.isEnabled()&&!captionReady;
 $('promoEditCaptions').hidden=!captionMissing;
 $('promoAddCaptions').hidden=!P.video||(!promoHasTitle()&&(!usingNarration()||!promoCaptions.isEnabled()));
 $('promoAddCaptions').textContent=usingNarration()&&promoCaptions.isEnabled()?'更新字幕与包装':'更新片头标题';
 $('promoPackageDownload').textContent='下载原始剪辑素材包（不含后续字幕包装）';
 $('promoPackageDownload').title='点击才下载素材包。只需要成片，直接下载 MP4 即可。';
 const kitHint=$('promoResultLinks').querySelector('.hint');
 if(kitHint){
   kitHint.hidden=!P.package;
   kitHint.textContent='只要成片，下载 MP4 即可。需要继续剪辑时再下载素材包，内含原素材、独立镜头、音轨和首次合成的预览。';
 }
 $('promoSrtDownload').hidden=!captionReady;
 if(captionReady)$('promoSrtDownload').href=promoCaptions.getState().srt_url;
 else $('promoSrtDownload').removeAttribute('href');
 $('promoResultVideo').hidden=!P.video;
 $('promoResultLinks').hidden=!P.video;
 $('promoResultEmpty').hidden=!!P.video;
 $('promoResultTitle').textContent=P.video?(captionMissing?'字幕与包装待更新':titlePending?'标题待更新':'宣传片已完成'):'预览与下载';
 const player=$('promoResultVideo');
 if(P.video&&P.step===2){
   const url=window.WorkbenchMediaPlayback.previewUrl(P.video);
   if(player.getAttribute('src')!==url)player.src=url;
 }else if(player.hasAttribute('src')){
   player.pause();player.removeAttribute('src');player.load();
 }
 if(P.video){
   $('promoFinalDownload').href=P.video;
   $('promoFinalDownload').dataset.downloadRole=captionMissing||titlePending?'预览片':'成片';
   $('promoFinalDownload').textContent=captionMissing?'下载当前预览 MP4（字幕待更新）':titlePending?'下载当前预览 MP4（标题待更新）':'下载宣传片 MP4';
   $('promoPackageDownload').href=P.package;
   $('promoPackageDownload').hidden=!P.package;
   window.WorkFilenames.refresh();
   $('promoJobStatus').textContent=captionMissing?'点击“更新字幕与包装”可继续处理已有画面。':titlePending?'可点击“更新片头标题”。':captionReady?'已完成，包含'+promoCaptions.getState().cues.length+'句旁白字幕。请播放核对。':'已完成（未启用旁白字幕或仅有配乐）。';
   $('promoProgress').style.width='100%';
 }else{
   $('promoProgress').style.width='0';
   $('promoJobStatus').textContent=P.job?'已保存任务编号，可以继续查询合成进度。':'确认素材后，在上一步开始合成。';
 }
 window.PromoFinalCheck?.update({video:P.video,project:P.id,clips:P.clips,captions:promoCaptions.getState(),
   enabled:usingNarration()&&promoCaptions.isEnabled(),voice:usingNarration()&&!!P.voice,
   music:!!(smartMusic.active()||P.music||P.musicPreset),reference:promoReference(),pending:captionMissing||titlePending});
 window.PromoAutopilot?.sync();
}
function setPromoBusy(value){promoRecorder.setLocked(value);promoCaptions.setLocked(value);$('promoAddCaptions').disabled=value;$('promoEditCaptions').disabled=value;for(const button of $('promoClipPreviews').querySelectorAll('.clip-remove'))button.disabled=value;promoScript.setLocked(value);naturalVoice.setLocked(value);window.FangxinPromoStudio?.setLocked(value);promoBusy=value;smartMusic.setLocked();drawTransitions();$('promoCompose').disabled=value;for(const id of ['promoClipInput','promoClipStorage','promoVoiceInput','promoMusicInput','promoMusicPreset','promoVolume','promoRatio','promoMerchant','promoFacts','promoScriptSeconds'])$(id).disabled=value;$('promoSave').disabled=value;if(value){for(const el of $('promoShots').querySelectorAll('button,input'))el.disabled=true;}else drawShots();refreshVoiceReview();}
$('promoCompose').onclick=()=>safe(()=>submitPromo());
async function submitPromo(report){
  if(promoBusy)return;
  if(P.job){promoStep(2);return pollPromo(P.job,report);}
  if(!validPlan()){
    if(report)throw Error($('toast').textContent||'请核对镜头与配音。');
    return;
  }
  setPromoBusy(true);
  try{
    await smartMusic.ensure();
    await savePromo(true);
    const fd=new FormData();
    fd.set('promo_mode','footage');
    fd.set('clip_plan',JSON.stringify(P.clips.map((c,i)=>({source_start:c.start,duration:c.use,caption:c.caption,...transitionField(c,i)}))));
    fd.set('merchant_facts',JSON.stringify({门店名称:$('promoMerchant').value,已核实信息:$('promoFacts').value}));
    fd.set('ratio',$('promoRatio').value);
    fd.set('music_volume',$('promoVolume').value);
    if(P.creative==='immersive-visit'&&P.quickMixAudioMode==='music')
      fd.set('immersive_scenes',JSON.stringify(P.clips.map(c=>c.scene||'')));
    fd.set('caption_size',P.base.values?.promoCaptionSize||'16');
    fd.set('project_id',P.id);
    fd.set('promo_clip_refs',clipReferences(P.clips));
    if(usingNarration())fd.set('narration',await asFile(P.voice));
    if(smartMusic.active())fd.set('music_plan',JSON.stringify(smartMusic.renderPlan()));
    else if(P.musicPreset)fd.set('music_preset',P.musicPreset);
    else if(P.music)fd.set('music',await asFile(P.music));
    const bytes=[...fd.values()].reduce((n,f)=>n+(f instanceof File?f.size:0),0);
    if(bytes>345*1024*1024)throw Error('旁白和配乐文件合计超过345 MB，请选择较小的音频。');
    const res=await fetch('/api/promo/compose',{method:'POST',body:fd}),data=await res.json();
    if(!res.ok||!data.ok)throw Error(data.message||'合成提交失败');P.job=data.job_id;P.binding=promoBinding();
    report?.({jobId:P.job,progress:1,message:'正在合成'});
    promoStep(2);
    await savePromo(true);
    return pollPromo(P.job,report);
  }catch(e){setPromoBusy(false);throw e;}
}
async function pollPromo(id,report){
 clearTimeout(promoTimer);
 const guard=projectGuard();
 setPromoBusy(true);
 try{
   const res=await fetch('/api/status/'+encodeURIComponent(id),{cache:'no-store'});
   guard();
   if(!res.ok)throw Error('暂时无法查询进度，请稍后使用“查询上次合成进度”。');
   const job=await res.json();
   guard();
   $('promoJobStatus').textContent=(job.progress||0)+'% · '+(job.message||'正在合成');
   $('promoProgress').style.width=(job.progress||0)+'%';
   report?.({progress:Math.min(95,Number(job.progress)||0),message:job.message||'正在合成'});
   if(job.status==='completed'){
     if(P.binding&&P.binding!==promoBinding()){
       P.job='';setPromoBusy(false);await savePromo(true);
       throw Error('任务已完成，但素材安排发生变化。旧结果保留在高级工作室最近产出，未覆盖当前稿。');
     }
     P.video=job.preview_url;P.package=job.package_url;P.job='';promoDirty=true;
     await promoCaptions.bindSource(P.video);
     guard();
     promoResult();
     await savePromo(true);
     if((usingNarration()&&promoCaptions.isEnabled())||promoHasTitle()){
       report?.({progress:96,message:'处理字幕与标题'});
       await finishPromoCaptions();
       guard();promoDirty=true;promoResult();await savePromo(true);
     }
     setPromoBusy(false);
     return;
   }
   if(job.status==='failed'||job.status==='unknown'){
     P.job='';setPromoBusy(false);await savePromo(true);
     throw Error(job.status==='unknown'?'上次任务已不在运行服务中。已保留素材，可返回安排画面重新合成。':job.message||'合成失败，请返回核对素材。');
   }
   if(report) {
     await new Promise(resolve=>{promoTimer=setTimeout(resolve,1300);});
     guard();return pollPromo(id,report);
   }
   promoTimer=setTimeout(()=>pollPromo(id),1300);
 }catch(e){
   try{guard();}catch{if(report)throw e;return;}
   setPromoBusy(false);$('promoJobStatus').textContent=e.message;$('promoResume').hidden=!P.job;
   if(report)throw e;
 }
}
function promoReference(){try{return JSON.parse(naturalVoice.getState().voice_audio_binding||'[]')[0]||'';}catch{return '';}}
async function finishPromoCaptions(){if(!P.video)return;const guard=projectGuard(),source=P.video,result=await promoCaptions.run(source,promoReference(),usingNarration()&&promoCaptions.isEnabled());guard();if(P.video!==source)throw Error('成片已改变，包装结果未应用。');P.video=result.url;}
$('promoAddCaptions').onclick=()=>safe(async()=>{if(promoBusy||!P.video)return;setPromoBusy(true);try{await savePromo(true);await finishPromoCaptions();promoResult();await savePromo(true);}finally{setPromoBusy(false);}});
$('promoEditCaptions').onclick=()=>{
 if(promoBusy||!P.video)return;
 promoStep(1);
 $('promoPackagingOptions').open=true;
 const editor=$('promoCaptionSrt');
 editor.closest('details').open=true;
 editor.focus();
};
$('promoResume').onclick=()=>{if(P.job)pollPromo(P.job);};
window.addEventListener('beforeunload',e=>{if(promoDirty||promoBusy||copyingPromo||naturalVoice.isBusy()||promoScript.isBusy()){e.preventDefault();e.returnValue='';}});
const voiceReviewBox=document.createElement('div');voiceReviewBox.id='promoVoiceReview';voiceReviewBox.className='hint';voiceReviewBox.hidden=true;
const voiceReviewText=document.createElement('p');voiceReviewText.id='promoVoiceReviewText';voiceReviewText.setAttribute('role','status');
const voiceReuse=document.createElement('button');voiceReuse.id='promoVoiceReuse';voiceReuse.type='button';voiceReuse.textContent='已试听，继续使用这段旁白';voiceReviewBox.append(voiceReviewText,voiceReuse);$('promoVoiceInfo').after(voiceReviewBox);
voiceReuse.onclick=()=>{if(promoBusy||!P.voice)return;naturalVoice.detach();P.voiceAutoFit=false;markVoiceReviewed();dirtyPromo();toast('已确认继续使用原旁白。请核对实际台词与逐镜画面；不会自动按新稿改写录音。');};
function bridgeWritable(){if(libraryOperation){libraryOperation();return;}if(promoBusy||savingPromo)throw Error('请等当前任务完成。');}
function guideCanSupplyNarration(){
  return !P.voice && !$('naturalVoiceText').value.trim() && !naturalVoice.isBusy();
}
function reviewedTiming(row, duration){
  const start=Math.round(row.sourceStart*100), ticks=Math.round(row.duration*100);
  if(!Number.isFinite(start) || !Number.isFinite(ticks) || start<0 || ticks<50 || ticks>3000 ||
      !Number.isFinite(duration) || duration<=0 || (start+ticks)/100>duration+.03)
    throw Error('参考第 '+row.shot+' 镜的实拍区间与原片不符，请重新选镜。');
  return {start:start/100,ticks};
}
function checkReferenceGuide(guide, assignments){
  bridgeWritable();
  if(P.clips.some(clip=>clip.locked || clip.speech?.trim() || (guide?.footage_plan && clip.caption?.trim())))
    throw Error('本片已有锁定镜头、逐镜台词或字幕。请在新作品中套用清单，或先在精细调整中处理这些镜头。');
  if(guide && Array.isArray(assignments)){
    if(assignments.some(row=>row.reviewed)){
      const duration=assignments.reduce((ticks,row)=>ticks+reviewedTiming(row,Number(row.sourceDuration)).ticks,0);
      if(duration<400)throw Error('可用实拍片段合计不足 4 秒。请再指定一段或补拍后继续。');
    }
    if(!guideCanSupplyNarration())return;
    const lines = new Map(guide.items.map(item=>[item.shot,item.narration]));
    const text = assignments.map(row=>String((row.reviewed ? row.narration : lines.get(row.shot)) || '').trim())
      .filter(Boolean).join('\n');
    if(text.length>$('naturalVoiceText').maxLength)
      throw Error('本版所选镜头的旁白超过 '+$('naturalVoiceText').maxLength+' 字，请先在拍摄清单缩短台词，再进入剪辑。');
  }
}
async function applyShopReferenceGuide(guide, assignments){
  checkReferenceGuide(guide, assignments);
  if(!guide?.id || guide.shop_id!==P.merchantId || !Array.isArray(assignments) || !assignments.length)
    throw Error('请选择本店清单和要使用的实拍。');
  const guard=projectGuard();
  const shots=new Map(guide.items.map(item=>[item.shot,item]));
  const byId=new Map(P.clips.filter(clip=>clip.libraryId).map(clip=>[clip.libraryId,clip]));
  const matched=new Set(), usedShots=new Set(), planned=[], guidance=[];
  // Assignments are already in playback order. A shot number identifies the reference, not the timeline slot.
  for(const assignment of assignments){
    const original=byId.get(assignment.libraryId), shot=shots.get(assignment.shot);
    const clip=original && {...original,key:'',referenceShot:assignment.shot};
    if(clip)clipKey(clip);
    if(!clip || !shot || usedShots.has(shot.shot))
      throw Error('清单与已选素材有变化，请重新核对镜头。');
    const duration=clip.duration || (await window.PromoDeviceVideo.metadata(clip.savedUrl || clip.url)).duration;
    guard();
    if(assignment.reviewed){
      const {start,ticks}=reviewedTiming(assignment,Number(duration));
      planned.push({clip,duration,ticks,cap:ticks,start,narration:assignment.narration});
      matched.add(original);usedShots.add(shot.shot);
      guidance.push({key:clipKey(clip),shot:guide.footage_plan ? shot.shot : undefined,
        role:assignment.verified?String(shot.role || '').slice(0,400):'',
        suggestion:String(assignment.visual || assignment.narration || '').slice(0,400)});
      continue;
    }
    const cap=Math.min(3000,Math.floor(duration*100)), referenceSeconds=shot.end-shot.start;
    if(!Number.isFinite(cap) || cap<50 || !Number.isFinite(referenceSeconds) || referenceSeconds<=0)
      throw Error('无法确认镜头时长，请重新选择这段实拍。');
    const ticks=Math.max(50,Math.min(cap,Math.round(referenceSeconds*100)));
    planned.push({clip,duration,cap,ticks,narration:String(shot.narration || '').trim()});
    matched.add(original);usedShots.add(shot.shot);
    guidance.push({key:clipKey(clip),shot:shot.shot,role:assignment.substitute?'':String(shot.role || '').slice(0,400),
      suggestion:assignment.substitute?'按这段替代实拍的实际内容写台词。':String(shot.narration || shot.visual || shot.title || '').slice(0,400)});
  }
  // A reviewed plan already contains every cut of a repeated source. Keep
  // existing copies of that source from returning as extra shots at the end.
  const extras=P.clips.filter(clip=>!matched.has(guide.footage_plan ? byId.get(clip.libraryId) : clip));
  let shortage=400-planned.reduce((sum,row)=>sum+row.ticks,0)-extras.reduce((sum,clip)=>sum+Math.round(clip.use*100),0);
  for(const row of planned){
    if(shortage<=0)break;
    const extension=Math.min(shortage,row.cap-row.ticks);
    row.ticks+=extension;shortage-=extension;
  }
  if(shortage>0)throw Error('这版实拍不足 4 秒，请再选一段素材或补拍后继续。');
  const applyNarration=guideCanSupplyNarration();
  const arranged=planned.map(({clip,duration,ticks,start,narration})=>({...clip,duration,use:ticks/100,
    speech:applyNarration?narration:clip.speech || '',
    start:start ?? Math.max(0,Math.min(clip.start||0,duration-ticks/100)),transition:'cut'}));
  P.clips=arranged.concat(extras);
  const text=applyNarration?arranged.map(clip=>clip.speech).filter(Boolean).join('\n'):'';
  if(text){
    P.quickMixAudioMode='workbench';
    naturalVoice.setText(text,{mode:'own',focus:false});
  }
  const summary='参考片共 '+guide.shot_count+' 镜，本片按清单使用 '+planned.length+' 段门店实拍。';
  setPromoReference(summary,guidance);
  if(!applyNarration)toast('已套用参考片的镜头安排，作品原有的台词或旁白已保留。');
}
window.FangxinPromoBridge={
 checkReferenceGuide, applyReferenceGuide:applyShopReferenceGuide,
 snapshot:()=>({projectId:P.id||'',merchantId:P.merchantId||'',strategy:P.strategy||'visit',merchant:$('promoMerchant').value,facts:$('promoFacts').value,clips:P.clips.map(c=>({key:clipKey(c),name:c.name,url:c.savedUrl||c.url,category:c.category||'other',libraryId:c.libraryId||'',duration:c.duration})),busy:promoBusy||savingPromo}),
 async withProjectLock(fn){if(promoBusy||savingPromo||libraryOperation)throw Error('请等当前任务完成。');const guard=projectGuard();libraryOperation=guard;setPromoBusy(true);try{const result=await fn(guard);guard();return result;}finally{if(libraryOperation===guard){libraryOperation=null;try{guard();setPromoBusy(false);}catch{}}}},
 save:async()=>{bridgeWritable();const guard=projectGuard();await savePromo(true);guard();return window.FangxinPromoBridge.snapshot();},
 applyMerchant(item){bridgeWritable();if((P.merchantId||'')!==(item?.id||''))P.templateInputs={};P.merchantId=item?.id||'';if(item){$('promoMerchant').value=item.name;$('promoFacts').value=merchantFacts(item);}dirtyPromo();},
 setStrategy(id){bridgeWritable();P.strategy=id;dirtyPromo();},
 packagingChanged(){if(promoBusy)return;promoEditVersion++;promoDirty=true;promoCaptions.invalidatePackaging();promoResult();},
 registerClips(saved){bridgeWritable();for(const entry of saved){const clip=P.clips.find(c=>clipKey(c)===entry.key);if(!clip)throw Error('当前素材已改变，请重新保存到库。');clip.libraryId=entry.item.library_id||entry.item.id;clip.category=entry.item.category||entry.category||'other';}promoEditVersion++;promoDirty=true;promoScript.sourcesChanged();drawShots();},
 async addClips(items){
   bridgeWritable();
   if(!Array.isArray(items))throw Error('素材列表无效。');
   const added=items.map(item=>footageClip(item,item.name));
   P.clips.push(...added);P.voiceAutoFit=false;P.changed.add('promoClips');dirtyPromo();drawShots();
   toast('已加入'+added.length+'段库中素材。');
 },
 sortByCategories(order){
   bridgeWritable();
   if(!P.clips.length)return;
   if(!order.length){toast('宣传策略尚未加载，请稍后再试。');return;}
   const rank=clip=>{const index=order.indexOf(clip.category);return index<0?order.length:index;};
   const sorted=P.clips.filter(c=>!c.locked).sort((a,b)=>rank(a)-rank(b));
   let cursor=0;
   const arranged=P.clips.map(c=>c.locked?c:sorted[cursor++]);
   if(arranged.every((clip,index)=>clip===P.clips[index])){
     toast(P.clips.some(clip=>rank(clip)<order.length)?'当前镜头顺序已符合所选策略。':'没有可按策略排列的已分类镜头，可在画面安排中手动排序。');
     return;
   }
   P.clips=arranged;P.changed.add('promoClips');P.voiceAutoFit=false;
   dirtyPromo();drawShots();toast('已按宣传目的排列素材，请核对台词与画面，并确认旁白仍适用。');
 }
};

const creativeUI=window.FangxinCreativePresets;
creativeUI.deck({select:$('promoMusicPreset'),kind:'music',title:'曲库试听',max:Infinity,
  preview:()=>$('promoMusicPlayer').hidden?false:$('promoMusicPlayer').play()});
operatorCreative=creativeUI.mount($('operatorCreativePresets'),{
  catalog:'/static/creative-presets.json',
  suggestVoice:false,
  snapshot:()=>({visible:true,context:promoLoad,scope:window.CustomerStudio?.account||'operator',chosen:P.creative,recipe:P.creativeRoles,
    industry:$('promoFacts').value.match(/^\s*行业[：:][ \t]*(.+)$/m)?.[1].trim()||'',
    merchant:$('promoMerchant').value.trim(),clips:P.clips.map(clip=>({
    key:clipKey(clip),name:clip.name,category:clip.category})),busy:promoBusy||savingPromo,
    canArrange:!usingNarration()&&!P.clips.some(c=>c.locked||c.speech)}),
  apply(preset,previous){
    bridgeWritable();
    const choose=creativeUI.choose;
    const keepVoiceReview=P.voice&&P.voiceReview&&!P.voiceReview.required&&P.voiceReview.binding===voiceContext();
    if(P.creative!==preset.id)P.angle='';
    P.creative=preset.id;
    if(preset.musicOnly){
      if(!previous?.musicOnly)P.beforeImmersive=P.quickMixAudioMode;
      P.quickMixAudioMode='music';
    }else if(previous?.musicOnly&&P.quickMixAudioMode==='music'){
      P.quickMixAudioMode=P.beforeImmersive||'workbench';
    }
    P.referenceSummary='';
    P.referenceGuidance=[];
    P.creativeRoles=preset.custom?[...preset.shots]:[];
    P.strategy=preset.goal;
    choose($('studioStrategy'),preset.goal);
    applyTemplateMusic(preset);
    if(!$('studioTitle').value.trim()||$('studioTitle').value===previous?.headline)choose($('studioTitle'),preset.headline,'input');
    if(!$('studioSubtitle').value.trim()&&$('promoMerchant').value.trim())
      choose($('studioSubtitle'),$('promoMerchant').value.trim().slice(0,80),'input');
    choose($('studioTemplate'),preset.style,'input');
    // A template changes the suggested direction, without recutting or rewriting this narration.
    if(keepVoiceReview)markVoiceReviewed();
    dirtyPromo();updatePlan();
  },
  arrange(order){
    bridgeWritable();
    if(usingNarration()||P.clips.some(c=>c.locked||c.speech))throw Error('本片已配音、写逐镜台词或锁定镜头，请逐镜调整。');
    const clips=new Map(P.clips.map(c=>[clipKey(c),c]));
    if(order.length!==clips.size||!order.every(key=>clips.has(key)))throw Error('素材已改变，请重新核对。');
    P.clips=order.map(key=>clips.get(key));
    P.changed.add('promoClips');
    P.voiceAutoFit=false;
    dirtyPromo();drawShots();
  }
});

for(const id of ['promoMerchant','promoFacts'])$(id).addEventListener('change',()=>operatorCreative.refresh());
$('promoTemplateMore').addEventListener('toggle',event=>{if(event.target.open)operatorCreative.refresh();});

function setPromoReference(summary,guidance){
  P.changed.add('promoClips');
  P.creative='reference-video';P.angle='';
  P.referenceSummary=summary;
  P.referenceGuidance=guidance;
  const roles={storefront:'门',environment:'境',product:'品',process:'做',service:'服',testimonial:'评'};
  P.creativeRoles=P.clips.map(clip=>roles[clip.category] || '细');
  P.voiceAutoFit=false;
  if(P.voiceReview)P.voiceReview.required=true;
  dirtyPromo();
  drawShots();
}
function selectedPromoPreset() {
  return P.creative === 'reference-video' ? {name:'参考视频'} : operatorCreative?.getPreset(P.creative);
}
function promoFieldSlot(preset) {
  if (!preset?.guide?.fields?.length) return '';
  return preset.custom ? preset.id + ':' + preset.name : preset.id;
}
function rewriteReferenceGuidance() {
  if (P.creative !== 'reference-video' || !P.referenceGuidance?.length) return {};
  const saved = new Map(P.referenceGuidance.map(row => [row.key, row]));
  return {reference_guidance:P.clips.map(clip => {
    const row = saved.get(clipKey(clip));
    return row ? {role:row.role, suggestion:row.suggestion} : {};
  })};
}

function browsePromoTemplates(){
  const details=$('promoTemplateMore');
  details.open=true;
  details.querySelector('summary').focus({preventScroll:true});
  details.scrollIntoView({block:'start'});
}

templateScript=window.FangxinPromoTemplateScript.create({
  api,
  onFields(values){
    const slot=promoFieldSlot(selectedPromoPreset());
    if (!slot) return;
    if (Object.keys(values).length) P.templateInputs[slot]=values;
    else delete P.templateInputs[slot];
    // Editing the brief alone must not discard a completed preview or narration.
    promoEditVersion++;
    promoDirty=true;
  },
  snapshot(){
    const preset=selectedPromoPreset();
    const fieldSlot=promoFieldSlot(preset);
    const fields=fieldSlot && P.templateInputs[fieldSlot];
    const silent=!!preset?.musicOnly&&P.quickMixAudioMode==='music';
    return {
      silent,
      context:promoLoad,
      fieldSlot,
      fieldDefs:preset?.guide?.fields || [],
      protection:P.clips.some(c=>c.locked)?'有锁定的镜头，保留当前顺序。需要重排时请先解锁。':
        P.clips.some(c=>c.caption?.trim())?'保留已有的逐镜字幕和画面顺序。':
        P.voice?'已保留原旁白和画面顺序，本次只改台词。':
        silent&&($('naturalVoiceText').value.trim()||P.clips.some(c=>c.speech))?'保留已有台词。':'',
      titles:[$('studioTitle').value,$('studioSubtitle').value],
      locked:promoBusy||savingPromo,
      busy:promoBusy,
      mode:naturalVoice.getMode(),
      speech:P.clips.map(clip=>clip.speech||''),
      scenes:P.clips.map(clip=>clip.scene||''),
      templateName:preset?.name||'',
      // Saving a new upload assigns a savedUrl without replacing the shot.
      shots:P.clips.map(clip=>[clipKey(clip),clip.url,clip.start]),
      payload:{
        template:P.creative||'',
        ...(silent?{music_only:true}:{}),
        ...(fields ? {template_fields:fields} : {}),
        ...rewriteReferenceGuidance(),
        roles:P.creativeRoles||[],
        merchant:$('promoMerchant').value.trim(),
        facts:$('promoFacts').value.trim(),
        shop_id:P.merchantId||'',
        clips:P.clips.map(clip=>({category:clip.category||'other',seconds:Number(clip.use)||3}))
      }
    };
  },
  pickTemplate:browsePromoTemplates,
  async prepareCut(){
    bridgeWritable();
    const guard=projectGuard();
    if(!P.id||P.clips.some(c=>!c.savedUrl))await savePromo(true);
    guard();
    const sources=P.clips.map(c=>c.savedUrl);
    if(sources.some(url=>!url))throw Error('请先保存本片的实拍。');
    return {auto_cut:true,sources,target_seconds:0};
  },
  applyCut(result,initial){
    bridgeWritable();
    if(P.voice||P.clips.some(c=>c.locked||c.caption?.trim()))throw Error('已保留现有配音、字幕和锁定镜头。');
    const used=new Map();
    const shots=result.cuts.map(({clip:index,start,seconds},i)=>{
      const clip=P.clips[index];
      if(!Number.isInteger(index)||!clip||!Number.isFinite(start)||start<0||!Number.isFinite(seconds)||
        seconds<.5||seconds>30||(clip.duration>0&&start+seconds>clip.duration+.05))
        throw Error('取段与当前实拍不符，已保留原稿。');
      const key=clip.savedUrl||clip.url;
      const spans=used.get(key)||[];
      if(spans.some(([a,b])=>start<b-.001&&start+seconds>a+.001))throw Error('片段重复，已保留原稿。');
      used.set(key,[...spans,[start,start+seconds]]);
      return {...clip,key:'clip-'+crypto.randomUUID(),start,use:seconds,transition:'cut',
        autoWindow:result.shot_windows?.[i]?{...result.shot_windows[i],origin:start,length:seconds}:null,
        scene:result.lines[i].label,speech:P.quickMixAudioMode==='music'&&selectedPromoPreset()?.musicOnly?'':result.lines[i].text.trim()};
    });
    const preset=selectedPromoPreset();
    P.clips=shots;
    P.angle=result.angle||'';
    P.changed.add('promoClips');
    P.voiceAutoFit=false;
    naturalVoice.setText(shots.map(clip=>clip.speech).join('\n').trim(),{focus:false});
    // Do not overwrite a title typed before or during the request.
    const defaults=[preset?.headline,$('promoMerchant').value.trim().slice(0,80)];
    for(const [i,id] of ['studioTitle','studioSubtitle'].entries()){
      const input=$(id),value=i?result.subtitle:result.title;
      if(value&&input.value===initial.titles[i]&&(!input.value.trim()||input.value===defaults[i]))
        creativeUI.choose(input,value,'input');
    }
    dirtyPromo();
    drawShots();
  },
  adopt(text,lines,{fromVoice=false}={}){
    P.voiceAutoFit=false;
    P.clips.forEach((clip,index)=>{clip.speech=lines[index]||'';});
    if(P.voice&&P.voiceReview)P.voiceReview.required=true;
    if(!fromVoice)naturalVoice.setText(text,{focus:false});
    if(P.step===1)drawShots();
    refreshVoiceReview();
  }
});

function createQuickMix(){
  const root=$('quickMixPanel');
  if(!root)return null;
  const scriptButtons=[...root.querySelectorAll('[data-quickmix-script]')];
  const audioButtons=[...root.querySelectorAll('[data-quickmix-audio]')];
  const routes={
    visit:{template:'first-visit',group:'traffic',name:'到店种草'},
    product:{template:'one-detail',group:'traffic',name:'产品展示'},
    offer:{template:'bundle',group:'sale',name:'团购成交'},
    story:{template:'owner-intro',group:'person',name:'老板故事'},
    service:{template:'craft',group:'person',name:'服务过程'},
    atmosphere:{template:'atmosphere',group:'traffic',name:'店内氛围'}
  };
  const audioNames={workbench:'云端配旁白',upload:'使用完整旁白',music:'只用音乐'};
  const buttonState=(buttons,value,key)=>buttons.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset[key]===value)));
  const preset=selectedPromoPreset;
  const selectedMusic=()=>{
    if(smartMusic.active())return smartMusic.summary();
    if(P.music)return P.music.name||'已上传音乐';
    const option=$('promoMusicPreset')?.selectedOptions?.[0];
    return P.musicPreset?(option?.textContent?.split(' · ')[0]||'已选配乐'):'未选择';
  };
  const selectedCaption=()=>{
    const option=$('studioTemplate')?.selectedOptions?.[0];
    return option?.textContent?.trim()||'模板推荐';
  };
  function refresh(){
    templateScript.refresh();
    const audio=P.quickMixAudioMode||'workbench';
    const script=naturalVoice.getMode();
    const choice=preset();
    buttonState(scriptButtons,script,'quickmixScript');
    buttonState(audioButtons,audio,'quickmixAudio');
    $('promoView').dataset.quickmixAudio=audio;
    const currentTemplate=$('promoTemplateCurrent');
    currentTemplate.textContent=choice?.name||'';
    currentTemplate.hidden=!choice || P.creative==='reference-video';
    const prompts=choice?.guide?.fields;
    $('quickMixScriptModes').querySelector('[data-quickmix-script="template"] small').textContent =
      prompts?.length && script!=='template' ? (P.creative==='restaurant' ? '可填菜名和特色' : '可填'+prompts.map(field=>field.label).join('、'))
        : '按选好的主题排镜、写旁白';
    $('quickMixTemplate').textContent=choice?.name||'尚未选择';
    const scriptNames={
      own:$('naturalVoiceText').value.trim()?'使用当前台词':'我自己写台词',
      visual:P.clips.length?'AI 根据 '+P.clips.length+' 段实拍写':'让 AI 看画面写',
      template:'按模板改写'
    };
    const immersive=audio==='music'&&choice?.musicOnly;
    $('quickMixScript').textContent=audio==='music'?'无旁白':scriptNames[script];
    $('quickMixScriptTitle').textContent=immersive?'画面与氛围':'解说台词';
    $('quickMixScriptModes').hidden=!!immersive;
    $('quickMixVoice').textContent=audio==='music'?'不使用人物旁白':usingNarration()?P.voice.name:audioNames[audio];
    $('quickMixMusic').textContent=selectedMusic();
    $('quickMixCaptions').textContent=audio==='music'?'片头标题包装':selectedCaption();
    let readiness='等待素材',status='上传实拍后即可选模板。',ready=false;
    if(P.clips.length){
      readiness='还差一项';
      if(!choice)status='可浏览剪辑模板，也可使用推荐模板生成第一版。';
      else if(!smartMusic.active()&&promoMusic.isMissing())status='原配乐已移除，请重新选择配乐或选择不加背景音乐。';
      else if(audio==='workbench'&&!usingNarration()){
        const instructions={
          own:$('naturalVoiceText').value.trim()?'台词已备好，可以继续修改，或选音色生成并试听旁白。':'先写台词，生成并试听旁白，再点击采用。',
          visual:'先点「根据视频推荐台词」，采用一版后生成旁白。',
          template:$('naturalVoiceText').value.trim()?'台词已就绪，可逐镜修改，或生成旁白试听。':'在「解说台词」里按模板写旁白，写好后可以直接改。'
        };
        status=instructions[script];
      }else if(audio==='upload'&&!usingNarration()){
        status='上传客户已经录好的完整旁白，就可以直接合成。';
      }else if(audio==='music'&&!smartMusic.active()&&!P.music&&!P.musicPreset){
        status='选一首背景音乐后，就可以生成无解说的氛围片。';
      }else{
        ready=true;
        readiness='可以生成第一版';
        status='模板已安排镜头结构。生成后可在第二步逐镜修改画面、台词、语气和转场。';
      }
    }
    $('quickMixReadiness').textContent=readiness;
    $('quickMixGenerate').textContent=ready?'生成第一版 →':'继续制作 →';
    $('quickMixStatus').textContent=status;
  }
  function applyGoal(goal){
    const route=routes[goal]||routes.visit;
    P.quickMixGoal=goal;
    if(!operatorCreative?.applyById(route.template,{arrange:true})){
      operatorCreative?.showGroup(route.group);
      quickMix?.refresh();
      toast('模板库正在加载，请稍后再选择“'+route.name+'”。');
      return false;
    }
    operatorCreative.showGroup(route.group);
    toast('已按“'+route.name+'”带出模板、镜头顺序和包装建议。');
    return true;
  }
  function reveal(id,message){
    const el=$(id);
    if($('naturalVoicePanel').contains(el))$('naturalVoicePanel').open=true;
    el.scrollIntoView({block:'center',inline:'nearest'});
    el.focus({preventScroll:true});
    toast(message);
  }
  function setScript(mode){
    if(promoBusy||savingPromo)return toast('作品正在处理，请稍后再选台词来源。');
    const same=mode===naturalVoice.getMode();
    if(!naturalVoice.selectScriptMode(mode))return;
    if(!same)refresh();
    if(mode==='template'){
      if(!preset())browsePromoTemplates();
      else showRewrite();
      return;
    }
    if(P.quickMixAudioMode!=='workbench'){
      return reveal('quickMixAudioModes','要用这份台词生成旁白，请选择「云端配旁白」。');
    }
    if(same){
      if(mode==='visual')reveal('promoRecommendScript','已选看画面写。点「根据视频推荐台词」再开始分析。');
      else reveal('naturalVoiceText','已选自己写台词。可在这里输入或修改台词。');
    }
  }
  function showRewrite(){
    const fields=$('promoTemplateFields');
    const first=fields.querySelector('textarea:enabled');
    const target=first && !fields.hidden ? fields : $('promoRewriteStart');
    if(first && target===fields) fields.tabIndex=-1;
    target.focus({preventScroll:true});
    target.scrollIntoView({block:'center',inline:'nearest'});
  }
  function setAudio(mode){
    if(promoBusy||savingPromo)return toast('作品正在处理，请稍后再选声音方式。');
    if(mode===P.quickMixAudioMode){
      if(mode==='music')return reveal(smartMusic.active()?'promoMusicSmart':'promoMusicPreset','已选只用音乐，可在这里试听或换歌。');
      if(mode==='upload')return reveal('promoVoiceInput','已选上传完整旁白。请选择录好的音频文件。');
      return reveal('naturalVoiceSelect','已选云端配旁白，可在这里选择音色并试听。');
    }
    P.quickMixAudioMode=['workbench','upload','music'].includes(mode)?mode:'workbench';
    if(P.quickMixAudioMode!=='workbench')promoRecorder.reset();
    dirtyPromo();
  }
  function generate(){
    if(promoBusy||savingPromo)return;
    if(!P.clips.length)return focus('promoClipInput','先上传至少一段门店或商品实拍。');
    if(!P.creative&&!applyGoal(P.quickMixGoal||'visit'))return false;
    const audio=P.quickMixAudioMode||'workbench';
    if(audio==='workbench'&&!usingNarration()){
      $('naturalVoicePanel').open=true;
      if(naturalVoice.getMode()==='visual')return focus('promoRecommendScript','先根据视频推荐台词，采用一版后再生成旁白。');
      if(naturalVoice.getMode()==='template'&&!$('naturalVoiceText').value.trim()){
        return focus('promoRewriteStart','按模板写好台词后，即可生成旁白。');
      }
      if(!$('naturalVoiceText').value.trim())return focus('naturalVoiceText','先写人物要说的话，再生成并试听旁白。');
      const unavailable=naturalVoice.unavailableMessage();
      if(unavailable)return focus('naturalVoiceSelect',unavailable);
      return focus('naturalVoiceGenerate','台词已写好。先生成并试听旁白，满意后点击采用。');
    }
    if(audio==='upload'&&!usingNarration())return focus('promoVoiceInput','先上传客户已经录好的完整旁白。');
    if(audio==='music'&&!smartMusic.active()&&!P.music&&!P.musicPreset)return focus('promoMusicPreset','先选择一首背景音乐。');
    $('promoCompose').click();
  }
  scriptButtons.forEach(button=>button.addEventListener('click',()=>setScript(button.dataset.quickmixScript)));
  audioButtons.forEach(button=>button.addEventListener('click',()=>setAudio(button.dataset.quickmixAudio)));
  $('quickMixGenerate').addEventListener('click',generate);
  $('quickMixFineTune').addEventListener('click',()=>{
    if(!P.clips.length)return focus('promoClipInput','先上传至少一段门店或商品实拍。');
    promoStep(1);
  });
  document.addEventListener('input',event=>{
    if(['naturalVoiceText','promoMusicPreset','studioTemplate'].includes(event.target.id))refresh();
  });
  document.addEventListener('change',event=>{
    if(['naturalVoiceText','promoMusicPreset','studioTemplate','naturalVoiceSelect'].includes(event.target.id))refresh();
  });
  window.addEventListener('fangxin:creative-template',event=>{
    const detail=event.detail||{};
    const direct=Object.entries(routes).find(([,route])=>route.template===detail.id);
    P.quickMixGoal=direct?.[0]||detail.goal||P.quickMixGoal||'visit';
    if(detail.manual&&P.quickMixAudioMode==='workbench'&&naturalVoice.getMode()==='own'&&
        !$('naturalVoiceText').value.trim()&&!P.voice&&!P.clips.some(c=>c.speech||c.locked))
      naturalVoice.selectScriptMode('template');
    refresh();
    if(detail.manual&&(detail.musicOnly||(P.quickMixAudioMode==='workbench'&&naturalVoice.getMode()==='template'))){
      $('promoTemplateMore').open=false;
      showRewrite();
    }
  });
  window.addEventListener('fangxin:creative-catalog-ready',refresh);
  return {refresh};
}

quickMix=createQuickMix();

view('home');
window.StudioShell={active:()=>active,toast,
  browseTemplates(){
    if(active!=='home'||!window.StudioPromo.start())return;
    window.FangxinShopFlow?.browseTemplates();promoStep(0);browsePromoTemplates();operatorCreative.showAll();
  },
  canCopy:()=>!hasWork()&&!core.isBusy()&&!promoBusy&&!savingPromo};
const entryParams=new URLSearchParams(location.search);
const entryView=entryParams.get('view');
const requestedProject=entryParams.get('project');
if(!entryView&&/^[a-f0-9]{32}$/.test(requestedProject||'')){
  const openSavedWork=()=>safe(async()=>{
    await loadProjects();
    if(active==='home')await openProject(requestedProject);
  });
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',openSavedWork,{once:true});else openSavedWork();
}else if(entryView==='store'){
  const startStore=()=>$('startPromo').click();
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',startStore,{once:true});else startStore();
}else if(['templates','shots','record-voice'].includes(entryView)){
  const openBookmark=()=>safe(async()=>{
    const initial=P;
    await loadProjects();
    if(P!==initial||active!=='home')return;
    const id=entryParams.get('project');
    if(projects.some(p=>p.id===id&&p.workflow==='promo'))await safe(()=>openProject(id));
    if(active==='home'&&entryView==='templates'){
      // An explicit template bookmark can still browse the catalog before starting a project.
      $('startPromo').click();
      window.FangxinShopFlow?.browseTemplates();
    }
    if(active==='promo'&&!promoBusy){
      if(entryView==='shots')promoStep(P.clips.length?1:0);
      else if(entryView==='record-voice'){
        promoStep(0);
        if(P.quickMixAudioMode!=='workbench') document.querySelector('button[data-quickmix-audio="workbench"]').click();
        $('naturalVoicePanel').open=true;
        $('promoRecordPanel').open=true;
        $('promoRecordTitle').focus({preventScroll:true});
        $('promoRecordPanel').scrollIntoView({block:'center'});
      }
      else {
        promoStep(0);browsePromoTemplates();
        if(entryParams.get('tab')==='recommend')operatorCreative.showGroup('recommend');
        else operatorCreative.showAll();
      }
    }else if(active==='home'&&entryView==='record-voice'){
      toast('请先从「我的作品」打开要录音的门店宣传片。');
    }
  });
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',openBookmark,{once:true});else openBookmark();
}else safe(loadProjects);
})();
