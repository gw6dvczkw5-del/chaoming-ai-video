/* One utterance, one real audio asset. Late results never replace a different draft. */
(() => {
'use strict';
window.FangxinNaturalVoices={create(options){
 const $=id=>document.getElementById(id);
 const el={panel:$('naturalVoicePanel'),select:$('naturalVoiceSelect'),text:$('naturalVoiceText'),style:$('naturalVoiceStyle'),preview:$('naturalVoicePreview'),player:$('naturalVoiceSample'),generate:$('naturalVoiceGenerate'),status:$('naturalVoiceStatus'),note:$('naturalVoiceNote'),count:$('naturalVoiceCount'),old:$('naturalVoicePrevious')};
 let baseVoices=[],voices=[],speaker='',job='',jobBinding='',audioBinding='',timer,epoch=0,locked=false,polling=false,candidate=null,adopting=false;
 let cloudLoading=false,cloudNotice='正在读取云端音色。';
 let minimaxNotice='',keepEmptySpeaker=false;
 let scriptMode='own';
 const modeButtons=document.querySelectorAll('#quickMixScriptModes [data-quickmix-script]');
 const extraStyles = new Set(['happy','excited','curious','warm','relaxed']);
 const performance = window.FangxinVoicePerformance.create($('operatorSentenceTones'), {
   onChange() { edited(); }
 });
 performance.setAvailable(false);
 for (const key of extraStyles) el.style.add(new Option(window.FangxinVoicePerformance.STYLES[key],key));
 const selectedVoice=()=>voices.find(voice=>voice.id===speaker);
 const isMiniMaxId=value=>/^minimax-[A-Za-z0-9_ ()-]{1,96}$/.test(value||'');
 const cloudId=value=>/^(?:owner-[a-f0-9]{32}|bailian-[A-Za-z0-9_.-]{1,120})$/.test(value||'')||isMiniMaxId(value);
 const miniMaxStyles = new Set(['natural','happy','curious']);
 const historicalVoice=()=>!!speaker&&!cloudId(speaker)&&!isCloudVoice();
 const cloudPreset=()=>voices.find(voice=>voice.kind==='operator'&&voice.profile.isPreset);
 const operator=window.FangxinPromoBailian;
 let cloudRows=[],catalogTicket=0,promoOpen=false;
 const isCloudVoice=()=>selectedVoice()?.kind==='operator';
 const isOriginal=voice=>['narration','matrix'].includes(voice?.kind)&&!!voice.preview_url;
 const naturalOption=el.style.querySelector('option[value="natural"]');
 const brightOption=el.style.querySelector('option[value="bright"]');
 const curiousOption=el.style.querySelector('option[value="curious"]');
 const voiceRequest=()=>operator.payload(selectedVoice().profile,el.text.value.trim(),1,el.style.value);
 const isLocalPreset=id=>['Serena','Vivian','Uncle_fu','Dylan'].includes(id);
 const isOriginalId=id=>isLocalPreset(id)||/^matrix-0[1-9]$/.test(id);
 const isLocal=()=>isLocalPreset(speaker);
 const lines=()=>scriptMode==='visual'&&isOriginalId(speaker)
   ?(options.linesFor?.(el.text.value.trim())||null):null;
 const configuredTones=()=>{
   if(!isLocal())return [];
   const state=performance.getState();
   return state.enabled?state.rows:[];
 };
 const originalCloud=voice=>voice?.kind==='operator'&&!!voice.profile.original_voice_id;
 const originalPresetCloud=voice=>originalCloud(voice)&&isLocalPreset(voice.id);
 const originalMoreCloud=voice=>originalCloud(voice)&&!isLocalPreset(voice.id);
 const binding=(legacy=false)=>{
   const key=[el.text.value.trim(),speaker,el.style.value];
   const voice=selectedVoice();
   if(originalCloud(voice)&&!legacy){
     key.push({cloudProfile:voice.profile.id});
     return JSON.stringify(key);
   }
   const picked=configuredTones();
   if(picked.length) key.push({performance:picked.map(row=>[row.text.trim(),row.style])});
   else {
     const sceneLines=lines();
     if(sceneLines)key.push(sceneLines.map(line=>[line.text,line.delivery]));
   }
   return JSON.stringify(key);
 };
 function setMode(value) {
   scriptMode=['visual','template'].includes(value)?value:'own';
   $('promoVisionFields').hidden=scriptMode!=='visual';
   $('promoTemplateScript').hidden=scriptMode!=='template';
   for (const item of document.querySelectorAll('[data-script-vision-only]')) item.hidden=scriptMode!=='visual';
 }
 const say=message=>{el.status.textContent=message;};
 const changed=(stateOnly=false)=>{options.onChange({stateOnly});update();};
 // Build this here as well as using the existing page controls, so a cached page
 // can load the new script without losing the explicit adoption step.
 const candidateBox=document.createElement('section');candidateBox.hidden=true;
 candidateBox.className='natural-voice-candidate';candidateBox.setAttribute('aria-label','本次生成的旁白');
 const candidateTitle=document.createElement('p');
 const candidatePlayer=document.createElement('audio');candidatePlayer.controls=true;candidatePlayer.preload='metadata';candidatePlayer.style.width='100%';
 const candidateNote=document.createElement('p');candidateNote.className='hint';
 const adoptButton=document.createElement('button');adoptButton.type='button';adoptButton.textContent='采用本次旁白';adoptButton.className='primary';
 const discardButton=document.createElement('button');discardButton.type='button';discardButton.textContent='放弃本次结果，保留当前旁白';
 candidateBox.append(candidateTitle,candidatePlayer,candidateNote,adoptButton,discardButton);el.status.after(candidateBox);
 el.preview.textContent='▶ 试听参考样音';
 const quote=document.createElement('p');quote.hidden=true;quote.className='hint';quote.setAttribute('aria-live','polite');el.generate.parentElement.before(quote);
 function clearCandidate(){candidate=null;candidatePlayer.pause();candidatePlayer.removeAttribute('src');candidateBox.hidden=true;}
 function leavePreview(){
   epoch++;
   clearTimeout(timer);
   clearCandidate();
   job='';
   jobBinding='';
   polling=false;
   adopting=false;
 }
 function matchingBinding(saved){return saved===binding()||(isOriginalId(speaker)&&saved===binding(true));}
 function candidateCurrent(){return !!candidate&&matchingBinding(candidate.binding);}
 function update(){
   const voice=selectedVoice(),cloudVoice=isCloudVoice();
   const privateClone=cloudVoice&&!voice.profile.isPreset;
   const miniMax=cloudVoice&&voice.profile.provider==='minimax';
   const missingMiniMax=isMiniMaxId(speaker)&&!voice&&!cloudLoading;
   const missingBailian=speaker==='bailian-longanyang'&&!voice&&!cloudLoading;
   for(const button of modeButtons)button.disabled=locked;
   for(const option of el.style.options){
     const unavailable=miniMax
       ? !miniMaxStyles.has(option.value)&&option.value!==el.style.value
       : extraStyles.has(option.value);
     option.hidden=unavailable;
     option.disabled=unavailable;
   }
   if(privateClone&&!originalCloud(voice)&&extraStyles.has(el.style.value)){
     el.style.value=['happy','excited'].includes(el.style.value)?'bright':'natural';
   }
   performance.sync(el.text.value,el.style.value);
   el.count.textContent=el.text.value.length+' / 500';
   el.preview.disabled=locked||!voice?.preview_url;
   el.preview.hidden=!voice?.preview_url;
   const missingStyle=originalCloud(voice)&&extraStyles.has(el.style.value);
   const canGenerate=!cloudLoading&&cloudVoice&&!missingStyle;
   el.generate.disabled=locked||polling||adopting||!!candidate||(!job&&!canGenerate);
   el.generate.textContent=job?(polling?'正在生成旁白…':'继续查询旁白'):
     isOriginal(voice)?'此音色暂未开通云端配音':'生成旁白，先试听';
   if(candidate)el.generate.textContent='已生成，待试听采用';
   candidateBox.hidden=!candidate;
   candidateTitle.textContent=candidate?(candidateCurrent()?'本次试听 · ':'上一版试听 · ')+(candidate.voice_name||'音色未标明'):'';
   adoptButton.disabled=locked||adopting||!candidateCurrent();
   discardButton.disabled=locked||adopting;
   candidateNote.textContent=!candidate?'':!candidateCurrent()?'文案、音色或逐镜安排已改变，本次结果不能采用。可试听后放弃，重新生成当前版本。':locked?'正在制作，请完成后再采用旁白。':'当前作品仍保留原旁白和画面时长；点击“采用本次旁白”后才会替换。';
   el.select.disabled=locked||(!cloudRows.length&&!voices.some(isOriginal));
   for(const button of privateList.querySelectorAll('button')){
     button.disabled=locked;
     button.setAttribute('aria-pressed',String(button.value===speaker));
   }
   el.text.disabled=locked;
   el.style.disabled=locked||(!privateClone&&!miniMax);
   el.style.closest('label').hidden=!privateClone&&!miniMax;
   naturalOption.textContent=miniMax?'温润自然 · 推荐':'自然聊天 · 推荐';
   brightOption.textContent='门店推荐 · 像当面招呼客人';
   curiousOption.textContent=miniMax?'跟随台词自动表达':window.FangxinVoicePerformance.STYLES.curious;
   operator?.estimate(quote,promoOpen&&cloudVoice&&!missingStyle?voiceRequest():null);
   el.note.textContent=missingStyle?'旧旁白仍可使用。重新生成时，请选择云端支持的说话方式。'
     :cloudVoice?`将使用「${voice.name}」${miniMax?' MiniMax':''}云端配音。试听生成结果后，可选择采用。`
     :missingMiniMax?(minimaxNotice||'MiniMax 暂不可用，请在客户管理中检查 MiniMax 配音配置。')
     :missingBailian?'百炼「阳光男声」暂不可用。请在客户管理中核对百炼语音配置和预设音色，或手动选择其他声音。'
     :isOriginal(voice)?`「${voice.name}」可试听原样音，暂未开通云端配音。`
     :historicalVoice()?'已采用的历史旁白仍可使用。生成新旁白前，请选择已开通的云端音色。':cloudNotice;
 }
 async function api(url,payload){const response=await fetch(url,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'});const data=await response.json();if(!response.ok||!data.ok){const error=Error(data.message||'配音暂时不可用，请稍后重试。');error.status=response.status;throw error;}return data;}
 function select(value){
   speaker=value;
   el.select.value=value;
   el.select.dispatchEvent(new Event('fx:selection'));
   el.player.pause();
   el.player.removeAttribute('src');
   el.player.hidden=true;
   update();
 }
 async function catalog(){
   const results=await Promise.allSettled([
     api('/api/natural-voice/catalog'),
     fetch('/static/reference-voices/catalog.json',{cache:'no-store'}).then(async response=>{
       if(!response.ok)throw Error('参考音色列表暂时无法读取。');
       return response.json();
     })
   ]);
   const [narration,references]=results;
   if(narration.status==='fulfilled'){
     const data=narration.value;
     baseVoices=data.voices.map(voice=>({...voice,kind:voice.kind||'narration'}));
   }
   if(references.status==='fulfilled'){
     const existingIds=new Set(baseVoices.map(voice=>voice.id));
     baseVoices.push(...references.value.voices.filter(voice=>!existingIds.has(voice.id)).map(voice=>({
       ...voice,kind:'reference',preview_url:voice.reference_url
     })));
   }
   setCloudVoices(cloudRows);
   drawVoiceOptions();
   update();
   options.onVoiceOptionsReady?.();
 }
   el.select.onchange=()=>{
     const next=voices.find(voice=>voice.id===el.select.value);
     if(next?.kind!=='operator'&&!isOriginal(next)){
       drawVoiceOptions();update();
       return;
     }
     const switched=next.id!==speaker;
     if(switched&&(job||candidate||polling||adopting))leavePreview();
     if(switched&&(isOriginal(next)||next.profile.isPreset))el.style.value='natural';
     select(next.id);
     drawVoiceOptions();
     changed(true);
     if(isOriginal(next))say('已选择「'+next.name+'」。');
     else if(audioBinding&&!matchingBinding(audioBinding))say('已选择「'+next.name+'」。试听并采用新旁白后，即可用它出片。');
     else say('已选择「'+next.name+'」，可以生成旁白试听。');
   };
 function setCloudVoices(rows){
   const cloud=rows.map(item=>({id:item.key,profile:item,
     name:item.name,kind:'operator',preview_url:item.media_url}));
   const linked=new Set(cloud.filter(originalCloud).map(voice=>voice.id));
   voices=[...cloud,...baseVoices.filter(voice=>!linked.has(voice.id))];
 }
 const privateList=$('promoPrivateVoices');
 function drawPrivateVoices(){
   const saved=voices.filter(voice=>voice.kind==='operator'&&!voice.profile.isPreset&&!originalCloud(voice));
   privateList.replaceChildren();
   privateList.hidden=!saved.length;
   if(!saved.length)return;
   const label=document.createElement('span');
   label.textContent='我的音色';
   privateList.append(label);
   for(const voice of saved){
     const button=document.createElement('button');
     button.type='button';button.textContent=voice.name;button.value=voice.id;
     button.setAttribute('aria-pressed',String(speaker===voice.id));button.disabled=locked;
     button.onclick=()=>{
       if(locked)return;
       if(speaker===voice.id){
         window.StudioShell?.toast('当前已选「'+voice.name+'」。'+(voice.preview_url?'点「试听参考样音」即可试听。':''));
         return;
       }
       el.select.value=voice.id;el.select.onchange();
     };
     privateList.append(button);
   }
 }
 function drawVoiceOptions(){
   drawPrivateVoices();
   el.select.replaceChildren();
   const current=selectedVoice();
   if(!isCloudVoice()&&!isOriginal(current)){
     const label=historicalVoice()?(current?.name||'原音色')+' · 历史旁白'
       :isMiniMaxId(speaker)?'温润男声 · MiniMax 暂不可用'
       :speaker==='bailian-longanyang'?'阳光男声 · 百炼暂不可用'
       :speaker?'已保存的云端音色暂不可用':'选择配音音色';
     const unavailable=new Option(label,speaker);
     unavailable.disabled=true;
     el.select.add(unavailable);
   }
   const groups=[
     ['MiniMax 系统音色',voice=>voice.kind==='operator'&&voice.profile.isPreset&&voice.profile.provider==='minimax'],
     ['云端系统音色',voice=>voice.kind==='operator'&&voice.profile.isPreset&&voice.profile.provider!=='minimax'],
     ['原有预设 · 云端',originalPresetCloud],
     ['更多音色 · 云端',originalMoreCloud],
     ['我的云端音色',voice=>voice.kind==='operator'&&!voice.profile.isPreset&&!originalCloud(voice)],
     ['原有预设 · 仅试听',voice=>isOriginal(voice)&&voice.kind==='narration'],
     ['更多音色 · 仅试听',voice=>isOriginal(voice)&&voice.kind==='matrix']
   ];
   const repeatedNames=new Map();
   for(const voice of voices.filter(voice=>voice.kind==='operator'||isOriginal(voice))){
     repeatedNames.set(voice.name, (repeatedNames.get(voice.name)||0)+1);
   }
   for(const [label,includes] of groups){
     const group=document.createElement('optgroup');
     group.label=label;
     for(const voice of voices.filter(includes)){
       const name=repeatedNames.get(voice.name)>1?voice.name+' · '+label.split(' · ')[0]:voice.name;
       group.append(new Option(name,voice.id));
     }
     if(group.children.length)el.select.append(group);
   }
   el.select.value=speaker;
 }
 el.preview.onclick=()=>{
   const voice=selectedVoice();
   if(!voice?.preview_url||locked)return;
   el.player.src=voice.preview_url;el.player.hidden=false;say('正在试听「'+voice.name+'」的参考样音。');
   el.player.play().catch(()=>{
     if(selectedVoice()?.id===voice.id&&!el.player.hidden)
       say(el.player.error?'样音暂时无法播放，请重试。':'样音已准备好，请点击播放器播放。');
   });
 };
 function adoptionTiming(result) {
   if(!Array.isArray(result.line_seconds))return {};
   const scenes=lines(), picked=configuredTones(), seconds=result.line_seconds;
   if(!picked.length)return {lines:scenes,lineSeconds:seconds};
   if(!Array.isArray(seconds)||seconds.length!==picked.length)return {};
   if(!scenes)return {performanceLines:picked,lineSeconds:seconds};
   // One recommended shot may contain several spoken sentences. Sum only exact
   // boundaries; an unmatched boundary must never move a shot to a guessed time.
   let i=0;
   const sums=[];
   for(const scene of scenes){
     const wanted=scene.text.replace(/\s/g,'');
     let words='',duration=0;
     while(i<picked.length&&words.length<wanted.length){
       words+=picked[i].text.replace(/\s/g,'');
       duration+=seconds[i++];
     }
     if(words!==wanted)return {};
     sums.push(duration);
   }
   return i===picked.length?{lines:scenes,lineSeconds:sums}:{};
 }
 function edited(){
   performance.sync(el.text.value,el.style.value);
   changed();
   if(audioBinding&&!matchingBinding(audioBinding))say('台词或说话方式已修改，重新生成后再采用旁白。');
 }
 el.text.oninput=el.style.onchange=edited;
 function reset(){epoch++;catalogTicket++;clearTimeout(timer);clearCandidate();keepEmptySpeaker=false;job='';jobBinding='';audioBinding='';polling=false;adopting=false;el.text.value='';el.style.value='natural';performance.sync('','natural',[],false);setMode('own');el.old.hidden=true;select('');drawVoiceOptions();say('先生成并试听本次旁白，满意后采用。');update();}
 async function poll(ticket){clearTimeout(timer);if(ticket!==epoch||!job)return;polling=true;update();try{const data=await api('/api/queue/job/'+encodeURIComponent(job));if(ticket!==epoch)return;
   if(['queued','running'].includes(data.status)){say(data.status==='queued'?'正在排队，请稍候。离开前记得保存作品。':historicalVoice()?'正在查询原旁白任务…':'正在生成云端旁白…');timer=setTimeout(()=>poll(ticket),1800);return;}
   if(data.status==='completed'){
     const result=data.result;
     const supported=/^\/results\/natural-(?:[a-f0-9]{64}\.wav|minimax-[a-f0-9]{64}\.mp3)$/.test(result?.url||'');
     if(!result?.ok||!supported||data.artifact_available===false)throw Error('生成的声音已不可用，请重新生成。');
     if(!Number.isFinite(result.duration)||result.duration<=0)throw Error('生成的声音时长无效，请重新查询。');
     candidate={...result,binding:jobBinding};candidatePlayer.src=result.url;el.old.hidden=true;polling=false;
     // Keep the completed job and binding in the existing saved fields. A saved
     // project restores this candidate by GET only; it never generates again.
     say('本次旁白已生成，尚未采用。请试听下方音频，再决定是否替换当前旁白。');changed(true);return;
   }
   if(['failed','canceled','cancelled','interrupted','unknown'].includes(data.status)){job='';jobBinding='';polling=false;changed(true);throw Error(data.status==='interrupted'?'服务重启中断了配音，原录音保留，请重新生成。':data.result?.message||data.message||'旁白生成未成功，原录音保留。');}
   throw Error('未找到旁白任务，可保留文案重新生成。');
 }catch(e){if(ticket!==epoch)return;if(e.status===404){job='';jobBinding='';changed(true);}polling=false;say(e.message);update();}}
 async function adoptCurrent(){
   if(locked||adopting||!candidateCurrent())return;
   const selected=candidate,ticket=epoch;adopting=true;update();
   try{
     const response=await fetch(selected.url);if(!response.ok)throw Error('暂时无法读取本次旁白，请稍后重试。');
     const blob=await response.blob();
     if(ticket!==epoch||candidate!==selected)return;
     if(locked||!matchingBinding(selected.binding)){say('文案、音色或制作状态已改变，本次旁白未采用。');return;}
     if(!blob.size)throw Error('本次旁白文件为空，未替换当前声音。');
     const miniMax=selected.url.endsWith('.mp3');
     const name=String(selected.voice_name||'本次旁白')+(miniMax?'.mp3':'.wav');
     const plan=adoptionTiming(selected);
     const file=new File([blob],name,{type:miniMax?'audio/mpeg':'audio/wav'});
     options.onAdopt({file,name,duration:selected.duration,...plan,scriptMode});
     audioBinding=selected.binding;job='';jobBinding='';clearCandidate();
     say('已采用本次旁白 · '+selected.duration.toFixed(1)+'秒。请核对画面与声音后继续。');changed(true);
   }catch(error){if(ticket===epoch)say(error.message||'采用未完成，当前旁白保留。');}
   finally{if(ticket===epoch){adopting=false;update();}}
 };
 adoptButton.onclick=adoptCurrent;
 discardButton.onclick=()=>{if(locked||adopting||!candidate)return;leavePreview();say('已放弃本次结果，当前作品的旁白和画面时长未改变。');changed(true);};
 async function generateCurrent(){
   if(locked||polling||adopting||candidate)return;
   if(job)return poll(epoch);
   if(cloudLoading||!isCloudVoice())return;
   if(!el.text.value.trim()){say('先填写要说的话，再生成旁白。');el.text.focus();return;}
   const ticket=epoch,requestBinding=binding(),cloudPayload=voiceRequest();
   polling=true;el.old.hidden=true;say('正在提交云端旁白…');update();
   try{
     const request=operator.withQuote(quote,cloudPayload);
     let data;
     try{data=await api(operator.endpoint,request);}
     catch(error){if(ticket===epoch&&binding()===requestBinding)operator.renew(quote,cloudPayload);throw error;}
     if(ticket!==epoch)return;
     job=data.id;jobBinding=requestBinding;changed(true);poll(ticket);
   }catch(error){if(ticket===epoch){polling=false;say(error.message);update();}}
 };
 el.generate.onclick=generateCurrent;
 // Batch versions use the same signed quote, voice binding and adoption checks as a manual take.
 async function generateForBatch(expected,persist){
   const ticket=epoch,started=Date.now();
   const pause=()=>new Promise(resolve=>setTimeout(resolve,160));
   const check=()=>{
     if(ticket!==epoch||locked||!expected||speaker!==expected)
       throw Error('作品或音色已更改，已停止后续配音。');
   };
   check();
   if(job||candidate||polling||adopting||!el.text.value.trim())throw Error('请先核对当前台词和旁白任务。');
   while(cloudLoading){
     if(Date.now()-started>20000)throw Error('读取音色超时，未提交配音。');
     await pause();check();
   }
   if(!isCloudVoice())throw Error(el.note.textContent||'所选音色暂时不能生成，请先选择可用的云端音色。');
   update();
   while(!Number.isInteger(operator.quoteState(quote).amountFen)){
     if(operator.quoteState(quote).failed||Date.now()-started>30000)throw Error(quote.textContent||'未能取得配音报价。');
     await pause();check();
   }
   await generateCurrent();
   check();
   if(job)await persist();
   while(polling){
     if(Date.now()-started>600000)throw Error('旁白还在处理，已停止后续版本。请在本作品查询任务。');
     await pause();check();
   }
   if(!candidateCurrent())throw Error(el.status.textContent||'旁白生成没有完成。');
   await adoptCurrent();
   check();
   if(!audioBinding||candidate||job)throw Error(el.status.textContent||'未采用本次旁白。');
 }
 async function enterPromo(profileId,canSelect){
   promoOpen=true;
   const ticket=++catalogTicket;
   cloudLoading=true;
   cloudNotice='正在读取云端音色。';
   update();
   try{
     const {rows,defaultVoiceKey,minimaxNotice:notice}=await operator.catalog({promo:true});
     if(ticket!==catalogTicket)return false;
     minimaxNotice=notice;
     cloudRows=rows;
     setCloudVoices(rows);
     cloudLoading=false;
     const requested=profileId&&rows.find(voice=>!voice.isPreset&&voice.id===profileId);
     const preset=cloudPreset();
     cloudNotice=rows.length?'请从配音声音中选择可用的云端音色。'
       :'云端配音暂未配置，请在客户管理中检查百炼设置。';
     if(!speaker&&!keepEmptySpeaker)speaker=defaultVoiceKey||preset?.id||'';
     drawVoiceOptions();
     if(requested&&canSelect?.()&&!locked){
       el.select.value=requested.key;el.select.onchange();
     }
     update();
     options.onVoiceOptionsReady?.();
     return !!requested&&speaker===requested.key;
   }catch(error){
     if(ticket===catalogTicket){
       cloudRows=[];
       setCloudVoices([]);
       cloudLoading=false;
       minimaxNotice='';
       cloudNotice='云端音色暂时无法加载，请重新打开工作台。';
       drawVoiceOptions();
       update();
     }
     return false;
   }
 }
 catalog();update();
 function shotDraft(texts, index) {
   const compact = value => value.replace(/\s+/gu, '');
   const matches = !el.text.value.trim() || compact(texts.join('')) === compact(el.text.value);
   const saved = performance.getState();
   const rows = saved.rows;
   const before = compact(texts.slice(0, index).join('')).length;
   const end = before + compact(texts[index] || '').length;
   let position = 0;
   const selected = rows.filter(row => {
     const start = position;
     position += compact(row.text).length;
     return start >= before && position <= end && position > start;
   });
   const styles = new Set(selected.map(row => row.style));
   return {matches, selected, rows, showTone:false, canTone:false,
     tone:saved.enabled ? (styles.size === 1 ? selected[0].style : '') : el.style.value};
 }
 return {
   reset,enterPromo,getMode:()=>scriptMode,
   selectScriptMode(mode){
     if(locked||!['own','template','visual'].includes(mode))return false;
     if(mode!==scriptMode){
       setMode(mode);
       changed(true);
     }
     return true;
   },
   shotDraft,
   editShotText(texts, index, text) {
     const draft = shotDraft(texts, index);
     if (locked || !draft.matches) return false;
     const next = texts.slice();
     next[index] = text;
     const script = next.filter(line => line.trim()).join('\n');
     if (script.length > el.text.maxLength) return false;
     const saved = performance.getState();
     const rows = saved.rows.slice();
     if (draft.selected.length) {
       const first = draft.rows.indexOf(draft.selected[0]);
       const replacements = window.FangxinVoicePerformance.split(text).map((part,i) => ({
         text:part, style:draft.selected[Math.min(i, draft.selected.length-1)].style
       }));
       rows.splice(first, draft.selected.length, ...replacements);
     }
     setMode('own');
     el.text.value = script;
     performance.sync(script, el.style.value, rows, saved.enabled);
     edited();
     return true;
   },
   editShotTone(texts, index, tone) {
     const draft = shotDraft(texts, index);
     if (locked || !draft.canTone || !Object.hasOwn(window.FangxinVoicePerformance.STYLES,tone)) return false;
     const rows = draft.rows.map(row => ({...row, style:draft.selected.includes(row) ? tone : row.style}));
     performance.sync(el.text.value, el.style.value, rows, true);
     edited();
     return true;
   },
   leavePromo(){promoOpen=false;catalogTicket++;el.player.pause();operator.estimate(quote,null);},
   setText(text,{mode,focus=true}={}){
     // A newly adopted recommendation already has scene-specific direction.
     // Let it speak that way until the author chooses per-sentence overrides.
     if(scriptMode==='visual'&&el.text.value.trim()!==text.trim())performance.sync(text,el.style.value,[],false);
     if(mode)setMode(mode);
     el.text.value=text;el.text.oninput();if(focus)el.text.focus();
   },
   detach(){leavePreview();audioBinding='';say('已使用上传的客户原声；之后生成的旁白需试听并点击采用才会替换它。');changed(true);},
   setLocked(value){locked=value;update();},
   validate(){
     if(candidate)return '本次旁白尚未采用，请先试听并采用，或放弃本次结果以保留当前旁白。';
     if(job)return '旁白仍在生成，请等待完成或上传已有录音。';
     if(!audioBinding||matchingBinding(audioBinding))return '';
     // Existing recommended scripts can lose a clip binding after trimming.
     // Only that older format can reuse its base voice binding.
     try{
       const saved=JSON.parse(audioBinding);
       // Early MiniMax projects stored the same preset both in the UI id and in cloudProfile.
       const baseMatches=Array.isArray(saved)&&JSON.stringify(saved.slice(0,3))===JSON.stringify([el.text.value.trim(),speaker,el.style.value]);
       if(baseMatches&&isMiniMaxId(speaker)&&saved.length===4&&Object.keys(saved[3]||{}).length===1
          &&saved[3]?.cloudProfile===speaker.slice('minimax-'.length))return '';
       const legacyScene=Array.isArray(saved[3])||saved.length===3;
       if(legacyScene&&!configuredTones().length&&(!lines()||saved.length===3)
          &&baseMatches)return '';
     }catch{}
     return '台词、音色或逐句语气已经更改，请重新生成并采用旁白。';
   },
   generateForBatch,
   cloudChoices:()=>voices.filter(v=>v.kind==='operator').map(v=>v.id),
   isBusy(){return polling||adopting;},
   unavailableMessage(){return isCloudVoice()||job||candidate?'':el.note.textContent;},
   getState(){return {script_mode:scriptMode,voice_performance:JSON.stringify(performance.getState()),voice_text:el.text.value,voice_speaker:speaker,voice_style:el.style.value,voice_job:job,voice_binding:jobBinding,voice_audio_binding:audioBinding};},
   restore(state,hasGeneratedAudio=false){
     reset();
     setMode(state.script_mode||(state.script_fit_timing||state.script_job||state.script_drafts?'visual':'own'));
     el.text.value=state.voice_text||'';
     el.style.value=Object.hasOwn(window.FangxinVoicePerformance.STYLES,state.voice_style)?state.voice_style:'natural';
     let saved;
     try{saved=JSON.parse(state.voice_performance||'{}');}catch{}
     performance.sync(el.text.value,el.style.value,saved?.rows||[],saved?.enabled===true);
     audioBinding=state.voice_audio_binding||'';job=state.voice_job||'';jobBinding=state.voice_binding||'';
     // A saved project with no voice is still a saved choice. Only new projects inherit defaults.
     const keepPrevious=cloudId(state.voice_speaker)||isOriginalId(state.voice_speaker)||audioBinding||job||hasGeneratedAudio;
     keepEmptySpeaker=!state.voice_speaker||!keepPrevious;
     select(keepPrevious?state.voice_speaker||'':'');
     drawVoiceOptions();
     update();
     if(job){say('正在查询已保存的旁白任务…');poll(epoch);}
     else if(audioBinding)say('已恢复生成旁白的文案与音色，可播放上方录音。');
   }
 };
}};
})();
