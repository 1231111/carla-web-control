// Actual UI observation; only GET/HEAD and server-to-client WS traffic pass.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const output = require('node:path').resolve(__dirname, '../../docs/verification/update-delay-2026-12-03');
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    const errors = [], blocked = [], samples = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => ['GET', 'HEAD'].includes(route.request().method()) ? route.continue()
      : (blocked.push(route.request().url()), route.abort()));
    await page.routeWebSocket('**/ws', socket => {
      const server = socket.connectToServer();
      socket.onMessage(message => blocked.push(String(message)));
      server.onMessage(message => socket.send(message));
    });
    await page.goto('http://127.0.0.1:5174', { waitUntil: 'domcontentloaded' });
    await page.locator('.sensor-delay-badge').first().waitFor();
    for (let count = 0; count < 105; count++) {
      samples.push(await page.evaluate(() => ({ at: performance.now(),
        numeric: [...document.querySelectorAll('.sensor-delay-badge')].map(element => element.dataset.delayMs),
        connection: document.querySelector('.conn')?.textContent,
        colors: [...document.querySelectorAll('.sensor-delay-badge')].map(element => getComputedStyle(element).color) })));
      await page.waitForTimeout(100);
    }
    // Inspect text outside the intended neutral delay label. The new label's
    // own words must not be mistaken for the old yellow freshness status.
    const labels = await page.evaluate(() => {
      const panel = document.querySelector('.sensor-telemetry-panel').cloneNode(true);
      panel.querySelectorAll('.sensor-delay-badge').forEach(element => element.remove());
      return { remainder: panel.textContent,
        coloredBadges: document.querySelectorAll('.sensor-card-header .sensor-status-live,.sensor-card-header .sensor-status-delayed,.sensor-card-header .sensor-status-stale').length };
    });
    const changes = [];
    for (let index = 1; index < samples.length; index++) if (samples[index].numeric[0] !== samples[index - 1].numeric[0]) changes.push(samples[index].at);
    const intervals = changes.slice(1).map((value, index) => value - changes[index]);
    const summary = { samples: samples.length, delayBadges: await page.locator('.sensor-delay-badge').count(),
      visibleOldStatusLabels: /更新中|停止更新|数据延迟|保留末次值/.test(labels.remainder),
      coloredBadges: labels.coloredBadges, delayChangeIntervalsMs: intervals,
      connectionLabels: [...new Set(samples.map(sample => sample.connection))], errors, blocked };
    fs.mkdirSync(output, { recursive: true });
    await page.screenshot({ path: output + '/live-delay-1920x1080.png' });
    fs.writeFileSync(output + '/live-delay.json', JSON.stringify({ summary, samples }, null, 2));
    console.log(JSON.stringify(summary));
    assert.equal(summary.delayBadges, 6); assert.equal(errors.length, 0); assert.equal(blocked.length, 0);
    assert.equal(summary.visibleOldStatusLabels, false); assert.equal(labels.coloredBadges, 0);
    assert.ok(intervals.length >= 1); assert.ok(intervals.every(value => value >= 2800));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
