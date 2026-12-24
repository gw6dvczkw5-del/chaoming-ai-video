(() => {
  'use strict';
  function send(url, file, mode = 'original', progress = () => {}) {
    if (!file.size) throw Error('文件为空。');
    if (file.size > 2 * 1024 ** 3) throw Error('单段原视频最多支持 2 GB。');
    if (!/\.(mp4|mov|mkv|m4v|webm)$/i.test(file.name)) throw Error('请选择 MP4、MOV、M4V、MKV 或 WebM 视频。');
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST',url);
      xhr.responseType = 'json';
      xhr.setRequestHeader('Content-Type','application/octet-stream');
      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.loaded < event.total)
          progress({phase:'uploading',percent:Math.floor(event.loaded * 100 / event.total)});
      };
      xhr.upload.onload = () => progress({phase:'processing',percent:null,mode});
      xhr.onload = () => {
        const result = xhr.response;
        if (xhr.status < 200 || xhr.status >= 300 || !result?.ok) {
          reject(Error(result?.message || result?.error || '上传失败（' + xhr.status + '），请重试。'));
        } else resolve(result);
      };
      xhr.onerror = xhr.onabort = () => reject(Error('上传连接中断，请核对素材后重试。'));
      progress({phase:'uploading',percent:0});
      xhr.send(file);
    });
  }
  window.PromoVideoUpload = {send};
})();
