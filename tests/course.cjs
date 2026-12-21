const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const row=(id,n)=>`<tr><td hidden>1</td><td class="full" ${n==='已满'?'':'hidden'}>已满</td><td class="rsxx" ${n==='已满'?'hidden':''}>${n==='已满'?'1/5':n}</td><td><button id="btn-xk-${id}" onclick="choose(${id})">选课</button></td></tr>`;
const group=(id,rows,name='课程（超星网课）')=>`<div class="panel panel-info"><div class="kc_head"><h3><span id="kcmc_${id}"><a>${name}</a></span>教学班个数：1 状态：未选</h3>
<a class="expand_close expand1" onclick="events.push('open${id}');this.parentElement.nextElementSibling.hidden=false">展开关闭</a></div>
<table hidden><tr><th>已选/容量</th><th>操作</th></tr>${rows}</table></div>`;
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const p=await browser.newPage();
  p.setDefaultTimeout(6000);
  async function load(html,goal=1){
   await p.goto('about:blank');
   if(!html.includes('name="query"'))html=`<title>自主选课</title><button name="query" onclick="events.push(document.querySelector('#nav_tab a').parentElement.className==='active'?'query':'early');document.querySelector('main').innerHTML=document.querySelector('main').innerHTML">查询</button><main>${html}</main>`;
   const tabs=`<ul id="nav_tab"><li class="active">主修课程</li><li><a onclick="events.push('tab');this.parentElement.className='';setTimeout(()=>this.parentElement.className='active',750)">通识选修课</a></li></ul>`;
   await p.setContent(tabs+html+`<div class="modal" hidden></div><script>
    window.events=[];
    // Reproduce the site's incompatible callback signature in the page realm.
    for(const key of ['filter','map','some','find']){
     const original=Array.prototype[key];
     Array.prototype[key]=function(fn,ctx){
      return original.call(this,(item,index)=>fn.call(ctx,index,item,this));
     };
    }
    function popup(text,action){
     const box=document.querySelector('.modal');
     box.hidden=false;box.innerHTML=text+'<button id="btn_ok">确定</button>';
     box.lastChild.onclick=()=>{events.push(text);box.hidden=true;action?.()};
    }
    function choose(id){
     events.push(id);
     popup(id===6?'确认退选？':'是否确认选课？',()=>popup(id===3?'对不起，该教学班已无余量，不可选！':'选课成功'));
    }
   </script>`);
   await p.addScriptTag({path:path.join(__dirname,'../SYNU-v3.9.user.js')});
   await p.selectOption('#goal',String(goal));
   await p.click('#go');
  }
  await load(group(8,row(8,'0/10'),'世界地理')+group(1,row(1,'已满')+row(2,'5/5')+row(0,'--'))+
    '<a onclick="this.replaceWith(document.querySelector(\'template\').content.cloneNode(true))">[点此查看更多]</a><template>'+
    group(2,row(3,'2/3')+row(4,'0 / 3')+row(5,'1/3'))+'</template>');
  await p.locator('#state').getByText('选课成功').or(p.locator('#state',{hasText:'选课成功'})).waitFor();
  assert.deepEqual(await p.evaluate(()=>events),['tab','query','open1','open2',3,'是否确认选课？','对不起，该教学班已无余量，不可选！',4,'是否确认选课？','选课成功']);
  await load(group(11,row(11,'1/2')+row(12,'1/3'))+group(13,row(13,'0/3'))+
    group(14,row(14,'0/5'),'艺术网课')+group(15,row(15,'0/5'),'其他网课'),2);
  await p.locator('#state',{hasText:'选课成功'}).waitFor({timeout:12000});
  assert.equal(await p.innerText('#progress'),'2/2');
  assert.deepEqual((await p.evaluate(()=>events)).filter(Number.isInteger),[11,14]);
  await load(group(6,row(6,'1/2')));
  await p.locator('#state',{hasText:'已暂停'}).waitFor();
  assert.deepEqual(await p.evaluate(()=>events),['tab','query','open6',6]);
  await load(group(7,row(7,'1/2')));
  await p.locator('.modal').waitFor();
  await p.click('#stop');
  await p.waitForTimeout(450);
  assert.deepEqual(await p.evaluate(()=>events),['tab','query','open7',7]);
  await load(`<title>自主选课</title><button name="query" onclick="events.push(document.querySelector('#nav_tab a').parentElement.className==='active'?'query':'early');setTimeout(()=>{document.querySelector('main').replaceChildren(document.querySelector('template').content.cloneNode(true));document.querySelector('template').remove()},350)">查询</button>
   <main>该类型无可选课程！</main>
   <template>${group(1,row(1,'已满'))}</template>
   <template>${group(2,row(2,'1/2'),'线下课程')+group(1,row(1,'1/2'))}</template>`);
  await p.locator('#state',{hasText:'选课成功'}).waitFor({timeout:30000});
  await p.waitForTimeout(10500);
  assert.deepEqual(await p.evaluate(()=>events),['tab','query','open1','tab','query','open1',1,'是否确认选课？','选课成功']);
  await load('<title>自主选课</title><button name="query" onclick="events.push(1)">查询</button>');
  await p.click('#stop');
  await p.waitForTimeout(10500);
  assert.deepEqual(await p.evaluate(()=>events),['tab']);
  await load(group(9,row(9,'1/2')));
  await p.evaluate(()=>{document.querySelector('button[name=query]').click=()=>{throw Error('模拟查询异常')}});
  await p.locator('#state',{hasText:'已暂停'}).waitFor();
  assert.match(await p.locator('#logs').innerText(),/模拟查询异常/);
  const panel=p.locator('#synu-course-panel');
  const dragTo=async(x,y)=>{
   const box=await panel.boundingBox();
   await p.mouse.move(box.x+65,box.y+25);
   await p.mouse.down();
   await p.mouse.move(x+65,y+25,{steps:5});
   await p.mouse.up();
  };
  await dragTo(70,80);
  let box=await panel.boundingBox();
  assert.equal(box.x,70);
  assert.equal(box.y,80);
  await p.click('#fold');
  assert.equal(await p.locator('#go').isVisible(),false);
  assert.equal((await panel.boundingBox()).x,70);
  await dragTo(1100,670);
  box=await panel.boundingBox();
  assert.ok(box.x>800&&box.x+box.width<=1280&&box.y+box.height<=720);
  await p.click('#fold');
  await p.locator('#go').waitFor();
  const fits=()=>p.waitForFunction(()=>{
   const b=document.getElementById('synu-course-panel').getBoundingClientRect();
   return b.left>=0&&b.top>=0&&b.right<=innerWidth&&b.bottom<=innerHeight;
  });
  await fits();
  await p.setViewportSize({width:460,height:490});
  await fits();
  assert.equal(await p.locator('#state').innerText(),'已暂停');
  console.log('Course and panel drag checks passed');
 }finally{await browser.close()}
})();
