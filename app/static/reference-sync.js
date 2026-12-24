/* Independent creation flow. Opening it never changes a talk draft or promo material. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const routes = [...document.querySelectorAll('[data-open-sync]')];
  const modal = document.createElement('dialog');
  modal.id = 'referenceSync';
  modal.setAttribute('aria-labelledby','rsTitle');
  const paths = {
    original:'M3 4h26v24H3z M4 23l8-9 6 7 4-5 6 7 M23 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
    rain:'M2 24V13h5v11m0-6h5v6m0 0V8h6v16m0-8h6v8m0-12h5v12M3 28h24M6 4 4 8m20-6-2 5m7-3-1 3',
    studio:'M13 11h16v15H13z M5 29l4-10 4 10M9 19V9m-6 3 4-9 8 3 3 6-5 5zM23 20a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
    office:'M4 20V4h24v16M12 4v14m8-14v14M4 12h24M2 22h28M5 22v6m22-6v6m-12-6v6',
    garden:'M3 27h26M7 27V16m18 11V16M2 15q6-1 14-11 8 10 14 11H2M12 27v-7h8v7M16 4V2',
    coast:'M1 17h30M8 17a8 8 0 1 1 16 0M16 2v3M3 7l3 3m20 0 3-3M4 22q3-2 6 0t6 0 6 0 6 0M10 27h12',
    video:'M2 6h20v20H2z M22 13l8-4v14l-8-4z M8 16h8m-4-4v8',
    photo:'M9 12a7 7 0 1 0 14 0 7 7 0 0 0-14 0M4 29a12 10 0 0 1 24 0'
  };
  const icon = key => `<svg viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[key]}"/></svg>`;
  const scenes = [['original','原图场景'],['rain','雨夜江景'],['studio','暖光影棚'],['office','城市办公室'],['garden','庭院茶室'],['coast','海边落日']];
  modal.innerHTML = `
    <div class="rsHead"><div><h2 id="rsTitle">参考视频对口型</h2><p>保留原声和配乐，照片里的人跟着说。</p></div><button type="button" id="rsClose" aria-label="关闭对口型制作">×</button></div>
    <div id="rsEdit">
      <div class="rsFields">
        <div class="rsDrop" id="rsRefBox">
          <label for="rsReference">${icon('video')}<span>选择参考视频<small>4～60 秒，单人说话</small></span>
          <input id="rsReference" type="file" accept=".mp4,.mov,.mkv,.webm,.m4v,video/mp4,video/quicktime"></label>
          <div id="rsRefName" hidden></div><video id="rsListen" controls playsinline preload="metadata" hidden></video>
        </div>
        <div class="rsDrop" id="rsPicBox">
          <label for="rsPhoto">${icon('photo')}<span>选择本人照片<small>面向镜头，嘴部无遮挡</small></span>
          <input id="rsPhoto" type="file" accept=".png,.jpg,.jpeg,.mpo,.webp,.heic,.heif"></label>
          <div id="rsPicName" hidden></div><img id="rsPerson" alt="所选人物照片" hidden>
        </div>
      </div>
      <div class="rsLabel"><b>选择出镜场景</b><span>2K · 9:16 竖屏</span></div>
      <div class="rsScenes" role="group" aria-label="选择出镜场景">
        ${scenes.map(([key,title])=>`<button type="button" data-scene="${key}" aria-pressed="${key==='original'}">${icon(key)}${title}</button>`).join('')}
      </div>
      <label class="rsName">作品名称<input id="rsName" placeholder="原声口播" maxlength="60"></label>
      <p id="rsQuote" role="status"></p>
      <label class="rsCheck"><input id="rsConsent" type="checkbox"><span>我有权使用照片、声音和音乐，同意将照片和分段音频交给视频服务生成。</span></label>
      <button type="button" id="rsStart" class="rsPrimary" disabled>生成对口型视频</button>
    </div>
    <div id="rsJob" hidden>
      <video id="rsResult" playsinline controls hidden></video>
      <p id="rsProgressText" role="status"></p>
      <progress id="rsProgress" max="100" value="0"></progress>
      <div class="rsActions">
        <a id="rsDownload" class="rsPrimary" download data-download-role="原片" hidden>下载原片</a>
        <a id="rsWork" target="_blank" rel="noopener" hidden>打开作品 · 字幕与包装</a>
        <button type="button" id="rsPoll" hidden>重新查询</button>
        <button type="button" id="rsReset" hidden>再做一条</button>
      </div>
    </div>`;
  document.body.append(modal);
  const endpoint = '/api/creator/talk/sync/', savedKey = 'studio:reference:latest';
  let quote = null, token = '', scene = 'original', busy = false, version=0, timer, checking=false;
  const idle = $('rsHomeStatus').textContent;
  const videos = [$('rsListen'), $('rsResult')];
  const pause = () => videos.forEach(el=>el.pause());
  const persist = value => {try {value?localStorage.setItem(savedKey,value):localStorage.removeItem(savedKey);}catch{}};
  async function post(path, data){
    const form = data instanceof FormData;
    const response = await fetch(endpoint+path, {method:'POST',body:form?data:JSON.stringify(data),
      headers:form?{}:{'Content-Type':'application/json'}});
    const result = await response.json();
    if (!result.ok) throw Object.assign(new Error(result.message||'请求未完成。'),{rejected:response.status>=400&&response.status<500});
    return result;
  }
  function setHint(msg,error=false){
    $('rsQuote').textContent = msg;
    $('rsQuote').classList.toggle('rsError',error);
  }
  function buttons(){
    const ready = $('rsReference').files.length && $('rsPhoto').files.length;
    $('rsStart').disabled=!!(busy||checking||!ready||(quote&&!$('rsConsent').checked));
    $('rsStart').textContent = checking?'正在检查素材…':ready&&!quote?'重新检查素材':'生成对口型视频';
  }
  function clearOffer(){
    if(quote)post('discard',{token:quote.token}).catch(()=>{});
    quote=null;
    $('rsConsent').checked=false;
  }
  async function prepare(){
    const n=++version;
    clearOffer();
    const video=$('rsReference').files[0], photo=$('rsPhoto').files[0];
    checking=false;
    if(!video||!photo){
      setHint('选齐两份素材后，自动检查时长并估算费用。');
      return buttons();
    }
    checking=true;
    setHint('正在检查视频原声和照片，暂不计费。');
    buttons();
    try{
      if(video.size+photo.size>350*1024*1024)throw new Error('参考片和照片合计请控制在 350 MB 以内。');
      const data=new FormData();
      data.append('reference',video);data.append('photo',photo);
      const check=await post('prepare',data);
      if(n!==version){post('discard',{token:check.token}).catch(()=>{});return;}
      quote=check;
      setHint(check.customer_estimate || `原片 ${check.duration.toFixed(2)} 秒 · ${check.count} 镜 · 按 ${check.seconds} 秒预估 ¥${(check.amount_fen/100).toFixed(2)}。保留整条原声，默认无字幕。`);
    }catch(e){
      if(n===version)setHint(e.message||'未能读取素材。',true);
    }finally{if(n===version){checking=false;buttons();}}
  }
  for (const [pick,name,preview,box] of [['rsReference','rsRefName','rsListen','rsRefBox'],['rsPhoto','rsPicName','rsPerson','rsPicBox']]){
    const input=$(pick), media=$(preview), zone=$(box);
    input.addEventListener('change',()=>{
      const file=input.files[0];
      if(media.src)URL.revokeObjectURL(media.src);
      media.removeAttribute('src');media.hidden=true;
      $(name).textContent=file?.name||'';$(name).hidden=!file;
      if(file){
        media.hidden=false;
        media.onerror=()=>{media.hidden=true;$(name).textContent=file.name+' · 当前浏览器无法预览，可继续检查';};
        media.src=URL.createObjectURL(file);
      }
      prepare();
    });
    zone.addEventListener('dragover',e=>e.preventDefault());
    zone.addEventListener('drop',e=>{
      e.preventDefault();
      if(busy||e.dataTransfer.files.length!==1)return;
      input.files=e.dataTransfer.files;
      input.dispatchEvent(new Event('change'));
    });
  }
  modal.querySelectorAll('[data-scene]').forEach(b=>b.onclick=()=>{
    scene=b.dataset.scene;
    modal.querySelectorAll('[data-scene]').forEach(other=>other.setAttribute('aria-pressed',String(other===b)));
  });
  $('rsConsent').onchange=buttons;
  function showJob(){
    $('rsEdit').hidden=true;$('rsJob').hidden=false;
    $('rsProgress').hidden=false;
    $('rsProgressText').textContent='正在查询制作进度…';
    $('rsReset').hidden=$('rsPoll').hidden=$('rsDownload').hidden=$('rsWork').hidden=$('rsResult').hidden=true;
    $('rsHomeStatus').textContent='查看本次对口型制作进度';
  }
  const later = delay => {clearTimeout(timer);timer=setTimeout(()=>query(),delay);};
  async function query(start=null){
    const current=token;
    if(!current)return;
    clearTimeout(timer);
    $('rsPoll').hidden=true;
    let data;
    try{
      data=await post(start?'start':'status',start||{token:current});
    }catch(e){
      if(current!==token)return;
      if(start&&e.rejected){
        token='';busy=false;persist('');
        $('rsEdit').hidden=false;$('rsJob').hidden=true;
        $('rsHomeStatus').textContent=idle;
        $('rsConsent').checked=false;
        setHint(e.message,true);buttons();return;
      }
      $('rsProgressText').textContent=e.message+' 请先重新查询，避免重复提交。';
      $('rsPoll').hidden=false;
      later(8000);return;
    }
    if(current!==token)return;
    const done=['completed','failed','interrupted','deleted','missing'].includes(data.status);
    $('rsProgressText').textContent=data.message+(done?'':' 关掉面板后任务仍会继续。');
    $('rsProgress').value=data.progress||0;
    $('rsProgress').hidden=done;
    $('rsReset').hidden=!done;
    $('rsPoll').hidden=data.status!=='missing';
    $('rsHomeStatus').textContent=done?(data.status==='completed'?'已生成 · '+data.name+'　点击查看原片':'查看上次制作结果'):data.message;
    if(data.status==='missing'){
      $('rsReset').textContent='返回检查素材';
    }else if(done){$('rsReset').textContent='再做一条';}
    if(data.preview_url||data.review_url){
      const url=data.preview_url||data.review_url;
      $('rsResult').src=url;$('rsResult').hidden=false;
      const link=$('rsDownload');
      link.href=url;link.hidden=false;link.dataset.workName=data.name||'原声口播';
      link.dataset.downloadRole=data.review_url?'待核对分镜':'原片';
      link.textContent=data.review_url?'下载待核对分镜':'下载原片';
      window.WorkFilenames?.apply(link);
      if(data.project){
        $('rsWork').href=data.work_url||'/?project='+encodeURIComponent(data.project);
        $('rsWork').hidden=false;
      }
    }
    if(!done)later(4000);
    else {busy=false;if(data.status!=='completed')persist('');}
  }
  $('rsStart').onclick=()=>{
    if(busy||checking)return;
    if(!quote)return prepare();
    if(!$('rsConsent').checked)return;
    busy=true;pause();token=quote.token;quote=null;
    persist(token);showJob();
    query({token,scene,name:$('rsName').value.trim()||'原声口播 · '+scenes.find(([k])=>k===scene)[1],consent:true});
  };
  $('rsPoll').onclick=()=>query();
  $('rsReset').onclick=()=>{
    clearTimeout(timer);token='';persist('');busy=false;
    $('rsHomeStatus').textContent=idle;
    pause();$('rsResult').removeAttribute('src');
    $('rsEdit').hidden=false;$('rsJob').hidden=true;
    prepare();
  };
  $('rsClose').onclick=()=>modal.close();
  modal.addEventListener('close',pause);
  const open=()=>{
    if(!modal.open)modal.showModal();
    if(!busy&&!token&&!quote&&!checking)prepare();
  };
  routes.forEach(b=>b.addEventListener('click',open));
  try{token=localStorage.getItem(savedKey)||'';}catch{}
  if(/^[a-f0-9]{32}$/.test(token)){busy=true;showJob();query();}
  else token='';
  if(new URLSearchParams(location.search).get('referenceSync')==='1')open();
})();
