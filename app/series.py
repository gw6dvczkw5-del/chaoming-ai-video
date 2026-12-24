"""Create 16–60 second videos as individually billed H3 shots, then join locally."""
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from contextlib import nullcontext
from pathlib import Path
from threading import Lock

import merchant


_SUBMISSION_LOCK = Lock()
PHOTO_DISSOLVE_FRAMES = 6  # 0.20 seconds at the 30 fps output rate.
PHOTO_SHORT_DISSOLVE_FRAMES = 3
PHOTO_CUT_DIFFERENCE_THRESHOLD = 51  # 20% of the 8-bit RGB channel range.


def validate_segments(raw, writing_brief, *, photo_count=None, allow_fast_speech=False):
    try:
        segments = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError('请填写各段口播台词和时长。') from exc
    if not isinstance(segments, list) or not 2 <= len(segments) <= 4:
        raise ValueError('长口播请分为 2～4 段。')
    if photo_count is not None and (type(photo_count) is not int or len(segments) != photo_count):
        raise ValueError('每张照片对应一段台词，请核对照片和分段数量。')
    normalized = []
    for number, segment in enumerate(segments, 1):
        if not isinstance(segment, dict) or not isinstance(segment.get('text'), str):
            raise ValueError(f'第 {number} 段缺少可直接朗读的台词。')
        text = segment['text'].strip()
        duration = segment.get('duration')
        if isinstance(duration, bool) or not isinstance(duration, int) or not 4 <= duration <= 15:
            raise ValueError(f'第 {number} 段须设置为 4～15 秒整数。')
        if not text or len(text) > 300 or writing_brief(text):
            raise ValueError(f'第 {number} 段请填写人物直接说的话，不要填写创作任务。')
        if not allow_fast_speech and len(re.sub(r'\s+', '', text)) > duration * 5:
            raise ValueError(f'第 {number} 段台词偏长，请缩短至约 {duration * 4} 字，给自然停顿留时间。')
        normalized.append({'text': text, 'duration': duration})
    total = sum(s['duration'] for s in normalized)
    if photo_count is None and not 16 <= total <= 60:
        raise ValueError('多段口播总时长应为 16～60 秒。')
    return normalized


def photo_cut_difference(previous_frame, next_video, ffmpeg):
    """Mean RGB difference on the whole cut and its upper central portrait area."""
    from PIL import Image, ImageChops, ImageStat

    side = 32
    pixels = merchant.run([
        ffmpeg, '-v', 'error', '-nostdin', '-protocol_whitelist', 'file,pipe',
        '-i', str(next_video), '-map', '0:v:0', '-frames:v', '1',
        '-vf', f'scale={side}:{side}:flags=area', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1',
    ], timeout=15)
    incoming = Image.frombytes('RGB', (side, side), pixels)
    with Image.open(previous_frame) as previous:
        outgoing = previous.convert('RGB').resize(incoming.size, Image.Resampling.BOX)
    difference = ImageChops.difference(outgoing, incoming)
    center = difference.crop((8, 4, 24, 24))
    return (sum(ImageStat.Stat(difference).mean) + sum(ImageStat.Stat(center).mean)) / 6


def combine(paths, folder, ffmpeg, ffprobe, *, dissolve=False):
    if not ffmpeg or not ffprobe:
        raise ValueError('多段视频拼接需要完整 FFmpeg（含 ffprobe）。')
    if not paths:
        raise ValueError('没有可用于合成的口播片段。')
    sizes = [merchant.probe(path, ffprobe) for path in paths]
    if any(not info[3] for info in sizes):
        raise ValueError('某段视频没有声音，无法无缝拼接。')
    # Use the first delivered shot's actual display size and orientation.
    width, height = (max(2, side // 2 * 2) for side in sizes[0][1:3])
    command = [ffmpeg, '-v', 'error', '-nostdin']
    if dissolve:
        command.extend(['-filter_complex_threads', '2'])
    for path in paths:
        command.extend(['-protocol_whitelist', 'file,pipe', '-i', str(path)])
    output = folder / 'joined.mp4'
    normal_size = (f"scale=w='min(iw,{width})':h='min(ih,{height})':force_original_aspect_ratio=decrease:force_divisible_by=2,"
                   f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1')
    temporary_frames = tempfile.TemporaryDirectory(dir=folder) if dissolve else nullcontext()
    with temporary_frames as staging:
        filters = []
        next_input = len(paths)
        for index in range(len(paths)):
            picture = f'[{index}:v]setpts=PTS-STARTPTS,{normal_size},fps=30,format=yuv420p'
            fade_frames = min(PHOTO_DISSOLVE_FRAMES, int(sizes[index][0] * 30) // 2) if dissolve and index else 0
            if fade_frames >= 2:
                # Only the previous image's opacity changes. The new picture plays from
                # frame zero against its original audio, including speech at the cut.
                try:
                    frame = continuation_frame(paths[index - 1], Path(staging) / f'end-{index}.jpg', ffmpeg)
                except ValueError as exc:
                    raise ValueError(f'第 {index} 段已生成，合成时无法读取末帧进行叠化。') from exc
                try:
                    difference = photo_cut_difference(frame, paths[index], ffmpeg)
                except (ImportError, OSError, ValueError, subprocess.TimeoutExpired):
                    # The thumbnail is optional. Required decoding and rendering still report errors.
                    difference = None
                if difference is not None and difference >= PHOTO_CUT_DIFFERENCE_THRESHOLD:
                    fade_frames = min(fade_frames, PHOTO_SHORT_DISSOLVE_FRAMES)
                command.extend(['-protocol_whitelist', 'file,pipe', '-framerate', '30', '-loop', '1',
                                '-t', f'{(fade_frames + 1) / 30:.9f}', '-i', str(frame)])
                filters.extend([
                    picture + f'[live{index}]',
                    f'[{next_input}:v]{normal_size},format=yuva420p,'
                    f'fade=t=out:s=0:n={fade_frames}:alpha=1[tail{index}]',
                    f'[live{index}][tail{index}]overlay=eof_action=pass:repeatlast=0[v{index}]',
                ])
                next_input += 1
            else:
                filters.append(picture + f'[v{index}]')
            filters.append(f'[{index}:a]aresample=async=1:first_pts=0,asetpts=PTS-STARTPTS[a{index}]')
        inputs = ''.join(f'[v{i}][a{i}]' for i in range(len(paths)))
        filters.append(inputs + f'concat=n={len(paths)}:v=1:a=1[v][a]')
        command.extend(['-filter_complex', ';'.join(filters), '-map', '[v]', '-map', '[a]',
                        '-c:v', 'libx264', '-preset', 'fast', '-crf', '19', '-c:a', 'aac', '-b:a', '192k',
                        '-movflags', '+faststart', str(output)])
        merchant.run(command)
    return output


def continuation_frame(previous_video, destination_jpg, ffmpeg):
    """Take the last displayed video frame, even when the audio track ends later."""
    if not ffmpeg:
        raise ValueError('无法提取上段收尾画面：未找到 FFmpeg。')
    destination_jpg = Path(destination_jpg)
    try:
        with tempfile.TemporaryDirectory(dir=destination_jpg.parent) as temp:
            # Overwrite the staging image per decoded frame. Seeking close to EOF keeps
            # the normal case short without assuming CFR, GOP length or frame count.
            # If EOF falls in an audio-only tail, decode from the start instead.
            for seek in (['-sseof', '-0.35'], []):
                image = Path(temp) / ('tail.jpg' if seek else 'full.jpg')
                try:
                    merchant.run([ffmpeg, '-v', 'error', '-nostdin', '-y', *seek,
                                  '-protocol_whitelist', 'file,pipe', '-i', str(previous_video),
                                  '-map', '0:v:0', '-an', '-sn', '-dn', '-fps_mode', 'passthrough',
                                  '-q:v', '2', '-update', '1', str(image)], timeout=90)
                except ValueError:
                    if seek:
                        continue
                    raise
                if image.is_file() and image.stat().st_size:
                    image.replace(destination_jpg)
                    return destination_jpg
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise ValueError('上段收尾画面提取失败，已保留生成的片段，后续片段未提交。') from exc
    raise ValueError('上段视频缺少可用的收尾画面，后续片段未提交。')


def run_series(app, job_id, key, segments, photo, voice, settings, shot_photos=None, face_reference_photo=None,
               retry_part=None, recover=False):
    import h3_history
    folder = app.UPLOADS / job_id
    completed = []
    caption_check_incomplete = False
    try:
        photos = shot_photos if shot_photos is not None else [photo]
        plans = [None] * len(photos)
        motion = settings.get('actor_motion', 'walk' if shot_photos is not None else 'present')
        walking = motion == 'walk'
        if not recover and (walking or settings['background_motion'] in {'auto', 'subtle'}):
            for i, image in enumerate(photos):
                if retry_part and shot_photos is not None and i + 1 != retry_part:
                    continue
                app.set_job(job_id, status='analyzing', progress=4, message=f'正在识别照片 {i + 1}/{len(photos)}，安排自然动作…')
                options = {'walk': True} if walking or motion == 'auto' else {}
                plans[i] = app.photo_scene_plan(app, image, settings['motion_notes'], settings.get('speech_notes', ''), **options)
                if shot_photos is None:
                    app.set_job(job_id, scene_plan=plans[i])
                else:
                    app.set_job(job_id, scene_plans=plans[:i + 1])
                if walking:
                    import photo_motion
                    try:
                        photo_motion.walk_check(plans[i])
                    except ValueError as exc:
                        raise ValueError(f'第 {i + 1} 镜：{exc}') from exc
        for index, segment in enumerate(segments, 1):
            shot_index = index - 1 if shot_photos is not None else 0
            scene_plan = plans[shot_index]
            worker_options = {'scene_plan': scene_plan} if scene_plan is not None else {}
            if motion in {'walk', 'auto'}:
                worker_options['actor_motion'] = motion
            if face_reference_photo is not None:
                worker_options['face_reference_photo'] = face_reference_photo
            reuse = bool(retry_part and index != retry_part)
            if not recover and not reuse and index > 1 and shot_photos is None:
                previous = index - 1
                app.set_job(job_id, message=f'正在提取第 {previous} 段收尾画面，供下一段接续动作…')
                worker_options['continuation_photo'] = continuation_frame(
                    folder / f'part-{previous:02d}.mp4', folder / f'continuation-{previous:02d}.jpg', app.FFMPEG)
            message = (f'正在沿用第 {index} 镜，不再计费。' if reuse else
                       f'正在查询第 {index} 镜的回执，不会重新提交。' if recover else
                       f'只重做第 {index} 镜，其他镜头沿用。' if retry_part else
                       f'正在生成第 {index}/{len(segments)} 段。每段会单独计费。')
            app.set_job(job_id, status='generating', progress=int(5 + (index-1)*80/len(segments)),
                        message=message,
                        completed_segments=completed.copy())
            child_id = job_id + f'-part{index}'
            prompt = segment['text']
            if settings.get('speech_notes'):
                prompt = (f'口播台词（人物只说以下文字）：\n{prompt}\n\n'
                          f'表达要求（只控制说话方式，不读出）：\n{settings["speech_notes"]}')
            result = app.RESULTS / (child_id + '.mp4')
            target = folder / f'part-{index:02d}.mp4'
            if reuse:
                shutil.copyfile(target, result)
                child = {'status': 'completed'}
            elif recover:
                child = h3_history.read(h3_history.receipt(app, child_id))
                if not child or (child.get('status') not in ('completed', 'failed') and not child.get('task_id')):
                    app.set_job(job_id, status='interrupted', progress=int((index-1)*80/len(segments)),
                                message=f'第 {index} 镜缺少云端回执，后续镜头未自动提交。请核对原任务，已返回镜头可下载。',
                                completed_segments=completed.copy())
                    return
                if child.get('status') not in ('completed', 'failed'):
                    app.JOBS[child_id] = child
                    app.collect_h3(child_id, key, prompt, settings['platform'], child['task_id'], False)
                    child = app.JOBS[child_id]
            else:
                app.worker(child_id, key, prompt, photos[shot_index], voice, segment['duration'],
                           settings['platform'], settings['resolution'], settings['ratio'],
                           settings['performance'], settings['background_motion'], settings['motion_notes'], False,
                           **worker_options)
                child = app.JOBS.get(child_id, {})
            if child.get('status') == 'interrupted':
                app.set_job(job_id, status='interrupted', message=f'第 {index} 镜已提交，暂时无法查询。请继续查询原任务。',
                            completed_segments=completed.copy())
                return
            if child.get('caption_check') == 'detected':
                message = f'第 {index} 段疑似自带字幕，已停止合成。可下载云原片核对。'
                if index < len(segments):
                    message += '其余段未提交。'
                app.set_job(job_id, status='failed', progress=int(index * 80 / len(segments)), message=message,
                            review_url=child['review_url'], completed_segments=completed.copy())
                return
            if child.get('status') != 'completed':
                raise ValueError(f'第 {index} 段失败：{child.get("message", "生成失败")}。已完成片段可保留，重新提交整条会再次计费。')
            caption_check_incomplete |= child.get('caption_check') == 'unchecked'
            if not reuse:
                shutil.copyfile(result, target)
            completed.append({'number': index, 'duration_request': segment['duration'],
                              'text': segment['text'], 'download_url': f'/results/{result.name}'})
            if shot_photos is not None:
                completed[-1]['photo_number'] = index
            app.set_job(job_id, progress=int(5 + index*80/len(segments)),
                        message=f'已完成 {index}/{len(segments)} 段。', completed_segments=completed.copy())
        app.set_job(job_id, status='joining', progress=88, message='正在本机拼接画面和声音…')
        parts = [folder / f'part-{i:02d}.mp4' for i in range(1, len(segments) + 1)]
        join_options = {'dissolve': True} if shot_photos is not None else {}
        joined = combine(parts, folder, app.FFMPEG, app.FFPROBE, **join_options)
        final = app.RESULTS / (job_id + '.mp4')
        shutil.copyfile(joined, final)
        (folder/'分段台词.json').write_text(json.dumps(completed, ensure_ascii=False, indent=2), encoding='utf-8')
        pack = app.RESULTS / (job_id + '.zip')
        with zipfile.ZipFile(pack, 'w' if recover else 'x', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(folder/'分段台词.json', '分段台词.json')
            for index in range(1, len(segments)+1):
                archive.write(folder/f'part-{index:02d}.mp4', f'part-{index:02d}.mp4')
        saved = app.export_video(final)
        if saved:
            try:
                shutil.copyfile(pack, Path(saved[0]).with_suffix('.zip'))
            except OSError:
                pass
        message = '多段口播已合成。请检查各段接缝、音量和人物外观。'
        if retry_part:
            message = f'已替换第 {retry_part} 镜，其他镜头沿用原片。请核对接缝后再采用。'
        if caption_check_incomplete:
            message += '部分片段的字幕检查未完成，请播放核对画面。'
        app.set_job(job_id, status='completed', progress=100, message=message,
                    completed_segments=completed, preview_url='/results/'+final.name,
                    download_url='/results/'+final.name, package_url='/results/'+pack.name,
                    saved_path=saved[0] if saved else '')
    except Exception as exc:
        app.set_job(job_id, status='failed', progress=0, message=str(exc), completed_segments=completed)


def handle(handler, app):
    import customers

    fields, files = handler.read_multipart()
    if fields is None:
        return handler.send_data(400, {'ok': False, 'message': '上传格式错误。'})
    try:
        layout = fields.get('photo_layout', 'single')
        resolution = fields.get('resolution', '768P')
        if resolution == '1080P':
            raise ValueError('1080P 单镜请使用单张照片和 4～30 秒的完整台词，通过单镜入口生成。')
        extra_photos = {field for field in files if field.startswith('shot_photo_')}
        if layout not in {'single', 'shots'} or (layout == 'single' and extra_photos):
            raise ValueError('请选择单张续拍或多张照片分镜。')
        photo_count = 1 + len(extra_photos) if layout == 'shots' else None
        segments = validate_segments(
            fields.get('segments'), app.is_writing_brief, photo_count=photo_count,
            allow_fast_speech=fields.get('fast_speech_confirmed') == '1',
        )
        if layout == 'shots' and extra_photos != {f'shot_photo_{n}' for n in range(2, photo_count + 1)}:
            raise ValueError('照片顺序不完整，请重新选择分镜照片。')
        request_id = fields.get('client_request_id', '')
        if request_id:
            if len(request_id) not in (32, 36):
                raise ValueError('多段口播请求编号无效。')
            try:
                job_id = 'series-' + uuid.UUID(request_id).hex
            except ValueError as exc:
                raise ValueError('多段口播请求编号无效。') from exc
        else:
            job_id = 'series-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
        ratio = fields.get('ratio', 'adaptive')
        performance = fields.get('performance', 'lively')
        background_motion = fields.get('background_motion', 'auto')
        actor_motion = fields.get('actor_motion', 'walk' if layout == 'shots' else 'present')
        if actor_motion not in {'present', 'walk', 'auto'}:
            raise ValueError('请选边走边说或原地讲述。')
        motion_notes = fields.get('motion_notes', '').strip()
        speech_notes = fields.get('speech_notes', '').strip()
        mode = fields.get('mode', 'original')
        if resolution not in {'768P', '2K'} or ratio not in {'adaptive', '9:16', '16:9', '1:1'} or performance not in {'lively', 'natural', 'steady'} or background_motion not in {'auto', 'subtle', 'still'} or mode not in {'original', 'background'} or len(motion_notes) > 200:
            raise ValueError('画质、比例或表现参数无效。')
        if background_motion == 'still':
            motion_notes = ''
        if len(speech_notes) > 400:
            raise ValueError('表达要求请控制在 400 字以内。')
        photo_item, voice_item = files.get('photo'), files.get('voice')
        if not photo_item or not photo_item[1] or not voice_item or not voice_item[1]:
            raise ValueError('请上传人物照片和参考声音。')
        for photo_field in ('photo', *extra_photos):
            filename, data = files[photo_field]
            if Path(filename).suffix.lower() in {'.heic', '.heif'}:
                from photo_upload import convert_heic_photo
                converted_name, converted_data, _, _ = convert_heic_photo(filename, data)
                files[photo_field] = (converted_name, converted_data)
        photo_item = files['photo']
        shot_items = None
        if layout == 'shots':
            if mode != 'original':
                raise ValueError('多照片分镜请上传各镜头最终使用的照片，并选择原图出片。')
            shot_items = [photo_item] + [files[f'shot_photo_{n}'] for n in range(2, photo_count + 1)]
            for n, item in enumerate(shot_items, 1):
                if not item[1] or Path(item[0]).suffix.lower() not in {'.jpg', '.jpeg', '.mpo', '.png', '.webp'}:
                    raise ValueError(f'第 {n} 镜请上传 JPG、PNG 或 WebP 照片。')
        prepared_photo = None
        if mode == 'background':
            name = fields.get('background_image', '')
            if not name or Path(name).name != name or '/' in name or '\\' in name:
                raise ValueError('请先导入并确认换背景图片。')
            prepared_photo = app.IMAGES / name
            if not prepared_photo.is_file():
                raise ValueError('确认过的背景图片不存在。')
        if not app.FFMPEG or not app.FFPROBE:
            raise ValueError('多段拼接需要完整 FFmpeg（含 ffprobe）。')
        folder = app.UPLOADS / job_id
        with _SUBMISSION_LOCK:
            import h3_history
            previous = app.JOBS.get(job_id) or h3_history.read(h3_history.receipt(app, job_id))
            if previous and request_id:
                return handler.send_data(200, {'ok': True, 'job_id': job_id, 'reused': True,
                                               'parts': previous['parts'], 'duration_request': previous['duration_request']})
            if folder.exists():
                raise customers.Error('这条任务之前已接收。请核对作品和已生成的片段，再决定是否重新制作。', 409)
            if resolution == '2K' and layout == 'single':
                raise ValueError('2K 单张照片最长 15 秒。超过 15 秒请上传多张照片分镜，每张 4～15 秒。')
            platform, key = customers.store_for(app).operator_h3_credentials()
            settings = {'platform': platform, 'resolution': resolution, 'ratio': ratio,
                        'performance': performance, 'background_motion': background_motion,
                        'motion_notes': motion_notes, 'speech_notes': speech_notes, 'actor_motion': actor_motion}
            photo_name = 'photo' + (prepared_photo.suffix if prepared_photo else Path(app.safe_name(photo_item[0])).suffix.lower())
            voice_name = 'voice' + Path(app.safe_name(voice_item[0])).suffix.lower()
            shot_paths = None
            # Publish the task directory only once both inputs have been written successfully.
            with tempfile.TemporaryDirectory(prefix='series-inputs-', dir=app.UPLOADS) as staging_dir:
                inputs = Path(staging_dir) / 'inputs'
                inputs.mkdir()
                if prepared_photo:
                    shutil.copyfile(prepared_photo, inputs / photo_name)
                else:
                    (inputs / photo_name).write_bytes(photo_item[1])
                if shot_items is not None:
                    from photo_motion import validate_h3_photo
                    names = [photo_name]
                    for n, (filename, data) in enumerate(shot_items[1:], 2):
                        name = f'photo-{n:02d}' + Path(filename).suffix.lower()
                        (inputs / name).write_bytes(data)
                        names.append(name)
                    for n, name in enumerate(names, 1):
                        try:
                            validate_h3_photo(inputs / name)
                        except (OSError, ValueError) as exc:
                            raise ValueError(f'第 {n} 镜：{exc}') from exc
                    shot_paths = [folder / name for name in names]
                from photo_upload import save_face_reference

                reference = save_face_reference(inputs, files.get('face_reference'))
                (inputs / voice_name).write_bytes(voice_item[1])
                reference = folder / reference.relative_to(inputs) if reference else None
                h3_history.record_inputs(inputs, segments=segments, settings=settings, voice=voice_name,
                                         photos=[p.name for p in shot_paths] if shot_paths else [photo_name],
                                         reference=reference.relative_to(folder).as_posix() if reference else '')
                inputs.rename(folder)
            details = {'parts': len(segments), 'duration_request': sum(s['duration'] for s in segments)}
            app.set_job(job_id, status='starting', progress=3, message=f'已接收 {len(segments)} 段台词，准备逐段生成…',
                        completed_segments=[], resolution=resolution, **details)
            options = {'shot_photos': shot_paths} if shot_paths else {}
            if reference is not None:
                options['face_reference_photo'] = reference
            thread = app.threading.Thread(target=run_series, args=(app, job_id, key, segments,
                                                                  folder / photo_name, folder / voice_name, settings),
                                          kwargs=options, daemon=True)
            try:
                thread.start()
            except RuntimeError:
                app.set_job(job_id, status='failed', progress=0, message='本机未能启动多段生成任务，请重试。')
        return handler.send_data(200, {'ok': True, 'job_id': job_id, **details})
    except customers.Error as exc:
        return handler.send_data(exc.status, {'ok': False, 'message': str(exc)})
    except (ValueError, OSError, KeyError) as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc)})
