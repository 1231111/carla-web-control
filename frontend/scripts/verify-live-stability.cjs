// Read-only observation of the current page. Mutations and WS commands are
// blocked; this script never drives, reconnects, or changes the CARLA scene.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const output = path.resolve(__dirname, '../../docs/verification/visual-stability-2026-12-03');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: true, args: ['--autoplay-policy=no-user-gesture-required'] });
  const samples = [], messages = [], errors = [], blocked = [], images = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => {
      if (!['GET', 'HEAD'].includes(route.request().method())) {
        blocked.push({ method: route.request().method(), url: route.request().url() });
        return route.abort();
      }
      return route.continue();
    });
    await page.routeWebSocket('**/ws', socket => {
      const server = socket.connectToServer();
      socket.onMessage(message => blocked.push({ websocketCommand: String(message) }));
      server.onMessage(message => {
        try {
          const item = JSON.parse(String(message));
          if (item.type === 'sensor_telemetry') messages.push({ at: Date.now(),
            session: item.sensor_session, health: item.engine_health,
            vehicle: item.vehicle_status, sensors: Object.fromEntries(Object.entries(item.sensor_telemetry?.sensors || {})
              .map(([key, value]) => [key, { status: value.status, frame: value.frame, generation: value.generation,
                sensor_id: value.sensor_id, parent_id: value.parent_id, age_ms: value.age_ms, measured_hz: value.measured_hz }])) });
        } catch {}
        socket.send(message);
      });
    });
    page.on('response', response => {
      if (response.url().includes('/api/camera/detection/frame.jpg')) images.push({ at: Date.now(), status: response.status(), pairedHeader: Boolean(response.headers()['x-aistar-detection']) });
    });
    await page.goto('http://127.0.0.1:5174', { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.locator('.driving-hud').waitFor();
    for (let index = 0; index < 90; index++) {
      samples.push(await page.evaluate(() => {
        const rect = element => { if (!element) return null; const r = element.getBoundingClientRect();
          return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom }; };
        const detection = document.querySelector('.driving-detection-view');
        const image = detection?.querySelector('img');
        return { at: Date.now(), connection: document.querySelector('.conn')?.textContent,
          connectionClass: document.querySelector('.conn')?.className,
          ready: detection?.dataset.ready, fresh: detection?.dataset.fresh, frame: detection?.dataset.frame,
          image: image ? { complete: image.complete, width: image.naturalWidth, height: image.naturalHeight } : null,
          staleText: document.querySelector('.driving-detection-stale')?.textContent,
          boxes: document.querySelectorAll('.driving-detection-box').length,
          videoConsumers: document.querySelectorAll('.camera-feed').length,
          metrics: [...document.querySelectorAll('[data-driving-metric]')].map(element => ({ key: element.dataset.drivingMetric, value: element.querySelector('dd')?.textContent, rect: rect(element) })),
          sensors: [...document.querySelectorAll('.sensor-telemetry-card')].map(element => ({ key: element.dataset.sensor, status: element.dataset.status,
            primary: element.querySelector('.sensor-data-row strong')?.textContent, rect: rect(element.querySelector('.sensor-data-row')) })),
          document: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
          viewport: { width: innerWidth, height: innerHeight }, left: rect(document.querySelector('.left-screen')),
          forbiddenText: document.body.innerText.includes('后端接收距今'),
          oldPanels: document.querySelectorAll('.bottombar,.camera-detection-preview,.sensor-events-panel').length };
      }));
      await delay(350);
    }
    await page.screenshot({ path: path.join(output, 'live-stability-1920x1080.png') });
    const firstImage = samples.findIndex(sample => sample.ready === 'true');
    const retained = firstImage >= 0 ? samples.slice(firstImage) : [];
    const metrics = {};
    for (const key of ['speed', 'acceleration', 'heading']) {
      const firstValue = samples.findIndex(sample => sample.metrics.some(item => item.key === key && item.value && !item.value.includes('--')));
      metrics[key] = { firstValue, laterMissing: firstValue < 0 ? null : samples.slice(firstValue).filter(sample => sample.metrics.some(item => item.key === key && item.value?.includes('--'))).length };
    }
    const summary = { sampleCount: samples.length, fastPackets: messages.length, firstImage,
      afterFirstImageMissing: firstImage < 0 ? null : retained.filter(sample => sample.ready !== 'true' || !sample.image?.complete).length,
      distinctImageFrames: new Set(retained.map(sample => sample.frame)).size,
      sourceDimensions: [...new Set(retained.map(sample => `${sample.image?.width}x${sample.image?.height}`))],
      staleSamples: retained.filter(sample => sample.fresh !== 'true').length,
      staleSamplesWithBoxes: retained.filter(sample => sample.fresh !== 'true' && sample.boxes > 0).length,
      videoConsumersAfterImage: [...new Set(retained.map(sample => sample.videoConsumers))],
      connectionLabels: [...new Set(samples.map(sample => sample.connection))],
      sensorCount: [...new Set(samples.map(sample => sample.sensors.length))], metrics,
      layoutOverflow: samples.some(sample => sample.document.width > sample.viewport.width || sample.document.height > sample.viewport.height),
      forbiddenText: samples.some(sample => sample.forbiddenText), oldPanels: Math.max(...samples.map(sample => sample.oldPanels)),
      backendFeatures: { localEngineHealth: messages.some(message => message.health?.source === 'local_connection_health'),
        cachedVehicleControl: messages.some(message => message.vehicle?.ego?.control_source === 'carla_vehicle_control') },
      errors, blocked, imageRequests: images };
    fs.writeFileSync(path.join(output, 'live-stability.json'), JSON.stringify({ summary, samples, messages }, null, 2));
    console.log(JSON.stringify(summary, null, 2));
    assert.equal(errors.length, 0); assert.equal(blocked.length, 0);
    assert.deepEqual(summary.sensorCount, [6]); assert.equal(summary.layoutOverflow, false);
    assert.equal(summary.forbiddenText, false); assert.equal(summary.oldPanels, 0);
    assert.ok(firstImage >= 0, 'No actual decoded camera image arrived during observation');
    assert.equal(summary.afterFirstImageMissing, 0); assert.equal(summary.staleSamplesWithBoxes, 0);
    assert.deepEqual(summary.videoConsumersAfterImage, [0]);
    for (const result of Object.values(metrics)) { assert.ok(result.firstValue >= 0); assert.equal(result.laterMissing, 0); }
    if (process.argv.includes('--require-new-backend')) {
      assert.equal(summary.backendFeatures.localEngineHealth, true, 'New backend health not loaded');
      assert.equal(summary.backendFeatures.cachedVehicleControl, true, 'Real cached vehicle control not observed');
    }
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
