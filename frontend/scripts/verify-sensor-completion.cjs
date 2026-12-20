// Complete sensor UI regression. Every API, media URL and app WebSocket is
// intercepted. No live backend/CARLA request or mutating action is performed.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { pathToFileURL } = require('node:url');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/sensor-completion-2026-12-03');
const base = 'http://127.0.0.1:5189';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const sensor = (kind, values, config = {}) => ({ status: 'live', source: 'carla', received_at: 1,
  age_ms: 10, frame: 600, measurement_time: 30, sensor_id: { lidar: 31, camera: 32, radar: 34, gnss: 29, imu: 35 }[kind],
  parent_id: 26, measured_hz: config.configured_hz || 10, config, values });
const telemetry = () => ({ received_at: Date.now() / 1000, sensors: {
  lidar: sensor('lidar', { point_count: 126842, displayed_point_count: 60000, histogram: {
    metric: 'range_m', source: 'sampled_returns', min: 0, max: 80,
    bins: [2, 6, 14, 35, 50, 60, 48, 32, 18, 12, 8, 6, 4, 3, 1, 0] } }, { channels: 128, range_m: 80, rotation_hz: 10 }),
  camera: sensor('camera', { width: 2560, height: 1440 }, { configured_hz: 15, fov_deg: 90 }),
  radar: sensor('radar', { detection_count: 3, returns: [{ depth_m: 35.2, velocity_mps: -1.4 },
    { depth_m: 54, velocity_mps: 0 }, { depth_m: 5.1, velocity_mps: 2 }] }, { configured_hz: 10 }),
  gnss: sensor('gnss', { longitude_deg: .000893, latitude_deg: -.000057, altitude_m: 2 }, { configured_hz: 20 }),
  imu: sensor('imu', { accelerometer_mps2: { x: 0, y: 0, z: 9.81 }, gyroscope_radps: { x: 0, y: 0, z: 0 }, compass_rad: 0 }, { configured_hz: 20 }),
  ultrasonic: { ...sensor('ultrasonic', { readings: { FL: { status: 'hit', distance_m: 1.25 }, FC: { status: 'clear', distance_m: null },
    FR: { status: 'below_min_range', distance_m: .1 }, RL: { status: 'origin_overlap', distance_m: null },
    RC: { status: 'clear', distance_m: null }, RR: { status: 'hit', distance_m: 2.78 } }, scan_duration_ms: 180 },
    { model: 'geometric_proximity_approximation', configured_hz: 5, range_m: 5, min_range_m: .2 }), source: 'carla_ray_cast', sensor_id: null }
} });

function worldFixture() {
  const old = telemetry(); old.received_at = 1; old.sensors.lidar.values.point_count = 17;
  return { connected: true, current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt'], phase: '隔离传感器补齐验证',
    frame_id: 599, simulation_time: 29.95, camera_online: false, has_frame: false,
    ego: { id: 26, type: 'vehicle.tesla.model3', location: { x: 99.38, y: -6.31, z: 0 },
      rotation: { pitch: 0, yaw: 90.39, roll: 0 }, speed_mps: 0, speed_kmh: 0 }, actors: [],
    runtime: { running: true, rpc_port_open: true }, operation: null, operation_queue: { waiting: [], history: [] },
    platform: { events: [{ id: 'fixture-event', time: '2026-12-03 10:10:10', kind: 'sensor', message: '测试事件：传感器数据展示' }], entity_model_assets: [] },
    stream: { preset: '2k', width: 2560, height: 1440, fps: 15 }, ai_loop: { enabled: false },
    camera_geometry: { camera_id: 32 }, sensor_telemetry: old };
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const input = path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/input.jpg');
  const inference = JSON.parse(fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/inference.json')));
  const preview = execFileSync(path.resolve(root, '../.venv312/Scripts/python.exe'), ['-c',
    'from PIL import Image;import sys,io;im=Image.open(sys.argv[1]);im.thumbnail((1280,720));b=io.BytesIO();im.save(b,format="JPEG",quality=85);sys.stdout.buffer.write(b.getvalue())', input], { windowsHide: true });
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()],
    cacheDir: path.join(os.tmpdir(), 'aw-hil-sensor-completion-vite-cache'),
    server: { host: '127.0.0.1', port: 5189, strictPort: true, hmr: false } });
  let browser, fastTimer, worldTimer;
  const results = [], layouts = [], calls = [], unexpected = [], errors = [];
  const state = { value: worldFixture(), sockets: [], cameraId: 32, generation: 1, sequence: 600, egoId: 26,
    active: true, detectorStatus: 'live', detections: inference.detections, frozen: new Map(), allowed: new Map(),
    previewRequests: new Map(), rejectPreview: false, holdNextPreview: false, previewGate: null,
    mismatch: null, mismatchedReplies: 0 };
  function sendWorld() {
    for (const socket of state.sockets) socket.send(JSON.stringify({ type: 'state', status: state.value }));
  }
  function sendFast() {
    const next = telemetry(), now = Date.now() / 1000, frame = ++state.sequence;
    for (const [kind, value] of Object.entries(next.sensors)) {
      const frozen = state.frozen.get(kind);
      Object.assign(value, { parent_id: state.egoId, received_at: frozen?.at ?? now, age_ms: frozen ? (now - frozen.at) * 1000 : 10,
        frame: frozen?.frame ?? frame });
    }
    next.sensors.camera.sensor_id = state.cameraId;
    const detection = { status: state.detectorStatus, source: 'onnx', model: inference.model, received_at: now,
      age_ms: 10, image_frame: frame, measurement_time: 30, camera_id: state.cameraId, parent_id: state.egoId,
      generation: state.generation, image_width: 2560, image_height: 1440, preview_width: 1280, preview_height: 720,
      configured_hz: 5, inference_ms: inference.inference_ms, measured_hz: 4.2, dropped: 0,
      detections: state.detections, preview_available: true, preview_frame: frame };
    const key = `${state.cameraId}:${state.generation}:${frame}`;
    state.allowed.set(key, detection); while (state.allowed.size > 2) state.allowed.delete(state.allowed.keys().next().value);
    const message = { type: 'sensor_telemetry', sensor_telemetry: next, camera_detection: detection,
      sensor_session: { active: state.active, world_id: 12345, ego_id: state.active ? state.egoId : null, camera_id: state.active ? state.cameraId : null } };
    for (const socket of state.sockets) socket.send(JSON.stringify(message));
  }
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
      headless: true, args: ['--disable-gpu'] });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    await page.addInitScript(() => {
      const revoke = URL.revokeObjectURL.bind(URL);
      window.releasedImages = [];
      URL.revokeObjectURL = url => { window.releasedImages.push(url); revoke(url); };
    });
    page.on('pageerror', error => errors.push(error.message));
    await page.routeWebSocket('**/ws', socket => { state.sockets.push(socket); socket.onMessage(() => {}); });
    await page.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.pathname.startsWith('/api/')) {
        const row = { method: request.method(), path: url.pathname }; calls.push(row);
        if (url.pathname === '/api/status') return route.fulfill({ json: state.value });
        if (url.pathname === '/api/lidar') return route.fulfill({ json: { ok: false, points: [], error: '隔离测试不采集点云' } });
        if (url.pathname === '/api/lidar/road') return route.fulfill({ json: { ok: false, surfaces: [], error: '隔离测试不查询地图' } });
        if (url.pathname === '/api/camera/detection/frame.jpg') {
          const key = `${url.searchParams.get('camera_id')}:${url.searchParams.get('generation')}:${url.searchParams.get('frame')}`;
          state.previewRequests.set(key, (state.previewRequests.get(key) || 0) + 1);
          const sample = state.allowed.get(key);
          if (!sample || state.rejectPreview) return route.fulfill({ status: 404, body: 'fixture exact frame is not retained' });
          if (url.searchParams.get('parent_id') !== String(sample.parent_id) || url.searchParams.get('latest') !== '1') {
            unexpected.push({ ...row, key, message: 'missing camera parent or paired-frame request' });
            return route.fulfill({ status: 400 });
          }
          const paired = { ...sample };
          if (state.mismatch) {
            state.mismatchedReplies++;
            if (state.mismatch === 'frame') paired.preview_frame--;
            else paired.parent_id++;
          }
          const response = { contentType: 'image/jpeg', body: preview,
            headers: { 'X-AIStar-Detection': Buffer.from(JSON.stringify(paired)).toString('base64') } };
          if (state.holdNextPreview) {
            state.holdNextPreview = false;
            await new Promise(resolve => { state.previewGate = { key, release: resolve }; });
            return route.fulfill(response).catch(() => {});
          }
          return route.fulfill(response);
        }
        if (url.pathname.startsWith('/api/camera.')) return route.fulfill({ status: 404, body: 'fixture live video disabled' });
        unexpected.push(row); return route.fulfill({ status: 400, json: { error: 'unexpected fixture API request' } });
      }
      if (url.origin !== base) { unexpected.push({ path: request.url() }); return route.abort(); }
      return route.continue();
    });
    await page.goto(base, { waitUntil: 'domcontentloaded' });
    await page.locator('.sensor-telemetry-panel').waitFor();
    await page.evaluate(() => {
      const banner = document.createElement('div'); banner.textContent = '隔离回归：传感器与时间戳为夹具；预览图片/检测取自已保存单帧模型验证；未连接实时 CARLA';
      Object.assign(banner.style, { position: 'fixed', top: '50px', left: '74px', zIndex: 9999, padding: '7px 10px',
        background: '#633e17', border: '1px solid #ae7c37', color: '#ffe3a7', font: '12px Microsoft YaHei, sans-serif', maxWidth: '65%' });
      document.body.appendChild(banner);
    });
    sendFast(); fastTimer = setInterval(sendFast, 250); worldTimer = setInterval(sendWorld, 2000);
    const panel = page.locator('.sensor-telemetry-panel'), detectionPreview = page.locator('.left-screen .driving-detection-view');
    const boxes = detectionPreview.locator('.driving-detection-box'), image = detectionPreview.locator('img');
    const camera = panel.locator('[data-sensor="camera"]');
    await panel.getByText('126,842').waitFor();
    await boxes.first().waitFor();
    assert.equal(await panel.locator('[data-sensor]').count(), 6);
    assert.match(await panel.locator('[data-sensor="radar"]').innerText(), /35\.2/);
    assert.match(await panel.locator('[data-sensor="imu"]').innerText(), /9\.81/);
    assert.match(await panel.locator('[data-sensor="ultrasonic"]').innerText(), /近距射线测距 · 超声近似/);
    assert.match(await panel.locator('[data-sensor="ultrasonic"]').innerText(), />5\.0 m/);
    assert.match(await panel.locator('[data-sensor="ultrasonic"]').innerText(), /<0\.2 m/);
    assert.match(await panel.locator('[data-sensor="ultrasonic"]').innerText(), /测量受阻/);
    results.push({ check: 'six connected types render real-contract values, including proximity hit/clear/blind-zone/blocked semantics', passed: true });
    assert.equal(await boxes.count(), inference.detections.length);
    assert.equal(await page.locator('.camera-detection-preview').count(), 0);
    assert.equal(await image.getAttribute('alt'), '道路目标检测画面');
    assert.match(await camera.innerText(), /77\.2%/);
    assert.match(await camera.getAttribute('title'), /传感器 ID：32 · 父实体 ID：26[\s\S]*帧：[\d,]+/);
    const bounds = await boxes.first().evaluate(element => {
      const view = element.closest('.driving-detection-view');
      const box = element.getBoundingClientRect(), image = view.getBoundingClientRect();
      return { left: box.left - image.left, top: box.top - image.top, width: box.width, height: box.height,
        imageWidth: image.width, imageHeight: image.height, camera: view.dataset.cameraId, generation: view.dataset.generation,
        frame: view.dataset.frame, decoded: [view.querySelector('img').naturalWidth, view.querySelector('img').naturalHeight] };
    });
    assert.deepEqual(bounds.decoded, [1280, 720]);
    assert.equal(bounds.camera, '32'); assert.equal(bounds.generation, '1');
    assert.equal(state.previewRequests.get(`${bounds.camera}:${bounds.generation}:${bounds.frame}`), 1);
    const expected = inference.detections[0].bbox;
    const scale = Math.max(bounds.imageWidth / 2560, bounds.imageHeight / 1440);
    assert.ok(Math.abs(bounds.left - (expected[0] * scale + (bounds.imageWidth - 2560 * scale) / 2)) < 1);
    assert.ok(Math.abs(bounds.top - (expected[1] * scale + (bounds.imageHeight - 1440 * scale) / 2)) < 1);
    assert.ok(Math.abs(bounds.width - (expected[2] - expected[0]) * scale) < 1);
    assert.ok(Math.abs(bounds.height - (expected[3] - expected[1]) * scale) < 1);
    results.push({ check: 'same-frame JPEG preview validates camera/generation/frame and uses original-pixel detection coordinates after resize', passed: true });
    for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport); await wait(180);
      const layout = await page.evaluate(() => {
        const rect = selector => { const box = document.querySelector(selector).getBoundingClientRect(); return { x: box.x, y: box.y, width: box.width, height: box.height, bottom: box.bottom }; };
        return { viewport: { width: innerWidth, height: innerHeight }, document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
          panel: rect('.sensor-telemetry-panel'), stage: rect('.dual-stage'), preview: rect('.driving-detection-view'), left: rect('.left-screen'),
          bodyClipped: [...document.querySelectorAll('.sensor-card-body')].some(element => element.scrollHeight > element.clientHeight + 1) };
      });
      layouts.push(layout); assert.equal(layout.document.width, viewport.width); assert.equal(layout.document.height, viewport.height);
      assert.equal(layout.bodyClipped, false); assert.ok(layout.stage.height > layout.panel.height);
      assert.deepEqual(layout.preview, layout.left);
      assert.ok(layout.preview.bottom <= layout.stage.bottom && layout.stage.bottom <= layout.panel.y);
      await page.screenshot({ path: path.join(output, `complete-sensors-${viewport.width}x${viewport.height}-fixture.png`) });
      results.push({ check: `${viewport.width}x${viewport.height} keeps six cards and preview visible without page overflow or clipped readings`, passed: true });
    }
    await wait(2100); // At least one deliberately old 2-second world message.
    assert.match(await panel.locator('[data-sensor="lidar"]').innerText(), /126,842/);
    assert.doesNotMatch(await panel.locator('[data-sensor="lidar"]').innerText(), /点数\s*17\b/);
    assert.equal(await panel.locator('[data-status="live"]').count(), 6);
    results.push({ check: '250 ms callback channel continues through older 2-second world packets without rolling values back', passed: true });
    assert.ok([...state.previewRequests.values()].every(count => count === 1), 'each exact preview frame should be fetched once, not preloaded then refetched by img');
    assert.match(await detectionPreview.locator('img').getAttribute('src'), /^blob:/);
    results.push({ check: 'exact JPEG is fetched once and displayed through a local Blob URL, avoiding no-store ring-slot refetch races', passed: true });
    state.frozen.set('camera', { at: Date.now() / 1000, frame: state.sequence }); sendFast();
    await panel.locator('[data-sensor="camera"][data-status="delayed"]').waitFor({ timeout: 1800 });
    await panel.locator('[data-sensor="camera"][data-status="stale"]').waitFor({ timeout: 2200 });
    assert.equal(await panel.locator('[data-status="live"]').count(), 5);
    results.push({ check: 'camera-only callback stop becomes delayed then stopped on its configured period while five other types continue', passed: true });
    state.frozen.delete('camera'); state.detections = []; sendFast();
    await panel.locator('[data-sensor="camera"]').getByText('本帧未检出目标').waitFor();
    assert.equal(await boxes.count(), 0);
    results.push({ check: 'valid model inference with zero targets is distinct from missing or disabled detector', passed: true });
    state.cameraId = 33; state.generation = 2; state.detectorStatus = 'waiting'; sendFast(); await wait(150);
    assert.equal(await boxes.count(), 0); assert.equal(await image.count(), 0);
    results.push({ check: 'camera source/generation replacement clears old preview and boxes before the new model result arrives', passed: true });
    state.detectorStatus = 'live'; state.detections = inference.detections; sendFast();
    await boxes.first().waitFor();
    state.rejectPreview = true; sendFast();
    await detectionPreview.getByText('画面暂未更新').waitFor();
    assert.equal(await boxes.count(), 0); assert.equal(await image.count(), 1);
    state.rejectPreview = false; sendFast(); await boxes.first().waitFor();
    results.push({ check: 'a released 404 preview clears boxes and recovers on the next retained frame', passed: true });
    for (const mismatch of ['frame', 'parent']) {
      const before = state.mismatchedReplies;
      state.mismatch = mismatch; sendFast();
      await detectionPreview.getByText('画面暂未更新').waitFor();
      assert.ok(state.mismatchedReplies > before);
      assert.equal(await boxes.count(), 0);
      const lastFrame = Number(await detectionPreview.getAttribute('data-frame'));
      state.mismatch = null; sendFast(); await boxes.first().waitFor();
      assert.ok(Number(await detectionPreview.getAttribute('data-frame')) > lastFrame);
    }
    results.push({ check: 'wrong-frame and foreign-parent paired headers cannot refresh old boxes; only a valid successor restores them', passed: true });
    state.holdNextPreview = true; sendFast();
    const gateDeadline = Date.now() + 2000;
    while (!state.previewGate && Date.now() < gateDeadline) await wait(10);
    assert.ok(state.previewGate, 'one exact preview reply is deliberately held');
    state.cameraId = 34; state.generation = 3; state.detectorStatus = 'waiting'; sendFast();
    state.previewGate.release(); await wait(180);
    assert.equal(await boxes.count(), 0);
    assert.equal(await detectionPreview.locator('img').count(), 0);
    state.detectorStatus = 'live'; sendFast(); await boxes.first().waitFor();
    results.push({ check: 'a late previous-camera preview response cannot replace a new-source waiting state', passed: true });
    await panel.getByRole('button', { name: '收起', exact: true }).click();
    assert.equal(await panel.locator('[data-sensor]').count(), 0);
    assert.equal(await image.count(), 1, 'collapsing the panel must not detach the main image');
    await panel.getByRole('button', { name: '展开', exact: true }).click();
    await camera.waitFor();
    const previous = await image.getAttribute('src');
    state.detectorStatus = 'disabled'; sendFast();
    await image.waitFor({ state: 'detached' });
    await page.waitForFunction(url => window.releasedImages.includes(url), previous);
    assert.equal(await boxes.count(), 0);
    state.detectorStatus = 'live'; sendFast(); await boxes.first().waitFor();
    assert.notEqual(await image.getAttribute('src'), previous);
    assert.equal(await detectionPreview.getAttribute('data-camera-id'), '34');
    results.push({ check: 'panel collapse/reopen keeps the main view; explicit detection disable releases its Blob; re-enable restores the current source', passed: true });
    state.egoId = 27; state.detectorStatus = 'waiting'; sendFast();
    await image.waitFor({ state: 'detached' });
    assert.equal(await boxes.count(), 0);
    state.detectorStatus = 'live'; sendFast(); await boxes.first().waitFor();
    assert.match(await camera.getAttribute('title'), /传感器 ID：34 · 父实体 ID：27/);
    results.push({ check: 'ego replacement clears old boxes and only resumes paired detection for the current parent', passed: true });
    state.active = false; sendFast(); await wait(180);
    assert.equal(await panel.locator('[data-status="live"]').count(), 0); assert.equal(await boxes.count(), 0);
    results.push({ check: 'fast-channel inactive session invalidates measurements and detection boxes even if an older world still said connected', passed: true });
    assert.equal(calls.filter(row => row.method !== 'GET').length, 0);
    assert.equal(calls.filter(row => row.path === '/api/sensors/telemetry').length, 0);
    assert.deepEqual(errors, []); assert.deepEqual(unexpected, []);
    results.push({ check: 'viewing data adds no polling or mutating calls, with no JS errors or unexpected network requests', passed: true });
    const report = { date: '2026-12-03', mode: 'isolated complete-sensor browser regression; all API and app WebSocket requests intercepted',
      previewSource: 'saved single-frame model verification image/results, not a current live feed', results, layouts,
      browserErrors: errors, unexpectedRequests: unexpected,
      apiCalls: calls.reduce((counts, row) => { const key = `${row.method} ${row.path}`; counts[key] = (counts[key] || 0) + 1; return counts; }, {}) };
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report, null, 2));
    await page.close();
  } finally { clearInterval(fastTimer); clearInterval(worldTimer); await browser?.close(); await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
