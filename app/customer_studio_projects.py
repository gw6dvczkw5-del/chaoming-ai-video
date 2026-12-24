"""Owner-bound project files for the shared editor. No operator paths or global queue."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import threading
import time
from types import SimpleNamespace

import creator
import customers
from customer_store import Error
import projects

PREFIX = '/customer/studio'
ID = re.compile('[a-f0-9]{32}')
FILE = re.compile(r'/(uploads|results|voices)/([\w-][\w.-]*\.[A-Za-z0-9]+)')
ASSET = re.compile(r'/api/projects/([a-f0-9]{32})/assets/([a-f0-9]{64}\.[a-z0-9]+)')
LIBRARY = re.compile(r'/api/(?:creator|customer)/(promo-library|library)/media/([a-f0-9]{32})')
CUSTOMER = re.compile(r'/api/customer/assets/([a-f0-9]{32})')
EXTS = projects.EXTENSIONS | {'.jpg', '.heic', '.heif', '.mpo', '.srt', '.zip'}
_locks = [threading.RLock() for _ in range(64)]


class _CustomerJobs(dict):
    """Do not let studio_hub._job fall through to taskqueue's global operator cache."""
    def __init__(self, store, owner):
        super().__init__()
        self.store, self.owner = store, owner

    def get(self, key, default=None):
        if not key or not isinstance(key, str):
            return default
        jid = re.sub(r'^(?:series|photo|promo)-', '', key)
        if ID.fullmatch(jid):
            with self.store.connect() as db:
                row = db.execute('SELECT status,progress,message FROM jobs WHERE id=? AND owner=?',
                                 (jid, self.owner)).fetchone()
                if row:
                    return dict(row)
        return {'status':'unknown', 'message':'此任务暂未取得结果，请在任务记录中核对。'}


def scope(original, store, owner):
    if not ID.fullmatch(owner):
        raise Error('账号无效。', 403)
    root = store.root / 'studios' / owner
    if root.resolve() != root.absolute() or any((root/name).resolve()!=root/name
            for name in ('uploads','results','voices','projects','purged','studio-delivery','voices/index.json','results/studio-brand')):
        raise Error('账号目录不可用。', 403)
    return SimpleNamespace(ORIGINAL=original, ROOT=root, STATIC=original.STATIC, UPLOADS=root/'uploads',
                           RESULTS=root/'results', VOICES=root/'voices', JOBS=_CustomerJobs(store, owner),
                           FFMPEG=original.FFMPEG, FFPROBE=original.FFPROBE, STORE=store, OWNER=owner,
                           LOCK=_locks[int(owner[:2], 16) % len(_locks)])


def source(app, url):
    """An editor path is always relative to this account, even after a session expires."""
    import avatar_library, promo_library
    if not isinstance(url, str):
        raise Error('请选择素材。')
    raw = url.removeprefix(PREFIX)
    if match := LIBRARY.fullmatch(raw):
        module = promo_library if match[1]=='promo-library' else avatar_library
        return module.resolve_path(app.STORE, app.OWNER, match[2], True)
    if match := CUSTOMER.fullmatch(raw):
        row = app.STORE.asset(app.OWNER, match[1])
        path = app.STORE.asset_path(row)
        if row['removed'] or not path.is_file():
            raise Error('此素材已移除。',404)
        return path
    if match := FILE.fullmatch(raw):
        path = app.ROOT / match[1] / match[2]
    elif re.fullmatch(r'/results/studio-brand/[a-f0-9]{32}\.mp4',raw):
        path = app.RESULTS / 'studio-brand' / raw.rsplit('/',1)[1]
    elif match := ASSET.fullmatch(raw):
        path = projects.folder(app, match[1]) / 'assets' / match[2]
    else:
        raise Error('请选择当前账号的素材。',404)
    if path.suffix.lower() not in EXTS or path.absolute()!=path.resolve() or not path.is_file():
        raise Error('作品素材不存在。',404)
    return path


def job(app, jid):
    with app.STORE.connect() as db:
        row = db.execute('SELECT * FROM jobs WHERE owner=? AND id=?', (app.OWNER, jid)).fetchone()
        if not row:
            raise Error('任务不存在。',404)
        return app.STORE.public_job(row)


def _result_link(app, row):
    aid, ext = row['id'], row['ext']
    if row['origin']!='result' or row['removed'] or ext not in {'.mp4','.wav','.jpg','.jpeg','.png'}:
        raise Error('请先完成生成。',404)
    src = app.STORE.asset_path(row)
    if not src.is_file():
        raise Error('成片文件不可用。',404)
    if ext == '.wav':
        name = 'natural-' + hashlib.sha256(aid.encode()).hexdigest() + ext
    else:
        name = ('promo-' if ext=='.mp4' else 'cover-') + aid + ext
    app.RESULTS.mkdir(parents=True, exist_ok=True)
    projects.link_footage(src, app.RESULTS/name)
    return '/results/' + name


def result(app, query):
    aid = query.get('asset')
    item = job(app, query['job'])['result'] if query.get('job') else {}
    if item.get('asset') and aid and item['asset'] != aid:
        raise Error('请选择同一任务的结果。',409)
    aid = aid or item.get('asset')
    answer = {}
    if aid:
        row = app.STORE.asset(app.OWNER, aid)
        answer['url'] = _result_link(app, row)
        if row['ext'] in {'.wav','.mp4'}:
            answer['duration'] = item.get('duration') or creator.probe(app, app.STORE.asset_path(row))['duration']
    if item.get('srt_text'):
        app.RESULTS.mkdir(parents=True, exist_ok=True)
        name = 'captions-' + query['job'] + '.srt'
        with app.LOCK:
            (app.RESULTS/name).write_text(item['srt_text'],encoding='utf-8')
        answer['srt_url'] = '/results/' + name
    if not answer:
        raise Error('此任务还没有可领取的结果。',404)
    return answer


def _asset_id(app, pid, url):
    import promo_library
    store, owner = app.STORE, app.OWNER
    path = source(app,url)
    if path.suffix not in projects.EXTENSIONS|{'.mpo'}:
        raise Error('请选择可用于生成的实拍、录音或照片。')
    size = path.stat().st_size
    with store.connect() as db:
        rows = db.execute('SELECT * FROM assets WHERE owner=? AND project=? AND size=? AND ext=?',
                          (owner,pid,size,path.suffix)).fetchall()
        for row in rows:
            old = store.asset_path(row)
            if old.is_file() and old.samefile(path) and not row['removed']:
                return row['id']
        # Preserve the original library quota rules even after a clip has been saved as a project link.
        if path.suffix in promo_library.VIDEO:
            candidates = db.execute("SELECT id FROM promo_media WHERE owner=? AND status='active' AND ext=? AND size=?",
                                    (owner,path.suffix,size)).fetchall()
            for entry in candidates:
                original = promo_library._path(store,dict(id=entry['id'],owner=owner,ext=path.suffix))
                if original.is_file() and original.samefile(path):
                    return store.use_promo_video(owner,pid,entry['id'])
    # Some filesystems cannot create hard links. Reuse exact-content matches there too.
    if rows:
        digest = creator.fingerprint(path)
        for row in rows:
            old = store.asset_path(row)
            if not row['removed'] and old.is_file() and creator.fingerprint(old)==digest:
                return row['id']
    return store._save_upload(owner,pid,path.name,size,lambda dst:projects.link_footage(path,dst))


def asset_ids(app, payload):
    pid, urls = payload.get('project'), payload.get('sources')
    if not isinstance(pid,str) or not ID.fullmatch(pid) or not isinstance(urls,list) or len(urls)>500:
        raise Error('请先保存作品并选择有效素材。')
    with app.LOCK:
        with app.STORE.connect() as db:
            app.STORE.project(app.OWNER, pid, db)
        current = projects.folder(app,pid)/'project.json'
        if current.is_file():
            projects.require_active(json.loads(current.read_text(encoding='utf-8')))
        if (app.ROOT/'purged'/pid).exists():
            raise Error('作品已删除。',410)
        cache = {}
        for url in urls:
            if not isinstance(url,str):
                raise Error('素材地址无效。')
            if url not in cache:
                cache[url] = _asset_id(app,pid,url)
        return [cache[url] for url in urls]


@contextmanager
def registered(app, new):
    """Reserve the same customer project ID as the editor. Keep legacy drafts and receipts intact."""
    with app.LOCK, app.STORE.connect(True) as db:
        app.STORE.account(app.OWNER, db)
        if new and db.execute('SELECT count(*) FROM projects WHERE owner=?',(app.OWNER,)).fetchone()[0] >= 200:
            raise Error('作品数量已达200，请联系制作方整理。')
        def install(record):
            state = record['state']
            name = (state['values'].get('projectName') or state['values'].get('merchantName') or '未命名作品')[:100]
            if new:
                kind = 'promo' if state['workflow']=='promo' else 'h3'
                db.execute('INSERT INTO projects(id,owner,name,created,draft) VALUES(?,?,?,?,?)',
                           (record['id'],app.OWNER,name,record['updated_at'],json.dumps(dict(kind=kind))))
            else:
                db.execute('UPDATE projects SET name=? WHERE id=? AND owner=?',(name,record['id'],app.OWNER))
        yield install


def save(app, handler):
    fields,files = handler.read_multipart()
    handler._customer_body_read = True
    if fields is None:
        raise Error('作品上传格式无效。')
    pid = fields.get('project_id')
    if pid:
        with app.STORE.connect() as db:
            app.STORE.project(app.OWNER,pid,db)
    with registered(app, not pid) as install:
        record = projects.save(app,fields,files)
        install(record)
    return customers.reply(handler,dict(id=record['id'], revision=record['revision']))


def reuse(app, body):
    import studio_hub
    with app.STORE.connect() as db:
        app.STORE.project(app.OWNER,body.get('id'),db)
    with registered(app,True) as install:
        result = studio_hub.clone_talk(app,body)
        path = projects.folder(app,result['id'])/'project.json'
        install(json.loads(path.read_text(encoding='utf-8')))
    return result


def deleted(app, handler, action):
    body = customers.json_body(handler)
    pid, revision = body.get('id'), body.get('revision')
    directory = projects.folder(app,pid)
    with app.LOCK:
        with app.STORE.connect() as db:
            app.STORE.project(app.OWNER,pid,db)
            if action!='restore' and db.execute("SELECT 1 FROM jobs WHERE owner=? AND project=? "
                    "AND status IN ('running','queued','needs_review')",(app.OWNER,pid)).fetchone():
                raise Error('这部作品还有任务未结束，请完成后再删除。',409)
        if action=='purge':
            if body.get('confirmed') is not True:
                raise Error('请确认永久删除这部作品。')
            # Never recreate permanently removed editor drafts from immutable billing history.
            mark = app.ROOT/'purged'/pid
            mark.parent.mkdir(parents=True,exist_ok=True)
            if not (directory/'project.json').is_file() and not mark.exists():
                raise Error('请刷新回收站后操作。',404)
            result = projects.purge(app,pid,revision)
            mark.touch()
        else:
            result = projects.set_deleted(app,pid,revision,action=='delete')
    return customers.reply(handler,result)


def import_existing(app):
    """Upgrade the owner's old drafts on first open without modifying them or re-submitting work."""
    store, owner = app.STORE, app.OWNER
    presets = None
    with app.LOCK, store.connect() as db:
        rows = db.execute('SELECT id,name,created,draft FROM projects WHERE owner=?',(owner,)).fetchall()
        for row in rows:
            pid = row['id']
            directory = projects.folder(app,pid)
            if (directory/'project.json').is_file() or (app.ROOT/'purged'/pid).exists():
                continue
            d = json.loads(row['draft'])
            promo = d.get('kind')=='promo' or bool(d.get('clips'))
            text = d.get('text','')
            values = dict(projectName=row['name'],merchantName=d.get('merchant',''),merchantFacts=d.get('facts',''))
            c = dict(step=0,speech=text,merchant=values['merchantName'],facts=values['merchantFacts'])
            shots,media,results = [],{},{}
            # One long original can back dozens of short cuts. Read/hash it only once.
            attached = {}
            def attach(field,aid):
                if not aid: return False
                if aid in attached:
                    media.setdefault(field,[]).append(attached[aid][0])
                    return True
                asset = db.execute('SELECT * FROM assets WHERE owner=? AND project=? AND id=? AND removed=0',
                                   (owner,pid,aid)).fetchone()
                if not asset: return False
                src = store.asset_path(asset)
                if not src.is_file(): return False
                name = creator.fingerprint(src) + asset['ext']
                assets = directory/'assets'
                assets.mkdir(parents=True, exist_ok=True)
                projects.link_footage(src,assets/name)
                entry = dict(name=asset['name'],file=name,size=asset['size'],url=f'/api/projects/{pid}/assets/{name}')
                attached[aid] = (entry,asset['promo_media_ref'] or '')
                media.setdefault(field,[]).append(entry)
                return True
            if promo:
                c.update(draft_version='promo-ui-v1',voice_text=text,promo_merchant_id=d.get('promo_merchant_id',''),
                         promo_strategy=d.get('promo_strategy','visit'),promo_title=d.get('promo_title',''),
                         promo_subtitle=d.get('promo_subtitle',''),promo_template=d.get('promo_template',''),
                         creative_template=d.get('creative_template',''),creative_roles=d.get('creative_roles',[]),
                         voice_style=d.get('style','natural'),script_mode='visual' if d.get('script_source')=='visual' else 'own',
                         script_seconds=d.get('target_seconds',0),quickmix_audio_mode='upload' if d.get('voice') else 'workbench')
                if d.get('voice_profile_id'):
                    c['voice_speaker']='owner-'+d['voice_profile_id']
                elif d.get('cloud_voice'):
                    if presets is None:
                        import customer_services
                        config = customer_services.settings(store)
                        prefix = 'minimax-' if config['tts_provider']=='minimax' else 'bailian-'
                        presets = {v['id']:prefix+v['id'] for v in config['tts_voices']}
                    c['voice_speaker']=presets.get(d['cloud_voice'],'')
                if d.get('performance_lines'):
                    c['voice_performance']=json.dumps(dict(enabled=d.get('performance_enabled',False),
                                                          rows=d['performance_lines']),ensure_ascii=False)
                values.update(promoRatio=d.get('ratio','source'),promoMusicPreset=d.get('music_preset',''),
                              promoMusicVolume=str(d.get('music_volume',14)))
                if d.get('music_mode')=='smart':
                    values.update(promoMusicMode='smart',promoMusicPlan=json.dumps(d.get('music_plan'),ensure_ascii=False))
                lines, categories, ids = [], [], []
                for clip in d.get('clips',[]):
                    if clip.get('selected') and attach('promoClips',clip['asset']):
                        shots.append(dict(source_start=str(clip['start']),duration=str(clip['seconds']),
                                          caption=clip.get('caption',''),transition=clip.get('transition','cut')))
                        lines.append(dict(key=clip.get('key',''),text=clip.get('speech',''),locked=bool(clip.get('locked'))))
                        categories.append(clip.get('category','other'))
                        ids.append(attached[clip['asset']][1])
                c['promo_speech']=json.dumps(lines, ensure_ascii=False)
                c['promo_categories']=json.dumps(categories, ensure_ascii=False)
                c['promo_library_ids']=json.dumps(ids)
                attach('promoVoice',d.get('voice'))
                attach('promoMusic',d.get('music'))
            else:
                c.update(route='photo',seconds=d.get('seconds',15))
                values.update(duration=str(c['seconds']),actorMotion=d.get('actor_motion','auto'),
                              backgroundMotion=d.get('background_motion','auto'))
                for key in ('ratio','performance','resolution','duration'):
                    if d.get(key): values[key]=str(d[key])
                for aid in d.get('photo_ids') or [d.get('photo') or d.get('reference_photo')]:
                    attach('photo',aid)
                attach('faceReferencePhoto',d.get('face_reference'))
                attach('voice',d.get('voice'))
            for old in db.execute("SELECT kind,result FROM jobs WHERE owner=? AND project=? AND status='completed' "
                                  "AND kind IN ('h3','promo','caption_render') ORDER BY updated DESC",(owner,pid)):
                aid = json.loads(old['result']).get('asset')
                if not aid: continue
                asset = db.execute("SELECT * FROM assets WHERE id=? AND owner=? AND project=? AND removed=0 AND origin='result'",
                                   (aid,owner,pid)).fetchone()
                if not asset or not store.asset_path(asset).is_file():continue
                url = _result_link(app,asset)
                if old['kind']=='h3':
                    c.update(effective_video=url,photo_generated=url,photo_generated_ready=True)
                    break
                if not c.get('rendered'):
                    c['rendered']=url
                    if promo: results['promoVideo']=url
                if promo:break
            directory.mkdir(parents=True,exist_ok=True)
            projects.write_revision(directory,dict(schema='fangxin-project-v1',id=pid,revision=1,
                updated_at=row['created'],media=media,state=dict(values=values,shots=shots,segments=[],results=results,
                workflow='promo' if promo else 'talk',promoMode='footage',creator=c)))
