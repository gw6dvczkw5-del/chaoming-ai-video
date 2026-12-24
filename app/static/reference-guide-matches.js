/* Match a shop's own labelled footage; explicit choices have first claim. */
(() => {
  'use strict';
  // Keep concrete words from descriptive filenames. Camera numbering and generic
  // shooting terms do not identify the subject of a shot.
  function subjectWords(value) {
    const subject = String(value || '').normalize('NFKC').toLowerCase()
      .replace(/\.(mp4|mov|m4v|webm|mkv|avi)$/i, '')
      .replace(/参考视频|原视频|视频|拍摄|素材|门店|镜头|实拍|原片|成片|特写|画面|环境|场景|片段|高清|竖屏|横屏|近景|远景|全景|随拍|手机|第[一二三四五六七八九十\d]+镜/g, ' ')
      .replace(/池水|鱼池/g, '水池').replace(/小鱼|游动的鱼/g, '游鱼')
      .replace(/就餐区|就餐位|用餐区|用餐位/g, '餐位')
      .replace(/店招|招牌|门匾/g, '门头').replace(/廊灯/g, '灯廊');
    const words = new Set();
    for (const run of subject.match(/[\u3400-\u9fff]+/g) || []) {
      for (let i = 0; i + 1 < run.length; i++) words.add(run.slice(i, i + 2));
    }
    for (const word of subject.match(/[a-z0-9]+/g) || []) {
      if (/^[a-z]{3,}$/.test(word) && !/^(img|vid|dsc|dji|pxl|mvi|video|clip|take|shot|mov|mp4|wechat|camera|image)$/.test(word)) words.add(word);
    }
    return words;
  }

  function matchNames(rows, available, used) {
    const names = available.filter(a => !used.has(a.id)).map(asset => ({asset, words:subjectWords(asset.name)}));
    const candidates = [];
    for (const row of rows) {
      if (row.manual || !row.item.category || row.item.category === 'other') continue;
      const visual = subjectWords(row.item.visual), title = subjectWords(row.item.title);
      const instruction = subjectWords(row.item.instruction);
      for (const {asset, words} of names) {
        if (asset.category !== row.item.category) continue;
        let score = 0;
        for (const word of words) {
          if (visual.has(word)) score += 8;
          if (title.has(word)) score += 3;
          if (instruction.has(word)) score += 1;
        }
        if (score) candidates.push({row, asset, score, longEnough:Number(asset.duration) >= Number(row.item.seconds)});
      }
    }
    // Compare the whole checklist before a generic opening shot can take the
    // only clip that clearly names the subject of a later shot.
    candidates.sort((a,b) => b.score - a.score || Number(b.longEnough) - Number(a.longEnough));
    for (const {row, asset} of candidates) {
      if (!row.asset && !used.has(asset.id)) {
        row.asset = asset;
        used.add(asset.id);
      }
    }
  }
  function suggest(items, assets, overrides = new Map()) {
    const available = assets.filter(asset => asset.id && asset.status !== 'removed' &&
      !(Number(asset.duration) > 0 && Number(asset.duration) < .5));
    const byId = new Map(available.map(asset => [asset.id, asset]));
    const used = new Set();
    const rows = items.map(item => {
      const key = Number(item.shot);
      const wanted = overrides.get(key);
      const chosen = byId.get(wanted);
      if (chosen && !used.has(chosen.id)) {
        used.add(chosen.id);
        return {item, asset:chosen, manual:true};
      }
      return {item, asset:null, manual:wanted === ''};
    });
    matchNames(rows, available, used);
    for (const row of rows) {
      if (row.manual || row.asset || !row.item.category || row.item.category === 'other') continue;
      const options = available.filter(a => a.category === row.item.category && !used.has(a.id));
      const asset = options.find(a => Number(a.duration) >= Number(row.item.seconds)) || options[0];
      if (asset) {
        row.asset = asset;
        used.add(asset.id);
      }
    }
    return rows;
  }
  function fromFootage(items, assets, overrides, planRows, playOrder) {
    const available = new Map(assets.filter(a => a.status !== 'removed' && Number(a.duration) >= .5)
      .map(a => [a.id, a]));
    const planned = new Map(planRows.map(row => [Number(row.shot), row]));
    const rows = items.map(item => {
      const shot = Number(item.shot), plan = planned.get(shot);
      const manual = overrides.has(shot);
      const plannedId = ['match','adapt'].includes(plan?.status) ? plan.asset_id : '';
      const id = manual ? overrides.get(shot) : plannedId;
      const asset = available.get(id);
      if (!asset) return {item, plan, asset:null, manual, unavailable:!!id};
      const sameClip = id === plannedId;
      const start = sameClip ? Number(plan.source_start) : 0;
      const length = sameClip ? Number(plan.duration) : Number(item.end) - Number(item.start);
      if (!Number.isFinite(start) || start < 0 || !Number.isFinite(length) || length <= 0 ||
          (sameClip && (length < .5 || length > 30 || start + length > Number(asset.duration) + .011)))
        return {item, plan, asset:null, manual, unavailable:true};
      const duration = sameClip ? length : Math.max(.5, Math.min(30, length, Number(asset.duration)));
      return {item, plan, asset, manual, sourceStart:start, duration, verified:sameClip};
    });
    // Keep guide items and edits keyed by the original shot. Replacements retain
    // their slot, extra picks follow the planned cuts, and old guides keep their order.
    if (Array.isArray(playOrder) && playOrder.length) {
      const positions = new Map(playOrder.map((shot, i) => [Number(shot), i]));
      const plannedSlots = rows.filter(row => positions.has(Number(row.item.shot)));
      // A one-shot plan or an untouched guide must not push missing slots out
      // of their original place. Keep skipped picks stable as well.
      if (plannedSlots.some((row, i) => positions.get(Number(row.item.shot)) !== i)) {
        const rank = row => positions.get(Number(row.item.shot)) ?? playOrder.length;
        rows.sort((a, b) => rank(a) - rank(b));
      }
    }
    let index = 0;
    for (const row of rows) {
      if (row.asset) row.playIndex = ++index;
      row.shotLabel = (row.playIndex ? '播放 ' + row.playIndex + ' · ' : '') + '参考 ' + row.item.shot;
    }
    return rows;
  }
  window.ReferenceGuideMatches = {suggest, fromFootage};
})();
