#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务队列：限并发、失败重试、断点续看、可取消。

为什么不用标准库 queue 做模块名：本文件所在目录在 sys.path 第一位，
一旦起名 queue.py 会顶掉标准库，concurrent.futures 这类间接依赖 stdlib queue
的模块会直接崩。所以叫 taskqueue。

并发策略按任务类型分配：
  渲染 1 个   —— ffmpeg 吃满 CPU，多了反而互相拖慢
  封面 2 个   —— 纯 Pillow，很快
  发布 1 个   —— 同时开两个浏览器容易打架
  采集 2 个   —— 网络等待为主
"""
import hashlib
import json
import threading
import time
import uuid
from pathlib import Path

KINDS = {
    "render":          {"label": "渲染", "concurrency": 1, "retry": 1},
    "cover":           {"label": "封面", "concurrency": 2, "retry": 1},
    "publish-upload":  {"label": "发布", "concurrency": 1, "retry": 0},
    "publish-login":   {"label": "扫码登录", "concurrency": 1, "retry": 0},
    "publish-check":   {"label": "登录检测", "concurrency": 2, "retry": 0},
    "fetch":           {"label": "采集", "concurrency": 2, "retry": 1},
}

LOG_KEEP = 300
STATE_FILE = "queue_state.json"

# 任务类型到函数的固定绑定。进程重启后队列里的旧任务靠它才能重试，
# 否则只能提示用户重新提交。
BINDINGS = {}


def register(kind, fn):
    BINDINGS[kind] = fn

_lock = threading.RLock()
_cond = threading.Condition(_lock)
_workers = {}
_pending = []
_running = {}
_state = None


class _Ctx:
    """把 srv 与状态文件路径绑在一起，避免每个函数都传一堆参数。"""
    def __init__(self, srv):
        self.srv = srv
        self.jobs = srv.JOBS
        self.path = Path(srv.ROOT) / STATE_FILE
        self.fn_cache = {}


def _ctx(srv):
    global _state
    if _state is None:
        _state = _Ctx(srv)
        _load()
    return _state


def _load():
    ctx = _state
    if not ctx.path.exists():
        return
    try:
        data = json.loads(ctx.path.read_text(encoding="utf-8"))
    except Exception:
        return
    for item in data.get("jobs") or []:
        job_id = item.get("id")
        if not job_id:
            continue
        status = item.get("status")
        if status in ("running", "queued"):
            status = "interrupted"
            item["message"] = "服务重启时中断，可点重试"
        item["status"] = status
        item.setdefault("logs", [])
        ctx.jobs[job_id] = item


def _save():
    ctx = _state
    if not ctx:
        return
    items = []
    for job in ctx.jobs.values():
        if job.get("transient"):
            continue
        items.append({
            "id": job.get("id"), "kind": job.get("kind"), "title": job.get("title"),
            "status": job.get("status"), "progress": job.get("progress"),
            "message": job.get("message"), "attempts": job.get("attempts", 0),
            "max_attempts": job.get("max_attempts", 1),
            "created": job.get("created"), "updated": job.get("updated"),
            "payload": job.get("payload") or {}, "result": job.get("result"),
            "sig": job.get("sig"),
            "logs": (job.get("logs") or [])[-80:],
        })
    try:
        ctx.path.write_text(json.dumps({"jobs": items[-120:]}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    except Exception:
        pass


def _touch(job, save=False):
    job["updated"] = time.time()
    if save:
        _save()


def snapshot(job):
    available = None
    result = job.get('result') or {}
    url = result.get('url') if isinstance(result, dict) else None
    if _state and isinstance(url,str) and url.startswith(('/results/','/uploads/')):
        candidate=(Path(_state.srv.ROOT)/url.lstrip('/')).resolve()
        available=candidate.is_relative_to(Path(_state.srv.ROOT).resolve()) and candidate.is_file()
    return {
        'artifact_available':available,
        "id": job.get("id"), "kind": job.get("kind"),
        "kind_label": KINDS.get(job.get("kind"), {}).get("label", job.get("kind")),
        "title": job.get("title"), "status": job.get("status"),
        "progress": job.get("progress", 0), "message": job.get("message"),
        "result": job.get("result"), "error": job.get("error"),
        "attempts": job.get("attempts", 0), "max_attempts": job.get("max_attempts", 1),
        "created": job.get("created"), "updated": job.get("updated"),
        "logs": (job.get("logs") or [])[-60:],
    }


def _signature(kind, payload):
    """同一类型同一份参数，短时间内重复提交视为一次。

    防的是双击、浏览器重发、脚本重试这类重复请求：
    渲染重复只是浪费时间，投稿重复就是发出两条一样的视频。
    """
    try:
        body = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        body = str(payload)
    # 用稳定摘要而不是内置 hash，后者每个进程加盐，跨进程对不上
    return kind + "|" + hashlib.sha1(body.encode("utf-8", "ignore")).hexdigest()[:16]


def submit(srv, kind, payload, fn, title="", transient=False, dedupe=30):
    """把一个可调用对象排进队列，立刻返回任务快照。"""
    ctx = _ctx(srv)
    if kind not in KINDS:
        kind = "render"
    sig = _signature(kind, payload)
    now = time.time()
    with _lock:
        if dedupe:
            for job in ctx.jobs.values():
                if (job.get("sig") == sig and job.get("status") in ("queued", "running", "completed")
                        and now - (job.get("created") or 0) < dedupe):
                    print(f"[queue] 重复提交合并到 {job['id']}", flush=True)
                    return snapshot(job)
    job_id = kind.replace("-", "")[:6] + "-" + uuid.uuid4().hex[:8]
    attempts = 1 + int(KINDS[kind].get("retry", 0))
    job = {
        "id": job_id, "kind": kind, "title": title or KINDS[kind]["label"],
        "status": "queued", "progress": 0, "message": "排队中",
        "attempts": 0, "max_attempts": attempts, "created": time.time(),
        "updated": time.time(), "payload": payload, "logs": [],
        "transient": transient, "sig": sig,
    }
    with _lock:
        ctx.jobs[job_id] = job
        _pending.append({"id": job_id, "fn": fn})
        _save()
        _cond.notify_all()
        _ensure_worker(kind)
    ctx.fn_cache[job_id] = fn
    return snapshot(job)


def _ensure_worker(kind):
    """每种类型一个调度线程，只负责在自己名额内取活。"""
    w = _workers.get(kind)
    if w and w.is_alive():
        return
    t = threading.Thread(target=_worker_loop, args=(kind,), daemon=True, name="q-" + kind)
    _workers[kind] = t
    t.start()


def _worker_loop(kind):
    ctx = _state
    limit = int(KINDS.get(kind, {}).get("concurrency", 1))
    while True:
        item = None
        with _cond:
            while True:
                active = sum(1 for j in ctx.jobs.values()
                             if j.get("kind") == kind and j.get("status") == "running")
                idx = next((i for i, p in enumerate(_pending)
                            if ctx.jobs.get(p["id"], {}).get("kind") == kind), None)
                if idx is not None and active < limit:
                    item = _pending.pop(idx)
                    break
                _cond.wait(timeout=2.0)
        job = ctx.jobs.get(item["id"])
        if not job:
            continue
        _run_one(ctx, job, item["fn"])


def _run_one(ctx, job, fn):
    job["status"] = "running"
    job["attempts"] = int(job.get("attempts", 0)) + 1
    job["message"] = "开始执行"
    job["progress"] = max(2, job.get("progress") or 2)
    _touch(job, save=True)
    started = time.time()
    result, error = None, ""
    try:
        result = fn(ctx.srv, job, job.get("payload") or {})
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        job.setdefault("logs", []).append("[异常] " + error)
    took = round(time.time() - started, 1)
    ok = bool(result and result.get("ok"))

    if ok:
        job["status"] = "completed"
        job["progress"] = 100
        job["result"] = result
        job["message"] = result.get("message") or "完成"
        job["error"] = ""
        _touch(job, save=True)
        print(f"[queue] {job['kind']} {job['id']} 完成，用时 {took}s", flush=True)
        return

    message = error or (result or {}).get("message") or "执行失败"
    job["error"] = message
    can_retry = job.get("attempts", 0) < job.get("max_attempts", 1)
    if can_retry and not job.get("canceled"):
        job["status"] = "queued"
        job["message"] = f"第 {job['attempts']} 次失败，{3} 秒后重试：{message[:60]}"
        job.setdefault("logs", []).append("[重试] " + message[:200])
        _touch(job, save=True)
        def requeue():
            time.sleep(3)
            with _cond:
                _pending.append({"id": job["id"], "fn": fn})
                _cond.notify_all()
        threading.Thread(target=requeue, daemon=True).start()
        return

    job["status"] = "canceled" if job.get("canceled") else "failed"
    job["message"] = message
    job["progress"] = 100
    _touch(job, save=True)
    print(f"[queue] {job['kind']} {job['id']} 失败：{message[:120]}", flush=True)


def list_jobs(srv, limit=60, kind=None):
    ctx = _ctx(srv)
    with _lock:
        items = [j for j in ctx.jobs.values() if not kind or j.get("kind") == kind]
    items.sort(key=lambda j: j.get("created") or 0, reverse=True)
    active = sum(1 for j in items if j.get("status") in ("running", "queued"))
    return {"ok": True, "items": [snapshot(j) for j in items[:limit]],
            "active": active, "kinds": [{"id": k, **v} for k, v in KINDS.items()]}


def get(srv, job_id):
    ctx = _ctx(srv)
    job = ctx.jobs.get(job_id)
    return snapshot(job) if job else None


def cancel(srv, job_id):
    ctx = _ctx(srv)
    job = ctx.jobs.get(job_id)
    if not job:
        return {"ok": False, "message": "任务不存在"}
    if job.get("status") in ("completed", "failed", "canceled"):
        return {"ok": False, "message": "任务已结束"}
    job["canceled"] = True
    with _lock:
        _pending[:] = [p for p in _pending if p["id"] != job_id]
    killed = False
    try:
        import publish
        killed = publish.cancel(job)
    except Exception:
        pass
    if not killed and job.get("pid"):
        import subprocess
        try:
            subprocess.run(["taskkill", "/PID", str(job["pid"]), "/T", "/F"],
                           capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            killed = True
        except Exception:
            pass
    job["status"] = "canceled"
    job["message"] = "已取消"
    _touch(job, save=True)
    return {"ok": True, "killed": killed, **snapshot(job)}


def retry(srv, job_id):
    ctx = _ctx(srv)
    job = ctx.jobs.get(job_id)
    if not job:
        return {"ok": False, "message": "任务不存在"}
    if job.get("status") in ("running", "queued"):
        return {"ok": False, "message": "任务正在跑"}
    fn = ctx.fn_cache.get(job_id)
    if not fn:
        # 重启后缓存丢了，按任务类型重新绑定
        try:
            if job.get("kind") in {"promo-cosy-tts", "promo-minimax-tts"}:
                import creator  # registers the private promo narration worker
            else:
                import studio  # noqa: F401  导入即注册
        except Exception:
            pass
        fn = BINDINGS.get(job.get("kind"))
    if not fn:
        return {"ok": False, "message": "这个任务在当前版本里没有对应的执行函数，请重新提交"}
    ctx.fn_cache[job_id] = fn
    job.update(status="queued", progress=0, message="重新排队", error="",
               attempts=0, canceled=False, result=None)
    with _cond:
        _pending.append({"id": job_id, "fn": fn})
        _save()
        _cond.notify_all()
        _ensure_worker(job.get("kind"))
    return {"ok": True, **snapshot(job)}


def clear(srv, keep_active=True):
    ctx = _ctx(srv)
    with _lock:
        for jid in [j["id"] for j in ctx.jobs.values()
                    if j.get("status") in ("completed", "failed", "canceled", "interrupted")]:
            ctx.jobs.pop(jid, None)
        _save()
    return {"ok": True}


def handle_post(srv, handler, payload):
    action = (payload.get("action") or "list").strip()
    if action == "list":
        return handler.send_data(200, list_jobs(srv, int(payload.get("limit") or 60),
                                                payload.get("kind")))
    if action == "cancel":
        return handler.send_data(200, cancel(srv, payload.get("id")))
    if action == "retry":
        return handler.send_data(200, retry(srv, payload.get("id")))
    if action == "clear":
        return handler.send_data(200, clear(srv))
    if action == "get":
        snap = get(srv, payload.get("id"))
        if snap is None:
            return handler.send_data(404, {"ok": False, "message": "任务不存在"})
        return handler.send_data(200, {"ok": True, **snap})
    return handler.send_data(400, {"ok": False, "message": "未知操作"})


def handle_get(srv, handler, path):
    if path == "/api/queue/list":
        return handler.send_data(200, list_jobs(srv))
    if path.startswith("/api/queue/job/"):
        snap = get(srv, path.rsplit("/", 1)[-1])
        if snap is None:
            return handler.send_data(404, {"ok": False, "message": "任务不存在"})
        return handler.send_data(200, {"ok": True, **snap})
    return handler.send_data(404, {"ok": False, "message": "接口不存在"})
