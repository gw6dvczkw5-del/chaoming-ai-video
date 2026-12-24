"""Customer-only adapters for the shared creator's local packaging operations.

Use the existing caption_render quote, reservation, execution and settlement.
Do not deserialize creator render arguments into the worker or use operator
paths. Revalidate the registered asset IDs in the worker before staging them.
"""
import re
import shutil
from pathlib import Path

from customer_store import Error, dump


def voice_options(clean, raw):
    from creator_minimax import EMOTIONS
    from creator_cosyvoice import CLONE_DELIVERY
    provider = raw.get('provider')
    style = raw.get('style', 'natural')
    if provider not in ('minimax', 'cosyvoice') or not isinstance(style, str):
        raise Error('请重新选择已开通的音色。')
    if provider == 'minimax' and style not in EMOTIONS:
        raise Error('请重新选择 MiniMax 语气。')
    if (provider == 'cosyvoice' and style != 'natural'
            and (not clean.get('voice_profile_id') or style not in CLONE_DELIVERY)):
        raise Error('请重新选择本人音色支持的语气。')
    clean.update(provider=provider, style=style)


def packaging(store, owner, data, db):
    import creator
    import customer_media as media
    import customer_score
    import promo_library
    import render
    import wanggan
    project, action = data['project'], data.get('studio_action')
    if action not in ('render', 'render_preview', 'cover') or data.get('confirmed') is not True:
        raise Error('请先确认要制作的内容。')
    row = store.asset(owner, data.get('source'), project, db)
    if row['ext'] not in creator.VIDEO or not store.asset_path(row).is_file():
        raise Error('请先选择本作品的视频。')
    ratio = data.get('ratio', 'source')
    if ratio not in ('source', '9:16', '16:9', '1:1'):
        raise Error('画幅无效。')
    clean = dict(project=project, source=row['id'], studio_action=action, confirmed=True, ratio=ratio)
    if action == 'cover':
        import cover
        key = data.get('cover_template') or 'ink-gold-bl'
        if not isinstance(key, str) or not any(i['id'] == key for i in cover.templates()):
            raise Error('请选择可用的封面样式。')
        clean.update(cover_template=key, frame_at=media._number(data.get('frame_at', 1), 0, 600, '封面取帧时间'))
    clean.update(media.clean_packaging(data))
    if action == 'cover':
        return clean

    # Imported SRT and manually edited cues have a verified file digest, just
    # like the shared creator. An ASR job, when supplied, must match that digest.
    cues = data.get('cues', [])
    if not isinstance(cues, list) or len(cues) > 500:
        raise Error('请使用 500 句以内的字幕。')
    try:
        clean['cues'] = creator.validate_cues(cues)
        if cues:
            digest = data.get('source_hash')
            if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
                raise Error('请先核对字幕并绑定当前原片。')
            clean['source_hash'] = digest
            if data.get('caption_job'):
                clean['caption_job'] = data['caption_job']
                media._bound_caption(store, owner, project, clean, db)
            elif media._hash(store.asset_path(row)) != digest:
                raise Error('字幕对应的原片已变更，请重新核对后再制作。', 409)
            for cue in clean['cues']:
                cue['text'] = ' '.join(cue['text'].splitlines()).replace('\t', ' ')
                if any(ord(c) < 32 for c in cue['text']):
                    raise Error('字幕包含无法识别的控制字符。')
            if len(dump(clean['cues'])) > 180000:
                raise Error('字幕过长。')
        if 'caption_look' in data:
            render.caption_look(data['caption_look'])
            clean['caption_look'] = data['caption_look']
        if 'title_look' in data:
            clean['title_look'] = wanggan.title_typography({}, data['title_look'])
        if 'talk_overlay' in data:
            clean['talk_overlay'] = wanggan.talk_overlay(data['talk_overlay'])
    except (ValueError, TypeError, OverflowError):
        raise Error('请核对字幕时间、字体和标题设置。') from None
    if 'talk_caption_layout' in data:
        if data['talk_caption_layout'] not in ('clear', 'large', 'template'):
            raise Error('请选择可用的字幕版式。')
        clean['talk_caption_layout'] = data['talk_caption_layout']
    clean['sfx'] = data.get('sfx') is True
    music = {k: data[k] for k in ('music', 'music_preset', 'music_volume') if k in data}
    clean.update(promo_library.clean_presentation(store, owner, project, music, db))
    if 'talk_music_plan' in data:
        if clean.get('music') or clean.get('music_preset'):
            raise Error('请只选择一种配乐方式。')
        plan = data['talk_music_plan']
        if not isinstance(plan, dict):
            raise Error('请重新选择分段配乐。')
        rows = customer_score.check(plan, plan.get('duration'))
        clean['talk_music_plan'] = dict(version=1, duration=plan['duration'], segments=[
            {k: row[k] for k in ('start', 'end', 'offset', 'track_id', 'role')} for row in rows
        ])
    return clean


def finish(store, row, workspace, job, data):
    import creator
    import customer_media as media
    import music_catalog
    import promo_score
    source, url, digest = media._stage(store, row, data['source'], workspace)
    info = creator.probe(workspace, source)
    if not info['has_video'] or not 0 < info['duration'] <= 600:
        raise Error('请选择 10 分钟以内的有效视频。')
    meta = {'source': data['source'], 'source_hash': digest}
    request = dict(main=url, ratio=data['ratio'], title=data['promo_title'], subtitle=data['promo_subtitle'])
    if data['studio_action'] == 'cover':
        request.update(template=data['cover_template'], frame_at=data['frame_at'])
        job['message'] = '正在提取视频画面并制作封面。'
        result = creator.task_cover(workspace, job, request)
        if not result.get('ok'):
            raise Error('封面生成未完成，请核对视频与取帧时间。')
        path = creator.media_path(workspace, result.get('url'), {'.jpg'})
        return dict(type='file', path=path, name='封面.jpg', result=meta)

    if data['cues'] and data['source_hash'] != digest:
        raise Error('字幕对应的原片已变化，请重新核对字幕。', 409)
    if data.get('caption_job'):
        meta['caption_job'] = data['caption_job']
    try:
        cues = creator.validate_cues(data['cues'], info['duration'])
    except ValueError:
        raise Error('字幕时间超过原片时长，请重新校对。') from None
    request.update(template=data['promo_template'], cues=cues, caption_source_hash=digest,
                   preview=data['studio_action'] == 'render_preview',
                   music_volume=data.get('music_volume', 12) / 100)
    request.update({k: data[k] for k in ('sfx', 'talk_overlay', 'talk_caption_layout', 'title_look', 'caption_look')
                    if k in data})
    # Resolve only customer-visible music. Hand task_render a staged file to
    # prevent falling through to its producer music resolver.
    if data.get('music'):
        _, request['music'], _ = media._stage(store, row, data['music'], workspace)
    elif data.get('music_preset'):
        path = music_catalog.resolve_customer_preset(data['music_preset'])
        bed = Path(workspace.UPLOADS) / ('track' + path.suffix.lower())
        shutil.copyfile(path, bed)
        request['music'] = creator.ref(workspace, bed)
    elif data.get('talk_music_plan'):
        job['message'] = '正在拼接客户曲库中的分段配乐。'
        bed = Path(workspace.UPLOADS) / 'track.wav'
        promo_score.render_music_bed(data['talk_music_plan'], info['duration'], bed, workspace.FFMPEG, public_only=True)
        request['music'] = creator.ref(workspace, bed)
    job['message'] = '正在合成视频包装，原片保留。'
    result = creator.task_render(workspace, job, request)
    if not result.get('ok'):
        raise Error('包装未完成，请检查原片和字幕。')
    if cues and not request['preview']:
        meta['srt_text'] = creator.srt(cues)
    path = creator.media_path(workspace, result.get('url'), creator.VIDEO)
    return dict(type='file', path=path, name='包装预览.mp4' if request['preview'] else '包装成片.mp4', result=meta)
