"""Private, server-only storage for customer mirrors and versioned backups.

Configuration checks are offline. Only put_file and get_file perform I/O on
objects. The caller must derive account IDs from its authorized database row.
"""
import base64
from contextlib import contextmanager
from email.utils import formatdate
import hashlib
import hmac
import http.client
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import time
from urllib.parse import quote
import xml.etree.ElementTree as ET


_CHUNK = 1024 * 1024
_MAX_PUT = 5_000_000_000
_MEDIA = re.compile(r'media/[0-9a-f]{32}/([0-9a-f]{64})')
_RESERVED = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?', re.I)


class CloudError(RuntimeError):
    """Only fixed, safe messages should reach the administrator."""


def _safe_component(value):
    return (re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,126}', value)
            and not value.endswith('.') and not _RESERVED.fullmatch(value))


def _check_key(key):
    if isinstance(key, str):
        match = _MEDIA.fullmatch(key)
        if match:
            return match.group(1)
        parts = key.split('/')
        if len(parts) == 3 and parts[0] == 'backups' and all(map(_safe_component, parts[1:])):
            return None
    raise CloudError('对象标识不完整或含有不允许的字符。')


def _check_stat(info, directory=False):
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)):
        raise CloudError('存储路径不能使用链接、重解析点或特殊文件。')


def _invalid_filename(name):
    return os.name == 'nt' and (':' in name or name.endswith((' ', '.')) or _RESERVED.fullmatch(name))


def _directory(folder, create=False):
    if (not folder.is_absolute() or '..' in folder.parts or folder.drive.startswith('\\')
            or any(map(_invalid_filename, folder.parts[1:]))):
        raise CloudError('请使用本机绝对路径。')
    for part in (*reversed(folder.parents), folder):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                raise
            try:
                part.mkdir(mode=0o700)
            except FileExistsError:
                pass
            info = part.lstat()
        _check_stat(info, directory=True)


@contextmanager
def _open_source(path, stored=False):
    _directory(path.parent)
    if _invalid_filename(path.name):
        raise CloudError('源文件路径无效。')
    info = path.lstat()
    _check_stat(info)
    if stored and info.st_nlink != 1:
        raise CloudError('存储对象不能使用硬链接。')
    with path.open('rb') as file:
        if not os.path.samestat(info, os.fstat(file.fileno())):
            raise CloudError('源文件在读取前被替换。')
        yield file


@contextmanager
def _new_file(path, temporary=False):
    _directory(path.parent)
    if _invalid_filename(path.name):
        raise CloudError('目标文件路径无效。')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    fd = os.open(path, flags, 0o600)
    info = os.fstat(fd)
    complete = False
    try:
        with os.fdopen(fd, 'wb') as file:
            yield file
        complete = True
    finally:
        if temporary or not complete:
            try:
                if os.path.samestat(info, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass


def _digest(source, target=None, limit=None, md5=None):
    digest = hashlib.sha256()
    length = 0
    while block := source.read(_CHUNK):
        length += len(block)
        if limit is not None and length > limit:
            raise CloudError('对象长度超出允许范围。')
        digest.update(block)
        if md5 is not None:
            md5.update(block)
        if target is not None:
            target.write(block)
    return digest.hexdigest(), length


def _upload_blocks(source, size):
    """Honor the signed Content-Length even if a local source changes during transfer."""
    while size:
        data = source.read(min(_CHUNK, size))
        if not data:
            raise CloudError('传输期间源文件被截断，未确认写入成功。')
        size -= len(data)
        yield data


class _Storage:
    def __init__(self, driver, prefix, address):
        self.driver = driver
        self.prefix = prefix
        target = '\n'.join([driver, address, prefix])
        self.target_id = hashlib.sha256(target.encode()).hexdigest()

    def put_file(self, key, path):
        expected = _check_key(key)
        try:
            with _open_source(Path(path)) as source:
                self._put(self.prefix + '/' + key, expected, source)
        except CloudError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise CloudError('未确认对象写入成功，请核对源文件、目录权限或网络。') from None

    def get_file(self, key, path):
        expected = _check_key(key)
        try:
            with _new_file(Path(path)) as target:
                digest = self._get(self.prefix + '/' + key, target)
                if expected and digest != expected:
                    raise CloudError('取回的文件与素材摘要不一致。')
        except CloudError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise CloudError('取回对象失败，请检查存储、网络及目标文件是否已存在。') from None


class _Directory(_Storage):
    def __init__(self, prefix):
        self.root = Path(os.environ.get('ZHAOMING_CLOUD_DIRECTORY', ''))
        if self.root == self.root.parent:
            raise CloudError('请选择已存在的独立存储目录。')
        _directory(self.root)
        super().__init__('directory', prefix, os.path.normcase(str(self.root)))

    def _put(self, key, expected, source):
        target = self.root / key
        _directory(self.root)
        _directory(target.parent, create=True)
        temp = target.with_name('.incoming-' + secrets.token_hex(16))
        with _new_file(temp, temporary=True) as output:
            digest, size = _digest(source, output)
            if expected and digest != expected:
                raise CloudError('源文件与素材摘要不一致。')
            output.flush()
            os.fsync(output.fileno())
            output.close()
            try:
                # Both operations publish atomically and reject an existing destination.
                if os.name == 'nt':
                    os.rename(temp, target)
                else:
                    os.link(temp, target)
            except FileExistsError:
                with _open_source(target, stored=True) as current:
                    if _digest(current) != (digest, size):
                        raise CloudError('同名对象内容不同，已保留原件。')

    def _get(self, key, target):
        with _open_source(self.root / key, stored=True) as source:
            return _digest(source, target)[0]


def _cos_auth(method, path, query, headers, identity, secret, timestamp):
    # COS XML API. All object names are ASCII URI unreserved characters or '/'.
    window = f'{timestamp - 60};{timestamp + 900}'
    headers['date'] = formatdate(timestamp, usegmt=True)
    names = sorted(headers)
    fields = '&'.join(name + '=' + quote(headers[name], safe='') for name in names)
    parameters = query + '=' if query else ''
    message = f'{method.lower()}\n{path}\n{parameters}\n{fields}\n'
    request_hash = hashlib.sha1(message.encode()).hexdigest()
    key = hmac.new(secret.encode(), window.encode(), 'sha1').hexdigest()
    signing = f'sha1\n{window}\n{request_hash}\n'
    signature = hmac.new(key.encode(), signing.encode(), 'sha1').hexdigest()
    return (f'q-sign-algorithm=sha1&q-ak={identity}&q-sign-time={window}&q-key-time={window}'
            f'&q-header-list={";".join(names)}&q-url-param-list={query}&q-signature={signature}')


def _oss_auth(method, path, query, headers, identity, secret, timestamp, bucket, region):
    # OSS V4 Authorization header. Bucket is part of the canonical URI only.
    date = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(timestamp))
    headers['x-oss-date'] = date
    headers['x-oss-content-sha256'] = 'UNSIGNED-PAYLOAD'
    fields = ''.join(f'{name}:{headers[name]}\n' for name in sorted(headers)
                     if name.startswith('x-oss-') or name in ('content-md5', 'content-type'))
    message = f'{method}\n/{bucket}{path}\n{query}\n{fields}\n\nUNSIGNED-PAYLOAD'
    request_hash = hashlib.sha256(message.encode()).hexdigest()
    parts = (date[:8], region, 'oss', 'aliyun_v4_request')
    scope = '/'.join(parts)
    signing = f'OSS4-HMAC-SHA256\n{date}\n{scope}\n{request_hash}'
    key = ('aliyun_v4' + secret).encode()
    for part in parts:
        key = hmac.digest(key, part.encode(), 'sha256')
    signature = hmac.new(key, signing.encode(), 'sha256').hexdigest()
    return f'OSS4-HMAC-SHA256 Credential={identity}/{scope},Signature={signature}'


class _Remote(_Storage):
    def __init__(self, driver, prefix):
        self.bucket = os.environ.get('ZHAOMING_CLOUD_BUCKET', '')
        self.region = os.environ.get('ZHAOMING_CLOUD_REGION', '')
        self._identity = os.environ.get('ZHAOMING_CLOUD_ACCESS_KEY_ID', '')
        self._secret = os.environ.get('ZHAOMING_CLOUD_ACCESS_KEY_SECRET', '')
        self._token = os.environ.get('ZHAOMING_CLOUD_SECURITY_TOKEN', '')
        self.cname = os.environ.get('ZHAOMING_CLOUD_OSS_CNAME', '').lower()
        if self.cname and (driver != 'oss' or len(self.cname) > 253
                           or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',
                                               self.cname)):
            raise CloudError('请检查 OSS 自定义域名，填写已绑定并启用 HTTPS 的完整域名。')
        if (not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]', self.bucket)
                or not re.fullmatch(r'[a-z]{2,8}(?:-[a-z0-9]+)+', self.region)
                or len(self.region) > 48 or self.region.startswith(('oss-', 'cos-'))):
            raise CloudError('请核对存储桶名称和地域编号，不要填写网址。')
        if driver == 'cos':
            if not re.search(r'-[0-9]{5,20}$', self.bucket):
                raise CloudError('腾讯云存储桶名称应包含 APPID 后缀。')
            self.host = f'{self.bucket}.cos.{self.region}.myqcloud.com'
        else:
            self.host = f'{self.bucket}.oss-{self.region}.aliyuncs.com'
        if (not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', self._identity)
                or not re.fullmatch(r'[!-~]{1,512}', self._secret)
                or not re.fullmatch(r'[!-~]{0,16384}', self._token)):
            raise CloudError('请核对存储服务的环境凭据是否完整。')
        self._meta = f'x-{driver}-meta-sha256'
        super().__init__(driver, prefix, self.host + '/' + self.cname)

    @contextmanager
    def _request(self, method, key='', *, query='', body=None, extra=None):
        path = '/' + key
        host = self.host if query or not self.cname else self.cname
        headers = {'host': host, **(extra or {})}
        if self._token:
            headers['x-' + self.driver + '-security-token'] = self._token
        args = (method, path, query, headers, self._identity, self._secret, int(time.time()))
        if self.driver == 'cos':
            auth = _cos_auth(*args)
        else:
            auth = _oss_auth(*args, self.bucket, self.region)
        headers['authorization'] = auth
        # Provider host or verified OSS binding. No proxy, redirects or implicit retries.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        conn = http.client.HTTPSConnection(host, timeout=60, context=context, blocksize=_CHUNK)
        try:
            conn.set_debuglevel(0)
            conn.request(method, path + ('?' + query if query else ''), body=body, headers=headers)
            with conn.getresponse() as response:
                if response.status != 200 and not (method == 'PUT' and response.status == 409):
                    if query == 'acl':
                        raise CloudError('无法核对存储桶权限，请检查地域和读取桶 ACL 的授权。')
                    if query == 'cname':
                        raise CloudError('无法读取域名绑定信息，请检查 ListCname 授权。')
                    raise CloudError('对象存储请求未获成功响应，请核对对象、凭据及读写授权。')
                yield response
        finally:
            conn.close()

    def _bucket_config(self, query):
        with self._request('GET', query=query) as response:
            raw = response.read(262145)
        if len(raw) > 262144 or b'<!' in raw or b'\0' in raw:
            raise CloudError('无法核对存储桶权限。')
        try:
            return ET.fromstring(raw.decode('utf-8'))
        except (ET.ParseError, UnicodeError, LookupError, ValueError):
            raise CloudError('无法核对存储桶权限。') from None

    def _require_private(self):
        root = self._bucket_config('acl')
        grants = root.findall('./AccessControlList/Grant')
        if self.driver == 'oss':
            private = len(grants) == 1 and grants[0].text == 'private'
        else:
            # No group grants. Explicit canonical account grants remain usable.
            private = (root.find('.//URI') is None and bool(grants)
                       and all(g.findtext('Grantee/ID') for g in grants))
        if root.tag != 'AccessControlPolicy' or not private:
            raise CloudError('存储桶权限不符合私有读写要求，已停止传输。')
        if self.cname:
            bindings = self._bucket_config('cname')
            if (bindings.tag != 'ListCnameResult' or bindings.findtext('Bucket') != self.bucket
                    or not any(item.findtext('Domain') == self.cname
                               and item.findtext('Status') == 'Enabled'
                               and item.findtext('Certificate/Status') == 'Enabled'
                               and item.findtext('IsWildCard', 'false') == 'false'
                               for item in bindings.findall('Cname'))):
                raise CloudError('OSS 自定义域名未通过桶绑定和证书检查，已停止传输。')

    def _put(self, key, expected, source):
        if os.fstat(source.fileno()).st_size > _MAX_PUT:
            raise CloudError('单个文件超过 5 GB，暂不支持分片上传。')
        md5 = hashlib.md5(usedforsecurity=False)  # Transport checksum for Content-MD5 only.
        digest, size = _digest(source, limit=_MAX_PUT, md5=md5)
        if expected and digest != expected:
            raise CloudError('源文件与素材摘要不一致。')
        source.seek(0)
        self._require_private()
        if os.fstat(source.fileno()).st_size != size:
            raise CloudError('源文件大小已变化，已停止传输。')
        extra = {'content-length': str(size), 'content-type': 'application/octet-stream',
                 'content-md5': base64.b64encode(md5.digest()).decode(), self._meta: digest,
                 f'x-{self.driver}-forbid-overwrite': 'true',
                 ('x-cos-acl' if self.driver == 'cos' else 'x-oss-object-acl'): 'private'}
        with self._request('PUT', key, body=_upload_blocks(source, size), extra=extra) as response:
            if response.status == 200:
                return
        # Same key after an interrupted operation. Accept only a matching existing object.
        with self._request('HEAD', key) as existing:
            if (existing.getheader(self._meta) != digest
                    or existing.getheader('Content-Length') != str(size)):
                raise CloudError('同名对象内容不同，已保留原件。')

    def _get(self, key, target):
        self._require_private()
        with self._request('GET', key) as response:
            length = response.getheader('Content-Length', '')
            expected = response.getheader(self._meta, '')
            if (not re.fullmatch(r'[0-9]{1,10}', length) or int(length) > _MAX_PUT
                    or not re.fullmatch(r'[0-9a-f]{64}', expected)):
                raise CloudError('对象缺少有效长度或摘要，已停止恢复。')
            digest, size = _digest(response, target, limit=int(length))
            if size != int(length) or digest != expected:
                raise CloudError('取回的对象不完整或与上传摘要不符。')
            return digest


def backend():
    driver = os.environ.get('ZHAOMING_CLOUD_DRIVER', 'disabled').strip().lower()
    if driver == 'disabled':
        return None
    prefix = os.environ.get('ZHAOMING_CLOUD_PREFIX', 'chaoming-video-open')
    if len(prefix) > 128 or not all(map(_safe_component, prefix.split('/'))):
        raise CloudError('请核对存储前缀，使用英文字母、数字及安全的路径分段。')
    if driver == 'directory':
        try:
            return _Directory(prefix)
        except (OSError, ValueError):
            raise CloudError('请检查独立存储目录是否已存在且可以访问。') from None
    if driver in ('cos', 'oss'):
        return _Remote(driver, prefix)
    raise CloudError('存储驱动无效，请核对服务端配置。')


def describe():
    """Safe for the management panel. No object listing, network or writes."""
    try:
        store = backend()
    except CloudError as error:
        return dict(enabled=False, configured=False, remote=False, driver='invalid', note=str(error))
    if store is None:
        return dict(enabled=False, configured=False, remote=False, driver='disabled',
                    note='未启用额外存储，继续使用本机原文件。')
    remote = store.driver != 'directory'
    note = ('已配置云存储，未在此检查连通性或存储桶权限。' if remote
            else '已配置独立目录，尚不能据此确认异地备份。')
    return dict(enabled=True, configured=True, remote=remote, driver=store.driver, note=note)
