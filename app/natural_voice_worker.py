"""Small, isolated client for Qwen's public CustomVoice demonstration service."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import wave


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    payload = json.load(sys.stdin)
    output = Path(payload['output'])
    if payload.get('mode') == 'local-qwen':
        os.environ['HF_HUB_OFFLINE']='1'
        os.environ['TRANSFORMERS_OFFLINE']='1'
        with contextlib.redirect_stdout(sys.stderr):
            import torch
            import soundfile as sf
            from qwen_tts import Qwen3TTSModel
            if not torch.cuda.is_available():
                raise RuntimeError('CUDA is unavailable')
            torch.set_num_threads(4)
            model = Qwen3TTSModel.from_pretrained(payload['model'], device_map='cuda:0',
                dtype=torch.bfloat16, attn_implementation='sdpa', low_cpu_mem_usage=True)
            lines = payload.get('lines') or [{'text':payload['text'],'delivery':''}]
            line_seconds = []
            with torch.inference_mode(), contextlib.ExitStack() as stack:
                writer = None
                for line in lines:
                    instruction = payload['instruct'] + line['delivery']
                    waves, rate = model.generate_custom_voice(text=line['text'], language='Chinese',
                        speaker=payload['speaker'], instruct=instruction, max_new_tokens=2048)
                    if writer is None:
                        writer = stack.enter_context(sf.SoundFile(str(output), mode='w', samplerate=rate, channels=1, subtype='PCM_16'))
                    if rate != writer.samplerate:
                        raise ValueError('Inconsistent sample rate')
                    writer.write(waves[0])
                    line_seconds.append(len(waves[0])/rate)
        with wave.open(str(output), 'rb') as audio:
            duration = audio.getnframes()/audio.getframerate()
        if not .2 <= duration <= 180:
            raise ValueError('Generated audio duration is invalid')
        print(json.dumps({'ok':True,'duration':duration,'sample_rate':rate,'line_seconds':line_seconds}))
        return
    from gradio_client import Client
    with tempfile.TemporaryDirectory(prefix='fx-natural-voice-') as temp:
        downloads = Path(temp) / 'downloads'
        with contextlib.redirect_stdout(sys.stderr):
            client = Client('Qwen/Qwen3-TTS', download_files=str(downloads), verbose=False)
            result = client.submit(payload['text'], 'Chinese', payload['speaker'],
                                   payload['instruct'], '1.7B',
                                   api_name='/generate_custom_voice').result(timeout=210)
        if not result or not result[0]:
            raise RuntimeError(str(result[1:] if result else 'empty response'))
        source = Path(result[0]).resolve()
        if not source.is_relative_to(downloads.resolve()) or source.stat().st_size > 25*1024*1024:
            raise ValueError('Invalid generated audio file')
        with wave.open(str(source), 'rb') as audio:
            duration = audio.getnframes() / audio.getframerate()
            rate = audio.getframerate()
        if not .2 <= duration <= 180:
            raise ValueError('Generated audio duration is invalid')
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output)
        print(json.dumps({'ok': True, 'duration': duration, 'sample_rate': rate}))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        detail = str(exc)
        for name in ('HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN'):
            secret = os.environ.get(name)
            if secret:
                detail = detail.replace(secret, '[hidden]')
        print(json.dumps({'ok': False, 'message': detail[:300]}, ensure_ascii=False))
        sys.exit(1)
