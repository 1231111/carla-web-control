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

async function setup(context, { initialConnected = true, delayStatus = false, delayConnect = false, freshness = null } = {}) {
  const page = await context.newPage();
  const state = { value: status(initialConnected), calls: [], sockets: [], unexpected: [], errors: [], statusReads: 0,
    releaseStatus: null, releaseConnect: null };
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
        await connectGate; state.value = status(true);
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
    await wait(650);
    assert.equal(already.state.posts('connect').length, 0, 'unknown initial status must not connect before the first status response');
    assert.equal(already.state.posts('scenario/run').length, 0);
    already.state.releaseStatus();
    await already.page.locator('.topbar-status .conn.online').waitFor();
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
    already.state.sockets.at(-1).close({ code: 1011, reason: 'fixture socket reconnect' });
    await already.page.waitForFunction(() => document.querySelector('.topbar-status')?.textContent.includes('重连中'));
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
    await stale.page.locator('.topbar-status .conn.degraded').waitFor();
    await wait(500);
    assert.equal(stale.state.posts('connect').length, 0, 'an old disconnected observation is not permission to reconnect');
    assert.equal(stale.state.posts('scenario/run').length, 0);
    const live = status(true); live.status_freshness = { state: 'live', age_ms: 2500 };
    stale.state.sockets.at(-1).send(JSON.stringify({ type: 'state', status: live }));
    await stale.page.locator('.topbar-status .conn.online').waitFor();
    await stale.page.locator('.topbar-status .conn.degraded').waitFor({ timeout: 2000 });
    assert.equal(stale.state.posts('connect').length, 0);
    assert.equal(stale.state.posts('scenario/run').length, 0);
    results.push({ check: 'stale cache never triggers reconnect; frozen fresh observation ages locally without claiming online', passed: true });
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
    await disconnected.page.locator('button[title="连接 CARLA"]').evaluate(button => { button.click(); button.click(); button.click(); });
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
    await disconnected.page.locator('button[title="连接 CARLA"]').click();
    await wait(400);
    assert.ok(disconnected.state.posts('connect').length <= beforeManual + 1);
    assert.equal(disconnected.state.posts('scenario/run').length, 0);
    results.push({ check: 'manual connect while connected remains connection-only and preserves the scene', passed: true,
      redundantConnectionPosts: disconnected.state.posts('connect').length - beforeManual });

    await disconnected.page.locator('button[title="展开功能菜单"]').click();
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
