// Native Vue/live-engine integration QA. Read-only against the existing world.
// HTTP: localhost:5173 GET/HEAD only. Engine WS: receive-only relay; every
// browser application message is intercepted and never forwarded upstream.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const workspace = path.resolve(__dirname, '../../..');
const output = path.join(workspace, 'docs/verification/vue-live-integration-2026-12-04');
const front = 'http://127.0.0.1:5173';
const requests = [], errors = [], consoleErrors = [], blocked = [], writes = [], sockets = [], checks = [], layouts = [], observations = [];
const socketByPage = new WeakMap();
let phase = 'setup', browser, activePage, pageCounter = 0;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const save = (name, value) => fs.writeFileSync(path.join(output, `page-${name}.json`), JSON.stringify(value, null, 2));
function check(name, condition, detail) { checks.push({ name, passed: !!condition, detail }); assert.ok(condition, `${name}: ${JSON.stringify(detail)}`); }
async function until(fn, message, timeout = 45000) {
  const start = Date.now(); let last;
  while (Date.now() - start < timeout) {
    try { const result = await fn(); if (result) return result; } catch (cause) { last = cause; }
    await pause(200);
  }
  throw new Error(`${message}${last ? `: ${last.message}` : ''}`);
}
function protect(page, name) {
  const entry = { page: name, opened: 0, active: 0, maxActive: 0, connectingOrClosingTransports: 0, maxTransportOverlap: 0, received: 0, closed: 0 };
  sockets.push(entry);
  socketByPage.set(page,entry);
  page.on('websocket', socket => {
    const url = new URL(socket.url());
    if (url.pathname !== '/engine-ws') return;
    entry.opened++; entry.connectingOrClosingTransports++;
    entry.maxTransportOverlap = Math.max(entry.maxTransportOverlap,entry.connectingOrClosingTransports);
    socket.on('framereceived', () => { entry.received++; });
    socket.on('close', () => { entry.connectingOrClosingTransports--; entry.closed++; });
  });
  page.on('pageerror', error => errors.push({ phase, page: name, message: error.message }));
  page.on('console', message => { if (message.type() === 'error') consoleErrors.push({ phase, page: name, message: message.text() }); });
  return entry;
}
function identity(status) {
  return { connected: status?.connected, map: status?.current_map ?? null,
    world: status?.world_id ?? status?.connection_health?.world_id ?? null,
    ego: status?.ego?.id ?? null, camera: status?.camera_geometry?.camera_id ?? null,
    camera_geometry: status?.camera_geometry ?? null,
    sensors: Object.fromEntries(Object.entries(status?.sensor_telemetry?.sensors ?? {}).map(([key, value]) => [key, {
      sensor_id: value.sensor_id, parent_id: value.parent_id, config: value.config
    }])) };
}
async function snapshot(page) {
  const value=await page.evaluate(() => {
    const live = document.querySelector('#app')?.__vue_app__?.config.globalProperties.$pinia?._s.get('live-engine');
    const status = live?.status, feed = live?.sensorFeed;
    return { route: location.pathname, connected: live?.connected, ws: live?.wsState, subscribers: live?.subscriberCount,
      rejected: live?.rejectedMessages, source: { map: status?.current_map ?? null,
        world: feed?.session?.world_id ?? status?.world_id ?? status?.connection_health?.world_id ?? null,
        ego: status?.ego?.id ?? feed?.session?.ego_id ?? null,
        camera: feed?.session?.camera_id ?? status?.camera_geometry?.camera_id ?? null },
      nativeVue: !!document.querySelector('#app')?.__vue_app__, iframes: document.querySelectorAll('iframe').length,
      wsReady: window.__liveQaSockets ? { maxOpen:window.__liveQaSockets.maxOpen,
        open:window.__liveQaSockets.items.filter(v=>v.readyState===WebSocket.OPEN).length } : null,
      sensorCards: document.querySelectorAll('.live-sensor-card').length,
      driver: (() => { const node = document.querySelector('[data-testid="live-driving-viewport"]'), image = node?.querySelector('img');
        return node ? { ready: node.dataset.ready, fresh: node.dataset.fresh, frame: node.dataset.frame,
          camera: node.dataset.cameraId, imageWidth: image?.naturalWidth, imageHeight: image?.naturalHeight,
          boxes: node.querySelectorAll('.detection-box').length } : null; })(),
      lidar: (() => { const node = document.querySelector('[data-testid="live-lidar-viewport"] canvas'); return node ? { ...node.dataset } : null; })(),
      visibleEngineBrand: /carla/i.test(document.body.innerText) };
  });
  const entry=socketByPage.get(page);
  if(entry&&value.wsReady) { entry.active=value.wsReady.open; entry.maxActive=Math.max(entry.maxActive,value.wsReady.maxOpen); }
  return value;
}
async function engineStatus(page) {
  const status = await page.evaluate(async () => { const response = await fetch('/engine-api/status', { cache: 'no-store' }); if (!response.ok) throw new Error(`Status HTTP ${response.status}`); return response.json(); });
  return identity(status);
}
async function stable(page) {
  await page.getByTestId('live-workstation').waitFor();
  return until(async () => { const value = await snapshot(page); return value.connected && value.driver?.ready === 'true' && Number(value.lidar?.pointCount) > 0 && value.lidar?.egoModelLoaded === 'research-suv' ? value : false; }, 'Real paired image, returns and SUV model did not become available');
}
function sameIdentity(name, observed, expected) {
  for (const key of ['map','ego','camera']) check(`${name}: same ${key}`, String(observed[key]) === String(expected[key]), { observed: observed[key], expected: expected[key] });
}
async function layout(page, name) {
  const result = await page.evaluate(() => {
    const rect = node => { if (!node) return null; const r = node.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }; };
    const intersect = (a,b) => a && b ? Math.max(0, Math.min(a.right,b.right)-Math.max(a.left,b.left)) * Math.max(0, Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)) : 0;
    const section = document.querySelector('[data-testid="live-lidar-viewport"]'), scene = section?.__vueParentComponent?.exposed?.getScene?.();
    let model = null, meshes = 0;
    if (scene?.egoVisual) {
      scene.scene.updateMatrixWorld(true); scene.camera.updateMatrixWorld(true);
      const canvas = scene.renderer.domElement.getBoundingClientRect(), points = [];
      scene.egoVisual.traverse(obj => {
        const box = obj.geometry?.boundingBox; if (!obj.isMesh || !box) return; meshes++;
        for (const x of [box.min.x,box.max.x]) for (const y of [box.min.y,box.max.y]) for (const z of [box.min.z,box.max.z]) {
          const p = scene.camera.position.clone().set(x,y,z).applyMatrix4(obj.matrixWorld).project(scene.camera);
          if (p.z >= -1 && p.z <= 1) points.push({ x: canvas.left + (p.x+1)*canvas.width/2, y: canvas.top + (1-p.y)*canvas.height/2 });
        }
      });
      if (points.length) model = { left: Math.min(...points.map(p=>p.x)), top: Math.min(...points.map(p=>p.y)), right: Math.max(...points.map(p=>p.x)), bottom: Math.max(...points.map(p=>p.y)) };
    }
    const caption = [...document.querySelectorAll('.lidar-caption > *')].map(rect), overlaps = [];
    caption.forEach((a,i) => caption.slice(i+1).forEach((b,j) => { const area = intersect(a,b); if (area > 1) overlaps.push({ a:i,b:i+j+1,area }); }));
    return { width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight, badges: document.querySelectorAll('.live-topbar [data-testid="live-engine-connection"]').length,
      adminSidebar: !!document.querySelector('[data-testid="admin-sidebar"]'), viewports: [...document.querySelectorAll('.live-viewports > *')].map(rect),
      caption, captionOverlaps: overlaps, settings: rect(document.querySelector('.lidar-render-options')), model, modelMeshes: meshes,
      settingsModelOverlap: intersect(rect(document.querySelector('.lidar-render-options')), model) };
  });
  layouts.push({ name, ...result });
  check(`${name}: no document overflow`, result.scrollWidth <= result.width + 1 && result.scrollHeight <= result.height + 1, result);
  if (result.viewports.length) {
    check(`${name}: single top engine badge`, result.badges === 1 && !result.adminSidebar, { badges: result.badges, adminSidebar: result.adminSidebar });
    check(`${name}: caption labels do not overlap`, result.captionOverlaps.length === 0, result.captionOverlaps);
    if (result.settings) check(`${name}: settings do not cover SUV`, result.model && result.modelMeshes > 0 && result.settingsModelOverlap === 0, { model: result.model, meshes: result.modelMeshes, overlap: result.settingsModelOverlap });
  }
  return result;
}
async function shot(page, name) { await page.screenshot({ path: path.join(output, `page-${name}.png`) }); }
async function observeCadence(page) {
  return page.evaluate(async () => {
    const start = performance.now(), samples = [];
    while (performance.now() - start < 7200) {
      samples.push({ elapsed: Math.round(performance.now()-start), cards: [...document.querySelectorAll('.live-sensor-card')].map(node => ({ key: node.dataset.sensor,
        values: [...node.querySelectorAll('.sensor-readings dd')].map(row => row.textContent.trim()), delay: node.querySelector('.update-delay')?.textContent.trim(),
        bodyEmpty: !!node.querySelector('.sensor-empty') })), driverFrame: document.querySelector('.live-driving')?.dataset.frame,
        pointCount: document.querySelector('.lidar-scene canvas')?.dataset.pointCount,
        scanFrame: document.querySelector('.lidar-scene canvas')?.dataset.scanFrame });
      await new Promise(resolve => setTimeout(resolve,100));
    }
    return samples;
  });
}
function analyzeCadence(samples) {
  const result = {};
  for (const key of ['lidar','camera','radar','gnss','imu','ultrasonic']) {
    const changes = field => { let prior, times = []; for (const sample of samples) { const card = sample.cards.find(v=>v.key===key), value = JSON.stringify(card?.[field]); if (prior !== undefined && prior !== value) times.push(sample.elapsed); prior = value; } return { times, intervals: times.slice(1).map((v,i)=>v-times[i]) }; };
    result[key] = { readouts: changes('values'), delays: changes('delay'), everEmpty: samples.some(s=>s.cards.find(c=>c.key===key)?.bodyEmpty) };
  }
  return result;
}

async function main() {
  fs.mkdirSync(output,{recursive:true});
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless:true, args:['--enable-unsafe-swiftshader'] });
  const context = await browser.newContext({ viewport:{width:1920,height:1080}, serviceWorkers:'block' });
  await context.addInitScript(() => {
    // Observes native readyState, including the moment each socket opens. A
    // previous socket in CLOSING is not a second active engine subscriber.
    const NativeWebSocket=window.WebSocket, state={items:[],maxOpen:0};
    window.__liveQaSockets=state;
    window.WebSocket=class extends NativeWebSocket {
      constructor(url,protocols) {
        super(url,protocols);
        if(new URL(String(url),location.href).pathname==='/engine-ws') {
          state.items.push(this);
          const observe=()=>{state.maxOpen=Math.max(state.maxOpen,state.items.filter(value=>value.readyState===NativeWebSocket.OPEN).length);};
          this.addEventListener('open',observe); this.addEventListener('close',observe);
        }
      }
    };
  });
  // The context guard precedes the first page and every future popup, so no
  // initial engine socket can escape receive-only interception.
  await context.routeWebSocket('**/*', route => {
    const url = new URL(route.url());
    if (url.origin !== front.replace('http:', 'ws:') || url.pathname !== '/engine-ws') {
      route.onMessage(message => blocked.push({ phase, kind:'development-ws-message', url:route.url(), message:String(message).slice(0,100) }));
      return;
    }
    const server = route.connectToServer();
    route.onMessage(message => writes.push({ phase, url:route.url(), payload:String(message).slice(0,500) }));
    server.onMessage(message => route.send(message));
    route.onClose((code,reason) => server.close({code,reason}));
    server.onClose((code,reason) => route.close({code,reason}));
  });
  context.on('page', page => protect(page,`tab-${++pageCounter}`));
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), method = request.method();
    if (url.protocol === 'blob:' || url.protocol === 'data:') return route.continue();
    const allowed = url.origin === front && ['GET','HEAD'].includes(method);
    requests.push({ phase, at:Date.now(), method, path:url.pathname, url:request.url(), allowed });
    if (!allowed) { blocked.push({ phase, method, url:request.url() }); return route.abort(); }
    return route.continue();
  });
  const page = await context.newPage(); activePage=page;
  phase='homepage'; await page.goto(front,{waitUntil:'domcontentloaded'}); await page.getByTestId('dashboard-view').waitFor();
  await until(async()=> (await snapshot(page)).connected,'Homepage did not observe real engine');
  const before=await engineStatus(page); save('session-before',before);
  check('existing session connected',before.connected === true,before);
  observations.push({phase,...await snapshot(page)}); await layout(page,'homepage-1920'); await shot(page,'homepage-1920x1080');
  phase='control-readonly'; await page.locator('a[href="/closed-loop"]').first().click(); await page.getByTestId('live-control-view').waitFor();
  await until(async()=> (await snapshot(page)).connected,'Control page did not observe same session');
  const control=await snapshot(page); observations.push({phase,...control}); sameIdentity('control',control.source,before);
  check('control actions available without automatic execution',await page.getByTestId('live-autopilot-start').count() === 1 && await page.getByTestId('manual-takeover-toggle').count() === 1,true);
  await shot(page,'control-1920x1080'); await layout(page,'control-1920');
  phase='workspace-1920'; await page.locator('a[href="/sim-workstation"]').first().click();
  const first=await stable(page); observations.push({phase,...first}); sameIdentity('workspace',first.source,before);
  check('native Vue without iframe',first.nativeVue && first.iframes===0,first);
  check('six measured sensor cards',first.sensorCards===6,first.sensorCards);
  check('original 2K paired image',first.driver.imageWidth===before.camera_geometry.width && first.driver.imageHeight===before.camera_geometry.height,first.driver);
  check('no visible engine brand',!first.visibleEngineBrand,true);
  await layout(page,'workspace-1920'); await shot(page,'workspace-1920x1080');
  const samples=await observeCadence(page), cadence=analyzeCadence(samples); save('cadence',{samples,cadence});
  await shot(page,'workspace-1920x1080');
  check('six cards remain available across observation',samples.every(s=>s.cards.length===6) && Object.values(cadence).every(v=>!v.everEmpty),cadence);
  check('same-frame pictures continue updating',new Set(samples.map(s=>s.driverFrame)).size>1,new Set(samples.map(s=>s.driverFrame)).size);
  check('LiDAR continues updating',new Set(samples.map(s=>s.scanFrame)).size>1,new Set(samples.map(s=>s.scanFrame)).size);
  for (const [key,value] of Object.entries(cadence)) {
    check(`${key}: no rapid readout changes`,value.readouts.intervals.every(v=>v>=800),value.readouts);
    check(`${key}: delay changes stay near 3s cadence`,value.delays.intervals.every(v=>v>=2600),value.delays);
  }
  phase='local-display-controls';
  for (const [label,preset] of [['俯视','top'],['相机视角','camera'],['点云视角','pointcloud']]) {
    await page.getByRole('button',{name:label,exact:true}).click();
    await until(()=>page.locator('.lidar-scene canvas').getAttribute('data-view-preset').then(v=>v===preset),'Local camera preset failed',5000);
    checks.push({name:`local ${label} view`,passed:true});
  }
  await page.getByRole('button',{name:/显示设置/}).click(); await layout(page,'settings-1920'); await shot(page,'settings-1920x1080');
  await page.getByRole('button',{name:/显示设置/}).click();
  await page.locator('.sensors-toolbar button').click(); check('sensor local collapse',await page.locator('.live-sensor-card').count()===0,true);
  await page.locator('.sensors-toolbar button').click(); await until(()=>page.locator('.live-sensor-card').count().then(v=>v===6),'Sensor expansion failed',5000);
  phase='workspace-1366'; await page.setViewportSize({width:1366,height:768}); await stable(page); await layout(page,'workspace-1366'); await shot(page,'workspace-1366x768');
  await page.getByRole('button',{name:/显示设置/}).click(); await layout(page,'settings-1366'); await shot(page,'settings-1366x768'); await page.getByRole('button',{name:/显示设置/}).click();
  phase='workspace-exit'; await page.getByRole('link',{name:'返回管理平台'}).click(); await page.getByTestId('dashboard-view').waitFor();
  const exitAt=Date.now(); await pause(1700);
  check('no pointcloud or image requests after workstation unmount',!requests.some(r=>r.at>exitAt+300 && /^\/engine-api\/(lidar|camera\/detection\/frame.jpg)/.test(r.path)),requests.filter(r=>r.at>exitAt+300 && r.path.startsWith('/engine-api')));
  const returned=await until(async()=> { const value=await snapshot(page); return value.connected && value.source.map && value.source.ego!==null && value.source.camera!==null ? value : false; },'Returned homepage did not re-observe a complete real session');
  observations.push({phase,...returned}); sameIdentity('returned homepage',returned.source,before);
  check('admin footer keeps one shared subscription',returned.subscribers>=1 && returned.ws==='open',returned);
  phase='header-entry';
  const popupPromise=page.waitForEvent('popup'); await page.getByTestId('open-workstation').click(); const popup=await popupPromise; activePage=popup;
  await popup.reload({waitUntil:'domcontentloaded'});
  const popupState=await stable(popup); observations.push({phase,...popupState}); sameIdentity('header opened workstation',popupState.source,before);
  await popup.close(); activePage=page;
  phase='repeat-entry'; await page.locator('a[href="/sim-workstation"]').first().click(); await stable(page);
  await page.reload({waitUntil:'domcontentloaded'}); const reloaded=await stable(page); observations.push({phase,...reloaded}); sameIdentity('reloaded workspace',reloaded.source,before);
  await shot(page,'workspace-reloaded-1366x768');
  const after=await engineStatus(page); save('session-after',after);
  check('map, vehicle, camera and all sensor identities/configuration preserved',JSON.stringify(after)===JSON.stringify(before),{before,after});
  check('no JavaScript exceptions',errors.length===0,errors);
  check('no HTTP mutation or external origin attempted',blocked.filter(v=>v.kind!=='development-ws-message').length===0,blocked);
  check('no client application WS message forwarded or attempted',writes.length===0,writes);
  check('one engine WebSocket at a time per tab',sockets.every(v=>v.maxActive<=1),sockets);
  check('no React or legacy frontend requests',!requests.some(r=>/5174|react(?:-dom)?(?:[./?@]|$)|frontend\/src\/main.jsx/i.test(r.url)),true);
  const engineRequests=requests.filter(r=>r.path.startsWith('/engine-api/'));
  const buckets={}; for(const request of engineRequests) {const bucket=Math.floor(request.at/1000);buckets[bucket]=(buckets[bucket]||0)+1;}
  check('bounded engine request rate',Math.max(0,...Object.values(buckets))<=25,{maxPerSecond:Math.max(0,...Object.values(buckets)),total:engineRequests.length});
  console.log(`PASS ${checks.length} checks; ${samples.length} cadence observations; GET-only ${requests.length} requests; real session ${before.map}/${before.ego}/${before.camera}`);
  save('result',{success:true,generatedAt:new Date().toISOString(),checks,layouts,observations,sockets,requests,errors,consoleErrors,blocked,writes,
    limits:['Read-only browser observation, no vehicle motion command, world reload, actor creation, configuration or backend restart.',
      'Detector self-vehicle exclusion changes are not loaded in the existing backend; this QA does not claim self boxes are removed.',
      'Update delay is backend-receipt-to-page measurable age; not complete capture-to-display end-to-end latency.',
      'Short headless-browser observation does not certify 60fps, 10Hz throughput or long-duration hardware stability.']});
}
main().catch(async error=>{
  console.error(error.stack||String(error));
  save('failure',{phase,error:error.stack||String(error),checks,layouts,observations,sockets,requests,errors,consoleErrors,blocked,writes});
  if(activePage&&!activePage.isClosed()) await shot(activePage,'failure').catch(()=>{});
  process.exitCode=1;
}).finally(async()=>{ if(browser) await browser.close(); });
