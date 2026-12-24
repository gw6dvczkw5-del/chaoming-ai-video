/* Account boundary for the shared creator page and the embedded photo editor.
   No maker requests from a customer document, even when its session expires. */
(() => {
  'use strict';
  const embedded = window !== window.parent;
  const outer = embedded ? parent.CustomerStudio : null;
  const account = document.currentScript.dataset.account || outer?.account;
  if (!account) throw new Error('请重新登录创作空间。');
  const prefix = '/customer/studio';
  const base = location.origin;
  const native = window.fetch.bind(window);
  const scoped = /^(?:\/api\/(?!customer\/)|\/(?:uploads|results|voices|static)\/)/;
  function urlFor(input) {
    if (!input || typeof input !== 'string' || input[0]==='#') return input;
    const u = new URL(input, location.href);
    if (u.origin !== base || u.protocol==='blob:') return input;
    if (scoped.test(u.pathname)) return prefix+u.pathname+u.search+u.hash;
    if (u.pathname==='/' && u.searchParams.has('project')) return prefix+u.search+u.hash;
    return input;
  }
  const unmap = value => typeof value==='string' && value.startsWith(prefix+'/') &&
    scoped.test(value.slice(prefix.length)) ? value.slice(prefix.length) : value;
  // Keep the stable source identifier in draft bindings while media elements
  // and download anchors always resolve in the authenticated account.
  for (const [type,prop] of [[HTMLMediaElement,'src'],[HTMLSourceElement,'src'],[HTMLImageElement,'src'],
                            [HTMLVideoElement,'poster'],[HTMLAnchorElement,'href']]) {
    const d=Object.getOwnPropertyDescriptor(type.prototype,prop);
    if(d?.set)Object.defineProperty(type.prototype,prop,{...d,set(value){d.set.call(this,urlFor(value));}});
  }
  const get=Element.prototype.getAttribute, set=Element.prototype.setAttribute;
  const mediaAttr=name=>name==='src'||name==='href'||name==='poster';
  Element.prototype.getAttribute=function(name){
    const v=get.call(this,name);
    return mediaAttr(name)?unmap(v):v;
  };
  Element.prototype.setAttribute=function(name,v){
    return set.call(this,name,mediaAttr(name)?urlFor(v):v);
  };
  for(const area of ['localStorage','sessionStorage']){
    const key='studio.customer.'+account+'.';
    const store=window[area];
    const keys=()=>Object.keys(store).filter(k=>k.startsWith(key));
    const local={
      getItem:k=>store.getItem(key+k),setItem:(k,v)=>store.setItem(key+k,v),
      removeItem:k=>store.removeItem(key+k),clear:()=>keys().forEach(k=>store.removeItem(k)),
      key:i=>keys()[i]?.slice(key.length)??null,get length(){return keys().length;}
    };
    Object.defineProperty(window,area,{value:local,configurable:true});
  }
  const fail=(message,status=400)=>Response.json({ok:false,message},{status});
  function expired(){
    if(embedded)return outer.expired();
    if(document.getElementById('custExpired'))return;
    document.querySelectorAll('audio,video').forEach(m=>m.pause());
    const box=document.createElement('dialog');
    box.id='custExpired';box.className='cust-dialog';
    box.innerHTML='<h2>请重新登录</h2><p>账号已切换或登录已过期。请返回创作空间，重新确认账号。</p><a class="cust-primary" href="/customer">返回登录</a>';
    box.oncancel=e=>e.preventDefault();document.body.append(box);box.showModal();
  }
  function checked(value) {
    const u=new URL(urlFor(value),location.href);
    if(u.protocol==='blob:' && u.origin===base)return u.href;
    if(u.origin===base&&(u.pathname.startsWith(prefix+'/')||u.pathname.startsWith('/api/customer/')))return u.href;
    throw new Error('该操作未向当前账号开放。');
  }
  const open=XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open=function(method,url,...args){
    open.call(this,method,checked(url),...args);
    this.setRequestHeader('X-Studio-Account',account);
    this.addEventListener('load',()=>{if(this.status===401)expired();},{once:true});
  };
  async function direct(path,init={}){
    const target=checked(path);
    if(target.startsWith('blob:'))return native(target,init);
    const headers=new Headers(init.headers);
    headers.set('X-Studio-Account',account);
    const response=await native(target,{...init,headers,cache:'no-store',redirect:'error'});
    if(response.status===401)expired();
    return response;
  }
  async function request(path,init){
    const r=await direct(path,init), data=await r.json();
    if(!r.ok||data.ok===false)throw Object.assign(new Error(data.message||'操作未完成。'),{status:r.status});
    return data;
  }
  const project=()=>window.StudioShell?.active()==='promo'?window.StudioPromo.state().id:window.FangxinCreator?.currentProject()||'';
  let pending;
  async function ensureProject(){
    if(project())return project();
    if(!pending)pending=(async()=>{
      if(window.StudioShell?.active()==='promo')return window.StudioPromo.ensureCustomerProject();
      if(window.StudioShell?.active()!=='talk')throw Error('请先新建或打开作品。');
      await window.FangxinCreator.save(false);
      return window.FangxinCreator.currentProject();
    })().finally(()=>{pending=null;});
    return pending;
  }
  const history=id=>location.assign('/customer?history=1'+(id?'&project='+encodeURIComponent(id):''));
  const ctx={account,project,ensureProject,request,fetch:direct};
  async function studioFetch(input,options={}){
    try{
      if(input instanceof Request){
        const req=new Request(input,options);
        options={method:req.method,headers:req.headers,signal:req.signal,body:req.body?await req.blob():undefined};
        input=req.url;
      }
      const url=new URL(String(input),location.href);
      if(url.protocol==='blob:')return direct(url.href,options);
      const path=url.pathname+url.search;
      if(url.origin!==base)throw Error('仅可访问当前创作空间。');
      if(embedded)return outer.fetch(path,options);
      if(url.pathname==='/api/creator/download-location')return Response.json({ok:false});
      if(url.pathname.startsWith('/api/')&&!url.pathname.startsWith('/api/customer/')){
        const route=url.pathname.startsWith('/api/creator/promo-director/')?
          window.CustomerStudioDirector?.route:window.CustomerStudioJobs?.route;
        if(route){
          const response=await route(path,options,ctx);
          if(response)return response;
        }
      }
      return await direct(path,options);
    }catch(e){
      if(e.name==='AbortError')throw e;
      if(e.status===401)expired();
      return fail(e.message||'暂时无法访问工作台。',e.status>=400&&e.status<=599?e.status:400);
    }
  }
  window.CustomerStudio={...ctx,fetch:studioFetch,history,expired,urlFor};
  window.fetch=studioFetch;
  if(embedded)return;

  const $=id=>document.getElementById(id);
  // Only the account's own, completed promo jobs have editable stems.
  let currentMix;
  window.CustomerStudio.mix=async function(video,save,guard){
    if(currentMix?.video===video)return;
    currentMix?.widget?.destroy();currentMix?.panel?.remove();
    const item=currentMix={video};
    const asset=/^\/results\/promo-([a-f0-9]{32})\.mp4$/.exec(video)?.[1];
    if(!asset||!window.PromoLevels)return;
    const player=$('promoResultVideo');
    try{
      const {job}=await request('/api/creator/mix-source?asset='+asset);
      if(currentMix!==item||!job)return;
      const panel=item.panel=document.createElement('div');
      panel.id='customerPromoMix';player.after(panel);
      item.widget=window.PromoLevels.mount({
        container:panel,player,customer:true,params:()=>({job,asset}),
        canSave:guard,
        onSaved:async data=>{
          try{
            const next=await request('/api/creator/result?job='+job+'&asset='+data.result.asset);
            if(currentMix===item)await save(next.url);
          }catch(error){
            if(currentMix===item)panel.textContent='调音版已保存在任务记录。'+error.message;
          }
        }
      });
    }catch(error){
      if(currentMix===item&&error.status!==401){
        const retry=item.panel=document.createElement('button');
        retry.type='button';retry.textContent='重试加载音量调节';
        retry.onclick=()=>{item.video='';window.CustomerStudio.mix(video,save,guard);};
        player.after(retry);
      }
    }
  };
  function init(){
    document.title='朝明AI · 我的创作空间';
    $('settingsDialog')?.querySelectorAll('a').forEach(link=>link.remove());
    if($('minimaxKey'))$('minimaxKey').disabled=true;
    const clone=$('sampleUpload')?.closest('details');
    if(clone)clone.hidden=true;
    if($('talkRefAI')){
      $('talkRefAI').checked=false;$('talkRefAI').disabled=true;
      $('talkRefAI').closest('label').hidden=true;
      $('talkAnalyze').textContent='分析参考片节奏';
    }
    const nav=document.querySelector('.app-header .studio-nav');
    const accountButton=document.createElement('button');
    accountButton.id='custBalance';accountButton.type='button';accountButton.setAttribute('aria-haspopup','dialog');
    accountButton.textContent='我的账户';nav.append(accountButton);
    const box=document.createElement('dialog');
    box.className='cust-dialog';box.id='custAccount';box.setAttribute('aria-labelledby','custName');
    box.innerHTML='<header><div><small>我的账户</small><h2 id="custName"></h2></div><button type="button" aria-label="关闭账户" id="custClose">×</button></header>'+
      '<section><span id="custUnit">可用积分</span><strong id="custAvailable"></strong><p id="custUsage"></p></section>'+
      '<div id="custLedger"><h3>积分明细</h3><div id="custRows"></div><footer><button id="custPrev">上一页</button><span id="custPage"></span><button id="custNext">下一页</button></footer></div>'+
      '<p id="custError" role="status"></p><footer><a href="/customer?history=1&records=1" id="custHistory">历史作品与任务 →</a><button id="custLogout">退出账号</button></footer>';
    document.body.append(box);
    let page=1, seq=0;
    const points=n=>Number(n||0).toLocaleString('zh-CN')+' 积分';
    const money=n=>'¥'+(Number(n||0)/100).toFixed(2);
    async function ledger(num){
      try{
        const data=await request('/api/customer/ledger?page='+num+'&page_size=5');
        page=data.page||1;
        $('custRows').replaceChildren();
        for(const r of data.items||[]){
          const row=document.createElement('div'),label=document.createElement('span'),amount=document.createElement('b');
          const n=r.event==='consume'?r.spent_delta:r.event==='hold'?r.held_delta:r.available_delta;
          label.textContent=({credit:'入账',hold:'冻结',consume:'消费',release:'返还'}[r.event]||'积分变动')+'　'+new Date(r.created*1000).toLocaleString('zh-CN');
          amount.textContent=points(Math.abs(n));row.append(label,amount);$('custRows').append(row);
        }
        if(!data.items?.length)$('custRows').textContent='暂无积分记录';
        $('custPage').textContent='第 '+page+' 页';$('custPrev').disabled=page<=1;$('custNext').disabled=!data.has_more;
      }catch(e){$('custError').textContent=e.message;}
    }
    async function refresh(){
      const current=++seq;
      try{
        const a=await request('/api/creator/account');
        if(a.account_id!==account){expired();return;}
        if(current!==seq)return;
        const w=a.wallet, byPoints=w.enabled&&w.mode==='points';
        const amount=byPoints?points(w.available_points):money(a.available_fen);
        accountButton.textContent=amount;accountButton.title='我的账户 · '+a.name;
        accountButton.setAttribute('aria-label','我的账户，可用'+amount);
        $('custName').textContent=a.name;$('custUnit').textContent=byPoints?'可用积分':'可用预算';
        $('custAvailable').textContent=amount;$('custUsage').textContent=(byPoints?'冻结 '+points(w.held_points)+' · 已用 '+points(w.spent_points):'预占 '+money(a.held_fen)+' · 已用 '+money(a.estimated_used_fen))+' · 任务 '+a.task_count+' / '+a.task_limit;
        $('custLedger').hidden=!byPoints;$('custError').textContent='';
        if(box.open&&byPoints)await ledger(1);
      }catch(e){$('custError').textContent=e.message;}
    }
    $('custPrev').onclick=()=>ledger(page-1);$('custNext').onclick=()=>ledger(page+1);
    accountButton.onclick=()=>{box.showModal();refresh();};$('custClose').onclick=()=>box.close();
    $('custLogout').onclick=async()=>{
      const b=$('custLogout');b.disabled=true;
      try{
        const p=window.StudioPromo.state(),c=window.FangxinCreator;
        if(p.active==='promo'&&p.busy||p.active==='talk'&&c.isBusy())throw Error('正在处理作品，请稍后再退出。');
        if(p.active==='promo'&&p.dirty&&!(await window.StudioPromo.save()))throw Error('请先保存门店资料和作品。');
        if(p.active==='talk'&&c.isDirty())await c.save(false);
        await request('/api/customer/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
        location.replace('/customer');
      }catch(e){b.disabled=false;$('custError').textContent=e.message;}
    };
    window.addEventListener('customer:jobs',refresh);
    window.addEventListener('pageshow',e=>{if(e.persisted)refresh();});
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
    refresh();
  }
  document.addEventListener('DOMContentLoaded',init);
})();
