// Use the browser microphone flow from the classic editor. Export mono PCM WAV
// so saved recordings have a seekable duration and work with the upload pipeline.
window.createPromoRecorder = function (adopt, getSample, useVoice) {
  const el = id => document.getElementById(id);
  const button = el('promoRecord'), status = el('promoRecordStatus');
  const player = el('promoRecordedSample'), name = el('promoCloneName'), consent = el('promoCloneConsent');
  const save = el('promoCloneSave'), cloneStatus = el('promoCloneStatus');
  let take, timer, enrollment, view = 0, locked = false;
  function displayClone() {
    if (!enrollment) return;
    const {busy, quote, job, profileId, message} = enrollment;
    const disabled = !!(locked || take || busy);
    button.disabled = disabled;
    name.disabled = consent.disabled = disabled || !!(job || profileId);
    save.disabled = disabled || !!profileId || (!job && (!consent.checked || !name.value.trim()));
    const confirmLabel = quote?.reused ? '使用已有音色' : '确认创建音色';
    if (busy) {
      save.textContent = busy;
      save.setAttribute('aria-busy', 'true');
    } else {
      save.textContent = profileId ? '已保存到我的音色' : job ? '查看创建结果' : quote ? confirmLabel : '保存为我的音色';
      save.removeAttribute('aria-busy');
    }
    cloneStatus.textContent = message || '';
  }
  function refresh() {
    if (take) return;
    const sample = getSample();
    if (enrollment?.sample !== sample || !enrollment) {
      player.pause();
      if (sample?.url) player.src = sample.url;
      else player.removeAttribute('src');
      player.load();
      enrollment = {sample};
      el('promoCloneDetails').hidden = !sample;
      name.value = '我的声音';
      consent.checked = false;
    }
    button.disabled = locked;
    button.textContent = sample ? '重新录音' : '开始录音';
    status.textContent = sample ? '当前录音：' + sample.name : '';
    displayClone();
  }
  function reset() {
    view++;
    const old = take;
    take = null;
    clearInterval(timer);
    if (old?.recorder?.state === 'recording') old.recorder.stop();
    old?.stream?.getTracks().forEach(track => track.stop());
    player.pause();
    refresh();
  }
  el('promoRecordPanel').addEventListener('toggle', () => {
    if (!el('promoRecordPanel').open && take) reset();
  });
  el('naturalVoicePanel').addEventListener('toggle', () => {
    if (!el('naturalVoicePanel').open && take) reset();
  });
  async function request(url, payload) {
    const init = payload instanceof FormData ? {method:'POST',body:payload} : payload
      ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}
      : {cache:'no-store'};
    const response = await fetch(url, init);
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.message || '暂时无法连接配音服务，请稍后再试。');
    return data;
  }
  function invalidateQuote() {
    if (!enrollment || enrollment.busy || enrollment.job || enrollment.profileId) return;
    enrollment.quote = null;
    enrollment.message = '';
    displayClone();
  }
  name.oninput = consent.onchange = invalidateQuote;
  save.onclick = async () => {
    const entry = enrollment, ticket = view;
    if (save.disabled || !entry?.sample || getSample() !== entry.sample) return;
    const current = () => enrollment === entry && view === ticket && getSample() === entry.sample;
    const endpoint = '/api/creator/promo-narration';
    const voiceName = name.value.trim();
    entry.busy = entry.job ? '正在查询结果…' : entry.quote ? '正在提交…' : '正在准备录音…';
    entry.message = '';
    displayClone();
    try {
      if (!entry.job && !entry.quote) {
        if (!entry.sampleId) {
          let source = entry.sample.url;
          if (entry.sample.file) {
            const form = new FormData();
            form.set('file', entry.sample.file);
            source = (await request('/api/creator/upload', form)).url;
          }
          if (!current()) return;
          const saved = await request('/api/creator/library/action', {action:'save_sample',source,name:voiceName,consent:true});
          entry.sampleId = saved.item.id;
        }
        if (!current()) return;
        const quote = await request(endpoint, {action:'quote_clone',provider:'cosyvoice',sample_id:entry.sampleId,name:voiceName});
        if (!Number.isInteger(quote.amount_fen) || !quote.quote_revision) throw Error('暂时无法创建音色，请稍后重试。');
        entry.quote = quote;
        entry.message = '';
        return;
      }
      if (!entry.job) {
        const revision = entry.quote.quote_revision;
        entry.quote = null;
        const submitted = await request(endpoint, {action:'clone',provider:'cosyvoice',sample_id:entry.sampleId,
          name:voiceName,consent:true,quote_revision:revision});
        if (!submitted.id) throw Error('未收到任务编号，请查看任务记录。');
        entry.job = submitted.id;
        entry.busy = submitted.status === 'queued' ? '排队中…' : '正在查询结果…';
        displayClone();
      }
      while (current()) {
        const job = await request('/api/queue/job/' + encodeURIComponent(entry.job));
        if (['queued','running'].includes(job.status)) {
          const queued = job.status === 'queued';
          entry.busy = queued ? '排队中…' : '正在生成音色…';
          entry.message = queued ? '已提交，等待开始。' : '正在处理录音、生成试听，完成后会提示你。';
          displayClone();
          await new Promise(resolve => setTimeout(resolve, 1500));
          continue;
        }
        if (job.status !== 'completed' || !job.result?.voice_profile_id) {
          entry.job = '';
          throw Error(job.result?.message || job.message || '音色创建未完成，录音已保留。');
        }
        entry.profileId = job.result.voice_profile_id;
        entry.job = '';
        entry.message = '音色已生成，可以在「我的音色」里选用。';
        const selected = current() && await useVoice(entry.profileId, current);
        if (selected) entry.message = '音色已就绪，已选用「' + (job.result.voice_name || voiceName) + '」。填好台词，就能生成旁白试听。';
        break;
      }
    } catch (error) {
      if (!entry.profileId) {
        const detail = (error.message || '请稍后再试。').replace(/^(?:Error|RequestDenied|ValueError):\s*/, '');
        entry.message = entry.job ? '暂时查不到进度。点「查看创建结果」再查。' + detail
          : '音色暂不可用。' + detail;
      }
    } finally {
      entry.busy = false;
      if (enrollment === entry) displayClone();
    }
  };

  function wav(buffer) {
    const samples = buffer.getChannelData(0);
    const bytes = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(bytes);
    function tag(at, name) {
      Array.from(name).forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    }
    tag(0, 'RIFF'); view.setUint32(4, bytes.byteLength - 8, true);
    tag(8, 'WAVE'); tag(12, 'fmt '); view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, buffer.sampleRate, true);
    view.setUint32(28, buffer.sampleRate * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    tag(36, 'data'); view.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, s < 0 ? s * 32768 : s * 32767, true);
    }
    return new File([bytes], '客户音色样本_' + buffer.duration.toFixed(1) + '秒.wav', {type:'audio/wav'});
  }

  button.onclick = async () => {
    if (take?.recorder?.state === 'recording') {
      take.recorder.stop();
      button.disabled = true;
      return;
    }
    if (locked || enrollment?.busy) return;
    reset();
    const current = {};
    take = current;
    displayClone();
    document.querySelectorAll('audio,video').forEach(media => media.pause());
    button.disabled = true;
    status.textContent = '正在打开麦克风…';
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
        throw Error('请用 Chrome 或 Edge 在本机打开工作台，或上传录好的旁白。');
      const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1, echoCancellation:true, noiseSuppression:true}});
      if (take !== current) {stream.getTracks().forEach(track => track.stop()); return;}
      current.stream = stream;
      const recorder = current.recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = event => {if (event.data.size) chunks.push(event.data);};
      recorder.onerror = () => {if (take === current) {reset(); status.textContent = '录音中断，请检查麦克风后重录。';}};
      recorder.onstop = async () => {
        stream.getTracks().forEach(track => track.stop());
        if (take !== current) return;
        clearInterval(timer);
        button.disabled = true;
        status.textContent = '正在检查音色样本…';
        let context;
        try {
          context = new AudioContext({sampleRate:24000});
          const data = await new Blob(chunks, {type:recorder.mimeType}).arrayBuffer();
          const audio = await context.decodeAudioData(data);
          if (take !== current) return;
          if (audio.duration < 10) throw Error('这段不到 10 秒。请再录一次，每秒数一个，从 1 慢慢数到 20。');
          if (audio.duration > 60) throw Error('这段超过 60 秒。请再录一次，数到 20 就点「停止录音」。');
          const samples = audio.getChannelData(0);
          let activeFrames = 0;
          const frameSize = Math.round(audio.sampleRate / 20);
          for (let i = 0; i < samples.length; i += frameSize) {
            let energy = 0;
            const end = Math.min(i + frameSize, samples.length);
            for (let j = i; j < end; j++) energy += samples[j] * samples[j];
            if (energy / (end - i) > 0.00001) activeFrames++;
          }
          if (activeFrames < 100) throw Error('清楚录到的声音太少，请靠近麦克风，再读一遍。');
          adopt(wav(audio));
          status.textContent = '已录好 ' + audio.duration.toFixed(1) + ' 秒。先试听，满意后保存为自己的音色。';
        } catch (error) {
          if (take === current) status.textContent = (error.message || '未取得可用声音，请重录。') + (getSample() ? ' 已保留原样本。' : '');
        } finally {
          if (take === current) {
            take = null;
            const message = status.textContent;
            refresh();
            status.textContent = message;
          }
          if (context) await context.close();
        }
      };
      recorder.start(1000);
      const start = performance.now();
      const tick = () => {const seconds = Math.floor((performance.now()-start)/1000); status.textContent = '正在录音 · ' + seconds + ' 秒' + (seconds < 10 ? '，请继续数' : '，数完就可以停止'); if (seconds >= 58 && recorder.state === 'recording') recorder.stop();};
      tick(); timer = setInterval(tick, 500);
      button.textContent = '停止录音';
      button.disabled = false;
    } catch (e) {
      if (take !== current) return;
      reset();
      status.textContent = ({NotAllowedError:'未获得麦克风权限，请在浏览器允许麦克风后重试。',NotFoundError:'没有找到麦克风，请连接设备后重试。',NotReadableError:'麦克风无法读取，请检查设备是否被占用。'})[e.name] || e.message;
    }
  };
  window.addEventListener('pagehide', reset);
  refresh();
  return {reset, refresh, isBusy:()=>Boolean(take || enrollment?.busy), setLocked(value) {
    locked = value;
    if (value && take) reset();
    if (!take) refresh();
  }};
};
