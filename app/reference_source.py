"""Obtain one temporary reference clip from an upload or a public share link.

Uses the public mobile share-page flow from the video workbench's
reference_video_link.py. Anonymous cookies live for this request only.
"""
import contextlib
import html
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import tempfile
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit


MAX_VIDEO = 300 * 1024**2
MAX_PAGE = 4 * 1024**2
MOBILE_UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
             'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
DOUYIN_HOSTS = {'douyin.com', 'www.douyin.com', 'iesdouyin.com', 'www.iesdouyin.com'}
SHARE_ID = re.compile(r'^/(?:share/)?video/(\d{8,22})/?$')
PROXY_PLACEHOLDERS = ipaddress.ip_network('198.18.0.0/15')
PUBLIC_SHARE_HOSTS = DOUYIN_HOSTS | {'v.douyin.com', 'ttwid.bytedance.com', 'aweme.snssdk.com'}


class NonPublicVideoAddress(ValueError):
    """A link or redirect resolved to an address that cannot be contacted."""


def extract_link(value):
    if not isinstance(value, str) or len(value) > 6000:
        raise ValueError('请粘贴一条视频分享链接。')
    links = {link.rstrip('。，、；！？：）】》」』.,;!)]}') for link in
             re.findall(r'''https?://[^\s<>"']+''', value, re.I)}
    if len(links) != 1:
        raise ValueError('请粘贴一条公开链接，可以包含抖音分享文字。')
    return html.unescape(links.pop())


def checked_url(value):
    if not isinstance(value, str) or len(value) > 16384 or re.search(r'[\x00-\x20\x7f\\]', value):
        raise ValueError('参考链接格式不支持。')
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in ('https', 'http') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 80, 443) or '%' in parsed.hostname):
            raise ValueError
        hostname = parsed.hostname.encode('idna').decode('ascii')
        target = urlunsplit(('', '', quote(parsed.path or '/', safe="/%:@!$&'()*+,;=-._~"),
                            quote(parsed.query, safe="/%?:@!$&'()*+,;=-._~"), ''))
    except (ValueError, UnicodeError):
        raise ValueError('请使用公开的 HTTP 或 HTTPS 视频链接。') from None
    return parsed, hostname, target


def time_left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('读取参考视频超时，可上传本地视频。')
    return min(15, remaining)


def pinned_connection(hostname, port, address, secure, deadline):
    client = http.client.HTTPConnection(hostname, port, timeout=time_left(deadline))
    raw = socket.create_connection((str(address), port), timeout=time_left(deadline))
    try:
        client.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=hostname) if secure else raw
    except BaseException:
        raw.close()
        raise
    return client


def public_share_addresses(hostname, deadline):
    """Ask a fixed, certificate-validated public resolver for A records of an approved video host."""
    error = '当前网络无法解析抖音视频的公网地址，可上传保存好的参考视频。'
    with contextlib.closing(pinned_connection('dns.alidns.com', 443, '223.5.5.5', True, deadline)) as client:
        client.request('GET', '/resolve?name=' + quote(hostname, safe='') + '&type=A',
                       headers={'Accept': 'application/dns-json', 'Accept-Encoding': 'identity'})
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError(error)
            body = io.BytesIO()
            read_limited(response, client, deadline, 65536, body)
    try:
        data = json.loads(body.getvalue())
        question = data.get('Question', {})
        if (data.get('Status') != 0 or data.get('TC')
                or question.get('type') != 1 or question.get('name', '').rstrip('.').lower() != hostname):
            raise ValueError
        addresses = [ipaddress.IPv4Address(a['data']) for a in data.get('Answer', []) if a.get('type') == 1]
        if not addresses:
            raise ValueError
    except (KeyError, AttributeError, ValueError, TypeError, RecursionError):
        raise ValueError(error) from None
    return addresses


def connection(hostname, parsed, deadline, *, media_redirect=False):
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    answers = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in answers]
    # Transparent proxies may return benchmarking addresses for every hostname. Never dial those.
    if (addresses and all(address in PROXY_PLACEHOLDERS for address in addresses)
            and parsed.scheme == 'https' and port == 443
            and (hostname in PUBLIC_SHARE_HOSTS or hostname.endswith('.douyinvod.com')
                 or (media_redirect and re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,63}', hostname)))):
        addresses = public_share_addresses(hostname, deadline)
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        raise NonPublicVideoAddress('仅支持公网视频链接。')
    # Preserve hostname for Host and TLS, but connect only to an address from the checked answers.
    candidates = list(dict.fromkeys(addresses))[:3]
    for index, address in enumerate(candidates):
        try:
            return pinned_connection(hostname, port, address, parsed.scheme == 'https', deadline)
        except ssl.SSLError:
            raise
        except OSError:
            if index == len(candidates) - 1:
                raise


def read_limited(response, conn, deadline, limit, stream):
    declared = response.getheader('Content-Length', '')
    expected = int(declared) if declared.isdigit() else None
    if expected is not None and expected > limit:
        raise ValueError('参考视频或分享页过大，请上传 300 MB 以内的视频。')
    size = 0
    while True:
        timeout = time_left(deadline)
        if conn.sock:
            conn.sock.settimeout(timeout)
        chunk = response.read1(min(65536, limit - size + 1))
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise ValueError('参考视频或分享页过大，请上传 300 MB 以内的视频。')
        stream.write(chunk)
    if expected is not None and size != expected:
        raise ValueError('视频传输中断，请重新读取或上传文件。')


def _receive(url, dest, deadline, visitor):
    """Bound each response, validate and pin every redirect independently."""
    media_redirect = False
    for _ in range(6):
        parsed, host, target = checked_url(url)
        with contextlib.closing(connection(host, parsed, deadline, media_redirect=media_redirect)) as conn:
            headers = {'User-Agent': MOBILE_UA, 'Accept-Encoding': 'identity', 'Accept': '*/*'}
            if visitor and host == 'www.iesdouyin.com' and parsed.scheme == 'https':
                headers['Cookie'] = 'ttwid=' + visitor
            conn.request('GET', target, headers=headers)
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader('Location')
                    if not location:
                        raise ValueError('视频跳转地址无效，请上传参考视频。')
                    # The verified Douyin CDN can delegate the file to a public CDN.
                    # The extra DNS lookup is permitted for its immediate redirect only.
                    media_redirect = (host.endswith('.douyinvod.com') and parsed.scheme == 'https'
                                      and parsed.port in (None, 443))
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ValueError(f'平台返回 HTTP {response.status}，请上传保存好的参考视频。')
                kind = response.getheader('Content-Type', '').split(';')[0].strip().lower()
                if response.getheader('Content-Encoding', '').lower() not in ('', 'identity'):
                    raise ValueError('分享页未提供可直接读取的内容，请上传参考视频。')
                if kind.startswith('video/') or kind == 'application/octet-stream':
                    with dest.open('wb') as stream:
                        read_limited(response, conn, deadline, MAX_VIDEO, stream)
                    return url, None
                if kind not in ('text/html', 'application/xhtml+xml'):
                    raise ValueError('分享链接未返回视频文件，请上传参考视频。')
                page = io.BytesIO()
                read_limited(response, conn, deadline, MAX_PAGE, page)
                return url, page.getvalue()
    raise ValueError('视频跳转次数过多，请上传参考视频。')


def receive(url, dest, deadline, visitor=''):
    """Retry a transient network failure once within the original GET deadline."""
    try:
        return _receive(url, dest, deadline, visitor)
    except (TimeoutError, ConnectionError, socket.gaierror, http.client.IncompleteRead):
        time_left(deadline)
        return _receive(url, dest, deadline, visitor)


def anonymous_visitor(deadline):
    parsed, host, target = checked_url('https://ttwid.bytedance.com/ttwid/union/register/')
    body = json.dumps({'region': 'cn', 'aid': 1768, 'needFid': False, 'service': 'www.douyin.com',
                       'union': True, 'cbUrlProtocol': 'https', 'migrate_info': {'ticket': '', 'source': 'node'}})
    with contextlib.closing(connection(host, parsed, deadline)) as conn:
        conn.request('POST', target, body=body, headers={'Content-Type': 'application/json', 'User-Agent': MOBILE_UA})
        with conn.getresponse() as response:
            if response.status == 200:
                for name, value in response.getheaders():
                    if name.lower() == 'set-cookie':
                        jar = SimpleCookie()
                        jar.load(value)
                        if 'ttwid' in jar:
                            return jar['ttwid'].value
    raise ValueError('平台未提供匿名访问，请上传保存好的参考视频。')


def playback_address(page, video_id, details=None):
    source = page.decode('utf-8', errors='replace')
    marker = re.search(r'(?:window\.)?_ROUTER_DATA\s*=\s*', source)
    if marker:
        try:
            data, _ = json.JSONDecoder().raw_decode(source[marker.end():])
            for entry in data['loaderData'].values():
                if not isinstance(entry, dict):
                    continue
                for item in (entry.get('videoInfoRes') or {}).get('item_list', []):
                    if str(item.get('aweme_id', '')) == video_id:
                        address = item['video']['play_addr']['url_list'][0]
                        if isinstance(address, str):
                            milliseconds = item['video'].get('duration')
                            if details is not None and type(milliseconds) is int and milliseconds > 0:
                                details.update(platform='douyin', platform_duration=milliseconds / 1000)
                            return address
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, RecursionError):
            pass
    raise ValueError('抖音分享页没有公开这条作品的播放文件，请在抖音保存视频后上传。')


def download(link, dest):
    url = extract_link(link)
    deadline = time.monotonic() + 120
    final, page = receive(url, dest, deadline)
    if page is None:
        return
    parsed = urlsplit(final)
    match = SHARE_ID.fullmatch(parsed.path)
    if parsed.hostname not in DOUYIN_HOSTS or not match:
        raise ValueError('分享页未返回可读取的视频，请粘贴抖音作品链接或上传本地视频。')
    video_id = match.group(1)
    details = {}
    try:
        address = playback_address(page, video_id, details)
    except ValueError:
        share = f'https://www.iesdouyin.com/share/video/{video_id}/'
        _, mobile_page = receive(share, dest, deadline, anonymous_visitor(deadline))
        if mobile_page is None:
            return
        address = playback_address(mobile_page, video_id, details)
    if receive(address, dest, deadline)[1] is not None:
        raise ValueError('播放地址未提供视频文件，请上传参考视频。')
    return details


def video_header(header):
    return (header[4:8] in (b'ftyp', b'wide', b'mdat', b'moov', b'free', b'skip')
            or header.startswith(b'\x1a\x45\xdf\xa3')
            or (header.startswith(b'RIFF') and header[8:12] == b'AVI '))


@contextlib.contextmanager
def reference_source(srv, link, upload, details=None):
    """Yield a local MP4/MOV/WebM/MKV/AVI path for one analysis, then remove it."""
    if details is not None:
        details.pop('platform', None)
        details.pop('platform_duration', None)
    if bool(upload) == bool(link and link.strip()):
        raise ValueError('请选择一种方式，粘贴参考视频链接或上传一个视频文件。')
    with tempfile.TemporaryDirectory(prefix='merchant-reference-') as folder:
        path = Path(folder) / 'reference.video'
        if upload:
            _, data = upload
            if not data or len(data) > MAX_VIDEO:
                raise ValueError('请选择 300 MB 以内的参考视频。')
            if not video_header(data[:12]):
                raise ValueError('请选择 MP4、MOV、WebM、MKV 或 AVI 视频文件。')
            path.write_bytes(data)
        else:
            try:
                metadata = download(link, path)
            except NonPublicVideoAddress as exc:
                if urlsplit(extract_link(link)).hostname in DOUYIN_HOSTS | {'v.douyin.com'}:
                    raise ValueError('工作台未能取得抖音分享页或播放节点的公网地址。请重试，或上传保存好的参考视频。') from exc
                raise
            except (OSError, http.client.HTTPException) as exc:
                raise ValueError('网络未能完整读取参考视频，可稍后重试或直接上传文件。') from exc
            with path.open('rb') as stream:
                if not video_header(stream.read(12)):
                    raise ValueError('链接返回的文件并非支持的视频格式，请上传参考视频。')
            if details is not None and metadata:
                details.update(metadata)
        yield path
