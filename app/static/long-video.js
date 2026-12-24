(() => {
  const el = id => document.getElementById(id);
  const list = el('seriesSegments');
  const status = message => { el('seriesStatus').textContent = message; };
  let running = false;
  let pending = null;
  const pendingKey='chaoming.h3.manual-series.v1';
  function forget(){
    pending=null;
    try{sessionStorage.removeItem(pendingKey);}catch{}
  }
  const submit = el('submitSeries');
  const submitLabel = submit.textContent;

  function showRetry(message) {
    status(message);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'secondary';
    button.textContent = '重新连接原任务';
    button.onclick = () => submit.click();
    el('seriesStatus').append(' ', button);
  }

  function render() {
    const rows = [...list.querySelectorAll('.series-row')];
    const photos = el('photo').files;
    rows.forEach((row, index) => {
      const file = photos.length > 1 && photos[index];
      row.querySelector('h3').textContent = file ? `第 ${index + 1} 镜 · ${file.name}` : `第 ${index + 1} 段`;
      const text = row.querySelector('textarea').value;
      const seconds = Number(row.querySelector('input').value);
      const chars = [...text.matchAll(/\S/gu)].length;
      const warning = seconds > 0 ? window.H3DurationPlan.fastSpeechWarning([{text, duration:seconds}]) : '';
      row.querySelector('.series-hint').textContent = warning || `${chars} 字，建议在 ${seconds || 0} 秒内读约 ${(seconds || 0) * 4} 字，留出停顿。`;
      row.querySelector('.series-remove').hidden = rows.length <= 2 || running;
    });
    const total = rows.reduce((sum, row) => sum + (Number(row.querySelector('input').value) || 0), 0);
    const mapping = photos.length > 1 ? `${photos.length} 张照片，按上方顺序配给各镜。` : '';
    el('seriesTotal').textContent = `${mapping}共 ${rows.length} 段，请求时长约 ${total} 秒。每段单独计费。`;
    el('addSeriesPart').hidden = rows.length >= 4 || running;
  }

  function addPart(text = '', duration = 10) {
    const row = document.createElement('section');
    row.className = 'series-row';
    row.innerHTML = '<h3></h3><label class="field"><span>人物直接说的话</span><textarea rows="3" placeholder="只填这段人物实际说的话；建议在完整句子处拆段"></textarea></label><label class="field"><span>本段时长（秒）</span><input type="number" min="4" max="15" step="1" value="10"></label><small class="series-hint rec-tip"></small><button class="secondary series-remove" type="button">移除本段</button>';
    row.querySelector('textarea').value = text;
    row.querySelector('input').value = String(duration);
    row.addEventListener('input', render);
    row.querySelector('button').onclick = () => {row.remove(); render();};
    list.appendChild(row);
    render();
  }
  window.seriesEditor={isBusy:()=>running||!!pending,getSegments:()=>[...list.querySelectorAll('.series-row')].map(row=>({text:row.querySelector('textarea').value,duration:row.querySelector('input').value})),setSegments(items){list.replaceChildren();(items.length?items:[{text:'',duration:10},{text:'',duration:10}]).forEach(item=>addPart(item.text,item.duration));}};
  addPart(); addPart();
  el('addSeriesPart').onclick = () => addPart();
  el('photo').addEventListener('change', render);

  function collect() {
    const segments = [...list.querySelectorAll('.series-row')].map(row => ({
      text: row.querySelector('textarea').value.trim(),
      duration: Number(row.querySelector('input').value)
    }));
    if (segments.some(s => !s.text || !Number.isInteger(s.duration) || s.duration < 4 || s.duration > 15))
      throw Error('每段都要填写可直接朗读的台词，并设置 4～15 秒整数时长。');
    const total = segments.reduce((sum, s) => sum + s.duration, 0);
    const photos = el('photo').files.length;
    if (photos > 1 && photos !== segments.length)
      throw Error(`已选 ${photos} 张照片，请给每张照片安排一段台词。当前共 ${segments.length} 段。`);
    if (photos <= 1 && (total < 16 || total > 60)) throw Error('单张照片续拍的总时长应为 16～60 秒。');
    return segments;
  }

  function partial(items = [], reviewUrl) {
    const box = el('seriesPartial');
    box.replaceChildren();
    const hasReview = /^\/results\/[\w.-]+\.mp4$/.test(reviewUrl || '');
    if (!items.length && !hasReview) {box.hidden = true; return;}
    const label = document.createElement('p');
    label.textContent = '可下载已返回的片段。重新提交会再次计费。';
    box.appendChild(label);
    for (const item of items) {
      const link = document.createElement('a');
      link.href = item.download_url;
      link.dataset.downloadRole = `第${item.number}镜-原片`;
      link.download = '';
      link.textContent = `第 ${item.number} 段`;
      box.appendChild(link);
    }
    if (hasReview) {
      const link = document.createElement('a');
      link.href = reviewUrl;
      link.dataset.downloadRole = '待核对-原片';
      link.download = '';
      link.textContent = '下载待核对的云原片';
      box.appendChild(link);
    }
    box.hidden = false;
  }

  async function poll(id,recover=false) {
    try {
      const response = await fetch(`/api/status/${encodeURIComponent(id)}${recover?'?recover=1':''}`, {cache: 'no-store'});
      if (!response.ok) throw Error('读取任务状态失败');
      const job = await response.json();
      status(`${job.progress || 0}% · ${job.message || '生成中'}`);
      partial(job.completed_segments, job.review_url);
      if(job.status==='interrupted'||job.status==='unknown')throw Error(job.message||'请核对原任务。');
      if (job.status === 'completed') {
        const box = el('seriesResult');
        el('seriesVideo').src = job.preview_url;
        el('seriesDownload').href = job.download_url;
        el('seriesPackage').href = job.package_url;
        box.hidden = false;
        status(job.message + (job.saved_path ? ` 已保存到：${job.saved_path}` : ''));
        forget();
        running = false; submit.disabled = false; submit.textContent = submitLabel; render();
        return;
      }
      if (job.status === 'failed') {
        forget();
        running = false; submit.disabled = false; submit.textContent = submitLabel; render();
        return;
      }
      setTimeout(() => poll(id), 2500);
    } catch (error) {
      showRetry(`暂时读不到进度。${error.message}`);
      const stop=document.createElement('button');stop.type='button';stop.className='secondary';stop.textContent='核对后停止跟踪';
      stop.onclick=()=>{if(!running&&confirm('停止跟踪不会取消云端任务，重新生成可能重复计费。确认已核对？')){
        forget();status('已停止跟踪。');submit.textContent=submitLabel;
      }};
      el('seriesStatus').append(stop);
      running = false; submit.disabled = false; submit.textContent = '查询原任务'; render();
    }
  }

  function prepareSubmission() {
    const segments = collect();
    if (!el('photo').files[0] || !el('voice').files[0]) throw Error('请先上传人物照片和参考声音。');
    const data = new FormData(el('form'));
    window.H3PhotoShots.attach(data, segments.length);
    if (data.get('mode') === 'background' && !data.get('background_image'))
      throw Error('换背景出片请先导入并确认新背景图片。');
    data.set('segments', JSON.stringify(segments));
    data.delete('background_prompt');
    data.delete('prompt');
    const token = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
    data.set('client_request_id', token);
    return {data, count: segments.length, jobId: null, warning:window.H3DurationPlan.fastSpeechWarning(segments)};
  }

  submit.onclick = async () => {
    if (running || !photoPaceDecision.hidden) return;
    try {
      if (el('submit').disabled || el('submit').formNoValidate) throw Error('请等当前生成任务完成。');
      if (!pending) {
        const submission = prepareSubmission();
        if (submission.warning && !await confirmPhotoPace(submission.warning, submit)) return;
        if (submission.warning) submission.data.set('fast_speech_confirmed','1');
        pending = submission;
      }
      running = true; submit.disabled = true; render();
      if (pending.jobId) {status('正在查询原任务…'); poll(pending.jobId,true); return;}
      el('seriesResult').hidden = true; partial([]);
      status(`正在提交 ${pending.count} 个镜头，每镜单独计费。`);
      pending.jobId='series-'+pending.data.get('client_request_id');
      if(window===window.top)sessionStorage.setItem(pendingKey,pending.jobId);
      const response = await fetch('/api/generate/series', {method: 'POST', body: pending.data});
      const result = await response.json();
      if (!response.ok || !result.ok) {
        if (result.ok === false && [400, 401, 403, 413, 422, 503].includes(response.status)) forget();
        throw Error(result.message || '多段任务提交失败');
      }
      if (result.job_id!==pending.jobId) throw Error('工作台尚未返回对应任务编号。');
      pending = {jobId: result.job_id};
      submit.textContent = '正在生成…';
      poll(result.job_id);
    } catch (error) {
      if (pending) showRetry(`${error.message} 可以用原任务编号重试。`);
      else status(error.message);
      running = false; submit.disabled = false; submit.textContent = pending ? '重新连接原任务' : submitLabel; render();
    }
  };
  if(window===window.top){
    let saved;
    try{saved=sessionStorage.getItem(pendingKey);}catch{}
    if(/^series-[a-f0-9]{32}$/.test(saved)){
      pending={jobId:saved};running=true;submit.disabled=true;
      submit.textContent='正在恢复任务…';poll(saved,true);
    }
  }
})();
