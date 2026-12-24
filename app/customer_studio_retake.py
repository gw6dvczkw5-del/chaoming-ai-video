"""One-shot H3 replacement for authenticated, completed, multi-photo jobs."""
import json
import re
import shutil

from customer_store import Error


def _stored(store, owner, project, aid, db):
    if not isinstance(aid, str) or not re.fullmatch(r'[0-9a-f]{32}', aid):
        raise Error('请打开本作品已保存的原片。', 404)
    row = store.asset(owner, aid, project, db)
    path = store.asset_path(row)
    if row['removed'] or not path.is_file() or not path.stat().st_size:
        raise Error('原片或拍摄素材已移出，请先恢复素材。', 409)
    return row


def _source(store, owner, project, aid, db):
    if not isinstance(project, str) or not re.fullmatch(r'[0-9a-f]{32}', project):
        raise Error('请先打开原片所属作品。', 404)
    asset = _stored(store, owner, project, aid, db)
    if asset['origin'] != 'result' or asset['ext'] != '.mp4':
        raise Error('请选择本作品中已生成的原片。', 404)
    job = db.execute(
        "SELECT id,payload FROM jobs WHERE owner=? AND project=? AND kind='h3' AND status='completed' "
        "AND json_extract(result,'$.asset')=?", (owner, project, aid)
    ).fetchone()
    if not job:
        return None
    source = json.loads(job['payload'])
    # A replacement keeps its own complete set of shots. Only the immutable
    # original prompt and photo mapping are inherited from the first job.
    original = source
    if 'retake_base' in source:
        row = db.execute("SELECT payload FROM jobs WHERE id=? AND owner=? AND project=? "
                         "AND kind='h3' AND status='completed'",
                         (source['retake_base'], owner, project)).fetchone()
        if not row:
            raise Error('原拍摄记录不可用，无法重做分镜。', 409)
        original = json.loads(row['payload'])
    shots, photos = original.get('segments', []), original.get('photo_ids', [])
    if 'reference_scene' in original or not (2 <= len(shots) == len(photos) <= 4):
        return None
    directory = store.root.resolve() / 'work' / owner / job['id'] / 'app' / 'results'
    files = [directory / f"{job['id']}-part{i}.mp4" for i in range(1, len(shots) + 1)]
    if any(path.resolve() != path or not path.is_file() or not path.stat().st_size for path in files):
        raise Error('部分分镜文件已丢失，原片仍可使用。', 409)
    return job['id'], source, original, files


def parts(store, owner, query):
    clip = re.fullmatch(r'promo-([a-f0-9]{32})', query.get('clip', ''))
    if not clip:
        raise Error('请重新选择本作品的原片。', 404)
    with store.connect() as db:
        found = _source(store, owner, query.get('project'), clip[1], db)
    if not found:
        return {'completed_segments': []}
    _, source, original, _ = found
    return {'completed_segments': [
        {'number':i, 'duration_request':part['duration'], 'text':part['text'],
         'download_url':f"/results/shot-{query['project']}-{clip[1]}-{i}.mp4"}
        for i, part in enumerate(original['segments'], 1)
    ], 'retry_part':source.get('retake_part'), 'resolution':original['resolution']}


def download(store, owner, path):
    """Map the public result and shot number back to an owned, completed job."""
    match = re.fullmatch(r'/results/shot-([a-f0-9]{32})-([a-f0-9]{32})-([1-4])\.mp4', path)
    if not match:
        raise Error('分镜不存在。', 404)
    with store.connect() as db:
        found = _source(store, owner, match[1], match[2], db)
    if not found or int(match[3]) > len(found[3]):
        raise Error('分镜不存在。', 404)
    return found[3][int(match[3]) - 1]


def prepare(store, owner, request, db):
    """Resolve all billable fields server-side from the selected original shot."""
    project = request.get('project')
    number, aid = request.get('retake_part'), request.get('retake_source')
    found = _source(store, owner, project, aid, db)
    if not found or type(number) is not int or not 1 <= number <= len(found[3]):
        raise Error('请选择一镜已完成的多图口播。', 422)
    jid, source, original, files = found
    shot = original['segments'][number-1]
    payload = {key:original[key] for key in ('resolution','ratio','voice','face_reference',
               'performance','background_motion','actor_motion','motion_notes','fast_speech_confirmed') if key in original}
    for key in ('voice','face_reference'):
        if key in payload:
            _stored(store, owner, project, payload[key], db)
    photo = original['photo_ids'][number-1]
    _stored(store, owner, project, photo, db)
    payload.update(project=project, photo=photo, text=shot['text'], seconds=shot['duration'])
    clean = store.clean_payload(owner, 'h3', payload, db)
    clean.update(retake_base=source.get('retake_base', jid), retake_part=number, retake_source=aid)
    return clean, files


def verify(store, owner, job, db):
    clean, files = prepare(store, owner, job, db)
    if any(job.get(key) != value for key, value in clean.items()):
        raise Error('分镜素材已变化，请重新查看报价。', 409)
    return files


def run(store, row, payload, srv, directory, report, render):
    """Stage and probe every reused shot before making any billable request."""
    import merchant
    import series
    if not srv.FFMPEG or not srv.FFPROBE:
        raise Error('暂时无法拼接原片，请联系制作方。', 409)
    with store.connect() as db:
        files = verify(store, row['owner'], payload, db)
    number = payload['retake_part']
    output = [srv.RESULTS / f"{row['id']}-part{i}.mp4" for i in range(1, len(files) + 1)]
    report(3, '正在检查原片和各镜素材。')
    for i, (old, target) in enumerate(zip(files, output), 1):
        if i == number:
            continue
        shutil.copyfile(old, target)
        if not merchant.probe(target, srv.FFPROBE)[3]:
            raise Error('原分镜缺少声音，已停止重做。', 409)
    new_clip = render()
    shutil.copyfile(new_clip, output[number - 1])
    report(94, '正在将新镜头与原分镜合成。')
    return series.combine(output, directory, srv.FFMPEG, srv.FFPROBE, dissolve=True)
