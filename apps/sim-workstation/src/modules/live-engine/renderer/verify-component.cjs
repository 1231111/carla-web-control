// Native Vue component verification with original recorded responses only.
// Every engine/API request is intercepted. No live backend or engine is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const repo=path.resolve(__dirname,'../../../../../..'),appRoot=path.join(repo,'apps/sim-workstation');
const output=path.join(repo,'docs/verification/vue-live-lidar-2026-12-04'),base='http://127.0.0.1:5196';
const source=path.join(repo,'docs/verification/lidar-presentation-2026-12-03/recorded-lidar.json');
const raw=fs.readFileSync(source,'utf8'),recorded=JSON.parse(raw),hash=createHash('sha256').update(raw).digest('hex');
const road=JSON.parse(fs.readFileSync(path.join(repo,'docs/verification/pointcloud-presentation-2026-12-03/capture-road.json'),'utf8'));
const status=JSON.parse(fs.readFileSync(path.join(repo,'docs/verification/pointcloud-presentation-2026-12-03/capture-status.json'),'utf8'));
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function start(){const child=spawn(process.execPath,[path.join(appRoot,'node_modules/vite/bin/vite.js'),'--config','vite.platform.config.ts','--host','127.0.0.1','--port','5196','--strictPort'],{cwd:appRoot,stdio:['ignore','pipe','pipe'],windowsHide:true});let logs='';child.stdout.on('data',v=>logs+=v);child.stderr.on('data',v=>logs+=v);const until=Date.now()+15000;while(Date.now()<until&&child.exitCode===null){try{if((await fetch(base)).ok)return child;}catch{}await wait(50);}child.kill();throw Error(logs);}
async function main(){fs.mkdirSync(output,{recursive:true});const server=await start();let browser;const errors=[],calls=[],unexpected=[],results=[];
try{
 browser=await chromium.launch({executablePath:process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});const page=await browser.newPage({viewport:{width:1920,height:1080}});
 page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error'&&/WebGL|shader|THREE|GL_INVALID/i.test(m.text()))errors.push(m.text());});
 await page.route('**/*',async route=>{const req=route.request(),u=new URL(req.url());if(u.origin!==base){unexpected.push(req.url());return route.abort();}if(!['GET','HEAD'].includes(req.method())){unexpected.push(req.method()+' '+u.pathname);return route.abort();}
  if(u.pathname==='/engine-api/lidar'){calls.push(u.pathname);return route.fulfill({contentType:'application/json',body:raw});}
  if(u.pathname==='/engine-api/lidar/road'){calls.push(u.pathname);return route.fulfill({contentType:'application/json',body:JSON.stringify(road)});}
  if(u.pathname.startsWith('/api/')||u.pathname.startsWith('/engine-api/')){unexpected.push(u.pathname);return route.abort();}
  if(u.pathname==='/__native_component__')return route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;background:#03070b;color:#dce9f4;font:13px system-ui}#banner{height:38px;box-sizing:border-box;padding:10px 16px;background:#3c2d18;color:#f5d6a6}#app{height:calc(100vh - 38px);width:100vw}</style></head><body><div id="banner">离线真实记录静态回放 · Vue原生组件 · 非实时 · 不访问现场引擎</div><div id="app"></div><script type="module">
   import {createApp,h,ref,nextTick} from '/node_modules/.vite/deps/vue.js';
   import View from '/src/modules/live-engine/components/LiveLidarViewport.vue';
   const recorded=${JSON.stringify(recorded.ego)},status=${JSON.stringify({actors:status.actors,cameraGeometry:status.camera_geometry})};
   const context=ref({connected:true,actors:status.actors||[],ego:recorded,currentMap:'Town10HD_Opt',cameraGeometry:status.cameraGeometry});let view;
   window.context=context;window.nextTick=nextTick;const app=createApp({render:()=>h(View,{...context.value,ref:v=>view=v})});app.mount('#app');window.nativeApp=app;window.liveScene=()=>view?.getScene();window.fixtureEgo=recorded;
  </script></body></html>`});return route.continue();});
 await page.goto(base+'/__native_component__',{waitUntil:'domcontentloaded'});try{await page.waitForFunction(()=>{const s=window.liveScene?.();return s?.renderer.domElement.dataset.egoModelLoaded==='research-suv'&&Number(s.renderer.domElement.dataset.pointCount)===37087&&s.overlay.counts.crosswalks===6;});}catch(error){console.error(JSON.stringify({errors,unexpected,calls,debug:await page.evaluate(()=>({text:document.body.innerText,scene:!!window.liveScene?.(),dataset:window.liveScene?.()?.renderer.domElement.dataset,counts:window.liveScene?.()?.overlay.counts})),}));throw error;}
 const initial=await page.evaluate(()=>{const s=window.liveScene();let meshes=0,sprites=0;s.egoVisual.traverse(o=>{if(o.isMesh)meshes++;if(o.isSprite)sprites++;});return{dataset:{...s.renderer.domElement.dataset},meshCount:meshes,sprites,counts:{...s.overlay.counts},camera:s.camera.position.toArray()};});
 assert.equal(initial.meshCount,21);assert.equal(initial.sprites,0);assert.equal(initial.dataset.viewPreset,'pointcloud');assert.equal(initial.dataset.cameraAligned,'false');assert.equal(initial.counts.crosswalks,6);assert.ok(initial.counts.trafficLights>0);
 results.push({check:'native Vue mounts the real 3D SUV and real recorded cloud/roads/zebra/light truth using only engine-api GET reads',passed:true,initial});
 for(const viewport of[{width:1920,height:1080},{width:1366,height:768}]){await page.setViewportSize(viewport);await page.waitForFunction(()=>window.liveScene().camera.aspect===window.liveScene().container.clientWidth/window.liveScene().container.clientHeight);assert.equal(await page.locator('iframe').count(),0);await page.screenshot({path:path.join(output,`native-component-${viewport.width}x${viewport.height}.png`)});await page.getByRole('button',{name:/^显示设置/}).click();await page.screenshot({path:path.join(output,`native-component-${viewport.width}x${viewport.height}-settings.png`)});const rect=await page.locator('.lidar-render-options').boundingBox();assert.ok(rect.x>=0&&rect.x+rect.width<=viewport.width&&rect.y+rect.height<=viewport.height);await page.getByRole('button',{name:/^显示设置/}).click();}
 results.push({check:'1920/1366 native component and collapsed/expanded settings fit the screen without iframe embedding',passed:true});
 await page.getByRole('button',{name:'俯视',exact:true}).click();assert.equal(await page.evaluate(()=>window.liveScene().renderer.domElement.dataset.viewPreset),'top');await page.getByRole('button',{name:'相机视角',exact:true}).click();assert.equal(await page.evaluate(()=>window.liveScene().renderer.domElement.dataset.cameraAligned),'true');await page.getByRole('button',{name:'点云视角',exact:true}).click();
 await page.getByRole('button',{name:/^显示设置/}).click();await page.getByRole('combobox',{name:'点云范围'}).selectOption('120');await page.waitForFunction(()=>Number(window.liveScene().renderer.domElement.dataset.pointCount)===37087);await page.getByRole('combobox',{name:'点云着色'}).selectOption('distance');await page.getByRole('checkbox',{name:'地图与参与者叠加'}).uncheck();assert.equal(await page.evaluate(()=>window.liveScene().renderer.domElement.dataset.overlayVisible),'false');await page.getByRole('checkbox',{name:'地图与参与者叠加'}).check();assert.equal(await page.evaluate(()=>window.liveScene().renderer.domElement.dataset.overlayVisible),'true');
 results.push({check:'view presets/actual camera geometry/range/color/truth overlay controls change renderer state without engine mutations',passed:true});
 await page.waitForFunction(()=>document.querySelector('[data-testid="live-lidar-viewport"]').dataset.feedState==='stale');assert.equal(await page.evaluate(()=>Number(window.liveScene().renderer.domElement.dataset.pointCount)),37087);
 results.push({check:'repeated frozen response retains the measured last cloud and explicitly labels it stale',passed:true});
 await page.evaluate(()=>{window.context.value={...window.context.value,currentMap:'Town03',ego:{...window.fixtureEgo,id:999}};});
 await page.waitForFunction(()=>window.liveScene().renderer.domElement.dataset.pointCount==='0'
   && document.querySelector('.lidar-empty strong')?.textContent.trim()==='点云车辆与当前自车不一致 · 等待正确来源');
 await page.evaluate(()=>{window.context.value={...window.context.value,currentMap:'Town10HD_Opt',ego:window.fixtureEgo};});await page.waitForFunction(()=>Number(window.liveScene().renderer.domElement.dataset.pointCount)===37087);
 results.push({check:'ego/map switch clears wrong source data and recovers when the matching real recorded source returns',passed:true});
 const disposal=await page.evaluate(()=>{const s=window.liveScene(),gs=new Set(),ms=new Set(),ts=new Set();s.scene.traverse(o=>{if(o.geometry&&!o.isSprite)gs.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[])){ms.add(m);for(const v of Object.values(m))if(v?.isTexture)ts.add(v)}});const c={geometries:gs.size,materials:ms.size,textures:ts.size,disposedGeometries:0,disposedMaterials:0,disposedTextures:0};gs.forEach(o=>o.addEventListener('dispose',()=>c.disposedGeometries++));ms.forEach(o=>o.addEventListener('dispose',()=>c.disposedMaterials++));ts.forEach(o=>o.addEventListener('dispose',()=>c.disposedTextures++));window.nativeApp.unmount();return {...c,disposed:s.disposed,canvasAttached:s.renderer.domElement.isConnected};});
 assert.equal(disposal.geometries,disposal.disposedGeometries);assert.equal(disposal.materials,disposal.disposedMaterials);assert.equal(disposal.textures,disposal.disposedTextures);assert.equal(disposal.disposed,true);assert.equal(disposal.canvasAttached,false);const count=calls.length;await wait(1700);assert.equal(calls.length,count);
 results.push({check:'Vue unmount releases complete renderer resources and stops both polling loops',passed:true,disposal});
 assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);assert.equal(createHash('sha256').update(fs.readFileSync(source)).digest('hex'),hash);
 const report={mode:'native Vue component, recorded real LiDAR and separately captured map/status; static offline source, no live engine API',sourceSha256:hash,threeVersion:'0.167.1',results,engineReads:calls.length,unexpectedRequests:unexpected,browserErrors:errors};fs.writeFileSync(path.join(output,'component-results.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify({groups:results.length,engineReads:calls.length,errors,output}));
}finally{await browser?.close();server.kill();}}
main().catch(e=>{console.error(e);process.exitCode=1;});
