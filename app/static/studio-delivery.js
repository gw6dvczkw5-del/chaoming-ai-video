/* Optional operator branding and local delivery checks. No changes to the source project or export. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  if (!$('talkWorkspace') || !$('promoResultLinks') || window.StudioDelivery) return;
  async function send(action, body = {}) {
    const file = body instanceof FormData;
    const response = await fetch('/api/creator/delivery/' + action, {
      method:'POST', headers:file ? {} : {'Content-Type':'application/json'},
      body:file ? body : JSON.stringify(body)
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) throw Error(data.message || '服务未响应，请稍后重试。');
    return data;
  }
  const text = (tag, value, cls='') => {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = value;
    return el;
  };
  function source(promo) {
    const anchor = promo ? $('promoFinalDownload') :
      !$('finalDownload').hidden ? $('finalDownload') : $('originalDeliveryDownload');
    if (!anchor?.getAttribute('href') || anchor.closest('[hidden]') || !anchor.getClientRects().length ||
        anchor.origin !== location.origin) return '';
    return anchor.pathname;
  }
  function merchant() {
    if (!$('promoView').hidden) return window.FangxinPromoBridge?.snapshot() || {};
    return {merchant:$('talkWorkspace').hidden ? '' : $('merchant').value.trim()};
  }
  function mediaInfo({width,height,seconds,audio}) {
    return text('span', width + ' × ' + height + ' · ' + seconds.toFixed(1) + ' 秒 · ' +
      (audio ? '有音轨' : '无音轨'), 'sd-info');
  }
  function summary(el, report, card=false) {
    el.replaceChildren();
    if (!report) {
      el.textContent = '未能完成自动抽查，请播放核对。';
      return;
    }
    const {warnings, partial} = report;
    el.append(mediaInfo(report));
    el.append(text('strong', warnings.length ? warnings.join(' · ') : '抽查未发现异常',
                   warnings.length ? 'sd-warn' : 'sd-good'));
    const detail = document.createElement('details');
    detail.append(text('summary', '抽查范围与人工复核'));
    detail.append(text('p', (partial ? '仅抽查开头、中间和结尾各 12 秒' : '按全片时长抽查') +
      '，每秒取 3 帧查黑屏，检测连续 1.5 秒以上的静音，并比对音画轨时长。' +
      (card ? '图片片尾默认静音。' : '') + '请回放确认字幕、Logo 没有挡脸，口型和声音同步。'));
    el.append(detail);
  }

  const dialog = document.createElement('dialog');
  dialog.id = 'studioBrand';
  dialog.setAttribute('aria-labelledby', 'sdTitle');
  dialog.innerHTML = '<form id="sdForm">' +
    '<header><h2 id="sdTitle">门店品牌设置</h2><button type="button" id="sdClose" aria-label="关闭品牌设置">×</button></header>' +
    '<label>门店档案<select id="sdShop" name="shop" required></select></label>' +
    '<fieldset id="sdFiles"><div class="sd-grid">' +
    '<div><label>品牌 Logo<input type="file" name="logo" accept="image/jpeg,image/png,image/webp"></label>' +
    '<div class="sd-thumb"><img alt="Logo 预览" hidden><span>推荐透明 PNG</span></div>' +
    '<label class="sd-rm"><input type="checkbox" name="remove_logo" value="1">移除 Logo</label>' +
    '<label>显示位置<select name="position"><option value="tr">右上角</option><option value="tl">左上角</option>' +
    '<option value="br">右下角</option><option value="bl">左下角</option></select></label></div>' +
    '<div><label>固定片尾<input type="file" name="ending" accept="image/jpeg,image/png,image/webp,video/mp4"></label>' +
    '<div class="sd-thumb"><img alt="片尾预览" hidden><span>图片或 15 秒内的 MP4</span></div>' +
    '<label class="sd-rm"><input type="checkbox" name="remove_ending" value="1">移除片尾</label>' +
    '<label id="sdLength">图片停留时长<select name="seconds"><option>1</option><option>2</option><option>3</option>' +
    '<option>4</option><option>5</option></select></label></div></div>' +
    '<p>Logo 与片尾可以单独使用。只在导出品牌版时添加，原片和常规下载保持不变。</p></fieldset>' +
    '<p id="sdStatus" role="status"></p><footer><button type="submit" id="sdSave">保存设置</button>' +
    '<button type="button" id="sdRender" hidden>保存并导出品牌版</button></footer></form>';
  document.body.append(dialog);
  const form = $('sdForm'), shop = $('sdShop'), status = $('sdStatus'), save = $('sdSave'), render = $('sdRender');
  Array.from(form.elements.seconds.options).forEach(o=>{o.value=o.text; o.text += ' 秒';});
  let profile={}, context=null, epoch=0, loading=false, changed=false;
  const urls = {};
  const field = name => form.elements.namedItem(name);
  function lock(value) {
    loading = value;
    shop.disabled = value || !shop.options.length;
    $('sdFiles').disabled = save.disabled = render.disabled = value || !shop.value;
    $('sdClose').disabled = value && render.dataset.rendering === '1';
  }
  function thumb(kind) {
    const input = field(kind), remove = field('remove_'+kind);
    const file = input.files[0], box = input.closest('div'), image = box.querySelector('img');
    const video = file ? /\.mp4$/i.test(file.name) : profile[kind]==='mp4';
    remove.closest('label').hidden = !profile[kind] && !file;
    if (urls[kind]) {URL.revokeObjectURL(urls[kind]);delete urls[kind];}
    if (file && !video) urls[kind] = URL.createObjectURL(file);
    const src = file ? urls[kind] : profile[kind+'Thumb'];
    if (src) image.src = src; else image.removeAttribute('src');
    image.hidden = !src || remove.checked;
    const label = box.querySelector('span');
    label.textContent = remove.checked ? '保存时移除' : video ?
      (file ? 'MP4 片尾' : '视频片尾 · ' + profile.videoSeconds.toFixed(1) + ' 秒') :
      src ? '' : kind==='logo' ? '推荐透明 PNG' : '图片或 15 秒内的 MP4';
    if (kind==='ending') $('sdLength').hidden = video && !remove.checked;
  }
  function setProfile(data) {
    profile = data;
    field('position').value = data.position || 'tr';
    field('seconds').value = data.seconds || 3;
    for (const name of ['logo','ending']) {
      field(name).value = '';
      field('remove_'+name).checked = false;
      thumb(name);
    }
    changed = false;
    render.textContent = data.logo || data.ending ? '导出品牌版' : '保存并导出品牌版';
  }
  function message(value, warning=false) {
    status.className = warning ? 'sd-warn' : '';
    status.textContent = value;
  }
  async function loadProfile() {
    const current = ++epoch;
    setProfile({});
    lock(true);
    message('');
    try {
      if (shop.value) {
        const result = await send('profile', {shop:shop.value});
        if (current === epoch) setProfile(result.profile);
      } else message(shop.options.length ? '请先选择对应门店。' : '还没有门店档案。请先新建一家门店。');
    } catch (e) {
      if (current===epoch) {shop.value='';message(e.message, true);}
    } finally { if (current===epoch) lock(false); }
  }
  async function openBrand() {
    if (dialog.open) return;
    context = cards.find(c=>source(c.promo) && source(c.promo)===c.source) || null;
    render.hidden = !context;
    save.classList.toggle('sd-primary', !context);
    const current = ++epoch, active = merchant();
    shop.replaceChildren();
    setProfile({});
    lock(true);
    message('正在读取门店…');
    dialog.showModal();
    try {
      const {shops} = await send('shops');
      if (current!==epoch) return;
      if (shops.length) shop.append(new Option('选择一家门店', ''));
      const matches = shops.filter(s=>s.name===active.merchant);
      for (const item of shops) {
        shop.append(new Option(item.name + (item.industry?' · '+item.industry:'') +
          (shops.filter(s=>s.name===item.name).length>1 ? ' · '+item.id.slice(-4) : ''),item.id));
      }
      const id = active.merchantId || (matches.length===1 ? matches[0].id : !active.merchant && shops.length===1 ? shops[0].id : '');
      shop.value = id;
      await loadProfile();
    } catch(e) { if (current===epoch) {lock(false);message(e.message,true);} }
  }
  shop.onchange = loadProfile;
  $('sdFiles').onchange = event => {
    changed = true;
    if (event.target.type==='file') field('remove_'+event.target.name).checked = false;
    for (const key of ['logo','ending']) thumb(key);
    render.textContent = '保存并导出品牌版';
    message('');
  };
  async function submit(exportNow) {
    if (loading || !shop.value) return;
    const current = epoch, selection = shop.value;
    const files = new FormData(form);
    files.set('version',profile.version || '');
    for (const key of ['logo','ending']) {
      if (field('remove_'+key).checked || !field(key).files.length) files.delete(key);
    }
    render.dataset.rendering='1';
    lock(true);
    try {
      if (changed || !profile.version) {
        message('正在保存门店设置…');
        const result = await send('save', files);
        setProfile(result.profile);
      }
      message('品牌设置已保存。可在预览与下载时导出品牌版。');
      if (!exportNow) return;
      if (!context || !context.source || source(context.promo)!==context.source)
        throw Error('当前成片已变化，请回到预览页重新选择。');
      const card = context, url = card.source;
      message('正在导出并检查品牌版，原片会保留。');
      const result = await send('export', {source:url,project:card.project,shop:selection, version:profile.version});
      if (current!==epoch || source(card.promo)!==url || card.source!==url) {
        message('品牌版已保留，重新打开原作品即可查看。');
        return;
      }
      showCopies(card,result.copies);
      dialog.close();
      card.history.scrollIntoView({block:'nearest'});
    } catch(e) { message(e.message,true); }
    finally {render.dataset.rendering=''; lock(false);}
  }
  dialog.oncancel = e => { if ($('sdClose').disabled) e.preventDefault(); };
  $('sdClose').onclick = ()=>dialog.close();
  dialog.onclose = ()=>{++epoch;setProfile({});};
  form.onsubmit = e=>{e.preventDefault(); submit(false);};
  render.onclick = ()=>submit(true);

  function showCopies(card, copies) {
    const box = card.history;
    box.querySelector('video')?.pause();
    box.replaceChildren();
    if (!copies.length) return;
    const select = document.createElement('select');
    select.setAttribute('aria-label','查看品牌版本');
    copies.forEach((copy,i)=> select.append(new Option(copy.merchant+' · 品牌版 · '+
      new Date(copy.at*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}),String(i))));
    const link = text('a','下载品牌版','sd-link');
    const play = text('button','预览品牌版');
    play.type='button';
    const player = document.createElement('video');
    player.playsInline = player.controls = player.hidden = true;
    player.preload='none';
    const info = text('div','','sd-check');
    select.onchange = ()=>{
      const copy = copies[Number(select.value)];
      player.pause();player.hidden=true;player.removeAttribute('src');
      play.textContent='预览品牌版';
      link.href=copy.url;
      link.dataset.downloadRole='品牌成片';
      window.WorkFilenames.apply(link);
      summary(info,copy.report,copy.picture);
    };
    play.onclick = ()=>{
      if (!player.hidden) {
        player.pause();player.hidden=true;
        play.textContent='预览品牌版';
      } else {
        player.src = link.href;
        player.hidden=false;
        play.textContent='收起预览';
        player.play().catch(()=>{});
      }
    };
    box.append(select,play,link,player,info);
    select.onchange();
  }
  function create(promo) {
    const box = text('div','','sd-card');
    const row = text('div','','sd-line');
    const heading = text('strong','成片质检');
    const settings = text('button','添加 Logo 或片尾');
    settings.type='button';
    settings.onclick=openBrand;
    row.append(heading,settings);
    const checks = text('div','','sd-check');
    checks.setAttribute('role','status');
    const history = text('div','','sd-history');
    box.append(row,checks,history);
    box.hidden=true;
    if (promo) $('promoResultLinks').append(box);
    else $('downloadScript').after(box);
    return {box,promo,heading,checks,history,source:''};
  }
  const cards=[create(false),create(true)];
  function promoInfo(card) {
    // Reuse the report above the download buttons, including after switching projects.
    const url = card.source.replace(/^\/customer\/studio\//,'/');
    const info = window.PromoFinalCheck?.metadata(url,card.project);
    card.checks.replaceChildren(...(info ? [mediaInfo(info)] : []));
  }
  window.addEventListener('promo:checked',()=>promoInfo(cards[1]));
  function inspect(card,url) {
    if(!card.promo)return inspectNow(card,url);
    // Only one local inspection runs at once. Ignore intermediate versions on quick switches.
    const current=card.inspection=(card.inspection||Promise.resolve()).then(()=>{
      if(card.source===url&&card.inspection===current)return inspectNow(card,url);
    });
    return current;
  }
  async function inspectNow(card, url) {
    const {checks}=card;
    checks.textContent='正在抽查黑屏、静音和音画时长…';
    try {
      const result = await send('inspect',{source:url});
      if (card.source===url) summary(checks,result.report);
    } catch(e) {
      if (card.source!==url) return;
      const retry=text('button','重新检查');
      retry.type='button';
      retry.onclick=()=>inspect(card,url);
      checks.replaceChildren(text('span',e.message),retry);
    }
  }
  function refresh() {
    for (const card of cards) {
      // The director can save several mixes in a row. Inspect the final one on close.
      if (card.promo && $('shopDirector')?.open) continue;
      const url = source(card.promo);
      const project = url ? (card.promo ? merchant().projectId : window.FangxinCreator?.identity().id) || '' : '';
      if (card.source===url && card.project===project) continue;
      card.project=project;
      card.source=url;
      card.box.hidden=!url;
      showCopies(card,[]);
      if (!url) continue;
      if (card.promo && window.PromoFinalCheck && $('promoFinalCheck')) {
        card.heading.textContent='品牌版本';
        promoInfo(card);
      } else {
        card.heading.textContent = !card.promo && $('finalDownload').hidden ? '原片质检' : '成片质检';
        inspect(card,url);
      }
      send('copies',{source:url,project}).then(r=>{
        if (card.source===url && card.project===project && !card.history.childElementCount) showCopies(card,r.copies);
      }).catch(()=>{});
    }
  }
  let timer;
  const watcher = new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(refresh,150);});
  for (const el of [$('talkWorkspace'),$('promoView'),$('promoResultLinks'),$('finalDownload'),
       $('originalDeliveryDownload'),$('promoFinalDownload'),document.querySelector('[data-panel="6"]'),
       document.querySelector('[data-promo-panel="2"]')]) {
    if (el) watcher.observe(el,{attributes:true,attributeFilter:['hidden','href']});
  }
  window.StudioDelivery = {openBrand,refresh};
  refresh();
})();
