"""Validate merchant footage, plan independent shots and submit a local render."""
import json
import time
import uuid
from pathlib import Path

import merchant
import music_catalog
import projects
import promo_delivery
import promo_encoder
import promo_renderer
import promo_score
from promo_renderer import (
    AUDIO_EXTS, VIDEO_EXTS, TRANSITIONS, audio_duration, audio_mix_filter,
    music_ducking_enabled, narration_level, number,
)

# Allow up to 80 ms of codec padding by holding the last frame.
NARRATION_END_TOLERANCE = .08


class ClipTimingError(ValueError):
    """A requested cut falls outside the source footage."""


class NarrationTimingError(ValueError):
    """The voice track and timeline need adjustment before export."""


def make_plan(mode, speaker, clips, specs, intro_seconds, narration, ffprobe):
    if not isinstance(specs, list) or not clips or len(specs) != len(clips):
        raise ValueError('请选择实拍并设置每镜起点和时长。')
    shots, source_durations = [], {}
    for index, (clip, spec) in enumerate(zip(clips, specs), 1):
        if not isinstance(spec, dict):
            raise ValueError(f'第 {index} 镜设置无效。')
        start = number(spec.get('source_start'), '素材起点')
        seconds = number(spec.get('duration'), '片段时长')
        transition = spec.get('transition', 'cut')
        caption = spec.get('caption', '')
        if not isinstance(transition, str) or transition not in TRANSITIONS:
            raise ValueError(f'第 {index} 镜转场无效。')
        if not isinstance(caption, str) or len(caption) > 80 or '\n' in caption or '\r' in caption:
            raise ValueError(f'第 {index} 镜字幕最多 80 字且不能换行。')
        if start < 0 or not .5 <= seconds <= 30:
            raise ValueError(f'第 {index} 镜时长须为 0.5～30 秒，起点不能为负数。')
        if clip not in source_durations:
            source_durations[clip] = merchant.probe(clip, ffprobe)[0]
        source_duration = source_durations[clip]
        if start + seconds > source_duration + .03:
            raise ClipTimingError(f'第 {index} 镜超出原视频时长。原片长 {source_duration:.2f} 秒，'
                                  f'从 {start:.2f} 秒开始，最多可用 {max(0, source_duration-start):.2f} 秒，'
                                  f'当前选了 {seconds:.2f} 秒。请提前起点或缩短这一段。')
        shots.append(dict(kind='real', source=clip.name, source_start=start, duration=seconds,
                          caption=caption.strip(), source_index=index-1, transition=transition if index > 1 else 'cut'))
    total = sum(shot['duration'] for shot in shots)
    if mode == 'speaker':
        if not speaker:
            raise ValueError('口播＋实拍模式需要人物口播视频。')
        total, _, _, has_audio = merchant.probe(speaker, ffprobe)
        intro = number(intro_seconds, '人物开场时长')
        if not has_audio or not 4 <= total <= 180:
            raise ValueError('人物口播须为 4～180 秒并含声音。')
        if intro < 1:
            raise ValueError('开头须至少保留 1 秒人物。')
        sequence, cursor = [], 0.
        for index, (shot, spec) in enumerate(zip(shots, specs), 1):
            raw = spec.get('insert_at', '')
            insert = number(raw, f'第 {index} 镜切入时间') if raw not in ('', None) else max(cursor, intro)
            if insert < max(cursor, intro if index == 1 else 1) - .01:
                raise ValueError(f'第 {index} 镜切入时间早于上一段结束。')
            if insert + shot['duration'] > total - 1 + .01:
                raise ValueError(f'第 {index} 镜切入后片尾不足 1 秒人物，请缩短或提前。')
            if insert > cursor + .01:
                sequence.append(dict(kind='speaker', source=speaker.name, source_start=cursor,
                                     duration=insert-cursor, caption=''))
            sequence.append(shot)
            cursor = insert + shot['duration']
        sequence.append(dict(kind='speaker', source=speaker.name, source_start=cursor, duration=total-cursor, caption=''))
        shots = sequence
    elif mode == 'footage':
        if not 4 <= total <= 180:
            raise ValueError('实拍宣传片总时长须为 4～180 秒。')
        if narration:
            spoken = audio_duration(narration, ffprobe)
            if spoken > total + NARRATION_END_TOLERANCE:
                raise NarrationTimingError(f'旁白{spoken:.2f}秒，画面仅{total:.2f}秒，会截掉结尾。'
                                           f'请把镜头总时长延长到至少{spoken:.2f}秒（不超出原素材），'
                                           '或缩短台词后重新配音。本次没有裁切旁白。')
            if spoken + .25 < total:
                raise NarrationTimingError('旁白短于实拍画面，请缩短镜头或上传更长旁白。')
            if spoken > total:
                shots[-1]['source_duration'] = shots[-1]['duration']
                shots[-1]['duration'] += spoken-total
                total = spoken
    else:
        raise ValueError('宣传片模式无效。')
    cursor = 0.
    for shot in shots:
        shot['timeline_start'] = round(cursor, 3)
        cursor += shot['duration']
    return shots, total


def compose(folder, mode, speaker, clips, specs, narration, music, intro_seconds, intro_text, outro_text,
            ratio, music_volume, facts, ffmpeg, ffprobe, progress=lambda p, m: None, caption_size=16,
            music_ducking=True, *, music_plan=None, music_public_only=False, immersive_scenes=None):
    score = None
    cues = []
    if music_plan is not None and music is not None:
        raise ValueError('请选择一种背景音乐来源。')
    shots, duration = make_plan(mode, speaker, clips, specs, intro_seconds, narration, ffprobe)
    if music_plan is not None:
        progress(3, '正在按场景衔接配乐…')
        music = folder / 'score-source.wav'
        score = promo_score.render_music_bed(music_plan, duration, music, ffmpeg,
                                             public_only=music_public_only)
    if immersive_scenes is not None and mode == 'footage' and not narration and music:
        import promo_atmosphere
        promo_atmosphere.checked_scenes(immersive_scenes, len(clips))
        progress(4, '正在按画面添加环境音…')
        music, cues = promo_atmosphere.immersive_bed(shots, immersive_scenes, music, folder, ffmpeg)
    output = promo_encoder.compose(
        promo_renderer, folder, mode, speaker, clips, specs, narration, music, intro_seconds,
        intro_text, outro_text, ratio, music_volume, facts, ffmpeg, ffprobe, progress,
        caption_size=caption_size, music_ducking=music_ducking, plan=(shots, duration))
    if score or cues:
        manifest_path = folder / 'edit.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if score:
            manifest['music_plan'] = score
        if cues:
            manifest['immersive_effects'] = cues
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return output


def handle(handler, app):
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    fields, files = handler.read_multipart()
    if fields is None:
        return handler.send_data(400, {'ok':False, 'message':'上传格式错误。'})
    try:
        mode = fields.get('promo_mode', '')
        if mode not in ('speaker', 'footage'):
            raise ValueError('宣传片模式无效。')
        specs = json.loads(fields.get('clip_plan', '[]'))
        facts = json.loads(fields.get('merchant_facts', '{}'))
        if not isinstance(facts, dict) or len(facts) > 20 or any(
                not isinstance(k, str) or len(k) > 60 or not isinstance(v, str) or len(v) > 2000 for k,v in facts.items()):
            raise ValueError('商家资料格式不正确。')
        upload_keys = sorted((key for key in files if key.startswith('clip') and key[4:].isdecimal()), key=lambda k:int(k[4:]))
        uploaded = [files[key] for key in upload_keys if files[key][1]]
        referenced = []
        if 'promo_clip_refs' in fields:
            if upload_keys:
                raise ValueError('请选择一种方式提交实拍素材。')
            referenced = projects.promo_clip_sources(app, fields['promo_clip_refs'], fields.get('project_id', ''))
        if not isinstance(specs, list) or not specs or len(specs) != len(referenced) + len(uploaded):
            raise ValueError('实拍素材和镜头设置数量不一致。')
        speaker_item = files.get('speaker')
        existing = fields.get('source_name', '')
        existing_path = None
        if mode == 'speaker' and not speaker_item:
            if not existing or Path(existing).name != existing or '/' in existing or '\\' in existing:
                raise ValueError('请选择本次生成的口播或上传人物口播视频。')
            existing_path = app.RESULTS / existing
            if (not existing_path.is_file() or existing_path.suffix.lower() not in VIDEO_EXTS
                    or existing_path.resolve().parent != app.RESULTS.resolve()):
                raise ValueError('已生成的口播不存在，请重新选择。')
        voice_item, music_item = files.get('narration'), files.get('music')
        preset_id = fields.get('music_preset', '')
        score_json = fields.get('music_plan')
        scenes_json = fields.get('immersive_scenes')
        options = {}
        if scenes_json is not None:
            import promo_atmosphere
            if mode != 'footage' or voice_item or not isinstance(scenes_json, str) or len(scenes_json) > 100000:
                raise ValueError('沉浸式环境音仅支持纯配乐实拍。')
            options['immersive_scenes'] = promo_atmosphere.checked_scenes(json.loads(scenes_json), len(specs))
        if sum((bool(preset_id), bool(music_item), score_json is not None)) > 1:
            raise ValueError('请选择一种背景音乐来源。')
        music_plan = None
        if score_json is not None:
            if not isinstance(score_json, str) or len(score_json) > 100000:
                raise ValueError('分段配乐方案过大或格式错误。')
            music_plan = json.loads(score_json)
            if not isinstance(music_plan, dict):
                raise ValueError('分段配乐方案无效，请重新智能选曲。')
            options['music_plan'] = music_plan
        music = music_catalog.resolve_preset(preset_id) if preset_id else None
        if mode == 'footage' and not (voice_item or music_item or music or music_plan is not None):
            raise ValueError('实拍宣传片请提供旁白或选择一首背景音乐。')
        if any(Path(item[0]).suffix.lower() not in VIDEO_EXTS for item in uploaded + ([speaker_item] if speaker_item else [])):
            raise ValueError('实拍和口播请选择可播放的视频文件。')
        if any(item and Path(item[0]).suffix.lower() not in AUDIO_EXTS for item in (voice_item,music_item)):
            raise ValueError('旁白或配乐文件格式不受支持。')
        if not app.FFMPEG or not app.FFPROBE:
            raise ValueError('宣传片合成需要完整 FFmpeg。')
        job_id = 'promo-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
        folder = app.UPLOADS / job_id
        folder.mkdir()
        clips = promo_delivery.stage_clips(folder, referenced, uploaded)
        speaker = narration = None
        if mode == 'speaker':
            speaker = folder / ('speaker' + (Path(speaker_item[0]).suffix.lower() if speaker_item else existing_path.suffix))
            if speaker_item:
                speaker.write_bytes(speaker_item[1])
            else:
                projects.link_footage(existing_path, speaker)
        if mode == 'footage' and voice_item:
            narration = folder / ('voice' + Path(voice_item[0]).suffix.lower())
            narration.write_bytes(voice_item[1])
        if music_item:
            music = folder / ('bgm' + Path(music_item[0]).suffix.lower())
            music.write_bytes(music_item[1])
        app.set_job(job_id, status='editing', progress=1, message='正在检查并合成素材…')
        def work():
            try:
                output = compose(folder, mode, speaker, clips, specs, narration, music,
                                 fields.get('intro_seconds','2'), fields.get('intro_caption',''),
                                 fields.get('outro_caption',''), fields.get('ratio','source'),
                                 fields.get('music_volume','.14'), facts, app.FFMPEG, app.FFPROBE,
                                 lambda p,m:app.set_job(job_id,progress=p,message=m),
                                 caption_size=fields.get('caption_size','16'), music_ducking=fields.get('music_ducking','true'),
                                 **options)
                promo_delivery.publish(app, job_id, folder, output, specs)
            except ValueError as exc:
                app.set_job(job_id,status='failed',progress=0,message=str(exc))
            except Exception:
                app.set_job(job_id, status='failed', progress=0, message='宣传片合成失败，请检查素材、媒体工具和输出目录。')
        app.threading.Thread(target=work, daemon=True).start()
        return handler.send_data(200, {'ok':True, 'job_id':job_id})
    except ValueError as exc:
        return handler.send_data(400, {'ok':False, 'message':str(exc)})
    except OSError:
        return handler.send_data(500, {'ok': False, 'message': '无法保存素材，请检查输出目录。'})
