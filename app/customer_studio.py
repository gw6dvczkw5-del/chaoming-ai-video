"""Shared customer studio transport. Only a verified customer session selects a workspace."""
import json
import math
from pathlib import Path
import re
import time
import uuid

import customers
from customer_store import Error
import customer_studio_projects as data
from customer_studio_projects import PREFIX

# All other application assets come from creator.html itself, including future script updates.
EXTRA_STATIC = {
    'customer-studio.js','customer-studio-jobs.js','customer-studio-director.js','customer-studio.css',
    'customer-studio-photo.html','customer-studio-photo.js','customer-studio-photo.css',
    'styles.css','app.js','photo-studio.css','photo-studio.js','photo-delivery.json',
    'creative-presets.json','reference-voices.js','promo-shoot-guide.css',
    'voice-previews/Serena.wav','voice-previews/Vivian.wav','voice-previews/Uncle_fu.wav','voice-previews/Dylan.wav',
}
PHOTO = 'customer-studio-photo.html'
MEDIA = ('/uploads/','/results/','/voices/')
MAX_FORM = 350*1024**2


def _page_links(html):
    return re.sub(r'(?<![\w/])/(static|api/creator/caption-font)/',PREFIX+r'/\1/',html)


def _ui(app, handler, path):
    main = (app.STATIC/'creator.html').read_text(encoding='utf-8')
    frame = path == '/static/'+PHOTO
    if path.startswith('/static/'):
        name = path[len('/static/'):]
        if name.startswith('merchant-music/'):
            import music_catalog
            key = name.removeprefix('merchant-music/')
            if key=='catalog.json':
                return customers.reply(handler,music_catalog.customer_presets())
            if key.endswith('.mp3') and music_catalog.TRACK_ID.fullmatch(key[:-4]):
                audio = music_catalog.resolve_customer_preset(key[:-4])
                return customers.send_asset(handler,audio,audio.name)
            raise Error('曲目不存在。',404)
        linked = set(re.findall(r'(?:src|href|srcset)="/static/([a-zA-Z0-9_./-]+)', main))
        if name.startswith('reference-voices/'):
            # Only the bundled sample cuts are public. Never mirror a personal voice library.
            catalog = json.loads((app.STATIC/'reference-voices/catalog.json').read_text(encoding='utf-8'))
            voices = []
            for row in catalog['voices']:
                key = row['id']
                if not re.fullmatch(r'cut-(?:0[1-9]|1[0-5])',key):
                    continue
                base = 'reference-voices/' + key
                linked.update((base+'.mp3',base+'.wav'))
                voices.append(dict(id=key,name=row['name'],preview_url='/static/'+base+'.mp3',
                                   reference_url='/static/'+base+'.wav'))
            if name=='reference-voices/catalog.json':
                return customers.reply(handler,dict(voices=voices))
        if not name or name not in (linked | EXTRA_STATIC):
            raise Error('页面资源不存在。',404)
        file = app.STATIC/name
        if file.resolve()!=file.absolute() or not file.is_file():
            raise Error('页面资源不可用。',404)
        if file.suffix=='.css':
            return handler.send_data(200,_page_links(file.read_text(encoding='utf-8')).encode(),
                                     'text/css; charset=utf-8')
        if not frame:
            return handler.serve(file)
        main = file.read_text(encoding='utf-8')
        form = (app.STATIC/'index.html').read_text(encoding='utf-8')
        fragment = form.split('<div id="talkingFields">',1)[1].split('<section class="card promo-studio"',1)[0]
        if '</form>' not in fragment or '<section class="card promo-studio"' in fragment:
            raise Error('口播表单已更新，请刷新页面。',503)
        main = main.replace('<!-- h3-shared-form -->',fragment)
    else:
        init = (f'<script src="{PREFIX}/static/customer-studio.js?v=1" data-account="{app.OWNER}"></script>'
                f'<script src="{PREFIX}/static/customer-studio-jobs.js?v=20261216-freshcut1"></script>'
                f'<script src="{PREFIX}/static/customer-studio-director.js?v=1"></script>')
        main = main.replace('<head>','<head>'+init,1)
        main = main.replace('</head>',f'<link rel="stylesheet" href="{PREFIX}/static/customer-studio.css?v=1"></head>',1)
        main = main.replace('AI 分析参考片与已有实拍 <small>使用本机 Codex 额度</small>',
                            '分析参考片与已有实拍 <small>本地识别画面，按本店资料推荐拍法</small>')
        main = main.replace('AI 看本店实拍，按参考片节奏挑片段、写旁白。分析使用本机 Codex 额度。',
                            '根据实拍画面和参考片节奏选镜，生成的旁白可逐句调整。')
        main = main.replace('AI 分析画面内容 <small>拆解开场与收尾；在本店拍摄清单中同时分析已有实拍。使用本机 Codex 额度。</small>',
                            '生成拍摄清单时识别画面 <small>直接拆解时按参考片的切点和画面搭配实拍。</small>')
    headers = {
        'X-Frame-Options': 'SAMEORIGIN' if frame else 'DENY',
        'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
           "media-src 'self' blob:; img-src 'self' blob: data:; font-src 'self' data:; connect-src 'self' blob:; "
           "object-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors " + ("'self'" if frame else "'none'"),
    }
    return handler.send_data(200,_page_links(main).encode(),'text/html; charset=utf-8',extra_headers=headers)


def _body(handler):
    size = int(handler.headers.get('Content-Length','0'))
    if handler.headers.get('Transfer-Encoding') or not 0<size<=262144:
        raise Error('提交内容过大或为空。',413)
    if handler.headers.get_content_type()!='application/json':
        raise Error('请使用 JSON 提交。',415)
    handler._customer_body_read = True
    body = handler.read_json()
    if not isinstance(body,dict):
        raise Error('提交格式无效。')
    return body


def _options(app):
    import creator, customer_media
    caps = customer_media.capabilities(app.STORE,app.ORIGINAL)
    result = creator.options(app.ORIGINAL)
    result['script_writer'] = dict(ready=caps['script']['ready'],label='按当前账号权限写作')
    result.update(voice_clone={'configured':bool(caps.get('voice_clone',{}).get('ready')),'requires_key':False},
                  llm_ready=caps['script']['ready'],title_recommendations_ready=caps['script']['ready'],
                  preview_instance=False)
    return result


def _h3(app):
    settings = app.STORE.settings()
    pricing = app.STORE.wallet_pricing()
    manual = app.STORE.wallet(app.OWNER)['enabled'] and pricing['mode']=='manual'
    tiers = {k:bool(settings['key_configured'] and settings.get('rate_'+k) is not None
                    and (not manual or pricing['rates'].get('h3_'+k+'_per_second') is not None))
             for k in ('768','1080','1080_long','2k')}
    return dict(configured=any(tiers.values()), provider=settings['provider'], tiers=tiers,
                single_1080p=tiers['1080_long'] and settings['provider']=='metaso',
                metaso_standard_fen_per_second={})


def _voice(app,handler,path):
    """Recordings belong to one account. Operator voice_index.json is never consulted."""
    action = path.rsplit('/',1)[1]
    file = app.VOICES/'index.json'
    with app.LOCK:
        items = json.loads(file.read_text(encoding='utf8')) if file.is_file() else []
        if action=='list' and handler.command=='GET':
            return customers.reply(handler,{'items':items})
        if handler.command!='POST' or action not in {'save','delete'}:
            raise Error('不支持这个录音操作。',405)
        result = {}
        if action=='save':
            if int(handler.headers.get('Content-Length','0'))>21*1024**2:
                raise Error('录音过大，请重新录制。',413)
            fields,files = handler.read_multipart()
            handler._customer_body_read=True
            name,blob=(files or {}).get('audio',('',b''))
            ext=Path(name).suffix.lower()
            duration = float((fields or {}).get('duration') or 0)
            if (ext not in app.ORIGINAL.VOICE_EXTS or not blob or len(blob)>20*1024**2
                    or not math.isfinite(duration) or not 0<=duration<=300):
                raise Error('录音格式或时长无效。')
            app.VOICES.mkdir(parents=True,exist_ok=True)
            key='voice-'+uuid.uuid4().hex+ext
            (app.VOICES/key).write_bytes(blob)
            result['item']=dict(name=key,size=len(blob),duration=round(duration,1),
                                created=time.time(),url=PREFIX+'/voices/'+key)
            items.insert(0,result['item'])
            removed=items[app.ORIGINAL.VOICE_KEEP:]
            items=items[:app.ORIGINAL.VOICE_KEEP]
        else:
            name=customers.json_body(handler).get('name')
            removed=[row for row in items if row['name']==name]
            if not removed:
                raise Error('录音已不存在。',404)
            items.remove(removed[0])
        tmp=file.with_suffix('.tmp')
        tmp.write_text(json.dumps(items),encoding='utf8')
        tmp.replace(file)
        for old in removed:
            if re.fullmatch(r'voice-[a-f0-9]{32}\.[a-z0-9]+',old['name']):
                (app.VOICES/old['name']).unlink(missing_ok=True)
        return customers.reply(handler,{**result,'items':items})


def _shops(app,handler,path,query):
    import promo_library, projects, creator
    owner,store = app.OWNER, app.STORE
    suffix = path.removeprefix('/api/creator/promo-library')
    if handler.command=='GET':
        return promo_library.handle_customer(app,handler,store,owner,'/api/customer/promo-library'+suffix,query)
    if suffix=='/upload':
        item = promo_library.upload_customer_video(app,store,owner,query,handler)
        return customers.reply(handler,dict(item=item))
    body = _body(handler)
    if suffix=='/use':
        # The shared picker is available even before a draft exists. Keep the original
        # library ID on these immutable links, for store.use_promo_video at quote time.
        ids = body.get('ids')
        if not isinstance(ids,list) or not 0<len(ids)<=500 or any(not isinstance(i,str) for i in ids):
            raise Error('请选择门店实拍。')
        entries = [promo_library.get_entry(store,owner,key) for key in ids]
        if len({row['merchant_id'] for row in entries})!=1:
            raise Error('请从同一家门店选取素材。')
        items = []
        for entry in entries:
            source = promo_library.resolve_path(store,owner,entry['id'])
            target = app.UPLOADS/('promo-library-'+entry['id']+entry['ext'])
            if creator.fingerprint(source)!=entry['source_hash']:
                raise Error('原视频已更改，请重新上传。',409)
            app.UPLOADS.mkdir(parents=True, exist_ok=True)
            projects.link_footage(source,target)
            items.append(dict(promo_library.public_entry(entry),url=creator.ref(app,target)))
        merchant = promo_library.public_merchant(promo_library.get_merchant(store,owner,entries[0]['merchant_id']))
        return customers.reply(handler,dict(items=items,merchant=merchant))
    if suffix=='/register' and body.get('source'):
        if body.get('consent') is not True:
            raise Error('请确认有权使用这段门店实拍。')
        import avatar_library
        source = data.source(app,body['source'])
        if source.suffix not in promo_library.VIDEO:
            raise Error('请选择门店实拍。')
        merchant = promo_library.get_merchant(store,owner,body.get('merchant_id'))
        item = promo_library._store_video(app,store,owner,merchant,avatar_library._name(body.get('name')),
                    promo_library._category(body.get('category','other')),source,{'source_asset':'','source_project':''})
        return customers.reply(handler,dict(item=item))
    return promo_library.handle_customer(app,handler,store,owner,'/api/customer/promo-library'+suffix,query,body)


def _library(app,handler,path,query):
    import avatar_library, projects
    owner,store=app.OWNER,app.STORE
    suffix=path.removeprefix('/api/creator/library')
    url='/api/customer/library'
    if handler.command=='GET':
        return avatar_library.handle_customer(app,handler,store,owner,url+suffix,query)
    body = _body(handler)
    action = body.get('action') if suffix=='/action' else suffix.rsplit('/',1)[-1]
    if action=='use':
        entry = avatar_library.get_entry(store,owner,body.get('id'))
        result = {'item':avatar_library.public(entry)}
        if entry['kind']=='voice_clone':
            result['voice_profile_id']=entry['id']
        elif entry['kind']=='voice_sample':
            src = avatar_library.resolve_path(store,owner,entry['id'])
            key = 'sample-'+entry['id']+src.suffix
            app.UPLOADS.mkdir(parents=True,exist_ok=True)
            projects.link_footage(src,app.UPLOADS/key)
            result.update(source='/uploads/'+key,url='/uploads/'+key,duration=entry['duration'],
                          has_audio=entry['has_audio'],has_video=entry['has_video'])
        else:
            raise Error('请选择声音参考或本人音色。')
        return customers.reply(handler,result)
    if action in ('save_sample','register'):
        if body.get('consent') is not True:
            raise Error('请确认有权保存并复用这份声音素材。')
        if body.get('source'):
            src=data.source(app,body['source'])
            if src.suffix not in avatar_library.AUDIO or src.stat().st_size>20*1024**2:
                raise Error('请选择 20 MB 以内的录音。')
            item=avatar_library.register_media(app,store,owner,dict(body,kind='voice_sample'),studio_source=src)
            return customers.reply(handler,dict(item=avatar_library.public(item)))
        body.update(kind='voice_sample')
        action='register'
    if action not in ('register','rename','restore','remove'):
        raise Error('请在个人音色库中管理本人音色。',403)
    return avatar_library.handle_customer(app,handler,store,owner,url+'/'+action,query,body)


def _reference(app,handler,path,query):
    """Only the existing local customer analyser may process this account's footage."""
    import customer_reference_guide, promo_reference, reference_edit
    import shop_reference_store as guides
    from reference_source import MAX_VIDEO, reference_source
    store, owner = app.STORE, app.OWNER
    route = '/api/creator/reference-guide'
    if handler.command=='GET':
        if path==route:
            return customers.reply(handler,dict(guide=guides.get(store,owner,query.get('shop_id'))))
        if path==route+'/media':
            src=guides.reference_media(store,owner,query.get('shop_id'),query.get('guide_id'))
            return customers.send_requested_asset(app,handler,src,'参考原片.mp4',dict(query,preview='1'))
        raise Error('请提交参考视频或门店清单。',405)
    if path in {route+'/narration',route+'/footage'}:
        body = _body(handler)
        mid = body.get('shop_id')
        if path.endswith('/footage'):
            guide = guides.match_footage(app,store,owner,mid,body,operator=False)
        else:
            guide = guides.save_narration(store,owner,mid,body)
        return customers.reply(handler,dict(guide=guide))
    size = int(handler.headers.get('Content-Length','0'))
    if not 0 < size <= MAX_VIDEO + 65536:
        raise Error('请上传 300 MB 以内的参考视频。',413)
    if handler.headers.get_content_type()!='multipart/form-data':
        raise Error('请粘贴参考链接或上传视频文件。',415)
    pool = customer_reference_guide._uploads
    if not pool.acquire(blocking=False):
        raise Error('正在处理其他参考视频，请稍后重试。',429)
    try:
        fields,files = handler.read_multipart()
        handler._customer_body_read=True
        if fields is None or files.keys()-{'video'}:
            raise Error('请粘贴参考链接或上传一段视频。')
        link,upload = fields.get('link',''),files.get('video')
        if path==route:
            guide = guides.create(app,store,owner,fields.get('shop_id'),link,upload,
                                  understand=False,local_visual=fields.get('understand')=='1')
            return customers.reply(handler,dict(guide=guide))
        with store.connect() as db:
            store.project(owner,fields.get('project_id'),db)
        clips = promo_reference.project_clips(app,fields)
        info = {}
        with reference_source(app,link,upload,details=info) as src:
            result=reference_edit.analyze(app,src,clips,source_info=info)
        return customers.reply(handler,result)
    finally:
        pool.release()


def _action(app,handler,body):
    import creator, talk_score
    action = body.get('action')
    if action=='talk_look':
        # This path does not dispatch an operator's own AI provider from a customer account.
        topic = ''.join(str(body.get(k,'')) for k in ('industry','title','speech'))
        preset = next((key for key,words in (('warm','餐饮|美食|餐厅|菜品|菜馆'),('natural','旅行|庭院|民宿'),
                    ('elegant','美业|护肤|美容'),('precise','知识|教育|课程|科技'),('bright','活动|优惠|限时'))
                    if re.search(words,topic)),'daily')
        return customers.reply(handler,dict(look={'preset':preset,'reason':'根据行业和台词匹配的本地推荐'}))
    if action in ('inspect','verify_cues','talk_music'):
        src = data.source(app,body.get('source'))
        if src.suffix not in creator.AUDIO|creator.VIDEO:
            raise Error('请选择本账号录音或视频。')
        info = creator.probe(app,src)
        if action=='inspect':
            return customers.reply(handler,dict(source_hash=creator.fingerprint(src),**info))
        duration = info['duration']
        cues = creator.validate_cues(body.get('cues',[]),duration)
        if action=='verify_cues':
            return customers.reply(handler,dict(source_hash=creator.fingerprint(src),cues=cues))
        if cues and body.get('caption_source_hash')!=creator.fingerprint(src):
            cues=[]
        plan = talk_score.arrange(app,duration,body,cues,customer=True)
        return customers.reply(handler,dict(plan=plan))
    if action in ('parse_srt','match_talk_cues'):
        return creator.handle(app,handler,'/api/creator/action',body)
    raise Error('当前操作未开放。',403)


def dispatch(app,handler,path,query):
    method = handler.command
    if method=='GET':
        if path in ('','/') or path.startswith('/static/'):
            return _ui(app,handler,path)
        if path.startswith('/results/shot-'):
            import customer_studio_retake
            src = customer_studio_retake.download(app.STORE,app.OWNER,path)
            return customers.send_requested_asset(app,handler,src,src.name if query.get('preview')=='1' else None,query)
        if path.startswith(MEDIA) or '/assets/' in path and path.startswith('/api/projects/'):
            src = data.source(app,path)
            return customers.send_requested_asset(app,handler,src,src.name if query.get('preview')=='1' else None,query)
        if path == '/api/creator/media-preview':
            import browser_preview
            src = data.source(app,query.get('source'))
            return browser_preview.send(app,handler,src,src.name)
        if path=='/api/creator/job':
            return customers.reply(handler,{'job':data.job(app,query.get('id'))})
        if path=='/api/creator/result':
            return customers.reply(handler,data.result(app,query))
        if path=='/api/projects' or path=='/api/projects/trash' or re.fullmatch(r'/api/projects/[a-f0-9]{32}',path):
            import projects
            data.import_existing(app)
            return projects.handle_get(handler,app,path)
        if path=='/api/creator/options':
            return customers.reply(handler,_options(app))
        if path.startswith('/api/creator/caption-font/'):
            import creator
            return creator.handle(app,handler,path)
        if path=='/api/music-presets':
            import music_catalog
            return customers.reply(handler,music_catalog.customer_presets())
        if path=='/api/h3/capabilities':
            return customers.reply(handler,_h3(app))
        if path=='/api/h3/parts':
            import customer_studio_retake
            return customers.reply(handler,customer_studio_retake.parts(app.STORE,app.OWNER,query))
        if path=='/api/export-dir':
            return customers.reply(handler,dict(dirs=[]))
    if path.startswith('/api/voice/'):
        return _voice(app,handler,path)
    if path in {'/api/creator/reference-edit','/api/creator/reference-guide','/api/creator/reference-guide/media',
                '/api/creator/reference-guide/narration','/api/creator/reference-guide/footage'}:
        return _reference(app,handler,path,query)
    if path=='/api/creator/promo-library' or path.startswith('/api/creator/promo-library/'):
        return _shops(app,handler,path,query)
    if path=='/api/creator/library' or path.startswith('/api/creator/library/'):
        return _library(app,handler,path,query)
    if method=='POST':
        if path=='/api/creator/footage-upload':
            import phone_video_upload
            app.UPLOADS.mkdir(parents=True,exist_ok=True)
            return phone_video_upload.operator_request(app,handler,path,query)
        if path=='/api/creator/upload':
            import creator
            app.UPLOADS.mkdir(parents=True,exist_ok=True)
            return creator.handle(app,handler,path)
        if path=='/api/projects/save':
            return data.save(app,handler)
        if path in {'/api/projects/delete','/api/projects/restore','/api/projects/purge'}:
            return data.deleted(app,handler,path.rsplit('/',1)[1])
        if path=='/api/creator/asset-ids':
            return customers.reply(handler,dict(ids=data.asset_ids(app,_body(handler))))
        if path in ('/api/creator/hub/list','/api/creator/hub/reuse','/api/creator/hub/rates'):
            import studio_hub
            body = _body(handler)
            if path.endswith('/rates'):
                return customers.reply(handler,app.STORE.wallet_pricing())
            data.import_existing(app)
            return customers.reply(handler,studio_hub.listing(app) if path.endswith('/list') else data.reuse(app,body))
        if path=='/api/creator/promo-music-plan':
            from smart_music import plan_music
            body = _body(handler)
            plan = plan_music(body.get('shots'),duration=body.get('duration'),
                              narration=body.get('narration',''),customer=True,ffmpeg=app.FFMPEG)
            return customers.reply(handler,dict(plan=plan))
        if path=='/api/creator/action':
            body=_body(handler)
            if body.get('action') in ('inspect','verify_cues','match_talk_cues','parse_srt','talk_music','talk_look'):
                return _action(app,handler,body)
            handler._studio_body=body
    import customer_studio_actions
    return customer_studio_actions.handle(app,handler,app.STORE,app.OWNER,path,query)


def handle(original,handler,request_path,query):
    path=request_path.removeprefix(PREFIX)
    handler._customer_body_read=False
    handler._customer_request_id=uuid.uuid4().hex[:12]
    try:
        public = isinstance(handler,customers.PublicCustomer)
        if public:
            owner=handler.gateway_owner(request_path)
        else:
            if not handler.is_local():
                raise Error('当前工作台仅限本机使用。',403)
            customers.safe_origin(handler)
        store=customers.store_for(original)
        if not public:
            owner=store.authenticate(customers.cookie(handler))
        claimed=handler.headers.get('X-Studio-Account')
        if claimed is not None and claimed!=owner:
            raise Error('登录账号已切换，请刷新页面后继续。',401)
        if handler.command=='POST':
            limit=2*1024**3 if path in ('/api/creator/footage-upload','/api/creator/promo-library/upload') else MAX_FORM
            if handler.headers.get('Transfer-Encoding') or not 0<=int(handler.headers.get('Content-Length','0'))<=limit:
                raise Error('本次上传过大，请分批上传。',413)
        return dispatch(data.scope(original,store,owner),handler,path,query)
    except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
        handler.close_connection=True
    except Exception as exc:
        customers.discard_rejected_small_body(handler)
        handler.close_connection=True
        if isinstance(exc,Error):
            if exc.status==401 and path in ('','/') and handler.command=='GET':
                return handler.send_data(303,b'','text/plain',extra_headers={'Location':'/customer'})
            status,message=exc.status,str(exc)
        elif isinstance(exc, (ValueError, TypeError, KeyError, OverflowError, IndexError)):
            status=getattr(exc,'status',400)
            message=str(exc) if isinstance(exc, ValueError) and not isinstance(exc,json.JSONDecodeError) else '请检查本次选择的资料。'
        else:
            status,message=500,'客户工作台未能完成本次操作，请稍后重试。'
            print('[customer studio]',handler._customer_request_id,type(exc).__name__,flush=True)
        return handler.send_data(status,dict(ok=False,message=message,request_id=handler._customer_request_id))
