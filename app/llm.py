#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文案生成：把主题变成可直接朗读的口播稿、标题、话题标签。

只依赖标准库，接口按 OpenAI 兼容协议调用，所以方舟、百炼、DeepSeek、自建网关都能接。
Key 存在本机 app/llm_config.json，不出这台机器。
"""
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "llm_config.json"

DEFAULT = {
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "model": "qwen-plus",
    "api_key": "",
}

# 口播节奏：中文自然语速约 4 字/秒，工作台其他环节也用这个换算
CHARS_PER_SECOND = 4

SYSTEM = (
    "你是一位给商家写口播稿的编导，写给真人对着镜头说的话。"
    "必须口语化，短句，能一口气念完，不用书面语和排比。"
    "不编造没有提供的价格、优惠、资质和顾客评价。"
    "只输出 JSON，不要解释，不要代码块标记。"
)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] [文案] {msg}", flush=True)


def read_config():
    data = dict(DEFAULT)
    if CONFIG.exists():
        try:
            data.update(json.loads(CONFIG.read_text(encoding="utf-8")))
        except Exception:
            pass
    return data


def write_config(patch):
    data = read_config()
    for key in ("base_url", "model", "api_key"):
        if key in patch and isinstance(patch[key], str):
            data[key] = patch[key].strip()
    CONFIG.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def public_config():
    data = read_config()
    key = data.get("api_key") or ""
    return {
        "base_url": data.get("base_url") or "",
        "model": data.get("model") or "",
        "has_key": bool(key),
        "key_tail": ("…" + key[-4:]) if len(key) > 8 else "",
    }


def chat(messages, temperature=0.7, timeout=90, max_tokens=1600):
    cfg = read_config()
    if not cfg.get("api_key"):
        return {"ok": False, "message": "还没有配置大模型 Key，先到设置里填好再生成。"}
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base.startswith("http"):
        return {"ok": False, "message": "接口地址要以 http 开头"}
    url = base + "/chat/completions"
    payload = {"model": cfg.get("model"), "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": "Bearer " + cfg["api_key"], "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:300]
        except Exception:
            pass
        return {"ok": False, "message": f"接口返回 {exc.code}：{detail or exc.reason}"}
    except Exception as exc:
        return {"ok": False, "message": f"请求失败：{type(exc).__name__} {exc}"}
    try:
        text = data["choices"][0]["message"]["content"]
    except Exception:
        return {"ok": False, "message": "接口没有返回内容，检查模型名是否正确"}
    return {"ok": True, "text": text, "usage": data.get("usage") or {}}


def to_json(text):
    """模型偶尔会包一层代码块，容忍处理。"""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except Exception:
        m = re.search(r"\{.*\}", cleaned, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


def build_prompt(payload):
    topic = (payload.get("topic") or "").strip()
    industry = (payload.get("industry") or "").strip()
    audience = (payload.get("audience") or "").strip()
    style = (payload.get("style") or "自然真诚").strip()
    seconds = int(payload.get("seconds") or 30)
    facts = (payload.get("facts") or "").strip()
    reference = (payload.get("reference") or "").strip()
    platform = (payload.get("platform") or "抖音").strip()
    limit = max(20, seconds * CHARS_PER_SECOND)

    lines = [
        f"平台：{platform}",
        f"行业：{industry or '未指定'}",
        f"选题：{topic or '未指定'}",
        f"受众：{audience or '普通消费者'}",
        f"表达风格：{style}",
        f"时长：约 {seconds} 秒，正文控制在 {limit} 字以内",
    ]
    if facts:
        lines.append(f"必须用到的真实信息（不得改动、不得扩写）：{facts}")
    if reference:
        lines.append("下面是一条对标作品的口播文案，只借它的结构和节奏，不要抄句子：\n" + reference[:1200])
    lines.append(
        "请输出 JSON，字段如下：\n"
        '{"hook":"开场三秒的钩子，一句话","script":"可直接朗读的口播正文，不含标点以外的任何标注",'
        '"title":"标题，20 字以内","tags":["话题标签1","话题标签2","话题标签3"],'
        '"shots":["镜头建议1","镜头建议2","镜头建议3"],"cta":"结尾行动号召，一句话"}\n'
        "script 里不要写表情符号、不要写（停顿）这类提示、不要分段编号。"
    )
    return "\n".join(lines)


def generate(payload):
    prompt = build_prompt(payload)
    res = chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
    if not res.get("ok"):
        return res
    data = to_json(res["text"])
    if not isinstance(data, dict):
        return {"ok": True, "raw": res["text"], "parsed": False,
                "message": "模型没有按 JSON 返回，已给出原文，可手动取用"}
    script = str(data.get("script") or "").strip()
    return {"ok": True, "parsed": True, "data": data,
            "chars": len(re.sub(r"\s", "", script)),
            "seconds": round(len(re.sub(r"\s", "", script)) / CHARS_PER_SECOND, 1),
            "usage": res.get("usage") or {}}


def rewrite(payload):
    """把一条对标文案改写成自己的，保留结构换表达。"""
    source = (payload.get("source") or "").strip()
    if not source:
        return {"ok": False, "message": "缺少要改写的原文"}
    seconds = int(payload.get("seconds") or 30)
    limit = max(20, seconds * CHARS_PER_SECOND)
    note = (payload.get("note") or "").strip()
    prompt = (
        f"把下面这条口播文案改写成一条新的口播稿，控制 {limit} 字以内。\n"
        "保留它的信息结构和节奏，换掉所有具体句式和比喻，不要出现原句。\n"
        f"改写要求：{note or '换成我自己的表达，更口语'}\n"
        '输出 JSON：{"script":"改写后的口播","title":"标题","tags":["标签"]}\n\n原文：\n' + source[:2000]
    )
    res = chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
    if not res.get("ok"):
        return res
    data = to_json(res["text"]) or {}
    return {"ok": True, "data": data, "raw": res["text"]}


def handle_post(srv, handler, payload):
    action = (payload.get("action") or "generate").strip()

    if action == "config":
        write_config(payload)
        return handler.send_data(200, {"ok": True, **public_config()})

    if action == "config_get":
        return handler.send_data(200, {"ok": True, **public_config()})

    if action == "test":
        res = chat([{"role": "user", "content": "只回复两个字：可用"}], max_tokens=20, timeout=40)
        if res.get("ok"):
            return handler.send_data(200, {"ok": True, "message": "连通正常", "reply": res["text"][:40]})
        return handler.send_data(200, {"ok": False, "message": res.get("message")})

    if action == "rewrite":
        return handler.send_data(200, rewrite(payload))

    result = generate(payload)
    if result.get("ok"):
        log(f"生成完成 {result.get('chars')} 字 约 {result.get('seconds')} 秒")
    else:
        log("生成失败 " + str(result.get("message"))[:120])
    return handler.send_data(200 if result.get("ok") else 200, result)


def handle_get(srv, handler, path):
    if path == "/api/llm/config":
        return handler.send_data(200, {"ok": True, **public_config()})
    return handler.send_data(404, {"ok": False, "message": "接口不存在"})
