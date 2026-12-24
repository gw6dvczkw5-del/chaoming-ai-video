(() => {
  'use strict';

  const minSeconds = 4;
  const maxPartSeconds = 15;
  const maxTotalSeconds = 60;
  const maxPartCharacters = 300;
  const pace = 4;
  const maxPace = 5;

  function boundaryPenalty(source, characters, end) {
    if (end === characters.length) return 0;
    const previous = characters[end - 1];
    const next = characters[end];
    const gap = source.slice(previous.index + previous[0].length, next.index);
    const sentenceEnd = /[。！？!?；;](?:[”’」』】）)])*$/u;
    const beforeBoundary = source.slice(Math.max(0, previous.index - 8), previous.index + previous[0].length);
    if (/\n/u.test(gap) || sentenceEnd.test(beforeBoundary)) return 0;
    if (/[,，、：:]/u.test(previous[0]) || gap) return 4;
    if (/[。！？!?，、；;：:）)”’」』】]/u.test(next[0])) return 20;
    if (/^[\p{Script=Latin}\p{Nd}.]$/u.test(previous[0]) && /^[\p{Script=Latin}\p{Nd}.]$/u.test(next[0])) return 26;
    return 12;
  }

  function chooseParts(source, points, seconds, count, penalties, paceLimit) {
    const characters = points.length;
    const expectedRate = characters / seconds;
    const typicalDuration = seconds / count;
    const memo = new Map();

    // Consider contiguous pieces only. Every feasible finish must leave
    // enough seconds and text to make the rest of the video.
    function choose(start, remaining, parts) {
      if (!parts) return start === characters && remaining === 0 ? {cost: 0, plan: []} : null;
      const key = `${start}:${remaining}:${parts}`;
      if (memo.has(key)) return memo.get(key);
      let best = null;
      const following = parts - 1;
      const minDuration = Math.max(minSeconds, remaining - following * maxPartSeconds);
      const maxDuration = Math.min(maxPartSeconds, remaining - following * minSeconds);
      for (let duration = minDuration; duration <= maxDuration; duration++) {
        const secondsAfter = remaining - duration;
        const firstEnd = Math.max(start + 1, characters - secondsAfter * paceLimit, characters - following * maxPartCharacters);
        const lastEnd = Math.min(start + duration * paceLimit, start + maxPartCharacters, characters - following);
        for (let end = firstEnd; end <= lastEnd; end++) {
          const lastPoint = points[end - 1];
          const endOffset = lastPoint.index + lastPoint[0].length;
          const startOffset = points[start].index;
          if (endOffset - startOffset > maxPartCharacters && [...source.slice(startOffset, endOffset)].length > maxPartCharacters) break;
          const rest = choose(end, secondsAfter, following);
          if (!rest) continue;
          const length = end - start;
          const paceCost = (length - duration * expectedRate) ** 2 / (2 * duration);
          const speedCost = 2 * Math.max(0, length - duration * pace);
          const durationCost = (duration - typicalDuration) ** 2 / 2;
          const cost = rest.cost + penalties[end] + paceCost + speedCost + durationCost;
          if (!best || cost < best.cost) best = {cost, plan: [{start, end, duration}, ...rest.plan]};
        }
      }
      memo.set(key, best);
      return best;
    }
    return choose(0, seconds, count)?.plan;
  }

  function plan(text, totalSeconds, photoCount = 1, resolution = '', {allowFastSpeech = false} = {}) {
    const seconds = Number(totalSeconds);
    if (!Number.isInteger(seconds) || seconds < minSeconds || seconds > maxTotalSeconds) {
      throw new Error('整条照片口播的时长请填 4～60 秒的整数。');
    }
    if (typeof text !== 'string' || !text.trim()) {
      throw new Error('请先填写人物要说的台词。');
    }
    if (!Number.isInteger(photoCount) || photoCount < 1 || photoCount > 4) {
      throw new Error('人物照片可选 1～4 张。');
    }
    const singleTake = resolution === '1080P';
    if (singleTake && (photoCount !== 1 || seconds > 30)) {
      throw new Error('1080P 单镜只用 1 张照片，时长为 4～30 秒。要用多张照片或超过 30 秒，请选 2K 分镜。');
    }
    if (resolution === '2K' && photoCount === 1 && seconds > maxPartSeconds) {
      throw new Error(`2K 每张照片最长 15 秒。拍 ${seconds} 秒至少要 ${Math.ceil(seconds / maxPartSeconds)} 张；一张照片拍 16～30 秒可选 1080P 单镜。`);
    }
    const count = singleTake ? 1 : photoCount === 1 ? Math.ceil(seconds / maxPartSeconds) : photoCount;
    const limit = singleTake ? 30 : maxPartSeconds;
    if (seconds < count * minSeconds || seconds > count * limit) {
      throw new Error(`${photoCount} 张照片各拍一镜，整条时长可选 ${count * minSeconds}～${count * limit} 秒。请调整时长或照片数量。`);
    }
    const source = text.trim().replace(/\s+/gu, run => /[\r\n]/u.test(run) ? '\n' : ' ');
    const characters = [...source.matchAll(/\S/gu)];
    if (!allowFastSpeech && characters.length > seconds * maxPace) {
      throw new Error(`${characters.length} 字放不进 ${seconds} 秒。请缩短台词或延长目标时长，建议每秒约 ${pace} 字。`);
    }
    if (count === 1) return [{text: source, duration: seconds}];
    if (characters.length < count) {
      throw new Error(`${seconds} 秒需要 ${count} 段台词，请补充台词或缩短时长。`);
    }
    if (characters.length > count * maxPartCharacters) {
      throw new Error(`多段口播每段最多提交 ${maxPartCharacters} 字。请缩短台词或拆成多条视频。`);
    }
    // When changing the photo, favor completing the thought before changing the view.
    const boundaryWeight = photoCount > 1 ? 4 : 1;
    const penalties = characters.map((_, index) => boundaryWeight * boundaryPenalty(source, characters, index + 1));
    penalties.unshift(0);
    const paceLimit = Math.max(maxPace, Math.ceil(characters.length / seconds));
    const parts = chooseParts(source, characters, seconds, count, penalties, paceLimit);
    if (!parts) throw new Error('无法在当前时长排好台词。请缩短台词或调整目标时长。');
    return parts.map(({start, end, duration}) => ({
      text: source.slice(characters[start].index, characters[end]?.index ?? source.length).trim(),
      duration,
    }));
  }

  function estimateSeconds(characters, performance) {
    return Math.ceil(characters / (performance === 'lively' ? maxPace : pace));
  }

  function fastSpeechWarning(parts) {
    const rates = parts.map(({text, duration}) => {
      const characters = [...text.matchAll(/\S/gu)].length;
      return {characters, duration, rate:characters / duration};
    });
    if (rates.every(part => part.rate <= maxPace)) return '';
    const characters = rates.reduce((sum, part) => sum + part.characters, 0);
    const duration = rates.reduce((sum, part) => sum + part.duration, 0);
    const peak = Math.max(...rates.map(part => part.rate));
    return `${characters} 字，${duration} 秒，平均约 ${(characters / duration).toFixed(1)} 字/秒。`
      + (parts.length > 1 ? `最快一段约 ${peak.toFixed(1)} 字/秒。` : '')
      + ' 成片语速可能偏快，停顿较少。';
  }

  window.H3DurationPlan = {plan, estimateSeconds, fastSpeechWarning, maxPartSeconds};
})();
