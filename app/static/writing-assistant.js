(() => {
  const find = id => document.getElementById(id);
  const dialog = find('writingAssistant');
  const mainPrompt = find('prompt');
  const secondsInput = find('writingDuration');
  const speechInput = find('writingSpeech');
  const status = find('writingStatus');
  const count = text => String(text).replace(/\s/g, '').length;
  let lastFocused = null;
  let previewValue = '';

  function seconds() {
    const value = Number(secondsInput.value);
    if (!Number.isInteger(value) || value < 4 || value > 15) throw Error('目标时长请输入 4～15 秒的整数。');
    return value;
  }

  function updateBudget() {
    const value = Number(secondsInput.value);
    const chars = count(speechInput.value);
    const valid = Number.isInteger(value) && value >= 4 && value <= 15;
    find('writingBudget').textContent = valid ? `按约 4 字/秒，台词建议不超过 ${value * 4} 字。` : '请输入 4～15 秒的整数。';
    find('writingCount').textContent = `${chars} 字${valid && chars > value * 4 ? ` · 超过 ${value} 秒建议长度，可先让 AI 缩短` : ''}`;
  }

  function invalidatePreview() {
    previewValue = '';
    find('writingPreviewField').hidden = true;
    updateBudget();
  }

  function compose() {
    if (!speechInput.value.trim()) throw Error('请先把 AI 写好的口播台词粘贴进来。');
    const text = speechInput.value;
    const labels = text.match(/(?:^|\n)\s*(?:主题|受众|目标时长|重点或行动目标)[：:]/g) || [];
    if (labels.length >= 2 && /请帮我.*(?:写|润色|压缩).*口播/.test(text)) {
      throw Error('你粘贴的是给 AI 的创作要求。请先在聊天中写出文案，再只粘贴人物直接说的话。');
    }
    seconds();
    const direction = find('writingDirection').value.trim();
    return `口播台词：\n${speechInput.value.trim()}${direction ? '\n\n表达要求：\n' + direction : ''}`;
  }

  function preview() {
    previewValue = compose();
    find('writingPreview').value = previewValue;
    find('writingPreviewField').hidden = false;
    status.textContent = '请检查下方完整提示词，确认后再填入口播框。';
  }

  find('openWritingAssistant').onclick = () => {
    lastFocused = document.activeElement;
    secondsInput.value = find('duration').value;
    find('writingSource').value = mainPrompt.value;
    invalidatePreview();
    dialog.showModal();
    find('writingTopic').focus();
  };
  find('closeWritingAssistant').onclick = () => dialog.close();
  dialog.addEventListener('close', () => lastFocused?.focus());
  speechInput.addEventListener('input', invalidatePreview);
  find('writingDirection').addEventListener('input', invalidatePreview);
  secondsInput.addEventListener('input', invalidatePreview);

  // These controls have no name attributes: assistant drafts are never submitted with video jobs.
  find('copyWritingBrief').onclick = async () => {
    try {
      const duration = seconds();
      const task = find('writingTask').value;
      const topic = find('writingTopic').value.trim();
      const source = find('writingSource').value.trim();
      if (task === '新写一段口播' && !topic) throw Error('请先填写这次想讲的主题。');
      if (task !== '新写一段口播' && !source) throw Error('润色或缩短时，请先填写现有文案。');
      const brief = [
        `请帮我${task}，用于照片人物的中文口播视频。`,
        `主题：${topic || '按现有文案的主题'}。`,
        window.merchantBrief ? window.merchantBrief() : '',
        `受众：${find('writingAudience').value.trim() || '普通观众'}。`,
        `语气：${find('writingTone').value}。`,
        `目标时长：${duration} 秒。台词按约 4 字/秒估算，不超过 ${duration * 4} 字，留出必要停顿；如果信息过多，优先保留一个重点。`,
        `重点或行动目标：${find('writingGoal').value.trim() || '把主题讲清楚，不强加购买引导'}。`,
        source && task !== '新写一段口播' ? `现有文案：\n${source}` : '',
        '保持口语自然、有具体信息，不编造事实、数字、效果或承诺；信息不足时说明，不擅自补全。',
        '不要改变参考照片中的人物、服装和背景。像面对到店顾客介绍实际商品或服务，语气与眉眼呼应，允许句间短暂微移目光后回到镜头，自发眨眼和轻微呼吸，不指定固定眨眼次数或循环点头，不加入大幅手势或镜头切换。',
        '请给出 1 个推荐版本，分为【口播台词】和【表达要求】，另列建议穿插的真实镜头。只使用资料里已核实的内容，不把商家描述改成未经证实的顾客体验。价格和优惠必须保留适用条件；时长不够就省略优惠，不截断条件。台词中不包含标题、镜头指令、括号旁白或解释。',
      ].filter(Boolean).join('\n');
      find('writingBrief').value = brief;
      find('writingBrief').hidden = false;
      try {
        await navigator.clipboard.writeText(brief);
        status.textContent = '已复制。粘贴到当前聊天让 AI 写，再把满意的台词和表达要求分别粘贴到下方。';
      } catch {
        find('writingBrief').focus(); find('writingBrief').select();
        status.textContent = '请手动复制已选中的创作要求，发送到当前聊天让 AI 写。';
      }
    } catch (error) { status.textContent = error.message; }
  };

  find('previewWritingResult').onclick = () => {
    try { preview(); } catch (error) { status.textContent = error.message; }
  };
  find('applyWritingResult').onclick = () => {
    try {
      const value = compose();
      if (previewValue !== value) { preview(); status.textContent = '已生成预览，请检查后再次点击确认填入。'; return; }
      const duration = find('duration');
      duration.value = String(seconds());
      duration.dispatchEvent(new Event('input', {bubbles: true}));
      mainPrompt.value = value;
      mainPrompt.dispatchEvent(new Event('input', {bubbles: true}));
      dialog.close();
      mainPrompt.focus();
    } catch (error) { status.textContent = error.message; }
  };
})();
