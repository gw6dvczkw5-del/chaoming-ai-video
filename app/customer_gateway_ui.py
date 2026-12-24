"""Public login and the authenticated legacy history page, separate from the local operator UI."""
import re

from customer_store import Error

LOGIN_FILES = frozenset(('brand.svg', 'cafe.svg', 'customer.css'))
POLICY = {
    'X-Frame-Options': 'DENY',
    'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' blob:; img-src 'self' blob: data:; connect-src 'self' blob:; "
        "object-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
}
LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN" class="wb-ui"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>登录创作空间 · 朝明AI</title>
<link rel="stylesheet" href="/customer-ui/customer.css">
<script defer src="/customer-ui/access.js"></script></head>
<body class="customer-portal"><header class="customer-top"><div class="customer-brand">
<img src="/customer-ui/brand.svg" width="32" height="32" alt="">
<strong>朝明AI</strong><span>商家创作空间</span></div></header>
<main><section class="card login customer-login">
<div class="customer-login-photo"><img src="/customer-ui/cafe.svg"
alt="咖啡师正在制作一杯拉花咖啡" width="800" height="610"><div><h2>实拍宣传片<br>人物口播</h2></div></div>
<div class="customer-login-form"><h1>登录创作空间</h1>
<p class="muted">请输入管理员为你的账号签发的一次性访问码。访问码在签发后 24 小时内有效。</p>
<form id="loginForm" method="post" action="/api/customer/login" autocomplete="off">
<label>一次性访问码<input id="access" type="password" maxlength="100" required autocomplete="off"
spellcheck="false" placeholder="粘贴访问码"></label>
<p id="status" role="status" aria-live="polite"></p><button class="primary">进入我的空间</button>
</form><p class="customer-local-note">登录后可使用 8 小时。退出或过期后，请向管理员领取新码。</p>
</div></section></main></body></html>""".encode()

LOGIN_JS = """'use strict';
document.getElementById('loginForm').addEventListener('submit',async event=>{
  event.preventDefault();
  const button=event.currentTarget.querySelector('button');
  if(button.disabled)return;
  const input=document.getElementById('access'),status=document.getElementById('status');
  const code=input.value.trim();
  input.value='';button.disabled=true;status.className='';status.textContent='正在验证…';
  try{
    const r=await fetch('/api/customer/login',{method:'POST',headers:{'Content-Type':'application/json'},
      cache:'no-store',redirect:'error',body:JSON.stringify({code})});
    const data=await r.json();
    if(!r.ok||!data.ok){status.className='error';status.textContent=data.message;return;}
    location.replace('/customer/studio');
  }catch{
    status.className='error';status.textContent='连接中断。请刷新页面查看是否已登录。';
  }finally{button.disabled=false;}
});""".encode()


def upload_only(page):
    """Link downloads are disabled at the multipart boundary even without JS."""
    page = re.sub(r'<input id="(talkRefLink|shopReferenceLink)"[^>]*>',
                  r'<input id="\1" type="text" disabled readonly placeholder="请在下方上传参考视频文件">', page)
    page = re.sub(r'<textarea id="customerGuideLink".*?</textarea>',
                  '<textarea id="customerGuideLink" disabled readonly placeholder="请上传参考视频文件"></textarea>', page)
    return (page.replace('抖音分享链接或视频直链', '参考视频仅支持上传文件')
                .replace('抖音分享文字或视频直链', '参考视频仅支持上传文件')
                .replace('贴链接或传视频，按它的节奏剪', '上传参考片，按它的节奏剪'))


def _trim(text, start, end, replacement=''):
    """Fail closed if an upstream UI change would restore the local-only forms."""
    begin, sep, tail = text.partition(start)
    _, found, rest = tail.partition(end)
    if not sep or not found:
        raise Error('历史作品页面已更新，请联系管理员检查接入版本。',503)
    return begin + replacement + end + rest


def history_page(static, owner):
    page = (static/'customer.html').read_text(encoding='utf-8')
    page = _trim(page, '<section id="login"', '<div id="workspace"',
                 '<section id="login" hidden><a href="/customer">返回登录</a></section>')
    page = _trim(page, '<a class="switch-space" href="/customer-switch"', '<button id="logout"')
    page = re.sub(r'<button id="walletTestRecharge"[^>]*>.*?</button>', '', page)
    page = re.sub(r'<dialog id="testRechargeDialog".*?</dialog>', '', page, flags=re.S)
    if any(s in page for s in ('初始密码', '/customers', '测试充值', '/customer-switch')):
        raise Error('请联系管理员检查历史作品页面。',503)
    page = page.replace('<head>', '<head><script src="/customer-ui/history.js" data-account="'+owner+'"></script>',1)
    return upload_only(page).encode()


# Prevent an old tab writing as a different customer after a login change.
HISTORY_JS = """(()=>{
  'use strict';
  const account=document.currentScript.dataset.account;
  const check=url=>{const u=new URL(url,location.href);
    return u.origin===location.origin&&u.pathname.startsWith('/api/customer/');};
  const request=window.fetch.bind(window);
  window.fetch=(url,opts={})=>{
    if(!check(url instanceof Request?url.url:url))return request(url,opts);
    const headers=new Headers(opts.headers||(url instanceof Request?url.headers:{}));
    headers.set('X-Studio-Account',account);
    return request(url,{...opts,headers});
  };
  const open=XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open=function(method,url,...args){
    open.call(this,method,url,...args);
    if(check(url))this.setRequestHeader('X-Studio-Account',account);
  };
})();""".encode()


def history_script(static):
    source = (static/'customer.js').read_text(encoding='utf-8')
    source = _trim(source, 'function authView(', 'function allowDiscardOnLogout(')
    source = _trim(source, 'let pointValueFen=', 'function ledgerEntry(')
    source = source.replace('resetTestRecharge();','').replace("$('openTestRecharge').hidden=false;",'')
    source = _trim(source, "$('balanceHelp').textContent=points?", "$('ledgerPanel').hidden=!points;",
                   "$('balanceHelp').textContent='如需调整可用额度，请联系管理员。';")
    source = source.replace('请重新使用手机号和密码登录','请领取新的访问码登录')
    if any(s in source for s in ('初始密码','test-recharges','testRecharge','loginForm','registerForm')):
        raise Error('请联系管理员检查历史作品脚本。',503)
    return source.encode()
