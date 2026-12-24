"""Offline zero-shot scene suggestions for the customer reference filming guide."""
import hashlib
import io
import json
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image


MODEL_DIR = Path(__file__).resolve().parent / 'models' / 'reference-clip'
MEAN = np.array((.48145466, .45782750, .40821073), dtype=np.float32)
STD = np.array((.26862954, .26130258, .27577711), dtype=np.float32)
MINIMUM_SCORE = .216
MINIMUM_MARGIN = .012
_lock = threading.Lock()
_model = None


def _load():
    global _model
    with _lock:
        if _model is not None:
            return _model
        manifest = json.loads((MODEL_DIR / 'manifest.json').read_text(encoding='utf-8'))
        for name, field in (('vision_model_quantized.onnx', 'vision_sha256'), ('classes.json', 'classes_sha256'),
                            ('prototypes.npy', 'prototypes_sha256')):
            with (MODEL_DIR / name).open('rb') as stream:
                if not isinstance(manifest, dict) or hashlib.file_digest(stream, 'sha256').hexdigest() != manifest.get(field):
                    raise ValueError('本地参考画面识别资源校验失败。')
        classes = json.loads((MODEL_DIR / 'classes.json').read_text(encoding='utf-8'))
        prototypes = np.load(MODEL_DIR / 'prototypes.npy', allow_pickle=False)
        if prototypes.shape != (len(classes), 512) or not np.isfinite(prototypes).all():
            raise ValueError('本地分类向量无效。')
        options = ort.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = 2, 1
        options.log_severity_level = 3
        try:
            session = ort.InferenceSession(str(MODEL_DIR / 'vision_model_quantized.onnx'),
                                           sess_options=options, providers=['CPUExecutionProvider'])
        except Exception as exc:  # ONNX Runtime exposes provider-dependent native exception classes.
            raise ValueError('本地视觉模型暂不可用。') from exc
        _model = (session, classes, prototypes)
        return _model


def _pixels(data):
    if not data:
        return None
    with Image.open(io.BytesIO(data)) as frame:
        rgb = frame.convert('RGB')
        # A coloured blank frame varies across RGB channels but has no spatial information.
        tiny = np.asarray(rgb.resize((32,32), Image.Resampling.BILINEAR), dtype=np.float32)
        if np.max(np.std(tiny, axis=(0,1))) < 6:
            return None
        w, h = rgb.size
        scale = 224 / min(w, h)
        im = rgb.resize((round(w * scale), round(h * scale)), Image.Resampling.BICUBIC)
        x, y = (im.width - 224) // 2, (im.height - 224) // 2
        crop = np.asarray(im.crop((x, y, x + 224, y + 224)), dtype=np.float32) / 255
        return ((crop - MEAN) / STD).transpose(2, 0, 1)


def _frame(ffmpeg, path, when, end, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('本地画面识别超时。')
    command = [ffmpeg, '-v', 'error', '-nostdin', '-threads', '1', '-protocol_whitelist', 'file,pipe',
               '-format_whitelist', 'mov,matroska,webm,avi', '-ss', f'{when:.4f}', '-i', str(path),
               '-t', f'{end - when:.4f}', '-map','0:V:0', '-frames:v','1', '-an', '-sn', '-dn',
               '-vf', 'scale=320:320:force_original_aspect_ratio=decrease', '-c:v','mjpeg',
               '-f','image2pipe','pipe:1']
    data = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, check=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=min(12,remaining)).stdout
    return _pixels(data)


def _match(scores, classes):
    # A close rival, an unsupported scene, or disagreement between sampled frames means unknown.
    if not np.isfinite(scores).all():
        return None
    order = np.argsort(scores, axis=1)[:, ::-1]
    winner = int(order[0,0])
    if not classes[winner]['category'] or not np.all(order[:,0] == winner):
        return None
    gaps = scores[:,winner] - np.take_along_axis(scores, order[:,1:2], axis=1)[:,0]
    if np.min(scores[:,winner]) < MINIMUM_SCORE or np.min(gaps) < MINIMUM_MARGIN:
        return None
    return {'category':classes[winner]['category'], 'title':classes[winner]['title']}


def _broader_match(scores, classes, families):
    """When sibling labels tie, report only the common visible subject verified across frames."""
    if not np.isfinite(scores).all():
        return None
    for category, title, members in families:
        mask = np.asarray([entry['title'] in members for entry in classes])
        if not mask.any() or mask.all():
            continue
        inside = np.max(scores[:,mask], axis=1)
        outside = np.max(scores[:,~mask], axis=1)
        if np.min(inside) >= MINIMUM_SCORE and np.min(inside - outside) >= MINIMUM_MARGIN:
            return {'category':category, 'title':title}
    return None


@lru_cache(maxsize=1)
def _posture_classes():
    """Optional footage-only text directions. Never disable the original matcher on a bad install."""
    folder = MODEL_DIR / 'posture'
    try:
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        base = json.loads((MODEL_DIR / 'manifest.json').read_text(encoding='utf-8'))
        if manifest['vision_sha256'] != base['vision_sha256']:
            return None
        for name, key in (('classes.json', 'classes_sha256'), ('prototypes.npy', 'prototypes_sha256')):
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != manifest[key]:
                return None
        labels = json.loads((folder / 'classes.json').read_text(encoding='utf-8'))
        vectors = np.load(folder / 'prototypes.npy', allow_pickle=False)
        if ([x['key'] for x in labels] == ['seated', 'standing', 'moving', 'empty', 'landscape',
                'partial', 'other', 'crowd', 'water', 'shore', 'outdoors', 'interior', 'dark', 'light', 'bright']
                and vectors.shape == (len(labels), 512) and np.isfinite(vectors).all()):
            return labels, vectors
    except (OSError, KeyError, TypeError, ValueError, EOFError):
        return None
    return None


def _setup(inputs, vectors, views):
    # Compare both subject semantics and the spatial distribution of colours.
    # Anchors belong only to this source and are not updated by gradual camera drift.
    grid = np.mean(inputs, axis=0).reshape(3, 8, 28, 8, 28).mean(axis=(2, 4))
    center = vectors.mean(axis=0)
    center /= max(1e-12, np.linalg.norm(center))
    for i, (prior, layout) in enumerate(views, 1):
        if center @ prior >= .93 and np.mean(np.abs(grid - layout)) < .43:
            return f'local-{i}'
    views.append((center, grid))
    return f'local-{len(views)}'


def _attribute(labels, scores, start, margin):
    group = scores[:, start:start+3]
    winner = int(group.mean(axis=0).argmax())
    if np.min(group[:,winner] - np.delete(group, winner, axis=1).max(axis=1)) >= margin:
        return labels[start+winner]['title']
    return ''


def _person(match, classes, scores, posture, inputs, vectors, views):
    """Accept a stable pose only if every frame supports a visible person."""
    people = {'路上行走的人物', '人物面对镜头', '坐在电脑前的人物'}
    if match and match['title'] not in people:
        return match
    labels, directions = posture
    p = vectors @ directions.T
    if not np.isfinite(p).all() or not np.isfinite(scores).all():
        return match
    upright = p[:,1:3].max(axis=1)
    best = np.maximum(p[:,0], upright)
    rivals = [i for i, cls in enumerate(classes) if cls['category'] and cls['title'] not in people]
    gap = np.abs(p[:,0] - upright)
    # Require one clear sample plus support in every other frame.
    if (np.min(best) < .242 or np.min(gap) < .005 or np.max(gap) < .010
            or np.min(best - p[:,[3,5,6,7,8]].max(axis=1)) < .005
            or np.min(best - p[:,4]) < -.009
            or (rivals and np.min(best - scores[:,rivals].max(axis=1)) < .012)):
        return match
    seated = p[:,0] > upright
    if seated.all():
        pose, title = 'seated', labels[0]['title']
    elif seated.any():
        pose, title = 'transition', '姿态变化的人物'
    else:
        pose, title = 'upright', '站立或行走的人物'
        if np.min(p[:,1]-p[:,2]) >= .012:
            title = labels[1]['title']
        elif np.min(p[:,2]-p[:,1]) >= .006:
            title = labels[2]['title']
    setting = _attribute(labels, p, 9, .006)
    clothes = _attribute(labels, p, 12, .012)
    if not setting and not clothes and np.min(gap) < .02:
        return match
    return {'category':'other', 'title':title, 'motion':{
        'pose':pose, 'subject':clothes+'人物', 'setting':setting,
        'framing':_setup(inputs, vectors, views)}}


def _nearby_setting(results, views):
    """A closer angle can hide the background. Require two similar same-source views to agree."""
    known = []
    missing = []
    for match in results.values():
        motion = match.get('motion')
        if motion and motion['pose'] != 'transition':
            center = views[int(motion['framing'].split('-')[1])-1][0]
            (known if motion['setting'] else missing).append((motion, center))
    for motion, center in missing:
        likely = [other['setting'] for other, prior in known if other['subject'] == motion['subject']
                  and other['pose'] == motion['pose'] and prior @ center >= .89]
        if len(likely) >= 2 and len(set(likely)) == 1:
            motion['setting'] = likely[0]


def identify(srv, path, shots, *, extra_classes=None, families=()):
    """Map chronological source shot numbers to supported subjects using only decoded local media."""
    session, base_classes, prototypes = _load()
    classes = base_classes
    posture = _posture_classes() if extra_classes else None
    views = []
    if extra_classes:
        labels, vectors = extra_classes
        classes = [*base_classes, *labels]
        prototypes = np.vstack([prototypes, vectors])
    deadline = time.monotonic() + 90
    results = {}
    for number, shot in shots.items():
        a, b = shot['start'], shot['end']
        fractions = (.5,) if b - a < .65 else (.30, .70)
        inputs = [_frame(srv.FFMPEG, path, a + f * (b - a), b, deadline) for f in fractions]
        if any(im is None for im in inputs):
            continue
        try:
            vectors = session.run(['image_embeds'], {'pixel_values':np.stack(inputs)})[0]
        except Exception as exc:
            raise ValueError('本地视觉模型未能完成分类。') from exc
        vectors /= np.maximum(1e-12, np.linalg.norm(vectors, axis=1, keepdims=True))
        scores = vectors @ prototypes.T
        match = _match(scores, classes)
        if not match and extra_classes:
            # A near-identical extra description can compete with a previously reliable broad class.
            match = _match(scores[:, :len(base_classes)], base_classes)
        if not match and families:
            match = _broader_match(scores, classes, families)
        if posture:
            match = _person(match, classes, scores, posture, inputs, vectors, views)
        if match:
            results[number] = match
    if posture:
        _nearby_setting(results, views)
    return results


def describe(srv, path, shots, shop):
    return identify(srv, path, shots)
