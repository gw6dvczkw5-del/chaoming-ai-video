(() => {
  'use strict';
  function mount({read, use}) {
    const by = name => document.getElementById('customerGuide' + name);
    const panel = by('Panel'), link = by('Link'), file = by('File');
    const start = by('Start'), list = by('List'), apply = by('Use'), save = by('Save'), status = by('Status');
    let context = '', shop = '', guide = null, assets = [], rows = [], editing = false;
    let serial = 0, pending = false, retryAnalysis = false, overrides = new Map(), libraryKey = '';
    let saving = false, matching = false, rematch = false, currentOwner = '';
    const match = by('Match');
    by('Seconds').oninput=()=>{if(guide){delete guide.footage_plan;guide.footage_plan_stale=true;}draw();};
    const unsaved = new Map();
    const reviewed = new Map();
    const draftKey = () => context + '/' + guide?.id;
    const changes = () => unsaved.get(draftKey());
    function selected() {
      return rows.filter(row => row.asset);
    }
    function reviewKey(row) {
      if (!row.manual || !row.asset || row.verified || (!row.plan && !guide?.footage_plan_stale)) return '';
      const line = changes()?.get(row.item.shot)?.text ?? row.item.narration ?? '';
      return line ? row.asset.id + '/' + line : '';
    }
    function needsReview(row) {
      const key = reviewKey(row);
      return key && reviewed.get(row.item.shot) !== key;
    }
    function controls() {
      const locked = pending || saving || editing || matching;
      start.disabled = !shop || locked;
      start.textContent = pending ? '正在读取参考视频…' :
        retryAnalysis ? '重试生成拍摄清单' : '拆解并生成拍摄清单';
      file.disabled = link.disabled = by('Seconds').disabled = locked;
      match.hidden = !guide || !assets.length;
      match.disabled = locked;
      match.textContent = matching ? '正在查看实拍画面…' : guide?.footage_plan ? '查看选镜结果' : '按实拍智能选镜';
      const count = selected().length;
      apply.disabled = !guide || !count || selected().some(needsReview) || locked;
      save.hidden = !guide;
      save.disabled = !changes()?.size || locked;
      save.textContent = saving ? '正在保存…' : '保存旁白修改';
      list.querySelectorAll('select,textarea,[data-confirm-line]').forEach(field => {field.disabled = locked;});
      panel.setAttribute('aria-busy', String(pending || saving || matching));
    }
    function draw() {
      let source = by('SavedSource');
      if (!source) {
        source = document.createElement('details'); source.id = 'customerGuideSavedSource';
        source.style.cssText = 'margin:12px 0;padding:14px;border:1px solid #9bbbab;border-radius:12px;background:white';
        list.before(source);
      }
      source.replaceChildren(); source.hidden = !guide;
      const summary = document.createElement('summary');
      summary.textContent = guide?.source_media_url ? '已保存参考原片 · 点击播放' : '参考来源 · 旧清单仅保留拆解';
      source.append(summary);
      if (guide?.source_url && /^https?:\/\//.test(guide.source_url)) {
        const original = document.createElement('a'); original.textContent = '打开原始链接 ↗';
        original.href = guide.source_url; original.target = '_blank'; original.rel = 'noopener noreferrer'; source.append(original);
      }
      if (guide?.source_media_url) {
        const video = document.createElement('video'); video.src = guide.source_media_url;
        video.controls = true; video.preload = 'none'; video.setAttribute('aria-label', '已保存的参考原片');
        video.style.cssText = 'display:block;width:100%;max-height:420px;object-fit:contain;background:#10271e;margin-top:12px';
        source.append(video);
        const download = document.createElement('a'); download.textContent = '下载已保存的参考原片';
        download.href = guide.source_download_url; download.download = guide.source_file || '参考原片.mp4'; source.append(download);
      } else if (guide) {
        const note = document.createElement('p'); note.textContent = '这份历史清单未保存原片和链接，仍可按现有分镜继续制作。新参考会自动保存来源和原片。'; source.append(note);
      }
      const footage = guide?.footage_plan;
      rows = window.ReferenceGuideMatches.fromFootage(guide?.items || [], assets, overrides, footage?.rows || [], footage?.play_order);
      by('Mode').textContent = guide?.info || '';
      by('Basis').textContent = guide?.narration_basis || '';
      list.replaceChildren();
      for (const row of rows) {
        const {item, asset, manual, plan, sourceStart, duration, verified, shotLabel} = row;
        const li = document.createElement('li'), title = document.createElement('strong');
        const instruction = document.createElement('p'), pick = document.createElement('select');
        const label = document.createElement('label');
        li.value = footage && row.playIndex ? row.playIndex : Number(item.shot);
        li.dataset.referenceShot = String(item.shot);
        title.textContent = (footage ? shotLabel + ' · ' : '') + item.title;
        const timing = document.createElement('small');
        timing.textContent = '参考片 ' + Number(item.start.toFixed(1)) + '–' +
          Number(item.end.toFixed(1)) + ' 秒 · 建议连续拍 ' + item.seconds + ' 秒';
        instruction.textContent = item.instruction;
        const uncertain = plan?.status === 'missing' && plan.needs_review === true;
        li.dataset.match = asset ? (verified ? plan.status : 'manual') : uncertain ? 'review' : plan?.status || 'pending';
        label.textContent = asset ? (manual ? '手选实拍' : plan.status === 'adapt' ? '已用本店实拍替代' : '已匹配实拍') :
          (manual ? '本版略过' : uncertain ? '待核对实拍' : plan?.status === 'missing' ? '建议补拍' : plan?.status === 'skip' ? '本版可略过' : '可手选实拍');
        const labelShot = footage ? shotLabel : '第 ' + item.shot + ' 镜';
        pick.setAttribute('aria-label', labelShot + '使用的门店素材');
        pick.add(new Option('本版不使用素材', ''));
        for (const a of assets) {
          const option = new Option(a.name, a.id);

          pick.add(option);
        }
        pick.value = asset?.id || '';
        pick.onchange = () => {
          const shot = Number(item.shot);
          if (pick.value && pick.value === plan?.asset_id) overrides.delete(shot);
          else overrides.set(shot, pick.value);
          reviewed.delete(item.shot);
          draw();
        };
        label.append(pick);
        li.append(title, timing);
        if (item.visual) {
          const source = document.createElement('small');
          source.textContent = '参考画面 · ' + item.visual;
          li.append(source);
        }
        if (asset) {
          const evidence = document.createElement('p');
          evidence.className = 'customer-guide-evidence';
          evidence.textContent = asset.name + ' · 取 ' + Number(sourceStart.toFixed(2)) + '–' +
            Number((sourceStart + duration).toFixed(2)) + ' 秒' + (verified && plan.visual ? ' · ' + plan.visual : '');
          li.append(evidence);
        }
        if ((!manual && (plan?.reason || uncertain)) || (manual && asset && !verified)) {
          const detail = document.createElement('small');
          detail.textContent = manual && asset && !verified ? '已手动选片，请核对下方旁白。' :
            (plan.reason || '现有实拍里尚未辨认出这个画面，可查看原素材后手选。');
          li.append(detail);
        }
        const voiceLabel = document.createElement('label'), speech = document.createElement('textarea');
        voiceLabel.textContent = '后期 AI 旁白';
        speech.rows = 2; speech.maxLength = 500;
        speech.setAttribute('aria-label', labelShot + '后期旁白');
        speech.placeholder = '写下这一镜要说的话，留空可只播画面';
        const original = item.narration || '';
        speech.value = changes()?.get(item.shot)?.text ?? original;
        speech.oninput = () => {
          const key = draftKey(), edits = changes() || new Map();
          const value = speech.value.trim();
          if (value === original) edits.delete(item.shot);
          else edits.set(item.shot, {shot:item.shot, from:original, text:value});
          if (edits.size) unsaved.set(key, edits); else unsaved.delete(key);
          reviewed.set(item.shot, reviewKey(row));
          const confirm = li.querySelector('[data-confirm-line]');
          if (confirm) confirm.checked = true;
          status.textContent = edits.size ? '旁白已修改，可保存或带入剪辑。' : '';
          controls();
        };
        voiceLabel.append(speech);
        if (!footage || (!asset && plan?.status === 'missing' && !uncertain && !manual)) li.append(instruction);
        li.append(label, voiceLabel);
        if (reviewKey(row)) {
          const checkLabel = document.createElement('label'), check = document.createElement('input');
          checkLabel.className = 'inline-check';
          check.type = 'checkbox'; check.dataset.confirmLine = '';
          check.checked = !needsReview(row);
          check.onchange = () => {reviewed.set(item.shot, check.checked ? reviewKey(row) : ''); controls();};
          checkLabel.append(check, document.createTextNode('这句旁白符合我选的实拍'));
          li.append(checkLabel);
        }
        list.append(li);
      }
      const draft = selected();
      const unfilled = rows.filter(r => !r.asset && !r.manual && r.plan?.status === 'missing');
      const missing = unfilled.filter(r => !r.plan.needs_review);
      const uncertain = unfilled.filter(r => r.plan.needs_review);
      by('Summary').textContent = !guide ? '' : footage ?
        [footage.info, '本版采用 ' + draft.length + ' 镜。', missing.length ?
          '建议补拍第 ' + missing.map(r => r.item.shot).join('、') + ' 镜（参考片镜号）。' :
          (uncertain.length ? '' : '当前方案无需补拍。'),
         uncertain.length ? '待核对第 ' + uncertain.map(r => r.item.shot).join('、') + ' 镜（参考片镜号）。' : ''].filter(Boolean).join(' ') :
        assets.length ? '可按实拍智能选镜，也可以逐镜手选。' : '先照清单拍摄，上传后将按实拍选镜。';

      if (draft.some(needsReview)) by('Summary').textContent += ' 手动换片后，请修改相应旁白或勾选确认。';
      apply.hidden = !guide;
      controls();
    }
    function reset() {
      ++serial;
      guide = null; rows = []; overrides = new Map(); pending = false; saving = false; matching = false; rematch = false; retryAnalysis = false;
      reviewed.clear();
      file.value = link.value = ''; status.textContent = '';
    }
    async function load(id) {
      const ticket = ++serial;
      try {
        const data = await read('promo-library/reference-guide?merchant_id=' + encodeURIComponent(id));
        if (ticket !== serial) return;
        guide = data.guide; by('Seconds').value=guide?.target_seconds||''; draw();
        if (guide?.footage_plan_stale && assets.length) {rematch = true; maybeMatch();}
      } catch (err) {
        if (ticket === serial && !err.stale) status.textContent = err.message || '暂时无法读取已保存的清单。';
      }
    }
    function update(owner, merchant, entries, busy) {
      if (currentOwner !== owner) {unsaved.clear(); currentOwner = owner;}
      const key = owner && merchant ? owner + '/' + merchant.id : '';
      const changed = key !== context;
      if (changed) {reset(); context = key; shop = key ? merchant.id : ''; libraryKey = ''; }
      panel.hidden = !key;
      editing = busy;
      const next = entries.filter(a => a.merchant_id === shop && a.status !== 'removed' && Number(a.duration) >= .5);
      const signature = JSON.stringify([
        [merchant?.name,merchant?.industry,merchant?.facts,merchant?.address,merchant?.offer_conditions],
        next.map(a => [a.id, a.category, a.name, a.duration, a.updated]).sort((a,b) => a[0].localeCompare(b[0]))
      ]);
      if (changed || signature !== libraryKey) {
        if (!changed && guide) {
          if (guide.footage_plan) guide.footage_plan_stale = true;
          delete guide.footage_plan;
          reviewed.clear();
          rematch = !!next.length;
          status.textContent = next.length ? '门店资料或素材已变化，将重新核对选镜。' : '本店暂无可用于选镜的实拍。';
        }
        assets = next; libraryKey = signature; draw();
      } else {controls();}
      if (changed && key) load(shop);
      else maybeMatch();
    }
    function maybeMatch() {
      if (rematch && !editing && !pending && !matching && !saving && !changes()?.size) matchFootage();
    }
    async function matchFootage() {
      if (!guide || !assets.length || matching || pending || saving || editing) return;
      rematch = false;
      if (changes()?.size && !await saveNarration()) return;
      const ticket = ++serial, before = libraryKey;
      matching = true; controls();
      status.textContent = '正在查看本店实拍，按参考片的镜头节奏安排画面和旁白…';
      try {
        const data = await read('promo-library/reference-guide/footage?merchant_id=' + encodeURIComponent(shop),
          {guide_id:guide.id,...(by('Seconds').value||guide.target_seconds?{target_seconds:Number(by('Seconds').value)||0}:{})});
        if (ticket !== serial || before !== libraryKey) return;
        if (!data.guide?.footage_plan) throw Error('这次没有取得实拍选镜方案，请重试。');
        guide = data.guide; by('Seconds').value=guide?.target_seconds||''; draw();
        status.textContent = '实拍选镜方案已保存，核对画面和旁白后可进入剪辑。';
      } catch (err) {
        if (ticket === serial && before === libraryKey && !err.stale) {
          status.textContent = err.message || '这次没有完成实拍匹配，可以重试或手选。';
        }
      } finally {
        if (ticket === serial) {matching = false; controls(); maybeMatch();}
      }
    }
    async function saveNarration() {
      if (saving || pending || editing) return false;
      const edits = changes();
      if (!edits?.size) return true;
      const key = draftKey(), ticket = ++serial;
      saving = true; controls();
      try {
        const route = 'promo-library/reference-guide/narration?merchant_id=' + encodeURIComponent(shop);
        const response = await read(route, {guide_id:guide.id, edits:[...edits.values()]});
        if (ticket !== serial) return false;
        unsaved.delete(key); guide = response.guide;
        draw(); status.textContent = guide.footage_plan_stale
          ? '旁白已保存，请重新按实拍选镜，核对新稿时长。' : '旁白修改已保存。';
        return true;
      } catch (err) {
        if (ticket === serial) {
          status.textContent = err.message || '暂时无法保存，修改已留在这里。';
          if (err.status === 409) {
            try {
              const data = await read('promo-library/reference-guide?merchant_id=' + encodeURIComponent(shop));
              if (ticket !== serial) return false;
              if (data.guide?.id === guide.id) {
                guide = data.guide;
                for (const item of guide.items) {
                  const edit = edits.get(item.shot);
                  if (edit) edit.from = item.narration || '';
                }
                draw(); status.textContent = '这份清单已在其他页面修改。已保留你的输入，再点保存可采用你的版本。';
              }
            } catch { /* Keep the unsaved text available while offline. */ }
          }
        }
        return false;
      } finally {
        if (ticket === serial) {saving = false; controls();}
      }
    }
    async function analyze() {
      if (!shop || pending || saving || editing) return;
      const uploaded = file.files[0], pasted = link.value.trim();
      if (!uploaded && !pasted) {status.textContent = '请粘贴分享链接，或选一个参考视频。'; link.focus(); return;}
      if (uploaded && uploaded.size > 300 * 1024 * 1024) {status.textContent = '请选择 300 MB 以内的参考视频。'; return;}
      if (changes()?.size && !await saveNarration()) return;
      const ticket = ++serial;
      pending = true; retryAnalysis = false; controls(); status.textContent = '正在读取参考视频并整理本店拍摄清单…';
      try {
        const form = new FormData();
        if (uploaded) form.set('video', uploaded); else form.set('link', pasted);
        const response = await fetch('/api/customer/promo-library/reference-guide?merchant_id=' + encodeURIComponent(shop),
          {method:'POST', body:form});
        const data = await response.json();
        if (ticket !== serial) return;
        if (!response.ok || !data.ok || !data.guide) throw Error(data.message || '暂时读不到参考片，请重试或上传视频。');
        guide = data.guide; overrides = new Map(); reviewed.clear(); draw();
        rematch = !!assets.length && !guide.footage_plan;
        status.textContent = '拍摄清单已保存到本店。';
      } catch (err) {
        if (ticket === serial) {
          retryAnalysis = true;
          status.textContent = (err.message || '参考视频读取失败。') + (guide ? ' 下方仍是上次保存的拍摄清单。' : '');
        }
      } finally {
        if (ticket === serial) {pending = false; controls(); maybeMatch();}
      }
    }
    link.oninput = event => {
      if (retryAnalysis) {retryAnalysis = false; status.textContent = ''; controls();}
      if (link.value.trim()) file.value = '';
      if (event.inputType === 'insertFromPaste' && /https?:\/\//i.test(link.value)) analyze();
    };
    file.onchange = () => {if (file.files.length) {link.value = ''; analyze();}};
    start.onclick = analyze;
    match.onclick = () => {
      if (!guide?.footage_plan) {matchFootage(); return;}
      const first = rows.findIndex(r => r.asset);
      const entry = list.children[first >= 0 ? first : 0];
      entry?.scrollIntoView({block:'center'});
      entry?.querySelector('select')?.focus({preventScroll:true});
    };
    save.onclick = saveNarration;
    apply.onclick = async () => {
      if (apply.disabled) return;
      const hadPlan = !!guide?.footage_plan;
      if (!await saveNarration() || apply.disabled || (hadPlan && !guide?.footage_plan)) return;
      const draft = selected();
      if (draft.map(row => row.item.narration || '').join('').length > 500) {
        status.textContent = '本次所选镜头的旁白合计超过 500 字。可以缩短台词，或减少本版的镜头。';
        return;
      }
      use(draft);
    };
    window.addEventListener('beforeunload', event => {
      if (unsaved.size) {event.preventDefault(); event.returnValue = '';}
    });
    return {update};
  }
  window.CustomerReferenceGuide = {mount};
})();
