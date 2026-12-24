/* Producer workspace only. Calls the existing editors for navigation and saves. */
(()=>{
  'use strict';
  const $=id=>document.getElementById(id), shell=window.StudioShell, core=window.FangxinCreator;
  const promo=window.StudioPromo;
  if(!shell||!core||!promo)return;
  const home=$('homeView'), header=document.querySelector('.app-header');
  const storeEntry=['store','templates'].includes(new URLSearchParams(location.search).get('view'));
  const paths={
    home:'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-8H9v8H4a1 1 0 0 1-1-1z',
    store:'M4 11v10h16V11M3 9l2-6h14l2 6a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0zM9 21v-6h6v6',
    media:'M3 8V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM10 10l5 3.5-5 3.5z',
    talk:'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM4 21v-2a6 6 0 0 1 6-5h4a6 6 0 0 1 6 5v2z',
    promo:'M2 9h20v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM3 9 2 5l18-3 1 4zM7 4l3 4m4-5 3 4M10 12l5 3-5 3z',
    templates:'M3 3h8v10H3zM15 3h6v6h-6zM3 17h8v4H3zM15 13h6v8h-6z',
    music:'M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 16a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 9l12-2',
    jobs:'M4 6l1.5 1.5L8 4m3 2h10M4 13l1.5 1.5L8 11m3 2h10M4 20l1.5 1.5L8 18m3 2h10',
    works:'M3 8h18v13H3zM5 4h14M10 12l5 3-5 3z',
    brand:'M12 2l3.1 6.2 6.9 1-5 4.8 1.2 7L12 17.7 5.8 21 7 14 2 9.2l6.9-1z',
    last:'M4 12h16m-6-6 6 6-6 6',play:'M6 3v18l14-9z',copy:'M8 8h13v13H8zM3 16V3h13',
    menu:'M3 5h18M3 12h18M3 19h18',help:'M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0M9 9a3 3 0 0 1 6 0c0 2-3 2-3 5m0 3v.1',
    refresh:'M20 10a8.2 8.2 0 1 0-1 7m1-13v6h-6',close:'M5 5l14 14M5 19 19 5',
    down:'M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5',mic:'M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1M12 18v4'
  };
  function el(tag,cls='',text=''){
    const n=document.createElement(tag);n.className=cls;if(text)n.textContent=text;return n;
  }
  function icon(name){
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.setAttribute('class','hub-icon');
    const p=document.createElementNS(svg.namespaceURI,'path');p.setAttribute('d',paths[name]);svg.append(p);return svg;
  }
  function btn(text,ico,fn,cls='hub-btn'){
    const b=el('button',cls,text);b.type='button';if(ico)b.prepend(icon(ico));
    b.onclick=async()=>{if(b.dataset.wait)return;b.dataset.wait='1';try{await fn(b);}catch(e){shell.toast(e.message);}finally{delete b.dataset.wait;}};
    return b;
  }
  async function request(name,body={}){
    const res=await fetch('/api/creator/hub/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data=await res.json();if(!res.ok||!data.ok)throw Error(data.message||'读取失败，请稍后重试。');return data;
  }
  function modal(id,title){
    const box=el('dialog','hub-modal');box.id=id;box.setAttribute('aria-label',title);
    const top=el('div','hub-modal-top'), close=btn('','close',()=>box.close(),'hub-x');
    close.setAttribute('aria-label','关闭');top.append(el('h2','',title),close);box.append(top);
    box.addEventListener('click',e=>{if(e.target===box){const r=box.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)box.close();}});
    box.addEventListener('close',()=>box.querySelectorAll('audio,video').forEach(v=>v.pause()));
    document.body.append(box);return box;
  }
  const nav=el('nav','hub-rail');nav.id='hubRail';nav.setAttribute('aria-label','创作工具');
  const shade=el('div','hub-shade'), small=matchMedia('(max-width: 800px)');
  const toggle=btn('','menu',()=>drawer(!nav.classList.contains('visible')),'hub-toggle');
  toggle.setAttribute('aria-label','工作台菜单');toggle.setAttribute('aria-controls','hubRail');
  header.prepend(toggle);home.prepend(nav,shade);
  function drawer(on){
    nav.classList.toggle('visible',on);toggle.setAttribute('aria-expanded',String(on));
    nav.inert=small.matches&&!on;
    if(on)nav.querySelector('button')?.focus();else if(nav.contains(document.activeElement))toggle.focus();
  }
  shade.onclick=()=>drawer(false);
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&nav.classList.contains('visible'))drawer(false);});
  const jobButton=btn('任务中心','jobs',openTasks,'hub-top-task');jobButton.id='hubTopTasks';
  const mark=el('span','hub-save');mark.id='hubSaved';mark.setAttribute('role','status');
  header.querySelector('nav').prepend(mark,jobButton);
  const menu=[
    ['home','工作台首页',()=>window.scrollTo({top:0})],
    ['works','我的作品',()=>$('worksButton').click()],
    ['jobs','任务中心',openTasks],
    '创作',
    ['talk','人物口播',()=>$('startTalk').click()],
    ['promo','门店宣传片',()=>$('startPromo').click()],
    '资源',
    ['store','门店档案',()=>promo.start('profile')],
    ['media','素材中心',()=>promo.start('media')],
    ['templates','模板中心',()=>window.LiveEditor.openTemplates()],
    ['music','音乐与音色',openMusic],
    ['brand','门店标识与片尾',()=>window.StudioDelivery.openBrand()]
  ];
  for(const item of menu){
    if(typeof item==='string'){nav.append(el('div','hub-label',item));continue;}
    const [id,title,fn]=item;
    const b=btn(title,id,()=>{drawer(false);return fn();},'hub-link');b.dataset.nav=id;
    if(id==='home')b.setAttribute('aria-current','page');nav.append(b);
  }
  const works=$('worksButton'), back=$('homeButton');
  const first=nav.querySelector('[data-nav=home]'), my=nav.querySelector('[data-nav=works]');
  // Retain the original buttons and event handlers across editor switches and screen sizes.
  const gotoPromo=btn('宣传片剪辑模板','promo',()=>{
    $('leGallery').close();shell.browseTemplates();
  });
  gotoPromo.id='hubPromoTemplates';$('leClose')?.before(gotoPromo);
  function positionNav(){
    gotoPromo.hidden=home.hidden;
    drawer(false);
    const desktop=!small.matches&&!home.hidden;
    first.hidden=my.hidden=desktop;
    if(desktop){
      back.replaceChildren(icon('home'),document.createTextNode('工作台首页'));works.replaceChildren(icon('works'),document.createTextNode('我的作品'));
      nav.prepend(back,works);
    }else{
      back.textContent='开始创作';works.textContent='我的作品';
      $('studioNavTools').before(back,works);
    }
    mark.hidden=!home.hidden;jobButton.hidden=desktop;
    // Direct store/template entries mount after DOMContentLoaded. Avoid a competing home feed.
    if(!home.hidden&&(!storeEntry||document.readyState!=='loading'))queueRefresh();
  }
  const labels={completed:'已完成',original:'已有原片',missing:'待补素材',draft:'草稿',running:'进行中',check:'待核对',failed:'未完成'};
  const tasks=modal('studioTasks','任务中心'), filters=el('div','hub-tabs'), list=el('div','hub-list');
  const refresh=btn('刷新','refresh',()=>load(true));
  tasks.firstChild.lastChild.before(refresh);tasks.append(filters,list);
  let items=[],filter='all',signature='',timeout,seq=0,copying=false,networkError='',errors=0;
  const groups=[['all','全部'],['running','进行中'],['completed','已出片'],['missing','待补素材'],['failed','需处理'],['draft','草稿']];
  const match=(r,k)=>k==='all'||k===r.status||k==='completed'&&r.status==='original'||k==='failed'&&r.status==='check';
  $('hubMore').onclick=openTasks;
  function openTasks(){
    filter='all';signature='';tasks.showModal();renderTasks();load(true);
  }
  function updated(row){
    const date=new Date(row.updated*1000);
    return date.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
  }
  function actionPreview(r){
    const view=modal('hubPlayback',r.name);
    const v=el('video');v.controls=true;v.playsInline=true;
    const actions=el('div','hub-play-actions'), link=el('a','hub-btn hub-dark','下载视频');link.prepend(icon('down'));
    const notice=el('span','hub-sound-name');notice.setAttribute('role','status');
    let activeRole='';
    function choose(src,title){
      if(activeRole===title){
        if(v.error){v.load();notice.textContent='正在重新加载'+title+'…';}
        else notice.textContent='当前预览的是'+title+'。';
        return;
      }
      activeRole=title;notice.textContent='';
      v.src=src;link.href=src;
      link.dataset.workName=r.name|| (r.kind==='promo'?'门店宣传片':'人物口播');
      link.dataset.downloadRole=title==='原片'?'原片':'成片';
      window.WorkFilenames.apply(link);
      for(const b of actions.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.textContent===title));
      view.querySelector('.wb-download-receipt')?.remove();
    }
    if(r.original)actions.append(btn('原片','',()=>choose(r.original,'原片')));
    if(r.final)actions.append(btn('包装成片','',()=>choose(r.final,'包装成片')));
    v.onloadedmetadata=()=>{notice.textContent='';};
    v.onerror=()=>{notice.textContent='视频未能加载，点「'+activeRole+'」重试。';};
    actions.append(notice,link);view.append(v,actions);
    choose(r.final||r.original,r.final?'包装成片':'原片');
    view.onclose=()=>{v.pause();v.removeAttribute('src');v.load();view.remove();};
    view.showModal();v.play().catch(()=>{});
  }
  function media(r){
    const thumb=el('i','hub-thumb');
    thumb.append(icon(r?.kind||'promo'));thumb.setAttribute('aria-hidden','true');
    if(!r?.thumbnail)return thumb;
    const isMovie=/\.(?:mp4|webm|mov|m4v)$/i.test(r.thumbnail);
    const img=el(isMovie?'video':'img');
    if(isMovie){img.muted=true;img.preload='metadata';img.playsInline=true;}
    else img.loading='lazy';
    img.onerror=()=>img.remove();img.src=r.thumbnail+(isMovie?'#t=0.15':'');
    thumb.append(img);return thumb;
  }
  function pill(status){
    const node=el('span','hub-status',labels[status]);node.dataset.status=status;return node;
  }
  function closeLists(){for(const d of [tasks,$('worksDialog')])if(d.open)d.close();}
  async function reuse(r){
    if(copying)return;
    if(!shell.canCopy()){alert('请先保存当前修改，等待制作任务完成后再复制。');return;}
    copying=true;
    try{
      if(r.kind==='promo'){closeLists();await promo.reuse(r.id);}
      else{
        const saved=await request('reuse',{id:r.id,revision:r.revision});
        closeLists();if(!await promo.open(saved.id))return;
        shell.toast('已另存一份，修改台词后再生成，原作保持不变。');
      }
      await load(true);
    }catch(e){alert(e.message);}finally{copying=false;}
  }
  function copyBtn(r){
    const b=btn('再做一条','copy',()=>reuse(r),'hub-btn hub-copy');b.title='沿用素材与设置，另存为新作品';return b;
  }
  function row(r,mini){
    const line=el('div','hub-job'), words=el('div','hub-words'), head=el('div','hub-job-title');
    const title=el('b','',r.name);title.title=r.name;
    head.append(title,pill(r.status));words.append(head);
    const busy=r.status==='running';
    const note=el('small','',r.message||((r.kind==='promo'?'门店宣传片':'人物口播')+' · '+updated(r)));
    note.title=note.textContent;words.append(note);
    if(busy){if(r.progress>0)note.textContent=r.progress+'% · '+note.textContent;const bar=el('progress');bar.max=100;if(r.progress>0)bar.value=r.progress;bar.setAttribute('aria-label','任务进度');words.append(bar);}
    const actions=el('div','hub-actions');
    if(!mini&&r.reusable)actions.append(copyBtn(r));
    if(r.final||r.original){
      const play=btn(mini?'':'播放与下载','play',()=>actionPreview(r),'hub-btn hub-watch');
      play.setAttribute('aria-label','播放与下载 '+r.name);actions.append(play);
    }
    if(r.id&&(!mini||!actions.childElementCount)){
      const action=r.status==='failed'?'检查后重试':r.status==='missing'?'补充素材':busy?'查看进度':'继续编辑';
      actions.append(btn(action,'',()=>{closeLists();return promo.open(r.id);},'hub-btn hub-edit'));
    }
    line.append(words,actions);return line;
  }
  function combined(){
    const current=items.slice();
    for(const b of promo.tasks()){
      const ix=current.findIndex(r=>r.id===b.projectId);
      if(ix<0){
        if(!b.projectId&&['queued','running'].includes(b.status))
          current.push({kind:'promo',status:'running',name:b.name,updated:b.updatedAt/1000,message:b.message,progress:b.progress});
        continue;
      }
      const r=current[ix];
      const time=Number(b.updatedAt)||0, updated=time>1e11?time/1000:time;
      if(updated&&r.updated>updated+2&&b.status!=='running')continue;
      const status=({running:'running',queued:'running',failed:'failed',canceled:'failed',interrupted:'check'})[b.status];
      if(status)current[ix]={...r,status,updated:updated||r.updated,message:b.message||'',progress:b.progress||0,reusable:false};
    }
    return current.sort((a,b)=>Number(b.status==='running')-Number(a.status==='running')||b.updated-a.updated);
  }
  function renderTasks(){
    const rows=combined(), key=JSON.stringify([rows,networkError,filter,errors,tasks.open]);
    if(signature===key)return;signature=key;
    const running=rows.filter(r=>r.status==='running').length;
    for(const b of [jobButton,nav.querySelector('[data-nav=jobs]')]){
      b.querySelector('strong')?.remove();if(running)b.append(el('strong','',String(running)));
    }
    const feed=$('hubFeed');
    feed.replaceChildren();
    if(networkError)feed.append(btn('重新读取任务','refresh',()=>load(true)));
    else if(!rows.length)feed.append(el('p','hub-empty','开始制作后，在这里查看进度和下载成片。'));
    else feed.append(...rows.slice(0,4).map(r=>row(r,true)));
    if(!tasks.open)return;
    const focused=document.activeElement;
    filters.replaceChildren(...groups.map(([k,t])=>{
      const count=rows.filter(r=>match(r,k)).length;
      const tab=btn(t+' '+count,'',()=>{filter=k;renderTasks();},'hub-tab');
      tab.setAttribute('aria-pressed',String(k===filter));tab.dataset.filter=k;return tab;
    }));
    if(focused?.dataset.filter)filters.querySelector('[data-filter='+filter+']')?.focus();
    const y=list.scrollTop;
    list.replaceChildren();
    if(networkError||errors)list.append(el('p','hub-empty',networkError||errors+' 份作品暂时无法读取，请检查作品文件。'));
    for(const r of rows.filter(r=>match(r,filter)))list.append(row(r,false));
    if(!list.childElementCount)list.append(el('p','hub-empty','暂无这类任务。'));
    list.scrollTop=y;
  }

  function decorate(){
    const byId=new Map(items.map(r=>[r.id,r]));
    for(const t of $('recentProjects').querySelectorAll('button.project-tile')){
      const r=byId.get(t.dataset.workId);
      if(!r)continue;
      const key=[r.id,r.status,r.thumbnail,r.updated].join(':');if(t.dataset.hub===key)continue;
      t.dataset.hub=key;
      const meta=el('span','hub-meta');
      meta.append(pill(r.status),el('small','',updated(r)));
      const text=el('span','hub-project-title');
      text.append(el('b','',r.name),meta);
      t.title='继续编辑 · '+r.name;
      t.replaceChildren(media(r),text);
      const parent=t.parentElement.classList.contains('hub-work')?t.parentElement:el('div','hub-work');
      if(parent!==t.parentElement){t.replaceWith(parent);parent.append(t);}
      parent.querySelector('.hub-copy')?.remove();
      if(r.reusable)parent.append(copyBtn(r));
    }
    for(const row of $('worksList').querySelectorAll('.work-item:has(.work-delete)')){
      const r=byId.get(row.dataset.workId);
      if(!r?.reusable||row.querySelector('.hub-copy'))continue;
      row.querySelector('.work-delete').before(copyBtn(r));
    }
  }
  function queueRefresh(){
    clearTimeout(timeout);timeout=setTimeout(()=>load(true),180);
  }
  async function load(force){
    if(!force&&(document.hidden||home.hidden&&!tasks.open))return;
    const mine=++seq;
    try{
      const data=await request('list');if(seq!==mine)return;
      items=data.items;errors=data.errors;networkError='';
      decorate();
      const welcome=$('hubWelcome');
      welcome.hidden=!!items.length||!!errors;
      if(!welcome.hidden&&!welcome.childElementCount){
        welcome.append(icon('help'),el('span','','第一次制作？先建门店档案，之后每条视频都能复用。'),
          btn('新建门店','last',()=>promo.start('profile')));
      }
    }catch{if(seq!==mine)return;networkError='未能刷新任务，当前显示上次读取的记录。';}
    renderTasks();
  }
  const music=modal('hubMusic','音乐与音色'), catalog=el('div','hub-sounds'), sound=el('audio');
  sound.controls=true;
  const bank=el('div','hub-tabs'), now=el('b','hub-sound-name','选择一首试听');
  const handoff=btn('用于新宣传片','last',()=>{
    if(!chosen||home.hidden)return;
    const choice=chosen;
    music.close();
    if(!promo.start('profile'))return;
    const picker=$(choice.voices?'naturalVoiceSelect':'promoMusicPreset');
    const apply=()=>{
      if(shell.active()!=='promo'||promo.state().id)return true;
      if(![...picker.options].some(o=>o.value===choice.key&&!o.disabled))return false;
      if(!choice.voices&&$('promoMusicSingle').getAttribute('aria-pressed')!=='true')$('promoMusicSingle').click();
      picker.value=choice.key;
      picker.dispatchEvent(new Event('change',{bubbles:true}));
      if(picker.value!==choice.key){
        shell.toast('所选声音暂不可用，请在剪辑时重新选择。');
        return true;
      }
      shell.toast('新宣传片已选「'+choice.title+'」，请继续选择门店。');
      return true;
    };
    if(apply())return;
    const watcher=new MutationObserver(()=>{if(apply()){watcher.disconnect();leaving.disconnect();clearTimeout(end);}});
    const reset=()=>{watcher.disconnect();clearTimeout(end);};
    const leaving=new MutationObserver(()=>{if(!home.hidden){reset();leaving.disconnect();}});
    leaving.observe(home,{attributes:true,attributeFilter:['hidden']});
    watcher.observe(picker,{childList:true,subtree:true});
    const end=setTimeout(()=>{
      watcher.disconnect();leaving.disconnect();
      if(!apply())shell.toast('所选声音暂不可用，请在剪辑时重新选择。');
    },4500);
  },'hub-btn hub-dark');
  let chosen=null;
  const chooseBar=el('div','hub-play-actions');
  now.setAttribute('role','status');
  handoff.id='hubUseSound';handoff.hidden=true;
  chooseBar.append(now,handoff);
  music.append(bank,catalog,chooseBar,sound);
  let soundEpoch=0;
  async function openMusic(){
    music.showModal();await soundPage(false,true);
  }
  async function soundPage(voices,opening=false){
    if(!opening&&bank.children[Number(voices)]?.getAttribute('aria-pressed')==='true'&&catalog.childElementCount){
      now.textContent=chosen?'已选「'+chosen.title+'」'+(sound.error?'，请重新点击试听。':'') :
        (voices?'当前是配音试听，点一个音色试听。':'当前是背景音乐，点一首歌试听。');
      return;
    }
    const mine=++soundEpoch;chosen=null;handoff.hidden=true;
    sound.pause();sound.removeAttribute('src');sound.load();
    bank.replaceChildren(btn('背景音乐','music',()=>soundPage(false),'hub-tab'),btn('配音试听','mic',()=>soundPage(true),'hub-tab'),
      btn('管理我的音色','talk',()=>{music.close();$('openVoiceLibrary').click();}));
    bank.children[Number(voices)].setAttribute('aria-pressed','true');
    catalog.textContent='正在读取…';now.textContent=voices?'选择一个音色试听':'选择一首音乐试听';
    try{
      const data=voices?(await window.FangxinPromoBailian.catalog({promo:true})).rows:await window.FangxinMusicPicker.catalog();
      if(mine!==soundEpoch)return;
      catalog.replaceChildren();
      const choose=async(item,b,url,title)=>{
        chosen={voices,title,key:voices?item.key:item.id};handoff.hidden=false;
        sound.pause();
        sound.src=url;now.textContent=title;
        for(const a of catalog.children)a.setAttribute('aria-pressed',String(a===b));
        try{await sound.play();}catch(e){if(e.name!=='AbortError')now.textContent='样音暂时无法播放，请检查文件。';}
      };
      for(const item of data){
        const url=item.preview_url||item.media_url||item.sample_url;
        const title=item.name||item.label||item.display_name||item.id;
        const b=btn(title,'play',b=>choose(item,b,url,title),'hub-sound');
        if(!url){b.disabled=true;b.append(el('small','','暂无样音'));}
        else if(item.scene)b.title=item.scene;
        catalog.append(b);
      }
      if(!data.length)catalog.textContent='暂无可用内容。';
    }catch(e){if(mine===soundEpoch)catalog.textContent=e.message;}
  }
  let priceTable, photoData;
  const voiceQuotes=new Set();
  function voicePoints(output){
    if(!priceTable||!output?.isConnected||output.hidden)return;
    const {amountFen}=window.FangxinPromoBailian.quoteState(output);
    if(!Number.isInteger(amountFen))return;
    const estimate=priceTable.mode==='supplier_fen'?
      Math.ceil(amountFen/priceTable.point_value_fen):priceTable.rates.cloud_narration;
    if(!Number.isInteger(estimate))return;
    let display=output.querySelector('.hub-points');
    if(!display){display=el('small','hub-points');output.append(display);}
    display.textContent='按客户单次配音估算 '+estimate+' 积分 · 制作端不扣客户积分';
  }
  document.addEventListener('voicequotechange',event=>{
    if(event.target instanceof Element){
      voiceQuotes.add(event.target);
      voicePoints(event.target);
    }
  },true);
  async function getRates(){
    if(window.CustomerStudio)return;
    try{priceTable=await request('rates');pricePhoto();pricePromo();voiceQuotes.forEach(voicePoints);}catch{priceTable=null;}
  }
  const photoPrice=el('small','hub-points'),promoPrice=el('small','hub-points');
  $('talkBudget').after(photoPrice);photoPrice.hidden=true;
  function pricePhoto(){
    const info=photoData, budget=$('talkBudget');
    photoPrice.hidden=true;
    if(!priceTable||!info||budget.hidden||budget.textContent!==info.cost||!info.duration)return;
    const resolution=info.resolution==='1080P'?(info.duration>15?'1080_long':'1080'):({'768P':'768','2K':'2k'})[info.resolution];
    const rate=priceTable.rates['h3_'+resolution+'_per_second'];
    const match=info.cost.match(/¥\s*([\d.]+)/);
    const amount=priceTable.mode==='supplier_fen'?(match?Math.ceil(Math.round(Number(match[1])*100)/priceTable.point_value_fen):null):
      (Number.isInteger(rate)?rate*info.duration:null);
    if(Number.isFinite(amount)){
      photoPrice.textContent='按客户积分价估算 '+amount+' 积分 · 制作端不扣客户积分';
      photoPrice.hidden=false;
    }
  }
  function pricePromo(){
    const b=$('promoCompose');
    if(!b||!priceTable)return;
    const value=priceTable.rates.promo;
    if(!Number.isInteger(value)){promoPrice.remove();return;}
    b.after(promoPrice);promoPrice.textContent='客户合成价 '+value+' 积分/次 · 另选的云端配音单独计价';
  }
  window.addEventListener('message',e=>{
    if(e.origin!==location.origin||e.source!==$('photoFrame').contentWindow||e.data?.type!=='h3:studio')return;
    photoData=e.data;pricePhoto();
  });
  // Debounce real edits. Busy editors, stale revisions and empty landing screens never auto-submit.
  let changedAt=0,lastToken='',failed='',saved='',saving=false;
  function touch(){
    changedAt=Date.now();
  }
  for(const event of ['input','change','pointerup','keyup'])document.addEventListener(event,touch,true);
  $('photoFrame').addEventListener('load',()=>{
    const doc=$('photoFrame').contentDocument;
    for(const event of ['input','change','photo:draft-changed'])doc?.addEventListener(event,touch,true);
  });
  function readDraft(){
    const active=shell.active();
    if(active==='talk'){
      const identity=core.identity();
      return {key:'talk-'+identity.epoch,id:identity.id,rev:identity.revision,dirty:core.isDirty(),busy:core.isBusy(),save:()=>core.save(false)};
    }
    if(active==='promo'){
      const p=promo.state();
      if(p.stage!=='edit')return;
      return {key:'promo-'+p.id+'-'+p.merchantId,id:p.id,rev:p.revision,dirty:p.dirty,busy:p.busy||!p.clips,save:promo.save};
    }
  }
  function say(msg,error=false){
    if(mark.textContent!==msg)mark.textContent=msg;
    mark.classList.toggle('hub-warning',error);mark.title=msg;
  }
  async function autosave(){
    if(saving)return;
    const d=readDraft();
    if(!d){lastToken=failed=saved='';say('');return;}
    const token=d.key+'-'+d.rev;
    if(token!==lastToken){
      lastToken=token;failed=saved='';touch();if(!priceTable)getRates();
    }
    if(!d.dirty){say(d.id?'已保存 · 第 '+d.rev+' 版':'');return;}
    if(failed===token){say(saved||'未保存，请手动保存',true);return;}
    if(d.busy||document.querySelector('dialog[open]')||document.hidden){say('有修改待保存');return;}
    if(Date.now()-changedAt<4200){say('等待自动保存');return;}
    saving=true;say('保存中…');
    try{
      const ok=await d.save();
      if(ok!==false)say('草稿已保存');
    }catch(e){
      failed=token;saved='保存失败 · '+(e.message||'请手动保存');say(saved,true);
      shell.toast(saved);
    }finally{saving=false;touch();}
  }
  // Warn on the current subtitle using the rendered text bounds, without moving the user's design.
  const frame=$('leFrame'),caption=$('leCaption'),title=$('leTitle');
  if(frame&&title&&caption){
    const warning=el('div','hub-geometry');warning.hidden=true;warning.setAttribute('role','status');
    $('leControls').querySelector('.le-transport').after(warning);
    let raf=0;
    function geometry(){
      cancelAnimationFrame(raf);raf=requestAnimationFrame(()=>{
        const border=frame.getBoundingClientRect(),t=title.getBoundingClientRect(),c=caption.getBoundingClientRect();
        const clipped=[t,c].some(r=>r.width>0&&(r.left<border.left-1||r.right>border.right+1||r.top<border.top-1||r.bottom>border.bottom+1));
        const overlap=t.width&&c.width&&t.left<c.right&&t.right>c.left&&t.top<c.bottom&&t.bottom>c.top;
        warning.hidden=!clipped&&!overlap;
        if(!warning.hidden)warning.textContent=clipped?'文字超出画面，试着往里拖或调小字号。':'标题和这句字幕重叠了，请上下拖开。';
      });
    }
    const obs=new MutationObserver(geometry);
    for(const n of [title,caption])obs.observe(n,{subtree:true,childList:true,attributes:true,attributeFilter:['style','hidden']});
    new ResizeObserver(geometry).observe(frame);
  }
  const tracker=new MutationObserver(positionNav);
  tracker.observe(home,{attributes:true,attributeFilter:['hidden']});
  small.addEventListener('change',positionNav);
  window.addEventListener('studio:list',()=>{
    decorate();
    if(!storeEntry||tasks.open||$('worksDialog')?.open)queueRefresh();
  });
  window.addEventListener('studio:promo-jobs',()=>{renderTasks();queueRefresh();});
  new MutationObserver(decorate).observe($('worksList'),{childList:true});
  tasks.addEventListener('close',()=>{filter='all';});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){load();if(home.hidden)getRates();}});
  setInterval(autosave,750);
  setInterval(()=>{if(tasks.open||items.some(x=>x.status==='running'))load();},3800);
  positionNav();
})();
