(() => {
  'use strict';
  const STYLES = Object.freeze({
    natural: '自然聊天', bright: '轻快推荐', steady: '稳重介绍',
    happy: '开心带笑', excited: '兴奋惊喜', curious: '好奇带逛',
    warm: '温暖真诚', relaxed: '松弛慢聊'
  });
  const MAX_LINES = 20;
  function split(value) {
    const text = String(value || '').trim();
    const rows = [];
    let start = 0;
    // Keep the original punctuation and whitespace for text-to-audio binding.
    const breaks = /(?:[。！？!?；;…]+|\.(?=\s|$))["'”’」』）)]*\s*|\n+/gu;
    for (const mark of text.matchAll(breaks)) {
      const end = mark.index + mark[0].length;
      if (text.slice(start, end).trim()) {
        rows.push(text.slice(start, end));
        start = end;
      }
    }
    if (start < text.length) rows.push(text.slice(start));
    return rows;
  }

  function create(container, {onChange = () => {}} = {}) {
    const doc = container.ownerDocument;
    const label = doc.createElement('label');
    label.className = 'voice-performance-switch';
    const check = doc.createElement('input');
    check.type = 'checkbox';
    label.append(check, doc.createTextNode('逐句选语气'));
    const hints = doc.createElement('small');
    hints.className = 'hint';
    const list = doc.createElement('div');
    list.className = 'voice-performance-list';
    container.classList.add('voice-performance');
    container.append(label, hints, list);
    let rows = [], text = '', defaultStyle = 'natural', available = true, locked = false;
    let enabled = false;
    function validationMessage() {
      if (!enabled || !available) return '';
      if (!rows.length) return '先写要说的话，句号、问号或换行都可以分句。';
      if (rows.length > MAX_LINES) return '当前共 ' + rows.length + ' 句，逐句配音最多 ' + MAX_LINES + ' 句。请合并短句，或关闭逐句设置后按整段朗读。';
      return '';
    }
    function render() {
      container.hidden = !available;
      check.checked = enabled;
      check.disabled = locked || !available;
      list.replaceChildren();
      list.hidden = !enabled;
      hints.textContent = enabled ? validationMessage() || '同一个人朗读，给每句挑一种说话方式。' : '默认整段沿用所选说话方式。';
      if (!enabled || !available || rows.length > MAX_LINES) return;
      rows.forEach((row, index) => {
        const item = doc.createElement('label');
        item.className = 'voice-performance-row';
        const words = doc.createElement('span');
        words.textContent = row.text.trim();
        const choice = doc.createElement('select');
        choice.setAttribute('aria-label', '第 ' + (index + 1) + ' 句语气');
        for (const [key, name] of Object.entries(STYLES)) choice.add(new Option(name, key));
        choice.value = row.style;
        choice.disabled = locked;
        choice.onchange = () => { row.style = choice.value; onChange(); };
        item.append(words, choice);
        list.append(item);
      });
    }
    check.onchange = () => { enabled = check.checked; render(); onChange(); };
    function sync(value, style, savedRows, savedEnabled) {
      const nextText = String(value || '').trim();
      const nextStyle = Object.hasOwn(STYLES, style) ? style : 'natural';
      if (nextText === text && nextStyle === defaultStyle && savedRows === undefined && savedEnabled === undefined) return;
      const byText = new Map();
      for (const row of Array.isArray(savedRows) ? savedRows : rows) {
        if (!row || typeof row.text !== 'string' || !Object.hasOwn(STYLES, row.style)) continue;
        const key = row.text.trim();
        if (!byText.has(key)) byText.set(key, []);
        byText.get(key).push(row.style);
      }
      rows = split(nextText).map(sentence => {
        let tone = byText.get(sentence.trim())?.shift();
        if (tone === defaultStyle && savedRows === undefined) tone = nextStyle;
        return {text: sentence, style: tone || nextStyle};
      });
      text = nextText; defaultStyle = nextStyle;
      if (typeof savedEnabled === 'boolean') enabled = savedEnabled;
      render();
    }
    render();
    return {
      sync, validationMessage,
      isEnabled: () => enabled && available,
      getLines: () => enabled && available ? rows.map(row => ({...row})) : [],
      getState: () => ({enabled, rows: rows.map(row => ({...row}))}),
      setAvailable(value) { if (available !== !!value) { available = !!value; render(); } },
      setLocked(value) { if (locked !== !!value) { locked = !!value; render(); } }
    };
  }
  window.FangxinVoicePerformance = {STYLES, MAX_LINES, split, create};
})();
