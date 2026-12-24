(() => {
  'use strict';
  const button=document.getElementById('switchWorkbench'),status=document.getElementById('switchStatus');
  button.addEventListener('click',async()=>{
    if(button.disabled)return;
    button.disabled=true;status.textContent='正在退出客户登录…';
    try{
      const response=await fetch('/api/customer/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      const data=await response.json();
      if(!response.ok||!data.ok)throw new Error(data.message||'退出未完成，请重试。');
      location.replace('/');
    }catch(error){
      status.textContent=error.message||'暂时无法连接后台，请检查工作台是否正在运行后重试。';
      button.disabled=false;
    }
  });
})();
