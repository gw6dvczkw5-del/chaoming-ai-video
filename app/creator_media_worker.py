"""Optional media engines in the Python environment that owns them (no network model download)."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


CAPTION_STOPS = ('。', '！', '？', '，', ',', '.', '!', '?')


def short_caption_ending(words, index):
    """Keep a tightly spoken Chinese ending with the line at the length limit."""
    boundary = words[index].end
    previous_end = boundary
    tail = ''
    for following in words[index + 1:index + 4]:
        if following.start - previous_end > .12 or following.end - boundary > .5:
            return False
        tail += following.word.strip()
        if not re.fullmatch(r'[\u3400-\u9fff]{0,2}[。！？，,.!?]?', tail):
            return False
        if tail.endswith(CAPTION_STOPS):
            return True
        previous_end = following.end
    return bool(tail) and index + 3 >= len(words) - 1


def configured_asr(request,config=None):
    """Reuse the already configured local engine from the legacy Windows route.

    The server may have cached Windows-only capabilities before a local model was
    configured. This per-request worker can use the existing complete model now,
    without changing process credentials, downloading a model or restarting it.
    """
    config=Path(config) if config is not None else Path(__file__).resolve().parent.parent/'promo-script-runtime.json'
    if not config.is_file():return None
    data=json.loads(config.read_text(encoding='utf-8'))
    python,model=Path(data.get('asr_python','')),Path(data.get('asr_model',''))
    if not python.is_file() or not all((model/name).is_file() for name in ('model.bin','config.json','tokenizer.json','vocabulary.txt')) or (model/'model.bin').stat().st_size<10000000:
        raise ValueError('已配置的本机语音识别模型不完整，请检查运行配置。')
    parent=Path(request['_request']);source=parent.with_name(parent.stem+'-local-asr.json');output=parent.with_name(parent.stem+'-local-asr-result.json')
    source.write_text(json.dumps({'action':'asr','input':request['input'],'model':str(model)},ensure_ascii=False),encoding='utf-8')
    process=subprocess.run([str(python),str(Path(__file__).resolve()),str(source),str(output)],capture_output=True,timeout=900)
    if process.returncode or not output.is_file():raise ValueError('本机旁白字幕识别失败，请检查模型环境。')
    result=json.loads(output.read_text(encoding='utf-8'))
    if not result.get('ok'):raise ValueError('本机旁白字幕识别失败，请检查模型环境。')
    return result


def transcribe_batch(request):
    """One isolated process per customer's job; load at most one shared model.

    Gate each clip with the same conservative VAD threshold used by transcribe.
    Unclear/absent speech remains evidence metadata, never invented narration.
    """
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import get_speech_timestamps
    inputs=request.get('inputs',[])
    if not isinstance(inputs,list) or not inputs:
        raise ValueError('人声批处理输入无效。')
    model=None;items=[];loads=0;load_failed=False;started=time.perf_counter()
    for index,path in enumerate(inputs):
        try:
            audio=decode_audio(path,sampling_rate=16000)
            if not get_speech_timestamps(audio,sampling_rate=16000):
                items.append({'index':index,'status':'no_speech','text':''});continue
            if load_failed:
                items.append({'index':index,'status':'unrecognized','text':''});continue
            if model is None:
                try:model=WhisperModel(request['model'],device='cpu',compute_type='int8',local_files_only=True,cpu_threads=4)
                except Exception:
                    load_failed=True;raise
                loads+=1
            segments,_=model.transcribe(audio,language='zh',beam_size=5,vad_filter=True,word_timestamps=False)
            text=''.join(segment.text.strip() for segment in segments).strip()[:2000]
            items.append({'index':index,'status':'transcribed' if text else 'unrecognized','text':text})
        except Exception:
            items.append({'index':index,'status':'unrecognized','text':''})
    return {'ok':True,'items':items,'model_loads':loads,'seconds':round(time.perf_counter()-started,3)}


def execute(request):
    if request['action'] == 'asr_batch':
        return transcribe_batch(request)
    if request['action'] == 'asr_windows':
        local=configured_asr(request)
        if local is not None:return local
        script = r'''
Add-Type -AssemblyName System.Speech
$p = Get-Content -LiteralPath $env:FX_SPEECH_INPUT -Raw -Encoding UTF8 | ConvertFrom-Json
$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine ([System.Globalization.CultureInfo]::GetCultureInfo('zh-CN'))
try {
  $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $r.SetInputToWaveFile([string]$p.input)
  $items = New-Object System.Collections.Generic.List[object]
  while ($true) {
    try { $hit = $r.Recognize() } catch { if ($items.Count -gt 0 -and $_.Exception.InnerException -is [System.InvalidOperationException] -and $r.AudioState -eq [System.Speech.Recognition.AudioState]::Stopped) { break } else { throw } }
    if ($null -eq $hit) { break }
    if ($hit.Text) {
      $start = $hit.Audio.AudioPosition.TotalSeconds
      $end = $start + $hit.Audio.Duration.TotalSeconds
      if ($end -gt $start) { $items.Add(@{start=[Math]::Round($start,3);end=[Math]::Round($end,3);text=$hit.Text}) }
    }
  }
  $output = @{ok=$true;cues=@($items.ToArray());basis='Windows本机中文语音识别；需试听校对'} | ConvertTo-Json -Depth 5
  [System.IO.File]::WriteAllText([string]$p.output, $output, (New-Object System.Text.UTF8Encoding($false)))
} finally { $r.Dispose() }
'''
        env=os.environ.copy();env['FX_SPEECH_INPUT']=request['_request']
        p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=env,capture_output=True,timeout=600)
        if p.returncode or not Path(request['output']).exists():raise ValueError('Windows中文识别失败，请导入SRT或手动校对时间表。')
        return json.loads(Path(request['output']).read_text(encoding='utf-8-sig'))
    if request['action'] == 'tts_local':
        script = r'''
Add-Type -AssemblyName System.Speech
$p = Get-Content -LiteralPath $env:FX_SPEECH_INPUT -Raw -Encoding UTF8 | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $s.SelectVoice('Microsoft Huihui Desktop')
  $s.Rate = [int]$p.rate
  $s.SetOutputToWaveFile([string]$p.output)
  $s.Speak([string]$p.text)
} finally { $s.Dispose() }
'''
        env = os.environ.copy(); env['FX_SPEECH_INPUT'] = request['_request']
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], env=env, capture_output=True, timeout=180)
        if result.returncode or not Path(request['output']).is_file():
            raise ValueError('本机中文音色不可用，请上传客户录音或使用MiniMax语音。')
        return {'ok': True, 'engine': 'Windows中文音色（非客户克隆）'}
    if request['action'] == 'asr':
        from faster_whisper import WhisperModel
        model = WhisperModel(request['model'], device='cpu', compute_type='int8', local_files_only=True, cpu_threads=4)
        segments, info = model.transcribe(request['input'], language='zh', beam_size=5, vad_filter=True, word_timestamps=True)
        cues = []
        timings = []
        # Same indices as cues. Only send alphanumeric lengths and measured
        # word intervals, never a second copy of the transcript.
        def append_cue(text, start, end, words):
            if not text.strip() or end <= start:
                return
            cues.append({'start': round(start,3), 'end': round(end,3), 'text': text.strip()})
            if request.get('promo_word_times') is True:
                timings.append([[sum(ch.isalnum() for ch in w.word), round(w.start,3), round(w.end,3)]
                                for w in words if any(ch.isalnum() for ch in w.word)])
        for segment in segments:
            words = segment.words or []
            text = ''; start = None; end = None; first = 0
            for index, word in enumerate(words):
                if start is None: start = word.start
                text += word.word; end = word.end
                if text.endswith(CAPTION_STOPS) or (len(text) >= 14 and not short_caption_ending(words, index)):
                    append_cue(text, start, end, words[first:index+1])
                    text = ''; start = None; first = index + 1
            if start is not None:
                append_cue(text, start, end, words[first:])
            if not words and segment.text.strip():
                append_cue(segment.text, segment.start, segment.end, [])
        result = {'ok': True, 'cues': cues, 'duration': info.duration, 'basis': '本机Whisper实际语音识别；请试听校对'}
        if timings and sum(map(len, timings)) <= 1500:
            result['promo_word_times'] = timings
        return result
    raise ValueError('不支持的媒体操作。')


if __name__ == '__main__':
    source = Path(sys.argv[1]); result_path = Path(sys.argv[2])
    try:
        data = json.loads(source.read_text(encoding='utf-8')); data['_request'] = str(source)
        result = execute(data)
    except Exception as exc:
        result = {'ok': False, 'message': str(exc)[:300]}
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
