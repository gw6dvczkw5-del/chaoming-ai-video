"""Customer API. Operator and administration routes stay local to the operator service.

Only the separate, authenticated customer gateway can dispatch public requests.
"""
import json
import mimetypes
import tempfile
import threading
import time
import uuid
from http.cookies import SimpleCookie
from urllib.parse import urlparse
from pathlib import Path

from customer_store import Store, Error, protect
import customer_jobs

_stores = {}
_lock = threading.Lock()
_attempts = {}
COOKIE = 'fx_customer_session'
ADMIN_COOKIE = 'fx_customer_admin'
API_VERSION = '20261219-customer-cloud1'
UI_FILES = {'customer.css','customer-models.css','customer.js','customer-admin.js','customer-switch.js',
            'shop-director-audio.js','promo-levels.js','promo-levels.css',
            'promo-smart-music.js','promo-smart-music.css',
            'promo-shoot-guide.js','promo-shoot-guide.css','customer-shot-editor.js','voice-performance.js','voice-performance.css',
            'promo-transitions.js','promo-transitions.css',
            'media-playback.js','media-playback.css','h3-duration-plan.js',
            'footage-upload.js','customer-reference-guide.js','reference-guide-matches.js',
            'creative-presets.js','creative-presets.css','creative-presets.json',
            'voice-previews/Serena.wav','voice-previews/Vivian.wav','voice-previews/Uncle_fu.wav','voice-previews/Dylan.wav',
            'brand.svg','brand.svg','cafe.svg'}
OPERATOR_PAGES = {'/','/create','/classic','/lab','/lab.html','/studio','/studio.html'}


def cookie_name(handler, name=COOKIE):
    # Cookies have no port scope. Namespacing avoids accidental QA collisions;
    # it does not replace a separate origin for public deployment.
    return f'{name}_{int(handler.server.server_address[1])}'


def raw_cookie(handler, name):
    try:
        values = SimpleCookie(handler.headers.get('Cookie',''))
        return values[name].value if name in values else ''
    except Exception:
        return ''


def cookie(handler, name=COOKIE):
    # Preserve old sessions until explicit sign-in/out. Unknown legacy tokens
    # lead to a switch page, never to authenticated customer data.
    return raw_cookie(handler, cookie_name(handler,name)) or raw_cookie(handler,name)


def revoke_cookies(store, handler, name=COOKIE):
    revoke = store.admin_logout if name == ADMIN_COOKIE else store.logout
    for token in {raw_cookie(handler,cookie_name(handler,name)),raw_cookie(handler,name)}:
        if token:
            revoke(token)


def session_headers(handler, name, value):
    base = '; HttpOnly; SameSite=Strict; Path=/; Max-Age='
    values = [f'{cookie_name(handler,name)}={value}{base}{28800 if value else 0}',
              f'{name}={base}0']
    if name == ADMIN_COOKIE:
        values.append(f'{name}=; HttpOnly; SameSite=Strict; Path=/api/customers/; Max-Age=0')
    return values


def block_legacy(handler, path):
    if handler.command == 'GET' and path in OPERATOR_PAGES and handler.is_local():
        try:
            safe_origin(handler)
        except Error as exc:
            return handler.send_data(exc.status,{'ok':False,'message':str(exc)})
        return handler.send_data(303,b'','text/plain; charset=utf-8',
                                 extra_headers={'Location':'/customer-switch'})
    return handler.send_data(403,{'ok':False,'message':'客户账号不能使用制作方接口，请先退出客户登录。',
                                  'code':'customer_context','switch_url':'/customer-switch'})


def is_route(path):
    return path in {'/customer','/customers','/customer-switch'} or path.startswith(('/api/customer/','/api/customers/','/customer-ui/'))


def store_for(app):
    key = str(Path(app.ROOT).resolve())
    with _lock:
        if key not in _stores:
            _stores[key] = Store(Path(app.ROOT)/'customer-data')
        store = _stores[key]
    return store


class PublicCustomer:
    """Implemented only by the separate mTLS listener. Never selected by a header."""
    def gateway_owner(self, path=None):
        raise Error('客户访问未通过验证。',403)


def safe_origin(handler):
    if isinstance(handler,PublicCustomer):
        # Shared upload and subtitle helpers call this again after authentication.
        handler.gateway_owner()
        return
    host = handler.headers.get('Host','')
    try:
        parsed = urlparse('http://'+host)
        actual_port = handler.server.server_address[1]
        if parsed.hostname not in {'127.0.0.1','localhost','::1'} or (parsed.port or 80) != actual_port or parsed.username:
            raise ValueError()
    except ValueError:
        raise Error('请从本机工作台地址打开。',403) from None
    origin = handler.headers.get('Origin')
    if origin and origin != 'http://'+host:
        raise Error('不允许跨站提交。',403)
    if handler.headers.get('Sec-Fetch-Site') == 'cross-site':
        raise Error('请直接打开工作台。',403)


def json_body(handler):
    try:
        length = int(handler.headers.get('Content-Length','0'))
        limit=262144 if urlparse(handler.path).path in {
            '/api/customer/promo-check','/api/creator/promo-check',
            '/api/customer/draft','/api/customer/quote','/api/creator/reference-guide/narration',
            '/api/customer/promo-library/reference-guide/narration','/api/creator/promo-music-plan',
            '/api/customer/promo-music-plan'} else 32768
        if not 0 < length <= limit:
            raise Error('请求内容超出允许大小。',413)
        if handler.headers.get('Content-Type','').split(';')[0] != 'application/json':
            raise Error('请求须使用JSON格式。',415)
        handler._customer_body_read = True
        p = json.loads(handler.rfile.read(length))
        if not isinstance(p,dict):
            raise ValueError()
        return p
    except (ValueError,UnicodeDecodeError):
        raise Error('请求格式不正确。') from None


def reply(handler, data, status=200, session=None, admin_session=None):
    headers = {'X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"}
    cookies = []
    if session is not None:
        cookies.extend(session_headers(handler,COOKIE,session))
    if admin_session is not None:
        cookies.extend(session_headers(handler,ADMIN_COOKIE,admin_session))
    if cookies:
        headers['Set-Cookie'] = cookies
    return handler.send_data(status, {'ok':True,**data,'request_id':getattr(handler,'_customer_request_id','')}, extra_headers=headers)


def pagination(query):
    try:
        page=int(query.get('page','1'))
        page_size=int(query.get('page_size','20'))
        if not 1 <= page <= 1000000 or not 1 <= page_size <= 100:
            raise ValueError()
        return page,page_size
    except (TypeError,ValueError):
        raise Error('分页参数无效。') from None


def send_requested_asset(app, handler, path, name, query):
    if query.get('preview') == '1' and query.get('download') != '1':
        import browser_preview
        return browser_preview.send(app, handler, path, name)
    return send_asset(handler, path, name, query.get('download') == '1')


def send_asset(handler, path, name, download=False):
    if not path.is_file():
        raise Error('素材文件不存在。',404)
    # Authenticated range requests permit seeking without making media public.
    size = path.stat().st_size
    start,end,status = 0,size-1,200
    value = handler.headers.get('Range','')
    if value:
        import re
        match = re.fullmatch(r'bytes=(\d*)-(\d*)',value)
        if not match or not any(match.groups()):
            raise Error('不支持的播放范围。',416)
        if match[1]:
            start = int(match[1])
            if match[2]:
                end = min(size-1, int(match[2]))
        else:
            start = max(0, size - int(match[2]))
        if not 0 <= start <= end < size:
            raise Error('播放范围无效。',416)
        status=206
    from urllib.parse import quote
    handler.send_response(status)
    for key,val in {'Content-Type':mimetypes.guess_type(str(path))[0] or 'application/octet-stream',
                    'Content-Length':str(end-start+1),'Cache-Control':'no-store',
                    'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Accept-Ranges':'bytes',
                    'Content-Disposition':(('attachment' if download else 'inline') +
                                           ("; filename*=UTF-8''"+quote(name) if name else ''))}.items():
        handler.send_header(key,val)
    if status==206:
        handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
    handler.end_headers()
    try:
        with path.open('rb') as stream:
            stream.seek(start)
            remaining=end-start+1
            while remaining:
                chunk=stream.read(min(256*1024,remaining))
                if not chunk: break
                handler.wfile.write(chunk); remaining-=len(chunk)
    except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
        handler.close_connection=True


def discard_rejected_small_body(handler):
    # On Windows, closing with an unread request body can reset the connection
    # before the caller receives its 4xx JSON. Drain only a bounded small body,
    # with a short timeout; never receive a rejected media upload in full.
    if handler.command!='POST' or getattr(handler,'_customer_body_read',False):
        return
    try:
        length=int(handler.headers.get('Content-Length','0'))
        if not 0<length<=32768 or handler.headers.get('Transfer-Encoding'):
            return
        previous=handler.connection.gettimeout()
        try:
            handler.connection.settimeout(.5)
            handler.rfile.read(length)
        finally:
            handler.connection.settimeout(previous)
    except (ValueError,OSError,AttributeError):
        pass


def upload_project_asset(app, handler, store, owner, query):
    import phone_video_upload
    project, name = query.get('project'), query.get('name','')
    extension = Path(name).suffix.lower()
    video = extension in {'.mp4', '.mov', '.m4v', '.webm', '.mkv'}
    mode = query.get('mode', 'original')
    if mode not in {'original','compress'} or (mode=='compress' and not video):
        raise Error('请选择有效的视频保存方式。')
    try:
        length = int(handler.headers.get('Content-Length','0'))
    except ValueError:
        raise Error('上传长度不正确。') from None
    if handler.headers.get('Transfer-Encoding') or length<=0:
        raise Error('需要完整的上传文件及长度。')
    if length>(2*1024**3 if video else 100*1024**2):
        raise Error('每段原视频最多 2 GB。' if video else '图片和音频每份最多 100 MB。',413)
    store.check_project_upload(owner, project, length if mode=='original' else 0)
    # Legacy callers also use MP4/WebM to upload audio-only recordings.
    if video and ('mode' in query or length>100*1024**2):
        with phone_video_upload.staged(app,handler,store.root,name,mode) as (source,meta):
            if meta['storage_mode']=='compress':
                name = str(Path(name).with_suffix('.mp4'))
            aid = store.adopt_staged_upload(owner,project,name,source)
            return {'id':aid,**{key:meta[key] for key in ('size','original_size','storage_mode','compression_skipped') if key in meta}}
    # Stage even the smaller mixed-media route without a buffer the size of the file.
    with tempfile.TemporaryDirectory(dir=store.root, prefix='incoming-asset-') as folder:
        source = Path(folder)/'incoming'
        remaining = length
        handler._customer_body_read = True
        with source.open('wb') as stream:
            while remaining:
                chunk = handler.rfile.read(min(remaining, 256*1024))
                if not chunk:
                    raise Error('上传中断，请重新选择这份素材。')
                stream.write(chunk)
                remaining -= len(chunk)
        return {'id':store.adopt_staged_upload(owner,project,name,source)}


def handle(app, handler, path, query):
    handler._customer_body_read = False
    handler._customer_request_id = uuid.uuid4().hex[:12]
    try:
        public = isinstance(handler,PublicCustomer)
        if public:
            # The gateway owns sign-in, sign-out, cookies, and the public UI.
            if not path.startswith('/api/customer/') or path in {
                    '/api/customer/login','/api/customer/logout','/api/customer/register'}:
                raise Error('此入口未开放。',403)
            owner = handler.gateway_owner(path)
        else:
            if not handler.is_local():
                raise Error('客户接口当前仅本机验证，尚未开放公网。',403)
            safe_origin(handler)
        method=handler.command
        admin = path=='/customers' or path.startswith('/api/customers/')
        if admin and cookie(handler) and path!='/customers':
            raise Error('请先退出客户账号，再在本机进入管理页面。',403)
        if method=='GET' and path in {'/customer','/customers','/customer-switch'}:
            file = 'customer-switch.html' if path=='/customer-switch' else ('customer-admin.html' if admin else 'customer.html')
            return handler.send_data(200,(app.STATIC/file).read_bytes(),'text/html; charset=utf-8',
                                     extra_headers={'X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
        if method=='GET' and path.startswith('/customer-ui/'):
            name=path.removeprefix('/customer-ui/')
            if name not in UI_FILES:
                raise Error('页面资源不存在。',404)
            return handler.serve(app.STATIC/name)
        store=store_for(app)
        if path=='/api/customers/login' and method=='POST':
            return reply(handler,{},admin_session=store.admin_login(json_body(handler).get('ticket')))
        if path=='/api/customer/register' and method=='POST':
            p=json_body(handler)
            address='register:'+handler.client_address[0]
            with _lock:
                now=time.time()
                attempts=[t for t in _attempts.get(address,[]) if t>now-60]
                if len(attempts)>=5:
                    raise Error('申请提交过多，请一分钟后再试。',429)
                _attempts[address]=attempts+[now]
            # A customer cannot choose approval state, budget or owner.
            return reply(handler,store.register(p.get('phone'),p.get('name',''),password=p.get('password')))
        if path=='/api/customer/login' and method=='POST':
            p=json_body(handler)
            address=handler.client_address[0]
            with _lock:
                now=time.time()
                attempts=[t for t in _attempts.get(address,[]) if t>now-60]
                if len(attempts)>=10:
                    raise Error('登录尝试过多，请一分钟后再试。',429)
                _attempts[address]=attempts+[now]
            session=store.login_phone(p.get('phone'),p.get('password')) if 'phone' in p else store.login(p.get('code'))
            revoke_cookies(store,handler,ADMIN_COOKIE)
            return reply(handler,{},session=session,admin_session='')
        studio_account=handler.headers.get('X-Studio-Account')
        if studio_account and path.startswith('/api/customer/') and (owner if public else store.authenticate(cookie(handler)))!=studio_account:
            raise Error('账号已切换，请重新进入工作台。',401)
        if path=='/api/customer/logout' and method=='POST':
            json_body(handler)
            revoke_cookies(store,handler)
            return reply(handler,{},session='')
        if admin:
            store.require_admin(cookie(handler,ADMIN_COOKIE))
            if method=='GET' and path=='/api/customers/operations':
                import customer_backup
                return reply(handler,customer_backup.operations(store))
            if method=='GET' and path=='/api/customers/overview':
                with store.connect() as db:
                    accounts=[dict(r) for r in db.execute("SELECT a.id,a.name,a.phone,a.status,a.deleted_at,a.enabled,a.budget,a.task_limit,"
                        "coalesce(sum(CASE WHEN j.accounting='held' AND j.billing_mode='budget' THEN j.amount ELSE 0 END),0) AS held_fen,"
                        "coalesce(sum(CASE WHEN j.accounting='estimated' AND j.billing_mode='budget' THEN j.amount ELSE 0 END),0) AS estimated_used_fen,"
                        "coalesce(sum(CASE WHEN j.accounting IN ('held','estimated') THEN 1 ELSE 0 END),0) AS task_count FROM accounts a LEFT JOIN jobs j ON j.owner=a.id GROUP BY a.id ORDER BY a.created DESC")]
                    for account in accounts:account['available_fen']=max(0,account['budget']-account['held_fen']-account['estimated_used_fen'])
                    pending=[{k:r[k] for k in ('id','owner','kind','amount','billing_mode','points','remote_id','submitted','message','updated')}
                             for r in db.execute("SELECT * FROM jobs WHERE status='needs_review' ORDER BY created")]
                    counts=dict(db.execute('SELECT status,count(*) FROM jobs GROUP BY status'))
                for account in accounts:
                    account['wallet']=store.wallet(account['id'],include_inactive=True)
                import customer_backup
                return reply(handler,{'accounts':accounts,'settings':store.settings(),'h3_profiles':store.h3_profiles(),'wallet_pricing':store.wallet_pricing(),
                                      'pending':pending,'counts':counts,'backup':customer_backup.status(store),
                                      'deployment':'local_pilot','api_version':API_VERSION})
            if method=='GET' and path=='/api/customers/services':
                import customer_services
                return reply(handler,{'services':customer_services.public_settings(store)})
            if method=='GET' and path=='/api/customers/ledger':
                page,size=pagination(query)
                return reply(handler,store.wallet_ledger(query.get('id'),page,size,include_inactive=True))
            if method!='POST':
                raise Error('管理接口不存在。',404)
            p=json_body(handler)
            if path in ('/api/customers/public-invite','/api/customers/public-revoke'):
                if p.get('confirmed') is not True:raise Error('请先确认变更公网访问权限。')
                revoke=path.endswith('-revoke')
                code=store.issue_public(p.get('id'),revoke=revoke)
                return reply(handler,{'code':code or '', 'expires':0 if revoke else time.time()+86400,'revoked':revoke})
            if path in ('/api/customers/backup','/api/customers/verify-backup'):
                if p.get('confirmed') is not True:raise Error('请先确认备份操作。')
                import customer_backup
                return reply(handler,{'started':customer_backup.schedule(store,verify=path.endswith('/verify-backup'))})
            if path=='/api/customers/check-cosyvoice':
                import customer_services
                import customer_cosyvoice
                if p:
                    raise Error('连接检查使用本机后台已保存的百炼设置。')
                profile=customer_services._voice_profile(customer_services.settings(store),'cosyvoice')
                if not profile.get('tts_key'):
                    raise Error('请先保存阿里云百炼北京的 API Key。')
                customer_cosyvoice.check_key(customer_services.protect(profile['tts_key'],decrypt=True),
                                             workspace_id=profile.get('cosy_workspace_id',''))
                return reply(handler,{'model':'cosyvoice-v3-flash','message':'已连通阿里云百炼北京音色管理接口。'})
            if path=='/api/customers/check-chat-model':
                raise Error('AI 对话功能已移除。', 410)
            if path=='/api/customers/create':
                if 'phone' in p:
                    return reply(handler,store.register(p.get('phone'),p.get('name',''),p.get('budget','0'),p.get('task_limit',20),password=p.get('password')))
                return reply(handler,store.create_account(p.get('name'),p.get('budget','0'),p.get('task_limit',20)))
            if path=='/api/customers/review':
                store.review_account(p.get('id'),p.get('decision'),p.get('budget','0'),p.get('task_limit',20))
            elif path in {'/api/customers/delete','/api/customers/restore'}:
                if p.get('confirmed') is not True:
                    raise Error('请先确认账号操作。')
                action=store.delete_account if path.endswith('/delete') else store.restore_account
                action(p.get('id'))
            elif path=='/api/customers/update':
                store.update_account(p.get('id'),p.get('budget'),p.get('task_limit'),p.get('enabled'))
            elif path=='/api/customers/rotate':
                return reply(handler,{'login_code':store.rotate_code(p.get('id'))})
            elif path=='/api/customers/settings':
                if p.get('provider') != store.settings()['provider'] and any(
                        j.get('status') not in {'completed','failed','unknown','canceled','interrupted'}
                        and (not j.get('kind') or 'h3' in j['kind'] or 'photo' in j['kind'])
                        for j in list(getattr(app,'JOBS',{}).values())):
                    raise Error('制作端可能有进行中的口播任务，请结束后再切换平台。',409)
                store.save_settings(p)
            elif path=='/api/customers/services':
                import customer_services
                customer_services.save_settings(store,p)
            elif path=='/api/customers/wallet':
                store.configure_wallet(p.get('id'),p.get('enabled'))
            elif path=='/api/customers/credit':
                return reply(handler,store.credit_points(p.get('id'),p.get('points'),p.get('reference'),p.get('note'),
                                                        p.get('source','gift'),p.get('paid_yuan','0')))
            elif path=='/api/customers/pricing':
                if not ('rates' in p or 'mode' in p) or ('mode' in p and p['mode'] is None):
                    raise Error('请提供有效的积分价格或计价方式。')
                store.save_wallet_pricing(p.get('rates',{}), mode=p.get('mode'))
            elif path=='/api/customers/resolve':
                if p.get('confirmed') is not True:
                    raise Error('请先核对供应商订单，确认后再结案。')
                store.resolve(p.get('id'),p.get('consume'),p.get('note'))
            else:
                raise Error('管理接口不存在。',404)
            return reply(handler,{})
        if not public:
            owner=store.authenticate(cookie(handler))
        if method=='GET' and path.startswith('/api/customer/music-assets/'):
            import music_catalog
            name = path.removeprefix(music_catalog.CUSTOMER_URL_PREFIX)
            if not name.endswith('.mp3'):
                raise Error('曲目不存在。',404)
            try:
                audio = music_catalog.resolve_customer_preset(name[:-4])
            except ValueError:
                raise Error('曲目暂不可用，请重新选曲。',404) from None
            return send_asset(handler,audio,audio.name)
        if path in {'/api/customer/promo-mix/info','/api/customer/promo-mix/save','/api/customer/promo-mix/track'}:
            import promo_levels
            return promo_levels.customer_http(app,store,owner,handler,path.rsplit('/',1)[1],query)
        if path == '/api/customer/test-recharges' or path.startswith('/api/customer/test-recharges/'):
            if public:
                raise Error('此入口未开放。',403)
            import customer_recharges
            return customer_recharges.handle(store, handler, owner, path, query)
        if path=='/api/customer/assistant' or path.startswith('/api/customer/assistant/'):
            raise Error('AI 对话功能已移除。', 410)
        if path=='/api/customer/promo-check' and method=='POST':
            import promo_final_check
            return promo_final_check.customer_http(app,store,owner,handler)
        if path=='/api/customer/promo-library' or path.startswith('/api/customer/promo-library/'):
            if path == '/api/customer/promo-library/reference-guide/footage':
                if method != 'POST':
                    raise Error('请提交需要选镜的门店清单。', 405)
                import shop_reference_store
                guide = shop_reference_store.match_footage(app, store, owner, query.get('merchant_id'),
                                                          json_body(handler), operator=False)
                return reply(handler, {'guide':guide})
            if path == '/api/customer/promo-library/reference-guide/narration':
                if method != 'POST':
                    raise Error('请提交要保存的台词。', 405)
                import shop_reference_store
                guide = shop_reference_store.save_narration(store, owner, query.get('merchant_id'), json_body(handler))
                return reply(handler, {'guide':guide})
            if path == '/api/customer/promo-library/reference-guide/media':
                if method != 'GET':
                    raise Error('此操作不支持。', 405)
                import shop_reference_store
                source = shop_reference_store.reference_media(store, owner, query.get('merchant_id'), query.get('guide_id'))
                if query.get('download') == '1':
                    return send_asset(handler, source, '参考原片.mp4')
                import browser_preview
                return browser_preview.send(app, handler, source, '参考原片.mp4')
            if path == '/api/customer/promo-library/reference-guide':
                import customer_reference_guide
                return customer_reference_guide.handle(app, handler, store, owner, query)
            import promo_library
            if method == 'POST' and path == '/api/customer/promo-library/upload':
                item = promo_library.upload_customer_video(app,store,owner,query,handler)
                return reply(handler,{'item':item})
            return promo_library.handle_customer(app,handler,store,owner,path,query,json_body(handler) if method=='POST' else None)
        if path=='/api/customer/library' or path.startswith('/api/customer/library/'):
            import avatar_library
            return avatar_library.handle_customer(app,handler,store,owner,path,query,json_body(handler) if method=='POST' else None)
        if method=='GET':
            if path=='/api/customer/state':
                data=store.snapshot(owner)
                data['studio_url']='/customer/studio'
                return reply(handler,data)
            if path=='/api/customer/capabilities':
                import customer_media
                import natural_voice
                capabilities=customer_media.capabilities(store,app)
                engine=natural_voice.runtime(app)
                configured=store.settings()
                media=bool(app.FFMPEG and app.FFPROBE)
                local=bool(engine and engine.get('mode')=='local-qwen')
                capabilities['narration']={'ready':local,'reason':'本机四种自然音色。' if local else '本机音色组件未配置，可上传或录制旁白。'}
                capabilities['promo']={'ready':media,'reason':'用实拍素材和已准备的旁白制作宣传片。' if media else '视频处理组件未配置。'}
                pricing=store.wallet_pricing()
                manual=store.wallet(owner)['enabled'] and pricing['mode']=='manual'
                available={tier:bool(configured.get('key_configured') and configured.get('rate_'+tier) is not None
                                     and (not manual or pricing['rates'].get('h3_'+tier+'_per_second') is not None))
                           for tier in ('768','1080','1080_long','2k')}
                capabilities['h3']={'ready':any(available.values()), 'provider':configured['provider'], 'tiers':available,
                                     'reason':'使用制作方配置的 H3 服务，提交前显示本次费用。' if any(available.values())
                                     else '制作方尚未开通照片口播或填写对应价格，可先准备照片、台词和声音。'}
                return reply(handler,{'capabilities':capabilities})
            if path=='/api/customer/jobs':
                page,size=pagination(query)
                return reply(handler,store.list_jobs(owner,query.get('project'),page,size,query.get('status')))
            if path=='/api/customer/submission-receipt':
                return reply(handler,store.submission_receipt(owner,query.get('quote')))
            if path=='/api/customer/wallet':
                return reply(handler,{'wallet':store.wallet(owner)})
            if path=='/api/customer/ledger':
                page,size=pagination(query)
                return reply(handler,store.wallet_ledger(owner,page,size))
            if path.startswith('/api/customer/assets/'):
                row=store.asset(owner,path.removeprefix('/api/customer/assets/'))
                return send_requested_asset(app,handler,store.asset_path(row),row['name'],query)
            raise Error('客户接口不存在。',404)
        if method!='POST':
            raise Error('不支持的请求方式。',405)
        if path=='/api/customer/upload':
            return reply(handler,upload_project_asset(app,handler,store,owner,query))
        p=json_body(handler)
        if path=='/api/customer/promo-music-plan':
            from smart_music import plan_music
            try:
                plan = plan_music(p.get('shots'),duration=p.get('duration'),
                                  narration=p.get('narration',''),customer=True,ffmpeg=app.FFMPEG)
            except ValueError as exc:
                raise Error(str(exc)) from None
            except OverflowError:
                raise Error('请检查配乐时长和镜头时间。') from None
            except OSError:
                raise Error('暂时无法读取配乐，请稍后重试。',503) from None
            return reply(handler,{'plan':plan})
        if path=='/api/customer/projects':
            return reply(handler,{'id':store.create_project(owner,p.get('name'),p.get('kind'))})
        if path in {'/api/customer/project-assets/remove','/api/customer/project-assets/restore'}:
            from customer_project_assets import set_removed
            return reply(handler,set_removed(store,owner,p.get('project'),p.get('asset'),
                                             path.endswith('/remove'),p.get('keep_caption',False),p.get('close_quotes',False)))
        if path=='/api/customer/draft':
            return reply(handler,{'revision':store.save_draft(owner,p.get('project'),p.get('revision'),p.get('draft'))})
        if path=='/api/customer/quote':
            if p.get('kind')=='narration':
                import natural_voice
                engine=natural_voice.runtime(app)
                if not engine or engine['mode']!='local-qwen':
                    raise Error('本机配音未就绪，请使用已录好的旁白。')
            if p.get('kind')=='promo':
                import customer_media
                customer_media.check_promo_timing(store,owner,p.get('payload'),app.FFPROBE)
            if p.get('kind')=='h3' and isinstance(p.get('payload'),dict) and 'reference_scene' in p['payload']:
                return reply(handler,{'quote':store.quote(owner,'h3',p['payload'],ffprobe=app.FFPROBE,public=public)})
            return reply(handler,{'quote':store.quote(owner,p.get('kind'),p.get('payload'),public=public)})
        if path=='/api/customer/jobs':
            job,created=store.submit(owner,p.get('quote_id'),handler.headers.get('Idempotency-Key',''),public=public)
            if not public:  # Keep the existing single queue manager in the local operator process.
                customer_jobs.start(store)
            return reply(handler,{'job':store.public_job(job),'reused':not created},202)
        if path=='/api/customer/retire-quote':
            return reply(handler,store.submission_receipt(owner,p.get('quote_id'),retire=True))
        if path=='/api/customer/cancel':
            store.cancel(owner,p.get('id'))
            return reply(handler,{})
        raise Error('客户接口不存在。',404)
    except Error as exc:
        discard_rejected_small_body(handler)
        handler.close_connection=True
        return handler.send_data(exc.status,{'ok':False,'message':str(exc),'request_id':handler._customer_request_id,
                                             **({'code':exc.code} if exc.code else {})})
    except Exception:
        handler.close_connection=True
        print('[customers] request failed '+handler._customer_request_id,flush=True)
        return handler.send_data(500,{'ok':False,'message':'操作未完成，请联系制作方检查服务。不会自动重复提交云生成。',
                                      'request_id':handler._customer_request_id})
