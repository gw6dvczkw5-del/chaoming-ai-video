// Photo form shared by the maker and the account-scoped studio iframe.
(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const form = el('form'), submit = el('submit'), photos = el('photo'), voice = el('voice');
  const embedded = parent !== window, customer = location.pathname.startsWith('/customer/');
  const revision = () => form.dataset.photoRevision || '';
  const fields = {duration:'duration', ratio:'ratio', performance:'performance', resolution:'resolution',
    actor_motion:'actorMotion', background_motion:'backgroundMotion', motion_notes:'motionNotes', prompt:'prompt'};
  let hooks, pending, savedRevision, recorder, busy = false, previews = [];
  window.photoCapabilities = null;

  function announce(label, message, percent = 0) {
    el('state').textContent = label;
    el('message').textContent = message;
    el('jobProgress').value = Math.max(0, Math.min(100, Number(percent) || 0));
    el('percent').textContent = Math.round(el('jobProgress').value) + '%';
  }
  function replacePhotos(files) {
    if (busy) return;
    const transfer = new DataTransfer();
    files.forEach(file => transfer.items.add(file));
    photos.files = transfer.files;
    photos.dispatchEvent(new Event('change', {bubbles:true}));
  }
  window.replacePhotos = replacePhotos;
  photos.addEventListener('change', () => {
    previews.forEach(url => URL.revokeObjectURL(url));
    const files = Array.from(photos.files);
    previews = files.map(file => URL.createObjectURL(file));
    el('photoShotAlert').hidden = true;
    el('photoShotList').replaceChildren(...files.map((file, i) => {
      const row = document.createElement('li'), img = document.createElement('img');
      const name = document.createElement('span');
      row.draggable = files.length > 1;
      row.dataset.shot = String(i + 1);
      name.title = name.textContent = file.name;
      img.alt = '照片 ' + (i + 1);
      img.src = previews[i];
      row.append(img, name);
      for (const [label, step] of [['前移', -1], ['后移', 1], ['移除', 0]]) {
        if (files.length === 1 && step) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.setAttribute('aria-label', label + '第 ' + (i + 1) + ' 张照片');
        button.disabled = i + step < 0 || i + step >= files.length;
        button.onclick = () => {
          const next = [...files];
          next.splice(i, 1);
          if (step) next.splice(i + step, 0, file);
          replacePhotos(next);
        };
        row.append(button);
      }
      return row;
    }));
  });

  window.libStopPreview = () => el('selectedReference').pause();
  const rec = el('recBtn');
  rec.onclick = async () => {
    if (recorder?.state === 'recording') {
      recorder.stop();
      return;
    }
    if (busy || rec.disabled) return;
    rec.disabled = true;
    rec.classList.add('recording');
    let stream;
    function finish() {
      stream?.getTracks().forEach(track => track.stop());
      rec.classList.remove('recording');
      rec.textContent = '开始录音';
      rec.disabled = false;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:true});
      const chunks = [], take = recorder = new MediaRecorder(stream);
      const timer = setTimeout(() => { if (take.state === 'recording') take.stop(); }, 15000);
      take.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      take.onstop = () => {
        clearTimeout(timer);
        finish();
        if (!chunks.length) { el('recInfo').textContent = '未录到声音，请重新录制。'; return; }
        const ext = take.mimeType.includes('mp4') ? 'm4a' : take.mimeType.includes('ogg') ? 'ogg' : 'webm';
        const transfer = new DataTransfer();
        transfer.items.add(new File(chunks, 'reference.' + ext, {type:take.mimeType}));
        voice.files = transfer.files;
        voice.dispatchEvent(new Event('change', {bubbles:true}));
        el('recInfo').textContent = '已选用录音，请先试听。';
      };
      take.start();
      rec.textContent = '结束录音';
      rec.disabled = false;
      el('recInfo').textContent = '正在录音，15 秒后自动停止。';
    } catch {
      finish();
      el('recInfo').textContent = '无法录音，请允许麦克风访问或选择文件。';
    }
  };
  window.addEventListener('pagehide', () => recorder?.stream.getTracks().forEach(track => track.stop()));

  function update() {
    const target = Number(el('duration').value), resolution = el('resolution').value;
    const caps = window.photoCapabilities, policy = window.CustomerPhotoPolicy;
    const cost = el('photoFormatCost'), note = el('photoRatesInfo');
    let issue = '', parts = [];
    try {
      parts = H3DurationPlan.plan(el('prompt').value, target, photos.files.length, resolution);
    } catch (error) { issue = error.message; }
    if (customer) {
      policy?.price(cost, note);
      issue ||= policy?.issue() || (!window.CustomerStudio || !policy ? '请从客户创作空间打开。' : '');
    } else {
      const tier = resolution === '1080P' && target > 15 ? '1080P_long' : resolution;
      const rate = caps?.metaso_standard_fen_per_second?.[tier];
      cost.textContent = Number.isInteger(rate) && target >= 4 && target <= 60
        ? '秘塔 H3 标准估价 ¥' + (rate * target / 100).toFixed(2)
        : '以服务商实际计费为准';
      note.textContent = '另行使用看图服务可能消耗额度。';
      if (resolution === '1080P' && !caps?.single_1080p) issue ||= '当前服务未开放 1080P 单镜。';
    }
    if (!caps?.configured) issue ||= '请先配置照片口播服务。';
    if (!photos.files.length) issue = '请选择人物照片。';
    for (const file of [...photos.files, ...el('faceReferencePhoto').files]) {
      if (!file.size || file.size > 100 * 1024 * 1024 || !/\.(jpe?g|png|webp|heic|heif|mpo)$/i.test(file.name)) {
        issue = '请选择 100 MB 以内的静态照片。';
      }
    }
    if (!voice.files[0]?.size) issue ||= '请选择参考声音。';
    if (embedded && !hooks) issue ||= '正在恢复作品，请稍候。';
    el('photoPreparation').textContent = issue;
    form.dispatchEvent(new CustomEvent('h3:layout', {detail:{parts, target, issue}}));
    return {issue, parts};
  }
  window.updateDurationSuggestion = update;
  window.FangxinH3Duration = {setTarget(seconds) {
    if (Number.isInteger(seconds) && seconds >= 4 && seconds <= 60) el('duration').value = seconds;
    update();
  }};
  el('duration').onchange = () => form.dispatchEvent(new CustomEvent('h3:duration-selected',
    {detail:Number(el('duration').value)}));
  form.addEventListener('change', update);
  form.addEventListener('input', event => { if (event.target.type !== 'file') update(); });
  form.addEventListener('photo:draft-changed', update);

  async function request(url, body) {
    const response = await fetch(url, {cache:'no-store', ...(body ? {method:'POST', body} : {})});
    const data = await response.json();
    if (!response.ok || !data.ok) {
      throw Object.assign(Error(data.message || '请求未完成。'), {rejected:response.status >= 400 && response.status < 500});
    }
    return data;
  }
  async function capabilities() {
    window.photoCapabilities = null;
    try {
      if (customer && (!window.CustomerStudio || !window.CustomerPhotoPolicy)) throw Error('请从客户创作空间进入。');
      const data = await request('/api/h3/capabilities');
      window.photoCapabilities = data;
      if (customer) window.CustomerPhotoPolicy.configure(data);
      else el('resolution').querySelector('[value="1080P"]').disabled = !data.single_1080p;
    } catch {
      window.CustomerPhotoPolicy?.unavailable();
      announce('服务不可用', '读取拍摄权限失败，请刷新后重试。');
    }
    update();
  }
  capabilities();

  function restore(url, version, pack) {
    if (!/^\/results\/[\w.-]+\.mp4$/.test(url)) throw Error('未取得可核对的原片。');
    const video = el('video');
    video.dataset.photoRevision = version;
    video.dataset.photoResultUrl = url;
    video.src = window.WorkbenchMediaPlayback?.previewUrl(url) || url;
    video.parentElement.hidden = false;
    el('saveVideo').href = url;
    el('saveVideo').hidden = false;
    el('saveParts').hidden = !/^\/results\/[\w.-]+\.zip$/.test(pack);
    if (!el('saveParts').hidden) el('saveParts').href = pack;
  }
  window.FangxinPhotoResult = {restore};

  function payload(parts) {
    const data = new FormData();
    for (const [key, id] of Object.entries(fields)) data.set(key, el(id).value.trim());
    if (data.get('background_motion') === 'still') data.set('motion_notes', '');
    data.set('photo_layout', photos.files.length > 1 ? 'shots' : 'single');
    if (parts.length > 1) data.set('segments', JSON.stringify(parts));
    Array.from(photos.files).forEach((file,i) => data.set(i ? 'shot_photo_' + (i + 1) : 'photo', file));
    data.set('voice', voice.files[0]);
    const face = el('faceReferencePhoto').files[0];
    if (face) data.set('face_reference', face);
    return data;
  }
  // Compare original material and text on recovery. File timestamps can change when a project reopens.
  async function fingerprint(data) {
    const digest = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)))
      .map(n => n.toString(16).padStart(2, '0')).join('');
    const values = [];
    for (const [key, value] of data) {
      values.push([key, typeof value === 'string' ? value : await digest(await value.arrayBuffer())]);
    }
    return digest(new TextEncoder().encode(JSON.stringify(values)));
  }
  function lock(on) {
    busy = submit.disabled = on;
    submit.formNoValidate = Boolean(pending);
    submit.textContent = on ? '正在处理…' : pending ? '查询原任务' : '核对并生成';
    el('talkingFields').inert = on;
  }
  async function clear() {
    if (!pending) return;
    await hooks?.clear(pending.id);
    pending = null;
  }
  async function watch(recover = false) {
    const id = pending.id;
    for (;;) {
      const job = await request('/api/status/' + id + (recover && !customer ? '?recover=1' : ''));
      recover = false;
      const progress = job.progress || 0;
      if (job.status === 'completed') {
        const url = job.preview_url, valid = savedRevision === revision();
        restore(url, valid ? savedRevision : '', job.package_url);
        announce('原片已生成', valid ? job.message || '请播放核对。' : '素材或台词已改变，原片仅供下载核对。', 100);
        if (valid && savedRevision) {
          pending = null;
          form.dispatchEvent(new CustomEvent('h3:result-ready', {detail:{url, revision:savedRevision}}));
        } else await clear();
        return;
      }
      if (['failed','canceled'].includes(job.status)) {
        await clear();
        announce('未完成', job.message || '请核对任务记录。');
        return;
      }
      if (!job.status || ['unknown','missing','interrupted','needs_review','closed'].includes(job.status)) {
        throw Error(job.message || '请先核对原任务。');
      }
      announce('制作中', job.message || '正在等待生成结果。', progress);
      await new Promise(resolve => setTimeout(resolve, 3500));
    }
  }
  function report(error) {
    announce(pending ? '等待核对' : '未提交', error.message +
      (pending ? ' 请查询原任务，勿重复生成。' : ''));
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    if (pending) {
      lock(true);
      try { await watch(true); } catch (e) { report(e); } finally { lock(false); }
      return;
    }
    const {issue, parts} = update();
    if (issue) { announce('待补充', issue); return; }
    const body = payload(parts), series = parts.length > 1;
    const summary = [body.get('resolution'), body.get('duration') + ' 秒', parts.length + ' 镜',
      el('photoFormatCost').textContent, voice.files[0].name].join(' · ');
    const question = customer ? '上传所选素材并查看报价？确认报价后才提交。'
      : '确认拥有照片与声音授权，并提交到 ' + window.photoCapabilities.provider + ' 付费生成？';
    if (!confirm(summary + '\n' + question)) return;
    lock(true);
    try {
      savedRevision = revision();
      const token = crypto.randomUUID().replaceAll('-', '');
      const task = {id:(series ? 'series-' : 'photo-') + token, startedAt:Date.now(), fingerprint:await fingerprint(body)};
      if (savedRevision !== revision()) throw Error('素材已变化，请重新核对。');
      await hooks?.beforeSubmit(task);
      pending = task;
      if (savedRevision !== revision()) {
        await clear();
        throw Error('台词或素材已更新，请重新核对。');
      }
      body.set('client_request_id', token);
      announce('提交中', '等待任务回执，请勿关闭作品。');
      try {
        const reply = await request('/api/generate' + (series ? '/series' : ''), body);
        if (reply.job_id !== task.id) throw Error('回执编号不符。');
      } catch (error) {
        if (error.rejected) await clear();
        throw error;
      }
      await watch();
    } catch (error) { report(error); }
    finally { lock(false); }
  });
  window.FangxinH3Jobs = {
    async boot(callbacks) {
      hooks = callbacks;
      pending = hooks.pending || null;
      const plan = update();
      if (!pending) return;
      lock(true);
      try {
        if (!/^(photo|series)-[a-f0-9]{32}$/.test(pending.id)) throw Error('任务编号无效。');
        const version = revision();
        savedRevision = plan.parts.length && photos.files.length && voice.files.length &&
          await fingerprint(payload(plan.parts)) === pending.fingerprint ? version : '';
        await watch();
      } catch (error) { report(error); }
      finally { lock(false); }
    },
    refreshParts() { el('saveParts').hidden = true; }
  };
})();
