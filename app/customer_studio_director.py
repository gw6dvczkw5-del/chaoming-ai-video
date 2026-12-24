"""One quoted visual planning request, using only the signed-in shop's library."""
from pathlib import Path
import math
import re
import subprocess
import tempfile
import time

from customer_store import Error
import promo_library
import promo_director_plan as planner
import reference_content


def validate(store, owner, payload, db):
    shop = promo_library.get_merchant(store, owner, payload.get('shop_id'), db=db)
    ids = payload.get('ids')
    if not isinstance(ids, list) or not ids or any(
            not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key) for key in ids):
        raise Error('请先选择本店实拍。')
    ids = list(dict.fromkeys(ids))
    source_info = []
    for key in ids:
        clip = promo_library.get_entry(store, owner, key, db=db)
        if clip['merchant_id'] != shop['id'] or not promo_library._path(store,clip).is_file():
            raise Error('请选择当前门店中可用的实拍。',409)
        source_info.append((clip['duration'], clip['source_hash']))
    if sum(duration for duration,_ in source_info if duration>=.75) < 4:
        raise Error('实拍不足 4 秒，请再勾选几段画面。')
    seconds, goal = payload.get('seconds'), payload.get('goal')
    if type(seconds) is not int or seconds not in (15,22,30) or not isinstance(goal,str) or goal not in planner._GOALS:
        raise Error('请重新选择宣传目的和时长。')
    audience = payload.get('audience','')
    if not isinstance(audience,str) or len(audience)>180 or any(ord(c)<32 for c in audience):
        raise Error('请用 180 字以内描述想吸引的顾客或主打亮点。')
    facts = '，'.join(str(shop.get(k) or '').strip() for k in
                     ('industry','address','facts','offer_conditions') if shop.get(k))
    brief = dict(name=shop['name'], goal=goal, facts=facts[:1200], audience=audience.strip(), seconds=seconds)
    fingerprints = [digest for _,digest in source_info]
    if 'brief' in payload and (payload['brief']!=brief or payload.get('fingerprints')!=fingerprints):
        raise Error('门店资料或实拍已变化，请重新生成分镜。',409)
    return dict(shop_id=shop['id'],ids=ids,brief=brief,goal=goal,seconds=seconds,
                audience=brief['audience'],fingerprints=fingerprints)


def run(store, row, workspace, job, clean, write):
    owner = row['owner']
    clips = []
    for key, digest in zip(clean['ids'], clean['fingerprints']):
        entry = promo_library.get_entry(store,owner,key)
        if entry['merchant_id'] != clean['shop_id'] or entry['source_hash'] != digest:
            raise Error('门店或素材已变更，未提交写作服务。',409)
        clips.append(dict(duration=entry['duration'],path=promo_library.resolve_path(store,owner,key)))
    seconds = clean['seconds']
    windows = planner._windows(clips, seconds)
    rows = [(key, clips[index]['path'], start, end) for key,(index,start,end) in windows.items()]
    job.update(progress=8,message=f'正在抽取 {len(rows)} 组实拍画面…')
    profile = dict(clean['brief'],goal=planner._GOALS[clean['goal']])
    with tempfile.TemporaryDirectory(dir=workspace.ROOT,prefix='director-') as directory:
        deadline=time.monotonic()+120
        step=reference_content.ROWS_PER_SHEET
        sheets=[]
        try:
            for i in range(0,len(rows),step):
                sheet=Path(directory)/f'frames-{i}.jpg'
                reference_content.contact_sheet(workspace.FFMPEG,rows[i:i+step],sheet,deadline)
                sheets.append(sheet)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise Error('实拍抽帧失败，请核对素材。未调用写作服务。') from None
        job.update(progress=45,message='正在安排开场、镜头与旁白…')
        output=write(planner._prompt(profile,seconds,windows),planner._schema(windows),sheets)
    job.update(progress=90,message='正在核对分镜与引用的实拍片段…')
    plan=planner._normalize(output,windows,profile)
    # Match the editor's inward rounding. Fractions of frames at sampled
    # boundaries may otherwise produce a plan the customer cannot adopt.
    if sum(math.floor(line['source_end']*100+1e-6) - math.ceil(line['source_start']*100-1e-6)
           for line in plan['lines']) < 400:
        raise Error('可用实拍片段不足 4 秒，请补充清晰的门店实拍。')
    return dict(plan=plan, shop_id=clean['shop_id'], brief=clean['brief'], ids=clean['ids'],
                durations=[clip['duration'] for clip in clips])
