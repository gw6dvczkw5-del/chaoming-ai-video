(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const bridge = window.FangxinPromoBridge;
  const view = $('promoView');
  const base = '/api/creator/promo-library';
  const fields = {name:'shopFlowName', industry:'shopFlowIndustry', facts:'shopFlowFacts', address:'shopFlowAddress', offer_conditions:'shopFlowOffer'};
  const stages = [...$('shopFlowNav').querySelectorAll('[data-shop-stage]')];
  let merchants = [], items = [], categories = [], knownOwners = new Map();
  let profileLoad = 'loading';
  let shop = null, draftId = '', selected = new Set(), stage = 'profile';
  let pending = false, version = 0, legacy = false;
  let referenceArrival = null;
  let mediaMode = 'auto', modeChosen = false, libraryOpen = false, uploadOpen = false;
  const isReference = () => mediaMode === 'reference';
  function switchMode(next, explicit = true) {
    modeChosen = explicit;
    if (next !== mediaMode) {
      $('shopFlowMedia').querySelectorAll('video').forEach(video => video.pause());
      mediaMode = next;
      libraryOpen = false;
    }
    $('shopFlowMedia').dataset.mode = mediaMode;
    $('shopModeAuto').setAttribute('aria-pressed', String(!isReference()));
    $('shopModeReference').setAttribute('aria-pressed', String(isReference()));
    $('shopAutoSettings').hidden = isReference();
    $('shopReference').hidden = !isReference();
  }
  function renderLibrary() {
    const hasItems = items.length > 0;
    const showClips = !isReference() || libraryOpen || !hasItems;
    $('shopLibraryCount').textContent = hasItems ? items.length + ' 段' : '';
    $('shopLibraryClips').hidden = !showClips;
    $('shopLibraryToggle').hidden = !isReference() || !hasItems;
    $('shopLibraryToggle').textContent = showClips ? '收起素材' : '查看素材';
    $('shopLibraryToggle').setAttribute('aria-expanded', String(showClips));
    $('shopFlowRefresh').hidden = !showClips;
    $('shopUploadPanel').hidden = hasItems && !uploadOpen;
    $('shopUploadToggle').hidden = !hasItems;
    $('shopUploadToggle').textContent = uploadOpen ? '收起上传' : '＋ 上传实拍';
    $('shopUploadToggle').setAttribute('aria-expanded', String(!hasItems || uploadOpen));
  }
  function showUpload() {
    uploadOpen = true;
    renderLibrary();
  }
  $('shopLibraryToggle').onclick = () => {
    libraryOpen = !libraryOpen;
    if (!libraryOpen) $('shopFlowGrid').querySelectorAll('video').forEach(v => v.pause());
    renderLibrary();
  };
  $('shopUploadToggle').onclick = () => {
    uploadOpen = !uploadOpen;
    renderLibrary();
  };
  const selectable = () => [...$('shopFlowGrid').querySelectorAll('input[data-attached="false"]')];
  $('shopPickAll').onclick = () => {
    if (isReference() || pending || bridge.snapshot().busy) return;
    // Only include visible, editable cards. Already attached clips stay locked.
    const checks = selectable();
    const add = checks.some(input => !input.checked);
    for (const input of checks) {
      input.checked = add;
      if (add) selected.add(input.value);
      else selected.delete(input.value);
    }
    status(); updateControls();
  };
  function pickMode(next) {
    switchMode(next);
    updateControls();
  }
  $('shopModeAuto').onclick = () => pickMode('auto');
  $('shopModeReference').onclick = () => pickMode('reference');
  const pageSize = 12;
  let shown = pageSize;
  const row = (tag, text) => Object.assign(document.createElement(tag), {textContent:text});
  const stageButton = name => stages.find(button => button.dataset.shopStage === name);
  const reference = window.ShopReferenceGuide.mount({
    request, showUpload, isReference,
    loaded: guide => {
      // A late response must not take the user away from a chosen path.
      if (guide && !modeChosen && !selected.size && !uploadOpen && !$('shopFlowConsent').checked)
        pickMode('reference');
    },
    changed: state => {
      const locked = pending || bridge.snapshot().busy || (state.busy && state.task !== 'load');
      $('shopModeAuto').disabled = $('shopModeReference').disabled = locked;
      $('shopModeReferenceHint').textContent = state.id ? '继续上次的清单，或更换参考片' : '贴链接或传视频，按它的节奏剪';
      $('shopFlowGuide').hidden = isReference();
      if (stage === 'media' && isReference()) {
        const hasEdit = legacy || !!ownedClips().length;
        stageButton('edit').disabled = locked || (!hasEdit && (!state.reviewed || state.stale || !state.used));
      }
      renderLibrary();
    },
    snapshot: () => ({shop, items, attached:ownedClips(), locked:pending || bridge.snapshot().busy}),
    openEditor: (guide, assignments) => openEditor({guide, assignments})
  });

  // Only retry the toolbar asset on a network failure. Never replay an action.
  function retryToolbar(event) {
    const script = event.target;
    if (!(script instanceof HTMLScriptElement) || !script.src || window.PromoUpgrade) return;
    const url = new URL(script.src);
    if (url.origin !== location.origin || !url.pathname.endsWith('/static/promo-upgrade.js')) return;
    document.removeEventListener('error', retryToolbar, true);
    const retry = document.createElement('script');
    retry.src = script.src;
    retry.onerror = () => { $('shopToolWarning').hidden = false; };
    retry.onload = () => {
      if (!window.PromoUpgrade) return retry.onerror();
      if (shop) reference.redraw();
      updateControls();
    };
    script.after(retry);
  }
  document.addEventListener('error', retryToolbar, true);
  window.addEventListener('load', () => document.removeEventListener('error', retryToolbar, true), {once:true});

  async function request(path, options = {}) {
    let response;
    try {
      response = await fetch(path, {cache:'no-store', ...options});
    } catch {
      throw Error('暂时连不上工作台。已保留你填写的资料，请稍后重试。');
    }
    const result = await response.json().catch(() => null);
    if (!response.ok || !result?.ok)
      throw Object.assign(Error(result?.message || '工作台暂时未能完成操作，请重试。'), {status:response.status});
    return result;
  }
  function post(path, data) {
    return request(base + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  }
  function status(message = '') {
    $('shopFlowStatus').textContent = message;
    $('shopFlowStatus').hidden = !message;
  }
  function ownedClips() {
    const snap = bridge.snapshot();
    return snap.merchantId && snap.merchantId !== shop?.id ? [] : snap.clips;
  }
  function updateControls() {
    const count = ownedClips().length + selected.size;
    const activeLock = pending || bridge.snapshot().busy;
    $('shopFlowCount').textContent = '本片已选 ' + count + ' 段';
    $('shopFlowEdit').disabled = activeLock || !count;
    $('shopFlowFiles').disabled = activeLock || !shop || !$('shopFlowConsent').checked;
    $('shopFlowConsent').disabled = activeLock;
    $('shopFlowCategory').disabled = activeLock;
    $('shopFlowStorage').disabled = activeLock;
    $('shopFlowContinue').disabled = activeLock;
    $('shopFlowBack').disabled = activeLock;
    $('shopFlowRefresh').disabled = activeLock;
    $('shopFlowMore').disabled = activeLock;
    $('shopFlowNew').disabled = activeLock;
    for (const button of stages) button.disabled = activeLock;
    stageButton('media').disabled ||= stage === 'profile' && !shop;
    stageButton('edit').disabled ||= !(legacy || (stage === 'media' && count) || stage === 'edit' || (stage === 'profile' && bridge.snapshot().clips.length));
    $('shopFlowGrid').querySelectorAll('input').forEach(input => {input.disabled = activeLock || isReference() || input.dataset.attached === 'true';});
    const checks = selectable(), all = $('shopPickAll');
    all.hidden = isReference() || checks.length < 2;
    all.disabled = activeLock;
    all.textContent = (checks.every(input => input.checked) ? '取消全选' : '全选') + (shown < items.length ? '已显示素材' : '');
    $('shopFlowProfiles').querySelectorAll('button').forEach(button => button.disabled = activeLock);
    for (const id of Object.values(fields)) $(id).disabled = activeLock;
    reference.updateControls();
    window.PromoUpgrade?.flow({stage,activeLock,count,total:items.length,selected:selected.size,shop:shop?.name||'',reference:reference.summary()});
  }
  function show(name) {
    stage = view.dataset.shopStage = name;
    if(name !== 'edit') delete view.dataset.shopCatalog;
    $('shopFlowCatalogStart').hidden = view.dataset.shopCatalog !== 'true';
    $('shopFlowProfile').hidden = name !== 'profile';
    $('shopFlowMedia').hidden = name !== 'media';
    if (name === 'media') $('shopFlowUploadFeedback').append($('shopFlowStatus'));
    else if (name === 'profile') $('shopFlowContinue').after($('shopFlowStatus'));
    else $('shopFlowCatalogStart').before($('shopFlowStatus'));
    if (name !== 'media') $('shopFlowMedia').querySelectorAll('video').forEach(video => video.pause());
    if (name === 'media' && referenceArrival) switchMode('reference');
    stages.forEach(button => {
      if(button.dataset.shopStage === name) button.setAttribute('aria-current','step');
      else button.removeAttribute('aria-current');
    });
    $('shopFlowCurrent').textContent = name === 'profile' ? '' : shop?.name || bridge.snapshot().merchant || '';
    $('shopFlowTools').hidden = name !== 'edit' || view.dataset.shopGuided !== 'true';
    status();
    updateControls();
    window.scrollTo({top:0});
    if (name === 'media' && referenceArrival && shop) {
      reference.importSource(referenceArrival);
      referenceArrival = null;
    }
  }
  async function action(fn, lock = false) {
    if (pending || bridge.snapshot().busy) return;
    const current = version;
    const guard = () => { if (current !== version) throw Error('作品已切换。'); };
    pending = true;
    updateControls(); status();
    try {
      if (lock) await bridge.withProjectLock(async projectGuard => fn(() => {guard();projectGuard();}));
      else await fn(guard);
    } catch (error) { if (current === version) status(error.message); }
    finally { if (current === version) {pending = false;updateControls();} }
  }
  function editProfile(profile) {
    draftId = profile?.id || '';
    for (const [key,id] of Object.entries(fields)) $(id).value = profile?.[key] || '';
    $('shopFlowFormTitle').textContent = draftId ? '门店资料' : '新建门店档案';
    $('shopFlowContinue').textContent = draftId ? '使用这家门店，去选素材 →' : '保存档案，去上传素材 →';
    $('shopFlowProfiles').querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.shopId === draftId)));
  }
  function drawProfiles() {
    const box = $('shopFlowProfiles'); box.replaceChildren();
    for (const entry of merchants) {
      const button = document.createElement('button');
      button.type = 'button'; button.dataset.shopId = entry.id;
      button.append(row('strong',entry.name),row('small',[entry.industry,entry.address].filter(Boolean).join(' · ') || '门店档案'));
      button.onclick = () => {
        if (entry.id === draftId) return showCurrentProfile();
        editProfile(entry);status();
      };
      box.append(button);
    }
    if (profileLoad === 'failed') {
      const retry = row('button','重新加载门店');
      retry.type = 'button';
      retry.onclick = () => action(guard => profiles(guard, true));
      box.append(row('p','门店列表加载失败。'),retry);
    } else if (!merchants.length) {
      box.append(row('p',profileLoad === 'loading'?'正在读取门店…':'还没有门店，填写资料即可建立第一份档案。'));
    }
  }
  async function profiles(guard, keepDraft = false) {
    let j;
    try {
      j = await request(base + '/list');
    } catch (error) {
      guard();
      profileLoad = 'failed';
      drawProfiles();
      throw error;
    }
    guard();
    profileLoad = 'ready';
    merchants = j.merchants || [];
    knownOwners = new Map((j.items || []).map(item=>[item.id,item.merchant_id]));
    drawProfiles();
    if (!keepDraft) {
      const current = shop?.id || bridge.snapshot().merchantId;
      editProfile(merchants.find(m => m.id === current));
    }
  }
  function drawMedia(appendFrom = 0) {
    const grid = $('shopFlowGrid');
    if (!appendFrom) grid.replaceChildren();
    const attached = new Set(ownedClips().map(c => c.libraryId).filter(Boolean));
    for (const item of items.slice(appendFrom,shown)) {
      const card = document.createElement('article');
      const video = document.createElement('video');
      video.controls = true;video.playsInline = true;video.preload = 'metadata';video.src = window.WorkbenchMediaPlayback.previewUrl(item.url);
      video.onloadedmetadata = () => {if(video.paused && Number.isFinite(video.duration)) video.currentTime = Math.min(.05,video.duration/2);};
      const label = document.createElement('label'), check = document.createElement('input');
      check.type = 'checkbox';check.value = item.id;
      check.dataset.attached = String(attached.has(item.id));
      check.checked = attached.has(item.id) || selected.has(item.id);
      check.onchange = () => {

        if(check.checked) selected.add(item.id);else selected.delete(item.id);
        status();updateControls();
      };
      label.append(check,row('strong',window.PromoDeviceVideo.storedName(item.name,item.ext)));
      label.title = label.textContent;
      const category = categories.find(c => c.id === item.category);
      const note = attached.has(item.id) ? ' · 本片已采用' : '';
      const storage = item.storage_mode === 'compress' ? ' · 压缩版' : ' · 原画质';
      card.append(label,video,row('small',(category?.name || '其他') + ' · ' + Number(item.duration || 0).toFixed(1) + ' 秒' + storage + note));grid.append(card);
    }
    if (!items.length) grid.append(row('p','本店还没有实拍视频。上传后可在这里预览和选片。'));
    $('shopFlowMore').hidden = shown >= items.length;
    $('shopFlowMore').textContent = '再看 ' + Math.min(pageSize,Math.max(0,items.length-shown)) + ' 段 · 共 ' + items.length + ' 段';
    if (shop) window.FangxinShootGuide?.update($('shopFlowGuide'),bridge.snapshot().strategy,shop.industry || '',items.filter(i => selected.has(i.id) || attached.has(i.id)).map(i=>i.category),shop.id);
    reference.redraw();updateControls();
  }
  async function media(guard) {
    const result = await request(base + '/list?merchant_id=' + encodeURIComponent(shop.id));guard();
    shop = (result.merchants || []).find(entry=>entry.id === shop.id) || shop;
    items = (result.items || []).filter(i => i.merchant_id === shop.id && i.status === 'active');
    const available = new Set(items.map(i => i.id));
    selected = new Set([...selected].filter(id => available.has(id)));
    categories = result.categories || [];
    const dropdown = $('shopFlowCategory'), previous = dropdown.value;
    dropdown.replaceChildren(...categories.map(c => new Option(c.name,c.id)));
    dropdown.value = categories.some(c=>c.id===previous) ? previous : 'other';
    $('shopFlowMediaTitle').textContent = shop.name + ' · 门店素材';
    try {localStorage.setItem('studio:last-store',shop.id);} catch {/* Private browsing. */}
    reference.changeShop(shop.id);
    drawMedia();
  }
  function profileAllowed(id) {
    const snap = bridge.snapshot();
    const mismatched = snap.clips.some(clip=>clip.libraryId && knownOwners.has(clip.libraryId) && knownOwners.get(clip.libraryId) !== id);
    if (mismatched || (snap.clips.length && snap.merchantId && snap.merchantId !== id))
      throw Error('这条作品已经使用其他门店的素材。制作其他门店的视频，请从首页新建宣传片。');
  }
  $('shopFlowForm').onsubmit = event => {
    event.preventDefault();
    action(async guard => {
      if (profileLoad !== 'ready') await profiles(guard, true);
      profileAllowed(draftId);
      const data = Object.fromEntries(Object.entries(fields).map(([key,id])=>[key,$(id).value.trim()]));
      if(!data.name) throw Error('请填准确的门店名称。');
      let entry = merchants.find(m => m.id === draftId);
      if(!entry || Object.keys(data).some(key => (entry[key] || '') !== data[key])){
        if(entry) data.id = entry.id;
        const saved = await post('/merchant/save',data);guard();
        entry = saved.merchant;
        shopChanged = true;
        merchants = [entry,...merchants.filter(m => m.id !== entry.id)];
        drawProfiles();editProfile(entry);
      }
      if(shop?.id !== entry.id) {
        selected.clear();items = [];shown = pageSize;
        uploadOpen = libraryOpen = false;switchMode('auto', false);
        drawMedia();$('shopFlowConsent').checked = false;
      }
      shop = entry;
      window.FangxinPromoStudio?.rememberShop?.(entry);
      await media(guard);guard();show('media');
    },true);
  };
  function showCurrentProfile() {
    $('shopFlowName').focus({preventScroll:true});
    $('shopFlowName').scrollIntoView({block:'nearest'});
    window.StudioShell?.toast(draftId?'正在编辑这家门店，已保留当前填写的内容。':'正在新建门店，请填写门店资料。');
  }
  $('shopFlowNew').onclick = () => {
    if(!draftId)return showCurrentProfile();
    editProfile(null);status();$('shopFlowName').focus();
  };
  $('shopFlowConsent').onchange = updateControls;
  $('shopFlowFiles').onchange = () => {
    const files = [...$('shopFlowFiles').files];$('shopFlowFiles').value = '';
    if(!files.length) return;
    action(async guard => {
      const merchantId = shop?.id, category = $('shopFlowCategory').value || 'other';
      if (!merchantId || !$('shopFlowConsent').checked) throw Error('先选择门店，并确认有权保存实拍。');
      const mode = $('shopFlowStorage').value, uploadVersion = version, failures = [];
      const previouslyAvailable = new Set(items.map(asset => asset.id));
      let done = 0, keptSmaller = 0;
      for (const [index,file] of files.entries()) {
        const progress = message => {if(version===uploadVersion && shop?.id===merchantId && stage==='media')status((index+1) + ' / ' + files.length + ' · ' + file.name + ' · ' + message);};
        try {
          let {item,compression_skipped} = await window.PromoDeviceVideo.upload(file,{mode,merchant:merchantId,category,progress});guard();
          if(item.status === 'removed'){
            ({item} = await post('/restore',{id:item.id}));guard();
          }
          if(!isReference() && !ownedClips().some(c => c.libraryId === item.id)) selected.add(item.id);
          if(compression_skipped || item.compression_skipped)keptSmaller++;
          done++;
        } catch(error) {
          guard();failures.push(file.name + '：' + error.message);
        }
      }
      await media(guard);guard();
      if (done && items.some(asset => !previouslyAvailable.has(asset.id))) reference.footageChanged();
      status('本次已入库 ' + done + ' 段。' + (keptSmaller ? keptSmaller+' 段原片更小，已保留原片。' : '') +
        (failures.length ? failures.join('；') : isReference() ? '已加入本店素材库，可按参考片选镜。' : '核对选片后即可剪辑。'));
    },true);
  };
  function openEditor({guide, assignments, director} = {}) {
    return action(async guard => {
      if (!shop) { if(legacy){show('edit');return;}throw Error('请先选择门店。'); }
      profileAllowed(shop.id);
      const snap = bridge.snapshot();
      const requested = guide ? new Set() : new Set(selected);
      if (guide) {
        bridge.checkReferenceGuide(guide, assignments);
        if (guide.shop_id !== shop.id) throw Error('门店已切换，请重新选择本店的拍摄清单。');
        const attachedIds = new Set(snap.clips.map(c => c.libraryId));
        if (director && !$('shopFlowGrid').querySelector('input') && snap.clips.length && !items.length) {
          await media(guard);guard();
        }
        const available = new Set(items.map(m => m.id));
        const reviewed = assignments.some(row => row.reviewed);
        const plannedIds = new Set(assignments.map(row => row.libraryId));
        if (reviewed && snap.clips.some(clip => !plannedIds.has(clip.libraryId)))
          throw Error('当前作品还有方案以外的镜头。请新建一条宣传片后使用此方案，或在精细调整中整理当前镜头。');
        for (const assignment of assignments) {
          if (!available.has(assignment.libraryId)) throw Error('清单素材已变更，请刷新后重选。');
          if (!attachedIds.has(assignment.libraryId)) requested.add(assignment.libraryId);
        }

      }
      if (!requested.size && !snap.clips.length) throw Error('请至少选一段门店实拍。');

      if (requested.size){
        const {items: clips} = await post('/use',{ids:[...requested]});guard();
        if(clips.length !== requested.size || clips.some(i=>i.merchant_id !== shop.id || !requested.has(i.id))) throw Error('门店素材发生变化，请刷新后重选。');
        await bridge.addClips(clips);guard();
        for (const id of requested) selected.delete(id);
        drawMedia();
      }
      if (snap.merchantId !== shop.id || !snap.projectId || shopChanged) bridge.applyMerchant(shop);
      window.FangxinPromoStudio?.rememberShop?.(shop);
      if (!$('promoName').value.trim()) $('promoName').value = shop.name + ' · 门店宣传片';
      if (guide) {await bridge.applyReferenceGuide(guide, assignments);guard();}
      if (director) {
        bridge.setStrategy(director.goal);
        for (const [field,value] of [['studioTitle',director.title],['studioSubtitle',director.subtitle]]) {
          $(field).value=value.trim();
          $(field).dispatchEvent(new Event('input',{bubbles:true}));
        }
      }
      await bridge.save();guard();shopChanged = false;
      drawMedia();view.dataset.shopGuided = 'true';show('edit');
      if (director) director.saved=true;
    },true);
  }
  let shopChanged = false;
  $('shopFlowEdit').onclick = openEditor;
  $('shopFlowTools').onclick = () => {
    const expanded = $('shopFlowTools').getAttribute('aria-expanded') !== 'true';
    $('shopFlowTools').setAttribute('aria-expanded',String(expanded));
    $('shopFlowTools').textContent = expanded ? '收起镜头与素材工具' : '查看已用镜头与素材工具';
  };
  $('shopFlowRefresh').onclick = () => action(media);
  $('shopFlowMore').onclick = () => {const previous = shown;shown += pageSize;drawMedia(previous);};
  function goProfile() {if(pending || bridge.snapshot().busy) return;show('profile');action(profiles);}
  $('shopFlowCatalogStart').onclick = goProfile;
  $('shopFlowBack').onclick = goProfile;
  stageButton('profile').onclick = () => stage === 'profile' && profileLoad === 'ready' ? showCurrentProfile() : goProfile();
  stageButton('media').onclick = () => {
    if(pending || bridge.snapshot().busy) return;
    if(stage === 'media'){
      window.scrollTo({top:0});
      return window.StudioShell?.toast('当前是门店素材，已保留你的选择。');
    }
    if(stage === 'profile') {$('shopFlowForm').requestSubmit();return;}
    if (!shop) {goProfile();return;}
    show('media');action(media);
  };
  stageButton('edit').onclick = () => {
    if(pending || bridge.snapshot().busy) return;
    if (stage === 'media' && isReference()) {
      if (legacy || ownedClips().length) show('edit');
      else reference.continueGuide();
      return;
    }
    if (stage === 'media' && (selected.size || !legacy)) {openEditor();return;}
    if (legacy || bridge.snapshot().clips.length) show('edit');
  };
  const entryUrl = new URLSearchParams(location.search);
  let entryShop = entryUrl.get('view') === 'store' ? entryUrl.get('shop') : '';
  window.FangxinShopFlow = {
    async prepareAuto(merchant) {
      if (!merchant || merchant !== shop?.id || stage !== 'media' || pending || reference.summary().busy)
        throw Error('门店或素材发生了变化，请重新确认。');
      // Read only. A new automatic job must never add footage to an existing finished work.
      profileAllowed(merchant);
      const ids=[...selected], ticket=version;
      const batch=ids.length?await post('/use',{ids}):{items:[],merchant:shop};
      if (ticket!==version || stage!=='media' || shop?.id!==merchant || batch.merchant?.id!==merchant ||
          batch.items.length!==ids.length || ids.length!==selected.size ||
          batch.items.some((item,i)=>item.id!==ids[i]||item.merchant_id!==merchant||!selected.has(item.id)))
        throw Error('门店素材发生变化，请刷新后重选。');
      return batch;
    },
    checkDirector() {
      if (!window.CustomerStudio || pending || bridge.snapshot().busy) throw Error('当前作品正在处理，请稍后再试。');
      bridge.checkReferenceGuide();
      if ($('naturalVoiceText').value.trim() || $('promoVoicePlayer').getAttribute('src'))
        throw Error('当前稿已有台词或旁白，已保留原稿。请在新作品中采用导演分镜。');
    },
    async adoptDirector(input) {
      this.checkDirector();
      await openEditor(input);
      if (!input.director.saved) throw Error($('shopFlowStatus').textContent || '暂时无法采用这份分镜。');
    },
    directorSelection() {
      const attached=ownedClips();
      return {shop_id:shop?.id, name:shop?.name, incomplete:attached.some(c=>!c.libraryId),
        ids:[...new Set([...attached.map(c=>c.libraryId).filter(Boolean),...selected])]};
    },
    status:()=>({stage,busy:pending||reference.summary().busy,merchantId:shop?.id||draftId}),
    startAt(name,id) {entryShop=name==='media'?(id||'recent'):'';},
    continueGuide:()=>reference.continueGuide(),
    openReference(input) {
      if (pending || bridge.snapshot().busy) return;
      referenceArrival = input;
      if (!shop) {
        goProfile();
        status('先选一家门店，参考视频会带到这家店的拍摄清单。');
        return;
      }
      action(async guard => {await media(guard);guard();show('media');});
    },
    browseTemplates(){++version;pending=false;view.dataset.shopCatalog='true';show('edit');},
    enter() {
      ++version;pending=false;selected.clear();shop=null;shopChanged=false;items=[];shown=pageSize;
      uploadOpen = libraryOpen = false;switchMode('auto', false);
      reference.changeShop('');referenceArrival = null;
      $('shopFlowConsent').checked=false;
      $('shopFlowStorage').value='original';
      $('shopFlowTools').setAttribute('aria-expanded','false');$('shopFlowTools').textContent='查看已用镜头与素材工具';
      const snap = bridge.snapshot();legacy=Boolean(snap.projectId);
      delete view.dataset.shopCatalog;
      view.dataset.shopGuided=String(Boolean(snap.merchantId));
      if(legacy){
        if(snap.merchantId) shop={id:snap.merchantId,name:snap.merchant};
        show('edit');return;
      }
      merchants=[];profileLoad='loading';drawProfiles();editProfile(null);
      const id=entryShop;entryShop='';
      if(id!=='recent'&&!/^[a-f0-9]{32}$/.test(id || '')){goProfile();return;}
      show('profile');
      action(async guard=>{
        await profiles(guard);
        let recent='';
        try {recent=localStorage.getItem('studio:last-store');} catch {/* Private browsing. */}
        const entry=id==='recent' ? merchants.find(m=>m.id===recent)||merchants[0] : merchants.find(item=>item.id===id);
        if(!entry&&id==='recent'){status('先建立门店档案，即可上传和管理实拍。');return;}
        if(!entry)throw Error('找不到这家门店，请选择现有门店。');
        shop=entry;editProfile(entry);
        await media(guard);guard();show('media');
      });
    }
  };
})();
