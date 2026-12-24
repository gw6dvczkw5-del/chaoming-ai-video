/* Shared shop planner. No background submission on page load or after refresh. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const flow=window.FangxinShopFlow;
  const customer=window.CustomerStudio;
  if(!flow||!$('promoView'))return;
  const dialog=document.createElement('dialog');
  dialog.id='shopDirector';
  dialog.setAttribute('aria-labelledby','shopDirLabel');
  dialog.innerHTML='<header><div><small id="shopDirShop"></small><h2 id="shopDirLabel">智能导演</h2></div><button id="shopDirClose" aria-label="关闭智能导演">×</button></header><div id="shopDirContent"></div><p id="shopDirError" role="alert" hidden></p><footer id="shopDirActions"></footer>';
  document.body.append(dialog);
  const content=$('shopDirContent'),actions=$('shopDirActions');
  let selection,epoch=0,timer,mixer;
  const node=(tag,text,cls='')=>{
    const el=document.createElement(tag);
    if(text!==undefined)el.textContent=text;
    if(cls)el.className=cls;
    return el;
  };
  function button(label,run,primary=false){
    const b=node('button',label,primary?'sd-go':''); b.type='button'; b.onclick=run;return b;
  }
  function choice(label,items,value){
    const field=node('label',label);
    const el=node('select');
    for(const [key,name] of items)el.append(new Option(name,key));
    el.value=value;field.append(el);
    return field;
  }
  function reset(title){
    clearTimeout(timer);
    mixer?.destroy();mixer=null;
    $('shopDirLabel').textContent=title;
    content.querySelector('video')?.pause();
    content.replaceChildren();actions.replaceChildren();
    dialog.classList.remove('sd-done');
    $('shopDirError').hidden=true;
    content.scrollTop=0;
  }
  const memory=()=>selection?.shop_id?'studio:director:'+(customer?customer.account+':':'')+selection.shop_id:'';
  function remember(key){try{if(memory())localStorage.setItem(memory(),key);}catch{}}
  function last(){try{return localStorage.getItem(memory())||'';}catch{return '';}}
  const go=(msg,action)=>{
    const b=button(msg,action,true);
    b.id='shopDirNext';actions.append(b);return b;
  };
  const fail=message=>{$('shopDirError').textContent=message;$('shopDirError').hidden=false;};
  async function request(action,body){
    if(!dialog.open)return;
    const id=++epoch;
    clearTimeout(timer);
    const submit=$('shopDirNext');
    if(submit){submit.disabled=true;submit.setAttribute('aria-busy','true');}
    $('shopDirError').hidden=true;
    try{
      const resp=await fetch('/api/creator/promo-director/'+action,{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const data=await resp.json();
      if(id!==epoch||!dialog.open)return;
      if(customer&&data.recoverable){
        fail(data.message);
        actions.replaceChildren(button('返回设置',setup));
        go('查询进度',()=>poll(body.request_id));
        return;
      }
      if(!resp.ok||!data.ok)throw Error(data.message||'暂时无法读取进度');
      if(selection?.shop_id && data.shop_id!==selection.shop_id)throw Error('当前门店已更换，请重新选择。');
      if(!selection)selection={shop_id:data.shop_id,name:data.brief.name,ids:data.ids};
      remember(data.request_id);
      show(data);
    }catch(error){
      if(id!==epoch||!dialog.open)return;
      if(submit){submit.disabled=false;submit.removeAttribute('aria-busy');}
      fail(error instanceof TypeError?'连接暂时中断，请查询进度，无需重复生成。':error.message);
      if(!submit||error instanceof TypeError){
        actions.replaceChildren(button('返回设置',setup));
        go('查询进度',()=>poll(body.request_id));
      }
    }
  }
  function poll(request_id){request('status',{request_id});}
  function setup(){
    ++epoch;
    reset('这条片，想打动谁？');
    if(!selection?.shop_id||!selection.ids.length||selection.incomplete){
      content.append(node('p','请在「本店素材库」勾选这家门店的实拍。仅保存在作品里的素材，请先存到门店库。'));
      go('知道了',()=>dialog.close());return;
    }
    const group=node('div',undefined,'sd-grid');
    const goal=choice('宣传目的',[['visit','吸引顾客到店'],['product','推荐一款产品'],['service','展示服务过程'],['story','讲门店故事'],['offer','介绍优惠活动']],'visit');
    const length=choice('时长参考',[['15','约 15 秒'],['22','约 22 秒'],['30','约 30 秒']],'22');
    group.append(goal,length);
    const person=node('label','想吸引的顾客或主打亮点（选填）');
    const input=node('input');input.placeholder='例如，想约老朋友吃饭，找个能慢慢聊的地方';input.maxLength=180;
    person.append(input);
    const note=node('div',undefined,'sd-panel');
    note.append(node('strong','从实拍里挑一个好开头'),node('p',customer?
      '先看分镜、标题和旁白。采用后回到剪辑页，选音色、配乐，再生成成片。':
      '先看分镜和台词，满意再配音。成片会按说话节奏剪辑，配上现场声和音乐，再抽查画面。'));
    content.append(group,person,note,node('small',customer?
      '本次只生成分镜方案。配音与出片会分别提示用量，确认后再提交。':
      '看图和审片使用本机 Codex 额度。配音前单独报价，成片按 9:16 竖屏另存。'));
    if(last())actions.append(button('上次制作',()=>{const key=last();reset('正在读取进度');poll(key);}));
    go('生成分镜 →',()=>{
      const request_id=crypto.randomUUID().replaceAll('-','');
      const body={request_id,shop_id:selection.shop_id,ids:selection.ids,goal:goal.lastChild.value,
        seconds:Number(length.lastChild.value),audience:input.value.trim()};
      if(!customer)remember(request_id);
      request('plan',body);
    });
  }
  const tones=[['opening','明快开场'],['experience','温暖讲述'],['detail','轻松聊天'],['invite','带笑邀约']];
  const positions=[['early','取前段'],['middle','取中段'],['late','取后段']];
  function draft(data){
    const {plan,quote,request_id}=data;
    reset('确认开头和旁白');
    const summary=node('div',undefined,'sd-panel');
    summary.append(node('strong',plan.title+' · '+plan.subtitle),node('p',plan.audience),node('p','开头 3 秒 · '+plan.hook));
    content.append(summary);
    const details=node('details'),count=plan.lines.length;
    details.append(node('summary',(customer?'查看或修改标题、台词和取景':'查看或修改标题、台词和语气')+' · '+count+' 镜'));
    const edit=(value,max,label)=>{
      const field=node('input');field.value=value;field.maxLength=max;field.setAttribute('aria-label',label);return field;
    };
    const title=edit(plan.title,14,'视频标题'),sub=edit(plan.subtitle,18,'视频副标题');
    const pair=node('div',undefined,'sd-grid');pair.append(title,sub);details.append(pair);
    const rows=plan.lines.map((line,i)=>{
      const row=node('div',undefined,'sd-line'),field=edit(line.text,42,'第 '+(i+1)+' 镜旁白');
      field.placeholder='留空，只保留画面和环境声';
      const tone=choice('',tones,line.tone).lastChild;
      tone.setAttribute('aria-label','第 '+(i+1)+' 镜语气');
      const pos=choice('',positions,line.focus||'middle').lastChild;
      pos.setAttribute('aria-label','第 '+(i+1)+' 镜位置');
      row.append(node('small',(i+1)+'　'+line.label),field,tone,pos);details.append(row);
      if(customer){tone.remove();field.placeholder='留空，只保留画面';row.style.gridTemplateColumns='minmax(0,1fr) minmax(75px,23%)';}
      return {field,tone,pos};
    });
    content.append(details);
    for(const a of plan.advice)content.append(node('p','建议补拍 · '+a,'sd-tip'));
    if(customer){
      details.open=true;
      content.append(node('small','采用后可以继续修改台词和音色。配音将单独确认用量。'));
      actions.append(button('重选目的',setup));
      const accept=go('采用并选配音 →',async()=>{
        accept.disabled=true;
        try{
          if(await window.CustomerStudioDirector.adopt(data,{title:title.value,subtitle:sub.value,
            edits:rows.map(({field,pos})=>({text:field.value,focus:pos.value}))})){
            dialog.close();
            $('naturalVoicePanel').open=true;
            $('naturalVoiceSelect').scrollIntoView({block:'center'});
            $('naturalVoiceSelect').focus({preventScroll:true});
          }
        }catch(error){fail(error.message);}
        finally{accept.disabled=false;}
      });
      return;
    }
    const caption=node('small','MiniMax 温润男声 · 按句调整语气 · '+(quote.reused?'使用已生成配音':'预计 ¥'+(quote.amount_fen/100).toFixed(2)));
    content.append(caption);
    actions.append(button('重选目的',setup));
    const cmd={request_id,quote_revision:quote.quote_revision};
    const confirm=go('生成宣传片 →',()=>request('render',cmd));
    details.oninput=details.onchange=()=>{
      caption.textContent='台词或标题已修改，请先更新方案和报价。';
      confirm.textContent='更新方案和报价';
      confirm.onclick=()=>request('edit',{...cmd,title:title.value,subtitle:sub.value,
        lines:rows.map(({field,tone,pos})=>({text:field.value,tone:tone.value,focus:pos.value}))});
    };
  }
  function complete(data){
    reset('成片预览');
    dialog.classList.add('sd-done');
    const player=node('video');player.src=window.WorkbenchMediaPlayback?.previewUrl(data.video)||data.video;player.controls=true;player.playsInline=true;player.preload='auto';
    player.setAttribute('aria-label',data.name);
    const side=node('div',undefined,'sd-side');
    side.append(node('h3',data.plan.title),node('small',data.seconds.toFixed(1)+' 秒 · '+data.plan.lines.length+' 镜 · '+data.quote.voice_name));
    const review=node('div',undefined,'sd-panel');
    review.append(node('strong','成片检查'));
    if(data.review)review.append(node('p',data.review.summary));
    if(data.technical)review.append(node('small','已检查音量、音画时长、黑场和定格'));
    for(const issue of data.warnings)review.append(node('p',issue,'sd-tip'));
    for(const advice of data.review?.advice||[])review.append(node('p','建议 · '+advice));
    const audio=node('details');audio.append(node('summary','配乐与现场声'));
    for(const s of data.music)audio.append(node('p',s.start.toFixed(1)+'–'+s.end.toFixed(1)+' 秒　'+s.title));
    for(const s of data.sounds.filter(s=>s.source!=='silence'))audio.append(node('p','第 '+s.index+' 镜　'+s.reason));
    const refine=node('details');refine.append(node('summary','调整取景 · 复用现有配音'));
    const positionsByShot=data.plan.lines.map((l,i)=>{
      const field=choice((i+1)+'　'+l.label,positions,l.focus||'middle');
      refine.append(field);return field.lastChild;
    });
    refine.append(node('small','保存为本作品的新版本，审片会使用本机 Codex 额度。'));
    const recut=button('按新取景重剪',()=>{
      const request_id=crypto.randomUUID().replaceAll('-','');
      recut.disabled=true;
      request('recut',{parent:data.request_id,request_id,focus:positionsByShot.map(p=>p.value)});
    });
    recut.disabled=true;
    refine.onchange=()=>{recut.disabled=!!mixer?.dirty||!positionsByShot.some((p,i)=>p.value!==(data.plan.lines[i].focus||'middle'));};
    refine.append(recut);
    content.append(player,side);
    const link=node('a','下载成片','sd-go');link.href=data.video;link.download=data.name+'-成片.mp4';
    const project=node('a','打开作品');project.href='/?project='+data.project_id;
    if(!params.has('project')){project.target='_blank';project.rel='noopener';}
    actions.append(project,link);
    mixer=window.PromoLevels?.mount({
      container:side,player,params:()=>({request_id:data.request_id}),
      canSave(){
        const editor=window.StudioPromo?.state();
        if(editor?.id===data.project_id&&editor.dirty&&editor.video===data.video)
          return '作品有未保存的修改，请先保存作品。';
      },
      onChange(dirty,saving){
        link.textContent=dirty?'下载已保存版':'下载成片';
        $('shopDirClose').disabled=saving;
        refine.onchange();
      },
      onSaved(next){
        const previous=data.video;
        Object.assign(data,next);
        remember(data.request_id);
        link.href=data.video;
        const loc=new URL(location.href);
        if(loc.searchParams.get('project')===data.project_id){
          loc.searchParams.set('director',data.request_id);
          history.replaceState(history.state,'',loc);
        }
        const editor=window.StudioPromo?.state();
        if(editor?.id===data.project_id&&editor.video===previous&&!editor.dirty&&!editor.busy)
          window.StudioPromo.open(data.project_id);
      }
    });
    side.append(node('p',data.plan.audience),review,audio,refine);
  }
  function show(d){
    $('shopDirShop').textContent=d.brief.name+'　/　智能导演';
    if(d.status==='ready')return draft(d);
    if(d.status==='completed')return complete(d);
    if(d.status==='failed'){
      reset('本次制作已停止');
      content.append(node('p',d.message));
      go('返回设置',setup);return;
    }
    const label=d.status==='planning'?'正在查看门店实拍':'正在制作宣传片';
    if(!$('shopDirProgress')){
      reset(label);
      const bar=node('progress');bar.max=100;bar.id='shopDirProgress';bar.setAttribute('aria-label',label);
      const message=node('strong');message.id='shopDirMsg';message.setAttribute('role','status');
      content.append(message,bar,node('small','可以先关闭，点「智能导演」继续查看进度。'));
      actions.append(button('后台继续',()=>dialog.close()));
    }
    $('shopDirProgress').value=d.progress;
    $('shopDirMsg').textContent=d.message+'　'+d.progress+'%';
    timer=setTimeout(()=>poll(d.request_id),1600);
  }
  $('shopDirClose').onclick=()=>dialog.close();
  dialog.oncancel=e=>{if(mixer?.saving)e.preventDefault();};
  dialog.onclose=()=>{
    clearTimeout(timer);epoch++;content.querySelector('video')?.pause();
    mixer?.destroy();mixer=null;content.replaceChildren();
    window.StudioDelivery?.refresh();
  };
  function open(token=''){
    selection=flow.directorSelection();
    $('shopDirShop').textContent=(selection.name||'门店宣传片')+'　/　'+selection.ids.length+' 段实拍';
    dialog.showModal();
    if(token||last()){
      const key=token||last();
      reset('正在读取上次制作');
      if(token){selection=null;poll(key);return;}
      const id=++epoch;
      fetch('/api/creator/promo-director/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:key})})
        .then(r=>r.json()).then(d=>{
          if(epoch!==id||!dialog.open)return;
          if(d.shop_id===selection.shop_id&&(['planning','rendering'].includes(d.status)||
             d.status==='ready'&&d.ids.join()===selection.ids.join()))show(d);
          else setup();
        }).catch(()=>{if(epoch===id)setup();});
    }else setup();
  }
  const report=button('查看导演审片',()=>open(report.dataset.token));
  report.id='shopDirReview';report.hidden=true;$('promoResultLinks')?.prepend(report);
  function result(video){
    const match=/^\/results\/promo-([a-f0-9]{32})\.mp4$/.exec(video);
    report.hidden=!!customer||!match;report.dataset.token=match?.[1]||'';
  }
  window.ShopDirector={open,result};
  const edit=button('智能导演',()=>open());edit.id='shopDirEditor';
  $('quickMixPanel')?.querySelector('.quick-mix-heading')?.append(edit);
  const params=new URLSearchParams(location.search);
  const token=params.get('director');
  if(!customer&&/^[a-f0-9]{32}$/.test(token||'')&&params.get('project'))open(token);
})();
