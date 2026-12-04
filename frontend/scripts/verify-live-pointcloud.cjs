// Current-page GET/WS visual observation only. Client control writes are blocked.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const { rendererHook, assertResearchSuv,MODEL_URL } = require('./verify-pointcloud-presentation.cjs');
const output = path.resolve(__dirname, '../../docs/verification/research-suv-2026-12-03');
const base = 'http://127.0.0.1:5174';
const allowedOrigins = new Set([base,'http://127.0.0.1:8001']);
const identity = status => ({map:status?.current_map??null,egoId:status?.ego?.id??null,cameraId:status?.camera_geometry?.camera_id??null,
  lidarId:status?.sensor_telemetry?.sensors?.lidar?.sensor_id??null,lidarParent:status?.sensor_telemetry?.sensors?.lidar?.parent_id??null});

async function main() {
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const errors=[],mutations=[],layouts=[],externalRequests=[],modelRequests=[],apiReads=[],statusIdentities=[],lidarReads=[],pendingReads=[];
  try {
    const page=await browser.newPage({viewport:{width:1920,height:1080}});
    page.on('pageerror',error=>errors.push(error.message));
    page.on('console',item=>{if(item.type()==='error' && /shader|THREE|WebGL|GL_INVALID/i.test(item.text())) errors.push(item.text());});
    const rememberStatus=status=>{if(status?.ego?.id!==undefined) {statusIdentities.push(identity(status));if(statusIdentities.length>100)statusIdentities.shift();}};
    page.on('response',response=>{
      const pathname=new URL(response.url()).pathname;
      if(!['/api/status','/api/lidar'].includes(pathname)||!response.ok()) return;
      pendingReads.push(response.json().then(value=>{
        if(pathname==='/api/status') rememberStatus(value);
        else {lidarReads.push({frame:value.frame,rawCount:value.raw_count,receivedPoints:value.points?.length,
          egoId:value.ego?.id,sensorId:value.metadata?.sensor_id,parentId:value.metadata?.parent_actor_id,
          coordinateFrame:value.metadata?.coordinate_frame,measurementPose:value.metadata?.measurement_pose});if(lidarReads.length>100)lidarReads.shift();}
      }).catch(()=>{}));
    });
    await page.route('**/*',async route=>{
      const request=route.request(),url=new URL(request.url());
      if(!['GET','HEAD'].includes(request.method())) {mutations.push({url:request.url(),method:request.method()});return route.abort();}
      if(!allowedOrigins.has(url.origin)) {externalRequests.push(url.origin+url.pathname);return route.abort();}
      if(url.pathname.startsWith('/api/'))apiReads.push(url.pathname);
      if(/\.(glb|gltf)$/i.test(url.pathname)) {modelRequests.push(url.pathname);assert.equal(url.pathname,MODEL_URL);}
      if(url.origin===base && url.pathname==='/src/modules/simulation/lidar/LidarScene.js') {
        const response=await route.fetch();return route.fulfill({response,body:(await response.text())+'\n'+rendererHook});
      }
      return route.continue();
    });
    await page.routeWebSocket('**/ws',socket=>{
      const url=new URL(socket.url());
      assert.equal(url.origin,'ws://127.0.0.1:5174');
      const server=socket.connectToServer();
      socket.onMessage(message=>mutations.push({websocket:String(message)}));
      server.onMessage(message=>{try {const value=JSON.parse(String(message));if(value.status)rememberStatus(value.status);}catch{}socket.send(message);});
    });
    await page.goto(base,{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>{
      const data=document.querySelector('.lidar-scene canvas')?.dataset;
      return data?.egoModelLoaded==='research-suv' && Number(data.pointCount)>0 && JSON.parse(data.overlayCounts||'{}').crosswalks>0 && window.__qaScene;
    },{},{timeout:35000});
    const lidar=page.getByTestId('lidar-3d'),settings=lidar.getByRole('button',{name:/^显示设置/});
    for(const viewport of [{width:1920,height:1080},{width:1366,height:768}]) {
      await page.setViewportSize(viewport);
      await page.waitForFunction(()=>window.__qaScene.camera.aspect===window.__qaScene.container.clientWidth/window.__qaScene.container.clientHeight);
      const result=await page.evaluate(()=>{
        const canvas=document.querySelector('.lidar-scene canvas'),snapshot=window.__qaSnapshot();
        const rect=node=>{const r=node.getBoundingClientRect();return{x:r.x,y:r.y,right:r.right,bottom:r.bottom};};
        return{width:innerWidth,height:innerHeight,documentWidth:document.documentElement.scrollWidth,documentHeight:document.documentElement.scrollHeight,
          topbar:document.querySelector('.topbar-status').innerText,topbarChildren:document.querySelector('.topbar-status').children.length,
          vehiclePanels:document.querySelectorAll('.right-screen .autoware-panel').length,canvas:{...canvas.dataset},
          settingsOpen:document.querySelector('.lidar-settings-toggle').getAttribute('aria-expanded'),snapshot,
          caption:[...document.querySelector('.lidar-caption').children].filter(node=>getComputedStyle(node).display!=='none').map(node=>({text:node.textContent,rect:rect(node)}))};
      });
      assert.equal(result.topbarChildren,1);assert.doesNotMatch(result.topbar,/地图|视频|WebSocket/);assert.equal(result.vehiclePanels,0);
      assert.equal(result.canvas.viewPreset,'pointcloud');assertResearchSuv(result.snapshot);
      assert.ok(result.snapshot.count>0 && result.snapshot.renderedPoints===result.snapshot.count);
      assert.ok(result.snapshot.egoReference.modelAreaFraction>.0001 && result.snapshot.egoReference.modelAreaFraction<.06);
      assert.equal(result.documentWidth,viewport.width);assert.equal(result.documentHeight,viewport.height);assert.equal(result.settingsOpen,'false');
      for(let i=1;i<result.caption.length;i++) {
        const a=result.caption[i-1].rect,b=result.caption[i].rect;
        assert.ok(Math.min(a.right,b.right)<=Math.max(a.x,b.x)||Math.min(a.bottom,b.bottom)<=Math.max(a.y,b.y),'caption items overlap');
      }
      await page.screenshot({path:path.join(output,`live-workstation-${viewport.width}x${viewport.height}.png`)});
      await lidar.screenshot({path:path.join(output,`live-lidar-${viewport.width}x${viewport.height}.png`)});
      await settings.click();
      const expanded=await page.evaluate(()=>{
        const r=document.querySelector('#lidar-render-options').getBoundingClientRect(),s=window.__qaSnapshot(),m=s.egoReference.modelRect;
        return{x:r.x,y:r.y,right:r.right,bottom:r.bottom,pointCount:s.count,overlap:Math.max(0,Math.min(r.right,m.right)-Math.max(r.x,m.x))*Math.max(0,Math.min(r.bottom,m.bottom)-Math.max(r.y,m.y))};
      });
      assert.equal(expanded.overlap,0);assert.ok(expanded.pointCount>0 && expanded.right<=viewport.width && expanded.bottom<=viewport.height);
      result.expandedSettings=expanded;layouts.push(result);
      await page.screenshot({path:path.join(output,`live-workstation-${viewport.width}x${viewport.height}-settings.png`)});
      await settings.click();
    }
    await Promise.allSettled(pendingReads);
    assert.ok(statusIdentities.length>0 && lidarReads.length>0,'real source identity and real LiDAR response must be observed');
    for(const observed of statusIdentities)assert.deepEqual(observed,statusIdentities[0],'observed map/ego/camera/LiDAR binding changed during read-only verification');
    for(const observed of lidarReads) {
      assert.equal(observed.egoId,statusIdentities[0].egoId);assert.equal(observed.parentId,statusIdentities[0].egoId);assert.ok(observed.receivedPoints>0 && observed.rawCount>=observed.receivedPoints);
    }
    assert.deepEqual(errors,[]);assert.deepEqual(mutations,[]);assert.deepEqual(externalRequests,[]);assert.ok(modelRequests.includes(MODEL_URL));
    const result={mode:'actual page GET/WS observation with test-only local renderer response instrumentation; no engine/backend controls or process changes',
      model:'real textured self-contained research SUV GLB, explicitly illustrative; no Sprite or procedural substitute',layouts,statusIdentities,lidarReads,apiGetCount:apiReads.length,errors,mutations,externalRequests,modelRequests};
    fs.writeFileSync(path.join(output,'live-readonly.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify({layouts:layouts.map(v=>({width:v.width,height:v.height,count:v.snapshot.count,modelArea:v.snapshot.egoReference.modelAreaFraction,settingsOverlap:v.expandedSettings.overlap})),
      identities:statusIdentities,realLidarResponses:lidarReads.length,apiGetCount:apiReads.length,errors,mutations,externalRequests,modelRequests},null,2));
  } finally {await browser.close();}
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
