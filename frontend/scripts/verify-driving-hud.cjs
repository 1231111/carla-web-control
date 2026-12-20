// Isolated app regression: no network request reaches backend/CARLA.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/steering-hud-2026-12-03');
const base = 'http://127.0.0.1:5193';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const image = fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/input.jpg'));
  const inference = JSON.parse(fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/inference.json')));
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()],
    cacheDir: path.join(os.tmpdir(), 'aw-hil-driving-hud-vite-cache'),
    server: { host: '127.0.0.1', port: 5193, strictPort: true, hmr: false } });
  let browser, timer;
  const sockets = [], checks = [], layouts = [], errors = [], requests = [];
  const state = { speed: 12.34, yaw: 90.39, acceleration: -1.234, motion: null, steer: 0, controlAvailable: true, egoId: 26, generation: 1,
    active: true, frame: 600, sendWorld: true, sendImu: true, animateValues: false };
  function world() { return { connected: true, current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt'],
    status_freshness: { state: 'live', age_ms: 10 }, phase: '隔离UI夹具', camera_online: false, has_frame: false,
    ego: { id: state.egoId, speed_kmh: state.speed, location: { x: 99, y: -6, z: 0 }, rotation: { yaw: state.yaw, pitch: 0, roll: 0 },
      ...(state.motion && { acceleration_source: 'carla_actor_snapshot',
        longitudinal_acceleration_mps2: state.motion.x * Math.cos(state.yaw * Math.PI / 180)
          + state.motion.y * Math.sin(state.yaw * Math.PI / 180) }),
      control: state.controlAvailable ? { steer: state.steer } : null, control_source: state.controlAvailable ? 'carla_vehicle_control' : null },
    actors: [], runtime: { running: true, rpc_port_open: true }, camera_geometry: { camera_id: 32 },
    platform: { events: [], entity_model_assets: [] }, stream: { preset: '2k' }, operation_queue: { history: [], waiting: [] } }; }
  function send() {
    if (state.animateValues) state.speed += .17;
    const frame = ++state.frame, now = Date.now() / 1000;
    const snapshot = { received_at: now, sensors: { camera: { sensor_id: 32, parent_id: state.egoId }, imu: {
      status: 'live', source: 'carla', sensor_id: 31, parent_id: state.egoId, received_at: now, frame, measurement_time: 30,
      age_ms: state.sendImu ? 10 : (now - state.freezeImuAt) * 1000,
      config: { configured_hz: 20 }, values: { accelerometer_mps2: { x: state.acceleration, y: 0, z: 9.81 } }
    } } };
    const detection = { status: 'live', source: 'onnx', model: inference.model, received_at: now,
      age_ms: 10, image_frame: frame, measurement_time: 30, camera_id: 32, parent_id: state.egoId, generation: state.generation,
      image_width: 2560, image_height: 1440, preview_width: 2560, preview_height: 1440,
      configured_hz: 5, inference_ms: 77, measured_hz: 4.2, detections: inference.detections,
      preview_available: true, preview_frame: frame };
    for (const socket of sockets) {
      if (state.sendWorld) socket.send(JSON.stringify({ type: 'state', status: world() }));
      socket.send(JSON.stringify({ type: 'sensor_telemetry', sensor_telemetry: snapshot, camera_detection: detection,
        sensor_session: { active: state.active, world_id: 'fixture', ego_id: state.egoId, camera_id: 32 } }));
    }
  }
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true, args: ['--disable-gpu'] });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    page.on('pageerror', error => errors.push(error.message));
    await page.routeWebSocket('**/ws', socket => { sockets.push(socket); socket.onMessage(() => {}); });
    await page.route('**/*', route => {
      const req = route.request(), url = new URL(req.url());
      if (url.pathname.startsWith('/api/')) {
        requests.push({ method: req.method(), path: url.pathname });
        if (url.pathname === '/api/status') return route.fulfill({ json: world() });
        if (url.pathname === '/api/camera/detection/frame.jpg') return route.fulfill({ contentType: 'image/jpeg', body: image });
        if (url.pathname.startsWith('/api/lidar')) return route.fulfill({ json: { ok: false, points: [], surfaces: [], error: '隔离夹具' } });
        return route.fulfill({ status: 404, body: 'isolated fixture' });
      }
      return url.origin === base ? route.continue() : route.abort();
    });
    await page.goto(base, { waitUntil: 'domcontentloaded' });
    await page.locator('.driving-hud').waitFor();
    await page.evaluate(() => {
      const banner = document.createElement('div'); banner.textContent = '隔离界面回归：HUD/时间戳为测试夹具；图像与模型检测为已保存单帧，非实时 CARLA';
      Object.assign(banner.style, { position: 'fixed', top: '144px', left: '12px', zIndex: 9999, padding: '7px 10px', background: '#633e17', color: '#ffe3a7', font: '12px Microsoft YaHei' });
      document.body.appendChild(banner);
    });
    send(); timer = setInterval(send, 100);
    await page.locator('.driving-detection-view[data-ready="true"]').waitFor();
    await page.locator('[data-driving-metric="speed"] dd').filter({ hasText: '12.3' }).waitFor();
    assert.equal(await page.locator('.camera-feed').count(), 0);
    assert.equal(await page.locator('.driving-detection-box').count(), inference.detections.length);
    assert.equal(await page.locator('.sensor-card-footer,.sensor-event-timeline,.bottombar,.quick-dock,.hud-top-left,.hud-vehicle-card,.camera-detection-preview').count(), 0);
    assert.equal(await page.locator('.sensor-telemetry-panel [data-sensor]').count(), 6);
    const acceleration = page.locator('[data-driving-metric="acceleration"] dd');
    assert.equal(await acceleration.textContent(), '--m/s²', 'IMU x alone cannot supply body acceleration');
    state.yaw = 90; state.motion = { x: -4, y: 2.3456 }; send();
    await acceleration.filter({ hasText: /^2\.35m\/s²$/ }).waitFor();
    state.yaw = 270; send();
    await acceleration.filter({ hasText: /^-2\.35m\/s²$/ }).waitFor();
    state.yaw = 90.39; state.motion = { x: 0, y: -1.234 }; state.acceleration = 7.8; send();
    await acceleration.filter({ hasText: /^-1\.23m\/s²$/ }).waitFor();
    assert.equal(await page.locator('[data-driving-metric="speed"] dd').textContent(), '12.3km/h');
    assert.match(await page.locator('[data-driving-metric="heading"]').innerText(), /90\.4/);
    checks.push({ check: 'HUD uses same-ego signed ActorSnapshot longitudinal projection at opposite headings, never isolated IMU x; speed, yaw, units and six cards verified', passed: true });
    const wheel = page.locator('.steering-wheel-rotation');
    const observeRotation = value => page.evaluate(async value => {
      const element = document.querySelector('.steering-wheel-rotation');
      const samples = [], started = performance.now(); let targetAt = null;
      while (performance.now() - started < 1800) {
        const time = performance.now();
        if (Number(element.dataset.steeringInput) === value) {
          if (targetAt === null) targetAt = time;
          const matrix = new DOMMatrix(getComputedStyle(element).transform);
          samples.push({ elapsed: time - targetAt, angle: Math.atan2(matrix.b, matrix.a) * 180 / Math.PI });
          if (time - targetAt > 300) break;
        }
        await new Promise(requestAnimationFrame);
      }
      return samples;
    }, value);
    const rightMotion = observeRotation(.5); state.steer = .5; send();
    const rightSamples = await rightMotion;
    assert.ok(rightSamples.some(row => row.angle > .5 && row.angle < 67));
    assert.ok(Math.abs(rightSamples.at(-1).angle - 67.5) < .1);
    const stableBefore = await wheel.evaluate(element => getComputedStyle(element).transform);
    await wait(400);
    assert.equal(await wheel.evaluate(element => getComputedStyle(element).transform), stableBefore);
    const leftMotion = observeRotation(-.5); state.steer = -.5; send();
    const leftSamples = await leftMotion;
    assert.ok(Math.abs(leftSamples.at(-1).angle + 67.5) < .1);
    assert.equal(await page.locator('.steering-instrument').getAttribute('data-steering-source'), 'carla_vehicle_control');
    checks.push({ check: 'CARLA right input rotates clockwise smoothly, left rotates counterclockwise; fixed input has no free-running animation', passed: true });
    for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport); await wait(180);
      const layout = await page.evaluate(() => {
        const rect = selector => { const r = document.querySelector(selector).getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom }; };
        return { viewport: { width: innerWidth, height: innerHeight }, document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
          stage: rect('.dual-stage'), left: rect('.left-screen'), right: rect('.right-screen'), hud: rect('.driving-hud'),
          metrics: rect('.hud-vehicle-metrics'), wheel: rect('.hud-gauge'), panel: rect('.sensor-telemetry-panel'), detection: rect('.driving-detection-view') };
      });
      assert.equal(layout.document.width, viewport.width); assert.equal(layout.document.height, viewport.height);
      assert.equal(layout.stage.bottom, layout.panel.y); assert.equal(layout.stage.height, viewport.height - 48 - layout.panel.height);
      assert.ok(layout.hud.x >= layout.left.x && layout.hud.right <= layout.left.right && layout.hud.bottom <= layout.left.bottom);
      assert.equal(layout.detection.width, layout.left.width); assert.equal(layout.detection.height, layout.left.height);
      assert.ok(layout.metrics.x - layout.left.x <= 16 && layout.metrics.y - layout.left.y <= 16);
      assert.ok(layout.wheel.right <= layout.left.right && layout.wheel.bottom <= layout.left.bottom);
      layouts.push(layout);
      await page.screenshot({ path: path.join(output, `driving-hud-${viewport.width}x${viewport.height}-fixture.png`) });
    }
    checks.push({ check: '1920/1366 metrics sit at upper left, realistic wheel stays inside lower right; six cards fit without page overflow', passed: true });
    await page.locator('.menu-toggle').click();
    assert.equal(await page.locator('.control-panel.open').count(), 1);
    await page.locator('.menu-toggle').click();
    checks.push({ check: 'existing function entrance and side workspace panel remain operational', passed: true });
    state.animateValues = true;
    const samples = await page.evaluate(async () => {
      const node = document.querySelector('[data-driving-metric="speed"] dd');
      const samples = []; let previous = node.textContent;
      for (let i = 0; i < 34; i++) { await new Promise(resolve => setTimeout(resolve, 50)); if (node.textContent !== previous) { samples.push(performance.now()); previous = node.textContent; } }
      return samples;
    });
    state.animateValues = false;
    assert.ok(samples.length >= 2 && samples.length <= 4, `expected 500ms display samples, got ${samples.length}`);
    for (let i = 1; i < samples.length; i++) assert.ok(samples[i] - samples[i - 1] >= 350 && samples[i] - samples[i - 1] < 700);
    checks.push({ check: '100ms fixture input produces readable numerical HUD changes about every 500ms', passed: true });
    await wait(600);
    const visibleValues = {};
    for (const key of ['speed', 'heading', 'acceleration']) visibleValues[key] = await page.locator(`[data-driving-metric="${key}"] dd`).innerText();
    state.sendWorld = false; state.sendImu = false; state.freezeImuAt = Date.now() / 1000;
    await wait(3300);
    for (const key of ['speed', 'heading', 'acceleration']) assert.equal(await page.locator(`[data-driving-metric="${key}"] dd`).innerText(), visibleValues[key]);
    assert.match(await page.locator('.driving-retained-status').innerText(), /数据延迟.*保留末次值/);
    assert.equal(await page.locator('.steering-instrument').getAttribute('data-steering-retained'), 'true');
    checks.push({ check: 'world and IMU expire independently, preserving true last numbers and steering with an explicit delay warning', passed: true });
    state.sendWorld = true; state.sendImu = true; send(); await wait(600);
    state.active = false; send(); await wait(160);
    for (const key of ['speed', 'heading', 'acceleration']) assert.equal(await page.locator(`[data-driving-metric="${key}"] dd`).innerText(), visibleValues[key]);
    assert.match(await page.locator('.driving-retained-status').innerText(), /连接中断.*保留末次值/);
    checks.push({ check: 'same-source inactive session retains genuine HUD values with an offline warning instead of flickering blanks', passed: true });
    state.active = true; state.egoId = 99; state.generation++; state.controlAvailable = false; send(); await wait(250);
    assert.equal(await page.locator('.steering-instrument').getAttribute('data-steering-source'), 'local');
    assert.match(await page.locator('.steering-instrument figcaption').innerText(), /本地控制示意/);
    assert.match(await page.locator('.steering-instrument').getAttribute('title'), /不代表引擎已执行/);
    checks.push({ check: 'new ego cannot reuse old steering observation; absent CARLA control is explicitly a local illustration, not engine execution', passed: true });
    assert.deepEqual(errors, []); assert.equal(requests.filter(item => item.method !== 'GET').length, 0);
    const result = { mode: 'isolated full-app UI fixtures; saved genuine single-frame model image; no live CARLA', checks, layouts, errors, requests, samples, rightSamples, leftSamples };
    fs.writeFileSync(path.join(output, 'hud-browser-results.json'), JSON.stringify(result, null, 2));
    console.log(JSON.stringify({ checks, layouts, errors, mutations: 0 }, null, 2));
  } finally { clearInterval(timer); await browser?.close(); await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
