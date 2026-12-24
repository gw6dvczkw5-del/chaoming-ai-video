(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const looks = {
    warm: ['暖调美食','wg-014','cream-bl','粗黑体 · 暖黄重点 · 奶油封面'],
    natural: ['清新户外','wg-023','forest-bl','宋体 · 薄荷绿 · 墨绿封面'],
    elegant: ['轻柔生活','wg-016','wine-tb','宋体 · 粉白 · 酒红封面'],
    precise: ['清晰讲解','wg-018','ocean-tb','黑体 · 灰白 · 深海蓝封面'],
    bright: ['热闹开场','wg-027','ink-gold-bl','粗宋体 · 红金 · 黑金封面'],
    daily: ['日常分享','wg-visit','forest-tb','粗黑体 · 白黄双行 · 墨绿封面']
  };
  function match(s) {
    const t=[s.goal,s.title,s.speech,s.industry].join(' ');
    if(/优惠|团购|促销|开业|折扣|特价|限时/.test(t))return 'bright';
    if(/培训|课程|科普|讲解|教程|科教|知识|科技|企业|\bAI\b/i.test(t))return 'precise';
    if(/化妆|美发|美甲|美容|美业|穿搭|服装|写真/.test(t))return 'elegant';
    if(/风景|自然|庭院|露营|户外|旅行|酒店|民宿/.test(t))return 'natural';
    if(/咖啡|口味|招牌菜|美食|餐饮|吃饭|菜品|翻炒|新鲜/.test(t))return 'warm';
    return 'daily';
  }
  const button = (text,run) => {
    const b=document.createElement('button'); b.type='button'; b.textContent=text;b.onclick=run;return b;
  };
  let read, changed, host, score, single, player, rows, info, auto, manual, retry, ai, apply;
  let visible=false, mode='single', plan=null, tracks=[], epoch=0, pending=false, aiChoice=null;
  let playing=-1, stopAt=0, playSession=0;
  const stamp = time => Number(Number(time).toFixed(1))+'秒';
  const locked = () => $('renderVideo').disabled;
  const source = s => s.effective_video || '';
  const details = s => ({industry:s.industry||'', speech:s.speech||'', title:s.title||'', goal:s.goal||''});
  function key(s) {
    const data=JSON.stringify([source(s),s.speech||'']);
    let id=2166136261;
    for(let i=0;i<data.length;i++)id=Math.imul(id^data.charCodeAt(i),16777619);
    return (id>>>0).toString(16);
  }
  function valid(p) {
    return p?.version===1&&typeof p.key==='string'&&Array.isArray(p.segments)&&p.segments.length>0&&
      p.segments.every(r=>r&&typeof r.track_id==='string'&&Number.isFinite(r.offset)&&r.offset>=0&&
        Number.isFinite(r.start)&&Number.isFinite(r.end)&&r.start<r.end&&Array.isArray(r.alternatives)&&
        r.alternatives.every(t=>t&&typeof t.track_id==='string'&&Number.isFinite(t.offset)&&t.offset>=0));
  }
  async function action(body) {
    const resp=await fetch('/api/creator/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data=await resp.json();
    if(!resp.ok||!data.ok)throw Error(data.message||'暂时无法读取推荐，请稍后重试。');
    return data;
  }
  function stop() {
    playSession++;
    if(!player)return;
    player.onloadedmetadata=null;
    playing=-1;
    player.pause();
    for(const control of rows.querySelectorAll('[data-listen]'))control.textContent='试听';
  }
  function listen(index,btn) {
    const current=playing; stop();
    if(current===index)return;
    const session=playSession, item=plan.segments[index];
    const track=tracks.find(t=>t.id===item.track_id);
    if(!track)return;
    playing=index;
    stopAt=item.offset+item.end-item.start;
    btn.textContent='停止';
    const fail=()=>{
      if(session!==playSession)return;
      stop();info.textContent='这段配乐暂时无法播放。请选择其他曲目或重试。';
    };
    player.volume=Number($('music_volume').value);
    player.onerror=fail;
    player.onloadedmetadata=()=>{
      if(session!==playSession)return;
      player.onloadedmetadata=null;
      player.currentTime=item.offset;
      player.play().catch(fail);
    };
    player.src=track.preview_url;
    player.load();
  }
  function drawRows() {
    stop();rows.replaceChildren();
    if(mode!=='smart'||!plan)return;
    for(const [index,item] of plan.segments.entries()){
      const row=document.createElement('li'), label=document.createElement('div');
      const role=document.createElement('strong'), sub=document.createElement('small');
      role.textContent=plan.segments.length===1?'全片配乐':(index+1)+' · '+item.role;
      sub.textContent=stamp(item.start)+' – '+stamp(item.end);
      label.append(role,sub);
      const pick=document.createElement('select');
      pick.setAttribute('aria-label','第 '+(index+1)+' 段音乐');
      const current=tracks.find(t=>t.id===item.track_id);
      if(!current)pick.add(new Option('原曲已移除，请换一首',item.track_id));
      const options=[item,...item.alternatives];
      for(const t of tracks) {
        if(options.some(o=>o.track_id===t.id))pick.add(new Option(t.name,t.id));
      }
      pick.value=item.track_id;
      pick.onchange=()=>{
        if(locked()){pick.value=item.track_id;return;}
        const next=item.alternatives.find(t=>t.track_id===pick.value);
        if(!next)return;
        const previous={track_id:item.track_id,offset:item.offset};
        item.alternatives=[...item.alternatives.filter(t=>t.track_id!==next.track_id),previous];
        item.track_id=next.track_id;item.offset=next.offset;
        drawRows();changed();
        rows.children[index]?.querySelector('select')?.focus({preventScroll:true});
        info.textContent='已更新第 '+(index+1)+' 段，其他段保持不变。';
      };
      const play=button('试听',()=>listen(index,play));play.dataset.listen='';
      play.disabled=!current;
      play.setAttribute('aria-label','试听第 '+(index+1)+' 段');
      row.append(label,pick,play);rows.append(row);
    }
    lockControls();
  }
  function lockControls() {
    if(!host)return;
    for(const b of [ai,apply,auto,manual,retry,...rows.querySelectorAll('select')])b.disabled=locked()||pending;
  }
  function setMode() {
    const smart=mode==='smart';
    single.hidden=smart;
    score.hidden=!smart;
    auto.setAttribute('aria-pressed',String(smart));
    manual.setAttribute('aria-pressed',String(!smart));
    if(smart)$('talkMusicPlayer').pause();else stop();
    lockControls();
  }
  function tip(text) {$('talkLookInfo').textContent=text;}
  function planHint() {
    if(plan.segments.length===1 && plan.duration<19)
      return '全片 '+stamp(plan.duration)+'，使用一首音乐。满 19 秒后会根据场景尝试分段。';
    return (plan.basis?plan.basis+' · ':'')+plan.segments.length+' 段，可单独试听和换歌。';
  }
  function chooseMode(next) {
    if(pending||locked())return;
    const status=$('talkMusicStatus');
    if(next==='smart'){
      if(mode!=='smart'||!plan)return arrange();
      // Reviewing a mode must not re-score the user's picks or invalidate a completed video.
      if(rows.firstElementChild)info.textContent='智能配乐已开启。'+planHint();
      const target=rows.firstElementChild||info;
      target.scrollIntoView({block:'nearest',inline:'nearest'});
      if(!matchMedia('(prefers-reduced-motion: reduce)').matches)
        target.animate?.([{backgroundColor:'#d2efde'},{}],850);
    }else if(mode==='single'){
      $('talkMusicPreset').focus();
    }else{
      mode='single';setMode();changed();status.textContent='';
    }
  }
  function lookChoice(s) {
    return aiChoice?.context===JSON.stringify(details(s))?aiChoice.preset:match(s);
  }
  function suggest(s) {
    const pick=lookChoice(s), look=looks[pick];
    $('talkLookName').textContent=look[0];
    $('talkLookDesc').textContent=look[3];
    if(aiChoice&&aiChoice.context!==JSON.stringify(details(s))){aiChoice=null;tip('');}
  }
  function useLook(pick) {
    const [,template,cover]=looks[pick];
    const card=$('templateCards').querySelector('[data-template="'+template+'"]');
    if(!card||![...$('coverTemplate').options].some(x=>x.value===cover))throw Error('包装样式正在载入，稍后再点一次。');
    card.click();
    $('coverTemplate').value=cover;
    $('coverTemplate').dispatchEvent(new Event('change',{bubbles:true}));
  }
  function validRequest(id,s) {
    return id===epoch&&s===read()&&!locked();
  }
  async function recommendAI(){
    if(pending||locked())return;
    const s=read(),context=JSON.stringify(details(s)),id=++epoch;
    pending=true;lockControls();tip('AI 正在根据行业和台词选择风格…');
    try{
      const {look}=await action({action:'talk_look',...details(s)});
      if(!validRequest(id,s)||context!==JSON.stringify(details(read())))throw Error('内容已改变，请重新推荐。');
      if(!Object.hasOwn(looks,look.preset))throw Error('未得到可用推荐。');
      aiChoice={context,preset:look.preset};suggest(s);
      tip('AI 推荐 · '+look.reason+' 点「一键应用」采用。');
    }catch(e){if(id===epoch)tip(e.message);}
    finally{if(id===epoch){pending=false;lockControls();}}
  }
  async function arrange(withLook=false, force=false) {
    if(pending||locked())return;
    const s=read(), signature=key(s), id=++epoch;
    const preset=lookChoice(s), context=JSON.stringify(details(s));
    const message=withLook?tip:t=>{$('talkMusicStatus').textContent=t;};
    if(!source(s)){
      message('先选择要包装的原片，再应用配乐。');
      return;
    }
    pending=true; lockControls();stop();
    message('正在按原片时长和台词选曲…');
    try{
      let next=plan;
      if(force||!next||next.key!==signature) {
        const useCues=s.caption_source_hash&&s.caption_source===source(s)&&s.cues?.length;
        const [catalog,data]=await Promise.all([window.FangxinMusicPicker.catalog(),
          action({action:'talk_music',source:source(s),speech:s.speech||'',industry:s.industry||'',
                  ...(useCues?{cues:s.cues,caption_source_hash:s.caption_source_hash}:{})})]);
        next={...data.plan,key:signature};
        if(!valid(next))throw Error('配乐方案暂不可用。请稍后再试。');
        tracks=catalog;
      } else if(!tracks.length)tracks=await window.FangxinMusicPicker.catalog();
      if(!validRequest(id,s)||key(read())!==signature||(withLook&&context!==JSON.stringify(details(read()))))
        throw Error('素材、台词或任务状态已改变，已保留原设置。');
      if(withLook)useLook(preset);
      mode='smart';plan=next;
      setMode();drawRows();changed();
      info.textContent=planHint();
      $('talkMusicStatus').textContent='';
      if(withLook)tip('已应用风格、封面版式和分段配乐。标题文字、字幕开关及原片画幅保持不变。');
    }catch(e){if(id===epoch)message(e.message);}
    finally{if(id===epoch){pending=false;lockControls();}}
  }
  function init(callbacks) {
    read=callbacks.read;changed=callbacks.change;
    host=$('talkScore');
    if(!host)return;
    host.innerHTML='<div class="ts-look"><span>推荐包装</span><strong id="talkLookName"></strong><small id="talkLookDesc"></small></div>'+
      '<div class="ts-actions"><button type="button" id="talkApplyLook">一键应用</button><button type="button" id="talkAILook">AI 选风格</button></div>'+
      '<small>一键应用会选好字体、配色、封面版式和配乐。仅「AI 选风格」会使用本机 Codex 额度。</small>'+
      '<small id="talkLookInfo" role="status"></small>';
    ai=$('talkAILook');ai.onclick=recommendAI;
    apply=$('talkApplyLook');apply.onclick=()=>arrange(true);
    const music=document.createElement('section');
    music.id='talkScoreMusic';
    music.innerHTML='<div class="ts-toggle" role="group" aria-label="配乐方式"><button id="talkSmartMode" aria-controls="talkMusicSegments" type="button">智能分段配乐</button><button id="talkSingleMode" aria-controls="talkScoreSingle" type="button">单曲 / 无配乐</button></div>'+
      '<small id="talkMusicStatus" role="status"></small><div id="talkMusicSegments" hidden><div class="ts-line"><small id="talkMixHint" role="status"></small><button type="button" id="talkMixRefresh">重新选配</button></div>'+
      '<ol></ol><audio preload="none" hidden></audio></div>';
    single=document.createElement('div');single.id='talkScoreSingle';
    const original=$('talkMusicPreset').closest('label');
    original.before(music,single);
    single.append(original,$('talkMusicPlayer'),$('talkMusicInfo'),$('musicUpload').closest('details'));
    score=$('talkMusicSegments');info=$('talkMixHint');rows=score.querySelector('ol');player=score.querySelector('audio');
    auto=$('talkSmartMode');manual=$('talkSingleMode');retry=$('talkMixRefresh');
    auto.onclick=()=>chooseMode('smart');
    manual.onclick=()=>chooseMode('single');
    retry.onclick=()=>arrange(false,true);
    player.addEventListener('timeupdate',()=>{if(playing>=0&&player.currentTime>=stopAt)stop();});
    player.addEventListener('pause',()=>{if(player.paused&&playing>=0&&!player.onloadedmetadata)stop();});
    player.addEventListener('ended',stop);
    $('music_volume').addEventListener('input',()=>{player.volume=Number($('music_volume').value);});
    new MutationObserver(lockControls).observe($('renderVideo'),{attributes:true,attributeFilter:['disabled']});
    setMode();
  }
  function restore(s) {
    if(!host)return;
    stop();
    epoch++;pending=false;aiChoice=null;plan=null;
    mode=s.talk_music_mode==='smart'?'smart':'single';
    try { const saved=JSON.parse(s.talk_music_plan||'null');if(valid(saved))plan=saved; }catch{}
    setMode(); tip('');$('talkMusicStatus').textContent='';
    rows.replaceChildren();
    if(mode==='smart'){
      info.textContent=plan?planHint():'请重新选配音乐，或切换为单曲。';
      const opening=s;
      window.FangxinMusicPicker.catalog().then(data=>{
        if(opening===read()&&mode==='smart'){tracks=data;drawRows();}
      }).catch(()=>{if(opening===read())info.textContent='曲库暂不可用，请重新选配。';});
    }
  }
  function show(active) {
    if(!host)return;
    if(!active){if(visible)stop();visible=false;return;}
    visible=true;
    const s=read();
    suggest(s);
    if(mode==='smart'&&plan&&plan.key!==key(s)){
      stop();plan=null;rows.replaceChildren();info.textContent='原片或台词已变化，请重新选配。';
    }
    lockControls();
  }
  function state() {
    return host?{talk_music_mode:mode,talk_music_plan:plan?JSON.stringify(plan):''}:{};
  }
  function payload(s) {
    if(mode!=='smart'||!source(s))return {};
    if(!plan||plan.key!==key(s))throw Error('请重新选配当前口播的音乐，或切换为单曲 / 无配乐。');
    const segments=plan.segments.map(({start,end,role,track_id,offset})=>({start,end,role,track_id,offset}));
    return {music:'',music_preset:'',talk_music_plan:{version:1,duration:plan.duration,segments}};
  }
  window.TalkScore={init,restore,show,state,payload};
})();
