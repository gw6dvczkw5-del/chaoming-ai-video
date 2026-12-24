"""Shared drafting, template and title prompts; only the customer's configured
writing service, assets, merchant records and durable script quotes are used.
"""
import base64
import json
from pathlib import Path

from customer_store import Error, dump


def _shop(store, owner, template, db=None):
    if not template['shop_id']:
        return {'name': template['merchant']}
    import promo_library
    row = promo_library.get_merchant(store, owner, template['shop_id'], db=db)
    return {k: row.get(k, '') for k in ('name','industry','facts','address','offer_conditions')}


def validate(store, owner, payload, db):
    import creator
    import creator_titles
    import promo_template_writer as templates
    project, action = payload['project'], payload.get('studio_action')
    clean = {'project':project, 'studio_action':action}
    try:
        if action == 'photo_story':
            import customer_studio_photo
            data=customer_studio_photo.validate(store,owner,payload,db)
            clean.update(photos=data['photos'], photo_ids=data['photos'], lines=data['lines'])
        elif action == 'director':
            import customer_studio_director
            clean.update(customer_studio_director.validate(store,owner,payload,db))
            clean.update(project=project, studio_action=action)
        elif action == 'draft_script':
            brief = creator.script_brief(payload)
            if not (brief['topic'] or brief['facts']):
                raise Error('请先填写本条主题或已经核实的资料。')
            clean.update(brief)
        elif action == 'rewrite_promo_template':
            raw = payload.get('template_input')
            if not isinstance(raw, dict):
                raise Error('请先选择剪辑模板。')
            template = templates.validate(raw)
            if template.get('auto_cut'):
                import promo_template_cut
                promo_template_cut.customer_paths(store,owner,project,template['sources'],db)
                clean['clips'] = [{'asset': aid} for aid in template['sources']]
                clean['mode'] = 'visual'
            # Keep the metadata-only shot descriptions out of the asset list.
            if template['clips'] and 'reference_guidance' in template['clips'][0]:
                template['reference_guidance'] = [shot.pop('reference_guidance') for shot in template['clips']]
            shop = _shop(store, owner, template, db)
            if 'confirmed_shop' in payload and shop != payload['confirmed_shop']:
                raise Error('门店资料已更改，请重新确认改写。',409)
            clean.update(template_input=template, confirmed_shop=shop)
        elif action == 'titles':
            title = creator_titles.validate(payload)
            if title['source']:
                row = store.asset(owner,title['source'],project,db)
                types = creator.VIDEO if title['mode']=='visual' else creator.VIDEO | creator.AUDIO
                if row['ext'] not in types or not store.asset_path(row).is_file():
                    raise Error('请重新选择当前作品里的标题参考素材。')
            if title['mode']=='visual' or not title['source']:
                title.update(cues=[],caption_source_hash='')
            elif title['cues']:
                title['cues'] = creator.validate_cues(title['cues'])
            clean.update(title)
        else:
            raise Error('当前写作方式不可用。')
        if len(dump(clean).encode('utf-8')) > 180000:
            raise Error('标题或文案资料过长，请精简后再试。')
    except (ValueError, TypeError) as exc:
        raise Error(str(exc)[:160] if isinstance(exc, ValueError) else '请检查写作资料格式。') from None
    return clean


def _cloud(config, prompt, schema, images, mark_submitted):
    import customer_services as services
    content=[{'type':'text','text':prompt+'\n请严格按此 JSON schema 输出：\n'+dump(schema)}]
    for image in images:
        data = base64.b64encode(Path(image).read_bytes()).decode()
        content.append({'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+data}})
    result=services.post_json(config['writer_base_url']+'/chat/completions',
        services.protect(config['writer_key'],decrypt=True),
        {'model':config['writer_model'],'messages':[{'role':'user','content':content}],
         'stream':False,'enable_thinking':False,'max_tokens':6000},mark_submitted)
    try:
        import llm
        reply=result['choices'][0]['message']['content']
        if isinstance(reply,str) and len(reply)<=100000:
            value=llm.to_json(reply)
            if isinstance(value,dict):
                return value
    except (IndexError,KeyError,TypeError,ValueError):
        pass
    raise Error('写作服务没有返回完整文案，已保留原稿。',502)


def run(store,row,workspace,job,clean,config,mark_submitted):
    import creator
    import creator_titles
    import customer_media
    import creative_presets
    import promo_template_writer as templates
    action=clean['studio_action']
    submitted=False
    def write(prompt,schema,images=()):
        nonlocal submitted
        if submitted:
            raise Error('本次报价仅对应一次写作请求，请查看原任务。',409)
        images=[Path(image).resolve() for image in images]
        if any(not image.is_relative_to(workspace.ROOT.resolve()) or image.suffix.lower() not in {'.jpg','.jpeg'}
               or not image.is_file() or image.stat().st_size>4*1024**2 for image in images):
            raise Error('请重新检查本次作品的抽样图片。')
        submitted=True
        if config['writer_mode']=='local_codex':
            import assistant_chat
            import promo_script
            options=promo_script.local_vision_options(config)
            mark_submitted()
            return assistant_chat.local_model_json(prompt,schema,images,**options)
        return _cloud(config,prompt,schema,images,mark_submitted)

    string={'type':'string'}
    strings={'type':'array','items':string}
    def contract(fields):
        return {'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}

    if action=='photo_story':
        import customer_studio_photo
        result=customer_studio_photo.run(store,row,workspace,job,clean,write)
    elif action=='director':
        import customer_studio_director
        result=customer_studio_director.run(store,row,workspace,job,clean,write)
    elif action=='titles':
        data=dict(clean)
        if data.get('source'):
            _,data['source'],_=customer_media._stage(store,row,data['source'],workspace)
        result=creator_titles.run(workspace,job,data,delegated=write)
        for key in ('url','source','engine'):
            result.pop(key,None)
    elif action=='draft_script':
        job.update(progress=30,message='正在按门店资料起草口播…')
        brief=creator.script_brief(clean)
        raw=write(creator.script_prompt(brief),contract({'script':string,'title':string,'tags':strings}))
        result={'data':creator.script_result(raw)}
    else:
        job.update(progress=30,message='正在按剪辑模板逐镜改写…')
        template=templates.validate(clean['template_input'])
        shop=clean['confirmed_shop']
        if template.get('auto_cut'):
            import promo_template_cut
            paths=promo_template_cut.customer_paths(store,row['owner'],row['project'],template['sources'])
            result=promo_template_cut.plan(workspace,job,template,shop,paths,write,
                                           store=store,owner=row['owner'])
        else:
            brief=creative_presets.brief(template['template'],template['roles'])
            shots=templates._shot_plan(template,brief)
            raw=write(templates._prompt(template,shop,brief,shots),contract({'lines':strings}))
            result={'lines':templates._parse(dump(raw),shots,shop,template['facts'],template.get('template_fields'))}
    result['studio_action']=action
    return {'type':'data','result':result}
