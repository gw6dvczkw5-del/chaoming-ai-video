"use strict";

const $ = id => document.getElementById(id);
const clips = [];
const player = $("player");
const layout = () => document.querySelector('[name="layout"]:checked').value;
let selected = null;
let music = null;
let movie = null;

function status(text, error = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}

function refresh() {
  const seconds = clips.reduce((sum, c) => sum + Math.round((c.end-c.start)*30)/30, 0);
  $("stats").textContent = clips.length + " 段" + (clips.length ? " · " + seconds.toFixed(2) + " 秒" : "");
  $("format").textContent = layout() === "wide" ? "1280 × 720" : "720 × 1280";
  $("render").disabled = clips.length === 0;
  $("volume").disabled = !music;
  $("removeMusic").hidden = !music;
  $("musicName").textContent = music ? music.name : "请使用有权使用的音频。";
  $("pickMusic").textContent = music ? "更换配乐" : "＋ 添加自己的配乐";
  for (const key of ["volume", "sound"]) $(key + "Out").value = $(key).value + "%";
  $("hint").textContent = clips.length ? "点文件名预览原片，用箭头排序。标题、字幕和混音在合成后可见。"
    : "支持 MP4、MOV、M4V、WebM、MKV，最多 12 段。";
}

function invalidate() {
  if (movie) {
    URL.revokeObjectURL(movie);
    movie = null;
    $("save").hidden = true;
    $("save").removeAttribute("href");
    $("render").textContent = "合成预览";
    if (!selected) show(clips[0]);
  }
  status(clips.length ? "确认片段顺序和起止时间后，合成完整视频。" : "添加视频后即可合成预览。");
  refresh();
}

function show(clip) {
  selected = clip || null;
  const url = clip ? clip.url : movie;
  $("intro").hidden = Boolean(url);
  player.hidden = !url;
  player.pause();
  player.onloadedmetadata = null;
  if (url) {
    player.src = url;
    player.onloadedmetadata = () => {
      if (clip) player.currentTime = clip.start;
    };
  } else {
    player.removeAttribute("src");
    player.load();
  }
  $("mode").textContent = clip ? "原片 · " + clip.file.name : movie ? "成片预览" : "画面预览";
  for (const [i, row] of Array.from($("clips").children).entries()) {
    row.classList.toggle("active", clips[i] === selected);
  }
}

player.addEventListener("timeupdate", () => {
  if (selected && !player.paused && player.currentTime >= selected.end) player.pause();
});
player.addEventListener("play", () => {
  if (selected && (player.currentTime >= selected.end || player.currentTime < selected.start)) {
    player.currentTime = selected.start;
  }
});

function list() {
  $("clips").replaceChildren();
  clips.forEach((clip, i) => {
    const row = $("clipTemplate").content.firstElementChild.cloneNode(true);
    const field = key => row.querySelector("." + key);
    field("clipName").textContent = (i+1) + "  ·  " + clip.file.name + "  (" + clip.duration + " 秒)";
    field("clipName").onclick = () => show(clip);
    row.classList.toggle("active", clip === selected);
    for (const [key, offset] of [["up", -1], ["down", 1]]) {
      const target = i + offset;
      field(key).disabled = target < 0 || target >= clips.length;
      field(key).onclick = () => {
        [clips[i], clips[target]] = [clips[target], clips[i]];
        invalidate();
        list();
      };
    }
    field("remove").onclick = () => {
      clips.splice(i, 1);
      invalidate();
      if (selected === clip || !clips.length) show(clips[i] || clips.at(-1));
      URL.revokeObjectURL(clip.url);
      list();
    };
    for (const key of ["start", "end", "caption"]) {
      const input = field(key);
      input.value = clip[key];
      if (key !== "caption") input.max = clip.duration;
      input.oninput = () => {
        clip[key] = key === "caption" ? input.value : Number(input.value);
        field("end").setCustomValidity(clip.end - clip.start < 0.099999 ? "请至少保留 0.1 秒。" : "");
      };
      if (key === "start") input.onchange = () => {
        if (input.validity.valid) show(clip);
      };
    }
    $("clips").append(row);
  });
  refresh();
}

function loadVideo(file) {
  return new Promise((resolve, reject) => {
    const video = document.createElement("video");
    const url = URL.createObjectURL(file);
    const fail = () => finish(false);
    const timer = setTimeout(fail, 20000);
    function finish(ok) {
      clearTimeout(timer);
      const duration = Math.round(video.duration * 1000) / 1000;
      video.onerror = video.onloadedmetadata = null;
      video.removeAttribute("src");
      video.load();
      if (ok && Number.isFinite(duration) && duration >= 0.1 && duration <= 86400) {
        resolve({file, url, start: 0, end: duration, duration, caption: ""});
      } else {
        URL.revokeObjectURL(url);
        reject(new Error("浏览器无法读取“" + file.name + "”，请尝试 H.264 编码的 MP4 视频。"));
      }
    }
    video.preload = "metadata";
    video.onloadedmetadata = () => finish(video.videoWidth > 0);
    video.onerror = fail;
    video.src = url;
  });
}

async function addFiles(files) {
  if ($("panel").disabled || !files.length) return;
  if (clips.length + files.length > 12) return status("最多可添加 12 段视频。", true);
  $("panel").disabled = true;
  const added = [];
  try {
    status("正在读取视频信息…");
    for (const file of files) added.push(await loadVideo(file));
    clips.push(...added);
    invalidate();
    list();
    show(added[0]);
  } catch (error) {
    for (const clip of added) URL.revokeObjectURL(clip.url);
    status(error.message, true);
  } finally {
    $("panel").disabled = false;
  }
}

$("add").onclick = $("addFirst").onclick = () => $("files").click();
$("files").onchange = event => {
  const files = Array.from(event.target.files);
  event.target.value = "";
  addFiles(files);
};
window.ondragover = event => event.preventDefault();
window.ondrop = event => {
  event.preventDefault();
  addFiles(Array.from(event.dataTransfer.files));
};
$("pickMusic").onclick = () => $("music").click();
$("music").onchange = event => {
  if (event.target.files.length) music = event.target.files[0];
  event.target.value = "";
  invalidate();
};
$("removeMusic").onclick = () => {
  music = null;
  invalidate();
};
$("editor").oninput = event => {
  if (event.target.type !== "file") invalidate();
};

$("editor").onsubmit = async event => {
  event.preventDefault();
  if ($("panel").disabled || !clips.length) return;
  if (movie) return show(null);
  const files = clips.map(c => c.file);
  if (music) files.push(music);
  if (files.reduce((sum, f) => sum + f.size, 0) > 1024**3) {
    return status("全部素材合计最多 1 GiB。", true);
  }
  const job = {
    clips: clips.map(c => ({start: c.start, end: c.end, caption: c.caption, size: c.file.size})),
    layout: layout(), fit: $("fit").value, title: $("title").value,
    sound: Number($("sound").value), volume: Number($("volume").value), music: music?.size ?? null
  };
  const meta = new TextEncoder().encode(JSON.stringify(job));
  $("panel").disabled = true;
  $("render").textContent = "合成中…";
  status("正在本机处理，请保持页面打开。");
  player.pause();
  try {
    const result = await fetch("/render", {
      method: "POST",
      headers: {"X-Edit-Length": String(meta.length), "Content-Type": "application/octet-stream"},
      body: new Blob([meta, ...files])
    });
    if (!result.ok) return status(await result.text(), true);
    movie = URL.createObjectURL(await result.blob());
    show(null);
    $("save").href = movie;
    $("save").hidden = false;
    status("合成完成。请播放核对并下载保存。");
  } catch {
    status("未收到成片，请检查本机工作台是否仍在运行。", true);
  } finally {
    $("render").textContent = movie ? "查看成片" : "合成预览";
    $("panel").disabled = false;
  }
};
refresh();
