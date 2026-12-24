"""Account-only, non-generating actions used by the shared studio.

All metered operations are submitted through the existing customer queue.
Never pass unrecognised actions to the operator handler or its process-wide queue.
"""
import re
import customers
from customer_store import Error


def voice_catalog(app,store,owner):
    import avatar_library, customer_media
    info=customer_media.capabilities(store,app.ORIGINAL)['cloud_narration']
    provider=info['provider']
    rows=[dict(id=v['id'],name=v.get('name') or v['id'],provider=provider)
          for v in info['voices'] if isinstance(v,dict) and v.get('id')]
    voices=[dict(v,provider=provider) for v in avatar_library.list_entries(store,owner)['voices']
            if info['ready'] and v.get('can_narrate')]
    default=(('minimax-' if provider=='minimax' else 'bailian-')+rows[0]['id']) if rows else ''
    return dict(minimax_presets=rows if provider=='minimax' else [],
                cosyvoice_presets=rows if provider=='cosyvoice' else [],voices=voices,
                default_voice_key=default,minimax_notice='' if info['ready'] else info['reason'])


def handle(app,handler,store,owner,path,query):
    if handler.command=='GET':
        if path=='/api/creator/account':
            with store.connect() as db:
                account=store.account(owner,db)
                held,used,count=db.execute(
                    "SELECT coalesce(sum(CASE WHEN accounting='held' AND billing_mode='budget' THEN amount ELSE 0 END),0),"
                    "coalesce(sum(CASE WHEN accounting='estimated' AND billing_mode='budget' THEN amount ELSE 0 END),0),"
                    "coalesce(sum(CASE WHEN accounting IN ('held','estimated') THEN 1 ELSE 0 END),0) FROM jobs WHERE owner=?",
                    (owner,)).fetchone()
                data=dict(account_id=owner,name=account['name'],task_limit=account['task_limit'],task_count=count,
                          held_fen=held,estimated_used_fen=used,available_fen=max(0,account['budget']-held-used),
                          wallet=store._wallet_summary(db,owner,account))
            return customers.reply(handler,data)
        if path=='/api/creator/promo-narration':
            return customers.reply(handler,voice_catalog(app,store,owner))
        if path=='/api/natural-voice/catalog':
            import natural_voice
            result=natural_voice.catalog(app.ORIGINAL)
            result['voices']=[v for v in result['voices'] if v['id'] in ('Serena','Vivian','Dylan','Uncle_fu')]
            result['ready']=result['mode']=='local-qwen'
            result['service_note']='使用已开通的音色，提交前确认本次用量。'
            return customers.reply(handler,result)
        if path=='/api/creator/mix-source':
            asset=query.get('asset','')
            if not re.fullmatch('[a-f0-9]{32}',asset):
                raise Error('请选择已完成的作品。')
            with store.connect() as db:
                row=db.execute("SELECT id FROM jobs WHERE owner=? AND status='completed' AND kind IN ('promo','caption_render') "
                               "AND json_extract(result,'$.asset')=? LIMIT 1",(owner,asset)).fetchone()
                from promo_levels import customer_stems_job
                jid=row['id'] if row and customer_stems_job(db,owner,row['id']) else ''
            return customers.reply(handler,dict(job=jid))
    if handler.command=='POST':
        if path.startswith('/api/creator/delivery/'):
            action=path.removeprefix('/api/creator/delivery/')
            if action in {'profile','shops','save','inspect','copies','export'}:
                import studio_delivery
                return customers.reply(handler,studio_delivery._dispatch(app,handler,action))
        if path.startswith('/api/creator/talk/'):
            action=path.removeprefix('/api/creator/talk/')
            if action in {'history','restore','reference','export','check'}:
                import talk_studio
                return talk_studio.handle(app,handler,action)
    raise Error('该功能未向当前账号开放，已保留你的作品。',403)
