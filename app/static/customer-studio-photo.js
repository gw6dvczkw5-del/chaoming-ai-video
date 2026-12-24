// This frame uses the same H3 form, recorder, duration planner, task receipt
// and result player as the maker. Pricing and permissions belong to the account.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  if (parent === window || !parent.CustomerStudio || !window.CustomerStudio) {
    document.querySelector('main').hidden = true;
    document.body.prepend(document.createTextNode('请从客户创作空间打开人物口播。'));
    window.fetch = () => Promise.resolve(new Response('{"ok":false}', {status:403}));
    window.CustomerPhotoPolicy = {issue: () => '重新登录客户创作空间', price() {}, unavailable() {}};
    return;
  }
  $('prompt').closest('.field').hidden = true;
  $('platform')?.parentElement.remove();
  const tierFor = seconds => ({'2K':'2k','768P':'768','1080P':seconds > 15 ? '1080_long' : '1080'})[$('resolution').value];
  let permissions, failed = false;
  function issue() {
    if (failed) return '重新打开作品，拍摄权限暂时无法读取';
    if (!permissions) return '等候拍摄权限确认';
    if (!permissions.configured) return '联系制作方开通照片口播';
    if (!permissions.tiers?.[tierFor(Number($('duration').value))]) return '改选已开通的画质和时长';
    if (!permissions.vision && ($('actorMotion').value !== 'present' || $('backgroundMotion').value !== 'still')) {
      return '改选原地讲述和稳定背景，或联系制作方开通画面识别';
    }
    return '';
  }
  function configure(caps) {
    permissions = caps;
    const tiers = caps.tiers || {};
    const allowed = {'2K':tiers['2k'],'768P':tiers['768'],'1080P':tiers['1080'] || tiers['1080_long']};
    const resolution = $('resolution');
    for (const option of resolution.options) option.disabled = !allowed[option.value];
    const hasSavedResult = $('video').hasAttribute('src') || $('submit').disabled;
    if (!hasSavedResult && !allowed[resolution.value]) {
      const first = Array.from(resolution.options).find(option => !option.disabled);
      if (first) resolution.value = first.value;
    }
    for (const [id, choice, fallback] of [['actorMotion','walk','present'], ['actorMotion','auto','present'],
                                           ['backgroundMotion','auto','still'], ['backgroundMotion','subtle','still']]) {
      $(id).querySelector('[value="' + choice + '"]').disabled = !caps.vision;
      if (!caps.vision && !hasSavedResult && $(id).value === choice) $(id).value = fallback;
    }
    $('motionNotes').disabled = !caps.vision;
    document.documentElement.classList.toggle('photo-story-enabled', Boolean(caps.vision));
    $('matchHelp').querySelector('small').textContent = caps.vision
      ? '可拖动照片换位。智能排镜会将缩略图和台词一并分析，确认本次报价后再提交。'
      : '可拖动照片换位。账号尚未开通画面识别，联系制作方开通后可按台词智能排镜。';
    if (!caps.vision) $('backgroundMotion').nextElementSibling.textContent = '账号尚未开通画面识别，当前可用原地讲述和稳定背景。';
  }
  function price(cost, note) {
    const problem = issue();
    cost.toggleAttribute('data-unavailable', Boolean(problem));
    cost.textContent = problem ? '请先' + problem + '。' : '提交前确认本次积分或额度';
    note.textContent = '按所选画质与总时长报价，分镜会合并计算。确认报价后才会提交。';
  }
  function unavailable() {
    failed = true;
    updateDurationSuggestion();
  }
  window.CustomerPhotoPolicy = {configure, price, issue, unavailable};
  for (const id of ['actorMotion','backgroundMotion']) $(id).addEventListener('change', () => updateDurationSuggestion());
})();
