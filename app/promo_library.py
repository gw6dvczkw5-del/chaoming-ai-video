"""Owner-scoped merchant profiles, classified real footage and original strategies.

Library copies preserve originals. A category is a user's label, not a model's
verified observation. Nothing here uploads media or invokes a generation API.
"""
import copy
import json
from pathlib import Path
import shutil
import threading
import time
import uuid
from urllib.parse import parse_qs, urlparse

import avatar_library as private
import phone_video_upload
from customer_store import Error

VERSION='20261122-visit2'
OPERATOR=private.OPERATOR
VIDEO=private.VIDEO
SCHEMA='''CREATE TABLE IF NOT EXISTS promo_merchants(
 id TEXT PRIMARY KEY,owner TEXT NOT NULL,name TEXT NOT NULL,status TEXT NOT NULL,
 body TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL);
 CREATE INDEX IF NOT EXISTS promo_merchants_owner ON promo_merchants(owner,status);
 CREATE TABLE IF NOT EXISTS promo_media(
 id TEXT PRIMARY KEY,owner TEXT NOT NULL,merchant_id TEXT NOT NULL,name TEXT NOT NULL,
 category TEXT NOT NULL,status TEXT NOT NULL,body TEXT NOT NULL,ext TEXT NOT NULL,
 size INTEGER NOT NULL,created REAL NOT NULL,updated REAL NOT NULL);
 CREATE INDEX IF NOT EXISTS promo_media_owner ON promo_media(owner,merchant_id,status);
 CREATE TABLE IF NOT EXISTS promo_media_uses(
 owner TEXT NOT NULL,media_id TEXT NOT NULL,project TEXT NOT NULL,asset TEXT NOT NULL,
 PRIMARY KEY(owner,media_id,project));
 CREATE INDEX IF NOT EXISTS promo_media_project_asset ON promo_media_uses(owner,project,asset);
 CREATE TABLE IF NOT EXISTS promo_reference_guides(
 owner TEXT NOT NULL,merchant_id TEXT NOT NULL,signature TEXT NOT NULL,body TEXT NOT NULL,
 last_used REAL NOT NULL,PRIMARY KEY(owner,merchant_id,signature));
 CREATE INDEX IF NOT EXISTS promo_latest_guide ON promo_reference_guides(owner,merchant_id,last_used DESC);'''
CATEGORIES=[{'id':key,'name':label} for key,label in (
 ('storefront','门头与入口'),('environment','环境空间'),('product','产品菜品'),
 ('process','制作过程'),('service','服务体验'),('testimonial','真实顾客反馈'),('other','其他实拍'))]

NARRATION_CONTINUITY=(
    '先按已有素材选一个顾客关心的主题。整稿是一位店员对同一位客人连续说的话，'
    '后一个镜头接着回答前一个镜头提出的问题；全片只开一次场。'
    '如先拍店内、后拍门头，保留用户的画面顺序，将招牌用于回答怎么认店，避免重新欢迎或退回刚到店的口吻。'
    '换话题时给自然停顿，同一意思的短语连着说。结尾需要邀约时，把具体咨询事项和回应写在同一条可完整朗读的台词里。'
    '住宿场景可问入住日期，再回应能帮忙查房；别让“提前问一声”孤立地接在设施介绍后。'
    '住宿实拍只有庭院和公共区时，可以邀请询问房态；涉及客房画面、床品或现有空房的描述需要相应证据。'
)


def _strategy(key,name,description,roles):
    return {'id':key,'name':name,'description':description,
            'shot_roles':[{'role':role,'label':label,'category':category,'purpose':purpose} for role,label,category,purpose in roles]}


STRATEGIES=[
 _strategy('visit','邀请到店','用真实门店与体验回答顾客为什么值得来看看。',[
  ('opening','先认门，接住顾客的来意','storefront','有门头实拍时，用顾客到店关心的事引出招牌或入口，开头只报一次店名。'),
  ('detail','带客人看一个到店细节','environment','用一个拍清楚的实景回答开头的问题；缺门头时，也可直接从这个细节讲起。'),
  ('experience','给出到店理由','service','用可见服务或环境说明体验，不编造设施。'),
  ('invite','把客人想问的事说完整','service','在相关实拍上邀请顾客询问具体事项，接清楚店里能如何回应。')]),
 _strategy('product','介绍产品','围绕一个真实产品讲清特点和适用场景。',[
  ('opening','先看产品','product','首镜直观展示产品，提一个与产品有关的真实问题。'),
  ('detail','看清关键细节','product','只讲画面或商家确认资料支持的特点，不编功效。'),
  ('proof','展示制作或使用','process','呈现实拍过程，说明怎么做或怎么用。'),
  ('invite','邀请了解','service','邀请了解规格或到店体验，价格有明确资料才说。')]),
 _strategy('offer','说明活动','把真实活动、适用条件和参与方式讲清楚。',[
  ('opening','先说真实活动','product','只使用门店档案中已填写的活动条件，不猜折扣和库存。'),
  ('value','展示包含内容','product','实拍展示活动具体包含什么，不混入未包含项目。'),
  ('conditions','讲清使用条件','service','明确已提供的期限、适用对象或预约条件；缺资料先补充。'),
  ('invite','给出参与方式','storefront','用已确认方式邀请咨询，不制造虚假紧迫感。')]),
 _strategy('story','讲门店故事','从眼前的一件真实工作讲起，让人认识门店。',[
  ('opening','一个工作的瞬间','process','以实拍动作开场，不虚构创办年份或人物经历。'),
  ('people','认识做事的人','service','介绍画面中的真实工作角色，姓名和身份须确认。'),
  ('detail','展示认真之处','process','用具体细节解释做法，不用空泛最高级。'),
  ('invite','把故事带回门店','storefront','回到门店名称与真实产品，邀请了解。')]),
 _strategy('service','说明服务','按顾客实际经历的步骤说明这项服务。',[
  ('opening','提出一个需求','service','用当前画面对应的顾客需求开场，不恐吓。'),
  ('steps','展示服务过程','process','按真实流程说清主要步骤，画面不支持的步骤不补写。'),
  ('experience','展示服务体验','environment','说明可见的接待与环境；顾客评价须有授权和真实原话。'),
  ('invite','邀请咨询','storefront','说明适合谁咨询、如何了解；效果和价格不作无依据承诺。')])]
_uses_lock=threading.Lock()


def catalog():
    return {'version':VERSION,'categories':copy.deepcopy(CATEGORIES),'strategies':copy.deepcopy(STRATEGIES),
            'facts_policy':'类别由上传者选择，只作选片线索；台词以实拍可见内容和用户确认事实为依据。'}


def strategy(value):
    found=next((item for item in STRATEGIES if item['id']==value),None)
    if found is None:raise Error('请选择已有营销策略。')
    return copy.deepcopy(found)


def _text(value,limit,label,required=False):
    if not isinstance(value,str) or len(value.strip())>limit or '\x00' in value or (required and not value.strip()):
        raise Error(label+'格式无效或超过'+str(limit)+'字。')
    return value.strip()


def _decode(row):
    return {**json.loads(row['body']),**{key:row[key] for key in row.keys() if key!='body'}}


def get_merchant(store,owner,merchant_id,include_removed=False,db=None):
    private._owner(owner);private._id(merchant_id)
    if db is None:
        with store.connect() as conn:return get_merchant(store,owner,merchant_id,include_removed,conn)
    row=db.execute('SELECT * FROM promo_merchants WHERE id=? AND owner=?',(merchant_id,owner)).fetchone()
    if not row or (row['status']!='active' and not include_removed):raise Error('门店档案不存在或已移除。',404)
    return _decode(row)


def public_merchant(row):
    return {key:row.get(key,'') for key in ('id','name','industry','facts','address','offer_conditions','status','created','updated')}


def save_merchant(store,owner,payload):
    private._owner(owner)
    with store.connect(True) as db:
        previous=get_merchant(store,owner,payload['id'],True,db) if payload.get('id') else {}
        if previous and previous['status']!='active':raise Error('请先恢复这份门店档案。',409)
        name=_text(payload.get('name',previous.get('name','')),100,'门店名称',True)
        body={key:_text(payload.get(key,previous.get(key,'')),limit,label) for key,limit,label in (
              ('industry',60,'行业'),('facts',2000,'门店事实'),('address',300,'地址'),('offer_conditions',1000,'活动条件'))}
        now=time.time();mid=previous.get('id') or uuid.uuid4().hex
        if previous:
            db.execute('UPDATE promo_merchants SET name=?,body=?,updated=? WHERE id=? AND owner=?',
                       (name,json.dumps(body,ensure_ascii=False),now,mid,owner))
        else:
            if db.execute('SELECT count(*) FROM promo_merchants WHERE owner=?',(owner,)).fetchone()[0]>=100:raise Error('门店档案已达100份，请联系制作方整理。')
            db.execute('INSERT INTO promo_merchants VALUES(?,?,?,?,?,?,?)',(mid,owner,name,'active',json.dumps(body,ensure_ascii=False),now,now))
        return public_merchant(get_merchant(store,owner,mid,db=db))


def change_merchant(store,owner,merchant_id,action):
    if action not in {'remove','restore'}:raise Error('门店操作无效。')
    with store.connect(True) as db:
        get_merchant(store,owner,merchant_id,True,db)
        db.execute('UPDATE promo_merchants SET status=?,updated=? WHERE id=? AND owner=?',
                   ('removed' if action=='remove' else 'active',time.time(),merchant_id,owner))
        return public_merchant(get_merchant(store,owner,merchant_id,True,db))


def get_entry(store,owner,entry_id,include_removed=False,db=None):
    private._owner(owner);private._id(entry_id)
    if db is None:
        with store.connect() as conn:return get_entry(store,owner,entry_id,include_removed,conn)
    row=db.execute('SELECT * FROM promo_media WHERE id=? AND owner=?',(entry_id,owner)).fetchone()
    if not row or (row['status']!='active' and not include_removed):raise Error('门店素材不存在或已移除。',404)
    merchant=get_merchant(store,owner,row['merchant_id'],include_removed,db)
    return {**_decode(row),'merchant_status':merchant['status']}


def _path(store,entry):
    if entry['ext'] not in VIDEO:raise Error('门店素材格式无效。')
    root=store.root/'promo-media'
    path=(root/private._owner(entry['owner'])/(private._id(entry['id'])+entry['ext']))
    if path.resolve()!=path.absolute() or not path.is_relative_to(root):raise Error('门店素材路径无效。',403)
    return path


def resolve_path(store,owner,entry_id,include_removed=False):
    path=_path(store,get_entry(store,owner,entry_id,include_removed))
    if not path.exists() and not include_removed:
        import customer_vault
        customer_vault.fetch(store,owner,path)
    if not path.is_file():raise Error('门店素材文件缺失，请重新上传保存。',404)
    return path


def public_entry(row):
    result={key:row.get(key) for key in ('id','merchant_id','name','category','status','merchant_status','duration','width','height','has_audio','source_hash','ext','size','created','updated')}
    result['library_id']=row['id']
    result['url']=('/api/creator/promo-library/media/' if row['owner']==OPERATOR else '/api/customer/promo-library/media/')+row['id']
    result['media_url']=result['url']
    result['storage_mode']=row.get('storage_mode','original')
    result['original_size']=row.get('original_size',row['size'])
    result['compression_skipped']=bool(row.get('compression_skipped'))
    return result


def _category(value):
    if not isinstance(value,str) or value not in {item['id'] for item in CATEGORIES}:raise Error('请选择已有素材类别。')
    return value


def list_entries(store,owner,merchant_id=None,include_removed=False):
    private._owner(owner)
    with store.connect() as db:
        if merchant_id:get_merchant(store,owner,merchant_id,include_removed,db)
        merchants=[public_merchant(_decode(row)) for row in db.execute('SELECT * FROM promo_merchants WHERE owner=?'+('' if include_removed else " AND status='active'")+' ORDER BY updated DESC',(owner,))]
        query='SELECT m.* FROM promo_media m JOIN promo_merchants s ON s.id=m.merchant_id AND s.owner=m.owner WHERE m.owner=?'
        args=[owner]
        if merchant_id:query+=' AND m.merchant_id=?';args.append(merchant_id)
        if not include_removed:query+=" AND m.status='active' AND s.status='active'"
        rows=db.execute(query+' ORDER BY m.updated DESC LIMIT 500',args).fetchall()
        items=[public_entry(get_entry(store,owner,row['id'],include_removed,db)) for row in rows]
    return {'merchants':merchants,'items':items,**catalog()}


def register_media(app,store,owner,payload):
    import creator
    if payload.get('consent') is not True:raise Error('请确认有权保存并复用这段门店实拍。')
    merchant=get_merchant(store,owner,payload.get('merchant_id'))
    name=private._name(payload.get('name'));category=_category(payload.get('category','other'))
    if owner==OPERATOR:
        source=creator.media_path(app,payload.get('source'),VIDEO)
        origin={'source_asset':'','source_project':''}
    else:
        row=store.asset(owner,payload.get('asset'));source=store.asset_path(row)
        if row['ext'] not in VIDEO or not source.is_file():raise Error('请选择本客户已上传的视频。')
        origin={'source_asset':row['id'],'source_project':row['project']}
    return _store_video(app,store,owner,merchant,name,category,source,origin)


def upload_customer_video(app, store, owner, query, handler):
    """Ingest into the selected owner's library before a project exists."""
    merchant = get_merchant(store, owner, query.get('merchant_id'))
    if query.get('consent') != '1':
        raise Error('请确认有权保存并复用这些门店实拍。')
    filename = Path(query.get('name', '')).name
    name = private._name(Path(filename).stem[:100])
    category = _category(query.get('category', 'other'))
    with phone_video_upload.staged(app, handler, store.root, filename,
                                  query.get('mode', 'original')) as (source, info):
        return _store_video(app, store, owner, merchant, name, category, source,
                            {'source_asset': '', 'source_project': ''}, staged_info=info)


def _store_video(app,store,owner,merchant,name,category,source,origin,*,staged_info=None):
    import creator
    if source.stat().st_size>phone_video_upload.MAX_BYTES:
        raise Error('每段视频请控制在 2 GB 以内。',413)
    info=staged_info or phone_video_upload.inspect_video(app,source)
    duration=info['duration']
    digest=staged_info['source_hash'] if staged_info else creator.fingerprint(source)
    now=time.time();entry_id=uuid.uuid4().hex
    body={**origin,'duration':duration,'width':info.get('width',0),'height':info.get('height',0),'has_audio':bool(info.get('has_audio')),'source_hash':digest}
    if staged_info:
        body.update({key:staged_info[key] for key in ('storage_mode','original_size','compression_skipped')})
    entry={**body,'id':entry_id,'owner':owner,'merchant_id':merchant['id'],'name':name,'category':category,'status':'active','merchant_status':'active',
           'ext':source.suffix.lower(),'size':source.stat().st_size,'created':now,'updated':now}
    target=_path(store,entry)
    with store.connect(True) as db:
        get_merchant(store,owner,merchant['id'],db=db)
        old=db.execute("SELECT id FROM promo_media WHERE owner=? AND merchant_id=? AND json_extract(body,'$.source_hash')=?",(owner,merchant['id'],digest)).fetchone()
        if old:
            entry = get_entry(store,owner,old['id'],True,db)
            if entry['status'] != 'active':
                raise Error('这段素材已移除，请在门店素材库恢复后使用。',409)
            result=public_entry(entry)
            if staged_info:
                result.update({key:staged_info[key] for key in ('storage_mode','original_size','compression_skipped')})
            return result
        used=db.execute('SELECT count(*),coalesce(sum(size),0) FROM promo_media WHERE owner=?',(owner,)).fetchone()
        if used[0]>=500 or used[1]+entry['size']>2*1024**3:raise Error('门店素材库已达500份或2GB，请联系制作方整理。')
        target.parent.mkdir(parents=True,exist_ok=True)
        try:
            if staged_info:
                source.replace(target)
            else:
                shutil.copyfile(source,target)
                if creator.fingerprint(target)!=digest:raise Error('上传素材在保存时变化，请重新保存。',409)
            db.execute('INSERT INTO promo_media VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (entry_id,owner,merchant['id'],name,category,'active',json.dumps(body,ensure_ascii=False),entry['ext'],entry['size'],now,now))
        except BaseException:
            target.unlink(missing_ok=True);raise
    return public_entry(entry)


def change_entry(store,owner,entry_id,action,payload=None):
    payload=payload or {}
    with store.connect(True) as db:
        entry=get_entry(store,owner,entry_id,True,db)
        if action=='update':
            name=private._name(payload.get('name',entry['name']));category=_category(payload.get('category',entry['category']))
            db.execute('UPDATE promo_media SET name=?,category=?,updated=? WHERE id=? AND owner=?',(name,category,time.time(),entry_id,owner))
        elif action in {'remove','restore'}:
            db.execute('UPDATE promo_media SET status=?,updated=? WHERE id=? AND owner=?',('removed' if action=='remove' else 'active',time.time(),entry_id,owner))
        else:raise Error('素材操作无效。')
        return public_entry(get_entry(store,owner,entry_id,True,db))


def use_entries(app,store,owner,ids,project=None):
    import creator
    if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):raise Error('请选择门店素材。')
    entries=[get_entry(store,owner,i) for i in ids]
    if len({e['merchant_id'] for e in entries})!=1:raise Error('一条宣传片请选择同一门店的素材。')
    if owner!=OPERATOR:
        with store.connect() as db:store.project(owner,project,db)
    results=[]
    with _uses_lock:
        for entry in entries:
            source=resolve_path(store,owner,entry['id'])
            if creator.fingerprint(source)!=entry['source_hash']:raise Error('门店库素材发生变化，请重新保存。',409)
            result=public_entry(entry)
            if owner==OPERATOR:
                from projects import link_footage
                target=Path(app.UPLOADS)/('promo-library-'+entry['id']+entry['ext'])
                if target.exists() and creator.fingerprint(target)!=entry['source_hash']:raise Error('已导入素材发生变化，请联系制作方核对。',409)
                if not target.exists():link_footage(source,target)
                result['url']=creator.ref(app,target)
            else:
                with store.connect() as db:cached=db.execute('SELECT asset FROM promo_media_uses WHERE owner=? AND media_id=? AND project=?',(owner,entry['id'],project)).fetchone()
                aid=None
                if cached:
                    try:
                        row=store.asset(owner,cached['asset'],project);cached_path=store.asset_path(row)
                        if cached_path.is_file() and creator.fingerprint(cached_path)==entry['source_hash']:aid=row['id']
                    except Error:pass
                if aid is None:
                    aid=store.use_promo_video(owner,project,entry['id'])
                result.update(asset=aid,url='/api/customer/assets/'+aid)
            results.append(result)
    return {'items':results,'merchant':public_merchant(get_merchant(store,owner,entries[0]['merchant_id']))}


def clean_draft(store,owner,draft,db):
    clean={}
    if 'promo_strategy' in draft:clean['promo_strategy']=strategy(draft['promo_strategy'])['id']
    if 'promo_merchant_id' in draft:
        mid=draft['promo_merchant_id']
        if mid:get_merchant(store,owner,mid,True,db)
        elif mid!='':raise Error('门店档案引用格式无效。')
        clean['promo_merchant_id']=mid
    if 'promo_library_ids' in draft:
        ids=draft['promo_library_ids']
        if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):raise Error('门店素材引用格式无效。')
        for item in ids:
            entry=get_entry(store,owner,item,True,db)
            if entry['merchant_id']!=draft.get('promo_merchant_id'):raise Error('门店素材不属于所选门店。')
        clean['promo_library_ids']=ids
    return clean


def clean_presentation(store,owner,project,payload,db):
    """Optional compatibility fields shared by project drafts and promo quotes."""
    import wanggan
    clean={}
    if 'creative_template' in payload:
        import creative_presets
        try:
            clean['creative_template'] = creative_presets.validate(payload['creative_template'])
            if 'creative_roles' in payload:
                clean['creative_roles'] = creative_presets.recipe(payload['creative_roles'])
        except ValueError as exc:
            raise Error(str(exc)) from None
    for key,label in (('promo_title','宣传片主标题'),('promo_subtitle','宣传片副标题')):
        if key in payload:clean[key]=_text(payload[key],80,label)
    if 'promo_template' in payload:
        template=payload['promo_template']
        if not isinstance(template,str) or (template and template not in wanggan.TEMPLATES):raise Error('请选择已有字幕包装样式。')
        clean['promo_template']=template
    if 'music' in payload:
        aid=payload['music']
        if not isinstance(aid,str):raise Error('背景音乐引用无效。')
        if aid:
            row=store.asset(owner,aid,project,db)
            if row['ext'] not in {'.wav','.mp3','.m4a','.ogg'} or not store.asset_path(row).is_file():raise Error('请选择本作品的音频作为背景音乐。')
        clean['music']=aid
    if 'music_preset' in payload:
        preset=payload['music_preset']
        if not isinstance(preset,str):
            raise Error('内置配乐选项无效。')
        if preset:
            if clean.get('music'):
                raise Error('请只选择一首背景音乐。')
            from music_catalog import resolve_customer_preset
            try:
                resolve_customer_preset(preset)
            except ValueError as exc:
                raise Error('所选内置配乐暂不可用，请重新选择。') from exc
        clean['music_preset']=preset
    if 'music_volume' in payload:
        value=payload['music_volume']
        if type(value) is not int or not 0<=value<=50:raise Error('背景音乐音量须为0～50的整数。')
        clean['music_volume']=value
    return clean


def clip_text(clip):
    clean={key:_text(clip[key],limit,label) for key,limit,label in (
        ('speech',500,'此镜台词'),('delivery',100,'此镜说话提示')) if key in clip}
    if 'category' in clip:clean['category']=_category(clip['category'])
    if 'transition' in clip:
        import promo
        value = clip['transition']
        if not isinstance(value,str) or value not in promo.TRANSITIONS:
            raise Error('镜头转场无效，请从列表重新选择。')
        if value != 'cut':
            clean['transition'] = value
    return clean


def retire_changed_transition_quotes(db,owner,project,previous,current):
    def boundaries(plan):
        shots = [c for c in plan.get('clips',[]) if c.get('selected',True)]
        return [(shot['asset'], 'cut' if i == 0 else shot.get('transition','cut'))
                for i,shot in enumerate(shots)]

    old, new = boundaries(previous), boundaries(current)
    if old == new or all(kind == 'cut' for _,kind in old + new):
        return
    quotes = db.execute("SELECT id,payload FROM quotes WHERE owner=? AND project=? "
                        "AND kind='promo' AND expires>=?", (owner,project,time.time())).fetchall()
    for quote in quotes:
        if boundaries(json.loads(quote['payload'])) == old:
            db.execute('UPDATE quotes SET expires=0 WHERE id=?', (quote['id'],))


def _handle(app,handler,store,owner,path,query,payload,prefix):
    import customers
    method=handler.command;tail=path.removeprefix(prefix)
    if tail in ('/memory','/feedback'):
        import promo_shop_memory
        return promo_shop_memory.handle(app,handler,store,owner,tail,query,payload)
    if method=='GET':
        if tail in {'','/list'}:return customers.reply(handler,list_entries(store,owner,query.get('merchant_id'),query.get('include_removed')=='1'))
        if tail=='/strategies':return customers.reply(handler,catalog())
        if tail.startswith('/media/'):
            item=get_entry(store,owner,tail.rsplit('/',1)[-1],True)
            return customers.send_requested_asset(app,handler,resolve_path(store,owner,item['id'],True),item['name']+item['ext'],query)
        raise Error('门店素材接口不存在。',404)
    if method!='POST' or not isinstance(payload,dict):raise Error('门店素材请求无效。',405)
    if tail=='/merchant/save':result={'merchant':save_merchant(store,owner,payload)}
    elif tail in {'/merchant/remove','/merchant/restore'}:result={'merchant':change_merchant(store,owner,payload.get('id'),tail.rsplit('/',1)[-1])}
    elif tail=='/register':result={'item':register_media(app,store,owner,payload)}
    elif tail in {'/update','/remove','/restore'}:result={'item':change_entry(store,owner,payload.get('id'),tail[1:],payload)}
    elif tail=='/use':result=use_entries(app,store,owner,payload.get('ids'),payload.get('project'))
    else:raise Error('门店素材接口不存在。',404)
    return customers.reply(handler,result)


def handle_operator(app,handler,path,payload=None):
    try:
        query={k:v[0] for k,v in parse_qs(urlparse(handler.path).query).items()}
        return _handle(app,handler,private.operator_store(app),OPERATOR,path,query,payload,'/api/creator/promo-library')
    except (Error,ValueError,TypeError,OSError) as exc:
        return handler.send_data(getattr(exc,'status',400),{'ok':False,'message':str(exc)[:250]})


def handle_customer(app,handler,store,owner,path,query,payload=None):
    return _handle(app,handler,store,owner,path,query,payload,'/api/customer/promo-library')
