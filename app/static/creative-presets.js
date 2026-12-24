(() => {
  'use strict';
  const tones = {natural:'自然聊天', warm:'温暖真诚', steady:'稳重介绍', bright:'轻快推荐', curious:'好奇带逛', relaxed:'松弛慢聊'};
  const voices = {Serena:'温柔女声', Vivian:'明快女声', Uncle_fu:'沉稳男声', Dylan:'亲切男声'};
  const palettes = {'wg-visit':['#fffaf2','#ffdf53','#262218'], 'wg-014':['#fff4e7','#ffa34f','#3f231f'],
    'wg-shop-clean':['#fff','#ffe36f','#26372f'], 'wg-shop-offer':['#ff9a56','#fff','#392b23'],
    'wg-shop-story':['#ffa6c8','#fff','#352737'],
    'wg-023':['#d9ef92','#ffffff','#1d372e'], 'wg-000':['#fff7ef','#a9e4ff','#243249'],
    'wg-016':['#f9efff','#ffb9ef','#3a2449']};
  const node=(tag, text, className)=>{
    const element=document.createElement(tag);
    if(text) element.textContent=text;
    if(className) element.className=className;
    return element;
  };
  function button(text, run, className){
    const el=node('button',text,className);el.type='button';el.onclick=run;return el;
  }
  function choose(control, value, event='change'){
    if(!control || control.disabled || control.value===value) return false;
    if(control.tagName==='SELECT' && !Array.from(control.options).some(opt=>opt.value===value&&!opt.disabled))return false;
    control.value=value;control.dispatchEvent(new Event(event,{bubbles:true}));return true;
  }
  function visualCard(name,id,palette,fn){
    const card=button('',fn,'fx-deck-card fx-style-card');
    const swatch=node('span',null,'fx-style-swatch');
    swatch.style.setProperty('--fx-tone-a',palette[0]);swatch.style.setProperty('--fx-tone-b',palette[1]);swatch.style.setProperty('--fx-tone-bg',palette[2]);
    swatch.append(node('b','今晚一起逛逛'),node('small','从实拍开始'),node('span','带你看看这家店','fx-subtitle-sample'));
    card.append(swatch,node('span',name));card.dataset.value=id;return card;
  }
  function deck({select, kind, preview, url, prefix='.', filter, title, max=7, cardsOnly=false}){
    if(!select) return;
    const host=node('div',null,'fx-deck');
    const toolbar=node('div',null,'fx-deck-toolbar');
    if(title)toolbar.append(node('strong',title));
    const rack=node('div',null,'fx-deck-rack');
    rack.setAttribute('role','group');rack.setAttribute('aria-label',title||'快捷选项');
    const feedback=node('div',null,'fx-deck-feedback');
    feedback.setAttribute('role','status');
    host.append(toolbar,rack,feedback);select.parentElement.after(host);
    let previewAudio,listen,lastSignature='',previewKey='';
    if(url){previewAudio=node('audio');previewAudio.controls=true;previewAudio.hidden=true;previewAudio.preload='none';host.append(previewAudio);}
    if(preview||url){
      listen=button('试听已选',async()=>{
        const key=select.value;
        feedback.textContent='';
        try {
          if(preview){
            if(await preview()===false)throw Error();
          }else{
            const src=url(key);
            if(!src)throw Error();
            previewAudio.src=src;previewAudio.hidden=false;
            await previewAudio.play();
          }
        }catch(error){
          if(key===select.value&&error?.name!=='AbortError')feedback.textContent='暂时无法试听，请重试或换一个选项。';
        }
      },'fx-secondary');
      toolbar.append(listen);
    }
    function sync(){
      const options=Array.from(select.options).filter(o=>!o.disabled&&(filter?filter(o):!!o.value));
      const signature=JSON.stringify([select.value,select.disabled,options.map(o=>[o.value,o.textContent,o.dataset.deckNote])]);
      if(signature===lastSignature)return;
      lastSignature=signature;
      const focused=cardsOnly&&rack.contains(document.activeElement);
      rack.replaceChildren();
      const selected=options.find(o=>o.value===select.value);
      if(previewAudio&&previewKey!==select.value){
        previewAudio.pause();
        previewAudio.hidden=true;
      }
      previewKey=select.value;
      feedback.textContent='';
      if(listen){
        const available=!!selected&&(!url||!!url(select.value));
        listen.disabled=select.disabled||!available;
        if(!available)feedback.textContent=kind==='music'?'先选一首音乐，再点「试听已选」。':'请先选择可试听的音色。';
      }
      const shown=options.slice(0,max);
      if(selected&&!shown.includes(selected))shown.unshift(selected);
      for(const option of shown){
        const name=option.textContent.split(' · ')[0];
        const action=()=>{
          if(select.value===option.value){
            feedback.textContent='已选「'+name+'」。'+(listen&&!listen.disabled?'点「试听已选」即可播放。':'');
            return;
          }
          choose(select,option.value,kind==='style'?'input':'change');
        };
        const el=kind==='style'?visualCard(name,option.value,palettes[option.value]||palettes['wg-visit'],action):
          button('',action,'fx-deck-card');
        if(kind!=='style'){
          if(!option.dataset.deckNote)el.append(node('span',kind==='voice'?'声':'♫','fx-deck-icon'));
          el.append(node('span',name));
          if(option.dataset.deckNote)el.setAttribute('aria-label',name+' '+option.dataset.deckNote);
        }
        el.disabled=select.disabled;
        el.setAttribute('aria-pressed',String(select.value===option.value));rack.append(el);
      }
      host.hidden=!shown.length;
      if(cardsOnly){
        // Keep the native picker as a fallback if the cards don't cover every option.
        select.parentElement.hidden=!!selected&&shown.length===select.options.length;
        if(focused)rack.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
      }
    }
    select.addEventListener('change',sync);select.addEventListener('input',sync);select.addEventListener('fx:selection',sync);
    new MutationObserver(sync).observe(select,{childList:true,subtree:true,attributes:true,attributeFilter:['disabled']});
    sync();return sync;
  }
  function matchScore(clip,role){
    if(new RegExp(role.keywords,'i').test(clip.name||''))return 4;
    return !role.strict&&role.category!=='other'&&role.category===clip.category?2:0;
  }
  function plan(preset,clips,catalog){
    const unused=new Set(clips);
    return preset.shots.map(key=>{
      const role=catalog.roles[key];
      const picked=[...unused].map(clip=>({clip,score:matchScore(clip,role)})).sort((a,b)=>b.score-a.score)[0];
      if(picked?.score){unused.delete(picked.clip);return {role,clip:picked.clip,score:picked.score};}
      return {role,clip:null,score:0};
    });
  }
  const purposes={visit:'带人逛店',product:'介绍产品',story:'讲店里的故事',service:'展示服务',offer:'做活动'};
  const shotLabels={人:'老板或店员',门:'门头和入口',做:'动手做的过程',服:'招呼顾客或交货',品:'商品或成品',
    境:'店里环境',旧:'老照片或之前的样子',细:'近拍细节',评:'顾客同意使用的评价',夜:'晚上亮灯的样子',
    惠:'确认好的优惠和条件',房:'房间里面',穿:'试穿或试用'};
  function subjectIcon(preset){
    const paths={
      visit:'M3 10v10h18V10M2 9l2-6h16l2 6a2.5 2.5 0 0 1-5 0 2.5 2.5 0 0 1-5 0 2.5 2.5 0 0 1-5 0 2.5 2.5 0 0 1-5 0ZM9 20v-6h6v6',
      product:'M3 7h18l-1 14H4L3 7ZM8 10V6a4 4 0 0 1 8 0v4',
      story:'M8 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM1.5 21v-1a6.5 6.5 0 0 1 13 0v1M16 5a3.5 3.5 0 0 1 0 7M17 15q5 .4 5 6',
      service:'M3 14h4v7H3zM7 15l4-2 5 1q2 2-1 3h-3m4 0 4-3q3-1 2 2l-6 5-9-1M12 10 8 6C5 3 10 0 12 4c2-4 7-1 4 2Z',
      offer:'M3 8h18v4H3zM5 12v9h14v-9M12 8v13M12 8C3 8 6-3 12 8c6-11 9 0 0 0Z',
      restaurant:'M2 18h20M4 16a8 8 0 1 1 16 0M12 8V5m-2 0h4M6 21h12',
      'night-visit':'M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12ZM17 3v6m-3-3h6',
      atmosphere:'M3 4h18v15H3zM3 16l6-6 6 6 3-3 3 3M17 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0Z'
    };
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const path=document.createElementNS(svg.namespaceURI,'path');
    svg.setAttribute('aria-hidden','true');svg.setAttribute('viewBox','0 0 24 24');
    path.setAttribute('d',paths[preset.id]||paths[preset.goal]||paths.visit);
    svg.append(path);return svg;
  }
  function mount(host,adapter){
    const header=node('header',null,'fx-library-head');
    header.append(node('h2','这条视频想怎么拍？'));
    const footageHint=node('p',null,'fx-library-footage');
    const body=node('div',null,'fx-library-body');
    const nav=node('div',null,'fx-library-nav');nav.setAttribute('role','group');nav.setAttribute('aria-label','模板分类');
    const toolbar=node('div',null,'fx-library-toolbar');
    const filters=node('div',null,'fx-library-filters');
    filters.setAttribute('role','group');filters.setAttribute('aria-label','按想拍的内容筛选');
    const search=node('input');search.type='search';search.placeholder='搜一搜，比如招牌菜、酒店、团购';search.setAttribute('aria-label','搜索创作模板');
    const rack=node('div',null,'fx-library-rack');
    const panel=node('div',null,'fx-library-plan');
    const status=node('p',null,'fx-library-status');status.setAttribute('role','status');
    toolbar.append(nav,search);
    body.append(toolbar,filters,footageHint,rack,panel,status);host.replaceChildren(header,body);
    let catalog=null,group='recommend',filter='all',focused='',context='',lastSignature='';
    function readCustom(scope){
      if(!scope)return [];
      try {
        const rows=JSON.parse(localStorage.getItem('fangxin-creative-custom-v1:'+scope)||'[]');
        return Array.isArray(rows)?rows.filter(row=>row&&typeof row.name==='string'&&row.name.length<=36&&catalog.presets.some(p=>p.id===row.base)).slice(0,24):[];
      }catch{return [];}
    }
    function listFor(s){
      const base=catalog.presets;
      return [...base,...readCustom(s.scope).map(row=>{
        const preset=base.find(p=>p.id===row.base);
        const shots=Array.isArray(row.shots)&&row.shots.length&&row.shots.every(key=>Object.hasOwn(catalog.roles,key))?row.shots:preset.shots;
        return {...preset,name:row.name,custom:true,shots};
      })];
    }
    function openCustom(preset,s){
      const existing=panel.querySelector('.fx-library-custom input');
      if(existing){
        existing.focus();
        return;
      }
      const form=node('form',null,'fx-library-custom');
      const name=node('input');name.placeholder='例如：本店的每周上新';name.required=true;name.maxLength=36;
      name.setAttribute('aria-label','自定义模板名称');
      const save=node('button','保存为我的模板','fx-action');save.type='submit';
      const roles=node('fieldset',null,'fx-custom-roles');
      roles.append(node('legend','镜头顺序（留空可跳过）'));
      const picks=Array.from({length:6},(_,index)=>{
        const select=node('select');select.setAttribute('aria-label','自定义第 '+(index+1)+' 镜');
        select.append(new Option('跳过',''));
        for(const [key,role] of Object.entries(catalog.roles))select.append(new Option(shotLabels[key]||role.label,key));
        select.value=preset.shots[index]||'';roles.append(select);return select;
      });
      form.append(name,save,roles);
      form.onsubmit=event=>{
        event.preventDefault();
        if(adapter.snapshot().scope!==s.scope||!name.value.trim())return;
        const rows=readCustom(s.scope);
        if(rows.some(row=>row.name===name.value.trim())){status.textContent='这个模板名称已存在。';return;}
        if(rows.length>=24){status.textContent='已保存24个自定义模板。';return;}
        try{
          const shots=picks.map(pick=>pick.value).filter(Boolean);
          if(!shots.length){status.textContent='请至少选一个镜头类型。';return;}
          localStorage.setItem('fangxin-creative-custom-v1:'+s.scope,JSON.stringify([...rows,{name:name.value.trim(),base:preset.id,shots}]));
          group='custom';filter='all';focused='';search.value='';render(true);status.textContent='已在本设备保存这个模板，后续作品可以使用。';
        }catch{status.textContent='浏览器未能保存模板。';}
      };
      panel.append(form);name.focus();
    }
    function rank(preset,s){
      if(!s.clips.length)return ['first-visit','daily','craft'].includes(preset.id)?1:0;
      const entries=plan(preset,s.clips,catalog),found=entries.filter(item=>item.clip);
      const exact=found.filter(item=>item.score===4).length;
      const core=entries[0]?.score||0;
      const penalty=(!core&&['owner-intro','founding','review','before-after'].includes(preset.id))?6:0;
      return (exact*3+found.length+core/4)/Math.sqrt(entries.length)-penalty;
    }
    function recommended(templates,s){
      // Shared shot types (e.g. an entrance and a garden) alone don't imply an industry.
      const industry=s.industry||s.merchant||'';
      const candidates=templates.filter(p=>!p.guide?.industry||p.guide.industry.split(' ').some(word=>industry.includes(word)));
      const score=p=>rank(p,s)+(p.guide?.industry?1.5:0);
      const ranked=candidates.map(p=>({p,score:score(p)})).sort((a,b)=>b.score-a.score).map(item=>item.p);
      const choices=ranked.slice(0,3);
      // Leave one place for the store's own industry when several occasions fit the same room.
      const specialty=ranked.find(p=>p.group==='industry'&&p.guide?.industry);
      if(specialty&&!choices.includes(specialty))choices[2]=specialty;
      return choices;
    }
    function keyFor(preset){return preset.custom?preset.id+':'+preset.name:preset.id;}
    function appliedPreset(all,s){
      const base=all.find(p=>!p.custom&&p.id===s.chosen);
      if(!base||!s.recipe?.length)return base;
      const matching=all.filter(p=>p.custom&&p.id===s.chosen&&p.shots.length===s.recipe.length&&
        p.shots.every((shot,i)=>shot===s.recipe[i]));
      // Older projects only stored the base ID and shot sequence. Avoid guessing between identical copies.
      return matching.length===1?matching[0]:{...base,name:base.name+' · 自定义镜头',shots:s.recipe};
    }
    function applyPreset(preset,{arrange=false,manual=false}={}){
      const s=adapter.snapshot();
      if(!catalog||!preset||s.busy)return false;
      const previous=catalog.presets.find(item=>item.id===s.chosen);
      const assignments=plan(preset,s.clips,catalog);
      const matchedKeys=assignments.flatMap(item=>item.clip?[item.clip.key]:[]);
      adapter.apply(preset,previous,matchedKeys);
      if(arrange&&s.canArrange&&s.clips.length>1&&matchedKeys.length){
        adapter.arrange([...new Set([...matchedKeys,...s.clips.map(clip=>clip.key)])]);
      }
      focused=keyFor(preset);
      render(true);
      window.dispatchEvent(new CustomEvent('fangxin:creative-template',{detail:{
        id:preset.id,name:preset.name,goal:preset.goal,group:preset.group,manual,musicOnly:preset.musicOnly===true
      }}));
      return true;
    }
    function resetPreview(){
      focused='';status.textContent='';rack.scrollTop=0;
    }
    function render(force=false){
      const s=adapter.snapshot();
      host.hidden=!s.visible;
      if(!s.visible||!catalog)return;
      if(s.context!==context){context=s.context;group='recommend';filter='all';search.value='';resetPreview();}
      const signature=JSON.stringify([s,group,filter,search.value,focused]);
      if(!force&&signature===lastSignature)return;
      lastSignature=signature;
      const all=listFor(s),query=search.value.trim().toLowerCase();
      const builtIn=catalog.presets;
      const categories={recommend:'为你推荐',all:'全部模板',...(s.scope?{custom:'我的模板'}:{})};
      nav.replaceChildren();
      for(const [key,label] of Object.entries(categories)){
        const tab=button(label,()=>{
          if(group===key&&!query&&filter==='all'){
            rack.scrollIntoView({block:'nearest'});
            return;
          }
          group=key;filter='all';search.value='';resetPreview();render(true);
          nav.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
        },'fx-library-tab');
        if(key==='all'){
          const count=node('span',String(builtIn.length),'fx-library-total');
          count.setAttribute('aria-hidden','true');tab.append(count);
        }
        tab.setAttribute('aria-pressed',String(group===key&&!query));nav.append(tab);
      }
      filters.hidden=group!=='all'||!!query;
      filters.replaceChildren();
      if(!filters.hidden){
        const choices={all:'全部',...catalog.groups,industry:'按行业找'};
        for(const [key,label] of Object.entries(choices)){
          const option=button(label,()=>{
            if(filter===key)return;
            filter=key;resetPreview();render(true);
            filters.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
          },'fx-filter');
          option.dataset.filter=key;option.setAttribute('aria-pressed',String(filter===key));filters.append(option);
        }
      }
      const available=query?all.filter(p=>[p.name,p.originalName,p.summary,catalog.groups[p.group],
          purposes[p.goal],p.guide?.how,p.guide?.industry,...(p.guide?.fields||[]).map(field=>field.label)]
          .some(x=>x?.toLowerCase().includes(query))):
        group==='custom'?all.filter(p=>p.custom):
        group==='recommend'?recommended(builtIn,s):
        filter==='all'?builtIn:builtIn.filter(p=>p.group===filter)
          .sort((a,b)=>Number(!!b.series)-Number(!!a.series));
      const isRecommended=group==='recommend'&&!query;
      rack.classList.toggle('fx-recommended',isRecommended);
      footageHint.textContent=query?(available.length?'找到 '+available.length+' 款模板。':''):
        isRecommended?(s.clips.length?
          '根据'+(s.industry?'门店行业和 ':' ')+s.clips.length+' 段素材的名称和分类，推荐这 '+available.length+' 种拍法。':
          '先看看怎么拍，选好素材后就能用。'):
        group==='all'&&filter==='industry'?'找找你做的生意，也可以直接搜行业名。':'';
      rack.replaceChildren();panel.replaceChildren();panel.hidden=true;
      if(!available.length)rack.append(node('p',query?'没找到，换个词试试，比如「团购」或「开店」。':'点开喜欢的模板，选「另存为我的模板」，以后就能在这里找到。','fx-library-empty'));
      const applied=appliedPreset(all,s);
      const preset=available.find(p=>keyFor(p)===focused);
      for(const p of available){
        const card=button('',()=>{
          if(preset!==p){
            const top=rack.scrollTop;
            focused=keyFor(p);status.textContent='';render(true);rack.scrollTop=top;
          }
          const target=panel.querySelector('.fx-library-custom input')||panel.querySelector('h3');
          target?.focus({preventScroll:true});
          panel.scrollIntoView({block:'nearest'});
        },'fx-library-card');
        card.dataset.preset=keyFor(p);
        card.setAttribute('aria-pressed',String(preset===p));
        const title=node('strong',p.name);
        const how=p.custom?p.shots.map(key=>shotLabels[key]||catalog.roles[key].label).join('、'):(p.guide?.how||p.summary);
        const action=node('small','看拍法','fx-library-cue');
        const line=node('span',null,'fx-library-line');
        line.append(action);
        if(applied===p)line.append(node('em','本片采用'));
        card.append(subjectIcon(p),title,node('span',how,'fx-library-how'),line);
        rack.append(card);
      }
      if(!preset)return;
      panel.hidden=false;
      const heading=node('h3',preset.name);
      heading.tabIndex=-1;
      panel.append(heading);
      if(!preset.custom&&preset.guide?.opening){
        const sample=node('p',null,'fx-library-example');
        sample.append(node('b','开场示例'),'“'+preset.guide.opening+'”');
        panel.append(sample);
      }
      const assignments=plan(preset,s.clips,catalog);
      const matchedKeys=assignments.flatMap(item=>item.clip?[item.clip.key]:[]);
      const steps=(!preset.custom&&preset.guide?.steps?.length===assignments.length)?
        preset.guide.steps:preset.shots.map(key=>shotLabels[key]||catalog.roles[key].label);
      const order=node('p',null,'fx-library-example');
      order.append(node('b','建议拍法'),steps.join(' → '));
      panel.append(order);
      const details=node('details',null,'fx-library-details');
      details.append(node('summary','看看哪些素材能用'));
      const shots=node('ol',null,'fx-library-shots');
      assignments.forEach(({role,clip,score},index)=>{
        const li=node('li');
        li.append(node('b',steps[index]));
        if(s.clips.length)li.append(node('small',clip?(score===4?'文件名相近 · ':'同类素材 · ')+(clip.name||'已上传视频'):'没找到对应素材，可以换成别的画面'));
        shots.append(li);
      });
      details.append(shots);
      if(!preset.musicOnly&&adapter.suggestVoice!==false)details.append(node('p','建议用'+voices[preset.voice]+'，'+tones[preset.tone]+'的语气。'));
      if(s.canArrange&&s.clips.length>1&&matchedKeys.length){
        details.append(button('按这个顺序排素材',()=>{
          try{
            adapter.arrange([...new Set([...matchedKeys,...s.clips.map(clip=>clip.key)])]);
            render(true);status.textContent='已调整素材顺序，请预览画面。';
          }catch(error){status.textContent=error.message;}
        },'fx-secondary'));
      }
      if(s.clips.length)panel.append(details);
      if(!s.clips.length)panel.append(node('p','先给这条视频选好素材，就能用这个模板。'));
      else if(s.awaitingSelection)panel.append(node('p','使用时会从已上传的视频中挑选素材，还可以自己调整。'));
      const controls=node('div',null,'fx-library-actions');panel.append(controls);
      const use=button('用这个模板',()=>{
        try{if(!applyPreset(preset,{manual:true}))return;status.textContent='已用「'+preset.name+'」，原有台词和旁白都保留了。';}
        catch(error){status.textContent=error.message;}
      },'fx-action');
      use.disabled=!s.clips.length||s.busy;controls.append(use);
      if(s.scope&&!preset.custom)controls.append(button('另存为我的模板',()=>openCustom(preset,s),'fx-secondary'));
    }
    search.oninput=()=>{resetPreview();render(true);};
    fetch(adapter.catalog,{cache:'no-store'}).then(response=>{if(!response.ok)throw Error();return response.json();})
      .then(data=>{
        // Keep original labels searchable and leave server-side writing briefs unchanged.
        catalog={...data,presets:data.presets.map(p=>({...p,originalName:p.name,name:p.guide?.title||p.name}))};
        render(true);window.dispatchEvent(new CustomEvent('fangxin:creative-catalog-ready'));
      }).catch(()=>{status.textContent='模板库暂时无法读取，刷新页面后可重试。';});
    return {
      refresh:()=>render(),
      getPreset(id){
        if(!catalog)return null;
        const s=adapter.snapshot();
        if(s.recipe?.length&&s.chosen===id)return appliedPreset(listFor(s),s);
        return catalog.presets.find(preset=>preset.id===id)||null;
      },
      applyById(id,options){return applyPreset(catalog?.presets.find(preset=>preset.id===id),options);},
      showGroup(next,{scroll=false}={}){
        if(!catalog)return false;
        group=Object.hasOwn(catalog.groups,next)?'all':'recommend';
        filter=group==='all'?next:'all';
        resetPreview();
        search.value='';
        render(true);
        if(scroll){
          const top=host.getBoundingClientRect().top;
          if(top<0||top>innerHeight-160)host.scrollIntoView({block:'start'});
        }
        return true;
      },
      showAll(){
        render();
        group='all';
        filter='all';
        resetPreview();
        search.value='';
        render(true);
        const top=host.getBoundingClientRect().top;
        if(top<0||top>innerHeight-160)host.scrollIntoView({block:'start'});
      }
    };
  }
  window.FangxinCreativePresets={mount,deck,choose};
})();
