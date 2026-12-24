"""Local reference-based speech synthesis, run in the dedicated Qwen environment."""
import contextlib
import json
import os
from pathlib import Path
import sys

os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                  HF_HUB_DISABLE_TELEMETRY='1')


def load_model(model_dir):
    import torch
    from qwen_tts import Qwen3TTSModel

    if not torch.cuda.is_available():
        raise RuntimeError('需要本机 CUDA 显卡。')
    torch.set_num_threads(4)
    return Qwen3TTSModel.from_pretrained(
        model_dir, device_map='cuda:0', dtype=torch.bfloat16,
        attn_implementation='sdpa', low_cpu_mem_usage=True, local_files_only=True)


def read_reference(source, transcript):
    import numpy as np
    import soundfile as sf

    samples, rate = sf.read(source, dtype='float32', always_2d=True)
    mono = samples.mean(axis=1)
    if len(mono) < rate or not np.isfinite(mono).all() or np.max(np.abs(mono)) < .005:
        raise ValueError('参考样音过短、静音或无法读取。')
    if transcript or len(mono) <= 12 * rate:
        return mono, rate
    # Without a transcript only the speaker embedding is used. Prefer a window
    # containing continuous speech rather than a silent intro or the tail.
    window = 10 * rate
    starts = range(0, len(mono) - window + 1, max(1, rate//2))
    def voiced_blocks(start):
        blocks = np.array_split(mono[start:start+window], 50)
        return sum(np.mean(block * block) > 1e-5 for block in blocks)
    start = max(starts, key=voiced_blocks)
    return mono[start:start+window], rate


def synthesize(model, reference, transcript, lines, output):
    import numpy as np
    import soundfile as sf
    import torch

    audio = read_reference(reference, transcript)
    with torch.inference_mode(), contextlib.ExitStack() as files:
        prompt = model.create_voice_clone_prompt(ref_audio=audio, ref_text=transcript or None,
                                                  x_vector_only_mode=not transcript)
        writer = None
        lengths = []
        for line in lines:
            waves, rate = model.generate_voice_clone(
                text=line, language='Chinese', voice_clone_prompt=prompt,
                max_new_tokens=max(256, min(2048, 20 * len(line))))
            if len(waves) != 1 or rate != 24000:
                raise ValueError('模型输出音频格式异常。')
            samples = np.asarray(waves[0], dtype='float32')
            if (samples.ndim != 1 or len(samples) < rate//5 or
                    not np.isfinite(samples).all() or np.max(np.abs(samples)) < .002):
                raise ValueError('模型未返回有效人声。')
            lengths.append(len(samples)/rate)
            if sum(lengths) > 180:
                raise ValueError('生成的旁白超过180秒，请缩短台词。')
            if writer is None:
                writer = files.enter_context(sf.SoundFile(output, 'w', samplerate=rate,
                                                          channels=1, subtype='PCM_16'))
            writer.write(samples)
    return lengths


def main():
    request = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        model = load_model(request['model'])
        lengths = synthesize(model, request['reference'], request['transcript'],
                             request['lines'], Path(request['output']))
    print(json.dumps({'ok':True, 'line_seconds':lengths}))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'ok':False, 'message':str(error)[:240]}, ensure_ascii=False))
        sys.exit(1)
