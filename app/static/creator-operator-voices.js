/* Cloud narration and quotes for the production workbench. */
(() => {
  const endpoint = '/api/creator/promo-narration';
  const quotes = new WeakMap();
  // The official CosyVoice v3 Flash audition, keyed by the actual synthesis ID.
  const presetSamples = new Map([
    ['longanyang', 'https://help-static-aliyun-doc.aliyuncs.com/file-manage-files/zh-CN/20251117/khzqvb/%E9%BE%99%E5%AE%89%E6%B4%8B.mp3']
  ]);
  async function catalog({promo = false} = {}) {
    const response = await fetch(endpoint, {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.message || '云端音色暂时无法读取。');
    const presets = (data.cosyvoice_presets || []).map(item => ({
      ...item, key:'bailian-' + item.id, isPreset:true, media_url:presetSamples.get(item.id)
    }));
    const saved = (data.voices || []).map(item => ({
      ...item, key:item.original_voice_id || 'owner-' + item.id
    }));
    const rows = [...presets, ...saved];
    if (!promo) return rows;
    const minimax = (data.minimax_presets || []).map(item => ({
      ...item, key:'minimax-' + item.id, isPreset:true, provider:'minimax'
    }));
    return {
      rows:[...minimax, ...rows],
      defaultVoiceKey:data.default_voice_key || '',
      minimaxNotice:data.minimax_notice || ''
    };
  }
  function payload(item, text, speed = 1, style = 'natural') {
    const selection = item.isPreset ? {voice_id:item.id} : {voice_profile_id:item.id};
    const provider = item.provider === 'minimax' ? 'minimax' : 'cosyvoice';
    return {action:'tts', provider, ...selection, text, speed,
      ...(provider === 'minimax' || (!item.isPreset && style !== 'natural') ? {style} : {})};
  }
  function estimate(output, request) {
    const key = request ? JSON.stringify(request) : '';
    const previous = quotes.get(output);
    if (previous?.key === key) return;
    clearTimeout(previous?.timer);
    const current = {key};
    quotes.set(output, current);
    output.hidden = !request;
    output.textContent = '';
    if (!request) return;
    if (!request.text.trim()) {
      output.textContent = '填写台词后显示预计配音费用。';
      return;
    }
    output.textContent = '正在估算本段费用…';
    current.timer = setTimeout(async () => {
      try {
        const response = await fetch(endpoint, {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...request, action:'quote_tts'})
        });
        const info = await response.json();
        if (!response.ok || !info.ok || !Number.isInteger(info.amount_fen) || !info.quote_revision)
          throw Error(info.message || '配音费用暂时无法估算。');
        if (quotes.get(output) === current) {
          current.revision = info.quote_revision;
          current.amountFen = info.amount_fen;
          const providerName = request.provider === 'minimax' ? 'MiniMax' : '阿里云';
          output.textContent = info.customer_estimate || '本段' + providerName + '配音预计 ¥' + (info.amount_fen / 100).toFixed(2) + '，点击生成后提交。';
          output.dispatchEvent(new Event('voicequotechange'));
        }
      } catch (error) {
        if (quotes.get(output) === current) {
          current.failed = true;
          output.textContent = error.message;
          output.dispatchEvent(new Event('voicequotechange'));
        }
      }
    }, 250);
  }
  function withQuote(output, request) {
    const quote = quotes.get(output);
    if (quote?.key !== JSON.stringify(request) || !quote.revision) {
      if (quote?.failed) renew(output, request);
      throw Error('请先查看当前台词的费用估算，再点击生成。');
    }
    return {...request, quote_revision:quote.revision};
  }
  function renew(output, request) {
    clearTimeout(quotes.get(output)?.timer);
    quotes.delete(output);
    estimate(output, request);
  }
  function quoteState(output) {
    const current = quotes.get(output);
    return {amountFen:current?.amountFen, failed:!!current?.failed};
  }
  window.FangxinPromoBailian = {endpoint, catalog, payload, estimate, withQuote, renew, quoteState};
})();
