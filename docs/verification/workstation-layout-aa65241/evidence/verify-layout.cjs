const {chromium}=require('C:/Users/abc/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const origin=process.env.BENCH_ORIGIN||'http://127.0.0.1:5173'
const result=[]
const schema=['车型','车辆类别','车长 × 车宽 × 车高','轴距 / 轮距','质心高度','质心位置','轮胎半径','动力类型','当前档案','试验质量','轮胎因子 / 制动 / 转向','最大扭矩','最高转速','风阻系数','主减速比','前进挡齿比','倒挡齿比','自动换挡','换挡时间','转动惯量系数','扭矩曲线','转向曲线','路面摩擦 μ','生效方式','模式','Run 状态','引擎连接','帧号 / 仿真时间','自车车速','参与者数量']
;(async()=>{
const b=await chromium.launch({executablePath:'C:/Users/abc/AppData/Local/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-win64/chrome-headless-shell.exe',headless:true})
try{
for(const theme of ['light','dark']){
 const ctx=await b.newContext({colorScheme:theme,viewport:{width:1920,height:1080},reducedMotion:'reduce'})
 const page=await ctx.newPage()
 const errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/*',r=>['GET','HEAD','OPTIONS'].includes(r.request().method())?r.continue():r.abort())
 await page.goto(origin+'/',{waitUntil:'domcontentloaded'})
 await page.locator('.metrics').waitFor()
 await page.waitForFunction(()=>!document.querySelector('.mode .capability')?.textContent.includes('读取'),{},{timeout:12000})
 for(const [width,height] of [[1920,1080],[1440,900],[1280,800],[1024,768],[768,1024],[390,844]]){
  await page.setViewportSize({width,height})
  await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
  const metrics=await page.evaluate(()=>{
   const el=s=>document.querySelector(s), box=e=>e.getBoundingClientRect()
   const view=el('.viewport'),dock=el('.deck'),foot=el('.bottom-bar'),dash=el('.dashboard')
   const d=box(dock),v=box(view)
   const slotButtons=[...dock.querySelectorAll(':scope > button')]
   return {width:innerWidth,viewportHeight:box(view).height,bottom:box(foot).bottom,
    dashboardScroll:dash.scrollHeight-dash.clientHeight,
    horizontal:document.documentElement.scrollWidth-innerWidth,
    dockOverflow:dock.scrollWidth-dock.clientWidth,
    dockInside:d.left>=v.left&&d.right<=v.right+1&&d.top>=v.top&&d.bottom<=v.bottom,
    slotInside:slotButtons.every(e=>{let r=box(e);return r.left>=d.left&&r.right<=d.right+1&&r.top>=d.top&&r.bottom<=d.bottom+1}),
    mainValuesVisible:[...el('.metrics').querySelectorAll('.metric b')].every(e=>e.scrollWidth<=e.clientWidth+1),
    metricsCount:el('.metrics').children.length,
    slots:slotButtons.map(e=>e.getAttribute('aria-label')),
    unitUnderlined:[...el('.metrics').querySelectorAll('u')].some(e=>getComputedStyle(e).textDecorationLine.includes('underline'))}
  })
  assert.equal(metrics.horizontal,0)
  assert.equal(metrics.dockOverflow,0)
  assert.equal(metrics.dockInside,true)
  assert.equal(metrics.slotInside,true)
  assert.equal(metrics.mainValuesVisible,true)
  assert.equal(metrics.metricsCount,7)
  assert.equal(metrics.slots.length,7)
  assert.equal(metrics.unitUnderlined,false)
  if(width>=1024){assert.ok(metrics.bottom<=height+1);assert.equal(metrics.dashboardScroll,0)}
  if(width>=1280||width===390)await page.screenshot({path:__dirname+'/final-'+theme+'-'+width+'.png'})
  await page.locator('[data-testid=status-strip]').click()
  const dialog=page.getByRole('dialog',{name:'几何与动力学详细参数'})
  await dialog.waitFor()
  await page.getByRole('button',{name:'关闭详细参数'}).waitFor()
  await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='关闭详细参数')
  assert.deepEqual(await dialog.locator('dt').allTextContents(),schema)
  const dd=await dialog.evaluate(e=>{
   const r=e.getBoundingClientRect(),scroll=e.querySelector('.detail')
   return {inside:r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1,
    fixedHeader:!!e.querySelector('.drawer-head'),overflow:e.scrollWidth-e.clientWidth,
    clipped:[...e.querySelectorAll('dd')].filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>x.textContent),
    rows:e.querySelectorAll('.wheel-table tbody tr').length}
  })
  assert.ok(dd.inside);assert.equal(dd.overflow,0);assert.deepEqual(dd.clipped,[])
  await dialog.locator('h2').click()
  assert.ok(await dialog.evaluate(e=>e.contains(document.activeElement)))
  const address=page.url()
  await page.keyboard.press('r')
  assert.equal(page.url(),address)
  await page.getByRole('button',{name:'关闭详细参数'}).focus()
  await page.keyboard.press('Shift+Tab')
  assert.ok(await dialog.evaluate(e=>e.contains(document.activeElement)))
  await page.keyboard.press('Tab')
  assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute('aria-label')),'关闭详细参数')
  if(width===1920||width===390){
   await dialog.locator('.detail').evaluate(e=>{e.scrollTop=0})
   await page.mouse.move(8,8)
   await page.screenshot({path:__dirname+'/drawer-'+theme+'-'+width+'.png'})
   await dialog.locator('.wheel-table-wrap').scrollIntoViewIfNeeded()
   if(width===1920)await page.screenshot({path:__dirname+'/wheels-'+theme+'.png'})
  }
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('[data-testid=status-detail-dialog]').count(),0)
  assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute('data-testid')),'status-strip')
  result.push({theme,width,height,metrics,detail:dd})
 }
 await page.setViewportSize({width:1280,height:800})
 await page.getByRole('button',{name:'收起侧栏'}).count().then(async n=>{if(n)await page.getByRole('button',{name:'收起侧栏'}).click()})
 await page.goto(origin+'/?mode=multi-vut',{waitUntil:'domcontentloaded'})
 await page.locator('.deck.multi').waitFor()
 for(const width of [1920,1280,768]){
  await page.setViewportSize({width,height:1080})
  const count=await page.locator('.deck > button').count()
  assert.equal(count,8)
  assert.ok(await page.locator('.deck').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
 }
 assert.deepEqual(errors,[])
 await ctx.close()
}
fs.writeFileSync(__dirname+'/layout-results.json',JSON.stringify({origin,passed:result},null,2))
console.log('PASS',result.length,'theme/size cases, 2 multi-mode cases at 3 widths, 30 detailed fields, modal keyboard and focus')
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})

