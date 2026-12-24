/* Reference samples for the existing H3 audio-reference input. */
(() => {
  'use strict';
  const pendingKey = 'fangxin:h3-reference';
  async function mount(host) {
    const isH3 = host.dataset.referenceVoices === 'h3';
    const details = document.createElement('details');
    details.className = 'tool-details reference-voice-library';
    details.open = true;
    const summary = document.createElement('summary');
    summary.textContent = '选一个口播参考音色 · 15种';
    const body = document.createElement('div');
    body.className = 'detail-body';
    const label = document.createElement('label');
    label.textContent = '选择音色';
    const select = document.createElement('select');
    select.setAttribute('aria-label', '15种口播参考音色');
    const player = document.createElement('audio');
    player.controls = true;
    player.preload = 'none';
    player.style.cssText = 'display:block;width:100%;margin:12px 0';
    const note = document.createElement('p');
    note.className = 'hint';
    note.textContent = isH3
      ? '先播放试听，再点击使用。H3会参考这段声音朗读你填写的台词，生成后请核对音色。'
      : '这15种声音可用于H3人物口播。选择后进入人物口播制作，参考声音会自动填入；生成的视频可继续搭配实拍。';
    const adopt = document.createElement('button');
    adopt.type = 'button';
    adopt.textContent = isH3 ? '使用这个参考音色' : '用于H3人物口播';
    const status = document.createElement('p');
    status.setAttribute('role', 'status');
    status.className = 'hint';
    label.append(select);
    body.append(label, player, note, adopt, status);
    details.append(summary, body);
    host.append(details);
    let voices = [], busy = false;
    function selected() { return voices.find(v => v.id === select.value); }
    function preview() {
      player.pause();
      player.src = selected().reference_url;
      status.textContent = '试听为原声音色样本的前10秒。';
    }
    async function useVoice() {
      if (busy) return;
      const voice = selected();
      if (!voice) return;
      if (!isH3) {
        window.dispatchEvent(new CustomEvent('fangxin:reference-voice', {detail: voice}));
        return;
      }
      const input = document.getElementById('voice');
      if (!input || input.disabled) {
        status.textContent = '请等当前任务完成后再更换参考声音。';
        return;
      }
      busy = true;
      adopt.disabled = select.disabled = true;
      try {
        const response = await fetch(voice.reference_url);
        if (!response.ok) throw Error('参考声音读取失败，请刷新后重试。');
        const blob = await response.blob();
        if (!blob.size) throw Error('参考声音为空，请重新选择。');
        const transfer = new DataTransfer();
        transfer.items.add(new File([blob], voice.name + '_参考音色.wav', {type: 'audio/wav'}));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles: true}));
        player.pause();
        status.textContent = '已使用' + voice.name + '，可填写台词并生成H3口播。保存作品可保留这段参考声音。';
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        adopt.disabled = select.disabled = false;
      }
    }
    select.onchange = preview;
    adopt.onclick = useVoice;
    try {
      const response = await fetch('/static/reference-voices/catalog.json', {cache: 'no-store'});
      if (!response.ok) throw Error('音色列表读取失败，请刷新后重试。');
      voices = (await response.json()).voices;
      for (const voice of voices) select.add(new Option(voice.name, voice.id));
      preview();
      if (isH3) {
        const pending = sessionStorage.getItem(pendingKey);
        if (voices.some(v => v.id === pending)) {
          select.value = pending;
          preview();
          await useVoice();
          if (document.getElementById('voice')?.files.length) sessionStorage.removeItem(pendingKey);
        }
      }
    } catch (error) {
      status.textContent = error.message;
      adopt.disabled = true;
    }
  }
  document.querySelectorAll('[data-reference-voices]').forEach(mount);
})();
