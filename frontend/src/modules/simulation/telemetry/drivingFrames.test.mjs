import test from 'node:test';
import assert from 'node:assert/strict';
import { detectionSource, frameStillDrawable, imageWorldScope, LatestDetectionFrameLoader,
  pairedDetectionHeader, retainedImageSource } from './drivingFrames.mjs';

const item = (frame, source = [32, 26, 1], extra = {}) => ({ receivedAt: 100,
  result: { cameraId: source[0], parentId: source[1], generation: source[2], frame,
    ageMs: 10, drawable: true, timing: { staleAfterMs: 2000 }, ...extra } });
const tick = () => new Promise(resolve => setImmediate(resolve));
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const header = extra => Buffer.from(JSON.stringify({ status: 'live', source: 'onnx', model: '道路检测模型',
  age_ms: 40, image_frame: 105, camera_id: 32, parent_id: 26, generation: 1,
  image_width: 2560, image_height: 1440, preview_width: 2560, preview_height: 1440,
  configured_hz: 5, preview_available: true, preview_frame: 105,
  detections: [{ label: 'person', confidence: .8, bbox: [500, 300, 800, 1100] }], ...extra }), 'utf8').toString('base64');

test('latest response metadata decodes UTF8 and pairs the actual newer frame with its own boxes', () => {
  const result = pairedDetectionHeader(header(), item(100).result, 500);
  assert.equal(result.frame, 105);
  assert.equal(result.ageMs, 40);
  assert.equal(result.model, '道路检测模型');
  assert.equal(result.detections[0].label, 'person');
  assert.deepEqual(result.detections[0].bbox, [500, 300, 800, 1100]);
  assert.equal(pairedDetectionHeader(null, item(100).result, 500), null);
});

test('malformed, older, wrong-source or unpaired response headers are rejected', () => {
  for (const encoded of ['not base64', Buffer.from('not JSON').toString('base64'),
    header({ camera_id: 99 }), header({ parent_id: 99 }), header({ generation: 2 }),
    header({ image_frame: 99, preview_frame: 99 }), header({ preview_frame: 104 }),
    header({ preview_available: false }), header({ age_ms: null }), header({ source: 'actor_truth' })]) {
    assert.throws(() => pairedDetectionHeader(encoded, item(100).result, 500));
  }
});

test('header paired result replaces outdated requested metadata and skips pending frames it overtook', async () => {
  let now = 100;
  const response = deferred(), requests = [], published = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => now, publish: value => published.push(value), release() {},
    load(result) { requests.push(result.frame); return response.promise; } });
  loader.submit(item(100)); loader.submit(item(101)); loader.submit(item(103));
  now = 2300; // The old requested metadata would already be too old.
  const paired = pairedDetectionHeader(header(), item(100).result, 2250);
  response.resolve({ url: 'blob:105', result: paired, receivedAt: 2250 }); await tick();
  assert.equal(loader.displayed.result.frame, 105);
  assert.equal(loader.displayed.result.detections[0].label, 'person');
  assert.equal(loader.displayed.receivedAt, 2250);
  assert.equal(loader.pending, null);
  assert.deepEqual(requests, [100]);
  loader.submit(item(104)); assert.deepEqual(requests, [100]);
  now = 4210; assert.equal(loader.expire(), true);
  assert.equal(loader.displayed.result.frame, 105, 'expired image remains as a clearly stale background');
  assert.equal(frameStillDrawable(loader.displayed, now), false);
  loader.stop();
});

test('loader rejects a wrong-source latest resource even if the loader transport returns it', async () => {
  const released = [];
  const wrong = item(105, [99, 26, 1]).result;
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {},
    release: value => released.push(value), load: () => Promise.resolve({ url: 'blob:wrong', result: wrong, receivedAt: 100 }) });
  loader.submit(item(100)); await tick();
  assert.equal(loader.displayed, null);
  assert.equal(released[0].url, 'blob:wrong');
  loader.stop();
});

test('new incoming frames do not starve a slower download and only the newest pending frame follows', async () => {
  const requests = [], published = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => 100,
    load(result, signal) { const response = deferred(); requests.push({ result, signal, response }); return response.promise; },
    publish: value => published.push(value), release: value => released.push(value) });
  loader.submit(item(100));
  loader.submit(item(101)); loader.submit(item(102)); loader.submit(item(103));
  assert.equal(requests.length, 1);
  assert.equal(requests[0].signal.aborted, false);
  requests[0].response.resolve({ url: 'blob:100' }); await tick();
  assert.equal(published.at(-1).result.frame, 100);
  assert.equal(published.at(-1).resource.url, 'blob:100');
  assert.equal(requests.length, 2);
  assert.equal(requests[1].result.frame, 103);
  assert.equal(loader.displayed.result.frame, 100, 'keep last decoded pair while newer image downloads');
  requests[1].response.resolve({ url: 'blob:103' }); await tick();
  assert.equal(published.at(-1).result.frame, 103);
  assert.deepEqual(released, [{ url: 'blob:100' }]);
  loader.stop();
});

test('source changes abort the old image and late responses cannot replace the new source', async () => {
  const requests = [], published = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => 100,
    load(result, signal) { const response = deferred(); requests.push({ result, signal, response }); return response.promise; },
    publish: value => published.push(value), release: value => released.push(value) });
  loader.submit(item(100));
  loader.submit(item(1, [33, 26, 2]));
  assert.equal(requests[0].signal.aborted, true);
  requests[1].response.resolve({ url: 'blob:new' }); await tick();
  requests[0].response.resolve({ url: 'blob:old' }); await tick();
  assert.equal(published.at(-1).resource.url, 'blob:new');
  assert.equal(loader.displayed.result.cameraId, 33);
  assert.deepEqual(released, [{ url: 'blob:old' }]);
  loader.stop();
});

test('exact frames are requested once and missing frames recover on a newer result', async () => {
  const requests = [], errors = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {}, release() {},
    onError: error => errors.push(error.message),
    load(result) { requests.push(result.frame); return result.frame === 100 ? Promise.reject(new Error('404')) : Promise.resolve({ url: 'blob:101' }); } });
  loader.submit(item(100)); await tick();
  loader.submit(item(100)); await tick();
  assert.deepEqual(requests, [100]); assert.deepEqual(errors, ['404']);
  loader.submit(item(101)); await tick();
  assert.equal(loader.displayed.result.frame, 101);
  loader.stop();
});

test('time spent downloading counts toward image age; late decoded image is only a stale background', async () => {
  let now = 100;
  const response = deferred(), published = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => now, publish: value => published.push(value),
    release: value => released.push(value), load: () => response.promise });
  loader.submit(item(100)); now = 2100;
  response.resolve({ url: 'blob:stale' }); await tick();
  assert.equal(loader.displayed.resource.url, 'blob:stale');
  assert.equal(frameStillDrawable(loader.displayed, now), false);
  assert.equal(loader.expire(), true);
  assert.equal(published.at(-1).resource.url, 'blob:stale');
  assert.deepEqual(released, []);
  loader.stop();
  assert.deepEqual(released, [{ url: 'blob:stale' }]);
});

test('a frozen displayed image loses fresh boxes but keeps its Blob without more WS messages', async () => {
  let now = 100;
  const released = [], published = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => now, publish: value => published.push(value),
    release: value => released.push(value), load: () => Promise.resolve({ url: 'blob:100' }) });
  loader.submit(item(100)); await tick();
  now = 2089; assert.equal(loader.expire(), false); assert.notEqual(loader.displayed, null);
  now = 2090; assert.equal(loader.expire(), true); assert.notEqual(loader.displayed, null);
  assert.equal(frameStillDrawable(loader.displayed, now), false);
  assert.equal(published.at(-1).resource.url, 'blob:100'); assert.deepEqual(released, []);
  loader.stop();
  assert.deepEqual(released, [{ url: 'blob:100' }]);
});

test('stale WS metadata can request latest and publish a newer fresh paired response', async () => {
  const stale = pairedDetectionHeader(header({ age_ms: 3000 }), item(100).result, 100);
  assert.equal(stale.status, 'stale'); assert.equal(stale.drawable, false);
  const loaded = [];
  const latest = pairedDetectionHeader(header({ image_frame: 110, preview_frame: 110 }), stale, 100);
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {}, release() {},
    load(result) { loaded.push(result); return Promise.resolve({ url: 'blob:fresh', result: latest, receivedAt: 100 }); } });
  loader.submit({ result: stale, receivedAt: 100 }); await tick();
  assert.equal(loaded.length, 1);
  assert.equal(loader.displayed.result.frame, 110);
  assert.equal(frameStillDrawable(loader.displayed, 100), true);
  loader.stop();
});

test('repeated timeout and HTTP errors never clear the same-source last image, then recovery swaps atomically', async () => {
  let now = 100, fail = false;
  const published = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => now, publish: value => published.push(value),
    release: value => released.push(value),
    load(result) { return fail ? Promise.reject(new Error(result.frame % 2 ? 'Timeout' : 'HTTP 404'))
      : Promise.resolve({ url: `blob:${result.frame}` }); } });
  loader.submit(item(100)); await tick();
  fail = true; now = 2200;
  for (let frame = 101; frame <= 106; frame++) { loader.submit(item(frame)); await tick(); }
  assert.equal(loader.displayed.resource.url, 'blob:100');
  assert.equal(frameStillDrawable(loader.displayed, now), false);
  assert.deepEqual(released, []);
  assert.equal(published.filter(value => value === null).length, 1, 'only initial source bind cleared an empty surface');
  fail = false;
  loader.submit({ ...item(107), receivedAt: now }); await tick();
  assert.equal(loader.displayed.resource.url, 'blob:107');
  assert.equal(frameStillDrawable(loader.displayed, now), true);
  assert.deepEqual(released, [{ url: 'blob:100' }]);
  loader.stop();
});

test('explicit stop ends in-flight work, drops pending and releases the displayed image', async () => {
  const requests = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {}, release: value => released.push(value),
    load(result, signal) { const response = deferred(); requests.push({ response, signal }); return response.promise; } });
  loader.submit(item(100)); requests[0].response.resolve({ url: 'blob:100' }); await tick();
  loader.submit(item(101)); loader.submit(item(102));
  loader.stop(); assert.equal(requests[1].signal.aborted, true);
  requests[1].response.resolve({ url: 'blob:late' }); await tick();
  assert.equal(loader.source, null); assert.equal(loader.displayed, null); assert.equal(loader.pending, null);
  assert.deepEqual(released, [{ url: 'blob:100' }, { url: 'blob:late' }]);
  assert.equal(requests.length, 2);
});

test('temporary missing source information retains identity while explicit changes and disable clear it', () => {
  const source = '32:26:1';
  assert.equal(retainedImageSource(source, {}, { cameraId: null, parentId: null }), source);
  assert.equal(retainedImageSource(source, { status: 'waiting' }, { cameraId: 32, parentId: 26 }), source);
  assert.equal(retainedImageSource(source, item(2).result, { cameraId: 32, parentId: 26 }), source);
  assert.equal(retainedImageSource(source, item(2, [32, 26, 2]).result, { cameraId: 32, parentId: 26 }), '32:26:2');
  assert.equal(retainedImageSource(source, {}, { cameraId: 33, parentId: 26 }), null);
  assert.equal(retainedImageSource(source, {}, { cameraId: 32, parentId: 27 }), null);
  assert.equal(retainedImageSource(source, item(2).result, { disabled: true }), null);
  assert.equal(retainedImageSource(source, { status: 'disabled' }), null);
});

test('known new world clears retained image even when all sensor identity numbers are reused', async () => {
  const requests = [], released = [];
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {}, release: value => released.push(value),
    load(result, signal) { const response = deferred(); requests.push({ response, signal }); return response.promise; } });
  loader.setScope('world-a'); loader.submit(item(100));
  requests[0].response.resolve({ url: 'blob:world-a' }); await tick();
  loader.submit(item(101));
  loader.setScope(null);
  assert.equal(loader.scope, 'world-a', 'temporary missing world metadata is not proof of replacement');
  assert.equal(loader.displayed.resource.url, 'blob:world-a');
  loader.setScope('world-b');
  assert.equal(loader.displayed, null); assert.equal(loader.source, null);
  assert.equal(requests[1].signal.aborted, true);
  loader.submit(item(1)); requests[2].response.resolve({ url: 'blob:world-b' }); await tick();
  requests[1].response.resolve({ url: 'blob:late-world-a' }); await tick();
  assert.equal(loader.displayed.resource.url, 'blob:world-b');
  assert.equal(loader.displayed.scope, 'world-b');
  assert.deepEqual(released, [{ url: 'blob:world-a' }, { url: 'blob:late-world-a' }]);
  assert.equal(imageWorldScope(123), '123'); assert.equal(imageWorldScope(null), null);
  loader.stop();
});

test('malformed source identities or disabled results cannot enter the image pipeline', () => {
  assert.equal(detectionSource(item(1).result), '32:26:1');
  assert.equal(detectionSource({ cameraId: 32, parentId: 26, generation: null }), null);
  assert.equal(frameStillDrawable(item(1, [32, 26, 1], { drawable: false }), 100), false);
  let loads = 0;
  const loader = new LatestDetectionFrameLoader({ clock: () => 100, publish() {}, release() {}, load() { loads++; } });
  loader.submit(item(1, [32, 26, null]));
  loader.submit(item(1, [32, 26, 1], { drawable: false }));
  assert.equal(loads, 0);
  loader.stop();
});
