#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作台统一入口：渲染、封面、发布、采集都从这里进队列。

server.py 只保留原有的口播主流程，新能力全部收在这个模块里，
以后再加功能只动这里，不碰主服务。
"""
import time
from pathlib import Path

import cover
import publish
import render
import taskqueue
import textfx
import wanggan


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [工作台] {msg}", flush=True)


# ---------------------------------------------------------------- 任务体

def task_render(srv, job, payload):
    rj = render.RenderJob(srv, payload, job)
    try:
        result = rj.run()
    except Exception:
        rj.cleanup()
        raise
    if result.get("ok"):
        rj.cleanup()
    else:
        # 失败时保留临时目录，方便查 cmd.json 与字幕文件
        job.setdefault("logs", []).append("[调试] 临时目录 " + str(rj.tmp))
    return result


def task_cover(srv, job, payload):
    job["message"] = "正在生成封面"
    job["progress"] = 30
    result = cover.render(srv, payload)
    if result.get("ok"):
        job["progress"] = 100
    return result


def task_fetch(srv, job, payload):
    import fetch
    link = payload.get("url") or payload.get("text") or ""
    fetch.task_fetch(srv, job["id"], link)
    if job.get("status") == "failed":
        return {"ok": False, "message": job.get("message") or "采集失败"}
    return {"ok": True, "result": job.get("result") or {}}


# 队列靠这张表在服务重启后仍能把旧任务重新跑起来
taskqueue.register("render", task_render)
taskqueue.register("cover", task_cover)
taskqueue.register("fetch", task_fetch)


# ---------------------------------------------------------------- 选项

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


def bgm_list(srv):
    import music_catalog
    folder = Path(srv.UPLOADS) / "bgm"
    items = [{"file": "music-preset:" + track["id"], "name": track["name"],
              "scene": track["scene"], "preview_url": track["preview_url"]}
             for track in music_catalog.list_presets(include_operator=True)["tracks"]]
    if folder.exists():
        for f in sorted(folder.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
            if f.suffix.lower() in AUDIO_EXT:
                try:
                    items.append({"file": f.relative_to(Path(srv.ROOT)).as_posix(),
                                  "name": f.name, "bytes": f.stat().st_size})
                except Exception:
                    continue
    return items


def options(srv):
    return {
        "ok": True,
        "layouts": render.list_layouts(),
        "effects": textfx.list_effects(),
        "ratios": [{"id": k, "w": v[0], "h": v[1]} for k, v in render.RATIOS.items()],
        "cover_templates": cover.templates(),
        "cover_config": cover.public_config(),
        "wanggan": wanggan.templates(),
        "bgm": bgm_list(srv),
        "publish": {"platforms": [{"id": k, "name": v} for k, v in publish.PLATFORMS.items()],
                    "accounts": publish.list_accounts(),
                    **publish.available()},
        "caption_positions": [{"id": k, "name": v} for k, v in
                              {"low": "低", "mid": "中", "high": "高"}.items()],
        "text_positions": [{"id": k, "name": v} for k, v in
                           {"top": "顶部", "center": "居中", "bottom": "偏下"}.items()],
    }


def recent(srv, limit=30):
    """最近产出的成片与封面，供界面直接挑选。"""
    out = []
    results = Path(srv.RESULTS)
    for f in sorted(results.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        out.append({"kind": "video", "file": f.name, "url": "/results/" + f.name,
                    "bytes": f.stat().st_size,
                    "time": time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime))})
    covers_dir = results / "covers"
    if covers_dir.exists():
        for f in sorted(covers_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            out.append({"kind": "cover", "file": f.name, "url": "/results/covers/" + f.name,
                        "bytes": f.stat().st_size,
                        "time": time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime))})
    return {"ok": True, "items": out}


def sources(srv):
    """可选的素材：采集下来的视频 + 手工上传的目录。"""
    items = []
    uploads = Path(srv.UPLOADS)
    index = uploads / "fetch_index.json"
    if index.exists():
        try:
            import json
            for row in json.loads(index.read_text(encoding="utf-8")):
                items.append({"file": row.get("file"), "url": row.get("url"),
                              "desc": (row.get("desc") or "")[:40],
                              "duration": round((row.get("duration_ms") or 0) / 1000, 1),
                              "author": row.get("author") or ""})
        except Exception:
            pass
    for f in sorted(uploads.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
        if any(i["file"] == f.name for i in items):
            continue
        items.append({"file": f.name, "url": "/uploads/" + f.name, "desc": "", "duration": 0, "author": ""})
    return {"ok": True, "items": items}


# ---------------------------------------------------------------- 路由

def handle_post(srv, handler, payload):
    action = (payload.get("action") or "options").strip()

    if action == "render":
        if not (payload.get("main") or "").strip():
            return handler.send_data(400, {"ok": False, "message": "先选一段主素材"})
        job = taskqueue.submit(srv, "render", payload, task_render,
                               title=("渲染 " + str(payload.get("layout") or "full"))[:40])
        return handler.send_data(200, {"ok": True, **job})

    if action == "cover":
        job = taskqueue.submit(srv, "cover", payload, task_cover,
                               title=("封面 " + str(payload.get("template") or ""))[:40])
        return handler.send_data(200, {"ok": True, **job})

    if action == "fetch":
        import fetch
        link = (payload.get("url") or payload.get("text") or "").strip()
        if not link:
            return handler.send_data(400, {"ok": False, "message": "请先粘贴抖音链接"})
        if "douyin.com" not in link and "http" in link:
            return handler.send_data(400, {"ok": False, "message": "目前只支持抖音链接"})
        job = taskqueue.submit(srv, "fetch", payload, task_fetch, title="采集素材")
        return handler.send_data(200, {"ok": True, **job})

    if action == "options":
        return handler.send_data(200, options(srv))

    if action == "recent":
        return handler.send_data(200, recent(srv))

    if action == "sources":
        return handler.send_data(200, sources(srv))

    if action == "cover_config":
        if any(k in payload for k in ("ark_api_key", "model", "ai_size")):
            cover.write_config(payload)
        return handler.send_data(200, {"ok": True, **cover.public_config()})

    return handler.send_data(400, {"ok": False, "message": "未知操作"})


def handle_get(srv, handler, path):
    if path == "/api/studio/options":
        return handler.send_data(200, options(srv))
    if path == "/api/studio/recent":
        return handler.send_data(200, recent(srv))
    if path == "/api/studio/sources":
        return handler.send_data(200, sources(srv))
    if path in ("/studio", "/studio.html"):
        return handler.serve(Path(srv.STATIC) / "studio.html")
    return handler.send_data(404, {"ok": False, "message": "接口不存在"})
