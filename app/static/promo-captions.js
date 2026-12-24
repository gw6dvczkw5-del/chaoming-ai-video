/* Align only the generated promo voice's bound script to the measured ASR timeline. */
(() => {
'use strict';
const fold=c=>(window.FangxinChineseFold?.[c]||c).toLowerCase();
const normalized=text=>[...text].filter(c=>/[\p{L}\p{N}]/u.test(c)).map(fold).join('');
function cueClock(cue,index,words){
 const chars=[...normalized(cue.text)];
 // The worker sends [alphanumeric length, start, end] for each Whisper word.
 // A legacy task only has cue times. Interpolate inside that cue, never across pauses.
 let count=0,last=cue.start;
 const valid=Array.isArray(words)&&words.every(row=>{
   if(!Array.isArray(row))return false;
   const [size,start,end]=row;
   if(!Number.isInteger(size)||size<=0||!Number.isFinite(start)||!Number.isFinite(end)||
      start<last||end<=start||end>cue.end)return false;
   count+=size;last=end;return true;
 })&&count===chars.length;
 const clock=[];
 for(const [size,start,end] of valid?words:[[chars.length,cue.start,cue.end]]){
   const at=i=>Math.round((start+(end-start)*i/size)*1000)/1000;
   for(let i=0;i<size;i++)clock.push({c:chars[clock.length],index,start:at(i),end:at(i+1)});
 }
 // Preserve outer ASR edges even when punctuation has its own time span.
 if(clock.length){clock[0].start=cue.start;clock[clock.length-1].end=cue.end;}
 return clock;
}
function scriptCues(chars,letters,heard,mapping){
 const n=letters.length,edges=[{offset:0,start:heard[0].start}];
 const main=[0],plain=!/[\r\n。！？；!?;，,]/u.test(chars.join(''));
 for(let k=1;k<n;k++){
   const a=letters[k-1].index+1,b=letters[k].index;
   const sep=chars.slice(a,b).join(''),opening=sep.search(/[\r\n“「『《（]/u);
   const left=heard[mapping[k]-1],right=heard[mapping[k]];
   // A short, complete opening line can be missing from the first ASR cue.
   // Only recover it from a bound voice script when the next phrase aligns
   // and there is room for the line before the first measured word.
   if(!left&&right&&mapping[k]===0&&mapping[k+1]===1&&k>=2&&k<=12&&
      /[\r\n。！？!?]/u.test(sep)&&letters[k].c===right.c&&
      letters[k+1]?.c===heard[1]?.c&&right.start>=Math.max(.45,k/8)&&right.start<=k/2+.5){
     edges[0].start=Math.max(0,Math.round((right.start-k/3.5)*1000)/1000);
     edges[k]={offset:opening<0?b:a+opening,end:right.start,start:right.start,measured:true};
     main.push(k);
   }
   if(!left||!right)continue;
   const measured=left.index!==right.index,soft=/[，,：:]/u.test(sep);
   const sentence=/[\r\n。！？；!?;]|\.\s/u.test(sep);
   // When ASR omits a syllable (e.g. 哪儿 → 哪), only the script separator
   // can disambiguate the two positions sharing the same audio boundary.
   if(!sentence&&!soft&&(mapping[k]===mapping[k-1]||mapping[k]===mapping[k+1]))continue;
   edges[k]={offset:opening<0?b:a+opening,end:left.end,start:right.start,measured,soft};
   if(sentence||(measured&&(soft||plain||right.start-left.end>=.6)))main.push(k);
 }
 edges[n]={offset:chars.length,end:heard[heard.length-1].end};
 main.push(n);
 // A short script line may straddle Whisper's length limit. Drop the cut
 // inside the phrase. Longer lines can use a comma or the original ASR cut.
 const cuts=[0];
 function split(a,b){
   if(b-a>18){
     let best=0,cost=Infinity;
     for(let k=a+1;k<b;k++){
       const edge=edges[k];
       if(!edge||(!edge.soft&&!edge.measured))continue;
       const score=Math.abs(k-(a+b)/2)+(edge.soft?0:4);
       if(score<cost){best=k;cost=score;}
     }
     if(best){split(a,best);split(best,b);return;}
   }
   cuts.push(b);
 }
 for(let i=1;i<main.length;i++)split(main[i-1],main[i]);
 // Don't introduce a flash frame when two short clauses share one ASR cue.
 for(let i=1;i<cuts.length&&cuts.length>2;){
   if(edges[cuts[i]].end-edges[cuts[i-1]].start>=.28){i++;continue;}
   const remove=i===cuts.length-1||edges[cuts[i]].measured?i-1:i;
   if(!remove||edges[cuts[remove]].measured){i++;continue;}
   cuts.splice(remove,1);i=Math.max(1,remove);
 }
 return cuts.slice(1).map((k,i)=>{
   const from=edges[cuts[i]],to=edges[k];
   const text=chars.slice(from.offset,to.offset).join('').trim().replace(/[\r\n]+/g,' ');
   return {start:from.start,end:to.end,text};
 });
}
function align(cues,reference,wordTimes){
 const chars=[...reference],letters=[];chars.forEach((c,index)=>{if(/[\p{L}\p{N}]/u.test(c))letters.push({c:fold(c),index});});
 const heard=cues.flatMap((cue,index)=>cueClock(cue,index,wordTimes?.[index]));
 if(!letters.length||!heard.length||letters.length>1000||heard.length>1500)return {cues,corrected:false};
 const n=letters.length,m=heard.length,dp=Array.from({length:n+1},()=>new Uint16Array(m+1));
 for(let i=0;i<=n;i++)dp[i][0]=i;for(let j=0;j<=m;j++)dp[0][j]=j;
 for(let i=1;i<=n;i++)for(let j=1;j<=m;j++)dp[i][j]=Math.min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(letters[i-1].c===heard[j-1].c?0:1));
 if(1-dp[n][m]/Math.max(n,m)<.72)return {cues,corrected:false};
 let i=n,j=m;const mapping=new Array(n);
 while(i||j){if(i&&j&&dp[i][j]===dp[i-1][j-1]+(letters[i-1].c===heard[j-1].c?0:1)){mapping[--i]=--j;}
  else if(i&&dp[i][j]===dp[i-1][j]+1){mapping[--i]=j;}else j--;}
 const result=scriptCues(chars,letters,heard,mapping);
 if(result.some((c,k)=>!(c.end>c.start&&c.start>=(result[k-1]?.end??0)))||
    normalized(result.map(c=>c.text).join(''))!==normalized(reference))return {cues,corrected:false};
 return {cues:result,corrected:true};
}
function srt(cues){const stamp=t=>{const n=Math.round(t*1000);return [Math.floor(n/3600000),Math.floor(n/60000)%60,Math.floor(n/1000)%60].map(x=>String(x).padStart(2,'0')).join(':')+','+String(n%1000).padStart(3,'0');};return cues.map((c,i)=>`${i+1}\n${stamp(c.start)} --> ${stamp(c.end)}\n${c.text}`).join('\n\n')+'\n';}
window.FangxinPromoCaptions={align,srt,create(options){
 const $=id=>document.getElementById(id),enabled=$('promoCaptionsEnabled'),editor=$('promoCaptionSrt'),status=$('promoCaptionStatus');
 let state={},epoch=0,busy=false,legacyTiming=null;
 const check=ticket=>{if(ticket!==epoch)throw Error('作品或包装已改变，本次字幕结果未应用。');};
 const say=text=>{status.textContent=text;options.progress?.(text);};
 function reset(){epoch++;busy=false;legacyTiming=null;state={kind:'promo-captions-v1',enabled:true,source:'',video:'',srt:'',cues:[],job:'',stage:'',editor:'',edited:false};enabled.checked=true;editor.value='';say('默认按最终旁白生成逐句字幕；可展开校对文字和时间。');}
 function getState(){return {cues:state.cues||[],caption_source:state.source||'',srt_url:state.srt||'',caption_basis:JSON.stringify(state)};}
 async function persist(){await options.persist();}
 async function api(payload,ticket=epoch){check(ticket);const response=await fetch('/api/creator/task',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});check(ticket);const data=await response.json();check(ticket);if(!response.ok||!data.ok)throw Error(data.message||'字幕处理失败。');return data;}
 async function wait(id,ticket,label){
  let retries=0;
  for(;;){
   check(ticket);
   let response;
   try{response=await fetch('/api/queue/job/'+encodeURIComponent(id),{cache:'no-store'});}
   catch(error){
    check(ticket);
    if(error.name!=='TypeError'||++retries>2)throw error;
    say(label+' · 连接中断，正在重新查询原任务');
    await new Promise(resolve=>setTimeout(resolve,1200*retries));
    continue;
   }
   retries=0;check(ticket);const data=await response.json();check(ticket);
   if(!response.ok||!data.ok)throw Error(data.message||'字幕任务查询失败，请重试查询。');if(data.status==='completed'){if(!data.result?.ok)throw Error(data.result?.message||'字幕任务未完成。');return data.result;}if(['failed','canceled','interrupted'].includes(data.status)){state.job='';state.stage='';await persist();check(ticket);throw Error(data.result?.message||data.message||'字幕任务未完成。');}say(label+' · '+(data.message||'处理中'));await new Promise(resolve=>setTimeout(resolve,1200));check(ticket);
  }
 }
 async function task(action,payload,ticket){check(ticket);if(!state.job||state.stage!==action){const data=await api({action,...payload},ticket);check(ticket);state.job=data.id;state.stage=action;await persist();check(ticket);}return wait(state.job,ticket,action==='asr'?'正在识别最终旁白与字幕时间':'正在更新字幕与包装');}
 function completedCues(){
   return !!state.video && state.renderedWithSubtitles===true && !!state.cues.length && !state.needsReview && !state.edited;
 }
 function rememberCompleted(main,reference){
   if(/^\/results\/promo-[a-f0-9]{32}\.mp4$/.test(main)&&state.video===main&&completedCues()&&state.packagingBinding===undefined){
     state.packagingBinding=JSON.stringify(options.packaging?.()||{});
   }
   if(!state.timingKey && main && main===state.video && completedCues() && reference
       && normalized(state.cues.map(cue=>cue.text).join(''))===normalized(reference)){
     const restored=state;
     legacyTiming=options.timingKey?.();
     legacyTiming?.then(key=>{if(state===restored && state.video===main && key)state.timingKey=key;});
   }
 }
 async function bindSource(main){
  if(!main||main===state.source||main===state.video)return;
   const ticket=epoch;
   const previous=state.timingKey||await legacyTiming;
   const key=await options.timingKey?.()||'';
   check(ticket);
   const reuse=!!key && previous===key && completedCues();
  const replacing=!!state.source||!!state.video;
   Object.assign(state,{source:main,video:'',srt:'',cues:reuse?state.cues:[],timingKey:key,job:'',stage:'',packagingBinding:'',corrected:reuse&&state.corrected,needsReview:false,renderedWithSubtitles:false});
   legacyTiming=null;
   if(replacing){state.edited=false;state.editor=reuse?srt(state.cues):'';editor.value=state.editor;}
 }
 function packaged(video,withSubtitles){
  const previous=state.renderedWithSubtitles??(state.cues.length>0);
  return !!video&&state.video===video&&previous===withSubtitles&&
    (!withSubtitles||(!state.edited&&!state.needsReview&&state.cues.length>0))&&
    state.packagingBinding===JSON.stringify(options.packaging?.()||{});
 }
 async function run(main,reference,withSubtitles=state.enabled){
  if(busy)throw Error('字幕正在处理，请等当前任务完成。');
  const ticket=epoch,packaging={...(options.packaging?.()||{})},packagingBinding=JSON.stringify(packaging);busy=true;
  try{
   if((main===state.video||main===state.source)&&packaged(state.video,withSubtitles))return {url:state.video,srt_url:state.srt};
   await bindSource(main);check(ticket);
   const source=state.source;
   if(!withSubtitles&&!packaging.title&&!packaging.subtitle)return {url:source,srt_url:''};
   let sourceHash='';
   if(withSubtitles){
   if(state.edited){const parsed=await api({action:'parse_srt',text:editor.value},ticket);check(ticket);state.cues=parsed.cues;state.job='';state.stage='';state.edited=false;state.needsReview=false;}
   if(!state.cues.length){
    const result=await task('asr',reference?{source,promo_word_times:true}:{source},ticket);
    check(ticket);
    const matched=reference?align(result.cues,reference,result.promo_word_times):{cues:result.cues,corrected:false};
    state.cues=matched.cues;state.corrected=matched.corrected;state.needsReview=!!reference&&!matched.corrected;state.job='';state.stage='';
   }
   if(!state.cues.length)throw Error('未识别到清晰旁白，字幕未完成；请检查声音或填写带时间的SRT。');
   editor.value=srt(state.cues);state.editor=editor.value;await persist();check(ticket);
   if(state.needsReview)throw Error('字幕与生成旁白原稿差异较大，请在字幕校对中修正后再更新；未压制错误文字。');
     const verified=await api({action:'verify_cues',source,cues:state.cues},ticket);check(ticket);
     sourceHash=verified.source_hash;
   }
   const inspected=await api({action:'inspect',source},ticket);check(ticket);const ratio=inspected.width===inspected.height?'1:1':inspected.width>inspected.height?'16:9':'9:16';
   if(packagingBinding!==JSON.stringify(options.packaging?.()||{}))throw Error('包装已改变，请重新更新。');
   const rendered=await task('render',{main:source,cues:withSubtitles?state.cues:[],caption_source_hash:sourceHash,ratio,...packaging,sfx:false},ticket);
   check(ticket);if(packagingBinding!==JSON.stringify(options.packaging?.()||{}))throw Error('包装已改变，请重新更新。');state.video=rendered.url;state.srt=withSubtitles?rendered.srt_url:'';state.renderedWithSubtitles=withSubtitles;state.packagingBinding=packagingBinding;state.job='';state.stage='';await persist();check(ticket);
   if(!withSubtitles){say('已应用本片标题与样式。');return {url:state.video,srt_url:''};}
   say('已加入'+state.cues.length+'句字幕'+(state.corrected?'，文字已按这段生成旁白的原稿校正':'，请播放校对识别文字')+'。');return {url:state.video,srt_url:state.srt};
  }catch(error){if(ticket===epoch)say('字幕与包装未完成：'+error.message);throw error;}finally{if(ticket===epoch)busy=false;}
 }
 enabled.onchange=()=>{state.enabled=enabled.checked;options.changed();say(state.enabled?'已开启：下次合成会自动加入旁白字幕。':'已关闭旁白字幕；手动画面文字仍按原设置显示。');};
 editor.oninput=()=>{state.edited=true;state.packagingBinding='';state.editor=editor.value;state.job='';state.stage='';options.changed();};
 return {reset,getState,run,bindSource,async remixed(before,after){if(state.video===before)state.video=after;else await bindSource(after);},rememberCompleted,invalidatePackaging(){epoch++;busy=false;state.packagingBinding='';state.job='';state.stage='';say('包装已更改，点击更新字幕与包装后生成新版本。');},isBusy:()=>busy,isEnabled:()=>state.enabled,hasPackaging:packaged,isReady:video=>state.enabled&&packaged(video,true),
  previewCues(main){return main && enabled.checked && !state.edited && (main===state.video || main===state.source) ? state.cues : [];},
  restore(saved){reset();try{const value=JSON.parse(saved.caption_basis||'null');if(value?.kind==='promo-captions-v1'){state=value;state.cues=Array.isArray(saved.cues)?saved.cues:[];enabled.checked=state.enabled!==false;editor.value=state.editor||srt(state.cues);say(state.job?'上次字幕任务已保存，点击补字幕可继续查询。':state.cues.length?'已恢复'+state.cues.length+'句旁白字幕，可展开校对。':'旁白字幕已开启，成片后自动生成。');}}catch{}},
  setLocked(value){enabled.disabled=value;editor.disabled=value;}
 };
}};
})();
