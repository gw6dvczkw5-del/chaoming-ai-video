"""Beijing Model Studio CosyVoice v3 Flash, with explicit submission boundaries."""
import base64
import http.client
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import wave

from customer_store import Error


MODEL = 'cosyvoice-v3-flash'
DEFAULT_VOICE = 'longanyang'
BASE = 'https://dashscope.aliyuncs.com'
TTS_PATH = '/api/v1/services/audio/tts/SpeechSynthesizer'
ENROLL_PATH = '/api/v1/services/audio/tts/customization'
TTS_URL = BASE + TTS_PATH
MAX_SAMPLE_BYTES = 10 * 1024 * 1024
MAX_OUTPUT_BYTES = 32 * 1024 * 1024
KEY_HINT = '请检查北京 API Key 的有效期及所属地域。'
WORKSPACE_HINT = '请核对北京业务空间及该账号在空间内的访问权限。'
ACCESS_HINT = '请核对百炼服务开通状态和模型授权。'
BILLING_HINT = '阿里云账号的计费状态限制了调用，请在费用与成本页面核对欠费及可用余额。'
ERROR_HINTS = {
    'Arrearage': BILLING_HINT, 'isv.OUT_OF_SERVICE': BILLING_HINT,
    'InvalidApiKey': KEY_HINT, 'invalid_api_key': KEY_HINT,
    'AccessDenied': ACCESS_HINT, 'access_denied': ACCESS_HINT,
    'Model.AccessDenied': ACCESS_HINT,
    'AccessDenied.Unpurchased': '当前账号尚未开通百炼服务。请由主账号或获授权的管理员登录百炼控制台，核对实名认证与开通状态。',
    'Workspace.AccessDenied': WORKSPACE_HINT, 'Endpoint.AccessDenied': WORKSPACE_HINT,
    'BailianGateway.Workspace.NotAuthorised': WORKSPACE_HINT,
    'BailianGateway.Team.NotAuthorised': '请核对百炼团队对当前账号的授权。',
    'AllocationQuota.FreeTierOnly': '请在百炼控制台核对免费额度及用完即停设置。',
    'Throttling.AllocationQuota': '请核对百炼服务额度。', 'Throttling.RateQuota': '请求频率已达上限，请稍后核对。',
    'ModelNotFound': '请核对目标模型及调用地域。', 'InvalidParameter': '请核对提交的参数和音频格式。',
}


def _base(workspace_id):
    if not workspace_id:
        return BASE
    if not isinstance(workspace_id, str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', workspace_id):
        raise Error('请填写北京地域的百炼业务空间 ID。')
    return 'https://' + workspace_id + '.cn-beijing.maas.aliyuncs.com'


def tts_url(workspace_id=''):
    return _base(workspace_id) + TTS_PATH


def _open(request, timeout):
    from customer_services import _NoRedirect
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


class RequestDenied(Error):
    """The provider explicitly refused this request before synthesis."""


def _provider_error(status, payload):
    # An error may echo the key, input or signed URL. Only return our own copy
    # and an exact, documented code on the allowlist.
    if isinstance(payload, dict):
        for detail in (payload, payload.get('error')):
            if not isinstance(detail, dict):
                continue
            code = detail.get('code')
            if isinstance(code, str) and code in ERROR_HINTS:
                hint = ERROR_HINTS[code]
                if code in ('AccessDenied', 'access_denied') and detail.get('message') == 'Access denied, please make sure your account is in good standing.':
                    hint = BILLING_HINT
                error = RequestDenied if status in (401, 403, 429) else Error
                return error(f'百炼返回 {code}（HTTP {status}）。{hint}', 502)
    return Error(f'语音接口返回 HTTP {status}，未取得可辨认的百炼错误码，请核对账号或连接记录。', 502)


def _post(key, url, model, inputs, before_send=None, timeout=65):
    if not isinstance(key, str) or not key.strip() or any(ord(c) < 33 or ord(c) > 126 for c in key):
        raise Error('北京百炼语音密钥尚未正确配置。', 409)
    data = json.dumps({'model': model, 'input': inputs}, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json',
                                                        'Authorization': 'Bearer ' + key})
    if before_send is not None:
        before_send()
    try:
        with _open(req, timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError()
        result = json.loads(raw)
        if isinstance(result, dict) and (result.get('code') or result.get('error')):
            raise _provider_error(200, result)
        if not isinstance(result, dict) or not isinstance(result.get('output'), dict):
            raise ValueError()
        return result['output']
    except urllib.error.HTTPError as exc:
        payload = None
        try:
            error_body = exc.read(16385)
            if len(error_body) <= 16384:
                payload = json.loads(error_body)
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            exc.close()
        raise _provider_error(exc.code, payload) from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Error('百炼语音接口的结果未能确认，请核对服务记录。', 502) from None


def check_key(key, *, workspace_id=''):
    """Validate access to Beijing enrollment without creating a voice or synthesizing."""
    result = _post(key, _base(workspace_id) + ENROLL_PATH, 'voice-enrollment',
                   {'action': 'list_voice', 'prefix': 'fangxin', 'page_size': 1, 'page_index': 0}, timeout=15)
    if not isinstance(result.get('voice_list'), list):
        raise Error('百炼未返回有效的音色列表。', 502)
    return True


def _checked_wav(path, *, sample=False):
    limit = MAX_SAMPLE_BYTES if sample else MAX_OUTPUT_BYTES
    message = ('声音参考须为 5～60 秒、至少 16kHz 的 16 位 PCM WAV，最大 10MB。'
               if sample else '云端结果不是完整、可播放的 WAV 语音，请核对本次任务。')
    try:
        if not 0 < path.stat().st_size <= limit:
            raise ValueError()
        with wave.open(str(path), 'rb') as wav:
            rate, frames = wav.getframerate(), wav.getnframes()
            if wav.getcomptype() != 'NONE' or wav.getsampwidth() != 2 or wav.getnchannels() not in (1, 2):
                raise ValueError()
            if rate <= 0 or frames <= 0:
                raise ValueError()
            if sample and (rate < 16000 or not 5 <= frames / rate <= 60):
                raise ValueError()
            if not sample and not .1 <= frames / rate <= 600:
                raise ValueError()
            wav.setpos(frames - 1)
            if len(wav.readframes(1)) != wav.getnchannels() * wav.getsampwidth():
                raise ValueError()
    except (OSError, EOFError, ValueError, wave.Error):
        raise Error(message, 400 if sample else 502) from None


def _valid_voice(voice):
    return isinstance(voice, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,255}', voice)


def enroll(key, sample_wav, mark_submitted, persist_remote, *, workspace_id=''):
    if not callable(mark_submitted) or not callable(persist_remote):
        raise Error('音色任务尚未准备好保存提交状态。', 409)
    sample = Path(sample_wav)
    _checked_wav(sample, sample=True)
    endpoint = _base(workspace_id) + ENROLL_PATH
    encoded = base64.b64encode(sample.read_bytes()).decode('ascii')
    response = _post(key, endpoint, 'voice-enrollment', {'action': 'create_voice', 'target_model': MODEL,
                     'prefix': 'fangxin', 'audio': 'data:audio/wav;base64,' + encoded,
                     'language_hints': ['zh'], 'max_prompt_audio_length': 20.0}, mark_submitted)
    voice = response.get('voice_id')
    if not _valid_voice(voice):
        raise Error('百炼未返回可核对的音色 ID，请检查本次复刻记录。', 502)
    persist_remote(voice)
    return wait_ready(key, voice, workspace_id=workspace_id)


def wait_ready(key, voice_id, *, workspace_id=''):
    """Check a saved enrollment without creating an additional voice or audio."""
    if not _valid_voice(voice_id):
        raise Error('缺少有效的百炼音色 ID，无法核对处理状态。')
    endpoint = _base(workspace_id) + ENROLL_PATH
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        details = _post(key, endpoint, 'voice-enrollment', {'action': 'query_voice', 'voice_id': voice_id}, timeout=20)
        if details.get('target_model') != MODEL:
            raise Error('百炼返回的专属音色与所选模型不匹配。', 502)
        if details.get('status') == 'OK':
            return voice_id
        if details.get('status') != 'DEPLOYING':
            raise Error('百炼尚未批准此音色，请按已保存的音色 ID 核对审核结果。', 502)
        time.sleep(2)
    raise Error('百炼仍在处理声音样本，已保存音色 ID，请核对后继续。', 502)


def _result_url(value):
    if not isinstance(value, str):
        raise Error('百炼未返回音频下载地址。', 502)
    try:
        url = urllib.parse.urlsplit(value)
        # The documented result is an expiring OSS URL, sometimes with an HTTP
        # scheme. Fetch the same signed resource using TLS and no credentials.
        if (url.scheme not in ('http', 'https') or url.username is not None or url.password is not None
                or url.port not in (None, 443) or not url.path.startswith('/')
                or not re.fullmatch(r'[a-z0-9-]+\.oss(?:-[a-z0-9-]+)?\.aliyuncs\.com', url.hostname or '')):
            raise ValueError()
        return url._replace(scheme='https', fragment='').geturl()
    except ValueError:
        raise Error('百炼返回了不支持的音频下载地址。', 502) from None


def synthesize(key, voice_id, text, output_wav, mark_submitted, *, speed=1.0, instruction='',
               workspace_id='', persist_result=None, language_hints=None, pronunciation=None):
    if not callable(mark_submitted):
        raise Error('旁白任务尚未准备好保存提交状态。', 409)
    if persist_result is not None and not callable(persist_result):
        raise Error('尚未准备好保存本次合成结果。', 409)
    if not _valid_voice(voice_id) or not isinstance(text, str) or not text.strip():
        raise Error('请选择可用音色并填写要朗读的台词。')
    if type(speed) not in (int, float) or not math.isfinite(speed) or not .5 <= speed <= 2:
        raise Error('百炼语速范围为 0.5～2。')
    inputs = {'text': text, 'voice': voice_id, 'format': 'wav', 'sample_rate': 24000, 'rate': speed}
    if instruction:
        inputs['instruction'] = instruction
    if language_hints:
        inputs['language_hints'] = list(language_hints)
    if pronunciation:
        entries = [{word: reading} for word, reading in pronunciation.items() if word in text]
        if entries:
            inputs['hot_fix'] = {'pronunciation': entries}
    output = _post(key, tts_url(workspace_id), MODEL, inputs, mark_submitted, timeout=120)
    if 'finish_reason' in output and output['finish_reason'] != 'stop':
        raise Error('百炼尚未返回完整的合成结果，请核对本次任务。', 502)
    audio = output.get('audio')
    url = _result_url(audio.get('url') if isinstance(audio, dict) else None)
    if persist_result is not None:
        persist_result(url)
    return download_result(url, output_wav)


_UNKNOWN_SIZES = {0, 0x7FFFF000, 0x7FFFFFFF, 0xFFFFFFFF}
_WAVE_GUID_TAIL = bytes.fromhex('00001000800000aa00389b71')


def _container(header):
    if header[:4] == b'RIFF' and header[8:12] == b'WAVE':
        return 'RIFF/WAVE'
    for signature, name in ((b'RF64', 'RF64'), (b'RIFX', 'RIFX'), (b'ID3', 'MP3'),
                            (b'OggS', 'Ogg'), (b'fLaC', 'FLAC'), (b'<', 'XML/HTML'), (b'{', 'JSON')):
        if header.lstrip().startswith(signature):
            return name
    return '未知'


def _normalize_result(source, destination, transport_complete):
    size = source.stat().st_size
    tag = 0
    stream_lengths = False
    with source.open('r+b') as handle:
        header = handle.read(12)
        container = _container(header)

        def invalid():
            format_tag = f'0x{tag:04x}' if tag else '未知'
            return Error(f'无法验证完整 WAV（容器 {container}，格式 {format_tag}，'
                         f'流式长度标记 {"有" if stream_lengths else "无"}，{size} 字节）。', 502)

        if container != 'RIFF/WAVE':
            raise invalid()
        riff_size = int.from_bytes(header[4:8], 'little')
        stream_lengths = riff_size in _UNKNOWN_SIZES
        pos = 12
        data_offset = data_size = rate = channels = align = bits = codec = 0
        data_stream = False
        while pos < size:
            handle.seek(pos)
            chunk = handle.read(8)
            if len(chunk) != 8:
                raise invalid()
            name, length = struct.unpack('<4sI', chunk)
            start = pos + 8
            if name == b'data':
                if data_offset or not tag:
                    raise invalid()
                data_offset = start
                # CosyVoice also emits this exact placeholder pair in its
                # canonical 44-byte, mono PCM16 24 kHz header.
                cosy_placeholder = ((riff_size, length) == (2147483583, 2147483547)
                                    and start == 44 and (tag, channels, bits, rate) == (1, 1, 16, 24000))
                data_stream = length in _UNKNOWN_SIZES or cosy_placeholder
                if data_stream:
                    # Some encoders use a sentinel for data and the correspondingly
                    # offset nominal RIFF size rather than a second sentinel.
                    stream_lengths = True
                    if riff_size == (length + start - 8) & 0xFFFFFFFF:
                        riff_size = size - 8
                    if not transport_complete:
                        raise invalid()
                    length = size - start
                data_size = length
            if length > size - start:
                raise invalid()
            if name == b'fmt ':
                if tag or length < 16:
                    raise invalid()
                fmt = handle.read(min(length, 40))
                tag, channels, rate, byte_rate, align, bits = struct.unpack_from('<HHIIHH', fmt)
                codec = tag
                if tag == 0xFFFE:
                    if (length < 40 or not 22 <= int.from_bytes(fmt[16:18], 'little') <= length - 18
                            or fmt[28:40] != _WAVE_GUID_TAIL):
                        raise invalid()
                    codec = int.from_bytes(fmt[24:28], 'little')
                supported_bits = {1: (8, 16, 24, 32), 3: (32, 64), 6: (8,), 7: (8,)}
                if (bits not in supported_bits.get(codec, ()) or channels not in (1, 2)
                        or not 8000 <= rate <= 96000 or align != channels * (bits // 8)
                        or byte_rate != rate * align):
                    raise invalid()
            pos = start + length
            if pos < size:
                pos += length & 1
        if (riff_size not in _UNKNOWN_SIZES and riff_size != size - 8
                or not data_size or data_size % align or not .1 <= data_size / (rate * align) <= 600):
            raise invalid()
        if stream_lengths:
            handle.seek(4)
            handle.write(struct.pack('<I', size - 8))
        if data_stream:
            handle.seek(data_offset - 4)
            handle.write(struct.pack('<I', data_size))

    if tag == 1 and bits == 16 and not stream_lengths:
        _checked_wav(source)
        return source
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise Error('此种 WAV 编码需要本机 FFmpeg 转为标准 PCM，请检查工作台媒体组件。', 502)
    try:
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-err_detect', 'explode',
                        '-protocol_whitelist', 'file,pipe', '-f', 'wav', '-i', str(source),
                        '-map', '0:a:0', '-map_metadata', '-1', '-c:a', 'pcm_s16le',
                        '-y', str(destination)], check=True, capture_output=True, timeout=90)
        _checked_wav(destination)
        with wave.open(str(destination), 'rb') as decoded:
            if (decoded.getnchannels() != channels or decoded.getframerate() != rate
                    or decoded.getnframes() != data_size // align):
                raise invalid()
    except (subprocess.SubprocessError, OSError, EOFError, wave.Error):
        raise invalid() from None
    return destination


def download_result(url, output_wav):
    """Fetch a retained signed result without a key or a new synthesis request."""
    request = urllib.request.Request(_result_url(url))
    target = Path(output_wav)
    try:
        with tempfile.TemporaryDirectory(dir=target.parent, prefix='.cosy-') as directory:
            source = Path(directory) / 'response.wav'
            with _open(request, 60) as response, source.open('wb') as handle:
                headers = getattr(response, 'headers', {})
                declared = headers.get('Content-Length')
                if declared is not None and (not re.fullmatch(r'[0-9]{1,12}', declared)
                                             or not 0 < int(declared) <= MAX_OUTPUT_BYTES):
                    raise Error('百炼的音频响应长度无效。', 502)
                if getattr(response, 'status', 200) != 200 or headers.get('Content-Range'):
                    raise Error('百炼只返回了部分音频，请重新下载本次结果。', 502)
                total = 0
                while chunk := response.read(64 * 1024):
                    total += len(chunk)
                    if total > MAX_OUTPUT_BYTES:
                        raise Error('百炼的音频结果超过本次可接收大小。', 502)
                    handle.write(chunk)
                if declared is not None and total != int(declared):
                    raise Error(f'百炼下载中断，音频长度不完整（收到 {total}，预期 {int(declared)} 字节）。', 502)
                transport_complete = declared is not None or getattr(response, 'chunked', False)
            ready = _normalize_result(source, Path(directory) / 'decoded.wav', transport_complete)
            os.replace(ready, target)
    except (OSError, http.client.HTTPException):
        raise Error('百炼已返回生成结果，但音频未能完整保存，请核对本次结果下载状态。', 502) from None
    return target
