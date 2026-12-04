// Full-app isolated fixtures. Every API and app WS is intercepted; no CARLA.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const root = path.resolve(__dirname, '..'), base = 'http://127.0.0.1:5196';
const branding = process.argv.includes('--branding');
const delayCheck = process.argv.includes('--delay');
const output = path.resolve(root, delayCheck ? '../docs/verification/update-delay-2026-12-03' : branding ? '../docs/verification/neutral-ui-2026-12-03' : '../docs/verification/readable-sensors-2026-12-03');
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const jpeg = fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/input.jpg'));
  const inference = JSON.parse(fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/inference.json')));
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()], cacheDir: path.join(os.tmpdir(), 'aistar-readable-sensors-vite-cache'),
    server: { host: '127.0.0.1', port: 5196, strictPort: true, hmr: false } });
  let browser, timer;
  const sockets = [], checks = [], layouts = [], errors = [], calls = [];
  const state = { active: true, world: 'fixture-a', generation: 1, camera: 32, ego: 26, frame: 1000,
    count: 126842, animate: false, waiting: false, fault: false, freeze: null, detection: null, health: 'healthy', healthSequence: 1, healthFailures: 0, lastRpcOk: true, delayVaryAt: null };
  function sensor(kind, values, config = {}) {
    return { status: state.waiting ? 'waiting' : state.fault ? 'fault' : 'live', source: kind === 'ultrasonic' ? 'carla_ray_cast' : 'carla',
      received_at: state.freeze ?? Date.now() / 1000, age_ms: state.freeze ? (Date.now() / 1000 - state.freeze) * 1000 : state.delayVaryAt ? (Date.now() - state.delayVaryAt) / 5 + 10 : 10,
      sensor_id: ({ lidar: 28, camera: state.camera, radar: 29, gnss: 30, imu: 31 })[kind] ?? null,
      parent_id: state.ego, generation: state.generation, frame: state.frame, measurement_time: 30,
      measured_hz: config.configured_hz || 10, config, values };
  }
  function world() { return { connected: true, current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt'], world_id: state.world,
    status_freshness: { state: 'live', age_ms: 10 }, camera_online: false, has_frame: false,
    ego: { id: state.ego, speed_kmh: 12.34, location: { x: 99, y: -6, z: 0 }, rotation: { yaw: 90.39 } },
    actors: [], runtime: { running: true, rpc_port_open: true }, camera_geometry: { camera_id: state.camera },
    ...(branding ? { maps: ['Town10HD_Opt', 'Carla/Maps/TownTest'], phase: 'CARLA raw phase', last_error: 'Carla dynamic connection error',
      operation: { detail: 'cArLa raw operation', name: 'CARLA operation', status: 'completed' } } : {}),
    platform: { events: [], entity_model_assets: [{ id: 'raw-asset', entity_type: 'pedestrian', name: 'CARLA custom asset', blueprint_id: 'carla.raw.blueprint' }] },
    stream: { preset: '2k' }, operation_queue: { history: [], waiting: [] } }; }
  function send() {
    if (state.animate) state.count++;
    state.frame++;
    const now = Date.now() / 1000;
    const data = { received_at: now, sensors: {
      lidar: sensor('lidar', { point_count: state.count, histogram: { metric: 'range_m', source: 'sampled_returns', min: 0, max: 80, bins: [2, 5, 8, 17, 28, 35, 50, 38, 22, 16, 9, 6, 4, 3, 1, 0] } }, { channels: 128, range_m: 80, rotation_hz: 10 }),
      camera: sensor('camera', { width: 2560, height: 1440 }, { configured_hz: 15, fov_deg: 90 }),
      radar: sensor('radar', { detection_count: 168, returns: [{ depth_m: 8.9, velocity_mps: 0 }, { depth_m: 8.2, velocity_mps: 0 }, { depth_m: 10.8, velocity_mps: -.2 }] }, { configured_hz: 20 }),
      gnss: sensor('gnss', { longitude_deg: .000893, latitude_deg: -.000057, altitude_m: 2 }, { configured_hz: 20 }),
      imu: sensor('imu', { accelerometer_mps2: { x: -1.234, y: 0, z: 9.81 }, gyroscope_radps: { x: 0, y: 0, z: 0 }, compass_rad: Math.PI }, { configured_hz: 20 }),
      ultrasonic: sensor('ultrasonic', { readings: { FL: { status: 'hit', distance_m: 1.25 }, FC: { status: 'clear' }, FR: { status: 'below_min_range', distance_m: .1 }, RL: { status: 'clear' }, RC: { status: 'clear' }, RR: { status: 'hit', distance_m: 2.78 } }, scan_duration_ms: 170 }, { configured_hz: 5, model: 'geometric_proximity_approximation', range_m: 5, min_range_m: .2 })
    } };
    state.detection = { status: state.waiting ? 'waiting' : 'live', source: 'onnx', model: inference.model, received_at: now, age_ms: 10,
      image_frame: state.frame, measurement_time: 30, camera_id: state.camera, parent_id: state.ego, generation: state.generation,
      image_width: 2560, image_height: 1440, preview_width: 2560, preview_height: 1440, configured_hz: 5,
      inference_ms: 77, measured_hz: 4.2, detections: inference.detections, preview_available: true, preview_frame: state.frame };
    const value = world();
    const vehicle = { connected: !state.waiting, world_id: state.world, ego: state.waiting ? null : value.ego,
      status_freshness: { state: state.waiting ? 'waiting' : state.freeze ? 'stale' : 'live', sequence: state.waiting ? 0 : state.frame,
        updated_at: state.waiting ? null : now, age_ms: state.waiting ? null : state.freeze ? 4000 : 10 } };
    for (const socket of sockets) {
      socket.send(JSON.stringify({ type: 'state', status: value }));
      socket.send(JSON.stringify({ type: 'sensor_telemetry', sensor_telemetry: data, camera_detection: state.detection, vehicle_status: vehicle,
        engine_health: { source: 'local_connection_health', world_id: state.world, observed_at: now,
          status: state.health, connected: true, transport_open: true, rpc_age_ms: 10, frame_age_ms: 10,
          rpc_observation_sequence: state.healthSequence, last_rpc_ok: state.lastRpcOk, consecutive_failures: state.healthFailures, failure_threshold: 3 },
        sensor_session: { active: state.active, world_id: state.world, ego_id: state.ego, camera_id: state.camera } }));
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
        calls.push({ method: req.method(), path: url.pathname });
        if (url.pathname === '/api/status') return route.fulfill({ json: world() });
        if (url.pathname.startsWith('/api/lidar')) return route.fulfill({ json: { ok: false, points: [], surfaces: [], error: 'isolated fixture' } });
        if (url.pathname === '/api/camera/detection/frame.jpg') return route.fulfill({ contentType: 'image/jpeg', body: jpeg,
          headers: { 'X-AIStar-Detection': Buffer.from(JSON.stringify(state.detection)).toString('base64') } });
        return route.fulfill({ status: 404, body: 'isolated fixture camera' });
      }
      return url.origin === base ? route.continue() : route.abort();
    });
    await page.goto(base, { waitUntil: 'domcontentloaded' });
    await page.locator('.sensor-telemetry-panel').waitFor();
    await page.evaluate(() => {
      const banner = document.createElement('div'); banner.textContent = '隔离回归：六卡/HUD/时刻为夹具，图像取自保存单帧验证；未连接当前仿真引擎';
      Object.assign(banner.style, { position: 'fixed', top: '144px', left: '12px', zIndex: 9999, padding: '7px 10px', background: '#633e17', color: '#ffe3a7', font: '12px Microsoft YaHei' });
      document.body.appendChild(banner);
    });
    const panel = page.locator('.sensor-telemetry-panel'), lidar = panel.locator('[data-sensor="lidar"]');
    if (delayCheck) {
      assert.equal(await lidar.locator('.sensor-delay-badge b').innerText(), '--');
      assert.equal(await panel.locator('.sensor-status-live,.sensor-status-delayed,.sensor-status-stale').count(), 0);
    }
    send(); timer = setInterval(send, 100);
    await lidar.getByText('126,842', { exact: true }).waitFor();
    const delaySamples = [];
    if (delayCheck) {
      state.delayVaryAt = Date.now();
      const observed = await page.evaluate(async () => {
        const badge = document.querySelector('[data-sensor="lidar"] .sensor-delay-badge');
        const rows = [], styles = new Set(), start = performance.now(); let previous = badge.textContent;
        while (performance.now() - start < 7200) {
          await new Promise(resolve => setTimeout(resolve, 100));
          const style = getComputedStyle(badge); styles.add(`${badge.className}:${style.color}`);
          if (badge.textContent !== previous) { rows.push({ at: performance.now(), value: badge.textContent }); previous = badge.textContent; }
        }
        return { rows, styles: [...styles] };
      });
      delaySamples.push(...observed.rows);
      assert.equal(observed.styles.length, 1); assert.ok(delaySamples.length >= 2 && delaySamples.length <= 3);
      for (let index = 1; index < delaySamples.length; index++) assert.ok(delaySamples[index].at - delaySamples[index - 1].at >= 2800 && delaySamples[index].at - delaySamples[index - 1].at <= 3500);
      assert.doesNotMatch(await panel.innerText(), /更新中|已停止更新|检测更新|保留末次/);
      assert.match(await lidar.locator('.sensor-delay-badge').getAttribute('title'), /后端接收至页面.*不是完整.*端到端/);
      checks.push({ check: 'neutral delay badge never switches class/color while 100ms input becomes visible changes every 3s; first empty is -- and tooltip states measurable boundary', passed: true });
      state.delayVaryAt = null;
    }
    assert.equal(await panel.locator('[data-sensor]').count(), 6);
    assert.equal(await page.locator('.sensor-event-timeline,.bottombar,.sensor-card-footer,.sensor-telemetry-clock,.camera-detection-preview').count(), 0);
    assert.doesNotMatch(await panel.innerText(), /后端接收|仿真.*s.*帧|检测帧/);
    assert.match(await panel.locator('[data-sensor="gnss"] .sensor-capability-note').getAttribute('title'), /lat_0=0.*lon_0=0/);
    checks.push({ check: 'six compact cards restored without timeline/footer/age/frame rows; GNSS map reference explained', passed: true });
    const brandingScans = [];
    if (branding) {
      const scan = async label => {
        const found = await page.evaluate(() => {
          const matches = [], expression = /carla/i;
          if (expression.test(document.title)) matches.push({ field: 'document.title', value: document.title });
          if (expression.test(document.body.innerText)) matches.push({ field: 'body.innerText', value: document.body.innerText });
          for (const node of document.querySelectorAll('[title],[aria-label],[aria-description],[alt],[placeholder],svg title')) {
            for (const name of ['title', 'aria-label', 'aria-description', 'alt', 'placeholder']) {
              const value = node.getAttribute(name); if (value && expression.test(value)) matches.push({ field: name, value });
            }
            if (node.tagName.toLowerCase() === 'title' && expression.test(node.textContent)) matches.push({ field: 'svg.title', value: node.textContent });
          }
          return matches;
        });
        brandingScans.push({ label, found }); assert.deepEqual(found, [], `${label}: ${JSON.stringify(found)}`);
      };
      await scan('main');
      await page.locator('.menu-toggle').click();
      for (const key of ['runtime', 'scene', 'ai', 'drive', 'sensor', 'task']) {
        const index = ({ runtime: 0, scene: 1, ai: 2, drive: 3, sensor: 4, task: 5 })[key];
        // Existing floating menu overlaps the last tabs; this read-only text
        // scan invokes the tab itself and does not test pointer hit targets.
        await page.locator('.panel-tabs > button').nth(index).evaluate(node => node.click()); await wait(100); await scan(key);
        if (key === 'scene') {
          const option = page.locator('option[value="Carla/Maps/TownTest"]');
          assert.equal(await option.count(), 1); assert.equal(await option.getAttribute('value'), 'Carla/Maps/TownTest');
          assert.equal(await option.innerText(), '仿真引擎/Maps/TownTest');
        }
      }
      await page.locator('.menu-toggle').click();
      checks.push({ check: 'all six functional panels and main page contain zero engine brand in visible text/title/aria/alt/placeholder, while raw map option value is preserved', passed: true });
    }
    for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
      await page.setViewportSize(viewport); await wait(200);
      const layout = await page.evaluate(() => {
        const rect = selector => { const r = document.querySelector(selector).getBoundingClientRect(); return { width: r.width, height: r.height, top: r.top, bottom: r.bottom }; };
        return { viewport: { width: innerWidth, height: innerHeight }, document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
          panel: rect('.sensor-telemetry-panel'), stage: rect('.dual-stage'), hud: rect('.hud-vehicle-metrics'),
          hudBackground: getComputedStyle(document.querySelector('.hud-vehicle-metrics')).backgroundColor,
          clipped: [...document.querySelectorAll('.sensor-card-body')].filter(node => node.scrollHeight > node.clientHeight + 1)
            .map(node => ({ sensor: node.closest('[data-sensor]').dataset.sensor, scroll: node.scrollHeight, client: node.clientHeight, text: node.innerText })) };
      });
      assert.equal(layout.document.width, viewport.width); assert.equal(layout.document.height, viewport.height);
      assert.ok(layout.panel.height >= 190 && layout.panel.height <= 205); assert.equal(layout.panel.bottom, viewport.height);
      assert.ok(layout.stage.height > layout.panel.height * 2); assert.deepEqual(layout.clipped, [], JSON.stringify(layout.clipped));
      assert.ok(layout.hud.width < (viewport.width === 1920 ? 255 : 225), JSON.stringify(layout.hud));
      assert.ok(layout.hud.height < 52);
      layouts.push(layout); await page.screenshot({ path: path.join(output, `readable-sensors-${viewport.width}x${viewport.height}-fixture.png`) });
    }
    checks.push({ check: '1920/1366 six-column cards occupy 205px without clipping or page overflow; viewports remain largest', passed: true });
    const topbarPositions = () => page.locator('.topbar-status > span').evaluateAll(nodes => nodes.map(node => {
      const box = node.getBoundingClientRect(); return { x: box.x, width: box.width, height: box.height };
    }));
    const topbarBefore = await topbarPositions();
    for (const failures of [1, 2]) {
      state.health = 'degraded'; state.healthFailures = failures; state.lastRpcOk = false; state.healthSequence++;
      send(); await wait(160);
      assert.match(await page.locator('.conn').innerText(), /已连接仿真引擎/);
      assert.deepEqual(await topbarPositions(), topbarBefore);
    }
    await wait(1100); // More timer ticks and duplicate fast packets are not new failures.
    assert.match(await page.locator('.conn').innerText(), /已连接仿真引擎/);
    state.healthFailures = 3; state.healthSequence++; send(); await wait(160);
    assert.match(await page.locator('.conn').innerText(), /连接异常/);
    assert.deepEqual(await topbarPositions(), topbarBefore);
    state.health = 'healthy'; state.healthFailures = 0; state.lastRpcOk = true; state.healthSequence++; send(); await wait(160);
    assert.match(await page.locator('.conn').innerText(), /已连接仿真引擎/);
    assert.deepEqual(await topbarPositions(), topbarBefore);
    assert.equal(await page.locator('.conn').evaluate(node => node.getBoundingClientRect().width), 136);
    checks.push({ check: 'one/two real RPC failures and duplicate packets retain connection, third fails, success recovers; 136px badge/map/video positions remain fixed', passed: true });
    state.animate = true;
    const samples = await page.evaluate(async () => {
      const node = document.querySelector('[data-sensor="lidar"] .sensor-primary-value strong');
      const rows = []; let previous = node.textContent; const started = performance.now();
      while (performance.now() - started < 2700) {
        await new Promise(resolve => setTimeout(resolve, 50));
        if (node.textContent !== previous) { rows.push(performance.now()); previous = node.textContent; }
      }
      return rows;
    });
    state.animate = false;
    assert.ok(samples.length >= 2 && samples.length <= 3, `unexpected 1s samples: ${JSON.stringify(samples)}`);
    for (let i = 1; i < samples.length; i++) assert.ok(samples[i] - samples[i - 1] > 800 && samples[i] - samples[i - 1] < 1300);
    checks.push({ check: '100ms source messages produce readable numeric changes at 1s cadence', passed: true });
    await wait(1100); const before = await lidar.locator('.sensor-primary-value strong').innerText();
    const readoutPositions = () => panel.locator('[data-sensor]').evaluateAll(cards => cards.map(card => {
      const data = card.querySelector('.sensor-data-row strong,.sensor-proximity-readings strong');
      const bounds = data.getBoundingClientRect(), status = card.querySelector('.sensor-status').getBoundingClientRect();
      return { key: card.dataset.sensor, x: bounds.x, y: bounds.y, statusWidth: status.width, statusHeight: status.height };
    }));
    const normalPositions = await readoutPositions();
    state.freeze = Date.now() / 1000; await wait(1750);
    assert.equal(await lidar.getAttribute('data-status'), 'stale');
    assert.equal(await lidar.locator('.sensor-primary-value strong').innerText(), before);
    assert.match(await lidar.getAttribute('title'), /保留末次值/);
    assert.equal(await lidar.locator('.sensor-retained-note').innerText(), '');
    assert.match(await page.locator('.driving-retained-status').innerText(), /保留末次值/);
    assert.deepEqual(await page.locator('.sensor-card-body').evaluateAll(nodes => nodes.filter(node => node.scrollHeight > node.clientHeight + 1).map(node => node.closest('[data-sensor]').dataset.sensor)), []);
    assert.deepEqual(await readoutPositions(), normalPositions);
    checks.push({ check: 'raw stale state and last-value retention remain truthful in hover diagnostics while visible badge stays neutral', passed: true });
    state.fault = true; send(); await wait(160);
    assert.equal(await lidar.getAttribute('data-status'), 'fault');
    assert.equal(await lidar.locator('.sensor-primary-value strong').innerText(), before);
    assert.deepEqual(await readoutPositions(), normalPositions);
    state.active = false; send(); await wait(160);
    assert.equal(await lidar.getAttribute('data-status'), 'not_connected');
    assert.equal(await lidar.locator('.sensor-primary-value strong').innerText(), before);
    assert.deepEqual(await readoutPositions(), normalPositions);
    assert.match(await page.locator('.driving-retained-status').innerText(), /连接中断/);
    if (branding) {
      const brandLeaks = await panel.locator('[title]').evaluateAll(nodes => nodes.map(node => node.title).filter(value => /carla/i.test(value)));
      assert.deepEqual(brandLeaks, []);
    }
    checks.push({ check: 'fault and same-source disconnection preserve real values without claiming live', passed: true });
    state.active = true; state.fault = false; state.freeze = null; state.world = 'fixture-b'; state.generation++; state.camera = 132; state.ego = 99; state.waiting = true; send(); await wait(160);
    assert.equal(await lidar.locator('.sensor-primary-value').count(), 0);
    assert.equal(await lidar.locator('.sensor-retained-note').getAttribute('aria-hidden'), 'true');
    if (delayCheck) assert.equal(await lidar.locator('.sensor-delay-badge b').innerText(), '--');
    assert.match(await page.locator('[data-driving-metric="speed"]').innerText(), /--/);
    checks.push({ check: 'explicit world/ego/generation replacement clears previous-source numbers before first new measurement', passed: true });
    state.waiting = false; send(); await wait(1100);
    await lidar.locator('.sensor-primary-value').waitFor();
    await panel.getByRole('button', { name: '收起', exact: true }).click();
    assert.equal(await panel.locator('[data-sensor]').count(), 0);
    await panel.getByRole('button', { name: '展开', exact: true }).click();
    assert.equal(await panel.locator('[data-sensor]').count(), 6);
    checks.push({ check: 'collapse/reopen restores all six cards and recovers viewport space', passed: true });
    assert.deepEqual(errors, []); assert.equal(calls.filter(row => row.method !== 'GET').length, 0);
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify({ mode: 'isolated fixtures, no live backend/engine; genuine saved image pixels unchanged', brandingScans, checks, layouts, samples, delaySamples, errors, calls }, null, 2));
    console.log(JSON.stringify({ checks, layouts, samples, errors, mutations: 0 }, null, 2));
  } finally { clearInterval(timer); await browser?.close(); await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
