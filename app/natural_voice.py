"""Natural voice catalog and queued narration; never falls back to system TTS."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import wave

import taskqueue
import cutvideo_voice
import matrix_voice

KIND = 'voice-natural'
SPEAKERS = {
    'Serena': ('温柔女声', '日常交流 · 轻柔亲切'),
    'Vivian': ('明快女声', '商品介绍 · 清亮有活力'),
    'Uncle_fu': ('沉稳男声', '品牌介绍 · 低稳温和'),
    'Dylan': ('亲切男声', '生活服务 · 自然爽朗'),
}
SPEAKERS.update({voice['id']: (voice['name'], '云端旁白') for voice in cutvideo_voice.references()})
CLOUD_SPEAKERS = {voice['id'] for voice in cutvideo_voice.references()}
MATRIX_VOICES = {
    item['id']: item for item in json.loads(
        (Path(__file__).parent / 'static/matrix-voices/manifest.json').read_text(encoding='utf-8')
    )['voices']
}
STYLE = {
    'natural': '像门店店员对熟客自然聊天，声音放松亲切，句子连贯，疑问句轻轻上扬，结尾自然收住。',
    'bright': '像向熟悉的顾客推荐商品，轻快、有一点笑意，重点词自然强调，情绪适度。',
    'steady': '像有经验的店主介绍真实商品或服务，稳重从容、真诚清楚，自然交流。',
    'happy': '见到喜欢的客人，带着发自内心的笑意说话。起音明亮，重点词轻轻上扬，笑意留在声音里。',
    'excited': '刚发现一件值得分享的事，开口略快，重音落在最令人惊喜的细节，句尾及时收住。保持原来的声线和清晰吐字。',
    'curious': '像带朋友发现眼前的小细节，开头稍轻，短暂停顿，疑问处自然扬起来，像等对方回应。',
    'warm': '像在当面招呼一位老朋友，声音温暖，开口轻一些，重要的词说清楚，结尾柔和地落下来。',
    'relaxed': '像傍晚坐下来和朋友闲聊，气息平稳，语速稍慢，词与词自然连着，句末松弛地收住。',
}
STYLE_NAMES = dict(natural='自然聊天', bright='轻快推荐', steady='稳重介绍', happy='开心带笑',
                   excited='兴奋惊喜', curious='好奇带逛', warm='温暖真诚', relaxed='松弛慢聊')
MAX_PERFORMANCE_LINES = 20
BASE_INSTRUCTION = ('用自然普通话说话。保留真实交流时的细微语气和句间停顿，'
                    '不要播音腔，不要逐字重读，不要夸张广告腔，不要刻意气泡音或长时间停顿。')


def runtime(app):
    configuration = Path(app.ROOT).parent/'natural-voice-runtime.json'
    if configuration.is_file():
        try:
            data = json.loads(configuration.read_text(encoding='utf-8'))
            python, model = Path(data['python']), Path(data['model'])
            if data.get('mode') == 'local-qwen' and python.is_file() and (model/'config.json').is_file() and (model/'model.safetensors').is_file():
                description = json.loads((model/'config.json').read_text(encoding='utf-8'))
                if description.get('tts_model_type')!='custom_voice' or description.get('tts_model_size')!='1b7':
                    return None
                return {'python':str(python), 'mode':'local-qwen', 'model':str(model)}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None  # A configured local engine must not silently send text online.
    if importlib.util.find_spec('gradio_client'):
        return {'python':sys.executable, 'mode':'online-demo'}
    directory = Path(app.ROOT).parent / '.voice-runtime'
    binary = directory / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    return {'python':str(binary), 'mode':'online-demo'} if binary.is_file() and (directory/'ready.json').is_file() else None


def validate_performance_lines(text, lines):
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_PERFORMANCE_LINES:
        raise ValueError(f'逐句语气最多支持 {MAX_PERFORMANCE_LINES} 句，请检查分句。')
    remaining = text.strip()
    clean = []
    for line in lines:
        if not isinstance(line, dict) or set(line) != {'text', 'style'}:
            raise ValueError('每句需要有台词和一种说话语气。')
        part, style = line['text'], line['style']
        if not isinstance(style, str) or style not in STYLE:
            raise ValueError('请选择列表中的逐句语气。')
        if not isinstance(part, str) or not part.strip() or not remaining.startswith(part.strip()):
            raise ValueError('分句与当前稿件不一致，请核对逐句台词。')
        part = part.strip()
        clean.append({'text': part, 'style': style})
        remaining = remaining[len(part):].lstrip()
    if remaining:
        raise ValueError('逐句台词没有覆盖完整原稿，请重新按句设置语气。')
    return clean


def validate(payload, *, matrix_enabled=False):
    if not isinstance(payload, dict):
        raise ValueError('请输入要生成的旁白。')
    text = payload.get('text')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise ValueError('旁白请填写1～500字，先用一两句试听。')
    speaker, style = payload.get('speaker', 'Serena'), payload.get('style', 'natural')
    if not isinstance(speaker, str) or not isinstance(style, str) or style not in STYLE:
        raise ValueError('请选择列表中的音色和说话方式。')
    if matrix_enabled and speaker in MATRIX_VOICES:
        if style != 'natural' or 'performance_lines' in payload:
            raise ValueError('矩阵参考音色按原样音朗读，请使用自然语气。')
    elif speaker not in SPEAKERS:
        raise ValueError('请选择列表中的音色。')
    result={'text':text.strip(),'speaker':speaker,'style':style}
    if 'performance_lines' in payload:
        if speaker in CLOUD_SPEAKERS:
            raise ValueError('逐句选择语气需要选用本机音色。')
        if 'lines' in payload:
            raise ValueError('请使用逐句语气或逐镜表演其中一种方式。')
        result['performance_lines'] = validate_performance_lines(result['text'], payload['performance_lines'])
    if 'lines' in payload:
        lines=payload['lines']
        if not isinstance(lines,list) or not lines or any(not isinstance(line,dict) or not isinstance(line.get('text'),str) or not line['text'].strip() or not isinstance(line.get('delivery'),str) or not 2<=len(line['delivery'])<=100 for line in lines) or ''.join(line['text'] for line in lines)!=result['text']:
            raise ValueError('台词已修改，请重新采用逐镜台词，或直接生成整段旁白。')
        result['lines']=[{'text':line['text'],'delivery':line['delivery']} for line in lines]
    return result


def cache_key(payload, mode='online-demo'):
    body = {'revision': 'qwen-natural-v1', 'mode':mode, **validate(payload)}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def audio_info(path):
    with wave.open(str(path), 'rb') as file:
        duration = file.getnframes()/file.getframerate()
        if not .2 <= duration <= 180:
            raise ValueError('旁白时长无效。')
        return duration, file.getframerate()


def public_result(payload, path, mode='online-demo'):
    duration, sample_rate = audio_info(path)
    return {'ok': True, 'url': '/results/'+path.name, 'duration': duration,
            'sample_rate': sample_rate, 'speaker': payload['speaker'],
            'voice_name': SPEAKERS[payload['speaker']][0], 'style': payload['style'],
            'text_hash': hashlib.sha256(payload['text'].encode()).hexdigest(),
            'engine': 'CutVideo 云端配音' if mode=='cutvideo-cloud' else 'Qwen3-TTS 1.7B · '+('本机自然音色' if mode=='local-qwen' else '在线体验音色')}


def line_timing(lines, lengths, duration, default_style):
    if (not isinstance(lengths, list) or len(lengths) != len(lines)
            or any(type(n) not in (float, int) or not 0 < n <= 180 for n in lengths)
            or abs(sum(lengths) - duration) > .01):
        raise ValueError('未取得各句实际发声时长，未采用这段声音。')
    cursor = 0.0
    timing = []
    for line, seconds in zip(lines, lengths):
        end = cursor + seconds
        timing.append({'start': round(cursor, 6), 'end': round(end, 6),
                       'style': line.get('style', default_style)})
        cursor = end
    return {'line_seconds': lengths, 'line_timings': timing}


def execute(app, job, payload):
    payload = validate(payload, matrix_enabled=True)
    if payload['speaker'] in MATRIX_VOICES:
        return matrix_voice.execute(app, job, payload)
    if payload['speaker'] in CLOUD_SPEAKERS:
        return cutvideo_voice.execute(app, job, payload)
    engine = runtime(app)
    if not engine:
        return {'ok': False, 'message': '自然配音组件尚未就绪，请按安装说明检查配置；已有录音仍可上传。'}
    output = Path(app.RESULTS)/('natural-'+cache_key(payload, engine['mode'])+'.wav')
    timings = output.with_suffix('.timing.json')
    lines = payload.get('performance_lines') or payload.get('lines')
    if lines and engine['mode']!='local-qwen':
        return {'ok':False,'message':'逐镜表演需要本机自然配音组件，可改用客户已录好的完整旁白。'}
    if output.is_file() and (not lines or timings.is_file()):
        try:
            result = public_result(payload, output, engine['mode'])
            if lines:
                saved = json.loads(timings.read_text(encoding='utf8'))
                result.update(line_timing(lines, saved['line_seconds'], result['duration'], payload['style']))
            return {**result, 'cached': True}
        except (KeyError, TypeError, OSError, ValueError, wave.Error):
            pass
    temporary = Path(app.RESULTS)/('natural-pending-'+uuid.uuid4().hex+'.wav')
    data = {**payload, **engine, 'output': str(temporary),
            'instruct': BASE_INSTRUCTION+STYLE[payload['style']]}
    timeout = 720 if engine['mode'] == 'local-qwen' else 240
    if 'performance_lines' in payload:
        # One model and one speaker per recording; only the direction changes between sentences.
        data['instruct'] = BASE_INSTRUCTION
        data['lines'] = [{'text': line['text'], 'delivery': STYLE[line['style']]} for line in lines]
        timeout = max(timeout, min(3600, 120 + 8 * len(payload['text']) + 10 * len(lines)))
    job.update(progress=15, message='正在生成自然旁白，请稍候；原有声音会保留。')
    env = {**os.environ, 'PYTHONUTF8': '1', 'HF_HUB_DISABLE_TELEMETRY': '1',
           'GRADIO_ANALYTICS_ENABLED': 'False'}
    try:
        result = subprocess.run([engine['python'], str(Path(__file__).with_name('natural_voice_worker.py'))],
            input=json.dumps(data, ensure_ascii=False), capture_output=True,
            text=True, encoding='utf-8', timeout=timeout, env=env)
        response = json.loads(result.stdout.strip().splitlines()[-1])
        if result.returncode or not response.get('ok'):
            message = str(response.get('message', ''))
            if engine['mode']=='local-qwen':
                raise ValueError('本机配音失败，原录音已保留。'+('显存不足，请关闭占用显卡的软件再试。' if 'out of memory' in message.lower() else '请检查本机语音模型和运行环境。'))
            if any(word in message.lower() for word in ('quota', 'exceed', 'limit')):
                raise ValueError('在线体验服务额度或排队已达上限，请稍后重试，也可继续上传客户旁白。')
            raise ValueError('在线配音暂时未成功，已保留原有旁白；请稍后重试。')
        duration,_=audio_info(temporary)
        extra={}
        if lines:
            extra = line_timing(lines, response.get('line_seconds'), duration, payload['style'])
            sidecar=temporary.with_suffix('.timing.json')
            sidecar.write_text(json.dumps(extra),encoding='utf8')
            os.replace(sidecar,timings)
        os.replace(temporary, output)
        return {**public_result(payload, output, engine['mode']),**extra}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'message': '配音等待超时，原旁白未替换；请稍后重试。'}
    except (ValueError, OSError, IndexError, wave.Error) as exc:
        return {'ok': False, 'message': str(exc)[:240]}
    finally:
        temporary.unlink(missing_ok=True)
        temporary.with_suffix('.timing.json').unlink(missing_ok=True)


def catalog(app):
    engine = runtime(app)
    local = engine and engine['mode']=='local-qwen'
    # Listing local voices should not require contacting a separate cloud service.
    cloud = {'connected':False, 'message':'选择云端音色后可检查连接。'}
    voices = []
    for key, (name, description) in SPEAKERS.items():
        is_cloud = key in CLOUD_SPEAKERS
        preview = '/static/reference-voices/'+key+'.wav' if is_cloud else '/static/voice-previews/'+key+'.wav'
        voices.append({'id':key, 'name':name, 'description':description,
                       'kind':'cloud' if is_cloud else 'narration',
                       'preview_url':preview if (Path(app.STATIC)/preview[len('/static/'):]).is_file() else None})
    matrix_ready, matrix_note = matrix_voice.availability(app)
    for key, item in MATRIX_VOICES.items():
        sample = Path(app.STATIC) / 'matrix-voices' / item['file']
        has_sample = sample.is_file()
        voices.append({'id':key, 'name':item['name'], 'kind':'matrix', 'system_voice':True,
                       'description':'混剪矩阵原样音 · 本机参考配音',
                       'ready':bool(matrix_ready and has_sample),
                       'availability_note':matrix_note if has_sample else '参考样音文件缺失。',
                       'preview_url':('/static/matrix-voices/'+item['file']) if has_sample else None})
    return {'ok':True, 'ready':bool(engine), 'mode':engine['mode'] if engine else 'unavailable',
            'default_speaker':'Serena', 'scene_timing':local, 'voices':voices, 'cloud':cloud,
            'performance_styles': STYLE_NAMES if local else {}, 'max_performance_lines': MAX_PERFORMANCE_LINES,
            'service_note':'本机自然配音，文案不上传；首次生成需加载模型，请先试听并确认读音。' if local else '在线体验音色，文案将发送至通义千问官方演示服务，可能排队；请先试听确认。'}


taskqueue.KINDS[KIND] = {'label': '自然旁白', 'concurrency': 1, 'retry': 0}
taskqueue.register(KIND, execute)


def handle(app, handler, path, payload=None):
    try:
        if path == '/api/natural-voice/connection' and handler.command == 'GET':
            return handler.send_data(200, {'ok':True, **cutvideo_voice.connection()})
        if path == '/api/natural-voice/catalog' and handler.command == 'GET':
            return handler.send_data(200, catalog(app))
        if path == '/api/natural-voice/generate' and handler.command == 'POST':
            clean = validate(payload, matrix_enabled=True)
            speaker = clean['speaker']
            if speaker in MATRIX_VOICES:
                available, note = matrix_voice.availability(app)
                if not available:
                    raise ValueError(note)
                if not (Path(app.STATIC) / 'matrix-voices' / MATRIX_VOICES[speaker]['file']).is_file():
                    raise ValueError('参考样音文件缺失。')
                voice_name = MATRIX_VOICES[speaker]['name']
            elif speaker in CLOUD_SPEAKERS:
                connected = cutvideo_voice.connection()
                if not connected['connected']:
                    raise ValueError(connected['message'])
                voice_name = SPEAKERS[speaker][0]
            else:
                engine = runtime(app)
                if not engine:
                    raise ValueError('自然配音组件尚未就绪，请按安装说明检查配置，或上传已有旁白。')
                if 'performance_lines' in clean and engine['mode'] != 'local-qwen':
                    raise ValueError('逐句选择语气需要本机自然配音组件。')
                voice_name = SPEAKERS[speaker][0]
            job = taskqueue.submit(app, KIND, clean, execute, title=voice_name+' · 自然旁白')
            return handler.send_data(200, {'ok': True, **job})
        return handler.send_data(404, {'ok': False, 'message': '配音接口不存在。'})
    except (ValueError, TypeError, OSError) as exc:
        return handler.send_data(400, {'ok': False, 'message': str(exc)[:240]})
