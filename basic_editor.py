"""本地素材拼接。文件名、滤镜和输出参数均由程序生成。"""

import json
import math
from pathlib import Path
import subprocess
import unicodedata

MAX_COUNT = 12
MAX_SECONDS = 600
MAX_BYTES = 1024**3
FPS = 30
# 仅接受常见单文件容器，不接受播放列表和外部资源。
INPUT_OPTIONS = [
    "-protocol_whitelist", "file",
    "-format_whitelist", "mov,matroska,webm,mp3,wav,flac,ogg,aac",
]


class EditError(ValueError):
    """可直接显示给用户的简短说明。"""


def number(value, minimum, maximum, message):
    if (type(value) not in (float, int) or not minimum <= value <= maximum
            or not math.isfinite(value)):
        raise EditError(message)
    return value


def label(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise EditError(f"请将文字限制在 {limit} 个字符以内。")
    if any(unicodedata.category(c) in ("Cc", "Cs", "Zp", "Zl") for c in value):
        raise EditError("请使用单行文字。")
    # ASS 的样式和换行符只由下方排版函数产生。
    return value.strip().translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝"}))


def validate(spec):
    if not isinstance(spec, dict) or spec.get("layout") not in ("wide", "tall"):
        raise EditError("请选择横屏或竖屏。")
    if spec.get("fit") not in ("pad", "crop"):
        raise EditError("请选择画面适配方式。")
    clips = spec.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= MAX_COUNT:
        raise EditError(f"请添加 1 到 {MAX_COUNT} 个视频片段。")
    label(spec.get("title", ""), 24)
    for key in ("sound", "volume"):
        number(spec.get(key), 0, 100, "请把音量设在 0 到 100 之间。")
    total = 0
    sizes = []
    for i, clip in enumerate(clips, 1):
        if not isinstance(clip, dict):
            raise EditError("片段信息不完整。")
        msg = f"请检查第 {i} 段的起止时间，每段最短 0.1 秒。"
        start = number(clip.get("start"), 0, 86400, msg)
        end = number(clip.get("end"), 0, 86400, msg)
        if end - start < 0.099999:
            raise EditError(msg)
        total += round((end - start) * FPS)
        label(clip.get("caption", ""), 42)
        sizes.append(clip.get("size"))
    if total > MAX_SECONDS * FPS:
        raise EditError("拼接后时长请控制在 10 分钟以内。")
    if spec.get("music") is not None:
        sizes.append(spec["music"])
    if any(type(n) is not int or n <= 0 for n in sizes) or sum(sizes) > MAX_BYTES:
        raise EditError("文件不能为空，全部素材合计最多 1 GiB。")
    return sizes


def execute(args, folder, timeout, message):
    try:
        result = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=timeout, check=True)
    except subprocess.TimeoutExpired:
        raise EditError("处理超时，请缩短片段或更换素材。") from None
    except OSError:
        raise EditError("请确认 ffmpeg、ffprobe 已加入 PATH，且临时目录可写。") from None
    except subprocess.CalledProcessError:
        raise EditError(message) from None
    return result.stdout


def probe(folder, name):
    message = "无法读取素材，请使用本机可解码的普通视频或音频文件。"
    data = execute([
        "ffprobe", "-v", "error", *INPUT_OPTIONS, "-of", "json",
        "-show_entries", "format=duration:stream=codec_type,width,height,duration,index:stream_disposition=attached_pic",
        name,
    ], folder, 30, message)
    try:
        info = json.loads(data)
        streams = info.get("streams", [])
        video = next((s for s in streams if s["codec_type"] == "video"
                      and not s.get("disposition", {}).get("attached_pic")), None)
        audio = any(s["codec_type"] == "audio" for s in streams)
        duration = float((video or {}).get("duration", info.get("format", {}).get("duration")))
    except (ValueError, KeyError, TypeError):
        raise EditError(message) from None
    if video and not 0 < video.get("width", 0) * video.get("height", 0) <= 4096 * 2160:
        raise EditError("请选用分辨率不超过 4K 的视频。")
    return video, audio, number(duration, 0.001, 86400, message)


def stamp(frame):
    ticks = round(frame * 100 / FPS)
    seconds, fraction = divmod(ticks, 100)
    minutes, seconds = divmod(seconds, 60)
    return f"0:{minutes:02}:{seconds:02}.{fraction:02}"


def event(style, start, stop, text, columns):
    lines = [text[i:i + columns] for i in range(0, len(text), columns)]
    body = r"\N".join(lines)
    return f"Dialogue: 0,{stamp(start)},{stamp(stop)},{style},,0,0,0,,{body}"


def subtitles(folder, width, height, events):
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,Microsoft YaHei,54,&H00FFFFFF,&H00000000,&H00111215,&H50000000,-1,0,0,0,100,100,0,0,1,3,1,8,24,24,{height // 10},1
Style: Text,Microsoft YaHei,38,&H00FFFFFF,&H00000000,&H00111215,&H50000000,-1,0,0,0,100,100,0,0,1,2,1,2,24,24,{height // 9},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    (folder / "labels.ass").write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")


def render(folder: Path, spec: dict):
    """在调用方独享的临时目录中将顺序编号的素材合成一个 MP4。"""
    validate(spec)
    w, h = (1280, 720) if spec["layout"] == "wide" else (720, 1280)
    crop = spec["fit"] == "crop"
    sizing = ("increase:force_divisible_by=2,crop" if crop
              else "decrease:force_divisible_by=2,pad")
    position = "" if crop else ":(ow-iw)/2:(oh-ih)/2"
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_complex_threads", "2"]
    graph, videos, audio, events = [], [], [], []
    frames = 0
    for i, clip in enumerate(spec["clips"]):
        name = f"input{i}.bin"
        video, has_audio, duration = probe(folder, name)
        if video is None or clip["start"] >= duration or clip["end"] > duration + 0.1:
            raise EditError(f"第 {i + 1} 段缺少视频画面，或取段超出原片。")
        count = round((clip["end"] - clip["start"]) * FPS)
        seconds = count / FPS
        command.extend([*INPUT_OPTIONS, "-threads", "2", "-ss", str(clip["start"]),
                        "-t", f"{seconds:.6f}", "-i", name])
        graph.append(
            f"[{i}:{video['index']}]setpts=PTS-STARTPTS,fps={FPS},"
            f"scale={w}:{h}:force_original_aspect_ratio={sizing}={w}:{h}{position},"
            f"setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=1,"
            f"trim=end_frame={count},setpts=PTS-STARTPTS[v{i}]")
        videos.append(f"[v{i}]")
        if has_audio and spec["sound"]:
            # 原声按各自片段的位置混入，静音片段也计入偏移。
            graph.append(
                f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                f"atrim=duration={seconds:.6f},asetpts=PTS-STARTPTS,"
                f"volume={spec['sound']/100:.4f},adelay={frames * 1600}S:all=1[a{i}]")
            audio.append(f"[a{i}]")
        caption = label(clip.get("caption", ""), 42)
        if caption:
            events.append(event("Text", frames, frames + count, caption, 15 if w < h else 26))
        frames += count

    total = f"{frames / FPS:.6f}"
    title = label(spec.get("title", ""), 24)
    if title:
        events.append(event("Title", 0, min(frames, 3 * FPS), title, 11 if w < h else 19))
    text_filter = ""
    if events:
        subtitles(folder, w, h, events)
        text_filter = ",ass=labels.ass"
    graph.append("".join(videos) + f"concat=n={len(videos)}:v=1:a=0{text_filter}[out]")
    if spec.get("music") and spec["volume"]:
        i = len(videos)
        name = f"input{i}.bin"
        if not probe(folder, name)[1]:
            raise EditError("配乐文件没有可读取的音轨。")
        command.extend([*INPUT_OPTIONS, "-t", total, "-i", name])
        graph.append(f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                     f"asetpts=PTS-STARTPTS,volume={spec['volume']/100:.4f}[music]")
        audio.append("[music]")
    if audio:
        graph.append("".join(audio) + f"amix=inputs={len(audio)}:normalize=0,"
                     f"alimiter=limit=0.96:level=0:latency=1,atrim=duration={total}[sound]")
    command.extend(["-filter_complex", ";".join(graph), "-map", "[out]"])
    if audio:
        command.extend(["-map", "[sound]", "-c:a", "aac", "-b:a", "160k"])
    command.extend(["-map_metadata", "-1", "-map_chapters", "-1", "-t", total,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", "result.mp4"])
    execute(command, folder, 1800,
            "合成失败，请检查素材、临时空间及 FFmpeg 的 libx264、libass 支持。")
    result, _, actual = probe(folder, "result.mp4")
    if (not result or (result["width"], result["height"]) != (w, h)
            or abs(actual - frames / FPS) > 0.1):
        raise EditError("合成结果与所选画面或时长不符，请检查取段范围。")
    return folder / "result.mp4"
