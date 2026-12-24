(() => {
  'use strict';
  const prepared = new WeakMap();
  const originals = new WeakMap();
  const fourCC = (view, at) => String.fromCharCode(...new Uint8Array(view.buffer, at, 4));

  // Movie metadata may follow a large mdat. Read the box headers and skip the
  // video payload, then inspect the actual video sample entry inside moov.
  async function localAvc(file) {
    if (!/\.mp4$/i.test(file.name)) return false;
    const child = (view, from, end, type) => {
      for (let p = from; p + 8 <= end;) {
        const size = view.getUint32(p);
        if (size < 8 || size > end - p) return null;
        if (fourCC(view, p + 4) === type) return {start:p + 8, end:p + size};
        p += size;
      }
      return null;
    };
    for (let pos = 0, count = 0; pos + 8 <= file.size && count++ < 64;) {
      const header = new DataView(await file.slice(pos, pos + 16).arrayBuffer());
      let size = header.getUint32(0), headerSize = 8;
      if (size === 1 && header.byteLength >= 16) { size = Number(header.getBigUint64(8)); headerSize = 16; }
      if (size < headerSize || size > file.size - pos) return false;
      if (fourCC(header, 4) === 'moov') {
        if (size > 8 * 1024 * 1024) return false;
        const movie = new DataView(await file.slice(pos + headerSize, pos + size).arrayBuffer());
        for (let at = 0; at < movie.byteLength;) {
          const track = child(movie, at, movie.byteLength, 'trak');
          if (!track) break;
          at = track.end;
          const media = child(movie, track.start, track.end, 'mdia');
          if (!media) continue;
          const handler = child(movie, media.start, media.end, 'hdlr');
          if (!handler || handler.start + 12 > handler.end || fourCC(movie, handler.start + 8) !== 'vide') continue;
          let box = media;
          for (const type of ['minf','stbl','stsd']) box = box && child(movie, box.start, box.end, type);
          if (!box || box.start + 16 > box.end || movie.getUint32(box.start + 4) !== 1) return false;
          const entry = child(movie, box.start + 8, box.end, 'avc1') || child(movie, box.start + 8, box.end, 'avc3');
          if (!entry) return false;
          const config = child(movie, entry.start + 78, entry.end, 'avcC');
          const color = child(movie, entry.start + 78, entry.end, 'colr');
          if (color && color.start + 8 <= color.end && ['nclx','nclc'].includes(fourCC(movie, color.start)) &&
              [16,18].includes(movie.getUint16(color.start + 6))) return false;
          return !!config && config.start + 2 <= config.end && [66,77,88,100].includes(movie.getUint8(config.start + 1));
        }
        return false;
      }
      pos += size;
    }
    return false;
  }

  function frameInfo(url) {
    return new Promise((resolve, reject) => {
      const video = document.createElement('video');
      const finish = decoded => {
        const info = {duration:video.duration, width:video.videoWidth, height:video.videoHeight};
        clearTimeout(timer);
        video.onloadeddata = video.onerror = null;
        video.removeAttribute('src');
        video.load();
        if (decoded && Number.isFinite(info.duration) && info.duration > 0 && info.width > 0 && info.height > 0) resolve(info);
        else reject(Error('没有读取到视频画面。'));
      };
      const timer = setTimeout(() => finish(false), 12000);
      video.preload = 'auto';
      video.muted = true;
      video.onloadeddata = () => finish(true);
      video.onerror = () => finish(false);
      video.src = url;
    });
  }

  async function prepare(file, knownUrl, info) {
    if (knownUrl) {
      if (info?.duration > 0) return {source:knownUrl, duration:info.duration, width:info.width, height:info.height};
      return {source:knownUrl, ...await frameInfo(window.WorkbenchMediaPlayback.previewUrl(knownUrl))};
    }
    if (await localAvc(file)) {
      const url = URL.createObjectURL(file);
      try { return {source:'', ...await frameInfo(url)}; }
      catch { /* Try the local compatibility encoder if this browser cannot decode the first frame. */ }
      finally { URL.revokeObjectURL(url); }
    }
    const form = new FormData();
    form.set('file', file);
    const response = await fetch('/api/creator/upload', {method:'POST', body:form});
    const result = await response.json();
    if (!response.ok || !result.ok || !result.has_video || !(result.duration > 0))
      throw Error(result.message || '无法准备这段视频的画面。');
    return {source:result.url, duration:result.duration, width:result.width, height:result.height};
  }

  // The browser streams the File; the server may still be working after the upload finishes.
  function upload(file, {mode = 'original', merchant, category, progress = () => {}} = {}) {
    const params = new URLSearchParams({name:file.name, mode});
    let path = '/api/creator/footage-upload';
    if (merchant) {
      params.set('merchant_id',merchant);
      params.set('category',category || 'other');
      params.set('consent','1');
      path = '/api/creator/promo-library/upload';
    }
    return window.PromoVideoUpload.send(path+'?'+params,file,mode,info => {
      if (info.phase === 'uploading') progress('正在上传 '+info.percent+'%');
      else progress(mode === 'compress' ? '上传完成，工作台正在检查并压缩视频…' : '上传完成，正在检查原视频…');
    });
  }

  function storedName(name, ext) {
    return ext ? name.replace(/\.(mp4|mov|mkv|m4v|webm)$/i,'') +
      (ext.startsWith('.') ? ext : '.' + ext) : name;
  }

  window.PromoDeviceVideo = {
    upload, storedName,
    metadata: url => frameInfo(window.WorkbenchMediaPlayback.previewUrl(url)),
    remember(file, url) { originals.set(file, url); },
    async source(file) { return originals.get(file) || (await this.prepare(file)).source; },
    prepare(file, url = originals.get(file), info) {
      if (!prepared.has(file)) prepared.set(file, prepare(file, url, info).catch(error => {
        prepared.delete(file);
        throw error;
      }));
      return prepared.get(file);
    }
  };
})();
