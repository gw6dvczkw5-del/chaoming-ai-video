/* One non-blocking report per preview, shared by the two shop workspaces. */
(() => {
  'use strict';
  const node = (name, text, cls) => {
    const item = document.createElement(name);
    item.textContent = text;
    if (cls) item.className = cls;
    return item;
  };
  const labels = {ok:'正常', warn:'建议调整', review:'待确认', off:'未启用'};
  const button = (text, handle) => {
    const control = node('button', text);
    control.type = 'button';
    control.addEventListener('click', handle);
    return control;
  };
  const timestamp = seconds =>
    Math.floor(seconds/60) + ':' + String(Math.floor(seconds%60)).padStart(2, '0');

  let current;
  function seek(item, seconds) {
    const video = document.getElementById('promoResultVideo');
    if (!video || video.hidden || !video.src || current !== item) return;
    const original = video.src;
    const go = () => {
      if (current !== item || video.src !== original || !Number.isFinite(video.duration)) return;
      video.pause();
      video.currentTime = Math.max(0, Math.min(seconds, video.duration - .05));
      video.scrollIntoView({block:'center', behavior:'smooth'});
      video.focus({preventScroll:true});
    };
    if (video.readyState) go();
    else {
      video.addEventListener('loadedmetadata', go, {once:true, signal:item.abort.signal});
      video.load();
    }
  }
  function report(item, data) {
    const details = node('details', '');
    const heading = node('summary', '');
    const summary = node('span', data.summary, 'qc-summary');
    if (data.items.some(row => row.level === 'warn')) summary.classList.add('qc-warn');
    heading.append(node('strong', '成片质检'), summary, node('span', '查看详情', 'qc-action'));
    details.append(heading);
    details.addEventListener('toggle', () => {
      heading.lastChild.textContent = details.open ? '收起详情' : '查看详情';
    });
    for (const row of data.items) {
      const line = node('div', '', 'qc-line');
      line.append(node('strong', row.label), node('span', labels[row.level], 'qc-' + row.level),
                  node('span', row.message, 'qc-message'));
      if (Number.isFinite(row.at)) {
        const link = button('定位 ' + timestamp(row.at), () => seek(item, row.at));
        link.setAttribute('aria-label', '查看' + row.label + '，跳到 ' + timestamp(row.at));
        line.append(link);
      }
      details.append(line);
    }
    details.append(node('p', '画面抽帧检查，字幕核对时间和文字，文案参考已有选镜记录。发布前请确认字幕和标志没有遮挡画面。'));
    item.box.replaceChildren(details);
    item.metadata = data.metadata;
    window.dispatchEvent(new Event('promo:checked'));
  }
  function status(box, text) {
    const line = node('div', '', 'qc-status');
    line.setAttribute('role', 'status');
    line.append(node('strong', '成片质检'), node('span', text));
    box.replaceChildren(line);
    return line;
  }
  async function run(item) {
    if (current !== item) return;
    status(item.box, '正在检查成片，可继续播放和下载…');
    try {
      const response = await fetch(window.CustomerStudio ? '/api/customer/promo-check' : '/api/creator/promo-check', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:item.body, signal:item.abort.signal
      });
      const data = await response.json();
      if (current !== item) return;
      if (!response.ok || !data.ok || !Array.isArray(data.items)) {
        item.error = data.message;
        throw Error('quality check unavailable');
      }
      report(item, data);
    } catch {
      if (current === item) {
        const line = status(item.box, item.error || '暂时无法检查。播放和下载不受影响。');
        item.error = '';
        line.append(button('重新检查', () => run(item)));
      }
    }
  }
  function update(snapshot) {
    const box = document.getElementById('promoFinalCheck');
    if (!box) return;
    const {video, project, enabled, voice, music, pending, captions = {}, clips = []} = snapshot;
    const body = video && JSON.stringify({
      video, project, enabled, voice, music, pending, source:captions.caption_source,
      cues:enabled ? (captions.cues || []).map(({start,end,text}) => ({start,end,text})) : [],
      reference:voice ? snapshot.reference : '',
      clips:voice ? clips.map(({use,scene,speech}) => ({use,scene,speech})) : []
    });
    if (current?.body === body && current?.pending === pending && current?.box === box) return;
    if (current) {
      clearTimeout(current.timer);
      current.abort.abort();
    }
    const item = current = {box, body, video, project, pending, abort:new AbortController()};
    box.hidden = !video;
    box.replaceChildren();
    if (!video) return;
    status(box, pending ? '等待字幕与包装更新…' : '即将自动检查成片…');
    // Don't inspect the temporary cut while a packaging job is still running.
    // A restored draft may have no packaging receipt. Check its preview anyway.
    function ready() {
      if (item !== current) return;
      if (pending && window.StudioPromo?.busy?.()) item.timer = setTimeout(ready, 1000);
      else run(item);
    }
    item.timer = setTimeout(ready, 450);
  }
  function metadata(video, project) {
    if (current?.video === video && current?.project === project) return current.metadata;
  }
  window.PromoFinalCheck = {update, metadata};
})();
