(() => {
  const el = id => document.getElementById(id);
  const embedded = new URLSearchParams(location.search).get('embedded') === '1';
  const wantedProject = new URLSearchParams(location.search).get('project') || '';
  const linkedProject = /^[a-f0-9]{32}$/.test(wantedProject) ? wantedProject : '';
  const fields = 'merchantIndustry merchantRole merchantName merchantProduct merchantFacts merchantPrice merchantTerms merchantAddress merchantContact merchantCTA projectName projectGoal projectAudience projectSeconds projectSpeech projectShots prompt duration resolution ratio performance actorMotion backgroundMotion motionNotes promoSource promoIntro promoIntroText promoOutroText promoRatio promoMusicVolume promoCaptionSize'.split(' ');
  const media = 'photo faceReferencePhoto voice promoClips promoSpeaker promoVoice promoMusic'.split(' ');
  const resultIds = 'video seriesVideo promoVideo download seriesDownload seriesPackage promoDownload promoPackage'.split(' ');
  ['seriesStatus','seriesResult','seriesPartial'].forEach(id=>document.querySelector('.result').append(el(id)));
  const stages = ['brief', 'script', 'materials', 'delivery'];
  let projectId = '', revision = 0, dirty = false, restoring = false, timer;
  const busy = () => ['submit', 'promoSubmit', 'submitSeries', 'composeButton'].some(id => el(id)?.disabled);
  const message = text => { el('projectSaveState').textContent = text; };
  function stage(value) {
    document.body.dataset.stage = stages.includes(value) ? value : 'brief';
    const current = stages.indexOf(document.body.dataset.stage);
    document.querySelector('.promo-studio .section-title span').textContent=value==='delivery'?'04':'03';
    el('promoTitle').textContent=value==='delivery'?'宣传片成片':'素材与宣传片合成';
    el('scriptStudio').hidden = value !== 'script';
    document.querySelectorAll('.stage-nav button').forEach((b, i) => b.setAttribute('aria-current', i === current ? 'step' : 'false'));
    el('stagePrev').disabled = current === 0;
    el('stageNext').hidden = current === 3;
    el('stageHint').textContent = ['先确定客户、主推内容和制作方式', '台词和画面对应后，准备素材', '可先保存项目，再生成或合成', '完整播放成片，再下载交付'][current];
  }
  document.querySelectorAll('.stage-nav button').forEach(b => b.onclick = () => stage(b.dataset.stage));
  el('stagePrev').onclick = () => stage(stages[Math.max(0, stages.indexOf(document.body.dataset.stage) - 1)]);
  el('stageNext').onclick = () => stage(stages[Math.min(3, stages.indexOf(document.body.dataset.stage) + 1)]);
  document.querySelectorAll('[data-switch-workflow]').forEach(b => b.addEventListener('click', () => stage(b.classList.contains('next-step') || b.closest('#seriesResult') ? 'materials' : 'brief')));
  function capture() {
    const results = {};
    resultIds.forEach(id => { const v = el(id).getAttribute(el(id).tagName === 'VIDEO' ? 'src' : 'href'); if (/^\/results\/[\w.-]+\.(mp4|zip)$/.test(v || '')) results[id] = v; });
    return { values: {...Object.fromEntries(fields.map(id => [id, el(id).value])), promoMusicPreset:window.promoEditor?.getMusic()||'',photoTiming:window.FangxinH3Duration.isAutomatic()?'auto':'manual'},
      workflow: document.body.dataset.workflow, promoMode: document.querySelector('[name="promoMode"]:checked').value,
      shots: window.promoEditor?.getPlan() || [], segments: window.seriesEditor?.getSegments() || [], results };
  }
  function changed() {
    if (restoring || embedded) return;
    dirty = true;
    el('projectHeading').textContent = el('projectName').value || el('merchantName').value || '新项目';
    clearTimeout(timer);
    timer = setTimeout(() => {
      try { localStorage.setItem('fangxin-text-draft', JSON.stringify({ id: projectId, revision, state: capture() })); message('文字已暂存本浏览器；保存项目可一并保留素材。'); }
      catch (_) { message('浏览器暂存不可用，请点击保存项目。'); }
    }, 500);
  }
  document.addEventListener('input', e => { if (fields.includes(e.target.id) || e.target.id==='promoMusicPreset' || e.target.closest('#promoShotList') || e.target.closest('#seriesSegments')) changed(); });
  document.addEventListener('change', e => { if (media.includes(e.target.id) || e.target.name === 'promoMode') changed(); });
  function count() {
    const n = el('projectSpeech').value.replace(/\s/g, '').length, seconds = Number(el('projectSeconds').value) || 15;
    el('projectSpeechCount').textContent = `${n} 字 · 按自然语速约 ${Math.ceil(n / 3.5)} 秒（需实际朗读）${n > seconds * 4 ? '；文案可能超时，建议精简' : ''}`;
  }
  el('projectSpeech').addEventListener('input', count); el('projectSeconds').addEventListener('input', count);
  el('projectDraft').onclick = () => {
    if (!el('merchantName').value.trim() || !el('merchantProduct').value.trim()) { el('projectScriptStatus').textContent = '先在第 1 步填写门店和主推商品。'; return; }
    const phrase = id => el(id).value.trim().replace(/[。！？；]+$/, '');
    const parts = [`这里是${phrase('merchantName')}，今天介绍${phrase('merchantProduct')}`];
    if (phrase('merchantFacts')) parts.push(phrase('merchantFacts'));
    if (phrase('merchantPrice') && phrase('merchantTerms')) parts.push(`${phrase('merchantPrice')}，${phrase('merchantTerms')}`);
    if (phrase('merchantCTA')) parts.push(phrase('merchantCTA'));
    el('projectSpeech').value = parts.join('。') + '。';
    el('projectShots').value = parts.map((p, i) => `${p} | ${i === 0 ? '真实门店或主推商品全貌' : '填写能直接展示这句话的真实素材'}`).join('\n');
    el('projectScriptStatus').textContent = '已按资料整理可编辑草稿。活动缺少条件时整条省略；镜头计划请按实际素材修改。';
    count(); changed();
  };
  el('projectAI').onclick = () => { el('merchantAI').click(); el('writingAudience').value = el('projectAudience').value; el('writingSource').value = el('projectSpeech').value; el('writingGoal').value = el('projectGoal').value; };
  el('projectApplySpeech').onclick = () => {
    if (!el('projectSpeech').value.trim()) return;
    el('prompt').value = el('projectSpeech').value.trim(); el('prompt').dispatchEvent(new Event('input', { bubbles: true }));
    const seconds = Math.round(Number(el('projectSeconds').value) || 15);
    const target = Math.min(60, Math.max(4, seconds));
    window.FangxinH3Duration.setTarget(target);
    el('projectScriptStatus').textContent = `台词已采用。照片口播目标为 ${target} 秒。到「素材与制作」选照片和参考声音，查看每镜台词。`
      + (seconds > target ? ' 更长的稿件可以分成两条作品。' : '');
    changed();
  };
  el('projectCopyScript').onclick = async () => { try { await navigator.clipboard.writeText(el('projectSpeech').value); el('projectScriptStatus').textContent = '台词已复制，可交给客户录音。'; } catch (_) { el('projectSpeech').select(); el('projectScriptStatus').textContent = '已选中台词，请复制。'; } };
  async function list() {
    const r = await fetch('/api/projects'); const j = await r.json(); if (!r.ok) throw Error(j.message || '项目列表读取失败');
    el('projectList').replaceChildren(new Option('打开已保存项目…', ''));
    j.projects.forEach(p => el('projectList').append(new Option(p.name, p.id)));
    el('projectList').value = projectId;
  }
  async function save() {
    clearTimeout(timer);
    if (busy()) throw Error('任务进行中，请等本次任务结束后保存或切换项目。');
    const data = new FormData(); data.set('project_id', projectId); data.set('revision', revision); data.set('state', JSON.stringify(capture()));
    media.forEach(id => [...el(id).files].forEach((file, i) => data.set(`${id}_${i}`, file)));
    if ([...data.values()].reduce((n, v) => n + (v instanceof File ? v.size : 0), 0) > 345 * 1024 * 1024) throw Error('素材合计超过345MB，请先精简素材。');
    el('projectSave').disabled = true; message('正在保存项目文字、素材和镜头顺序…');
    try {
      const r = await fetch('/api/projects/save', { method: 'POST', body: data }); const j = await r.json();
      if (!r.ok || !j.ok) throw Error(j.message || '保存失败');
      projectId = j.id; revision = j.revision; dirty = false;
      clearTimeout(timer); localStorage.removeItem('fangxin-text-draft');
      await list(); message(`已保存到本机 · 第 ${revision} 版 · 可重新打开继续制作`);
    } finally { el('projectSave').disabled = false; }
  }
  el('projectSave').onclick = () => save().catch(e => message(e.message));
  function reset() {
    clearTimeout(timer);
    restoring = true;
    ['form', 'promoForm', 'composeForm'].forEach(id => el(id).reset());
    window.FangxinH3Duration.useAutomatic();
    window.promoEditor?.restoreMusic();
    window.seriesEditor?.setSegments([]);
    el('recAgain').click();
    document.querySelectorAll('#seriesSegments textarea, #writingAssistant textarea, #scriptStudio textarea').forEach(x => { x.value = ''; });
    resultIds.forEach(id => el(id).removeAttribute(el(id).tagName === 'VIDEO' ? 'src' : 'href'));
    ['promoResult', 'seriesResult', 'merchantDownloads', 'seriesPartial', 'merchantVideo'].forEach(id => { el(id).hidden = true; });
    el('video').classList.remove('ready'); el('empty').style.display = ''; el('download').classList.add('disabled');
    el('state').textContent='等待开始';el('percent').textContent='0%';el('bar').style.width='0%';el('message').textContent='选择素材后开始制作。';el('promoStatus').textContent='选择当前客户的素材后开始合成。';el('projectScriptStatus').textContent='';el('seriesStatus').textContent='尚未生成多段口播。';document.body.dataset.resultKind='single';
    media.forEach(id => { el(id).value = ''; el(id).dispatchEvent(new Event('change')); });
    el('backgroundImageName').value = ''; document.querySelector('[name="mode"][value="original"]').dispatchEvent(new Event('change'));
    el('projectName').value = ''; el('projectGoal').value = ''; el('projectAudience').value = ''; el('projectSeconds').value = '15';
    document.querySelectorAll('.merchant-check input').forEach(x => { x.checked = false; });
    restoring = false;
  }
  function apply(state) {
    restoring = true;
    window.promoEditor?.restoreMusic(state.values?.promoMusicPreset||'');
    for (const [id, value] of Object.entries(state.values || {})) if (fields.includes(id)) el(id).value = value;
    document.querySelector(`[name="promoMode"][value="${state.promoMode === 'footage' ? 'footage' : 'speaker'}"]`).checked = true;
    document.querySelector('[name="promoMode"]:checked').dispatchEvent(new Event('change'));
    document.querySelector(`[data-switch-workflow="${state.workflow === 'promo' ? 'promo' : 'talk'}"]`).click();
    ['prompt', 'promoSource', 'promoMusicVolume', 'merchantIndustry'].forEach(id => el(id).dispatchEvent(new Event(id === 'prompt' ? 'input' : 'change', { bubbles: true })));
    if(state.values?.photoTiming==='auto')window.FangxinH3Duration.useAutomatic();
    else if(state.values?.duration)window.FangxinH3Duration.setTarget(Number(state.values.duration));
    for (const [id, url] of Object.entries(state.results || {})) if (resultIds.includes(id) && /^\/results\/[\w.-]+\.(mp4|zip)$/.test(url)) el(id).setAttribute(el(id).tagName === 'VIDEO' ? 'src' : 'href', url);
    if (state.results?.video) { el('video').classList.add('ready'); el('empty').style.display = 'none'; el('download').classList.remove('disabled'); }
    if (state.results?.promoVideo) el('promoResult').hidden = false;
    if (state.results?.seriesVideo) {el('seriesResult').hidden = false;document.body.dataset.resultKind='series';} else document.body.dataset.resultKind='single';
    el('projectHeading').textContent = el('projectName').value || el('merchantName').value || '新项目';
    window.seriesEditor?.setSegments(state.segments || []);
    count(); restoring = false; stage('brief');
  }
  const canLeave = () => { if (busy()) { message('任务正在进行，请结束后再切换项目。'); return false; } return !dirty || confirm('当前修改尚未保存。要放弃这些修改并切换项目吗？'); };
  el('projectOpen').onclick = async () => {
    const id = el('projectList').value; if (!id || !canLeave()) return;
    el('projectOpen').disabled = true;
    try {
      message('正在恢复项目与素材…');
      const r = await fetch('/api/projects/' + id); const j = await r.json(); if (!r.ok || !j.ok) throw Error(j.message || '项目读取失败');
      const p = j.project, transfers = {};
      for (const field of media) { const dt = new DataTransfer(); for (const item of p.media[field] || []) { const r = await fetch(item.url); if (!r.ok) throw Error('项目素材丢失：' + item.name); dt.items.add(new File([await r.blob()], item.name)); } transfers[field] = dt.files; }
      reset(); apply(p.state); restoring = true;
      for (const field of media) { el(field).files = transfers[field]; el(field).dispatchEvent(new Event('change')); }
      window.promoEditor?.setPlan(p.state.shots || []);
      restoring = false; projectId = id; revision = p.revision; dirty = false;
      // Mode changes clear the result panel; restore saved result visibility after material restoration.
      if (p.state.results?.promoVideo) el('promoResult').hidden = false;
      message(`已恢复第 ${revision} 版，原图和素材已载入。换背景时请重新导入确认。`);
      if(!linkedProject) localStorage.removeItem('fangxin-text-draft');
    } catch (e) { message(e.message); } finally { restoring = false; el('projectOpen').disabled = false; }
  };
  el('projectNew').onclick = () => { if (!canLeave()) return; reset(); projectId = ''; revision = 0; dirty = false; el('projectHeading').textContent = '新项目'; el('projectList').value = ''; stage('brief'); count(); localStorage.removeItem('fangxin-text-draft'); message('新项目已准备好，先填写客户与制作目标。'); };
  ['submit', 'promoSubmit', 'submitSeries'].forEach(id => new MutationObserver(() => { if (el(id).disabled && !(id==='submit' && el('form').dataset.photoConverting==='true')) {document.body.dataset.resultKind=id==='submitSeries'?'series':'single';stage('delivery');} }).observe(el(id), { attributes: true, attributeFilter: ['disabled'] }));
  ['video', 'seriesVideo', 'promoVideo'].forEach(id => new MutationObserver(() => { if (!restoring && el(id).getAttribute('src')) { dirty = true; message('已有制作结果，请保存项目以便下次继续。'); } }).observe(el(id), { attributes: true, attributeFilter: ['src'] }));
  window.addEventListener('beforeunload', e => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
  for (const id of ['voice', 'promoVoice']) {
    const input = el(id);
    const player = document.createElement('audio'); player.controls = true; player.hidden = true; player.style.width = '100%';
    (input.closest('.photo-voice-actions') || input).after(player);
    let url;
    el(id).addEventListener('change', () => { if(url)URL.revokeObjectURL(url); const file=el(id).files[0];player.hidden=!file;if(file){url=URL.createObjectURL(file);player.src=url;}else player.removeAttribute('src'); });
  }
  list().then(async()=>{if(linkedProject){el('projectList').value=linkedProject;await el('projectOpen').onclick();if(projectId===linkedProject)stage(el('promoResult').hidden?'materials':'delivery');}}).catch(e => message(e.message)); stage('brief'); count();
  try { const draft = embedded || linkedProject ? null : JSON.parse(localStorage.getItem('fangxin-text-draft') || 'null'); if (draft?.state) { apply(draft.state); projectId = ''; revision = 0; dirty = true; if(draft.id){el('projectName').value=(el('projectName').value||el('merchantName').value||'项目')+'（文字恢复副本）';el('projectHeading').textContent=el('projectName').value;} message('已恢复文字副本，素材需重新选择；原项目可从列表打开，副本不会覆盖原项目素材。'); } } catch (_) {}
})();
