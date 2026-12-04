// Isolated real Vue/API browser verification. Only temporary DEMO data may be
// mutated; existing 8000/8001/2000 services are never contacted or controlled.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const workspace = path.resolve(__dirname, '../../..');
const appRoot = path.join(workspace, 'apps/sim-workstation');
const output = path.join(workspace, 'docs/verification/tender-vue-platform-2026-12-03');
const front = 'http://127.0.0.1:15173', back = 'http://127.0.0.1:18080';
const pages = [
  ['/', '管理首页'], ['/projects', '项目'], ['/scenarios', '场景库'], ['/vehicles', '车辆资源'],
  ['/sensors', '传感器资源'], ['/environments', '环境资源'], ['/algorithms', '算法'],
  ['/test-plans', '测试计划'], ['/tasks', '测试任务'], ['/closed-loop', '闭环运行'],
  ['/cloud-control', '云控协同'], ['/evaluation', '测评结果'], ['/metrics', '测评指标'],
  ['/evaluation-rules', '测评规则'], ['/reports', '测试报告'], ['/data-center', '数据中心'],
  ['/resources', '资源'], ['/system', '系统'], ['/requirements', '技术需求追踪'],
  ['/resource-library', '资源库'],
];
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
let phase = 'readonly-navigation', temporary, browser, activePage, logs = '';
function launch(executable, args, cwd, env) {
  const child = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', data => { logs += data.toString(); });
  child.stderr.on('data', data => { logs += data.toString(); });
  child.on('error', error => { logs += String(error); }); processes.push(child); return child;
}
async function api(route, options = {}) {
  assert.ok(route.startsWith('/api/v1/') && !route.includes('://'));
  const method = options.method || 'GET';
  if (method !== 'GET') assert.equal(phase, 'isolated-demo-business');
  requests.push({ phase, via: 'node', method, path: route });
  const response = await fetch(back + route, { ...options, headers: { 'Content-Type': 'application/json', ...options.headers } });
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
async function go(page, route, title) {
  const response = await page.goto(front + route, { waitUntil: 'domcontentloaded' });
  assert.equal(response.status(), 200);
  await page.locator('.page-title').filter({ hasText: title }).waitFor();
  await page.waitForFunction(expected => document.querySelector('.page-title')?.textContent?.trim() === expected, title);
  await page.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
}
async function confirm(page) {
  const box = page.locator('.el-message-box:visible'); await box.waitFor();
  await box.getByRole('button', { name: '确定', exact: true }).click();
  await box.waitFor({ state: 'hidden' });
}

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const previousFailure = path.join(output, 'failure.json');
  if (fs.existsSync(previousFailure)) fs.renameSync(previousFailure, path.join(output, `prior-failure-${Date.now()}.json`));
  const previousScreen = path.join(output, 'failure-screen.png');
  if (fs.existsSync(previousScreen)) fs.renameSync(previousScreen, path.join(output, `prior-failure-screen-${Date.now()}.png`));
  await assertUnused(15173); await assertUnused(18080);
  temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'aw-hil-tender-browser-'));
  const storage = Object.fromEntries(['SCENARIO', 'REPLAY', 'MANAGEMENT', 'EVALUATION', 'DATA_CENTER']
    .map(key => [`AW_HIL_${key}_DIR`, path.join(temporary, key.toLowerCase())]));
  const env = { ...process.env, ...storage, AW_HIL_ADAPTER: 'demo', PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', VITE_BACKEND_URL: back };
  // No reload daemon, external engine address, shell or visible windows.
  launch(path.join(workspace, '.venv312/Scripts/python.exe'), ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '18080'], path.join(workspace, 'services/platform-api'), env);
  launch(process.execPath, [path.join(appRoot, 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', '15173', '--strictPort'], appRoot, env);
  await waitUntil(async () => (await fetch(back + '/health')).ok && (await fetch(front)).ok, 'Isolated services failed to start', 30000);
  const initialEngine = await api('/api/v1/engine/status');
  assert.equal(initialEngine.adapter, 'demo'); assert.equal(initialEngine.connected, false);
  const initialProjects = await api('/api/v1/projects'); assert.equal(initialProjects.projects.length, 0);
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, acceptDownloads: true, serviceWorkers: 'block' });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), method = request.method();
    if (!['http:', 'https:'].includes(url.protocol)) return route.continue();
    if (![front, back].includes(url.origin)) { forbidden.push({ phase, url: request.url(), method }); return route.abort(); }
    if (url.pathname.startsWith('/api/')) requests.push({ phase, via: 'browser', method, path: url.pathname });
    if (!['GET', 'HEAD'].includes(method)) {
      mutations.push({ phase, url: request.url(), method });
      if (phase !== 'isolated-demo-business') return route.abort();
    }
    return route.continue();
  });
  await context.addInitScript(() => {
    addEventListener('DOMContentLoaded', () => {
      const mark = document.createElement('span'); mark.textContent = '隔离验收环境 · DEMO · 临时业务数据';
      mark.style.cssText = 'position:fixed;right:14px;bottom:4px;z-index:9999;background:#573b17;color:#ffe1a8;padding:3px 7px;font:11px system-ui;pointer-events:none';
      document.body.appendChild(mark);
    });
  });
  const page = await context.newPage(); activePage = page;
  page.on('pageerror', error => errors.push({ phase, message: error.message }));
  const websocketWrites = [];
  page.on('websocket', socket => socket.on('framesent', frame => {
    if (socket.url().includes('/ws/v1/')) websocketWrites.push({ phase, url: socket.url(), payload: String(frame.payload).slice(0, 200) });
  }));
  console.log('Read-only navigation: 18 modules, dashboard, compatibility resource route, standalone workstation');
  for (const [route, title] of pages) {
    await go(page, route, title);
    const before = await page.locator('.page-title').innerText();
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForFunction(expected => document.querySelector('.page-title')?.textContent?.trim() === expected, title);
    assert.equal(before, title);
    await checkLayout(page, route, { width: 1920, height: 1080 });
    if (['/vehicles', '/sensors', '/environments', '/test-plans', '/tasks', '/evaluation', '/metrics', '/evaluation-rules', '/reports'].includes(route)) {
      assert.equal(await page.locator('.page-content .el-tabs').count(), 0, `${route} must own its responsibility instead of retaining unrelated tabs`);
    }
    if (route === '/reports') {
      assert.equal(await page.getByTestId('evaluation-evaluate').count(), 0);
      assert.equal(await page.getByTestId('evaluation-task-panel').count(), 0);
      assert.equal(await page.getByText('数据总览', { exact: true }).count(), 0);
    }
    routeResults.push({ route, title, directStatus: 200, refresh: true });
    console.log(`Read-only route passed: ${route}`);
  }
  await page.goto(front + '/sim-workstation', { waitUntil: 'domcontentloaded' });
  await page.getByTestId('workstation').waitFor();
  assert.equal(await page.getByTestId('admin-sidebar').count(), 0);
  await page.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
  await checkLayout(page, '/sim-workstation', { width: 1920, height: 1080 });
  await page.reload({ waitUntil: 'domcontentloaded' }); await page.getByTestId('workstation').waitFor();
  assert.equal(mutations.length, 0, 'Opening/reloading pages must not connect, initialize or run the engine');
  assert.deepEqual(websocketWrites, []);
  const stillDisconnected = await api('/api/v1/engine/status'); assert.equal(stillDisconnected.connected, false); assert.equal(stillDisconnected.runRecord, null);
  checks.push({ check: '18 direct module routes plus dashboard/legacy and standalone reloads only read state; no engine auto-connect/start or browser writes', passed: true });

  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, title, name] of [['/', '管理首页', 'dashboard'], ['/vehicles', '车辆资源', 'vehicles'], ['/closed-loop', '闭环运行', 'closed-loop-empty'], ['/requirements', '技术需求追踪', 'requirements'], ['/data-center', '数据中心', 'data-center-empty']]) {
      await go(page, route, title); await checkLayout(page, route, viewport);
      await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
    const last = page.getByTestId('nav-requirements'); await last.scrollIntoViewIfNeeded();
    assert.equal(await last.isVisible(), true);
    const sidebar = await page.getByTestId('admin-sidebar').evaluate(n => ({ scrollHeight: n.scrollHeight, clientHeight: n.clientHeight, scrollTop: n.scrollTop }));
    if (sidebar.scrollHeight > sidebar.clientHeight) assert.ok(sidebar.scrollTop > 0);
  }
  for (const [route, title] of pages) {
    await go(page, route, title); await checkLayout(page, route, { width: 1366, height: 768 });
  }
  await go(page, '/requirements', '技术需求追踪');
  const icons = await page.locator('.el-select__caret').evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().height));
  assert.ok(icons.length >= 3 && icons.every(height => height > 0 && height < 30), 'Element Plus base CSS must bound select icons');
  checks.push({ check: 'Required pages fit both desktop sizes with internal content/menu scrolling and reachable last navigation item', passed: true });

  await go(page, '/projects', '项目'); assert.ok((await page.getByTestId('projects-panel').innerText()).includes('暂无'));
  await page.route('**/api/v1/projects', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ code: 503, message: '隔离验收：项目读取失败', data: null }) }));
  await page.getByTestId('projects-refresh').click();
  await page.getByTestId('projects-error').filter({ hasText: '隔离验收' }).waitFor();
  await screenshot(page, 'projects-error-1366x768');
  await page.unroute('**/api/v1/projects');
  await page.getByTestId('projects-refresh').click();
  await page.waitForFunction(() => !document.querySelector('[data-testid="projects-error"]'));
  await go(page, '/requirements', '技术需求追踪');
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

  phase = 'isolated-demo-business'; console.log('Explicit temporary DEMO fixture/business phase; live services remain untouched');
  const project = await api('/api/v1/projects', { method: 'POST', body: JSON.stringify({ code: 'qa-tender-demo', name: '验收数据 DEMO 项目', description: '仅独立临时API18080浏览器验收' }) });
  const updatedProject = await api(`/api/v1/projects/${project.id}`, { method: 'PUT', body: JSON.stringify({ name: '验收数据 DEMO 项目已更新' }) });
  assert.equal(updatedProject.name, '验收数据 DEMO 项目已更新');
  const vehicle = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'vehicle', name: '验收数据 DEMO 车辆', config: { model: 'sedan', role: 'traffic' } }) });
  const sensor = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'sensor', name: '验收数据 DEMO 相机', config: { sensorType: 'camera' } }) });
  const environment = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'environment', name: '验收数据 DEMO 雨天', config: { weather: 'rain', friction: 0.5 } }) });
  const unused = await api('/api/v1/resources', { method: 'POST', body: JSON.stringify({ type: 'vehicle', name: '验收数据 DEMO 可删除', config: { model: 'sedan' } }) });
  await api(`/api/v1/resources/${unused.id}`, { method: 'DELETE' });
  const resources = [[vehicle, '/vehicles', '车辆资源'], [sensor, '/sensors', '传感器资源'], [environment, '/environments', '环境资源']];
  for (const [resource, route, title] of resources) {
    await go(page, route, title);
    const table = page.getByTestId('resources-panel'); await table.getByText(resource.name, { exact: true }).first().waitFor();
    for (const [other] of resources) if (other.id !== resource.id) assert.equal(await table.getByText(other.name, { exact: true }).count(), 0);
  }
  await go(page, '/projects', '项目'); await page.getByTestId('projects-panel').getByText(updatedProject.name, { exact: true }).first().waitFor();
  const scenario = await api('/api/v1/scenarios', { method: 'POST', body: JSON.stringify({ name: '验收数据 DEMO 固定城市场景', engine: 'Demo', projectId: project.id, resourceIds: [vehicle.id, sensor.id, environment.id] }) });
  const published = await api(`/api/v1/scenarios/${scenario.id}/versions`, { method: 'POST', body: '{}' });
  const versions = await api(`/api/v1/scenarios/${scenario.id}/versions`);
  assert.ok(versions.versions.some(version => version.id === published.versionRecord.id));
  const plan = await api('/api/v1/test-plans', { method: 'POST', body: JSON.stringify({ projectId: project.id, name: '验收数据 DEMO 场景版本计划', cases: [{ scenarioVersionId: published.versionRecord.id }] }) });
  assert.equal(plan.cases[0].scenarioVersionId, published.versionRecord.id);
  checks.push({ check: 'Temporary real API project create/update and typed-resource create/delete are reflected by Vue; published immutable scene version is bound by plan', passed: true,
    projectId: project.id, scenarioId: scenario.id, versionId: published.versionRecord.id, planId: plan.id });

  await api('/api/v1/engine/connect', { method: 'POST', body: JSON.stringify({ adapter: 'demo' }) });
  await go(page, '/closed-loop', '闭环运行');
  await page.locator('.run-grid .aw-select').first().click();
  await page.locator('.el-select-dropdown__item:visible').filter({ hasText: scenario.name }).click();
  await page.getByTestId('closed-loop-create').click(); await confirm(page);
  await page.getByTestId('closed-loop-run-state').filter({ hasText: '就绪' }).waitFor();
  const ready = await api('/api/v1/engine/status'); assert.equal(ready.runRecord.state, 'READY');
  assert.equal(ready.runRecord.scenarioId, scenario.id); assert.equal(ready.runRecord.versionId, published.versionRecord.id);
  const recordId = ready.runRecord.id;
  await page.getByTestId('closed-loop-start').click(); await confirm(page);
  await page.getByTestId('closed-loop-run-state').filter({ hasText: '运行中' }).waitFor();
  const running = await api('/api/v1/engine/status'); const runId = running.runRecord.runId;
  assert.ok(runId); assert.equal(running.runRecord.id, recordId);
  await waitUntil(async () => (await api('/api/v1/engine/run/state')).frameId > 5, 'Demo world did not advance');
  await page.getByTestId('closed-loop-pause').click();
  await page.getByTestId('closed-loop-run-state').filter({ hasText: '已暂停' }).waitFor();
  const paused = await api('/api/v1/engine/run/state');
  await page.getByTestId('closed-loop-refresh').click();
  assert.equal((await api('/api/v1/engine/run/state')).frameId, paused.frameId);
  await page.getByTestId('closed-loop-resume').click();
  await page.getByTestId('closed-loop-run-state').filter({ hasText: '运行中' }).waitFor();
  await waitUntil(async () => (await api('/api/v1/engine/run/state')).frameId > paused.frameId, 'Demo did not resume');
  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport); await checkLayout(page, '/closed-loop', viewport); await screenshot(page, `closed-loop-running-${viewport.width}x${viewport.height}`);
  }
  await page.getByTestId('closed-loop-stop').click(); await confirm(page);
  await page.getByTestId('closed-loop-run-state').filter({ hasText: '已停止' }).waitFor();
  const stopped = await api('/api/v1/engine/status'); assert.equal(stopped.runRecord.state, 'STOPPED');
  checks.push({ check: 'Explicit Vue DEMO lifecycle creates READY snapshot/version binding, starts, advances frames, pauses, resumes and stops with real backend confirmations', passed: true,
    runId, recordId, history: stopped.runRecord.history });
  const evaluations = await api(`/api/v1/evaluations?runId=${encodeURIComponent(runId)}`);
  assert.ok(evaluations.evaluations.length > 0, 'Terminal Demo run should have a real evaluation record');
  await go(page, '/reports', '测试报告');
  await page.locator('.el-table__row').filter({ hasText: runId }).first().click();
  await page.getByTestId('report-export-pdf').waitFor();
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByTestId('report-export-pdf').click()]);
  const pdf = fs.readFileSync(await download.path()); assert.equal(pdf.subarray(0, 4).toString(), '%PDF');
  fs.writeFileSync(path.join(output, 'demo-report-export.pdf'), pdf);
  assert.equal(await page.getByTestId('evaluation-evaluate').count(), 0);
  const data = await api('/api/v1/data-center/overview');
  assert.ok((data.counts?.Report ?? 0) > 0);
  checks.push({ check: 'Real terminal Run evaluation appears in dedicated read-only report view; existing PDF export downloads valid PDF and data-center indexes report', passed: true,
    evaluations: evaluations.evaluations.map(value => ({ id: value.id, verdict: value.verdict, counts: value.counts })), pdfBytes: pdf.length, dataOverview: data });

  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, title, name] of [['/', '管理首页', 'dashboard-data'], ['/vehicles', '车辆资源', 'vehicles-data'], ['/data-center', '数据中心', 'data-center-data']]) {
      await go(page, route, title); await checkLayout(page, route, viewport); await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
  }
  assert.deepEqual(forbidden, []); assert.deepEqual(errors, []);
  assert.equal(mutations.filter(value => value.phase !== 'isolated-demo-business').length, 0);
  assert.equal(requests.filter(value => /carla/i.test(value.path) && value.method !== 'GET').length, 0);
  const report = { mode: 'Isolated real Vue + FastAPI DemoAdapter, dedicated 15173/18080 subprocesses; all 5 data stores temporary; no live engine/RPC',
    temporaryStorage: storage, verifiedRoutes: routeResults, checks, layouts, requests, mutations, websocketWrites, forbidden, errors,
    limits: 'Real hardware, external AI/ROS/TCP/UDP, VUT cloud injection, CARLA performance and final procurement compliance are not verified by these Demo browser checks.' };
  fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({ output, routes: routeResults.length, groups: checks.length, requests: requests.length, readonlyWrites: 0, forbidden, errors }));
}
async function verifyRemountOnly() {
  phase = 'readonly-remount';
  fs.mkdirSync(output, { recursive: true });
  await assertUnused(15173); await assertUnused(18080);
  temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'aw-hil-tender-browser-'));
  const storage = Object.fromEntries(['SCENARIO', 'REPLAY', 'MANAGEMENT', 'EVALUATION', 'DATA_CENTER']
    .map(key => [`AW_HIL_${key}_DIR`, path.join(temporary, key.toLowerCase())]));
  const env = { ...process.env, ...storage, AW_HIL_ADAPTER: 'demo', PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', VITE_BACKEND_URL: back };
  launch(path.join(workspace, '.venv312/Scripts/python.exe'), ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '18080'], path.join(workspace, 'services/platform-api'), env);
  launch(process.execPath, [path.join(appRoot, 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', '15173', '--strictPort'], appRoot, env);
  await waitUntil(async () => (await fetch(back + '/health')).ok && (await fetch(front)).ok, 'Isolated readonly services failed', 30000);
  const engine = await api('/api/v1/engine/status'); assert.equal(engine.adapter, 'demo'); assert.equal(engine.connected, false);
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const request = route.request(), url = new URL(request.url()), method = request.method();
    if (!['http:', 'https:'].includes(url.protocol)) return route.continue();
    if (![front, back].includes(url.origin)) { forbidden.push({ phase, method, url: request.url() }); return route.abort(); }
    if (!['GET', 'HEAD'].includes(method)) { mutations.push({ phase, method, url: request.url() }); return route.abort(); }
    if (url.pathname.startsWith('/api/')) requests.push({ phase, via: 'browser', method, path: url.pathname });
    return route.continue();
  });
  await context.addInitScript(() => addEventListener('DOMContentLoaded', () => {
    const mark = document.createElement('span'); mark.textContent = '隔离验收环境 · DEMO · 只读重挂载';
    mark.style.cssText = 'position:fixed;right:14px;bottom:4px;z-index:9999;background:#573b17;color:#ffe1a8;padding:3px 7px;font:11px system-ui;pointer-events:none'; document.body.appendChild(mark);
  }));
  const page = await context.newPage(); activePage = page;
  page.on('pageerror', error => errors.push({ phase, message: error.message }));
  const wsWrites = [];
  page.on('websocket', socket => socket.on('framesent', frame => {
    if (socket.url().includes('/ws/v1/')) wsWrites.push({ url: socket.url(), payload: String(frame.payload).slice(0, 200) });
  }));
  await page.goto(front + '/sim-workstation', { waitUntil: 'domcontentloaded' });
  for (let cycle = 0; cycle < 3; cycle++) {
    await page.getByTestId('workstation').waitFor();
    await page.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
    assert.equal(await page.getByTestId('admin-layout').count(), 0);
    const canvasCount = await page.locator('canvas').count(); assert.ok(canvasCount >= 2);
    await page.evaluate(() => { window.__readonlyPreviousCanvases = [...document.querySelectorAll('canvas')]; });
    await page.getByRole('button', { name: '退出工作站', exact: true }).click();
    await page.waitForURL(front + '/'); await page.getByTestId('dashboard-view').waitFor();
    assert.equal(await page.getByTestId('workstation').count(), 0);
    assert.equal(await page.evaluate(() => window.__readonlyPreviousCanvases.every(canvas => !canvas.isConnected)), true);
    checks.push({ check: `Workstation mount/UI exit cycle ${cycle + 1} has independent layout and removes old canvases`, passed: true, canvasCount });
    if (cycle < 2) await page.evaluate(async () => { const { router } = await import('/src/router.ts'); await router.push('/sim-workstation'); });
  }
  for (const viewport of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }]) {
    await page.setViewportSize(viewport);
    for (const [route, title, name] of [['/', '管理首页', 'dashboard'], ['/requirements', '技术需求追踪', 'requirements']]) {
      await go(page, route, title); await checkLayout(page, route, viewport); await screenshot(page, `${name}-${viewport.width}x${viewport.height}`);
    }
  }
  const final = await api('/api/v1/engine/status'); assert.equal(final.connected, false); assert.equal(final.runRecord, null);
  assert.deepEqual(mutations, []); assert.deepEqual(wsWrites, []); assert.deepEqual(forbidden, []); assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(output, 'workstation-readonly-results.json'), JSON.stringify({
    mode: 'Additional final readonly mount/route-leave/remount after runtime sourceguard freeze; isolated real Vue + temporary Demo API',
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
  fs.writeFileSync(path.join(output, mountOnly ? 'service-logs-remount.txt' : 'service-logs.txt'), logs);
  // Every recursively removed path is a resolved task-specific temp directory.
  if (temporary && path.resolve(temporary).startsWith(path.resolve(os.tmpdir()) + path.sep)
      && path.basename(temporary).startsWith('aw-hil-tender-browser-')) {
    fs.rmSync(temporary, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
  const cleanup = { browserClosed: !browser?.isConnected(), subprocessesExited: processes.every(child => child.exitCode !== null || child.signalCode !== null), temporaryDataRemoved: !temporary || !fs.existsSync(temporary) };
  fs.writeFileSync(path.join(output, mountOnly ? 'cleanup-remount.json' : 'cleanup.json'), JSON.stringify(cleanup, null, 2));
});
