// HISTORICAL ONLY: requires the now superseded procedural SUV implementation.
// Static replay of one recorded real HTTP LiDAR response. All API requests are
// blocked. This script never contacts CARLA, changes a frame, or creates points.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const output = path.resolve(__dirname, '../../docs/verification/ego-sensor-suv-2026-12-03');
const sourcePath = path.resolve(__dirname, '../../docs/verification/lidar-presentation-2026-12-03/recorded-lidar.json');
const { createHash } = require('node:crypto');
const raw = fs.readFileSync(sourcePath, 'utf8');
const recorded = JSON.parse(raw);
const base = 'http://127.0.0.1:5186';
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
  const child = spawn(process.execPath, [path.resolve(__dirname, '../node_modules/vite/bin/vite.js'),
    '--host', '127.0.0.1', '--port', '5186', '--strictPort'],
  { cwd: path.resolve(__dirname, '..'), stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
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
      const {LidarScene}=await import('/src/modules/simulation/lidar/LidarScene.js');
      const {buildCloud,normalizeFrame}=await import('/src/modules/simulation/lidar/pointCloud.mjs');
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
      && window.presentationScene.renderer.domElement.dataset.egoModelLoaded === 'sensor-suv');
    await page.waitForTimeout(250);
    const initial = await page.evaluate(() => window.snapshot());
    const positions = await page.evaluate(() => Array.from(window.presentationScene.cloud.geometry.getAttribute('position').array.slice(0, window.presentationScene.cloud.geometry.drawRange.count * 3)));
    near(positions, expectedPositions, 1e-5);
    assert.equal(initial.count, 37087);
    assert.equal(initial.preset, 'pointcloud'); assert.equal(initial.cameraAligned, 'false');
    assert.equal(initial.pointSize, 1.6); assert.ok(initial.egoMeshes > 0);
    assert.equal(initial.egoModel, 'sensor-suv'); assert.equal(initial.egoMode, 'model');
    assert.match(initial.egoSource, /Illustrative/); assert.match(initial.egoSource, /not measurements/);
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
      const s=window.presentationScene,meshes=[],wheelGroups=[],tires=[];
      s.egoVisual.updateMatrixWorld(true);
      s.egoVisual.traverse(o=>{if(o.isMesh){meshes.push(o);if(/tire/i.test(o.name))tires.push(o)}if(o.isGroup&&/^wheel-/.test(o.name))wheelGroups.push(o.name)});
      const quadrants=Array.from({length:4},()=>({vertices:0,min:[Infinity,Infinity,Infinity],max:[-Infinity,-Infinity,-Infinity]}));
      for(const tire of tires){const points=tire.geometry.getAttribute('position');for(let i=0;i<points.count;i++){const p=new window.THREE.Vector3().fromBufferAttribute(points,i);tire.localToWorld(p);s.egoVisual.worldToLocal(p);
        const q=quadrants[(p.x<0?0:2)+(p.z<0?0:1)],xyz=p.toArray();q.vertices++;xyz.forEach((v,k)=>{q.min[k]=Math.min(q.min[k],v);q.max[k]=Math.max(q.max[k],v)})}}
      const materials=[...new Set(meshes.flatMap(o=>Array.isArray(o.material)?o.material:[o.material]))];
      return {names:meshes.map(o=>o.name),wheelGroups,wheelQuadrants:quadrants,materials:materials.map(m=>({name:m.name,color:m.color?.toArray(),opacity:m.opacity,depthWrite:m.depthWrite})),
        triangles:meshes.reduce((sum,o)=>sum+(o.geometry.index?o.geometry.index.count:o.geometry.getAttribute('position').count)/3,0)};
    });
    assert.ok(modelDetail.materials.some(m=>m.color&&m.color.every(v=>v>.7)&&m.opacity>=.9), 'White paint must stay white/readable');
    assert.ok(modelDetail.materials.some(m=>m.color&&m.color.every(v=>v<.15)), 'Dark glass/tires/sensors need contrasting materials');
    assert.ok(modelDetail.names.some(n=>/lidar/i.test(n)), 'Roof LiDAR must be real geometry');
    assert.ok(modelDetail.names.some(n=>/roof-platform/i.test(n)), 'Roof platform must be real geometry');
    modelDetail.wheelQuadrants.forEach((q,i)=>{assert.ok(q.vertices>100,`Wheel quadrant ${i} must contain actual tire vertices`);assert.ok(q.max[1]-q.min[1]>.5&&q.max[2]-q.min[2]>.5,`Wheel quadrant ${i} must have tire diameter in height/length`)});
    assert.ok(modelDetail.triangles>2000&&modelDetail.triangles<200000,'Geometry detail remains bounded');
    assert.ok(initial.drawCalls<80,'Illustrative model render call budget remains bounded');
    results.push({check:'white body, dark glass, roof platform/LiDAR and all four wheels have bounded 3D geometry',passed:true,modelDetail});
    const facingPanels=await page.evaluate(async()=>{
      const {createEgoSensorSuv}=await import('/src/modules/simulation/lidar/EgoSensorSuv.js'),THREE=window.THREE;
      const model=createEgoSensorSuv();model.updateMatrixWorld(true);const body=[];
      model.traverse(o=>{if(o.isMesh&&o.name==='body-panels')body.push(o)});
      const probes=[['left',[-3,.65,0],[1,0,0]],['right',[3,.65,0],[-1,0,0]],
        ['hood',[0,3,-1.5],[0,-1,0]],['front',[0,.75,-4],[0,0,1]],['rear',[0,.75,4],[0,0,-1]],['rear-belt',[0,1.16,4],[0,0,-1]]];
      const result=probes.map(([name,origin,direction])=>{const hit=new THREE.Raycaster(new THREE.Vector3(...origin),new THREE.Vector3(...direction)).intersectObjects(body,true)[0];
        return {name,hit:hit?{point:hit.point.toArray(),distance:hit.distance,normal:hit.face.normal.toArray()}:null}});
      const lights=[-1,1].map(side=>{let visible=0;for(const x of [.5,.65,.8])for(const y of [.90,.95,1.0]){const first=new THREE.Raycaster(new THREE.Vector3(side*x,y,-4),new THREE.Vector3(0,0,1)).intersectObjects(model.children,true)[0];if(first?.object.material.emissiveIntensity>.1)visible++}return {name:side<0?'left-headlight':'right-headlight',visibleFrontRays:visible}});result.push(...lights);
      const gs=new Set(),ms=new Set();model.traverse(o=>{if(o.geometry)gs.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[]))ms.add(m)});gs.forEach(g=>g.dispose());ms.forEach(m=>m.dispose());return result;
    });
    for(const probe of facingPanels){if(probe.name.includes('headlight')){assert.ok(probe.visibleFrontRays>0,`${probe.name} must be visible ahead of body, not embedded behind fascia`);continue;}assert.ok(probe.hit,`Facing body panel ${probe.name} must intersect from outside`);
      const p=probe.hit.point;
      if(probe.name==='left')assert.ok(p[0]<-.8&&p[0]>-1.1);
      if(probe.name==='right')assert.ok(p[0]>.8&&p[0]<1.1);
      if(probe.name==='hood')assert.ok(p[1]>1&&p[1]<1.3);
      if(probe.name==='front')assert.ok(p[2]<-2.2&&p[2]>-2.5);
      if(probe.name==='rear')assert.ok(p[2]>2.2&&p[2]<2.5);
      if(probe.name==='rear-belt')assert.ok(p[2]>2&&p[2]<2.5,'Rear glass/tailgate shoulder must be closed');
    }
    results.push({check:'outward-facing body ray probes catch the observed backface-culling defect on both doors, bonnet and front/rear panels',passed:true,facingPanels});
    const replacement=await page.evaluate(async()=>{
      const s=window.presentationScene,{createEgoSensorSuv}=await import('/src/modules/simulation/lidar/EgoSensorSuv.js');
      s.updateEgoReference({id:'replacement-pose-fixture',bounding_box:{location:{x:.3,y:-.1,z:.9},extent:{x:2.2,y:1,z:.8},rotation:{yaw:12,pitch:2,roll:-3}}});
      s.setEgoVisible(false);const before={position:s.egoVisual.position.toArray(),quaternion:s.egoVisual.quaternion.toArray(),scale:s.egoVisual.scale.toArray()};
      const geometries=new Set(),materials=new Set();s.egoVisual.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[]))materials.add(m)});
      let geometryDisposals=0,materialDisposals=0;geometries.forEach(g=>g.addEventListener('dispose',()=>geometryDisposals++));materials.forEach(m=>m.addEventListener('dispose',()=>materialDisposals++));
      s.installCarModel(createEgoSensorSuv(),'sensor-suv');
      const after={position:s.egoVisual.position.toArray(),quaternion:s.egoVisual.quaternion.toArray(),scale:s.egoVisual.scale.toArray()};
      const current=s.egoVisual.children[0];let invalidRejected=false;
      try{s.installCarModel(new window.THREE.Group(),'invalid')}catch{invalidRejected=true}
      const result={before,after,geometries:geometries.size,materials:materials.size,geometryDisposals,materialDisposals,visible:s.ego.visible,
        invalidRejected,preserved:s.egoVisual.children[0]===current,children:s.egoVisual.children.length,count:s.cloud.geometry.drawRange.count};
      s.updateEgoReference({id:'missing-bounds-fixture'});s.setEgoVisible(true);return result;
    });
    assert.deepEqual(replacement.after,replacement.before);assert.equal(replacement.visible,false);
    assert.equal(replacement.geometries,replacement.geometryDisposals);assert.equal(replacement.materials,replacement.materialDisposals);
    assert.equal(replacement.invalidRejected,true);assert.equal(replacement.preserved,true);assert.equal(replacement.children,1);assert.equal(replacement.count,initial.count);
    results.push({check:'replacement retains measured pose/hidden state and frees old resources; invalid replacement preserves current model',passed:true,replacement});
    // Close-up illustration: measured data stays in its original GPU buffer.
    await page.setViewportSize({width:1200,height:900});
    await page.evaluate(()=>{const s=window.presentationScene;s.cloud.visible=false;s.setEgoVisible(true);s.controls.enableDamping=false;
      s.renderer.setClearColor(0x202932,1);document.getElementById('label').textContent='白色研究 SUV · 参照图片制作的中性三维示意 · 非实际车型/传感器数据';
      document.getElementById('caption').textContent='外观检查 · 原始点云保留于原buffer，近景仅隐藏扫描显示';});
    for(const [name,position] of [['front',[-4,2.8,-4.8]],['side',[5.8,1.9,0]],['rear',[4,2.8,4.8]]]){
      await page.evaluate(position=>{const s=window.presentationScene;s.controls.target.set(0,1.1,0);s.camera.position.fromArray(position);s.controls.update();},position);
      await page.waitForTimeout(100);await page.screenshot({path:path.join(output,`renderer-suv-${name}-closeup.png`)});
    }
    const hidden=await page.evaluate(()=>{const s=window.presentationScene;s.setEgoVisible(false);return {visible:s.ego.visible,count:s.cloud.geometry.drawRange.count,uploaded:s.cloud.geometry.getAttribute('position').version};});
    assert.equal(hidden.visible,false);assert.equal(hidden.count,initial.count);assert.equal(hidden.uploaded,initial.uploaded);
    assert.deepEqual(modelRequests,[]);
    results.push({check:'synchronous SUV requires no external model asset; visibility changes keep scan buffer/count/upload version intact',passed:true});
    const disposal=await page.evaluate(()=>{const s=window.presentationScene,geometries=new Set(),materials=new Set();
      s.scene.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of(Array.isArray(o.material)?o.material:o.material?[o.material]:[]))materials.add(m)});
      const counts={geometries:geometries.size,materials:materials.size,geometryDisposals:0,materialDisposals:0};
      geometries.forEach(g=>g.addEventListener('dispose',()=>counts.geometryDisposals++));materials.forEach(m=>m.addEventListener('dispose',()=>counts.materialDisposals++));
      s.dispose();s.dispose();return {...counts,disposed:s.disposed,attached:s.renderer.domElement.isConnected};});
    assert.equal(disposal.geometries,disposal.geometryDisposals);assert.equal(disposal.materials,disposal.materialDisposals);
    assert.equal(disposal.disposed,true);assert.equal(disposal.attached,false);assert.equal(await page.locator('canvas').count(),0);
    results.push({check:'idempotent dispose releases every geometry/material and removes the canvas',passed:true,disposal});
    assert.deepEqual(errors, []); assert.deepEqual(forbidden, []);
    assert.equal(createHash('sha256').update(fs.readFileSync(sourcePath)).digest('hex'), sourceHash);
    const report = { sourceSha256:sourceHash, externalModelRequests:modelRequests, source: 'Static unmodified recorded real HTTP LiDAR response; no live simulation or API calls from this browser',
      frame: recorded.frame, rawCount: recorded.raw_count, recordedCount: recorded.points.length, displayedCount: initial.count,
      results, browserErrors: errors, unexpectedApiRequests: forbidden };
    fs.writeFileSync(path.join(output, 'renderer-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({output,groups:results.length,points:initial.count,meshCount:initial.egoMeshes,drawCalls:initial.drawCalls,errors}));
  } finally { await browser?.close(); server.kill(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
