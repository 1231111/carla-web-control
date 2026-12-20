// Isolated browser regression. Every API and app WebSocket is mocked; no
// backend/CARLA session is contacted or changed. Run with Node from frontend/.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/connection-preservation-2026-12-02');
const base = 'http://127.0.0.1:5178';

const status = connected => ({ connected, current_map: 'Town10HD_Opt', maps: ['Town10HD_Opt', 'Town05_Opt'],
  phase: connected ? 'fixture connected' : 'fixture disconnected', camera_online: false, has_frame: false,
  ego: connected ? { id: 99, type: 'vehicle.tesla.model3', location: { x: 100, y: -6, z: 0 },
    rotation: { pitch: 0, yaw: 90, roll: 0 }, speed_mps: 0, speed_kmh: 0 } : null,
  actors: [], operation: null, operation_queue: { waiting: [], history: [] },
  runtime: { running: true, rpc_port_open: true }, platform: { events: [], entity_model_assets: [] },
  stream: { preset: 'balanced', width: 1280, height: 720, fps: 20 }, ai_loop: { enabled: false } });
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
function health(sequence, failures = 0, world = 'fixture-a') {
  return { source: 'local_connection_health', world_id: world, observed_at: Date.now() / 1000,
    rpc_observation_sequence: sequence, last_rpc_ok: failures === 0, consecutive_failures: failures,
    status: failures ? 'degraded' : 'healthy', connected: failures < 3, transport_open: true,
    rpc_age_ms: 12, frame_age_ms: 10 };
}
async function probe({ page, state }, sequence, failures, expected, world = 'fixture-a') {
  state.value.world_id = world;
  const previous = state.value.connection_health;
  if (previous?.world_id !== world || previous.rpc_observation_sequence !== sequence) {
    state.value.connection_health = health(sequence, failures, world);
  }
  // Duplicate probe, new business packet. Wait for that packet to render
  // before checking that the RPC failure count didn't advance again.
  const age = ++state.deliveries;
  state.value.status_freshness = { state: 'live', age_ms: age };
  state.sockets.at(-1).send(JSON.stringify({ type: 'state', status: state.value }));
  const badge = page.locator('.topbar-status .conn');
  await page.waitForFunction(({ sequence, failures, expected, age }) => {
    const el = document.querySelector('.topbar-status .conn');
    return el && el.classList.contains(expected) && el.title.includes('连续失败 ' + failures + '/3') &&
      el.title.includes('观测序号 ' + sequence + '\n') && el.title.includes('业务快照状态：live，年龄 ' + age + ' ms');
  }, { sequence, failures, expected, age });
  assert.equal(await badge.count(), 1);
  assert.equal(state.calls.filter(row => row.method !== 'GET').length, 0);
}

async function setup(context, { initialConnected = true, delayStatus = false, delayConnect = false, freshness = null } = {}) {
  const page = await context.newPage();
  const state = { value: status(initialConnected), calls: [], sockets: [], unexpected: [], errors: [], statusReads: 0,
    releaseStatus: null, releaseConnect: null, deliveries: 0 };
  if (freshness) state.value.status_freshness = freshness;
  const statusGate = delayStatus ? new Promise(resolve => { state.releaseStatus = resolve; }) : Promise.resolve();
  const connectGate = delayConnect ? new Promise(resolve => { state.releaseConnect = resolve; }) : Promise.resolve();
  page.on('pageerror', error => state.errors.push(error.message));
  await page.routeWebSocket('**/ws', socket => { state.sockets.push(socket); socket.onMessage(() => {}); });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.pathname.startsWith('/api/')) {
      const row = { method: request.method(), path: url.pathname };
      if (request.postData()) row.body = request.postDataJSON();
      state.calls.push(row);
      if (url.pathname === '/api/status') {
        state.statusReads++; await statusGate;
        return route.fulfill({ json: state.value });
      }
      if (url.pathname === '/api/connect' && request.method() === 'POST') {
        await connectGate; state.value = { ...status(true), world_id: 'fixture-a', connection_health: health(1) };
        return route.fulfill({ json: { ok: true, connected: true } });
      }
      if (url.pathname === '/api/scenario/run' && request.method() === 'POST') {
        return route.fulfill({ json: { accepted: true, operation: { id: 'fixture-explicit-scenario', status: 'queued', detail: 'fixture explicit scenario only' } } });
      }
      if (url.pathname === '/api/lidar') return route.fulfill({ json: { ok: false, points: [], error: '隔离测试不采集点云' } });
      if (url.pathname === '/api/lidar/road') return route.fulfill({ json: { ok: false, error: '隔离测试不查询真实地图', surfaces: [] } });
      if (url.pathname.startsWith('/api/camera.')) return route.fulfill({ status: 404, contentType: 'text/plain', body: 'fixture media disabled' });
      state.unexpected.push(row); return route.fulfill({ status: 400, json: { ok: false, error: 'unexpected fixture request' } });
    }
    if (url.origin !== base) { state.unexpected.push({ path: request.url() }); return route.abort(); }
    return route.continue();
  });
  await page.goto(base, { waitUntil: 'domcontentloaded' });
  await page.locator('.topbar-brand strong').waitFor();
  state.posts = suffix => state.calls.filter(call => call.method === 'POST' && call.path === `/api/${suffix}`);
  return { page, state };
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const vite = await createServer({ root, configFile: false, plugins: [react()],
    server: { host: '127.0.0.1', port: 5178, strictPort: true, hmr: false } });
  let browser;
  const results = [], allErrors = [], unexpected = [];
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });

    const already = await setup(context, { initialConnected: true, delayStatus: true });
    await already.page.waitForFunction(() => document.querySelector('.topbar-status'));
    results.push({ check: 'application shell mounted before RPC health was supplied', passed: true });
    await wait(650);
    assert.equal(already.state.posts('connect').length, 0, 'unknown initial status must not connect before the first status response');
    assert.equal(already.state.posts('scenario/run').length, 0);
    const firstStatus = already.page.waitForResponse(response => new URL(response.url()).pathname === '/api/status');
    already.state.releaseStatus();
    await (await firstStatus).finished();
    await already.page.locator('.runtime-card.online').waitFor({ state: 'attached' });
    await already.page.locator('.topbar-status .conn.pending').waitFor();
    assert.equal(await already.page.locator('.topbar-status .conn.online').count(), 0);
    await probe(already, 1, 0, 'online');
    await probe(already, 2, 1, 'online');
    await probe(already, 2, 1, 'online');
    await probe(already, 2, 1, 'online');
    await probe(already, 3, 2, 'online');
    await probe(already, 4, 3, 'degraded');
    await probe(already, 5, 0, 'online');
    await probe(already, 1, 1, 'pending', 'fixture-b');
    await probe(already, 2, 0, 'online', 'fixture-b');
    results.push({ check: 'connected alone stays pending; unique RPC observations, duplicate delivery, third failure, recovery and world reset preserve the scene', passed: true });
    await wait(500);
    assert.equal(already.state.posts('connect').length, 0);
    assert.equal(already.state.posts('scenario/run').length, 0);
    results.push({ check: 'delayed first status and already-connected world issue no connection or scenario POST', passed: true });
    await already.page.reload({ waitUntil: 'domcontentloaded' });
    await already.page.locator('.topbar-status .conn.online').waitFor();
    await wait(500);
    assert.equal(already.state.posts('connect').length, 0);
    assert.equal(already.state.posts('scenario/run').length, 0);
    results.push({ check: 'page reload of an existing connected world preserves map/ego without recreating the scene', passed: true });

    const socketCount = already.state.sockets.length;
    await already.page.locator('.menu-toggle').click();
    await already.page.locator('.realtime-meta').getByText('已连接', { exact: true }).waitFor();
    already.state.sockets.at(-1).close({ code: 1011, reason: 'fixture socket reconnect' });
    await already.page.locator('.realtime-meta').getByText('重连中', { exact: true }).waitFor();
    assert.match(await already.page.locator('.topbar-status .conn.online').getAttribute('title'), /数据通道暂未恢复/);
    const deadline = Date.now() + 4000;
    while (Date.now() < deadline && already.state.sockets.length <= socketCount) await wait(30);
    assert.ok(already.state.sockets.length > socketCount, 'app status socket should reconnect');
    already.state.sockets.at(-1).send(JSON.stringify({ type: 'state', status: already.state.value }));
    await wait(450);
    assert.equal(already.state.posts('connect').length, 0);
    assert.equal(already.state.posts('scenario/run').length, 0);
    results.push({ check: 'status WebSocket disconnect/reconnect does not issue scene generation or redundant connect', passed: true });
    allErrors.push(...already.state.errors); unexpected.push(...already.state.unexpected);
    await already.page.close();

    const stale = await setup(context, { initialConnected: false, freshness: { state: 'stale', age_ms: 9000 } });
    await stale.page.locator('.topbar-status .conn.pending[title*="业务快照状态：stale"]').waitFor();
    await wait(500);
    assert.equal(stale.state.posts('connect').length, 0, 'an old disconnected observation is not permission to reconnect');
    assert.equal(stale.state.posts('scenario/run').length, 0);
    const live = status(true); live.status_freshness = { state: 'live', age_ms: 2500 };
    live.connection_health = health(1);
    stale.state.sockets.at(-1).send(JSON.stringify({ type: 'state', status: live }));
    await stale.page.locator('.topbar-status .conn.online').waitFor();
    const { connectionObservation } = await import(pathToFileURL(path.join(root, 'src/modules/simulation/telemetry/connectionHealth.mjs')).href);
    assert.equal(connectionObservation(live, 499).className, 'online');
    assert.equal(connectionObservation(live, 500).className, 'degraded');
    await stale.page.waitForFunction(() => {
      const title = document.querySelector('.topbar-status .conn.online')?.title;
      return Number(/RPC观测年龄 ([\d.]+)/.exec(title)?.[1]) >= 500;
    }, null, { timeout: 2000 });
    assert.equal(stale.state.posts('connect').length, 0);
    assert.equal(stale.state.posts('scenario/run').length, 0);
    results.push({ check: 'stale cache never triggers reconnect; business snapshot expires at 3s, independent RPC badge ages without inventing failures', passed: true });
    allErrors.push(...stale.state.errors); unexpected.push(...stale.state.unexpected);
    await stale.page.close();

    const waiting = await setup(context, { initialConnected: null, freshness: { state: 'waiting', age_ms: null } });
    await waiting.page.locator('.topbar-status .conn.pending').waitFor();
    await wait(350);
    assert.equal(waiting.state.posts('connect').length, 0);
    assert.equal(waiting.state.posts('scenario/run').length, 0);
    results.push({ check: 'collector first-result waiting stays unknown and cannot trigger automatic scene or connection work', passed: true });
    allErrors.push(...waiting.state.errors); unexpected.push(...waiting.state.unexpected);
    await waiting.page.close();

    const disconnected = await setup(context, { initialConnected: false, delayConnect: true });
    const connectDeadline = Date.now() + 4000;
    while (Date.now() < connectDeadline && disconnected.state.posts('connect').length < 1) await wait(20);
    assert.equal(disconnected.state.posts('connect').length, 1);
    // Force several DOM clicks while the automatic request is pending. A ref
    // guard must coalesce all in-flight connections before any status arrives.
    await disconnected.page.locator('.menu-toggle').click();
    const connectButton = disconnected.page.locator('.control-panel.open').getByRole('button', { name: '连接', exact: true });
    await connectButton.evaluate(button => { button.click(); button.click(); button.click(); });
    await wait(250);
    assert.equal(disconnected.state.posts('connect').length, 1, 'concurrent manual and automatic clicks must share one in-flight request');
    assert.equal(disconnected.state.posts('scenario/run').length, 0);
    disconnected.state.releaseConnect();
    await disconnected.page.locator('.topbar-status .conn.online').waitFor();
    await wait(500);
    assert.equal(disconnected.state.posts('connect').length, 1);
    assert.equal(disconnected.state.posts('scenario/run').length, 0);
    results.push({ check: 'initial disconnected status triggers exactly one connect; duplicate pending clicks create no scene', passed: true });

    const beforeManual = disconnected.state.posts('connect').length;
    await connectButton.click();
    await wait(400);
    assert.ok(disconnected.state.posts('connect').length <= beforeManual + 1);
    assert.equal(disconnected.state.posts('scenario/run').length, 0);
    results.push({ check: 'manual connect while connected remains connection-only and preserves the scene', passed: true,
      redundantConnectionPosts: disconnected.state.posts('connect').length - beforeManual });

    await disconnected.page.locator('.panel-tabs').getByRole('button', { name: '场景', exact: true }).click();
    await disconnected.page.getByRole('button', { name: '加入队列并生成场景', exact: true }).click();
    const scenarioDeadline = Date.now() + 1000;
    while (Date.now() < scenarioDeadline && disconnected.state.posts('scenario/run').length < 1) await wait(20);
    assert.equal(disconnected.state.posts('scenario/run').length, 1);
    assert.equal(disconnected.state.posts('scenario/run')[0].body.map_name, 'Town10HD_Opt');
    results.push({ check: 'explicit scene generation remains available and is the sole scenario POST', passed: true });
    await disconnected.page.evaluate(() => {
      const label = document.createElement('div'); label.textContent = '隔离连接回归 · API / WebSocket 全部为测试数据 · 未连接 CARLA';
      Object.assign(label.style, { position: 'fixed', top: '50px', left: '12px', padding: '8px 12px', zIndex: 9999, background: '#673e15', color: '#ffe2a3', font: '14px sans-serif' });
      document.body.appendChild(label);
    });
    await disconnected.page.screenshot({ path: path.join(output, 'connection-preservation-fixture.png') });
    allErrors.push(...disconnected.state.errors); unexpected.push(...disconnected.state.unexpected);
    assert.deepEqual(allErrors, []); assert.deepEqual(unexpected, []);
    const report = { date: '2026-12-02', mode: 'isolated browser fixture; all API and app WebSocket requests mocked; no backend/CARLA connection',
      results, browserErrors: allErrors, unexpectedRequests: unexpected };
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify(report, null, 2));
    await context.close();
  } finally {
    await browser?.close(); await vite.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
