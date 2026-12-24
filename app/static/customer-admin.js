(() => {
  'use strict';
  const $=id=>document.getElementById(id),node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  let editing='',reviewing='',resolving='',locked=true,accountData=[],accountConfirmation=null;
  const requests=new Set();
  let walletOwner='',walletLedgerPage=1,walletLedgerHasMore=false;
  const priceKeys=['narration','promo','script','captions','caption_render','cloud_narration','voice_clone','h3_768_per_second','h3_1080_per_second','h3_1080_long_per_second','h3_2k_per_second'];
  const localPriceKeys=['narration','promo','script','captions','caption_render'];
  let savedPricing=null;
  const points=n=>Number(n||0).toLocaleString('zh-CN')+' 积分';
  const clearLogin=node('button','清除客户登录');clearLogin.type='button';clearLogin.hidden=true;$('status').after(clearLogin);
  const yuan=fen=>(fen/100).toFixed(2);
  function message(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
  function showReviewStatus(text,error=false){
    const status=$('reviewLoadStatus');
    status.textContent=text;
    status.classList.toggle('error',error);
  }
function lockForms(value){locked=value;$('apiCenter').hidden=value;document.querySelectorAll('form input,form select,form textarea,form button').forEach(n=>n.disabled=value);$('accountFilter').disabled=value;if(value){resetOperations();if($('accountConfirmDialog').open)$('accountConfirmDialog').close('cancel');accountData=[];$('accounts').replaceChildren();$('reviewAccounts').replaceChildren();$('reviewCount').textContent='未加载';$('pending').replaceChildren();$('loginCode').textContent='';$('newCode').hidden=true;configsLoaded=false;savedH3=null;savedServices=null;$('liveRoute').textContent='登录客户管理后台后可查看 API 配置。';serviceGroups.forEach(k=>{$('state_'+k).textContent='待载入';$('result_'+k).textContent='';});$('apiKey').value='';$('writerKey').value='';$('copyKey').value='';$('ttsKey').value='';h3Profiles={};walletOwner='';$('adminLedger').replaceChildren();if($('walletDialog').open)$('walletDialog').close();}}
  function needsLogin(){lockForms(true);$('supplierBudgets').hidden=true;$('supplierBudgetList').replaceChildren();$('priceAutoSummary').hidden=true;$('priceCloudList').replaceChildren();$('priceRouteInfo').textContent='';savedPricing=null;const note='管理页面未登录或会话已失效。请双击桌面“朝明AI 客户管理”重新打开，再查看待审核申请。';showReviewStatus(note,true);message(note,true);clearLogin.hidden=false;}
  async function api(path,p){const r=await fetch('/api/customers/'+path,{cache:'no-store',method:p===undefined?'GET':'POST',headers:p===undefined?{}:{'Content-Type':'application/json'},body:p===undefined?undefined:JSON.stringify(p)}),d=await r.json();if(!r.ok||!d.ok){const e=new Error((d.message||'操作未完成')+(d.request_id?'\n错误编号：'+d.request_id:''));e.status=r.status;e.request_id=d.request_id||'';throw e;}return d;}
  async function act(fn){try{await fn();}catch(e){if(e.status===401||e.status===403)needsLogin();else message(e.message,true);}}
  async function once(name,fn){if(locked||requests.has(name))return;requests.add(name);const form=$(name);if(form)form.querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=true);try{await fn();}finally{requests.delete(name);if(form)form.querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=locked);creditType();}}
  function showCode(code,name){$('loginCode').textContent=(name?name+'\n':'')+code;$('newCode').hidden=false;}
  function accountStatus(account){return account.status||'approved';}
  const localAdmin=['127.0.0.1','localhost','[::1]','::1'].includes(location.hostname);
  let opsTimer, opsRequest=0, adminEpoch=0, operation=null, backupPending=false;
  const localTime=unix=>new Date(unix*1000).toLocaleString('zh-CN',{hour12:false});
  function resetOperations(){
    adminEpoch++;
    opsRequest++;
    clearTimeout(opsTimer);
    operation=null;
    backupPending=false;
    $('operationsLink').hidden=$('customerOperations').hidden=$('opsDetails').hidden=true;
    $('opsUpdated').textContent=$('opsNotice').textContent=$('backupState').textContent='';
    clearInvite();
  }
  function clearInvite(){
    $('inviteCode').textContent=$('inviteAccount').textContent=$('inviteExpiry').textContent='';
    if($('publicInviteDialog').open)$('publicInviteDialog').close();
  }
  $('closeInvite').onclick=clearInvite;
  $('publicInviteDialog').addEventListener('close',clearInvite);
  $('publicInviteDialog').addEventListener('cancel',event=>{event.preventDefault();clearInvite();});
  function canInvite(account){
    return localAdmin && !locked && account?.status==='approved' && !!account.enabled && !account.deleted_at;
  }
  async function publicAccess(a,revoke,trigger){
    if(!canInvite(a))return;
    const epoch=adminEpoch;
    const title=revoke?'撤销公网访问':'签发公网邀请码';
    const name=a.name+(a.phone?' · '+a.phone:'');
    const effect=revoke?'旧邀请码将作废，已登录的公网客户会退出。':
      '新码 24 小时内可用一次，会替换旧码并退出该客户现有的公网登录。公网访问需独立部署。';
    if(!await confirmAccountAction({title,message:name+'。'+effect+'本机登录不受影响。',
      confirmLabel:revoke?'确认撤销':'确认签发',danger:revoke},trigger))return;
    if(epoch!==adminEpoch||!canInvite(accountData.find(item=>item.id===a.id)))return;
    let result;
    try{
      result=await api(revoke?'public-revoke':'public-invite',{id:a.id,confirmed:true});
    }catch(error){
      if(error.status===401||error.status===403)throw error;
      throw new Error(title+'未取得确认，请核对账号和登录状态。本页不会自动重试。');
    }
    if(locked||epoch!==adminEpoch)return;
    if(revoke){
      if(!result.revoked)throw new Error('未确认撤销结果，请核对该客户的公网访问权限。');
      message('该客户的公网邀请码和公网登录已撤销。本机登录不受影响。');
      return;
    }
    if(!result.code||!result.expires)throw new Error('未取得有效邀请码，请先核对该客户的公网访问权限。');
    // A code belongs only to this modal. Never put it into a URL, status,
    // clipboard, storage, form field, account cache or diagnostic message.
    const dialog=$('publicInviteDialog');
    dialog.showModal();
    $('inviteAccount').textContent=name;
    $('inviteExpiry').textContent='有效期至 '+localTime(result.expires);
    $('inviteCode').textContent=result.code;
    $('inviteCode').focus();
  }
  function opsBadge(id,label,tone=''){
    $(id).textContent=label;
    $(id).dataset.tone=tone;
  }
  function opsNotice(text,error=false){
    $('opsNotice').textContent=text;
    $('opsNotice').classList.toggle('error',error);
  }
  function fileSize(bytes){
    const units=['B','KB','MB','GB','TB'];
    let i=0;
    while(bytes>=1024&&i<units.length-1){bytes/=1024;i++;}
    return bytes.toLocaleString('zh-CN',{maximumFractionDigits:1})+' '+units[i];
  }
  function opsControls(){
    const blocked=locked||backupPending||!operation||operation.busy;
    $('backupNow').disabled=blocked;
    $('verifyBackup').disabled=blocked||!operation?.created;
    $('refreshOperations').disabled=locked||backupPending;
  }
  function renderOperations({queue:q,cloud,vault,gateway}){
    $('opsRunning').replaceChildren(String(q.running),node('small',' / '+q.max_workers));
    $('opsAccounts').textContent=q.running_accounts+' 个账号 · 每个账号限 '+q.per_account+' 项';
    $('opsQueued').textContent=q.queued;
    const age=q.oldest_wait_seconds;
    const wait=age<60?age+' 秒':age<3600?Math.floor(age/60)+' 分钟':Math.floor(age/3600)+' 小时';
    $('opsWait').textContent=q.queued?q.queued_accounts+' 个账号 · 最久 '+wait:'目前无人等待';
    $('opsHeavy').replaceChildren(String(q.heavy_running),node('small',' / '+q.max_heavy_workers));
    opsBadge('opsReview',q.needs_review,q.needs_review?'warn':'');
    opsBadge('opsGateway',gateway.online?'网关运行中':'网关未运行',gateway.online?'ok':'');
    $('opsDeployment').textContent=gateway.online?'已检测到网关进程，外网是否可达需另行验证。':
      '公网访问需独立部署客户网关和 HTTPS。';
    const drivers={disabled:'未启用',directory:'独立目录',cos:'腾讯云 COS',oss:'阿里云 OSS',invalid:'配置异常'};
    opsBadge('opsCloud',drivers[cloud.driver]||'待核对',cloud.configured?'ok':cloud.driver==='invalid'?'warn':'');
    $('opsStorage').textContent=cloud.note;
    $('opsSync').textContent=cloud.enabled&&vault.created?
      (vault.synced?'最近一次备份已同步副本。':'最近一次备份尚未确认同步成功。'):'';
    const working=vault.action==='verify'?'校验中':'备份中';
    const label=vault.busy?working:vault.error?'需检查':vault.created?'已有备份':'暂无备份';
    opsBadge('opsVault',label,vault.busy?'':vault.error?'warn':vault.created?'ok':'');
    $('opsCreated').textContent=vault.created?'最近备份 '+localTime(vault.created):'每天自动备份账号、积分、作品记录和客户素材。';
    $('opsVerified').textContent=vault.verified?'本机校验 '+localTime(vault.verified):vault.created?'尚未完成本机校验。':'';
    $('opsVersion').textContent=vault.created?[vault.files.toLocaleString('zh-CN')+' 个文件',fileSize(vault.bytes),vault.version].filter(Boolean).join(' · '):'';
    $('opsError').textContent=vault.error||'';
    $('opsUpdated').textContent='更新于 '+new Date().toLocaleTimeString('zh-CN',{hour12:false});
    $('opsDetails').hidden=false;
    operation={busy:vault.busy,created:vault.created,remote:cloud.remote,enabled:cloud.enabled};
  }
  async function refreshOperations(){
    if(!localAdmin||locked||backupPending||document.hidden)return;
    clearTimeout(opsTimer);
    const request=++opsRequest;
    $('refreshOperations').disabled=true;
    let interval=15000;
    try{
      const data=await api('operations');
      if(request!==opsRequest||locked)return;
      renderOperations(data);
      opsNotice('');
      if(data.vault.busy)interval=2000;
      else if(data.queue.running||data.queue.queued)interval=5000;
    }catch(error){
      if(request!==opsRequest||locked)return;
      if(error.status===401||error.status===403){needsLogin();return;}
      operation=null;
      opsNotice('运行状态暂时无法更新。请稍后刷新状态，核对最近更新时间。',true);
    }finally{
      if(request===opsRequest&&!locked){
        opsControls();
        if(!document.hidden)opsTimer=setTimeout(refreshOperations,interval);
      }
    }
  }
  async function requestBackup(verify,trigger){
    if(!localAdmin||locked||backupPending||!operation||operation.busy||(verify&&!operation.created))return;
    const epoch=adminEpoch;
    const extra=operation.remote?'会向已配置的云存储同步副本，可能产生存储与流量费用。':
      operation.enabled?'会同步到已配置的独立目录。':'本次副本仅保存在本机。';
    const description=verify?'逐项检查最近一次本机备份的清单、数据库和素材。不会下载云端副本或覆盖当前数据。':
      '备份客户账号、积分、作品记录和素材，排除登录凭据和密钥。'+extra;
    const title=verify?'校验备份':'立即备份';
    backupPending=true;
    opsRequest++;
    clearTimeout(opsTimer);
    opsControls();
    try{
      if(!await confirmAccountAction({title,message:description,confirmLabel:title},trigger)||locked||epoch!==adminEpoch)return;
      const result=await api(verify?'verify-backup':'backup',{confirmed:true});
      if(!locked&&epoch===adminEpoch)message(result.started?title+'请求已受理，请在客户运行状态查看进度。':'已有任务在处理，未重复启动。');
    }finally{
      if(epoch===adminEpoch){
        backupPending=false;
        opsControls();
        refreshOperations();
      }
    }
  }
  $('refreshOperations').onclick=refreshOperations;
  $('backupNow').onclick=event=>act(()=>requestBackup(false,event.currentTarget));
  $('verifyBackup').onclick=event=>act(()=>requestBackup(true,event.currentTarget));
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden)clearTimeout(opsTimer);
    else refreshOperations();
  });
  window.addEventListener('pagehide',()=>{adminEpoch++;opsRequest++;backupPending=false;clearTimeout(opsTimer);clearInvite();});
  window.addEventListener('pageshow',event=>{if(event.persisted)refreshOperations();});
  function actionButton(label,key,fn,danger=false){const button=node('button',label);button.type='button';if(danger)button.className='danger';button.onclick=()=>act(async()=>{if(locked||requests.has(key))return;button.disabled=true;try{await once(key,()=>fn(button));}finally{button.disabled=locked;if(!locked&&document.activeElement===document.body){const target=button.isConnected?button:$('accountFilter');target.focus({preventScroll:true});}}});return button;}
  function confirmAccountAction(options,trigger){
    if(accountConfirmation||locked)return Promise.resolve(false);
    const dialog=$('accountConfirmDialog');$('accountConfirmTitle').textContent=options.title;$('accountConfirmText').textContent=options.message;$('accountConfirmAccept').textContent=options.confirmLabel||'确认';$('accountConfirmAccept').className=options.danger?'danger-fill':'primary';dialog.returnValue='cancel';
    return new Promise(resolve=>{accountConfirmation={resolve,trigger:trigger||document.activeElement};try{dialog.showModal();$('accountConfirmCancel').focus();}catch{accountConfirmation=null;resolve(false);}});
  }
  $('accountConfirmAccept').onclick=()=>$('accountConfirmDialog').close('confirm');
  $('accountConfirmCancel').onclick=()=>$('accountConfirmDialog').close('cancel');
  $('accountConfirmDialog').addEventListener('cancel',event=>{event.preventDefault();$('accountConfirmDialog').close('cancel');});
  $('accountConfirmDialog').addEventListener('close',()=>{const pending=accountConfirmation;if(!pending)return;accountConfirmation=null;pending.resolve($('accountConfirmDialog').returnValue==='confirm');requestAnimationFrame(()=>{if(!accountConfirmation&&!locked&&pending.trigger?.isConnected&&!pending.trigger.disabled)pending.trigger.focus({preventScroll:true});});});
  function openReview(a){reviewing=a.id;$('reviewName').textContent=a.name+' · '+(a.phone||'旧版登录码账号');$('reviewBudget').value=yuan(a.budget||0);$('reviewLimit').value=a.task_limit||20;$('reviewDialog').showModal();}
  function renderAccounts(){
    $('reviewAccounts').replaceChildren();$('accounts').replaceChildren();const waiting=accountData.filter(a=>accountStatus(a)==='pending');$('reviewCount').textContent=waiting.length;
    if(!waiting.length)$('reviewAccounts').append(node('p','暂时没有待审核申请。客户提交后，点刷新即可查看。'));
    const filter=$('accountFilter').value,visible=accountData.filter(a=>accountStatus(a)===filter);if(!visible.length)$('accounts').append(node('p',filter==='deleted'?'没有已删除的账号。':filter==='rejected'?'没有被拒绝的申请。':'还没有审核通过的客户账号。'));
    [...waiting,...visible].forEach(a=>{
      const state=accountStatus(a),row=node('div');row.className='account';const info=node('div');info.className='account-info';info.append(node('strong',a.name),node('p',a.phone||'旧版登录码账号'));const stateText={pending:'等待你审核',approved:a.enabled?'已通过 · 可以使用':'已通过 · 已停用',rejected:'申请未通过',deleted:'已删除 · 登录已停用'}[state]||state;const tag=node('span',stateText);tag.className='tag '+(state==='pending'?'pending-tag':'');info.append(tag);
      if(state==='approved'){const w=a.wallet||{};if(w.enabled)info.append(node('p','可用 '+points(w.available_points)+' · 冻结 '+points(w.held_points)),node('p','已消费 '+points(w.spent_points)+' · 有效任务 '+a.task_count+' / '+a.task_limit));else info.append(node('p','预算剩余 ¥'+yuan(a.available_fen)+' / 总额 ¥'+yuan(a.budget)),node('p','预占 ¥'+yuan(a.held_fen)+' · 已用预估 ¥'+yuan(a.estimated_used_fen)+' · 有效任务 '+a.task_count+' / '+a.task_limit));}
      const buttons=node('div');buttons.className='actions account-actions';
      if(state==='pending'||state==='rejected'){
        const approve=node('button',state==='rejected'?'重新审核':'通过审核');approve.type='button';approve.className='primary';approve.onclick=()=>{if(!locked)openReview(a);};buttons.append(approve);
        if(state==='pending')buttons.append(actionButton('拒绝申请','reject-'+a.id,async trigger=>{if(!await confirmAccountAction({title:'拒绝注册申请',message:'拒绝 '+(a.phone||a.name)+' 的注册申请后，客户将无法登录。之后仍可在“已拒绝”中重新审核。',confirmLabel:'确认拒绝',danger:true},trigger))return;await api('review',{id:a.id,decision:'reject'});await refresh();message('申请已拒绝，客户不能登录。');}));
      }
      if(state==='approved'){
        const walletButton=node('button','积分管理');walletButton.type='button';walletButton.onclick=()=>{if(!locked)openWallet(a);};buttons.append(walletButton);
        const edit=node('button','调整额度');edit.type='button';edit.onclick=()=>{if(locked)return;editing=a.id;$('editName').textContent=a.name+' · '+(a.phone||'旧版账号');$('editBudget').value=yuan(a.budget);$('editLimit').value=a.task_limit;$('enabled').checked=!!a.enabled;$('editDialog').showModal();};buttons.append(edit);
        if(canInvite(a)){
          row.classList.add('has-public-access');
          const key='public-access-'+a.id;
          const invite=actionButton('签发公网邀请码',key,trigger=>publicAccess(a,false,trigger));
          invite.className='invite-action';
          buttons.append(invite,actionButton('撤销公网访问',key,trigger=>publicAccess(a,true,trigger),true));
        }
        if(!a.phone)buttons.append(actionButton('重置旧登录码','rotate-'+a.id,async()=>{if(!confirm('重置后旧登录码和现有客户登录都会失效，确认重置？'))return;showCode((await api('rotate',{id:a.id})).login_code,a.name);message('登录码已更新，请交付新码。');}));
      }
      if(state==='deleted')buttons.append(actionButton('恢复为待审核','restore-'+a.id,async trigger=>{if(!await confirmAccountAction({title:'恢复客户账号',message:'恢复 '+(a.phone||a.name)+' 后，账号会回到待审核，需要你再次通过后才能使用。原来保存的作品仍然保留。',confirmLabel:'确认恢复'},trigger))return;await api('restore',{id:a.id,confirmed:true});await refresh();message('账号已恢复到待审核列表，尚未启用。');}));
      else buttons.append(actionButton('删除账号','delete-'+a.id,async trigger=>{if(!await confirmAccountAction({title:'删除客户账号',message:'删除 '+(a.phone||a.name)+' 后，登录将立即停用，未开始任务会取消。已保存作品保留，可从“已删除”中恢复。',confirmLabel:'确认删除账号',danger:true},trigger))return;await api('delete',{id:a.id,confirmed:true});await refresh();message('账号已删除，登录已停用。作品保留，可在“已删除”中恢复。');},true));
      row.append(info,buttons);(state==='pending'?$('reviewAccounts'):$('accounts')).append(row);
    });
  }
  async function refresh(fillService=false){
    showReviewStatus('正在读取待审核申请…');
    let data;
    try {
      data=await api('overview');
    } catch(error) {
      showReviewStatus(locked?'申请列表未能加载。请点刷新重试。':'本次刷新失败，当前显示上一次加载的申请。请重新刷新。',true);
      throw error;
    }
    const initialLoad=locked;
    lockForms(false);clearLogin.hidden=true;accountData=data.accounts;renderAccounts();
    if(localAdmin){
      $('customerOperations').hidden=$('operationsLink').hidden=false;
      const backup=data.backup||{};
      $('backupState').textContent=backup.available?'独立数据库快照 '+localTime(backup.created):'独立数据库快照尚未生成。';
      refreshOperations();
    }
    // The first settings response replaces every field. Keep the forms hidden until it arrives.
    $('apiCenter').hidden=!configsLoaded;
    const refreshedAt=new Date().toLocaleTimeString('zh-CN',{hour12:false});
    showReviewStatus('最近刷新 '+refreshedAt);
    if(initialLoad)message('已登录客户管理。');
    $('pending').replaceChildren();
    if(!data.pending.length)$('pending').append(node('p','没有需要人工核对的任务。'));
    data.pending.forEach(j=>{const row=node('div');row.className='job';const name=data.accounts.find(a=>a.id===j.owner)?.name||'客户';row.append(node('strong',name+' · '+j.kind),node('p',j.message),node('p','任务 '+j.id+' · 上游编号 '+(j.remote_id||'未收到回执')+' · 预占 '+(j.billing_mode==='points'?points(j.points):'¥'+yuan(j.amount))));const b=node('button','核对后处理');b.onclick=()=>{resolving=j.id;$('resolveInfo').textContent=name+' / '+j.id;$('resolveNote').value='';$('confirmed').checked=false;$('resolveDialog').showModal();};row.append(b);$('pending').append(row);});
    savedH3=data.settings;h3Profiles=data.h3_profiles||{};
    if(fillService || !configsLoaded){
      populateGroup('h3');
      applyPricing(data.wallet_pricing);
      await loadMediaServices();
    }else {
      savedServices=(await api('services')).services;
      refreshModelGroups();serviceSummary();
    }
    if(walletOwner&&$('walletDialog').open){const account=accountData.find(a=>a.id===walletOwner);if(account)walletSummary(account);}creditType();
  }
  function walletSummary(account){const w=account.wallet||{};$('walletTotals').textContent='可用 '+points(w.available_points)+' · 冻结 '+points(w.held_points)+' · 已消费 '+points(w.spent_points);}
  function openWallet(account){walletOwner=account.id;walletLedgerPage=1;$('walletName').textContent=account.name+' · '+(account.phone||'旧版账号');$('walletEnabled').checked=!!account.wallet?.enabled;walletSummary(account);$('creditPoints').value='';$('creditReference').value='';$('creditNote').value='';$('creditConfirmed').checked=false;$('creditSource').value='manual_payment';$('creditPaid').value='';$('adminLedgerPanel').open=false;$('adminLedger').replaceChildren();creditType();$('walletDialog').showModal();}
  function creditType(){
    const gift=$('creditSource').value==='gift', paid=$('creditPaid'), amount=$('creditPoints');
    $('creditPaidLabel').hidden=gift;
    paid.disabled=locked||gift||requests.has('creditForm');
    amount.readOnly=!gift;
    if(gift)return;
    const yuan=Number(paid.value), pointValue=savedPricing?.point_value_fen;
    amount.value=Number.isInteger(yuan) && yuan>0 && yuan<=100000 && pointValue>0
      ? String(yuan*100/pointValue) : '';
  }
  $('creditSource').onchange=()=>{
    $('creditPaid').value='';$('creditPoints').value='';$('creditConfirmed').checked=false;
    creditType();
  };
  $('creditPaid').oninput=()=>{$('creditConfirmed').checked=false;creditType();};
  $('closeWallet').onclick=()=>$('walletDialog').close();
  $('walletForm').onsubmit=e=>{e.preventDefault();act(()=>once('walletForm',async()=>{await api('wallet',{id:walletOwner,enabled:$('walletEnabled').checked});await refresh();message('客户计费方式已保存。旧预算未转换为积分。');}));};
  $('creditForm').onsubmit=e=>{e.preventDefault();act(()=>once('creditForm',async()=>{
    if(!$('creditConfirmed').checked)throw new Error('请先核实入账信息并勾选确认。');
    const source=$('creditSource').value;
    const payload={id:walletOwner,reference:$('creditReference').value.trim(),note:$('creditNote').value.trim(),source,paid_yuan:source==='gift'?'0':$('creditPaid').value};
    if(source==='gift')payload.points=Number($('creditPoints').value);
    else if(!$('creditPoints').value)throw new Error('请填写有效的整数元实收金额。');
    const result=await api('credit',payload);
    $('creditConfirmed').checked=false;await refresh();
    message(result.reused?'该单号已经入账，本次未重复增加积分。':'已入账 '+points(result.order.points)+'，客户可在自己的流水中查看。');
    if($('adminLedgerPanel').open)await loadAdminLedger(1);
  }));};
  function updatePricingForm(){
    const automatic=$('pricingMode').value==='supplier_fen';
    $('manualCloudRates').hidden=automatic;
    $('manualCloudRates').disabled=automatic;
    $('priceAutoSummary').hidden=!automatic;
    $('pricingGroupTitle').textContent=automatic?'本机服务积分':'手动积分单价';
    $('priceScriptLabel').textContent=automatic?'本机推荐台词':'推荐台词';
    if (!savedPricing) return;
    const current=savedPricing.mode==='supplier_fen'?'按预算换算':'手动定价';
    $('pricingState').textContent='已保存：'+current+' · 价格版本 '+(savedPricing.revision||0)+'。'+
      ($('pricingMode').value!==savedPricing.mode?'保存后生效。':'已提交任务沿用原报价。');
  }
  function applyPricing(pricing={},preserveManualDrafts=false){
    const previous=savedPricing;
    savedPricing={...pricing,mode:pricing.mode||'manual'};
    $('pricingMode').value=savedPricing.mode;
    priceKeys.forEach(k=>{
      const input=$('price_'+k);
      if(preserveManualDrafts && !localPriceKeys.includes(k) && input.value!==String(previous?.rates?.[k]??''))return;
      input.value=pricing.rates?.[k]??'';
    });
    updatePricingForm();
  }
  $('pricingMode').onchange=updatePricingForm;
  $('pricingForm').onsubmit=e=>{e.preventDefault();act(()=>once('pricingForm',async()=>{
    const mode=$('pricingMode').value,rates={};
    for(const k of mode==='supplier_fen'?localPriceKeys:priceKeys){
      const value=$('price_'+k).value;
      if(value!==String(savedPricing?.rates?.[k]??''))rates[k]=value===''?null:Number(value);
    }
    await api('pricing',{mode,rates});
    applyPricing((await api('overview')).wallet_pricing,mode==='supplier_fen');
    message('客户积分价格已保存。');
  }));};
  function ledgerEntry(row){
    const event=row.event,amount=Number(event==='consume'?row.spent_delta:event==='hold'?row.held_delta:row.available_delta)||0;
    const names={credit:'入账',hold:'冻结',consume:'消费',release:'返还'},details={credit:'已增加到可用积分。',hold:'从可用积分转入冻结，等待任务结算。',consume:'从已冻结积分结算，本次不会再次扣减可用积分。',release:'已解除冻结，退回可用积分。'};
    return {title:(names[event]||'积分变动')+' '+Math.abs(amount).toLocaleString('zh-CN')+' 积分',detail:details[event]||'',positive:event==='credit'||event==='release'};
  }
  async function loadAdminLedger(page=1){if(!walletOwner)return;const id=walletOwner,data=await api('ledger?id='+encodeURIComponent(id)+'&page='+page+'&page_size=10');if(id!==walletOwner)return;walletLedgerPage=data.page||page;walletLedgerHasMore=!!data.has_more;$('adminLedger').replaceChildren();(data.items||[]).forEach(row=>{const box=node('div'),entry=ledgerEntry(row);box.className='ledger-row';box.append(node('strong',entry.title),node('p',entry.detail),node('p',row.note||''),node('small',new Date(row.created*1000).toLocaleString('zh-CN')),node('small','单号：'+(row.reference||row.job_id||'—')));$('adminLedger').append(box);});if(!(data.items||[]).length)$('adminLedger').append(node('p','暂无流水。'));$('adminLedgerPage').textContent='第 '+walletLedgerPage+' 页';$('adminLedgerPrev').disabled=walletLedgerPage<=1;$('adminLedgerNext').disabled=!walletLedgerHasMore;}
  $('adminLedgerPanel').addEventListener('toggle',()=>{if($('adminLedgerPanel').open&&!locked)act(()=>loadAdminLedger(1));});$('adminLedgerPrev').onclick=()=>act(()=>loadAdminLedger(Math.max(1,walletLedgerPage-1)));$('adminLedgerNext').onclick=()=>act(()=>loadAdminLedger(walletLedgerPage+1));

  const serviceGroups = ['copy', 'writer', 'h3', 'promo', 'tts', 'clone', 'review'];
  const serviceFields = {
    promo: {promoVoice:'promo_voice_provider'},
    review: {reviewMode:'review_mode'},
    writer: {writerMode:'writer_mode', writerBaseUrl:'writer_base_url', writerModel:'writer_model', writerBudget:'writer_budget_yuan'},
    tts: {ttsEnabled:'tts_enabled', ttsModel:'tts_model', ttsRate:'tts_rate_yuan_per_1000_chars', ttsCountMode:'tts_count_mode'},
    clone: {cloneEnabled:'clone_enabled', cloneBudget:'clone_budget_yuan'}
  };
  const keys = {
    writer: ['writerKey','writer_api_key','clear_writer_key','writer_key_configured','writerKeyState','clearWriterKey'],
    tts: ['ttsKey','tts_api_key','clear_tts_key','tts_key_configured','ttsKeyState','clearTtsKey']
  };
  let savedServices = null, savedH3 = null, savingGroup = '', configsLoaded = false;
  function groupForm(group){ return group === 'h3' ? 'serviceForm' : group+'Form'; }
  function selectService(group){
    serviceGroups.forEach(name => {
      $('panel_'+name).hidden = name !== group;
      $('tab_'+name).setAttribute('aria-pressed', String(name === group));
    });
  }
  serviceGroups.forEach(group => {
    const tab=$('tab_'+group), title=$('title_'+group);
    title.tabIndex=-1;
    tab.onclick=()=>{
      const current=tab.getAttribute('aria-pressed')==='true';
      if(!current)selectService(group);
      title.focus({preventScroll:true});
      title.scrollIntoView({block:matchMedia('(max-width:810px)').matches?'start':'nearest',inline:'nearest'});
      if(current&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
        title.animate?.([{backgroundColor:'#ccebdc'},{backgroundColor:'transparent'}],850);
      }
    };
  });
  selectService('copy');
  $('jumpToTts').onclick = () => { selectService('tts'); $('tab_tts').focus(); };
  function amountFilled(value){ return value !== null && value !== undefined && value !== ''; }
  const minimaxPricing = 'https://platform.minimax.cn/docs/pricing/overview';
  const voicePlatforms = {
    minimax: {name:'MiniMax',tts:'https://api.minimax.cn/v1/t2a_v2',clone:'https://api.minimax.cn/v1/voice_clone',
      console:'https://platform.minimax.cn/console/keys',pricing:minimaxPricing+'#语音'},
    cosyvoice: {name:'阿里云百炼 · 北京',tts:'https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer',clone:'https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization',
      console:'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',pricing:'https://help.aliyun.com/zh/model-studio/model-pricing'}
  };
  const activeVoiceProvider=()=>savedServices?.tts_provider||'minimax';
  function voiceProfile(provider){
    return savedServices?.tts_profiles?.[provider] || (provider===activeVoiceProvider()?savedServices:null) || {};
  }
  function voiceEndpoint(provider,operation,workspace){
    const endpoint=voicePlatforms[provider][operation];
    if(provider==='cosyvoice'&&/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(workspace)){
      return endpoint.replace('dashscope.aliyuncs.com',workspace+'.cn-beijing.maas.aliyuncs.com');
    }
    return endpoint;
  }
  function checkCosyAvailability(){
    const button=$('checkCosyConnection'), cosy=$('ttsProvider').value==='cosyvoice';
    button.hidden=!cosy;
    button.disabled=locked||!!savingGroup||requests.has('ttsForm')||!savedServices?.tts_key_configured||
      activeVoiceProvider()!=='cosyvoice'||!cosy||!!$('ttsKey').value||
      $('cosyWorkspace').value.trim()!==(voiceProfile('cosyvoice').cosy_workspace_id||'');
    button.title=button.disabled?'先保存百炼平台、密钥及业务空间':'使用已保存的密钥检查音色管理接口';
  }
  function displayVoiceProvider(){
    if(!savedServices)return;
    const provider=$('ttsProvider').value, platform=voicePlatforms[provider],profile=voiceProfile(provider),cosy=provider==='cosyvoice';
    const access = profile.tts_enabled ? '已允许客户提交旁白任务。' : '客户旁白入口尚未开放。';
    $('ttsProviderState').textContent=provider===activeVoiceProvider() ? '已选配音平台：'+platform.name+'。'+access : '保存后，新任务将切换至'+platform.name+'。';
    $('ttsModel').readOnly=cosy;
    $('ttsCountingField').hidden=cosy;
    $('cosyPriceHint').hidden=!cosy;
    $('cosyWorkspaceField').hidden=!cosy;
    $('cosyCloneFields').hidden=!cosy;
    $('ttsEndpoint').textContent=voiceEndpoint(provider,'tts',$('cosyWorkspace').value.trim());
    $('ttsConsole').href=platform.console;
    $('ttsConsole').textContent='打开'+platform.name+'密钥管理 ↗';
    $('ttsKeyLabel').textContent=platform.name+' API Key';
    $('clearTtsKey').hidden=!profile.tts_key_configured||provider!==activeVoiceProvider();
    $('ttsKeyState').textContent=profile.tts_key_configured?'该平台已有加密密钥，留空可继续使用。':'填写'+platform.name+'的 API Key 后保存。';
    if(cosy&&profile.tts_key_configured&&$('cosyWorkspace').value.trim()!==(profile.cosy_workspace_id||'')){
      $('ttsKeyState').textContent='业务空间已更改，请同时填写这个空间的 API Key。';
    }
    const active=voicePlatforms[activeVoiceProvider()];
    $('cloneEndpoint').textContent=voiceEndpoint(activeVoiceProvider(),'clone',savedServices.cosy_workspace_id||'');
    const cloneAccess = savedServices.tts_enabled && savedServices.clone_enabled ? '已允许客户用自己的录音创建音色。' : '客户创建音色的入口尚未开放。';
    $('cloneProviderInfo').textContent='克隆 API 与配音共用'+active.name+'后台密钥。'+cloneAccess;
    $('cloneBudget').readOnly=activeVoiceProvider()==='cosyvoice';
    checkCosyAvailability();
  }
  function loadVoiceForm(provider){
    const profile=voiceProfile(provider);
    $('ttsProvider').value=provider;
    $('ttsEnabled').checked=!!profile.tts_enabled;
    $('ttsModel').value=profile.tts_model||'';
    $('ttsRate').value=profile.tts_rate_yuan_per_1000_chars??'';
    $('ttsCountMode').value=profile.tts_count_mode||'legacy';
    $('ttsVoices').value=(profile.tts_voices||[]).map(v=>v.id+' | '+v.name).join('\n');
    $('cosyAllowClone').checked=!!profile.clone_enabled;
    $('cosyWorkspace').value=profile.cosy_workspace_id||'';
    displayVoiceProvider();
  }
  $('ttsProvider').onchange=()=>{
    $('ttsKey').value='';$('result_tts').textContent='';loadVoiceForm($('ttsProvider').value);
  };
  $('ttsKey').oninput=checkCosyAvailability;
  $('cosyWorkspace').oninput=displayVoiceProvider;
  $('checkCosyConnection').onclick=()=>act(async()=>{
    if($('checkCosyConnection').disabled)return;
    const feedback=$('result_tts');
    try{
      await once('ttsForm',async()=>{
        feedback.classList.remove('error');feedback.textContent='正在检查百炼音色管理接口…';
        const data=await api('check-cosyvoice',{});
        feedback.textContent=data.message;
      });
    }catch(error){feedback.classList.add('error');feedback.textContent=error.message;throw error;}
    finally{checkCosyAvailability();}
  });
  const h3Reference = {
    metaso: {name:'秘塔', rates:['0.09','0.15','0.14','0.28'], url:'https://metaso.cn/minimax-h3', note:'标准通道，1080P 按单镜时长分两档，2K 每镜最多 15 秒。人民币按 4,399 元兑换 50 万供应商积分估算'},
    minimax: {name:'MiniMax 中国', rates:['0.50','0.80','',''], url:minimaxPricing+'#h3-系列旗舰模型', note:'MiniMax 中国标准通道'}
  };
  function h3BudgetLabels(h3,format){
    const labels=['768P '+format(h3.rate_768)];
    if(h3.provider==='metaso')labels.push('1080P 4～15 秒 '+format(h3.rate_1080),'1080P 16～30 秒 '+format(h3.rate_1080_long));
    labels.push('2K '+format(h3.rate_2k));
    return labels.join(' · ');
  }
  function renderSavedBudgets(s,h3){
    const price = (value,unit) => amountFilled(value) ? Number(value).toFixed(2)+' 元 / '+unit : '未填写';
    const h3Rate = fen => price(amountFilled(fen) ? fen/100 : null,'秒');
    const platform = h3Reference[h3.provider];
    const voicePlatform=voicePlatforms[s.tts_provider||'minimax'];
    const rows = [
      ['实拍推荐台词 · 百炼',price(s.writer_budget_yuan,'次'),s.writer_model+' 按图文 token 分档计费。北京首档预算适用于输入不超过 32,000 token 的 qwen3-vl-plus。','百炼价格','https://help.aliyun.com/zh/model-studio/model-pricing'],
      ['照片人物口播 · '+platform.name,h3BudgetLabels(h3,h3Rate),platform.note+'。','H3 价格',platform.url],
      ['云端旁白 · '+voicePlatform.name,price(s.tts_rate_yuan_per_1000_chars,'千个计费字符'),s.tts_model+' · '+(s.tts_count_mode==='legacy'?'每个字符计 1 个。':'汉字计 2 个，其他字符计 1 个。'),'语音价格',voicePlatform.pricing],
      ['本人声音克隆 · '+voicePlatform.name,price(s.clone_budget_yuan,'次'),'首次创建预算。试听合成按云端旁白单价另算。','克隆价格',voicePlatform.pricing],
    ];
    const list=$('supplierBudgetList');
    list.replaceChildren();
    for(const [label,amount,description,linkText,url] of rows){
      const row=node('div'),detail=node('dd'),source=node('a',linkText+' ↗');
      source.href=url;source.target='_blank';source.rel='noopener noreferrer';
      detail.append(node('strong',amount),node('span',description),source);
      row.append(node('dt',label),detail);
      list.append(row);
    }
    $('supplierBudgets').hidden=false;
  }
  function renderCloudPoints(s,h3){
    const rate=(fen,unit)=>Number.isInteger(fen)?'¥'+yuan(fen)+' / '+unit:'待填供应商预算';
    const cloneTotal=Number.isInteger(s.clone_budget_fen)&&Number.isInteger(s.clone_preview_fen)
      ? '¥'+yuan(s.clone_budget_fen+s.clone_preview_fen)+'（含激活和试听）'
      : '待填克隆及旁白预算';
    const voiceName=voicePlatforms[s.tts_provider||'minimax'].name;
    const rows=[
      ['百炼实拍台词',rate(s.writer_budget_fen,'次')],
      [(h3Reference[h3.provider]?.name||'H3')+'照片口播',h3BudgetLabels(h3,fen=>rate(fen,'秒'))],
      [voiceName+' 旁白',rate(s.tts_rate_fen_per_1000_chars,'千个计费字符')],
      [voiceName+' 首次克隆',cloneTotal],
    ];
    const list=$('priceCloudList');
    list.replaceChildren();
    for(const [label,value] of rows){
      const row=node('div');
      row.append(node('dt',label),node('dd',value));
      list.append(row);
    }
    const writer=s.writer_mode==='local_codex'?'本机':'百炼';
    $('priceRouteInfo').textContent='实拍台词使用'+writer+'。'+
      (writer==='本机'?'使用本机时按下方本机积分单价报价。':'');
  }
  const copyNames={legacy:'沿用原设置',local_codex:'本机 Codex',operator_api:'原文字接口',dashscope:'百炼',deepseek:'DeepSeek'};
  let h3Profiles={}, initialCopy='', initialH3='';
  const promoNames={minimax:'温润男声',cosyvoice:'阳光男声'};
  function localOptions(select,models,selected){
    select.replaceChildren(new Option('跟随本机默认型号',''));
    for(const id of models || [])select.add(new Option(id,id));
    if(selected && !(models||[]).includes(selected))select.add(new Option(selected+'（本机暂不可用）',selected));
    select.value=selected||'';
  }
  function showCopyRoute(){
    if(!savedServices)return;
    const m=$('copyMode').value, p=savedServices.copy_profiles[m];
    const cloud=m==='dashscope'||m==='deepseek';
    $('copyCloud').hidden=!cloud;
    $('copyBaseField').hidden=m!=='dashscope';
    $('copyLocalField').hidden=m!=='local_codex';
    $('copyKey').value='';
    $('copyModel').value=cloud?p.copy_model||'':'';
    $('copyModel').placeholder=m==='dashscope'?'例如 qwen-plus，按百炼控制台填写':'填写 DeepSeek 控制台的模型 ID';
    $('copyGuide').value=p.copy_guide||'';
    $('copyBase').value=m==='dashscope'?p.copy_base_url||'https://dashscope.aliyuncs.com/compatible-mode/v1':'';
    localOptions($('copyLocalModel'),savedServices.local_models,m==='local_codex'?p.copy_model:'');
    $('clearCopyKey').hidden=!cloud||!p.copy_key_configured;
    $('copyKeyState').textContent=p.copy_key_configured?'已保存该平台的加密密钥。':'请填写供文案使用的独立密钥。';
    $('copyHint').textContent=cloud?'商家资料和台词会交给'+copyNames[m]+'，按所选模型计费。保存不发起生成。':
      m==='legacy'?'沿用制作端原有文字接口，未配置时使用本机 Codex。':'使用本机登录账号的额度。列表只显示本机可选型号。';
    if(m===savedServices.copy_mode&&!savedServices.copy_status.ready)$('copyHint').textContent=savedServices.copy_status.reason;
  }
  $('copyMode').onchange=showCopyRoute;
  $('copyBase').oninput=()=>{
    const p=savedServices?.copy_profiles.dashscope;
    if(p?.copy_key_configured)$('copyKeyState').textContent=$('copyBase').value.trim().replace(/\/+$/,'')===p.copy_base_url?'已保存该平台的加密密钥。':'地址已更改，请同时填写新地址的密钥。';
  };
  function copyPayload(){
    const mode=$('copyMode').value, body={expected_copy_mode:initialCopy,copy_mode:mode,copy_guide:$('copyGuide').value.trim()};
    if(mode==='local_codex')body.copy_model=$('copyLocalModel').value;
    if(mode==='dashscope')body.copy_base_url=$('copyBase').value.trim();
    if(mode==='dashscope'||mode==='deepseek'){
      body.copy_model=$('copyModel').value.trim();
      body.copy_api_key=$('copyKey').value.trim();
    }
    return body;
  }
  function promoHint(){
    const name=$('promoVoice').value;
    if(!savedServices || !name)return;
    const ready=savedServices.promo_ready[name];
    $('promoReady').textContent=ready?'已配置 · '+promoNames[name]+' · 预算 ¥'+yuan(voiceProfile(name).tts_rate_fen_per_1000_chars)+' / 千个计费字符。':
      '暂不可用。请核对该平台的密钥、配音预算和'+(name==='minimax'?' Speech 2.8 HD 型号。':'阳光男声预设 longanyang。');
    $('promoReady').classList.toggle('error',!ready);
  }
  $('promoVoice').onchange=promoHint;
  $('editPromoVoice').onclick=()=>{
    if($('ttsForm').dataset.dirty==='1'&&$('ttsProvider').value!==$('promoVoice').value){
      selectService('tts');$('result_tts').textContent='有未保存的设置，请先保存或撤销。';return;
    }
    selectService('tts');
    if($('ttsProvider').value!==$('promoVoice').value){loadVoiceForm($('promoVoice').value);flagDraft('tts');}
    $('ttsProvider').focus();
  };
  function loadH3(profile){
    for(const [id,key] of [['rate768','rate_768'],['rate2k','rate_2k'],['rate1080','rate_1080'],['rate1080Long','rate_1080_long']]){
      $(id).value=amountFilled(profile[key])?yuan(profile[key]):'';
    }
    $('h3BudgetHint').textContent='留空可关闭客户的对应预算档。'+(profile.provider==='metaso'?'1080P 超过 15 秒时整镜使用长镜头单价。':'')+'客户积分单价在积分定价中单独设置。';
  }
  function flagDraft(group){
    const form=$(groupForm(group));
    form.dataset.dirty='1';
    $('tab_'+group).dataset.dirty='1';
    const feedback=$('result_'+group);
    feedback.classList.remove('error');
    feedback.textContent='还未保存，当前使用的配置不变。';
  }
  function resetDraft(group){
    delete $(groupForm(group)).dataset.dirty;
    delete $('tab_'+group).dataset.dirty;
    const feedback=$('result_'+group);
    feedback.textContent='';
    feedback.classList.remove('error');
  }
  function refreshModelGroups(){
    serviceGroups.forEach(group=>{
      if($(groupForm(group)).dataset.dirty!=='1')populateGroup(group);
    });
  }
  function serviceSummary(){
    if (!savedServices || !savedH3) return;
    const s = savedServices;
    renderSavedBudgets(s,savedH3);
    renderCloudPoints(s,savedH3);
    const usingCodex = s.writer_mode === 'local_codex';
    const budgetReady = field => amountFilled(s[field]);
    const writerReady = s.writer_key_configured && s.writer_base_url && s.writer_model && budgetReady('writer_budget_yuan');
    const voiceReady = s.tts_enabled && s.tts_key_configured && s.tts_model && budgetReady('tts_rate_yuan_per_1000_chars');
    const needed = ok => ok ? '已配置' : '待补配置';
    const h3Rates = [savedH3.rate_768,savedH3.rate_2k,...(savedH3.provider==='metaso'?[savedH3.rate_1080,savedH3.rate_1080_long]:[])];
    const states = {
      copy: (s.copy_status.ready?'':'待配置 · ')+(s.copy_status.active_model||copyNames[s.copy_status.active_mode]||'原设置'),
      writer: usingCodex ? s.vision_local_model||'本机 Codex' : (writerReady?'':'待配置 · ')+s.writer_model,
      h3: 'MiniMax-H3 · '+(savedH3.provider==='metaso'?'秘塔':'MiniMax')+(!savedH3.key_configured?' · 待配置':!h3Rates.some(amountFilled)?' · 未定价':''),
      promo: (s.promo_ready[s.promo_voice_provider]?'':'待配置 · ')+promoNames[s.promo_voice_provider],
      review: s.review_mode==='detailed'?'精细 · 10 帧/秒':'标准 · 5 帧/秒',
      tts: !s.tts_enabled ? (s.tts_key_configured ? '已存密钥 · 客户未开放' : '未启用') : voiceReady && !s.tts_voices?.length ? s.tts_model+' · 待填预设音色' : voiceReady?s.tts_model:'待补配置',
      clone: !s.clone_enabled ? '未启用' : needed(voiceReady && budgetReady('clone_budget_yuan')),
    };
    for (const group of serviceGroups) $('state_'+group).textContent = states[group];
    $('liveRoute').textContent = '各项单独保存，切换后不会重新生成已有作品。';
    for (const group of serviceGroups) $('current_'+group).textContent='当前 · '+states[group];
    promoHint();
    $('liveRoute').classList.toggle('admin-local-route', usingCodex);
    updateRouteHints();
  }
  function updateRouteHints(){
    const local = $('writerMode').value === 'local_codex';
    $('writerCloudFields').hidden = local;
    for(const field of $('writerCloudFields').querySelectorAll('input'))field.disabled=local||locked||requests.has('writerForm');
    $('visionLocalField').hidden=!local;
    $('clearWriterKey').hidden = !savedServices?.writer_key_configured;
    $('clearTtsKey').hidden = !savedServices?.tts_key_configured;
    $('clearKey').hidden = !savedH3?.key_configured||$('provider').value!==savedH3.provider;
    $('writerRouteHint').textContent = (local?'使用本机 Codex 账号额度。':'照片和客户实拍抽样画面会交给百炼，按所选模型计费。')+($('promoVisionFollow').checked?'制作端实拍推荐也使用此服务。':'制作端实拍推荐沿用本机默认型号。');
    const metaso = $('provider').value === 'metaso';
    $('h3MetasoRates').hidden=!metaso;
    $('h3Console').href = metaso ? 'https://metaso.cn/minimax-h3' : 'https://platform.minimax.cn/console/keys';
    $('h3Endpoint').textContent = metaso ? 'https://metaso.cn/api/minimax/v2/video_generation' : 'https://api.minimaxi.com/v2/video_generation';
    $('h3Limits').textContent=metaso?'秘塔 · 1080P 单镜最长 30 秒，2K 每镜最长 15 秒。':'MiniMax 官方 · 当前工作台支持 768P、2K 单镜最长 15 秒。1080P 长镜头请切回秘塔。';
    if(savedH3) $('keyState').textContent=($('provider').value===savedH3.provider?savedH3:h3Profiles[$('provider').value])?.key_configured?'此平台已有加密密钥，留空即可继续使用。':'此平台尚未保存密钥，请填写后再切换。';
    if (savedServices) {
      for (const [group,def] of Object.entries(keys)) {
        $(def[4]).textContent = savedServices[def[3]] ? '已有加密密钥，填入新值可替换。' : '尚未保存密钥。';
      }
      if ($('writerBaseUrl').value.trim() !== (savedServices.writer_base_url || '') && savedServices.writer_key_configured) $('writerKeyState').textContent = '地址已更改，请填写与新地址对应的密钥。';
      displayVoiceProvider();
    }
  }
  $('writerMode').onchange=()=>{$('writerKey').value='';updateRouteHints();};
  $('promoVisionFollow').onchange=updateRouteHints;
  $('provider').onchange=()=>{
    const provider=$('provider').value;
    $('apiKey').value='';
    if(!savedH3) return;
    if(provider===savedH3.provider) loadH3(savedH3);
    else if(h3Profiles[provider])loadH3(h3Profiles[provider]);
    else {
      const platform=h3Reference[provider];
      [$('rate768').value,$('rate2k').value,$('rate1080').value,$('rate1080Long').value]=platform.rates;
      $('h3BudgetHint').textContent='已按'+platform.name+'标准通道填入参考预算（'+platform.note+'）。可修改金额，点击保存才会生效。';
    }
    updateRouteHints();
  };
  $('writerBaseUrl').oninput=updateRouteHints;
  function populateGroup(group) {
    if (group === 'h3') {
      initialH3=savedH3.provider;
      $('provider').value = initialH3;
      $('apiKey').value='';
      loadH3(savedH3);return;
    }
    if(group==='copy'){
      initialCopy=savedServices.copy_mode;
      $('copyMode').value=initialCopy;showCopyRoute();return;
    }
    if(group==='writer'){
      $('writerKey').value='';
      localOptions($('visionLocalModel'),savedServices.vision_models,savedServices.vision_local_model);
      $('promoVisionFollow').checked=!!savedServices.promo_vision_follow;
    }
    if(group==='tts'){$('ttsKey').value='';loadVoiceForm(activeVoiceProvider());return;}
    for (const [id,field] of Object.entries(serviceFields[group])){
      if (id.endsWith('Enabled')) $(id).checked = !!savedServices[field];
      else $(id).value = savedServices[field] ?? (id==='ttsCountMode'?'legacy':'');
    }
  }
  function parseVoiceRows(){
    return $('ttsVoices').value.split(/\r?\n/).map(line=>line.trim()).filter(Boolean).map(line=>{
      const index = line.indexOf('|');
      if(index < 1 || !line.slice(index+1).trim()) throw new Error('预设音色每行填写「官方音色ID | 显示名称」。');
      return {id:line.slice(0,index).trim(),name:line.slice(index+1).trim()};
    });
  }
  function mediaSettings(group){
    if(group==='copy')return copyPayload();
    if (group === 'h3') return {expected_provider:initialH3,provider:$('provider').value,api_key:$('apiKey').value,rate_768:$('rate768').value,rate_2k:$('rate2k').value,rate_1080:$('rate1080').value,rate_1080_long:$('rate1080Long').value};
    if (group === 'writer' && $('writerMode').value === 'local_codex') return {writer_mode:'local_codex',vision_local_model:$('visionLocalModel').value,promo_vision_follow:$('promoVisionFollow').checked};
    const payload = {};
    for (const [id,field] of Object.entries(serviceFields[group])){
      payload[field] = id.endsWith('Enabled') ? $(id).checked : $(id).value.trim();
    }
    if(group==='writer')payload.promo_vision_follow=$('promoVisionFollow').checked;
    if(keys[group]) payload[keys[group][1]] = $(keys[group][0]).value.trim();
    if(group==='tts'){
      payload.tts_provider=$('ttsProvider').value;
      payload.tts_voices=parseVoiceRows();
      if(payload.tts_provider==='cosyvoice'){
        payload.cosy_workspace_id=$('cosyWorkspace').value.trim();
        payload.clone_enabled=$('cosyAllowClone').checked;
        payload.clone_budget_yuan='0';
      }
    }
    if(group==='clone')payload.tts_provider=activeVoiceProvider();
    return payload;
  }
  async function loadMediaServices(){
    const data = await api('services');
    savedServices = data.services;
    serviceGroups.forEach(populateGroup);
    serviceSummary();
    configsLoaded = true;
    $('apiCenter').hidden=locked;
  }
  function clearBody(group){
    if(group==='copy')return {copy_mode:$('copyMode').value,expected_copy_mode:initialCopy,clear_copy_key:true};
    if(group === 'h3') return {expected_provider:initialH3,provider:savedH3.provider,rate_768:amountFilled(savedH3.rate_768)?yuan(savedH3.rate_768):'',rate_2k:amountFilled(savedH3.rate_2k)?yuan(savedH3.rate_2k):'',clear_key:true};
    return {...(group==='tts'?{tts_provider:activeVoiceProvider()}:{}),[keys[group][2]]:true};
  }
  const removeNotes = {
    copy:'仅移除所选平台的文案密钥。若当前正在使用此平台，自动文案将暂停，已有台词保留。',
    h3:'移除后，制作端和客户创作空间将暂停新的照片口播生成。',
    writer:'移除后，使用百炼的照片识图和实拍推荐将暂停。',
    tts:'移除后，云端旁白和本人声音克隆都会停用。',
  };
  async function persistGroup(group, remove=false){
    const feedback=$('result_'+group);
    if(!configsLoaded) throw new Error('尚未载入接口配置，请刷新后重试。');
    if(savingGroup) {feedback.textContent='另一项配置正在保存，请稍后再试。';return;}
    savingGroup=group;
    try {
      await once(groupForm(group), async()=>{
        const key=keys[group];
        if(remove && !await confirmAccountAction({title:'移除已保存的密钥',message:removeNotes[group],confirmLabel:'确认移除',danger:true},$(group==='h3'?'clearKey':group==='copy'?'clearCopyKey':key[5]))) return;
        const payload=remove?clearBody(group):mediaSettings(group);
        const usesPersonal = group==='writer' && payload.writer_mode==='local_codex' && savedServices.writer_mode!=='local_codex';
        if(usesPersonal && !await confirmAccountAction({title:'使用你的 Codex 额度',message:'保存这个选择后，客户调用相应功能时将消耗你的本机 Codex 账号额度。',confirmLabel:'使用本机账号'},$(groupForm(group))))return;
        if(!remove && group==='writer' && payload.writer_mode==='dashscope' && savedServices.writer_key_configured && payload.writer_base_url!==savedServices.writer_base_url && !payload.writer_api_key) throw new Error('更换百炼地址时，请同时填写对应的新密钥。');
        if(!remove && group==='h3' && payload.provider!==savedH3.provider){
          if(!payload.api_key.trim()&&!h3Profiles[payload.provider]?.key_configured)throw new Error('更换 H3 平台时，请先填写新平台的密钥。');
          if(!await confirmAccountAction({title:'切换照片口播平台',message:'新口播会使用'+h3Reference[payload.provider].name+'的密钥及预算。旧片保留，若要重做旧片中的某一镜，请先切回它原来的平台。',confirmLabel:'确认切换'},$(groupForm(group))))return;
        }
        if(!remove&&group==='writer'&&payload.writer_mode==='dashscope'){
          if(!payload.writer_base_url || !payload.writer_model || !payload.writer_budget_yuan || (!payload.writer_api_key&&!savedServices.writer_key_configured))throw new Error('请填好百炼的地址、模型、密钥和单次预算，再切换识图服务。');
          if((savedServices.writer_mode!=='dashscope'||(payload.promo_vision_follow&&!savedServices.promo_vision_follow))&&!await confirmAccountAction({title:'启用云端识图',message:'将发送照片口播的识图画面和客户实拍推荐资料给百炼。'+(payload.promo_vision_follow?'制作端的实拍推荐也会发送抽样画面与文字。':'制作端实拍推荐保留本机方案。'),confirmLabel:'确认使用百炼'},$('writerForm')))return;
        }
        if(group==='tts'&&$('cloneForm').dataset.dirty==='1')throw new Error('本人声音克隆有未保存的改动，请先保存或撤销。');
        if(group==='clone'&&$('ttsForm').dataset.dirty==='1')throw new Error('云端旁白有未保存的改动，请先保存或撤销。');
        if(!remove&&group==='tts'&&payload.tts_provider===savedServices.promo_voice_provider&&savedServices.promo_ready[payload.tts_provider]){
          const valid=payload.tts_provider==='minimax'?payload.tts_model==='speech-2.8-hd':payload.tts_voices.some(v=>v.id==='longanyang');
          if(!valid||!amountFilled(payload.tts_rate_yuan_per_1000_chars))throw new Error('这会使当前宣传片默认配音不可用。请先选择另一档默认配音，或保留当前型号、预设和预算。');
        }
        await api(group==='h3'?'settings':'services',payload);
        if(key) $(key[0]).value=''; else if(group==='h3') $('apiKey').value='';
        if(group==='h3'){
          const data=await api('overview'); savedH3=data.settings;h3Profiles=data.h3_profiles||{};
        }else savedServices=(await api('services')).services;
        resetDraft(group);
        if(group==='tts'&&$('cloneForm').dataset.dirty!=='1')resetDraft('clone');
        refreshModelGroups();
        feedback.textContent=remove?'密钥已移除。':'已保存，后续任务按此配置执行。';
        if(group==='clone'&&$('ttsProvider').value===activeVoiceProvider())$('cosyAllowClone').checked=!!savedServices.clone_enabled;
        serviceSummary();
      });
    } catch(error){
      feedback.textContent=error.message;
      feedback.classList.add('error');
      throw error;
    } finally {
      savingGroup='';updateRouteHints();checkCosyAvailability();
    }
  }
  serviceGroups.forEach(group=>{
    const submit=remove=>act(async()=>{
      $('result_'+group).classList.remove('error');
      await persistGroup(group,remove);
    });
    const form=$(groupForm(group)), row=form.querySelector('.admin-save');
    const current=node('span','读取中');current.id='current_'+group;current.className='model-current';
    $('title_'+group).after(current);
    const reset=node('button','撤销修改');reset.type='button';reset.className='model-reset';
    reset.onclick=()=>{resetDraft(group);populateGroup(group);updateRouteHints();promoHint();};
    row.append(reset);
    form.addEventListener('input',()=>flagDraft(group));
    form.addEventListener('change',()=>flagDraft(group));
    if(group==='copy')$('clearCopyKey').onclick=()=>submit(true);
    form.onsubmit=e=>{e.preventDefault();return submit(false);};
    if(group==='h3'||keys[group]) $(group==='h3'?'clearKey':keys[group][5]).onclick=()=>submit(true);
  });

  $('accountFilter').onchange=renderAccounts;
  $('accountForm').onsubmit=e=>{e.preventDefault();act(()=>once('accountForm',async()=>{const result=await api('create',{phone:$('accountPhone').value.trim(),password:$('accountPassword').value,name:$('name').value.trim(),budget:$('budget').value,task_limit:Number($('limit').value)});$('name').value='';$('accountPhone').value='';$('accountPassword').value='';await refresh();message(result.message||'申请已提交到待审核列表。请核对后点击“通过审核”。');}));};
  $('approvalForm').onsubmit=e=>{e.preventDefault();act(()=>once('approvalForm',async()=>{await api('review',{id:reviewing,decision:'approve',budget:$('reviewBudget').value,task_limit:Number($('reviewLimit').value)});$('reviewDialog').close();await refresh();message('审核已通过。客户现在可以使用手机号和注册时设置的密码登录。');}));};
  $('editForm').onsubmit=e=>{e.preventDefault();act(()=>once('editForm',async()=>{await api('update',{id:editing,budget:$('editBudget').value,task_limit:Number($('editLimit').value),enabled:$('enabled').checked});$('editDialog').close();await refresh();message('客户额度和状态已更新。');}));};
  $('closeEdit').onclick=()=>$('editDialog').close();$('closeResolve').onclick=()=>$('resolveDialog').close();$('closeReview').onclick=()=>$('reviewDialog').close();
  $('resolveForm').onsubmit=e=>{e.preventDefault();act(()=>once('resolveForm',async()=>{await api('resolve',{id:resolving,consume:$('consume').value==='true',note:$('resolveNote').value,confirmed:$('confirmed').checked});$('resolveDialog').close();await refresh();message('任务已结案，未重新提交生成。');}));};
  clearLogin.onclick=()=>act(async()=>{clearLogin.disabled=true;try{const response=await fetch('/api/customer/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}),data=await response.json();if(!response.ok||!data.ok)throw new Error(data.message||'退出客户登录未完成，请重试。');if(ticket){await api('login',{ticket});await refresh(true);message('已退出客户账号，进入客户管理。');}else{needsLogin();message('已退出客户账号。返回普通创作可点上方“返回创作工作台”；管理客户请双击桌面“朝明AI 客户管理”。');}}finally{clearLogin.disabled=false;}});
  $('refresh').onclick=()=>act(()=>refresh());
  const fragment=new URLSearchParams(location.hash.slice(1));const ticket=fragment.get('ticket');if(ticket)history.replaceState(null,'',location.pathname+location.search);
  lockForms(true);act(async()=>{
    if(ticket)await api('login',{ticket});
    await refresh(true);
    const setup=new URLSearchParams(location.search).get('setup');
    if(setup==='operations'&&!$('customerOperations').hidden){
      document.title='客户运行状态 · 朝明AI';
      $('customerOperations').scrollIntoView({block:'start',behavior:'instant'});
      $('refreshOperations').focus({preventScroll:true});
    }
    if(setup==='api'&&!$('apiCenter').hidden){
      document.title='客户 API 配置中心 · 朝明AI';
      selectService('copy');
      $('apiCenterTitle').focus({preventScroll:true});
      if(window.scrollY>0)$('apiCenter').scrollIntoView({block:'start'});
    }
    if(setup==='cosyvoice'&&savedServices){
      selectService('tts');
      loadVoiceForm('cosyvoice');
      $('panel_tts').scrollIntoView({block:'start'});
      $('ttsKey').focus({preventScroll:true});
    }
  });
})();

(() => {
  const heading = document.getElementById('adminPageTop');
  const backToTop = document.getElementById('adminBackToTop');
  function syncVisibility() {
    backToTop.hidden = window.scrollY < Math.min(320, window.innerHeight / 2);
  }
  window.addEventListener('scroll', syncVisibility, {passive: true});
  window.addEventListener('pageshow', syncVisibility);
  backToTop.addEventListener('click', () => {
    window.scrollTo({top: 0, behavior: 'instant'});
    heading.focus({preventScroll: true});
  });
  syncVisibility();
})();
