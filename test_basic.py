"""只在临时目录内使用静音纯色视频，无网络及服务端口依赖。"""

import io
import json
from email.message import Message
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from basic_editor import EditError, label, probe, render, validate
from run import Editor, read_job


def job():
    return dict(layout="wide", fit="pad", sound=100, volume=25, title="店内一角",
                clips=[dict(start=0.2, end=0.8, size=2, caption="日光"),
                       dict(start=0, end=0.4, size=3, caption="窗前")])


class BasicTest(unittest.TestCase):
    def test_input_limits(self):
        for key, value in (("start", -1), ("end", 0.2), ("size", 2**31),
                           ("caption", "a\nb"), ("end", float("nan"))):
            with self.subTest(key=key), self.assertRaises(EditError):
                plan = job()
                plan["clips"][0][key] = value
                validate(plan)
        self.assertNotIn("\\", label(r"{\N}", 10))

    def test_local_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            meta = json.dumps(job()).encode()
            stream = meta + b"abcde"
            self.assertEqual(read_job(io.BytesIO(stream), len(stream), len(meta), folder), job())
            self.assertEqual((folder / "input0.bin").read_bytes(), b"ab")
            self.assertEqual((folder / "input1.bin").read_bytes(), b"cde")
            with self.assertRaises(EditError):
                read_job(io.BytesIO(stream), len(stream) - 1, len(meta), folder)

    def test_same_origin(self):
        handler = Editor.__new__(Editor)
        handler.server = type("LocalServer", (), dict(server_port=8834))
        handler.headers = Message()
        handler.headers["Host"] = "127.0.0.1:8834"
        self.assertTrue(handler.allowed())
        self.assertFalse(handler.allowed(post=True))
        handler.headers["Origin"] = "http://127.0.0.1:8834"
        self.assertTrue(handler.allowed(post=True))
        handler.headers["Sec-Fetch-Site"] = "cross-site"
        self.assertFalse(handler.allowed(post=True))
        del handler.headers["Sec-Fetch-Site"]
        handler.headers.replace_header("Origin", "http://127.0.0.1:8835")
        self.assertFalse(handler.allowed(post=True))
        handler.headers.replace_header("Host", "example.invalid:8834")
        self.assertFalse(handler.allowed())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 FFmpeg")
    def test_offline_render(self):
        for layout, fit, expected in [("wide", "pad", (1280, 720)), ("tall", "crop", (720, 1280))]:
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                plan = dict(job(), layout=layout, fit=fit)
                for i, color in enumerate(("red", "blue")):
                    file = folder / f"input{i}.bin"
                    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                                    "-i", f"color=c={color}:s=320x240:r=30:d=1",
                                    "-an", "-c:v", "libx264", "-f", "mp4", str(file)], check=True)
                    plan["clips"][i]["size"] = file.stat().st_size
                result = render(folder, plan)
                video, audio, duration = probe(folder, result.name)
                self.assertEqual((video["width"], video["height"]), expected)
                self.assertFalse(audio)
                self.assertAlmostEqual(duration, 1, delta=0.05)
                # 检查两个片段的顺序及画面中的浅色文字。
                for at, channel in [(0.2, 0), (0.8, 2)]:
                    pixels = subprocess.check_output([
                        "ffmpeg", "-v", "error", "-ss", str(at), "-i", str(result),
                        "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
                    center = (expected[0] * (expected[1] // 2) + expected[0] // 2) * 3
                    self.assertGreater(pixels[center + channel], 180)
                    green = pixels[1::3]
                    self.assertGreater(max(green[:len(green) // 2]), 160)
                    self.assertGreater(max(green[len(green) // 2:]), 160)


if __name__ == "__main__":
    unittest.main()
