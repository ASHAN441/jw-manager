// 在独立的 ApplicationWorld 里只执行一个已授权的页面步骤。
(c => {
  const txt = e => (e?.textContent || '').replace(/\s+/g, '');
  const visible = e => e?.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const all = (selector, root=document) => Array.from(root.querySelectorAll(selector));
  const enabled = e => visible(e) && !e.matches(':disabled,.disabled,[aria-disabled=true]');
  const wait = {wait:true};
  const fail = error => ({error});
  const state = globalThis.swapState ||= {};
  if (location.href.split('#')[0] !== c.url) return fail('离开选课页，请重新登录');
  const body = document.body.innerText.replace(/\s+/g,'');
  if (/当前不属于选课阶段|选课时间已结束|登录已失效|请重新登录/.test(body))
    return fail('登录失效或不在选课时段');
  if(c.op==='query' && /(?:查询|请求|访问|操作)(?:过于|太|过)?频繁|限流|系统繁忙|服务器繁忙|429TooManyRequests|503ServiceUnavailable/i.test(body))
    return {error:'查询受限或服务繁忙',transient:true};
  const ok = all('#btn_ok,#btn_confirm').find(enabled);
  const box = ok?.closest('.modal,.bootbox,[role=dialog],.layui-layer') ||
    all('.modal,.bootbox,[role=dialog],.layui-layer').find(visible);
  if (box || ok) {
    const msg = (box?.innerText || ok.parentElement.parentElement.innerText).replace(/\s+/g,'');
    if (!state.sent || !ok) return fail('页面提示：'+msg.slice(0,100));
    if (state.last === msg) return wait;
    const drop = state.sent === 'drop';
    const question = drop ? /(?:确定|确认|是否).*退(?:掉|选|课)/ : /(?:确定|确认|是否).*选(?:课|中|择|该|此)/;
    if (/失败|冲突|不能|不允许|已满|不足|超过|无余量|不可|限制|已达/.test(msg)) {
      if (!drop && /已满|无余量|容量不足|名额不足/.test(msg) && !/冲突|限制/.test(msg))
        return {lost:true};
      return fail(msg.slice(0,120));
    }
    if ((drop ? /退(选|课|掉).*成功/ : /选课成功|已成功选|选课操作成功|选择成功/).test(msg)) {
      ok.click();
      return {verify:true};
    }
    if (state.confirmed || !question.test(msg) || (!drop && /退/.test(msg)))
      return fail('未识别的确认提示：'+msg.slice(0,100));
    state.last=msg;
    state.confirmed=true;
    ok.click();
    return wait;
  }
  const lists=all('[id^=right_ul_]');
  const ready=()=> {
    const m=txt(document.querySelector('#outer_xkxx')).match(/已选(\d+)/);
    return m && Number(m[1])===lists.reduce((n,u)=>n+u.querySelectorAll('li[id^=right_]').length,0);
  };
  const selected=()=>{
    const out=[];
    for(const u of lists){
      const code=u.id.slice('right_ul_'.length);
      if(!/^[\w-]+$/.test(code))continue;
      for(const li of all('li[id^=right_]',u)){
        const title=all('[title]',li).map(e=>e.title.trim()).find(t=>/[-－]\d+\s*$/.test(t));
        const btn=all('button',li).find(e=>txt(e)==='退选');
        if(!title || !txt(li).includes('已选上'))continue;
        out.push({code,id:li.id.slice(6),title,num:title.match(/\d+$/)[0],btn});
      }
    }
    return out;
  };
  if(!ready())return wait;
  if(c.op==='list')return {courses:selected().filter(x=>x.btn && !x.btn.disabled).map(({btn,...x})=>x)};
  const k=c.course;
  const mine=selected().find(x=>x.code===k.code && x.id===k.id && x.num===k.num);
  const owns=lists.some(u=>u.id==='right_ul_'+k.code && u.querySelector('li[id^=right_]'));
  if(c.op==='owned')return mine && enabled(mine.btn) && mine.title===k.title ?
    {ok:true}:fail('A 原教学班不存在或已经不能退选');
  if(c.op==='verifyB')return mine ? {ok:true}:fail('B 未核实选上目标班');
  if(c.op==='verifyA')return owns ? fail('A 已选列表仍有目标课程'):{ok:true};
  if(state.sent){
    if(state.sent==='drop'?!owns:!!mine)return {verify:true};
    return wait;
  }
  if(c.op==='drop'){
    if(!mine || !enabled(mine.btn) || mine.title!==k.title)return fail('A 目标班或退选按钮已变更');
    state.sent='drop';
    mine.btn.click();
    return wait;
  }
  if(owns)return fail('B 已有同课程，停止以免重复选课');
  const tab=all('#nav_tab a').find(e=>enabled(e)&&/^通识选修课?$/.test(txt(e)));
  if(!tab)return wait;
  if(!state.tab){state.tab=true;tab.click();return wait}
  if(!tab.parentElement.classList.contains('active'))return wait;
  const heads=()=>all('.kc_head h3').filter(visible);
  if(c.op==='query' && state.round!==c.round){
    const query=all('button[name=query],#searchBox button').find(e=>enabled(e)&&txt(e)==='查询');
    const input=all('input').find(e=>enabled(e)&&/课程号|课程名称/.test(e.placeholder||e.title));
    if(!input||!query)return fail('未找到课程号查询框或查询按钮');
    input.value=k.code;
    input.dispatchEvent(new Event('input',{bubbles:true}));
    state.old=heads()[0];
    state.round=c.round;
    state.opened=false;
    query.click();
    return wait;
  }
  const list=heads();
  if(!list.length || state.old===list[0])return wait;
  const h=list.find(e=>txt(e).includes('('+k.code+')')||txt(e).includes('（'+k.code+'）')||
    all('[id^=kcmc_]',e).some(span=>span.id==='kcmc_'+k.code));
  if(!h)return fail('B 查询结果没有相同课程号');
  if(!/状态[:：]未选/.test(txt(h)))return fail('B 目标课程非未选状态');
  const panel=h.closest('.panel-info');
  if(!panel)return fail('未找到教学班面板');
  const toggle=h.closest('.kc_head')?.querySelector('.expand_close');
  if(!state.opened && toggle?.classList.contains('expand1')){
    state.opened=true;toggle.click();return wait;
  }
  const row=all('tr',panel).find(r=>r.id==='tr_'+k.id);
  if(!row||!visible(row))return wait;
  const label=txt(row.querySelector('.jxbmc')||row.cells[0]);
  if(!label.endsWith('-'+k.num)&&!label.endsWith('－'+k.num))return fail('B 教学班号不匹配');
  const btn=all('button',row).find(e=>e.id==='btn-xk-'+k.id&&txt(e)==='选课');
  if(!enabled(btn))return fail('B 选课按钮不可用');
  if(/时间冲突|学分超限|不允许选课/.test(row.innerText))return fail('B 页面显示选课限制');
  const credit=body.match(/最高[:：]?([\d.]+)本学期已选学分[:：]?([\d.]+)/);
  const points=txt(h).match(/([\d.]+)学分/);
  if(credit&&points&&+credit[2]+ +points[1]>+credit[1])return fail('B 选课将超过学分上限');
  const cap=txt(all('td.full,td.rsxx',row).find(visible));
  const m=cap.match(/^(\d+)[/／](\d+)$/);
  if(!m && cap!=='已满')return fail('无法识别实时容量');
  const free=!!m && +m[1]<+m[2];
  if(c.op==='select'){
    if(!free)return {lost:true};
    state.sent='select';
    btn.click();
    return wait;
  }
  return {cap,free,points:points?.[1]||'未知',limit:credit?credit[2]+'/'+credit[1]:'未提供'};
})
