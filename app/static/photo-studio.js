(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const embedded = parent !== window && new URLSearchParams(location.search).get('embedded') === '1';
  if (embedded) document.documentElement.classList.add('photo-embedded');
  const shots = $('photoShotList'), source = $('photo'), formNode = $('form');
  const generate = $('submit'), voiceInput = $('voice'), library = $('voiceLibrary');
  const selected = $('selectedReference'), libraryButton = $('openVoiceLibrary');
  let drag = null, matching = false, matchVersion = 0, undo = null;
  let current = {parts:[], issue:'', target:0}, proposal = null, labels = null;
  const scenes = new WeakMap();
  const voiceBusy = () => $('recBtn').classList.contains('recording');
  let last = '', framePending = false, dock = null, fromDock = false;
  function missing() {
    if (matching) return '正在按台词排镜，请稍候。';
    if (voiceBusy()) return '请先结束录音，再选用参考声音。';
    if (!$('photoPaceDecision').hidden) return '请在台词语速提示中确认时长。';
    if (generate.formNoValidate) return '';
    return $('photoPreparation').textContent || current.issue || '';
  }
  function sync() {
    framePending = false;
    const count = source.files.length;
    const busy = generate.disabled || matching || voiceBusy();
    $('matchPhotos').hidden = $('matchHelp').hidden = count < 2;
    $('matchPhotos').disabled = busy;
    $('undoMatch').disabled = busy;
    const actor = {present:'原地讲述', walk:'边走边说', auto:'智能安排'}[$('actorMotion').value];
    const summary = $('ratio').selectedOptions[0]?.textContent.split(' · ')[0] + ' · ' + actor;
    if ($('shootBrief').textContent !== summary) $('shootBrief').textContent = summary;
    if (!embedded || !document.body.offsetWidth) return;
    const problem = missing();
    const data = {
      type:'h3:studio', height:Math.ceil(document.body.getBoundingClientRect().height) + 16,
      count, photoUrl:shots.querySelector('img')?.src || '', voice:voiceInput.files[0]?.name || '',
      duration:Number($('duration').value), ratio:$('ratio').value, resolution:$('resolution').value,
      cost:$('photoFormatCost').textContent, remakeCost:window.FangxinH3Jobs?.remakeCost?.() || '',
      status:$('state').textContent, message:$('message').textContent,
      progress:parseFloat($('percent').textContent) || 0, action:generate.textContent.trim(),
      busy, ready:!busy && !problem, missing:problem
    };
    const next = JSON.stringify(data);
    if (last !== next) { last = next; parent.postMessage(data, location.origin); }
  }
  function schedule() {
    if (!framePending) { framePending = true; requestAnimationFrame(sync); }
  }
  if (embedded) {
    new ResizeObserver(schedule).observe(document.body);
    window.addEventListener('message', event => {
      if (event.origin !== location.origin || event.source !== parent) return;
      if (event.data?.type === 'h3:inspect') {
        dock = parent.document?.getElementById('talkProduce');
        if (dock) document.documentElement.classList.add('photo-docked');
        last = '';
        schedule();
      }
      if (event.data?.type !== 'h3:submit' || generate.disabled) return;
      if (matching) return $('matchPhotos').scrollIntoView({block:'center'});
      if (voiceBusy()) return $('recBtn').focus();
      if (!$('photoPaceDecision').hidden) return $('photoPaceCancel').focus();
      if (!generate.formNoValidate && !source.files.length) return source.focus();
      if (!generate.formNoValidate && !voiceInput.files.length) return libraryButton.focus();
      fromDock = true;
      try { generate.click(); } finally { fromDock = false; }
    });
  }
  formNode.addEventListener('submit', event => {
    if (dock && !fromDock) {
      // An implicit Enter in the duration field must not skip the outer re-generation confirmation.
      event.preventDefault();
      event.stopImmediatePropagation();
      dock.focus();
      return;
    }
    if (!matching && !voiceBusy()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    (matching ? $('matchInfo') : $('recBtn')).scrollIntoView({block:'center'});
  }, true);
  const uiWatch = new MutationObserver(schedule);
  for (const id of ['submit','photoPreparation','photoPaceDecision','state','message','percent','recBtn','photoFormatCost','photoSeriesFiles']) {
    uiWatch.observe($(id), {subtree:true, childList:true, characterData:true, attributes:true});
  }
  function cancelDrag() {
    drag = null;
    shots.querySelectorAll('li').forEach(li => li.classList.remove('moving', 'landing'));
  }
  shots.addEventListener('dragstart', event => {
    const row = event.target.closest('li');
    if (!row || !row.draggable || event.target.closest('button') || matching || generate.disabled) {
      event.preventDefault();
      return;
    }
    drag = row;
    event.dataTransfer.setData('text/plain', row.dataset.shot);
    event.dataTransfer.effectAllowed = 'move';
    row.classList.add('moving');
  });
  shots.addEventListener('dragover', event => {
    const row = event.target.closest('li');
    if (!drag || !row) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    shots.querySelectorAll('li').forEach(li => li.classList.toggle('landing', li === row && li !== drag));
  });
  shots.addEventListener('dragend', cancelDrag);
  shots.addEventListener('drop', event => {
    const to = event.target.closest('li');
    if (!drag || !shots.contains(drag) || !to || to === drag || generate.disabled || matching) return cancelDrag();
    event.preventDefault();
    const files = Array.from(source.files);
    const [moved] = files.splice(Number(drag.dataset.shot) - 1, 1);
    files.splice(Number(to.dataset.shot) - 1, 0, moved);
    cancelDrag();
    replacePhotos(files);
  });
  const area = source.closest('label');
  area.addEventListener('dragover', event => {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault(); area.classList.add('landing');
  });
  area.addEventListener('dragleave', () => area.classList.remove('landing'));
  area.addEventListener('drop', event => {
    event.preventDefault(); area.classList.remove('landing');
    const files = Array.from(event.dataTransfer.files);
    if (source.disabled || generate.disabled || !files.length) return;
    if (files.some(file => !/\.(?:jpe?g|png|webp|heic|heif|mpo)$/i.test(file.name))) {
      $('photoShotAlert').textContent = '请选择 JPG、PNG、WebP 或 HEIC 静态照片。';
      $('photoShotAlert').hidden = false;
      return;
    }
    replacePhotos(files);
  });
  function clearMatch() {
    matchVersion++;
    undo = null;
    $('undoMatch').hidden = true;
    $('matchInfo').textContent = '';
  }
  function paintShots() {
    const multiple = source.files.length > 1;
    Array.from(shots.children).forEach((row,i) => {
      const shot = current.parts[i], scene = scenes.get(source.files[i]);
      const name = row.querySelector('span');
      name.textContent = name.title;
      row.querySelectorAll('.take-title,.take-lines').forEach(node => node.remove());
      const title = document.createElement('b');
      title.className = 'take-title';
      title.textContent = '第 ' + (i+1) + ' 镜' + (shot && (multiple || current.parts.length === 1) ? ' · ' + shot.duration + ' 秒' : '');
      row.append(title);
      if (!multiple || !shot) return;
      const line = document.createElement('small');
      line.className = 'take-lines';
      if (scene) {
        const description = document.createElement('b');
        description.textContent = scene;
        line.append(description);
      }
      line.append(shot.text);
      line.title = (scene ? scene + ' · ' : '') + shot.text;
      row.append(line);
    });
  }
  $('matchPhotos').onclick = async () => {
    if (matching || generate.disabled) return;
    const files = Array.from(source.files);
    const request = new FormData();
    const info = $('matchInfo');
    if (files.length < 2 || files.length !== current.parts.length) {
      info.textContent = current.issue || '请先填写台词和时长。';
      return;
    }
    request.set('lines', JSON.stringify(current.parts.map(part => part.text)));
    files.forEach((file, i) => request.set('photo_' + i, file));
    const token = ++matchVersion;
    matching = true;
    $('matchPhotos').textContent = '正在分析…';
    info.textContent = '正在核对照片和每段台词。尚未生成视频。';
    schedule();
    try {
      const response = await fetch('/api/photo-story', {method:'POST', body:request, cache:'no-store'});
      const result = await response.json();
      if (token !== matchVersion || generate.disabled) return;
      if (!response.ok || !result.ok) throw Error(result.message || '看图服务暂不可用，可手动调整。');
      const matches = result.matches;
      if (!Array.isArray(matches) || matches.length !== files.length ||
          new Set(matches.map(item => item.photo)).size !== files.length ||
          matches.some(item => !Number.isInteger(item.photo) || !files[item.photo])) throw Error('无法核对照片，已保留原顺序。');
      const ordered = matches.map(item => files[item.photo]);
      matches.forEach(item => scenes.set(files[item.photo],item.scene));
      const changed = ordered.some((file,i) => file !== files[i]);
      if (changed) {
        replacePhotos(ordered);
        undo = files;
        $('undoMatch').hidden = false;
      } else paintShots();
      const gaps = matches.flatMap((item,i) => item.score < 2 ? [i+1] : []);
      info.textContent = (changed ? '已按台词调整照片顺序。' : '当前顺序已合适。') +
        (gaps.length ? '第 ' + gaps.join('、') + ' 镜缺少贴合的画面，建议替换照片或改写台词。' : '');
    } catch (error) {
      if (token === matchVersion) info.textContent = error.message || '看图失败，已保留原顺序。';
    } finally {
      matching = false;
      $('matchPhotos').textContent = '按台词智能排镜';
      schedule();
    }
  };
  $('undoMatch').onclick = () => {
    if (undo && !matching && !generate.disabled) replacePhotos(undo);
  };
  function updateProposal() {
    const count = source.files.length, seconds = current.target;
    const minimum = Math.ceil(seconds / 15);
    const canSingle = photoCapabilities?.single_1080p;
    let text = '';
    proposal = null;
    if (Number.isInteger(seconds) && seconds >= 4 && seconds <= 60) {
      if (count * 4 > seconds) {
        text = count + ' 张照片至少要 ' + count * 4 + ' 秒，可减少照片或延长时长。';
      } else if (count < minimum && seconds > 15) {
        text = '拍 ' + seconds + ' 秒，2K 至少要 ' + minimum + ' 张照片。';
        if (count <= 1 && seconds <= 30 && canSingle) {
          text += '一张照片建议用 1080P 连续拍。';
          proposal = '1080P';
        }
      } else {
        proposal = '2K';
        text = count > 1 ? '建议用 2K，每张照片拍一镜。' : '建议用 2K，一张照片即可拍完。';
      }
    }
    const same = proposal === $('resolution').value;
    $('photoProposal').hidden = !text || (same && !current.issue && count > 0);
    $('photoSuggestText').textContent = text;
    $('usePhotoPlan').hidden = !proposal || same;
    if (proposal) $('usePhotoPlan').textContent = '改用 ' + proposal;
  }
  $('usePhotoPlan').onclick = () => {
    if (!proposal || generate.disabled) return;
    $('resolution').value = proposal;
    $('resolution').dispatchEvent(new Event('change',{bubbles:true}));
  };
  function paintCues() {
    const box = $('actingCues');
    box.replaceChildren();
    $('actingPlan').hidden = !labels || !current.parts.length;
    if (!labels) return;
    let total = 0;
    current.parts.forEach((part,index) => {
      const lines = (part.text.match(/[^。！？!?；;\n]+[。！？!?；;]*/gu) || []).filter(s => s.trim());
      lines.forEach((line, n) => {
        const fallback = !n ? labels.opening : n === lines.length - 1 ? labels.closing : labels.detail;
        const cue = labels.rules.find(item => item.terms.split('|').some(word => line.includes(word))) || fallback;
        const row = document.createElement('p'), mark = document.createElement('b'), sentence = document.createElement('span');
        mark.textContent = (current.parts.length > 1 ? '第 ' + (index + 1) + ' 镜 · ' : '') + cue.label;
        sentence.textContent = line;
        row.append(mark, sentence);
        box.append(row);
        total++;
      });
    });
    $('actingCount').textContent = total + ' 句 · 已安排语气和表情';
  }
  fetch('/static/photo-delivery.json?v=20261212-1').then(response => response.json()).then(value => {
    labels = value;
    paintCues();
  }).catch(() => { $('actingPlan').hidden = true; });
  formNode.addEventListener('h3:layout', event => {
    const next = event.detail;
    if (JSON.stringify(next.parts) !== JSON.stringify(current.parts)) clearMatch();
    current = next;
    paintShots();
    paintCues();
    updateProposal();
    schedule();
  });
  source.addEventListener('change', clearMatch);
  $('faceReferencePhoto').addEventListener('change', () => {
    const active = $('faceReferencePhoto').files.length > 0;
    $('faceReferenceTitle').firstChild.textContent = active ? '已选笑脸参考图 ' : '添加笑脸参考图 ';
    if (active) $('faceReferenceTitle').parentElement.open = true;
  });
  libraryButton.hidden = false;
  library.querySelector('summary').hidden = true;
  libraryButton.onclick = () => { library.open = !library.open; };
  library.addEventListener('toggle', () => {
    libraryButton.setAttribute('aria-expanded', String(library.open));
    if (!library.open) libStopPreview();
  });
  let audioUrl = '';
  voiceInput.addEventListener('change', () => {
    selected.pause();
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    audioUrl = voiceInput.files.length ? URL.createObjectURL(voiceInput.files[0]) : '';
    selected.hidden = !audioUrl;
    if (audioUrl) selected.src = audioUrl;
    else selected.removeAttribute('src');
    if (audioUrl) library.open = false;
  });
  $('recBtn').addEventListener('click', () => {
    library.open = false;
    selected.pause();
    $('recAudio').pause();
  }, true);
  formNode.addEventListener('change', schedule);
  formNode.addEventListener('photo:draft-changed', schedule);
  formNode.addEventListener('h3:result-ready', schedule);
  updateDurationSuggestion();
})();
