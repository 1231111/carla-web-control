// Offline browser regression: real read-only transform metadata + synthetic
// mathematical probes. All /api requests are intercepted; no CARLA/backend I/O.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const fixture = require('./fixtures/carla-alignment-transforms.json');
const output = path.resolve(__dirname, '../../docs/verification/lidar-alignment-2026-12-02');
const base = process.env.LIDAR_TEST_URL || 'http://127.0.0.1:5177';
const targetActors = fixture.actors.filter(actor => /^(vehicle|walker)\./.test(actor.type));
const sensor = fixture.sensors.find(actor => actor.type === 'sensor.lidar.ray_cast');
assert.ok(sensor && fixture.camera_geometry && targetActors.length >= 2);
const multiply = (matrix, point) => matrix.slice(0, 3).map(row =>
  row[0] * point[0] + row[1] * point[1] + row[2] * point[2] + row[3]);
const rotate = ([x, y, z], rotation = {}) => {
  const [roll, pitch, yaw] = ['roll', 'pitch', 'yaw'].map(key => (rotation[key] || 0) * Math.PI / 180);
  const yr = Math.cos(roll) * y + Math.sin(roll) * z, zr = -Math.sin(roll) * y + Math.cos(roll) * z;
  const xp = Math.cos(pitch) * x - Math.sin(pitch) * zr, zp = Math.sin(pitch) * x + Math.cos(pitch) * zr;
  return [Math.cos(yaw) * xp - Math.sin(yaw) * yr, Math.sin(yaw) * xp + Math.cos(yaw) * yr, zp];
};
const inverse = (point, pose) => {
  const relative = point.map((value, index) => value - pose.location[['x', 'y', 'z'][index]]);
  return [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(axis => rotate(axis, pose.rotation)
    .reduce((sum, value, index) => sum + value * relative[index], 0));
};
const toThree = ([x, y, z]) => [y, z, -x];
const near = (actual, expected, tolerance = 1e-4) => {
  assert.equal(actual.length, expected.length);
  actual.forEach((value, index) => assert.ok(Math.abs(value - expected[index]) < tolerance,
    `component ${index}: ${value} != ${expected[index]}`));
};

// Probe each measured box center and a dense set of mathematical box-surface
// locations. These vectors are never described as sensor measurements.
const points = [], centerIndices = {}, worldCenters = {};
for (const actor of targetActors) {
  const box = actor.bounding_box;
  const center = [box.location.x, box.location.y, box.location.z];
  const worldCenter = multiply(actor.matrix, center);
  centerIndices[actor.id] = points.length;
  worldCenters[actor.id] = worldCenter;
  points.push(multiply(sensor.inverse_matrix, worldCenter));
  for (const axis of [0, 1, 2]) for (const sign of [-1, 1]) {
    for (let a = -1; a <= 1.001; a += .25) for (let b = -1; b <= 1.001; b += .25) {
      const unit = axis === 0 ? [sign, a, b] : axis === 1 ? [a, sign, b] : [a, b, sign];
      const extent = [box.extent.x, box.extent.y, box.extent.z];
      const local = rotate(unit.map((value, index) => value * extent[index]), box.rotation)
        .map((value, index) => value + center[index]);
      points.push(multiply(sensor.inverse_matrix, multiply(actor.matrix, local)));
    }
  }
}
const originalEgo = { ...fixture.ego, speed_mps: 0 };
const scan = { ok: true, frame: fixture.frame, updated_at: 1, ego: originalEgo, points,
  intensities: points.map(() => .8), metadata: { measurement_pose: sensor,
    measurement_timestamp: fixture.simulation_time, sensor_mount: { ...sensor.mount.location, ...sensor.mount.rotation } } };
// Road strips are labelled synthetic as well. Their anchor is the recorded ego.
const road = { ok: true, map: fixture.map, ego: originalEgo,
  surfaces: [{ kind: 'asphalt', left: [[-10, -6], [90, -6]], right: [[-10, 6], [90, 6]] }],
  markings: [{ type: 'broken', color: 'white', points: [[-10, 0], [90, 0]] }], crosswalks: [] };

async function startFrontend() {
  if (process.env.LIDAR_TEST_URL) return null;
  const child = spawn(process.execPath, [path.resolve(__dirname, '../node_modules/vite/bin/vite.js'),
    '--host', '127.0.0.1', '--port', '5177', '--strictPort'],
  { cwd: path.resolve(__dirname, '..'), stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  let log = '';
  child.stdout.on('data', chunk => { log += chunk; });
  child.stderr.on('data', chunk => { log += chunk; });
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline && child.exitCode === null) {
    try { if ((await fetch(base)).ok) return child; } catch {}
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  child.kill();
  throw new Error(`isolated Vite server did not start: ${log}`);
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const frontend = await startFrontend();
  let browser;
  const results = [], errors = [], forbidden = [];
  try {
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {
      if (message.type() === 'error' && /THREE|shader|WebGL|Maximum update/i.test(message.text())) errors.push(message.text());
    });
    await page.route('**/api/**', route => {
      const pathname = new URL(route.request().url()).pathname;
      if (pathname === '/api/lidar') return route.fulfill({ json: scan });
      if (pathname === '/api/lidar/road') return route.fulfill({ json: road });
      forbidden.push(pathname); return route.abort();
    });
    await page.route('**/__lidar_alignment_qa__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"><style>
      body{margin:0;background:#0b1120}.rviz{position:absolute;inset:50px 0 0}#fixture-label{position:absolute;inset:0 0 auto;min-height:50px;box-sizing:border-box;padding:8px 18px;background:#5e3714;color:#ffe0a8;font:14px sans-serif;z-index:100;line-height:18px}
      </style></head><body><div id="fixture-label">离线对齐验证 · 真实 CARLA 变换快照（帧 ${fixture.frame}）<br>点云为数学探针，路面为测试几何 · 非真实点云 / 非实时仿真</div><div id="root"></div><script type="module">
      import RefreshRuntime from '/@react-refresh'; RefreshRuntime.injectIntoGlobalHook(window); window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;
      const React=(await import('/node_modules/.vite/deps/react.js')).default;
      const {createRoot}=(await import('/node_modules/.vite/deps/react-dom_client.js')).default;
      const THREE=await import('/node_modules/.vite/deps/three.js');
      const {LidarScene}=await import('/src/modules/simulation/lidar/LidarScene.js');
      const originalSetCloud=LidarScene.prototype.setCloud;
      LidarScene.prototype.setCloud=function(data){window.alignmentScene=this;window.cloudSubmissions=(window.cloudSubmissions||0)+1;return originalSetCloud.call(this,data);};
      const {default:LidarViewport}=await import('/src/modules/simulation/lidar/LidarViewport.jsx');
      const root=createRoot(document.getElementById('root'));window.fixtureProps=${JSON.stringify({ connected: true, currentMap: fixture.map, ego: originalEgo, actors: targetActors, cameraGeometry: fixture.camera_geometry })};
      window.renderFixture=patch=>{window.fixtureProps={...window.fixtureProps,...patch};root.render(React.createElement(LidarViewport,window.fixtureProps));};
      window.alignmentSnapshot=()=>{const s=window.alignmentScene;s.scene.updateMatrixWorld(true);s.camera.updateMatrixWorld(true);const cameraDirection=new THREE.Vector3();s.camera.getWorldDirection(cameraDirection);return {
        count:s.cloud.geometry.drawRange.count,positions:Array.from(s.cloud.geometry.getAttribute('position').array.slice(0,s.cloud.geometry.drawRange.count*3)),
        actors:Object.fromEntries([...s.overlay.actorObjects].map(([id,group])=>{const edges=group.children[0],center=new THREE.Vector3();edges.getWorldPosition(center);return[id,{center:center.toArray(),measuredCenter:group.userData.measuredCenter}];})),
        camera:{position:s.camera.position.toArray(),direction:cameraDirection.toArray(),up:s.camera.up.toArray(),fov:s.camera.fov,aspect:s.camera.aspect},
        cloudSubmissions:window.cloudSubmissions,frame:s.renderer.domElement.dataset.scanFrame,roadPosition:s.overlay.road.position.toArray()};};
      window.renderFixture({});
      </script></body></html>` }));
    await page.goto(base + '/__lidar_alignment_qa__', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(count => window.alignmentScene?.cloud.geometry.drawRange.count === count
      && window.alignmentScene.overlay.actorObjects.size >= 2, points.length);
    await page.getByRole('button', { name: '相机视角', exact: true }).click();
    const initial = await page.evaluate(() => window.alignmentSnapshot());
    const assertAligned = (snapshot, ego) => {
      assert.equal(snapshot.count, points.length);
      for (const actor of targetActors) {
        const expected = toThree(inverse(worldCenters[actor.id], ego));
        const index = centerIndices[actor.id] * 3;
        near(snapshot.positions.slice(index, index + 3), expected);
        near(snapshot.actors[actor.id].center, expected);
        near(snapshot.positions.slice(index, index + 3), snapshot.actors[actor.id].center);
      }
    };
    assertAligned(initial, originalEgo);
    results.push({ check: 'recorded sensor transforms and real actor bbox centers coincide', passed: true, points: points.length, actors: targetActors.map(actor => actor.id) });
    const camera = fixture.camera_geometry, mount = camera.mount;
    near(initial.camera.position, toThree([mount.location.x, mount.location.y, mount.location.z]));
    near(initial.camera.direction, toThree(rotate([1, 0, 0], mount.rotation)));
    const verticalFov = 2 * Math.atan(Math.tan(camera.fov * Math.PI / 360) / (camera.width / camera.height)) * 180 / Math.PI;
    near([initial.camera.fov], [verticalFov]);
    results.push({ check: 'follow preset uses recorded camera mount, forward direction and actual horizontal-FOV conversion', passed: true, camera: initial.camera });
    await page.screenshot({ path: path.join(output, 'alignment-recorded-pose.png') });

    const moved = structuredClone(originalEgo);
    moved.location.x += 1.5; moved.location.y += 1.0; moved.location.z += .25;
    moved.rotation.yaw += 12; moved.rotation.pitch = 3; moved.rotation.roll = -2;
    await page.evaluate(ego => window.renderFixture({ ego }), moved);
    await page.waitForFunction(count => window.cloudSubmissions > count, initial.cloudSubmissions);
    const current = await page.evaluate(() => window.alignmentSnapshot());
    assertAligned(current, moved);
    assert.equal(current.frame, initial.frame, 'the fixture scan must remain the same captured frame');
    assert.notDeepEqual(current.positions.slice(0, 3), initial.positions.slice(0, 3));
    results.push({ check: 'current ego pose update alone reprojects the unchanged captured frame and Actor centers together', passed: true,
      fixedScanFrame: fixture.frame, movedPose: moved, firstProbe: current.positions.slice(0, 3) });
    await page.screenshot({ path: path.join(output, 'alignment-moved-target.png') });

    await page.getByRole('button', { name: '俯视', exact: true }).click();
    await page.getByRole('button', { name: '相机视角', exact: true }).click();
    const reset = await page.evaluate(() => window.alignmentSnapshot());
    near(reset.camera.position, initial.camera.position); near(reset.camera.direction, initial.camera.direction);
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.waitForFunction(() => window.alignmentScene.renderer.domElement.width > 0);
    const resized = await page.evaluate(() => window.alignmentSnapshot());
    near([resized.camera.fov], [verticalFov]);
    assertAligned(resized, moved);
    results.push({ check: 'follow reset and resize preserve recorded camera geometry and spatial alignment', passed: true });
    assert.deepEqual(forbidden, []); assert.deepEqual(errors, []);
    const report = { date: '2026-12-02', source: 'Offline browser fixture: read-only CARLA transform/bbox snapshot; mathematical probe points and synthetic road, no measured returns or live engine I/O',
      fixtureFrame: fixture.frame, results, browserErrors: errors, unexpectedApiRequests: forbidden };
    fs.writeFileSync(path.join(output, 'alignment-browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await browser?.close();
    if (frontend) frontend.kill();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
