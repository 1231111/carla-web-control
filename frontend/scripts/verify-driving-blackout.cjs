// Isolated component browser fault test: every image is fixture data and no
// live backend, sensor subscription or CARLA request is made.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { pathToFileURL } = require('node:url');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../docs/verification/driving-view-2026-12-03');
const base = 'http://127.0.0.1:5192';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const jpeg = fs.readFileSync(path.resolve(root, '../docs/models/camera-detection-verification-2026-12-03/input.jpg'));
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const react = (await import(pathToFileURL(path.join(root, 'node_modules/@vitejs/plugin-react/dist/index.js')).href)).default;
  const entry = path.join(root, 'blackout-fixture-entry.jsx').replaceAll('\\', '/');
  const harness = `import React,{useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import DrivingDetectionView from './src/modules/simulation/telemetry/DrivingDetectionView.jsx';
window.fixture={mounts:0,unmounts:0,set:null};
function CameraFeedFixture(){useEffect(()=>{window.fixture.mounts++;return()=>{window.fixture.unmounts++;}},[]);return <div data-testid="fallback">Fixture initial camera surface</div>;}
function App(){const [state,setState]=useState({detection:null,connected:true,cameraId:32,parentId:26,worldId:'fixture-world-a'});const [ready,setReady]=useState(false);window.fixture.set=setState;
return <main style={{position:'absolute',inset:0,background:'#000'}}><p style={{position:'absolute',top:0,left:10,zIndex:9,color:'#f6c968',font:'12px sans-serif'}}>隔离故障回归：已保存输入图像；检测/状态为夹具，未连接CARLA</p>{!ready&&<CameraFeedFixture/>}<DrivingDetectionView {...state} onAvailabilityChange={setReady}/></main>;}
createRoot(document.getElementById('root')).render(<App/>);`;
  const fixturePlugin = { name: 'blackout-fixture-entry',
    resolveId(id) { if (id === '/blackout-fixture-entry.jsx') return entry; },
    load(id) { if (id === entry) return harness; },
    configureServer(server) { server.middlewares.use(async (req, res, next) => {
      if (req.url?.split('?')[0] !== '/blackout-fixture.html') return next();
      res.setHeader('Content-Type', 'text/html');
      res.end(await server.transformIndexHtml('/blackout-fixture.html', '<html><body style="margin:0"><div id="root"></div><script type="module" src="/blackout-fixture-entry.jsx"></script></body></html>'));
    }); } };
  const vite = await createServer({ root, configFile: false, plugins: [fixturePlugin, react()],
    cacheDir: path.join(os.tmpdir(), 'aistar-driving-blackout-vite-cache'),
    server: { host: '127.0.0.1', port: 5192, strictPort: true, hmr: false } });
  let browser;
  const results = [], errors = [], forbidden = [], requestFrames = [];
  const transport = { delay: 50, fail: false, corrupt: false };
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
      headless: true, args: ['--disable-gpu'] });
    const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/api/camera/detection/frame.jpg') {
        requestFrames.push(Number(url.searchParams.get('frame')));
        const current = { ...transport }; await wait(current.delay);
        if (current.fail) return route.fulfill({ status: 503, body: 'fixture transport failure' }).catch(() => {});
        return route.fulfill({ contentType: 'image/jpeg', body: current.corrupt ? Buffer.from('not an image') : jpeg }).catch(() => {});
      }
      if (url.pathname.startsWith('/api/') || url.origin !== base) { forbidden.push(url.href); return route.abort(); }
      return route.continue();
    });
    await page.goto(base + '/blackout-fixture.html');
    await page.waitForFunction(() => Boolean(window.fixture?.set));
    const detection = (frame, extra = {}) => ({ status: 'live', source: 'onnx', model: 'fixture', age_ms: 10,
      camera_id: 32, parent_id: 26, generation: 1, image_frame: frame, image_width: 2560, image_height: 1440,
      preview_width: 2560, preview_height: 1440, preview_frame: frame, preview_available: true, configured_hz: 5,
      detections: [{ label: 'car', confidence: .77, bbox: [1050, 660, 1508, 1113] }], ...extra });
    const set = async value => page.evaluate(value => window.fixture.set(previous => ({ ...previous, ...value })), value);
    const view = page.locator('.driving-detection-view');
    await set({ detection: detection(1) });
    await view.locator('img').waitFor(); await view.locator('.driving-detection-box').waitFor();
    const initialBlob = await view.locator('img').getAttribute('src');
    const initialMounts = await page.evaluate(() => window.fixture.mounts);
    assert.equal(initialMounts, 1); assert.equal(await page.getByTestId('fallback').count(), 0);
    results.push({ check: 'first real-decoded fixture image replaces initial camera surface exactly once', passed: true });
    await wait(2200);
    assert.equal(await view.getAttribute('data-ready'), 'true'); assert.equal(await view.getAttribute('data-fresh'), 'false');
    assert.equal(await view.locator('img').getAttribute('src'), initialBlob);
    assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('画面暂未更新').count(), 1);
    assert.equal(await page.evaluate(() => window.fixture.mounts), initialMounts);
    results.push({ check: 'measurement ages: stale background remains visible, boxes disappear and no live camera remount occurs', passed: true });
    transport.fail = true;
    for (const frame of [2, 3, 4]) { await set({ detection: detection(frame, { status: 'stale', age_ms: 3000 }) }); await wait(120); }
    assert.deepEqual(requestFrames, [1, 2, 3, 4], 'stale WS metadata can still ask latest endpoint for a recovery frame');
    assert.equal(await view.locator('img').getAttribute('src'), initialBlob);
    assert.equal(await page.evaluate(() => window.fixture.mounts), initialMounts);
    transport.fail = false; transport.corrupt = true;
    await set({ detection: detection(5) }); await wait(160);
    assert.equal(await view.locator('img').getAttribute('src'), initialBlob);
    results.push({ check: 'repeated HTTP failures, stale summaries and a corrupt JPEG retain the same last real frame without decoder restarts', passed: true });
    transport.corrupt = false; transport.delay = 2300;
    await set({ detection: detection(6) }); await wait(200);
    await set({ detection: detection(7) }); await wait(2400);
    assert.equal(await view.getAttribute('data-ready'), 'true'); assert.equal(await view.getAttribute('data-fresh'), 'false');
    assert.equal(await view.locator('img').count(), 1);
    assert.equal(await page.evaluate(() => window.fixture.mounts), initialMounts);
    results.push({ check: 'slow image beyond freshness budget stays as honest stale background; newer WS frames do not cancel it or mount live video', passed: true });
    transport.delay = 30;
    await set({ detection: detection(8) }); await wait(2400);
    await page.waitForFunction(() => document.querySelector('.driving-detection-view')?.dataset.frame === '8');
    // Frame 8 waited behind the slow in-flight request, so its original age
    // remains stale. A newly captured frame is required to restore boxes.
    await set({ detection: detection(9) });
    await page.waitForFunction(() => document.querySelector('.driving-detection-view')?.dataset.frame === '9');
    assert.equal(await view.getAttribute('data-fresh'), 'true'); assert.equal(await view.locator('.driving-detection-box').count(), 1);
    assert.equal(await view.getByText('画面暂未更新').count(), 0);
    assert.equal(await page.evaluate(() => window.fixture.mounts), initialMounts);
    results.push({ check: 'fresh decoded image replaces retained surface atomically and restores only matching fresh boxes', passed: true });
    await page.screenshot({ path: path.join(output, 'blackout-recovered-fixture.png') });
    await set({ detection: detection(10, { status: 'fault' }) }); await wait(100);
    assert.equal(await view.getAttribute('data-ready'), 'true'); assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('画面暂未更新').count(), 1);
    await set({ detection: detection(1, { camera_id: 33, generation: 2 }), cameraId: 33 });
    await wait(10); assert.equal(await view.locator('img').count(), 0);
    await view.locator('img').waitFor(); assert.equal(await view.getAttribute('data-camera-id'), '33');
    results.push({ check: 'same-source model fault clears boxes but true source/generation change clears old image and loads the new source', passed: true });
    await set({ detection: detection(2, { camera_id: 33, generation: 2, status: 'disabled' }) }); await wait(80);
    assert.equal(await view.locator('img').count(), 0);
    await set({ detection: detection(3, { camera_id: 33, generation: 2 }) }); await view.locator('img').waitFor();
    const lastBlob = await view.locator('img').getAttribute('src');
    const mountsBeforeDisconnect = await page.evaluate(() => window.fixture.mounts);
    await set({ connected: false, cameraId: null, parentId: null, worldId: null, detection: null }); await wait(180);
    assert.equal(await view.locator('img').getAttribute('src'), lastBlob);
    assert.equal(await view.getAttribute('data-ready'), 'true'); assert.equal(await view.getAttribute('data-fresh'), 'false');
    assert.equal(await view.locator('.driving-detection-box').count(), 0);
    assert.equal(await view.getByText('连接中断 · 保留末次画面').count(), 1);
    assert.equal(await page.evaluate(() => window.fixture.mounts), mountsBeforeDisconnect);
    await set({ connected: true, cameraId: 33, parentId: 26, worldId: 'fixture-world-a',
      detection: detection(4, { camera_id: 33, generation: 2 }) });
    await page.waitForFunction(() => document.querySelector('.driving-detection-view')?.dataset.frame === '4');
    assert.equal(await page.evaluate(() => window.fixture.mounts), mountsBeforeDisconnect);
    assert.equal(await view.getAttribute('data-fresh'), 'true');
    results.push({ check: 'temporary disconnect/missing IDs preserves visible image, clears boxes and same-source reconnect resumes without live-video remount', passed: true });
    transport.delay = 250;
    await set({ worldId: 'fixture-world-b', detection: detection(4, { camera_id: 33, generation: 2 }) });
    await wait(50); assert.equal(await view.locator('img').count(), 0, 'world replacement must clear old image despite reused IDs');
    await view.locator('img').waitFor(); assert.notEqual(await view.locator('img').getAttribute('src'), lastBlob);
    results.push({ check: 'explicit world replacement clears the old image even when camera/parent/generation numbers are reused', passed: true });
    assert.deepEqual(errors, []); assert.deepEqual(forbidden, []);
    results.push({ check: 'explicit disable releases image ownership; no JS errors or live-engine requests', passed: true });
    const report = { source: 'Isolated component fixture with saved real JPEG, no backend/CARLA connection', results, errors, forbidden, requestFrames };
    fs.writeFileSync(path.join(output, 'blackout-browser-results.json'), JSON.stringify(report, null, 2) + '\n');
    console.log(JSON.stringify({ passed: results.length, errors, forbidden }));
  } finally { if (browser) await browser.close(); await vite.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
