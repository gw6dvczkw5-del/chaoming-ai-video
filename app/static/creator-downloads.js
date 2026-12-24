(() => {
  'use strict';
  const byId=id=>document.getElementById(id);
  const defaultHint='如果另选了位置，请以浏览器的下载记录为准。';
  const fallback='请打开浏览器的下载记录，选择「在文件夹中显示」。';
  async function locate(action, data={}){
    try{
      const r=await fetch('/api/creator/download-location',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action,...data})
      });
      if(r.ok)return await r.json();
    }catch{ /* The download belongs to the browser even when the helper is offline. */ }
    return {};
  }

  function createReceipt(parent, after){
    const box=document.createElement('div');
    box.className='wb-download-receipt';
    box.innerHTML='<div role="status" aria-live="polite" aria-atomic="true"><strong></strong><span></span><small></small></div>'+
      '<button type="button" hidden>打开下载文件夹</button>';
    const [label,path,hint,button]=box.querySelectorAll('strong,span,small,button');
    let serial=0,timer,ticket='';
    function target(value=''){
      ticket=value;
      button.textContent=ticket?'打开文件位置':'打开下载文件夹';
      button.title=ticket?'在资源管理器中选中这个文件':'打开系统下载目录';
      button.disabled=false;
    }
    button.onclick=async e=>{
      if(!e.isTrusted||button.disabled)return;
      const key=serial,current=ticket;
      button.disabled=true;
      const result=current?await locate('reveal',{ticket:current}):await locate('open');
      if(key!==serial||current!==ticket||!box.isConnected)return;
      button.disabled=false;
      if(!current){
        if(!result.folder)hint.textContent='文件夹未打开。'+fallback;
      }else if(result.stale){
        target();
        box.removeAttribute('data-found');
        label.textContent='文件已移动或下载记录已失效。';
        path.textContent='';
        hint.textContent=fallback;
      }else{
        hint.textContent=result.revealed?'':'未能定位文件。'+fallback;
      }
    };
    if(after)after.after(box);else parent.append(box);
    function show(name='',size=0,since=Date.now()){
      const key=++serial;
      clearTimeout(timer);
      target();
      button.hidden=true;
      label.textContent=name?'已发起下载 · '+name:'默认下载位置';
      path.textContent='系统「下载」文件夹';
      hint.textContent=defaultHint;
      box.removeAttribute('data-found');
      if(name)box.scrollIntoView({block:'nearest'});
      let attempt=0;
      const waits=[450,1100,2400,5000,10000];
      async function update(){
        if(serial!==key||!box.isConnected)return;
        const check=name&&attempt>0;
        const info=check?await locate('check',{name,size,since}):await locate('location');
        if(serial!==key||!box.isConnected)return;
        button.hidden=!info.folder||!!(name&&!check);
        if(!info.folder){hint.textContent=fallback;return;}
        path.textContent=(name&&!info.found?'系统下载目录 · ':'')+info.folder;
        if(info.found){
          target(info.ticket);
          label.textContent='已在下载文件夹找到';
          path.textContent=info.folder+'\\'+info.found;
          hint.textContent='';
          box.dataset.found='true';
        }else if(name&&attempt<waits.length){
          timer=setTimeout(update,waits[attempt++]);
        }else if(name){
          hint.textContent='还未在此目录找到。'+fallback;
        }
      }
      update();
    }
    return {box,show};
  }

  let delivery;
  function prepare(){
    if(!delivery){
      delivery=createReceipt(null,byId('talkExport'));
      delivery.show();
    }
    return delivery;
  }
  function started(name,size,since){
    prepare().show(name,size,since);
  }
  function reset(){
    if(delivery){delivery.box.remove();delivery=null;}
  }
  window.CreatorDownloads={prepare,started,reset};

  // Observe the original download links. Never cancel the click or initiate another download.
  document.addEventListener('click',event=>{
    if(event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
    const link=event.target.closest('#talkWorkspace a[download][href], #promoResultLinks a[download][href], #hubPlayback a[download][href]');
    if(!link||link.hidden||link.origin!==location.origin||link.getAttribute('aria-disabled')==='true')return;
    let name=link.download||link.pathname.split('/').pop();
    if(!link.download){try{name=decodeURIComponent(name);}catch{return;}}
    if(!name)return;
    if(link.closest('[data-panel="6"]'))return started(name,0,Date.now());
    const parent=link.closest('#projectPreview,#promoResultLinks,#hubPlayback')||link.parentElement;
    parent.querySelector('.wb-download-receipt')?.remove();
    const receipt=createReceipt(parent,link.closest('.result-downloads')||link);
    receipt.show(name);
    const observer=new MutationObserver(()=>{
      if(!receipt.box.isConnected||link.hidden||link.closest('[hidden]')||link.href!==href){
        observer.disconnect();receipt.box.remove();
      }
    });
    const href=link.href;
    for(let el=link;el&&el!==document.body;el=el.parentElement)
      observer.observe(el,{attributes:true,attributeFilter:['href','hidden'],childList:el===receipt.box.parentElement});
  });
})();
