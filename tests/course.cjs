const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const row=(id,n)=>`<tr><td>${n}</td><td><button id="btn-xk-${id}" onclick="choose(${id})">选课</button></td></tr>`;
const group=(id,rows)=>`<div onclick="events.push('open${id}');this.nextElementSibling.hidden=false">课程${id} 教学班个数：1 状态：未选</div><table hidden><tr><th>已选/容量</th><th>操作</th></tr>${rows}</table>`;
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const p=await browser.newPage();
  p.setDefaultTimeout(6000);
  async function load(html){
   await p.goto('about:blank');
   await p.setContent(html+`<div class="modal" hidden></div><script>
    window.events=[];
    function popup(text,action){
     const box=document.querySelector('.modal');
     box.hidden=false;box.innerHTML=text+'<button id="btn_ok">确定</button>';
     box.lastChild.onclick=()=>{events.push(text);box.hidden=true;action?.()};
    }
    function choose(id){
     events.push(id);
     popup(id===6?'确认退选？':'是否确认选课？',()=>popup(id===3?'容量不足':'选课成功'));
    }
   </script>`);
   await p.addScriptTag({path:path.join(__dirname,'../SYNU-v3.3.user.js')});
   await p.click('#go');
  }
  await load(group(1,row(1,'已满')+row(2,'5/5')+row(0,'--'))+
    '<a onclick="this.replaceWith(document.querySelector(\'template\').content.cloneNode(true))">[点此查看更多]</a><template>'+
    group(2,row(3,'2/3')+row(4,'0 / 3')+row(5,'1/3'))+'</template>');
  await p.locator('#state').getByText('选课成功').or(p.locator('#state',{hasText:'选课成功'})).waitFor();
  assert.deepEqual(await p.evaluate(()=>events),['open1','open2',3,'是否确认选课？','容量不足',4,'是否确认选课？','选课成功']);
  await load('<table>'+row(6,'1/2')+'</table>');
  await p.locator('#state',{hasText:'已暂停'}).waitFor();
  assert.deepEqual(await p.evaluate(()=>events),[6]);
  await load('<table>'+row(7,'1/2')+'</table>');
  await p.click('#stop');
  await p.waitForTimeout(450);
  assert.deepEqual(await p.evaluate(()=>events),[7]);
  console.log('Course checks passed');
 }finally{await browser.close()}
})();
