(() => {
  'use strict';

  // Use the preview endpoint only for video element sources. Project data,
  // downloads, and audio players continue to reference their original assets.
  function previewUrl(value) {
    if (!value || typeof value !== 'string') return value;
    let url;
    try { url = new URL(value, location.href); } catch { return value; }
    if (url.origin !== location.origin || !['http:', 'https:'].includes(url.protocol)) return value;
    const customer = location.pathname === '/customer';
    if (customer) {
      if (!/^\/api\/customer\/(?:assets|(?:promo-)?library\/media)\/[a-f\d]{32}$/i.test(url.pathname)) return value;
      if (url.searchParams.get('preview') === '1') return value;
      url.searchParams.set('preview', '1');
      return url.pathname + url.search + url.hash;
    }
    const filePath = /^\/(?:uploads\/[^/]+|results\/.+|api\/projects\/[a-f\d]{32}\/assets\/[a-f\d]{64}\.[a-z\d]+)$/i;
    const videoFile = /\.(?:mp4|m4v|mov|webm|mkv)$/i;
    const library = /^\/api\/creator\/(?:promo-)?library\/media\/[a-f\d]{32}$/i;
    if (!(filePath.test(url.pathname) && videoFile.test(url.pathname)) && !library.test(url.pathname)) return value;
    return '/api/creator/media-preview?source=' + encodeURIComponent(url.pathname) + url.hash;
  }

  // Editor actions and project saves always reference the source asset.
  function originalUrl(player) {
    const src = player?.getAttribute('src') || '';
    if (!src.startsWith('/api/creator/media-preview?')) return src;
    return new URL(src, location.origin).searchParams.get('source') || '';
  }

  function createController() {
    const active = new Set();

    return {
      play(media) {
        const group = media.closest('[data-playback-group]');
        for (const other of active) {
          if (other === media) continue;
          if (other.paused) {
            active.delete(other);
          } else if (!group || other.closest('[data-playback-group]') !== group) {
            active.delete(other);
            other.pause();
          }
        }
        active.add(media);
      },
      forget(media) {
        active.delete(media);
      },
      closePage(page) {
        for (const media of active) {
          if (media.ownerDocument === page) {
            active.delete(media);
            media.pause();
          }
        }
      },
    };
  }

  let controller;
  try {
    // The embedded photo editor shares playback with its workbench tab.
    controller = window.parent !== window ? window.parent.WorkbenchMediaPlayback : null;
  } catch {
    // An external embed can still coordinate its own document.
  }
  controller ??= createController();
  window.WorkbenchMediaPlayback = {...controller, previewUrl, originalUrl};

  function sizeVideo({target: video}) {
    if (!(video instanceof HTMLVideoElement) || !video.controls) return;
    const container = video.closest('.result .preview');
    const ratio = video.videoWidth / video.videoHeight;
    for (const element of [video, container]) {
      if (!element) continue;
      if (Number.isFinite(ratio) && ratio > 0) element.style.setProperty('--preview-ratio', String(ratio));
      else element.style.removeProperty('--preview-ratio');
    }
  }
  for (const event of ['loadedmetadata', 'resize', 'emptied']) document.addEventListener(event, sizeVideo, true);

  const notices = new WeakMap();
  function clearNotice(video) {
    const previous = notices.get(video);
    if (!previous) return;
    clearTimeout(previous.timer);
    previous.node?.remove();
    notices.delete(video);
  }
  function updateNotice({type, target: video}) {
    if (!(video instanceof HTMLVideoElement) || !video.controls) return;
    clearNotice(video);
    if (!['error','loadstart','waiting'].includes(type) || !video.getAttribute('src')) return;
    // With preload=none the browser deliberately waits for the first play.
    if (type === 'loadstart' && video.preload === 'none' && video.paused) return;
    const failed = type === 'error';
    const state = {};
    notices.set(video, state);
    state.timer = setTimeout(() => {
      if (!video.isConnected || video.hidden || notices.get(video) !== state) return;
      if (!failed && (type === 'loadstart' ? video.readyState >= 1 : video.readyState >= 3)) return;
      const notice = document.createElement('div');
      notice.className = 'wb-media-status';
      notice.setAttribute('role', 'status');
      if (failed) {
        notice.textContent = '暂时无法读取视频预览。';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.textContent = '重新加载';
        retry.addEventListener('click', event => {
          event.stopPropagation();
          video.load();
        });
        notice.append(retry);
      } else {
        notice.textContent = type === 'waiting' ? '正在缓冲视频…' : '正在准备视频预览…';
      }
      state.node = notice;
      (video.closest('.result .preview') || video).after(notice);
    }, failed ? 0 : 600);
  }
  for (const event of ['loadstart','waiting','error','loadedmetadata','canplay','playing','emptied','abort']) {
    document.addEventListener(event, updateNotice, true);
  }
  document.addEventListener('DOMContentLoaded', () => {
    const video = document.getElementById('mainPreview'), expand = document.getElementById('previewExpand');
    if (!video || !expand) return;
    if (document.fullscreenEnabled || typeof video.webkitEnterFullscreen === 'function') {
      expand.hidden = false;
      expand.addEventListener('click', async () => {
        try {
          if (document.fullscreenEnabled) await video.requestFullscreen();
          else video.webkitEnterFullscreen();
        } catch {
          document.getElementById('previewExpandStatus').textContent = '当前窗口无法进入全屏，可使用视频底部的播放控件。';
        }
      });
    }
  }, {once: true});

  document.addEventListener('play', ({target}) => {
    if (target instanceof HTMLMediaElement && !target.paused) controller.play(target);
  }, true);
  function release({target}) {
    if (target instanceof HTMLMediaElement && (target.paused || target.ended)) controller.forget(target);
  }
  document.addEventListener('pause', release, true);
  document.addEventListener('ended', release, true);
  window.addEventListener('pagehide', () => controller.closePage(document));
})();
