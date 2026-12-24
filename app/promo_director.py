"""Local producer-only shop director. No customer API, upload URLs or credentials accepted."""
import json
import re
import threading
from pathlib import Path

import customers
import h3_history
import projects
import promo_library as library
import promo_director_plan as planner
import promo_director_voice as voice
from customer_store import Error

_LOCK = threading.RLock()
_GOALS = ('visit', 'product', 'service', 'story', 'offer')
_BUSY = ('planning', 'rendering')


def _key(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{32}', value):
        raise Error('门店、素材或本次制作编号无效。')
    return value


def _sources(app, data):
    store = customers.store_for(app)
    shop = library.get_merchant(store, library.OPERATOR, _key(data.get('shop_id')))
    ids = data.get('ids')
    if not isinstance(ids, list) or not ids:
        raise Error('请先勾选本店要用的实拍。')
    clips = []
    for key in dict.fromkeys(_key(k) for k in ids):
        entry = library.get_entry(store, library.OPERATOR, key)
        if entry['merchant_id'] != shop['id']:
            raise Error('请选择同一门店的实拍。')
        clips.append({**library.public_entry(entry),
                      'path': library.resolve_path(store, library.OPERATOR, key)})
    return shop, clips


def _initial(app, data):
    shop, clips = _sources(app, data)
    seconds, goal = data.get('seconds', 22), data.get('goal', 'visit')
    if type(seconds) is not int or seconds not in (15, 22, 30) or goal not in _GOALS:
        raise Error('请重新选择宣传目的和时长。')
    facts = '，'.join(str(shop.get(k) or '').strip() for k in
                     ('industry','address','facts','offer_conditions') if shop.get(k))
    if sum(c['duration'] for c in clips) < 4:
        raise Error('实拍不足 4 秒，请再勾选几段画面。')
    brief = dict(name=shop['name'], goal=goal, facts=facts,
                 audience=str(data.get('audience') or '').strip()[:180], seconds=seconds)
    return dict(shop_id=shop['id'], ids=[c['id'] for c in clips], brief=brief,
                request_id=data['request_id'], status='planning', message='准备分析门店实拍', progress=1)


def _quote(app, plan):
    for line in plan['lines']:
        if not line['text']:
            line['pause'] = max(1.3, line['pause'])
    quote = voice.quote(app, plan['lines'])
    return dict(plan=plan, quote=quote, status='ready', progress=100, message='分镜已排好，确认后配音并出片。')


def _edit(app, state, data):
    plan = state['plan']
    rows = data.get('lines')
    if not isinstance(rows, list) or len(rows) != len(plan['lines']):
        raise Error('请重新核对分镜。')
    for key, limit in (('title',14), ('subtitle',18)):
        value = data.get(key, plan[key])
        if not isinstance(value, str) or len(value) > limit or not value.strip() or '\n' in value:
            raise Error(f'标题和副标题请分别控制在 14、18 字以内。')
        plan[key] = value.strip()
    for line, row in zip(plan['lines'],rows):
        if not isinstance(row,dict) or not isinstance(row.get('text'),str) or len(row['text'])>42:
            raise Error('每镜台词最多 42 字。')
        line.update(text=row['text'].strip(), tone=row.get('tone',line['tone']))
        focus=row.get('focus',line.get('focus','middle'))
        if focus not in ('early','middle','late'):
            raise Error('请选择有效的镜头位置。')
        line['focus']=focus
        if line['text'] and line['pause'] >= 1:
            line['pause'] = .28
    return _quote(app,plan)


def _persist(app, directory, state, **changes):
    with _LOCK:
        state.update(changes)
        h3_history.write(directory/'state.json',state)
        status = 'editing' if state['status'] in _BUSY else ('failed' if state['status']=='failed' else 'completed')
        app.set_job('director-'+state['request_id'],status=status,progress=state['progress'],message=state['message'])


def _work(app, directory, state):
    def report(percent, message):
        _persist(app,directory,state,progress=min(99,int(percent)),message=message)
    try:
        _, clips = _sources(app, state)
        if state['status']=='planning':
            plan = planner.plan(app,clips,state['brief'],directory,report)
            result = _quote(app,plan)
        else:
            from promo_director_edit import produce
            result = produce(app,directory,state,clips,report)
        _persist(app,directory,state,**result)
    except Exception as exc:
        # No trace of API credentials, full filenames or private service responses in the UI.
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)
        h3_history.write(directory/'error.json',{'type':type(exc).__name__,
             'trace':[f'{Path(f.filename).name} {f.name} {f.lineno}' for f in frames]})
        message = str(exc)[:190] if isinstance(exc,Error) else '请核对素材和台词，原作品没有改动。'
        _persist(app,directory,state, status='failed',message=state['message']+' · '+message)


def _recut(app,directory,data):
    parent = _key(data.get('parent'))
    old = h3_history.read(directory.parent/parent/'state.json')
    if old.get('status')!='completed':
        raise Error('上次制作还未完成。')
    record = h3_history.read(projects.folder(app,old['project_id'])/'project.json')
    projects.require_active(record)
    if (record.get('revision')!=old.get('revision',1)
            or record['state']['results'].get('promoVideo')!=old['video']):
        raise Error('作品已经修改，请打开作品继续精剪。',409)
    clips = _sources(app,old)[1]
    windows = list(planner._windows(clips,old['brief']['seconds']).values())
    focus = data.get('focus')
    lines = old['plan']['lines']
    if not isinstance(focus,list) or len(focus)!=len(lines) or any(x not in ('early','middle','late') for x in focus):
        raise Error('请核对每镜取景位置。')
    for line,pos in zip(lines,focus):
        line['focus']=pos
        if 'source_end' not in line:
            line['source_end']=next((b for i,a,b in windows if i==line['clip'] and a==line['source_start']),
                                    line['source_start']+5)
    state={k:old[k] for k in ('shop_id','ids','brief','plan','project_id')}
    if old.get('mix_levels'):
        state.update(mix_levels=old['mix_levels'],voice_source=_key(old.get('mix_source',parent)))
    state.update(parent=parent,revision=record['revision'],request_id=data['request_id'],
                 quote=dict(old['quote'],amount_fen=0,reused=True),status='rendering',progress=1,
                 message='保留旁白，按关键画面重新取景')
    return state


def dispatch(app, action, data):
    key = _key(data.get('request_id'))
    directory = app.ROOT/'.runtime'/'promo-director'/key
    with _LOCK:
        state = h3_history.read(directory/'state.json')
        if state and state['status'] in _BUSY and 'director-'+key not in app.JOBS:
            _persist(app,directory,state,status='failed',message='工作台重启中断了本次制作，未自动重新提交。')
        if action in ('plan','recut'):
            if state:
                return state
            state = _initial(app,data) if action=='plan' else _recut(app,directory,data)
            directory.mkdir(parents=True,exist_ok=True)
        elif not state:
            raise Error('未找到这次制作，请重新选择素材。',404)
        elif action == 'status':
            return state
        elif action in ('edit','render'):
            if state['status'] != 'ready':
                if action=='render' and state['status'] in ('rendering','completed'):
                    return state
                raise Error('当前任务还不能提交。',409)
            if data.get('quote_revision') != state['quote']['quote_revision']:
                raise Error('分镜或报价已有更新，请核对后继续。',409)
            if action=='edit':
                _persist(app,directory,state,**_edit(app,state,data))
                return state
            _sources(app,state)
            state.update(status='rendering',progress=1,message='准备分句配音')
        else:
            raise Error('无效的操作。',404)
        _persist(app,directory,state)
        threading.Thread(target=_work,args=(app,directory,state),daemon=True).start()
        return state.copy()


def handle(app, handler, action):
    if not handler.operator_origin_allowed():
        handler.close_connection = True
        return
    try:
        data = dispatch(app,action,customers.json_body(handler))
        return handler.send_data(200,dict(ok=True,**data))
    except (ValueError,Error) as exc:
        return handler.send_data(getattr(exc,'status',400),dict(ok=False,message=str(exc)[:190]))
    except OSError:
        return handler.send_data(409,dict(ok=False,message='暂时无法读取制作进度，请检查磁盘空间。'))
