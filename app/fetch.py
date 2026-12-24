#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""素材采集：把抖音链接变成本地 mp4，并顺手把文案、时长、作者一起存下来。

解析要浏览器，走 douyin_worker.py 子进程（需要带 patchright 的解释器）；
下载用标准库，主服务不引入新依赖。
"""
import json
import sys
import os
import re
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "douyin_worker.py"

# 带浏览器依赖的解释器。允许用环境变量覆盖，默认使用当前 Python。
PYTHON_CANDIDATES = [
    os.environ.get("FETCH_PYTHON", ""),
    sys.executable,
]


def fetch_python():
    for item in PYTHON_CANDIDATES:
        if item and Path(item).exists():
            return item
    return ""


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [采集] {msg}", flush=True)


def parse_link(text):
    """从一段分享文案里挖出链接。"""
    text = (text or "").strip()
    m = re.search(r"https?://v\.douyin\.com/[A-Za-z0-9_\-]+", text)
    if m:
        return m.group(0)
    m = re.search(r"https?://(?:www\.)?douyin\.com/[^\s\"'<>]+", text)
    if m:
        return m.group(0)
    return text


def run_worker(url, timeout=150):
    py = fetch_python()
    if not py:
        return {"ok": False, "message": "没找到带浏览器依赖的 Python，请检查 FETCH_PYTHON，"
                                       "或在环境变量 FETCH_PYTHON 里指定解释器路径。"}
    try:
        proc = subprocess.run([py, str(WORKER), url], capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "解析超时，可能页面加载过慢或触发风控，稍后重试"}
    raw = (proc.stdout or b"").decode("utf-8", "ignore").strip()
    line = ""
    for item in raw.splitlines():
        item = item.strip()
        if item.startswith("{"):
            line = item
    if not line:
        tail = (proc.stderr or b"").decode("utf-8", "ignore").strip()[-400:]
        return {"ok": False, "message": "解析没有返回结果。" + (f"底层信息：{tail}" if tail else "")}
    try:
        return json.loads(line)
    except Exception:
        return {"ok": False, "message": "解析结果格式异常"}


def download(urls, target, on_progress=None, referer="https://www.douyin.com/"):
    """按顺序试每个地址，第一个能通的就下完。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last_error = ""
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
            with opener.open(req, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                tmp = target.with_suffix(target.suffix + ".part")
                with open(tmp, "wb") as fp:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        fp.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            on_progress(done, total)
                if done < 1024:
                    tmp.unlink(missing_ok=True)
                    last_error = "文件过小，可能是风控页"
                    continue
                tmp.replace(target)
                return True, done, ""
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            continue
    return False, 0, last_error


def task_fetch(srv, job_id, raw_link):
    jobs = srv.JOBS
    job = jobs.setdefault(job_id, {})
    job.update(status="running", progress=5, message="正在解析链接")

    link = parse_link(raw_link)
    info = run_worker(link)
    if not info.get("ok"):
        job.update(status="failed", progress=100, message=info.get("message") or "解析失败")
        return

    job.update(progress=20, message="解析完成，开始下载")
    name = "fetch-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4] + ".mp4"
    target = Path(srv.UPLOADS) / name

    def on_progress(done, total):
        if total > 0:
            job["progress"] = 20 + int(done * 75 / total)
            job["message"] = f"下载中 {done // 1048576}MB / {total // 1048576}MB"
        else:
            job["message"] = f"下载中 {done // 1048576}MB"

    ok, size, err = download(info.get("urls") or [], target, on_progress)
    if not ok:
        job.update(status="failed", progress=100, message="下载失败：" + (err or "地址不可用"))
        return

    meta = {
        "file": name,
        "path": str(target),
        "url": "/uploads/" + name,
        "desc": info.get("desc") or "",
        "author": info.get("author") or "",
        "duration_ms": info.get("duration_ms") or 0,
        "width": info.get("width") or 0,
        "height": info.get("height") or 0,
        "aweme_id": info.get("aweme_id") or "",
        "cover": info.get("cover") or "",
        "digg": info.get("digg"),
        "comment": info.get("comment"),
        "bytes": size,
        "fetched_at": time.time(),
    }
    # 元信息落盘，文案改写和成片环节直接读，不必再解析一次
    side = target.with_suffix(".json")
    side.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    index = Path(srv.UPLOADS) / "fetch_index.json"
    try:
        items = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
    except Exception:
        items = []
    items = [i for i in items if i.get("file") != name]
    items.insert(0, {k: meta[k] for k in ("file", "url", "desc", "author", "duration_ms", "bytes", "fetched_at")})
    index.write_text(json.dumps(items[:100], ensure_ascii=False, indent=1), encoding="utf-8")

    job.update(status="completed", progress=100, message="采集完成", result=meta)
    log(f"采集完成 {name} ({size // 1024} KB) {meta['desc'][:40]}")


def handle_post(srv, handler, payload):
    if payload.get("action") == "list":
        index = Path(srv.UPLOADS) / "fetch_index.json"
        try:
            items = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
        except Exception:
            items = []
        return handler.send_data(200, {"ok": True, "items": items})

    link = payload.get("url") or payload.get("text") or ""
    if not link.strip():
        return handler.send_data(400, {"ok": False, "message": "请先粘贴抖音链接"})
    if "douyin.com" not in link:
        return handler.send_data(400, {"ok": False, "message": "目前只支持抖音链接"})

    job_id = "fetch-" + uuid.uuid4().hex[:8]
    srv.JOBS[job_id] = {"status": "queued", "progress": 0, "message": "已进入采集队列"}
    threading.Thread(target=task_fetch, args=(srv, job_id, link), daemon=True).start()
    return handler.send_data(200, {"ok": True, "job_id": job_id, "status": "/api/status/" + job_id})
