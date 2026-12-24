"""One authorized visual comparison per customer photo-order quote."""
from tempfile import TemporaryDirectory
from pathlib import Path

from customer_store import Error
import photo_story


def validate(store, owner, payload, db):
    lines, project = payload.get('lines'), payload['project']
    ids = store.h3_photo_ids(owner, project, {'photo_ids':payload.get('photos')}, db)
    if (not isinstance(lines, list) or len(lines) != len(ids)
            or any(not isinstance(line, str) or not line.strip() or len(line) > 300 for line in lines)):
        raise Error('请核对时长，每张照片需对应一段台词。', 422)
    for aid in ids:
        if store.asset(owner, aid, project, db)['removed']:
            raise Error('有一张照片已移出作品，请重新选择。', 409)
    return {'photos':ids, 'lines':lines}


def run(store, row, workspace, job, clean, write):
    # The creation worker revalidates the inputs and the quoted service first.
    photos = [store.asset_path(store.asset(row['owner'], aid, row['project'])) for aid in clean['photos']]
    with TemporaryDirectory(dir=workspace.ROOT, prefix='sort-') as work:
        try:
            image, prompt, schema = photo_story.comparison(Path(work), photos, clean['lines'])
        except (OSError, ValueError):
            raise Error('请检查照片格式。尚未提交排镜，已保留原顺序。', 422) from None
        result = write(prompt, schema, images=[image])
        try:
            return {'matches':photo_story._rank(result, len(photos))}
        except ValueError as exc:
            raise Error(str(exc), 422) from None
