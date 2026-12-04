import test from 'node:test';
import assert from 'node:assert/strict';
import { UpdateDelaySampler, formatUpdateDelay } from './updateDelay.mjs';

const snapshot = (age = 100, extra = {}) => ({ sensors: { lidar: { status: 'live', source: 'carla', sensor_id: 28,
  parent_id: 26, generation: 1, received_at: 100, age_ms: age, frame: 5,
  measurement_time: 1, values: { point_count: 0 }, ...extra } } });
const options = now => ({ now, receivedAtMs: now, connected: true, sourceKey: 'a:26' });

test('100ms updates cannot refresh the neutral display before its fixed 3s sample', () => {
  const sampler = new UpdateDelaySampler();
  assert.equal(sampler.update(snapshot(), options(0)).lidar.text, '100 ms');
  for (let now = 100; now < 3000; now += 100) assert.equal(sampler.update(snapshot(now), options(now)).lidar.text, '100 ms');
  assert.equal(sampler.update(snapshot(3000), options(3000)).lidar.text, '3.1 s');
  assert.equal(sampler.update(snapshot(100), options(3100)).lidar.text, '3.1 s');
});

test('no first measurement, missing source, negative and nonfinite ages never invent zero delay', () => {
  for (const value of [null, undefined, NaN, Infinity, -1, '10']) {
    const sampler = new UpdateDelaySampler();
    assert.equal(sampler.update(snapshot(value, { age_ms: value }), options(0)).lidar.text, '--');
  }
  for (const extra of [{ source: null }, { source: 'synthetic' }, { parent_id: null }, { frame: null }, { values: {} }, { values: 'bad' }, { values: [1] }, { status: 'waiting' }]) {
    assert.equal(new UpdateDelaySampler().update(snapshot(10, extra), options(0)).lidar.text, '--');
  }
  assert.equal(new UpdateDelaySampler().update(null, options(0)).lidar.text, '--');
  assert.equal(new UpdateDelaySampler().update(snapshot(0), options(0)).lidar.text, '0 ms');
});

test('known world, sensor, parent or generation replacement clears the old badge immediately', () => {
  for (const extra of [{ sensor_id: 29 }, { parent_id: 99 }, { generation: 2 }, { source: 'other' }]) {
    const sampler = new UpdateDelaySampler(); sampler.update(snapshot(), options(0));
    assert.equal(sampler.update(snapshot(50, extra), options(100)).lidar.text, '--');
  }
  const sampler = new UpdateDelaySampler(); sampler.update(snapshot(), options(0));
  assert.equal(sampler.update(snapshot(), { ...options(100), sourceKey: 'b:26' }).lidar.text, '--');
});

test('same-source interruption keeps the sampled badge and ages the last genuine measurement at 3s', () => {
  const sampler = new UpdateDelaySampler(); sampler.update(snapshot(), options(0));
  assert.equal(sampler.update(null, { ...options(100), connected: false }).lidar.text, '100 ms');
  assert.equal(sampler.update(null, { ...options(3000), connected: false }).lidar.text, '3.1 s');
  assert.equal(sampler.update(null, { ...options(3100), connected: false }).lidar.text, '3.1 s');
});

test('duplicate measurements cannot renew age, and a new frame may report a lower real age', () => {
  const sampler = new UpdateDelaySampler(); sampler.update(snapshot(), options(0));
  assert.equal(sampler.update(snapshot(), options(3000)).lidar.text, '3.1 s');
  assert.equal(sampler.update(snapshot(20, { frame: 6, received_at: 103 }), options(6000)).lidar.text, '20 ms');
});

test('older frames cannot roll age back, and changed receipt time cannot renew the same frame', () => {
  const sampler = new UpdateDelaySampler(); sampler.update(snapshot(), options(0));
  assert.equal(sampler.update(snapshot(1, { frame: 4, received_at: 99 }), options(3000)).lidar.text, '3.1 s');
  assert.equal(sampler.samples.lidar.frame, 5);
  assert.equal(sampler.samples.lidar.receivedAt, 100);
  assert.equal(sampler.update(snapshot(1, { received_at: 200 }), options(6000)).lidar.text, '6.1 s');
  assert.equal(sampler.update(snapshot(1, { frame: 4, received_at: 300 }), options(9000)).lidar.text, '9.1 s');
  assert.equal(sampler.update(snapshot(1, { received_at: 50 }), options(12000)).lidar.text, '12.1 s');
  assert.equal(sampler.samples.lidar.receivedAt, 200);
  assert.equal(sampler.update(snapshot(20, { frame: 6, received_at: 301 }), options(15000)).lidar.text, '20 ms');
});

test('age includes already supplied delivery compensation plus browser elapsed without mutating raw data', () => {
  const raw = snapshot(640), original = JSON.stringify(raw), sampler = new UpdateDelaySampler();
  assert.equal(sampler.update(raw, { ...options(100), receivedAtMs: 0 }).lidar.text, '740 ms');
  assert.equal(JSON.stringify(raw), original);
  assert.equal(formatUpdateDelay(999), '999 ms');
  assert.equal(formatUpdateDelay(1000), '1.0 s');
});
