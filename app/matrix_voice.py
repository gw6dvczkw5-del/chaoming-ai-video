"""Offline synthesis using the nine imported system voice references."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import wave


VOICE_IDS = tuple(f'matrix-{index:02d}' for index in range(1,10))
_cache_lock = threading.Lock()


def _runtime(app):
    path = Path(app.ROOT).parent / 'natural-voice-runtime.json'
    settings = json.loads(path.read_text(encoding='utf-8-sig'))
    python = Path(settings['python'])
    model = Path(settings['matrix_base_model'])
    weights = model / 'model.safetensors'
    if (settings.get('mode') != 'local-qwen' or not python.is_file() or not weights.is_file()
            or not (model / 'speech_tokenizer' / 'model.safetensors').is_file()
            or json.loads((model/'config.json').read_text(encoding='utf-8')).get('tts_model_type') != 'base'):
        raise ValueError('本地参考音色模型未配置完整。')
    return str(python), str(model), [weights.stat().st_size, weights.stat().st_mtime_ns]


def availability(app):
    try:
        _runtime(app)
    except (OSError, ValueError, TypeError, KeyError):
        return False, '尚未配置本机 Qwen3-TTS Base 参考音色组件。'
    return True, '使用本机参考音合成新台词。'


def reference_pair(app, speaker):
    if speaker not in VOICE_IDS:
        raise ValueError('请选择可用的系统音色。')
    clip = Path(app.STATIC).parent / 'matrix-voice-prompts' / (speaker+'.wav')
    if not clip.is_file() or not clip.with_suffix('.txt').is_file():
        clip = Path(app.STATIC) / 'matrix-voices' / (speaker+'.wav')
    if not clip.is_file():
        raise ValueError('尚未安装所选声音的参考样音。')
    text_path = clip.with_suffix('.txt')
    transcript = text_path.read_text(encoding='utf-8-sig').strip() if text_path.is_file() else ''
    if len(transcript) > 300:
        raise ValueError('参考样音文字与长度不符，请检查音色资源。')
    return clip, transcript


def _result(output, seconds, payload, names, lines):
    with wave.open(str(output), 'rb') as audio:
        rate = audio.getframerate()
        duration = audio.getnframes()/rate
        if audio.getnchannels() != 1 or rate != 24000 or not .2 <= duration <= 180:
            raise ValueError('本机生成的旁白格式或时长无效。')
    from natural_voice import line_timing
    timings = line_timing([{'text':line} for line in lines], seconds, duration, 'natural')
    return {'ok':True, 'url':'/results/'+output.name, 'duration':duration, 'sample_rate':rate,
            'speaker':payload['speaker'], 'voice_name':names[payload['speaker']]['name'], 'style':'natural',
            'text_hash':hashlib.sha256(payload['text'].encode()).hexdigest(),
            'engine':'Qwen3-TTS Base · 本地参考音色', **timings}


def execute(app, job, payload):
    from natural_voice import MATRIX_VOICES
    speaker = payload.get('speaker')
    if speaker not in VOICE_IDS or payload.get('style','natural') != 'natural' or 'performance_lines' in payload:
        return {'ok':False, 'message':'这款参考音色仅支持原样音的自然表达。'}
    try:
        python, model, model_version = _runtime(app)
        reference, transcript = reference_pair(app,speaker)
        lines = [item['text'] for item in payload['lines']] if payload.get('lines') else [payload['text']]
        if (not lines or ''.join(lines)!=payload['text'] or
                not 1 <= len(payload['text'].strip()) <= 500 or any(not line.strip() for line in lines)):
            raise ValueError('请核对旁白台词和分句。')
        key_data = ['matrix-base-v1',model,model_version,speaker,
                    hashlib.sha256(reference.read_bytes()).hexdigest(),transcript,lines]
        digest = hashlib.sha256(json.dumps(key_data,ensure_ascii=False).encode()).hexdigest()
        results = Path(app.RESULTS)
        results.mkdir(parents=True,exist_ok=True)
        output = results / ('matrix-voice-'+digest+'.wav')
        timing = output.with_suffix('.timing.json')
        with _cache_lock:
            if output.is_file() and timing.is_file():
                try:
                    seconds = json.loads(timing.read_text(encoding='utf-8'))
                    return {**_result(output,seconds,payload,MATRIX_VOICES,lines),'cached':True}
                except (OSError,ValueError,TypeError,EOFError,wave.Error):
                    pass
            job.update(progress=15,message='正在本机按所选系统音色配音。')
            with tempfile.TemporaryDirectory(dir=results,prefix='matrix-pending-') as folder:
                generated = Path(folder)/output.name
                request = dict(reference=str(reference),transcript=transcript,lines=lines,
                               model=model,output=str(generated))
                worker = Path(__file__).with_name('matrix_voice_worker.py')
                proc = subprocess.run([python,str(worker)],input=json.dumps(request),capture_output=True,
                                      text=True,encoding='utf-8',errors='replace',
                                      timeout=180+8*len(payload['text']),
                                      env={**os.environ,'PYTHONUTF8':'1','HF_HUB_OFFLINE':'1',
                                           'TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1'})
                response = json.loads(proc.stdout.splitlines()[-1]) if proc.stdout.strip() else {}
                if proc.returncode or not response.get('ok'):
                    detail = response.get('message','').lower()
                    if 'out of memory' in detail:
                        raise ValueError('显存不足，请关闭占用显卡的软件后重试。')
                    raise ValueError('本地参考音色生成失败，请检查显卡、模型及参考样音。')
                seconds = response['line_seconds']
                result = _result(generated,seconds,payload,MATRIX_VOICES,lines)
                timing_temp = Path(folder)/timing.name
                timing_temp.write_text(json.dumps(seconds),encoding='utf-8')
                timing_temp.replace(timing)
                generated.replace(output)
                return result
    except subprocess.TimeoutExpired:
        return {'ok':False,'message':'本机配音超时，请稍后再试。'}
    except (KeyError,TypeError,ValueError,OSError,EOFError,wave.Error) as exc:
        if isinstance(exc,(OSError,KeyError,TypeError)):
            return {'ok':False,'message':'请检查本地参考音色的运行配置及样音。'}
        return {'ok':False,'message':str(exc)[:200]}
