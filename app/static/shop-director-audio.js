/* The video remains the only transport. No extra media elements competing for playback. */
(() => {
  'use strict';
  const outputs = new WeakMap();
  const asGain = percent => Number.isFinite(+percent) ? Math.min(200, Math.max(0, +percent)) / 100 : 1;

  // An existing video can only be attached once. Keep its raw output available
  // for reuse until it actually leaves the page, even if its dialog closes first.
  function connectOriginal(player, context) {
    const gain = context.createGain();
    gain.connect(context.destination);
    context.createMediaElementSource(player).connect(gain);
    outputs.set(player, gain);
    const observer = new MutationObserver(() => {
      if (player.isConnected) return;
      observer.disconnect();
      outputs.delete(player);
      context.close().catch(() => {});
    });
    observer.observe(document, {childList:true, subtree:true});
    return gain;
  }

  function attach(player, tracks, onError, saved = {}) {
    const names = ['voice','music','ambient'].filter(k => tracks[k]);
    const events = new AbortController();
    const {signal} = events;
    const original = {voice: asGain(saved.voice ?? 100), music: asGain(saved.music ?? 100), ambient: 1};
    const levels = {...original};
    let buffers, output = outputs.get(player), context = output?.context;
    let mix, playing, waking, wakeTimer, sources = [];
    const changed = () => names.some(k => levels[k] !== original[k]);

    function stop() {
      for (const source of sources) {
        source.stop();
        source.disconnect();
      }
      sources = [];
      playing = null;
    }
    function restore() {
      stop();
      if (output) output.gain.value = 1;
    }
    function destroy() {
      if (signal.aborted) return;
      events.abort();
      clearTimeout(wakeTimer);
      restore();
      mix?.master.disconnect();
      buffers = mix = null;
      if (context && !output) context.close().catch(() => {});
    }
    function fail() {
      if (signal.aborted) return;
      destroy();
      onError?.('暂时无法分轨试听，已保留原片声音。请重新打开预览。');
    }

    function createMix() {
      const master = context.createGain();
      const ceiling = context.createWaveShaper();
      ceiling.channelCountMode = 'explicit';
      ceiling.channelCount = 2;
      // Same peak ceiling as the saved mix. Mono stems already include their center gain.
      ceiling.curve = Float32Array.from({length: 4097}, (_,i) => Math.max(-.89125, Math.min(.89125, i/2048 - 1)));
      ceiling.connect(master);
      master.connect(context.destination);
      const gains = {};
      for (const k of names) {
        gains[k] = context.createGain();
        gains[k].gain.value = levels[k];
        gains[k].connect(ceiling);
      }
      output ??= connectOriginal(player, context);
      return {master, gains};
    }
    function volume() {
      if (mix) mix.master.gain.value = player.muted ? 0 : player.volume;
    }
    function sync() {
      if (signal.aborted || !buffers) return;
      if (!changed()) { restore(); return; }
      if (player.paused || player.ended || player.seeking || player.readyState < 3) { stop(); return; }
      try {
        context ??= new AudioContext({latencyHint:'interactive'});
        if (context.state !== 'running') {
          if (!waking) {
            wakeTimer = setTimeout(fail, 3500);
            waking = context.resume().then(() => {
              clearTimeout(wakeTimer);
              waking = null;
              sync();
            }, fail);
          }
          return;
        }
        mix ??= createMix();
        volume();
        const now = context.currentTime, position = player.currentTime, rate = player.playbackRate;
        if (playing && playing.rate === rate &&
            Math.abs(position - playing.position - (now - playing.time)*rate) < .085) return;
        stop();
        for (const k of names) {
          const source = context.createBufferSource();
          source.buffer = buffers[k];
          source.playbackRate.value = rate;
          source.connect(mix.gains[k]);
          source.start(now, position);
          sources.push(source);
        }
        output.gain.value = 0;
        playing = {position, time:now, rate};
      } catch { fail(); }
    }
    function set(voice, music) {
      if (signal.aborted) return;
      levels.voice = asGain(voice ?? original.voice*100);
      levels.music = asGain(music ?? original.music*100);
      if (mix) for (const k of names) mix.gains[k].gain.setTargetAtTime(levels[k], context.currentTime, .003);
      sync();
    }

    for (const type of ['pause','ended','seeking','waiting','emptied','error'])
      player.addEventListener(type, stop, {signal});
    for (const type of ['playing','seeked','ratechange','timeupdate'])
      player.addEventListener(type, sync, {signal});
    player.addEventListener('volumechange', volume, {signal});
    document.addEventListener('visibilitychange', () => { if (document.hidden) player.pause(); }, {signal});
    window.addEventListener('pagehide', () => player.pause(), {signal});

    // Decode once without taking over the player's output before the first adjustment.
    const ready = (async () => {
      if (!window.AudioContext || !tracks.voice && !tracks.music) throw new Error('缺少试听分轨');
      const decoder = new OfflineAudioContext(2, 1, 48000);
      const entries = await Promise.all(names.map(async k => {
        const response = await fetch(tracks[k], {signal, mode:'same-origin'});
        if (!response.ok) throw new Error('无法加载试听分轨');
        const buffer = await decoder.decodeAudioData(await response.arrayBuffer());
        return [k,buffer];
      }));
      if (signal.aborted) return;
      buffers = Object.fromEntries(entries);
      sync();
    })();
    ready.catch(fail);
    function commit() {
      Object.assign(original, levels);
      restore();
    }
    return {ready, set, commit, destroy};
  }
  window.ShopDirectorAudio = {attach};
})();
