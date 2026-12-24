"""Scheduling for one local customer database, shared by all server processes.

SQLite reserves capacity before Popen. A job's existing OS lock protects both
manual settlement and the time a child is still alive after a status change.
"""
import json
import os
import time

from customer_store import Error, execution_lock


def _limit(name, default, ceiling):
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        value = default
    return min(ceiling, max(1, value))


def limits():
    total = _limit('MERCHANT_CUSTOMER_WORKERS', 2, 4)
    heavy = _limit('MERCHANT_CUSTOMER_HEAVY_WORKERS', 1, min(total, 2))
    return total, heavy


def _heavy(row):
    if row['kind'] != 'h3':
        return row['kind'] in {'narration', 'promo', 'captions', 'caption_render'}
    # A single cloud shot needs no local edit. Reference sync, joining and
    # retakes need local audio/video processing as well as the cloud request.
    try:
        p = json.loads(row['payload'])
    except (TypeError, ValueError):
        return True
    return (not isinstance(p, dict) or 'reference_scene' in p
            or 'retake_source' in p or bool(p.get('segments')))


def queue_status(store):
    """Read-only aggregate for administrators. No job, account or payload data."""
    total, heavy = limits()
    with store.connect() as db:
        db.execute('BEGIN')
        counts = {r['status']: r for r in db.execute("""
            SELECT status,count(*) AS n,count(DISTINCT owner) AS owners,min(created) AS oldest
            FROM jobs WHERE status IN ('queued','running','needs_review') GROUP BY status""")}
        heavy_running = sum(_heavy(row) for row in db.execute(
            "SELECT kind,payload FROM jobs WHERE status='running'"))
    waiting = counts.get('queued')
    active = counts.get('running')
    return {
        'queued': waiting['n'] if waiting else 0,
        'running': active['n'] if active else 0,
        'needs_review': counts['needs_review']['n'] if 'needs_review' in counts else 0,
        'queued_accounts': waiting['owners'] if waiting else 0,
        'running_accounts': active['owners'] if active else 0,
        'oldest_wait_seconds': max(0, int(time.time() - waiting['oldest'])) if waiting else 0,
        'heavy_running': heavy_running, 'max_workers': total, 'max_heavy_workers': heavy,
        'per_account': 1,
    }


def _has_slots(db):
    # Only Store initialization creates/updates the schema. A pre-upgrade
    # connection can still serve health checks until that initialization.
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_queue_slots'").fetchone()


def _occupied(store, db, *, prune=False):
    rows = db.execute("""
        SELECT s.slot,s.job,j.owner,j.status,j.kind,j.payload
        FROM customer_queue_slots s LEFT JOIN jobs j ON j.id=s.job""").fetchall()
    occupied = []
    for row in rows:
        if row['status'] != 'running':
            # A lost heartbeat is NOT proof of exit. A live child may also be
            # finishing private files after committing the customer's result.
            with execution_lock(store, row['job']) as available:
                if available:
                    if prune:
                        db.execute('DELETE FROM customer_queue_slots WHERE job=?', (row['job'],))
                    continue
        occupied.append(row)
    return occupied


def busy_workers(store):
    """Include live workers in health checks even after a missed heartbeat."""
    with store.connect() as db:
        return len(_occupied(store, db)) if _has_slots(db) else 0


def claim(store):
    # Compatibility with pre-upgrade single workers, which hold this lock for
    # their entire lifetime. New workers hold only the per-job lock.
    with execution_lock(store, 'all-workers') as available:
        return claim_unlocked(store) if available else None


def claim_unlocked(store):
    total, max_heavy = limits()
    with store.connect(True) as db:  # BEGIN IMMEDIATE across selection and reservation
        if not _has_slots(db):
            return None
        occupied = _occupied(store, db, prune=True)
        if len(occupied) >= total:
            return None
        # A pre-upgrade process may still be starting. Never adopt or redispatch it.
        if db.execute("""SELECT 1 FROM jobs j WHERE j.status='running'
                         AND NOT EXISTS (SELECT 1 FROM customer_queue_slots WHERE job=j.id)
                         LIMIT 1""").fetchone():
            return None
        heavy_full = sum(_heavy(row) for row in occupied) >= max_heavy
        seen = {row['owner'] for row in occupied}
        # An account with a backlog goes to the end when its last job finishes.
        # Accounts already waiting get a turn before its next job. New arrivals
        # cannot starve that backlog. Preserve FIFO within each account, even
        # when its first job is waiting for heavy capacity.
        candidates = db.execute("""
            SELECT j.id,j.owner,j.kind,j.payload,
                   coalesce((SELECT max(p.updated) FROM jobs p WHERE p.owner=j.owner
                             AND p.updated>=j.created AND p.progress>0),j.created) AS turn
            FROM jobs j JOIN accounts a ON a.id=j.owner
            WHERE j.status='queued' AND j.submitted=0 AND j.remote_id='' AND j.accounting='held'
              AND a.enabled=1 AND a.status='approved' AND a.deleted_at=0
            ORDER BY turn,j.created,j.rowid""")
        for row in candidates:
            if row['owner'] in seen:
                continue
            seen.add(row['owner'])
            if heavy_full and _heavy(row):
                continue
            used = {r['slot'] for r in occupied}
            slot = next(i for i in range(total) if i not in used)
            jid = row['id']
            db.execute("""UPDATE jobs SET status='running',progress=2,message='正在准备制作。',updated=?
                          WHERE id=? AND status='queued'""", (time.time(), jid))
            db.execute('INSERT INTO customer_queue_slots(slot,job) VALUES(?,?)', (slot, jid))
            return jid
    return None


def begin_worker(store, jid):
    """Consume the dispatch once, while holding execution_lock(store, jid)."""
    with store.connect(True) as db:
        row = db.execute("""
            SELECT j.owner,j.submitted,j.remote_id,j.accounting,s.started
            FROM jobs j JOIN customer_queue_slots s ON s.job=j.id
            WHERE j.id=? AND j.status='running'""", (jid,)).fetchone()
        if not row:
            return False
        if row['started'] or row['submitted'] or row['remote_id'] or row['accounting'] != 'held':
            db.execute("UPDATE jobs SET status='needs_review',message=?,updated=? WHERE id=?",
                       ('任务已执行或预占记录异常，请制作方核对；不会重复提交。', time.time(), jid))
            return False
        try:
            store.account(row['owner'], db)
        except Error as exc:
            if exc.status != 401:
                raise
            db.execute("UPDATE jobs SET status='canceled',accounting='released',message=?,updated=? WHERE id=?",
                       ('账号已停用，尚未开始的制作已取消。', time.time(), jid))
            store.settle_wallet(db, jid, 'released')
            return False
        db.execute('UPDATE customer_queue_slots SET started=1 WHERE job=?', (jid,))
        return True


def child_exited(store, jid, *, launch_failed=False):
    """Settle only a lost process, never overwrite a result or manual review."""
    with execution_lock(store, jid) as available:
        if not available:
            return
        with store.connect(True) as db:
            row = db.execute("SELECT kind,submitted,remote_id FROM jobs WHERE id=? AND status='running'",
                             (jid,)).fetchone()
            if row:
                uncertain = row['submitted'] or row['remote_id'] or (row['kind'] == 'h3' and not launch_failed)
                if uncertain:
                    status, accounting = 'needs_review', 'held'
                    message = '制作进程异常结束，云任务需核对订单后处理。'
                else:
                    status, accounting = 'failed', 'released'
                    message = ('制作进程未能启动，预算已释放，可重新提交。' if launch_failed else
                               '本机制作中断，预算已释放；可检查素材后重新提交。')
                db.execute('UPDATE jobs SET status=?,accounting=?,message=?,updated=? WHERE id=?',
                           (status, accounting, message, time.time(), jid))
                store.settle_wallet(db, jid, accounting)
            db.execute('DELETE FROM customer_queue_slots WHERE job=?', (jid,))
