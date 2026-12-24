"""Reveal confirmed browser downloads in the local operator's Windows Explorer."""
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time

import customers

# Only this process chooses a target. A later click must select the exact file
# shown on the receipt, even if a newer numbered copy has since been downloaded.
_receipts = {}
_receipts_lock = threading.Lock()


def _identity(path):
    try:
        info = path.lstat()
    except OSError:
        return None
    if (not stat.S_ISREG(info.st_mode) or not info.st_size
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def _remember(path):
    identity = _identity(path)
    if identity is None:
        return ''
    ticket = secrets.token_urlsafe(24)
    with _receipts_lock:
        if len(_receipts) >= 256:
            _receipts.pop(next(iter(_receipts)))
        _receipts[ticket] = path, identity
    return ticket


def _verified_file(folder, ticket):
    with _receipts_lock:
        entry = _receipts.get(ticket)
    if entry:
        path, identity = entry
        if path.parent == folder and _identity(path) == identity:
            return path
    return None


def reveal_file(path):
    """Select a single fully qualified item. Never execute the download."""
    import ctypes as ct
    # OleDLL converts failed HRESULTs to OSError. The two cleanup calls return void.
    ole = ct.OleDLL('ole32')
    shell = ct.OleDLL('shell32')
    cleanup = ct.WinDLL('ole32')
    cleanup.CoUninitialize.restype = cleanup.CoTaskMemFree.restype = None
    cleanup.CoTaskMemFree.argtypes = [ct.c_void_p]
    shell.SHParseDisplayName.argtypes = [ct.c_wchar_p, ct.c_void_p, ct.POINTER(ct.c_void_p),
                                         ct.c_ulong, ct.c_void_p]
    shell.SHOpenFolderAndSelectItems.argtypes = [ct.c_void_p, ct.c_uint, ct.c_void_p, ct.c_ulong]
    pidl = ct.c_void_p()
    ole.CoInitialize(None)
    try:
        shell.SHParseDisplayName(str(path), None, ct.byref(pidl), 0, None)
        shell.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
    finally:
        cleanup.CoTaskMemFree(pidl)
        cleanup.CoUninitialize()


def downloads_folder():
    if os.name != 'nt':
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            value, _ = winreg.QueryValueEx(key, '{374DE290-123F-4565-9164-39C4925E467B}')
        folder = Path(os.path.expandvars(value))
    except (OSError, TypeError):
        folder = Path.home() / 'Downloads'
    # This local helper never follows a configured network share or a browser-supplied path.
    if re.fullmatch(r'[A-Za-z]:', folder.drive) and folder.is_absolute() and folder.is_dir():
        return folder
    return None


def recent_name(folder, name, since, size=0):
    """Only acknowledge a new, completed-looking file, never an old copy or partial."""
    now = time.time_ns() // 1_000_000
    if (type(since) is not int or not now-60000 <= since <= now
            or type(size) is not int or size < 0 or not isinstance(name, str) or len(name)>255
            or not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]+\.(?:zip|mp4|mov|m4v|mkv|webm|srt|png|jpe?g|webp|txt)', name, re.I)):
        return ''
    stem, ext = name.rsplit('.', 1)
    pattern = re.compile(re.escape(stem) + r'(?: ?\(\d+\))?\.' + re.escape(ext), re.I)
    newest = (0, '')
    with os.scandir(folder) as entries:
        for item in entries:
            if not pattern.fullmatch(item.name):
                continue
            try:
                if not item.is_file(follow_symlinks=False):
                    continue
                info = item.stat(follow_symlinks=False)
            except OSError:
                continue
            if (since <= info.st_mtime_ns // 1_000_000 <= now and info.st_size > 0
                    and (not size or info.st_size == size)):
                newest = max(newest, (info.st_mtime_ns, item.name))
    return newest[1]


def handle(handler):
    if not handler.is_local() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host',''):
        handler.close_connection = True
        return handler.send_data(403, {'ok':False, 'message':'仅支持本机制作端。'})
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        body = customers.json_body(handler)
        action = body.get('action')
        if (action not in ('location', 'open', 'check', 'reveal')
                or (action == 'open' and set(body) != {'action'})
                or (action == 'reveal' and (set(body) != {'action', 'ticket'}
                                             or not isinstance(body['ticket'], str)))):
            return handler.send_data(400, {'ok':False, 'message':'无效操作。'})
        folder = downloads_folder()
        found = ticket = ''
        if action == 'reveal':
            path = _verified_file(folder, body['ticket'])
            if path is None:
                return handler.send_data(200, {'ok':False, 'stale':True})
            reveal_file(path)
            return handler.send_data(200, {'ok':True, 'revealed':True})
        if folder and action == 'open':
            # Only open the OS folder itself, never an item named in the request.
            os.startfile(str(folder), 'open')
        elif folder and action == 'check':
            found = recent_name(folder, body.get('name'), body.get('since'), body.get('size',0))
            if found:
                ticket = _remember(folder / found)
                if not ticket:
                    found = ''
        return handler.send_data(200, {'ok':True, 'folder':str(folder) if folder else '',
                                       'found':found, 'ticket':ticket})
    except customers.Error as exc:
        return handler.send_data(exc.status, {'ok':False,'message':str(exc)})
    except (OSError, ValueError, NotImplementedError):
        return handler.send_data(200, {'ok':False, 'message':'请在浏览器的下载记录中查看位置。'})
