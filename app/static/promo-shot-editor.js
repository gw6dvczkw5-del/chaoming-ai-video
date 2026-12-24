/* Review the exact source range and the corresponding part of the adopted voice. */
(() => {
'use strict';
function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function button(label, click) {
  const element = node('button', label);
  element.type = 'button';
  element.onclick = click;
  return element;
}
let playback = null;
function stop() {
  if (!playback) return;
  const {video, audio, group, frame, timer, events, onStateChange} = playback;
  playback = null;
  cancelAnimationFrame(frame);
  clearTimeout(timer);
  events.abort();
  video.pause();
  audio?.pause();
  audio?.remove();
  group?.removeAttribute('data-playback-group');
  onStateChange?.(false);
}
function metadata(media, signal) {
  if (media.error) return Promise.reject(Error('无法读取这段媒体。'));
  if (media.readyState >= 1) return Promise.resolve();
  return new Promise((resolve, reject) => {
    media.addEventListener('loadedmetadata', resolve, {signal, once:true});
    media.addEventListener('error', reject, {signal, once:true});
    signal.addEventListener('abort', reject, {once:true});
  });
}
async function playRange(video, clip, voice, offset, report, onStateChange) {
  stop();
  const start = Number(clip.start), use = Number(clip.use);
  if (!Number.isFinite(start) || !Number.isFinite(use) || start < 0 || use < .5 ||
      use > 30 || !Number.isFinite(offset) || offset < 0) {
    report('请核对镜头的起点和使用时长。');
    return;
  }
  const audio = voice?.url ? new Audio(voice.url) : null;
  const group = audio ? video.parentElement : null;
  if (group) {
    group.setAttribute('data-playback-group', '');
    audio.hidden = true;
    group.append(audio);
  }
  const events = new AbortController();
  const listeners = {signal:events.signal};
  const run = {video, audio, group, frame:0, timer:0, events, onStateChange};
  playback = run;
  onStateChange?.(true);
  const view = video.closest('#promoView');
  for (const other of view?.querySelectorAll('video, audio') || []) {
    if (other !== video && !other.paused) other.pause();
  }
  video.muted = true;
  const finish = () => { if (playback === run) stop(); };
  const fail = () => {
    if (playback !== run) return;
    stop();
    report('这段预览未能播放，请检查画面和旁白源文件。');
  };
  window.addEventListener('pagehide', finish, listeners);
  document.addEventListener('visibilitychange', () => { if (document.hidden) finish(); }, listeners);
  document.addEventListener('play', event => {
    if (event.target !== video && event.target !== audio && !event.target.paused) finish();
  }, {capture:true, signal:events.signal});
  const tick = () => {
    if (playback !== run) return;
    if (video.ended || video.currentTime >= start + use || video.currentTime < start - .04) { stop(); return; }
    if (audio && audio.readyState >= 2 && !audio.ended && !video.seeking) {
      const expected = offset + Math.max(0, video.currentTime - start);
      if (Math.abs(audio.currentTime - expected) > .12 && expected < audio.duration) audio.currentTime = expected;
    }
    run.frame = requestAnimationFrame(tick);
  };
  try {
    run.timer = setTimeout(fail, 12000);
    await Promise.all([video, audio].filter(Boolean).map(media => metadata(media, events.signal)));
    if (playback !== run) return;
    if (!Number.isFinite(video.duration) || start + use > video.duration + .03) {
      stop();
      report('这一镜超出了原片长度，请核对取景起点和使用时长。');
      return;
    }
    const hasNarration = audio && offset < audio.duration;
    video.currentTime = start;
    if (hasNarration) audio.currentTime = offset;
    video.addEventListener('pause', () => { if (video.paused) finish(); }, listeners);
    video.addEventListener('ended', finish, listeners);
    video.addEventListener('error', fail, listeners);
    audio?.addEventListener('error', fail, listeners);
    await Promise.all([video.play(), ...(hasNarration ? [audio.play()] : [])]);
    if (playback !== run) return;
    clearTimeout(run.timer);
    if (audio && !hasNarration) report('此镜头在旁白结束之后，正在预览画面。');
    video.addEventListener('waiting', () => { if (!video.seeking) finish(); }, listeners);
    if (playback === run) tick();
  } catch (error) {
    fail();
  }
}
function replacementPicker({clips, index, merchant, guard, replace, report}) {
  const target = clips[index], dialog = node('dialog', undefined, 'app-dialog shot-picker');
  const top = node('div', undefined, 'dialog-top'), heading = node('h2', '只换第 ' + (index + 1) + ' 镜');
  heading.id = 'shotPickerTitle';
  dialog.setAttribute('aria-labelledby', heading.id);
  const close = button('关闭', () => dialog.close());
  top.append(heading, close);
  const status = node('p', '台词和这一镜的时长会保留。', 'hint');
  status.setAttribute('role', 'status');
  const search = node('input');
  search.type = 'search';
  search.placeholder = '搜索素材名称';
  search.setAttribute('aria-label', '搜索可用素材');
  const grid = node('div', undefined, 'shot-source-grid');
  const more = button('再看 8 条', () => { limit += 8; draw(); });
  const file = node('input');
  file.type = 'file'; file.accept = 'video/*';
  const upload = node('label', '或从设备选一段实拍');
  const storage = node('select');
  storage.setAttribute('aria-label','设备视频保存方式');
  storage.append(new Option('保留原画质','original'),new Option('压缩后使用','compress'));
  upload.append(file);
  const active = () => dialog.open && guard();
  let limit = 8, pending = false, libraryError = '';
  let rows = clips.filter(c => c !== target).map(clip => ({name:clip.name, url:clip.savedUrl || clip.url, duration:clip.duration, id:clip.libraryId, clip}));
  const select = async source => {
    if (pending || !active()) return;
    pending = true; file.disabled = true; storage.disabled = true; grid.inert = true;
    status.textContent = '正在读取这段素材…';
    try {
      await replace(source, active, message=>{if(active())status.textContent=message;});
      if (dialog.open) dialog.close();
    } catch (error) {
      if (dialog.open) status.textContent = error.message;
    } finally {
      pending = false; file.disabled = false; storage.disabled = false; file.value = ''; grid.inert = false;
    }
  };
  function draw() {
    grid.querySelectorAll('video').forEach(v => v.pause());
    grid.replaceChildren();
    const query = search.value.trim().toLocaleLowerCase();
    const found = rows.filter(r => !query || r.name.toLocaleLowerCase().includes(query));
    for (const row of found.slice(0, limit)) {
      const card = node('article'), title = node('b', row.name);
      const preview = node('video');
      preview.controls = true; preview.playsInline = true; preview.preload = 'metadata'; preview.muted = true; preview.src = window.WorkbenchMediaPlayback.previewUrl(row.url);
      preview.setAttribute('aria-label', '查看素材 ' + row.name);
      const info = node('small', (row.clip ? '本作品' : '本店素材库') + (row.duration ? ' · ' + Number(row.duration).toFixed(1) + ' 秒' : ''));
      card.append(preview, title, info, button('用这段画面', () => select(row)));
      grid.append(card);
    }
    if (!found.length) grid.append(node('p', query ? '没有匹配的素材。' : '还没有其他候选，可以从设备选择。'));
    more.hidden = found.length <= limit;
    if (libraryError) status.textContent = libraryError;
  }
  file.onchange = () => { if (file.files[0]) select({file:file.files[0], name:file.files[0].name, mode:storage.value}); };
  search.oninput = () => {limit = 8; draw();};
  dialog.append(top, status, search, grid, more, storage, upload);
  dialog.addEventListener('close', () => { grid.querySelectorAll('video').forEach(v => v.pause()); dialog.remove(); });
  document.body.append(dialog); dialog.showModal(); draw();
  if (merchant) {
    (async () => {
      const response = await fetch('/api/creator/promo-library/list?merchant_id=' + encodeURIComponent(merchant), {cache:'no-store'});
      const data = await response.json();
      if (!active()) return;
      if (!response.ok || !data.ok) throw Error('门店素材库暂时无法载入，可使用本作品或设备里的视频。');
      const used = new Set(clips.map(c => c.libraryId).filter(Boolean));
      rows.push(...(data.items || []).filter(r => r.merchant_id === merchant && r.status === 'active' && !used.has(r.id))
        .map(r => ({id:r.id, name:r.name, duration:r.duration, url:r.url, category:r.category})));
      if (!pending) draw();
    })().catch(error => { if(active()) {libraryError = error.message; if(!pending) status.textContent = libraryError;} });
  }
}
function card(clip, i, opts) {
  const {clips, voice, edit, toggle, move, remove, report, openPicker} = opts;
  const card = node('article', undefined, 'promo-shot shot-review');
  const number = '第 ' + (i + 1) + ' 镜';
  const head = node('div', undefined, 'shot-header');
  const title = node('span', clip.name);
  head.append(node('b', number), title);
  const lock = button(clip.locked ? '已锁定' : '锁定', () => toggle(clip));
  lock.setAttribute('aria-label', (clip.locked ? '解锁' : '锁定') + number + '画面与时段');
  lock.setAttribute('aria-pressed', String(!!clip.locked)); head.append(lock);
  const video = node('video');
  video.muted = true; video.controls = true; video.playsInline = true; video.preload = 'metadata'; video.src = window.WorkbenchMediaPlayback.previewUrl(clip.savedUrl || clip.url);
  video.setAttribute('aria-label', number + '原片，拖动进度条可定位画面');
  video.onloadedmetadata = () => {
    if (!clips.includes(clip) || !Number.isFinite(video.duration)) return;
    card.classList.toggle('shot-portrait', video.videoHeight > video.videoWidth);
    clip.duration = video.duration;
    // Seek within the very first frame so metadata-only native players paint a poster at zero.
    video.currentTime = Math.min(Math.max(.005, clip.start), Math.max(0, clip.duration - .01));
    opts.update();
  };
  video.onpause = () => { if (playback?.video === video && video.paused) stop(); };
  const speech = node('p', clip.speech || (voice ? '已使用整段旁白，可试听这一镜对应的声音。' : '这一镜还没有旁白。'), 'shot-speech');
  const body = node('div', undefined, 'shot-review-body');
  const review = node('div', undefined, 'shot-commentary');
  const captionLabel = node('small', '本镜旁白', 'shot-speech-label');
  const actions = node('div', undefined, 'shot-actions');
  const preview = button(voice ? '试听这一镜' : '预览这一镜', () => {
    const offset = clips.slice(0, i).reduce((sum, c) => sum + Number(c.use), 0);
    playRange(video, clip, opts.getVoice ? opts.getVoice() : voice, offset, report);
  });
  const change = button('只换这一镜', () => openPicker(clip));
  preview.className = 'shot-play-button';
  change.disabled = !!clip.locked;
  actions.append(preview, change);
  const details = node('details', undefined, 'shot-trim');
  const summary = node('summary');
  const rangeText = () => { summary.textContent = '取景 ' + Number(clip.start).toFixed(1) + '–' + (Number(clip.start) + Number(clip.use)).toFixed(1) + ' 秒 · 调整'; };
  rangeText(); details.append(summary);
  const controls = node('div', undefined, 'row');
  let startInput;
  for (const [label, key] of [['从第几秒开始','start'],['这段使用几秒','use']]) {
    const wrap = node('label', label), field = node('input');
    if (key === 'start') startInput = field;
    field.type = 'number'; field.step = 'any'; field.min = key === 'start' ? '0' : '.5';
    if (key === 'use') field.max = '30';
    field.value = clip[key]; field.disabled = !!clip.locked; field.setAttribute('aria-label', number + label);
    field.oninput = () => {
      if (field.value === '' || !Number.isFinite(Number(field.value))) return;
      stop(); edit(clip, key, Number(field.value));
      if (key === 'start' && Number.isFinite(clip.start) && clip.start >= 0 && clip.start < video.duration) video.currentTime = clip.start;
      rangeText();
    };
    field.onblur = () => { if (field.value === '') field.value = clip[key]; };
    wrap.append(field); controls.append(wrap);
  }
  const useHere = button('从当前画面开始', () => {
    const start = Math.round(video.currentTime * 1000) / 1000;
    if (!Number.isFinite(video.duration) || start + clip.use > video.duration + .03) return report('从这个画面起剩余时长不足，请往前拖动或缩短使用时长。');
    stop(); startInput.value = start; edit(clip, 'start', start); rangeText();
  });
  useHere.disabled = !!clip.locked;
  const cap = node('label', '画面文字（可选）'), text = node('input');
  text.value = clip.caption || ''; text.maxLength = 80; text.oninput = () => edit(clip, 'caption', text.value); cap.append(text);
  const order = node('div', undefined, 'shot-actions');
  for (const [label, delta] of [['上移', -1], ['下移', 1]]) {
    const next = clips[i + delta], b = button(label, () => move(clip, delta));
    b.disabled = !!clip.locked || !next || !!next.locked; order.append(b);
  }
  const del = button('移除这一镜', () => remove(clip)); del.disabled = !!clip.locked;
  order.append(del); details.append(controls, useHere, cap, order);
  review.append(captionLabel, speech, actions);
  body.append(video, review);
  card.append(head, body, details);
  return card;
}
window.FangxinShotEditor = {card, replacementPicker, playRange, stop};
})();
