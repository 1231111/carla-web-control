// Isolated UI regression: every API and application WebSocket is intercepted.
// Fixture measurements are explicit test data and never contact CARLA.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/sensor-telemetry-2026-12-02');
const base = 'http://127.0.0.1:5179';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function sensor(status, values = {}, config = {}, extra = {}) {
  return { status, source: status === 'not_connected' ? null : 'carla',
    received_at: Date.now() / 1000, age_ms: 0, frame: 300, measurement_time: 15,
    sensor_id: 101, parent_id: 99, measured_hz: 10, config, values, message: null, ...extra };
}
function telemetryFixture() {
  return { received_at: Date.now() / 1000, sensors: {
    lidar: sensor('live', { point_count: 126842, displayed_point_count: 60000,
      histogram: { metric: 'range_m', source: 'sampled_returns', min: 0, max: 80,
        bins: [12, 20, 50, 90, 140, 180, 220, 150, 100, 75, 40, 30, 20, 15, 5, 1] } },
      { channels: 64, range_m: 80, rotation_hz: 10, points_per_second: 1280000 }),
    camera: sensor('live', { width: 1280, height: 720 }, { width: 1280, height: 720, fov_deg: 90, configured_hz: 20 }, { measured_hz: 19.8, sensor_id: 102 }),
    radar: sensor('live', { detection_count: 3, returns: [
      { depth_m: 34.2, velocity_mps: -1.2, azimuth_rad: 0.1, altitude_rad: 0 },
      { depth_m: 56.8, velocity_mps: 3.4, azimuth_rad: -0.1, altitude_rad: 0 },
      { depth_m: 22.1, velocity_mps: 0, azimuth_rad: 0, altitude_rad: 0 }] },
      { range_m: 80, horizontal_fov_deg: 30, vertical_fov_deg: 30, configured_hz: 10 }, { sensor_id: 103 }),
    gnss: sensor('live', { latitude_deg: 0, longitude_deg: 0, altitude_m: 0 }, { configured_hz: 10 }, { sensor_id: 104 }),
    imu: sensor('live', { accelerometer_mps2: { x: 0, y: 0, z: 9.81 },
      gyroscope_radps: { x: 0, y: 0, z: 0 }, compass_rad: 0 }, { configured_hz: 10 }, { sensor_id: 105 }),
    ultrasonic: sensor('not_connected', {}, {}, { received_at: null, age_ms: null,
      frame: null, measurement_time: null, sensor_id: null, parent_id: null, measured_hz: null, message: '当前未接入此传感器' })
  } };
}
function statusFixture() {
  return { connected: true, world_id: 'telemetry-a', current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt'],
    connection_health: { world_id: 'telemetry-a', status: 'healthy', connected: true, transport_open: true,
      last_rpc_ok: true, consecutive_failures: 0, rpc_observation_sequence: 1, rpc_age_ms: 15, frame_age_ms: 15 },
    phase: '隔离传感器界面测试', camera_online: false, has_frame: false,
    frame_id: 300, simulation_time: 15,
    ego: { id: 99, type: 'vehicle.tesla.model3', location: { x: 100, y: -6, z: 0 },
      rotation: { pitch: 0, yaw: 90, roll: 0 }, speed_mps: 0, speed_kmh: 0 },
    actors: [], operation: null, operation_queue: { waiting: [], history: [] },
    runtime: { running: true, rpc_port_open: true },
    platform: { events: [
      { id: 'fixture-3', time: '2026-12-02 17:04:03', kind: 'sensor', message: '测试事件：传感器配置更新' },
      { id: 'fixture-1', time: '2026-12-02 17:04:01', kind: 'system', message: '测试事件：连接现有世界' },
      { id: 'fixture-2', time: '2026-12-02 17:04:02', kind: 'safety', message: '测试事件：安全状态已记录' },
      { id: 'fixture-2', time: '2026-12-02 17:04:02', kind: 'safety', message: '测试事件：安全状态已记录' }
    ], entity_model_assets: [] },
    stream: { preset: 'balanced', width: 1280, height: 720, fps: 20 }, ai_loop: { enabled: false },
    sensor_telemetry: telemetryFixture() };
}

async function setup(context) {
  const page = await context.newPage();
  const state = { value: statusFixture(), calls: [], sockets: [], unexpected: [], errors: [], lidarInitiators: [] };
  page.on('pageerror', error => state.errors.push(error.message));
  const session = await context.newCDPSession(page);
  await session.send('Network.enable');
  session.on('Network.requestWillBeSent', row => {
    if (new URL(row.request.url).pathname === '/api/lidar') state.lidarInitiators.push(row.initiator);
  });
  await page.routeWebSocket('**/ws', socket => { state.sockets.push(socket); socket.onMessage(() => {}); });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.pathname.startsWith('/api/')) {
      const row = { method: request.method(), path: url.pathname };
      state.calls.push(row);
      if (url.pathname === '/api/status' && request.method() === 'GET') return route.fulfill({ json: state.value });
      if (url.pathname === '/api/lidar') return route.fulfill({ json: { ok: false, points: [], error: '隔离测试不采集点云' } });
      if (url.pathname === '/api/lidar/road') return route.fulfill({ json: { ok: false, error: '隔离测试不查询真实地图', surfaces: [] } });
      if (url.pathname.startsWith('/api/camera.')) return route.fulfill({ status: 404, body: 'fixture media disabled' });
      state.unexpected.push(row); return route.fulfill({ status: 400, json: { ok: false, error: 'unexpected fixture request' } });
    }
    if (url.origin !== base) { state.unexpected.push({ path: request.url() }); return route.abort(); }
    return route.continue();
  });
  await page.goto(base, { waitUntil: 'domcontentloaded' });
  await page.locator('.topbar-brand strong').waitFor();
  await page.evaluate(() => {
    const label = document.createElement('div'); label.dataset.fixtureBanner = 'true';
    label.textContent = '隔离界面验证 · 传感器 / API / 事件均为测试数据 · 未连接 CARLA';
    Object.assign(label.style, { position: 'fixed', top: '52px', left: '74px', padding: '7px 11px', zIndex: 9999,
      background: '#583b15', color: '#ffe2a3', border: '1px solid #a87527', font: '13px Microsoft YaHei, sans-serif' });
    document.body.appendChild(label);
  });
  state.push = value => {
    state.value = value;
    assert.ok(state.sockets.length > 0, 'application status socket should be registered');
    state.sockets.at(-1).send(JSON.stringify({ type: 'state', status: value }));
  };
  return { page, state };
}

async function layout(page) {
  return page.evaluate(() => {
    const rect = selector => {
      const box = document.querySelector(selector).getBoundingClientRect();
      return { x: box.x, y: box.y, width: box.width, height: box.height, bottom: box.bottom };
    };
    return { viewport: { width: innerWidth, height: innerHeight },
      document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
      workspace: rect('.app'), stage: rect('.dual-stage'), panel: rect('.sensor-telemetry-panel'),
      legacyFooters: document.querySelectorAll('.bottombar').length };
  });
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()],
    server: { host: '127.0.0.1', port: 5179, strictPort: true, hmr: false } });
  let browser;
  const results = [], errors = [], unexpected = [], layouts = [];
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
    const { page, state } = await setup(context);
    // Component selectors and text assertions intentionally target public UI.
    await page.locator('.sensor-telemetry-panel').waitFor();
    const panel = page.locator('.sensor-telemetry-panel');
    assert.equal(await panel.locator('[data-sensor]').count(), 6, 'six sensor cards');
    await panel.getByText('126,842', { exact: false }).waitFor();
    await panel.getByText('1,280 × 720', { exact: false }).waitFor();
    assert.match(await panel.innerText(), /等待检测帧|等待模型输出|未接入检测算法/);
    assert.doesNotMatch(await panel.innerText(), /RTK Fix|77GHz|HDOP:\s*0\.8|CONF 0\./);
    results.push({ check: 'six real-source sensor types, LiDAR histogram and camera dimensions; no invented perception/RTK/radio metrics', passed: true });
    for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport);
      state.value.sensor_telemetry = telemetryFixture(); state.push(state.value);
      await wait(220);
      const metrics = await layout(page); layouts.push(metrics);
      assert.equal(metrics.document.width, viewport.width, 'no horizontal document overflow');
      assert.equal(metrics.document.height, viewport.height, 'no vertical document overflow');
      assert.ok(metrics.stage.height > metrics.panel.height, 'dual views remain the largest region');
      assert.ok(metrics.panel.height <= viewport.height * 0.34, 'sensor panel stays compact');
      assert.equal(metrics.legacyFooters, 0, 'retired bottom bar stays absent');
      assert.ok(Math.abs(metrics.stage.bottom - metrics.panel.y) <= 1, 'panel starts at the dual-stage boundary');
      assert.ok(Math.abs(metrics.workspace.bottom - viewport.height) <= 1);
      assert.ok(Math.abs(metrics.panel.bottom - metrics.workspace.bottom) <= 1, 'panel fits the usable lower edge');
      const cards = await panel.locator('[data-sensor]').evaluateAll(elements => elements.map(element => {
        const box = element.getBoundingClientRect(); return { width: box.width, x: box.x, y: box.y, right: box.right, bottom: box.bottom,
          clippedX: element.scrollWidth > element.clientWidth + 1,
          bodyClippedY: element.querySelector('.sensor-card-body').scrollHeight > element.querySelector('.sensor-card-body').clientHeight + 1 };
      }));
      assert.ok(cards.every(card => card.width > 100 && card.x >= 0 && card.right <= viewport.width + 1), 'cards remain in viewport');
      assert.equal(cards.length, 6);
      assert.ok(cards.every((card, i) => card.y >= metrics.panel.y && card.bottom <= metrics.panel.bottom + 1 &&
        (!i || cards[i - 1].right <= card.x) && !card.clippedX && !card.bodyClippedY), 'six non-overlapping, unclipped cards');
      assert.equal(await panel.locator('.sensor-histogram svg rect').count(), 16);
      const histogramBounds = await panel.locator('.sensor-histogram').evaluate(element => {
        const caption = element.querySelector('div').getBoundingClientRect();
        const body = element.closest('.sensor-card-body').getBoundingClientRect();
        return { captionBottom: caption.bottom, bodyBottom: body.bottom, captionTop: caption.top, bodyTop: body.top };
      });
      assert.ok(histogramBounds.captionBottom <= histogramBounds.bodyBottom + 1 && histogramBounds.captionTop >= histogramBounds.bodyTop,
        'full distance histogram caption remains inside the visible card body');
      await page.screenshot({ path: path.join(output, `sensor-panel-${viewport.width}x${viewport.height}-fixture.png`) });
      if (viewport.width === 1920) {
        await panel.locator('h2').evaluate(element => { element.dataset.originalTitle = element.textContent; element.textContent = '隔离测试数据 · 传感器数据'; });
        await panel.screenshot({ path: path.join(output, 'sensor-panel-closeup-fixture.png') });
        await panel.locator('h2').evaluate(element => { element.textContent = element.dataset.originalTitle; });
      }
      results.push({ check: `${viewport.width}x${viewport.height}: six cards fit; viewport stays largest; no whole-page overflow`, passed: true });
    }
    await page.setViewportSize({ width: 1920, height: 1080 });
    const expanded = (await layout(page)).stage.height;
    await panel.getByRole('button', { name: '收起', exact: true }).click();
    const collapsed = await layout(page);
    assert.ok(collapsed.stage.height > expanded + 100, 'collapse gives space back to views');
    assert.equal(await panel.locator('[data-sensor]').count(), 0);
    await page.screenshot({ path: path.join(output, 'sensor-panel-collapsed-fixture.png') });
    await panel.getByRole('button', { name: '展开', exact: true }).click();
    assert.equal(await panel.locator('[data-sensor]').count(), 6);
    assert.equal((await layout(page)).stage.height, expanded);
    results.push({ check: 'panel collapses and restores view space, then expands without reconnecting or fetching telemetry', passed: true });
    const gnss = panel.locator('[data-sensor="gnss"]'), imu = panel.locator('[data-sensor="imu"]');
    assert.match(await gnss.innerText(), /0\.0/);
    assert.match(await imu.innerText(), /0\.00/);
    results.push({ check: 'zero latitude/longitude/altitude, angular velocity and heading remain valid measurements', passed: true });

    const radar = panel.locator('[data-sensor="radar"]');
    assert.match(await radar.innerText(), /34\.2/);
    const swapped = structuredClone(state.value);
    swapped.sensor_telemetry.sensors.radar = sensor('waiting', {}, {}, { sensor_id: 203, received_at: null,
      age_ms: null, frame: null, measurement_time: null, measured_hz: null, message: '新雷达等待首帧' });
    // Deliberately carry old values in a disabled row: the UI must hide them.
    swapped.sensor_telemetry.sensors.imu = sensor('disabled', { accelerometer_mps2: { x: 88, y: 88, z: 88 } }, {}, { received_at: null, message: '传感器未启用' });
    state.push(swapped);
    await panel.locator('[data-sensor="radar"][data-status="waiting"]').waitFor();
    assert.match(await radar.getAttribute('title'), /等待数据/);
    assert.doesNotMatch(await radar.innerText(), /34\.2/);
    assert.match(await imu.getAttribute('title'), /已关闭/);
    assert.doesNotMatch(await imu.innerText(), /88/);
    assert.match(await panel.locator('[data-sensor="ultrasonic"]').getAttribute('title'), /未接入/);
    results.push({ check: 'source replacement clears old Radar targets; disabled and unsupported sensors stay explicit', passed: true });

    const stale = structuredClone(state.value);
    stale.sensor_telemetry.received_at = Date.now() / 1000;
    stale.sensor_telemetry.sensors.camera = sensor('stale', { width: 1280, height: 720 }, {},
      { received_at: Date.now() / 1000 - 5, age_ms: 5000, message: '超过 3 秒未收到新测量' });
    state.push(stale);
    await panel.locator('[data-sensor="camera"][data-status="stale"]').waitFor();
    assert.match(await panel.locator('[data-sensor="camera"]').getAttribute('title'), /已停止更新/);
    results.push({ check: 'stale measurement is visibly labelled and cannot remain live', passed: true });

    const almostStale = statusFixture();
    almostStale.sensor_telemetry.sensors.camera.age_ms = 100;
    state.push(almostStale);
    await panel.locator('[data-sensor="camera"][data-status="live"]').waitFor();
    await panel.locator('[data-sensor="camera"][data-status="delayed"]').waitFor({ timeout: 600 });
    await panel.locator('[data-sensor="camera"][data-status="stale"]').waitFor({ timeout: 1800 });
    const edge = statusFixture();
    edge.sensor_telemetry.sensors.camera.age_ms = 1400;
    state.push(edge);
    await panel.locator('[data-sensor="camera"][data-status="delayed"]').waitFor({ timeout: 600 });
    await panel.locator('[data-sensor="camera"][data-status="stale"]').waitFor({ timeout: 1800 });
    results.push({ check: 'local elapsed-time timer marks a frozen live snapshot stale without another backend message', passed: true });

    const fault = structuredClone(state.value);
    fault.sensor_telemetry.sensors.gnss = sensor('fault', {}, {}, { message: '隔离测试：GNSS 回调错误' });
    state.push(fault);
    await panel.locator('[data-sensor="gnss"][data-status="fault"]').waitFor();
    assert.match(await gnss.getAttribute('title'), /传感器故障/);
    assert.doesNotMatch(await gnss.innerText(), /0\.000000/);
    results.push({ check: 'callback error is explicit and new-source missing values are not rendered as zeros', passed: true });

    const disconnected = structuredClone(state.value); disconnected.connected = false; disconnected.ego = null;
    disconnected.connection_health = { ...disconnected.connection_health, transport_open: false, connected: false,
      status: 'disconnected', consecutive_failures: 3, last_rpc_ok: false, rpc_observation_sequence: 4 };
    state.push(disconnected);
    await page.locator('.topbar-status .conn.offline').waitFor();
    assert.equal(await panel.locator('[data-status="live"]').count(), 0);
    assert.doesNotMatch(await gnss.innerText(), /0\.000000/);
    assert.equal(await panel.locator('[data-status="not_connected"]').count(), 6);
    results.push({ check: 'disconnect invalidates live labels and detached-ego measurements across the panel', passed: true });

    // Recover on this same socket first. A reload alone would clear the sensor
    // cache and miss readings resurrected by an unrelated healthy RPC sample.
    const missing = statusFixture(); delete missing.sensor_telemetry;
    missing.connection_health.rpc_observation_sequence = 5;
    const socketCount = state.sockets.length;
    state.push(missing);
    await page.locator('.topbar-status .conn.online[title*="观测序号 5"]').waitFor();
    assert.equal(state.sockets.length, socketCount);
    assert.equal(await panel.locator('[data-status="live"]').count(), 0);
    assert.doesNotMatch(await panel.innerText(), /126,842|34\.2/);
    results.push({ check: 'healthy RPC recovery on the original socket cannot revive detached sensor readings without new telemetry', passed: true });

    // Also check a clean first load from a legacy backend with no telemetry.
    await page.reload({ waitUntil: 'domcontentloaded' });
    await panel.getByText('等待后端遥测').waitFor();
    assert.equal(await panel.locator('[data-status="live"]').count(), 0);
    assert.doesNotMatch(await panel.innerText(), /126,842|34\.2/);
    results.push({ check: 'first load from an older backend without telemetry is explicit and does not synthesize measurements', passed: true });

    state.push(statusFixture()); await panel.getByText('126,842').waitFor();
    // §31 retires the event strip. Check its surviving data contract and
    // exercise the actual compact/expanded sensor detail surface separately.
    const { normalizeEvents } = await import(pathToFileURL(path.join(root, 'src/modules/simulation/telemetry/telemetry.mjs')).href);
    const events = normalizeEvents(state.value.platform.events);
    assert.equal(events.length, 3, 'duplicate event IDs are shown only once');
    assert.deepEqual(events.map(row => row.shortTime), ['17:04:01', '17:04:02', '17:04:03']);
    assert.equal(events[1].category, '安全');
    assert.equal(events[1].message, '测试事件：安全状态已记录');
    assert.equal(await page.locator('.sensor-event-timeline,[data-testid="sensor-event-timeline"]').count(), 0);
    results.push({ check: 'retired event strip stays absent; event normalization preserves timestamp order, deduplicated IDs, categories and details', passed: true });
    const emptyEvents = statusFixture(); emptyEvents.platform.events = []; state.push(emptyEvents);
    assert.deepEqual(normalizeEvents(emptyEvents.platform.events), []);
    assert.doesNotMatch(await panel.innerText(), /测试事件/);
    results.push({ check: 'empty event input stays empty without synthesizing messages', passed: true });

    state.push(statusFixture()); await wait(50);
    assert.equal(state.calls.filter(call => call.path === '/api/sensors/telemetry').length, 0, 'no telemetry polling is added');
    assert.equal(state.calls.filter(call => call.method !== 'GET').length, 0, 'viewing data never changes the world');
    assert.ok(state.lidarInitiators.length > 0);
    const origins = state.lidarInitiators.map(value => JSON.stringify(value));
    assert.ok(origins.every(value => value.includes('LidarViewport')), 'all full-frame LiDAR reads still originate from the preexisting viewport');
    results.push({ check: 'telemetry uses existing status WebSocket only; no telemetry poll, additional point-cloud consumer or mutating API call', passed: true });

    errors.push(...state.errors); unexpected.push(...state.unexpected);
    assert.deepEqual(errors, []); assert.deepEqual(unexpected, []);
    const report = { date: '2026-12-02', mode: 'isolated fixture; all API and app WebSocket requests intercepted; no live backend or CARLA connection',
      results, layouts, browserErrors: errors, unexpectedRequests: unexpected,
      apiCalls: state.calls.reduce((counts, row) => { const key = `${row.method} ${row.path}`; counts[key] = (counts[key] || 0) + 1; return counts; }, {}),
      lidarRequestOrigins: ['preexisting LidarViewport only'] };
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report, null, 2));
    await context.close();
  } finally { await browser?.close(); await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
