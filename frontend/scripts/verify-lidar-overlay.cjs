// Isolated visual fixtures only. Never contacts or controls the CARLA backend.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const output = path.resolve(__dirname, '../../docs/verification/lidar-3d-2026-12-02');
fs.mkdirSync(output, { recursive: true });
const pose = (x = 0, y = 0, yaw = 0) => ({ id: 1, type: 'vehicle.tesla.model3', location: { x, y, z: 0 }, rotation: { yaw, pitch: 0, roll: 0 }, speed_mps: 0 });
const actor = (id, type, x, y, size) => ({ id, type, location: { x, y, z: 0 }, rotation: { yaw: 0 }, size });
const actors = [actor(2, 'walker.pedestrian.001', 17, -3.2, { width: 0.6, height: 1.75, length: 0.6 }),
  actor(3, 'walker.pedestrian.002', 22, 4, { width: 0.6, height: 1.8, length: 0.6 }),
  actor(4, 'vehicle.audi.a2', 29, 2.7, { width: 1.9, height: 1.6, length: 4.5 })];
const road = { ok: true, map: 'FixtureTown', ego: pose(),
  surfaces: [{ kind: 'asphalt', left: [[-15, -6], [65, -6]], right: [[-15, 6], [65, 6]] },
    { kind: 'walk', left: [[-15, -9], [65, -9]], right: [[-15, -6], [65, -6]] },
    { kind: 'walk', left: [[-15, 6], [65, 6]], right: [[-15, 9], [65, 9]] }],
  markings: [{ type: 'solid solid', color: 'yellow', width: 0.15, points: [[-15, 0], [65, 0]] },
    ...[-6, 6].map(right => ({ type: 'solid', color: 'white', width: 0.18, points: [[-15, right], [65, right]] })),
    ...[-3, 3].map(right => ({ type: 'broken', color: 'white', width: 0.13, points: [[-15, right], [65, right]] }))],
  crosswalks: [{ polygon: [[18, -6], [18, 6], [21, 6], [21, -6]] }],
  traffic_lights: [{ fwd: 26, right: -7, color: 'red' }, { fwd: 26, right: 7, color: 'green' }] };
// Deterministic fixture returns make separate facades and the scanned ground visible.
// They are confined to this regression script and labelled on every saved screenshot.
const points = [], intensities = [];
const add = (forward, right, height) => { points.push([forward, right, height - 2.4]); intensities.push((Math.sin(forward + height) + 1) / 2); };
for (let forward = 12; forward < 58; forward += 0.45) for (let height = 0; height <= 11; height += 0.35) {
  add(forward, -13, height); add(forward, 13, height);
}
for (let forward = 5; forward < 65; forward += 0.8) for (let right = -10; right <= 10; right += 0.7) add(forward, right, 0);

async function verify(base) {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const errors = [], results = []; let roadState = 'failure', frame = 0, requests = 0, currentEgo = pose();
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', message => { if (message.type() === 'error' && /THREE|shader|WebGL|Maximum update depth/i.test(message.text())) errors.push(message.text()); });
  await page.route('**/api/lidar/road', route => {
    requests += 1;
    return roadState === 'failure' ? route.fulfill({ status: 503, contentType: 'application/json', body: '{}' })
      : roadState === 'missing' ? route.fulfill({ json: { ok: false, error: '隔离测试：新地图无自车', surfaces: [] } }) : route.fulfill({ json: road });
  });
  await page.route('**/api/lidar', route => route.fulfill({ json: { ok: true, frame: ++frame, updated_at: Date.now() / 1000,
    ego: currentEgo, points, intensities, metadata: { sensor_mount: { z: 2.4 }, measurement_pose: { ...currentEgo, location: { ...currentEgo.location, z: 2.4 } }, measurement_timestamp: frame / 10 } } }));
  await page.route('**/__lidar_overlay_qa__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:0;background:#0b1120}.rviz{position:absolute;inset:38px 0 0}#fixture-label{position:absolute;inset:0 0 auto;height:38px;display:flex;align-items:center;justify-content:center;background:#653b15;color:#ffdf9a;font:14px sans-serif;z-index:100}
    </style></head><body><div id="fixture-label">隔离视觉回归 · 全部为测试数据 · 非实时 CARLA 场景</div><div id="root"></div><script type="module">
    import RefreshRuntime from '/@react-refresh'; RefreshRuntime.injectIntoGlobalHook(window); window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;
    const React=(await import('/node_modules/.vite/deps/react.js')).default;
    const {createRoot}=(await import('/node_modules/.vite/deps/react-dom_client.js')).default;
    Object.defineProperty(window,'__overlaySnapshot',{get(){const data=document.querySelector('canvas')?.dataset||{};return {counts:JSON.parse(data.overlayCounts||'{}'),position:JSON.parse(data.roadPosition||'[]'),rotationY:Number(data.roadRotation||0),visible:data.overlayVisible==='true',roadVisible:data.roadVisible==='true'};}});
    const {default:LidarViewport}=await import('/src/modules/simulation/lidar/LidarViewport.jsx');
    const root=createRoot(document.getElementById('root'));window.fixtureProps={connected:true,currentMap:'FixtureTown',ego:${JSON.stringify(pose())},actors:${JSON.stringify(actors)}};
    window.renderFixture=patch=>{window.fixtureProps={...window.fixtureProps,...patch};root.render(React.createElement(LidarViewport,window.fixtureProps));};window.renderFixture({});
    </script></body></html>` }));
  try {
    await page.goto(`${base}/__lidar_overlay_qa__`, { waitUntil: 'domcontentloaded' });
    const settings = page.getByRole('button', { name: /^显示设置/ });
    const options = page.locator('#lidar-render-options');
    const truth = page.locator('.lidar-truth-status');
    const assertCollapsed = async () => {
      assert.equal(await settings.getAttribute('aria-expanded'), 'false');
      assert.equal(await options.count(), 0);
      assert.equal(await page.locator('canvas').evaluate(canvas => {
        const r = canvas.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === canvas;
      }), true, 'folded controls must leave the viewport center accessible');
    };
    await page.getByText(/地图更新失败/).waitFor();
    await page.waitForFunction(() => Number(document.querySelector('canvas')?.dataset.pointCount) > 0);
    await assertCollapsed();
    assert.match(await truth.innerText(), /真值辅助 · 非感知结果/);
    results.push({ check: 'road HTTP failure preserves point cloud and exposes error', passed: true });
    roadState = 'ready';
    await page.waitForFunction(() => JSON.parse(document.querySelector('canvas')?.dataset.overlayCounts || '{}').crosswalks === 1);
    await settings.click();
    assert.equal(await settings.getAttribute('aria-expanded'), 'true');
    await options.getByText(/真值叠加 · 非感知结果 · 3 路面 \/ 1 斑马线 · 3 参与者/).waitFor();
    assert.deepEqual(await page.evaluate(() => window.__overlaySnapshot.counts), {
      surfaces: road.surfaces.length, markings: road.markings.length, crosswalks: 1,
      directionArrows: 0, trafficLights: road.traffic_lights.length, actors: actors.length,
    });
    await page.screenshot({ path: path.join(output, 'overlay-regression.png') });
    results.push({ check: 'fixture road, lane marks, zebra crossing, two pedestrians, vehicle and facade point returns', passed: true,
      counts: await page.evaluate(() => window.__overlaySnapshot.counts), displayedPoints: Number(await page.locator('canvas').getAttribute('data-point-count')) });
    const toggle = page.getByLabel('地图与参与者叠加');
    await toggle.uncheck(); assert.equal(await page.evaluate(() => window.__overlaySnapshot.visible), false);
    assert.equal(await truth.innerText(), '仅实测点云');
    await toggle.check(); assert.equal(await page.evaluate(() => window.__overlaySnapshot.visible), true);
    await settings.click();
    await assertCollapsed();
    assert.equal(await truth.innerText(), '真值辅助 · 非感知结果');
    results.push({ check: 'map and Actor visibility toggle', passed: true });
    currentEgo = pose(3, 2, 30);
    await page.evaluate(value => window.renderFixture({ ego: value }), currentEgo);
    await page.waitForFunction(() => Math.abs(window.__overlaySnapshot.rotationY - Math.PI / 6) < 0.00001);
    const moved = await page.evaluate(() => window.__overlaySnapshot);
    assert.ok(moved.roadVisible); assert.equal(moved.counts.actors, 3);
    results.push({ check: 'ego translation and yaw keep cached road transformed and visible', passed: true, movedPosition: moved.position });
    assert.ok(requests < 8, `road effect restarted unexpectedly: ${requests} requests`);
    results.push({ check: 'ordinary ego position update does not restart the road polling effect', passed: true, roadRequests: requests });
    await page.evaluate(() => window.renderFixture({ actors: [] }));
    await page.waitForFunction(() => window.__overlaySnapshot.counts.actors === 0 && window.__overlaySnapshot.counts.crosswalks === 1);
    roadState = 'missing';
    await page.evaluate(() => window.renderFixture({ currentMap: 'OtherFixtureTown', ego: null, actors: [] }));
    await page.waitForFunction(() => window.__overlaySnapshot.counts.surfaces === 0 && window.__overlaySnapshot.counts.actors === 0);
    results.push({ check: 'map switch clears old map and Actor markers', passed: true });
    roadState = 'ready'; currentEgo = pose();
    await page.evaluate(value => window.renderFixture(value), { currentMap: 'FixtureTown', ego: pose(), actors });
    await page.waitForFunction(() => window.__overlaySnapshot.counts.crosswalks === 1 && window.__overlaySnapshot.counts.actors === 3);
    await assertCollapsed();
    assert.equal(await truth.innerText(), '真值辅助 · 非感知结果');
    results.push({ check: 'map with ego can recover after the empty map', passed: true });
    assert.deepEqual(errors, []);
    const report = { date: '2026-12-02', source: 'isolated deterministic visual test fixtures; not live CARLA evidence', results, browserErrors: errors };
    fs.writeFileSync(path.join(output, 'overlay-browser-results.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } catch (error) {
    console.error(JSON.stringify({ errors, body: await page.locator('body').innerText() })); throw error;
  } finally { await browser.close(); }
}
async function main() {
  if (process.env.LIDAR_TEST_URL) return verify(process.env.LIDAR_TEST_URL);
  const { createServer } = await import('vite');
  const react = (await import('@vitejs/plugin-react')).default;
  const vite = await createServer({ root: path.resolve(__dirname, '..'), configFile: false, plugins: [react()],
    server: { host: '127.0.0.1', port: 5174, strictPort: true } });
  try {
    await vite.listen();
    await verify('http://127.0.0.1:5174');
  } finally { await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
