/* Merchant profiles and category pools; all media remains owner-scoped on the server. */
(() => {
'use strict';
const $=id=>document.getElementById(id),bridge=window.FangxinPromoBridge;if(!bridge)return;
const root=document.createElement('section');root.id='promoStudioGuide';root.className='promo-studio-guide';
root.innerHTML=`<div class="studio-heading"><h2>门店与宣传目的</h2><button id="openPromoLibrary" type="button">选择与管理门店素材</button></div><div class="studio-columns"><label>所属门店<select id="studioMerchant"><option value="">本次填写，暂不使用档案</option></select></label><label>宣传目的<select id="studioStrategy"><option value="visit">到店引流</option><option value="product">产品介绍</option><option value="offer">团购 / 活动</option><option value="story">老板故事</option><option value="service">服务展示</option></select></label></div><p id="studioStrategyHint" class="hint"></p><div class="studio-action-row"><button id="studioArrange" type="button">按宣传目的排列素材</button></div><p id="studioStatus" class="hint" role="status"></p>`;
$('promoClipPreviews').after(root);
const pack=document.createElement('section');pack.id='promoPackaging';pack.className='promo-packaging';
pack.innerHTML=`<header class="studio-heading"><h2>标题与字幕样式</h2><button id="studioRecommendLook" type="button" disabled>✦ 智能推荐</button></header>
<div id="studioTitleFieldsSlot"></div>
<label>标题样式<select id="studioTemplate"><option value="">简洁清晰 · 原片字幕</option></select></label>
<section id="studioTitleType" hidden>
  <div class="studio-heading"><h3>标题字体与大小</h3><button id="studioResetTitleType" type="button">恢复样式字号和字体</button></div>
  <div class="studio-columns">
    <div><label>主标题字体<select id="studioMainTitleFont"></select></label>
      <label>主标题大小<input id="studioMainTitleSize" type="range" min="24" max="110" step="1"><output id="studioMainTitleSizeValue"></output></label></div>
    <div><label>副标题字体<select id="studioSecondTitleFont"></select></label>
      <label>副标题大小<input id="studioSecondTitleSize" type="range" min="24" max="110" step="1"><output id="studioSecondTitleSizeValue"></output></label></div>
  </div>
</section>
<section id="studioCaptionLook" hidden aria-labelledby="studioCaptionHeading">
  <header class="studio-heading"><h3 id="studioCaptionHeading">旁白字幕</h3><button id="studioFollowTitle" type="button">跟随标题样式</button></header>
  <div class="studio-caption-layout">
    <div class="studio-caption-controls">
      <label>字体<select id="studioCaptionFont"></select></label>
      <div id="studioCaptionColors" class="studio-caption-colors" role="group" aria-label="字幕配色"></div>
      <details><summary>自定义字幕</summary><div class="studio-caption-custom">
        <label>字号<input id="studioCaptionSize" type="range" min="28" max="60" step="1" value="40"><output id="studioCaptionSizeValue"></output></label>
        <label>文字颜色<input id="studioCaptionFill" type="color" value="#ffffff"></label>
        <label>描边颜色<input id="studioCaptionStroke" type="color" value="#101813"></label>
      </div></details>
    </div>
    <div class="studio-caption-demo"><small>自定义字幕预览</small><strong id="studioCaptionSample">走，带你看看这家店</strong></div>
  </div>
  <p id="studioCaptionRecommendation" class="hint" role="status"></p>
</section>`;
$('promoCaptionPanel').before(pack);
const syncStyleCards=window.FangxinCreativePresets.deck({select:$('studioTemplate'),kind:'style',title:'标题与字幕预览',max:14});
const modal=document.createElement('dialog');modal.className='app-dialog promo-library-dialog';modal.id='promoLibraryDialog';
modal.innerHTML=`<div class="dialog-top"><div><small>每家门店独立保存</small><h2>门店资料与素材库</h2></div><button id="closePromoLibrary" class="icon-button" aria-label="关闭门店素材库" type="button">×</button></div><p id="studioLibraryStatus" role="status"></p><div class="promo-library-layout"><section class="merchant-form"><label>已有门店<select id="libraryMerchant"><option value="">＋ 新建门店档案</option></select></label><label>准确门店名称<input id="libraryName" maxlength="100" placeholder="顾客能在招牌上看到的名字"></label><label>行业<input id="libraryIndustry" maxlength="80" placeholder="例如：餐饮 / 酒店 / 美业"></label><label>已核实的特色与卖点<textarea id="libraryFacts" maxlength="1400" rows="3" placeholder="真实商品、环境、服务内容"></textarea></label><label>地址（可选）<input id="libraryAddress" maxlength="200"></label><label>活动条件（没有就留空）<textarea id="libraryOffer" maxlength="300" rows="2" placeholder="真实价格、使用时间与限制"></textarea></label><button id="saveStudioMerchant" type="button" class="primary">保存并用于本次作品</button><details><summary>把本次视频保存到这家门店</summary><p class="hint">先在作品中上传视频。为每段选择类别，今后从库里选即可。</p><div id="studioCurrentClips"></div><label class="check"><input id="studioMediaConsent" type="checkbox">我有权保存和使用这些门店素材</label><button id="storeStudioClips" type="button">保存本次素材到库</button></details></section><section><div class="studio-filter"><label>素材类别<select id="studioCategory"><option value="">全部类别</option></select></label><label class="check"><input id="studioRemoved" type="checkbox">查看已移除</label><button id="studioRefresh" type="button">刷新</button></div><p id="studioLibraryHint" class="hint">先选门店；每条作品最多选6段，源视频不会覆盖。</p><div id="studioMediaGrid" class="studio-media-grid"></div><button id="useStudioClips" class="primary" type="button">将选中素材加入当前作品</button></section></div>`;
document.body.append(modal);
let merchants=[],items=[],strategies=[],categories=[],selected=new Set(),busy=false,locked=false,generation=0,pendingTemplate='';
const defaultLook={font:'sans-bold',size:40,fill:'#ffffff',stroke:'#101813'};
const captionColors=[
  ['白字黑边','#ffffff','#101813'],['暖黄黑边','#ffe267','#241905'],['湖蓝深边','#8cdbff','#142734'],
  ['朱红白边','#cf242b','#ffffff'],['黑字白边','#121715','#ffffff'],['薄荷绿深边','#a5ffc9','#13342b'],
  ['樱粉深边','#ffb0cb','#3e1830'],['白字深蓝边','#ffffff','#182a65']
];
const loadedFonts=new Map(), captionFonts=new Map(), titleStyles=new Map(), titleFonts=new Map();
const titleRows=[['Main','main'],['Second','second']];
let currentLook=null, titleLook=null;
const apiRoot='/api/creator/promo-library';
const say=(s,inside=false)=>$(inside?'studioLibraryStatus':'studioStatus').textContent=s;
const option=(value,label)=>new Option(label,value);
const node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
async function api(path,p){const r=await fetch(apiRoot+path,p===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});const j=await r.json();if(!r.ok||!j.ok)throw Error(j.message||'素材库暂时不可用，请重试。');return j;}
async function safe(fn,writesProject=false){if(busy||locked)return;busy=true;setDisabled();try{if(writesProject)await bridge.withProjectLock(fn);else await fn(()=>{});}catch(e){say(e.message,modal.open);}finally{busy=false;setDisabled();}}
function setDisabled(){root.querySelectorAll('button,select').forEach(e=>e.disabled=busy||locked);pack.querySelectorAll('input,select,button').forEach(e=>e.disabled=locked);$('studioRecommendLook').disabled=locked||!captionFonts.size;syncStyleCards();modal.querySelectorAll('button,input,textarea,select').forEach(e=>e.disabled=busy||locked||e.dataset.removed==='true');$('closePromoLibrary').disabled=false;}
function validLook(raw){
  if(!raw||!['sans','sans-bold','serif','serif-heavy'].includes(raw.font) ||
    !Number.isInteger(raw.size)||raw.size<28||raw.size>60 ||
    ![raw.fill,raw.stroke].every(value=>typeof value==='string'&&/^#[0-9a-f]{6}$/i.test(value)))return null;
  return {font:raw.font,size:raw.size,fill:raw.fill.toLowerCase(),stroke:raw.stroke.toLowerCase()};
}
function paintLook(){
  const look=currentLook||defaultLook,sample=$('studioCaptionSample');
  $('studioCaptionFont').value=look.font;
  $('studioCaptionSize').value=look.size;
  $('studioCaptionSizeValue').value=(look.size/10).toFixed(1)+'% 画面高度';
  $('studioCaptionFill').value=look.fill;
  $('studioCaptionStroke').value=look.stroke;
  $('studioFollowTitle').setAttribute('aria-pressed',String(!currentLook));
  const label=$('naturalVoiceText').value.trim().split(/\r?\n/)[0];
  sample.textContent=label?Array.from(label).slice(0,18).join(''):'走，带你看看这家店';
  sample.style.setProperty('--sample-fill',look.fill);
  sample.style.setProperty('--sample-stroke',look.stroke);
  sample.style.fontSize=(look.size*.53)+'px';
  const font=captionFonts.get(look.font);
  sample.style.fontFamily=look.font.startsWith('serif')?'SimSun,serif':'Microsoft YaHei,sans-serif';
  sample.style.fontWeight=font?.bold?'700':'500';
  previewFont(sample,currentLook&&font?look.font:'',font?.bold?700:500);
  for(const button of $('studioCaptionColors').children){
    button.setAttribute('aria-pressed',String(!!currentLook&&button.dataset.colors===look.fill+look.stroke));
  }
}
function previewFont(element,id,weight){
  element.dataset.previewFont=id;
  if(!id||!window.FontFace)return;
  const key=id+'-'+weight;
  if(!loadedFonts.has(key)){
    const family='DesktopCaption-'+key;
    const fontUrl='/api/creator/caption-font/'+id+'?v=otf1';
    const face=new FontFace(family,'url('+(window.CustomerStudio?.urlFor(fontUrl)||fontUrl)+')',{weight:String(weight)});
    loadedFonts.set(key,face.load().then(loaded=>{document.fonts.add(loaded);return family;}).catch(()=>null));
  }
  loadedFonts.get(key).then(family=>{if(family&&element.dataset.previewFont===id)element.style.fontFamily='"'+family+'"';});
}
function defaultTitleLook(style){
  const main=Math.round((style.size||.049)*1000);
  if(style.secondary_scale)return {main_font:'puhui-heavy',second_font:'puhui-bold',main_size:main,second_size:Math.round(main*style.secondary_scale)};
  const font=(style.font||'').includes('Serif')?'serif-heavy':'sans-bold';
  return {main_font:font,second_font:font,main_size:main,second_size:main};
}
function validTitleLook(look){
  if(!look)return null;
  for(const [label,key] of titleRows){
    if(!['puhui-heavy','puhui-bold','sans-bold','serif-heavy'].includes(look[key+'_font']))return null;
    const size=look[key+'_size'];
    if(!Number.isInteger(size)||size<24||size>110)return null;
  }
  return {main_font:look.main_font,second_font:look.second_font,main_size:look.main_size,second_size:look.second_size};
}
function paintTitle(){
  const style=titleStyles.get(pendingTemplate)?.title||{};
  const head=$('studioMainTitleDemo'),sub=$('studioSecondTitleDemo');
  head.textContent=$('studioTitle').value.trim();
  sub.textContent=$('studioSubtitle').value.trim();
  head.hidden=!head.textContent;
  sub.hidden=!sub.textContent;
  $('promoTitleEmpty').hidden=!!(head.textContent||sub.textContent);
  head.style.color=style.c1||'#fff';
  sub.style.color=style.c2||'#ffe36f';
  const type=titleLook||defaultTitleLook(style);
  for(const [label,key] of titleRows){
    const font=type[key+'_font'],size=type[key+'_size'],element=$('studio'+label+'TitleDemo');
    const weight=titleFonts.get(font)?.weight||700;
    $('studio'+label+'TitleFont').value=font;
    $('studio'+label+'TitleSize').value=size;
    $('studio'+label+'TitleSizeValue').value=(size/10).toFixed(1)+'%';
    element.style.fontFamily=font.startsWith('serif')?'SimSun,serif':'Microsoft YaHei,sans-serif';
    element.style.fontWeight=String(weight);element.style.fontSize=(size*.43)+'px';
    element.style.setProperty('--title-outline',style.stroke||'#171711');
    previewFont(element,titleFonts.has(font)?font:'',weight);
  }
}
function updateTitleLook(look){
  if(locked)return;
  const value=validTitleLook(look);
  if(JSON.stringify(titleLook)===JSON.stringify(value)){
    if(!value)window.StudioShell.toast('标题已经使用当前样式的默认字体和字号。');
    return;
  }
  titleLook=value;
  paintTitle();
  bridge.packagingChanged();
}
for(const [label] of titleRows){
  for(const field of ['Font','Size'])
    $('studio'+label+'Title'+field).oninput=()=>updateTitleLook({
      main_font:$('studioMainTitleFont').value,second_font:$('studioSecondTitleFont').value,
      main_size:Number($('studioMainTitleSize').value),second_size:Number($('studioSecondTitleSize').value)
    });
}
$('studioResetTitleType').onclick=()=>updateTitleLook(null);
function updateLook(next){
  if(locked)return;
  const value=validLook(next);
  if(JSON.stringify(currentLook)===JSON.stringify(value)){
    $('studioCaptionRecommendation').textContent=value?'已选用这款字幕样式。':'字幕已跟随标题样式。';
    return;
  }
  currentLook=value;
  $('studioCaptionRecommendation').textContent='';
  paintLook();
  bridge.packagingChanged();
}
for(const [name,fill,stroke] of captionColors){
  const button=node('button','字');button.type='button';button.title=name;button.setAttribute('aria-label',name);
  button.dataset.colors=fill+stroke;
  button.style.setProperty('--sample-fill',fill);button.style.setProperty('--sample-stroke',stroke);
  button.onclick=()=>updateLook({...(currentLook||defaultLook),fill,stroke});
  $('studioCaptionColors').append(button);
}
$('studioFollowTitle').onclick=()=>updateLook(null);
for(const id of ['studioCaptionFont','studioCaptionSize','studioCaptionFill','studioCaptionStroke']){
  $(id).oninput=()=>updateLook({font:$('studioCaptionFont').value,size:Number($('studioCaptionSize').value),
    fill:$('studioCaptionFill').value,stroke:$('studioCaptionStroke').value});
}
$('studioRecommendLook').onclick=()=>{
  if(locked||!captionFonts.size)return;
  const strategy=bridge.snapshot().strategy;
  const recommendation={
    visit:['wg-shop-clean','sans-bold',0], product:['wg-shop-offer','sans-bold',0],
    offer:['wg-shop-offer','sans-bold',1], story:['wg-shop-story','serif',0], service:['wg-shop-clean','sans',0]
  }[strategy]||['wg-shop-clean','sans-bold',0];
  const [template,font,color]=recommendation,[name,fill,stroke]=captionColors[color];
  if(pendingTemplate!==template&&[...$('studioTemplate').options].some(item=>item.value===template)){
    $('studioTemplate').value=template;
    $('studioTemplate').dispatchEvent(new Event('input',{bubbles:true}));
  }
  updateLook({font:captionFonts.has(font)?font:captionFonts.keys().next().value,size:$('promoRatio').value==='16:9'?44:40,fill,stroke});
  $('studioCaptionRecommendation').textContent='已按「'+($('studioStrategy').selectedOptions[0]?.textContent||'到店引流')+'」推荐 '+$('studioTemplate').selectedOptions[0].textContent+' 搭配'+name+'字幕。';
};
function categoryLabel(id){return categories.find(c=>c.id===id)?.name||id;}
function categorySelect(value){const s=node('select');categories.forEach(c=>s.append(option(c.id,c.name)));s.value=value||'other';return s;}
function drawMerchants(){const current=bridge.snapshot().merchantId,editing=$('libraryMerchant').value;for(const [id,empty]of [['studioMerchant','本次填写，暂不使用档案'],['libraryMerchant','＋ 新建门店档案']]){const s=$(id);s.replaceChildren(option('',empty));merchants.filter(m=>m.status!=='removed'&&!m.removed).forEach(m=>s.append(option(m.id,m.name)));s.value=id==='studioMerchant'?current:editing;}}
function refreshGuide(){
  const snap=bridge.snapshot(), merchant=merchants.find(item=>item.id===snap.merchantId);
  window.FangxinShootGuide?.update($('studioStrategyHint'),snap.strategy,merchant?.industry||'',snap.clips.map(item=>item.category),snap.projectId||snap.merchantId);
}
function checkMerchantFootage(target){
  const snap=bridge.snapshot();
  const otherShop=snap.clips.some(clip=>clip.libraryId && (items.find(item=>item.id===clip.libraryId)?.merchant_id||snap.merchantId)!==target);
  if(otherShop || (snap.clips.length && snap.merchantId && snap.merchantId!==target))
    throw Error('当前作品已有另一家门店的画面。请新建宣传片，或先移除原门店镜头，再切换门店。');
}
function strategyHint(){const s=strategies.find(x=>x.id===$('studioStrategy').value);$('studioStrategyHint').textContent=s?`${s.description||''} 画面建议：${(s.shot_roles||[]).map(r=>r.label||r.role).join(' → ')}`:'选择宣传目的后，推荐稿会围绕这个目的写；活动信息仍需真实填写。';refreshGuide();}
function fillMerchant(id){const m=merchants.find(m=>m.id===id);$('libraryMerchant').value=m?.id||'';for(const [id,key]of [['libraryName','name'],['libraryIndustry','industry'],['libraryFacts','facts'],['libraryAddress','address'],['libraryOffer','offer_conditions']])$(id).value=m?.[key]||'';}
function currentClips(){const list=$('studioCurrentClips');list.replaceChildren();bridge.snapshot().clips.forEach((c,i)=>{const row=node('label',c.name);const s=categorySelect(c.category);s.dataset.clipIndex=String(i);row.append(s);list.append(row);});if(!list.childElementCount)list.append(node('p','本次作品还没有视频，请返回先上传。'));}
function drawMedia(){const grid=$('studioMediaGrid');grid.replaceChildren();const merchant=$('libraryMerchant').value,filter=$('studioCategory').value;const rows=items.filter(i=>i.merchant_id===merchant&&(!filter||i.category===filter)&&($('studioRemoved').checked||i.status!=='removed'));if(!merchant){grid.append(node('p','先创建或选择一家门店。'));return;}if(!rows.length){grid.append(node('p','这个类别还没有素材，可从左侧保存本次视频。'));return;}for(const item of rows){const card=node('article');card.className='studio-media-card';const label=node('label'),check=node('input');check.type='checkbox';check.checked=selected.has(item.id);check.dataset.removed=String(item.status==='removed');check.disabled=busy||locked||item.status==='removed';check.setAttribute('aria-label','选择素材 '+item.name);check.onchange=()=>{check.checked?selected.add(item.id):selected.delete(item.id);};label.append(check,node('strong',item.name));card.append(label);if(item.status!=='removed'){const v=node('video');v.controls=true;v.playsInline=true;v.preload='metadata';v.src=window.WorkbenchMediaPlayback.previewUrl(item.url||item.media_url);card.append(v);}card.append(node('small',`${Number(item.duration||0).toFixed(1)}秒 · ${categoryLabel(item.category)}`));const select=categorySelect(item.category);select.setAttribute('aria-label','素材类别 '+item.name);select.dataset.removed=String(item.status==='removed');select.disabled=busy||locked||item.status==='removed';select.onchange=()=>safe(async()=>{await api('/update',{id:item.id,category:select.value});item.category=select.value;drawMedia();});card.append(select);const action=node('button',item.status==='removed'?'恢复素材':'移出素材库');action.type='button';action.disabled=busy||locked;action.onclick=()=>safe(async()=>{await api(item.status==='removed'?'/restore':'/remove',{id:item.id});selected.delete(item.id);await load();say('已更新。原作品引用和文件保留。',true);});card.append(action);grid.append(card);}}
async function load(){const ticket=++generation;const j=await api('/list?include_removed=1');if(ticket!==generation)return;merchants=j.merchants||[];items=j.items||[];categories=j.categories||[];strategies=j.strategies||[];drawMerchants();const prev=$('studioCategory').value;$('studioCategory').replaceChildren(option('','全部类别'));categories.forEach(c=>$('studioCategory').append(option(c.id,c.name)));$('studioCategory').value=prev;strategyHint();drawMedia();currentClips();}
async function open(){if(bridge.snapshot().busy)throw Error('请等当前制作完成。');selected.clear();if(!modal.open)modal.showModal();say('',true);await load();fillMerchant(bridge.snapshot().merchantId);drawMedia();currentClips();}
$('openPromoLibrary').onclick=()=>safe(open);$('closePromoLibrary').onclick=()=>modal.close();modal.addEventListener('close',()=>modal.querySelectorAll('video').forEach(v=>v.pause()));
$('studioMerchant').onchange=()=>{
  const m=merchants.find(x=>x.id===$('studioMerchant').value);
  try {checkMerchantFootage(m?.id||'');bridge.applyMerchant(m||null);refreshGuide();say(m?'已带入门店资料。':'本次按手动资料制作。');}
  catch(e){drawMerchants();say(e.message);}
};
$('studioStrategy').onchange=()=>{bridge.setStrategy($('studioStrategy').value);strategyHint();};
$('studioArrange').onclick=()=>{const s=strategies.find(x=>x.id===$('studioStrategy').value);bridge.sortByCategories((s?.shot_roles||[]).map(x=>x.category));};
$('libraryMerchant').onchange=()=>{fillMerchant($('libraryMerchant').value);selected.clear();drawMedia();};
$('studioCategory').onchange=$('studioRemoved').onchange=drawMedia;$('studioRefresh').onclick=()=>safe(load);
$('saveStudioMerchant').onclick=()=>safe(async guard=>{const p={id:$('libraryMerchant').value||undefined,name:$('libraryName').value.trim(),industry:$('libraryIndustry').value.trim(),facts:$('libraryFacts').value.trim(),address:$('libraryAddress').value.trim(),offer_conditions:$('libraryOffer').value.trim()};checkMerchantFootage(p.id||'');const j=await api('/merchant/save',p);guard();bridge.applyMerchant(j.merchant);await bridge.save();guard();await load();guard();fillMerchant(j.merchant.id);drawMedia();say('门店档案及本次作品已保存。',true);},true);
$('storeStudioClips').onclick=()=>safe(async guard=>{const merchant_id=$('libraryMerchant').value;if(!merchant_id)throw Error('请先保存或选择门店档案。');if(!$('studioMediaConsent').checked)throw Error('请确认这些素材可保存并用于该门店。');checkMerchantFootage(merchant_id);const cats=[...$('studioCurrentClips').querySelectorAll('select')].map(s=>s.value);const snap=await bridge.save();guard();if(!snap.clips.length)throw Error('请先上传本次视频。');let savedCount=0;for(const[c,i]of snap.clips.map((c,i)=>[c,i])){let result=await api('/register',{merchant_id,name:c.name,category:cats[i]||'other',source:c.url,consent:true});guard();if(result.item.category!==(cats[i]||'other')){result=await api('/update',{id:result.item.id,category:cats[i]||'other'});guard();}bridge.registerClips([{key:c.key,item:result.item,category:cats[i]}]);await bridge.save();guard();savedCount++;}await load();guard();say('已保存'+savedCount+'段视频，作品也已记住素材类别和库引用。',true);},true);
$('useStudioClips').onclick=()=>safe(async guard=>{if(!selected.size)throw Error('先勾选需要使用的视频。');const m=merchants.find(x=>x.id===$('libraryMerchant').value);checkMerchantFootage(m?.id||'');const j=await api('/use',{ids:[...selected]});guard();await bridge.addClips(j.items);guard();if(m)bridge.applyMerchant(m);await bridge.save();guard();modal.close();drawMerchants();say('已从素材库加入画面并保存作品，请核对排列与旁白。');},true);
for(const id of ['studioTitle','studioSubtitle','studioTemplate'])$(id).addEventListener('input',()=>{if(id==='studioTemplate')pendingTemplate=$('studioTemplate').value;paintTitle();bridge.packagingChanged();});
function rememberShop(entry){
  merchants=[entry,...merchants.filter(m=>m.id!==entry.id)];
  drawMerchants();refreshGuide();
}
window.FangxinPromoStudio={refreshGuide,rememberShop,
  packaging:()=>({title:$('studioTitle').value.trim(),subtitle:$('studioSubtitle').value.trim(),template:pendingTemplate,...(currentLook?{caption_look:currentLook}:{}),...(titleLook?{title_look:titleLook}:{})}),
  getState:()=>({promo_title:$('studioTitle').value,promo_subtitle:$('studioSubtitle').value,promo_template:pendingTemplate,promo_caption_look:currentLook?JSON.stringify(currentLook):'',promo_title_look:titleLook?JSON.stringify(titleLook):''}),
  restore(s){$('studioTitle').value=s.promo_title||'';$('studioSubtitle').value=s.promo_subtitle||'';pendingTemplate=s.promo_template||'';$('studioTemplate').value=pendingTemplate;syncStyleCards();$('studioStrategy').value=s.promo_strategy||'visit';try{currentLook=validLook(JSON.parse(s.promo_caption_look||'null'));}catch{currentLook=null;}try{titleLook=validTitleLook(JSON.parse(s.promo_title_look||'null'));}catch{titleLook=null;}$('studioCaptionRecommendation').textContent='';paintLook();paintTitle();drawMerchants();strategyHint();},
  setLocked(value){
    locked=value;
    for(const field of [$('studioTitle'),$('studioSubtitle')])field.disabled=value;
    setDisabled();
  }
};
async function init(){const r=await fetch('/api/creator/options'),j=await r.json();for(const t of j.templates||[]){titleStyles.set(t.id,t);$('studioTemplate').append(option(t.id,t.name));}if(pendingTemplate&&![...$('studioTemplate').options].some(o=>o.value===pendingTemplate))$('studioTemplate').append(option(pendingTemplate,'已保存风格（请核对是否仍可用）'));$('studioTemplate').value=pendingTemplate;
  for(const font of j.caption_fonts||[]){captionFonts.set(font.id,font);$('studioCaptionFont').append(option(font.id,font.name));}
  for(const font of j.title_fonts||[]){titleFonts.set(font.id,font);for(const [label] of titleRows)$('studio'+label+'TitleFont').append(option(font.id,font.name));}
  $('studioTitleType').hidden=!titleFonts.size;
  $('studioCaptionLook').hidden=!captionFonts.size;
  setDisabled();paintLook();paintTitle();await load();
}
refreshGuide();
init().catch(e=>say('素材库暂时未就绪：'+e.message));
})();
