// Full-page isolated regression. API/WS/media are intercepted; never contacts
// the running backend or CARLA, and never sends a mutating application request.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/driving-view-2026-12-03');
const base = 'http://127.0.0.1:5191';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const jpeg = fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/input.jpg'));
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()],
    cacheDir: path.join(os.tmpdir(), 'aistar-driving-detection-vite-cache'),
    server: { host: '127.0.0.1', port: 5191, strictPort: true, hmr: false } });
  let browser, fastTimer, worldTimer;
  const results = [], errors = [], calls = [], layouts = [], requests = new Map(), boxes = new Map();
  const state = { sockets: [], frame: 700, cameraId: 32, generation: 1, active: true, reject: false,
    delayMs: 350, targets: true, disabled: false, mediaRequests: 0, pending: 0, maxPending: 0 };
  const telemetry = () => ({ received_at: Date.now() / 1000, sensors: {
    imu: { status: 'live', source: 'carla', parent_id: 26, sensor_id: 31, age_ms: 10,
      frame: state.frame, received_at: Date.now() / 1000, config: { configured_hz: 20 },
      values: { accelerometer_mps2: { x: 1.25, y: 0, z: 9.81 } } },
    camera: { sensor_id: state.cameraId, parent_id: 26 }
  } });
  function world() {
    return { connected: true, current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt'],
      phase: '隔离主画面检测验证', frame_id: state.frame, simulation_time: 30,
      camera_online: true, has_frame: true, status_freshness: { state: 'live', age_ms: 0 },
      ego: { id: 26, type: 'vehicle.tesla.model3', location: { x: 99.38, y: -6.31, z: 0 },
        rotation: { pitch: 0, yaw: 90.39, roll: 0 }, speed_mps: 2, speed_kmh: 7.2 },
      actors: [], runtime: { running: true, rpc_port_open: true }, operation: null,
      operation_queue: { waiting: [], history: [] }, platform: { events: [], entity_model_assets: [] },
      stream: { preset: '2k', width: 2560, height: 1440, fps: 15 }, camera_geometry: { camera_id: state.cameraId },
      sensor_telemetry: { received_at: 1, sensors: {} } };
  }
  function sendWorld() { for (const socket of state.sockets) socket.send(JSON.stringify({ type: 'state', status: world() })); }
  function sendFast() {
    const frame = ++state.frame;
    const bbox = frame % 2 ? [1050, 660, 1508, 1113] : [1010, 620, 1490, 1080];
    boxes.set(`${state.cameraId}:${state.generation}:${frame}`, bbox);
    const detection = { status: state.disabled ? 'disabled' : 'live', source: 'onnx', model: 'YOLOX Nano COCO', received_at: Date.now() / 1000,
      age_ms: 10, image_frame: frame, measurement_time: 30, camera_id: state.cameraId, parent_id: 26,
      generation: state.generation, image_width: 2560, image_height: 1440, preview_width: 2560, preview_height: 1440,
      configured_hz: 5, inference_ms: 70, measured_hz: 4.2, preview_available: true, preview_frame: frame,
      detections: state.targets ? [{ class_id: 2, label: 'car', confidence: .772, bbox, distance_m: null },
        { class_id: 56, label: 'chair', confidence: .98, bbox: [1, 1, 300, 300] }] : [] };
    const message = { type: 'sensor_telemetry', sensor_telemetry: telemetry(), camera_detection: detection,
      sensor_session: { active: state.active, world_id: 'fixture', ego_id: state.active ? 26 : null,
        camera_id: state.active ? state.cameraId : null } };
    for (const socket of state.sockets) socket.send(JSON.stringify(message));
  }
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
      headless: true, args: ['--disable-gpu'] });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    page.on('pageerror', error => errors.push(error.message));
    await page.routeWebSocket('**/ws', socket => { state.sockets.push(socket); socket.onMessage(() => {}); });
    await page.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.pathname.startsWith('/api/')) {
        calls.push({ method: request.method(), path: url.pathname });
        if (request.method() !== 'GET') return route.fulfill({ status: 400, json: { error: 'mutation forbidden in isolated regression' } });
        if (url.pathname === '/api/status') return route.fulfill({ json: world() });
        if (url.pathname === '/api/lidar') return route.fulfill({ json: { ok: false, points: [], error: 'fixture does not sample LiDAR' } });
        if (url.pathname === '/api/lidar/road') return route.fulfill({ json: { ok: false, surfaces: [], error: 'fixture does not query map' } });
        if (url.pathname === '/api/camera/detection/frame.jpg') {
          const key = `${url.searchParams.get('camera_id')}:${url.searchParams.get('generation')}:${url.searchParams.get('frame')}`;
          requests.set(key, (requests.get(key) || 0) + 1);
          state.pending++; state.maxPending = Math.max(state.maxPending, state.pending);
          const reject = state.reject;
          await wait(state.delayMs);
          state.pending--;
          return route.fulfill(reject ? { status: 404, body: 'fixture frame released' } : { contentType: 'image/jpeg', body: jpeg }).catch(() => {});
        }
        if (url.pathname.startsWith('/api/camera.')) {
          state.mediaRequests++;
          return route.fulfill({ status: 404, body: 'fixture live camera disabled' });
        }
        return route.fulfill({ status: 400, json: { error: 'unexpected fixture API' } });
      }
      if (url.origin !== base) return route.abort();
      return route.continue();
    });
    await page.goto(base, { waitUntil: 'domcontentloaded' });
    await page.locator('.topbar-brand strong').waitFor();
    fastTimer = setInterval(sendFast, 80); worldTimer = setInterval(sendWorld, 1000); sendFast();
    const view = page.locator('.driving-detection-view');
    await view.locator('img').waitFor({ timeout: 8000 });
    await view.locator('.driving-detection-box').waitFor();
    const decoded = await view.locator('img').evaluate(image => [image.naturalWidth, image.naturalHeight]);
    assert.deepEqual(decoded, [2560, 1440], 'main detection image must retain the full decoded camera resolution');
    results.push({ check: 'main view decodes the saved 2560 × 1440 camera JPEG at its original resolution', passed: true });
    const firstFrame = Number(await view.getAttribute('data-frame')); await wait(900);
    assert.ok(Number(await view.getAttribute('data-frame')) > firstFrame);
    assert.equal(await view.locator('.driving-detection-box').count(), 1);
    assert.equal(await view.locator('.driving-detection-box').getAttribute('data-label'), 'car');
    assert.equal(state.maxPending, 1, 'same-source slow fetch must remain single-flight');
    assert.ok([...requests.values()].every(count => count === 1));
    results.push({ check: '350ms JPEG fetch survives 80ms newer results; displayed paired frames advance and one newest pending frame replaces old work', passed: true });
    const mediaBefore = state.mediaRequests; await wait(600);
    assert.equal(await page.locator('.camera-feed').count(), 0);
    assert.equal(state.mediaRequests, mediaBefore);
    results.push({ check: 'decoded detection image replaces main live consumer with no duplicate ongoing CameraFeed', passed: true });
    assert.equal(await page.locator('.dual-stage').count(), 1);
    assert.equal(await page.locator('.dual-stage > .screen').count(), 2);
    assert.equal(await page.locator('.dual-stage > .left-screen .driving-detection-view > img').count(), 1);
    assert.equal(await page.locator('.dual-stage > .right-screen').count(), 1);
    assert.equal(await page.locator('.sensor-telemetry-panel').count(), 1);
    assert.deepEqual(await page.locator('.sensor-telemetry-panel [data-sensor]').evaluateAll(cards => cards.map(card => card.dataset.sensor)),
      ['lidar', 'camera', 'radar', 'gnss', 'imu', 'ultrasonic']);
    assert.equal(await page.locator('.camera-detection-preview,.sensor-event-timeline,.bottombar,.hud-top-left,.quick-dock').count(), 0);
    assert.equal(await page.locator('.driving-hud [data-driving-metric]').count(), 3);
    assert.equal(await page.locator('.steering-gauge').count(), 1);
    assert.equal(await page.getByText('后端接收距今').count(), 0);
    results.push({ check: 'one dual stage and six-card panel, no extra preview, time line or bottom bar; steering and three driving readings remain', passed: true });
    await page.evaluate(() => {
      const banner = document.createElement('div'); banner.textContent = '隔离测试：图像为已保存真实输入，检测框/遥测/时间戳为夹具；未连接实时 CARLA';
      Object.assign(banner.style, { position: 'fixed', top: '52px', left: '14px', zIndex: 9999,
        background: '#623f14', color: '#ffe1a0', padding: '5px 8px', font: '11px Microsoft YaHei, sans-serif' });
      document.body.appendChild(banner);
    });
    for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport); await wait(250);
      const layout = await page.evaluate(() => {
        const rect = selector => { const r = document.querySelector(selector).getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom }; };
        return { viewport: { width: innerWidth, height: innerHeight }, scroll: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
          stage: rect('.dual-stage'), left: rect('.left-screen'), image: rect('.driving-detection-view'), hud: rect('.driving-hud'),
          box: rect('.driving-detection-box'), frame: document.querySelector('.driving-detection-view').dataset.frame,
          generation: document.querySelector('.driving-detection-view').dataset.generation,
          cameraId: document.querySelector('.driving-detection-view').dataset.cameraId };
      });
      const bbox = boxes.get(`${layout.cameraId}:${layout.generation}:${layout.frame}`);
      const scale = Math.max(layout.image.width / 2560, layout.image.height / 1440);
      const expectedLeft = Math.max(0, bbox[0] * scale + (layout.image.width - 2560 * scale) / 2);
      const expectedTop = Math.max(0, bbox[1] * scale + (layout.image.height - 1440 * scale) / 2);
      assert.ok(Math.abs(layout.box.x - layout.image.x - expectedLeft) < 1);
      assert.ok(Math.abs(layout.box.y - layout.image.y - expectedTop) < 1);
      assert.deepEqual(layout.scroll, viewport);
      assert.ok(Math.abs(layout.image.width - layout.left.width) < 1 && Math.abs(layout.image.height - layout.left.height) < 1);
      assert.ok(layout.hud.x >= layout.left.x && layout.hud.right <= layout.left.right && layout.hud.bottom <= layout.left.bottom);
      layouts.push(layout);
      await page.screenshot({ path: path.join(output, `driving-${viewport.width}x${viewport.height}-fixture.png`) });
      results.push({ check: `${viewport.width}x${viewport.height}: full main image, matching cover crop/boxes, readable HUD and no page scroll`, passed: true });
    }
    state.targets = false; sendFast(); await wait(850);
    assert.equal(await view.locator('img').count(), 1); assert.equal(await view.locator('.driving-detection-box').count(), 0);
    results.push({ check: 'valid zero-target result continues main image without boxes', passed: true });
    state.targets = true; state.cameraId = 33; state.generation = 2; sendFast();
    await wait(80); assert.equal(await view.locator('img').count(), 0);
    await view.locator('img').waitFor();
    assert.equal(await view.getAttribute('data-camera-id'), '33'); assert.equal(await view.getAttribute('data-generation'), '2');
    results.push({ check: 'camera/generation change immediately clears old image; late old responses cannot replace new identity', passed: true });
    state.reject = true; await wait(2600);
    assert.equal(await view.locator('img').count(), 1); assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('画面暂未更新').count(), 1);
    state.reject = false;
    await page.waitForFunction(() => document.querySelector('.driving-detection-view')?.dataset.fresh === 'true');
    results.push({ check: '404 responses keep last real image with stale notice and no boxes, then a new successful frame restores fresh detections', passed: true });
    clearInterval(fastTimer); fastTimer = null; await wait(2400);
    assert.equal(await view.locator('img').count(), 1); assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('画面暂未更新').count(), 1);
    assert.equal(await page.locator('.camera-feed').count(), 0);
    results.push({ check: 'WS detector stops: local clock removes stale boxes while retaining the visible image without restarting live video', passed: true });
    state.active = false; sendFast(); await wait(100);
    assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('连接中断 · 保留末次画面').count(), 1);
    state.active = true; state.disabled = true; sendFast();
    await view.locator('img').waitFor({ state: 'detached' });
    assert.equal(await view.locator('img').count(), 0);
    assert.deepEqual(errors, []);
    assert.equal(calls.filter(call => call.method !== 'GET').length, 0);
    results.push({ check: 'inactive session clears boxes, labels the retained image; explicit disable removes it; zero JS errors and zero mutation requests', passed: true });
    const report = { source: 'Isolated fixtures only; saved real image, synthetic detector boxes and telemetry, all APIs/WS intercepted',
      results, layouts, requestCount: requests.size, maxConcurrentSameSourceFetches: 1, errors,
      mutatingRequests: calls.filter(call => call.method !== 'GET') };
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ passed: results.length, layouts: layouts.map(value => value.viewport), errors, mutatingRequests: report.mutatingRequests }));
  } finally {
    if (fastTimer) clearInterval(fastTimer); if (worldTimer) clearInterval(worldTimer);
    if (browser) await browser.close(); await vite.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
