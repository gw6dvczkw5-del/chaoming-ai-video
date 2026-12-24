(() => {
  'use strict';
  const $=id=>document.getElementById(id),core=window.FangxinCreator;
  const dialog=document.createElement('dialog');dialog.id='avatarLibrary';dialog.className='app-dialog avatar-library';
  dialog.innerHTML=`<div class="dialog-top"><div><span class="overline">一次准备，反复创作</span><h2>我的音色</h2></div><button type="button" id="closeAvatarLibrary" class="icon-button" aria-label="关闭音色库">×</button></div>
  <p class="dialog-lead">试听已保存的声音，或上传、录制新的声音样本。</p>
  <p id="libraryStatus" role="status" aria-live="polite"></p>
  <section id="libraryVoiceSection"><h3>已创建的本人音色</h3><div id="libraryVoices" class="library-grid"></div><div class="library-guide"><b>让新台词用自己的声音说出来</b><p>在安静处自然说话，手机距嘴约一拳，不配音乐、不压低嗓子。录30～60秒，语速和平时一致。样本保存后还需创建本人音色，试听确认像自己后再使用。</p><blockquote>早上好，今天状态不错，想和你聊聊我们的日常。你喜欢清淡一点，还是浓郁一点？别着急，我慢慢给你介绍。上午十点，我们准备好店里的东西；下午有空，也欢迎你过来看看。有什么不清楚的，直接问我就行。希望每一次见面，都能让你觉得轻松、舒服。</blockquote></div>
  <div class="library-editor"><label>声音名称<input id="sampleName" maxlength="60" placeholder="例如：店主本人"></label><button type="button" id="recordLibraryVoice">开始录音</button><p id="libraryRecordingInfo" class="hint">录音仅在点击后开始；再点一次结束。</p><label>或上传已有声音样本<input id="librarySampleFile" type="file" accept="audio/*,.webm,.mp4"></label><audio id="libraryRecordedPreview" controls hidden></audio><label class="check"><input id="sampleLibraryConsent" type="checkbox">这是本人或已获授权的声音，可保存为声音参考</label><button id="storeVoiceSample" type="button" class="primary">保存声音样本</button></div>
  <h3>声音参考样本</h3><p class="hint">这里只保存录音；显示“样本已保存”不代表已完成克隆。</p><div id="librarySamples" class="library-grid"></div></section>
  <label class="check library-removed"><input id="libraryShowRemoved" type="checkbox">显示已移除的素材，可恢复</label>`;
  document.body.append(dialog);
  let items={samples:[],voices:[]},working=false,recorder=null,stream=null,recorded=null,recordedUrl='',recordStart=0,clockId=null,epoch=0;
  const message=t=>{$('libraryStatus').textContent=t;};
  const endpoint='/api/creator/library';
  let personalVoices=[], catalogRequest=null, catalogRead=false, catalogError='';
  async function readPersonalVoices(force=false){
    if(catalogRequest)return catalogRequest;
    if(catalogRead&&!force)return;
    catalogRead=true;
    catalogRequest=window.FangxinPromoBailian.catalog().then(rows=>{
      personalVoices=rows.filter(item=>!item.isPreset&&!item.original_voice_id);
      $('talkSavedVoiceOptions').replaceChildren(...personalVoices.map(item=>new Option(item.name,'profile:'+item.id)));
      catalogError='';
    }).catch(()=>{
      catalogError='暂时无法读取已保存的本人音色。';
    }).finally(()=>{
      catalogRequest=null;
      syncVoicePicker(core.state());
      if(dialog.open)draw();
    });
    return catalogRequest;
  }
  async function api(path,p){const r=await fetch(path,p===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});const j=await r.json();if(!r.ok||!j.ok)throw Error(j.message||'素材操作未完成，请稍后重试。');return j;}
  async function action(p){return api(endpoint+'/action',p);}
  async function safe(fn){if(working)return;working=true;setBusy();try{await fn();}catch(e){message(e.message);}finally{working=false;setBusy();}}
  function setBusy(){dialog.querySelectorAll('button').forEach(b=>{b.disabled=working;});$('recordLibraryVoice').textContent=recorder?.state==='recording'?'结束录音':'开始录音';}
  async function load(){const mine=epoch;const data=await api(endpoint+'?include_removed=1');if(mine!==epoch)return;items=data;draw();}
  function removed(item){return !!(item.removed||item.deleted_at||item.status==='removed');}
  function node(tag,text){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;}
  function button(label,fn){const b=node('button',label);b.type='button';b.onclick=()=>safe(fn);return b;}
  function mediaUrl(item){return item.url||item.source||item.preview_url||'';}
  function cards(id,rows,kind){const box=$(id);box.replaceChildren();const list=(rows||[]).filter(x=>$('libraryShowRemoved').checked||!removed(x));if(!list.length){box.append(node('p',kind==='sample'?'还没有保存的声音样本。':'还没有创建成功的本人音色。'));return;}
    for(const item of list){const card=node('article');card.className='library-card';card.append(node('h4',item.name||'未命名素材'));
      const url=mediaUrl(item);if(url&&!removed(item)&&kind!=='voice'){const player=node('audio');player.controls=true;player.preload='metadata';player.playsInline=true;player.src=url;card.append(player);}
      card.append(node('p',removed(item)?'已移除 · 原作品保留':kind==='voice'?(item.activation_message||'已创建音色 · 仍需试听确认效果'):kind==='sample'?'样本已保存 · 尚不等于已克隆':`${Number(item.duration||0).toFixed(1)}秒 · 可重复用于新作品`));
      const actions=node('div');actions.className='actions';
      if(!removed(item)){
        actions.append(button(kind==='voice'?'用这个音色':'用于创建本人音色',async()=>{
          window.FangxinShowVoice();
          const used=await action({action:'use',id:item.id});const chosen={...item,...used.item,url:used.url||used.source||mediaUrl(used.item||item)};
          if(kind==='voice'){await core.useVoiceProfile(chosen);dialog.close();openVoiceDetails();}
          else{core.useVoiceSample(chosen);dialog.close();openVoiceDetails(true);}
        }));
        actions.append(button('移出素材库',async()=>{await action({action:'remove',id:item.id});message('已移出素材库，原文件和旧作品保留，可勾选下方选项恢复。');await load();}));
      }else actions.append(button('恢复素材',async()=>{await action({action:'restore',id:item.id});await load();message('已恢复。');}));
      card.append(actions);box.append(card);
    }
  }
  function draw(){
    cards('librarySamples',items.samples,'sample');
    cards('libraryVoices',items.voices,'voice');
    const box=$('libraryVoices');
    if(personalVoices.length && !(items.voices||[]).some(item=>$('libraryShowRemoved').checked||!removed(item)))box.replaceChildren();
    const cloudCards=personalVoices.map(item=>{
      const card=node('article');card.className='library-card';
      card.append(node('h4',item.name));
      if(item.media_url){
        const player=node('audio');player.controls=true;player.preload='none';player.src=item.media_url;player.setAttribute('aria-label',item.name+'的样音');card.append(player);
      }
      card.append(button('用这个音色',async()=>{
        window.FangxinShowVoice();await core.useVoiceProfile(item);
        dialog.close();openVoiceDetails();
      }));
      return card;
    });
    if(catalogError)cloudCards.push(button('重新读取我的音色',()=>readPersonalVoices(true)));
    box.prepend(...cloudCards);
  }
  function openVoiceDetails(clone=false){const d=$('tts_provider').closest('details');if(d)d.open=true;if(clone){const c=$('cloneVoice').closest('details');if(c)c.open=true;}(clone?$('voiceLibraryHint'):$('voicePreset')).scrollIntoView({block:'center'});}
  async function open(){
    if(core.isBusy())throw Error('请等当前任务完成后再打开音色库。');
    epoch++;message('');if(!dialog.open)dialog.showModal();
    await Promise.all([load(),readPersonalVoices(true)]);
  }
  $('openVoiceLibrary').onclick=$('pickSavedVoice').onclick=()=>safe(open);
  $('closeAvatarLibrary').onclick=()=>dialog.close();
  $('libraryShowRemoved').onchange=draw;
  async function upload(file){if(!file)throw Error('请先选择文件。');const fd=new FormData();fd.set('file',file);const r=await fetch('/api/creator/upload',{method:'POST',body:fd});const j=await r.json();if(!r.ok||!j.ok)throw Error(j.message||'上传失败');return j.url;}
  $('librarySampleFile').onchange=()=>{recorded=null;if(recordedUrl){URL.revokeObjectURL(recordedUrl);recordedUrl='';}$('libraryRecordedPreview').hidden=true;};
  function stopTracks(){stream?.getTracks().forEach(t=>t.stop());stream=null;clearInterval(clockId);clockId=null;}
  $('recordLibraryVoice').onclick=async()=>{
    if(recorder?.state==='recording'){recorder.stop();return;}
    if(working)return;
    try{
      if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('此浏览器不能录音，请上传录好的音频。');
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      const mime=['audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus'].find(x=>MediaRecorder.isTypeSupported(x));
      recorder=new MediaRecorder(stream,mime?{mimeType:mime}:{});const chunks=[];const captureEpoch=epoch;recordStart=Date.now();
      recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
      recorder.onerror=()=>{stopTracks();message('录音中断，请重新录制或上传音频。');setBusy();};
      recorder.onstop=()=>{stopTracks();setBusy();if(captureEpoch!==epoch||!dialog.open)return;const seconds=(Date.now()-recordStart)/1000;if(seconds<10){message('录音不足10秒，请再录长一点。');return;}const ext=recorder.mimeType.includes('ogg')?'ogg':recorder.mimeType.includes('mp4')?'m4a':'webm';recorded=new File(chunks,'本人音色参考.'+ext,{type:recorder.mimeType});if(recordedUrl)URL.revokeObjectURL(recordedUrl);recordedUrl=URL.createObjectURL(recorded);$('libraryRecordedPreview').src=recordedUrl;$('libraryRecordedPreview').hidden=false;$('librarySampleFile').value='';$('libraryRecordingInfo').textContent=`已录${seconds.toFixed(1)}秒，先听一遍，再保存声音样本。`;};
      recorder.start();clockId=setInterval(()=>{const seconds=Math.floor((Date.now()-recordStart)/1000);$('libraryRecordingInfo').textContent=`录音中 ${seconds}秒 · 再点按钮结束`;if(seconds>=300&&recorder.state==='recording')recorder.stop();},1000);setBusy();
    }catch(e){stopTracks();message(e.name==='NotAllowedError'?'没有取得麦克风权限，可重新允许或上传录音。':e.message);}
  };
  $('storeVoiceSample').onclick=()=>safe(async()=>{if(recorder?.state==='recording')throw Error('先结束录音再保存。');const name=$('sampleName').value.trim();if(!name)throw Error('给声音样本取个名字。');if(!$('sampleLibraryConsent').checked)throw Error('请确认声音样本的使用权。');const file=recorded||$('librarySampleFile').files[0];if(!file)throw Error('先录音或选择已有音频。');message('正在保存声音参考…');const source=await upload(file);await action({action:'save_sample',source,name,consent:true});await load();message('声音样本已保存。选择“用于创建本人音色”，服务创建成功后再试听新台词。');});
  $('voicePreset').onchange=async()=>{
    const value=$('voicePreset').value;
    try{
      if(!value)return;
      if(value.startsWith('profile:')){
        const item=personalVoices.find(v=>'profile:'+v.id===value);
        if(!item)throw Error('请重新读取已保存的本人音色。');
        await core.useVoiceProfile(item);
      }else core.selectPreset(value);
    }catch(e){syncVoicePicker(core.state());window.dispatchEvent(new CustomEvent('creator:error',{detail:e.message}));}
  };
  $('retryTalkVoices').onclick=()=>readPersonalVoices(true);
  function syncVoicePicker(s){
    const cloud=s.tts_provider==='cosyvoice';
    const selected=cloud?personalVoices.find(v=>v.id===s.voice_profile_id):null;
    const selector=$('voicePreset'), player=$('talkProfilePreview');
    selector.value=selected?'profile:'+selected.id:s.tts_provider==='natural'?s.voice_id:'';
    $('retryTalkVoices').hidden=!catalogError;
    $('speed').disabled=core.isBusy()||s.tts_provider==='natural';
    $('voice_id').closest('label').hidden=cloud||s.tts_provider==='natural'||!!s.voice_profile_id;
    $('minimaxKey').closest('label').hidden=s.tts_provider!=='minimax';
    $('legacyVoiceHelp').hidden=cloud;
    const url=selected?.media_url||'';
    if((player.getAttribute('src')||'')!==url){
      player.pause();if(url)player.src=url;else player.removeAttribute('src');player.load();
    }
    if(s.step!==2)player.pause();
    $('talkProfileAudition').hidden=!url;
    const hint=$('selectedVoiceInfo');
    if(catalogError)hint.textContent=catalogError;
    else if(selected)hint.textContent=s.audio?'已选音色「'+selected.name+'」。':'已选「'+selected.name+'」。点「生成本次旁白」，用这个声音读你写的台词。';
    else if(cloud&&catalogRead&&!catalogRequest)hint.textContent=s.voice_profile_id?'当前作品的音色暂不可用，请重新选择。':'请在「选一个声音」中选择本人音色。';
    else if(!s.voice_profile_id)hint.textContent=personalVoices.length?'已保存的本人音色：'+personalVoices.map(v=>v.name).join('、')+'。':'';
  }
  $('saveClonedVoice').onclick=async()=>{try{const state=core.state();if(!state.clone_job_id)throw Error('先创建本人音色，成功后才能存入音色库。');let sampleId=state.voice_sample_id;if(!sampleId)throw Error('请先把参考录音存入声音库，再用该样本创建音色。');const result=await action({action:'register_voice',job_id:state.clone_job_id,sample_id:sampleId,name:($('sampleName').value.trim()||$('projectName').value||'本人')+' · 音色'});await core.useVoiceProfile(result.item||result.voice);await core.save(false);$('voiceLibraryHint').textContent='本人音色已保存，以后可从“我的音色”选择。请先试听新台词确认效果。';}catch(e){window.dispatchEvent(new CustomEvent('creator:error',{detail:e.message}));}};
  dialog.addEventListener('close',()=>{epoch++;if(recorder?.state==='recording')recorder.stop();stopTracks();dialog.querySelectorAll('audio,video').forEach(p=>p.pause());});
  window.addEventListener('beforeunload',()=>{stopTracks();if(recordedUrl)URL.revokeObjectURL(recordedUrl);});
  window.addEventListener('creator:refresh',()=>{
    const s=core.state();
    if(s.step===2)readPersonalVoices();
    syncVoicePicker(s);
  });
})();
