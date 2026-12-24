(() => {
  'use strict';
  let catalogRequest;
  const custom = '__upload__';

  function catalog() {
    if (!catalogRequest) {
      catalogRequest = fetch('/api/music-presets?scope=operator')
        .then(async response => {
          const data = await response.json();
          if (!response.ok || !data.ok || !Array.isArray(data.tracks)) throw Error('曲库读取失败');
          return data.tracks;
        })
        .catch(error => { catalogRequest = null; throw error; });
    }
    return catalogRequest;
  }

  function create({select, player, message, change, volume, scale = 1}) {
    let tracks = [], preset = '', upload = null, loading = false, loaded = false;
    player.preload = 'none';
    function syncVolume() { player.volume = Math.min(1, Math.max(0, Number(volume.value) / scale)); }
    volume.addEventListener('input', syncVolume);
    volume.addEventListener('change', syncVolume);
    function draw() {
      syncVolume();
      select.replaceChildren(new Option('不加背景音乐', ''));
      for (const track of tracks) {
        select.add(new Option(track.scene ? track.name + ' · ' + track.scene : track.name, track.id));
      }
      const chosen = tracks.find(track => track.id === preset);
      if (preset && !chosen) {
        const pending = new Option(loaded ? '原配乐已移除' : '正在载入已选配乐…', preset);
        pending.disabled = true;
        pending.hidden = true;
        select.add(pending);
      }
      if (upload) select.add(new Option(upload.name || '已上传的音乐', custom));
      select.value = upload ? custom : preset;
      const url = upload?.url || chosen?.preview_url || '';
      if ((player.getAttribute('src') || '') !== url) {
        player.pause();
        if (url) player.setAttribute('src', url);
        else player.removeAttribute('src');
        player.load();
      }
      player.hidden = !url;
      message.textContent = preset && !chosen && loaded ? '原配乐已移除。请重新选一首，或选择不加背景音乐。' : '';
      message.hidden = !message.textContent;
    }
    async function load() {
      if (loaded || loading) return;
      loading = true;
      try {
        tracks = await catalog();
        loaded = true;
        draw();
      } catch {
        message.hidden = false;
        message.textContent = '内置曲库暂时无法加载，点选曲目可重试。';
      } finally { loading = false; }
    }
    select.addEventListener('focus', load);
    select.addEventListener('pointerdown', load);
    select.addEventListener('change', () => {
      if (select.value === custom) return;
      const id = select.value;
      upload = null;
      preset = id;
      draw();
      change(id);
    });
    draw();
    load();
    return {
      isMissing: () => loaded && !!preset && !tracks.some(track => track.id === preset),
      restore(id = '', asset = null) {
        preset = id;
        upload = id ? null : asset;
        draw();
      }
    };
  }
  window.FangxinMusicPicker = {create, catalog};
})();
