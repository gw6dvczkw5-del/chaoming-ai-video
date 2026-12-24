(() => {
  'use strict';

  function create({snapshot, onChange, onPlan, isLocked,
                   endpoint='/api/creator/promo-music-plan', externalCatalog=false,
                   manualPlayer='promoMusicPlayer', manualSelect='promoMusicPreset',
                   volumeInput='promoVolume', volumeScale=1}) {
    const byId = id => document.getElementById(id);
    const smart = byId('promoMusicSmart'), single = byId('promoMusicSingle');
    const panel = byId('promoSmartMusic'), manual = byId('promoSingleMusic');
    const rows = byId('promoScoreSegments'), hint = byId('promoScoreHint'), retry = byId('promoScoreRetry');
    const player = byId('promoScorePlayer');
    const volume = () => Math.min(1, Math.max(0, Number(byId(volumeInput).value) * volumeScale));
    let mode = 'smart', plan = null, epoch = 0, timer, pending, controller, failureKey = '';
    let tracks = new Map(), catalogLoaded = false, playing = -1, stopAt = 0, modeExplicit = false;
    const stamp = seconds => Number(Number(seconds).toFixed(1)) + ' 秒';
    const roles = {hook:'开场钩子', opening:'开场钩子', story:'场景展开', scene:'场景展开', body:'场景展开', detail:'细节展示', reveal:'亮点展示', payoff:'亮点展示', close:'收尾', closing:'收尾', ending:'收尾'};
    const norm = s => Array.isArray(s) ? s.map(cue => cue.text).join('') : String(s || '');
    // Persist a compact fingerprint for settings that affect the musical arrangement.
    // A new transcript of the same spoken text should not discard a user's choice.
    function signature(input) {
      const text = JSON.stringify([input.duration, input.shots, norm(input.narration).replace(/[^\p{L}\p{N}]/gu,'')]);
      let hash = 2166136261;
      for (let i=0; i<text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
      return 'ui1-' + (hash >>> 0).toString(16);
    }
    function setHint(message, canRetry=false) {
      hint.textContent = message;
      retry.hidden = !canRetry;
    }
    function planHint() {
      const count = plan.segments.length;
      if (count === 1 && plan.duration < 19) {
        return '全片 ' + stamp(plan.duration) + '，使用一首音乐。画面变化较多时可从 15 秒起分段。';
      }
      return '已配好 ' + count + ' 段音乐，可以逐段试听或换歌。';
    }
    function stop() {
      player.onloadedmetadata = null;
      playing = -1;
      player.pause();
      for (const b of rows.querySelectorAll('[data-listen]')) {
        b.textContent = '试听本段';
        b.setAttribute('aria-pressed', 'false');
      }
    }
    function invalidate() {
      clearTimeout(timer);
      controller?.abort();
      controller = null;
      pending = null;
      epoch++;
      failureKey = '';
      stop();
    }
    function setLocked() {
      const locked = isLocked();
      for (const el of [smart,single,retry,...rows.querySelectorAll('button')]) {
        el.disabled = locked || el.dataset.unavailable === 'true';
      }
    }
    function showMode() {
      const active = mode === 'smart';
      smart.setAttribute('aria-pressed', String(active));
      single.setAttribute('aria-pressed', String(!active));
      panel.hidden = !active;
      manual.hidden = active;
      if (active) byId(manualPlayer).pause();
      else stop();
      setLocked();
    }
    function chooseMode(value) {
      if (isLocked()) return;
      if (mode === value) {
        // Inspect the current arrangement without clearing a custom track or the finished video.
        if (mode === 'single') {
          byId(manualSelect).focus();
          return;
        }
        if (plan) setHint('智能配乐已开启。' + planHint());
        else if (failureKey) ensure().catch(() => {});
        else if (!pending) refresh();
        const target = rows.firstElementChild || hint;
        target.scrollIntoView({block:'nearest', inline:'nearest'});
        if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
          target.animate?.([{backgroundColor:'#d2efde'}, {backgroundColor:'transparent'}], 850);
        }
        return;
      }
      invalidate();
      mode = value;
      modeExplicit = true;
      showMode();
      if (mode === 'smart' && plan) setHint(planHint());
      onChange();
      refresh();
    }
    smart.onclick = () => chooseMode('smart');
    single.onclick = () => chooseMode('single');
    function makeButton(text, action) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = text; button.onclick = action;
      return button;
    }
    function preview(index, button) {
      const section = plan?.segments[index], track = tracks.get(section?.track_id);
      if (!track || isLocked()) return;
      const wasPlaying = playing === index;
      stop();
      if (wasPlaying) return;
      playing = index;
      button.textContent = '停止试听';
      button.setAttribute('aria-pressed', 'true');
      stopAt = section.offset + section.end - section.start;
      player.volume = volume();
      player.onloadedmetadata = () => {
        if (playing !== index) return;
        player.onloadedmetadata = null;
        player.currentTime = section.offset;
        player.play().catch(() => {
          if (playing !== index) return;
          stop(); setHint('这段音乐暂时无法播放，请再点一次试听。');
        });
      };
      player.src = track.preview_url;
      player.load();
    }
    player.addEventListener('timeupdate', () => { if (playing >= 0 && player.currentTime >= stopAt) stop(); });
    player.addEventListener('ended', stop);
    player.addEventListener('pause', () => { if (player.paused && player.currentTime > 0 && !player.onloadedmetadata) stop(); });
    player.addEventListener('error', () => {
      if (playing >= 0) { stop(); setHint('这段音乐未能加载，请再点一次试听。'); }
    });
    function switchTrack(row, alternatives, next) {
      stop();
      const former = {track_id:row.track_id, offset:row.offset};
      row.alternatives = [...alternatives.filter(c => c.track_id !== next.track_id), former];
      row.track_id = next.track_id; row.offset = next.offset;
      draw();
    }
    // Batch only. The server ranks passages for this section by fit and supplies each offset.
    async function chooseDistinct(used) {
      const score = await ensure();
      if (!score || mode !== 'smart') return '';
      if (score !== plan) throw Error('镜头已改变，请重新确认配乐。');
      const first = score.segments[0];
      if (!used.has(first.track_id)) return first.track_id;
      const elsewhere = new Set(score.segments.slice(1).map(s => s.track_id));
      const alternatives = (first.alternatives || []).filter(c =>
        c.track_id !== first.track_id && (!catalogLoaded || tracks.has(c.track_id)) &&
        Number.isFinite(c.offset) && c.offset >= 0);
      const available = alternatives.filter(c => !used.has(c.track_id));
      const next = available.find(c => !elsewhere.has(c.track_id)) || available[0];
      if (next) {
        switchTrack(first, alternatives, next);
        onPlan();
      }
      return first.track_id;
    }
    function replace(index) {
      if (isLocked()) return;
      const row = plan.segments[index];
      const choices = [row, ...(row.alternatives || [])];
      const usedElsewhere = new Set(plan.segments.filter((_, i) => i !== index).map(s => s.track_id));
      const alternatives = choices.slice(1).filter(c => c.track_id !== row.track_id && tracks.has(c.track_id));
      const next = alternatives.find(c => !usedElsewhere.has(c.track_id)) || alternatives[0];
      if (!next) return;
      switchTrack(row, alternatives, next);
      rows.children[index].querySelector('[data-replace]').focus({preventScroll:true});
      onChange();
      setHint('已将第 ' + (index+1) + ' 段换为' + tracks.get(next.track_id).name + '。');
    }
    function draw() {
      rows.replaceChildren();
      if (!plan) return;
      for (const [index, section] of plan.segments.entries()) {
        const line = document.createElement('li'), text = document.createElement('div');
        const role = document.createElement('strong'), detail = document.createElement('small');
        const track = tracks.get(section.track_id);
        role.textContent = plan.segments.length === 1 ? '全片配乐' : section.label || roles[section.role] || section.role || '场景配乐';
        detail.textContent = stamp(section.start) + ' – ' + stamp(section.end) + '　' +
          (track?.name || (catalogLoaded ? '曲目已移除' : '正在读取曲目')) + ' · 从 ' + stamp(section.offset) + ' 起';
        text.append(role,detail);
        const listen = makeButton('试听本段', () => preview(index, listen));
        listen.setAttribute('aria-pressed', 'false');
        listen.dataset.listen = ''; listen.dataset.unavailable = String(!track);
        const swap = makeButton('换一首', () => replace(index));
        swap.dataset.replace = ''; swap.dataset.unavailable = String(!section.alternatives?.some(a => tracks.has(a.track_id) && a.track_id !== section.track_id));
        const actions = document.createElement('div'); actions.className = 'promo-score-actions';
        actions.append(listen,swap); line.append(text,actions); rows.append(line);
      }
      setLocked();
    }
    function planReady(plan) {
      return plan?.version === 1 && Array.isArray(plan.segments) && plan.segments.length &&
        plan.segments.every(s => typeof s.track_id === 'string' && Number.isFinite(s.offset) && s.offset >= 0 && s.end > s.start);
    }
    function ensure() {
      if (mode !== 'smart') return Promise.resolve(null);
      const input = snapshot(), key = signature(input);
      if (!input.shots.length || input.duration < 4 || input.duration > 180) return Promise.reject(Error('请先把镜头总时长安排在 4～180 秒之间。'));
      if (planReady(plan) && plan.signature === key) return Promise.resolve(plan);
      if (pending?.key === key) return pending.promise;
      invalidate();
      const token = epoch;
      controller = new AbortController();
      const signal = controller.signal;
      setHint('正在根据开头和场景选择配乐…');
      const promise = (async () => {
        try {
          const response = await fetch(endpoint, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(input), signal});
          const data = await response.json();
          if (!response.ok || !data.ok || !planReady(data.plan)) throw Error(data.message || '没有取得可用的分段配乐。');
          if (epoch !== token || key !== signature(snapshot())) throw Error('镜头已改变，需按当前画面重新选配。');
          plan = {...data.plan, signature:key};
          draw(); setHint(planHint());
          onPlan();
          return plan;
        } catch (error) {
          if (epoch === token) {
            failureKey = key;
            setHint(error.message || '选配失败，请重试。', true);
          }
          throw error;
        } finally {
          if (epoch === token) { pending=null; controller=null; }
        }
      })();
      pending = {key, promise};
      return promise;
    }
    function refresh() {
      if (mode !== 'smart') return;
      const input = snapshot(), key = signature(input);
      if (plan && !plan.signature) plan.signature = key;
      if (plan?.signature === key || pending?.key === key || failureKey === key) return;
      if (plan || pending) { invalidate(); plan=null; draw(); }
      clearTimeout(timer);
      if (!input.shots.length || input.duration < 4 || input.duration > 180) {
        setHint(input.shots.length ? '镜头总时长在 4～180 秒时自动选配。' : '添加镜头后，按开头钩子和场景变化选曲。');
        return;
      }
      setHint('正在根据开头和场景选择配乐…');
      timer = setTimeout(() => ensure().catch(() => {}), 350);
    }
    function restore(values, isNew) {
      invalidate();
      modeExplicit = !isNew;
      mode = isNew ? (catalogLoaded && !tracks.size ? 'single' : 'smart') : values.promoMusicMode === 'smart' ? 'smart' : 'single';
      plan = null;
      try {
        const saved = JSON.parse(values.promoMusicPlan || 'null');
        if (planReady(saved)) plan = saved;
      } catch {}
      showMode(); draw();
      setHint(plan ? planHint() : '添加镜头后，按开头钩子和场景变化选曲。');
    }
    function renderPlan() {
      if (mode !== 'smart' || !plan) return null;
      return {version:plan.version,duration:plan.duration,
        segments:plan.segments.map(({start,end,role,track_id,offset}) => ({start,end,role,track_id,offset}))};
    }
    retry.onclick = () => {
      if (isLocked() || pending) return;
      ensure().catch(() => {});
    };
    byId(volumeInput).addEventListener('input', () => { player.volume = volume(); });
    byId(volumeInput).addEventListener('change', () => { player.volume = volume(); });
    function setCatalog(catalog) {
      if (externalCatalog) invalidate();
      tracks = new Map((catalog || []).map(track => [track.id,track]));
      catalogLoaded = Array.isArray(catalog);
      if (catalogLoaded && !tracks.size && !modeExplicit) mode = 'single';
      showMode(); draw();
    }
    if (!externalCatalog) window.FangxinMusicPicker.catalog().then(setCatalog).catch(() => {});
    return {refresh, restore, ensure, chooseDistinct, stop, setLocked, renderPlan, setCatalog, suspend:invalidate,
      active:() => mode === 'smart',
      summary:() => plan ? '智能分段 · ' + plan.segments.length + ' 段' : '智能分段配乐',
      state:() => ({promoMusicMode:mode, promoMusicPlan:mode === 'smart' && plan ? JSON.stringify(plan) : ''})};
  }
  window.FangxinSmartMusic = {create};
})();
