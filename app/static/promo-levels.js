/* Local mix preview. Both pages use the same player, sliders and commit semantics. */
(() => {
  'use strict';
  const node=(type,text,cls)=>{
    const el=document.createElement(type);
    if(text)el.textContent=text;
    if(cls)el.className=cls;
    return el;
  };
  async function post(url,body,signal){
    const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
                               body:JSON.stringify(body),signal});
    const data=await res.json();
    if(!res.ok||!data.ok)throw Error(data.message||'暂时无法调音，请稍后再试。');
    return data;
  }
  function mount({container,player,customer=false,params,onSaved,onChange,canSave}){
    const base=customer?'/api/customer/promo-mix/':'/api/creator/promo-director/mix-';
    const events=new AbortController();
    const {signal}=events;
    let sound,info,dirty=false,saving=false,failed=false;
    const box=node('section',null,'promo-levels');
    box.setAttribute('aria-label','成片音量调节');
    const head=node('div',null,'pl-head'),reset=node('button','还原'),save=node('button','保存音量','pl-save');
    reset.type=save.type='button';
    if(!customer){save.id='sdMixSave';reset.id='sdMixReset';}
    reset.title='还原到上次保存的音量';
    reset.disabled=save.disabled=true;
    head.append(node('strong','音量调节'),reset);
    const status=node('span','正在准备试听…','pl-status');
    status.setAttribute('role','status');
    const controls=node('div',null,'pl-tracks'),bottom=node('div',null,'pl-controls');
    bottom.append(status,save);
    box.append(head,controls,bottom);
    container.append(box);
    const rows={};
    const levels=()=>({voice:Number(rows.voice?.value??100),music:Number(rows.music?.value??100)});
    function update(message){
      for(const input of Object.values(rows)){
        input.disabled=saving||failed;
        input.nextElementSibling.textContent=input.value+'%';
        input.style.setProperty('--fill',Number(input.value)/2+'%');
        input.setAttribute('aria-valuetext',input.value+'%');
      }
      dirty=!failed&&Object.keys(rows).some(k=>Number(rows[k].value)!==info.levels[k]);
      box.dataset.dirty=String(dirty);
      box.dataset.saving=String(saving);
      save.disabled=reset.disabled=saving||!dirty;
      save.textContent=saving?'保存中…':'保存音量';
      status.textContent=message||(dirty?'试听中，尚未保存':'边播边调，100% 为初始音量');
      onChange?.(dirty,saving);
    }
    function fail(message){
      if(signal.aborted)return;
      failed=true;
      update(message);
      box.classList.add('pl-unavailable');
      controls.hidden=true;
      reset.hidden=save.hidden=true;
    }
    function preview(){
      const v=levels();
      update();
      sound.set(v.voice,v.music);
    }
    reset.onclick=()=>{
      for(const [k,input] of Object.entries(rows))input.value=info.levels[k];
      preview();
    };
    save.onclick=async()=>{
      if(!dirty||saving||failed)return;
      const guard=canSave?.();
      if(guard){update(guard);return;}
      saving=true;
      update('仅更新声音，保留画面和字幕');
      const values=levels();
      let data;
      try {
        data=await post(base+'save',{...params(),revision:info.revision,...values});
      } catch(error){
        if(signal.aborted)return;
        saving=false;
        update(error instanceof TypeError?'连接中断，请重新打开作品核对保存结果。':error.message);
        return;
      }
      if(signal.aborted)return;
      info.revision=customer?data.result.asset:data.revision;
      info.levels=values;
      const playing=!player.paused&&!player.ended;
      const position=player.ended?0:player.currentTime;
      const rate=player.playbackRate;
      player.pause();
      sound.commit();
      const src=customer?data.result.url:data.video;
      player.addEventListener('loadedmetadata',()=>{
        player.currentTime=Math.min(position,player.duration||0);
        player.playbackRate=rate;
        if(playing)player.play().catch(()=>{});
      },{once:true,signal});
      player.src=window.WorkbenchMediaPlayback?.previewUrl(src)||src;
      saving=false;
      update('音量已保存，可以下载新版');
      onSaved(data);
    };
    async function prepare(){
      try{
        info=await post(base+'info',params(),signal);
        if(signal.aborted)return;
        sound=window.ShopDirectorAudio.attach(player,info.tracks,fail,info.levels);
        for(const [k,name] of [['voice','人声'],['music','背景音乐']]){
          if(!info.tracks[k])continue;
          const label=node('label',null,'pl-row');
          const input=node('input');
          input.type='range';input.min='0';input.max='200';input.step='1';
          input.disabled=true;
          input.value=info.levels[k];
          input.setAttribute('aria-label',name+'音量');
          if(!customer)input.id=k==='voice'?'sdVoiceGain':'sdMusicGain';
          input.oninput=preview;
          rows[k]=input;
          label.append(node('span',name),input,node('output',input.value+'%'));
          controls.append(label);
        }
        await sound.ready;
        if(!signal.aborted&&!failed)update();
      } catch(error){
        if(!failed)fail(error instanceof TypeError?'暂时无法加载分轨，可继续播放原片。':error.message);
      }
    }
    prepare();
    return {get dirty(){return dirty;},get saving(){return saving;},destroy(){
      events.abort();sound?.destroy();box.remove();
    }};
  }
  window.PromoLevels={mount};
})();
