(() => {
  'use strict';
  const endpoint = '/api/creator/reference-guide';
  const el = name => document.getElementById('shopReference' + name);
  const node = (tag, text) => Object.assign(document.createElement(tag), {textContent:text});
  const assetName = asset => window.PromoDeviceVideo.storedName(asset.name, asset.ext);

  function mount({request, snapshot, openEditor, isReference, loaded, changed, showUpload}) {
    const link = el('Link'), file = el('File'), ai = el('AI');
    let shopId = '', guide = null, task = '', epoch = 0, controller, choices = new Map();
    let rows = [], mediaOrder = [];
    let arrival = null, retryAnalysis = false;
    let autoPending = false;
    const drafts = new Map();
    const confirmedLines = new Map();
    const hasFootagePlan = () => Array.isArray(guide?.footage_plan?.rows);
    const needsReview = row => !row.asset && (row.unavailable || (!row.manual && row.plan?.needs_review));
    const isRequired = row => !row.asset && !needsReview(row) && (!row.plan || (!row.manual && row.plan.status === 'missing'));
    const clipLabel = (start, duration) => Number(Number(start).toFixed(2)) + '–' + Number((Number(start) + Number(duration)).toFixed(2)) + ' 秒';

    function edits() {
      return drafts.get(guide?.id);
    }

    function message(text = '') {
      el('Status').textContent = text;
    }
    // Older guides kept the shot list only. A local preview must never replace
    // a guide, trigger analysis, or become a library asset in the final edit.
    let localUrl = '', probe;
    function clearLocal() {
      if (probe) {
        URL.revokeObjectURL(probe.src);
        probe.onloadedmetadata = probe.onerror = null;
        probe = null;
      }
      if (localUrl) URL.revokeObjectURL(localUrl);
      localUrl = '';
      el('LocalStatus').textContent = '';
      el('Local').hidden = el('LocalRemove').hidden = true;
    }
    el('LocalRemove').onclick = () => { clearLocal(); redraw(); };
    el('LocalFile').onchange = event => {
      const videoFile = event.target.files[0];
      event.target.value = '';
      if (!videoFile || !guide || guide.source_media_url || localUrl) return;
      clearLocal();
      const expected = Number(guide.reference_duration);
      const last = Math.max(...guide.items.map(item => Number(item.end)));
      const check = probe = document.createElement('video');
      check.preload = 'metadata';
      el('Local').hidden = false;
      el('LocalStatus').textContent = '正在核对原片时长…';
      function reject(reason) {
        if (probe !== check) return;
        clearLocal();
        el('Local').hidden = false;
        el('LocalStatus').textContent = reason;
        if (isReference()) el('Local').scrollIntoView({block:'nearest'});
      }
      check.onerror = () => reject('本机无法播放该文件，请补选可播放的原片。');
      check.onloadedmetadata = () => {
        if (probe !== check) return;
        if (!Number.isFinite(check.duration) || check.duration + .1 < last ||
            (expected > 0 && Math.abs(check.duration - expected) > .5)) {
          reject('时长与这份清单不符。请补选原来的参考视频' + (expected > 0 ? '（约 ' + Number(expected.toFixed(1)) + ' 秒）' : '') + '。');
          return;
        }
        localUrl = check.src;
        probe = null;
        el('LocalStatus').textContent = '本页对比用「' + videoFile.name + '」，请确认是原片。刷新后需重新选择。';
        el('LocalRemove').hidden = false;
        redraw();
      };
      check.src = URL.createObjectURL(videoFile);
    };
    function setGuide(value) {
      if (value?.id !== guide?.id || value?.source_media_url) clearLocal();
      if (value?.id !== guide?.id) confirmedLines.clear();
      el('Seconds').value=value?.target_seconds||'';
      guide = value && Array.isArray(value.items) && value.items.length ? value : null;
      let source = document.getElementById('shopReferenceSavedSource');
      if (!source) {
        source = document.createElement('details'); source.id = 'shopReferenceSavedSource';
        source.style.cssText = 'margin:12px 0;padding:14px;border:1px solid #9bbbab;border-radius:12px;background:white';
        el('Guide').prepend(source);
      }
      source.replaceChildren();
      source.hidden = !guide;
      // Keep the playable original prominent. Older lists only retain notes.
      if (guide && !guide.source_media_url && !guide.source_url)
        el('Mode').before(source);
      else el('Guide').prepend(source);
      source.append(node('summary', guide?.source_media_url ? '已保存参考原片 · 点击播放' : '参考来源 · 旧清单仅保留拆解'));
      if (guide?.source_url && /^https?:\/\//.test(guide.source_url)) {
        const original = node('a', '打开原始链接 ↗'); original.href = guide.source_url;
        original.target = '_blank'; original.rel = 'noopener noreferrer'; source.append(original);
        if (!link.value.trim()) link.value = guide.source_url;
      }
      if (guide?.source_media_url) {
        const video = document.createElement('video'); video.controls = true; video.preload = 'none';
        video.src = guide.source_media_url; video.setAttribute('aria-label', '已保存的参考原片');
        video.style.cssText = 'display:block;width:100%;max-height:420px;object-fit:contain;background:#10271e;margin-top:12px';
        source.append(video);
        const download = node('a', '下载已保存的参考原片'); download.href = guide.source_download_url;
        download.download = guide.source_file || '参考原片.mp4'; source.append(download);
      } else if (guide) source.append(node('p', '这份历史清单未保存原片。可以按文字拆解继续制作，也可补选本机原片进行对比。'));
      choices = new Map();
      el('Missing').checked = false;
      if (guide) {
        try {
          choices = new Map(JSON.parse(localStorage.getItem('maker-reference-picks:' + shopId + ':' + guide.id) || '[]'));
        } catch { /* Defaults remain available if storage is disabled. */ }
      }
      el('SourceLabel').textContent = guide ? '更换参考视频' : '添加参考视频';
      el('Source').open = !guide;
      const plan = guide?.footage_plan;
      const local = [plan?.analysis_mode, plan?.review_mode].includes('local_visual');
      el('FootageStatus').textContent = plan?.info?.length > 56
        ? (local ? '本次使用本地识别，建议核对选镜。' : '选镜完成，详情见下方「分析依据与旁白说明」。')
        : plan?.info || '';
      el('NarrationStatus').textContent = edits()?.size ? '有未保存的旁白修改' : '';
      redraw();
    }
    function choose(shot, value) {
      confirmedLines.delete(shot);
      if (value === 'auto') choices.delete(shot);
      else {
        choices.set(shot, value);
      }
      try {
        localStorage.setItem('maker-reference-picks:' + shopId + ':' + guide.id, JSON.stringify([...choices]));
      } catch { /* Choices apply to the current page in private browsing. */ }
      redraw();
    }
    function editPlan() {
      if (hasFootagePlan()) {
        return rows.filter(row => row.asset).map(({item, asset, plan, verified, sourceStart, duration}) => {
          const confirmation = confirmedLines.get(item.shot);
          const line = (edits()?.get(item.shot)?.text ?? item.narration ?? '').trim();
          return {shot:item.shot, libraryId:asset.id, reviewed:true, verified,
            sourceDuration:Number(asset.duration), sourceStart, duration,
            visual:verified ? String(plan.visual || '') : '',
            narration:verified || (confirmation?.asset === asset.id && confirmation.text === line) ? line : ''};
        });
      }
      return rows.filter(row => row.asset).map(({item, asset}) => ({
        shot:item.shot, libraryId:asset.id, substitute:asset.category !== item.category
      }));
    }
    function updateControls() {
      const {locked} = snapshot(), blocked = locked || !!task || !shopId;
      for (const id of ['Analyze','AI','Link','File','Retry','Seconds']) el(id).disabled = blocked;
      el('AutoFootage').disabled = blocked || !guide;
      el('Footage').disabled = blocked || !guide || !mediaOrder.length;
      const local = guide?.footage_plan?.analysis_mode === 'local_visual' || guide?.footage_plan?.review_mode === 'local_visual';
      el('Footage').textContent = task === 'footage' ? '正在看实拍、选片段…' : local && !window.CustomerStudio ? '用 AI 再核对实拍' : '按实拍智能选镜';
      el('Analyze').textContent = task === 'analyze' ? '正在拆解…' :
        retryAnalysis ? '重试生成拍摄清单' : '生成拍摄清单';
      const planSize = guide ? editPlan().length : 0;
      el('Use').disabled = blocked || !planSize || !!guide?.footage_plan_stale;
      el('Add').disabled = locked || !shopId;
      el('SaveNarration').hidden = !edits()?.size;
      el('SaveNarration').disabled = blocked;
      el('Rows').querySelectorAll('select,textarea,input').forEach(input => {input.disabled = blocked;});
      el('Guide').setAttribute('aria-busy', String(!!task));
      const state = summary();
      changed(state);
      window.PromoUpgrade?.reference(state);
      if (arrival && !blocked) {
        const incoming = arrival;
        arrival = null;
        if (incoming.link || incoming.file || !guide) el('Source').open = true;
        ai.checked = incoming.understand;
        link.value = incoming.link || '';
        if (incoming.file) {
          const transfer = new DataTransfer();
          transfer.items.add(incoming.file);
          file.files = transfer.files;
        } else file.value = '';
        el('Source').scrollIntoView({block:'center'});
        if (el('Source').open) link.focus({preventScroll:true});
        if (incoming.submit) analyze();
      }
      if (autoPending && !blocked && guide && mediaOrder.length && isReference()) {
        autoPending = false;
        queueMicrotask(analyzeFootage);
      }
    }
    function redraw() {
      const state = snapshot();
      el('Rows').querySelectorAll('video').forEach(v => v.pause());
      if (!guide || state.shop?.id !== shopId) {
        rows = []; mediaOrder = [];
        el('Guide').hidden = true;
        el('Rows').replaceChildren();
        updateControls();
        return;
      }
      const preferred = new Set(state.attached.map(c => c.libraryId));
      mediaOrder = [...state.items].filter(asset => asset.merchant_id === shopId)
        .sort((a,b) => Number(preferred.has(b.id)) - Number(preferred.has(a.id)));
      const reviewed = hasFootagePlan();
      rows = reviewed
        ? window.ReferenceGuideMatches.fromFootage(guide.items, mediaOrder, choices, guide.footage_plan.rows, guide.footage_plan.play_order)
        : window.ReferenceGuideMatches.suggest(guide.items, mediaOrder, choices);
      const count = rows.filter(row => row.asset).length;
      const required = rows.filter(isRequired).length;
      const unconfirmed = rows.filter(needsReview).length;
      el('Guide').hidden = false;
      el('Count').textContent = '拍摄清单 · ' + rows.length + ' 镜' +
        (guide.shot_count > rows.length ? '（原片共 ' + guide.shot_count + ' 镜）' : '');
      el('MatchCount').textContent = reviewed
        ? '可用 ' + count + ' 镜 · 待补拍 ' + required + ' 镜' + (unconfirmed ? ' · 待核对 ' + unconfirmed + ' 镜' : '') +
          ' · 可略过 ' + (rows.length-count-required-unconfirmed) + ' 镜'
        : '已找到 ' + count + ' 镜素材 · ' + required + ' 镜待补拍';
      el('Mode').textContent = guide.info || (guide.analysis_mode === 'ai' ? '按参考画面和门店资料拟定。' : '按参考片的节奏和门店资料拟定。');
      if (Array.isArray(guide.notes) && guide.notes.length) el('Mode').textContent += ' ' + guide.notes.join(' ');
      if (guide.footage_plan?.info?.length > 56) el('Mode').textContent += ' ' + guide.footage_plan.info;
      el('NarrationBasis').textContent = ['现场只拍画面。下面的旁白可以修改，选好镜头后由 AI 配音。', guide.narration_basis].filter(Boolean).join(' ');
      const filterAvailable = required > 0 && required < rows.length;
      el('Filter').hidden = !filterAvailable;
      if (!filterAvailable) el('Missing').checked = false;
      const visibleRows = el('Missing').checked ? rows.filter(isRequired) : rows;
      const entries = visibleRows.map(row => {
        const {item,asset,manual,plan:result,verified}=row;
        const li = document.createElement('li'), details = document.createElement('div');
        li.value = row.playIndex ?? Number(item.shot); li.dataset.matched = String(!!asset);
        li.dataset.referenceShot = String(item.shot);
        li.dataset.group = asset ? 'used' : isRequired(row) ? 'missing' : needsReview(row) ? 'review' : 'skip';
        const duration = node('small', reviewed && asset
          ? row.shotLabel + ' · 取原片 ' + clipLabel(row.sourceStart, row.duration) : '建议拍 ' + item.seconds + ' 秒');
        const actual=verified ? String(result.visual||'').trim() : '';
        details.append(node('strong', actual || (asset ? assetName(asset) : item.title)));
        if (!window.PromoUpgrade) details.append(duration);
        if (asset) details.append(node('p','参考镜头 · '+item.title));
        else if (!window.PromoUpgrade) details.append(node('p', item.instruction));
        if (reviewed && ((!window.PromoUpgrade && !manual && !asset) || verified) && result?.reason)
          details.append(node('p', result.reason));
        if (!window.PromoUpgrade && (item.visual || item.role)) {
          const reference = document.createElement('details');
          reference.append(node('summary', '看参考片这一镜 · ' + Number(item.start.toFixed(1)) + '–' + Number(item.end.toFixed(1)) + ' 秒'));
          if (item.visual) reference.append(node('p', item.visual));
          if (item.role) reference.append(node('p', item.role));
          details.append(reference);
        }
        const narration = document.createElement('label'), text = document.createElement('textarea');
        narration.className = 'guide-narration';
        narration.textContent = '后期旁白';
        const labelShot = row.shotLabel || '第 ' + item.shot + ' 镜';
        text.setAttribute('aria-label', labelShot + '后期旁白');
        text.rows = 2; text.maxLength = 500; text.placeholder = '可写一句旁白，也可以留空';
        const saved = item.narration || '';
        text.value = edits()?.get(item.shot)?.text ?? saved;
        text.oninput = () => {
          const pending = edits() || new Map();
          if (text.value === saved) pending.delete(item.shot);
          else pending.set(item.shot, {shot:item.shot, from:pending.get(item.shot)?.from ?? saved, text:text.value});
          if (pending.size) drafts.set(guide.id, pending); else drafts.delete(guide.id);
          el('NarrationStatus').textContent = pending.size ? '有未保存的旁白修改' : '';
          el('SaveNarration').hidden = !pending.size;
        };
        narration.append(text);
        if (reviewed && asset && !verified) {
          const confirm = document.createElement('label'), check = document.createElement('input');
          check.type = 'checkbox';
          check.checked = confirmedLines.get(item.shot)?.asset === asset.id && confirmedLines.get(item.shot)?.text === text.value.trim();
          check.onchange = () => {
            if (check.checked) confirmedLines.set(item.shot, {asset:asset.id, text:text.value.trim()});
            else confirmedLines.delete(item.shot);
          };
          text.addEventListener('input', () => {check.checked = false; confirmedLines.delete(item.shot);});
          confirm.className = 'shop-reference-ai'; confirm.append(check, '换片后采用这句旁白');
          details.append(narration, confirm);
        } else details.append(narration);
        const picker = document.createElement('div');
        const label = verified ? (result.status === 'adapt' ? '替代画面 · 已按实拍调整旁白' : '实拍匹配')
          : asset ? (reviewed ? '手动换片 · 请核对旁白' : manual ? '已指定' : '同类素材 · 请核对')
          : row.unavailable ? '原片不可用，请重新选片'
          : isRequired(row) ? '待补拍' : needsReview(row) ? '待核对' : '本版略过';
        const status = node('span', label);
        const select = document.createElement('select');
        select.setAttribute('aria-label', labelShot + '使用的门店素材');
        select.add(new Option(asset && !manual ? '推荐 · ' + assetName(asset) : reviewed ? '使用智能选镜结果' : '按素材类别匹配', 'auto'));
        select.add(new Option(reviewed ? '本版略过此镜' : '留待补拍', ''));
        for (const a of mediaOrder) select.add(new Option(assetName(a), a.id));
        select.value = manual ? (asset?.id || '') : 'auto';
        select.onchange = () => choose(Number(item.shot), select.value);
        picker.append(status,select); li.append(details,picker);
        window.PromoUpgrade?.row(li,row,guide.source_media_url || localUrl);
        return li;
      });
      el('Rows').replaceChildren(...entries);
      const plan = editPlan(), alternatives = plan.filter(p => p.substitute).length;
      window.PromoUpgrade?.rows(guide.id,rows,guide.source_media_url || localUrl);
      el('Next').textContent = guide.footage_plan_stale ? '本店资料或素材已有变化，请重新按实拍选镜。'
        : reviewed && plan.length
        ? '将按播放顺序带入 ' + plan.length + ' 段实拍和逐镜旁白。'
        : plan.length
        ? '先按清单使用 ' + plan.length + ' 段实拍。' + (alternatives ? '其中 ' + alternatives + ' 段为替代素材，进剪辑后请核对画面。' : '其余镜头可以稍后补拍。')
        : mediaOrder.length ? '可为镜头指定素材；每镜可以独立截取，同一素材可用于多个镜头。' : '拍好任意一镜即可上传，回到这里继续做。';
      updateControls();
    }
    async function load() {
      if (!shopId) return;
      controller?.abort();
      controller = new AbortController();
      const ticket = ++epoch;
      task = 'load'; el('Retry').hidden = true; message('正在读取本店清单…'); updateControls();
      try {
        const result = await request(endpoint + '?shop_id=' + encodeURIComponent(shopId), {signal:controller.signal});
        if (ticket === epoch) {setGuide(result.guide); loaded(guide); message();}
      } catch (error) {
        if (ticket === epoch) {message(error.message); el('Retry').hidden = false;}
      } finally { if (ticket === epoch) {task = ''; updateControls();} }
    }
    function changeShop(id) {
      if (shopId === id) return;
      epoch++; controller?.abort(); shopId = id; task = ''; arrival = null; retryAnalysis = false; autoPending = false;
      el('AutoFootage').checked = false;
      try {el('AutoFootage').checked = localStorage.getItem('maker-footage-auto:' + id) === '1';} catch { /* Default to manual. */ }
      el('NarrationStatus').textContent = '';
      link.value = file.value = ''; ai.checked = true; el('Retry').hidden = true;
      setGuide(null); message();
      if (id) load();
    }
    async function analyze() {
      if (!shopId || task || snapshot().locked) return;
      const input = file.files[0], address = link.value.trim();
      if (!input && !address) {message('请粘贴参考视频链接或选择视频文件。');link.focus();return;}
      if (input?.size > 300 * 1024 * 1024) {message('参考视频最大为 300 MB，请选择较短的视频。');return;}
      if (edits()?.size && !await saveNarration()) return;
      const ticket = ++epoch, data = new FormData();
      controller?.abort(); controller = new AbortController();
      data.set('shop_id', shopId); data.set('understand', ai.checked ? '1' : '0');
      if (input) data.set('video', input); else data.set('link', address);
      task = 'analyze'; retryAnalysis = false; el('Retry').hidden = true; updateControls();
      message(ai.checked ? '正在识别参考画面并拟定本店拍摄清单…' : '正在分析剪辑节奏并安排拍摄顺序…');
      try {
        const result = await request(endpoint, {method:'POST', body:data, signal:controller.signal});
        if (ticket === epoch) {
          setGuide(result.guide); link.value = file.value = ''; el('NarrationStatus').textContent = ''; message('清单已保存到本店。');
          autoPending = ai.checked && !!mediaOrder.length && !hasFootagePlan();
        }
      } catch (error) {
        if (ticket === epoch) {
          retryAnalysis = true;
          message((error.message || '参考视频读取失败。') + (guide ? ' 下方仍是上次保存的拍摄清单。' : ''));
        }
      }
      finally {if (ticket === epoch) {task = ''; updateControls();}}
    }
    async function analyzeFootage(retryAi = false) {
      if (!isReference() || !guide || !mediaOrder.length || task || snapshot().locked) return;
      if (edits()?.size && !await saveNarration()) return;
      const ticket = ++epoch, id = guide.id;
      controller?.abort(); controller = new AbortController();
      task = 'footage'; updateControls();
      el('FootageStatus').textContent = '正在查看本店实拍，挑选符合参考节奏的片段…';
      try {
        const payload = {shop_id:shopId, guide_id:id};
        if(el('Seconds').value||guide.target_seconds)payload.target_seconds=Number(el('Seconds').value)||0;
        if (!window.CustomerStudio && retryAi === true && [guide.footage_plan?.analysis_mode, guide.footage_plan?.review_mode].includes('local_visual')) payload.retry_ai = true;
        const result = await request(endpoint + '/footage', {method:'POST', signal:controller.signal,
          headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
        if (ticket !== epoch) return;
        if (result.guide?.id !== id || !Array.isArray(result.guide.footage_plan?.rows)) throw Error('未取得本店的实拍方案，请重试。');
        setGuide(result.guide);
        if (!el('FootageStatus').textContent) el('FootageStatus').textContent = '已按实拍选镜，可逐镜调整后进入剪辑。';
        return true;
      } catch (error) {
        if (ticket === epoch) el('FootageStatus').textContent = error.message;
      } finally {if (ticket === epoch) {task = ''; updateControls();}}
    }
    el('Seconds').oninput=()=>{if(guide)guide.footage_plan_stale=true;updateControls();};
    el('Footage').onclick = () => analyzeFootage(true);
    el('AutoFootage').onchange = () => {
      try {localStorage.setItem('maker-footage-auto:' + shopId, el('AutoFootage').checked ? '1' : '0');} catch { /* Keep this session's choice. */ }
    };
    function footageChanged() {
      if (!guide) return;
      if (hasFootagePlan()) guide.footage_plan_stale = true;
      autoPending = isReference() && el('AutoFootage').checked;
      el('FootageStatus').textContent = autoPending ? '新实拍已入库，准备更新选镜。' : '新实拍已入库，点「按实拍智能选镜」可重新挑片。';
      updateControls();
    }
    link.addEventListener('input', event => {
      if (retryAnalysis) {retryAnalysis = false; message(); updateControls();}
      file.value = '';
      if (event.inputType === 'insertFromPaste' && /https?:\/\//i.test(link.value)) analyze();
    });
    file.onchange = () => {if (file.files.length) {link.value = ''; analyze();}};
    el('Analyze').onclick = analyze; el('Retry').onclick = load;
    el('Missing').onchange = redraw;
    async function saveNarration() {
      if (!guide || task || snapshot().locked) return false;
      const changes = edits();
      if (!changes?.size) return true;
      const ticket = ++epoch, id = guide.id;
      controller?.abort(); controller = new AbortController();
      task = 'save'; updateControls();
      el('NarrationStatus').textContent = '正在保存旁白…';
      try {
        const result = await request(endpoint + '/narration', {method:'POST', signal:controller.signal,
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({shop_id:shopId, guide_id:id, edits:[...changes.values()]})});
        if (ticket !== epoch) return false;
        if (result.guide?.id !== id) throw Error('清单已更换，请重新打开本店的拍摄清单。');
        guide = result.guide; drafts.delete(id); redraw();
        el('NarrationStatus').textContent = guide.footage_plan_stale
          ? '旁白已保存，请重新按实拍选镜，核对新稿时长。' : '旁白修改已保存';
        if (guide.footage_plan_stale) el('FootageStatus').textContent = el('NarrationStatus').textContent;
        return true;
      } catch (err) {
        if (ticket === epoch && err.status === 409) {
          try {
            const {guide:current} = await request(endpoint + '?shop_id=' + encodeURIComponent(shopId), {signal:controller.signal});
            if (ticket !== epoch) return false;
            if (current?.id === id) {
              const titles = [];
              for (const item of current.items) {
                const edit = changes.get(item.shot), latest = item.narration || '';
                if (!edit || latest === edit.from) continue;
                if (latest === edit.text) changes.delete(item.shot);
                else {edit.from = latest; titles.push(item.shot);}
              }
              guide = current;
              if (!changes.size) drafts.delete(id);
              redraw();
              if (titles.length) {
                el('NarrationStatus').textContent = '参考第 ' + titles.join('、') + ' 镜已在其他页面修改。已保留本页草稿，核对后可再次保存。';
                return false;
              }
            }
          } catch { /* Keep the local draft and original save error when reloading fails. */ }
        }
        if (ticket === epoch) el('NarrationStatus').textContent = err.message;
        return false;
      } finally {if (ticket === epoch) {task = ''; updateControls();}}
    }
    el('SaveNarration').onclick = saveNarration;
    el('Use').onclick = async () => {
      const id = guide?.id;
      if (!id || !await saveNarration() || id !== guide?.id || guide.footage_plan_stale) return;
      const assignments = editPlan();
      if (assignments.length) openEditor(guide, assignments);
    };
    el('Add').onclick = () => {
      showUpload();
      const next = rows.find(isRequired);
      const category = document.getElementById('shopFlowCategory');
      if (next && [...category.options].some(o => o.value === next.item.category)) category.value = next.item.category;
      document.querySelector('#shopFlowMedia .shop-flow-upload').scrollIntoView({block:'center'});
      const consent = document.getElementById('shopFlowConsent');
      (consent.checked ? document.getElementById('shopFlowFiles') : consent).focus({preventScroll:true});
    };
    function importSource(input) {arrival = input; updateControls();}
    function summary() {
      return {id:guide?.id, busy:!!task, task, reviewed:hasFootagePlan(), stale:!!guide?.footage_plan_stale,
        available:mediaOrder.length, used:guide?rows.filter(r=>r.asset).length:0, dirty:!!edits()?.size,
        missing:rows.filter(isRequired).length, review:rows.filter(needsReview).length};
    }
    async function continueGuide() {
      if (!isReference() || !guide || task || snapshot().locked || !mediaOrder.length) return;
      const current = guide.id;
      if (!hasFootagePlan() || guide.footage_plan_stale) {
        if(!el('Seconds').reportValidity() || !await analyzeFootage(true)) return;
      }
      if (guide?.id !== current || snapshot().locked || document.getElementById('shopFlowMedia').hidden ||
          document.getElementById('promoView').hidden) return;
      if (el('Use').disabled) {message('还没有选到可用实拍，请为镜头指定素材或补拍。');return;}
      el('Use').click();
    }
    return {changeShop, redraw, updateControls, importSource, footageChanged,summary,continueGuide};
  }
  window.ShopReferenceGuide = {mount};
})();
