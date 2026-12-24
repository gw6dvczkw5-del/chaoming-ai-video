(() => {
  'use strict';
  const limit = 5;
  function node(tag, text = '', cls = '') {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  }
  function button(text, action, id) {
    const el = node('button', text);
    el.type = 'button';
    if (id) el.id = id;
    el.addEventListener('click', action);
    return el;
  }
  const nameOf = p => p.guide?.title || p.name;
  const questions = p => p.guide?.fields || [];
  const normalize = value => String(value).toLowerCase().replace(/\s/g, '');

  function open({presets, groups, inputs = {}, current, voice, customer, onStart, onClassic}) {
    if (document.getElementById('promoMultiPicker')) return;
    const dialog = node('dialog');
    dialog.id = 'promoMultiPicker';
    dialog.setAttribute('aria-label', '一套素材做多条');
    const header = node('div', '', 'pm-top');
    const heading = node('div');
    heading.append(node('h2', '一套素材做多条'),
      node('p', '先保存当前作品。每个模板用同一批实拍重新选镜、配乐，另存为新作品。'));
    const classic = button('只换标题和配乐', () => {
      dialog.close();
      onClassic();
    }, 'promoMultiClassic');
    classic.hidden = typeof onClassic !== 'function';
    const close = button('×', () => dialog.close(), 'promoMultiClose');
    close.setAttribute('aria-label', '关闭');
    header.append(heading, classic, close);

    const body = node('div', '', 'pm-body');
    const left = node('div', '', 'pm-library');
    const right = node('div', '', 'pm-review');
    const filters = node('div', '', 'pm-filters');
    filters.setAttribute('role','group');
    filters.setAttribute('aria-label','按宣传目的筛选');
    const search = node('input');
    search.type = 'search';
    search.id = 'promoMultiSearch';
    search.setAttribute('aria-label','搜索模板');
    search.placeholder = '搜索模板，例如 招牌菜、聚餐、老板';
    search.autocomplete = 'off';
    const list = node('div', '', 'pm-list');
    list.setAttribute('role','group');
    list.setAttribute('aria-label','选择模板，最多五个');
    const noMatch = node('div', '', 'pm-nomatch');
    noMatch.append(node('p','没有找到匹配的模板。'), button('查看全部', () => {
      search.value = '';
      filter('all');
      search.focus();
    }));
    list.append(noMatch);
    left.append(filters, search, list);

    const summary = node('div', '', 'pm-summary');
    const count = node('strong');
    count.setAttribute('role', 'status');
    summary.append(count, node('small','补充资料可选填'));
    const rows = node('div');
    rows.id = 'promoMultiSelected';
    const empty = node('div', '', 'pm-empty');
    empty.append(node('strong','先勾选想做的模板'),node('p','例如选「介绍招牌菜」，在这里填菜名和特色，没拍菜也能用店内实拍。'));
    rows.append(empty);
    right.append(summary, rows);
    body.append(left, right);

    const footer = node('div', '', 'pm-bottom');
    const tips = node('div');
    const cost = node('p');
    const error = node('p');
    error.id = 'promoMultiError';
    error.setAttribute('role','alert');
    tips.append(error,cost);
    const start = button('开始制作', () => {
      if (start.disabled || !selected.size) return;
      start.disabled = true;
      const choices = Array.from(selected, ([id, row]) => {
        const fields = {};
        for (const input of row.querySelectorAll('textarea')) {
          const value = input.value.trim();
          if (value) fields[input.dataset.fieldKey] = value;
        }
        return {id,fields};
      });
      dialog.close();
      onStart(choices);
    }, 'promoMultiStart');
    footer.append(tips, start);
    dialog.append(header, body, footer);

    // Keep edits local even when a card is unchecked and reselected.
    const selected = new Map();
    const drafts = new Map();
    const cards = [];
    function makeRow(preset) {
      const row = node('section', '', 'pm-row');
      row.dataset.multiRow = preset.id;
      const top = node('div', '', 'pm-row-top');
      const remove = button('移除', () => {
        const focusTarget = row.nextElementSibling || row.previousElementSibling;
        toggle(preset,false);
        const remaining = focusTarget?.querySelector('button');
        (remaining || search).focus();
      });
      remove.setAttribute('aria-label','移除'+nameOf(preset));
      top.append(node('b','', 'pm-index'),node('strong',nameOf(preset)),remove);
      row.append(top);
      for (const item of questions(preset)) {
        const label = node('label',item.label);
        const input = node('textarea');
        input.rows = 2;
        input.maxLength = 160;
        input.dataset.fieldKey = item.key;
        input.placeholder = item.placeholder || '选填';
        input.autocomplete = 'off';
        input.value = inputs?.[preset.id]?.[item.key] || '';
        label.append(input);
        row.append(label);
      }
      if (preset.musicOnly) row.append(node('small', '这条只用音乐，不生成旁白。'));
      if (questions(preset).some(item=>/价|优惠|费用|金额|预算/.test(item.label))) {
        row.append(node('small', '只填已确认的价格和使用条件，未确定可留空。'));
      }
      return row;
    }
    function sync() {
      const n = selected.size;
      const full = n >= limit;
      let index = 0;
      for (const row of selected.values()) row.querySelector('.pm-index').textContent = ++index;
      let voiced = 0;
      for (const {preset, check, card} of cards) {
        check.checked = selected.has(preset.id);
        if (check.checked && !preset.musicOnly) voiced++;
        check.disabled = full && !check.checked;
        card.classList.toggle('pm-active',check.checked);
        card.classList.toggle('pm-limit',check.disabled);
      }
      empty.hidden = n > 0;
      count.textContent = '已选 '+n+' / '+limit;
      error.textContent = full ? '已选满 5 条。移除一条后可换选。' : '';
      start.textContent = n ? '开始制作 '+n+' 条' : '开始制作';
      start.disabled = !n;
      const narration = voiced ? voiced+' 条将分别使用「'+(voice || '当前音色')+'」配音。' : '';
      const billing = customer ? '逐条显示用量，按提示确认。' : 'AI 选镜和配音按实际使用量计算。';
      cost.textContent = narration+(n && !voiced && !customer ? 'AI 选镜会使用额度。' : billing)+'制作期间请保留本页。';
    }
    function toggle(preset, value) {
      if (value && selected.size < limit && !selected.has(preset.id)) {
        if (!drafts.has(preset.id)) drafts.set(preset.id,makeRow(preset));
        const row = drafts.get(preset.id);
        selected.set(preset.id,row);
        rows.append(row);
      } else if (!value) {
        selected.get(preset.id)?.remove();
        selected.delete(preset.id);
      }
      sync();
      if (value && selected.has(preset.id)) rows.scrollTop = selected.get(preset.id).offsetTop - 4;
    }

    let group = 'all';
    function filter(id) {
      group = id;
      for (const tab of filters.children) tab.setAttribute('aria-pressed',String(tab.dataset.multiGroup === id));
      const query = normalize(search.value);
      let total = 0;
      for (const {preset, card, keywords} of cards) {
        card.hidden = (id !== 'all' && preset.group !== id) || !keywords.includes(query);
        if (!card.hidden) total++;
      }
      noMatch.hidden = total > 0;
      list.scrollTop = 0;
    }
    for (const [id,text] of Object.entries({all:'全部',...groups})) {
      const tab = button(text,()=>filter(id));
      tab.dataset.multiGroup = id;
      filters.append(tab);
    }
    search.addEventListener('input',()=>filter(group));
    const priority = preset => preset.id === current ? 2 : preset.series ? 1 : 0;
    const ordered = [...presets].sort((a,b)=>priority(b)-priority(a));
    for (const preset of ordered) {
      const card = node('label','','pm-card');
      const check = node('input');
      check.type = 'checkbox';
      check.dataset.multiTemplate = preset.id;
      check.setAttribute('aria-label',nameOf(preset));
      check.addEventListener('change',()=>toggle(preset,check.checked));
      const caption = node('span');
      const name = node('strong',nameOf(preset));
      if (preset.id === current) name.append(node('span','当前','pm-badge'));
      const labels = questions(preset).map(item=>item.label);
      caption.append(name,node('small',preset.musicOnly ? '配乐版 · 无旁白' : labels.join(' · ') || preset.guide?.how));
      card.append(check,caption);
      list.append(card);
      const keywords = normalize([nameOf(preset),preset.name,preset.originalName,preset.guide?.how,...labels].join('|'));
      cards.push({preset,check,card,keywords});
    }
    filter(group);
    sync();
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    document.body.append(dialog);
    dialog.showModal();
    if (matchMedia('(min-width:760px)').matches) search.focus();
  }
  window.PromoMultiPicker = {open};
})();
