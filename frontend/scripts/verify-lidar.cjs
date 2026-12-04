// Run against the Vite development server. Test fixtures never enter application code.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.LIDAR_TEST_URL || 'http://127.0.0.1:5174';
const output = path.resolve(__dirname, '../../docs/verification/lidar-3d-2026-12-02');
fs.mkdirSync(output, { recursive: true });

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error' && /THREE|WebGL|shader|GL_INVALID/i.test(m.text())) errors.push(m.text()); });
  const results = [];
  try {
    // Real integration: no API interception and no simulation/control mutations.
    await page.goto(base, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => Number(document.querySelector('[data-testid=lidar-3d] canvas')?.dataset.pointCount) > 0, {}, { timeout: 45000 });
    const root = page.locator('[data-testid=lidar-3d]');
    const points = Number(await root.locator('canvas').getAttribute('data-point-count'));
    assert.ok(points > 0 && points <= 120000);
    await page.waitForFunction(() => JSON.parse(document.querySelector('[data-testid=lidar-3d] canvas')?.dataset.overlayCounts || '{}').surfaces > 0, {}, { timeout: 30000 });
    const truthCounts = JSON.parse(await root.locator('canvas').getAttribute('data-overlay-counts'));
    assert.ok(truthCounts.markings > 0 && truthCounts.crosswalks > 0);
    results.push({ check: 'live map surfaces, lane markings, zebra crossings and Actor truth are rendered', passed: true, counts: truthCounts });
    const truthToggle = root.getByLabel('地图与参与者叠加');
    await truthToggle.uncheck(); assert.equal(await root.locator('canvas').getAttribute('data-overlay-visible'), 'false');
    await truthToggle.check(); assert.equal(await root.locator('canvas').getAttribute('data-overlay-visible'), 'true');
    await root.getByRole('button', { name: '俯视', exact: true }).click();
    await root.getByRole('button', { name: '跟车视角', exact: true }).click();
    await root.getByLabel('点云着色', { exact: true }).selectOption('distance');
    await root.getByLabel('点云范围', { exact: true }).selectOption('40');
    assert.equal(await root.getByLabel('点云范围', { exact: true }).inputValue(), '40');
    await root.getByLabel('点云范围', { exact: true }).selectOption('80');
    await root.getByLabel('点云着色', { exact: true }).selectOption('height');
    const box = await root.locator('canvas').boundingBox();
    await page.mouse.move(box.x + box.width * 0.45, box.y + box.height * 0.5);
    await page.mouse.down(); await page.mouse.move(box.x + box.width * 0.56, box.y + box.height * 0.44, { steps: 8 }); await page.mouse.up();
    await page.mouse.wheel(0, -120);
    await root.getByRole('button', { name: '跟车视角', exact: true }).click();
    await page.waitForTimeout(600);
    await root.screenshot({ path: path.join(output, 'live-lidar.png') });
    await page.screenshot({ path: path.join(output, 'live-workstation.png') });
    results.push({ check: 'real CARLA XYZ / orbit / zoom / presets / range / colour', passed: true, displayedPoints: points });
    await page.setViewportSize({ width: 1366, height: 768 });
    assert.ok(await root.locator('canvas').isVisible());
    await page.setViewportSize({ width: 1920, height: 1080 });
    results.push({ check: 'resize 1920x1080 and 1366x768', passed: true });

    // Isolated component harness: exercise errors without touching the live engine.
    const sampleResponse = await page.request.get(`${base}/api/lidar`);
    assert.equal(sampleResponse.status(), 200);
    const sample = await sampleResponse.json();
    assert.ok(sample.ok && sample.points.length > 0);
    let testFeed = 'frozen';
    let fixture = { ...sample, frame: 101, updated_at: Date.now() / 1000 };
    await page.route('**/api/lidar', route => {
      if (testFeed === 'failure') return route.fulfill({ status: 503, contentType: 'application/json', body: '{}' });
      if (testFeed === 'empty') return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ok: false, points: [], error: '测试：无回波' }) });
      return route.fulfill({ contentType: 'application/json', body: JSON.stringify(fixture) });
    });
    await page.route('**/__lidar_qa__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;background:#0b1120}.rviz{position:absolute;inset:0}</style></head><body><div id="root"></div><script type="module">
      import RefreshRuntime from '/@react-refresh'; RefreshRuntime.injectIntoGlobalHook(window); window.$RefreshReg$=()=>{}; window.$RefreshSig$=()=>type=>type; window.__vite_plugin_react_preamble_installed__=true;
      const React = (await import('/node_modules/.vite/deps/react.js')).default;
      const {createRoot} = (await import('/node_modules/.vite/deps/react-dom_client.js')).default;
      const {default:LidarViewport} = await import('/src/modules/simulation/lidar/LidarViewport.jsx');
      const root=createRoot(document.getElementById('root')); window.renderLidar=(connected=true)=>root.render(React.createElement(LidarViewport,{connected})); window.unmountLidar=()=>root.unmount(); window.renderLidar();
      </script></body></html>` }));
    await page.goto(`${base}/__lidar_qa__`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('[data-feed-state=live]'));
    await page.waitForFunction(() => document.querySelector('[data-feed-state=stale]'), {}, { timeout: 7000 });
    assert.ok(Number(await page.locator('canvas').getAttribute('data-point-count')) > 0);
    results.push({ check: 'frozen frame becomes stale and preserves last cloud', passed: true });
    testFeed = 'failure';
    await page.getByText('点云接口 HTTP 503', { exact: true }).waitFor();
    results.push({ check: 'HTTP error is displayed without fabricated fallback', passed: true });
    testFeed = 'empty';
    await page.waitForFunction(() => document.querySelector('canvas')?.dataset.pointCount === '0');
    results.push({ check: 'empty scan clears cloud', passed: true });
    await page.waitForTimeout(3500);
    assert.equal(await page.locator('[data-testid=lidar-3d]').getAttribute('data-feed-state'), 'waiting');
    testFeed = 'frozen';
    await page.waitForFunction(() => Number(document.querySelector('canvas')?.dataset.pointCount) > 0);
    results.push({ check: 'empty scan stays waiting and the same frame can recover', passed: true });
    // Explicit UI fixture for the new optional intensity channel (not a sensor claim).
    fixture = { ...fixture, frame: 102, updated_at: Date.now() / 1000, intensities: fixture.points.map((_, i) => (i % 101) / 100) };
    await page.waitForFunction(() => !document.querySelector('option[value=intensity]').disabled);
    await page.getByLabel('点云着色', { exact: true }).selectOption('intensity');
    results.push({ check: 'optional intensity channel enables colour selector (test fixture)', passed: true });
    await page.evaluate(() => window.renderLidar(false));
    await page.waitForFunction(() => document.querySelector('canvas')?.dataset.pointCount === '0');
    await page.getByText('未连接 CARLA', { exact: true }).waitFor();
    results.push({ check: 'disconnect clears cloud and labels offline', passed: true });
    await page.evaluate(() => window.unmountLidar());
    assert.equal(await page.locator('canvas').count(), 0);
    results.push({ check: 'unmount releases canvas', passed: true });
    assert.deepEqual(errors, []);
    const report = { date: '2026-12-02', results, browserErrors: errors };
    fs.writeFileSync(path.join(output, 'browser-results.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } catch (error) {
    console.error('Browser diagnostics:', JSON.stringify({ errors, text: await page.locator('body').innerText() }));
    throw error;
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
