(() => {
  const switchers = [...document.querySelectorAll('[data-switch-workflow]')];
  const talkVideo = document.getElementById('video');
  const seriesVideo = document.getElementById('seriesVideo');
  const continueButton = document.getElementById('continuePromo');
  const isResult = video => /^\/results\/[^/]+\.mp4$/.test(window.WorkbenchMediaPlayback.originalUrl(video));

  function refreshResult() {
    continueButton.hidden = !isResult(talkVideo);
  }
  new MutationObserver(refreshResult).observe(talkVideo, {attributes: true, attributeFilter: ['src']});
  refreshResult();

  function choose(value) {
    const selected = value === 'promo' ? 'promo' : 'talk';
    document.body.dataset.workflow = selected;
    switchers.forEach(element => {
      if (element.tagName === 'BUTTON' && element.closest('.workflow-switch')) {
        element.setAttribute('aria-pressed', String(element.dataset.switchWorkflow === selected));
      }
      if (element.closest('.top-links')) {
        if (element.dataset.switchWorkflow === selected) element.setAttribute('aria-current', 'page');
        else element.removeAttribute('aria-current');
      }
    });
    try { sessionStorage.setItem('fangxin-workflow', selected); } catch (_) {}
  }

  const initial = location.hash === '#promoTitle' ? 'promo' :
    location.hash === '#form' || location.hash === '#resultTitle' ? 'talk' :
    (() => { try { return sessionStorage.getItem('fangxin-workflow'); } catch (_) { return 'talk'; } })();
  choose(initial);

  switchers.forEach(element => element.addEventListener('click', event => {
    event.preventDefault();
    const value = element.dataset.switchWorkflow;
    choose(value);
    const target = element.closest('.top-links') || element.classList.contains('next-step') || element.closest('#seriesResult')
      ? (value === 'promo' ? 'promoTitle' : 'form') : null;
    if (target) {
      history.replaceState(null, '', '#' + target);
      document.getElementById(target).scrollIntoView({behavior: 'smooth', block: 'start'});
    }
    if (value === 'promo' && isResult(seriesVideo) && !isResult(talkVideo)) {
      document.getElementById('promoSource').value = 'series';
      document.getElementById('promoSource').dispatchEvent(new Event('change'));
    }
  }));

  window.addEventListener('hashchange', () => {
    if (location.hash === '#promoTitle') choose('promo');
    if (location.hash === '#form' || location.hash === '#resultTitle') choose('talk');
  });
})();
