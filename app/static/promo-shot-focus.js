(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const splitName = name => (name || '').replace(/\.[^.]+$/u, '').replace(/^\d+[_\s-]+/u, '');
  const seconds = value => (Number(value) || 0).toFixed(1);
  function create(options) {
    const root = byId('promoShotEditor'), track = byId('promoFocusTrack');
    const dragHint = byId('promoFocusDragHint');
    const video = byId('promoFocusVideo'), play = byId('promoFocusPlay');
    const line = byId('promoFocusLine'), tone = byId('promoFocusTone');
    let clips = [], selected = null, index = 0, offset = 0, playing = false, owner = null;
    let currentCues = [];
    let previewStart = 0;
    let dragging = null, dragSource = null, dropTarget = null;
    const times = [];
    tone.add(new Option('分句使用不同语气', ''));
    for (const [id, name] of Object.entries(window.FangxinVoicePerformance.STYLES)) tone.add(new Option(name, id));

    function showClock() {
      if (!selected) return;
      const elapsed = Math.min(Number(selected.use), Math.max(0, video.currentTime - Number(selected.start)));
      byId('promoFocusClock').value = '本镜 ' + seconds(elapsed) + ' / ' + seconds(selected.use) + ' 秒';
      const caption = byId('promoFocusSubtitle');
      const cue = playing && currentCues.find(row => row.start <= offset+elapsed && row.end > offset+elapsed);
      caption.hidden = !cue;
      caption.textContent = cue ? cue.text : '';
    }
    function refresh() {
      if (root.hidden || !selected) return;
      let total = 0;
      clips.forEach((clip, i) => {
        if (i === index) offset = total;
        total += Number(clip.use) || 0;
        times[i].textContent = seconds(total - (Number(clip.use) || 0)) + '–' + seconds(total) + ' 秒';
      });
      byId('promoFocusTotal').textContent = clips.length + ' 镜 · 共 ' + seconds(total) + ' 秒';
      if (previewStart !== Number(selected.start) && video.readyState >= 1 && !playing) {
        previewStart = Number(selected.start);
        if (Number.isFinite(previewStart) && previewStart >= 0 && previewStart < video.duration) video.currentTime = previewStart;
      }
      const info = options.info(index);
      if (line.value !== (selected.speech || '')) line.value = selected.speech || '';
      line.readOnly = !info.canEdit;
      line.placeholder = !info.canEdit ? '这份配音稿尚未对应到每一镜' : '写下这一个镜头想说的话';
      byId('promoFocusToneField').hidden = !info.showTone;
      tone.disabled = !info.canTone;
      tone.value = info.tone || '';
      tone.options[0].disabled = true;
      currentCues = info.cues.filter(cue => cue.start < offset + Number(selected.use) && cue.end > offset);
      showClock();
      byId('promoFocusCaptions').textContent = currentCues.length ? currentCues.map(cue => cue.text).join(' ') :
        info.cues.length ? '这个时间段没有字幕。' : '暂无对应的逐句字幕。';
      const note = byId('promoFocusNote');
      note.textContent = !info.canEdit ?
        '可点「去配音」修改整段配音稿。' : info.voice ?
        info.stale ? '当前试听使用上一版旁白。请重新配音并采用。' : '' :
        '尚未采用旁白，当前可预览画面。';
      note.hidden = !note.textContent;
      if (!playing) play.textContent = info.voice ? '▶ 试听本镜' : '▶ 播放本镜';
    }
    function select(i) {
      window.FangxinShotEditor.stop();
      index = i;
      selected = clips[i];
      const clip = selected;
      previewStart = Number(clip.start) || 0;
      video.onloadedmetadata = () => {
        if (clip === selected) video.currentTime = Math.max(0,Math.min(previewStart || .005, video.duration - .01));
      };
      const url = window.WorkbenchMediaPlayback.previewUrl(clip.savedUrl || clip.url);
      if (video.getAttribute('src') !== url) video.src = url;
      else if (video.readyState >= 1) video.onloadedmetadata();
      const reference = owner.referenceGuidance?.find(row => row.key === clip.key)?.shot;
      byId('promoFocusName').textContent = (Number.isInteger(reference) ? '参考 ' + reference + ' · ' : '') + splitName(clip.name);
      byId('promoFocusNumber').textContent = '第 ' + (i+1) + ' / ' + clips.length + ' 镜';
      [...track.children].forEach((tile, pos) => tile.setAttribute('aria-pressed', String(pos === i)));
      refresh();
    }
    play.onclick = () => {
      if (!selected) return;
      if (playing) return window.FangxinShotEditor.stop();
      window.FangxinShotEditor.playRange(video, selected, options.info(index).voice, offset, options.report, active => {
        playing = active;
        play.setAttribute('aria-pressed', String(active));
        if (active) play.textContent = '■ 停止试听';
        else refresh();
      });
    };
    video.ontimeupdate = showClock;
    line.oninput = () => {
      if (selected && !line.readOnly && !options.editLine(index, line.value)) options.report('整条配音稿最多 500 字，请缩短后再试。');
      refresh();
    };
    tone.onchange = () => { if (selected) options.editTone(index,tone.value); refresh(); };
    byId('promoFocusVoice').onclick = options.openVoice;
    function highlightDrop(tile) {
      if (tile === dropTarget) return;
      dropTarget?.classList.remove('shot-drop-target');
      dropTarget = tile;
      dropTarget?.classList.add('shot-drop-target');
    }
    function clearDrag() {
      highlightDrop(null);
      dragSource?.classList.remove('shot-drag-source');
      dragSource = null;
      dragging = null;
    }
    function targetTile(event) {
      return event.target.closest('.shot-tile');
    }
    track.ondragover = event => {
      if (!dragging) return;
      event.preventDefault();
      const tile = targetTile(event);
      const allowed = tile && options.canMove(dragging, Number(tile.dataset.focusShot));
      event.dataTransfer.dropEffect = allowed ? 'move' : 'none';
      highlightDrop(allowed ? tile : null);
    };
    track.ondragleave = event => {
      if (!track.contains(event.relatedTarget)) highlightDrop(null);
    };
    track.ondrop = event => {
      if (!dragging) return;
      event.preventDefault();
      const tile = targetTile(event);
      const destination = tile ? Number(tile.dataset.focusShot) : -1;
      const clip = dragging;
      clearDrag();
      if (!options.canMove(clip,destination)) return;
      selected = clip;
      options.move(clip,destination);
      track.children[destination]?.focus({preventScroll:true});
      options.report('已移到第 ' + (destination+1) + ' 镜。');
    };
    function tileFor(clip, i, source) {
      const tile = document.createElement('button');
      tile.type = 'button'; tile.className = 'shot-tile'; tile.dataset.focusShot = String(i);
      tile.setAttribute('aria-label', '选择第 ' + (i+1) + ' 镜 ' + clip.name);
      tile.onclick = () => select(i);
      const canDrag = () => options.canMove(clip,i-1) || options.canMove(clip,i+1);
      tile.draggable = canDrag();
      tile.ondragstart = event => {
        if (!canDrag()) { event.preventDefault(); return; }
        dragging = clip;
        dragSource = tile;
        tile.classList.add('shot-drag-source');
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData('application/x-fangxin-shot',String(i));
      };
      tile.ondragend = clearDrag;
      function part(tag, css, text, parent = tile) {
        const item = document.createElement(tag);
        item.className = css;
        if (text) item.textContent = text;
        parent.append(item);
        return item;
      }
      const frame = part('span','shot-tile-frame');
      const img = part('img','',null,frame);
      img.alt = ''; img.hidden = true; img.draggable = false;
      part('span','shot-tile-no',String(i+1).padStart(2,'0'),frame);
      part('span','shot-tile-name',splitName(clip.name));
      times.push(part('small','shot-tile-time'));
      // Reuse the trim player's decoded frame for the strip.
      if (source) {
        const paint = () => {
          if (!source.videoWidth || !source.videoHeight || !tile.isConnected || source.seeking || Math.abs(source.currentTime - clip.start) > .12) return;
          const canvas = document.createElement('canvas');
          canvas.width = 200; canvas.height = Math.max(1, Math.round(200 * source.videoHeight / source.videoWidth));
          const ctx = canvas.getContext('2d');
          if (!ctx) return;
          ctx.drawImage(source,0,0,canvas.width,canvas.height);
          img.src = canvas.toDataURL('image/jpeg',.72); img.hidden = false;
        };
        source.addEventListener('seeked',paint);
        source.addEventListener('loadeddata',paint,{once:true});
      }
      return tile;
    }
    function draw(project, visible, sourceVideos) {
      window.FangxinShotEditor.stop();
      clearDrag();
      if (project !== owner) { owner = project; selected = null; index = 0; }
      clips = project.clips;
      times.length = 0;
      track.replaceChildren();
      root.hidden = !visible || !clips.length;
      if (root.hidden) {
        video.onloadedmetadata = null;
        if (video.hasAttribute('src')) { video.pause(); video.removeAttribute('src'); video.load(); }
        return;
      }
      clips.forEach((clip, i) => track.append(tileFor(clip, i, sourceVideos[i])));
      if (dragHint) dragHint.hidden = !track.querySelector('[draggable="true"]');
      select(clips.includes(selected) ? clips.indexOf(selected) : Math.min(index,clips.length-1));
    }
    return {draw, refresh};
  }
  window.FangxinShotFocus = {create};
})();
