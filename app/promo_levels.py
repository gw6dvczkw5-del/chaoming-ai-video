"""Adjust a completed shop film. No generation, cloud calls or re-encoding of video."""
from contextlib import contextmanager
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time

from customer_store import Error, dump, ident
import customers
import h3_history
import projects
import promo_director_stems as stems

_DEFAULT = {'voice':100, 'music':100}
_TRACKS = {'voice', 'music', 'ambient'}
_saves = set()
_guard = threading.Lock()


def _id(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value):
        raise Error('请选择有效的宣传片。')
    return value


def _values(data,tracks):
    result = {}
    for k in _DEFAULT:
        v = data.get(k)
        if type(v) is not int or not 0 <= v <= 200 or (k not in tracks and v != 100):
            raise Error('音量应为 0 到 200 之间的整数。')
        result[k] = v
    return result


@contextmanager
def _saving(target):
    with _guard:
        if target in _saves:
            raise Error('正在保存这一条，请稍候。',409)
        _saves.add(target)
    try:
        yield
    finally:
        with _guard:
            _saves.discard(target)


def _mux(app,video,audio,out):
    # Different output paths keep previous downloads and the previous revision intact.
    subprocess.run([str(app.FFMPEG),'-v','error','-nostdin','-n','-i',str(video),'-i',str(audio),
                    '-map','0:v:0','-map','1:a:0','-c','copy','-movflags','+faststart',str(out)],
                   capture_output=True,check=True,timeout=120)
    result = subprocess.run([str(app.FFPROBE),'-v','error','-show_entries','stream=codec_type,duration',
                             '-of','json',str(out)],capture_output=True,check=True,timeout=20)
    streams = {r['codec_type']:float(r['duration']) for r in json.loads(result.stdout)['streams']}
    if min(streams['video'],streams['audio'])<=0 or abs(streams['video']-streams['audio'])>.2:
        raise Error('调音后音画长度不一致，已保留原版。',409)


def _info(tracks,levels,base,revision):
    return dict(tracks={k:base+'&track='+k for k in tracks if k in _TRACKS},
                levels=levels, revision=revision)


def _serve(handler,tracks,name):
    if name not in _TRACKS or name not in tracks:
        raise Error('未找到这个音轨。',404)
    return customers.send_asset(handler,tracks[name],None)


def _operator_project(app,state):
    folder=projects.folder(app,_id(state['project_id']))
    current=h3_history.read(folder/'project.json')
    if not current:
        raise Error('当前作品不存在。',404)
    projects.require_active(current)
    if (current['state']['workflow']!='promo' or current['state']['results'].get('promoVideo')!=state['video']):
        raise Error('作品已有新版，请从「我的作品」重新打开后调音。',409)
    return folder,current


def _source(app,key):
    root=app.ROOT/'.runtime'/'promo-director'
    state=h3_history.read(root/key/'state.json')
    if (state.get('status')!='completed' or state.get('request_id')!=key or
            state.get('video')!=f'/results/promo-{key}.mp4'):
        raise Error('这条成片未保留独立音轨，可继续播放和下载原版。',404)
    source=root/_id(state.get('mix_source',key))
    original=h3_history.read(source/'state.json')
    if original.get('project_id')!=state['project_id'] or original.get('status')!='completed':
        raise Error('找不到这条作品的原始音轨。',404)
    return state,source


def save_director(app,state,source,tracks,levels,revision):
    # Always start with the original separated tracks, even after many volume changes.
    old=state['request_id']
    new=ident()
    directory=source.parent/new
    outputs=[app.RESULTS/f'promo-{new}{suffix}' for suffix in ('.mp4','-clean.mp4','.srt')]
    original=[app.RESULTS/f'promo-{old}{suffix}' for suffix in ('.mp4','-clean.mp4','.srt')]
    updated=dict(state,request_id=new,parent=old,mix_source=source.name,mix_levels=levels,
                 quote=dict(state['quote'],reused=True,amount_fen=0),
                 message='已保存音量，画面和字幕保持不变。',revision=revision+1)
    for kind,p in zip(('video','clean','subtitle'),outputs):
        updated[kind]='/results/'+p.name
    directory.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            audio=Path(tmp)/'soundtrack.m4a'
            stems.render(app,tracks,levels['voice'],levels['music'],audio)
            for inp,out in zip(original[:2],outputs[:2]):
                _mux(app,inp,audio,out)
        shutil.copyfile(original[2],outputs[2])
        with projects.LOCK:
            folder,current=_operator_project(app,state)
            if current['revision']!=revision:
                raise Error('作品刚刚有修改，请重新打开后再调音。',409)
            saved=current['state']
            saved['results'].update(promoVideo=updated['video'],promoDownload=updated['video'])
            flow=saved['creator']
            flow.update(rendered=updated['video'],caption_source=updated['clean'],srt_url=updated['subtitle'])
            if flow.get('caption_basis'):
                basis=json.loads(flow['caption_basis'])
                basis.update(video=updated['video'],source=updated['clean'],srt=updated['subtitle'])
                flow['caption_basis']=dump(basis)
            current.update(revision=revision+1,updated_at=time.time())
            h3_history.write(directory/'state.json',updated)
            projects.write_revision(folder,current)
    except Exception:
        for out in [*outputs,directory/'state.json']:
            out.unlink(missing_ok=True)
        raise
    return updated


def director(app,action,data,handler=None):
    key=_id(data.get('request_id'))
    state,source=_source(app,key)
    _,current=_operator_project(app,state)
    tracks=stems.prepare(app,source)
    saved=state.get('mix_levels',_DEFAULT)
    if action=='mix-track':
        return _serve(handler,tracks,data.get('track'))
    if action=='mix-info':
        return _info(tracks,saved,'/api/creator/promo-director/mix-track?request_id='+key,current['revision'])
    if action!='mix-save':
        raise Error('未知的调音操作。',404)
    revision=data.get('revision')
    if type(revision) is not int or revision!=current['revision']:
        raise Error('作品刚刚有修改，请重新打开后再调音。',409)
    levels=_values(data,tracks)
    if levels==saved:
        return state
    with _saving(('director',state['project_id'])):
        return save_director(app,state,source,tracks,levels,revision)


def use_saved_levels(app,directory,output,raw,levels):
    """Preserve customer choices when the director later changes the shot selection."""
    if not levels or levels==_DEFAULT:
        shutil.copyfile(output,raw)
        return
    tracks=stems.prepare(app,directory)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        audio=Path(tmp)/'soundtrack.m4a'
        stems.render(app,tracks,levels['voice'],levels['music'],audio)
        _mux(app,output,audio,raw)


def operator_http(app,handler,action,query=None):
    if not handler.operator_origin_allowed():
        handler.close_connection=True
        return
    try:
        if query is not None:
            return director(app,'mix-track',query,handler)
        if action not in ('mix-info','mix-save'):
            raise Error('无效的调音操作。',404)
        result=director(app,action,customers.json_body(handler))
        return handler.send_data(200,dict(ok=True,**result))
    except (Error,projects.ProjectError) as exc:
        return handler.send_data(exc.status,dict(ok=False,message=str(exc)))
    except Exception:
        return handler.send_data(409,dict(ok=False,message='暂时无法处理这条片的音轨，请重新打开作品查看。'))


def customer_stems_job(db,owner,jid):
    # A packaging pass preserves the underlying clip timings. Only reuse a
    # mix from the same account AND project, never a user-provided directory.
    row=db.execute("SELECT kind,project,payload,result FROM jobs WHERE id=? AND owner=? AND status='completed'",
                   (jid,owner)).fetchone()
    if not row:return ''
    if row['kind']=='promo':return jid
    if row['kind']!='caption_render':return ''
    payload=json.loads(row['payload'])
    if payload.get('studio_action')!='render' or any(payload.get(k) for k in ('music','music_preset','talk_music_plan','sfx')):
        return ''
    src=json.loads(row['result']).get('source')
    if not src or payload.get('source')!=src:return ''
    parent=db.execute("SELECT id FROM jobs WHERE owner=? AND project=? AND kind='promo' AND status='completed' "
                      "AND (json_extract(result,'$.asset')=? OR json_extract(result,'$.original_asset')=?) LIMIT 1",
                      (owner,row['project'],src,src)).fetchone()
    return parent['id'] if parent else ''


def _owned(store,owner,jid,db):
    row=db.execute("SELECT project,result FROM jobs WHERE id=? AND owner=? AND kind IN ('promo','caption_render') AND status='completed'",
                   (jid,owner)).fetchone()
    if not row:
        raise Error('未找到本账号的宣传片。',404)
    project=row['project']
    store.project(owner,project,db)
    result=json.loads(row['result'])
    asset=store.asset(owner,result.get('asset'),project,db)
    if asset['removed'] or asset['origin']!='result' or asset['ext']!='.mp4':
        raise Error('请先恢复这条成片。',409)
    return project,result,store.asset_path(asset)


def customer_mix(app,store,owner,action,data,handler=None):
    jid=_id(data.get('job'))
    with store.connect() as db:
        stem_job=customer_stems_job(db,owner,jid)
        if not stem_job:raise Error('未找到可单独调整的宣传片音轨。',404)
        project,result,video=_owned(store,owner,jid,db)
    if result['asset']!=_id(data.get('asset')):
        raise Error('当前作品的音量已更新，请重新打开。',409)
    root=store.root/'work'/owner/stem_job
    tracks=stems.prepare(app,root)
    if action=='track':
        return _serve(handler,tracks,data.get('track'))
    saved=result.get('mix_levels',_DEFAULT)
    if action=='info':
        return _info(tracks,saved,f'/api/customer/promo-mix/track?job={jid}&asset='+result['asset'],result['asset'])
    if action!='save' or data.get('revision')!=result['asset']:
        raise Error('请重新打开成片后再调音。',409)
    levels=_values(data,tracks)
    if saved==levels:
        return dict(result=result)
    # The paid job stays completed. Append a result file under this account without
    # creating a new generation, changing the invoice, or modifying any prior asset.
    with _saving((owner,jid)), tempfile.TemporaryDirectory(dir=root) as tmp:
        audio=Path(tmp)/'soundtrack.m4a'
        out=Path(tmp)/'mix.mp4'
        stems.render(app,tracks,levels['voice'],levels['music'],audio)
        _mux(app,video,audio,out)
        entry=dict(id=ident(),owner=owner,project=project,name='宣传片-调音版.mp4',ext='.mp4',
                   size=out.stat().st_size,created=time.time())
        target=store.asset_path(entry)
        try:
            with store.connect(True) as db:
                _,current,_=_owned(store,owner,jid,db)
                if current['asset']!=result['asset']:
                    raise Error('当前作品已有新版本，请重新打开。',409)
                out.replace(target)
                db.execute("INSERT INTO assets(id,owner,project,name,ext,size,created,origin) "
                           "VALUES(:id,:owner,:project,:name,:ext,:size,:created,'result')",entry)
                current.setdefault('original_asset',result['asset'])
                current.update(asset=entry['id'],url='/api/customer/assets/'+entry['id'],mix_levels=levels)
                db.execute("UPDATE jobs SET result=?,updated=? WHERE owner=? AND id=?",
                           (dump(current),time.time(),owner,jid))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return dict(result=current)


def customer_http(app,store,owner,handler,action,query):
    try:
        if action=='track' and handler.command=='GET':
            return customer_mix(app,store,owner,action,query,handler)
        if action not in ('info','save') or handler.command!='POST':
            raise Error('调音请求无效。',405)
        data=customer_mix(app,store,owner,action,customers.json_body(handler))
        return customers.reply(handler,data)
    except (ValueError,KeyError,OSError,subprocess.SubprocessError) as exc:
        raise Error('调音未完成，请检查原片和磁盘空间。',409) from exc
