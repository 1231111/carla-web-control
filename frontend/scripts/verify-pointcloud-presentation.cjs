// Full application, offline real recordings. All API/WS/image traffic is local.
// Test-only module response instrumentation exposes renderer/root lifecycle;
// production files, recorded times, source identities and measurements stay intact.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..'), base = 'http://127.0.0.1:5198';
const recordingDirectory = path.resolve(root, '../docs/verification/pointcloud-presentation-2026-12-03');
const output = path.resolve(root, '../docs/verification/research-suv-2026-12-03');
const MODEL_URL = process.env.RESEARCH_SUV_ASSET || '/models/research-suv/ego-research-suv.glb';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
function near(actual, expected, tolerance = 1e-4) {
  assert.equal(actual.length, expected.length);
  actual.forEach((value, i) => assert.ok(Math.abs(value - expected[i]) < tolerance, `${i}: ${value} != ${expected[i]}`));
}
// Independent Euler/rigid-transform oracle; never calls production buildCloud.
function rotate([x,y,z], rotation={}) {
  const [roll,pitch,yaw]=['roll','pitch','yaw'].map(key=>(rotation[key]||0)*Math.PI/180);
  const yr=Math.cos(roll)*y+Math.sin(roll)*z, zr=-Math.sin(roll)*y+Math.cos(roll)*z;
  const xp=Math.cos(pitch)*x-Math.sin(pitch)*zr, zp=Math.sin(pitch)*x+Math.cos(pitch)*zr;
  return [Math.cos(yaw)*xp-Math.sin(yaw)*yr,Math.sin(yaw)*xp+Math.cos(yaw)*yr,zp];
}
function recordedXYZ(scan, ego, range) {
  const capture=scan.metadata.measurement_pose, axes=[[1,0,0],[0,1,0],[0,0,1]].map(axis=>rotate(axis,ego.rotation)), positions=[];
  for(const point of scan.points) {
    const world=rotate(point,capture.rotation).map((v,i)=>v+capture.location[['x','y','z'][i]]-ego.location[['x','y','z'][i]]);
    const local=axes.map(axis=>axis.reduce((sum,v,i)=>sum+v*world[i],0));
    if(Math.hypot(...local)>range || Math.hypot(...local)<1) continue;
    positions.push(local[1],local[2],-local[0]);
  }
  return {count:positions.length/3,positions:new Float32Array(positions)};
}
const rendererHook = `
const qaTextureDispose=THREE.Texture.prototype.dispose;
THREE.Texture.prototype.dispose=function(){(window.__qaTextureDisposals??=[]).push(this.uuid);return qaTextureDispose.call(this);};
const qaGeometryDispose=THREE.BufferGeometry.prototype.dispose;
THREE.BufferGeometry.prototype.dispose=function(){(window.__qaGeometryDisposals??=[]).push(this.uuid);return qaGeometryDispose.call(this);};
const qaSetCloud = LidarScene.prototype.setCloud;
LidarScene.prototype.setCloud = function(data) {
  window.__qaScene = this;
  window.__qaCloudSubmissions = (window.__qaCloudSubmissions || 0) + 1;
  return qaSetCloud.call(this, data);
};
const qaDispose = LidarScene.prototype.dispose;
LidarScene.prototype.dispose = function() {
  const geometries = new Set(), materials = new Set(), textures = new Set(), disposedGeometry = new Set(), disposedMaterial = new Set(), disposedTexture = new Set();
  // Three.js sprites share an engine-owned unit quad, not per-scene geometry.
  this.scene.traverse(node => { if(node.geometry && !node.isSprite) geometries.add(node.geometry);
    for(const m of Array.isArray(node.material) ? node.material : node.material ? [node.material] : []) {materials.add(m);Object.values(m).forEach(v=>{if(v?.isTexture)textures.add(v);});} });
  geometries.forEach(g => g.addEventListener('dispose', () => disposedGeometry.add(g)));
  materials.forEach(m => m.addEventListener('dispose', () => disposedMaterial.add(m)));
  textures.forEach(t => t.addEventListener('dispose', () => disposedTexture.add(t)));
  const result = qaDispose.call(this);
  window.__qaDisposal = { disposed: this.disposed, overlayDisposed: this.overlay.disposed,
    canvasConnected: this.renderer.domElement.isConnected, geometries: geometries.size, disposedGeometries: disposedGeometry.size,
    materials: materials.size, disposedMaterials: disposedMaterial.size, textures:textures.size, disposedTextures:disposedTexture.size };
  return result;
};
window.__qaSnapshot = () => {
  const s = window.__qaScene, count = s.cloud.geometry.drawRange.count;
  const hash = values => { const words = new Uint32Array(values.buffer, values.byteOffset, count * 3);
    let h = 2166136261; for(const word of words) h = Math.imul(h ^ word, 16777619); return (h >>> 0).toString(16); };
  s.scene.updateMatrixWorld(true); s.camera.updateMatrixWorld(true); s.renderer.render(s.scene, s.camera);
  // WebGLInfo includes point primitives from the truth overlay as well as returns.
  const frustum = new THREE.Frustum().setFromProjectionMatrix(
    new THREE.Matrix4().multiplyMatrices(s.camera.projectionMatrix, s.camera.matrixWorldInverse));
  let truthPoints = 0;
  s.overlay.root.traverseVisible(node => {
    if (!node.isPoints || !node.material.visible || !node.layers.test(s.camera.layers)) return;
    if (node.frustumCulled && !frustum.intersectsObject(node)) return;
    const g = node.geometry, available = g.index?.count ?? g.getAttribute('position').count;
    truthPoints += Math.max(0, Math.min(g.drawRange.count, available - g.drawRange.start));
  });
  const direction = new s.camera.position.constructor(); s.camera.getWorldDirection(direction);
  const egoWorld = new s.camera.position.constructor(0, .4, 0).project(s.camera);
  const rect = s.renderer.domElement.getBoundingClientRect();
  let solidEgoMeshes = 0; s.egoVisual.traverse(node => { if(node.isMesh && node.visible && (node.material.opacity ?? 1)>.05) solidEgoMeshes++; });
  const parts=[]; s.egoVisual.traverse(node=>{if(node.isMesh) parts.push({name:node.name,
    geometry:node.geometry.type,triangles:(node.geometry.index?.count??node.geometry.getAttribute('position')?.count??0)/3,
    vertices:node.geometry.getAttribute('position')?.count??0,
    materials:(Array.isArray(node.material)?node.material:[node.material]).map(m=>({name:m.name,type:m.type,
      color:m.color?.getHexString(),opacity:m.opacity,roughness:m.roughness,metalness:m.metalness,
      maps:Object.entries(m).filter(([,v])=>v?.isTexture).map(([key,v])=>({key,width:v.image?.width,height:v.image?.height,colorSpace:v.colorSpace}))}))});});
  const modelCorners=[],sprites=[];
  s.egoVisual.traverse(node=>{if(node.isSprite)sprites.push({name:node.name});});
  const modelBox=new THREE.Box3().setFromObject(s.egoVisual);
  if(!modelBox.isEmpty())for(const x of [modelBox.min.x,modelBox.max.x])for(const y of [modelBox.min.y,modelBox.max.y])for(const z of [modelBox.min.z,modelBox.max.z]){
    const p=new THREE.Vector3(x,y,z).project(s.camera);modelCorners.push([rect.left+(p.x+1)*rect.width/2,rect.top+(1-p.y)*rect.height/2]);}
  const modelRect={x:Math.min(...modelCorners.map(v=>v[0])),y:Math.min(...modelCorners.map(v=>v[1])),right:Math.max(...modelCorners.map(v=>v[0])),bottom:Math.max(...modelCorners.map(v=>v[1]))};
  const probeIndices=[0,Math.floor(count/4),Math.floor(count/2),Math.floor(count*3/4),count-1];
  return { count, truthPoints, positionsHash: hash(s.positions), colorsHash: hash(s.colors), renderedPoints: s.renderer.info.render.points,
    positionProbes:probeIndices.map(i=>({index:i,xyz:Array.from(s.positions.slice(i*3,i*3+3))})),
    data: {...s.renderer.domElement.dataset}, size: s.cloud.material.uniforms.pointSize.value,
    camera: {position:s.camera.position.toArray(), direction:direction.toArray(), up:s.camera.up.toArray(), fov:s.camera.fov, aspect:s.camera.aspect},
    egoScreen: { x:rect.left + (egoWorld.x+1)*rect.width/2, y:rect.top+(1-egoWorld.y)*rect.height/2 },
    ego:JSON.parse(JSON.stringify(s.overlay.ego)), anchor:JSON.parse(JSON.stringify(s.overlay.anchor)),
    overlay: {visible:s.overlay.root.visible, roadVisible:s.overlay.road.visible, counts:{...s.overlay.counts},
      pedestrianGlyphs:[...s.overlay.actorObjects.values()].filter(g=>g.getObjectByName('pedestrian-truth-glyph')).length,
      actors:[...s.overlay.actorObjects.values()].map(g=>({id:g.userData.actorId,position:g.position.toArray(),source:g.userData.source})),
      signalOutlines:s.overlay.signalObjects.filter(g=>g.getObjectByName('traffic-light-truth-outline')).length},
    egoReference:{solidEgoMeshes, visible:s.ego.visible&&s.egoVisual.visible&&solidEgoMeshes>0, source:s.egoVisual.userData.source, modelRect,parts,sprites,displayFit:s.egoVisual.userData.displayFit,
      position:s.egoVisual.position.toArray(),quaternion:s.egoVisual.quaternion.toArray(),scale:s.egoVisual.scale.toArray(),worldBounds:{min:modelBox.min.toArray(),max:modelBox.max.toArray()},
      basis:[[1,0,0],[0,1,0],[0,0,1]].map(v=>new THREE.Vector3(...v).applyQuaternion(s.egoVisual.quaternion).toArray()),
      modelAreaFraction:(modelRect.right-modelRect.x)*(modelRect.bottom-modelRect.y)/(rect.width*rect.height),
      projectedVisible:modelRect.right>rect.left && modelRect.x<rect.right && modelRect.bottom>rect.top && modelRect.y<rect.bottom,
      measured:!!s.ego.userData.measuredSize, outlineVisible:s.egoOutline.visible,
      symbols:s.ego.children.map(c=>({name:c.name,line:!!c.isLineSegments}))},
    background:s.renderer.getClearColor(s.egoOutline.material.color.clone()).getHexString() };
};
window.__qaModelView=()=>{const s=window.__qaScene;s.scene.updateMatrixWorld(true);const target=s.controls.target.clone();
  const ray=new THREE.Raycaster(s.camera.position.clone(),target.sub(s.camera.position).normalize());const hit=ray.intersectObject(s.egoVisual,true)[0];
  return hit?{point:hit.point.toArray(),mesh:hit.object.name,face:hit.faceIndex,distance:hit.distance}:null;};
`;

function assertResearchSuv(snapshot) {
  const model=snapshot.egoReference;
  assert.equal(snapshot.data.egoModelLoaded,'research-suv');assert.match(snapshot.data.egoReferenceMode,/^(model|measured-model)$/);
  assert.ok(model.visible&&model.projectedVisible&&model.solidEgoMeshes>0);assert.equal(model.sprites.length,0);
  const triangles=model.parts.reduce((sum,p)=>sum+p.triangles,0),maps=model.parts.flatMap(p=>p.materials.flatMap(m=>m.maps));
  assert.ok(triangles>10000,'real vehicle mesh must contain substantial 3D geometry');
  assert.ok(maps.some(m=>m.width>=512&&m.height>=512),'original real vehicle texture must be loaded');
  assert.match(model.source,/illustrative|示意/i);assert.equal(model.displayFit.proportionsPreserved,true);
  near([model.scale[0],model.scale[1]],[model.scale[2],model.scale[2]]);
  return {meshCount:model.solidEgoMeshes,triangles,maps,source:model.source,fit:model.displayFit};
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const files = Object.fromEntries(['status', 'lidar', 'road'].map(name => [name, path.join(recordingDirectory, `capture-${name}.json`)]));
  const bodies = Object.fromEntries(Object.entries(files).map(([name, file]) => [name, fs.readFileSync(file)]));
  const recorded = Object.fromEntries(Object.entries(bodies).map(([name, body]) => [name, JSON.parse(body)]));
  const imageFile = path.resolve(recordingDirectory, '../self-exclusion-2026-12-03/paired-original.jpg');
  const jpeg = fs.readFileSync(imageFile);
  const modelAsset=fs.readFileSync(path.join(root,'public',MODEL_URL));
  const provenance=JSON.parse(fs.readFileSync(path.join(root,'public/models/research-suv/source.json')));
  assert.equal(sha(modelAsset),provenance.convertedSha256);assert.equal(modelAsset.length,provenance.convertedBytes);
  assert.equal(provenance.modelUrl,MODEL_URL);assert.equal(provenance.license,'Apache-2.0');
  const expected = range => recordedXYZ(recorded.lidar,recorded.status.ego,range);
  const defaultCloud = expected(80), expectedCounts = Object.fromEntries([40, 80, 120].map(range => [range, expected(range).count]));
  assert.deepEqual(expectedCounts,{40:31692,80:37244,120:37247}); assert.equal(expectedCounts[120],recorded.lidar.raw_count);
  assert.equal(expected(120).positions.length,recorded.lidar.points.length*3);
  const recordingHashes = Object.fromEntries(Object.entries(bodies).map(([name, body]) => [name, sha(body)]));
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile:false, plugins:[react()], cacheDir:path.join(os.tmpdir(),'aistar-pointcloud-presentation-vite-cache'),
    server:{host:'127.0.0.1',port:5198,strictPort:true,hmr:false} });
  const checks=[], layouts=[], errors=[], shaderErrors=[], calls=[], websocketMessages=[], externalRequests=[], modelRequests=[];
  let browser,modelMode='success',releaseModel=null,modelRequested=false,statusSocket;
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath:process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless:true });
    const page = await browser.newPage({viewport:{width:1920,height:1080}});
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if(message.type()==='error' && /THREE|shader|WebGL|Maximum update/i.test(message.text())) shaderErrors.push(message.text()); });
    await page.routeWebSocket('**/*', socket => {
      const pathname = new URL(socket.url()).pathname;
      // Vite's development client also opens a root-path socket; both stay local.
      if (pathname !== '/ws') { socket.onMessage(() => {}); return; }
      statusSocket = socket;
      socket.onMessage(message => websocketMessages.push(String(message)));
      socket.send(JSON.stringify({type:'hello',status:recorded.status}));
    });
    await page.route('**/*', async route => {
      const req=route.request(), url=new URL(req.url());
      if(url.pathname.startsWith('/api/')) {
        calls.push({method:req.method(),path:url.pathname});
        if(req.method()!=='GET') return route.fulfill({status:405,body:'Offline verification: mutation refused'});
        const name=({'/api/status':'status','/api/lidar':'lidar','/api/lidar/road':'road'})[url.pathname];
        if(name) return route.fulfill({contentType:'application/json',body:bodies[name]});
        if(url.pathname==='/api/camera.mjpg') return route.fulfill({contentType:'image/jpeg',body:jpeg});
        if(url.pathname==='/api/camera.h264') return route.fulfill({status:404,body:'Offline JPEG recording only'});
        if(/\.(jpg|jpeg|png)$/.test(url.pathname)) return route.fulfill({contentType:'image/jpeg',body:jpeg});
        return route.fulfill({json:{ok:false,error:'Offline recording has no response for this read'}});
      }
      if(url.origin!==base) { externalRequests.push(url.origin+url.pathname); return route.abort(); }
      if(/\.(glb|gltf)$/i.test(url.pathname)) {
        modelRequests.push({path:url.pathname,mode:modelMode});assert.equal(url.pathname,MODEL_URL,'only approved vehicle asset can load');
        if(modelMode==='failure')return route.fulfill({status:404,body:'Offline model-load failure test'});
        if(modelMode==='pending'){modelRequested=true;await new Promise(resolve=>{releaseModel=resolve;});}
        return route.fulfill({contentType:'model/gltf-binary',body:modelAsset});
      }
      if(url.pathname==='/src/modules/simulation/lidar/LidarScene.js') {
        const response=await route.fetch(); return route.fulfill({response,body:(await response.text())+'\n'+rendererHook});
      }
      if(url.pathname==='/src/main.jsx') {
        const response=await route.fetch(), body=await response.text();
        const pattern=/createRoot\(document\.getElementById\((["'])root\1\)\)/;
        assert.match(body,pattern,'full application root instrumentation must attach');
        return route.fulfill({response,body:body.replace(pattern,match=>`(window.__qaRoot = ${match})`)});
      }
      return route.continue();
    });
    await page.addInitScript(() => {
      const readJSON = Response.prototype.json;
      Response.prototype.json = async function() {
        const data = await readJSON.call(this);
        if (this.url && new URL(this.url).pathname === '/api/lidar') {
          window.__qaScan = {frame:data.frame, count:data.points.length,
            ends:[0, data.points.length - 1].map(i => [...data.points[i], data.intensities[i]])};
        }
        return data;
      };
    });
    await page.addInitScript(() => document.addEventListener('DOMContentLoaded',() => {
      const banner=document.createElement('div'); banner.id='offline-recording-banner';
      banner.textContent='离线录制 / 测试状态，非实时\n点云、地图、状态为独立时刻真实快照；左图为另次保存单帧。';
      Object.assign(banner.style,{position:'fixed',top:'122px',left:'12px',zIndex:9999,maxWidth:'440px',padding:'7px 10px',
        background:'#633e17',color:'#ffe3a7',font:'12px Microsoft YaHei',whiteSpace:'pre-line',lineHeight:'1.6',pointerEvents:'none'});
      document.body.appendChild(banner);
    },{once:true}));
    await page.goto(base,{waitUntil:'domcontentloaded'});
    const lidar=page.getByTestId('lidar-3d'), canvas=lidar.locator('canvas');
    await page.waitForFunction(count=>window.__qaScene?.cloud.geometry.drawRange.count===count && window.__qaScene.overlay.counts.crosswalks===6 && window.__qaScene.renderer.domElement.dataset.egoModelLoaded==='research-suv',defaultCloud.count);
    await page.locator('img.camera-feed').waitFor({timeout:10000});
    const snapshot=()=>page.evaluate(()=>window.__qaSnapshot());
    const initial=await snapshot();
    const assertReturns = state => {
      assert.equal(state.count, defaultCloud.count);
      assert.equal(state.data.scanFrame, String(recorded.lidar.frame));
      assert.equal(state.data.scanCount, '1');
      assert.equal(state.positionsHash, initial.positionsHash);
      assert.equal(state.renderedPoints, state.count + state.truthPoints);
    };
    assertReturns(initial);
    assert.deepEqual(await page.evaluate(() => window.__qaScan), {
      frame: recorded.lidar.frame, count: recorded.lidar.raw_count,
      ends: [0, recorded.lidar.raw_count - 1].map(i => [...recorded.lidar.points[i], recorded.lidar.intensities[i]]),
    });
    for(const probe of initial.positionProbes) near(probe.xyz,Array.from(defaultCloud.positions.slice(probe.index*3,probe.index*3+3)));
    assert.equal(initial.data.viewPreset,'pointcloud'); assert.equal(initial.data.cameraAligned,'false'); assert.equal(initial.size,2.0);
    assert.equal(initial.background,'03070b');
    const model=assertResearchSuv(initial);
    assert.equal(model.meshCount,provenance.meshCount);assert.equal(model.triangles,provenance.totalTriangles);
    assert.deepEqual(initial.ego,recorded.status.ego); assert.deepEqual(initial.anchor,recorded.road.ego);
    checks.push({check:'independent real XYZ oracle/counts at unchanged ego pose; default pointcloud preset, 2.0px dots and real textured GLB clearly marked illustrative',passed:true,
      sourceFrame:recorded.lidar.frame,rawCount:recorded.lidar.raw_count,visibleCount:initial.count,expectedCounts,positionsHash:initial.positionsHash,model});
    assert.equal(await page.locator('.topbar-status > span').count(),1); assert.equal(await page.locator('.topbar-status > .conn').count(),1);
    assert.doesNotMatch(await page.locator('.topbar-status').innerText(),/地图|视频|WebSocket/);
    assert.equal(await lidar.locator('.autoware-panel,.lidar-feed').count(),0);
    assert.equal(initial.overlay.counts.surfaces,recorded.road.surfaces.length); assert.equal(initial.overlay.counts.crosswalks,recorded.road.crosswalks.length);
    assert.equal(initial.overlay.counts.trafficLights,recorded.road.traffic_lights.length);
    assert.ok(initial.overlay.counts.actors>0 && initial.overlay.pedestrianGlyphs>0 && initial.overlay.signalOutlines>0);
    assert.ok(initial.overlay.visible && initial.overlay.roadVisible);
    const trackedActors = recorded.status.actors.filter(actor => initial.overlay.actors.some(a => a.id === actor.id));
    assert.equal(trackedActors.length, initial.overlay.counts.actors);
    assert.ok(trackedActors.length > 1 && initial.truthPoints > 0);
    const variants = [];
    // Some recorded actors are outside the frustum. Exercise each individually.
    for (const actors of [[], ...trackedActors.map(actor => [actor]), recorded.status.actors]) {
      const state = await page.evaluate(actors => {
        const s = window.__qaScene;
        // Rebuild in recording order, without retaining the preceding actor's Map entry.
        s.setActors([], s.overlay.ego);
        s.setActors(actors, s.overlay.ego);
        return window.__qaSnapshot();
      }, actors);
      assertReturns(state);
      assert.equal(state.overlay.counts.actors, actors.length > 1 ? trackedActors.length : actors.length);
      variants.push({ids:state.overlay.actors.map(a=>a.id), truth:state.truthPoints, measured:state.count, total:state.renderedPoints});
    }
    assert.equal(variants[0].truth, 0);
    const singles = variants.slice(1,-1);
    assert.ok(singles.filter(v => v.truth > 0).length > 1);
    assert.equal(singles.reduce((sum,v) => sum + v.truth, 0), initial.truthPoints);
    assert.equal(variants.at(-1).truth, initial.truthPoints);
    checks.push({check:'exact draws for zero, one and all recorded truth actors with identical scan and measured XYZ',passed:true,variants});
    checks.push({check:'top status contains only the engine badge; no repeated right vehicle panel; recorded road/crosswalk/pedestrian/signal truth remains enabled',passed:true,overlay:initial.overlay});
    const settings=lidar.getByRole('button',{name:/^显示设置/});
    assert.equal(await settings.getAttribute('aria-expanded'),'false'); assert.equal(await lidar.locator('#lidar-render-options').count(),0);
    for(const viewport of [{width:1920,height:1080},{width:1366,height:768}]) {
      await page.setViewportSize(viewport); await page.waitForFunction(() => window.__qaScene.camera.aspect === window.__qaScene.container.clientWidth / window.__qaScene.container.clientHeight);
      await lidar.getByRole('button',{name:'点云视角',exact:true}).click();
      const layout=await page.evaluate(() => {
        const rect=node=>{const r=node.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
        const pane=rect(document.querySelector('[data-testid="lidar-3d"]')),toolbar=rect(document.querySelector('.lidar-toolbar'));
        const s=window.__qaSnapshot(),inside=(p,r)=>p.x>=r.x&&p.x<=r.right&&p.y>=r.y&&p.y<=r.bottom;
        return{viewport:{width:innerWidth,height:innerHeight},document:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight},pane,toolbar,
          toolbarAreaFraction:toolbar.width*toolbar.height/(pane.width*pane.height),egoScreen:s.egoScreen,toolbarCoversEgo:inside(s.egoScreen,toolbar),
          model:s.egoReference,
          cardCount:document.querySelectorAll('[data-sensor]').length,hudBackground:getComputedStyle(document.querySelector('.hud-vehicle-metrics')).backgroundColor};
      });
      assert.ok(layout.document.width<=viewport.width && layout.document.height<=viewport.height);
      assert.ok(layout.toolbar.x>=layout.pane.x && layout.toolbar.right<=layout.pane.right && layout.toolbar.bottom<=layout.pane.bottom);
      assert.ok(layout.toolbarAreaFraction<.05); assert.equal(layout.toolbarCoversEgo,false); assert.equal(layout.cardCount,6);
      assert.equal(layout.hudBackground,'rgba(11, 17, 32, 0.44)');
      assert.ok(layout.model.modelAreaFraction>.0001 && layout.model.modelAreaFraction<.06 && layout.model.visible && layout.model.projectedVisible);
      await page.screenshot({path:path.join(output,`pointcloud-${viewport.width}x${viewport.height}-offline.png`)});
      await settings.click();
      const expanded=await page.evaluate(()=>{
        const r=document.querySelector('#lidar-render-options').getBoundingClientRect(),m=window.__qaSnapshot().egoReference.modelRect;
        return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,overlap:Math.max(0,Math.min(r.right,m.right)-Math.max(r.x,m.x))*Math.max(0,Math.min(r.bottom,m.bottom)-Math.max(r.y,m.y))};
      });
      assert.equal(expanded.overlap,0); assert.ok(expanded.right<=viewport.width && expanded.bottom<=viewport.height);
      layout.settings=expanded; layouts.push(layout);
      await page.screenshot({path:path.join(output,`pointcloud-${viewport.width}x${viewport.height}-settings-offline.png`)});
      await settings.click();
    }
    checks.push({check:'folded controls are operable and compact at 1920/1366 without overflow or covering ego; six sensor cards retained',passed:true});
    await settings.click(); assert.equal(await settings.getAttribute('aria-expanded'),'true');
    const sizeControl = lidar.getByLabel('点大小',{exact:true});
    const assertSize = async expected => {
      assert.equal(Number(await sizeControl.inputValue()), expected);
      assert.equal((await snapshot()).size, expected);
    };
    await assertSize(2.0);
    await lidar.getByLabel('点云着色').selectOption('distance');
    let current=await snapshot(); assert.equal(current.positionsHash,initial.positionsHash); assert.notEqual(current.colorsHash,initial.colorsHash);
    await lidar.getByLabel('点云着色').selectOption('intensity'); current=await snapshot(); assert.equal(current.positionsHash,initial.positionsHash);
    await lidar.getByLabel('点云着色').selectOption('height');
    for (const size of [2.4, 1.6, 2.0]) {
      await sizeControl.fill(String(size)); await assertSize(size); assertReturns(await snapshot());
    }
    for(const range of [40,120,80]) { await lidar.getByLabel('点云范围').selectOption(String(range)); await page.waitForFunction(count=>window.__qaScene.cloud.geometry.drawRange.count===count,expectedCounts[range]); }
    const beforeToggle=await snapshot();
    assertReturns(beforeToggle); assert.ok(beforeToggle.truthPoints > 0);
    const overlay=lidar.getByLabel('地图与参与者叠加'); await overlay.uncheck();
    current=await snapshot(); assert.equal(current.overlay.visible,false); assert.equal(current.positionsHash,initial.positionsHash); assert.equal(current.count,initial.count);
    assert.equal(current.truthPoints, 0); assertReturns(current);
    await overlay.check(); current=await snapshot(); assert.ok(current.overlay.visible && current.overlay.roadVisible);
    assert.equal(current.truthPoints, beforeToggle.truthPoints); assertReturns(current);
    assert.deepEqual(current.ego,initial.ego); assert.deepEqual(current.overlay.actors,initial.overlay.actors); assert.equal(current.positionsHash,initial.positionsHash);
    checks.push({check:'height/distance/intensity color, point size, range and truth toggle work; restoring 80m restores all XYZ while recorded source/count/pose stay unchanged',passed:true});
    await page.screenshot({path:path.join(output,'pointcloud-1366x768-settings-offline.png')});
    // Only change the isolated status fixture. Never relabel the recorded scan.
    const switchEgo = ego => statusSocket.send(JSON.stringify({type:'state',status:{...recorded.status,ego}}));
    switchEgo({...recorded.status.ego, id:-1});
    await page.waitForFunction(() => window.__qaScene.cloud.geometry.drawRange.count === 0
      && document.querySelector('.lidar-empty')?.innerText.includes('等待场景就绪'));
    await assertSize(2.0);
    switchEgo(recorded.status.ego);
    await page.waitForFunction(count => window.__qaScene.cloud.geometry.drawRange.count === count
      && window.__qaScene.overlay.counts.crosswalks === 6, defaultCloud.count);
    await assertSize(2.0); assertReturns(await snapshot());
    await settings.click();
    await page.evaluate(()=>{
      const label=document.createElement('div');label.id='offline-model-label';label.textContent='离线录制 / 真实三维网格观察，非实时；自车外观与车顶设备为示意';
      Object.assign(label.style,{position:'absolute',top:'54px',left:'18px',zIndex:9999,padding:'5px 8px',background:'#633e17',color:'#ffe3a7',font:'11px Microsoft YaHei'});
      document.querySelector('[data-testid="lidar-3d"]').appendChild(label);
    });
    const modelViews=[];
    for(const view of [{name:'front-left',position:[5.8,3.6,-7]},{name:'side',position:[7,2.6,0]},{name:'rear-right',position:[-5.8,3.9,7]}]) {
      await page.evaluate(position=>{const s=window.__qaScene;s.controls.enableDamping=false;s.controls.update();s.camera.position.set(...position);s.controls.target.set(0,1,0);s.camera.fov=58;s.camera.updateProjectionMatrix();s.controls.update();},view.position);
      const closeup=await snapshot();assertResearchSuv(closeup);assert.equal(closeup.positionsHash,initial.positionsHash);
      const hit=await page.evaluate(()=>window.__qaModelView());assert.ok(hit,'camera center ray must hit the actual vehicle mesh');modelViews.push({name:view.name,camera:closeup.camera,hit});
      await lidar.screenshot({path:path.join(output,`mesh-closeup-${view.name}-offline.png`)});
    }
    await page.evaluate(()=>document.getElementById('offline-model-label').remove());
    assert.ok(modelViews[0].hit.point[2]<modelViews[2].hit.point[2]-1,'front and rear camera rays must see different physical surfaces');
    assert.ok(modelViews[1].hit.point[0]>.5,'side camera must see the vehicle side');
    checks.push({check:'front/side/rear cameras hit different corresponding mesh surfaces and screenshots show actual perspective, without Sprite or XYZ changes',passed:true,modelViews});
    const measuredBox={location:{x:.3,y:-.2,z:.9},extent:{x:2.2,y:.95,z:.65},rotation:{yaw:31,pitch:-9,roll:14}};
    await page.evaluate(box=>window.__qaScene.updateEgoReference({id:999,bounding_box:box}),measuredBox);
    const fitted=await snapshot(),basis=[[0,1,0],[0,0,1],[-1,0,0]].map(axis=>{const v=rotate(axis,measuredBox.rotation);return[v[1],v[2],-v[0]];});
    fitted.egoReference.basis.forEach((axis,i)=>near(axis,basis[i]));
    const dimensions=fitted.egoReference.displayFit.chassisDimensions;
    const expectedScale=Math.min(measuredBox.extent.y*2/dimensions[0],measuredBox.extent.x*2/dimensions[2]);
    near(fitted.egoReference.scale,[expectedScale,expectedScale,expectedScale]);
    const modelCenterOffset=(dimensions[1]*expectedScale-measuredBox.extent.z*2)/2;
    near(fitted.egoReference.position,[measuredBox.location.y,measuredBox.location.z,-measuredBox.location.x].map((v,i)=>v+basis[1][i]*modelCenterOffset));
    assert.equal(fitted.positionsHash,initial.positionsHash);assert.equal(fitted.data.egoReferenceMode,'measured-model');
    await page.evaluate(ego=>window.__qaScene.updateEgoReference(ego),recorded.status.ego);
    checks.push({check:'full yaw/pitch/roll bbox fits by uniform min(width,length) scale and anchors the real box bottom without compressing roof equipment or moving cloud',passed:true,fit:fitted.egoReference.displayFit});
    await lidar.getByRole('button',{name:'俯视',exact:true}).click(); current=await snapshot(); assert.equal(current.data.viewPreset,'top'); assert.equal(current.data.cameraAligned,'false');
    assert.ok(current.egoReference.visible && current.egoReference.projectedVisible);
    await lidar.getByRole('button',{name:'相机视角',exact:true}).click(); current=await snapshot();
    const profile=recorded.status.camera_geometry, mount=profile.mount, pitch=mount.rotation.pitch*Math.PI/180;
    near(current.camera.position,[mount.location.y,mount.location.z,-mount.location.x]);
    near(current.camera.direction,[0,Math.sin(pitch),-Math.cos(pitch)]);
    near([current.camera.fov],[2*Math.atan(Math.tan(profile.fov*Math.PI/360)/(profile.width/profile.height))*180/Math.PI]);
    assert.equal(current.data.viewPreset,'camera'); assert.equal(current.data.cameraAligned,'true');
    assert.ok(current.egoReference.visible && current.egoReference.projectedVisible);
    await page.evaluate(()=>window.__qaScene.resetView('follow')); const alias=await snapshot(); near(alias.camera.position,current.camera.position); near(alias.camera.direction,current.camera.direction);
    await page.setViewportSize({width:1920,height:1080}); await page.waitForFunction(()=>window.__qaScene.camera.aspect===window.__qaScene.container.clientWidth/window.__qaScene.container.clientHeight);
    const resized=await snapshot(); near([resized.camera.fov],[current.camera.fov]);
    checks.push({check:'top preset, actual recorded camera calibration and follow alias preserve mount/direction/FOV through resize',passed:true,camera:current.camera});
    await lidar.getByRole('button',{name:'点云视角',exact:true}).click();
    const beforeOrbit=await snapshot(), box=await canvas.boundingBox();
    await page.mouse.move(box.x+box.width*.65,box.y+box.height*.4); await page.mouse.down();
    await page.mouse.move(box.x+box.width*.75,box.y+box.height*.47,{steps:10}); await page.mouse.up();
    const orbited=await snapshot(); assert.equal(orbited.data.viewPreset,'orbit'); assert.notDeepEqual(orbited.camera.position,beforeOrbit.camera.position);
    await page.mouse.wheel(0,-300); await wait(200); const zoomed=await snapshot(); assert.notDeepEqual(zoomed.camera.position,orbited.camera.position);
    await page.mouse.down({button:'right'}); await page.mouse.move(box.x+box.width*.7,box.y+box.height*.42,{steps:8}); await page.mouse.up({button:'right'});
    const panned=await snapshot(); assert.notDeepEqual(panned.camera.position,zoomed.camera.position); assert.equal(panned.positionsHash,initial.positionsHash);
    await canvas.dblclick({position:{x:box.width*.65,y:box.height*.4}}); current=await snapshot(); assert.equal(current.data.viewPreset,'pointcloud');
    near(current.camera.position,beforeOrbit.camera.position); assert.equal(current.positionsHash,initial.positionsHash);
    await page.waitForFunction(()=>document.querySelector('[data-testid="lidar-3d"]').dataset.feedState==='stale');
    assert.match(await lidar.locator('.lidar-notice').innerText(),/保留最后一帧/); assert.equal((await snapshot()).positionsHash,initial.positionsHash);
    checks.push({check:'rotation, panning and zoom change the camera only; double-click resets pointcloud view; frozen recording is explicitly stale with retained genuine points',passed:true});
    await page.evaluate(()=>window.__qaRoot.unmount()); await page.waitForFunction(()=>window.__qaDisposal?.disposed);
    const disposal=await page.evaluate(()=>window.__qaDisposal); assert.ok(disposal.overlayDisposed && !disposal.canvasConnected);
    assert.ok(disposal.geometries>0 && disposal.materials>0); assert.equal(disposal.disposedGeometries,disposal.geometries); assert.equal(disposal.disposedMaterials,disposal.materials);
    assert.ok(disposal.textures>0);assert.equal(disposal.disposedTextures,disposal.textures);
    await wait(200); const afterUnmount=calls.length; await wait(450); assert.equal(calls.length,afterUnmount);
    checks.push({check:'application unmount removes canvas, disposes all captured scene geometries/materials and overlay, and stops polling',passed:true,disposal});
    assert.deepEqual(errors,[]); assert.deepEqual(shaderErrors,[]); assert.deepEqual(externalRequests,[]);
    assert.equal(calls.filter(c=>c.method!=='GET').length,0); assert.deepEqual(websocketMessages,[]);
    for(const [name,file] of Object.entries(files)) assert.equal(sha(fs.readFileSync(file)),recordingHashes[name]);
    assert.ok(modelRequests.some(request=>request.path===MODEL_URL&&request.mode==='success'));
    checks.push({check:'approved self-contained real GLB is loaded from local assets, replacing both the rejected Sprite and procedural SUV',passed:true,modelUrl:MODEL_URL,sha256:sha(modelAsset)});
    modelMode='failure';await page.goto(base,{waitUntil:'domcontentloaded'});
    await page.waitForFunction(count=>window.__qaScene?.cloud.geometry.drawRange.count===count&&window.__qaScene.renderer.domElement.dataset.egoModelLoaded==='model-error',defaultCloud.count);
    const failed=await snapshot();assert.equal(failed.egoReference.visible,false);assert.equal(failed.egoReference.solidEgoMeshes,0);assert.equal(failed.count,initial.count);assert.equal(failed.positionsHash,initial.positionsHash);
    await settings.click(); await assertSize(2.0);
    checks.push({check:'range control and point-size uniform agree at mount, after manual settings, source loss, recovery and remount',passed:true});
    assert.match(await lidar.locator('.lidar-notice').innerText(),/模型.*加载失败/);
    await page.evaluate(()=>window.__qaRoot.unmount());
    modelMode='pending';await page.goto(base,{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.__qaScene&&window.__qaScene.renderer.domElement.dataset.egoModelLoaded==='loading-model');
    assert.equal(modelRequested,true);await page.evaluate(()=>window.__qaRoot.unmount());
    const beforeLate=await page.evaluate(()=>({textures:(window.__qaTextureDisposals||[]).length,geometries:(window.__qaGeometryDisposals||[]).length}));releaseModel();
    await page.waitForFunction(before=>(window.__qaTextureDisposals||[]).length>before.textures&&(window.__qaGeometryDisposals||[]).length>before.geometries,beforeLate);
    const late=await page.evaluate(()=>({disposed:window.__qaScene.disposed,modelChildren:window.__qaScene.egoVisual.children.length,
      connected:window.__qaScene.renderer.domElement.isConnected,loaded:window.__qaScene.renderer.domElement.dataset.egoModelLoaded}));
    assert.equal(late.disposed,true);assert.equal(late.modelChildren,0);assert.equal(late.connected,false);assert.equal(late.loaded,'loading-model');
    checks.push({check:'model failure is explicit with no rejected substitute; late GLB textures after unmount are disposed without reattaching or claiming loaded',passed:true});
    assert.deepEqual(errors,[]); assert.deepEqual(shaderErrors,[]); assert.deepEqual(externalRequests,[]);
    assert.equal(calls.filter(c=>c.method!=='GET').length,0); assert.deepEqual(websocketMessages,[]);
    const result={mode:'Offline recorded real response snapshots; independent capture times, separate saved camera image; fixed banner, no live engine/API access',
      recordingInfo:JSON.parse(fs.readFileSync(path.join(recordingDirectory,'capture-info.json'))),recordingHashes,imageSha256:sha(jpeg),checks,layouts,errors,shaderErrors,externalRequests,
      apiGetCount:calls.length,mutations:0,websocketClientMessages:websocketMessages,modelRequests,modelAsset:{url:MODEL_URL,sha256:sha(modelAsset),bytes:modelAsset.length},provenance};
    fs.writeFileSync(path.join(output,'browser-results.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify({mode:result.mode,checks:checks.map(({check,passed})=>({check,passed})),modelAsset:result.modelAsset,
      layouts:layouts.map(row=>({viewport:row.viewport,toolbarAreaFraction:row.toolbarAreaFraction,modelAreaFraction:row.model.modelAreaFraction,settingsOverlap:row.settings.overlap})),
      apiGetCount:result.apiGetCount,errors,shaderErrors,externalRequests,mutations:0},null,2));
  } finally { await browser?.close(); await vite.close(); }
}
module.exports={rendererHook,assertResearchSuv,MODEL_URL};
if(require.main===module) main().catch(error=>{console.error(error);process.exitCode=1;});
