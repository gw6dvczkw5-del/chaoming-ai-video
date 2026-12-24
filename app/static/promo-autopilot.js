// Shared by the producer and the signed-in customer. No merchant data in browser storage.
(()=>{
  'use strict';
  const $=id=>document.getElementById(id);
  const shell=window.StudioPromo, flow=window.FangxinShopFlow;
  const memory=$('promoShopMemory'), review=$('promoPublishReview');
  if(!shell||!flow||!memory||!review)return;
  const node=(tag,text,cls)=>{
    const n=document.createElement(tag);
    if(text!=null)n.textContent=text;
    if(cls)n.className=cls;
    return n;
  };
  function button(text,run,cls=''){
    const b=node('button',text,cls);b.type='button';b.onclick=run;return b;
  }
  function field(parent,label,name,value='',placeholder='',max=160,type='text'){
    const wrap=node('label'), input=node(type==='select'?'select':type==='area'?'textarea':'input');
    wrap.append(node('span',label),input);parent.append(wrap);input.name=name;
    if(type!=='select'){
      if(type==='number'){input.type='number';input.min=0;input.max=max;input.step=1;}
      else input.maxLength=max;
      input.value=value??'';input.placeholder=placeholder;
    }
    return input;
  }
  const base='/api/creator/promo-library/';
  async function request(path,body){
    const res=await fetch(base+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
    const data=await res.json();
    if(!res.ok||!data.ok)throw Error(data.message||'暂时无法读取门店，请重试。');
    return data;
  }
  const load=(s,project='')=>request('memory?'+new URLSearchParams({merchant_id:s.merchantId,project}));
  const metrics=r=>[r.views+' 次播放',r.completion!=null?r.completion+'% 完播':'',r.interactions!=null?r.interactions+' 次互动':''].filter(Boolean).join(' · ');
  function insight(box,data){
    if(data.suggestion)box.append(node('p','下一条建议  '+data.suggestion,'pa-insight'));
    if(!data.reports?.length)return;
    const list=node('details',null,'pa-history');
    list.append(node('summary','本店近期复盘 · '+data.reports.length+' 条'));
    for(const r of data.reports){
      const row=node('div');row.append(node('strong',r.name),node('span',metrics(r)));
      if(r.notes)row.append(node('small',r.notes));
      list.append(row);
    }
    box.append(list);
  }
  function render(box,data,project,opened=false,notice=''){
    const isReport=box===review, old=data.feedback;
    const panel=node('details',null,'pa-card'), head=node('summary');
    panel.open=opened;
    head.append(node('strong',isReport?'发布数据复盘':'门店记忆'));
    const saved=Object.values(data.preferences).some(Boolean);
    head.append(node('small',isReport?(old?metrics(old):'发布后填写，优化下一条'):
      [saved?'偏好已保存':'设置顾客和口吻',data.count?'已记住 '+data.count+' 条成片':'',data.report_count?data.report_count+' 条复盘':''].filter(Boolean).join(' · ')));
    const body=node('div',null,'pa-content');
    panel.append(head,body);box.replaceChildren(panel);
    if(isReport&&!data.can_report){
      body.append(node('p','保存成片后，可在这里填写发布数据。'),button('重新读取',()=>sync(true)));
      return;
    }
    const form=node('form'), grid=node('div',null,'pa-grid');
    body.append(form);form.append(grid);
    if(isReport){
      form.prepend(node('p','从发布平台手动填写这版成片的真实数据。建议每条都在发布后相同时间记录，例如 24 小时。'));
      field(grid,'播放量（次）','views',old?.views,'必填',999999999999,'number').required=true;
      field(grid,'完播率（%）','completion',old?.completion,'选填',100,'number').step='0.01';
      field(grid,'互动总数（次）','interactions',old?.interactions,'赞、评论、分享等',999999999999,'number');
      field(form,'复盘备注（选填）','notes',old?.notes,'例如，抖音 · 发布后 24 小时',200);
    }else{
      const p=data.preferences;
      form.prepend(node('p',data.last?'上次制作「'+data.last.name+'」。选镜时会参考同店成片，尽量换开场、换说法。':'保存后，AI 会在这家店下次按模板选镜和写旁白时沿用。'));
      field(grid,'主要顾客','audience',p.audience,'例如，周边上班族');
      field(grid,'说话风格','style',p.style,'例如，像老板招呼熟客');
      field(grid,'避免提及','avoid',p.avoid,'例如，不说价格');
    }
    const actions=node('div',null,'pa-actions'),submit=node('button',isReport?'保存复盘':'保存门店偏好','primary');
    const message=node('span',notice,'pa-note');message.setAttribute('role','status');
    actions.append(submit,message);form.append(actions);
    insight(body,data);
    async function save(remove=false){
      if(!box.contains(form)||submit.disabled)return;
      const values=Object.fromEntries(new FormData(form));
      const controls=Array.from(form.elements);
      controls.forEach(c=>c.disabled=true);message.textContent='正在保存…';
      try{
        const fresh=await request(isReport?'feedback':'memory',{...values,merchant_id:data.merchant_id,project,
            revision:data.revision,result_id:data.result_id,remove});
        if(box.contains(form))render(box,fresh,project,true,remove?'已移除本版复盘':'已保存，下次智能选镜时生效');
      }catch(e){
        message.textContent=e.message;
        if(!actions.querySelector('.pa-reload'))actions.append(button('重新读取',()=>sync(true),'pa-reload'));
      }finally{controls.forEach(c=>c.disabled=false);}
    }
    form.onsubmit=e=>{e.preventDefault();save();};
    if(isReport&&old)actions.append(button('移除本次记录',()=>{if(confirm('仅移除这版成片的复盘数据，保留作品。继续吗？'))save(true);}));
  }
  let key='',lastRequest=0;
  function sync(force=false){
    const s=shell.state();
    const active=s.active==='promo'&&s.merchantId;
    const panel=active&&s.stage==='media'?memory:active&&s.stage==='edit'&&s.step===2&&s.video&&s.id?review:null;
    const pid=panel===review?s.id:'';
    const next=panel?[panel.id,s.merchantId,pid,pid?s.video:''].join('|'):'';
    if(!force&&next===key)return;
    const ticket=++lastRequest;
    key='';memory.hidden=review.hidden=true;
    memory.replaceChildren();review.replaceChildren();
    if(!panel||s.busy)return;
    key=next;
    load(s,pid).then(data=>{
      if(lastRequest!==ticket)return;
      panel.hidden=false;render(panel,data,pid,force);
    }).catch(e=>{
      if(lastRequest!==ticket)return;
      panel.hidden=false;
      panel.replaceChildren(button((pid?'复盘':'门店记忆')+'暂不可用 · 重试',()=>sync(true)),node('small',e.message));
    });
  }
  const dialog=node('dialog',null,'pa-dialog');
  dialog.id='promoAutoDialog';dialog.setAttribute('aria-labelledby','pa-title');
  $('promoView').append(dialog);
  let submitting=false, serial=0;
  dialog.oncancel=e=>{if(submitting)e.preventDefault();};
  function voiceOptions(select){
    const selected=select.value||$('naturalVoiceSelect').value;
    const available=new Set(shell.cloudChoices());
    select.replaceChildren(new Option(available.size?'选择配音音色':'暂无可用云端音色',''));
    for(const opt of $('naturalVoiceSelect').options){
      if(!opt.disabled&&available.has(opt.value))select.add(new Option(opt.textContent,opt.value));
    }
    if(available.has(selected))select.value=selected;
    else if(!selected&&select.options.length===2)select.selectedIndex=1;
    select.required=true;
  }
  async function open(){
    if(dialog.open||submitting||shell.busy())return;
    const ticket=++serial;
    const s=shell.state(), selection=flow.directorSelection();
    const media=s.stage==='media', merchant=s.merchantId;
    const count=media?Math.max(selection.ids.length,s.clips):s.clips;
    if(!merchant||!count)return;
    const header=node('header'), intro=node('div'), title=node('h2','一键出片');
    title.id='pa-title';intro.append(title,node('p',(selection.name||s.name||'本店')+' · '+count+' 段实拍'));
    const cancel=button('取消',()=>dialog.close());
    header.append(intro,cancel);
    const status=node('p','正在读取模板和门店记忆…','pa-note');status.setAttribute('role','status');
    dialog.replaceChildren(header,status);dialog.showModal();
    const guard=()=>{
      const now=shell.state();
      if(ticket!==serial||!dialog.open||now.active!=='promo'||now.merchantId!==merchant||now.stage!==s.stage||
          now.id!==s.id||now.busy||(media&&JSON.stringify(selection.ids)!==JSON.stringify(flow.directorSelection().ids)))
        throw Error('素材或作品发生变化，请重新打开一键出片。');
    };
    try{
      const [catalog,data]=await Promise.all([fetch('/static/creative-presets.json',{cache:'no-store'}).then(r=>r.json()),load(s)]);
      guard();
      const opts=shell.multiOptions(), form=node('form'), grid=node('div',null,'pa-grid pa-pair');
      const picker=field(grid,'这次想拍什么','template','','',0,'select');
      const seconds=field(grid,'目标秒数','seconds','','按实拍自动安排',120,'number');
      seconds.min=4;
      for(const [id,name] of Object.entries(catalog.groups)){
        const group=node('optgroup');group.label=name;
        for(const p of catalog.presets.filter(p=>p.group===id))group.append(new Option(p.guide.title,p.id));
        picker.append(group);
      }
      const current=()=>catalog.presets.find(p=>p.id===picker.value);
      picker.value=[opts.current,data.last?.template_id,'first-visit'].find(id=>catalog.presets.some(p=>p.id===id));
      const how=node('p',null,'pa-how'), facts=node('div',null,'pa-grid pa-pair');
      form.append(grid,how,facts);
      const direction=field(form,'这条有什么要求（选填）','direction','','例如，开头先看院子，重点讲家庭聚餐，语气轻松一点。',200,'area');
      const voice=field(form,'旁白音色','voice','','',0,'select');
      const drafts={};
      let previous='';
      function template(){
        if(previous)drafts[previous]=Object.fromEntries([...facts.querySelectorAll('input')].map(f=>[f.name,f.value]));
        const p=current();previous=p.id;
        how.textContent=p.id==='restaurant'?'填写菜名和特色，就能用现有实拍介绍招牌菜。没拍菜也能用门头、院子和用餐区。':p.guide.how;
        facts.replaceChildren();
        for(const f of p.guide.fields||[]){
          const input=field(facts,f.label+'（选填）',f.key,(drafts[p.id]||opts.inputs?.[p.id])?.[f.key],f.placeholder);
          input.dataset.fieldKey=f.key;
        }
        facts.hidden=!facts.childElementCount;
        voice.parentElement.hidden=voice.disabled=!!p.musicOnly;
        note.textContent=(p.musicOnly?'自动选镜和配乐，无旁白。':'自动选镜、配音和配乐。')+
          (s.id?'另存新作品，原稿保留。':'自动保存到「我的作品」。')+
          (opts.customer?'按账户权限和积分确认计费。':p.musicOnly?'AI 选镜会使用额度。':'AI 选镜和云端配音会使用额度。');
        start.textContent=p.musicOnly?'开始制作纯配乐版 →':'开始自动制作 →';
      }
      const preferences=[['主要顾客','audience'],['说话风格','style'],['避免提及','avoid']]
        .filter(([,key])=>data.preferences[key]).map(([label,key])=>label+'「'+data.preferences[key]+'」');
      if(preferences.length||data.count||data.suggestion){
        const hint=node('div',null,'pa-insight');
        if(preferences.length)hint.append(node('div','沿用本店偏好 · '+preferences.join(' / ')));
        if(data.count)hint.append(node('div','已记住 '+data.count+' 条成片，优先换开场、旁白和镜头。'));
        if(data.suggestion)hint.append(node('div','下一条建议 · '+data.suggestion));
        form.append(hint);
      }
      const foot=node('footer'), start=node('button','','primary');start.id='promoAutoStart';
      const note=node('small');
      status.textContent='';
      foot.append(note,start);form.append(status,foot);
      picker.onchange=template;template();voiceOptions(voice);
      const observer=new MutationObserver(()=>voiceOptions(voice));
      observer.observe($('naturalVoiceSelect'),{childList:true,subtree:true});
      dialog.addEventListener('close',()=>observer.disconnect(),{once:true});
      form.onsubmit=async e=>{
        e.preventDefault();
        if(submitting)return;
        try{
          guard();
          const preset=current(), fields={};
          for(const input of facts.querySelectorAll('input'))if(input.value.trim())fields[input.name]=input.value.trim();
          if(!preset.musicOnly&&!shell.cloudChoices().includes(voice.value))throw Error('请先选择可用的云端音色。');
          const brief={direction:direction.value.trim(),seconds:Number(seconds.value),voice:preset.musicOnly?'':voice.value};
          submitting=true;cancel.disabled=start.disabled=true;
          status.textContent='正在准备门店实拍…';
          const materials=media?await flow.prepareAuto(merchant):null;
          if(shell.state().merchantId!==merchant||shell.busy())throw Error('门店尚未准备好，请稍后重试。');
          dialog.close();
          await window.PromoUpgrade.auto({preset,fields,brief,materials});
        }catch(err){status.textContent=err.message;}
        finally{submitting=false;cancel.disabled=start.disabled=false;sync();}
      };
      dialog.append(form);picker.focus();
    }catch(e){status.textContent=e.message;}
  }
  window.PromoAutopilot={open,sync};
  sync();
})();
