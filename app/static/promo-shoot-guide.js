/* A filming checklist. Suggestions describe shots to take, never facts for the voiceover. */
(() => {
  'use strict';
  const style = document.createElement('link');
  style.rel = 'stylesheet';
  style.href = new URL('promo-shoot-guide.css?v=20261122-shots1', document.currentScript.src).href;
  document.head.append(style);

  const industries = {
    general: {
      name: '通用门店',
      storefront: '从客人走来的方向拍门头，让招牌和入口在同一个画面里。',
      environment: '站在入口向里拍一次，让客人看清进门后往哪里走。',
      product: '挑这次要介绍的一件商品，靠近拍清它的外观和一个细节。',
      process: '连续拍完一个关键动作，例如组装、备货或打包。',
      service: '拍店员如何把商品或服务交给客人，保留动作结束的一刻。'
    },
    food: {
      name: '餐饮 / 茶饮', match: /餐饮|餐厅|饭店|小吃|面馆|火锅|烧烤|咖啡|茶饮|奶茶|烘焙|甜品|面包|酒馆|食品/,
      storefront: '从街边拍到招牌和进店的门，让第一次来的客人认得路。',
      environment: '从顾客落座的位置拍一眼桌面和店里，保留真实的用餐环境。',
      product: '一份菜或一杯饮品端上桌，先拍完整份量，再靠近拍质地。',
      process: '从下锅到翻炒，或从冲泡到出杯，拍清一个完整动作。',
      service: '拍店员把这份菜或饮品递到桌上，镜头停到客人能看清成品。'
    },
    lodging: {
      name: '酒店 / 民宿', match: /酒店|民宿|旅馆|客栈|住宿|宾馆|度假村/,
      storefront: '从到店的路口拍向招牌，在店名清楚时停稳一会儿。',
      environment: '从入口向里走一小段，拍清客人进门能看到的庭院、大堂或走廊。',
      product: '要介绍哪间客房，就从那间房的门口拍进去，再拍一个客人关心的细节。',
      process: '拍一次整理客房或准备入住用品的完整动作。',
      service: '拍前台指路或递房卡的动作，避开证件和登记屏幕。'
    },
    retail: {
      name: '零售 / 服饰', match: /零售|商超|超市|便利店|服装|服饰|鞋|箱包|家居|花店|花艺|母婴|电商/,
      storefront: '拍招牌和临街橱窗，让顾客能从街上找到店。',
      environment: '从入口沿一排货架拍到本次主推商品。',
      product: '先拍本次主推款的全貌，再拍材质、尺寸参照或做工细节。',
      process: '拍一次取货、试用或搭配的完整动作，让人看懂怎么用。',
      service: '拍店员展示选项或包装交付，留住顾客最终会拿到的样子。'
    },
    care: {
      name: '美业 / 生活服务', match: /美业|美发|美甲|美容|理发|洗衣|洗护|家政|保洁|维修|养护|汽修|洗车|宠物|生活服务/,
      storefront: '带到门店招牌和接待入口，让第一次预约的顾客认得门。',
      environment: '从顾客视角拍工作区域，交代服务在哪里进行。',
      product: '近拍这次实际使用的工具、材料或交付物。',
      process: '固定机位完整拍下一道操作，让手、工具和服务对象同时入镜。',
      service: '拍店员接待、说明步骤或交付的真实动作，人物出镜前先征得同意。'
    },
    factory: {
      name: '工厂 / 加工', match: /工厂|制造|加工|生产车间|工业|批发/,
      storefront: '拍访客能到达的厂区入口和标识。',
      environment: '站在允许拍摄的位置，拍清本次介绍的工位和设备。',
      product: '拍一件实际成品全貌，再单独拍一个可见的规格或工艺细节。',
      process: '选一道能公开展示的工序，记录从进料到完成。',
      service: '拍实际检验或装箱交付的动作，把客户单据移出画面。'
    }
  };
  const purposes = {
    visit: [['先让人认门','storefront'],['带客人往里看','environment'],['拍到店后的体验','service']],
    product: [['先看主推商品','product'],['看清怎么做或怎么用','process'],['交代拿到什么','service']],
    offer: [['拍清活动包含的内容','product'],['拍清使用方式','service'],['交代到店位置','storefront']],
    story: [['从一个真实动作开场','process'],['看看是谁在做','service'],['带回这家门店','storefront']],
    service: [['从顾客接触服务开始','service'],['拍关键步骤','process'],['交代服务现场','environment']]
  };
  const views = new WeakMap();
  function element(tag, text) {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    return el;
  }
  function create(anchor) {
    const details = element('details');
    details.className = 'merchant-shoot-guide';
    const summary = element('summary', '不知道拍什么？看拍摄清单');
    const label = element('label', '门店类型');
    const select = element('select');
    Object.entries(industries).forEach(([id, item]) => select.add(new Option(item.name, id)));
    label.append(select);
    const list = element('ol');
    const note = element('p');
    details.append(summary, label, list, note);
    anchor.after(details);
    const view = {details, select, list, note};
    // Browsing examples must not mark a saved project dirty or invalidate its quote.
    select.addEventListener('input', event => event.stopPropagation());
    select.addEventListener('change', event => {event.stopPropagation(); draw(view);});
    views.set(anchor, view);
    return view;
  }
  function draw(view) {
    const industry = industries[view.select.value] || industries.general;
    const shots = purposes[view.purpose] || purposes.visit;
    view.list.replaceChildren(...shots.map(([title, category]) => {
      const row = element('li');
      row.append(element('strong', title), element('span', industry[category]));
      const count = view.categories.filter(item => item === category).length;
      if (count) row.append(element('small', '已选素材中有 ' + count + ' 段标为此类，可先预览'));
      return row;
    }));
    view.note.textContent = view.purpose === 'offer'
      ? '拍摄前先核对套餐内容、价格和使用条件。只有商家确认过的信息才写进台词。'
      : '每段只拍一个动作，前后各停一秒。已有合适画面就直接用，按需补拍。';
  }
  function update(anchor, purpose, industry, categories, project, visible = true) {
    if (!anchor) return;
    if (!visible && !views.has(anchor)) return;
    const view = views.get(anchor) || create(anchor);
    view.details.hidden = !visible;
    if (!visible) return;
    const key = JSON.stringify([project || '', industry || '']);
    if (key !== view.key) {
      view.key = key;
      view.select.value = Object.keys(industries).find(id => industries[id].match?.test(industry || '')) || 'general';
    }
    const signature = JSON.stringify([key, purpose, categories]);
    if (signature === view.signature) return;
    view.signature = signature;
    view.purpose = purpose;
    view.categories = categories || [];
    draw(view);
  }
  window.FangxinShootGuide = {update};
})();
