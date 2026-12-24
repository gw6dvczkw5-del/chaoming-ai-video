"""Local merchant edit: preserve narration, insert original footage, keep edit assets."""
import json
import math
import shutil
import subprocess
import time
import uuid
from pathlib import Path

VIDEO_EXTENSIONS = {'.mp4', '.mov', '.webm', '.mkv', '.m4v'}

def run(args, cwd=None, timeout=600):
    """Run a local media command and preserve binary output such as RGB frames."""
    try:
        result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout,
                                stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ValueError('素材处理超时，请检查文件后重试。') from None
    except OSError:
        raise ValueError('无法运行媒体工具，请检查 FFmpeg 和 ffprobe 配置。') from None
    if result.returncode:
        raise ValueError('素材解码或合成失败，请使用可正常播放的 MP4 / MOV 视频。')
    return result.stdout

def probe(path, ffprobe):
    if not ffprobe:
        raise ValueError('实拍合成需要 ffprobe，请安装完整 FFmpeg 或设置 FFPROBE_PATH。')
    data = json.loads(run([ffprobe, '-v', 'error', '-protocol_whitelist', 'file',
                           '-show_streams', '-show_format', '-of', 'json', str(path)], timeout=30))
    stream = next((s for s in data.get('streams', []) if s.get('codec_type') == 'video'
                   and not s.get('disposition', {}).get('attached_pic')), None)
    if not stream:
        raise ValueError('文件中没有可用的视频画面。')
    duration = stream.get('duration')
    if duration in (None, '', 'N/A'):
        duration = data.get('format', {}).get('duration')
    duration = float(duration or 0)
    width, height = int(stream.get('width', 0)), int(stream.get('height', 0))
    rotation = float(stream.get('tags', {}).get('rotate', 0))
    for side in stream.get('side_data_list', []):
        rotation = float(side.get('rotation', rotation))
    if round(rotation) % 180:
        width, height = height, width
    if not math.isfinite(duration) or duration <= 0 or min(width, height) < 2:
        raise ValueError('无法识别素材时长或尺寸。')
    return duration, width, height, any(s.get('codec_type') == 'audio' for s in data['streams'])

def plan(duration, count, start, shot_duration):
    if not all(math.isfinite(n) for n in (duration, start, shot_duration)):
        raise ValueError('时间必须是有效数字。')
    if not 1 <= count <= 3 or not 0.5 <= shot_duration <= 20 or start < 1:
        raise ValueError('选 1～3 段实拍；每段 0.5～20 秒，插入位置至少为第 1 秒。')
    end = start + count * shot_duration
    if end > duration - 1:
        raise ValueError('实拍总时长过长，请缩短每段时长或提前插入；开头和结尾各保留至少 1 秒人物画面。')
    shots = [{'kind': 'speaker', 'start': 0, 'source_start': 0, 'duration': start}]
    shots += [{'kind': 'real', 'index': i, 'start': start + i * shot_duration,
               'source_start': 0, 'duration': shot_duration} for i in range(count)]
    shots.append({'kind': 'speaker', 'start': end, 'source_start': end, 'duration': duration-end})
    return shots

def compose(folder, source, clips, start, shot_duration, facts, ffmpeg, ffprobe, progress=lambda *a: None):
    if not ffmpeg:
        raise ValueError('没有找到 FFmpeg，无法合成实拍视频。')
    duration, width, height, audio = probe(source, ffprobe)
    if not 4 <= duration <= 180:
        raise ValueError('口播视频须为 4～180 秒。')
    if not audio:
        raise ValueError('口播视频没有音轨，请上传包含人声的视频。')
    shots = plan(duration, len(clips), start, shot_duration)
    for clip in clips:
        clip_duration, *_ = probe(clip, ffprobe)
        if clip_duration + 0.03 < shot_duration:
            raise ValueError('实拍素材短于设定的每段时长，请缩短时长或更换素材；不会自动循环或冻结画面。')
    scale = min(1, 1920/max(width, height))
    width, height = max(2, int(width*scale)//2*2), max(2, int(height*scale)//2*2)
    for index, shot in enumerate(shots):
        original = source if shot['kind'] == 'speaker' else clips[shot['index']]
        segment = folder / f'cut-{index+1:02d}.mp4'
        shot['source'] = original.name
        shot['file'] = segment.name
        # Contain the whole product image: no automatic cropping, stretching or looping.
        vf = f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p'
        run([ffmpeg, '-v', 'error', '-nostdin', '-protocol_whitelist', 'file',
             '-ss', str(shot['source_start']), '-i', str(original), '-t', str(shot['duration']),
             '-map', '0:V:0', '-an', '-vf', vf, '-c:v', 'libx264', '-preset', 'fast', '-crf', '19', str(segment)])
        progress(10 + int(65*(index+1)/len(shots)), f'已处理 {index+1}/{len(shots)} 个镜头')
    (folder / 'cuts.txt').write_text(''.join(f"file '{s['file']}'\n" for s in shots), encoding='utf-8')
    narration = folder / 'narration.m4a'
    run([ffmpeg, '-v', 'error', '-nostdin', '-protocol_whitelist', 'file', '-i', str(source),
         '-map', '0:a:0', '-vn', '-t', str(duration), '-c:a', 'aac', '-b:a', '192k', str(narration)])
    output = folder / 'merchant-final.mp4'
    run([ffmpeg, '-v', 'error', '-nostdin', '-f', 'concat', '-safe', '1', '-i', str(folder/'cuts.txt'),
         '-i', str(narration), '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', '-t', str(duration),
         '-movflags', '+faststart', str(output)])
    manifest = {'version': 1, 'duration': duration, 'width': width, 'height': height,
                'shots': shots, 'audio': narration.name, 'merchant': facts,
                'note': '原口播音轨连续保留；实拍原声静音。资料为剪辑备份，不是已验证的剪映草稿。'}
    (folder/'edit.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    text = '\n'.join(f'{k}：{v}' for k, v in facts.items() if str(v).strip())
    (folder/'商家信息.txt').write_text(text + '\n\n店名、地址、价格条件请核对后添加为剪映独立文字轨。\n', encoding='utf-8')
    (folder/'剪辑说明.txt').write_text('merchant-final.mp4 为预览成片。cut-*.mp4 是无声独立镜头，narration.m4a 是连续的口播原音轨。\n导入剪映时按镜头编号顺序排列，音轨从 0 秒开始；参考 edit.json 调整。商家信息作为独立文字轨添加，不自动生成或猜测字幕时间。\n素材音轨如果原本混有音乐，当前并未分离出纯人声。\n此资料包不是剪映原生草稿。\n', encoding='utf-8')
    return output

def handle(handler, app):
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        length = 0
    if not 0 < length <= 350 * 1024 * 1024:
        handler.close_connection = True
        return handler.send_data(413 if length > 0 else 400,
                                 {'ok': False, 'message': '请上传文件，单次请求最多 350 MB。'})
    fields, files = handler.read_multipart()
    if fields is None:
        return handler.send_data(400, {'ok': False, 'message': '上传格式错误'})
    try:
        if files.keys() - {'source', 'clip0', 'clip1', 'clip2'}:
            raise ValueError('请提供一段口播和 1～3 段实拍。')
        start = float(fields.get('insert_start', '3'))
        seconds = float(fields.get('shot_duration', '2'))
        if not math.isfinite(start) or not math.isfinite(seconds):
            raise ValueError('时间必须是有效数字。')
        facts = json.loads(fields.get('merchant_facts', '{}'))
        if not isinstance(facts, dict) or len(facts) > 20 or any(not isinstance(k, str) or not isinstance(v, str) or len(k)>60 or len(v)>2000 for k,v in facts.items()):
            raise ValueError('商家资料格式不正确。')
        uploaded = [files[f'clip{i}'] for i in range(3) if f'clip{i}' in files and files[f'clip{i}'][1]]
        if not uploaded:
            raise ValueError('请至少选择一段真实门店、商品或服务视频。')
        existing = fields.get('source_name', '')
        item = files.get('source')
        if item and existing:
            raise ValueError('请只选择一种口播视频来源。')
        if not item:
            if not existing or Path(existing).name != existing or any(
                    ch in existing for ch in ('/', '\\', ':', '\0')):
                raise ValueError('请选择已生成的口播或上传口播视频。')
            existing_path = app.RESULTS / existing
            if (existing_path.suffix.lower() not in VIDEO_EXTENSIONS
                    or existing_path.is_symlink() or not existing_path.is_file()
                    or existing_path.resolve().parent != app.RESULTS.resolve()):
                raise ValueError('原口播不存在，请重新选择。')
        all_files = uploaded + ([item] if item else [])
        if any(Path(name).suffix.lower() not in VIDEO_EXTENSIONS or not blob for name, blob in all_files):
            raise ValueError('请选择 MP4、MOV、WEBM、MKV 或 M4V 视频。')
        if not app.FFMPEG or not app.FFPROBE:
            raise ValueError('实拍合成需要完整 FFmpeg（含 ffprobe）。')
        job_id = 'merchant-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
        folder = app.UPLOADS / job_id
        folder.mkdir()
        source = folder / ('speaker' + (Path(item[0]).suffix.lower() if item else existing_path.suffix.lower()))
        if item:
            source.write_bytes(item[1])
        else:
            shutil.copyfile(existing_path, source)
        clips = []
        for index, (name, blob) in enumerate(uploaded):
            path = folder / (f'real-{index+1}' + Path(name).suffix.lower())
            path.write_bytes(blob)
            clips.append(path)
        app.set_job(job_id, status='editing', progress=1, message='正在本机检查并合成实拍素材…')
        def work():
            try:
                output = compose(folder, source, clips, start, seconds, facts, app.FFMPEG, app.FFPROBE,
                                 lambda n, text: app.set_job(job_id, progress=n, message=text))
                result = app.RESULTS / (job_id + '.mp4')
                shutil.copyfile(output, result)
                package = Path(shutil.make_archive(str(app.RESULTS/job_id), 'zip', folder))
                saved = app.export_video(result)
                if saved:
                    try:
                        shutil.copyfile(package, Path(saved[0]).with_suffix('.zip'))
                    except OSError:
                        pass
                app.set_job(job_id, status='completed', progress=100, message='实拍合成完成，口播声音连续保留。',
                            preview_url='/results/'+result.name, download_url='/results/'+result.name,
                            package_url='/results/'+package.name, saved_path=saved[0] if saved else '')
            except ValueError as exc:
                app.set_job(job_id, status='failed', progress=0, message=str(exc))
            except Exception:
                app.set_job(job_id, status='failed', progress=0,
                            message='本机合成或打包失败，请检查媒体工具和磁盘可用空间。')
        app.threading.Thread(target=work, daemon=True).start()
        return handler.send_data(200, {'ok': True, 'job_id': job_id})
    except OSError:
        return handler.send_data(500, {'ok': False, 'message': '无法保存素材，请检查本机目录及可用空间。'})
    except ValueError as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc)})
