(() => {
  'use strict';
  function mount({snapshot, prepare, apply}) {
    const el = suffix => document.getElementById('promoReference' + suffix);
    const panel = el('Panel'), link = el('Link'), file = el('File'), ai = el('AI');
    const analyze = el('Analyze'), adopt = el('Apply'), status = el('Status'), result = el('Result');
    const initial = status.textContent;
    let current, candidate = null, pending = false, epoch = 0, lastSaved = '';

    function forget(message) {
      candidate = null;
      result.hidden = true;
      if (message) status.textContent = message;
    }
    function fingerprint(state) {
      return JSON.stringify(state.clips.map(c => [c.key, c.name, c.category, c.duration, c.start, c.use, c.locked]));
    }
    function refresh() {
      const state = snapshot();
      if (state.context !== current) {
        current = state.context;
        epoch++;
        pending = false;
        link.value = file.value = '';
        ai.checked = ai.defaultChecked;
        panel.open = false;
        lastSaved = '';
        forget(initial);
      }
      if (candidate && candidate.binding !== fingerprint(state)) {
        forget('本片素材或镜头已调整，请重新拆解。');
      }
      if (!candidate && !pending && lastSaved !== state.summary) {
        lastSaved = state.summary;
        status.textContent = lastSaved || initial;
      }
      analyze.disabled = pending || state.busy;
      el('ShootGuide').disabled = analyze.disabled;
      link.disabled = file.disabled = ai.disabled = pending || state.busy;
      el('Selection').textContent = state.summary ? '本片采用' : '按喜欢的视频剪';
      adopt.disabled = pending || state.busy || state.clips.some(c => c.locked);
      panel.setAttribute('aria-busy', String(pending));
      analyze.textContent = pending ? '正在处理…' : '拆解参考视频';
    }
    function sourceChanged(message) {
      epoch++;
      forget(message || initial);
    }
    const time = value => (Math.round(Number(value) * 10) / 10).toString();
    function draw(data, state) {
      const clips = new Map(state.clips.map(c => [c.key, c]));
      const summary = '参考片 ' + time(data.reference_duration) + ' 秒 · 识别 ' +
        data.shots.length + ' 镜 · 本片 ' + data.plan.length + ' 镜 / ' + time(data.total_duration) + ' 秒';
      el('Headline').textContent = summary;
      el('Notes').textContent = (data.notes || []).join(' ');
      const fades = new Set(data.fade_cuts || []);
      el('Cuts').textContent = data.cuts?.length ?
        '画面切点（秒） ' + data.cuts.map(at => time(at) + (fades.has(at) ? '（淡出转场）' : '')).join('、') :
        '这段参考片中未检测到明显的切点。';
      el('Pauses').textContent = !data.has_audio ? '参考片没有音轨。' :
        data.pauses?.length ? '低音量时段（秒） ' + data.pauses.map(p => time(p.start) + '–' + time(p.end)).join('、') :
        '参考片有音轨，未检测到明显的低音量停顿。';
      const board = el('Storyboard'), boardList = el('StoryboardShots');
      const storyboard = data.reference_storyboard || [];
      boardList.replaceChildren();
      board.hidden = !storyboard.length;
      board.open = storyboard.length > 0;
      el('StoryboardCount').textContent = storyboard.length === data.shots.length ?
        '共 ' + storyboard.length + ' 镜' : '共 ' + data.shots.length + ' 镜 · 选看 ' + storyboard.length + ' 镜';
      for (const shot of storyboard) {
        const item = document.createElement('li'), title = document.createElement('strong');
        item.value = shot.shot;
        title.textContent = time(shot.start) + '–' + time(shot.end) + ' 秒 · ' + shot.role;
        const description = document.createElement('p');
        description.textContent = shot.visual;
        item.append(title, description);
        boardList.append(item);
      }
      const list = el('Shots');
      list.replaceChildren();
      for (const [index, row] of data.plan.entries()) {
        const item = document.createElement('li'), name = document.createElement('strong');
        name.textContent = clips.get(row.key)?.name || row.name;
        const timing = document.createElement('small');
        timing.textContent = '参考 ' + time(row.reference_start) + '–' + time(row.reference_end) +
          ' 秒 · 本片取 ' + time(row.start) + '–' + time(row.start + row.duration) + ' 秒';
        item.append(name, timing);
        const detail = data.content?.[index];
        if (detail) {
          const advice = document.createElement('span');
          advice.textContent = [detail.role, detail.visual, detail.suggestion].filter(Boolean).join(' · ');
          item.append(advice);
        }
        list.append(item);
      }
      result.hidden = false;
      candidate = {data, summary, binding:fingerprint(state)};
      status.textContent = state.clips.some(c => c.locked) ?
        '已有锁定镜头，可在精细调整中解锁后应用。' : '请核对下方取段，确认后应用到本片。';
    }
    async function run() {
      if (pending || snapshot().busy) return;
      if (!file.files.length && !link.value.trim()) {status.textContent = '请粘贴链接或选择参考视频文件。'; link.focus(); return;}
      if (!snapshot().clips.length) {openShootingGuide(true); return;}
      const inputFile = file.files[0], inputLink = link.value.trim(), understand = ai.checked;
      if (inputFile && inputFile.size > 300 * 1024 * 1024) {
        status.textContent = '参考视频最大为 300 MB，请选较短的一段后上传。';
        return;
      }
      const ticket = ++epoch, context = current;
      pending = true;
      forget('正在准备本片素材…');
      refresh();
      try {
        const prepared = await prepare();
        if (ticket !== epoch) return;
        const binding = fingerprint(prepared);
        const form = new FormData();
        form.set('project_id', prepared.projectId);
        form.set('clips', JSON.stringify(prepared.clips));
        if (inputFile) form.set('video', inputFile);
        else form.set('link', inputLink);
        if (understand) form.set('understand', '1');
        status.textContent = understand ? '正在读取视频并分析参考片和本片画面…' : '正在读取视频、识别切点并匹配本片素材…';
        const response = await fetch('/api/creator/reference-edit', {method:'POST', body:form});
        let data;
        try { data = await response.json(); } catch { throw Error('读取参考视频失败，请重试或上传视频文件。'); }
        if (!response.ok || !data.ok) throw Error(data.message || '参考视频拆解失败，请重试或上传文件。');
        if (ticket !== epoch) return;
        const state = snapshot();
        if (binding !== fingerprint(state)) throw Error('本片素材或镜头已调整，请重新拆解。');
        draw(data, state);
      } catch (error) {
        if (ticket === epoch) forget(error.message || '暂时无法读取参考视频。');
      } finally {
        if (context === current) {pending = false; refresh();}
      }
    }
    link.addEventListener('input', event => {
      if (link.value.trim()) file.value = '';
      sourceChanged();
      if (event.inputType === 'insertFromPaste' && /https?:\/\//i.test(link.value)) run();
    });
    file.addEventListener('change', () => {
      if (file.files.length) link.value = '';
      sourceChanged();
      if (file.files.length) run();
    });
    ai.addEventListener('change', () => sourceChanged('已更改分析方式，点击「拆解参考视频」开始。'));
    analyze.addEventListener('click', run);
    function openShootingGuide(submit) {
      window.FangxinShopFlow.openReference({link:link.value.trim(), file:file.files[0],
        understand:ai.checked, submit});
    }
    el('ShootGuide').onclick = () => openShootingGuide(false);
    adopt.addEventListener('click', async () => {
      refresh();
      if (!candidate || adopt.disabled) return;
      const selection = candidate, context = current;
      pending = true;
      forget('正在应用镜头顺序和取段…');
      refresh();
      try {
        await apply(selection.data.plan, selection.summary, selection.data.content || []);
        if (current === context) status.textContent = '已应用并保存。可继续选台词和声音，或去「精细调整」预览每一镜。';
      } catch (error) {
        if (current === context) status.textContent = error.message;
      } finally {
        if (current === context) {pending = false; lastSaved = snapshot().summary; refresh();}
      }
    });
    return {refresh};
  }
  window.PromoReferenceEdit = {mount};
})();
