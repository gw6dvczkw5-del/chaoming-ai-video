/* AI copy remains a reviewable suggestion until the user adopts it. */
(() => {
'use strict';
window.FangxinPromoScript={create(options){
 const $=id=>document.getElementById(id),el={start:$('promoRecommendScript'),status:$('promoScriptStatus'),result:$('promoScriptResult'),choices:$('promoScriptChoices'),basis:$('promoScriptBasis'),observations:$('promoScriptObservations'),adopt:$('promoScriptAdopt')};
 let epoch=0,timer,job='',jobBinding='',resultBinding='',draft=null,selected=0,polling=false,locked=false;
 const say=text=>el.status.textContent=text;
 const notify=(stateOnly=true)=>options.onChange({stateOnly});
 const sourceBinding=()=>JSON.stringify(options.sourceSnapshot());
 function update(){el.start.disabled=locked||polling;el.start.textContent=job?(polling?'正在推荐台词…':'继续查询推荐'):'根据视频推荐台词';el.adopt.disabled=locked||!draft||draft.needs_merchant===true||resultBinding!==sourceBinding();}
 async function api(url,payload){const res=await fetch(url,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{cache:'no-store'}),data=await res.json();if(!res.ok||!data.ok){const error=Error(data.message||'台词推荐暂时失败，原文保留。');error.status=res.status;throw error;}return data;}
 const serviceHint=$('promoScriptService')||el.status.nextElementSibling;
 let displayedRoute='',checking;
 function checkVision(){
   if(!checking)checking=api('/api/promo-script/capabilities').then(info=>{
     const service=info.mode==='dashscope'?'百炼视觉模型，按云端用量计费':'本机 Codex，使用当前账号额度';
     const hint=info.ready?'推荐时会保存素材，将抽样画面、可识别的原声文字与门店资料发给'+service+'。锁定镜头后只分析本次取景范围。':info.reason;
     if(serviceHint)serviceHint.textContent=hint||'看图服务暂不可用，可先手写台词。';
     displayedRoute=info.ready?info.vision_fingerprint:'';
     return info;
   }).finally(()=>{checking=null;});
   return checking;
 }
 checkVision().catch(()=>{if(serviceHint)serviceHint.textContent='暂时无法读取看图服务，点击推荐时会重新检查。';});
 function draw(){el.result.hidden=!draft;el.choices.replaceChildren();el.observations.replaceChildren();if(!draft){update();return;}draft.drafts.forEach((item,index)=>{const label=document.createElement('label');label.className='script-draft';const radio=document.createElement('input');radio.type='radio';radio.name='promo-script-draft';radio.value=String(index);radio.checked=index===selected;radio.disabled=locked;radio.onchange=()=>{if(locked)return;selected=index;notify();};const text=document.createElement('span'),title=document.createElement('b'),copy=document.createElement('span');title.textContent=item.label;copy.textContent=item.speech;text.append(title,copy);label.append(radio,text);el.choices.append(label);});el.basis.textContent=draft.basis;for(const item of draft.observations){const li=document.createElement('li');li.textContent='画面'+item.clip+'：'+item.visual;el.observations.append(li);}update();}
 function reset(){epoch++;clearTimeout(timer);job='';jobBinding='';resultBinding='';draft=null;selected=0;polling=false;say('先核对店名与目标时长，再按实拍画面推荐两版台词。');draw();}
 async function poll(ticket){clearTimeout(timer);if(ticket!==epoch||!job)return;polling=true;update();try{const data=await api('/api/queue/job/'+encodeURIComponent(job));if(ticket!==epoch)return;if(['queued','running'].includes(data.status)){say((data.message||'正在分析所选素材，请稍候。')+(data.created?' · 已等待'+Math.max(0,Math.floor(Date.now()/1000-data.created))+'秒':''));timer=setTimeout(()=>poll(ticket),1800);return;}if(data.status==='completed'){const value=data.result;if(!value?.ok||!Array.isArray(value.drafts)||value.drafts.length!==2||!Array.isArray(value.observations))throw Error('推荐结果不完整，原文保留。');const matched=jobBinding===sourceBinding();if(matched&&options.canRecommend?.()!==false&&!options.name?.()&&value.merchant_identification?.certainty==='clear'&&value.merchant_identification.name)options.setDetectedName?.(value.merchant_identification.name);draft={drafts:value.drafts,observations:value.observations,basis:value.basis,seconds:value.seconds,clip_plan:value.clip_plan,merchant_identification:value.merchant_identification,needs_merchant:value.needs_merchant===true};resultBinding=matched?sourceBinding():jobBinding;job='';jobBinding='';selected=0;polling=false;draw();say(draft.needs_merchant?'店名未识别清楚，请在上方填写准确名称后重新推荐。':resultBinding===sourceBinding()?'推荐好了。先核对首句店名，再采用台词与目标时长；实际配音后会按声音时长匹配画面。':'推荐已完成，但视频或商家资料发生变化，请重新推荐；旧文字保留供查看。');notify();return;}if(['failed','canceled','cancelled','interrupted'].includes(data.status)){job='';jobBinding='';polling=false;notify();throw Error(data.result?.message||data.message||'推荐未完成，原台词保留，请重试。');}throw Error('任务状态暂时不可用，请继续查询。');}catch(e){if(ticket!==epoch)return;if(e.status===404){job='';jobBinding='';notify();}polling=false;say(e.message);update();}}
 el.start.onclick=async()=>{
   if(locked||polling||options.canRecommend?.()===false)return;
   if(job)return poll(epoch);
   const ticket=epoch,previous=displayedRoute;
   polling=true;say('正在核对看图服务…');update();
   try{
     const route=await checkVision();
     if(ticket!==epoch)return;
     if(!route.ready||!route.vision_fingerprint)throw Error(route.reason||'请刷新工作台后再推荐台词。');
     if(route.mode==='dashscope'&&previous!==route.vision_fingerprint)throw Error('已切换看图服务，请核对下方用量提示后再点推荐。');
     if(locked||options.canRecommend?.()===false){polling=false;update();return;}
     say('先保存当前视频素材，再分析画面与可识别原声…');
     const sources=await options.prepare();
     if(ticket!==epoch)return;
     if(options.canRecommend?.()===false){polling=false;update();return;}
     const submittedBinding=JSON.stringify(sources);
     const data=await api('/api/promo-script/recommend',{...sources,vision_fingerprint:route.vision_fingerprint});
     if(ticket!==epoch)return;
     job=data.id;jobBinding=submittedBinding;notify();poll(ticket);
   }catch(e){if(ticket!==epoch)return;polling=false;say(e.message);update();}
 };
 el.adopt.onclick=()=>{if(locked||!draft||options.canRecommend?.()===false)return;if(resultBinding!==sourceBinding()){say('素材或商家资料已经改变，请重新推荐后采用。');return;}try{options.adopt(draft.drafts[selected].speech,draft.drafts[selected].clip_plan||draft.clip_plan,draft.drafts[selected].lines);resultBinding=sourceBinding();update();say('已采用台词并匹配目标画面时长。生成旁白后，还会按实际声音长度调整；原旁白需重新试听确认或采用新旁白。');notify();}catch(e){say(e.message);}};
 return {reset,linesFor(text){
   if(!draft||resultBinding!==sourceBinding())return null;
   const match=draft.drafts.find(item=>item.speech===text);
   return match?.lines||null;
 },isCurrent(){return !!draft&&resultBinding===sourceBinding();},acceptTiming(){if(draft){resultBinding=sourceBinding();update();say('画面时长已更新，请在下一步核对画面与台词。');notify();}},setLocked(value){locked=value;update();},sourcesChanged(){update();if(draft&&resultBinding!==sourceBinding())say('视频顺序、选用时长或商家资料已改变，请重新推荐后采用。');},isBusy(){return polling;},
   getState(){return {script_selected:selected,script_job:job,script_binding:jobBinding,script_source_binding:resultBinding,script_drafts:draft?JSON.stringify(draft):''};},
   restore(state){reset();selected=state.script_selected===1?1:0;job=typeof state.script_job==='string'?state.script_job:'';jobBinding=typeof state.script_binding==='string'?state.script_binding:'';resultBinding=typeof state.script_source_binding==='string'?state.script_source_binding:'';try{const saved=JSON.parse(state.script_drafts||'null');if(saved&&Array.isArray(saved.drafts)&&saved.drafts.length===2&&saved.drafts.every(d=>typeof d?.speech==='string'&&typeof d?.label==='string')&&Array.isArray(saved.observations))draft=saved;}catch{}draw();if(job)poll(epoch);else if(draft)say(resultBinding===sourceBinding()?'已恢复推荐台词，可选择采用。':'已恢复旧推荐；素材有变化，请重新推荐。');}
 };
}};
})();
