const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {pathToFileURL}=require('node:url')
const path=require('node:path')
async function test(){
 const browser=await chromium.launch({channel:'msedge'})
 try{
 const p=await browser.newPage({viewport:{width:1180,height:820}})
 p.setDefaultTimeout(8000)
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.on('request',r=>{if(!r.url().startsWith('file:'))errors.push(r.url())})
 await p.goto(pathToFileURL(path.resolve(__dirname,'../demo/双账号换课-demo.html')).href)
 if(process.argv.includes('--preview'))await p.screenshot({path:'demo/双账号换课预览.png',fullPage:true})
 const click=id=>p.click('#'+id), select=(id,index)=>p.selectOption('#'+id,{index})
 await click('swap')
 assert.equal(await p.innerText('#cls'),'0001')
 await click('swap')
 await select('to',0)
 assert(await p.isDisabled('#start'))
 await select('to',1)
 for(const i of [2,3]){
  await select('scene',i)
  assert(await p.isDisabled('#start'))
 }
 await select('scene',0)
 await click('start')
 await click('cancel')
 assert(await p.isEnabled('#start'))
 for(const [index,state] of [[0,'已停止'],[0,'换课完成'],[1,'换课完成'],[4,'演示超时'],[5,'退选失败']]){
  await select('scene',index)
  await click('start')
  await click('go')
  if(state==='已停止'){
   await p.getByText('等待余量',{exact:true}).waitFor()
   await click('stop')
  }
  await p.locator('#state').filter({hasText:state}).waitFor()
  const note=await p.innerText('#note')
  assert.equal(note.includes('B 已选上'),state==='换课完成')
  assert.equal(note.includes('A 保留课程'),index===5)
  if(index===1)assert.match(await p.innerText('#log'),/B 已选上.*A 退选成功/s)
  await click('reset')
 }
 await click('historyTab')
 assert.equal(await p.locator('details').count(),5)
 assert.deepEqual(errors,[])
 console.log('All demo scenarios passed')
 }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
