"""朝明AI 商家视频工作台 · 免费基础版"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
import threading

from basic_editor import EditError, MAX_BYTES, render, validate

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
BUSY = threading.Lock()


def read_job(stream, length, header, directory):
    """读取一个有界 JSON 描述及顺序排列的原始文件，不使用客户端路径。"""
    if not (0 < header <= 32768 and header < length <= MAX_BYTES + header):
        raise EditError("文件过大或请求不完整。")
    try:
        job = json.loads(stream.read(header).decode("utf-8"))
    except (ValueError, RecursionError):
        raise EditError("无法读取剪辑信息。") from None
    sizes = validate(job)
    if sum(sizes) + header != length:
        raise EditError("文件大小与剪辑信息不符。")
    for index, size in enumerate(sizes):
        with (directory / f"input{index}.bin").open("xb") as target:
            while size:
                chunk = stream.read(min(1024 * 1024, size))
                if not chunk:
                    raise EditError("文件传输中断。")
                target.write(chunk)
                size -= len(chunk)
    return job


class Editor(BaseHTTPRequestHandler):
    server_version = "ChaomingBasic"
    timeout = 90

    def log_message(self, *args):
        pass

    def allowed(self, post=False):
        host = f"127.0.0.1:{self.server.server_port}"
        origin = f"http://{host}"
        if self.headers.get_all("Host") != [host]:
            return False
        if self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"):
            return False
        if post or "Origin" in self.headers:
            return self.headers.get_all("Origin") == [origin]
        return True

    def headers_for(self, status, mime, length):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                         "media-src 'self' blob:; object-src 'none'; form-action 'none'")
        self.end_headers()

    def reply(self, status, body, mime="text/plain"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.headers_for(status, mime + "; charset=utf-8", len(data))
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, "仅限本机同源访问。")
        if self.path not in ASSETS:
            return self.reply(404, "没有这个页面。")
        name, mime = ASSETS[self.path]
        self.reply(200, (ROOT / name).read_bytes(), mime)

    def do_POST(self):
        if not self.allowed(post=True):
            return self.reply(403, "请从本机工作台发起合成。")
        if self.path != "/render":
            return self.reply(404, "没有该操作。")
        if ("Transfer-Encoding" in self.headers
                or self.headers.get_all("Content-Type") != ["application/octet-stream"]
                or any(len(self.headers.get_all(key, [])) != 1
                       for key in ("Content-Length", "X-Edit-Length"))):
            return self.reply(400, "请使用工作台的合成按钮。")
        try:
            length, header = (int(self.headers[k]) for k in ("Content-Length", "X-Edit-Length"))
        except ValueError:
            return self.reply(400, "请求长度无效。")
        if not BUSY.acquire(blocking=False):
            return self.reply(409, "另一个窗口正在合成，请稍后再试。")
        sent = False
        try:
            with tempfile.TemporaryDirectory(prefix="chaoming-basic-") as temp:
                folder = Path(temp)
                job = read_job(self.rfile, length, header, folder)
                result = render(folder, job)
                with result.open("rb") as source:
                    sent = True
                    self.headers_for(200, "video/mp4", result.stat().st_size)
                    shutil.copyfileobj(source, self.wfile)
        except EditError as error:
            self.reply(400, str(error))
        except (ConnectionError, TimeoutError):
            return
        except OSError:
            if not sent:
                self.reply(500, "无法读写临时文件，请检查可用空间。")
        finally:
            BUSY.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8834)
    port = parser.parse_args().port
    if not 1024 <= port <= 65535:
        parser.error("请选择 1024 至 65535 之间的端口。")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            parser.error(f"未找到 {tool}，请先将其加入 PATH。")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Editor)
    except OSError:
        parser.error("端口不可用，请通过 --port 指定其他端口。")
    with server:
        print(f"请用浏览器打开 http://127.0.0.1:{port}/  ·  按 Ctrl+C 停止")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
