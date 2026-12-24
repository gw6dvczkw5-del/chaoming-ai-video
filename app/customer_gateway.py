"""Optional customer-only HTTPS upstream. No operator handler, proxy to the operator service or auto-start."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import ssl
import threading
import time
from urllib.parse import parse_qsl, urlsplit

import customers
import customer_gateway_ui as ui
from customer_store import Error, execution_lock

COOKIE = '__Host-chaoming_customer'
STUDIO = '/customer/studio'
API = '/api/customer/'
EDITOR = STUDIO + '/api/'
PUBLIC_FILES = {'/customer-ui/'+name for name in ui.LOGIN_FILES}
# This list is intentionally independent of the local admin/switch UI allowlist.
HISTORY_FILES = {
    'customer.js', 'media-playback.css', 'media-playback.js', 'voice-performance.css',
    'voice-performance.js', 'promo-transitions.css', 'promo-transitions.js',
    'promo-shoot-guide.js', 'promo-shoot-guide.css', 'customer-shot-editor.js',
    'creative-presets.css', 'creative-presets.js', 'creative-presets.json',
    'footage-upload.js', 'h3-duration-plan.js', 'reference-guide-matches.js',
    'customer-reference-guide.js', 'promo-levels.css', 'shop-director-audio.js',
    'promo-levels.js', 'promo-smart-music.css', 'promo-smart-music.js',
    'voice-previews/Serena.wav', 'voice-previews/Vivian.wav',
    'voice-previews/Uncle_fu.wav', 'voice-previews/Dylan.wav',
}
# Both the HTTP method and route must match. New application routes are private by default.
READ = {API+p for p in (
    'state', 'capabilities', 'jobs', 'submission-receipt', 'wallet', 'ledger', 'promo-mix/track',
    'promo-library/reference-guide', 'promo-library/reference-guide/media',
)} | {EDITOR+p for p in (
    'projects', 'projects/trash', 'music-presets', 'h3/capabilities', 'h3/parts',
    'voice/list', 'natural-voice/catalog', 'creator/options', 'creator/account',
    'creator/promo-narration', 'creator/mix-source', 'creator/job', 'creator/result',
    'creator/media-preview', 'creator/reference-guide', 'creator/reference-guide/media',
    'export-dir',  # The customer dispatcher returns an empty list. No operator paths.
)} | {STUDIO, STUDIO+'/'}
WRITE = {API+p for p in (
    'projects', 'upload', 'project-assets/remove', 'project-assets/restore', 'draft',
    'quote', 'jobs', 'retire-quote', 'cancel', 'promo-check', 'promo-music-plan',
    'promo-mix/info', 'promo-mix/save', 'promo-library/reference-guide',
    'promo-library/reference-guide/footage', 'promo-library/reference-guide/narration',
)} | {EDITOR+p for p in (
    'projects/save', 'projects/delete', 'projects/restore', 'projects/purge',
    'voice/save', 'voice/delete', 'creator/upload', 'creator/footage-upload',
    'creator/asset-ids', 'creator/action', 'creator/promo-music-plan',
    'creator/reference-edit', 'creator/reference-guide', 'creator/reference-guide/narration',
    'creator/reference-guide/footage', 'creator/hub/list', 'creator/hub/reuse',
    'creator/hub/rates', 'creator/library/action', 'creator/library/save_sample',
    'creator/delivery/profile', 'creator/delivery/shops', 'creator/delivery/save',
    'creator/delivery/inspect', 'creator/delivery/copies', 'creator/delivery/export',
    'creator/talk/history', 'creator/talk/restore', 'creator/talk/reference',
    'creator/talk/export', 'creator/talk/check',
)}
for prefix in (API, EDITOR+'creator/'):
    READ.update(prefix+p for p in (
        'library', 'library/list', 'promo-library', 'promo-library/list',
        'promo-library/strategies', 'promo-library/memory',
    ))
    WRITE.update(prefix+p for p in (
        'library/register', 'library/rename', 'library/remove', 'library/restore', 'library/use',
        'promo-library/upload', 'promo-library/merchant/save', 'promo-library/merchant/remove',
        'promo-library/merchant/restore', 'promo-library/register', 'promo-library/update',
        'promo-library/remove', 'promo-library/restore', 'promo-library/use',
        'promo-library/memory', 'promo-library/feedback',
    ))

# Second-level handlers additionally verify owner, extension, catalog and resolved path.
MEDIA = re.compile(
    r'/api/customer/(?:assets/[a-f0-9]{32}|music-assets/[a-z0-9-]+\.mp3)'
    r'|/(?:api/customer|customer/studio/api/creator)/(?:promo-)?library/media/[a-f0-9]{32}'
    r'|/customer/studio/(?:uploads|results|voices)/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.[a-zA-Z0-9]+'
    r'|/customer/studio/results/studio-brand/[a-f0-9]{32}\.mp4'
    r'|/customer/studio/api/projects/[a-f0-9]{32}(?:/assets/[a-f0-9]{64}\.[a-z0-9]+)?'
    r'|/customer/studio/api/creator/caption-font/[a-zA-Z0-9_-]+'
    r'|/customer/studio/static/(?:(?:voice-previews|merchant-music|reference-voices)/)?'
    r'[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:css|js|json|webp|png|jpg|svg|wav|mp3)'
    r'|/customer/studio/static/customer-studio-photo\.html'
)
LARGE_UPLOADS = {
    API+'upload', API+'promo-library/upload', EDITOR+'creator/promo-library/upload',
    EDITOR+'creator/footage-upload',
}
FORMS = {
    EDITOR+'projects/save', EDITOR+'voice/save', EDITOR+'creator/upload',
    EDITOR+'creator/delivery/save', EDITOR+'creator/reference-guide', EDITOR+'creator/reference-edit',
    EDITOR+'creator/talk/reference', API+'promo-library/reference-guide',
}


def permitted(method, path):
    if path.startswith((STUDIO+'/static/customer-admin',STUDIO+'/static/customer-switch')):
        return False
    if method == 'POST':
        return path in WRITE
    return method == 'GET' and (path in READ or bool(MEDIA.fullmatch(path)))


def validate_origin(origin):
    """A canonical, independent HTTPS domain. Localhost and numeric origins are invalid."""
    if not isinstance(origin,str) or not re.fullmatch(
            r'https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::[1-9][0-9]{0,4})?',origin):
        raise ValueError('请指定规范的独立 HTTPS 域名，不含路径。')
    parsed = urlsplit(origin)
    if len(parsed.hostname)>253 or parsed.hostname.endswith(('.localhost','.local')) or parsed.port == 443:
        raise ValueError('请使用独立的 HTTPS 域名，默认端口请省略。')
    return parsed.netloc


class Gateway(ThreadingHTTPServer):
    request_queue_size = 64
    allow_reuse_address = False

    def __init__(self, app, origin, context, port):
        self.host = validate_origin(origin)
        self.origin, self.app, self.context = origin, app, context
        self._connections = threading.BoundedSemaphore(32)
        self._uploads = threading.BoundedSemaphore(2)
        self._attempts = deque()
        self._lock = threading.Lock()
        super().__init__(('127.0.0.1',port),GatewayHandler)

    def serve_forever(self,poll_interval=0.5):
        with execution_lock(customers.store_for(self.app),'public-gateway') as acquired:
            if not acquired:
                raise Error('该客户数据库已有专用网关运行。',409)
            super().serve_forever(poll_interval)

    def check_login_rate(self):
        # The reverse proxy is the only peer. Rate-limit globally here and per IP at the edge.
        with self._lock:
            now = time.monotonic()
            while self._attempts and self._attempts[0] < now-60:
                self._attempts.popleft()
            if len(self._attempts) >= 60:
                raise Error('登录请求过多，请稍后再试。',429)
            self._attempts.append(now)

    def process_request(self, request, client_address):
        if client_address[0] != '127.0.0.1' or not self._connections.acquire(False):
            return self.shutdown_request(request)
        try:
            super().process_request(request,client_address)
        except Exception:
            self._connections.release()
            raise

    def process_request_thread(self, request, client_address):
        # A slow TLS handshake cannot block accept() or create unbounded threads.
        try:
            request.settimeout(8)
            with self.context.wrap_socket(request,server_side=True) as tls:
                tls.settimeout(60)
                self.finish_request(tls,client_address)
        except OSError:
            pass
        except Exception:
            self.handle_error(request,client_address)
        finally:
            request.close()
            self._connections.release()

    def handle_error(self, request, client_address):
        # Never log raw request targets, bodies, headers, credentials or stack traces.
        print('[customer gateway] request interrupted',flush=True)


class GatewayHandler(customers.PublicCustomer, BaseHTTPRequestHandler):
    """Shares only the local handler's serialization and body parsing utilities."""
    server_version = 'Customer'
    sys_version = ''

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self.send_data(code,{'ok':False,'message':'请求格式或方法不支持。'})

    def end_headers(self):
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Permissions-Policy','camera=(), geolocation=(), microphone=(self)')
        self.send_header('Connection','close')
        super().end_headers()

    def send_data(self, status, data, content_type='application/json; charset=utf-8',
                  cache=0, download='', extra_headers=None):
        path = getattr(self,'_route','')
        if status >= 500 or (status >= 400 and isinstance(data,dict) and
                re.search(r'[a-zA-Z]:[/\\]|\\\\|/Users/|/home/|https?://',str(data.get('message','')))):
            data = {'ok':False,'message':'操作未完成，请联系管理员检查服务。'}
        if status == 200 and path in (STUDIO,STUDIO+'/') and isinstance(data,bytes):
            data = ui.upload_only(data.decode()).encode()
        if status == 200 and path == EDITOR+'natural-voice/catalog':
            data.update(ready=False,mode='unavailable',voices=[],scene_timing=False,
                        service_note='请使用账号已开通的云端音色或自己的录音。')
        if status == 200 and path in (API+'capabilities',EDITOR+'creator/options'):
            import customer_services
            if path == API+'capabilities':
                data['capabilities']['narration'] = dict(ready=False,reason='请使用已开通的云端音色或上传录音。')
            else:
                data.update(local_tts_ready=False,natural_tts_ready=False,natural_voices=[])
            settings = customer_services.settings(customers.store_for(self.server.app))
            if settings.get('writer_mode')!='dashscope':
                if path == API+'capabilities':
                    data['capabilities']['script'] = dict(ready=False,provider='',reason='请联系管理员开通独立写作服务。')
                else:
                    data.update(script_writer=dict(ready=False,label='独立写作服务未开通'),
                                llm_ready=False,title_recommendations_ready=False)
        # Do not cache customer responses in a shared cache, even if a local helper allows it.
        return self.server.app.Handler.send_data(self,status,data,content_type,0,download,extra_headers)

    def serve(self,path,cache=0,download=''):
        if path.absolute()!=path.resolve() or not path.is_relative_to(self.server.app.STATIC):
            raise Error('页面资源不存在。',404)
        return self.server.app.Handler.serve(self,path,cache=0,download=download)

    def read_json(self):
        return self.server.app.Handler.read_json(self)

    def read_multipart(self):
        fields,files = self.server.app.Handler.read_multipart(self)
        self._customer_body_read = True
        if fields and fields.get('link','').strip():
            raise Error('此入口只支持上传参考视频文件。',403)
        return fields,files

    def is_local(self):
        return False

    def gateway_owner(self,path=None):
        if (not getattr(self,'_owner',None) or path is not None and path!=self._route
                or not permitted(self.command,self._route)):
            raise Error('此入口未开放。',403)
        return self._owner

    def operator_origin_allowed(self):
        # talk_studio checks this a second time for the shared, account-bound request.
        self.gateway_owner()
        return self._route.startswith(EDITOR+'creator/talk/')

    def _validate(self):
        headers = self.headers
        if (not isinstance(self.connection,ssl.SSLSocket) or not self.connection.getpeercert()
                or self.client_address[0]!='127.0.0.1'):
            raise Error('未验证的连接。',403)
        for name in headers:
            key = name.lower()
            if key.startswith(('x-forwarded','x-original-','x-rewrite-','x-real-','proxy-')) or key in {
                    'forwarded','transfer-encoding','content-encoding','upgrade','expect','authorization',
                    'x-http-method-override','x-method-override','x-client-ip','cf-connecting-ip'}:
                raise Error('此请求头不受支持。',403)
            if key in {'host','origin','referer','cookie','sec-fetch-site','content-type','content-length',
                       'idempotency-key','x-studio-account','range'} and len(headers.get_all(name))!=1:
                raise Error('请求头重复。',400)
        if headers.get('Host')!=self.server.host:
            raise Error('请使用指定域名。',403)
        origin = headers.get('Origin')
        if ((self.command=='POST' or origin is not None) and origin!=self.server.origin
                or headers.get('Sec-Fetch-Site','none') not in ('same-origin','none')
                or 'Referer' in headers and not headers['Referer'].startswith(self.server.origin+'/')):
            raise Error('请从创作空间直接访问。',403)
        raw = self.requestline.split()[1]
        if (len(raw)>8192 or raw!=self.path or not raw.startswith('/') or raw.startswith('//')
                or '#' in raw or '\\' in raw or any(ord(c)<33 or ord(c)>126 for c in raw)):
            raise Error('请求地址无效。',400)
        path,_,search = raw.partition('?')
        if not re.fullmatch(r'/[a-zA-Z0-9_./-]*',path) or '//' in path or '..' in path or '/./' in path:
            raise Error('请求地址无效。',400)
        try:
            pairs = parse_qsl(search,keep_blank_values=True,max_num_fields=48,errors='strict')
        except ValueError:
            raise Error('请求参数无效。') from None
        query = dict(pairs)
        if len(query)!=len(pairs) or any(k.lower() in {'token','ticket','code','password','api_key'} for k in query):
            raise Error('请求参数无效。')
        size = headers.get('Content-Length','0')
        if not re.fullmatch('[0-9]{1,10}',size):
            raise Error('请求长度无效。')
        size = int(size)
        if self.command=='POST':
            limit = 2*1024**3 if path in LARGE_UPLOADS else 350*1024**2 if path in FORMS else 262144
            if not 0<size<=limit:
                raise Error('请求内容为空或过大。',413)
        elif size:
            raise Error('读取请求不接受正文。')
        return path,query,size

    def _session(self,token):
        header = f'{COOKIE}={token}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={28800 if token else 0}'
        return self.send_data(200,{'ok':True},extra_headers={'Set-Cookie':header})

    def _dispatch(self,path,query):
        app = self.server.app
        get = self.command=='GET'
        if get and path in PUBLIC_FILES:
            return self.serve(app.STATIC/path.removeprefix('/customer-ui/'))
        if get and path=='/customer-ui/access.js':
            return self.send_data(200,ui.LOGIN_JS,'text/javascript; charset=utf-8')
        history_file = path.removeprefix('/customer-ui/')
        history_ui = get and path.startswith('/customer-ui/') and history_file in HISTORY_FILES | {'history.js'}
        if not (get and path=='/customer' or history_ui or permitted(self.command,path)
                or not get and path in (API+'login',API+'logout')):
            raise Error('此入口未开放。',404)

        store = customers.store_for(app)
        token = customers.raw_cookie(self,COOKIE)
        if not get and path==API+'login':
            self.server.check_login_rate()
            body = customers.json_body(self)
            if set(body)!={'code'} or query:
                raise Error('请使用管理员签发的一次性访问码。',403)
            session = store.login_public(body['code'])
            store.logout_public(token)
            return self._session(session)
        try:
            self._owner = store.authenticate_public(token)
        except Error as exc:
            if exc.status==401 and get:
                if path=='/customer':
                    return self.send_data(200,ui.LOGIN_PAGE,'text/html; charset=utf-8',extra_headers=ui.POLICY)
                if path in (STUDIO,STUDIO+'/'):
                    return self.send_data(303,b'','text/plain',extra_headers={'Location':'/customer'})
            raise
        claimed = self.headers.get('X-Studio-Account')
        if claimed is not None and claimed!=self._owner:
            raise Error('账号已切换，请刷新页面。',401)
        if get and path=='/customer':
            if query.get('history')=='1':
                return self.send_data(200,ui.history_page(app.STATIC,self._owner),
                                      'text/html; charset=utf-8',extra_headers=ui.POLICY)
            return self.send_data(303,b'','text/plain',extra_headers={'Location':STUDIO})
        if history_ui:
            if history_file=='customer.js':
                return self.send_data(200,ui.history_script(app.STATIC),'text/javascript; charset=utf-8')
            if history_file=='history.js':
                return self.send_data(200,ui.HISTORY_JS,'text/javascript; charset=utf-8')
            return self.serve(app.STATIC/history_file)
        if not get and path==API+'logout':
            customers.json_body(self)
            store.logout_public(token)
            return self._session('')
        if not get and not claimed:
            raise Error('请刷新当前账号页面再操作。',401)
        if path.startswith(API):
            return customers.handle(app,self,path,query)
        import customer_studio
        return customer_studio.handle(app,self,path,query)

    def do_GET(self):
        self.close_connection = True
        try:
            self._route,query,size = self._validate()
            if size>262144:
                if not self.server._uploads.acquire(False):
                    raise Error('正在接收其他素材，请稍后再试。',429)
                try:
                    return self._dispatch(self._route,query)
                finally:
                    self.server._uploads.release()
            return self._dispatch(self._route,query)
        except Error as exc:
            customers.discard_rejected_small_body(self)
            return self.send_data(exc.status,{'ok':False,'message':str(exc)})
        except (BrokenPipeError, ConnectionError, ssl.SSLError, TimeoutError):
            return
        except Exception:
            return self.send_data(500,{'ok':False})

    do_POST = do_GET


def build_server(app, *, origin, certfile, keyfile, client_ca, port=9443):
    validate_origin(origin)
    if port in (8814,8834,8835,8836) or not 0<=port<=65535:
        raise ValueError('请指定独立的上游端口。')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_alpn_protocols(['http/1.1'])
    context.load_cert_chain(certfile,keyfile)
    context.load_verify_locations(cafile=client_ca)
    context.verify_mode = ssl.CERT_REQUIRED
    return Gateway(app, origin, context, port)


def main():
    parser = argparse.ArgumentParser(description='朝明AI 客户专用 HTTPS 上游，仅监听本机回环。')
    parser.add_argument('--enable',required=True,action='store_true')
    parser.add_argument('--origin',required=True)
    parser.add_argument('--certfile',required=True)
    parser.add_argument('--keyfile',required=True)
    parser.add_argument('--client-ca',required=True)
    parser.add_argument('--port',type=int,default=9443)
    args = vars(parser.parse_args())
    args.pop('enable')
    import server
    with build_server(server,**args) as gateway:
        print('客户专用 HTTPS 上游正在启动，仅接受本机代理的双向 TLS 连接。',flush=True)
        gateway.serve_forever()


if __name__=='__main__':
    main()
