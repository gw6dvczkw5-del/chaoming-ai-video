"""Operator entry point for making a promo edit from reference footage."""
import json
import subprocess
import threading

from customer_store import Error
import projects
from reference_source import MAX_VIDEO, reference_source


_slots = threading.BoundedSemaphore(2)


def shop_guide(app, handler, query):
    import avatar_library
    import shop_reference_store as guides
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    store, owner = avatar_library.operator_store(app), avatar_library.OPERATOR
    try:
        if handler.command == 'GET':
            if handler.path.split('?', 1)[0].endswith('/media'):
                import customers
                path = guides.reference_media(store, owner, query.get('shop_id'), query.get('guide_id'))
                if query.get('download') == '1':
                    return customers.send_asset(handler, path, '参考原片.mp4')
                import browser_preview
                return browser_preview.send(app, handler, path, '参考原片.mp4')
            guide = guides.get(store, owner, query.get('shop_id'))
        elif handler.path.split('?', 1)[0].endswith(('/narration','/footage')):
            import customers
            payload = customers.json_body(handler)
            if handler.path.split('?', 1)[0].endswith('/footage'):
                guide = guides.match_footage(app, store, owner, payload.get('shop_id'), payload, operator=True)
            else:
                guide = guides.save_narration(store, owner, payload.get('shop_id'), payload)
        else:
            raw_size = handler.headers.get('Content-Length', '')
            if (handler.headers.get('Transfer-Encoding') or not raw_size.isdecimal()
                    or not 0 < int(raw_size) <= MAX_VIDEO + 65536):
                handler.close_connection = True
                return handler.send_data(413, {'ok': False, 'message': '请上传 300 MB 以内的参考视频。'})
            if not _slots.acquire(blocking=False):
                handler.close_connection = True
                return handler.send_data(429, {'ok': False, 'message': '正在拆解其他参考片，请稍后再试。'})
            try:
                fields, files = handler.read_multipart()
                if fields is None or files.keys() - {'video'}:
                    raise ValueError('请粘贴链接或选择参考视频。')
                guide = guides.create(app, store, owner, fields.get('shop_id'), fields.get('link', ''), files.get('video'),
                                      understand=fields.get('understand') == '1')
            finally:
                _slots.release()
        return handler.send_data(200, {'ok': True, 'guide': guide})
    except (Error, ValueError) as exc:
        if not getattr(handler, '_customer_body_read', False) and handler.path.split('?', 1)[0].endswith(('/narration','/footage')):
            handler.close_connection = True
        return handler.send_data(getattr(exc, 'status', 400), {'ok': False, 'message': str(exc)[:250]})
    except (OSError, subprocess.SubprocessError):
        return handler.send_data(422, {'ok': False, 'message': '读取参考片失败，请重试或上传视频文件。'})


def project_clips(app, fields):
    encoded = fields.get('clips', '')
    if len(encoded) > 20000:
        raise ValueError('本片素材信息过长，请重新选择。')
    try:
        clips = json.loads(encoded)
    except ValueError:
        raise ValueError('请先选择本片素材。') from None
    if not isinstance(clips, list) or not clips or not all(isinstance(c, dict) for c in clips):
        raise ValueError('请先选择 1 至 6 段本店实拍。')
    project_id = fields.get('project_id')
    current = projects.folder(app, project_id) / 'project.json'
    if not current.is_file():
        raise ValueError('请先保存本片素材。')
    with projects.LOCK:
        saved = json.loads(current.read_text(encoding='utf-8'))
    projects.require_active(saved)
    available = {a['url'] for a in saved.get('media', {}).get('promoClips', [])}
    if any(not isinstance(c.get('url'), str) or c['url'] not in available for c in clips):
        raise ValueError('素材已更换，请重新分析当前作品。')
    refs = [{'source': c['url'], 'name': c.get('name')} for c in clips]
    sources = projects.promo_clip_sources(app, json.dumps(refs), project_id)
    return [{**{k: c[k] for k in ('key', 'duration', 'category', 'start', 'locked') if k in c},
             'name': name, '_path': source} for c, (name, source) in zip(clips, sources)]


def handle(app, handler):
    from reference_edit import analyze
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    raw_size = handler.headers.get('Content-Length', '')
    if (handler.headers.get('Transfer-Encoding') or not raw_size.isdecimal()
            or not 0 < int(raw_size) <= MAX_VIDEO + 65536):
        handler.close_connection = True
        return handler.send_data(413, {'ok': False, 'message': '请上传 300 MB 以内的参考视频。'})
    if not _slots.acquire(blocking=False):
        handler.close_connection = True
        return handler.send_data(429, {'ok': False, 'message': '正在拆解其他参考视频，请稍后再试。'})
    try:
        fields, files = handler.read_multipart()
        if fields is None or files.keys() - {'video'}:
            raise ValueError('请粘贴链接或选择一段参考视频。')
        clips = project_clips(app, fields)
        source_info = {}
        with reference_source(app, fields.get('link', ''), files.get('video'), details=source_info) as source:
            result = analyze(app, source, clips, source_info=source_info)
            if fields.get('understand') == '1':
                import reference_content
                try:
                    result = reference_content.interpret(app, source, clips, result)
                except (Error, ValueError, OSError, subprocess.SubprocessError):
                    result['notes'].append('AI 画面解读未完成。当前方案使用在本机测得的镜头节奏和画面匹配。')
        return handler.send_data(200, {'ok': True, **result})
    except (Error, ValueError) as exc:
        return handler.send_data(getattr(exc, 'status', 400), {'ok': False, 'message': str(exc)[:250]})
    except (OSError, subprocess.SubprocessError):
        return handler.send_data(422, {'ok': False, 'message': '读取视频未完成，请检查素材能否播放，或重新上传参考片。'})
    finally:
        _slots.release()
