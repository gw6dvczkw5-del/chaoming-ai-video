"""Private customer snapshots. Only the app service writes them, never the HTTP gateway."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import tempfile
import time
import uuid

import customer_cloud as cloud
from customer_store import execution_lock

ID = re.compile('[a-f0-9]{32}')
SHA = re.compile('[a-f0-9]{64}')
VERSION = re.compile(r'[0-9]{8}T[0-9]{6}-[0-9a-f]{8}')
EXT = set('.mp4 .m4v .webm .mov .avi .mkv .mpeg .mpg .3gp .ts .wav .mp3 .aac .flac .m4a .ogg .opus .mp2 .wma .oga .amr .mpo .zip .jpeg .jpg .png .webp .bmp .heic .heif .avif .gif .srt .vtt .ass'.split())
TABLES = set('accounts projects assets jobs requests promo_merchants promo_media promo_media_uses promo_reference_guides avatar_library wallet_orders wallet_ledger wallet_pricing test_recharge_orders test_recharge_ledger'.split())
DB = 'customers.sqlite3'


def _require(condition):
    if not condition:
        raise ValueError('备份完整性或路径核验未通过。')


def _sha(path):
    with cloud._open_source(path) as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def _write(path, data):
    tmp = path.with_name('.new-' + uuid.uuid4().hex)
    try:
        with tmp.open('x', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def folder(store):
    path = store.root / 'backups' / 'vault'
    cloud._directory(path, create=True)
    return path


def latest(store):
    path = folder(store) / 'latest.json'
    if not path.exists():
        return {}
    with cloud._open_source(path, stored=True) as file:
        obj = json.load(file)
    _require(VERSION.fullmatch(obj['version']) and SHA.fullmatch(obj['sha256']))
    return obj


def _snapshot_db(store, target):
    # Never publish sessions, password hashes, provider credentials, local operator
    # projects or partially submitted jobs. The ordinary offline DB copy is separate.
    with closing(sqlite3.connect(':memory:')) as snap:
        with store.connect() as source:
            source.backup(snap, pages=128)
        for (table,) in snap.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            if table.startswith('sqlite_'):
                continue
            _require(re.fullmatch('[A-Za-z0-9_]+', table))
            if table not in TABLES:
                snap.execute('DELETE FROM ' + table)
            elif 'owner' in {r[1] for r in snap.execute('PRAGMA table_info('+table+')')}:
                snap.execute('DELETE FROM '+table+' WHERE owner NOT IN (SELECT id FROM accounts)')
        snap.execute("UPDATE accounts SET password_hash='',code_hash=lower(hex(randomblob(32)))")
        snap.execute("""UPDATE jobs SET status='needs_review',accounting='held',
                       message='已从备份恢复，请核对原任务结果后再操作。'
                       WHERE status IN ('running','queued')""")
        owners = {row[0] for row in snap.execute('SELECT id FROM accounts')}
        _require(all(ID.fullmatch(o) for o in owners))
        snap.commit()
        snap.execute("VACUUM")
        with closing(sqlite3.connect(target)) as dest:
            snap.backup(dest)
            _require(dest.execute("PRAGMA quick_check").fetchone()[0]=='ok')
            dest.execute("PRAGMA journal_mode=DELETE")
    return owners


def _allowed(owner, rel):
    if not ID.fullmatch(owner):
        return False
    parts = PurePosixPath(rel).parts
    if len(parts)<3 or '/'.join(parts)!=rel or not all(cloud._safe_component(s) for s in parts):
        return False
    group, scope, *names = parts
    last = names[-1]
    media = Path(last).suffix.lower() in EXT
    if group=='reference-media':
        return scope==hashlib.sha256(owner.encode()).hexdigest() and len(names)==1 and bool(re.fullmatch(r'[a-f0-9]{64}\.mp4', last))
    if scope!=owner:
        return False
    if group=='media':
        return len(names)==2 and ID.fullmatch(names[0]) and media
    if group in ('library-media','promo-media'):
        return len(names)==1 and media
    if group=='work':
        if len(names)==2 and ID.fullmatch(names[0]):
            return last in ('voice.wav','music.m4a','narration.m4a','edit.json')
        return (len(names)==4 and ID.fullmatch(names[0]) and names[1:3]==['app','results']
                and re.fullmatch(names[0]+r'-part[0-9]+\.mp4', last))
    if group=='studios':
        if names==['voices','index.json']:
            return True
        if len(names)==3 and names[:2]==['results','studio-brand']:
            return re.fullmatch(r'[a-f0-9]{32}\.mp4',last)
        if names[0]=='studio-delivery' and len(names)>=3:
            if names[1] in ('reports','copies'):
                return len(names)==3 and last.endswith('.json')
            if names[1]=='profiles' and ID.fullmatch(names[2]):
                return ((len(names)==4 and last=='active.json') or
                        (len(names)==5 and ID.fullmatch(names[3]) and last in ('logo.png','ending.png','ending.mp4')))
        if names[0] in ('voices','uploads','results'):
            return len(names)==2 and media
        if names[0]=='projects' and len(names)>=3 and ID.fullmatch(names[1]):
            return ((len(names)==3 and re.fullmatch(r'project\.json|revision-[0-9]+\.json',last))
                    or (len(names)==4 and names[2]=='assets' and media))
        if names[0]=='purged':
            return len(names)==2 and ID.fullmatch(last)
    return False


def _files(store, owners):
    def fail(error):
        raise error
    for owner in sorted(owners):
        for group in ('media','library-media','promo-media','reference-media','studios','work'):
            scope = hashlib.sha256(owner.encode()).hexdigest() if group=='reference-media' else owner
            base = store.root / group / scope
            if not base.exists():
                continue
            cloud._directory(base)
            for root, dirs, names in os.walk(base, onerror=fail):
                for child in dirs:
                    cloud._directory(Path(root)/child)
                for name in names:
                    path = Path(root)/name
                    rel = path.relative_to(store.root).as_posix()
                    if _allowed(owner,rel):
                        cloud._check_stat(path.lstat())
                        yield owner, rel, path


def _media(entry):
    return 'media/'+entry['owner']+'/'+entry['sha256']


def _copy(source, target, check):
    cloud._directory(target.parent, create=True)
    pending = target.parent / ('.copy-' + uuid.uuid4().hex)
    try:
        with cloud._open_source(source) as src, pending.open('xb') as dest:
            shutil.copyfileobj(src, dest, length=1024*1024)
            dest.flush()
            os.fsync(dest.fileno())
        _require(_sha(pending)==check)
        # Only one writer may publish a snapshot. Restores always target a fresh directory.
        if target.exists():
            _require(_sha(target)==check)
        else:
            os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)


def _manifest(path, version, pin):
    _require(VERSION.fullmatch(version) and SHA.fullmatch(pin) and _sha(path)==pin)
    data = json.loads(path.read_bytes())
    _require(data['format']==1 and data['version']==version and SHA.fullmatch(data['db']))
    seen = set()
    for e in data['entries']:
        _require(_allowed(e['owner'], e['path']) and SHA.fullmatch(e['sha256'])
                 and e['path'].casefold() not in seen and type(e['size']) is int and e['size']>=0)
        seen.add(e['path'].casefold())
    return data


def _previous(root, head):
    if not head:
        return []
    path = root/'backups'/head['version']/'manifest.json'
    return _manifest(path, head['version'], head['sha256'])['entries']


def _target(store):
    backend = cloud.backend()
    if backend and backend.driver=='directory':
        _require(not backend.root.is_relative_to(store.root) and not store.root.is_relative_to(backend.root))
    return backend

def snapshot(store):
    """Commit locally first. A failed mirror never prevents local recovery."""
    root = folder(store)
    head = latest(store)
    old = {e['path']:e for e in _previous(root,head)}
    version = time.strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8]
    prefix = 'backups/'+version+'/'
    final = root / prefix
    cloud._directory(final.parent, create=True)
    with tempfile.TemporaryDirectory(dir=root, prefix='.stage-') as temp:
        staging = Path(temp)
        owners = _snapshot_db(store, staging/DB)
        entries = []
        for owner,rel,path in _files(store,owners):
            stat = path.stat()
            prior = old.get(rel)
            if prior and (prior['size'],prior['mtime'])==(stat.st_size,stat.st_mtime_ns):
                digest = prior['sha256']
            else:
                digest = _sha(path)
            item = dict(owner=owner,path=rel,size=stat.st_size,mtime=stat.st_mtime_ns,sha256=digest)
            target = root / _media(item)
            if not target.exists():
                if shutil.disk_usage(root).free < stat.st_size + 512*1024**2:
                    raise OSError('空间不足')
                _copy(path,target,digest)
            else:
                cloud._directory(target.parent)
                cloud._check_stat(target.lstat())
                _require(target.stat().st_size==stat.st_size)
            entries.append(item)
        # Do not silently mark a changing asset as a completed recovery point.
        for e in entries:
            meta = (store.root / e['path']).stat()
            _require((meta.st_size,meta.st_mtime_ns)==(e['size'],e['mtime']))
        _write(staging/'manifest.json',dict(format=1,version=version,db=_sha(staging/DB),entries=entries))
        _db_check(staging/DB,json.loads((staging/'manifest.json').read_bytes()))
        state = dict(version=version,created=time.time(),files=len(entries),bytes=sum(e['size'] for e in entries),
                     verified=0,target='',sha256=_sha(staging/'manifest.json'))
        staging.rename(final)
    _write(root/'latest.json',state)
    # Preserve an independent local integrity pin for each historical version.
    _write(final/'receipt.json',state)
    backend = _target(store)
    if backend:
        done = {_media(e) for e in old.values()} if head.get('target')==backend.target_id else set()
        for e in entries:
            key = _media(e)
            if key not in done:
                backend.put_file(key, root/key)
                done.add(key)
        backend.put_file(prefix+DB, final/DB)
        backend.put_file(prefix+'manifest.json', final/'manifest.json')
        state['target'] = backend.target_id
        _write(final/'receipt.json',state)
        _write(root/'latest.json',state)
    return state


def _db_check(path, manifest):
    _require(_sha(path)==manifest['db'])
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        _require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok')
        owners = {r[0] for r in db.execute("SELECT id FROM accounts")}
        _require(all(e['owner'] in owners for e in manifest['entries']))
        sizes = {e['path']:e['size'] for e in manifest['entries']}
        for owner,project,aid,ext,size,ref in db.execute(
                'SELECT owner,project,id,ext,size,promo_media_ref FROM assets WHERE removed=0'):
            rel=f'media/{owner}/{project}/{aid}{ext}'
            _require(sizes.get(rel)==size or (ref and sizes.get(f'promo-media/{owner}/{ref}{ext}')==size))
        for table,group in [('promo_media','promo-media'),('avatar_library','library-media')]:
            for owner,aid,ext,size in db.execute(
                    "SELECT owner,id,ext,size FROM "+table+" WHERE status='active' AND ext!='' AND size>0"):
                _require(sizes.get(f'{group}/{owner}/{aid}{ext}')==size)
        _require(not db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone())
        for name in ('sessions','admin_sessions','public_sessions','admin_tickets','public_invites','settings','h3_profiles'):
            _require(not db.execute('SELECT 1 FROM '+name).fetchone())


def verify(store):
    root = folder(store)
    state = latest(store)
    _require(state)
    path = root/'backups'/state['version']
    data = _manifest(path/'manifest.json',state['version'],state['sha256'])
    _db_check(path/DB,data)
    checked = set()
    for e in data['entries']:
        obj = root / _media(e)
        if obj not in checked:
            _require(_sha(obj)==e['sha256'] and obj.stat().st_size==e['size'])
            checked.add(obj)
    state['verified'] = time.time()
    _write(root/'latest.json',state)
    return state


def restore(dest, version, pin, *, vault=None):
    """Restore only into a new directory. The SHA-256 pin must come from the trusted host."""
    dest = Path(dest).absolute()
    _require(VERSION.fullmatch(version) and SHA.fullmatch(pin))
    cloud._directory(dest.parent)
    _require(cloud._safe_component(dest.name))
    if os.path.lexists(dest):
        raise FileExistsError('恢复位置已存在。')
    if vault is None:
        remote = cloud.backend()
        _require(remote)
    else:
        vault = Path(vault).absolute()
        cloud._directory(vault)
        _require(not dest.is_relative_to(vault))

    def get(key, path, expected):
        cloud._directory(path.parent, create=True)
        if vault is None:
            remote.get_file(key,path)
            _require(_sha(path)==expected)
        else:
            _copy(vault/key,path,expected)

    with tempfile.TemporaryDirectory(dir=dest.parent, prefix='.recover-') as tmp:
        staging = Path(tmp)
        prefix = 'backups/'+version+'/'
        path = staging/'manifest.json'
        get(prefix+'manifest.json',path,pin)
        data = _manifest(path,version,pin)
        get(prefix+DB,staging/DB,data['db'])
        _db_check(staging/DB,data)
        for e in data['entries']:
            target = staging/e['path']
            get(_media(e),target,e['sha256'])
            _require(target.stat().st_size==e['size'])
        path.unlink()
        if os.path.lexists(dest):
            raise FileExistsError('恢复位置已存在。')
        staging.rename(dest)
    return len(data['entries'])


def fetch(store,owner,path):
    """Read-through for already authorised, active database media, never user-supplied paths."""
    if path.exists() or not ID.fullmatch(owner):
        return path
    try:
        rel = path.relative_to(store.root).as_posix()
        if not _allowed(owner,rel):
            return path
        backend = _target(store)
        if not backend:
            return path
        head = latest(store)
        if head.get('target')!=backend.target_id:
            return path
        for e in _previous(folder(store),head):
            if e['owner']==owner and e['path']==rel:
                cloud._directory(path.parent,create=True)
                with execution_lock(store,'get-'+e['sha256'][:40]) as available:
                    if available and not path.exists():
                        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                            pending = Path(tmp)/'object'
                            backend.get_file(_media(e),pending)
                            _require(pending.stat().st_size==e['size'] and _sha(pending)==e['sha256'])
                            # Publish without overwriting another worker's file.
                            if os.name=='nt':
                                pending.rename(path)
                            else:
                                os.link(pending,path)
                break
    except (OSError,ValueError,KeyError,TypeError,cloud.CloudError):
        pass  # caller preserves the normal missing-file response
    return path


if __name__=='__main__':
    p = argparse.ArgumentParser(description='校验并还原一份客户快照到全新目录，不切换正式服务。')
    p.add_argument('--version',required=True)
    p.add_argument('--sha256',required=True)
    p.add_argument('--dest',required=True)
    p.add_argument('--vault',help='本机 vault 目录，省略时从显式配置的对象存储还原')
    args = p.parse_args()
    print('已校验并还原文件数',restore(args.dest,args.version,args.sha256,vault=args.vault))
