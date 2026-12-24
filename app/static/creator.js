(() => {
  const $=id=>document.getElementById(id), formIds='speech title subtitle tags goal audience seconds auto_seconds industry merchant facts voice_id tts_provider speed talk_voice_style ratio template music_volume sfx captions_enabled talk_caption_layout'.split(' ');
  const defaults=Object.fromEntries(formIds.map(id=>[id,$(id).type==='checkbox'?$(id).defaultChecked:$(id).tagName==='SELECT'?([...$(id).options].find(o=>o.defaultSelected)||$(id).options[0]).value:$(id).defaultValue]));
  let S={step:0,route:'photo',cues:[]}, baseState={}, projectId='',revision=0, dirty=false,busy=false,options={},sample='',music='',activeCue=0,pollTimer,photoAssets={};
  let projectEpoch=0,videoUploadEpoch=0,videoUploading=false,removedVideo=null;
  let startingAction='', audioUploading=false, previewChoice='';
  const status=t=>{$('operationStatus').textContent=t;window.dispatchEvent(new CustomEvent('creator:status',{detail:t}));}, note=t=>{$('saveStatus').textContent=t;};
  async function api(path,p){const r=await fetch(path,p===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});const j=await r.json();if(!r.ok||!j.ok)throw Error(j.message||j.error||'请求失败');return j;}
  function snapshot(){formIds.forEach(id=>{S[id]=$(id).type==='checkbox'?$(id).checked:$(id).value;});if($('coverTemplate').options.length)S.cover_template=$('coverTemplate').value;S.frame_at=$('frameAt').value;Object.assign(S,window.TalkScore?.state());return structuredClone(S);}
  function invalidate(kind){
    if(kind==='speech')syncPhotoSpeech();
    if(kind==='edit'||kind==='caption-visibility')previewChoice='';
    if((kind==='edit'||kind==='caption-visibility')&&window.LiveEditor&&!S.job_id)S.talk_overlay??={};
    if(['speech','audio','video'].includes(kind)&&S.route==='photo')S.photo_generated_ready=false;
    if(['speech','audio','video'].includes(kind))clearTitleSuggestions();if(['speech','audio'].includes(kind)){S.audio_reviewed_binding='';if($('voiceReviewed'))$('voiceReviewed').checked=false;}
    if(kind==='speech'){if(S.audio_text_hash){S.audio='';S.audio_text_hash='';}if(S.route!=='keep')S.effective_video='';}
    if(['audio','video'].includes(kind)){S.effective_video='';S.remote_id='';S.remote_binding='';S.remote_provider='';S.remote_job_id='';S.lip_uncertain_binding='';}
    if(['speech','audio','video'].includes(kind)){S.cues=[];S.caption_source_hash='';S.caption_source='';S.caption_basis='';$('cueReviewed').checked=false;renderCues();}
    S.rendered='';S.cover='';S.preview_video='';
    if(kind!=='caption-visibility')S.srt_url='';
    dirty=true;refresh();
  }
  const talkMusic = window.FangxinMusicPicker.create({
    select:$('talkMusicPreset'), player:$('talkMusicPlayer'), message:$('talkMusicInfo'), volume:$('music_volume'),
    change(id) {
      music='';S.music='';S.music_preset=id;
      $('musicUpload').value='';
      invalidate('edit');
    }
  });
  window.TalkScore?.init({read:()=>S,change:()=>invalidate('edit')});
  function musicLevel() {$('talkMusicLevel').textContent=Math.round(Number($('music_volume').value)*100)+'%';}
  function changed(id){
    const oldProvider=S.tts_provider;
    if(id==='music_volume')musicLevel();
    if(id==='talk_caption_layout'&&S.talk_overlay){
      for(const k of Object.keys(S.talk_overlay))if(k.startsWith('caption_'))delete S.talk_overlay[k];
    }
    if(id==='seconds')$('auto_seconds').checked=false;
    if(['speech','seconds','auto_seconds'].includes(id))count();
    snapshot();
    if(['merchant','facts','goal','audience'].includes(id))clearTitleSuggestions();
    if(id==='speech')invalidate('speech');
    else if(['seconds','auto_seconds'].includes(id)&&syncPhotoSpeech())invalidate('video');
    else if(['voice_id','tts_provider','speed'].includes(id)){
      if(id!=='speed')S.voice_profile_id='';
      if(id==='tts_provider'&&(oldProvider==='cosyvoice'||S.tts_provider==='cosyvoice')){
        S.voice_id='';$('voice_id').value='';
      }
      S.audio='';S.audio_text_hash='';invalidate('audio');
    }else if(id==='talk_voice_style'){
      dirty=true;
      refresh();
    }else if(id==='captions_enabled')invalidate('caption-visibility');
    else if(['title','subtitle','template','ratio','music_volume','sfx','talk_caption_layout'].includes(id))invalidate('edit');
    else dirty=true;
    note('有未保存的修改');
  }
  formIds.forEach(id=>$(id).addEventListener('input',()=>changed(id)));
  $('projectName').oninput=()=>{dirty=true;};
  function count(){
    const characters=[...$('speech').value.replace(/\s/g,'')].length;
    const performance=$('photoFrame').contentDocument?.getElementById('performance')?.value||baseState.values?.performance||'lively';
    const photoInput=$('photoFrame').contentDocument?.getElementById('photo');
    const shotCount=(photoInput?.files.length||photoInput?.dataset.edited)?photoInput.files.length:(photoAssets.photo?.length||0);
    const estimate=S.route==='photo'?(characters ? Math.max(4*Math.max(1,shotCount),window.H3DurationPlan.estimateSeconds(characters,performance)) : 0):Math.ceil(characters/4);
    const target=$('seconds');
    target.max=S.route==='photo'?'60':'180';
    const max=Number(target.max);
    if($('auto_seconds').checked){
      target.value=estimate?Math.min(max,Math.max(Number(target.min),estimate)):target.defaultValue;
    }
    $('scriptCount').textContent=characters
      ? `${characters} 字，按${S.route==='photo'&&performance==='lively'?'明快':'交流'}语速约 ${estimate} 秒。实际时长以录音或生成的声音为准。`
      : '输入或粘贴台词后即可估算时长。';
    const hint=$('scriptDurationHint'), notes=[];
    if(estimate>max)notes.push(`目标秒数最多可设 ${max} 秒。`);
    if(S.route==='photo'&&Number(target.value)>15){
      const seconds=Number(target.value);
      notes.push(seconds<=30 ? '下一步可选 1080P，用单张照片一镜讲完，或选 2K，用多张照片分镜。' : `拍 ${seconds} 秒可选 2K 分镜，至少准备 ${Math.ceil(seconds/15)} 张同一人的照片。`);
    }
    hint.textContent=notes.join(' ');
    hint.hidden=!hint.textContent;
  }
  function show(step){if(Number(step)!==4)$('talkMusicPlayer').pause();if(S.step!==Number(step))$('mainPreview').pause();S.step=Math.max(0,Math.min(6,Number(step)||0));previewChoice='';document.querySelectorAll('[data-panel]').forEach(x=>x.hidden=Number(x.dataset.panel)!==S.step);document.querySelectorAll('[data-step]').forEach(x=>{x.classList.toggle('active',Number(x.dataset.step)===S.step);x.setAttribute('aria-current',Number(x.dataset.step)===S.step?'step':'false');});$('previous').disabled=S.step===0;$('next').hidden=S.step===6;$('stepCount').textContent=`第 ${S.step+1} / 7 步`;refresh();}
  document.querySelectorAll('[data-step]').forEach(x=>x.onclick=()=>show(x.dataset.step));$('previous').onclick=()=>show(S.step-1);$('next').onclick=()=>show(S.step+1);
  const pendingPhoto=()=>S.route==='photo'&&S.photo_generated_ready&&S.photo_generated&&S.photo_generated!==S.effective_video;
  const originalVideo=()=>(pendingPhoto()&&previewChoice!=='prior'&&S.step===3?S.photo_generated:'')||S.effective_video||(S.route==='photo'&&S.photo_generated)||S.video||'';
  function downloadLink(id, url){
    const link=$(id);
    link.hidden=!url;
    if(url)link.href=url;else link.removeAttribute('href');
  }
  $('showOriginalResult').onclick=()=>{previewChoice='original';refresh();};
  $('showPackagedResult').onclick=()=>{previewChoice='packaged';refresh();};
  let cuePlayback;
  function setVideoPreview(player, source) {
    const url = window.WorkbenchMediaPlayback.previewUrl(source || '');
    if ((player.getAttribute('src') || '') === url) return;
    if (player === $('mainPreview')) cuePlayback?.abort();
    if (url) player.src = url;
    else {
      player.pause();
      player.removeAttribute('src');
      player.load();
    }
  }
  function clearTitleSuggestions(){const had=!!S.title_suggestions;for(const key of ['title_suggestions','title_binding','title_basis','title_transcript','title_source_hash','title_observations'])S[key]='';if($('titleRecommendationBasis'))$('titleRecommendationBasis').textContent='';if(had)$('titleRecommendationStatus').textContent='推荐依据已改变，请重新推荐标题；已填写的标题保留。';renderTitleSuggestions();}
  function titleMode(value){try{return JSON.parse(value||'{}').mode==='visual'?'visual':'speech';}catch{return 'speech';}}
  function titlesCurrent(){return !!S.title_binding&&bindingsMatch(S.title_binding,binding(taskPayload('titles')));}
  function renderTitleSuggestions(){
    const box=$('titleSuggestions');if(!box)return;box.replaceChildren();let rows=[];
    const resultMode=titleMode(S.title_binding);$('titleResultMode').textContent=S.title_suggestions?(resultMode==='visual'?'推荐依据：视频画面':'推荐依据：口播内容'):'';
    $('titleTranscriptPanel').hidden=resultMode!=='speech'||!S.title_transcript;$('titleTranscript').textContent=S.title_transcript||'';
    let visual={};try{visual=JSON.parse(S.title_observations||'{}');}catch{}
    $('titleVisualPanel').hidden=resultMode!=='visual'||!S.title_suggestions;
    $('titleVisualSummary').textContent=typeof visual.summary==='string'?visual.summary:'';
    $('titleVisualObservations').replaceChildren();for(const item of Array.isArray(visual.frames)?visual.frames:[]){if(!item||!Number.isFinite(item.time)||typeof item.description!=='string')continue;const line=document.createElement('li');line.textContent=item.time.toFixed(1)+'秒：'+item.description;$('titleVisualObservations').append(line);}
    try{rows=JSON.parse(S.title_suggestions||'[]');}catch{}
    if(!Array.isArray(rows)||!rows.length){box.hidden=true;return;}
    box.hidden=false;const current=titlesCurrent();
    for(const [index,row] of rows.slice(0,3).entries()){
      if(!row||typeof row.title!=='string')continue;
      const card=document.createElement('article');card.className='title-suggestion';
      const title=document.createElement('h3');title.textContent=row.title;
      const subtitle=document.createElement('p');subtitle.textContent=row.subtitle||'';
      const tags=document.createElement('small');tags.textContent=Array.isArray(row.tags)?row.tags.map(t=>'#'+String(t).replace(/^#+/,'')).join(' '):'';
      const adopt=document.createElement('button');adopt.type='button';adopt.textContent='采用这一组';adopt.disabled=busy||!current;
      adopt.onclick=()=>{
        if(busy||!titlesCurrent())return;
        let latest;try{latest=JSON.parse(S.title_suggestions)[index];}catch{return;}
        if(!latest)return;
        const tags=Array.isArray(latest.tags)?latest.tags.join('、'):'';
        const sameTitle=$('title').value===latest.title&&$('subtitle').value===(latest.subtitle||'');
        if(sameTitle&&$('tags').value===tags){
          $('titleRecommendationStatus').textContent='当前已使用这组标题和标签。';
          return;
        }
        $('title').value=latest.title;$('subtitle').value=latest.subtitle||'';$('tags').value=tags;
        snapshot();
        if(sameTitle){
          dirty=true;note('标签已更新，请保存作品。');
          $('titleRecommendationStatus').textContent='已更新标签，画面和封面保持不变。';
          return;
        }
        invalidate('edit');note('已采用推荐标题，请保存作品。');
        $('titleRecommendationStatus').textContent='已带入标题、副标题和标签，可以继续修改。';
        status('已采用这组标题，原有成片和封面需按新标题重新制作。');
      };
      card.append(title,subtitle,tags,adopt);box.append(card);
    }
    $('titleRecommendationBasis').textContent=current?(S.title_basis||'请核对推荐依据、店名和事实。'):'推荐来源、内容或素材已经变化，请重新推荐。';
  }
  function stopVideoPlayers(){for(const id of ['rawPreview','mainPreview'])setVideoPreview($(id),'');}
  function resetVideoRequests(){projectEpoch++;videoUploadEpoch++;videoUploading=false;removedVideo=null;setBusy();}
  function refreshCaptionOption(){
    const count=S.cues.length;
    $('captionEditing').hidden=!S.captions_enabled;
    $('tkCaptionTools').hidden=!S.captions_enabled;
    $('tkMatchScript').hidden=!(count&&S.speech?.trim());
    if(proposal&&proposal.key!==correctionKey())hideCorrections();
    $('renderVideo').textContent=S.captions_enabled?'生成带字幕的包装成片':'生成包装成片';
    $('captionInfo').textContent=S.captions_enabled
      ? count?`${count}句 · ${S.caption_source_hash?'已校对':'待校对'}${S.caption_basis?' · '+(S.caption_source_hash?S.caption_basis.replace(/[；，。·\s]*请试听校对.*$/,''):S.caption_basis):''}`:'请先识别人声、导入字幕或手动添加。'
      : count?`已关闭。本次导出不加字幕，已编辑的 ${count} 句仍保留。`:'已关闭。本次导出不加人声字幕。';
  }
  function refresh(){
    const original=originalVideo(),packaged=S.rendered||S.preview_video||'';
    const live=window.LiveEditor?.supports(S)&&!previewChoice;
    $('projectPreview').toggleAttribute('data-live',Boolean(live));
    const showOriginal=live||previewChoice==='original'||previewChoice==='prior'||(!previewChoice&&S.step===3);
    const url=(showOriginal&&original)||packaged||original;
    $('mainPreview').hidden=!url;$('projectPreview').hidden=!url;
    setVideoPreview($('mainPreview'),url);
    const previousOriginal=original&&original===S.photo_generated&&!S.photo_generated_ready&&original!==S.effective_video;
    $('previewLabel').textContent=!url?'等待素材':url===original?(previousOriginal?'上次生成原片':'原片'):S.rendered?'包装成片':'3秒包装预览';
    if(pendingPhoto()&&S.step===3)$('previewLabel').textContent=original===S.photo_generated?'新版 · 待采用':'之前已采用';
    $('resultPreviewChoices').hidden=Boolean(pendingPhoto())||!(original&&packaged&&original!==packaged);
    $('showOriginalResult').setAttribute('aria-pressed',String(!!original&&url===original));
    $('showPackagedResult').setAttribute('aria-pressed',String(!!packaged&&url===packaged&&url!==original));
    $('showPackagedResult').textContent=S.rendered?'看包装成片':'看3秒包装预览';
    $('downloadOriginalResult').textContent=previousOriginal?'下载上次原片':'下载原片';
    downloadLink('downloadOriginalResult',original);
    downloadLink('downloadPackagedResult',S.rendered);
    downloadLink('originalDeliveryDownload',original);
    $('voicePreview').hidden=!S.audio;if(S.audio&&$('voicePreview').getAttribute('src')!==S.audio)$('voicePreview').src=S.audio;else if(!S.audio)$('voicePreview').removeAttribute('src');
    $('rawPreview').hidden=!S.video;setVideoPreview($('rawPreview'),S.video);
    $('videoActions').hidden=!S.video&&!videoUploading;$('undoVideoRemoval').hidden=!removedVideo;
    $('replaceVideo').disabled=busy;$('removeVideo').disabled=busy;$('videoUpload').disabled=busy;
    renderTitleSuggestions();
    $('coverPreview').hidden=!S.cover;if(S.cover)$('coverPreview').src=S.cover;
    $('coverDownload').hidden=!S.cover;if(S.cover)$('coverDownload').href=S.cover;
    $('realVideoFields').hidden=S.route==='photo';$('photoFields').hidden=S.route!=='photo';
    $('finalDownload').hidden=!S.rendered;if(S.rendered)$('finalDownload').href=S.rendered;
    refreshCaptionOption();
    downloadLink('srtDownload',S.captions_enabled&&S.cues.length?S.srt_url:'');
    const captionDelivery=S.captions_enabled?`${S.cues.length}句${S.caption_source_hash?'，已确认来源':'，未确认'}`:'不使用';
    $('deliveryInfo').textContent=`项目：${$('projectName').value||'未命名'}\n台词：${$('speech').value.length}字\n人物视频：${S.effective_video?'已采用':'未采用'}\n字幕：${captionDelivery}\n包装成片：${S.rendered?'已完成':'未制作或上游已修改'}\n封面：${S.cover?'已完成':'未制作或上游已修改'}`;
    updateVoiceQuote();
    syncNarrationControls();
    window.TalkScore?.show(S.step===4);
    window.dispatchEvent(new Event('creator:refresh'));
  }
  async function upload(input){const f=input.files[0];if(!f)return null;if(f.size>345*1024*1024)throw Error('文件超过345MB，请先剪短。');const fd=new FormData();fd.set('file',f);status('正在上传并检查 '+f.name+'…');const r=await fetch('/api/creator/upload',{method:'POST',body:fd});const j=await r.json();if(!r.ok||!j.ok)throw Error(j.message||'上传失败');return j;}
  $('audioUpload').onchange=()=>safe(async()=>{
    if(busy||audioUploading||!$('audioUpload').files[0])return;
    const owner=projectEpoch;
    audioUploading=true;setBusy();
    try {
      const j=await upload($('audioUpload'));
      if(owner!==projectEpoch||!j)return;
      if(!j.has_audio)throw Error('文件没有可用声音');
      invalidate('audio');S.audio=j.url;S.audio_text_hash='';S.talk_audio_style='';
      $('voiceInfo').textContent=`已上传整段旁白 · ${j.duration.toFixed(1)} 秒`;
      refresh();status('旁白已载入，可以试听。');
    } finally {audioUploading=false;setBusy();}
  });
  $('videoUpload').onchange=()=>safe(async()=>{
    if(busy||!$('videoUpload').files[0])return;const ticket=++videoUploadEpoch,owner=projectEpoch;videoUploading=true;removedVideo=null;setBusy();refresh();
    try{const j=await upload($('videoUpload'));if(ticket!==videoUploadEpoch||owner!==projectEpoch)return;if(!j)return;if(!j.has_video)throw Error('请选择有画面的视频');stopVideoPlayers();invalidate('video');S.video=j.url;S.video_has_audio=j.has_audio;$('videoInfo').textContent=`${j.width}×${j.height} · ${j.duration.toFixed(1)}秒 · ${j.has_audio?'含声音':'没有音轨'}`;refresh();status('真实视频已上传，请播放核对；可以重新选择或移除。');}
    catch(error){if(ticket===videoUploadEpoch&&owner===projectEpoch){$('videoUpload').value='';throw error;}}
    finally{if(ticket===videoUploadEpoch&&owner===projectEpoch){videoUploading=false;setBusy();refresh();}}
  });
  $('replaceVideo').onclick=()=>{if(!busy){$('videoUpload').value='';$('videoUpload').click();}};
  $('removeVideo').onclick=()=>{if(busy)return;removedVideo=S.video?{url:S.video,hasAudio:S.video_has_audio,info:$('videoInfo').textContent}:null;videoUploadEpoch++;videoUploading=false;stopVideoPlayers();S.video='';S.video_has_audio=false;$('videoUpload').value='';$('videoInfo').textContent='';invalidate('video');setBusy();note('视频已从当前作品移除，请保存作品；原始文件仍保留。');status('已移除视频，旧字幕、封面和成片不再用于本稿；手写标题和文案保留，请重新核对。');};
  $('undoVideoRemoval').onclick=()=>{if(busy||!removedVideo)return;const old=removedVideo;removedVideo=null;S.video=old.url;S.video_has_audio=old.hasAudio;$('videoInfo').textContent=old.info;invalidate('video');status('已恢复刚才的视频，请重新采用并核对标题和字幕。');};
  $('sampleUpload').onchange=()=>safe(async()=>{const j=await upload($('sampleUpload'));if(j){sample=j.url;S.voice_sample=j.url;S.voice_sample_id='';S.clone_job_id='';dirty=true;status(`客户声音样本已载入，${j.duration.toFixed(1)}秒。`);}});
  $('musicUpload').onchange=()=>safe(async()=>{const input=$('musicUpload'),file=input.files[0],owner=projectEpoch;const j=await upload(input);if(owner!==projectEpoch||input.files[0]!==file||busy)return;if(j){if(!j.has_audio)throw Error('音乐文件没有声音');music=j.url;S.music=music;S.music_preset='';talkMusic.restore('',{name:file.name,url:music});invalidate('edit');status('背景音乐已载入。');}});
  async function adoptOriginalVideo(){
    if(S.route!=='keep'||!projectId)return;
    if(!S.video)throw Error('先上传客户真实口播视频。');
    const source=S.video, owner=projectEpoch, ticket=videoUploadEpoch;
    const checked=await api('/api/creator/action',{action:'inspect',source});
    if(owner!==projectEpoch||ticket!==videoUploadEpoch||source!==S.video)throw Error('视频已改变，请重新确认当前视频。');
    if(!checked.has_audio)throw Error('这段视频没有音轨，不能作为已录好的原声口播。');
    S.effective_video=source;
    S.rendered='';
    S.cover='';
    dirty=true;
    refresh();
    status('已采用真实视频与原声，下一步识别这段声音的字幕。');
  }
  $('draft').onclick=()=>{
    if(!$('merchant').value.trim()||!$('facts').value.trim()){status('先填写门店名称和真实商品/服务信息。');return;}
    const text=`这里是${$('merchant').value.trim()}。${$('facts').value.trim()}${$('goal').value.trim()?'。'+$('goal').value.trim():''}。`;
    if($('speech').value===text){status('当前台词与草稿一致，已保留原片和配音设置。');$('speech').focus();return;}
    $('speech').value=text;$('speech').dispatchEvent(new Event('input'));status('已按资料整理草稿；请精简并朗读核对，此按钮未调用AI。');
  };
  $('aiDraft').onclick=()=>safe(async()=>{
    const writer=options.script_writer;
    if(!writer?.ready)throw Error(writer?.reason||'文字服务暂未就绪，请刷新工作台。');
    const fields=['merchant','facts','industry','audience','seconds','goal','speech','title','tags'];
    const values=()=>fields.map(id=>$(id).value);
    const before=values(), owner=projectEpoch;
    const [merchant,facts,industry,audience,seconds,goal]=before;
    const button=$('aiDraft');
    button.disabled=true;
    button.textContent='正在写文案…';
    status('正在根据资料写口播文案…');
    try{
      const {data}=await api('/api/creator/action',{
        action:'draft_script',topic:goal||facts,merchant,facts,industry,audience,seconds:Number(seconds),style:'自然真诚',
      });
      if(owner!==projectEpoch)return;
      if(values().some((value,index)=>value!==before[index])){
        status('资料或原稿已修改，本次结果未覆盖当前内容。');
        return;
      }
      if(typeof data?.script!=='string'||!data.script.trim())throw Error('AI 未返回可用台词，原稿已保留。');
      $('speech').value=data.script;
      if(data.title)$('title').value=data.title;
      if(data.tags?.length)$('tags').value=data.tags.join('、');
      changed('speech');
      status('口播文案已填入，请核对后继续。');
    }catch(error){
      if(owner===projectEpoch)throw error;
    }finally{
      button.disabled=false;
      button.textContent='AI 写一版文案';
    }
  });
  function hasTalkDelivery(){
    return S.route==='lipsync'&&S.tts_provider==='cosyvoice'&&!!S.voice_profile_id;
  }
  function needsNewDelivery(){
    return !!(hasTalkDelivery()&&S.audio&&S.audio_text_hash&&S.talk_voice_style!==(S.talk_audio_style||'natural'));
  }
  function cloudVoicePayload(){
    const item={id:S.voice_profile_id||S.voice_id||'',isPreset:!S.voice_profile_id};
    return window.FangxinPromoBailian.payload(item,S.speech||'',Number(S.speed||1),hasTalkDelivery()?S.talk_voice_style:'natural');
  }
  function updateVoiceQuote(renew=false){
    const output=$('talkVoiceQuote');
    if(!output)return;
    const request=S.step===2&&S.tts_provider==='cosyvoice'&&(S.voice_profile_id||S.voice_id)?cloudVoicePayload():null;
    const cloud=window.FangxinPromoBailian;
    if(renew)cloud.renew(output,request);
    else cloud.estimate(output,request);
  }
  function narrationAction(){
    if(audioUploading)return {label:'正在读取旁白…',disabled:true};
    if(busy||videoUploading){
      const tts=startingAction==='tts'||(S.job_id&&S.job_action==='tts');
      return {label:tts?'正在生成本次旁白…':'正在处理当前任务…',disabled:true};
    }
    if(S.job_id)return {label:'查询上次任务进度',action:'submit'};
    if(!S.speech?.trim())return {label:'去写口播台词',action:'script'};
    let label=S.audio?'重新生成本次旁白':'生成本次旁白';
    if(needsNewDelivery())label='按新语气生成旁白';
    if(S.tts_provider==='cosyvoice'){
      if(!S.voice_profile_id&&!S.voice_id)return {label:'选择配音音色',action:'voice'};
      const quote=window.FangxinPromoBailian.quoteState($('talkVoiceQuote'));
      if(quote.failed)return {label:'重新获取配音报价',action:'quote'};
      if(!Number.isInteger(quote.amountFen))return {label:'正在估算配音费用…',disabled:true};
      label+=' · ¥'+(quote.amountFen/100).toFixed(2);
    }
    return {label,action:'submit'};
  }
  function syncNarrationControls(){
    if(S.step!==2)return;
    const button=$('generateVoice'), action=narrationAction();
    button.disabled=!!action.disabled;
    button.textContent=action.label;
    $('talkDeliveryField').hidden=!hasTalkDelivery();
    $('talk_voice_style').disabled=busy||videoUploading||audioUploading||!!S.job_id;
    $('talkNarrationResult').hidden=!S.audio;
    $('talkNarrationHeading').textContent=needsNewDelivery()?'试听原旁白（新语气待生成）':'试听本次旁白';
    window.dispatchEvent(new CustomEvent('creator:narration-action',{detail:{step:S.step,audio:S.audio,avatar_id:S.avatar_id}}));
  }
  $('talkVoiceQuote').addEventListener('voicequotechange',syncNarrationControls);
  async function handleNarrationAction(){
    const action=narrationAction();
    if(action.disabled)return;
    if(action.action==='script'){show(0);$('speech').focus();return;}
    if(action.action==='voice'){$('talkNarrationSettings').open=true;$('voicePreset').focus();return;}
    if(action.action==='quote'){updateVoiceQuote(true);syncNarrationControls();return;}
    await start('tts');
  }
  function taskPayload(action){snapshot();const main=S.effective_video;
    if(action==='titles'){const mode=S.title_request_mode==='visual'?'visual':'speech';const source=mode==='visual'?(S.route==='keep'?S.video:(main||S.video)):(S.route==='keep'?S.video:(S.speech.trim()?'':main));const payload={action,source:source||'',text:mode==='visual'||source?'':S.speech.trim(),merchant:S.merchant||'',facts:S.facts||'',goal:S.goal||'',audience:S.audience||'',mode};if(mode==='speech'&&source&&S.caption_source===source&&S.caption_source_hash&&S.cues.length){payload.cues=S.cues.map(c=>({...c}));payload.caption_source_hash=S.caption_source_hash;}return payload;}
    if(action==='tts'&&S.tts_provider==='cosyvoice')return cloudVoicePayload();
    if(action==='tts')return {action,text:S.speech,provider:S.tts_provider,voice_id:S.voice_id,voice_profile_id:S.voice_profile_id||'',speed:Number(S.speed),api_key:$('minimaxKey').value};
    if(action==='clone')return {action,sample,consent:$('cloneConsent').checked,api_key:$('minimaxKey').value};
    if(action==='asr')return {action,source:main};
    if(action==='render'||action==='render_preview')return {action,main,...(S.talk_overlay?{talk_overlay:S.talk_overlay}:{}),...(S.captions_enabled&&S.talk_caption_layout&&S.talk_caption_layout!=='template'?{talk_caption_layout:S.talk_caption_layout}:{}),cues:S.captions_enabled?S.cues:[],caption_source_hash:S.captions_enabled?S.caption_source_hash||'':'',ratio:S.ratio,title:S.title,subtitle:S.subtitle,template:S.template,music,...(S.music_preset?{music_preset:S.music_preset}:{}),music_volume:Number(S.music_volume),sfx:S.sfx,...(action==='render_preview'?{preview:true}:{}),...window.TalkScore?.payload(S)};
    if(action==='cover')return {action,main:S.rendered,title:S.title,subtitle:S.subtitle,ratio:S.ratio,template:$('coverTemplate').value,frame_at:Number($('frameAt').value)};
  }
  const binding=p=>JSON.stringify(Object.fromEntries(Object.entries(p).filter(([k])=>!['api_key','remote_id'].includes(k))));
  function bindingsMatch(a,b){if(a===b)return true;try{const left=JSON.parse(a),right=JSON.parse(b);if(left.action!=='titles'||right.action!=='titles')return false;const normalized=value=>JSON.stringify(Object.fromEntries(Object.entries({...value,mode:value.mode||'speech'}).sort(([a],[b])=>a.localeCompare(b))));return normalized(left)===normalized(right);}catch{return false;}}
  async function start(action){
    if(busy||videoUploading||audioUploading)throw Error('请等待当前任务或素材上传完成。');if(S.job_id){busy=true;setBusy();poll(S.job_id);status('先查询上次已提交任务的状态，不重复提交。');return;}const p=taskPayload(action);
    if(action==='titles'){
      if(!options.title_recommendations_version)throw Error('标题服务更新尚未加载，请稍后重试。');
      if(p.mode==='visual'&&options.title_recommendations_version==='20261118-1')throw Error('画面推荐服务更新尚未加载，请稍后重试。');
      if(p.mode==='visual'&&!p.source)throw Error('先上传或生成一段视频，再根据画面推荐标题；视频可以没有声音。');
      if(!p.source&&!p.text)throw Error(S.route==='keep'?'先上传一段带原声的口播视频，再推荐标题。':'先填写本条口播台词，再推荐标题。');
      $('titleRecommendationStatus').textContent=p.mode==='visual'?'正在抽样查看视频画面并推荐标题…':p.source?'正在读取视频原声并推荐标题…':'正在根据口播台词推荐标题…';
    }
    if(['asr','render','render_preview'].includes(action)&&!p.main&&!p.source)throw Error('请先在人物与声音中采用原片。');
    if(['render','render_preview'].includes(action)&&S.captions_enabled&&!p.cues.length){
      $('recognize').focus();
      throw Error('请先准备字幕，或关闭「使用人声字幕」后继续。');
    }
    if(['render','render_preview'].includes(action)&&S.captions_enabled&&!S.caption_source_hash){
      $('cueReviewed').focus();
      throw Error('请先试听，勾选已核对并确认字幕时间，或关闭「使用人声字幕」。');
    }
    if(['render','render_preview','cover','asr'].includes(action)&&pendingPhoto())throw Error('请先选择采用新版原片，或沿用之前的原片。');
    if(action==='cover'&&!p.main)throw Error('请先生成包装成片，再选取封面。');
    if(action==='tts'&&!p.text.trim())throw Error('先在第1步填写口播台词。');
    if(action==='tts'&&p.provider==='minimax'&&!p.voice_profile_id&&!p.voice_id.trim())throw Error('先选择已创建的本人音色，或创建当前声音样本的音色。');
    const cloud=action==='tts'&&p.provider==='cosyvoice';
    if(cloud&&!p.voice_profile_id&&!p.voice_id)throw Error('请先选择要使用的百炼音色。');
    if(action==='clone'&&!sample)throw Error('先上传10秒以上声音样本。');
    const request=cloud?window.FangxinPromoBailian.withQuote($('talkVoiceQuote'),p):p;
    startingAction=action;busy=true;setBusy();
    try {
      await save(false);
      if(cloud&&binding(taskPayload('tts'))!==binding(p))throw Error('台词或声音已改变，请核对当前费用后再生成。');
      const j=await api(cloud?window.FangxinPromoBailian.endpoint:'/api/creator/action',request);
      S.job_id=j.id;S.job_action=action;S.job_binding=binding(p);dirty=true;setBusy();await save(false);poll(j.id);
    }catch(e){
      busy=false;setBusy();if(cloud)updateVoiceQuote(true);throw e;
    }finally{startingAction='';syncNarrationControls();}
  }
  function setBusy(){
    $('audioUpload').disabled=busy||audioUploading;
    for(const id of ['tts_provider','voice_id','voicePreset','captions_enabled','talk_caption_layout','tkCorrectionUse','tkMatchScript'])$(id).disabled=busy||videoUploading;
    $('speed').disabled=busy||videoUploading||$('tts_provider').value==='natural';
    const progress=$('taskProgress');
    progress.hidden=!busy||!S.job_id;
    if(progress.hidden)progress.firstElementChild.style.width='0%';
    ['generateVoice','cloneVoice','recognize','renderVideo','renderPreview','makeCover','openProject','recommendTitles','recommendVisualTitles'].forEach(id=>$(id).disabled=busy||videoUploading);$('replaceVideo').disabled=busy;$('removeVideo').disabled=busy;$('undoVideoRemoval').disabled=busy;$('videoUpload').disabled=busy;for(const id of ['talkMusicPreset','musicUpload','music_volume'])$(id).disabled=busy;renderTitleSuggestions();syncNarrationControls();}
  async function poll(id){
    clearTimeout(pollTimer);const owner=projectEpoch;
    try{
      const j=await api('/api/queue/job/'+id);if(owner!==projectEpoch||S.job_id!==id)return;status(`${j.progress||0}% · ${j.message||'处理中'}`);$('taskProgress').firstElementChild.style.width=(j.progress||0)+'%';if(S.job_action==='titles')$('titleRecommendationStatus').textContent=j.message||'正在推荐标题…';
      if(['failed','canceled','interrupted'].includes(j.status)){busy=false;S.job_id='';setBusy();dirty=true;await save(false);status((j.message||'任务停止')+(S.remote_id?'。已保存远程编号，可继续查询，勿重新提交。':''));if(S.job_action==='titles')$('titleRecommendationStatus').textContent=(j.message||'推荐未完成')+'；原有标题保留。';return;}
      if(j.status!=='completed'){busy=true;setBusy();pollTimer=setTimeout(()=>poll(id),1200);return;}
      const action=S.job_action,r=j.result||{},current=binding(taskPayload(action));
      if(!bindingsMatch(current,S.job_binding)){status('任务完成，但制作输入已改变；结果保留在任务中心，未覆盖当前项目。');if(action==='titles')$('titleRecommendationStatus').textContent='推荐来源、内容或素材已改变，本次推荐未采用，请重新推荐。';}
      else {
        if(action==='titles'){
          if((r.mode||'speech')!==titleMode(S.job_binding))throw Error('推荐结果来源不匹配，原有标题保留，请重新查询。');
          if(!r.ok||!Array.isArray(r.suggestions)||r.suggestions.length!==3||r.suggestions.some(x=>!x||typeof x.title!=='string'||!x.title.trim()||typeof x.subtitle!=='string'||!Array.isArray(x.tags)||x.tags.some(t=>typeof t!=='string')))throw Error('标题推荐结果不完整，原有标题保留。');
          S.title_suggestions=JSON.stringify(r.suggestions);S.title_binding=S.job_binding;S.title_basis=String(r.basis||'');S.title_transcript=String(r.transcript||'').slice(0,12000);S.title_source_hash=String(r.source_hash||'');S.title_observations=JSON.stringify({summary:String(r.visual_summary||''),frames:Array.isArray(r.observations)?r.observations:[]});
          $('titleRecommendationStatus').textContent='已推荐3组标题，点“采用这一组”后才会填入；原有标题保留。';renderTitleSuggestions();
        }
        if(action==='tts'){if(!r.url)throw Error('旁白结果缺少音频地址，请查询原任务。');invalidate('audio');S.audio=r.url;S.audio_text_hash=r.text_hash;S.talk_audio_style=hasTalkDelivery()?S.talk_voice_style:'';$('voiceInfo').textContent=`${r.engine} · ${Number(r.duration).toFixed(1)}秒，请试听确认。`;}
        if(action==='clone'){S.clone_job_id=id;S.voice_profile_id='';$('voice_id').value=r.voice_id;$('tts_provider').value='minimax';S.voice_id=r.voice_id;S.tts_provider='minimax';if(S.voice_sample_id){const savedVoice=await api('/api/creator/library/action',{action:'register_voice',job_id:id,sample_id:S.voice_sample_id,name:($('projectName').value||'本人')+' · 音色'});S.voice_profile_id=savedVoice.item.id;if($('voiceLibraryHint'))$('voiceLibraryHint').textContent='音色已自动存入“我的音色”。请生成新台词试听确认；创建后尽快使用。';}}
        if(action==='asr'){S.cues=r.cues;S.caption_source_hash='';S.caption_source=r.source;S.caption_basis=r.basis;S.srt_url=r.url;S.rendered='';S.cover='';$('cueReviewed').checked=false;renderCues();}
        if(action==='render_preview'){previewChoice='packaged';S.preview_video=r.url;}
        if(action==='render'){previewChoice='packaged';S.preview_video='';S.rendered=r.url;if(S.captions_enabled)S.srt_url=r.srt_url||'';S.cover='';}
        if(action==='cover'){S.cover=r.url;}
        status(action==='titles'?'已推荐3组标题，请在标题区选择采用。':action==='asr'?'字幕已按实际人声时间生成，请逐句试听、修改并确认。':action==='clone'?'客户音色已创建，现可生成旁白试听。':'制作完成，请播放核对结果。');
      }
      busy=false;setBusy();S.job_id='';dirty=true;refresh();if(action==='tts'&&S.tts_provider==='cosyvoice')updateVoiceQuote(true);if(action==='tts'&&S.step===2&&S.audio)$('talkNarrationHeading').focus();await save(false);
    }catch(e){if(owner!==projectEpoch)return;busy=false;setBusy();status(e.message+'。任务编号已保留，重新打开项目可查询；不要立即重复提交。');if(S.job_action==='titles')$('titleRecommendationStatus').textContent=e.message+'；原有标题保留，可再次点击查询任务。';}
  }
  async function recommendTitles(mode){try{if(!busy&&!videoUploading&&!S.job_id){S.title_request_mode=mode;dirty=true;renderTitleSuggestions();}await start('titles');}catch(error){$('titleRecommendationStatus').textContent=error.message+'；原有标题保留。';throw error;}}
  $('recommendTitles').onclick=()=>safe(()=>recommendTitles('speech'));
  $('recommendVisualTitles').onclick=()=>safe(()=>recommendTitles('visual'));
  $('generateVoice').onclick=()=>safe(handleNarrationAction);
  ['cloneVoice','recognize','renderVideo','makeCover','renderPreview'].forEach((id,i)=>$(id).onclick=()=>safe(()=>start(['clone','asr','render','cover','render_preview'][i])));
  $('cloneVoice').onclick=()=>safe(async()=>{if(busy||videoUploading)throw Error('请等当前任务完成。');if(!$('cloneConsent').checked)throw Error('请先确认本人声音的使用授权。');if(!sample)throw Error('先录制或上传声音样本。');if(!S.voice_sample_id){const entry=await api('/api/creator/library/action',{action:'save_sample',source:sample,name:($('projectName').value||'本人')+' · 声音参考',consent:true});sample=entry.item.url;S.voice_sample=sample;S.voice_sample_id=entry.item.id;dirty=true;}await start('clone');});
  function correctionKey(){
    return JSON.stringify([projectEpoch,S.effective_video,S.speech,S.cues,S.captions_enabled]);
  }
  let proposal=null;
  function hideCorrections(){
    proposal=null;
    $('tkCorrections').hidden=true;
    $('tkCorrectionList').replaceChildren();
  }
  $('tkMatchScript').onclick=()=>safe(async()=>{
    if(busy||videoUploading)return;
    hideCorrections();
    const key=correctionKey(),button=$('tkMatchScript');
    button.disabled=true;button.textContent='正在核对…';
    try{
      const result=await api('/api/creator/action',{action:'match_talk_cues',cues:S.cues,speech:S.speech});
      if(key!==correctionKey()||busy)return;
      const list=$('tkCorrectionList');
      result.cues.forEach((cue,i)=>{
        if(S.cues[i].text===cue.text)return;
        const row=document.createElement('div');
        for(const value of ['第 '+(i+1)+' 句',S.cues[i].text,cue.text]){
          const part=document.createElement('span');part.textContent=value;row.append(part);
        }
        list.append(row);
      });
      if(!list.childElementCount)return status('当前字幕与原台词一致。');
      proposal={key,cues:result.cues};
      $('tkCorrectionCount').textContent='建议调整 '+list.childElementCount+' 句 · 灰色为原字幕，绿色为原台词';
      $('tkCorrections').hidden=false;
    }finally{button.disabled=busy||videoUploading;button.textContent='按原台词校字';}
  });
  $('tkCorrectionCancel').onclick=hideCorrections;
  $('tkCorrectionUse').onclick=()=>{
    if(busy||videoUploading)return;
    if(!proposal||proposal.key!==correctionKey()){hideCorrections();return status('字幕或台词有变化，请重新校字。');}
    S.cues=proposal.cues;hideCorrections();
    S.caption_source_hash='';S.caption_basis='已按原台词校字；请试听校对';
    $('cueReviewed').checked=false;
    invalidate('edit');renderCues();
    $('tkCuePanel').open=true;
    note('有未保存的修改');status('已调整字幕文字，时间未变。请试听后确认。');
  };
  function renderCues(){const box=$('cueEditor');box.replaceChildren();const head=document.createElement('div');head.className='cue-head';['','开始秒','结束秒','实际台词'].forEach(t=>{const s=document.createElement('span');s.textContent=t;head.append(s);});box.append(head);
    S.cues.forEach((c,i)=>{const row=document.createElement('div');row.className='cue-row';const radio=document.createElement('input');radio.type='radio';radio.name='cue';radio.checked=i===activeCue;radio.onchange=()=>activeCue=i;row.append(radio);for(const k of ['start','end','text']){const input=document.createElement(k==='text'?'textarea':'input');if(k!=='text'){input.type='number';input.step='0.01';input.min='0';}else input.rows=1;input.value=c[k];input.setAttribute('aria-label',`第${i+1}句${k==='start'?'开始':k==='end'?'结束':'文字'}`);input.oninput=()=>{c[k]=k==='text'?input.value:Number(input.value);S.caption_source_hash='';$('cueReviewed').checked=false;invalidate('edit');};row.append(input);}const remove=document.createElement('button');remove.textContent='×';remove.title='移除这一句（未保存前可重开项目恢复）';remove.onclick=()=>{S.cues.splice(i,1);$('cueReviewed').checked=false;S.caption_source_hash='';invalidate('edit');renderCues();};row.append(remove);box.append(row);});
    refreshCaptionOption();
  }
  $('addCue').onclick=()=>{$('cueReviewed').checked=false;const end=S.cues.at(-1)?.end||0;S.cues.push({start:end,end:end+2,text:'请填写台词'});S.caption_source_hash='';invalidate('edit');renderCues();};
  $('srtUpload').onchange=()=>safe(async()=>{const f=$('srtUpload').files[0];if(!f)return;const j=await api('/api/creator/action',{action:'parse_srt',text:await f.text()});$('cueReviewed').checked=false;S.cues=j.cues;S.caption_source_hash='';S.caption_basis='导入SRT（需核对当前视频）';invalidate('edit');renderCues();status('SRT已导入，请试听核对。');});
  $('verifyCues').onclick=()=>safe(async()=>{if(!$('cueReviewed').checked)throw Error('请先试听并勾选字幕核对。');const j=await api('/api/creator/action',{action:'verify_cues',source:S.effective_video,cues:S.cues});S.cues=j.cues;S.caption_source_hash=j.source_hash;S.caption_source=S.effective_video;dirty=true;renderCues();refresh();status('字幕已绑定当前视频，包装和重点音效会沿用这一组实际时间。');});
  $('previewCue').onclick=()=>safe(async()=>{
    const cue=S.cues[activeCue], player=$('mainPreview');
    if(!cue||!S.effective_video)throw Error('先采用视频并选择一句字幕。');
    cuePlayback?.abort();
    if(window.LiveEditor?.supports(S)){previewChoice='';refresh();}
    setVideoPreview(player,S.effective_video);
    const session=cuePlayback=new AbortController();
    const end=()=>session.abort();
    player.currentTime=cue.start;
    player.addEventListener('timeupdate',()=>{
      if(player.currentTime>=cue.end){end();player.pause();}
    },{signal:session.signal});
    for(const event of ['pause','ended','error']){
      player.addEventListener(event,end,{once:true,signal:session.signal});
    }
    try { await player.play(); } catch(error) { end(); throw error; }
  });
  function advancePhotoRevision(form){
    if(!form)return;
    form.dataset.photoRevision=String(Number(form.dataset.photoRevision||0)+1);
    form.dispatchEvent(new Event('photo:draft-changed'));
  }
  function syncPhotoSpeech(){
    const doc=$('photoFrame').contentDocument, prompt=doc?.getElementById('prompt');
    if(S.route!=='photo'||!prompt?.form)return false;
    const speech=$('speech').value;
    const duration=Number($('seconds').value), childDuration=doc.getElementById('duration');
    const timing=doc.defaultView?.FangxinH3Duration;
    const targetChanged=timing&&Number.isInteger(duration)&&duration>=4&&duration<=60&&Number(childDuration?.value)!==duration;
    const speechChanged=prompt.value!==speech;
    if(prompt.form.dataset.photoRevision && !speechChanged && !targetChanged)return false;
    advancePhotoRevision(prompt.form);
    if(speechChanged){
      prompt.value=speech;
      prompt.dispatchEvent(new Event('input',{bubbles:true}));
    }
    timing?.setTarget(duration);
    return true;
  }
  $('openPhoto').onclick=()=>{const f=$('photoFrame');if(!f.getAttribute('src')){f.onload=async()=>{const doc=f.contentDocument;
      if(!doc?.getElementById('form'))return;
      // Size the portrait player against the visible window, not the auto-growing iframe.
      const sizePhotoPreview=()=>doc.documentElement.style.setProperty('--photo-preview-width', (window.innerHeight * 0.45) + 'px');
      sizePhotoPreview();
      window.addEventListener('resize',sizePhotoPreview);
      doc.defaultView.addEventListener('pagehide',()=>window.removeEventListener('resize',sizePhotoPreview),{once:true});
      const form=doc.getElementById('form');
      for(const id of ['resolution','ratio','performance','actorMotion','backgroundMotion','motionNotes']){
        if(baseState.values?.[id]!==undefined)doc.getElementById(id).value=baseState.values[id];
      }
      count();
      const restoredDuration=Number(baseState.values?.duration);
      if(!Object.hasOwn(baseState.creator||{},'auto_seconds')&&Number.isInteger(restoredDuration)&&restoredDuration>=4&&restoredDuration<=60){
        $('auto_seconds').checked=false;
        $('seconds').value=restoredDuration;
        count();snapshot();
      }
      syncPhotoSpeech();
      const savedPhoto=S.photo_generated_ready?S.photo_generated:S.effective_video;
      const storedPhoto=savedPhoto||S.photo_generated;
      if(storedPhoto)doc.defaultView?.FangxinPhotoResult?.restore(storedPhoto,savedPhoto?form.dataset.photoRevision:'');
      form.addEventListener('h3:result-ready',({detail})=>{
        if(doc!==f.contentDocument||S.route!=='photo'||detail.revision!==form.dataset.photoRevision)return;
        if(S.photo_generated===detail.url&&S.photo_generated_ready&&!S.photo_job)return;
        window.dispatchEvent(new Event('talk:new-take'));
        delete S.photo_job;
        previewChoice='';
        S.photo_generated=detail.url;S.photo_generated_ready=true;dirty=true;
        note('原片已生成，正在保存到作品…');
        safe(async()=>{
          try{await save(false);
            if(doc===f.contentDocument&&S.photo_generated===detail.url)window.dispatchEvent(new CustomEvent('talk:check',{detail:detail.url}));
          }catch(error){note('原片暂未保存到作品，可先下载。');throw error;}
        });
        refresh();
      });
      form.addEventListener('submit',syncPhotoSpeech,true);
      form.addEventListener('h3:duration-selected',({detail:seconds})=>{
        if(doc!==f.contentDocument||S.route!=='photo'||!Number.isInteger(seconds)||seconds<4||seconds>60)return;
        const previous=Number($('seconds').value);
        $('auto_seconds').checked=false;
        $('seconds').value=seconds;
        count();snapshot();dirty=true;
        if(previous!==seconds){
          advancePhotoRevision(form);invalidate('video');
          note('视频时长已修改，保存作品后可继续使用。');
        }
      });
      const submitPhoto=doc.getElementById('submit');
      if(submitPhoto)new MutationObserver(()=>{
        if(!submitPhoto.disabled&&f.contentDocument===doc&&S.route==='photo')refresh();
      }).observe(submitPhoto,{attributes:true,attributeFilter:['disabled']});
      doc.querySelector('[data-stage="materials"]')?.click();
      if(doc){const css=doc.createElement('style');css.textContent=`body{background:#fff!important}.shell{padding:0!important;max-width:none!important}.shell>.topbar,.shell>.hero,.shell>.project-bar,.shell>.stage-nav,.shell>.workflow-switch,.shell>#scriptStudio,.shell>.prompt-panel,.shell>footer{display:none!important}.brief-heading,.merchant-panel,.material-guide,.writing-heading button,.series-panel,.background-panel,.export-dir{display:none!important}.grid{display:block!important;margin:0!important}#form{border:0!important;padding:4px!important;box-shadow:none!important}.grid>.card{margin-top:16px}.tool-details{background:#f8fafc!important}label,input,textarea,select,button{font-family:Microsoft YaHei,sans-serif!important}#prompt{min-height:95px}`;css.textContent+=`body[data-stage][data-workflow] .results-column,body[data-stage] .result,body[data-stage] #form{display:block!important;position:static!important}.merchant-compose,.stage-footer,.merchant-check{display:none!important}`;doc.head.append(css);const prompt=doc.getElementById('prompt');if(prompt){prompt.readOnly=true;const wrap=prompt.closest('.field');if(wrap)wrap.hidden=true;}
        css.textContent+=`html,body,.shell{min-height:0!important;height:auto!important}.result aside,.shell>aside,#savedTo,#seriesStatus{display:none!important}`;
        const resultPreview=doc.querySelector('.result .preview');if(resultPreview){const update=()=>{resultPreview.hidden=!doc.getElementById('video')?.getAttribute('src');};new MutationObserver(update).observe(doc.getElementById('video'),{attributes:true,attributeFilter:['src']});update();}
        if(window.ResizeObserver){const resize=new ResizeObserver(()=>{f.style.height=Math.max(450,doc.body.getBoundingClientRect().height+16)+'px';});resize.observe(doc.body);}

        form.addEventListener('change',e=>{
          if(doc!==f.contentDocument||!['photo','faceReferencePhoto','voice','resolution','ratio','performance','actorMotion','backgroundMotion','motionNotes'].includes(e.target.id))return;
          if(e.target.dataset.restoring)return;
          if(['photo','faceReferencePhoto','voice'].includes(e.target.id))e.target.dataset.edited='1';
          if(['photo','performance'].includes(e.target.id)){count();snapshot();syncPhotoSpeech();}
          advancePhotoRevision(form);invalidate('video');
        });
        for(const field of ['photo','faceReferencePhoto','voice']){
          const items=photoAssets[field]||[],input=doc.getElementById(field);
          if(!items.length)continue;
          try{
            const transfer=new DataTransfer();
            for(const item of items){
              const response=await fetch(item.url);
              if(!response.ok)throw Error('素材不存在');
              const blob=await response.blob();
              transfer.items.add(new File([blob],item.name,{type:blob.type}));
            }
            if(doc!==f.contentDocument||input.dataset.edited)continue;
            input.files=transfer.files;input.dataset.restoring='1';
            input.dispatchEvent(new Event('change',{bubbles:true}));
            delete input.dataset.restoring;
          }catch(e){status('照片或声音素材恢复失败，请重新选择。');}
        }
        const current=()=>doc===f.contentDocument&&S.route==='photo'&&!!f.getAttribute('src');
        if(!current())return;
        await doc.defaultView?.FangxinH3Jobs?.boot({
          projectId,pending:S.photo_job,
          async beforeSubmit(task){
            if(!current()||S.photo_job)throw Error('已有任务，或作品已切换，请重新打开作品。');
            S.photo_job=task;dirty=true;
            try{await save(false);}catch(error){delete S.photo_job;throw error;}
            if(!current())throw Error('作品已切换，已停止提交。');
            return projectId;
          },
          async clear(id){
            if(current()&&S.photo_job?.id===id){delete S.photo_job;dirty=true;await save(false);}
          }
        });
        if(current())doc.defaultView?.postMessage({type:'h3:inspect'},location.origin);
      }
};f.src=(window.CustomerStudio?'/customer/studio/static/customer-studio-photo.html':'/classic')+'?embedded=1&ui=20261214-unified1&open='+projectEpoch+'#form';}else{syncPhotoSpeech();}f.hidden=false;};
  $('adoptPhoto').onclick=()=>safe(async()=>{
    syncPhotoSpeech();
    const doc=$('photoFrame').contentDocument, form=doc?.getElementById('form'), player=doc?.getElementById('video');
    const url=window.WorkbenchMediaPlayback.originalUrl(player);
    if(S.route!=='photo'||!form?.dataset.photoRevision||player?.dataset.photoRevision!==form.dataset.photoRevision||
       player.dataset.photoResultUrl!==url||!/^\/results\/[\w.-]+\.mp4$/.test(url||'')){
      throw Error('请先用当前台词和素材生成视频，再采用本次结果。');
    }
    if(S.effective_video!==url){
      previewChoice='';
      invalidate('video');S.effective_video=url;S.photo_generated=url;S.photo_generated_ready=true;
      dirty=true;refresh();await save(false);
    }
    status('已采用生成原片，可继续设置标题和包装。');
  });
  async function list(){const j=await api('/api/projects');$('projectList').replaceChildren(new Option('打开已有项目…',''));j.projects.forEach(x=>$('projectList').append(new Option(x.name,x.id)));$('projectList').value=projectId;window.dispatchEvent(new CustomEvent('creator:projects',{detail:j.projects}));}
  let savesInFlight=0, saveQueue=Promise.resolve();
  function save(verbose=true){
    const owner=projectEpoch;
    savesInFlight++;
    const write=saveQueue.catch(()=>{}).then(()=>{
      if(owner!==projectEpoch)throw Error('当前作品已切换，请重新打开要保存的作品。');
      return persistProject(verbose);
    });
    saveQueue=write;
    return write.finally(()=>{savesInFlight--;refresh();});
  }
  async function persistProject(verbose){
    snapshot();
    const state={...baseState,values:{...(baseState.values||{}),projectName:$('projectName').value||S.merchant||'未命名商家项目'},creator:S};
    const savedCreator=JSON.stringify(S),savedName=$('projectName').value;
    const photoForm=S.route==='photo'?$('photoFrame').contentDocument?.getElementById('form'):null;
    const photoRevision=photoForm?.dataset.photoRevision;
    const fd=new FormData(),mediaFields=[];
    fd.set('project_id',projectId);fd.set('revision',revision);
    if(S.route==='photo'){
      const doc=$('photoFrame').contentDocument;
      for(const field of ['photo','faceReferencePhoto','voice']){
        const input=doc?.getElementById(field);
        if(!input||(!input.files.length&&!input.dataset.edited))continue;
        Array.from(input.files).forEach((file,i)=>fd.set(field+'_'+i,file));
        mediaFields.push(field);
      }
      for(const id of ['duration','resolution','ratio','performance','actorMotion','backgroundMotion','motionNotes'])if(doc?.getElementById(id))state.values[id]=doc.getElementById(id).value;
    }
    fd.set('state',JSON.stringify(state));fd.set('media_fields',JSON.stringify(mediaFields));
    const r=await fetch('/api/projects/save',{method:'POST',body:fd}),j=await r.json();
    if(!r.ok||!j.ok)throw Error(j.message||'项目保存失败');
    projectId=j.id;revision=j.revision;
    dirty=JSON.stringify(snapshot())!==savedCreator||$('projectName').value!==savedName||photoForm?.dataset.photoRevision!==photoRevision;
    await list();
    note(`已保存第${revision}版，素材、台词和当前任务可继续恢复。`);if(verbose)status('当前客户项目已保存。');
  }
  $('saveProject').onclick=()=>safe(()=>save());
  function apply(state){resetVideoRequests();S={...defaults,step:0,cues:[],...state};
    window.TalkScore?.restore(S);
    if(S.photo_job&&S.route==='photo')S.step=3;
    if(S.photo_generated_ready&&S.photo_generated!==S.effective_video)S.step=3;
    status('');
    if(!state.talk_caption_layout&&state.job_id&&['render','render_preview'].includes(state.job_action))S.talk_caption_layout='template';
    if(typeof state.captions_enabled!=='boolean')S.captions_enabled=Boolean(state.cues?.length);
    if(state.industry&&![...$('industry').options].some(option=>option.value===state.industry))$('industry').append(new Option(state.industry,state.industry));
    if(S.template&&![...$('template').options].some(option=>option.value===S.template))$('template').append(new Option('已保存的包装样式',S.template));
    document.querySelectorAll('[data-template]').forEach(button=>button.classList.toggle('selected',button.dataset.template===S.template));
    if(!Array.from($('talk_voice_style').options).some(option=>option.value===state.talk_voice_style)){
      S.talk_voice_style=(state.audio||state.job_id||state.effective_video)?'natural':'conversation';
    }
    if(typeof state.auto_seconds!=='boolean'&&Object.hasOwn(state,'seconds'))S.auto_seconds=false;
    if(!['keep','photo'].includes(S.route))S.route='keep';formIds.forEach(id=>{if(S[id]!==undefined){if($(id).type==='checkbox')$(id).checked=!!S[id];else $(id).value=S[id];}});sample=S.voice_sample||'';music=S.music_preset?'':S.music||'';talkMusic.restore(S.music_preset||'',music?{url:music}:null);musicLevel();if($('voiceReviewed'))$('voiceReviewed').checked=!!S.audio&&S.audio_reviewed_binding===S.audio;$('coverTemplate').value=S.cover_template||$('coverTemplate').options[0]?.value||'';$('frameAt').value=S.frame_at||'1';$('voiceInfo').textContent=S.audio?'已恢复本项目旁白，请试听核对。':'可上传已录好的完整旁白。';$('videoInfo').textContent=S.video?'已恢复本项目视频，请播放核对。':'';$('cueReviewed').checked=!!S.caption_source_hash;renderCues();count();show(S.step);}
  function canSwitch(){if(busy||audioUploading||savesInFlight){status('正在处理或保存作品，请稍后切换。');return false;}return !dirty||confirm('当前制作稿未保存，要放弃这些修改并切换客户吗？');}
  $('openProject').onclick=()=>safe(async()=>{if(!canSwitch())return;const id=$('projectList').value;if(!id)return;const j=await api('/api/projects/'+id);baseState=j.project.state;photoAssets=j.project.media||{};projectId=id;revision=j.project.revision;clearTimeout(pollTimer);['audioUpload','videoUpload','sampleUpload','musicUpload','srtUpload'].forEach(id=>$(id).value='');$('photoFrame').removeAttribute('src');$('photoFrame').hidden=true;$('cloneConsent').checked=false;$('projectName').value=baseState.values?.projectName||baseState.values?.merchantName||'';const flow=baseState.creator||{merchant:baseState.values?.merchantName||'',facts:baseState.values?.merchantFacts||'',speech:baseState.values?.projectSpeech||baseState.values?.prompt||'',video:j.project.media?.promoSpeaker?.[0]?.url||baseState.results?.video||'',audio:j.project.media?.promoVoice?.[0]?.url||'',route:'keep',cues:[]};apply(flow);dirty=false;$('minimaxKey').value='';sample=S.voice_sample||'';note(`已打开第${revision}版。`);if(S.job_id){busy=true;setBusy();poll(S.job_id);}});
  function resetProject(route){
    if(!['photo'].includes(route)||!canSwitch())return false;
    clearTimeout(pollTimer);
    projectId='';
    revision=0;
    baseState={};
    photoAssets={};
    $('projectName').value='';
    for(const id of ['minimaxKey','audioUpload','videoUpload','sampleUpload','musicUpload','srtUpload'])$(id).value='';
    $('cloneConsent').checked=false;
    $('photoFrame').removeAttribute('src');
    $('photoFrame').hidden=true;
    apply({route,...window.LiveEditor?.takePreset()});
    dirty=false;
    note('新作品已准备好。');
    return true;
  }
  ['coverTemplate','frameAt'].forEach(id=>$(id).onchange=()=>{S.cover='';dirty=true;refresh();});
  $('downloadScript').onclick=()=>{snapshot();const text=`${$('projectName').value}\n\n台词：\n${S.speech||S.cues.map(c=>c.text).join('\n')}\n\n标题：${S.title||''}\n副标题：${S.subtitle||''}\n标签：${S.tags||''}\n\n视频：${S.rendered||'尚未生成当前版本'}\n封面：${S.cover||'尚未生成当前版本'}\n说明：MP4字幕为压制字幕，另附SRT可编辑；不是剪映原生草稿。`;const a=document.createElement('a'),blob=new Blob([text],{type:'text/plain;charset=utf-8'}),since=Date.now();a.href=URL.createObjectURL(blob);a.download=window.WorkFilenames.current()+'-台本.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);window.CreatorDownloads?.started(a.download,blob.size,since);};
  $('handoffPublish').onclick=()=>safe(async()=>{if(!S.rendered)throw Error('先制作本项目当前成片。');await save(false);sessionStorage.setItem('fangxin-delivery',JSON.stringify({video:S.rendered,cover:S.cover||'',title:S.title||'',tags:S.tags||'',projectId,revision}));window.location.assign('/studio?handoff=1#pub');});
  async function safe(fn){try{await fn();}catch(e){status(e.message);window.dispatchEvent(new CustomEvent('creator:error',{detail:e.message}));}}
  window.addEventListener('beforeunload',e=>{if(dirty||window.FangxinCreator?.isBusy()){e.preventDefault();e.returnValue='';}});
  window.FangxinCreator={state:snapshot,isDirty:()=>dirty,isBusy:()=>busy||videoUploading||audioUploading||savesInFlight>0||!!($('photoFrame').contentDocument?.getElementById('submit')?.disabled),forgetDirty:()=>{dirty=false;},show,save,canSwitch,
    reset:resetProject,needsNewDelivery,currentProject:()=>projectId,isSaving:()=>savesInFlight>0,
    identity:()=>({id:projectId,revision,epoch:projectEpoch}),
    seeTake(prior){previewChoice=prior?'prior':'';refresh();},
    showLive(){previewChoice='';refresh();},
    setTalkDesign(overlay, template, layout){
      if(busy||videoUploading||S.job_id)return false;
      if(template!==undefined)$('template').value=template;
      if(layout)$('talk_caption_layout').value=layout;
      S.talk_overlay={...overlay};
      snapshot();invalidate('edit');note('有未保存的修改');
      return true;
    },
    async keepOriginal(){
      if(!pendingPhoto()||!S.effective_video)return;
      S.photo_generated_ready=false;previewChoice='';dirty=true;
      const doc=$('photoFrame').contentDocument;
      doc.defaultView?.FangxinPhotoResult?.restore(S.effective_video,doc.getElementById('form')?.dataset.photoRevision);
      doc.defaultView?.FangxinH3Jobs?.refreshParts(S.effective_video);
      refresh();await save(false);
    },
    async open(id){await list();$('projectList').value=id;await $('openProject').onclick();return projectId===id;},
    options:()=>options,
    useMerchant(merchant){
      if(!merchant?.name)throw Error('请先选择商家。');
      const industry=merchant.industry||'其他';
      if(![...$('industry').options].some(option=>option.value===industry))$('industry').append(new Option(industry,industry));
      $('merchant').value=merchant.name;
      $('industry').value=industry;
      $('facts').value=[merchant.facts,merchant.address&&'地址：'+merchant.address,merchant.offer_conditions&&'活动条件：'+merchant.offer_conditions].filter(Boolean).join('\n');
      for(const field of ['merchant','industry','facts'])changed(field);
    },
    async useVoiceProfile(item){
      if(busy||videoUploading)throw Error('请等当前任务完成。');
      const provider=item.provider||(item.isPreset||item.key?'cosyvoice':'minimax');
      if(!item.id||!['cosyvoice','minimax'].includes(provider))throw Error('这份音色暂不支持人物口播。');
      const profileId=item.isPreset?'':item.id;
      const voiceId=item.isPreset?item.id:provider==='minimax'?(item.voice_id||''):'';
      if(S.tts_provider!==provider||S.voice_profile_id!==profileId||S.voice_id!==voiceId){
        S.tts_provider=provider;$('tts_provider').value=provider;
        S.voice_profile_id=profileId;S.voice_id=voiceId;$('voice_id').value=voiceId;
        S.audio='';S.audio_text_hash='';invalidate('audio');
      }
      $('selectedVoiceInfo').textContent='已选择'+item.name+'。生成新台词后请试听。';show(2);
    },
    useVoiceSample(item){
      if(busy||videoUploading)throw Error('请等当前任务完成。');
      invalidate('audio');S.audio='';S.audio_text_hash='';S.voice_profile_id='';S.voice_id='';S.tts_provider='minimax';$('voice_id').value='';$('tts_provider').value='minimax';sample=item.url;S.voice_sample=item.url;S.voice_sample_id=item.id;S.clone_job_id='';dirty=true;
      $('voiceLibraryHint').textContent='已选择声音样本：'+item.name+'。尚需创建本人音色。';show(2);
    },
    selectPreset(speaker){
      if(busy||videoUploading)throw Error('请等当前任务完成。');
      if(!['Serena','Vivian','Uncle_fu','Dylan'].includes(speaker))throw Error('请选择可用音色。');
      invalidate('audio');S.audio='';S.audio_text_hash='';S.voice_profile_id='';S.tts_provider='natural';S.voice_id=speaker;
      $('tts_provider').value='natural';$('voice_id').value=speaker;S.speed='1';$('speed').value='1';dirty=true;refresh();
    },
    async adoptSavedOriginal(){await safe(adoptOriginalVideo);return !!S.effective_video;}
  };
  if($('voiceReviewed'))$('voiceReviewed').onchange=()=>{S.audio_reviewed_binding=$('voiceReviewed').checked?(S.audio||''):'';dirty=true;};
  safe(async()=>{options=await api('/api/creator/options');setBusy();$('previewNotice').hidden=!options.preview_instance;$('capabilities').textContent=`本机语音：${options.local_tts_ready?'可用':'不可用'}\n人声字幕：${options.asr_ready?options.asr_engine:'需配置或导入SRT'}\n客户音色：已存百炼音色或 MiniMax 专用 Key`;$('llmState').textContent=options.script_writer?.ready?options.script_writer.label:'AI 暂未就绪，可先手写或整理草稿';options.templates.forEach(t=>{
      const existing=[...$('template').options].find(option=>option.value===t.id);
      if(existing)existing.text=t.name;else $('template').append(new Option(t.name,t.id));
      const b=document.createElement('button');b.type='button';b.dataset.template=t.id;
      b.classList.toggle('selected',t.id===S.template);
      const demo=document.createElement('span');demo.className='template-demo';demo.setAttribute('aria-hidden','true');
      const title=document.createElement('b');title.textContent='今天去哪吃';title.style.color=t.title?.c1||'#fff';
      const second=document.createElement('em');second.textContent='跟我逛小店';second.style.color=t.title?.c2||'#fff';
      const sub=document.createElement('span');sub.textContent='这道菜刚出锅';sub.style.color=t.sub?.c||'#fff';
      demo.append(title,second,sub);
      const name=document.createElement('strong');name.textContent=t.name;const desc=document.createElement('small');desc.textContent=t.desc||'';b.append(demo,name,desc);
      b.onclick=()=>{
        if($('template').value===t.id){
          status('已在使用「'+t.name+'」，无需重复选择。');
          if(!matchMedia('(prefers-reduced-motion: reduce)').matches)
            b.animate?.([{outline:'3px solid #54bf93'}, {outline:'3px solid transparent'}],750);
          return;
        }
        $('template').value=t.id;changed('template');
      };
      $('templateCards').append(b);
    });options.covers.forEach(t=>$('coverTemplate').append(new Option(t.name,t.id)));if(S.cover_template)$('coverTemplate').value=S.cover_template;window.LiveEditor?.optionsReady();await list();count();if(projectEpoch===0)show(S.step);else refresh();});
})();
