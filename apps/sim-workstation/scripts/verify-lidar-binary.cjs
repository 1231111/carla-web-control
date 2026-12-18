// Isolated Vue LiDAR performance fixture. No CARLA/backend API is contacted.
// Usage: node scripts/verify-lidar-binary.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const runtime = process.env.CODEX_RUNTIME_NODE_MODULES || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || path.join(runtime, 'playwright'));
// Reuse the already-installed ws implementation bundled with Playwright.
const { wsServer: WebSocketServer } = require(path.join(runtime, 'playwright-core/lib/utilsBundle.js'));
const root = path.resolve(__dirname, '..');
const output = path.resolve(root, '../../docs/verification/lidar-binary-2026-12-02');
const targetFrames = 120;
const sourceIntervalMs = 100;

function fixtureBody(count) {
  const body = Buffer.allocUnsafe(count * 16);
  for (let i = 0; i < count; i++) {
    const angle = (i % 2048) / 2048 * Math.PI * 2;
    const ring = Math.floor(i / 2048);
    const distance = 8 + ring * 0.7;
    body.writeFloatLE(Math.cos(angle) * distance, i * 16);
    body.writeFloatLE(Math.sin(angle) * distance, i * 16 + 4);
    body.writeFloatLE(-2.2 + (i % 17) * 0.04, i * 16 + 8);
    body.writeFloatLE((i % 101) / 100, i * 16 + 12);
  }
  return body;
}
const bodyNormal = fixtureBody(126842), bodyGrowth = fixtureBody(250000);
function packet(sequence, growth = false) {
  const body = growth ? bodyGrowth : bodyNormal;
  const header = Buffer.alloc(48);
  header.writeUInt32LE(0x314c4841, 0); header.writeUInt32LE(1, 4);
  header.writeUInt32LE(sequence, 8); header.writeUInt32LE(body.length / 16, 12);
  header.writeDoubleLE(sequence / 10, 16);
  [0, 0, 2.4, 0, 0, 0].forEach((v, i) => header.writeFloatLE(v, 24 + i * 4));
  return Buffer.concat([header, body]);
}
const percentile = (values, q) => [...values].sort((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * q))] || 0;

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const { createServer } = await import(pathToFileURL(path.join(root, 'node_modules/vite/dist/node/index.js')).href);
  const serverStats = { produced: 0, sent: 0, acknowledged: 0, coalesced: 0, invalidAcknowledgements: 0, firstProduceAt: 0, lastProduceAt: 0 };
  let interval, browser, clientSocket, inFlight = null, latest = null, sequence = 0;
  const websocket = new WebSocketServer({ noServer: true, perMessageDeflate: false });
  const send = () => {
    if (!clientSocket || clientSocket.readyState !== 1 || inFlight !== null || !latest) return;
    const frame = latest; latest = null; inFlight = frame.sequence;
    clientSocket.send(frame.buffer, { binary: true }); serverStats.sent++;
  };
  const vite = await createServer({ root, configFile: false, server: { host: '127.0.0.1', port: 5175, strictPort: true, hmr: false },
    plugins: [{ name: 'isolated-lidar-fixture', configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (req.url?.split('?')[0] !== '/__lidar_binary_qa__') return next();
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end(`<!doctype html><html><head><meta charset="utf-8"><style>
          body{margin:0;background:#05070a;color:#e6f1ff;font:13px system-ui}#label{position:absolute;z-index:5;top:0;left:0;right:0;background:#704414;padding:12px;text-align:center}#viewport{position:absolute;inset:80px 0 80px}#stats{position:absolute;z-index:5;bottom:0;left:0;right:0;background:#0b1326;padding:12px;white-space:pre-wrap}#hint{position:absolute;top:52px;left:16px;color:#93b2d9}
          </style></head><body><div id="label">隔离性能测试数据 · 126,842 点 × 10 Hz · 非真实 CARLA / 非传感器性能结论</div><div id="hint">原始 XYZI 二进制 → 本地 WebSocket → LidarBinaryClient → LidarView GPU shader</div><div id="viewport"></div><div id="stats">等待测试帧</div><script type="module">
          import {LidarView} from '/src/modules/simulation/views/lidarView.ts';
          import {LidarBinaryClient} from '/src/modules/simulation/runtime/lidarBinary.ts';
          const view = new LidarView(document.getElementById('viewport'));
          const client = new LidarBinaryClient('/__lidar_binary_ws__');
          window.qa={received:[],submitted:[],buffers:[],errors:[],statuses:[],growth:null};
          const initialBuffer=view.externalData;
          let firstVersion=null;
          // §71 retired the demo cloud. Capacity is not the number of points drawn.
          function cloudState() {
            const clouds = [];
            view.scene.traverse(object => { if (object.isPoints) clouds.push(object); });
            return { externalOnly: clouds.length === 1 && clouds[0] === view.externalCloud,
              drawCount: view.externalCloud.geometry.drawRange.count };
          }
          window.qa.beforeSource = cloudState();
          view.setExternalMode(true);
          client.onFrame=frame=>{
            const now=performance.now();
            window.qa.received.push({sequence:frame.sequence,count:frame.points.length/4,at:now});
            view.setExternalBinaryFrame(frame.points,frame);
          };
          client.onReset=()=>view.clearExternalFrame();
          client.onStatus=(state,reason)=>{window.qa.statuses.push({state,reason});if(state==='error')window.qa.errors.push(reason);};
          view.setFrameConsumedHandler(sequence=>{
            const stats=view.getExternalStats(), pointCount=view.externalCloud.geometry.drawRange.count;
            const gl=view.renderer.getContext(), glError=gl.getError();
            window.qa.submitted.push({sequence,at:performance.now(),cpuSubmitMs:stats.cpuSubmitMs,fps:stats.fps,pointCount,
              reused:sequence<=${targetFrames}?view.externalData===initialBuffer:true,glError,capacity:stats.capacity,
              version:view.externalData.version,externalOnly:cloudState().externalOnly});
            document.getElementById('stats').textContent='测试数据 '+pointCount.toLocaleString()+' 点 | 接收 '+client.stats.received+' 帧 | 渲染提交 '+stats.uploaded+' 帧 | FPS '+stats.fps.toFixed(1)+' | CPU enqueue '+stats.cpuSubmitMs.toFixed(2)+' ms（非GPU完成）';
            client.acknowledge(sequence);
            if(sequence>${targetFrames})window.qa.growth={pointCount,capacity:stats.capacity,replaced:view.externalData!==initialBuffer};
          });
          window.snapshot=()=>({qa:window.qa,client:{...client.stats},renderer:view.getExternalStats(),
            context:{vendor:view.renderer.getContext().getParameter(view.renderer.getContext().VENDOR),renderer:view.renderer.getContext().getParameter(view.renderer.getContext().RENDERER)},
            memory:{...view.renderer.info.memory}});
          window.clearSource=()=>{client.close();return cloudState();};
          window.finish=()=>{client.close();view.dispose()};client.connect();
          </script></body></html>`);
      });
      server.httpServer.on('upgrade', (request, socket, head) => {
        if (request.url !== '/__lidar_binary_ws__') return;
        websocket.handleUpgrade(request, socket, head, ws => websocket.emit('connection', ws, request));
      });
    } }] });
  websocket.on('connection', socket => {
    clientSocket = socket;
    socket.on('message', raw => {
      try {
        const message = JSON.parse(raw.toString());
        if (message.type === 'lidar_ack' && message.sequence === inFlight) {
          inFlight = null; serverStats.acknowledged++; send();
        } else serverStats.invalidAcknowledgements++;
      } catch { serverStats.invalidAcknowledgements++; }
    });
    const started = performance.now();
    const produce = () => {
      if (sequence >= targetFrames) return;
      const next = { sequence: ++sequence, buffer: packet(sequence) }; serverStats.produced++;
      const now = performance.now(); if (!serverStats.firstProduceAt) serverStats.firstProduceAt = now; serverStats.lastProduceAt = now;
      if (latest) serverStats.coalesced++;
      latest = next; send();
      // Absolute deadlines prevent Windows timer granularity from accumulating drift.
      if (sequence < targetFrames) interval = setTimeout(produce, Math.max(0, started + (sequence + 1) * sourceIntervalMs - performance.now()));
    };
    interval = setTimeout(produce, sourceIntervalMs);
  });
  try {
    await vite.listen();
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
    const browserErrors = [];
    page.on('pageerror', error => browserErrors.push(error.message));
    page.on('console', message => { if (message.type() === 'error' && /WebGL|THREE|GL_INVALID|shader/i.test(message.text())) browserErrors.push(message.text()); });
    // Reject accidental backend traffic in this isolated fixture.
    await page.route('**/api/**', route => route.abort('blockedbyclient'));
    await page.goto('http://127.0.0.1:5175/__lidar_binary_qa__', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(target => window.qa?.submitted?.length >= target || window.qa?.errors?.length > 0, targetFrames, { timeout: 30000 });
    const normal = await page.evaluate(() => window.snapshot());
    const submits = normal.qa.submitted.filter(frame => frame.sequence <= targetFrames);
    assert.equal(submits.length, targetFrames, 'all 120 fixture frames must reach CPU renderer submission');
    assert.ok(submits.every(frame => frame.pointCount === 126842 && frame.reused && frame.glError === 0));
    assert.equal(normal.client.rejected, 0); assert.equal(normal.renderer.droppedPending, 0);
    await page.screenshot({ path: path.join(output, 'binary-fixture-126842.png') });
    // Capacity growth is also exercised over the same real binary WebSocket.
    sequence++; serverStats.produced++; latest = { sequence, buffer: packet(sequence, true) }; send();
    await page.waitForFunction(() => window.qa?.growth?.pointCount === 250000, {}, { timeout: 10000 });
    const final = await page.evaluate(() => window.snapshot());
    assert.ok(final.qa.growth.replaced && final.qa.growth.capacity >= 250000);
    assert.deepEqual(final.qa.beforeSource, { externalOnly: true, drawCount: 0 });
    assert.ok(final.qa.submitted.every(frame => frame.externalOnly), 'only the external point cloud may be present');
    assert.deepEqual(await page.evaluate(() => window.clearSource()), { externalOnly: true, drawCount: 0 });
    assert.equal(final.renderer.droppedPending, 0);
    assert.ok(final.qa.submitted.every(frame => frame.glError === 0)); assert.deepEqual(browserErrors, []);
    const first=normal.qa.received[0],last=normal.qa.received.at(-1);
    const receivedHz=(normal.qa.received.length-1)*1000/(last.at-first.at);
    const times=submits.map(frame=>frame.cpuSubmitMs);
    const fps=submits.filter(frame=>frame.sequence>=15).map(frame=>frame.fps);
    const report={date:'2026-12-02',source:'isolated deterministic fixture over real localhost WebSocket; not CARLA evidence',
      command:'node scripts/verify-lidar-binary.cjs',configuration:{points:126842,sourceHz:10,frames:targetFrames,headerBytes:48,viewport:'1920x1080',deviceScaleFactor:1,chromeExecutable:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe'},
      receive:{frames:normal.client.received,actualHz:receivedHz,reportedLastWindowHz:normal.client.receivedHz,rejected:normal.client.rejected,coalesced:normal.client.coalesced,bytes:normal.client.bytes},
      render:{submitted:normal.renderer.uploaded,fps:{p50:percentile(fps,.5),p05:percentile(fps,.05),minimum:Math.min(...fps)},
        cpuSubmitMs:{p50:percentile(times,.5),p95:percentile(times,.95),max:Math.max(...times),meaning:'CPU typed-array copy and renderer.render enqueue; not GPU completion'},
        exactPointCountEveryFrame:submits.every(frame=>frame.pointCount===126842),sameInterleavedBufferEveryNormalFrame:submits.every(frame=>frame.reused),droppedPending:normal.renderer.droppedPending,capacity:normal.renderer.capacity},
      capacityGrowth:final.qa.growth,server:{...serverStats,actualNormalSourceHz:(targetFrames-1)*1000/(serverStats.lastProduceAt-serverStats.firstProduceAt)},graphics:normal.context,browserErrors,glErrors:final.qa.submitted.filter(frame=>frame.glError!==0),
      samples:normal.qa.submitted};
    fs.writeFileSync(path.join(output,'browser-performance.json'),JSON.stringify(report,null,2));
    console.log(JSON.stringify({...report,samples:`${report.samples.length} samples written to browser-performance.json`},null,2));
    await page.evaluate(()=>window.finish());
  } finally {
    if(interval)clearInterval(interval);
    clientSocket?.terminate(); websocket.close();
    if(browser)await browser.close();
    await vite.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1});
