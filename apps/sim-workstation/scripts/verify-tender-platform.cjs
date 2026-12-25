// Browser checks for isolated Vue and CARLA management with temporary business records.
const assert = require('node:assert/strict');
const { randomBytes, createHash } = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const http = require('node:http');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const workspace = path.resolve(__dirname, '../../..');
const appRoot = path.join(workspace, 'apps/sim-workstation');
const output = process.env.AW_HIL_TENDER_OUTPUT || fs.mkdtempSync(path.join(os.tmpdir(), 'aw-hil-tender-results-'));
const front = 'http://127.0.0.1:15173', back = 'http://127.0.0.1:18080';
const businessWrite = /^\/api\/v1\/(projects|resources|scenarios|test-plans|test-tasks)(?:\/|$)/;
// Keep expected destinations and rendered sections independent of the application router.
const pages = {
  '/': ['dashboard-view'],
  '/projects': ['projects-panel', '项目'],
  '/scenarios': ['scenarios-panel', '场景库'],
  '/vehicles': ['resources-panel', '车辆与环境', '/resource-library?tab=vehicle', '车辆'],
  '/sensors': ['resources-panel', '车辆与环境', '/resource-library?tab=sensor', '传感器'],
  '/environments': ['resources-panel', '车辆与环境', '/resource-library?tab=environment', '环境'],
  '/algorithms': ['algorithms-panel', '算法中心'],
  '/test-plans': ['plans-panel', '测试计划', '/tasks?tab=plans', '测试计划'],
  '/tasks': ['tasks-panel', '测试任务', '/tasks', '测试任务'],
  '/closed-loop': ['live-carla-controls', undefined, '/?panel=control'],
  '/cloud-control': ['cloud-control-view', '云控协同'],
  '/evaluation': ['evaluation-list-panel', '测评报告', '/reports?tab=results', '测评结果'],
  '/metrics': ['metrics-panel', '测评报告', '/reports?tab=metrics', '指标定义'],
  '/evaluation-rules': ['rules-panel', '测评报告', '/reports?tab=rules', '规则版本'],
  '/reports': ['evaluation-list-panel', '测评报告', '/reports', '测评结果'],
  '/data-center': ['data-center-catalog', '数据中心'],
  '/resources': ['monitoring-refresh', '资源'],
  '/system': ['system-actor', '系统'],
  '/requirements': ['tender-requirements-view', '能力注册表'],
  '/resource-library': ['resources-panel', '车辆与环境', '/resource-library', '全部'],
  '/simulation?view=lidar#monitor': ['bench-monitor', undefined, '/?view=lidar&panel=monitor#monitor'],
  '/sim-workstation': ['dashboard-view', undefined, '/'],
  '/scenario-editor': ['workstation'],
};
const operatorToken = randomBytes(32).toString('base64url');
// Exercise the export pipeline with an incomplete archived assessment only.
// No simulated vehicle data, Run, replay, measurements or passing verdict are created.
const exportFixture = {
  id: 'offline-export-fixture', runId: 'offline-missing-run', ruleVersion: 'offline-fixture',
  verdict: 'incomplete', createdAt: new Date().toISOString(), taskId: null,
  configNotes: ['离线导出测试样本，无实际运行或测评结论'], metrics: [],
  completeness: { runRecord: { status: 'missing', detail: 'Offline export fixture: no Run' } },
  counts: { passed: 0, failed: 0, inconclusive: 0 },
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitUntil(callback, message, timeout = 20000) {
  const start = Date.now(); let last;
  while (Date.now() - start < timeout) {
    try { const value = await callback(); if (value) return value; } catch (error) { last = error; }
    await sleep(120);
  }
  throw new Error(`${message}${last ? `: ${last.message}` : ''}`);
}
async function assertUnused(port) {
  const open = await new Promise(resolve => {
    const socket = net.connect({ host: '127.0.0.1', port });
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', () => resolve(false)); socket.setTimeout(800, () => { socket.destroy(); resolve(false); });
  });
  assert.equal(open, false, `Isolated port ${port} already in use; never reuse an unknown service`);
}
const processes = [], requests = [], mutations = [], forbidden = [], errors = [], checks = [], layouts = [], routeResults = [];
let phase = 'readonly-navigation', temporary, browser, activePage, unavailableGateway, logs = '';
function launch(executable, args, cwd, env) {
  const child = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', data => { logs += data.toString(); });
  child.stderr.on('data', data => { logs += data.toString(); });
  child.on('error', error => { logs += String(error); }); processes.push(child); return child;
}
async function api(route, options = {}) {
  assert.ok(route.startsWith('/api/v1/') && !route.includes('://'));
  const method = options.method || 'GET';
  if (method !== 'GET') {
    assert.equal(phase, 'isolated-carla-business');
    assert.match(route, businessWrite);
  }
  requests.push({ phase, via: 'node', method, path: route });
  const auth = method === 'POST' && route === '/api/v1/test-tasks'
    ? { 'X-AW-User': 'admin', Authorization: 'Bearer ' + operatorToken } : {};
  const response = await fetch(back + route, { ...options, redirect: 'error', headers: { 'Content-Type': 'application/json', ...auth, ...options.headers } });
  const envelope = await response.json();
  assert.equal(response.ok, true, `${method} ${route}: HTTP ${response.status} ${JSON.stringify(envelope)}`);
  assert.equal(envelope.code, 0, `${method} ${route}: ${JSON.stringify(envelope)}`);
  return envelope.data;
}
async function screenshot(page, name) { await page.screenshot({ path: path.join(output, name + '.png') }); }
async function checkLayout(page, pagePath, viewport) {
  const layout = await page.evaluate(() => ({
    width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth,
    scrollHeight: document.documentElement.scrollHeight,
    sidebar: (() => { const n = document.querySelector('.admin-sidebar'); return n ? { client: n.clientHeight, scroll: n.scrollHeight, top: n.scrollTop } : null; })(),
    title: document.querySelector('.page-title')?.textContent?.trim(),
  }));
  assert.ok(layout.scrollWidth <= viewport.width + 1, `${pagePath} document horizontally overflows at ${viewport.width}: ${layout.scrollWidth}`);
  assert.ok(layout.scrollHeight <= viewport.height + 1, `${pagePath} document vertically overflows at ${viewport.height}: ${layout.scrollHeight}`);
  layouts.push({ path: pagePath, ...layout }); return layout;
}
async function checkSection(page, route) {
  const [marker, title, , tab] = pages[route];
  await page.getByTestId(marker).waitFor();
  if (title) assert.equal(await page.locator('.page-title').textContent(), title, route);
  if (!tab) return;
  const tabs = page.locator('.page-content .el-tabs');
  assert.equal(await tabs.count(), 1, route);
  const items = tabs.getByRole('tab');
  const expected = marker === 'resources-panel' ? ['全部', '车辆', '传感器', '环境']
    : ['tasks-panel', 'plans-panel'].includes(marker) ? ['测试任务', '测试计划'] : ['测评结果', '指标定义', '规则版本'];
  assert.deepEqual(await items.allTextContents(), expected, route);
  assert.equal(await tabs.getByRole('tab', { selected: true }).textContent(), tab, route);
  if (marker === 'resources-panel') {
    assert.equal(await page.getByTestId('vehicle-readonly-note').count(), Number(tab === '车辆'));
    assert.equal(await page.getByTestId('resources-new').count(), Number(tab !== '车辆'));
  }
  for (const id of ['tasks-panel', 'plans-panel', 'evaluation-list-panel', 'metrics-panel', 'rules-panel']) {
    assert.equal(await page.getByTestId(id).count(), Number(id === marker), route + ' ' + id);
  }
  // Report actions and the task summary belong exclusively to the results tab.
  for (const id of ['evaluation-evaluate', 'evaluation-task-panel']) {
    assert.equal(await page.getByTestId(id).count(), Number(marker === 'evaluation-list-panel'), route + ' ' + id);
  }
  assert.equal(await page.getByTestId('data-center-overview').count(), 0);
  assert.equal(await page.getByText('数据总览', { exact: true }).count(), 0);
}
async function checkDestination(page, route) {
  const [, , destination = route] = pages[route];
  await page.waitForURL(front + destination);
  await checkSection(page, route);
  const standalone = route === '/scenario-editor';
  for (const id of ['admin-layout', 'admin-sidebar']) {
    assert.equal(await page.getByTestId(id).count(), Number(!standalone), route + ' ' + id);
  }
  if (standalone) await page.getByTestId('workstation').locator('canvas').first().waitFor();
  else if (destination.startsWith('/?') || destination === '/') await page.getByTestId('dashboard-view').waitFor();
}
async function go(page, route, reload = false) {
  const response = reload ? await page.reload({ waitUntil: 'domcontentloaded' })
    : await page.goto(front + route, { waitUntil: 'domcontentloaded' });
  assert.equal(response.status(), 200, route);
  await checkDestination(page, route);
}
async function startServices() {
  await assertUnused(15173); await assertUnused(18080);
  temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'aw-hil-tender-browser-'));
  const storage = Object.fromEntries(['SCENARIO', 'REPLAY', 'MANAGEMENT', 'EVALUATION', 'DATA_CENTER', 'CARLA_VERSION_STATE']
    .map(key => [`AW_HIL_${key}_DIR`, path.join(temporary, key.toLowerCase())]));
  if (!mountOnly) {
    const folder = path.join(storage.AW_HIL_EVALUATION_DIR, 'evaluations');
    fs.mkdirSync(folder, { recursive: true });
    fs.writeFileSync(path.join(folder, exportFixture.id + '.json'), JSON.stringify({
      format: 'aw-hil-evaluation-file', formatVersion: 1, kind: 'evaluations', record: exportFixture,
    }));
  }
  // Own the disconnected endpoint so an inherited gateway URL or an unrelated
  // process cannot forward either service to a real simulator.
  unavailableGateway = http.createServer((_request, response) => {
    response.writeHead(503, { 'Content-Type': 'application/json', Connection: 'close' });
    response.end(JSON.stringify({ status: 'unavailable' }));
  });
  unavailableGateway.on('upgrade', (_request, socket) => socket.destroy());
  await new Promise((resolve, reject) => {
    unavailableGateway.once('error', reject).listen(0, '127.0.0.1', resolve);
  });
  const gateway = `http://127.0.0.1:${unavailableGateway.address().port}`;
  const inherited = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^(AW_HIL_|VITE_)/i.test(key)));
  const env = { ...inherited, ...storage, AW_HIL_ADAPTER: 'carla', AW_HIL_CARLA_GATEWAY_URL: gateway,
    AW_HIL_ENABLE_FLEET: '0', AW_HIL_WORKSTATION_ORIGINS: front,
    AW_HIL_ENABLE_GATEWAY_EXECUTION: '0', AW_HIL_CARLA_EXECUTION_KEY: '',
    PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', VITE_BACKEND_URL: back };
  launch(path.join(workspace, '.venv312/Scripts/python.exe'), ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '18080'], path.join(workspace, 'modules/platform/services/platform-api'), {
    ...env, AW_HIL_RUN_IDENTITIES: JSON.stringify({ admin: { role: 'operator', sha256: createHash('sha256').update(operatorToken).digest('hex') } }),
  });
  launch(process.execPath, [path.join(appRoot, 'node_modules/vite/bin/vite.js'), '--config', 'vite.platform.config.ts',
    '--host', '127.0.0.1', '--port', '15173', '--strictPort'], appRoot, env);
  await waitUntil(async () => (await fetch(back + '/health')).ok && (await fetch(front)).ok, 'Isolated services failed to start', 30000);
  const engine = await api('/api/v1/engine/status');
  assert.equal(engine.adapter, 'carla-gateway');
  assert.equal(engine.connected, false);
  assert.equal(engine.runRecord, null);
  return storage;
}

async function checkReportDownloads(page) {
  await go(page, '/reports');
  await page.getByTestId('evaluation-list-panel').getByText(exportFixture.runId, { exact: true }).click();
  await page.getByTestId('evaluation-detail').filter({ hasText: exportFixture.configNotes[0] }).waitFor();
  for (const format of ['pdf', 'json']) {
    const [download] = await Promise.all([
      page.waitForEvent('download'), page.getByTestId('report-export-' + format).click(),
    ]);
    assert.equal(await download.failure(), null);
    assert.equal(path.extname(download.suggestedFilename()), '.' + format);
    const content = fs.readFileSync(await download.path());
    if (format === 'json') {
      const bundle = JSON.parse(content.toString('utf8'));
      assert.equal(bundle.format, 'aw-hil-data-export');
      assert.deepEqual(bundle.scope, { runId: exportFixture.runId });
      assert.equal(bundle.runs.length, 1);
      const [entry] = bundle.runs;
      assert.equal(entry.runId, exportFixture.runId);
      assert.deepEqual(entry.evaluations, [exportFixture]);
      assert.equal(entry.record, null);
      assert.equal(entry.history, null);
      assert.equal(entry.replaySummary, null);
    } else {
      const source = content.toString('latin1');
      assert.match(source, /^%PDF-/);
      assert.ok(source.includes('Run: ' + exportFixture.runId));
      assert.ok(source.includes('Verdict: incomplete'));
      assert.match(source, /%%EOF\s*$/);
    }
    checks.push({ check: 'Offline incomplete assessment downloaded through the real export API', format, bytes: content.length, passed: true });
  }
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const previousFailure = path.join(output, 'failure.json');
  if (fs.existsSync(previousFailure)) fs.renameSync(previousFailure, path.join(output, `prior-failure-${Date.now()}.json`));
  const previousScreen = path.join(output, 'failure-screen.png');
  if (fs.existsSync(previousScreen)) fs.renameSync(previousScreen, path.join(output, `prior-failure-screen-${Date.now()}.png`));
  const storage = await startServices();
  const initialProjects = await api('/api/v1/projects'); assert.equal(initialProjects.projects.length, 0);
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, acceptDownloads: true, serviceWorkers: 'block' });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), method = request.method();
    if (!['http:', 'https:'].includes(url.protocol)) return route.continue();
    if (![front, back].includes(url.origin)) { forbidden.push({ phase, url: request.url(), method }); return route.abort(); }
    if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/engine-api/')) requests.push({ phase, via: 'browser', method, path: url.pathname });
    if (!['GET', 'HEAD'].includes(method)) {
      mutations.push({ phase, url: request.url(), method });
      if (phase !== 'isolated-carla-business' || method !== 'POST' || url.pathname !== '/api/v1/data-center/exports') return route.abort();
    }
    return route.continue();
  });
  await context.addInitScript(() => {
    addEventListener('DOMContentLoaded', () => {
      const mark = document.createElement('span'); mark.textContent = '隔离验收环境 · CARLA 离线 · 临时业务数据';
      mark.style.cssText = 'position:fixed;right:14px;bottom:4px;z-index:9999;background:#573b17;color:#ffe1a8;padding:3px 7px;font:11px system-ui;pointer-events:none';
      document.body.appendChild(mark);
    });
  });
  const page = await context.newPage(); activePage = page;
  page.on('pageerror', error => errors.push({ phase, message: error.message }));
  const websocketWrites = [];
  page.on('websocket', socket => socket.on('framesent', frame => {
    if (socket.url().includes('/ws/v1/') || new URL(socket.url()).pathname === '/engine-ws') websocketWrites.push({ phase, url: socket.url(), payload: String(frame.payload).slice(0, 200) });
  }));
  console.log('Read-only navigation: merged routes, legacy bookmarks, standalone scene editor');
  for (const [route, [marker, title, destination = route, tab]] of Object.entries(pages)) {
    await go(page, route);
    await go(page, route, true);
    await checkLayout(page, route, { width: 1920, height: 1080 });
    routeResults.push({ route, destination, marker, title, tab, directStatus: 200, refresh: true });
    console.log('Read-only route passed: ' + route);
  }
  for (const [first, ...others] of [
    ['/resource-library', '/vehicles', '/sensors', '/environments', '/resource-library'],
    ['/tasks', '/test-plans', '/tasks'],
    ['/reports', '/metrics', '/evaluation-rules', '/evaluation'],
  ]) {
    await go(page, first);
    for (const route of others) {
      await page.getByRole('tab', { name: pages[route][3], exact: true }).click();
      await checkSection(page, route);
    }
  }
  assert.equal(mutations.length, 0, 'Opening/reloading pages must not connect, initialize or run the engine');
  assert.deepEqual(websocketWrites, []);
  const stillDisconnected = await api('/api/v1/engine/status'); assert.equal(stillDisconnected.connected, false); assert.equal(stillDisconnected.runRecord, null);
  checks.push({ check: 'Direct routes, reloads and tab changes only read state; no engine auto-connect/start or browser writes', passed: true });

  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, name] of [['/', 'dashboard'], ['/vehicles', 'vehicles'], ['/closed-loop', 'closed-loop-empty'], ['/requirements', 'requirements'], ['/data-center', 'data-center-empty']]) {
      await go(page, route); await checkLayout(page, route, viewport);
      await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
    const system = page.getByTestId('module-toggle-system');
    if (await system.getAttribute('aria-expanded') === 'false') await system.click();
    const last = page.getByTestId('nav-requirements'); await last.scrollIntoViewIfNeeded();
    assert.equal(await last.isVisible(), true);
    const reachable = await last.evaluate(link => {
      const bounds = link.closest('.admin-sidebar').getBoundingClientRect();
      const target = link.getBoundingClientRect();
      return target.top >= bounds.top - 1 && target.bottom <= bounds.bottom + 1;
    });
    assert.equal(reachable, true);
  }
  for (const route of Object.keys(pages)) {
    await go(page, route); await checkLayout(page, route, { width: 1366, height: 768 });
  }
  await go(page, '/requirements');
  const icons = await page.locator('.el-select__caret').evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().height));
  assert.ok(icons.length >= 3 && icons.every(height => height > 0 && height < 30), 'Element Plus base CSS must bound select icons');
  checks.push({ check: 'Required pages fit both desktop sizes with internal content/menu scrolling and reachable last navigation item', passed: true });

  await go(page, '/projects'); await page.getByTestId('projects-panel').getByText('暂无项目', { exact: true }).waitFor();
  await page.route('**/api/v1/projects', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ code: 503, message: '隔离验收：项目读取失败', data: null }) }));
  await page.getByTestId('projects-refresh').click();
  await page.getByTestId('projects-error').filter({ hasText: '隔离验收' }).waitFor();
  await screenshot(page, 'projects-error-1366x768');
  await page.unroute('**/api/v1/projects');
  await page.getByTestId('projects-refresh').click();
  await page.waitForFunction(() => !document.querySelector('[data-testid="projects-error"]'));
  await go(page, '/requirements');
  await page.getByRole('textbox', { name: '搜索技术需求' }).fill('不存在条款_QA_987654');
  await page.getByText('没有符合筛选条件的技术条款', { exact: true }).waitFor();
  await page.getByTestId('requirements-reset').click();
  await page.getByTestId('requirements-critical').check();
  await page.waitForFunction(() => [...document.querySelectorAll('[data-requirement]')].every(n => n.textContent.includes('★')));
  assert.ok(await page.locator('[data-requirement]').count() > 0);
  await page.getByTestId('requirements-reset').click();
  await page.locator('[data-requirement] .detail-toggle').first().click();
  await page.getByTestId('requirement-evidence').waitFor();
  checks.push({ check: 'Real empty state, explicit injected read-error/recovery, technical requirement search/critical filter/source details operate without writes', passed: true });

  phase = 'isolated-carla-business'; console.log('Writing isolated temporary business records');
  const project = await api('/api/v1/projects', { method: 'POST', body: JSON.stringify({ code: 'qa-tender-carla', name: '验收数据 项目', description: '仅独立临时API18080浏览器验收' }) });
  const updatedProject = await api(`/api/v1/projects/${project.id}`, { method: 'PUT', body: JSON.stringify({ name: '验收数据 项目已更新' }) });
  assert.equal(updatedProject.name, '验收数据 项目已更新');
  const vehicle = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'vehicle', name: '验收数据 车辆', config: { model: 'sedan', role: 'traffic' } }) });
  const sensor = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'sensor', name: '验收数据 相机', config: { sensorType: 'camera' } }) });
  const environment = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'environment', name: '验收数据 雨天', config: { weather: 'rain', friction: 0.5 } }) });
  const unused = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'vehicle', name: '验收数据 可删除', config: { model: 'sedan' } }) });
  await api(`/api/v1/resources/${unused.id}`, { method: 'DELETE' });
  const resources = [[vehicle, '/vehicles'], [sensor, '/sensors'], [environment, '/environments']];
  for (const [resource, route] of resources) {
    await go(page, route);
    const table = page.getByTestId('resources-panel'); await table.getByText(resource.name, { exact: true }).first().waitFor();
    for (const [other] of resources) if (other.id !== resource.id) assert.equal(await table.getByText(other.name, { exact: true }).count(), 0);
  }
  await go(page, '/projects'); await page.getByTestId('projects-panel').getByText(updatedProject.name, { exact: true }).first().waitFor();
  const scenario = await api('/api/v1/scenarios', { method: 'POST', body: JSON.stringify({ name: '验收数据 固定城市场景', engine: 'CARLA', projectId: project.id, resourceIds: [vehicle.id, sensor.id, environment.id] }) });
  const published = await api(`/api/v1/scenarios/${scenario.id}/versions`, { method: 'POST', body: '{}' });
  const versions = await api(`/api/v1/scenarios/${scenario.id}/versions`);
  assert.ok(versions.versions.some(version => version.id === published.versionRecord.id));
  const plan = await api('/api/v1/test-plans', { method: 'POST', body: JSON.stringify({ projectId: project.id, name: '验收数据 场景版本计划', cases: [{ scenarioVersionId: published.versionRecord.id }] }) });
  assert.equal(plan.cases[0].scenarioVersionId, published.versionRecord.id);
  checks.push({ check: 'Temporary real API project create/update and typed-resource create/delete are reflected by Vue; published immutable scene version is bound by plan', passed: true,
    projectId: project.id, scenarioId: scenario.id, versionId: published.versionRecord.id, planId: plan.id });

  const task = await api('/api/v1/test-tasks', { method: 'POST', body: JSON.stringify({
    projectId: project.id, name: '验收数据 测试任务', scenarioVersionId: published.versionRecord.id,
    testPlanId: plan.id, executionConfig: { executionTarget: 'carla-gateway' },
  }) });
  const preflight = await api(`/api/v1/test-tasks/${task.id}/preflight`);
  assert.equal(preflight.executionTarget, 'carla-gateway');
  assert.equal(preflight.executionReady, false);
  assert.ok(preflight.checks.some(value => value.name === 'gateway_available' && value.passed === false));
  await go(page, '/tasks');
  await page.getByTestId('tasks-panel').getByText(task.name, { exact: true }).waitFor();
  await checkReportDownloads(page);
  const finalEngine = await api('/api/v1/engine/status');
  assert.equal(finalEngine.connected, false);
  assert.equal(finalEngine.runRecord, null);
  checks.push({ check: 'Version-bound CARLA task is visible and preflight rejects the disconnected gateway without creating a Run', passed: true, taskId: task.id });

  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, name] of [['/', 'dashboard-data'], ['/vehicles', 'vehicles-data'], ['/data-center', 'data-center-data']]) {
      await go(page, route); await checkLayout(page, route, viewport); await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
  }
  assert.deepEqual(forbidden, []); assert.deepEqual(errors, []);
  assert.deepEqual(websocketWrites, []);
  assert.deepEqual(mutations, ['pdf', 'json'].map(() => ({
    phase: 'isolated-carla-business', url: front + '/api/v1/data-center/exports', method: 'POST',
  })));
  assert.equal(requests.filter(value => /\/engine(?:\/|$)/.test(value.path) && value.method !== 'GET').length, 0);
  const report = { mode: 'Isolated Vue + CARLA management API on ports 15173/18080 with temporary stores and an unavailable gateway',
    temporaryStorage: storage, verifiedRoutes: routeResults, checks, layouts, requests, mutations, websocketWrites, forbidden, errors,
    limits: 'Real hardware, external AI/ROS/TCP/UDP, VUT cloud injection, CARLA performance and final procurement compliance require separate acceptance evidence.' };
  fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({ output, routes: routeResults.length, groups: checks.length, requests: requests.length, readonlyWrites: 0, forbidden, errors }));
}
async function verifyRemountOnly() {
  phase = 'readonly-remount';
  fs.mkdirSync(output, { recursive: true });
  const storage = await startServices();
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const request = route.request(), url = new URL(request.url()), method = request.method();
    if (!['http:', 'https:'].includes(url.protocol)) return route.continue();
    if (![front, back].includes(url.origin)) { forbidden.push({ phase, method, url: request.url() }); return route.abort(); }
    if (!['GET', 'HEAD'].includes(method)) { mutations.push({ phase, method, url: request.url() }); return route.abort(); }
    if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/engine-api/')) requests.push({ phase, via: 'browser', method, path: url.pathname });
    return route.continue();
  });
  await context.addInitScript(() => addEventListener('DOMContentLoaded', () => {
    const mark = document.createElement('span'); mark.textContent = '隔离验收环境 · CARLA 离线 · 只读重挂载';
    mark.style.cssText = 'position:fixed;right:14px;bottom:4px;z-index:9999;background:#573b17;color:#ffe1a8;padding:3px 7px;font:11px system-ui;pointer-events:none'; document.body.appendChild(mark);
  }));
  const page = await context.newPage(); activePage = page;
  page.on('pageerror', error => errors.push({ phase, message: error.message }));
  const wsWrites = [];
  page.on('websocket', socket => socket.on('framesent', frame => {
    if (socket.url().includes('/ws/v1/') || new URL(socket.url()).pathname === '/engine-ws') wsWrites.push({ url: socket.url(), payload: String(frame.payload).slice(0, 200) });
  }));
  await go(page, '/sim-workstation');
  for (let cycle = 0; cycle < 3; cycle++) {
    await page.getByTestId('nav-scenario-editor').click();
    await checkDestination(page, '/scenario-editor');
    const canvasCount = await page.locator('canvas').count();
    assert.ok(canvasCount > 0);
    await page.evaluate(() => { window.__readonlyPreviousCanvases = [...document.querySelectorAll('canvas')]; });
    await page.getByRole('button', { name: '退出工作站', exact: true }).click();
    await checkDestination(page, '/');
    assert.equal(await page.getByTestId('workstation').count(), 0);
    assert.equal(await page.evaluate(() => window.__readonlyPreviousCanvases.every(canvas => !canvas.isConnected)), true);
    checks.push({ check: 'Scene editor mount/UI exit cycle ' + (cycle + 1) + ' has independent layout and removes old canvases', passed: true, canvasCount });
  }
  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, name] of [['/', 'dashboard'], ['/requirements', 'requirements']]) {
      await go(page, route); await checkLayout(page, route, viewport); await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
  }
  const final = await api('/api/v1/engine/status'); assert.equal(final.connected, false); assert.equal(final.runRecord, null);
  assert.deepEqual(mutations, []); assert.deepEqual(wsWrites, []); assert.deepEqual(forbidden, []); assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(output, 'workstation-readonly-results.json'), JSON.stringify({
    mode: 'Isolated read-only Vue and CARLA workstation mount/route-leave/remount with an unavailable gateway',
    storage, checks, layouts, requests, mutations, wsWrites, forbidden, errors, finalEngine: final,
  }, null, 2));
  console.log(JSON.stringify({ mode: 'readonly-remount', cycles: 3, requests: requests.length, mutations, errors, forbidden }));
}

const mountOnly = process.argv.includes('--mount-only');
(mountOnly ? verifyRemountOnly() : main()).catch(async error => {
  fs.mkdirSync(output, { recursive: true });
  fs.writeFileSync(path.join(output, 'failure.json'), JSON.stringify({ error: error.stack, phase, checks, routeResults, layouts, forbidden, errors, mutations, serviceLogTail: logs.slice(-8000) }, null, 2));
  await activePage?.screenshot({ path: path.join(output, 'failure-screen.png') }).catch(() => {});
  console.error(error); process.exitCode = 1;
}).finally(async () => {
  await browser?.close();
  for (const child of processes.reverse()) if (child.exitCode === null) child.kill();
  await Promise.all(processes.map(child => child.exitCode !== null ? Promise.resolve() : new Promise(resolve => { child.once('exit', resolve); setTimeout(resolve, 3000); })));
  if (unavailableGateway?.listening) await new Promise(resolve => unavailableGateway.close(resolve));
  fs.writeFileSync(path.join(output, mountOnly ? 'service-logs-remount.txt' : 'service-logs.txt'), logs);
  // Every recursively removed path is a resolved task-specific temp directory.
  if (temporary && path.resolve(temporary).startsWith(path.resolve(os.tmpdir()) + path.sep)
      && path.basename(temporary).startsWith('aw-hil-tender-browser-')) {
    fs.rmSync(temporary, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
  const cleanup = { browserClosed: !browser?.isConnected(), subprocessesExited: processes.every(child => child.exitCode !== null || child.signalCode !== null), temporaryDataRemoved: !temporary || !fs.existsSync(temporary) };
  fs.writeFileSync(path.join(output, mountOnly ? 'cleanup-remount.json' : 'cleanup.json'), JSON.stringify(cleanup, null, 2));
});
