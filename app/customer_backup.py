"""Daily compatibility database backup plus private customer media snapshots."""
import json
import threading
import customer_cloud
import customer_vault
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
import uuid

from customer_store import execution_lock


def database_backup(store):
    folder=store.root/'backups'
    customer_cloud._directory(folder,create=True)
    day=time.strftime('%Y%m%d')
    target=folder/('customers-'+day+'.sqlite3')
    with execution_lock(store,'database-backup') as available:
        if not available or target.is_file():return
        temporary=folder/('.backup-'+uuid.uuid4().hex+'.tmp')
        try:
            with store.connect() as source,closing(sqlite3.connect(temporary)) as dest:
                source.backup(dest)
                with dest:
                    for name in ('sessions','admin_sessions','admin_tickets','public_sessions','public_invites','customer_queue_slots'):
                        dest.execute('DELETE FROM '+name)
                if dest.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise RuntimeError('backup verification failed')
            os.replace(temporary,target)
            info={'created':time.time(),'filename':target.name,'size':target.stat().st_size,
                  'scope':'database_only','media_backup':False}
            metadata=folder/('customers-'+day+'.json')
            metadata.write_text(json.dumps(info,ensure_ascii=False),encoding='utf8')
        finally:
            temporary.unlink(missing_ok=True)


def status(store):
    folder=store.root/'backups'
    files=sorted(folder.glob('customers-????????.sqlite3'),reverse=True) if folder.exists() else []
    latest=files[0] if files else None
    return {'available':bool(latest),'created':latest.stat().st_mtime if latest else None,
            'count':len(files),'scope':'database_only','media_backup':False,
            'note':'本机每日保存一份账号、积分、任务数据库快照；媒体和异地副本状态请查看客户运行状态。'}

# This is part of the existing queue manager. No scheduled task or service
# is installed. Only one snapshot/verification may run against a data root.
_lock = threading.Lock()
_workers = {}
_due = {}
_errors = {}


def _work(store, action):
    with execution_lock(store,'customer-vault') as acquired:
        if not acquired:
            return
        try:
            if action=='verify':
                customer_vault.verify(store)
            else:
                customer_vault.snapshot(store)
            error = ''
        except customer_cloud.CloudError as exc:
            error = '存储操作未完成。'+str(exc)
        except Exception:
            error = ('备份校验未通过，原件未变动。' if action=='verify'
                     else '备份未全部完成，请检查剩余空间、文件权限及存储配置。')
        with _lock:
            _errors[store.root] = error
            if error:
                _due[store.root] = time.monotonic()+900


def schedule(store, *, verify=False):
    with _lock:
        if store.root in _workers and _workers[store.root][0].is_alive():
            return False
        if verify and not customer_vault.latest(store):
            return False
        action = 'verify' if verify else 'backup'
        thread = threading.Thread(target=_work,args=(store,action),daemon=True,name='customer-vault')
        _workers[store.root] = (thread,action)
        thread.start()
        return True


def tick(store):
    now = time.monotonic()
    with _lock:
        if _due.get(store.root,0)>now:
            return
        _due[store.root] = now+60
    try:
        head = customer_vault.latest(store)
    except (OSError, KeyError, TypeError, ValueError, customer_cloud.CloudError):
        with _lock:
            _errors[store.root] = '无法核对上一份备份，已保留原目录，请先检查索引。'
        return
    created = head.get('created',0)
    try:
        backend = customer_vault._target(store)
    except (customer_cloud.CloudError, ValueError):
        backend = None  # configuration problems must not suppress the daily local snapshot
    if (time.strftime('%Y%m%d',time.localtime(created))!=time.strftime('%Y%m%d')
            or backend and (head.get('target')!=backend.target_id or time.time()-created>=3600)):
        schedule(store)


def operations(store):
    from customer_jobs import queue_status
    with _lock:
        thread,action = _workers.get(store.root,(None,''))
        busy = bool(thread and thread.is_alive())
        error = _errors.get(store.root,'')
    synced = False
    try:
        head = customer_vault.latest(store)
    except (OSError, KeyError, TypeError, ValueError, customer_cloud.CloudError):
        head = {}
        error = '无法读取备份索引，请核对备份目录。'
    try:
        backend = customer_vault._target(store)
        synced = bool(backend and head.get('target')==backend.target_id)
    except (customer_cloud.CloudError, ValueError):
        error = '额外存储配置不可用，请核对独立存储目录或服务端配置。'
    vault = {key:head.get(key,0) for key in ('files','bytes','verified','created')}
    vault.update(busy=busy,action=action if busy else '',error=error,synced=synced,
                 version=head.get('version',''),sha256=head.get('sha256',''))
    with execution_lock(store,'public-gateway') as free:
        return dict(queue=queue_status(store),cloud=customer_cloud.describe(),vault=vault,
                    gateway={'online':not free})
