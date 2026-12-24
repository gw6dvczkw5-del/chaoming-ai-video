"""Customer-owned records and durable, transactional generation reservations.

Amounts are ADMIN-DEFINED estimated budget in fen, never provider invoices.
Customer points use a separate append-only ledger, never an implicit conversion.
No provider credentials or arbitrary filesystem paths are accepted from customers.
"""
import base64
import ctypes
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path


class Error(Exception):
    def __init__(self, message, status=400, code=''):
        super().__init__(message)
        self.status = status
        self.code = code


def ident():
    return uuid.uuid4().hex


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def h3_tariff(resolution, seconds):
    if resolution == '1080P':
        return '1080_long' if seconds > 15 else '1080'
    return {'768P': '768', '2K': '2k'}[resolution]


def h3_config_stamp(settings, resolution, seconds=0):
    rate_field = 'rate_' + h3_tariff(resolution, seconds)
    return digest(dump([settings['provider'], settings.get('key'), settings.get(rate_field)]))


def check_h3_quote(settings, payload):
    if not settings.get('key') or payload.get('h3_config_stamp') != h3_config_stamp(settings, payload['resolution'], payload['seconds']):
        raise Error('H3 接口或所选画质的预算已更新，请重新估算后提交。', 409)


def h3_needs_vision(payload):
    return payload.get('background_motion') in ('auto', 'subtle') or payload.get('actor_motion') == 'walk'


H3_PERFORMANCES = ('lively', 'natural', 'steady')
H3_PHOTO_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.mpo', '.webp'}


def reference_scene(value):
    import reference_lipsync as sync
    if not isinstance(value, str):
        raise Error('请选择对口型场景。')
    try:
        return sync.validate_scene(value)
    except ValueError:
        raise Error('请选择对口型场景。') from None
PASSWORD_ROUNDS = 600000


def normalize_phone(value):
    if not isinstance(value,str) or len(value)>32:
        raise Error('请填写11位中国大陆手机号码。')
    phone=re.sub(r'[\s-]','',value)
    if phone.startswith('+86'):
        phone=phone[3:]
    if not re.fullmatch(r'1[3-9][0-9]{9}',phone):
        raise Error('请填写11位中国大陆手机号码。')
    return phone


def hash_password(password):
    salt=secrets.token_bytes(16)
    derived=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,PASSWORD_ROUNDS)
    return f'pbkdf2_sha256${PASSWORD_ROUNDS}${salt.hex()}${derived.hex()}'


def verify_password(password,encoded):
    if not isinstance(password,str) or not 1<=len(password)<=128:
        return False
    try:
        algorithm,rounds,salt,expected=encoded.split('$')
        rounds=int(rounds)
        if algorithm!='pbkdf2_sha256' or not 100000<=rounds<=2000000:
            return False
        actual=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),rounds)
        return hmac.compare_digest(actual.hex(),expected)
    except (ValueError,TypeError,AttributeError):
        return False


@contextmanager
def execution_lock(store, name):
    """Cross-process lock released by the OS if its owning worker exits."""
    if not re.fullmatch(r'[a-z0-9_-]{1,64}',name):raise Error('任务编号无效。')
    directory=store.root/'.locks'
    directory.mkdir(exist_ok=True)
    with (directory/(name+'.lock')).open('a+b') as stream:
        stream.seek(0,2)
        if not stream.tell():stream.write(b'0');stream.flush()
        stream.seek(0)
        locked=False
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            locked=True
        except OSError:pass
        try:yield locked
        finally:
            if locked:
                stream.seek(0)
                if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def money(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not 0 <= number <= 100000:
            raise ValueError()
        return int((number * 100).to_integral_value(rounding=ROUND_CEILING))
    except (InvalidOperation, ValueError, TypeError):
        raise Error('金额须为0～100000元。') from None


def integer(value, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise Error(f'请填写{lo}～{hi}之间的整数。')
    return value


def text(value, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Error(f'文字不能为空且不能超过{limit}字。')
    return value.strip()


def protect(value, decrypt=False):
    """Windows CurrentUser DPAPI; fail closed on other platforms."""
    if os.name != 'nt':
        raise Error('此安装的密钥保存需要Windows加密存储，未写入明文。')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    raw = base64.b64decode(value) if decrypt else value.encode()
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise Error('无法访问本机加密密钥，请由管理员重新配置。')
    try:
        result = ctypes.string_at(output.data, output.size)
        return result.decode() if decrypt else base64.b64encode(result).decode()
    finally:
        kernel.LocalFree(output.data)


SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY,name TEXT NOT NULL,code_hash TEXT UNIQUE NOT NULL,
 enabled INTEGER NOT NULL,budget INTEGER NOT NULL,task_limit INTEGER NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,owner TEXT NOT NULL,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,owner TEXT NOT NULL,name TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,owner TEXT NOT NULL,project TEXT NOT NULL,
 name TEXT NOT NULL,ext TEXT NOT NULL,size INTEGER NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY,owner TEXT NOT NULL,project TEXT NOT NULL,kind TEXT NOT NULL,
 payload TEXT NOT NULL,fingerprint TEXT NOT NULL,amount INTEGER NOT NULL,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner TEXT NOT NULL,project TEXT NOT NULL,kind TEXT NOT NULL,
 payload TEXT NOT NULL,fingerprint TEXT NOT NULL,quote_id TEXT NOT NULL,status TEXT NOT NULL,amount INTEGER NOT NULL,
 accounting TEXT NOT NULL,progress INTEGER NOT NULL,message TEXT NOT NULL,result TEXT NOT NULL DEFAULT '{}',
 remote_id TEXT NOT NULL DEFAULT '',submitted INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL,updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS requests(owner TEXT NOT NULL,key TEXT NOT NULL,quote_id TEXT NOT NULL,job TEXT NOT NULL,
 PRIMARY KEY(owner,key));
CREATE INDEX IF NOT EXISTS requests_owner_quote ON requests(owner,quote_id);
CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS h3_profiles(provider TEXT PRIMARY KEY CHECK(provider IN ('metaso','minimax')),body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admin_tickets(hash TEXT PRIMARY KEY,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS admin_sessions(hash TEXT PRIMARY KEY,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,created REAL,action TEXT,target TEXT,note TEXT);
CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner,created);
CREATE INDEX IF NOT EXISTS assets_owner ON assets(owner,project);
CREATE INDEX IF NOT EXISTS projects_owner ON projects(owner);
CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status,created);
CREATE INDEX IF NOT EXISTS jobs_owner_updated ON jobs(owner,updated);
CREATE TABLE IF NOT EXISTS customer_queue_slots(slot INTEGER PRIMARY KEY, job TEXT NOT NULL UNIQUE, started INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS public_invites(owner TEXT PRIMARY KEY,hash TEXT NOT NULL UNIQUE,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS public_sessions(hash TEXT PRIMARY KEY,owner TEXT NOT NULL UNIQUE,expires REAL NOT NULL);
CREATE TRIGGER IF NOT EXISTS revoke_public_on_disable AFTER UPDATE OF enabled,status,deleted_at ON accounts
WHEN NEW.enabled=0 OR NEW.status!='approved' OR NEW.deleted_at!=0
BEGIN
 DELETE FROM public_invites WHERE owner=NEW.id;
 DELETE FROM public_sessions WHERE owner=NEW.id;
END;
'''


from customer_wallet import WalletMixin, WALLET_SCHEMA


class Store(WalletMixin):
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'customers.sqlite3'
        from avatar_library import SCHEMA as LIBRARY_SCHEMA
        from promo_library import SCHEMA as PROMO_LIBRARY_SCHEMA
        from assistant_chat import SCHEMA as ASSISTANT_SCHEMA
        from customer_recharges import SCHEMA as TEST_RECHARGE_SCHEMA
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA+WALLET_SCHEMA+LIBRARY_SCHEMA+PROMO_LIBRARY_SCHEMA+ASSISTANT_SCHEMA+TEST_RECHARGE_SCHEMA)
        # Additive upgrade; existing accounts, projects and results stay in place.
        with self.connect(True) as db:
            for table, column, declaration in (
                ('accounts','phone','TEXT'),
                ('accounts','password_hash',"TEXT NOT NULL DEFAULT ''"),
                ('accounts','status',"TEXT NOT NULL DEFAULT 'approved'"),
                ('accounts','deleted_at','REAL NOT NULL DEFAULT 0'),
                ('accounts','billing_mode',"TEXT NOT NULL DEFAULT 'budget'"),
                ('quotes','billing_mode',"TEXT NOT NULL DEFAULT 'budget'"),
                ('quotes','points','INTEGER NOT NULL DEFAULT 0'),
                ('quotes','pricing_revision','INTEGER NOT NULL DEFAULT 0'),
                ('jobs','billing_mode',"TEXT NOT NULL DEFAULT 'budget'"),
                ('jobs','points','INTEGER NOT NULL DEFAULT 0'),
                ('projects','draft',"TEXT NOT NULL DEFAULT '{}'"),
                ('projects','draft_revision','INTEGER NOT NULL DEFAULT 0'),
                ('assets','removed','INTEGER NOT NULL DEFAULT 0'),
                ('assets','from_library','INTEGER NOT NULL DEFAULT 0'),
                ('assets','promo_media_ref',"TEXT NOT NULL DEFAULT ''"),
                ('assets','origin',"TEXT NOT NULL DEFAULT 'upload'")):
                if column not in {row[1] for row in db.execute('PRAGMA table_info('+table+')')}:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS accounts_phone ON accounts(phone) WHERE phone IS NOT NULL')
            db.execute("UPDATE assets SET origin='result' WHERE id IN (SELECT json_extract(result,'$.asset') FROM jobs WHERE result!='{}')")

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def audit(self, db, action, target, note=''):
        db.execute('INSERT INTO audit(created,action,target,note) VALUES(?,?,?,?)',
                   (time.time(), action, target, note[:300]))

    def issue_admin_ticket(self):
        """Called by the desktop launcher only; there is no HTTP mint endpoint."""
        ticket = secrets.token_urlsafe(32)
        with self.connect(True) as db:
            db.execute('DELETE FROM admin_tickets WHERE expires<?',(time.time(),))
            db.execute('INSERT INTO admin_tickets VALUES(?,?)',(digest(ticket),time.time()+60))
        return ticket

    def admin_login(self, ticket):
        if not isinstance(ticket,str) or not 20<=len(ticket)<=100:
            raise Error('请从桌面客户管理入口重新打开。',401)
        token = secrets.token_urlsafe(32)
        with self.connect(True) as db:
            row = db.execute('DELETE FROM admin_tickets WHERE hash=? AND expires>? RETURNING hash',(digest(ticket),time.time())).fetchone()
            if not row:
                raise Error('管理入口已过期，请从桌面重新打开。',401)
            db.execute('DELETE FROM admin_sessions WHERE expires<?',(time.time(),))
            db.execute('INSERT INTO admin_sessions VALUES(?,?)',(digest(token),time.time()+28800))
        return token

    def require_admin(self, token):
        with self.connect() as db:
            if not token or len(token)>200 or not db.execute('SELECT 1 FROM admin_sessions WHERE hash=? AND expires>?',(digest(token),time.time())).fetchone():
                raise Error('请双击桌面“朝明AI 客户管理”，进入制作方管理。',401)

    def admin_logout(self,token):
        with self.connect(True) as db:
            db.execute('DELETE FROM admin_sessions WHERE hash=?',(digest(token),))

    def active_count(self):
        with self.connect() as db:
            count=db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
        with execution_lock(self,'all-workers') as available:
            from customer_jobs import busy_workers
            return max(count,0 if available else 1,busy_workers(self))

    def account(self, owner, db):
        row = db.execute("SELECT * FROM accounts WHERE id=? AND enabled=1 AND status='approved' AND deleted_at=0", (owner,)).fetchone()
        if not row:
            raise Error('账号已停用或不存在，请联系制作方。', 401)
        return row

    def create_account(self, name, budget, task_limit):
        name, budget = text(name, 80), money(budget)
        task_limit = integer(task_limit, 1, 10000)
        owner, code = ident(), secrets.token_urlsafe(32)
        with self.connect(True) as db:
            db.execute('INSERT INTO accounts(id,name,code_hash,enabled,budget,task_limit,created) VALUES(?,?,?,?,?,?,?)',
                       (owner, name, digest(code), 1, budget, task_limit, time.time()))
            self.audit(db, 'create_account', owner)
        return {'id': owner, 'name': name, 'login_code': code}

    def register(self, phone, name='', budget='0', task_limit=20, *, password=None):
        if not isinstance(password, str) or not 12 <= len(password) <= 100 or not password.strip():
            raise Error('请设置 12 至 100 位登录密码。')
        phone=normalize_phone(phone)
        name=text(name,80) if name not in ('',None) else '客户'+phone[-4:]
        budget,task_limit=money(budget),integer(task_limit,1,10000)
        existing={'status':'existing','message':'该手机号已提交过申请，请使用手机号和密码登录查看状态，或联系制作方。'}
        with self.connect() as db:
            if db.execute('SELECT 1 FROM accounts WHERE phone=?',(phone,)).fetchone():
                return existing
        password_hash=hash_password(password)
        with self.connect(True) as db:
            if db.execute('SELECT 1 FROM accounts WHERE phone=?',(phone,)).fetchone():
                return existing
            owner=ident()
            db.execute('INSERT INTO accounts(id,name,code_hash,enabled,budget,task_limit,created,phone,password_hash,status,deleted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (owner,name,digest(secrets.token_urlsafe(32)),0,budget,task_limit,time.time(),phone,password_hash,'pending',0))
            self.audit(db,'register_account',owner)
        return {'status':'pending','message':'申请已提交，等待制作方审核通过后再登录。请使用注册时设置的密码。'}

    def login_phone(self, phone, password):
        phone=normalize_phone(phone)
        # Read/verify outside the write transaction, then recheck state under lock.
        with self.connect() as db:
            row=db.execute('SELECT * FROM accounts WHERE phone=?',(phone,)).fetchone()
        if not row or not verify_password(password,row['password_hash']):
            raise Error('手机号或密码不正确。',401,'invalid_credentials')
        token=secrets.token_urlsafe(32)
        with self.connect(True) as db:
            current=db.execute('SELECT * FROM accounts WHERE id=?',(row['id'],)).fetchone()
            if not current or current['password_hash']!=row['password_hash']:
                raise Error('登录信息已变更，请重新登录。',401,'invalid_credentials')
            messages={'pending':'申请正在等待制作方审核，通过后才能使用。',
                      'rejected':'申请暂未通过，请联系制作方。',
                      'deleted':'账号已删除，请联系制作方恢复并重新审核。'}
            if current['status'] in messages:
                raise Error(messages[current['status']],403,'account_'+current['status'])
            if current['status']!='approved' or not current['enabled'] or current['deleted_at']:
                raise Error('账号已停用，请联系制作方。',403,'account_disabled')
            db.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),current['id'],time.time()+28800))
        return token

    def review_account(self, owner, decision, budget='0', task_limit=20):
        if decision not in {'approve','reject'}:
            raise Error('请选择通过或拒绝。')
        if decision=='approve':
            budget,task_limit=money(budget),integer(task_limit,1,10000)
        with self.connect(True) as db:
            row=db.execute('SELECT * FROM accounts WHERE id=?',(owner,)).fetchone()
            if not row:
                raise Error('账号不存在。',404)
            allowed = row['status']=='pending' or (decision=='approve' and row['status']=='rejected')
            if not allowed or row['deleted_at']:
                raise Error('此申请已经处理，请刷新列表。',409)
            db.execute('DELETE FROM sessions WHERE owner=?',(owner,))
            if decision=='approve':
                db.execute("UPDATE accounts SET status='approved',enabled=1,budget=?,task_limit=? WHERE id=?",(budget,task_limit,owner))
            else:
                db.execute("UPDATE accounts SET status='rejected',enabled=0 WHERE id=?",(owner,))
            self.audit(db,'approve_account' if decision=='approve' else 'reject_account',owner)

    def delete_account(self, owner):
        with self.connect(True) as db:
            row=db.execute('SELECT status FROM accounts WHERE id=?',(owner,)).fetchone()
            if not row:
                raise Error('账号不存在。',404)
            if row['status']=='deleted':
                return
            db.execute("UPDATE accounts SET status='deleted',enabled=0,deleted_at=? WHERE id=?",(time.time(),owner))
            db.execute('DELETE FROM sessions WHERE owner=?',(owner,))
            for job in db.execute("SELECT id FROM jobs WHERE owner=? AND status='queued'",(owner,)).fetchall():
                self.settle_wallet(db,job['id'],'released')
            db.execute("UPDATE jobs SET status='canceled',accounting='released',message='账号已删除，未开始的任务已取消。',updated=? WHERE owner=? AND status='queued'",(time.time(),owner))
            self.audit(db,'delete_account',owner,'可恢复删除；保留作品和已开始任务')

    def restore_account(self, owner):
        with self.connect(True) as db:
            row=db.execute('SELECT status FROM accounts WHERE id=?',(owner,)).fetchone()
            if not row:
                raise Error('账号不存在。',404)
            if row['status']!='deleted':
                raise Error('仅已删除的账号可以恢复。',409)
            db.execute("UPDATE accounts SET status='pending',enabled=0,deleted_at=0 WHERE id=?",(owner,))
            db.execute('DELETE FROM sessions WHERE owner=?',(owner,))
            self.audit(db,'restore_account',owner,'恢复到待审核，不自动启用')

    def update_account(self, owner, budget, task_limit, enabled):
        budget, task_limit = money(budget), integer(task_limit, 1, 10000)
        if type(enabled) is not bool:
            raise Error('账号状态无效。')
        with self.connect(True) as db:
            row=db.execute('SELECT status FROM accounts WHERE id=?',(owner,)).fetchone()
            if not row:
                raise Error('账号不存在。',404)
            if row['status']=='deleted' or (enabled and row['status']!='approved'):
                raise Error('请先在待审核列表通过申请；删除的账号须先恢复。',409)
            if not db.execute('UPDATE accounts SET budget=?,task_limit=?,enabled=? WHERE id=?',
                              (budget, task_limit, int(enabled), owner)).rowcount:
                raise Error('账号不存在。', 404)
            if not enabled:
                db.execute('DELETE FROM sessions WHERE owner=?', (owner,))
                for job in db.execute("SELECT id FROM jobs WHERE owner=? AND status='queued'",(owner,)).fetchall():
                    self.settle_wallet(db,job['id'],'released')
                db.execute("UPDATE jobs SET status='canceled',accounting='released',message='账号停用，尚未开始的任务已取消。',updated=? WHERE owner=? AND status='queued'",(time.time(),owner))
            self.audit(db, 'update_account', owner)

    def rotate_code(self, owner):
        code = secrets.token_urlsafe(32)
        with self.connect(True) as db:
            row=db.execute('SELECT phone,status FROM accounts WHERE id=?',(owner,)).fetchone()
            if row and (row['phone'] or row['status']!='approved'):
                raise Error('该账号不能重置旧登录码，请使用手机号和密码登录。',409)
            if not db.execute('UPDATE accounts SET code_hash=? WHERE id=?', (digest(code), owner)).rowcount:
                raise Error('账号不存在。', 404)
            db.execute('DELETE FROM sessions WHERE owner=?', (owner,))
            self.audit(db, 'rotate_code', owner)
        return code

    def issue_public(self, owner, *, revoke=False):
        """Local administrator only. Codes and sessions are never interchangeable."""
        with self.connect(True) as db:
            self.account(owner, db)
            db.execute("DELETE FROM public_sessions WHERE owner=?", (owner,))
            db.execute("DELETE FROM public_invites WHERE owner=?", (owner,))
            self.audit(db, 'public_revoke' if revoke else 'public_issue', owner)
            if not revoke:
                code = secrets.token_urlsafe(32)
                db.execute("INSERT INTO public_invites VALUES(?,?,?)", (owner,digest(code),time.time()+86400))
                return code

    def login_public(self, code):
        invalid = Error('登录码无效、已使用或已过期，请联系管理员。',401)
        if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',code.strip()):
            raise invalid
        with self.connect(True) as db:
            row = db.execute("SELECT owner FROM public_invites WHERE hash=? AND expires>?",
                             (digest(code.strip()),time.time())).fetchone()
            if not row:
                raise invalid
            self.account(row['owner'], db)
            db.execute("DELETE FROM public_invites WHERE owner=?", (row['owner'],))
            token = secrets.token_urlsafe(32)
            db.execute("INSERT OR REPLACE INTO public_sessions VALUES(?,?,?)",
                       (digest(token),row['owner'],time.time()+28800))
            return token

    def authenticate_public(self, token):
        if not isinstance(token,str) or len(token)!=43:
            raise Error('请先登录。',401)
        with self.connect() as db:
            row = db.execute("SELECT owner FROM public_sessions WHERE hash=? AND expires>?",
                             (digest(token),time.time())).fetchone()
            if not row:
                raise Error('登录已失效，请重新登录。',401)
            self.account(row['owner'],db)
            return row['owner']

    def logout_public(self, token):
        if isinstance(token,str) and len(token)==43:
            with self.connect(True) as db:
                db.execute("DELETE FROM public_sessions WHERE hash=?", (digest(token),))

    def login(self, code):
        if not isinstance(code, str) or not 20 <= len(code) <= 100:
            raise Error('登录码不正确或已失效。', 401)
        token = secrets.token_urlsafe(32)
        with self.connect(True) as db:
            row = db.execute("SELECT id FROM accounts WHERE code_hash=? AND enabled=1 AND status='approved' AND deleted_at=0 AND phone IS NULL", (digest(code.strip()),)).fetchone()
            if not row:
                raise Error('登录码不正确或已失效。', 401)
            db.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), row['id'], time.time()+28800))
        return token

    def authenticate(self, token):
        if not token or len(token) > 200:
            raise Error('请先登录客户账号。', 401)
        with self.connect() as db:
            row = db.execute('SELECT owner FROM sessions JOIN accounts ON owner=accounts.id '
                             "WHERE sessions.hash=? AND expires>? AND enabled=1 AND accounts.status='approved' AND deleted_at=0", (digest(token), time.time())).fetchone()
            if not row:
                raise Error('登录已失效或账号尚未获准使用，请重新登录或联系制作方。', 401)
            return row['owner']

    def logout(self, token):
        with self.connect(True) as db:
            db.execute('DELETE FROM sessions WHERE hash=?', (digest(token),))

    @staticmethod
    def _h3_settings(db):
        row = db.execute('SELECT body FROM settings WHERE id=1').fetchone()
        data = json.loads(row[0]) if row else {'provider': 'metaso', 'rate_768': None, 'rate_2k': None, 'key': ''}
        # Historic settings predate these two standard-channel Metaso budget estimates.
        # An explicitly empty rate remains disabled even after upgrades.
        metaso = data['provider'] == 'metaso'
        data.setdefault('rate_1080', 14 if metaso else None)
        data.setdefault('rate_1080_long', 28 if metaso else None)
        return data

    @staticmethod
    def _public_h3(data):
        fields = ('provider', 'rate_768', 'rate_2k', 'rate_1080', 'rate_1080_long')
        return {k: data.get(k) for k in fields} | {'key_configured': bool(data.get('key'))}

    def settings(self, internal=False):
        with self.connect() as db:
            data = self._h3_settings(db)
        if internal:
            return data
        return self._public_h3(data)

    def h3_profiles(self):
        # Keep the original settings row authoritative for active jobs and quotes.
        # Only inactive providers live in h3_profiles. Never expose ciphertext.
        with self.connect() as db:
            db.execute('BEGIN')
            profiles = {row['provider']: self._public_h3(json.loads(row['body']))
                        for row in db.execute('SELECT provider,body FROM h3_profiles')}
            if db.execute('SELECT 1 FROM settings WHERE id=1').fetchone():
                active = self._h3_settings(db)
                profiles[active['provider']] = self._public_h3(active)
            return profiles

    def operator_h3_credentials(self):
        config = self.settings(internal=True)
        provider = config.get('provider')
        if provider not in {'metaso', 'minimax'} or not config.get('key'):
            raise Error('照片口播服务尚未开通。请在客户管理的「照片人物口播」中配置。', 503)
        try:
            key = protect(config['key'], decrypt=True)
        except (Error, ValueError, TypeError, OSError):
            raise Error('照片口播服务暂不可用。请在客户管理检查服务配置。', 503) from None
        return provider, key

    def save_settings(self, p):
        if not isinstance(p, dict) or p.get('provider') not in ('metaso', 'minimax'):
            raise Error('请选择已有的H3服务商。')
        key = p.get('api_key', '')
        if not isinstance(key, str) or len(key) > 500:
            raise Error('密钥格式无效。')
        key = key.strip()
        if key and (not key.isascii() or any(ch.isspace() for ch in key)):
            raise Error('密钥不能包含空格或非ASCII字符。')
        if key and ((p['provider']=='metaso' and key.startswith('sk-')) or
                    (p['provider']=='minimax' and key.startswith('mk-'))):
            raise Error('密钥与所选平台不对应。')
        with self.connect(True) as db:
            old = self._h3_settings(db)
            if p.get('expected_provider', old['provider']) != old['provider']:
                raise Error('照片口播平台已更改，请刷新后再保存。', 409)
            switching = old['provider'] != p['provider']
            target = old
            if switching:
                if db.execute("SELECT 1 FROM jobs WHERE kind='h3' AND status IN ('queued','running') LIMIT 1").fetchone():
                    raise Error('客户照片口播任务正在排队或生成，请完成后再切换平台。', 409)
                row = db.execute('SELECT body FROM h3_profiles WHERE provider=?', (p['provider'],)).fetchone()
                target = json.loads(row[0]) if row else {'provider': p['provider']}
                if target.get('provider') != p['provider']:
                    raise Error('所选平台的配置不匹配，已保留当前设置。', 409)
            rates = {}
            for field, reference in (('rate_768', None), ('rate_2k', None), ('rate_1080', 14), ('rate_1080_long', 28)):
                if field.startswith('rate_1080') and p['provider'] != 'metaso':
                    rates[field] = None
                elif field in p:
                    rates[field] = None if p[field] in (None, '') else money(p[field])
                else:
                    rates[field] = target.get(field, reference)
            encrypted = target.get('key', '')
            if p.get('clear_key') is True:
                encrypted = ''
            elif key:
                encrypted = protect(key)
            if switching:
                if not encrypted:
                    raise Error('请先填写所选平台的 H3 密钥，已保留当前设置。', 409)
                if db.execute('SELECT 1 FROM settings WHERE id=1').fetchone():
                    db.execute('INSERT OR REPLACE INTO h3_profiles(provider,body) VALUES(?,?)',
                               (old['provider'], dump(old)))
                db.execute('DELETE FROM h3_profiles WHERE provider=?', (p['provider'],))
            db.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',
                       (dump({'provider': p['provider'], **rates, 'key': encrypted}),))
            self.audit(db, 'service_settings', p['provider'])

    def project(self, owner, project, db):
        self.account(owner, db)
        row = db.execute('SELECT * FROM projects WHERE id=? AND owner=?', (project, owner)).fetchone()
        if not row:
            raise Error('作品不存在。', 404)
        return row

    def create_project(self, owner, name, kind=None):
        name, pid = text(name, 100), ident()
        draft = {'kind': kind} if kind else {}
        if kind == 'h3_reference':
            kind = 'h3'
            draft = {'kind': kind, 'reference_scene': 'original'}
        if kind is not None and (not isinstance(kind, str) or kind not in
                ('promo', 'narration', 'cloud_narration', 'h3')):
            raise Error('请选择有效的作品用途。')
        with self.connect(True) as db:
            self.account(owner, db)
            if db.execute('SELECT count(*) FROM projects WHERE owner=?', (owner,)).fetchone()[0] >= 200:
                raise Error('作品数量已达200，请联系制作方整理。')
            db.execute('INSERT INTO projects(id,owner,name,created,draft) VALUES(?,?,?,?,?)',
                       (pid, owner, name, time.time(), dump(draft)))
        return pid

    def save_draft(self, owner, project, revision, draft):
        try:encoded=dump(draft)
        except (ValueError,TypeError):raise Error('作品草稿包含无效内容或数字。') from None
        if not isinstance(draft,dict) or len(encoded)>200000:
            raise Error('作品草稿格式无效或过长。')
        revision=integer(revision,0,10000000)
        with self.connect(True) as db:
            current=self.project(owner,project,db)
            if revision!=current['draft_revision']:
                raise Error('另一页面已更新这份草稿。请复制当前台词，重新打开作品后再编辑。',409)
            import natural_voice
            enums={'kind':{'narration','promo','h3','script','captions','caption_render','cloud_narration','voice_clone'},'speaker':{'Serena','Vivian','Uncle_fu','Dylan'},
                   'background_motion':{'auto','still'},'performance':H3_PERFORMANCES,'actor_motion':('auto','present','walk'),
                   'script_source':{'manual','visual'},'style':set(natural_voice.STYLE),'resolution':{'768P','1080P','2K'},'ratio':{'9:16','16:9','1:1'}}
            clean={}
            for key,choices in enums.items():
                if key in draft:
                    if not isinstance(draft[key],str) or draft[key] not in choices:raise Error('草稿选择项无效。')
                    clean[key]=draft[key]
            if 'text' in draft:
                if not isinstance(draft['text'],str) or len(draft['text'])>500:raise Error('草稿台词限500字。')
                clean['text']=draft['text']
            if 'performance_enabled' in draft:
                if type(draft['performance_enabled']) is not bool:raise Error('逐句语气设置无效。')
                clean['performance_enabled']=draft['performance_enabled']
            if 'performance_lines' in draft:
                rows=draft['performance_lines']
                if not isinstance(rows,list) or len(rows)>500:
                    raise Error('逐句语气草稿格式无效。')
                if any(not isinstance(r,dict) or not isinstance(r.get('text'),str) or not r['text'].strip()
                       or not isinstance(r.get('style'),str) or r['style'] not in natural_voice.STYLE for r in rows):
                    raise Error('有一句台词或语气无效。')
                if rows and (''.join(''.join(r['text'].split()) for r in rows) != ''.join(clean.get('text','').split())):
                    raise Error('逐句语气与草稿台词不一致，请刷新句子。')
                clean['performance_lines']=[{'text':r['text'],'style':r['style']} for r in rows]
            for key,limit in {'merchant':100,'facts':2000,'cloud_voice':100}.items():
                if key in draft:
                    if not isinstance(draft[key],str) or len(draft[key])>limit:raise Error('草稿商家或音色资料格式无效。')
                    clean[key]=draft[key]
            import promo_library
            clean.update(promo_library.clean_draft(self,owner,draft,db))
            clean.update(promo_library.clean_presentation(self,owner,project,draft,db))
            import avatar_library
            for key,kind in {'voice_profile_id':'voice_clone','voice_sample_id':'voice_sample'}.items():
                if key in draft:
                    value=draft[key]
                    if value:
                        entry=avatar_library.get_entry(self,owner,value,True,db)
                        if entry['kind']!=kind:raise Error('草稿素材库类型不匹配。')
                    elif value!='':raise Error('草稿素材库引用格式无效。')
                    clean[key]=value
            if 'target_seconds' in draft:
                target=integer(draft['target_seconds'],0,180)
                if target and target<4:raise Error('文案目标时长须为4～180秒或自动。')
                clean['target_seconds']=target
            if 'caption_edit' in draft:
                edit=draft['caption_edit']
                if edit is None:
                    clean['caption_edit']=None
                else:
                    if not isinstance(edit,dict):raise Error('字幕校对草稿格式无效。')
                    import customer_media
                    import creator
                    validated=customer_media.clean_payload(self,owner,'caption_render',
                        {**edit,'project':project,'confirmed':True},db)
                    caption_result=json.loads(db.execute('SELECT result FROM jobs WHERE id=?',
                                                         (validated['caption_job'],)).fetchone()['result'])
                    try:validated['cues']=creator.validate_cues(validated['cues'],caption_result.get('duration'))
                    except (ValueError,TypeError,OverflowError):raise Error('字幕校对时间超出当前视频，请检查后保存。') from None
                    clean['caption_edit']={key:validated[key] for key in ('caption_job','source','source_hash','cues')}
            if 'photo_ids' in draft:
                clean['photo_ids'] = self.h3_photo_ids(owner, project, draft, db)
                clean['photo'] = clean['photo_ids'][0]
            if clean.get('kind') == 'h3' and 'reference_scene' in draft:
                clean['reference_scene'] = reference_scene(draft['reference_scene'])
                for field in ('reference_photo', 'reference_video'):
                    if draft.get(field):
                        clean[field] = self.asset(owner, draft[field], project, db)['id']
            for key in ('photo','voice'):
                if key in draft:
                    clean[key]=self.asset(owner,draft[key],project,db)['id'] if draft[key] else ''
            if draft.get('face_reference'):
                clean['face_reference'] = self.h3_face_reference(owner, project, draft['face_reference'], db)
            if 'seconds' in draft:
                clean['seconds']=integer(draft['seconds'],4,60)
            clips=draft.get('clips',[])
            if not isinstance(clips,list) or len(clips)>500:raise Error('草稿镜头无效。')
            clean['clips']=[]
            for clip in clips:
                if not isinstance(clip,dict) or type(clip.get('selected')) is not bool:raise Error('草稿镜头格式无效。')
                row=self.asset(owner,clip.get('asset'),project,db)
                if row['origin']!='upload' or row['ext'] not in {'.mp4','.mov','.m4v','.webm','.mkv'}:raise Error('请选择本作品原始视频。')
                try:start,seconds=float(clip.get('start',0)),float(clip.get('seconds',3))
                except (ValueError,TypeError):raise Error('镜头时间无效。') from None
                if not math.isfinite(start) or not 0<=start<=3600 or not .5<=seconds<=30:raise Error('镜头时间超出范围。')
                caption=clip.get('caption','')
                if not isinstance(caption,str) or len(caption)>80 or '\n' in caption or '\r' in caption:raise Error('镜头字幕无效。')
                locked = clip.get('locked', False)
                if type(locked) is not bool:
                    raise Error('固定画面设置无效。')
                clean['clips'].append({'key':text(clip.get('key',uuid.uuid4().hex),100),'asset':row['id'],'start':start,'seconds':seconds,'caption':caption,'selected':clip['selected'],**({'locked':True} if locked and clip['selected'] else {}),**promo_library.clip_text(clip)})
            from customer_project_assets import preserve_draft
            previous = json.loads(current['draft'])
            preserve_draft(db,owner,project,clean,previous)
            import customer_score
            customer_score.apply(draft,clean,draft=True)
            customer_score.retire_changed_quotes(db,owner,project,previous,clean)
            promo_library.retire_changed_transition_quotes(db,owner,project,previous,clean)
            db.execute('UPDATE projects SET draft=?,draft_revision=draft_revision+1 WHERE id=? AND owner=?',(dump(clean),project,owner))
        return revision+1

    def asset_path(self, row):
        # All path components are generated internally, never names/URLs from customers.
        if not all(isinstance(row[k],str) and re.fullmatch('[a-f0-9]{32}',row[k]) for k in ('owner','project','id')) or not re.fullmatch(r'\.[a-z0-9]{1,8}',row['ext']):
            raise Error('素材路径无效。')
        path = self.root / 'media' / row['owner'] / row['project'] / (row['id'] + row['ext'])
        if (path.resolve()!=path.absolute() or path.parent.parent!=self.root/'media'/row['owner']
                or not path.is_relative_to(self.root / 'media') or len(path.relative_to(self.root).parts)!=4):
            raise Error('素材路径无效。')
        if isinstance(row,sqlite3.Row) and 'removed' in row.keys() and not row['removed'] and not path.exists():
            import customer_vault
            customer_vault.fetch(self,row['owner'],path)
        if 'promo_media_ref' in row.keys() and row['promo_media_ref'] and not path.is_file():
            # A filesystem may not support hard links. Read the same owner's
            # immutable library file, including after it is hidden from new projects.
            import promo_library
            return promo_library._path(self, {'owner':row['owner'],'id':row['promo_media_ref'],'ext':row['ext']})
        return path

    def asset(self, owner, aid, project=None, db=None):
        if db is None:
            with self.connect() as connection:
                return self.asset(owner, aid, project, connection)
        self.account(owner, db)
        row = db.execute('SELECT * FROM assets WHERE id=? AND owner=?', (aid, owner)).fetchone()
        if not row or (project is not None and row['project'] != project):
            raise Error('素材不存在或不属于当前作品。', 404)
        return row

    def h3_face_reference(self, owner, project, aid, db):
        if not isinstance(aid, str):
            raise Error('请选择本作品中的笑脸参考图。')
        row = self.asset(owner, aid, project, db)
        path = self.asset_path(row)
        from photo_upload import FACE_REFERENCE_MAX_BYTES
        from photo_motion import validate_h3_photo

        if (row['ext'] not in H3_PHOTO_EXTENSIONS or not path.is_file()
                or path.stat().st_size > FACE_REFERENCE_MAX_BYTES):
            raise Error('笑脸参考图应为本作品中不超过 30 MB 的静态照片。')
        try:
            validate_h3_photo(path)
        except ValueError as exc:
            raise Error('笑脸参考图：' + str(exc)) from exc
        return row['id']

    def h3_photo_ids(self, owner, project, payload, db):
        ids = payload['photo_ids']
        if (not isinstance(ids, list) or not 2 <= len(ids) <= 4
                or any(not isinstance(aid, str) or not aid for aid in ids)):
            raise Error('多图分镜请选择同一人物的 2～4 张照片。')
        if len(set(ids)) != len(ids) or payload.get('photo', ids[0]) != ids[0]:
            raise Error('请确认照片顺序，每张选一次，第一张作为首镜。')
        for aid in ids:
            row = self.asset(owner, aid, project, db)
            if row['ext'] not in H3_PHOTO_EXTENSIONS or not self.asset_path(row).is_file():
                raise Error('有一张照片格式不符或文件已丢失。')
        return list(ids)

    def upload(self, owner, project, name, blob, origin='upload', *, from_library=False):
        if not 1 <= len(blob) <= 100*1024*1024:
            raise Error('单份素材须在100MB以内。')
        if origin == 'upload' and Path(name).suffix.lower() in {'.heic', '.heif'}:
            from photo_upload import convert_heic_photo
            self.check_project_upload(owner, project, 0)
            try:
                name, blob, _, _ = convert_heic_photo(name, blob)
            except ValueError as exc:
                raise Error(str(exc), 422) from None
            if len(blob) > 100*1024*1024:
                raise Error('转换后的照片超过 100 MB，请换一张较小的照片。', 413)
        return self._save_upload(owner, project, name, len(blob), lambda dest:dest.write_bytes(blob), origin, from_library)

    def adopt_staged_upload(self, owner, project, name, source):
        source = Path(source)
        if Path(name).suffix.lower() in {'.heic', '.heif'}:
            if source.stat().st_size > 100*1024*1024:
                raise Error('每张照片须在 100 MB 以内。', 413)
            return self.upload(owner, project, name, source.read_bytes())
        return self._save_upload(owner, project, name, source.stat().st_size, source.replace)

    @staticmethod
    def _check_upload_space(db, owner, size):
        used = db.execute("SELECT coalesce(sum(CASE WHEN promo_media_ref='' THEN size ELSE 0 END),0),count(*) "
                          "FROM assets WHERE owner=? AND origin='upload'", (owner,)).fetchone()
        if used[1] >= 500:
            raise Error('本账号作品素材已达 500 份，请联系制作方整理。', 413)
        if used[0]+size > 1024**3:
            available = max(0, 1024**3-used[0]) / 1024**2
            raise Error(f'作品素材空间共 1 GB，当前可用 {available:.1f} MB。视频可选压缩后上传，或把原片存入有余量的门店素材库再选入作品。', 413)

    def check_project_upload(self, owner, project, size):
        with self.connect() as db:
            self.project(owner, project, db)
            self._check_upload_space(db, owner, size)

    def _save_upload(self, owner, project, name, size, install, origin='upload', from_library=False):
        if origin not in {'upload','result'}:raise Error('素材来源无效。')
        name = text(name, 160).replace('\\', '/').split('/')[-1]
        ext = Path(name).suffix.lower()
        if ext not in H3_PHOTO_EXTENSIONS | {'.mp4', '.mov', '.m4v', '.webm', '.mkv', '.wav', '.mp3', '.m4a', '.ogg'}:
            raise Error('请上传图片、视频或音频素材。')
        record = {'id': ident(), 'owner': owner, 'project': project, 'name': name, 'ext': ext,
                  'size': size, 'created': time.time(), 'origin':origin, 'from_library':int(from_library)}
        target = self.asset_path(record)
        try:
            with self.connect(True) as db:
                self.project(owner, project, db)
                self._check_upload_space(db, owner, size)
                target.parent.mkdir(parents=True, exist_ok=True)
                install(target)
                db.execute('INSERT INTO assets(id,owner,project,name,ext,size,created,origin,from_library) VALUES(:id,:owner,:project,:name,:ext,:size,:created,:origin,:from_library)', record)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return record['id']

    def use_promo_video(self, owner, project, media_id):
        import promo_library
        target = None
        try:
            with self.connect(True) as db:
                self.project(owner, project, db)
                entry = promo_library.get_entry(self, owner, media_id, db=db)
                source = promo_library._path(self, entry)
                if not source.is_file():
                    raise Error('门店素材文件缺失，请重新上传保存。', 404)
                cached = db.execute('SELECT a.* FROM promo_media_uses u JOIN assets a ON a.id=u.asset '
                                    'AND a.project=u.project AND a.owner=u.owner WHERE u.owner=? AND u.media_id=? AND u.project=?',
                                    (owner, media_id, project)).fetchone()
                if cached and cached['promo_media_ref']==media_id:
                    old = self.asset_path(cached)
                    if old.is_file() and old.samefile(source):
                        return cached['id']
                self._check_upload_space(db, owner, 0)
                aid = ident()
                target = self.asset_path({'owner':owner,'project':project,'id':aid,'ext':entry['ext']})
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(source, target)
                except OSError:
                    if target.exists() or not source.is_file():
                        raise
                    # asset_path() resolves this DB reference on filesystems without hard links.
                db.execute("INSERT INTO assets(id,owner,project,name,ext,size,created,origin,from_library,promo_media_ref) "
                           "VALUES(?,?,?,?,?,?,?,'upload',1,?)",
                           (aid, owner, project, entry['name']+entry['ext'], entry['ext'], entry['size'], time.time(), media_id))
                db.execute('INSERT OR REPLACE INTO promo_media_uses VALUES(?,?,?,?)',(owner, media_id, project, aid))
            return aid
        except BaseException:
            if target is not None:
                target.unlink(missing_ok=True)
            raise

    def register_result(self, job_id, source, name, extra=None):
        """Keep in-flight paid results even if the customer is disabled or upload quota full."""
        source=Path(source)
        ext=Path(name).suffix.lower()
        if ext not in {'.wav','.mp4','.jpg'} or not source.is_file():raise Error('成片文件无效。')
        with self.connect(True) as db:
            job=db.execute("SELECT * FROM jobs WHERE id=? AND status IN ('running','needs_review')",(job_id,)).fetchone()
            if not job:raise Error('任务已结案，不能重新写入结果。',409)
            if ext=='.jpg' and (job['kind']!='caption_render' or json.loads(job['payload']).get('studio_action')!='cover'):
                raise Error('仅封面任务可以返回图片。')
            metadata=self._result_extra(db,job,extra)
            record={'id':ident(),'owner':job['owner'],'project':job['project'],'name':name,'ext':ext,
                    'size':source.stat().st_size,'created':time.time(),'origin':'result'}
            target=self.asset_path(record);target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
            try:
                db.execute('INSERT INTO assets(id,owner,project,name,ext,size,created,origin) VALUES(:id,:owner,:project,:name,:ext,:size,:created,:origin)',record)
                db.execute("UPDATE jobs SET status='completed',accounting='estimated',progress=100,message='制作完成，请播放检查后下载。',result=?,updated=? WHERE id=?",
                           (dump({**metadata,'asset':record['id'],'url':'/api/customer/assets/'+record['id']}),time.time(),job_id))
                self.settle_wallet(db,job_id,'estimated')
            except BaseException:
                target.unlink(missing_ok=True);raise
        return record['id']

    def _result_extra(self,db,job,extra):
        if extra is None:return {}
        if not isinstance(extra,dict) or 'asset' in extra or 'url' in extra:
            raise Error('任务结果附加信息格式无效。')
        clean={k:v for k,v in extra.items() if k in {'duration','srt_text','source_hash','source','caption_job','voice_profile_id','preview_text','avatar_id','audio_job','speech_text','voice_id'}}
        if job['kind']=='narration' and 'speech_text' in clean:
            submitted=json.loads(job['payload'])
            clean['style']=submitted.get('style','natural')
            if submitted.get('performance_lines'):
                clean['performance_lines']=submitted['performance_lines']
                durations=extra.get('line_seconds',[])
                if len(durations)!=len(submitted['performance_lines']) or any(type(x) not in (int,float) or not 0<x<=180 for x in durations):
                    raise Error('旁白逐句时长不完整。')
                clean['line_seconds']=durations
        if 'duration' in clean:
            duration=clean['duration']
            if type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=7200:
                raise Error('结果时长无效。')
        if 'srt_text' in clean and (not isinstance(clean['srt_text'],str) or len(clean['srt_text'])>500000):
            raise Error('字幕结果无效或过长。')
        if 'source_hash' in clean and (not isinstance(clean['source_hash'],str) or not re.fullmatch(r'[a-f0-9]{64}',clean['source_hash'])):
            raise Error('字幕源文件摘要无效。')
        if 'source' in clean and not db.execute('SELECT 1 FROM assets WHERE id=? AND owner=? AND project=?',
                                               (clean['source'],job['owner'],job['project'])).fetchone():
            raise Error('字幕源文件不属于当前作品。')
        if 'caption_job' in clean and not db.execute("SELECT 1 FROM jobs WHERE id=? AND owner=? AND project=? AND kind='captions'",
                                                    (clean['caption_job'],job['owner'],job['project'])).fetchone():
            raise Error('字幕识别任务不属于当前作品。')
        import avatar_library
        # Use only customer-scoped labels for the shared preview and the saved
        # WAV. A provider's private clone ID never becomes a download name.
        if job['kind']=='cloud_narration' and 'voice_id' in clean:
            import customer_services
            voices=customer_services._read_settings(db)['tts_voices']
            name=next((v['name'] for v in voices if v['id']==clean['voice_id']),None)
            if name:
                clean['voice_name']=name
        for field,kind in {'voice_profile_id':'voice_clone','avatar_id':'avatar'}.items():
            if field in clean:
                entry=avatar_library.get_entry(self,job['owner'],clean[field],True,db,True,job['id'])
                if entry['kind']!=kind:raise Error('任务结果素材库引用类型无效。')
                if kind=='voice_clone' and entry.get('name'):
                    clean['voice_name']=entry['name']
                if job['kind']=='voice_clone' and entry.get('source_job')!=job['id']:raise Error('音色结果不属于当前克隆任务。')
        if 'audio_job' in clean and not db.execute("SELECT 1 FROM jobs WHERE id=? AND owner=? AND project=? AND kind IN ('narration','cloud_narration') AND status='completed'",(clean['audio_job'],job['owner'],job['project'])).fetchone():
            raise Error('旁白任务不属于当前作品或尚未完成。')
        for field,limit in {'preview_text':500,'speech_text':500,'voice_id':150}.items():
            if field in clean and (not isinstance(clean[field],str) or len(clean[field])>limit):raise Error('任务声音信息格式无效。')
        try:encoded=dump(clean)
        except (ValueError,TypeError):raise Error('任务结果包含无效附加信息。') from None
        if len(encoded.encode('utf-8'))>1024*1024:raise Error('任务结果附加信息超过1MB。')
        return clean

    def complete_data(self, job_id, result, message='处理完成，请核对内容。'):
        """Commit a worker-owned JSON result and points settlement atomically."""
        if not isinstance(result,dict):raise Error('任务结果格式无效。')
        try:encoded=dump(result)
        except (ValueError,TypeError):raise Error('任务结果包含无效内容。') from None
        if len(encoded.encode('utf-8'))>2*1024*1024:raise Error('任务结果超过2MB。')
        message=text(message,300)
        with self.connect(True) as db:
            row=db.execute("SELECT id FROM jobs WHERE id=? AND status IN ('running','needs_review')",(job_id,)).fetchone()
            if not row:raise Error('任务已结案，不能重新写入结果。',409)
            db.execute("UPDATE jobs SET status='completed',accounting='estimated',progress=100,message=?,result=?,updated=? WHERE id=?",
                       (message,encoded,time.time(),job_id))
            self.settle_wallet(db,job_id,'estimated')

    def clean_payload(self, owner, kind, p, db, *, ffprobe=None):
        if kind == 'avatar_lipsync':
            raise Error('数字人换词已移至独立工作台。', 410)
        if kind == 'assistant_chat':
            raise Error('AI 对话功能已移除。', 410)
        if kind in {'script','captions','caption_render','cloud_narration','voice_clone'}:
            import customer_media
            return customer_media.clean_payload(self,owner,kind,p,db)
        if not isinstance(p, dict):
            raise Error('制作参数无效。')
        project = p.get('project')
        self.project(owner, project, db)
        if kind == 'h3' and ('retake_source' in p or 'retake_part' in p):
            if set(p) != {'project', 'retake_source', 'retake_part'}:
                raise Error('单镜重做只可选择本作品原片和镜号。', 422)
            import customer_studio_retake
            return customer_studio_retake.prepare(self, owner, p, db)[0]
        clean = {'project': project}
        def media(field, extensions):
            row = self.asset(owner, p.get(field), project, db)
            if row['ext'] not in extensions or not self.asset_path(row).is_file():
                raise Error('素材类型不正确或文件已丢失。')
            return row['id']
        audio = {'.mp3', '.wav', '.m4a', '.ogg', '.mp4', '.mov', '.webm'}
        video = {'.mp4', '.mov', '.m4v', '.webm', '.mkv'}
        if kind == 'h3' and 'reference_scene' in p:
            if p.get('reference_authorized') is not True:
                raise Error('请先确认有权使用照片、参考视频、声音与音乐。')
            import reference_lipsync as sync
            from photo_motion import validate_h3_photo
            clean.update(reference_scene=reference_scene(p['reference_scene']), reference_authorized=True,
                         photo=media('photo', H3_PHOTO_EXTENSIONS), voice=media('voice', video),
                         resolution='2K', ratio='9:16')
            still = self.asset_path(self.asset(owner, clean['photo'], project, db))
            source = self.asset_path(self.asset(owner, clean['voice'], project, db))
            try:
                validate_h3_photo(still)
                plan = sync.probe(source, ffprobe or shutil.which('ffprobe'))
            except ValueError as exc:
                raise Error(str(exc), 422) from None
            except OSError:
                raise Error('无法读取照片或参考视频，请检查文件后重试。', 422) from None
            clean.update(seconds=integer(plan['seconds'], 4, 60), reference_count=integer(plan['count'], 1, 4))
            return clean
        if kind == 'h3':
            if 'photo_ids' in p:
                clean['photo_ids'] = self.h3_photo_ids(owner, project, p, db)
                clean['photo'] = clean['photo_ids'][0]
            else:
                clean['photo'] = media('photo', H3_PHOTO_EXTENSIONS)
            if p.get('face_reference'):
                clean['face_reference'] = self.h3_face_reference(owner, project, p['face_reference'], db)
            clean.update(text=text(p.get('text')), seconds=integer(p.get('seconds'), 4, 60),
                         voice=media('voice', audio))
            actor = p.get('actor_motion', 'walk' if 'photo_ids' in clean else 'present')
            if actor not in ('auto', 'present', 'walk'):
                raise Error('请选择按照片安排、原地讲述或边走边说。')
            if 'actor_motion' in p or 'photo_ids' in clean:
                clean['actor_motion'] = actor
            motion = p.get('background_motion', 'still')
            if motion not in ('auto', 'subtle', 'still'):
                raise Error('请选择自动识别、户外微动或稳定背景。')
            if motion != 'still':
                clean['background_motion'] = motion
                notes = p.get('motion_notes', '')
                if not isinstance(notes, str) or len(notes.strip()) > 200:
                    raise Error('环境动作说明请控制在 200 字以内。')
                if notes.strip():
                    clean['motion_notes'] = notes.strip()
            if 'performance' in p:
                if p['performance'] not in H3_PERFORMANCES:
                    raise Error('请选择照片口播的说话方式。')
                clean['performance'] = p['performance']
            clean['resolution'] = p.get('resolution', '768P')
            if clean['resolution'] not in ('768P', '1080P', '2K'):
                raise Error('画质无效。')
            fast_confirmed = p.get('fast_speech_confirmed') is True
            if fast_confirmed:
                clean['fast_speech_confirmed'] = True
            if clean['resolution'] == '1080P':
                if 'photo_ids' in clean or 'segments' in p or clean['seconds'] > 30:
                    raise Error('1080P 请选择一张照片，单镜时长为 4～30 秒。多张照片可选 2K 分镜。')
            elif clean['resolution'] == '2K' and 'photo_ids' not in clean and (clean['seconds'] > 15 or 'segments' in p):
                raise Error('2K 每张照片最多 15 秒。请添加分镜照片，或改选 1080P 单张长镜头。')
            elif clean['seconds'] > 15 or 'photo_ids' in clean:
                import series
                parts = p.get('segments')
                if not isinstance(parts, list):
                    raise Error('请先按台词和整条视频时长确认分段。')
                try:
                    photo_count = len(clean['photo_ids']) if 'photo_ids' in clean else None
                    parts = series.validate_segments(dump(parts), lambda _: False, photo_count=photo_count,
                                                     allow_fast_speech=fast_confirmed)
                except (TypeError, ValueError) as exc:
                    raise Error(str(exc)) from None
                if sum(part['duration'] for part in parts) != clean['seconds']:
                    raise Error('分段时长须和整条视频时长一致。')
                if ''.join(''.join(part['text'].split()) for part in parts) != ''.join(clean['text'].split()):
                    raise Error('分段内容须和原台词一致，请重新确认。')
                clean['segments'] = parts
                if not photo_count:
                    clean['use_continuation_frame'] = True
            if not fast_confirmed and len(''.join(clean['text'].split())) > clean['seconds'] * 5:
                raise Error('口播速度偏快，请确认仍按当前时长制作，或调整时长后再试。')
        elif kind == 'narration':
            import natural_voice
            voice={k:p[k] for k in ('text','speaker','style','performance_lines') if k in p}
            try:clean.update(natural_voice.validate(voice))
            except ValueError as exc:raise Error(str(exc)) from None
        elif kind == 'promo':
            import promo_library
            clean.update(promo_library.clean_draft(self,owner,p,db))
            clean.update(promo_library.clean_presentation(self,owner,project,p,db))
            clips = p.get('clips')
            if not isinstance(clips, list) or not clips:
                raise Error('请选择视频镜头。')
            clean['clips'] = []
            for clip in clips:
                if not isinstance(clip, dict):
                    raise Error('镜头设置无效。')
                row = self.asset(owner, clip.get('asset'), project, db)
                try:
                    start, seconds = float(clip.get('start', 0)), float(clip.get('seconds'))
                except (TypeError, ValueError):
                    raise Error('镜头起点和时长须为数字。') from None
                if row['ext'] not in video or not math.isfinite(start) or not 0 <= start <= 3600 or not .5 <= seconds <= 30:
                    raise Error('镜头时长须为0.5～30秒，起点须为0～3600秒。')
                caption = clip.get('caption', '')
                if not isinstance(caption, str) or len(caption)>80 or '\n' in caption or '\r' in caption:
                    raise Error('单镜字幕限80字且不能换行。')
                details = promo_library.clip_text(clip)
                if not clean['clips']:
                    details.pop('transition', None)
                clean['clips'].append({'asset': row['id'], 'start': start, 'seconds': seconds, 'caption': caption,**details})
            if not 4 <= sum(c['seconds'] for c in clean['clips']) <= 180:
                raise Error('宣传片总时长须为4～180秒。')
            if p.get('music_only') is True:
                if p.get('voice') or not (p.get('music') or p.get('music_preset') or p.get('music_plan')):
                    raise Error('纯配乐宣传片请选择背景音乐，并取消旁白。')
                clean['music_only'] = True
                if 'immersive_scenes' in p:
                    import promo_atmosphere
                    try:
                        clean['immersive_scenes'] = promo_atmosphere.checked_scenes(p['immersive_scenes'], len(clips))
                    except ValueError as exc:
                        raise Error(str(exc)) from None
            else:
                clean['voice'] = media('voice', audio)
            import customer_score
            customer_score.apply(p,clean)
        else:
            raise Error('制作类型无效。')
        if kind != 'narration':
            clean['ratio'] = p.get('ratio', '9:16')
            if (clean['ratio'] not in ('9:16','16:9','1:1') and not (kind=='promo' and clean['ratio']=='source')
                    and not (kind=='h3' and clean['ratio']=='adaptive')):
                raise Error('画幅无效。')
        return clean

    def require_visual_script(self,owner,project,db):
        draft=json.loads(self.project(owner,project,db)['draft'])
        if draft.get('script_source')=='manual' and draft.get('kind')!='h3':
            raise Error('作品已选用自己的台词；如需分析实拍，请先切换到“根据画面写台词”。',409)

    @staticmethod
    def _public_kind(db, kind, payload):
        import customer_services
        if kind not in ('promo','h3','script','cloud_narration','captions','caption_render','voice_clone'):
            raise Error('此服务仅限本机使用。',403)
        if kind=='script' or (kind=='h3' and h3_needs_vision(payload)):
            if customer_services._read_settings(db)['writer_mode']!='dashscope':
                raise Error('请联系管理员开通云端文案与画面分析。',403)

    def quote(self, owner, kind, payload, *, ffprobe=None, public=False):
        with self.connect(True) as db:
            if kind=='script' and isinstance(payload,dict) and 'studio_action' not in payload:
                self.require_visual_script(owner,payload.get('project'),db)
                if 'script_source' in payload and payload['script_source']!='visual':
                    raise Error('请先选择根据画面写台词。')
            clean = self.clean_payload(owner, kind, payload, db, ffprobe=ffprobe)
            if public:self._public_kind(db,kind,clean)
            from customer_project_assets import require_available
            require_available(db,owner,clean['project'],clean)
            amount = 0
            note='本机处理，无云模型调用费；成功或待核对任务占用一次额度。'
            if kind == 'assistant_chat':
                import assistant_chat
                metadata=assistant_chat.quote_metadata(self,clean)
                amount=integer(metadata.get('amount_fen',0),0,10000000)
                note=text(metadata.get('note','每轮按写作服务报价。'),500)
            if kind in {'script','captions','caption_render','cloud_narration','voice_clone'}:
                import customer_media
                metadata=customer_media.quote_metadata(self,kind,clean)
                amount=integer(metadata.get('amount_fen',0),0,10000000)
                note=text(metadata.get('note','按已配置的制作服务执行。'),500)
            if kind == 'h3':
                settings = self._h3_settings(db)
                if clean['resolution'] == '1080P' and settings['provider'] != 'metaso':
                    raise Error('1080P 单照片长镜头需要制作方开通秘塔 H3。', 409)
                tariff = h3_tariff(clean['resolution'], clean['seconds'])
                rate = settings.get('rate_' + tariff)
                if not settings.get('key') or rate is None:
                    raise Error('制作方尚未配置H3密钥和预算单价，本次未提交生成。', 409)
                durations = [part['duration'] for part in clean.get('segments', [])] or [clean['seconds']]
                amount = sum(rate * duration for duration in durations)
                clean['provider'] = settings['provider']
                clean['h3_config_stamp'] = h3_config_stamp(settings, clean['resolution'], clean['seconds'])
                note=f'{clean["resolution"]} · {len(durations)} 镜，整条 {clean["seconds"]} 秒。'
                if 'retake_part' in clean:
                    note = f'仅重做第 {clean["retake_part"]} 镜 · {clean["resolution"]} · {clean["seconds"]} 秒。其余镜头复用，保留原版。'
                if 'reference_scene' in clean:
                    note = (f'参考视频对口型 · 2K 竖屏 · 共 {clean["reference_count"]} 镜，按 {clean["seconds"]} 秒计费。'
                            '照片、分段声音和对白时间将交给视频生成服务。成片保留参考片的原声和配乐。')
                if clean.get('fast_speech_confirmed'):
                    note += '已确认语速偏快，保留原稿和当前时长。'
                if len(durations) > 1:
                    note += '各镜按 ' + '＋'.join(map(str, durations)) + ' 秒分别计费。'
                elif clean['resolution'] == '1080P':
                    note += '按 16～30 秒档计整镜。' if clean['seconds'] > 15 else '按 15 秒以内档计整镜。'
                if h3_needs_vision(clean):
                    import customer_services
                    vision = customer_services.quote_metadata(self, 'script', clean)
                    images = len(clean.get('photo_ids', [clean['photo']]))
                    amount += vision['amount_fen'] * images
                    if clean.get('actor_motion') == 'walk':
                        note += f'逐张检查行走空间，每张识别一次，共 {images} 张；确认各镜适合走动后才提交视频。'
                    elif clean.get('actor_motion') == 'auto':
                        note += f'每张照片识别一次，共 {images} 张。看不清通路时按原地讲述生成。'
                    elif images > 1:
                        note += f'按顺序用 {images} 张照片分镜，各识别一次。'
                    else:
                        note += '照片将交给制作方配置的视觉服务识别一次，整条视频共用动作提示。'
                if clean.get('photo_ids'):
                    note += '换照片处使用短叠化，保留完整人声。'
            wallet_quote=self.quote_wallet(db,owner,kind,clean,amount)
            encoded = dump(clean)
            qid, expires = ident(), time.time()+300
            db.execute('INSERT INTO quotes(id,owner,project,kind,payload,fingerprint,amount,expires,billing_mode,points,pricing_revision) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (qid, owner, clean['project'], kind, encoded, digest(kind+encoded), amount, expires,
                        wallet_quote['billing_mode'],wallet_quote['points'],wallet_quote['pricing_revision']))
        if wallet_quote['billing_mode']=='points':
            wallet_note='按本次报价冻结积分，完成后消费；确认失败或排队取消返还。云端状态不明时保留冻结等待核对。'
            note=note+wallet_note if kind in ('voice_clone','cloud_narration','h3') or (kind=='script' and clean.get('studio_action')) else wallet_note
        return {'id': qid, 'amount_fen': amount, 'expires': expires,'note':note,**wallet_quote}

    def submission_receipt(self, owner, quote_id, retire=False):
        """Only an explicit retirement can close a quote. Neither operation starts a job."""
        if not isinstance(quote_id, str) or not re.fullmatch(r'[0-9a-f]{32}', quote_id):
            raise Error('找不到这份报价。', 404)
        with self.connect(write=retire) as db:
            if not retire:
                db.execute('BEGIN')
            self.account(owner, db)
            quote = db.execute('SELECT project,kind,expires FROM quotes WHERE owner=? AND id=?',
                               (owner, quote_id)).fetchone()
            if quote is None:
                raise Error('找不到这份报价。', 404)
            received = db.execute('SELECT j.id,j.status FROM requests r JOIN jobs j ON j.id=r.job AND j.owner=r.owner '
                                  'WHERE r.owner=? AND r.quote_id=? LIMIT 1', (owner, quote_id)).fetchone()
            result = {'project': quote['project'], 'kind': quote['kind']}
            if received:
                return {**result, 'state': 'received', 'job_id': received['id'], 'job_status': received['status']}
            if retire:
                # Serialize with submit() so a delayed POST cannot use a retired quote.
                db.execute('UPDATE quotes SET expires=0 WHERE owner=? AND id=?', (owner, quote_id))
                return {**result, 'state': 'retired'}
            return {**result, 'state': 'pending' if quote['expires'] >= time.time() else 'expired'}

    def submit(self, owner, quote_id, key, *, public=False):
        if not isinstance(key, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{16,100}', key):
            raise Error('缺少有效的请求编号，请重新估算。')
        with self.connect(True) as db:
            account = self.account(owner, db)
            old = db.execute('SELECT * FROM requests WHERE owner=? AND key=?', (owner,key)).fetchone()
            if old:
                if old['quote_id'] != quote_id:
                    raise Error('同一请求编号不能用于不同制作内容。', 409)
                return dict(db.execute('SELECT * FROM jobs WHERE id=?', (old['job'],)).fetchone()), False
            # A quote can be consumed once even when the client lost its request key.
            previous=db.execute('SELECT job FROM requests WHERE owner=? AND quote_id=? LIMIT 1',(owner,quote_id)).fetchone()
            if previous:
                db.execute('INSERT INTO requests VALUES(?,?,?,?)',(owner,key,quote_id,previous['job']))
                return dict(db.execute('SELECT * FROM jobs WHERE id=?',(previous['job'],)).fetchone()),False
            quote = db.execute('SELECT * FROM quotes WHERE id=? AND owner=?', (quote_id,owner)).fetchone()
            if not quote or quote['expires'] < time.time():
                raise Error('预算已过期，请重新估算。', 409)
            if public:self._public_kind(db,quote['kind'],json.loads(quote['payload']))
            if quote['billing_mode']!=account['billing_mode']:
                raise Error('账号计费方式已更新，请重新估算。',409)
            if quote['kind']=='script':
                quoted = json.loads(quote['payload'])
                if 'studio_action' in quoted:
                    self.clean_payload(owner,'script',quoted,db)
                else:
                    self.require_visual_script(owner,quote['project'],db)
            if quote['kind']=='promo':
                # A song can be withdrawn after pricing but before confirmation.
                quoted = json.loads(quote['payload'])
                if quoted.get('music_plan') or quoted.get('music_preset'):
                    self.clean_payload(owner,'promo',quoted,db)
            if quote['kind'] == 'h3':
                quoted = json.loads(quote['payload'])
                check_h3_quote(self._h3_settings(db), quoted)
                if 'retake_source' in quoted:
                    import customer_studio_retake
                    customer_studio_retake.verify(self, owner, quoted, db)
                if h3_needs_vision(quoted):
                    import customer_services
                    if quoted.get('service_fingerprint') != customer_services.fingerprint(customer_services._read_settings(db), 'script'):
                        raise Error('照片识别服务或预算已更新，请重新估算。', 409)
            # New quote/click while the same input is still active cannot create another charge.
            existing = db.execute("SELECT * FROM jobs WHERE owner=? AND fingerprint=? AND status IN ('queued','running','needs_review') ORDER BY created DESC LIMIT 1",
                                  (owner, quote['fingerprint'])).fetchone()
            if existing:
                db.execute('INSERT INTO requests VALUES(?,?,?,?)', (owner,key,quote_id,existing['id']))
                return dict(existing), False
            if quote['kind'] in ('voice_clone','cloud_narration'):
                import customer_services
                current=customer_services.fingerprint(customer_services._read_settings(db), quote['kind'])
                if current!=json.loads(quote['payload']).get('service_fingerprint'):
                    raise Error('制作方已更新语音服务，请重新估算后提交。',409)
            used = db.execute("SELECT coalesce(sum(CASE WHEN accounting IN ('held','estimated') AND billing_mode='budget' THEN amount ELSE 0 END),0),coalesce(sum(CASE WHEN accounting IN ('held','estimated') THEN 1 ELSE 0 END),0) FROM jobs WHERE owner=?", (owner,)).fetchone()
            if account['billing_mode']=='budget' and used[0]+quote['amount'] > account['budget']:
                raise Error('剩余额度不足，请联系制作方调整额度。', 409)
            if used[1] >= account['task_limit']:
                raise Error('任务次数已用完，请联系制作方。', 409)
            if db.execute("SELECT count(*) FROM jobs WHERE owner=? AND status IN ('queued','running')", (owner,)).fetchone()[0] >= 3:
                raise Error('已有3个任务在处理，请完成后再提交。', 429)
            if db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0] >= 20:
                raise Error('制作队列已满，请稍后再试。', 429)
            if quote['kind']=='assistant_chat':
                import assistant_chat
                raise Error('AI 对话功能已移除。', 410)
            jid, now = ident(), time.time()
            db.execute('INSERT INTO jobs(id,owner,project,kind,payload,fingerprint,quote_id,status,amount,accounting,progress,message,created,updated,billing_mode,points) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (jid,owner,quote['project'],quote['kind'],quote['payload'],quote['fingerprint'],quote_id,'queued',quote['amount'],'held',0,'已排队，等待制作。',now,now,quote['billing_mode'],quote['points']))
            self.reserve_wallet(db,jid)
            db.execute('INSERT INTO requests VALUES(?,?,?,?)', (owner,key,quote_id,jid))
            if quote['kind']=='assistant_chat':
                assistant_chat.record_submission(db,owner,json.loads(quote['payload']),key,quote_id,jid)
            self.audit(db,'submit',jid)
            return dict(db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()), True

    def public_job(self, row):
        result = json.loads(row['result'])
        if row['kind']=='h3' and 'reference_scene' in json.loads(row['payload']):
            result['reference_sync'] = True
        if row['kind']=='script' and row['status']=='completed':
            original=json.loads(row['payload'])
            clips=original.get('clips')
            if isinstance(result,dict) and isinstance(clips,list) and clips and all(
                    isinstance(clip,dict) and {'asset','start','seconds'} <= clip.keys() for clip in clips):
                # The customer only sees the merchant facts and cuts used to write this script.
                # Internal service routing and billing fields stay in the job record.
                result['input_plan']={
                    'clips':[{key:clip[key] for key in ('asset','start','seconds','category') if key in clip}
                             for clip in clips],
                    **{key: original[key] for key in ('merchant','facts','strategy','scope','target_seconds','creative_template','creative_roles')
                       if key in original}}
        return {k: row[k] for k in ('id','project','kind','status','amount','accounting','progress','message','created','updated','billing_mode','points')} | {'result': result}

    def snapshot(self, owner):
        with self.connect() as db:
            account = self.account(owner, db)
            jobs = db.execute('SELECT * FROM jobs WHERE owner=? ORDER BY created DESC,id DESC LIMIT 100',(owner,)).fetchall()
            totals=db.execute("SELECT coalesce(sum(CASE WHEN accounting='held' AND billing_mode='budget' THEN amount ELSE 0 END),0),"
                              "coalesce(sum(CASE WHEN accounting='estimated' AND billing_mode='budget' THEN amount ELSE 0 END),0),"
                              "coalesce(sum(CASE WHEN accounting IN ('held','estimated') THEN 1 ELSE 0 END),0),count(*) FROM jobs WHERE owner=?",(owner,)).fetchone()
            wallet=self._wallet_summary(db,owner,account)
            projects = [dict(row) for row in db.execute('SELECT id,name,created,draft,draft_revision FROM projects WHERE owner=? ORDER BY created DESC',(owner,))]
            for project in projects:project['draft']=json.loads(project['draft'])
            assets = [dict(row) for row in db.execute(
                'SELECT a.id,a.project,a.name,a.ext,a.size,a.origin,a.removed,'
                '(a.from_library OR EXISTS(SELECT 1 FROM promo_media_uses u WHERE u.owner=a.owner AND u.project=a.project AND u.asset=a.id)) AS library_copy '
                'FROM assets a WHERE a.owner=?',(owner,))]
        held,used=totals[0],totals[1]
        return {'account_id': owner, 'name': account['name'], 'budget_fen': account['budget'], 'held_fen': held, 'estimated_used_fen': used,
                'available_fen': max(0,account['budget']-used-held),'task_limit':account['task_limit'],'task_count':totals[2],
                'wallet':wallet,'job_total':totals[3],
                'projects': projects, 'assets': assets, 'jobs':[self.public_job(j) for j in jobs]}

    def resolve(self, job_id, consume, note):
        note = text(note,300)
        if type(consume) is not bool:
            raise Error('请选择核对后的额度处理方式。')
        with execution_lock(self,job_id) as available:
            if not available:raise Error('制作进程仍在运行，暂不能结案或释放预占额度。',409)
            self._resolve_unlocked(job_id,consume,note)

    def _resolve_unlocked(self, job_id, consume, note):
        with self.connect(True) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=? AND status='needs_review'",(job_id,)).fetchone()
            if not row or time.time()-row['updated'] < 120:
                raise Error('任务仍可能在处理；请等待至少2分钟，并先核对供应商订单。',409)
            db.execute("UPDATE jobs SET status='closed',accounting=?,message=?,updated=? WHERE id=?",
                       ('estimated' if consume else 'released','制作方已核对并结案；需重新制作请创建新任务。',time.time(),job_id))
            self.settle_wallet(db,job_id,'estimated' if consume else 'released')
            self.audit(db,'resolve',job_id,note)

    def cancel(self, owner, jid):
        with self.connect(True) as db:
            self.account(owner,db)
            if not db.execute("UPDATE jobs SET status='canceled',accounting='released',message='已取消排队，预占额度已释放。',updated=? WHERE id=? AND owner=? AND status='queued'",(time.time(),jid,owner)).rowcount:
                raise Error('任务已开始或不存在，不能取消上游生成。',409)
            self.settle_wallet(db,jid,'released')
