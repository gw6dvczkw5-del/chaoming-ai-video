(() => {
  const el = id => document.getElementById(id);
  const fields = {merchantIndustry:'行业', merchantRole:'出镜身份', merchantName:'门店名称',
    merchantProduct:'主推商品或服务', merchantFacts:'已核实优势', merchantPrice:'价格或活动',
    merchantTerms:'活动条件', merchantAddress:'地址', merchantContact:'联系方式', merchantCTA:'行动目标'};
  const guides = {
    '餐饮':'建议实拍：门头、真实出餐、主推菜品近景。写清份量与套餐内容；拍摄和本次售卖商品一致。',
    '美业':'建议实拍：实际店内环境、服务工具、真实操作过程。写清项目内容和预约方式，不凭空承诺效果。',
    '零售':'建议实拍：在售商品外观、规格细节、拿取或使用演示。型号、包装、价格与库存信息按实际核实。',
    '生活服务':'建议实拍：真实服务场所、操作步骤、完成项目。写清服务范围、收费条件及预约流程。',
    '其他':'建议实拍：实际门店、主推商品或服务、可验证的细节。只说已核实的具体信息。'
  };
  const facts = () => Object.fromEntries(Object.entries(fields).map(([id,label]) => [label,el(id).value.trim()]));
  const status = message => { el('merchantStatus').textContent = message; };
  const count = text => text.replace(/\s/g,'').length;
  const sentence = text => text.replace(/[。！？；\s]+$/u,'') + '。';
  const checks = () => document.querySelectorAll('.merchant-check input').forEach(input => {input.checked=false;});
  function industry() { el('industryGuide').textContent = guides[el('merchantIndustry').value]; }
  industry();
  el('merchantIndustry').addEventListener('change',industry);
  Object.keys(fields).forEach(id => el(id).addEventListener('input', checks));
  window.merchantBrief = () => '商家已提供资料（空项未知，不补编）：\n' + Object.entries(facts()).filter(([,v])=>v).map(([k,v])=>`${k}：${v}`).join('\n') + '\n' + el('industryGuide').textContent;
  el('makeMerchantDraft').onclick = () => {
    const f=facts();
    if (!f['门店名称'] || !f['主推商品或服务']) {status('先填写门店名称和本条主推商品或服务。');return;}
    const secs=Number(el('duration').value)||10, budget=Math.floor(secs*3.5);
    let speech=sentence(`这里是${f['门店名称']}，这次介绍${f['主推商品或服务']}`);
    const omitted=[];
    for (const [label, value] of [['实际优势',f['已核实优势']], ['价格及完整条件',f['价格或活动'] && f['活动条件'] ? `${f['价格或活动']}，${f['活动条件']}`:''], ['行动目标',f['行动目标']]]) {
      if(!value) continue;
      const addition=sentence(value);
      if(count(speech+addition)<=budget) speech+=addition; else omitted.push(label);
    }
    if(f['价格或活动'] && !f['活动条件']) omitted.push('未填适用条件的价格活动');
    const direction='像在门店接待顾客，语气自然、清楚，停顿时放松；不添加台词以外的效果或优惠承诺。';
    el('duration').value=String(secs);
    el('duration').dispatchEvent(new Event('input',{bubbles:true}));
    el('prompt').value=`口播台词：\n${speech}\n\n表达要求：\n${direction}`;
    el('prompt').dispatchEvent(new Event('input',{bubbles:true}));
    el('writingSpeech').value=speech; el('writingDirection').value=direction;
    el('writingSpeech').dispatchEvent(new Event('input',{bubbles:true}));
    checks();
    status(`已填入口播框，这是按真实资料整理的固定句式草稿，共 ${count(speech)} 字。${count(speech)>budget?'名称和主推项目较长，请先缩短或增加时长。':''}${omitted.length?'本次未写入：'+omitted.join('、')+'。':''}请朗读检查后再生成。`);
  };
  el('merchantAI').onclick=()=>{
    el('openWritingAssistant').click();
    el('writingTask').value=el('prompt').value.trim() ? '润色现有文案' : '新写一段口播';
    el('writingTopic').value=`介绍${el('merchantName').value || '这家店'}的${el('merchantProduct').value || '主推商品或服务'}`;
    el('writingGoal').value=el('merchantCTA').value;
    el('writingAudience').value='对这家店的商品或服务有实际需求的顾客';
  };
  el('saveMerchant').onclick=()=>{
    const blob=new Blob([JSON.stringify({schema:'chuncha-merchant-v1',facts:facts()},null,2)],{type:'application/json'});
    const url=URL.createObjectURL(blob), a=document.createElement('a'); a.href=url;
    a.download=`商家资料-${Date.now()}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    status('已下载商家资料，可为不同客户分别保存。文件不包含 API Key。');
  };
  el('loadMerchant').onchange=async()=>{
    const file=el('loadMerchant').files[0]; if(!file)return;
    try{
      if(el('submit').disabled || el('composeButton').disabled || el('promoSubmit').disabled)throw Error('当前任务正在处理，请完成后再切换商家。');
      if(file.size>50000)throw Error('资料文件过大，请选择工作台导出的 JSON。');
      const data=JSON.parse(await file.text());
      if(data.schema!=='chuncha-merchant-v1'||!data.facts||typeof data.facts!=='object')throw Error('不是有效的商家资料文件。');
      const values={};
      for(const [id,label] of Object.entries(fields)){
        const value=data.facts[label]??'';
        if(typeof value!=='string'||value.length>500)throw Error('资料字段格式不正确。');
        if(el(id).tagName==='SELECT'&& ![...el(id).options].some(o=>o.value===value))throw Error('资料的行业或身份不受支持。');
        values[id]=value;
      }
      for(const [id,value] of Object.entries(values))el(id).value=value;
      el('prompt').value='';el('prompt').dispatchEvent(new Event('input',{bubbles:true}));
      for(const id of ['writingSource','writingSpeech','writingDirection','writingBrief','writingTopic','writingGoal'])el(id).value='';
      el('writingSpeech').dispatchEvent(new Event('input',{bubbles:true}));
      el('composeUpload').value='';el('realClips').value='';el('composeSource').value='upload';
      for(const id of ['photo','voice']){el(id).value='';el(id).dispatchEvent(new Event('change'));}
      el('recAgain').click();
      el('video').removeAttribute('src');el('video').classList.remove('ready');el('empty').style.display='';
      el('download').removeAttribute('href');el('download').classList.add('disabled');
      el('merchantDownloads').hidden=true;el('merchantVideo').hidden=true;
      el('composeSource').dispatchEvent(new Event('change'));renderClips();industry();checks();
      status('商家资料已载入，旧文案、人物照片、声音和实拍选择已清空，请为这位客户重新选择素材。');
    }catch(e){status(e.message);}
    el('loadMerchant').value='';
  };
  function renderClips(){
    el('realClipList').textContent=[...el('realClips').files].map((f,i)=>`${i+1}. ${f.name}`).join(' → ');
    const start=Number(el('insertStart').value),duration=Number(el('shotDuration').value),n=el('realClips').files.length;
    el('editPlan').textContent=n?`预览顺序：人物 0～${start} 秒 → ${n} 段实拍共 ${+(duration*n).toFixed(2)} 秒 → 第 ${+(start+duration*n).toFixed(2)} 秒起回到人物。`: '选择实拍素材后，这里显示镜头顺序。';
    checks();
  }
  ['realClips','insertStart','shotDuration'].forEach(id=>el(id).addEventListener('change',renderClips));
  el('composeSource').onchange=()=>{el('composeUploadField').hidden=el('composeSource').value==='generated';};
  new MutationObserver(checks).observe(el('video'),{attributes:true,attributeFilter:['src']});
  el('composeForm').onsubmit=async event=>{
    event.preventDefault();const button=el('composeButton');
    try{
      const files=[...el('realClips').files],data=new FormData();
      if(!files.length||files.length>3)throw Error('请选择 1～3 段实拍视频。');
      if(el('composeSource').value==='upload'){
        const source=el('composeUpload').files[0];if(!source)throw Error('请上传一段含声音的口播视频。');data.set('source',source);
      }else{
        const src=el('video').getAttribute('src')||'';
        if(!/^\/results\/[^/]+\.mp4$/.test(src))throw Error('上方尚无可用生成结果，可改为上传已有口播。');
        data.set('source_name',decodeURIComponent(src.split('/').pop()));
      }
      files.forEach((f,i)=>data.set(`clip${i}`,f));
      const bytes=[...data.values()].reduce((sum,v)=>sum+(v instanceof File?v.size:0),0);
      if(bytes>345*1024*1024)throw Error('素材合计超过 345 MB，请先剪短或压缩再上传。');
      data.set('insert_start',el('insertStart').value);data.set('shot_duration',el('shotDuration').value);
      data.set('merchant_facts',JSON.stringify(facts()));
      button.disabled=true;el('composeStatus').textContent='正在上传并开始本机合成…';
      el('merchantDownloads').hidden=true;el('merchantVideo').hidden=true;checks();
      const response=await fetch('/api/merchant/compose',{method:'POST',body:data});
      const result=await response.json();if(!response.ok||!result.ok)throw Error(result.message||'提交失败');
      monitor(result.job_id);
    }catch(e){el('composeStatus').textContent=e.message;button.disabled=false;}
  };
  async function monitor(id){
    try{
      const r=await fetch('/api/status/'+encodeURIComponent(id),{cache:'no-store'});
      if(!r.ok)throw Error('读取合成状态失败');
      const j=await r.json();el('composeStatus').textContent=`${j.progress||0}% · ${j.message||'处理中'}`;
      if(j.status==='failed'||j.status==='unknown')throw Error(j.message||'任务已失效');
      if(j.status==='completed'){
        el('merchantVideo').src=j.preview_url;el('merchantVideo').hidden=false;
        el('merchantDownload').href=j.download_url;el('merchantPackage').href=j.package_url;
        el('merchantDownloads').hidden=false;el('composeButton').disabled=false;
        el('composeStatus').textContent=j.message+(j.saved_path?' 已保存到：'+j.saved_path:'');
        return;
      }
      setTimeout(()=>monitor(id),1500);
    }catch(e){el('composeStatus').textContent=e.message+'。请检查本机服务；不要立即重复提交。';el('composeButton').disabled=false;}
  }
})();
