// Presentation names only. Never put the project title into media URLs or storage paths.
(() => {
  'use strict';
  const roles = new Map(Object.entries({
    originalDeliveryDownload:'原片', downloadOriginalResult:'原片',
    finalDownload:'成片', downloadPackagedResult:'成片', srtDownload:'字幕',
    coverDownload:'封面', talkCoverFile:'封面',
    promoFinalDownload:'成片', promoPackageDownload:'素材包', promoSrtDownload:'字幕',
    download:'原片', seriesDownload:'原片', seriesPackage:'分镜素材包',
    promoDownload:'成片', promoPackage:'素材包', merchantDownload:'成片', merchantPackage:'素材包'
  }));
  function stem(value) {
    const clean = (value || '').trim().replace(/[\\/:*?"<>|\x00-\x1f\x7f-\x9f]/g,'_');
    return Array.from(clean).slice(0,60).join('').replace(/[\s.]+$/u,'');
  }
  function current(promo=false) {
    // The embedded H3 editor belongs to the outer work, even after a rename.
    const doc = window.frameElement?.id === 'photoFrame' ? window.parent.document : document;
    const value = id => stem(doc.getElementById(id)?.value);
    return promo ? value('promoName') || value('promoMerchant') || '门店宣传片'
                 : value('projectName') || value('merchant') || value('merchantName') || '人物口播';
  }
  function apply(link) {
    if (!link || link.origin !== location.origin) return;
    const role = link.dataset.downloadRole || roles.get(link.id);
    const ext = link.pathname.match(/\.(mp4|mov|mkv|webm|m4v|zip|srt|png|jpe?g|webp)$/i)?.[0];
    if (!role || !ext) return;
    const prefix = stem(link.dataset.workName) || current(!!link.closest('#promoResultLinks'));
    link.download = prefix + '-' + role + ext.toLowerCase();
  }
  function refresh() {
    document.querySelectorAll('a[download][href]').forEach(apply);
  }
  // Update before the browser and CreatorDownloads read the name. This also
  // covers dynamic shot links, keyboard activation and the context menu.
  for (const event of ['click','contextmenu']) {
    document.addEventListener(event,e=>apply(e.target.closest?.('a[download][href]')),true);
  }
  for (const id of ['projectName','promoName']) document.getElementById(id)?.addEventListener('input',refresh);
  window.addEventListener('creator:refresh',refresh);
  window.WorkFilenames = {current,apply,refresh};
})();
