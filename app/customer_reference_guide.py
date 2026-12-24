"""Generate a shop's reference guide with the customer-safe local analyser."""
import threading

import promo_library
from customer_store import Error
from reference_source import MAX_VIDEO


_uploads = threading.BoundedSemaphore(2)


def handle(app, handler, store, owner, query):
    import customers
    import shop_reference_store

    shop_id = query.get('merchant_id', '')
    if handler.command == 'GET':
        return customers.reply(handler, {'guide': shop_reference_store.get(store, owner, shop_id)})
    if handler.command != 'POST':
        raise Error('此操作不支持。', 405)
    promo_library.get_merchant(store, owner, shop_id)
    size = handler.headers.get('Content-Length', '')
    if (handler.headers.get('Transfer-Encoding') or not size.isdecimal() or
            not 0 < int(size) <= MAX_VIDEO + 65536):
        raise Error('请选择 300 MB 以内的参考视频。', 413)
    if not handler.headers.get('Content-Type', '').lower().startswith('multipart/form-data;'):
        raise Error('请选择视频文件或粘贴分享链接。', 415)
    if not _uploads.acquire(blocking=False):
        raise Error('正在处理其他参考视频，请稍后重试。', 429)
    try:
        fields, files = handler.read_multipart()
        handler._customer_body_read = True
        if fields is None or fields.keys() - {'link'} or (files or {}).keys() - {'video'}:
            raise Error('参考视频提交内容有误。')
        guide = shop_reference_store.create(app, store, owner, shop_id, fields.get('link', ''),
                                            (files or {}).get('video'), understand=False, local_visual=True)
        return customers.reply(handler, {'guide': guide})
    except ValueError as exc:
        raise Error(str(exc)[:240]) from exc
    finally:
        _uploads.release()
