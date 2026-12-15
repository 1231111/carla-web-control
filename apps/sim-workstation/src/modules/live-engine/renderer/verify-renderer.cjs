// Static replay of one recorded real HTTP LiDAR response. All API requests are
// blocked. This script never contacts CARLA, changes a frame, or creates points.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const repo = path.resolve(__dirname, '../../../../../..');
const appRoot = path.join(repo, 'apps/sim-workstation');
const output = path.join(repo, 'docs/verification/vue-live-lidar-2026-12-04');
const modelFile=path.join(appRoot,'public/models/research-suv/ego-research-suv.glb');
const modelSource=JSON.parse(fs.readFileSync(path.join(appRoot,'public/models/research-suv/source.json'),'utf8'));
const modelSha=createHash('sha256').update(fs.readFileSync(modelFile)).digest('hex');
const sourcePath = path.join(repo, 'docs/verification/lidar-presentation-2026-12-03/recorded-lidar.json');

const raw = fs.readFileSync(sourcePath, 'utf8');
const recorded = JSON.parse(raw);
const base = 'http://127.0.0.1:5196';
const near = (actual, expected, tolerance = 1e-6) => {
  assert.equal(actual.length, expected.length);
  actual.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) < tolerance, `${v} != ${expected[i]} at ${i}`));
};
// Independent sequential Euler oracle, not production poseOf/buildCloud.
function rotate([x, y, z], r = {}) {
  const [roll, pitch, yaw] = ['roll', 'pitch', 'yaw'].map(key => (r[key] || 0) * Math.PI / 180);
  const yr = Math.cos(roll) * y + Math.sin(roll) * z, zr = -Math.sin(roll) * y + Math.cos(roll) * z;
  const xp = Math.cos(pitch) * x - Math.sin(pitch) * zr, zp = Math.sin(pitch) * x + Math.cos(pitch) * zr;
  return [Math.cos(yaw) * xp - Math.sin(yaw) * yr, Math.sin(yaw) * xp + Math.cos(yaw) * yr, zp];
}
function measuredPositions() {
  const source = recorded.metadata.measurement_pose, target = recorded.ego;
  const basis = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(axis => rotate(axis, target.rotation));
  return recorded.points.flatMap(point => {
    const world = rotate(point, source.rotation).map((value, i) => value + source.location[['x', 'y', 'z'][i]] - target.location[['x', 'y', 'z'][i]]);
    const local = basis.map(axis => axis.reduce((sum, value, i) => sum + value * world[i], 0));
    if (Math.hypot(...local) < 1 || Math.hypot(...local) > 80) return [];
    return [Math.fround(local[1]), Math.fround(local[2]), Math.fround(-local[0])];
  });
}

async function startFrontend() {
  const child = spawn(process.execPath, [path.join(appRoot, 'node_modules/vite/bin/vite.js'),
    '--config', 'vite.platform.config.ts',
    '--host', '127.0.0.1', '--port', '5196', '--strictPort'],
  { cwd: appRoot, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  let log = '';
  child.stdout.on('data', value => { log += value; }); child.stderr.on('data', value => { log += value; });
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline && child.exitCode === null) {
    try { if ((await fetch(base)).ok) return child; } catch {}
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  child.kill(); throw new Error('Isolated Vite did not start: ' + log);
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  assert.equal(recorded.frame, 54046); assert.equal(recorded.points.length, 37087);
  const sourceHash = createHash('sha256').update(raw).digest('hex'), expectedPositions = measuredPositions();
  assert.equal(expectedPositions.length / 3, 37087);
  const server = await startFrontend();
  let browser;
  const errors = [], forbidden = [], modelRequests = [], results = [];
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    page.on('request', request => { if (/\/models\//.test(request.url())) modelRequests.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error' && /THREE|shader|WebGL|GL_INVALID/i.test(message.text())) errors.push(message.text()); });
    await page.route('**/api/**', route => { forbidden.push(route.request().url()); return route.abort(); });
    await page.route('**/__recorded_lidar__', route => route.fulfill({ contentType: 'application/json', body: raw }));
    await page.route('**/__lidar_presentation__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"><style>
      body{margin:0;background:#03070b;color:#dbe9ed;font:13px system-ui}#label{position:absolute;inset:0 0 auto;height:42px;box-sizing:border-box;padding:12px 18px;background:#172126;color:#c2d1d7}#scene{position:absolute;inset:42px 0 0}#caption{position:absolute;bottom:16px;left:18px;color:#8298a2;pointer-events:none}canvas{display:block}
      </style></head><body><div id="label">已录制的真实 LiDAR 静态点云 · 帧 ${recorded.frame} · 原始 ${recorded.points.length} 点 · 非实时</div><div id="scene"></div><div id="caption">点云视角 · 高度着色 · 80 m 显示过滤 · 自车模型为示意 · 未叠加地图</div><script type="module">
      const {LidarScene}=await import('/src/modules/live-engine/renderer/LidarScene.js');
      const {buildCloud,normalizeFrame}=await import('/src/modules/live-engine/renderer/pointCloud.mjs');
      const THREE=await import('/node_modules/.vite/deps/three.js');
      const data=await(await fetch('/__recorded_lidar__')).json();
      const scene=new LidarScene(document.getElementById('scene'),error=>{window.presentationErrors.push(error)});
      window.presentationErrors=[];window.presentationScene=scene;window.THREE=THREE;
      const cloud=buildCloud([normalizeFrame(data)],'height',80,data.ego);scene.setCloud(cloud);
      scene.setActors([],data.ego);scene.setOverlayVisible(false);scene.setEgoVisible(true);
      window.originalCloud=cloud;window.positionArray=scene.cloud.geometry.getAttribute('position').array;
      window.uploadVersion=scene.cloud.geometry.getAttribute('position').version;
      window.snapshot=()=>({count:scene.cloud.geometry.drawRange.count,preset:scene.renderer.domElement.dataset.viewPreset,
        cameraAligned:scene.renderer.domElement.dataset.cameraAligned,pointSize:scene.cloud.material.uniforms.pointSize.value,
        material:{depthWrite:scene.cloud.material.depthWrite,depthTest:scene.cloud.material.depthTest,alphaToCoverage:scene.cloud.material.alphaToCoverage},
        egoMeshes:(()=>{let count=0;scene.ego.traverse(object=>{if(object.isMesh)count++});return count})(),
        egoModel:scene.renderer.domElement.dataset.egoModelLoaded,egoMode:scene.renderer.domElement.dataset.egoReferenceMode,
        egoSource:scene.ego.userData.source,egoSize:new THREE.Box3().setFromObject(scene.egoVisual).getSize(new THREE.Vector3()).toArray(),
        chassisDimensions:scene.egoModelChassisDimensions?.toArray(),displayFit:scene.egoVisual.userData.displayFit,
        modelOpacity:(()=>{const opacity=[];scene.egoVisual.traverse(object=>{if(object.isMesh)for(const material of(Array.isArray(object.material)?object.material:[object.material]))opacity.push(material.opacity)});return opacity})(),
        modelScreenRatio:(()=>{scene.camera.updateMatrixWorld(true);const b=new THREE.Box3().setFromObject(scene.egoVisual);const p=[];
          for(const x of[b.min.x,b.max.x])for(const y of[b.min.y,b.max.y])for(const z of[b.min.z,b.max.z])p.push(new THREE.Vector3(x,y,z).project(scene.camera));
          return [(Math.max(...p.map(v=>v.x))-Math.min(...p.map(v=>v.x)))/2,(Math.max(...p.map(v=>v.y))-Math.min(...p.map(v=>v.y)))/2]})(),
        egoMeasured:scene.ego.userData.measuredSize,egoBounds:scene.egoOutline.visible,
        uploaded:scene.cloud.geometry.getAttribute('position').version,
        stableArray:scene.cloud.geometry.getAttribute('position').array===window.positionArray,
        rendered:scene.renderer.info.render.points,drawCalls:scene.renderer.info.render.calls,
        contextLost:scene.renderer.getContext().isContextLost(),errors:window.presentationErrors});
      window.ready=true;
      </script></body></html>` }));
    await page.goto(base + '/__lidar_presentation__', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.ready && window.presentationScene.renderer.info.render.points > 0
      && window.presentationScene.renderer.domElement.dataset.egoModelLoaded === 'research-suv');
    await page.waitForTimeout(250);
    const initial = await page.evaluate(() => window.snapshot());
    const positions = await page.evaluate(() => Array.from(window.presentationScene.cloud.geometry.getAttribute('position').array.slice(0, window.presentationScene.cloud.geometry.drawRange.count * 3)));
    near(positions, expectedPositions, 1e-5);
    assert.equal(initial.count, 37087);
    assert.equal(initial.preset, 'pointcloud'); assert.equal(initial.cameraAligned, 'false');
    assert.equal(initial.pointSize, 2.0); assert.ok(initial.egoMeshes > 0);
    assert.equal(initial.egoModel, 'research-suv'); assert.equal(initial.egoMode, 'model');
    assert.match(initial.egoSource, /Illustrative/); assert.match(initial.egoSource, /not measured/);
    assert.ok(initial.chassisDimensions?.every(v => v > 0));
    assert.ok(initial.displayFit.proportionsPreserved);
    assert.ok(initial.modelScreenRatio.every(value => value > 0 && value < .2));
    assert.equal(initial.egoMeasured, false); assert.equal(initial.egoBounds, false);
    assert.equal(initial.material.depthWrite, true); assert.equal(initial.material.alphaToCoverage, true);
    assert.equal(initial.rendered, initial.count); assert.equal(initial.contextLost, false);
    results.push({ check: 'independent Euler oracle verifies every recorded return; compact original illustrative SUV keeps pointcloud view dominant', passed: true, snapshot: initial });
    await page.screenshot({ path: path.join(output, 'renderer-recorded-pointcloud-oblique.png') });
    await page.evaluate(() => window.presentationScene.resetView('top'));
    await page.waitForTimeout(120);
    await page.screenshot({ path: path.join(output, 'renderer-recorded-pointcloud-top.png') });
    const top = await page.evaluate(() => window.snapshot());
    assert.equal(top.preset, 'top'); assert.equal(top.count, initial.count);
    assert.equal(top.uploaded, initial.uploaded); assert.equal(top.stableArray, true);
    results.push({ check: 'top preset and idle render frames retain all filtered points and reuse the upload buffer without reupload', passed: true });
    await page.setViewportSize({ width: 960, height: 640 });
    await page.evaluate(() => window.presentationScene.resetView('pointcloud'));
    await page.waitForTimeout(120);
    const resized = await page.evaluate(() => window.snapshot());
    assert.equal(resized.count, initial.count); assert.equal(resized.uploaded, initial.uploaded);
    results.push({ check: 'resize and pointcloud reset preserve point count and upload version', passed: true });
    const reference = await page.evaluate(async () => {
      // Explicit mathematical bbox fixture, unrelated to the recorded ego.
      // It checks outline and display fit, without modifying the measured cloud.
      const THREE = await import('/node_modules/.vite/deps/three.js');
      const scene = window.presentationScene;
      const location = { x: .4, y: -.2, z: .8 }, extent = { x: 2.1, y: .9, z: .75 };
      const rotation = { yaw: 37, pitch: -8, roll: 11 };
      scene.updateEgoReference({ id: 'math-bbox-fixture', bounding_box: { location, extent, rotation } });
      scene.egoOutline.updateMatrix();
      const actual = new THREE.Vector3(.5, .5, .5).applyMatrix4(scene.egoOutline.matrix).toArray();
      const [yaw, pitch, roll] = [rotation.yaw, rotation.pitch, rotation.roll].map(v => v * Math.PI / 180);
      const x = -extent.x, y = extent.y, z = extent.z;
      const yr = Math.cos(roll) * y + Math.sin(roll) * z, zr = -Math.sin(roll) * y + Math.cos(roll) * z;
      const xp = Math.cos(pitch) * x - Math.sin(pitch) * zr, zp = Math.sin(pitch) * x + Math.cos(pitch) * zr;
      const expected = [Math.sin(yaw) * xp + Math.cos(yaw) * yr + location.y,
        zp + location.z, -(Math.cos(yaw) * xp - Math.sin(yaw) * yr + location.x)];
      const measuredMode = scene.renderer.domElement.dataset.egoReferenceMode;
      const chassis = scene.egoModelChassisDimensions.toArray(), scale = scene.egoVisual.scale.toArray();
      const bottomMeasured = scene.egoOutline.position.clone().add(new THREE.Vector3(0, -extent.z, 0).applyQuaternion(scene.egoOutline.quaternion));
      const bottomModel = scene.egoVisual.position.clone().add(new THREE.Vector3(0, -chassis[1] * scale[1] / 2, 0).applyQuaternion(scene.egoVisual.quaternion));
      const modelPoseMatches = bottomModel.distanceTo(bottomMeasured) < 1e-9
        && scene.egoVisual.quaternion.angleTo(scene.egoOutline.quaternion) < 1e-7;
      scene.updateEgoReference({ id: 'no-bbox-fixture' });
      return { actual, expected, measuredMode, chassis, scale, modelPoseMatches, cleared: !scene.egoOutline.visible,
        missingMode: scene.renderer.domElement.dataset.egoReferenceMode, count: scene.cloud.geometry.drawRange.count };
    });
    reference.actual.forEach((value, index) => assert.ok(Math.abs(value - reference.expected[index]) < 1e-8));
    assert.equal(reference.measuredMode, 'measured-model'); assert.equal(reference.cleared, true);
    const expectedScale = Math.min(1.8 / reference.chassis[0], 4.2 / reference.chassis[2]);
    near(reference.scale, [expectedScale, expectedScale, expectedScale], 1e-8);
    assert.equal(reference.modelPoseMatches, true);
    assert.equal(reference.missingMode, 'model'); assert.equal(reference.count, initial.count);
    results.push({ check: 'independent mathematical bbox oracle stays exact; SUV preserves proportions/full rotation and rests at measured bottom, without squashing roof into sedan height', passed: true });
    const modelDetail = await page.evaluate(() => {
      const s=window.presentationScene,meshes=[];s.egoVisual.traverse(o=>{if(o.isMesh)meshes.push(o)});
      const body=meshes.find(o=>o.name==='licensed-suv-body-mesh'),p=body.geometry.getAttribute('position'),uv=body.geometry.getAttribute('uv');
      const texture=body.material.map,canvas=document.createElement('canvas');canvas.width=texture.image.width;canvas.height=texture.image.height;
      const ctx=canvas.getContext('2d',{willReadFrequently:true});ctx.drawImage(texture.image,0,0);const pixels=ctx.getImageData(0,0,canvas.width,canvas.height).data;
      body.updateWorldMatrix(true,false);s.egoVisual.updateWorldMatrix(true,false);const localToVisual=s.egoVisual.matrixWorld.clone().invert().multiply(body.matrixWorld);
      const stats={tire:{total:0,dark:0},glass:{total:0,dark:0},body:{total:0,light:0}};
      for(let i=0;i<p.count;i++){
        const q=new window.THREE.Vector3().fromBufferAttribute(p,i).applyMatrix4(localToVisual);
        // Raw display geometry is centered around chassis; restore ground height.
        const y=q.y+s.egoModelChassisDimensions.y/2,x=Math.abs(q.x),z=q.z;
        const u=uv.getX(i),v=uv.getY(i),px=Math.max(0,Math.min(canvas.width-1,Math.floor(u*canvas.width))),py=Math.max(0,Math.min(canvas.height-1,Math.floor((texture.flipY?1-v:v)*canvas.height)));
        const k=(py*canvas.width+px)*4,luma=(pixels[k]+pixels[k+1]+pixels[k+2])/3;
        if(Math.abs(q.x-(q.x<0?-.925625:.917682))<.002&&y<.72&&Math.abs(z)>.95&&Math.abs(z)<1.78){stats.tire.total++;if(luma<100)stats.tire.dark++;}
        if(x>.58&&y>1.15&&y<1.5&&z>-.5&&z<1.55){stats.glass.total++;if(luma<110)stats.glass.dark++;}
        if(x>.7&&y>.65&&y<1.05&&Math.abs(z)<.75){stats.body.total++;if(luma>160)stats.body.light++;}
      }
      return {names:meshes.map(o=>o.name),meshCount:meshes.length,sprites:(()=>{let n=0;s.egoVisual.traverse(o=>{if(o.isSprite)n++});return n})(),
        triangles:meshes.reduce((sum,o)=>sum+(o.geometry.index?o.geometry.index.count:o.geometry.getAttribute('position').count)/3,0),
        bodyTriangles:(body.geometry.index?body.geometry.index.count:p.count)/3,texture:{width:canvas.width,height:canvas.height,flipY:texture.flipY,colorSpace:texture.colorSpace},stats};
    });
    assert.equal(modelDetail.sprites,0);assert.equal(modelDetail.meshCount,modelSource.meshCount);assert.equal(modelDetail.bodyTriangles,143748);assert.equal(modelDetail.triangles,modelSource.totalTriangles);
    assert.ok(modelDetail.names.some(n=>/lidar/i.test(n)));assert.ok(modelDetail.names.some(n=>/roof-platform/i.test(n)));
    assert.equal(modelDetail.texture.width,1280);assert.equal(modelDetail.texture.height,1280);
    assert.ok(modelDetail.stats.tire.total>50&&modelDetail.stats.tire.dark/modelDetail.stats.tire.total>.15,'Real wheel surface UVs must sample dark tires');
    assert.ok(modelDetail.stats.glass.total>100&&modelDetail.stats.glass.dark/modelDetail.stats.glass.total>.15,'Side glass UVs must sample dark windows');
    assert.ok(modelDetail.stats.body.total>100&&modelDetail.stats.body.light/modelDetail.stats.body.total>.6,'Door UVs must sample white paint');
    assert.ok(initial.drawCalls<35);
    results.push({check:'licensed real SUV body retains every source triangle, actual roof geometry and spatially correct tire/glass/body texture UVs; no sprites',passed:true,modelDetail});
    const surfaces=await page.evaluate(()=>{
      const s=window.presentationScene,T=window.THREE;s.scene.updateMatrixWorld(true);const bodies=[];s.egoVisual.traverse(o=>{if(o.isMesh&&o.name==='licensed-suv-body-mesh')bodies.push(o)});
      return [['front',[0,.7,-4],[0,0,1]],['rear',[0,.7,4],[0,0,-1]],['left',[-4,.7,0],[1,0,0]],['right',[4,.7,0],[-1,0,0]]].map(([name,origin,direction])=>{
        const hit=new T.Raycaster(new T.Vector3(...origin),new T.Vector3(...direction)).intersectObjects(bodies,true)[0];
        return {name,object:hit?.object.name,point:hit?.point.toArray(),normal:hit?.face.normal.toArray()};
      });
    });
    surfaces.forEach(probe=>{assert.ok(probe.point,`${probe.name} must hit real 3D surface`);assert.equal(probe.object,'licensed-suv-body-mesh');
      if(probe.name==='front')assert.ok(probe.point[2]<-2);
      if(probe.name==='rear')assert.ok(probe.point[2]>2);
      if(probe.name==='left')assert.ok(probe.point[0]<-.7);
      if(probe.name==='right')assert.ok(probe.point[0]>.7);
    });
    results.push({check:'front/rear/left/right rays intersect different actual curved body surfaces, proving a rotatable mesh rather than a billboard',passed:true,surfaces});
    let assetMode='normal';const held=[];
    await page.route('**/models/research-suv/ego-research-suv.glb*',route=>{if(assetMode==='hold'){held.push(route);return;}return assetMode==='fail'?route.abort('failed'):route.continue();});
    const waitHeld=async()=>{const end=Date.now()+5000;while(!held.length&&Date.now()<end)await new Promise(r=>setTimeout(r,10));assert.ok(held.length);};
    const auxiliary=async()=>page.evaluate(async()=>{
      const {LidarScene}=await import('/src/modules/live-engine/renderer/LidarScene.js');const c=document.createElement('div');c.style.cssText='position:absolute;left:-2000px;width:400px;height:300px';document.body.append(c);
      window.auxErrors=[];const s=new LidarScene(c,e=>window.auxErrors.push(e));window.auxScene=s;window.auxContainer=c;
      s.updateEgoReference({id:'load-anchor',bounding_box:{location:{x:.3,y:-.1,z:.9},extent:{x:2.2,y:1,z:.8},rotation:{yaw:12,pitch:2,roll:-3}}});s.setEgoVisible(false);
      return {anchor:s.egoVisual.position.toArray(),loaded:s.renderer.domElement.dataset.egoModelLoaded};
    });
    assetMode='hold';await auxiliary();await waitHeld();
    const before=await page.evaluate(()=>({loaded:window.auxScene.renderer.domElement.dataset.egoModelLoaded}));assert.equal(before.loaded,'loading-model');
    assetMode='normal';for(const route of held.splice(0))await route.continue();await page.waitForFunction(()=>window.auxScene.renderer.domElement.dataset.egoModelLoaded==='research-suv');
    const after=await page.evaluate(()=>{const s=window.auxScene;return {visible:s.ego.visible,mode:s.renderer.domElement.dataset.egoReferenceMode,position:s.egoVisual.position.toArray(),
      bottom:s.egoVisual.position.clone().add(new window.THREE.Vector3(0,-s.egoModelChassisDimensions.y*s.egoVisual.scale.y/2,0).applyQuaternion(s.egoVisual.quaternion)).toArray(),
      expected:s.egoOutline.position.clone().add(new window.THREE.Vector3(0,-s.egoOutline.scale.y/2,0).applyQuaternion(s.egoOutline.quaternion)).toArray()};});
    assert.equal(after.visible,false);assert.equal(after.mode,'measured-model');near(after.bottom,after.expected,1e-8);
    await page.evaluate(()=>{window.auxScene.dispose();window.auxContainer.remove();});
    results.push({check:'delayed GLB load preserves hidden state and latest full-pose measured bottom anchor',passed:true});
    assetMode='fail';await auxiliary();await page.waitForFunction(()=>window.auxScene.renderer.domElement.dataset.egoModelLoaded==='model-error');
    const failed=await page.evaluate(()=>({children:window.auxScene.egoVisual.children.length,errors:window.auxErrors}));assert.equal(failed.children,0);assert.equal(failed.errors.length,1);
    await page.evaluate(()=>{window.auxScene.dispose();window.auxContainer.remove();});
    results.push({check:'missing GLB reports explicit load error and never substitutes a photograph or generated fake body',passed:true,failed});
    // Test-only response instrumentation attaches listeners to the actual late
    // tree. It avoids relying on constructor identity across Vite optimized
    // Three.js module URLs, without changing disposal/control behavior.
    await page.route('**/src/modules/live-engine/renderer/LidarScene.js*',async route=>{
      const result=await route.fetch();const body=await result.text();
      return route.fulfill({response:result,body:body.replace('if (this.disposed) { disposeTree(gltf.scene); return; }',
        `if (this.disposed) { const gs=new Set(),ms=new Set(),ts=new Set();gltf.scene.traverse(o=>{if(o.geometry)gs.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[])){ms.add(m);for(const t of Object.values(m))if(t?.isTexture)ts.add(t)}});const c=window.lateAsset={geometry:gs.size,material:ms.size,texture:ts.size,geometryDisposals:0,materialDisposals:0,textureDisposals:0};gs.forEach(g=>g.addEventListener('dispose',()=>c.geometryDisposals++));ms.forEach(m=>m.addEventListener('dispose',()=>c.materialDisposals++));ts.forEach(t=>t.addEventListener('dispose',()=>c.textureDisposals++));disposeTree(gltf.scene);window.lateComplete=true;return; }`)});
    });
    // A query isolates the test response module from the already loaded one.
    assetMode='hold';await page.evaluate(async()=>{const {LidarScene}=await import('/src/modules/live-engine/renderer/LidarScene.js?late-test');const c=document.createElement('div');c.style.cssText='position:absolute;left:-2000px;width:400px;height:300px';document.body.append(c);window.auxContainer=c;window.auxScene=new LidarScene(c,()=>{});});await waitHeld();
    await page.evaluate(()=>{window.auxScene.dispose();window.auxContainer.remove();});
    assetMode='normal';for(const route of held.splice(0))await route.continue();await page.waitForFunction(()=>window.lateComplete===true);
    const late=await page.evaluate(()=>({disposed:window.auxScene.disposed,children:window.auxScene.egoVisual.children.length,attached:window.auxScene.renderer.domElement.isConnected,resources:window.lateAsset}));
    assert.equal(late.disposed,true);assert.equal(late.children,0);assert.equal(late.attached,false);
    assert.ok(late.resources.geometry>0&&late.resources.material>0&&late.resources.texture>0);
    assert.equal(late.resources.geometry,late.resources.geometryDisposals);assert.equal(late.resources.material,late.resources.materialDisposals);assert.equal(late.resources.texture,late.resources.textureDisposals);
    results.push({check:'successful GLB arriving after dispose frees its geometry/material/texture without installing or reattaching',passed:true,late});
    // Close-up illustration: measured data stays in its original GPU buffer.
    await page.setViewportSize({width:1200,height:900});
    await page.evaluate(()=>{const s=window.presentationScene;s.cloud.visible=false;s.setEgoVisible(true);s.controls.enableDamping=false;
      s.renderer.setClearColor(0x202932,1);document.getElementById('label').textContent='开放许可真实 SUV 网格 · 车顶设备为示意附件 · 非当前车辆实测外观';
      document.getElementById('caption').textContent='外观检查 · 原始点云保留于原buffer，近景仅隐藏扫描显示';});
    for(const [name,position] of [['front',[-4,2.8,-4.8]],['side',[5.8,1.9,0]],['rear',[4,2.8,4.8]]]){
      await page.evaluate(position=>{const s=window.presentationScene;s.controls.target.set(0,1.1,0);s.camera.position.fromArray(position);s.controls.update();},position);
      await page.waitForTimeout(100);await page.screenshot({path:path.join(output,`renderer-suv-${name}-closeup.png`)});
    }
    const hidden=await page.evaluate(()=>{const s=window.presentationScene;s.setEgoVisible(false);return {visible:s.ego.visible,count:s.cloud.geometry.drawRange.count,uploaded:s.cloud.geometry.getAttribute('position').version};});
    assert.equal(hidden.visible,false);assert.equal(hidden.count,initial.count);assert.equal(hidden.uploaded,initial.uploaded);
    assert.ok(modelRequests.every(url=>url.includes('/models/research-suv/ego-research-suv.glb')));
    results.push({check:'visibility changes retain scan buffer/count/upload version; only approved GLB asset requested',passed:true});
    const disposal=await page.evaluate(()=>{const s=window.presentationScene,geometries=new Set(),materials=new Set(),textures=new Set();
      s.scene.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[])){materials.add(m);for(const v of Object.values(m))if(v?.isTexture)textures.add(v)}});
      const counts={geometries:geometries.size,materials:materials.size,geometryDisposals:0,materialDisposals:0,textures:textures.size,textureDisposals:0};
      textures.forEach(t=>t.addEventListener('dispose',()=>counts.textureDisposals++));
      geometries.forEach(g=>g.addEventListener('dispose',()=>counts.geometryDisposals++));materials.forEach(m=>m.addEventListener('dispose',()=>counts.materialDisposals++));
      s.dispose();s.dispose();return {...counts,disposed:s.disposed,attached:s.renderer.domElement.isConnected};});
    assert.equal(disposal.geometries,disposal.geometryDisposals);assert.equal(disposal.materials,disposal.materialDisposals);assert.equal(disposal.textures,disposal.textureDisposals);
    assert.equal(disposal.disposed,true);assert.equal(disposal.attached,false);assert.equal(await page.locator('canvas').count(),0);
    results.push({check:'idempotent dispose releases every geometry/material and removes the canvas',passed:true,disposal});
    assert.deepEqual(errors, []); assert.deepEqual(forbidden, []);
    assert.equal(createHash('sha256').update(fs.readFileSync(sourcePath)).digest('hex'), sourceHash);
    assert.equal(modelSha,modelSource.convertedSha256);
    const report = { sourceSha256:sourceHash, modelSha256:modelSha, externalModelRequests:modelRequests, source: 'Static unmodified recorded real HTTP LiDAR response; no live simulation or API calls from this browser',
      frame: recorded.frame, rawCount: recorded.raw_count, recordedCount: recorded.points.length, displayedCount: initial.count,
      results, browserErrors: errors, unexpectedApiRequests: forbidden };
    fs.writeFileSync(path.join(output, 'renderer-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({output,groups:results.length,points:initial.count,meshCount:initial.egoMeshes,drawCalls:initial.drawCalls,errors}));
  } finally { await browser?.close(); server.kill(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
