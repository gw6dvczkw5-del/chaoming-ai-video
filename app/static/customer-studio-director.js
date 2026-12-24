/* Customer director plans use the customer queue. Adoption is an edit only;
   generating voice and video remain separately confirmed studio operations. */
(() => {
  'use strict';
  const prefix='/api/creator/promo-director/';
  const response=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
  const $=id=>document.getElementById(id);
  const keyOf=(ctx,token)=>'customerStudio:'+ctx.account+':director:'+token;
  async function route(path,init,ctx){
    if(!path.startsWith(prefix))return null;
    const action=path.slice(prefix.length);
    let recoverable=false;
    try{
      if(!['plan','status'].includes(action))throw Error('请先采用分镜，在剪辑页面选择配音和生成成片。');
      const {request_id,ids,shop_id,audience,goal,seconds}=JSON.parse(init.body);
      if(!/^[a-f0-9]{32}$/.test(request_id))throw Error('请重新选择本店素材。');
      const jobs=window.CustomerStudioJobs,key=keyOf(ctx,request_id),alias='director-'+request_id;
      if(action==='plan'&&!localStorage.getItem(key)){
        const selection=window.FangxinShopFlow.directorSelection();
        if(shop_id!==selection.shop_id||ids.join()!==selection.ids.join())
          throw Error('所选实拍有变化，请重新核对。');
        window.FangxinShopFlow.checkDirector();
        const project=ctx.project()||await ctx.ensureProject();
        localStorage.setItem(key,JSON.stringify({shop_id,ids,project,name:selection.name}));
        try{
          await jobs.submit(ctx,'script',{studio_action:'director',project,shop_id,ids,audience,goal,seconds},
                            {alias,label:'智能导演 · 挑选镜头、安排旁白与标题'});
          recoverable=true;
        }catch(e){
          if(e.status===502)recoverable=true;
          else localStorage.removeItem(key);
          throw e;
        }finally{
          // Closing the dialog mid-submit must not lose a paid job. Cancelling
          // the quote, on the other hand, leaves the previous plan untouched.
          if(recoverable)localStorage.setItem('studio:director:'+ctx.account+':'+shop_id,request_id);
        }
      }
      const meta=JSON.parse(localStorage.getItem(key)||'null');
      if(!meta)throw Error('暂无本次分镜，请重新选择本店素材。');
      recoverable=true;
      const job=await jobs.status(ctx,alias);
      if(job.project&&job.project!==meta.project)throw Error('分镜和作品不匹配，请核对制作记录。');
      const ready=job.status==='completed';
      if(ready&&(job.result.studio_action!=='director'||job.result.shop_id!==meta.shop_id))
        throw Error('请选择同一家门店的方案。');
      return response({ok:true,request_id,shop_id:meta.shop_id,ids:meta.ids,brief:{name:meta.name},
                       status:ready?'ready':job.status==='failed'?'failed':'planning',progress:job.progress||0,
                       message:job.message||'正在查看实拍',...(ready?job.result:{})});
    }catch(e){return response({ok:false,recoverable,message:e.message||'分镜读取失败，请稍后查询。'},e.status||422);}
  }

  function allocation(lines,seconds){
    // Allocate in hundredths of a second. Do not extend a shot outside the
    // inspected window even when the brief asks for a longer cut.
    const caps=lines.map(row=>Math.floor(row.source_end*100+1e-6)-Math.ceil(row.source_start*100-1e-6));
    if(caps.some(n=>!Number.isInteger(n)||n<50))throw Error('实拍区间无效，请重新选择素材。');
    const weights=lines.map(row=>Math.max(1,row.text.length+4*row.pause));
    const total=Math.min(seconds*100,caps.reduce((a,b)=>a+b,0));
    const ticks=lines.map(()=>50);
    let left=total-50*lines.length;
    while(left-->0){
      let best=-1;
      for(let i=0;i<ticks.length;++i){
        if(ticks[i]<caps[i]&&(best===-1||weights[i]/ticks[i]>weights[best]/ticks[best]))best=i;
      }
      if(best===-1)break;
      ticks[best]++;
    }
    return ticks.map((n,i)=>{
      const start=Math.ceil(lines[i].source_start*100-1e-6);
      const offset=Math.round((caps[i]-n)*({early:0,middle:.5,late:1}[lines[i].focus]??.5));
      return {sourceStart:(start+offset)/100,duration:n/100};
    });
  }

  async function adopt(data,{title,subtitle,edits}){
    const flow=window.FangxinShopFlow,selection=flow.directorSelection();
    if(data.shop_id!==selection.shop_id||data.ids.join()!==selection.ids.join())
      throw Error('门店或素材已变化，请重新选择本店实拍。');
    const lines=data.plan.lines.map((line,i)=>({...line,text:edits[i].text.trim(),focus:edits[i].focus}));
    if(!lines.some(line=>line.text))throw Error('请保留至少一句旁白。');
    const times=allocation(lines,data.brief.seconds);
    const assignments=lines.map((line,i)=>({
      shot:i+1,libraryId:data.ids[line.clip],sourceDuration:data.durations[line.clip],
      narration:line.text,visual:line.label,reviewed:true,verified:true,...times[i]
    }));
    const guide={id:data.request_id,shop_id:data.shop_id,shot_count:lines.length,
      items:lines.map((line,i)=>({shot:i+1,role:line.label,narration:line.text}))};
    const currentTitle=$('studioTitle').value.trim(), currentSub=$('studioSubtitle').value.trim();
    if(((currentTitle&&currentTitle!==title)||(currentSub&&currentSub!==subtitle))&&
        !window.confirm('要用本次分镜的主副标题替换当前标题吗？取消会保留当前作品。'))return false;
    await flow.adoptDirector({guide,assignments,director:{title,subtitle,goal:data.brief.goal}});
    return true;
  }
  window.CustomerStudioDirector={route,adopt};
})();
