"""Append-only integer-point ledger, separate from supplier budget estimates.

Manual credits are recorded as such; no payment-provider callback is exposed here.
All mutations share the Store's BEGIN IMMEDIATE transaction with their jobs.
"""
import json
import time
from decimal import Decimal, InvalidOperation


WALLET_SCHEMA = '''
CREATE TABLE IF NOT EXISTS wallet_orders(
 id TEXT PRIMARY KEY,owner TEXT NOT NULL,reference TEXT NOT NULL UNIQUE,
 source TEXT NOT NULL,points INTEGER NOT NULL,paid_fen INTEGER NOT NULL,
 note TEXT NOT NULL,status TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS wallet_ledger(
 id INTEGER PRIMARY KEY AUTOINCREMENT,owner TEXT NOT NULL,event_key TEXT NOT NULL UNIQUE,
 event TEXT NOT NULL,available_delta INTEGER NOT NULL,held_delta INTEGER NOT NULL,
 spent_delta INTEGER NOT NULL,reference TEXT NOT NULL DEFAULT '',job_id TEXT NOT NULL DEFAULT '',
 note TEXT NOT NULL DEFAULT '',created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS wallet_ledger_owner ON wallet_ledger(owner,id);
CREATE TABLE IF NOT EXISTS wallet_pricing(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL,revision INTEGER NOT NULL);
'''

POINT_VALUE_FEN = 100

RATE_UNITS = {
    'narration':'每次','promo':'每次','h3_768_per_second':'每秒','h3_2k_per_second':'每秒',
    'h3_1080_per_second':'每秒（4～15秒整镜）','h3_1080_long_per_second':'每秒（16～30秒整镜）',
    'script':'每次','captions':'每次','caption_render':'每次','cloud_narration':'每次',
    'voice_clone':'每次',
}


def error(message,status=400):
    from customer_store import Error
    return Error(message,status)


def integer(value,minimum=0,maximum=1000000000):
    if type(value) is not int or not minimum<=value<=maximum:
        raise error(f'积分须为{minimum}～{maximum}之间的整数。')
    return value


def recharge_points(amount_fen):
    """Convert a whole-yuan receipt into integer points."""
    points, remainder = divmod(integer(amount_fen, 1, 10_000_000), POINT_VALUE_FEN)
    if remainder:
        raise error('按 1 元兑 1 积分入账，请填写整数元金额。')
    return points


def required_text(value,limit):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(ord(c)<32 for c in value):
        raise error('请填写有效的单号和备注，不要包含换行或控制字符。')
    return value.strip()


def receipt_fen(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or not 0 <= amount <= 100000 or amount != amount.quantize(Decimal('0.01')):
            raise ValueError()
        return int(amount * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise error('实收金额须在 0 至 100000 元之间，并精确到分。') from None


class WalletMixin:
    def _wallet_account(self,db,owner,include_inactive=False):
        if not include_inactive:
            return self.account(owner,db)
        row=db.execute('SELECT * FROM accounts WHERE id=?',(owner,)).fetchone()
        if not row:raise error('账号不存在。',404)
        return row

    def _wallet_summary(self,db,owner,account=None):
        account=account or self._wallet_account(db,owner)
        row=db.execute("SELECT coalesce(sum(available_delta),0),coalesce(sum(held_delta),0),"
                       "coalesce(sum(spent_delta),0),coalesce(sum(CASE WHEN event='credit' THEN available_delta ELSE 0 END),0) "
                       'FROM wallet_ledger WHERE owner=?',(owner,)).fetchone()
        return {'enabled':account['billing_mode']=='points','mode':account['billing_mode'],
                'available_points':row[0],'held_points':row[1],'spent_points':row[2],
                'credited_points':row[3],'payment_enabled':False}

    def wallet(self,owner,include_inactive=False):
        with self.connect() as db:
            account=self._wallet_account(db,owner,include_inactive)
            return self._wallet_summary(db,owner,account)

    def configure_wallet(self,owner,enabled):
        if type(enabled) is not bool:raise error('请选择是否启用积分钱包。')
        mode='points' if enabled else 'budget'
        with self.connect(True) as db:
            account=self.account(owner,db)
            if account['billing_mode']!=mode:
                if db.execute("SELECT 1 FROM jobs WHERE owner=? AND accounting='held' LIMIT 1",(owner,)).fetchone():
                    raise error('还有排队、执行或待核对任务，请先处理完成后再切换计费方式。',409)
                db.execute('UPDATE accounts SET billing_mode=? WHERE id=?',(mode,owner))
                self.audit(db,'wallet_mode',owner,mode+'；未将预算转换为积分')
            account=db.execute('SELECT * FROM accounts WHERE id=?',(owner,)).fetchone()
            return self._wallet_summary(db,owner,account)

    def _wallet_pricing(self,db):
        row=db.execute('SELECT body,revision FROM wallet_pricing WHERE id=1').fetchone()
        rates=dict.fromkeys(RATE_UNITS)
        body = json.loads(row['body']) if row else {}
        rates.update({k:v for k,v in body.items() if k in rates})
        return {'rates':rates,'mode':body.get('mode','manual'),'revision':row['revision'] if row else 0,'units':dict(RATE_UNITS),
                'point_value_fen':POINT_VALUE_FEN,
                'payment_enabled':False}

    def wallet_pricing(self):
        with self.connect() as db:return self._wallet_pricing(db)

    def save_wallet_pricing(self,rates,mode=None):
        if not isinstance(rates,dict) or set(rates)-set(RATE_UNITS):
            raise error('积分价格项目无效。')
        if mode is not None and mode not in ('manual','supplier_fen'):
            raise error('请选择有效的客户任务计价方式。')
        # Missing keys retain their old value; null explicitly disables a kind.
        cleaned={k:None if v is None else integer(v,0,1000000) for k,v in rates.items()}
        with self.connect(True) as db:
            current=self._wallet_pricing(db)
            new_mode = current['mode'] if mode is None else mode
            updated_rates = {**current['rates'], **cleaned}
            if updated_rates == current['rates'] and new_mode == current['mode']:
                return current
            db.execute('INSERT OR REPLACE INTO wallet_pricing VALUES(1,?,?)',
                       (json.dumps({**updated_rates,'mode':new_mode},sort_keys=True),current['revision']+1))
            self.audit(db,'wallet_pricing','global',new_mode)
            return self._wallet_pricing(db)

    def credit_points(self,owner,points,reference,note,source='gift',paid_yuan='0'):
        from customer_store import ident
        reference=required_text(reference,100)
        if len(reference)<6:raise error('入账单号至少6个字符。')
        note=required_text(note,300)
        if source not in {'gift','manual_payment'}:raise error('请选择赠送或已人工核对收款。')
        if source=='gift' or points is not None:
            points=integer(points,1)
        paid_fen=receipt_fen(paid_yuan)
        if (source=='gift' and paid_fen!=0) or (source=='manual_payment' and paid_fen<=0):
            raise error('赠送不填写实收金额；人工收款须填写已核实的正数金额。')
        with self.connect(True) as db:
            account=self.account(owner,db)
            old=db.execute('SELECT * FROM wallet_orders WHERE reference=?',(reference,)).fetchone()
            if old:
                expected = {'owner':owner, 'source':source, 'paid_fen':paid_fen, 'note':note}
                if points is not None:
                    expected['points'] = points
                if any(old[k]!=v for k,v in expected.items()):
                    raise error('该入账单号已使用且内容不同，已阻止重复入账。',409)
                return {'order':dict(old),'reused':True,'wallet':self._wallet_summary(db,owner,account)}
            if account['billing_mode']!='points':raise error('请先明确启用该客户的积分钱包。',409)
            if source == 'manual_payment':
                converted = recharge_points(paid_fen)
                if points is not None and points != converted:
                    raise error('按 1 元 = 1 积分换算，积分须与核实的实收金额一致。')
                points = converted
            summary=self._wallet_summary(db,owner,account)
            if summary['credited_points']+points>1000000000000:
                raise error('累计积分超过当前账本支持范围。',409)
            order={'id':ident(),'owner':owner,'reference':reference,'source':source,'points':points,
                   'paid_fen':paid_fen,'note':note,'status':'gifted' if source=='gift' else 'confirmed_manually',
                   'created':time.time()}
            db.execute('INSERT INTO wallet_orders VALUES(:id,:owner,:reference,:source,:points,:paid_fen,:note,:status,:created)',order)
            db.execute('INSERT INTO wallet_ledger(owner,event_key,event,available_delta,held_delta,spent_delta,reference,note,created) VALUES(?,?,?,?,?,?,?,?,?)',
                       (owner,'credit:'+order['id'],'credit',points,0,0,reference,note,order['created']))
            self.audit(db,'wallet_credit',owner,source+' '+reference)
            return {'order':order,'reused':False,'wallet':self._wallet_summary(db,owner,account)}

    def quote_wallet(self,db,owner,kind,payload,amount_fen):
        account=self.account(owner,db)
        if account['billing_mode']!='points':return {'billing_mode':'budget','points':0,'pricing_revision':0}
        pricing=self._wallet_pricing(db)
        if pricing['mode'] == 'supplier_fen':
            cloud = kind in ('h3','cloud_narration','voice_clone')
            if kind in ('assistant_chat','script'):
                import customer_services
                config = customer_services._read_settings(db)
                route = customer_services.chat_service(config)['mode'] if kind == 'assistant_chat' else config['writer_mode']
                cloud = route != 'local_codex'
            if cloud:
                points = (integer(amount_fen) + POINT_VALUE_FEN - 1) // POINT_VALUE_FEN
                return {'billing_mode':'points','points':points,'pricing_revision':pricing['revision']}
        rate_key=kind
        if kind=='h3':
            from customer_store import h3_tariff
            rate_key='h3_' + h3_tariff(payload['resolution'],payload['seconds']) + '_per_second'
        if kind=='assistant_chat':rate_key='script'
        rate=pricing['rates'].get(rate_key)
        if rate is None:raise error('制作方尚未配置该功能的积分价格，请联系制作方；未提交任务。',409)
        units=payload['seconds'] if kind=='h3' else 1
        points=integer(rate*units)
        return {'billing_mode':'points','points':points,'pricing_revision':pricing['revision']}

    def reserve_wallet(self,db,job_id):
        row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row or row['billing_mode']!='points':return
        if db.execute('SELECT 1 FROM wallet_ledger WHERE event_key=?',('hold:'+job_id,)).fetchone():return
        summary=self._wallet_summary(db,row['owner'])
        if summary['available_points']<row['points']:raise error('积分不足，请联系制作方充值或调整制作内容。',409)
        db.execute('INSERT INTO wallet_ledger(owner,event_key,event,available_delta,held_delta,spent_delta,job_id,note,created) VALUES(?,?,?,?,?,?,?,?,?)',
                   (row['owner'],'hold:'+job_id,'hold',-row['points'],row['points'],0,job_id,'任务提交，冻结报价积分',time.time()))

    def settle_wallet(self,db,job_id,accounting):
        """Called in the SAME write transaction as job status/accounting changes."""
        if accounting not in {'estimated','released'}:return
        row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row or row['billing_mode']!='points':return
        # One terminal event per job prevents a second refund or double settlement.
        previous=db.execute('SELECT event FROM wallet_ledger WHERE event_key=?',('settle:'+job_id,)).fetchone()
        event='consume' if accounting=='estimated' else 'release'
        if previous:
            if previous['event']!=event:raise error('任务积分已结算，不能重复更改处理结果。',409)
            return
        held=db.execute('SELECT held_delta FROM wallet_ledger WHERE event_key=?',('hold:'+job_id,)).fetchone()
        if not held or held[0]!=row['points']:raise error('任务积分预占记录异常，请制作方核查账本。',409)
        db.execute('INSERT INTO wallet_ledger(owner,event_key,event,available_delta,held_delta,spent_delta,job_id,note,created) VALUES(?,?,?,?,?,?,?,?,?)',
                   (row['owner'],'settle:'+job_id,event,row['points'] if event=='release' else 0,-row['points'],
                    row['points'] if event=='consume' else 0,job_id,
                    '任务确认完成，消费冻结积分' if event=='consume' else '任务确认未消费，返还冻结积分',time.time()))

    def wallet_ledger(self,owner,page=1,page_size=20,include_inactive=False):
        page=integer(page,1,1000000);page_size=integer(page_size,1,100)
        with self.connect() as db:
            account=self._wallet_account(db,owner,include_inactive)
            total=db.execute('SELECT count(*) FROM wallet_ledger WHERE owner=?',(owner,)).fetchone()[0]
            rows=db.execute('SELECT id,event,available_delta,held_delta,spent_delta,reference,job_id,note,created '
                            'FROM wallet_ledger WHERE owner=? ORDER BY id DESC LIMIT ? OFFSET ?',
                            (owner,page_size,(page-1)*page_size)).fetchall()
            return {'items':[dict(row) for row in rows],'total':total,'page':page,'page_size':page_size,
                    'has_more':page*page_size<total,'wallet':self._wallet_summary(db,owner,account)}

    def list_jobs(self,owner,project=None,page=1,page_size=20,status=None):
        page=integer(page,1,1000000);page_size=integer(page_size,1,100)
        with self.connect() as db:
            self.account(owner,db)
            where='owner=?';values=[owner]
            if project:
                self.project(owner,project,db);where+=' AND project=?';values.append(project)
            if status and status!='all':
                if status=='active':where+=" AND status IN ('queued','running','needs_review')"
                elif status in {'queued','running','needs_review','completed','closed','canceled','failed'}:
                    where+=' AND status=?';values.append(status)
                else:raise error('任务状态筛选无效。')
            total=db.execute('SELECT count(*) FROM jobs WHERE '+where,values).fetchone()[0]
            rows=db.execute('SELECT * FROM jobs WHERE '+where+' ORDER BY created DESC,id DESC LIMIT ? OFFSET ?',
                            (*values,page_size,(page-1)*page_size)).fetchall()
            return {'items':[self.public_job(row) for row in rows],'total':total,'page':page,
                    'page_size':page_size,'has_more':page*page_size<total}
