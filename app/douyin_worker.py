#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音单条视频解析子进程。

由 fetch.py 用带 patchright 的 Python 解释器拉起，结果以单行 JSON 打到 stdout。
之所以单独放一个进程，是因为主服务用的是系统标准库 Python，不装浏览器依赖。

用法：
    python douyin_worker.py "https://v.douyin.com/xxxx/"
输出：
    {"ok": true, "aweme_id": "...", "desc": "...", "duration_ms": 123,
     "width": 1080, "height": 1920, "urls": ["..."], "author": "...", "cover": "..."}
"""
import asyncio
import json
import re
import sys
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
WAIT_MS = 12000


def resolve_share(url: str) -> str:
    """短链跟到最终的视频地址，拿不到就原样返回。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    try:
        with opener.open(req, timeout=20) as resp:
            return resp.geturl()
    except Exception:
        return url


def video_id_of(text: str):
    m = re.search(r"/(?:video|note)/(\d{6,})", text) or re.search(r"modal_id=(\d{6,})", text)
    return m.group(1) if m else ""


async def grab(target_url: str):
    from patchright.async_api import async_playwright

    detail = {"data": None}
    captured = {"urls": []}

    async def consume(resp):
        u = resp.url
        try:
            if "/aweme/v1/web/aweme/detail/" in u and detail["data"] is None:
                detail["data"] = await resp.json()
            elif ("mime_type=video" in u or "/aweme/v1/play" in u) and u not in captured["urls"]:
                captured["urls"].append(u)
        except Exception:
            pass

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True,
                                          args=["--disable-blink-features=AutomationControlled",
                                                "--mute-audio"])
        ctx = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=UA,
            locale="zh-CN",
            extra_http_headers={"Referer": "https://www.douyin.com/"},
        )
        page = await ctx.new_page()
        page.on("response", lambda r: asyncio.create_task(consume(r)))
        try:
            await page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        for _ in range(WAIT_MS // 500):
            if detail["data"]:
                break
            await page.wait_for_timeout(500)
        await page.wait_for_timeout(800)
        await browser.close()

    return detail["data"], captured["urls"]


def parse(data: dict):
    aweme = (data or {}).get("aweme_detail") or {}
    if not aweme:
        return {"ok": False, "message": "未拿到视频详情，可能是私密作品、已删除，或触发了风控"}
    video = aweme.get("video") or {}
    play = video.get("play_addr") or {}
    urls = [u for u in (play.get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
    if not urls:
        return {"ok": False, "message": "视频没有可用的播放地址"}
    cover = ""
    for key in ("cover", "origin_cover", "dynamic_cover"):
        item = video.get(key) or {}
        lst = item.get("url_list") or []
        if lst:
            cover = lst[0]
            break
    author = ((aweme.get("author") or {}).get("nickname") or "").strip()
    stats = aweme.get("statistics") or {}
    return {
        "ok": True,
        "aweme_id": str(aweme.get("aweme_id") or ""),
        "desc": (aweme.get("desc") or "").strip(),
        "duration_ms": int(video.get("duration") or 0),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "urls": urls,
        "author": author,
        "cover": cover,
        "digg": stats.get("digg_count"),
        "comment": stats.get("comment_count"),
    }


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "message": "缺少链接参数"}, ensure_ascii=False))
        return
    raw = sys.argv[1].strip()
    final = resolve_share(raw) if "douyin.com" in raw else raw
    vid = video_id_of(final) or video_id_of(raw)
    target = f"https://www.douyin.com/video/{vid}" if vid else final
    try:
        data, media = asyncio.run(grab(target))
    except Exception as exc:
        print(json.dumps({"ok": False, "message": f"浏览器解析失败：{exc}"}, ensure_ascii=False))
        return
    result = parse(data)
    if not result.get("ok") and media:
        result = {"ok": True, "aweme_id": vid, "desc": "", "duration_ms": 0,
                  "width": 0, "height": 0, "urls": media, "author": "", "cover": "",
                  "fallback": "detail"}
    result["final_url"] = target
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
