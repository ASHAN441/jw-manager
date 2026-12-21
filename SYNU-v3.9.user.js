// ==UserScript==
// @name         沈师教务助手 · 选课与评教
// @namespace    http://tampermonkey.net/
// @version      3.9
// @description  整合 menghua 评教助手 6.5，手动启动选课或评教，循环查询并选一至两门名称含网课的课程，支持暂停、停止和本地日志
// @match        *://192.168.186.200/*
// @match        *://jwxt.synu.edu.cn/*
// @grant        none
// @run-at       document-end
// ==/UserScript==
(() => {
'use strict';
if(document.getElementById('synu-course-panel')) return;
const host=document.createElement('div');
host.id='synu-course-panel';
const root=host.attachShadow({mode:'open'});
root.innerHTML=`
<style>
:host{all:initial;position:fixed;right:16px;top:12vh;z-index:2147483646;font:14px/1.6 "Microsoft YaHei",sans-serif;color:#18344a}
section{width:min(338px,92vw);max-height:82vh;overflow:auto;background:white;border-radius:18px;box-shadow:0 14px 48px #102a4840;border:1px solid #dae5eb}
header,footer,.line{display:flex;align-items:center;gap:9px}
header{position:sticky;top:0;z-index:1;cursor:grab;touch-action:none;user-select:none}
header.dragging{cursor:grabbing}
header{background:#10334a;color:white;padding:15px 18px;font-size:16px;font-weight:bold}
i{background:#84e6cb;color:#10334a;border-radius:8px;padding:3px 8px;font-style:normal}
span{margin-left:auto;font-size:12px;color:#c3d7e3}
button{cursor:pointer;border:0;border-radius:9px;padding:10px;background:#ecf2f6;color:#214663;font:bold 14px "Microsoft YaHei"}
header button{background:#ffffff18;color:white;padding:4px 9px}
main{padding:18px}
.line{justify-content:space-between;color:#60778c;font-size:13px}
b{color:#087865;background:#def7ef;padding:3px 10px;border-radius:16px}
article{margin:14px 0;background:#f2f6fa;padding:12px;border-radius:10px;overflow-wrap:anywhere}
small{color:#647b90}strong{display:block;margin-top:4px}
footer button{flex:1}#go{background:#087f70;color:white;flex:2}
button:disabled{opacity:.46;cursor:default}
p{font-size:12px;color:#935312;background:#fff6e6;padding:9px;border-radius:8px}
hr{border:0;border-top:1px solid #e7edf2;margin:16px 0}
#logs{font-size:12px;max-height:125px;overflow:auto;color:#34536a}
#logs div{padding:4px 0}time{font:12px monospace;color:#71869a;margin-right:9px}
#clear{font-size:12px;background:none;padding:3px}
</style>
<section><header title="按住标题栏拖动"><i>选</i> 沈师选课助手<span id="mini">待机</span><button id="fold" title="收起或展开">收起</button></header>
<main><div id="home" hidden><div class="line"><b>已加载</b>v3.9</div>
<article><strong>选课</strong>进入选课页面并查询课程，出现课程列表后即可操作。</article>
<article><strong>评教</strong>进入教学评价页面，打开未评教师的评价表。</article>
<small>识别到页面内容后会自动切换。当前不会点击或提交。</small></div><div id="course"><div class="line"><b id="state">待机</b><div>尝试 <em id="count">0</em> 次 · 本次已选 <em id="progress">0/1</em> 门</div></div>
<article><small id="label">仅选名称含“网课”的课程</small><strong id="target"></strong></article>
<label>本次新增 <select id="goal"><option value="1">1 门</option><option value="2">2 门</option></select></label>　
<label><input type="checkbox" id="auto" checked> 自动点击确认弹窗</label>
<p id="hint"></p>
<footer><button id="go">开始选课</button><button id="pause">暂停</button><button id="stop">停止</button></footer>
</div>
<div id="rating" hidden>
<div class="line"><b id="phase">待机</b><div>已点击提交 <strong style="display:inline" id="num">0</strong> 次</div></div>
<article><small>本页评教</small><strong id="info"></strong></article>
<label><input type="checkbox" id="batch"> 自动提交、确认并继续下一位</label>
<p>按每题第一项填写，默认第一项为优秀。会覆盖已有选择。批量模式会直接提交，停止无法撤回。</p>
<footer><button style="background:#087f70;color:white;flex:2" id="fill">填写当前教师</button><button id="halt" disabled>停止</button></footer>
</div><hr><div class="line">运行记录<button id="clear">清空</button></div><div id="logs" aria-live="polite"></div></main></section>`;
const el=id=>root.getElementById(id);
const handle=root.querySelector('header');
let drag=null;
function placePanel(x,y){
 const box=host.getBoundingClientRect();
 if(!box.width||!box.height)return;
 const left=Math.max(0,Math.min(x,document.documentElement.clientWidth-box.width));
 const top=Math.max(0,Math.min(y,document.documentElement.clientHeight-box.height));
 Object.assign(host.style,{right:'auto',left:left+'px',top:top+'px'});
}
function keepOnScreen(){
 if(!host.style.left)return;
 const box=host.getBoundingClientRect();
 placePanel(box.left,box.top);
}
handle.addEventListener('pointerdown',event=>{
 if(!event.isPrimary||event.button!==0||event.target.closest('button'))return;
 const box=host.getBoundingClientRect();
 handle.setPointerCapture(event.pointerId);
 drag={id:event.pointerId,x:event.clientX-box.left,y:event.clientY-box.top};
 handle.classList.add('dragging');
});
handle.addEventListener('pointermove',event=>{
 if(drag?.id===event.pointerId)placePanel(event.clientX-drag.x,event.clientY-drag.y);
});
function endDrag(event){
 if(drag?.id!==event.pointerId)return;
 drag=null;
 handle.classList.remove('dragging');
}
for(const type of ['pointerup','pointercancel','lostpointercapture'])handle.addEventListener(type,endDrag);
window.addEventListener('resize',keepOnScreen);
new ResizeObserver(keepOnScreen).observe(host);

const wins=new Set();
let mode='待机',locked=null,timer,attempts=0;
const active=()=>mode==='运行中';
const visible=e=>e && typeof e.getClientRects==="function" && e.getClientRects().length && getComputedStyle(e).visibility==='visible' && !e.matches(':disabled,[aria-disabled=true],.disabled');
const buttons='button[id^="btn-xk"]';
const clean=e=>(e?.innerText||'').replace(/\s+/g,'');
// 教务页面会替换数组原型方法，选课路径直接遍历 DOM 集合。
function match(items,test){
 for(const item of items)if(test(item))return item;
}
function visibleItems(items){
 const result=[];
 for(const item of items)if(visible(item))result.push(item);
 return result;
}
function headings(){
 return visibleItems(document.querySelectorAll('.kc_head h3'));
}
const first=()=>headings()[0];
const courseName=h=>clean(h.querySelector('[id^="kcmc_"] a'));
function available(btn){
 const row=btn.closest('tr');
 if(!row||!visible(btn)||clean(btn)!=='选课')return false;
 const cell=row.querySelector('td.rsxx');
 if(!visible(cell)||visible(row.querySelector('td.full')))return false;
 const m=clean(cell).match(/^(\d+)[\/／](\d+)$/);
 return m && +m[1]<+m[2];
}
function log(msg){
 const row=document.createElement('div'),t=document.createElement('time');
 t.textContent=new Date().toTimeString().slice(0,8);
 row.append(t,msg);el('logs').prepend(row);
 if(el('logs').childElementCount>60)el('logs').lastChild.remove();
}
function draw(){
 el('target').textContent=locked?.name||'只检查课名含“网课”的课程，达到本次目标即停止';
 el('count').textContent=attempts;
 el('state').textContent=el('mini').textContent=mode;
 el('go').textContent=locked?'继续':'开始循环选课';
 el('go').disabled=active()||(!locked&&!first()&&!queryButton());
 el('pause').disabled=!active();el('stop').disabled=!locked;
 el('auto').disabled=el('goal').disabled=!!locked;
 el('progress').textContent=wins.size+'/'+el('goal').value;
 el('hint').textContent='每轮先点通识选修课，再点查询。无结果时等 10 秒重试。只选已选人数小于容量的班。'+(el('auto').checked?'自动确认选课，提交后无法撤回。':'弹窗需手动处理。');
}
function change(next,msg){
 clearTimeout(timer);mode=next;log(msg);draw();
}
function dialog(){return match(document.querySelectorAll('[id=btn_ok],[id=btn_confirm]'),visible)}
function pause(msg){change('已暂停',msg)}
function finishCourse(msg){
 locked=null;change(msg,msg);
}
function step(fn){
 if(!active())return;
 try{fn()}catch(error){
  console.error('选课助手',error);
  pause('执行异常，已暂停：'+error.message);
 }
}
function later(fn,ms=200){if(active())timer=setTimeout(()=>step(fn),ms)}
function queryButton(){
 return match(document.querySelectorAll('button[name="query"],#searchBox button'),b=>visible(b)&&clean(b)==='查询');
}
function repeat(){
 locked.name='第 '+locked.round+' 轮结束，10 秒后重新查询';
 log(locked.name);draw();
 later(beginRound,10000);
}
function elective(){
 return match(document.querySelectorAll('#nav_tab a'),a=>visible(a)&&/^通识选修课?$/.test(clean(a)));
}
function selected(){
 return elective()?.parentElement.classList.contains('active');
}
function beginRound(){
  if(dialog())return pause('请先处理已有弹窗');
  if(match(document.querySelectorAll('.nodata'),e=>visible(e)&&clean(e).includes('当前不属于选课阶段')))
   return pause('当前不属于选课阶段');
  const tab=elective();
  if(!tab)return pause('未找到通识选修课标签');
  locked={round:locked.round+1,index:0,keys:[],tried:new Set(),wait:0,name:'第 '+(locked.round+1)+' 轮，切换到通识选修课'};
  log(locked.name);draw();tab.click();
  later(runQuery,600);
}
function runQuery(){
  if(dialog())return pause('请先处理已有弹窗');
  if(!selected()||!queryButton()){
   if(++locked.wait>=30)return pause('通识选修课或查询按钮未就绪');
   return later(runQuery);
  }
  const query=queryButton();
  if(!query)return pause('查询按钮不可用，请检查登录状态');
  const old=first();
  locked.wait=0;locked.name='第 '+locked.round+' 轮，查询通识选修课';
  log(locked.name);draw();query.click();
  function waitForResults(){
   if(dialog())return pause('查询出现弹窗，请核对');
   const h=first();
   if(h&&h!==old)return scan();
   if(!h&&locked.wait>=9&&document.body.innerText.includes('该类型无可选课程'))return repeat();
   if(++locked.wait>=50){log('查询未返回新列表');return repeat()}
   later(waitForResults);
  }
  later(waitForResults);
}
function response(){
 const ok=dialog();
 if(ok){
  const box=ok.closest('.modal,.bootbox,[role=dialog],.layui-layer')||ok.parentElement;
  const s=clean(box);
  if(!el('auto').checked||box===document.body||/退选|退课|删除|缴费|支付|注销/.test(s))
   return pause('请手动核对弹窗');
  const failed=/已满|无余量|容量不足|人数已达|选课失败|时间冲突|余量不足|名额不足/.test(s);
  const success=!failed&&/选课成功|选择成功|已成功选|选课操作成功/.test(s);
  const confirm=/确认|确定|是否/.test(s)&&/选课|选择|选中|选该|选此/.test(s);
  if(!failed&&!success&&!confirm)return pause('未知弹窗，请核对选课结果');
  if(locked.last!==s){
   if(!failed&&!success&&locked.confirmed)return pause('重复确认，请手动核对');
   locked.last=s;
   locked.confirmed=true;
   locked.result=success?'success':failed?'failed':'';
   locked.wait=0;
   log(s.slice(0,80));ok.click();
  }
 }else{
  if(locked.result==='success'||/状态[:：]已选/.test(clean(locked.heading))){
   wins.add(locked.course);
   if(wins.size>=Number(el('goal').value))return finishCourse('选课成功');
   locked.submitting=false;
   log('已选 '+wins.size+' 门 · '+locked.course+'，继续查找下一门');
   draw();return later(beginRound,1000);
  }
  if(locked.result==='failed'){
   locked.submitting=false;
   return later(scan);
  }
 }
 if(++locked.wait>50)return pause('结果未明，请核对后停止');
 later(response);
}
function scan(){
 if(!selected())return pause('已离开通识选修课');
 if(dialog())return pause('请先处理已有弹窗');
 const list=headings(), h=list[locked.index];
 for(const [i,key] of locked.keys.entries())if(!list[i]||clean(list[i]).split('状态')[0]!==key)
  return pause('课程列表发生变化，请停止并重新检查');
 if(!list.length)return repeat();
 if(!h){
  const more=match(document.querySelectorAll('a,button,span,div'),e=>visible(e)&&/^[\[【]?点(?:此|击)查看更多[\]】]?$/.test(clean(e))&&!e.children.length);
  if(!locked.loading){
   if(!more)return repeat();
   locked.loading=true;locked.wait=0;log('加载更多课程');more.click();
  }
  if(++locked.wait>50)return repeat();
  return later(scan);
 }
 locked.loading=false;
 function advance(){
  locked.index++;locked.opened=false;locked.wait=0;
  later(scan);
 }
 locked.keys[locked.index]=clean(h).split('状态')[0];
 const name=courseName(h);
 if(wins.has(name)||!name.includes('网课')||!/状态[:：]未选/.test(clean(h)))return advance();
 locked.name='第 '+locked.round+' 轮 · '+(locked.index+1)+'/'+list.length+' '+name;draw();
 const panel=h.closest('.panel-info');
 const toggle=h.closest('.kc_head')?.querySelector('.expand_close');
 if(!panel||!toggle)return pause('无法定位课程展开按钮');
 const rows=visibleItems(panel.querySelectorAll(buttons));
 if(!rows.length){
  if(!locked.opened){
   locked.opened=true;locked.wait=0;log('检查 '+name);
   if(toggle.classList.contains('expand1'))toggle.click();
  }
  if(++locked.wait>30){log(name+' 未加载教学班，跳过');return advance()}
  return later(scan);
 }
 const btn=match(rows,b=>available(b)&&!locked.tried.has(locked.index+'|'+b.id));
 if(!btn){
  const counts=[];
  for(const b of rows){
   const row=b.closest('tr');
   const cell=match(row.querySelectorAll('.full,.rsxx'),visible);
   counts.push(clean(cell)||'余量未知');
  }
  log(name+' '+counts.join('、'));
  return advance();
 }
 locked.tried.add(locked.index+'|'+btn.id);
 Object.assign(locked,{heading:h,course:name,name:btn.closest('tr').innerText.trim(),submitting:true,confirmed:false,last:'',result:'',wait:0});
 attempts++;draw();log('点击选课 '+locked.name);btn.click();later(response);
}
el('go').onclick=()=>{
 if(active())return;
 if(!locked){
  wins.clear();locked={round:0};attempts=0;
 }
 change('运行中','按顺序检查课程');
 step(locked.submitting?response:beginRound);
};
el('pause').onclick=()=>pause('手动暂停');
el('stop').onclick=()=>{locked=null;change('已停止','已停止后续操作')};
el('clear').onclick=()=>el('logs').replaceChildren();
el('goal').onchange=()=>{wins.clear();change('待机','下次启动按新目标计数')};
el('auto').onchange=draw;
el('fold').onclick=()=>{const m=root.querySelector('main');m.hidden=!m.hidden;el('fold').textContent=m.hidden?'展开':'收起'};

// 评教功能改编自 menghua 的评教助手 6.5
const submit=()=>document.getElementById('btn_xspj_tj');
const radios=()=>[...document.querySelectorAll('input.radio-pjf[type=radio]')];
function pending(){
 return [...new Set([...document.querySelectorAll('tr,td,a,span')]
 .filter(e=>visible(e)&&e.innerText.trim()==='未评')
 .map(e=>e.querySelector('a,span')?.closest('a') || e.closest('a') || e.querySelector('span') || e)
 .map(e=>e.closest('tr')||e))];
}
let epoch=0,busy=false,submitted=0,rating=null;
function refresh(){
 el('info').textContent='可见未评 '+pending().length+' 位 · 当前 '+new Set(radios().map(r=>r.name)).size+' 题';
 el('fill').textContent=el('batch').checked?'开始批量评教':'填写当前教师';
 el('num').textContent=submitted;
}
function status(msg){el('mini').textContent=el('phase').textContent=msg;log(msg)}
function finish(msg){
 epoch++;busy=false;el('fill').disabled=el('batch').disabled=false;el('halt').disabled=true;
 refresh();status(msg);
}
el('halt').onclick=()=>finish('已停止');
el('batch').onchange=refresh;
async function evaluatePage(){
 if(busy)return;
 const token=++epoch, batch=el('batch').checked;
 busy=true;submitted=0;refresh();
 el('fill').disabled=el('batch').disabled=true;el('halt').disabled=false;
 const check=()=>{if(token!==epoch)throw Error('已停止')};
 const wait=async ms=>{await new Promise(r=>setTimeout(r,ms));check()};
 try{
 if(dialog())return finish('请先处理已有弹窗');
 if(batch){
 const page=[...document.querySelectorAll('select')].find(s=>visible(s)&&['15','30'].every(n=>[...s.options].some(o=>o.text.trim()===n)));
 if(page && Number(page.selectedOptions[0]?.text)<30){
 status('调整为每页 30 条');
 [...page.options].find(o=>o.text.trim()==='30').selected=true;
 page.dispatchEvent(new Event('change',{bubbles:true}));await wait(3000);
 }
 }
 for(let round=0;round<100;round++){
 check();refresh();
 if(dialog())return finish('请核对弹窗');
 const rows=pending();
 if(!rows.length && !visible(submit()))return finish('本页未发现可评对象');
 if(batch && rows.length){
 const row=rows[0];
 const target=[...row.querySelectorAll('a,span,td'),row].find(e=>visible(e)&&e.innerText.trim()==='未评');
 if(!target)return finish('请手动选择教师');
 status('打开未评教师');target.click();await wait(2000);
 }
 const button=submit(),groups=new Map();
 for(const r of radios()){
 if(!r.name)return finish('题目缺少分组，请核对');
 if(!groups.has(r.name))groups.set(r.name,r);
 }
 if(!visible(button)||!groups.size||dialog())return finish('请打开可评教师并核对页面');
 for(const r of groups.values()){
 check();
 if(!r.isConnected||r.matches(':disabled'))return finish('选项不可用，请核对');
 const label=r.labels?.[0]?.innerText?.trim();
 if(label && !label.includes('优秀') && /良好|一般|不合格|及格|较差/.test(label))return finish('首项不是优秀，请核对');
 r.click();
 }
 refresh();
 if(!batch)return finish('已填写，请核对后提交');
 status('已填写，准备提交');await wait(1000);
 if(button!==submit()||!visible(button)||dialog()||[...groups.values()].some(r=>!r.isConnected||!r.checked))return finish('页面有变化，请核对');
 button.click();submitted++;refresh();status('等待提交提示');
 let ok;
 for(let i=0;i<10;i++){await wait(500);ok=document.getElementById('btn_ok');if(visible(ok))break}
 if(!visible(ok))return finish('未见确定弹窗，请核对');
 const message=ok.closest('[role=dialog],.modal,.bootbox')?.innerText||'';
 if(/失败|错误|未完成|未填写|不可提交/.test(message))return finish('提交异常，请核对');
 ok.click();await wait(2000);refresh();
 if(dialog())return finish('请核对后续弹窗');
 const left=pending().length;
 if(!left)return finish('本页未见未评，请核对结果');
 if(left>=rows.length)return finish('未评数量未减少，请核对');
 }
 finish('已达本轮上限');
 }catch(e){if(token===epoch)finish('已暂停：'+e.message)}
}
el('fill').onclick=evaluatePage;

function mount(){
 if(!document.body)return;
 if(busy||locked){
  if(!host.isConnected)document.body.append(host);
  return;
 }
 const course=first()||document.querySelector(buttons);
 const isEval=!!(submit()||document.querySelector('input.radio-pjf[type=radio]')||
 (!course && /评教|教学评价|教师评价/.test(document.title+document.body.textContent) && pending().length));
 const closed=match(document.querySelectorAll('.nodata'),e=>visible(e)&&e.innerText.includes('当前不属于选课阶段'));
 const coursePage=course||closed||(/自主选课/.test(document.title)&&queryButton());
 const idle=!coursePage&&!isEval;
 if(idle && window!==window.top){host.remove();rating=null;return}
 const next=idle?'home':isEval?'rating':'course';
 if(!host.isConnected)document.body.append(host);
 if(next!==rating){
  rating=next;
  for(const id of ['home','course','rating'])el(id).hidden=next!==id;
  root.querySelector('i').textContent=idle?'沈':isEval?'评':'选';
  root.querySelector('i').nextSibling.nodeValue=idle?' 沈师教务助手':isEval?' 沈师评教助手':' 沈师选课助手';
  el('mini').textContent=idle?'待机':isEval?el('phase').textContent:mode;
  log(idle?'助手已加载，等待进入功能页':isEval?'评教面板就绪':'面板就绪，请核对课程');
 }
 // Keep the parent panel clear of a same-origin embedded assistant.
 const childActive=idle && match(document.querySelectorAll('iframe,frame'),f=>{
  try{return f.getBoundingClientRect().width>100 && f.getBoundingClientRect().height>100 &&
   getComputedStyle(f).visibility==='visible' && !!f.contentDocument?.getElementById(host.id)}
  catch{return false}
 });
 host.style.setProperty('display',childActive?'none':'block','important');
 if(isEval)refresh();else if(coursePage){
  draw();
  if(closed){
   el('state').textContent=el('mini').textContent='未开放';
   el('target').textContent='教务系统提示当前不属于选课阶段';
   el('go').disabled=true;
   el('hint').textContent='选课开放后，请查询课程并核对目标。';
  }
 }
}
setInterval(mount,800);mount();
})();
