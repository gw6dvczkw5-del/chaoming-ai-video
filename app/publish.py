#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional social-auto-upload CLI integration, configured with SAU_ROOT."""
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

SAU_ROOT = Path(os.environ.get("SAU_ROOT") or Path(__file__).resolve().parent.parent / "optional" / "social-auto-upload")
CLI = SAU_ROOT / "sau_cli.py"
VENV_PY = SAU_ROOT / ".venv" / "Scripts" / "python.exe"
COOKIES = SAU_ROOT / "cookies"

PLATFORMS = {
    "douyin": "抖音",
    "kuaishou": "快手",
    "xiaohongshu": "小红书",
    "bilibili": "B站",
    "tencent": "视频号",
    "baijiahao": "百家号",
    "weibo": "微博",
}

SCHEDULE_FMT = "%Y-%m-%d %H:%M"
LOG_KEEP = 400


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [发布] {msg}", flush=True)


def available():
    return {"root": str(SAU_ROOT), "cli": CLI.exists(), "python": VENV_PY.exists()}


def _python():
    return str(VENV_PY if VENV_PY.exists() else "python")


def list_accounts():
    """扫 cookies 目录，返回已登录过的账号。"""
    items = []
    if not COOKIES.exists():
        return items
    for f in sorted(COOKIES.glob("*.json")):
        name = f.stem
        for pid in PLATFORMS:
            if name.startswith(pid + "_"):
                account = name[len(pid) + 1:]
                try:
                    size = f.stat().st_size
                    mtime = f.stat().st_mtime
                except Exception:
                    size, mtime = 0, 0
                items.append({
                    "platform": pid, "platform_name": PLATFORMS[pid],
                    "account": account, "file": f.name, "bytes": size,
                    "updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                })
                break
    return items


def resolve_file(srv, value):
    if not value:
        return None
    p = Path(str(value))
    if not p.is_absolute():
        for base in (Path(srv.RESULTS), Path(srv.UPLOADS), Path(srv.ROOT)):
            cand = base / p
            if cand.exists():
                return cand
        return None
    return p if p.exists() else None


def _pump(job, proc, kind):
    """把子进程输出逐行塞进任务日志，顺带推断进度。"""
    logs = job.setdefault("logs", [])
    for raw in proc.stdout:
        line = (raw or "").rstrip()
        if not line:
            continue
        logs.append(line)
        if len(logs) > LOG_KEEP:
            del logs[:len(logs) - LOG_KEEP]
        low = line.lower()
        if any(k in line for k in ("上传", "uploading", "等待", "登录", "扫码")):
            job["message"] = line[:80]
        if kind == "login" and ("二维码" in line or "扫码" in line or "qrcode" in low):
            job["message"] = "请在弹出的浏览器里扫码登录"
            job["progress"] = max(job.get("progress", 5), 30)
        pct = None
        if "%" in line:
            import re
            m = re.search(r"(\d{1,3})\s*%", line)
            if m:
                pct = int(m.group(1))
        if pct is not None:
            job["progress"] = max(job.get("progress", 5), min(95, pct))


def run_cli(job, args, kind="task", timeout=1200):
    if not CLI.exists():
        return {"ok": False, "message": f"没找到 {CLI}，请确认开源项目路径"}
    cmd = [_python(), str(CLI)] + list(args)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    job.setdefault("logs", []).append("$ " + " ".join(str(c) for c in args))
    log("执行 " + " ".join(str(c) for c in args))
    try:
        proc = subprocess.Popen(cmd, cwd=str(SAU_ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        return {"ok": False, "message": f"启动失败：{exc}"}
    job["pid"] = proc.pid
    started = time.time()
    try:
        _pump(job, proc, kind)
        proc.wait(timeout=max(30, timeout))
    except subprocess.TimeoutExpired:
        proc.kill()
        return {"ok": False, "message": "执行超时，已强制结束"}
    except Exception as exc:
        try:
            proc.kill()
        except Exception:
            pass
        return {"ok": False, "message": f"执行中断：{exc}"}
    finally:
        job["pid"] = None
    took = round(time.time() - started, 1)
    if proc.returncode != 0:
        tail = " | ".join((job.get("logs") or [])[-3:])
        return {"ok": False, "message": f"退出码 {proc.returncode}：{tail[:200]}", "seconds": took}
    return {"ok": True, "seconds": took}


def build_upload_args(payload):
    platform = (payload.get("platform") or "douyin").lower()
    if platform not in PLATFORMS:
        return None, "不支持的平台"
    account = str(payload.get("account") or "").strip()
    if not account:
        return None, "请选择账号"
    target = payload.get("file") or payload.get("path")
    if not target:
        return None, "请选择要发布的视频"
    args = [platform, "upload-video", "--account", account, "--file", str(target)]
    title = str(payload.get("title") or "").strip()
    if not title:
        return None, "标题不能为空"
    args += ["--title", title[:60]]
    desc = str(payload.get("desc") or "").strip()
    if desc:
        args += ["--desc", desc[:800]]
    tags = payload.get("tags")
    if isinstance(tags, (list, tuple)):
        tags = ",".join([str(t).strip().lstrip("#") for t in tags if str(t).strip()])
    tags = str(tags or "").strip().lstrip("#")
    if tags:
        args += ["--tags", tags[:300]]
    schedule = str(payload.get("schedule") or "").strip()
    if schedule:
        # 统一成 %Y-%m-%d %H:%M，前端传 2026-11-06T18:00 也认
        schedule = schedule.replace("T", " ")
        if len(schedule) == 16:
            args += ["--schedule", schedule]
    thumb = payload.get("thumbnail")
    if thumb:
        args += ["--thumbnail", str(thumb)]
    return args, ""


def task_upload(srv, job, payload):
    target = resolve_file(srv, payload.get("file") or payload.get("path"))
    if target is None:
        return {"ok": False, "message": "找不到要发布的视频文件"}
    payload = dict(payload)
    payload["file"] = str(target)
    args, err = build_upload_args(payload)
    if err:
        return {"ok": False, "message": err}
    job["message"] = "正在打开浏览器并投稿"
    job["progress"] = 10
    res = run_cli(job, args, kind="upload",
                  timeout=int(payload.get("timeout") or 1200))
    if res.get("ok"):
        job["progress"] = 100
        return {"ok": True, "platform": payload.get("platform"),
                "account": payload.get("account"), "file": target.name,
                "seconds": res.get("seconds")}
    return {"ok": False, "message": res.get("message")}


def task_login(srv, job, payload):
    platform = (payload.get("platform") or "douyin").lower()
    account = str(payload.get("account") or "").strip()
    if not account:
        return {"ok": False, "message": "先给账号起个名字，比如 main"}
    job["message"] = "正在打开浏览器，请在窗口里扫码"
    job["progress"] = 10
    res = run_cli(job, [platform, "login", "--account", account, "--headed"],
                  kind="login", timeout=int(payload.get("timeout") or 600))
    if res.get("ok"):
        job["progress"] = 100
        return {"ok": True, "platform": platform, "account": account,
                "message": "登录完成，登录态已保存"}
    return {"ok": False, "message": res.get("message")}


def task_check(srv, job, payload):
    platform = (payload.get("platform") or "douyin").lower()
    account = str(payload.get("account") or "").strip()
    if not account:
        return {"ok": False, "message": "缺少账号名"}
    res = run_cli(job, [platform, "check", "--account", account], kind="check", timeout=300)
    if res.get("ok"):
        return {"ok": True, "message": "登录态有效"}
    return {"ok": False, "message": res.get("message") or "登录态已失效，需要重新扫码"}


def cancel(job):
    pid = job.get("pid")
    if not pid:
        return False
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except Exception:
        return False


def handle_post(srv, handler, payload):
    action = (payload.get("action") or "accounts").strip()
    if action == "accounts":
        return handler.send_data(200, {"ok": True, "items": list_accounts(),
                                       **available()})
    if action == "platforms":
        return handler.send_data(200, {"ok": True,
                                       "items": [{"id": k, "name": v} for k, v in PLATFORMS.items()]})
    if action in ("login", "check"):
        import taskqueue as tq
        kind = "publish-login" if action == "login" else "publish-check"
        job = tq.submit(srv, kind, {**payload, "action": action},
                          task_login if action == "login" else task_check,
                          title=("扫码登录 " + str(payload.get("account") or ""))[:40])
        return handler.send_data(200, {"ok": True, **job})
    if action == "upload":
        import taskqueue as tq
        job = tq.submit(srv, "publish-upload", payload, task_upload,
                          title=("发布 " + str(payload.get("title") or ""))[:40])
        return handler.send_data(200, {"ok": True, **job})
    return handler.send_data(400, {"ok": False, "message": "未知操作"})


def handle_get(srv, handler, path):
    if path == "/api/publish/accounts":
        return handler.send_data(200, {"ok": True, "items": list_accounts(), **available()})
    if path == "/api/publish/platforms":
        return handler.send_data(200, {"ok": True,
                                       "items": [{"id": k, "name": v} for k, v in PLATFORMS.items()]})
    return handler.send_data(404, {"ok": False, "message": "接口不存在"})
