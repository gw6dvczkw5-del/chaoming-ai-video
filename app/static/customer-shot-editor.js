(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const dialog = get('shotReviewDialog'), video = get('shotReviewVideo'), voice = get('shotReviewVoice');
  const source = get('shotReviewSource'), start = get('shotReviewStart'), seconds = get('shotReviewSeconds');
  const scrub = get('shotReviewScrub'), play = get('shotReviewPlay'), apply = get('shotReviewApply');
  const mediaUrl = id => '/api/customer/assets/' + encodeURIComponent(id);
  let current = null, frame = 0, playing = false, run = 0;

  function stop() {
    ++run;
    playing = false;
    cancelAnimationFrame(frame);
    video.pause();
    voice.pause();
    play.textContent = '播放选段';
  }
  function validate() {
    const from = start.valueAsNumber, length = seconds.valueAsNumber;
    if (!Number.isFinite(from) || from < 0 || from > 3600) return '起点须在 0 至 3600 秒之间。';
    if (!Number.isFinite(length) || length < 0.5 || length > 30) return '每镜可使用 0.5 至 30 秒。';
    if (video.error) return '这段视频在当前浏览器无法预览，请换一段可播放的实拍。';
    if (!Number.isFinite(video.duration)) return '正在读取视频时长…';
    if (from + length > video.duration + 0.03) return '原片共 '+video.duration.toFixed(2)+' 秒，这段取景超出片尾。请提前起点或缩短时长。';
    return '';
  }
  function showRange() {
    if (!current) return;
    const problem = validate(), from = start.valueAsNumber, length = seconds.valueAsNumber;
    const audioFailed = Boolean(current.voice && voice.error);
    play.disabled = Boolean(problem) || (Boolean(current.voice) && !audioFailed && voice.readyState < 1);
    apply.disabled = Boolean(problem) || current.shot.locked;
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    scrub.max = String(Math.min(3600,duration));
    scrub.value = String(Math.max(0,from || 0));
    get('shotReviewError').textContent = problem || (audioFailed ? '当前旁白无法播放，可先检查画面。' : '');
    const end = current.timelineStart + length;
    get('shotReviewSummary').textContent = !Number.isFinite(end) ? '' :
      '成片 '+current.timelineStart.toFixed(2)+' 至 '+end.toFixed(2)+' 秒。'+
      (current.voice && !audioFailed ? '播放时同步听本片旁白。' : '当前仅预览画面。')+
      (current.shot.locked ? ' 此镜已固定，关闭后可取消固定。' : '');
  }
  function cue() {
    stop();
    if (!current) return;
    if (video.readyState >= 1 && Number.isFinite(start.valueAsNumber)) {
      video.currentTime = Math.min(Math.max(0,start.valueAsNumber),video.duration);
    }
    if (current.voice && voice.readyState >= 1 && Number.isFinite(current.timelineStart)) {
      voice.currentTime = Math.min(current.timelineStart,voice.duration);
    }
    showRange();
  }
  function changeSource() {
    stop();
    video.src = window.WorkbenchMediaPlayback.previewUrl(mediaUrl(source.value));
    video.load();
    showRange();
  }
  function follow() {
    if (!playing || !current) return;
    if (video.ended || video.currentTime >= start.valueAsNumber + seconds.valueAsNumber) {
      stop();
      return;
    }
    if(current.voice && !voice.error && !voice.seeking && voice.readyState>=2 && video.readyState>=3){
      const expected=current.timelineStart+Math.max(0,video.currentTime-start.valueAsNumber);
      if(expected<voice.duration&&Math.abs(voice.currentTime-expected)>.15)voice.currentTime=expected;
    }
    frame = requestAnimationFrame(follow);
  }
  play.onclick = async () => {
    if (playing) {stop(); return;}
    cue();
    if (!current || play.disabled) return;
    const version = run;
    playing = true;
    play.textContent = '停止预览';
    try {
      const withVoice = current.voice && !voice.error && current.timelineStart < voice.duration;
      const started=[video.play(), ...(withVoice ? [voice.play()] : [])];
      follow();
      await Promise.all(started);
    } catch {
      if (version !== run) return;
      stop();
      get('shotReviewError').textContent = '浏览器未能播放选段，请重试或切换到可播放的素材。';
    }
  };
  video.addEventListener('ended',stop);
  function stopOnBuffering() {
    if(!playing)return;
    stop();
    get('shotReviewError').textContent='视频或旁白正在缓冲，选段已暂停。点播放可从本镜开头再听。';
  }
  voice.addEventListener('timeupdate',()=>{
    if(!playing||!current)return;
    if(voice.currentTime >= current.timelineStart + seconds.valueAsNumber){stop();return;}
    if(video.readyState<3 && voice.currentTime-current.timelineStart>.15)stopOnBuffering();
  });
  for(const player of [video,voice])player.addEventListener('waiting',()=>{
    if(playing && !player.seeking && video.currentTime-start.valueAsNumber>.08)stopOnBuffering();
  });
  video.addEventListener('pause',()=>{if(playing&&video.paused)stop();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  video.addEventListener('timeupdate',() => {
    if (playing && video.currentTime >= start.valueAsNumber + seconds.valueAsNumber) stop();
  });
  for (const player of [video,voice]) {
    player.addEventListener('loadedmetadata',cue);
    player.addEventListener('error',() => { if(current){stop();showRange();} });
  }
  start.oninput = seconds.oninput = cue;
  scrub.oninput = () => {start.value = scrub.value;cue();};
  source.onchange = () => {start.value = source.value===current.shot.asset ? current.shot.start : 0;changeSource();};
  apply.onclick = () => {
    if (!current || current.shot.locked || validate()) return;
    try {
      current.apply({asset:source.value,start:start.valueAsNumber,seconds:seconds.valueAsNumber});
      dialog.close();
    } catch (error) {get('shotReviewError').textContent = error.message;}
  };
  get('shotReviewClose').onclick = () => dialog.close();
  dialog.addEventListener('close',() => {
    stop();
    current = null;
    for (const player of [video,voice]) {player.removeAttribute('src');player.load();}
    source.replaceChildren();
  });
  window.CustomerShotEditor = {
    close() {if (dialog.open) dialog.close();},
    open(context) {
      current = context;
      get('shotReviewTitle').textContent='第 '+context.number+' 镜 · 核对画面';
      get('shotReviewLine').textContent=context.shot.speech || '这一镜还没有逐镜台词。';
      source.replaceChildren(...context.candidates.map(asset=>new Option(asset.name,asset.id)));
      source.value=context.shot.asset;start.value=context.shot.start;seconds.value=context.shot.seconds;
      for(const field of [source,start,seconds,scrub])field.disabled=Boolean(context.shot.locked);
      apply.hidden=Boolean(context.shot.locked);
      if(context.voice){voice.src=mediaUrl(context.voice);voice.load();}
      changeSource();dialog.showModal();
    }
  };
})();
