/* Incoming transitions between two merchant shots. Read media only for a requested preview. */
(() => {
  'use strict';
  const LABELS = Object.freeze({cut:'直接切换', dissolve:'柔和叠化', fadeblack:'淡入淡出至黑', wipeleft:'向左擦除'});
  const HALF_FRAMES = {cut:0, dissolve:5, fadeblack:6, wipeleft:4};
  const normalize = value => Object.hasOwn(LABELS, value) ? value : 'cut';
  const length = clip => Number(clip.use ?? clip.duration) || 0;
  function context(clip) {
    const text = [clip.name, clip.speech, clip.caption].filter(Boolean).join(' ');
    return {
      category:clip.category, text,
      entrance:clip.category==='storefront'||/门头|招牌|门口|店外|正门|门面/.test(text),
      indoors:clip.category==='environment'||/进门|进店|走进|步入|店内|大堂|庭院|院内|餐厅内/.test(text),
      action:clip.category==='process'||/翻炒|出锅|装盘|拉花|操作|打包|讲解|口播/.test(text),
      atmosphere:clip.category==='environment'||/池水|游鱼|水景|绿植|庭院|风景|座位|窗边|灯笼|慢慢|氛围/.test(text)
    };
  }
  function recommend(clips, index) {
    if (!index || !clips[index]) return {id:'cut',reason:'第一镜直接开始。'};
    const from=clips[index-1], to=clips[index];
    const a=context(from), b=context(to);
    if (Math.min(length(from),length(to)) < 1)
      return {id:'cut',reason:'短镜头直接接，细节更容易看清。'};
    if (/第二天|次日|隔天|天黑|天擦黑|夜幕|入夜|到了晚上|傍晚|夜景/.test(b.text) &&
        !/天黑|天擦黑|夜幕|入夜|晚上|傍晚|夜景/.test(a.text))
      return {id:'fadeblack',reason:'后镜的文字提示时间变化，短暂暗下适合交代经过。'};
    if (a.entrance && b.indoors)
      return {id:'wipeleft',reason:'从门头进入店内，可以用擦除带出下一个空间。'};
    if (a.action || b.action || b.category==='product')
      return {id:'cut',reason:'动作或商品细节用直接切换，主体一出现就清楚。'};
    if (b.atmosphere && (a.atmosphere || a.entrance || /慢慢|坐一会/.test(b.text)))
      return {id:'dissolve',reason:'环境与细节之间轻轻叠化，适合慢下来的段落。'};
    return {id:'cut',reason:'两镜关系没有明确线索，直接切换最简洁。'};
  }
  function el(tag,text,cls) {
    const item=document.createElement(tag);
    if (text) item.textContent=text;
    if (cls) item.className=cls;
    return item;
  }
  function button(text) { const b=el('button',text);b.type='button';return b; }
  function frame(video,when,signal) {
    return new Promise((resolve,reject)=>{
      const finish=error=>{
        clearTimeout(timer);
        for(const event of ['loadedmetadata','loadeddata','seeked','error']) video.removeEventListener(event,changed);
        signal.removeEventListener('abort',aborted);
        if(error)reject(error);else resolve(video);
      };
      const aborted=()=>finish(new Error('已关闭预览。'));
      let positioned=false, target=0;
      function changed(event) {
        if(event.type==='error')return finish(new Error('这段素材无法预览，请检查原片。'));
        if(!video.readyState)return;
        if(!positioned){
          positioned=true;
          target=Math.max(0,Math.min(when,video.duration-1/30));
          if(Math.abs(video.currentTime-target)>.004)video.currentTime=target;
        }
        if(!video.seeking && video.readyState>=2 && Math.abs(video.currentTime-target)<.08)finish();
      }
      const timer=setTimeout(()=>finish(new Error('取帧超时，请重试或检查原片。')),10000);
      for(const event of ['loadedmetadata','loadeddata','seeked','error']) video.addEventListener(event,changed);
      signal.addEventListener('abort',aborted,{once:true});
      video.load();
    });
  }
  function fit(ctx,video,w,h) {
    const scale=Math.min(w/video.videoWidth,h/video.videoHeight);
    const vw=video.videoWidth*scale, vh=video.videoHeight*scale;
    ctx.fillStyle='#111';ctx.fillRect(0,0,w,h);
    ctx.drawImage(video,(w-vw)/2,(h-vh)/2,vw,vh);
  }
  function mount(host,{clips,onChange,disabled=false}) {
    const wasOpen=!!host.querySelector('details')?.open;
    host.replaceChildren();
    host.hidden=clips.length<2;
    const details=el('details',null,'promo-transitions');
    const title=el('summary','镜头转场 · '+Math.max(0,clips.length-1)+' 个接点');
    const help=el('p','按素材名称、用途和已填台词推荐。也可单独选择每个接点。','tx-help');
    const apply=button('一键应用推荐'), rows=el('div',null,'tx-rows');
    const note=el('p',null,'tx-note');
    note.setAttribute('role','status');note.hidden=true;
    details.append(title,help,apply,rows,note);host.append(details);details.open=wasOpen;
    let current=null;
    function stop() {
      if(!current)return;
      const run=current;current=null;run.controller.abort();cancelAnimationFrame(run.raf);
      for(const video of run.videos){video.removeAttribute('src');video.load();}
      run.stage.remove();
    }
    details.addEventListener('toggle',()=>{if(!details.open)stop();});
    async function preview(box,i,id){
      stop();
      const a=clips[i-1], b=clips[i], stage=el('div',null,'tx-preview'),canvas=el('canvas');
      const status=el('small','正在读取原片接点…');status.setAttribute('role','status');
      const close=button('收起预览');close.onclick=stop;
      const bar=el('div',null,'tx-preview-bar');bar.append(status,close);stage.append(canvas,bar);box.append(stage);
      const videos=[a,b].map(clip=>{const v=document.createElement('video');v.muted=true;v.playsInline=true;v.preload='auto';v.src=window.WorkbenchMediaPlayback.previewUrl(clip.savedUrl || clip.url);return v;});
      const run={controller:new AbortController(),raf:0,stage,videos};current=run;
      try{
        const [outgoing,incoming]=await Promise.all([
          frame(videos[0],(Number(a.start)||0)+length(a)-1/30,run.controller.signal),
          frame(videos[1],Number(b.start)||0,run.controller.signal)
        ]);
        if(current!==run)return;
        const width=480,height=Math.round(width*Math.min(1.6,Math.max(.55,outgoing.videoHeight/outgoing.videoWidth)));
        canvas.width=width;canvas.height=height;
        const images=[outgoing,incoming].map(video=>{
          const still=document.createElement('canvas');still.width=width;still.height=height;
          fit(still.getContext('2d'),video,width,height);
          video.removeAttribute('src');video.load();return still;
        });
        run.videos=[];
        const ctx=canvas.getContext('2d');
        const duration=2*Math.min(HALF_FRAMES[id],Math.floor(Math.min(length(a),length(b))*30/4))/30;
        const begin=performance.now();
        status.textContent='两镜原片取帧预览 · '+LABELS[id];
        function paint(now){
          if(current!==run)return;
          const t=(now-begin)/1000-.45;
          const progress=duration>0?Math.max(0,Math.min(1,t/duration)):(t>=0?1:0);
          ctx.globalAlpha=1;ctx.drawImage(images[0],0,0);ctx.save();
          if(id==='wipeleft'){
            ctx.beginPath();ctx.rect(width*(1-progress),0,width*progress,height);ctx.clip();
          }else if(id==='fadeblack'){
            ctx.fillStyle='black';ctx.globalAlpha=Math.min(1,2*progress);ctx.fillRect(0,0,width,height);
            ctx.globalAlpha=Math.max(0,2*progress-1);
          }else ctx.globalAlpha=progress;
          ctx.drawImage(images[1],0,0);ctx.restore();
          if(t < duration + .25)run.raf=requestAnimationFrame(paint);
        }
        paint(begin);
      }catch(error){if(current===run)status.textContent=error.message;}
    }
    function refresh(){
      stop();rows.replaceChildren();note.hidden=true;
      const controls=[];
      for(let i=1;i<clips.length;i++){
        const previous=clips[i-1],clip=clips[i], suggested=recommend(clips,i);
        const row=el('div',null,'tx-row'),pair=el('b','镜头 '+i+' → '+(i+1));
        const source=el('small',[previous.name,clip.name].filter(Boolean).join(' → '),'tx-sources');
        const copy=el('div',null,'tx-info');copy.append(pair,source);
        const select=el('select');select.setAttribute('aria-label','镜头 '+i+' 到 '+(i+1)+' 的转场');
        for(const [value,label] of Object.entries(LABELS))select.add(new Option(label,value));
        select.value=normalize(clip.transition);select.disabled=disabled||!!clip.locked;
        const reason=el('small','建议'+LABELS[suggested.id]+'。'+suggested.reason,'tx-reason');
        const tools=el('div',null,'tx-tools');tools.append(select);
        if(previous.url&&clip.url){
          const show=button('预览接点');show.onclick=()=>preview(row,i,select.value);tools.append(show);
        }
        function change(value){
          if(select.disabled||value===normalize(clip.transition))return;
          const result=onChange(i,value);
          if(result===false){select.value=normalize(clip.transition);return;}
          clip.transition=value;select.value=value;stop();
        }
        select.onchange=()=>change(select.value);
        row.append(copy,tools,reason);rows.append(row);controls.push({change,select,suggested});
      }
      apply.disabled=controls.length===0||controls.every(c=>c.select.disabled);
      apply.onclick=()=>{
        let count=0;
        for(const c of controls)if(!c.select.disabled&&c.select.value!==c.suggested.id){c.change(c.suggested.id);count++;}
        note.textContent=count?'已更新 '+count+' 个接点，可继续逐个调整。':'可调整的接点已符合当前推荐。';note.hidden=false;
      };
    }
    refresh();
    return {refresh,stop};
  }
  window.FangxinTransitions={LABELS,normalize,recommend,mount};
})();
