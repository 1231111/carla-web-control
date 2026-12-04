// Offline real-world truth preview. All API requests are intercepted. No backend
// or CARLA connection, and no generated/measured point cloud is supplied.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const recordingDirectory = path.resolve(__dirname, '../../docs/verification/lidar-alignment-2026-12-02');
const output = process.env.LIDAR_WORLD_OUTPUT || recordingDirectory;
const snapshot = JSON.parse(fs.readFileSync(path.join(recordingDirectory, 'world-snapshot.json'), 'utf8'));
const base = process.env.LIDAR_TEST_URL || 'http://127.0.0.1:5177';
const near = (actual, expected, tolerance = 2e-5) => actual.forEach((value, index) =>
  assert.ok(Math.abs(value - expected[index]) < tolerance, `${value} != ${expected[index]} at ${index}`));
function rotate([x, y, z], rotation = {}) {
  const [roll, pitch, yaw] = ['roll', 'pitch', 'yaw'].map(key => (rotation[key] || 0) * Math.PI / 180);
  const yr = Math.cos(roll) * y + Math.sin(roll) * z, zr = -Math.sin(roll) * y + Math.cos(roll) * z;
  const xp = Math.cos(pitch) * x - Math.sin(pitch) * zr, zp = Math.sin(pitch) * x + Math.cos(pitch) * zr;
  return [Math.cos(yaw) * xp - Math.sin(yaw) * yr, Math.sin(yaw) * xp + Math.cos(yaw) * yr, zp];
}
function worldToEgo(point, ego) {
  const delta = point.map((value, index) => value - ego.location[['x', 'y', 'z'][index]]);
  return [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(axis =>
    rotate(axis, ego.rotation).reduce((sum, value, index) => sum + value * delta[index], 0));
}
const toThree = ([x, y, z]) => [y, z, -x];
async function startFrontend() {
  if (process.env.LIDAR_TEST_URL) return null;
  const child = spawn(process.execPath, [path.resolve(__dirname, '../node_modules/vite/bin/vite.js'),
    '--host', '127.0.0.1', '--port', '5177', '--strictPort'],
  { cwd: path.resolve(__dirname, '..'), stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  let log = '';
  child.stdout.on('data', chunk => { log += chunk; }); child.stderr.on('data', chunk => { log += chunk; });
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline && child.exitCode === null) {
    try { if ((await fetch(base)).ok) return child; } catch {}
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  child.kill(); throw new Error('isolated Vite did not start: ' + log);
}
async function main() {
  fs.mkdirSync(output, { recursive: true });
  assert.equal(snapshot.frame_id, 1374762);
  const frontend = await startFrontend();
  let browser;
  const errors = [], apiRequests = [], results = [];
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error' && /THREE|shader|WebGL|GL_INVALID/i.test(message.text())) errors.push(message.text()); });
    await page.route('**/api/**', route => { apiRequests.push(route.request().url()); return route.abort(); });
    await page.route('**/__lidar_world_qa__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"><style>
      body{margin:0;background:#071630;color:#e5efff;font:14px sans-serif}#label{position:absolute;inset:0 0 auto;min-height:48px;box-sizing:border-box;padding:14px 18px;background:#643e15;color:#ffe1ac;z-index:5}#scene{position:absolute;inset:48px 0 0;background:linear-gradient(#041344,#07152c 60%,#0f1424)}#counts{position:absolute;inset:auto 16px 14px;color:#b3c7df;background:#07162ada;padding:8px 10px;border:1px solid #33465b;border-radius:4px;font-size:12px;z-index:3}
      </style></head><body><div id="label">CARLA真实地图/Actor真值快照 · 帧1374762 · 未采集新点云 · 非实时</div><div id="scene"></div><div id="counts"></div><script type="module">
      const THREE=await import('/node_modules/.vite/deps/three.js');
      const {LidarScene}=await import('/src/modules/simulation/lidar/LidarScene.js');
      const data=${JSON.stringify(snapshot)};
      window.sceneErrors=[];const scene=new LidarScene(document.getElementById('scene'),error=>window.sceneErrors.push(error));window.truthScene=scene;
      scene.setActors(data.actors,data.ego);scene.setRoad(data.road);scene.setCameraGeometry(data.camera_geometry);scene.setEgoVisible(true);
      scene.setCloud({positions:new Float32Array(0),colors:new Float32Array(0),count:0});scene.resetView('follow');
      document.getElementById('counts').textContent='75 路面 · 551 标线 · 6 斑马线 · 12 个真实灯头 · 参与者为 Actor 真值 · 空点云';
      window.truthSnapshot=()=>{scene.scene.updateMatrixWorld(true);return{counts:{...scene.overlay.counts},points:scene.cloud.geometry.drawRange.count,
        camera:{position:scene.camera.position.toArray(),fov:scene.camera.fov,aspect:scene.camera.aspect},
        actors:Object.fromEntries([...scene.overlay.actorObjects].map(([id,group])=>{const position=new THREE.Vector3();group.children[0].getWorldPosition(position);return[id,{center:position.toArray(),measuredCenter:group.userData.measuredCenter}];})),
        lights:scene.overlay.signalObjects.map(object=>{const world=new THREE.Vector3();object.getWorldPosition(world);return{id:object.userData.boxId,actorId:object.userData.actorId,name:object.name,source:object.userData.source,position:world.toArray(),localPosition:object.position.toArray(),color:'#'+object.material.color.getHexString()};}),errors:window.sceneErrors};};
      window.ready=true;
      </script></body></html>` }));
    await page.goto(base + '/__lidar_world_qa__', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.ready && window.truthScene.ego.visible);
    // Wait for the already bundled model so the screenshot represents the final view.
    await page.waitForFunction(() => window.truthScene.renderer.domElement.dataset.egoModelLoaded === 'research-suv', {}, { timeout: 10000 });
    const view = await page.evaluate(() => window.truthSnapshot());
    assert.equal(view.counts.surfaces, 75); assert.equal(view.counts.markings, 551);
    assert.equal(view.counts.crosswalks, 6); assert.equal(view.counts.trafficLights, 12);
    assert.equal(view.points, 0); assert.equal(view.lights.length, 12);
    for (const light of view.lights) {
      const expected = snapshot.road.traffic_lights.find(item => String(item.id) === String(light.id));
      assert.ok(expected); assert.equal(light.name, 'traffic-light-measured-head'); assert.equal(light.source, 'carla_light_box');
      near(light.localPosition, [expected.right, expected.up, -expected.fwd]);
      assert.equal(light.color, ({ red: '#ff514c', yellow: '#ffd54f', green: '#47ef9c' })[expected.color]);
    }
    const actorChecks = [];
    for (const [id, rendered] of Object.entries(view.actors)) {
      const actor = snapshot.actors.find(item => String(item.id) === id), box = actor.bounding_box;
      assert.ok(actor && box); assert.equal(rendered.measuredCenter, true);
      const rotated = rotate([box.location.x, box.location.y, box.location.z], actor.rotation);
      const world = rotated.map((value, index) => value + actor.location[['x', 'y', 'z'][index]]);
      const expected = toThree(worldToEgo(world, snapshot.ego));
      near(rendered.center, expected); actorChecks.push({ id: actor.id, type: actor.type, center: rendered.center });
    }
    assert.ok(actorChecks.some(actor => actor.type.startsWith('walker.')));
    assert.ok(actorChecks.some(actor => actor.type.startsWith('vehicle.')));
    assert.equal(view.actors['1129'], undefined); assert.equal(view.actors['1130'], undefined); assert.equal(view.actors['1141'], undefined);
    results.push({ check: 'all real surfaces, markings, crosswalks and measured light heads rendered with snapshot state colors; cloud empty', passed: true, counts: view.counts });
    results.push({ check: 'visible Actor boxes use real world bbox centers and traffic-light actor origins do not duplicate actual heads', passed: true, actors: actorChecks });
    await page.screenshot({ path: path.join(output, 'world-truth-follow.png') });
    await page.evaluate(() => window.truthScene.resetView('top'));
    await page.screenshot({ path: path.join(output, 'world-truth-top.png') });
    assert.deepEqual(view.errors, []); assert.deepEqual(errors, []); assert.deepEqual(apiRequests, []);
    const report = { date: '2026-12-02', source: snapshot.source, frame: snapshot.frame_id,
      mode: 'offline real CARLA truth snapshot; zero point returns; no backend or engine connection', results,
      camera: view.camera, lights: view.lights, browserErrors: errors, rendererErrors: view.errors, apiRequests };
    fs.writeFileSync(path.join(output, 'world-browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report, null, 2));
    await page.evaluate(() => window.truthScene.dispose());
  } finally { await browser?.close(); if (frontend) frontend.kill(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
