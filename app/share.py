"""Compatibility handlers for retired link sharing in the local edition.

Never resolve a token, enumerate network interfaces or touch a shared file.
Keep these return types compatible with the classic server routes.
"""

_DISABLED = "本机版未开放外部分享。请在本机下载成片。"


def _unavailable(handler):
    handler.close_connection = True
    return handler.send_data(404, {"ok": False, "message": _DISABLED})


def handle_portal_get(app, handler, path, query):
    return _unavailable(handler)


def handle_portal_post(app, handler, path, payload, token):
    return _unavailable(handler)


def handle_admin(app, handler, path, payload, host):
    return _unavailable(handler)


def serve_file(app, token, filename, download=False):
    return None, _DISABLED


def qr_bytes(url):
    return None


def lan_ips():
    return []
