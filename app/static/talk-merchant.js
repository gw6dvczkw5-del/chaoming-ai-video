(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const dialog = $('talkMerchantDialog');
  const form = $('talkMerchantForm');
  const fields = {name:'talkMerchantName', industry:'talkMerchantIndustry', facts:'talkMerchantFacts', address:'talkMerchantAddress', offer_conditions:'talkMerchantOffer'};
  const base = '/api/creator/promo-library';
  let merchants = [], selectedId = '', epoch = 0, loading = false, saving = false, finish;

  function message(text = '') {
    $('talkMerchantStatus').textContent = text;
  }
  function controls() {
    $('talkMerchantContinue').disabled = loading || saving;
    $('talkMerchantContinue').textContent = saving ? '正在保存商家资料…' : '确认商家，写口播文案 →';
    form.setAttribute('aria-busy', String(saving));
    dialog.querySelectorAll('input,textarea,[data-merchant-id],#talkMerchantNew,#talkMerchantRetry').forEach(element => {element.disabled = saving;});
  }
  function edit(merchant) {
    selectedId = merchant?.id || '';
    for (const [field,id] of Object.entries(fields)) $(id).value = merchant?.[field] || '';
    $('talkMerchantFormTitle').textContent = merchant ? '核对商家资料' : '新建商家档案';
    $('talkMerchantList').querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.merchantId === selectedId)));
    message();
  }
  async function request(path, data) {
    let response;
    try {
      response = await fetch(base + path, data === undefined ? {cache:'no-store'} : {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
      });
    } catch {
      throw Error('暂时连不上工作台，已保留填写的资料。请重试。');
    }
    const result = await response.json().catch(() => null);
    if (!response.ok || !result?.ok) throw Error(result?.message || '商家资料未能保存，请重试。');
    return result;
  }
  async function load() {
    const current = epoch;
    loading = true;
    controls();
    message('正在读取商家档案…');
    $('talkMerchantRetry').hidden = true;
    try {
      const result = await request('/list');
      if (current !== epoch) return;
      merchants = result.merchants || [];
      const list = $('talkMerchantList');
      list.replaceChildren();
      for (const merchant of merchants) {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.merchantId = merchant.id;
        button.setAttribute('aria-pressed', String(merchant.id === selectedId));
        const name = document.createElement('strong'), detail = document.createElement('small');
        name.textContent = merchant.name;
        detail.textContent = [merchant.industry,merchant.address].filter(Boolean).join(' · ');
        button.append(name,detail);
        button.onclick = () => edit(merchant);
        list.append(button);
      }
      if (!merchants.length) list.textContent = '还没有商家档案，请在右侧填写第一家商家的资料。';
      message();
      loading = false;
    } catch (error) {
      if (current !== epoch) return;
      message(error.message);
      $('talkMerchantRetry').hidden = false;
    } finally {
      if (current === epoch) controls();
    }
  }
  $('talkMerchantNew').onclick = () => {edit(null);$('talkMerchantName').focus();};
  $('talkMerchantRetry').onclick = load;
  form.onsubmit = async event => {
    event.preventDefault();
    if (loading || saving) return;
    const current = epoch;
    const data = Object.fromEntries(Object.entries(fields).map(([field,id]) => [field,$(id).value.trim()]));
    if (!data.name) {message('请先填写商家名称。');$('talkMerchantName').focus();return;}
    const existing = merchants.find(merchant => merchant.id === selectedId);
    saving = true;
    controls();
    message();
    try {
      let merchant = existing;
      if (!existing || Object.keys(data).some(field => (existing[field] || '') !== data[field])) {
        if (existing) data.id = existing.id;
        merchant = (await request('/merchant/save',data)).merchant;
      }
      if (current !== epoch) return;
      if (!merchant?.id || !merchant.name) throw Error('未能确认商家档案，请重试。');
      const resolve = finish;
      finish = null;
      dialog.close();
      resolve?.(merchant);
    } catch (error) {
      if (current === epoch) message(error.message);
    } finally {
      if (current === epoch) {saving = false;controls();}
    }
  };
  dialog.addEventListener('close', () => {
    ++epoch;
    const resolve = finish;
    finish = null;
    resolve?.(null);
  });
  window.FangxinTalkMerchant = {
    choose() {
      if (dialog.open) return Promise.resolve(null);
      ++epoch;
      merchants = [];
      loading = false;
      saving = false;
      $('talkMerchantList').replaceChildren();
      edit(null);
      form.querySelector('details').open = false;
      const selection = new Promise(resolve => {finish = resolve;});
      dialog.showModal();
      load();
      return selection;
    }
  };
})();
