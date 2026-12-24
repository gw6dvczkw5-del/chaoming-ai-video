(() => {
'use strict';

window.FangxinPromoTemplateScript = {
  create({snapshot, api, adopt, pickTemplate, prepareCut, applyCut, onFields}) {
    const get = id => document.getElementById(id);
    const name = get('promoRewriteTemplateName');
    const pick = get('promoRewritePick');
    const start = get('promoRewriteStart');
    const status = get('promoRewriteStatus');
    const editor = get('promoRewriteResult');
    const list = get('promoRewriteLines');
    const count = get('promoRewriteCount');
    const voice = get('naturalVoiceText');
    const autoCut = get('promoAutoCut'), options = get('promoCutOptions'), hint = get('promoCutHint');
    const form = get('promoTemplateFields'), grid = get('promoFieldsGrid'), help = get('promoFieldsHelp');
    let fieldsKey = '', inputs = [], fieldsEdited = false;
    let cutFor = '', cutting = false;
    const limit = voice.maxLength;
    let source = '', revision = 0, pending = false, job = '', rows = [];
    let baseline = null;
    const combined = lines => lines.map(line => line.trim()).filter(Boolean).join('\n');
    const draftKey = state => JSON.stringify([voice.value, state.speech]);

    // Keep focus, scrolling and Chinese IME composition intact during autosave.
    function displayFields(state) {
      const defs = state.fieldDefs || [];
      const key = JSON.stringify([state.context,state.payload.shop_id,state.fieldSlot,defs]);
      if (key !== fieldsKey) {
        fieldsKey = key;
        fieldsEdited = false;
        grid.replaceChildren();
        form.hidden = !defs.length;
        grid.dataset.count = String(defs.length);
        get('promoFieldsTitle').textContent = state.payload.template === 'restaurant'
          ? '想推荐哪道菜？' : '补充本片信息';
        inputs = defs.map(item => {
          const label = document.createElement('label');
          const input = document.createElement('textarea');
          input.rows = 2;
          input.maxLength = 160;
          input.autocomplete = 'off';
          input.dataset.fieldKey = item.key;
          input.placeholder = item.placeholder;
          input.value = state.payload.template_fields?.[item.key] || '';
          label.append(item.label,input);
          grid.append(label);
          return input;
        });
      }
      if (form.hidden) return;
      for (const input of inputs) input.disabled = state.busy || pending || !!job;
      help.textContent = state.silent ? 'AI 只安排画面和标题，不生成人声。适合的画面会搭配环境音效。' : fieldsEdited && voice.value.trim()
        ? '资料已改。点下方改写按钮更新台词，已有配音会保留。'
        : state.payload.template === 'restaurant'
          ? 'AI 会把菜名和特色写进旁白。没拍菜也能用店内实拍。'
          : 'AI 会根据你填的内容写旁白，画面用现有实拍。';
    }

    grid.addEventListener('input', event => {
      if (!inputs.includes(event.target) || event.target.disabled) return;
      const values = {};
      for (const input of inputs) {
        const text = input.value.trim();
        if (text) values[input.dataset.fieldKey] = text;
      }
      onFields(values);
      fieldsEdited = true;
      status.textContent = '';
      refresh();
    });

    function clear() {
      revision++;
      pending = false;
      job = '';
      cutting = false;
      baseline = null;
      rows = [];
      status.textContent = '';
      list.replaceChildren();
    }

    function refresh() {
      const state = snapshot();
      // Draft facts don't replace the editable script or its audio before a rewrite.
      const {template_fields, ...sourceData} = state.payload;
      const binding = JSON.stringify([state.context, state.mode, state.shots, state.fieldSlot, sourceData, state.protection]);
      if (binding !== source) {
        source = binding;
        clear();
        // Saved shot text is authoritative only while it matches the narration.
        if (!state.silent && state.mode === 'template' && state.payload.template && voice.value.trim() &&
            combined(state.speech) === voice.value.trim()) {
          show(state.speech.map((text,i) => ({text,label:state.scenes[i]})));
        }
      }
      displayFields(state);
      if (baseline !== null && baseline !== draftKey(state)) baseline = false;
      const choice = JSON.stringify([state.context,state.payload.template,state.payload.roles,state.protection]);
      if (choice !== cutFor) {
        cutFor = choice;
        autoCut.checked = !state.protection && !voice.value.trim() && !state.speech.some(Boolean);
      }
      get('promoTemplateScript').hidden = !state.silent && state.mode !== 'template';
      options.hidden = !state.payload.template || state.payload.template==='reference-video' || !state.shots.length || state.silent;
      autoCut.disabled = pending || !!job || state.locked || !!state.protection;
      const visual = !options.hidden && autoCut.checked;
      hint.textContent = state.protection || (visual
        ? 'AI 会抽帧选镜，原视频会保留。'
        : '保留当前镜头顺序和取段，只改写台词。');
      name.textContent = state.templateName || '还未选择模板';
      pick.disabled = state.locked;
      start.disabled = pending || state.locked || !state.templateName;
      start.toggleAttribute('data-loading', pending);
      start.setAttribute('aria-busy', String(pending));
      start.textContent = pending ? (cutting?'正在排镜写旁白…':'正在改写…') : job ? '查看改写结果' : visual ? 'AI 排镜并写旁白' : '一键改写文案';
      if (state.silent) {
        start.textContent = pending ? '正在挑选画面…' : job ? '查看排镜结果' : 'AI 安排画面';
        start.hidden = !!state.protection || !state.shots.length;
        if (state.protection) help.textContent='保留现有镜头和台词，出片时只用音乐和音效。如需重新选镜，可从「批量出片」另做一条。';
        else if (!state.shots.length) help.textContent='先选择实拍视频，再用 AI 安排画面。';
      } else start.hidden=false;
      editor.hidden = rows.length === 0;
      for (const row of rows) row.disabled = state.busy;
      count.textContent = voice.value.length + ' / ' + limit + ' 字';
      return state;
    }

    function editLine(event) {
      const row = event.target;
      const state = refresh();
      if (!rows.includes(row) || state.busy) return;
      const lines = rows.map(item => item.value.trim());
      const text = combined(lines);
      if (text.length > limit) {
        row.value = row.defaultValue;
        status.textContent = '整段台词最多 ' + limit + ' 字，已保留修改前的内容。';
        return;
      }
      row.defaultValue = row.value;
      if (baseline !== null) baseline = false;
      adopt(text, lines);
      status.textContent = '已同步到配音台词。';
    }

    // Update the shot mapping before the existing narration input handler
    // invalidates old audio and marks the project dirty. Never guess new cuts.
    voice.addEventListener('input', () => {
      if (!rows.length || snapshot().mode !== 'template') return;
      const lines = voice.value.split('\n');
      if (lines.length === rows.length) {
        rows.forEach((row, i) => { row.defaultValue = row.value = lines[i]; });
        adopt(voice.value, lines.map(line => line.trim()), {fromVoice:true});
        status.textContent = '已同步到各镜头。';
      } else {
        rows = [];
        list.replaceChildren();
        adopt(voice.value, [], {fromVoice:true});
        status.textContent = '已使用整段台词。行数和镜头数不同，配音以整段为准。';
      }
    }, true);

    function show(lines) {
      list.replaceChildren();
      rows = lines.map((line, index) => {
        const label = document.createElement('label');
        const heading = document.createElement('span');
        heading.textContent = '镜头 ' + (index + 1) + (line.label ? ' · ' + line.label : '');
        const text = document.createElement('textarea');
        text.rows = 2;
        text.maxLength = limit;
        text.defaultValue = text.value = line.text;
        text.addEventListener('input', editLine);
        label.append(heading, text);
        list.append(label);
        return text;
      });
    }

    autoCut.onchange = () => { status.textContent=''; refresh(); };
    start.onclick = async () => {
      const state = refresh();
      if (start.disabled) return;
      const requestRevision = revision;
      const current = () => {refresh(); return revision === requestRevision;};
      if (start.hidden) return;
      if (!job) cutting = state.silent || (!options.hidden && autoCut.checked && !state.protection);
      pending = true;
      refresh();
      try {
        if (!job) {
          baseline = draftKey(state);
          status.textContent = cutting ? '正在准备本片实拍…' : '正在提交改写…';
          const extra = cutting ? await prepareCut() : {};
          if (!current() || baseline !== draftKey(snapshot())) return;
          const data = await api('/api/creator/action', {action:'rewrite_promo_template', ...state.payload, ...extra});
          if (!current()) return;
          if (!data.id) throw Error('未取得改写任务，请稍后再试。');
          job = data.id;
        }
        while (current()) {
          const data = await api('/api/queue/job/' + encodeURIComponent(job));
          if (!current()) return;
          if (data.status === 'queued' || data.status === 'running') {
            status.textContent = data.status === 'queued' ? '等待写作服务…' : state.silent ? '正在看实拍、安排镜头…' : cutting ? '正在看实拍、安排镜头和旁白…' : '正在按模板和门店资料改写…';
            await new Promise(resolve => setTimeout(resolve, 1200));
            continue;
          }
          job = '';
          const lines = data.result?.lines;
          if (data.status !== 'completed' || !Array.isArray(lines) || lines.length < 1 ||
              (cutting ? !Array.isArray(data.result.cuts) || data.result.cuts.length !== lines.length :
                state.payload.clips.length > 0 && lines.length !== state.payload.clips.length) ||
              lines.some(line => !line || typeof line.text !== 'string' || (!state.silent && !line.text.trim()) || typeof line.label !== 'string')) {
            throw Error((data.result?.message || data.message || '暂时未生成台词，可稍后重试。').replace(/^\w+Error:\s*|^Error:\s*/, ''));
          }
          const latest = snapshot();
          if (latest.locked || (!state.silent && latest.mode !== 'template') || baseline !== draftKey(latest)) {
            status.textContent = '改写期间作品有变化，已保留当前台词。';
            return;
          }
          const texts = lines.map(line => line.text.trim());
          const text = combined(texts);
          if (text.length > limit) throw Error('改写结果超过 ' + limit + ' 字，已保留原台词。');
          baseline = null;
          fieldsEdited = false;
          if (cutting) {
            applyCut(data.result, state);
            autoCut.checked = false;
            refresh();
            if(state.silent){
              status.textContent='已排好 '+lines.length+' 镜。可到「逐镜调整」查看或换镜头。'+(data.result.diversity?.message||'');
              return;
            }
            show(lines);
            status.textContent = '已自动采用 '+lines.length+' 镜和旁白。可以直接改台词，或到「精细调整」换镜头。'+(data.result.diversity?.message||'');
          } else {
            show(lines);
            adopt(text, texts);
            status.textContent = '已自动采用，可直接修改每一镜的台词。';
          }
          return;
        }
      } catch (error) {
        if (current()) status.textContent = job ? '暂时查不到进度，可以点「查看改写结果」继续查询。' : error.message;
      } finally {
        if (revision === requestRevision) {
          pending = false;
          if (!job) baseline = null;
          refresh();
        }
      }
    };

    pick.onclick = pickTemplate;
    return {refresh,snapshot,applyCut,isPending:()=>pending};
  }
};
})();
