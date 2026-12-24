/* Match measured narration without looping or inventing source footage. */
(() => {
'use strict';
// A long take can be used more than once. Leave the next chosen region intact
// when fitting a longer recording, even when the timeline is out of file order.
function limit(clip,clips) {
 const duration=Number(clip.duration),url=clip.savedUrl||clip.url;
 if(!clip.scene||!url)return duration;
 return clips.reduce((end,c)=>c!==clip&&(c.savedUrl||c.url)===url&&Number(c.start)>Number(clip.start)
    ?Math.min(end,Number(c.start)):end,duration);
}
// Only use the planner's bounds for an untouched auto-cut. A manually chosen
// in-point, a locked take or a legacy project keeps the original timing rules.
function sampled(clip, start) {
 const w=clip.autoWindow;
 if(!w||clip.locked||w.origin!==start||w.length!==Number(clip.use)||
    ![w.start,w.end].every(Number.isFinite)||w.start<0||w.start>start||
    w.end<start+w.length-.001||w.end>Number(clip.duration)+.001)return null;
 return w;
}
function fittedStart(w,start,duration){
 if(!w||start+duration<=w.end+.00001)return start;
 // Back up within the same scene before considering any extra footage.
 return Math.max(w.start,Math.ceil((w.end-duration)*1000-.00001)/1000);
}
function reserved(clips){
 // A later take in the same source may itself move back to fit its line.
 return clips.map(c=>{
   const w=sampled(c,Number(c.start));
   return w?{...c,start:w.start}:c;
 });
}
window.FangxinPromoTiming={scenePlan(clips,lines,seconds){
 if(!Array.isArray(seconds)||seconds.length!==clips.length||lines.length!==clips.length)throw Error('没有完整的逐镜实测时长。');
 let elapsed=0, lastFrame=0;
 const limits=reserved(clips);
 return clips.map((clip,i)=>{
   const length=seconds[i], capacity=limit(limits[i],limits);
   if(!Number.isFinite(length)||length<=0||!Number.isFinite(capacity)||capacity<=0)throw Error('画面或声音时长未就绪。');
   elapsed+=length;
   const frame=Math.round(elapsed*30);
   const duration=(frame-lastFrame)/30;
   lastFrame=frame;
   const requested=Number(lines[i].source_start ?? clip.start ?? 0);
   const start=fittedStart(sampled(clip,requested),requested,duration);
   const remaining=capacity-start;
   if(!Number.isFinite(start)||start<0||duration<.5||duration>30||duration>remaining+.015)throw Error('画面 '+(i+1)+' 从所选起点还可用 '+remaining.toFixed(1)+' 秒，该句需要 '+duration.toFixed(1)+' 秒。请改短该句或调整素材。');
   return {start:Math.floor(start*1000+.000001)/1000,duration};
 });
},plan(clips,seconds){
 if(!Number.isFinite(seconds)||!clips.length||seconds<clips.length*.5)throw Error('旁白太短，无法安排全部素材，请加长台词或减少片段。');
 const limits=reserved(clips);
 const shots=clips.map((clip,i)=>{
   const start=Number(clip.start ?? 0);
   const capacity=Math.floor(Math.min(30,limit(limits[i],limits)-limits[i].start)*1000+.000001);
   if(!Number.isFinite(start)||start<0||!Number.isFinite(capacity)||capacity<500)throw Error('所选起点后的画面不足半秒，请调整素材。');
   const use=Math.round(Number(clip.use)*1000);
   const window=sampled(clip,start);
   const safe=window?Math.min(capacity,Math.floor((window.end-window.start)*1000+.000001)):capacity;
   return {start,window,capacity,safe,use:Number.isFinite(use)&&use>=500?Math.min(use,capacity):capacity};
 });
 // Allocate spare time in fresh footage first. If the audio exceeds the
 // sampled duration keep all that room before extending any shot past it.
 const safeTotal=shots.reduce((sum,shot)=>sum+shot.safe,0);
 if(shots.some(shot=>shot.window)){
   const fits=Math.round(seconds*1000)<=safeTotal;
   for(const shot of shots){
     if(fits)shot.capacity=shot.safe;
     else {
       if(shot.window)shot.start=shot.window.start;
       shot.use=shot.safe;
     }
   }
 }
 const capacity=shots.reduce((sum,shot)=>sum+shot.capacity,0);
 if(seconds*1000>capacity+40)throw Error('旁白长于所选起点后的可用画面，请缩短台词或补充实拍。');
 const target=Math.min(Math.round(seconds*1000),capacity);
 const selected=shots.reduce((sum,shot)=>sum+shot.use,0);
 const change=target-selected;
 const room=change>0?capacity-selected:selected-shots.length*500;
 let accumulatedRoom=0,assigned=0;
 return shots.map(shot=>{
   accumulatedRoom+=change>0?shot.capacity-shot.use:shot.use-500;
   const cumulativeChange=room?Math.round(change*accumulatedRoom/room):0;
   const duration=(shot.use+cumulativeChange-assigned)/1000;
   assigned=cumulativeChange;
   return {start:fittedStart(shot.window,shot.start,duration),duration};
 });
}};
})();
