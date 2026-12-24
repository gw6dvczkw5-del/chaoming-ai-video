"""Customer simulation orders. Only this module reads or writes the test ledger."""
import re
import time
import uuid

from customer_wallet import POINT_VALUE_FEN, error, recharge_points


AMOUNTS_FEN = (1000, 3000, 10000)
BASE_PATH = '/api/customer/test-recharges'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS test_recharge_orders(
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL,
    amount_fen INTEGER NOT NULL CHECK(amount_fen > 0), points INTEGER NOT NULL CHECK(points > 0),
    created REAL NOT NULL, UNIQUE(owner, request_key));
CREATE INDEX IF NOT EXISTS test_recharge_history ON test_recharge_orders(owner, created DESC, id DESC);
CREATE TABLE IF NOT EXISTS test_recharge_ledger(
    order_id TEXT PRIMARY KEY REFERENCES test_recharge_orders(id),
    credited_at REAL NOT NULL);
'''

# The ledger's single receipt credits the immutable points quoted when the order
# was created. No spendable wallet balance, job accounting or receipt is updated.
ORDER_FIELDS = '''
SELECT o.id, o.amount_fen, o.points, o.created, l.credited_at,
       CASE WHEN l.order_id IS NULL THEN 'pending' ELSE 'credited' END AS status
FROM test_recharge_orders o LEFT JOIN test_recharge_ledger l ON l.order_id=o.id
WHERE o.owner=?
'''


def summary(db, owner):
    points = db.execute(
        'SELECT COALESCE(SUM(o.points),0) FROM test_recharge_orders o '
        'JOIN test_recharge_ledger l ON l.order_id=o.id WHERE o.owner=?', (owner,)
    ).fetchone()[0]
    return {'mode': 'test', 'payment_enabled': False, 'test_balance_points': points,
            'point_value_fen': POINT_VALUE_FEN}


def order_for(db, owner, order_id):
    row = db.execute(ORDER_FIELDS + ' AND o.id=?', (owner, order_id)).fetchone()
    if row is None:
        raise error('找不到这笔测试订单。', 404)
    return dict(row)


def history(store, owner, page, page_size):
    with store.connect() as db:
        db.execute('BEGIN')
        store.account(owner, db)
        total = db.execute('SELECT COUNT(*) FROM test_recharge_orders WHERE owner=?', (owner,)).fetchone()[0]
        rows = db.execute(ORDER_FIELDS + ' ORDER BY o.created DESC,o.id DESC LIMIT ? OFFSET ?',
                          (owner, page_size, (page - 1) * page_size))
        return {**summary(db, owner), 'amount_options_fen': list(AMOUNTS_FEN), 'orders': [dict(row) for row in rows],
                'page': page, 'page_size': page_size, 'total': total, 'has_more': page * page_size < total}


def get_order(store, owner, order_id):
    with store.connect() as db:
        db.execute('BEGIN')
        store.account(owner, db)
        return {**summary(db, owner), 'order': order_for(db, owner, order_id)}


def create(store, owner, amount_fen, request_key):
    if type(amount_fen) is not int or amount_fen not in AMOUNTS_FEN:
        raise error('请选择页面提供的测试充值金额。')
    if not isinstance(request_key, str) or not re.fullmatch(r'[A-Za-z0-9._:-]{8,100}', request_key):
        raise error('缺少有效的订单请求编号，请重新打开充值页面。')
    with store.connect(True) as db:
        store.account(owner, db)
        existing = db.execute('SELECT id,amount_fen FROM test_recharge_orders WHERE owner=? AND request_key=?',
                              (owner, request_key)).fetchone()
        if existing:
            if existing['amount_fen'] != amount_fen:
                raise error('该请求编号已经用于另一金额的测试订单。', 409)
            order_id = existing['id']
        else:
            order_id = 'TEST-' + uuid.uuid4().hex
            points = recharge_points(amount_fen)
            db.execute('INSERT INTO test_recharge_orders(id,owner,request_key,amount_fen,points,created) '
                       'VALUES(?,?,?,?,?,?)', (order_id, owner, request_key, amount_fen, points, time.time()))
        return {**summary(db, owner), 'order': order_for(db, owner, order_id), 'reused': existing is not None}


def record_test_receipt(db, order, receipt):
    if (receipt.get('mode') != 'test' or receipt.get('status') != 'success'
            or receipt.get('order_id') != order['id'] or receipt.get('currency') != 'CNY'
            or type(receipt.get('amount_fen')) is not int or receipt['amount_fen'] != order['amount_fen']):
        raise error('测试回执与订单不符，未入账。', 409)
    if order['status'] == 'credited':
        return False
    credited_at = time.time()
    db.execute('INSERT INTO test_recharge_ledger(order_id,credited_at) VALUES(?,?)', (order['id'], credited_at))
    order.update(status='credited', credited_at=credited_at)
    return True


def confirm(store, owner, order_id):
    with store.connect(True) as db:
        store.account(owner, db)
        order = order_for(db, owner, order_id)
        # The simulator issues this receipt locally from the saved quote. A
        # customer's confirmation body cannot supply any of these fields.
        receipt = {'mode': 'test', 'status': 'success', 'currency': 'CNY',
                   'order_id': order_id, 'amount_fen': order['amount_fen']}
        credited = record_test_receipt(db, order, receipt)
        return {**summary(db, owner), 'order': order, 'reused': not credited}


def handle(store, handler, owner, path, query):
    from customers import json_body, pagination, reply
    resource = path[len(BASE_PATH):]
    if handler.command == 'GET':
        if not resource and not set(query) - {'page', 'page_size'}:
            return reply(handler, history(store, owner, *pagination(query)))
        if not query and re.fullmatch(r'/TEST-[0-9a-f]{32}', resource):
            return reply(handler, get_order(store, owner, resource[1:]))
    elif handler.command == 'POST' and not query:
        body = json_body(handler)
        if not resource:
            if set(body) != {'amount_fen'}:
                raise error('创建测试订单只需选择金额，积分由工作台计算。')
            data = create(store, owner, body['amount_fen'], handler.headers.get('Idempotency-Key'))
            return reply(handler, data, 200 if data['reused'] else 201)
        match = re.fullmatch(r'/(TEST-[0-9a-f]{32})/confirm', resource)
        if match:
            if body:
                raise error('模拟付款只确认已创建的测试订单，请勿更改订单信息。')
            return reply(handler, confirm(store, owner, match.group(1)))
    raise error('测试充值接口或参数无效。', 404)
