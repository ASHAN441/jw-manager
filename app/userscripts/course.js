// 每个账号在自己的 Qt ApplicationWorld 内执行。每次由 Qt 驱动一步，无后台 JS 定时器。
(config => {
  const visible = e => !!e?.getClientRects().length &&
    getComputedStyle(e).visibility === 'visible' &&
    !e.matches(':disabled,[aria-disabled=true],.disabled');
  const text = e => (e?.innerText || '').replace(/\s+/g, '');
  const find = (selector, root = document, test = visible) => {
    for (const e of root.querySelectorAll(selector)) if (test(e)) return e;
  };
  const heads = () => [...document.querySelectorAll('.kc_head h3')].filter(visible);
  const category = config.category ?? '通识选修课';
  const pattern = category === '主修课程' ? /^主修课程$/ : /^通识选修课?$/;
  const tab = () => find('#nav_tab a', document, e => visible(e) && pattern.test(text(e)));
  const result = (kind, message = '', delay = 350) => JSON.stringify({kind, message, delay, completed: wins.size, round});
  const next = (msg, delay) => result('run', msg, delay);
  const pause = msg => result('pause', msg);
  const stop = msg => result('stop', msg);
  const wins = new Set();
  let courseName;
  function success() {
    wins.add(courseName);
    if (wins.size >= config.goal) return result('success', '选课成功 · ' + chosen);
    phase = 'tab';
    attempts = 0;
    return next('已选上 ' + chosen + '，继续查找下一门', 1000);
  }
  let phase = 'tab', round = 0, index = 0, attempts = 0, old, opened, chosen, target;
  let confirmed = false, lastBox = '', failed = false, done = false;
  const seen = [], tried = new Set();
  const key = h => text(h?.querySelector('[id^="kcmc_"]'));
  const retry = msg => {
    phase = 'tab';
    attempts = 0;
    return JSON.stringify({kind: 'run', retry: true, round, completed: wins.size,
      message: msg + '，' + config.interval + ' 秒后重查', delay: Math.round(config.interval * 1000)});
  };
  const advance = message => {
    index++;
    opened = null;
    attempts = 0;
    return next(message, 150);
  };
  function response(box, ok) {
    if (box) {
      const s = text(box);
      if (!config.auto || !ok || /退课|退选|缴费|删除|注销|验证码|频繁|协议/.test(s))
        return pause('请核对网页弹窗，手动处理后继续');
      if (s !== lastBox) {
        failed = /已满|无余量|容量不足|名额不足|余量不足|时间冲突|人数已达/.test(s);
        done = !failed && /选课成功|已成功选|选课操作成功|选择成功/.test(s);
        if (!failed && !done) {
          if (confirmed || !/确认|确定|是否/.test(s) || !/选课|选中|选择|选该|选此/.test(s))
            return pause('未知弹窗，请核对后继续');
          confirmed = true;
        }
        lastBox = s;
        attempts = 0;
        ok.click();
        return next(s.slice(0, 90));
      }
    } else {
      if (done || (target?.isConnected && /状态[:：]已选/.test(text(target)))) return success();
      if (failed) {
        phase = 'scan';
        attempts = 0;
        return next('名额不足或冲突，继续检查');
      }
    }
    if (++attempts >= 35) return pause('结果未明确，请核对已选列表。不会重复提交');
    return next();
  }
  function step() {
    if (location.href.split('#')[0] !== config.url) return stop('已离开自主选课页面');
    if (/当前不属于选课阶段|选课时间已结束|登录已失效/.test(document.body.innerText))
      return stop('当前不能选课，请核对时间和登录状态');
    const ok = find('#btn_ok,#btn_confirm');
    const box = ok?.closest('.modal,.bootbox,[role=dialog],.layui-layer') ||
      find('.modal,.bootbox,[role=dialog],.layui-layer') || ok?.parentElement;
    if (phase === 'response') return response(box, ok);
    if (box) return pause('页面已有弹窗，请先核对');
    const categoryTab = tab();
    if (phase === 'tab') {
      if (!categoryTab) return ++attempts > 30 ? pause('未找到' + category) : next();
      index = attempts = seen.length = 0;
      opened = null;
      tried.clear();
      phase = 'query';
      categoryTab.click();
      return next('第 ' + (++round) + ' 轮 · 切换到' + category, 650);
    }
    if (phase === 'query') {
      const query = find('button[name=query],#searchBox button', document,
        e => visible(e) && text(e) === '查询');
      if (!categoryTab?.parentElement.classList.contains('active') || !query)
        return ++attempts > 25 ? pause('请检查' + category + '和查询按钮') : next();
      old = heads()[0];
      attempts = 0;
      phase = 'wait';
      query.click();
      return next('第 ' + round + ' 轮 · 查询' + category, 550);
    }
    if (!categoryTab?.parentElement.classList.contains('active')) return pause('已离开' + category);
    const list = heads();
    if (phase === 'wait') {
      if (!list.length || old === list[0]) {
        if (++attempts > 5 && !list.length && document.body.innerText.includes('无可选课程'))
          return retry('暂无可选课程');
        return attempts > 30 ? retry('列表未更新') : next();
      }
      phase = 'scan';
      attempts = 0;
    }
    if (seen.some((k,i) => key(list[i]) !== k)) return pause('列表发生变化，请停止后重新启动');
    if (!list[index]) {
      if (phase !== 'more') {
        const more = find('a,button', document, e => visible(e) && /点[此击]查看更多/.test(text(e)));
        if (!more) return retry('本轮检查结束');
        phase = 'more';
        attempts = 0;
        more.click();
        return next('加载更多课程');
      }
      return ++attempts > 30 ? retry('加载超时') : next();
    }
    phase = 'scan';
    const h = list[index];
    const name = text(h.querySelector('[id^="kcmc_"] a'));
    if (!name) return pause('无法识别课程名称');
    seen[index] = key(h);
    if (wins.has(name) || (config.exact ? name !== config.keyword.replace(/\s+/g, '') : !name.includes(config.keyword)) || !/状态[:：]未选/.test(text(h))) return advance('');
    const panel = h.closest('.panel-info');
    const toggle = h.closest('.kc_head')?.querySelector('.expand_close');
    if (!panel || !toggle) return pause('无法定位教学班');
    if (opened !== h) {
      opened = h;
      attempts = 0;
      if (toggle.classList.contains('expand1')) toggle.click();
      h.scrollIntoView({block:'nearest'});
      h.animate?.([{backgroundColor:'#b6d9ff'}, {backgroundColor:'transparent'}], 1800);
      return next('第 ' + round + ' 轮 · ' + (index+1) + '/' + list.length + ' ' + name, 500);
    }
    const buttons = [...panel.querySelectorAll('button[id^="btn-xk"]')].filter(visible);
    if (!buttons.length) return ++attempts > 16 ? advance(name + ' 未加载，跳过') : next();
    const counts = [];
    for (const btn of buttons) {
      const row = btn.closest('tr');
      if (!row || text(btn) !== '选课' || tried.has(btn.id)) continue;
      const cell = find('td.full,td.rsxx', row);
      counts.push(text(cell) || '未知');
      const m = text(cell).match(/^(\d+)[\/／](\d+)$/);
      if (!m || !cell.classList.contains('rsxx') || +m[1] >= +m[2]) continue;
      courseName = name;
      chosen = text(row.querySelector('.jxbmc')) || name;
      tried.add(btn.id);
      target = h;
      confirmed = failed = done = false;
      lastBox = '';
      attempts = 0;
      phase = 'response';
      btn.click();
      return next('点击选课 · ' + chosen + ' ' + text(cell));
    }
    return advance(name + ' · ' + (counts.join('、') || '已尝试'));
  }
  globalThis.synuCourseStep = () => {
    try { return step(); }
    catch (error) { return pause('页面异常：' + error.message); }
  };
  return globalThis.synuCourseStep();
})
