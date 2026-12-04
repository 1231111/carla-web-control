import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeTelemetry } from './telemetry.mjs';
import { ReadableTelemetrySampler } from './readableTelemetry.mjs';

const sensors = (count = 1, extra = {}) => normalizeTelemetry({ received_at: 100,
  sensors: { lidar: { status: 'live', source: 'carla', received_at: 100, age_ms: 0,
    sensor_id: 28, parent_id: 26, config: { rotation_hz: 10 }, frame: count, measurement_time: 30,
    values: { point_count: count }, ...extra } } }, { connected: true, now: 0, snapshotReceivedAtMs: 0 });
const options = now => ({ now, connected: true, sourceKey: 'world-a' });
const detection = (count = 1, extra = {}) => ({ status: 'live', ageMs: 0,
  cameraId: 32, parentId: 26, generation: 1, frame: 10, model: 'real-model', count,
  detections: [{ label: 'car', confidence: .77 }], timing: { staleAfterMs: 1500 }, ...extra });

test('100ms incoming measurements change readout numbers only on the fixed 1s sample', () => {
  const sampler = new ReadableTelemetrySampler();
  assert.equal(sampler.update(sensors(1), detection(), options(0)).sensors.lidar.values.point_count, 1);
  for (let now = 100; now < 1000; now += 100) {
    const shown = sampler.update(sensors(now), detection(now), options(now));
    assert.equal(shown.sensors.lidar.values.point_count, 1);
    assert.equal(shown.detection.count, 1);
  }
  const shown = sampler.update(sensors(11), detection(11), options(1000));
  assert.equal(shown.sensors.lidar.values.point_count, 11);
  assert.equal(shown.detection.count, 11);
});

test('fault, disabled and true stale immediately label retained real readings between numeric samples', () => {
  for (const status of ['fault', 'disabled', 'stale', 'waiting']) {
    const sampler = new ReadableTelemetrySampler();
    sampler.update(sensors(), detection(), options(0));
    const shown = sampler.update(sensors(2, { status }), detection(2, { status }), options(100));
    assert.equal(shown.sensors.lidar.status, status);
    assert.deepEqual(shown.sensors.lidar.values, { point_count: 1 });
    assert.equal(shown.sensors.lidar.displayRetained, true);
    assert.equal(shown.detection.count, 1);
    assert.equal(shown.detection.displayRetained, true);
  }
});

test('held sample keeps its real value and is labeled retained when its own age expires', () => {
  const sampler = new ReadableTelemetrySampler();
  sampler.update(sensors(1, { age_ms: 1000 }), detection(1, { ageMs: 1000 }), options(0));
  const shown = sampler.update(sensors(2), detection(2), options(600));
  assert.equal(shown.sensors.lidar.status, 'live');
  assert.equal(shown.sensors.lidar.displayAvailable, true);
  assert.equal(shown.sensors.lidar.displayRetained, true);
  assert.deepEqual(shown.sensors.lidar.values, { point_count: 1 });
  assert.equal(shown.detection.count, 1);
  assert.equal(shown.detection.displayRetained, true);
  assert.equal(sampler.update(sensors(3), detection(3), options(1000)).sensors.lidar.values.point_count, 3);
});

test('world, actor, sensor and detector generation replacement clears previous numbers before next sample', () => {
  for (const scenario of [
    { opts: { sourceKey: 'world-b' } }, { sensor: { sensor_id: 29 } },
    { sensor: { parent_id: 99 } }
  ]) {
    const sampler = new ReadableTelemetrySampler(); sampler.update(sensors(), detection(), options(0));
    const shown = sampler.update(sensors(2, scenario.sensor), detection(), { ...options(100), ...scenario.opts });
    assert.equal(shown.sensors.lidar.displayAvailable, false);
  }
  const sampler = new ReadableTelemetrySampler(); sampler.update(sensors(), detection(), options(0));
  assert.equal(sampler.update(sensors(), detection(2, { generation: 2 }), options(100)).detection.count, null);
});

test('delay changes immediately without speeding sampling; disconnect retains data and reports the real state', () => {
  const sampler = new ReadableTelemetrySampler(); sampler.update(sensors(0), detection(0), options(0));
  const delayed = sampler.update(sensors(2, { age_ms: 500 }), detection(2, { status: 'delayed' }), options(100));
  assert.equal(delayed.sensors.lidar.status, 'delayed');
  assert.equal(delayed.sensors.lidar.values.point_count, 0);
  assert.equal(delayed.detection.count, 0);
  const stopped = sampler.update(sensors(3), detection(3), { ...options(200), connected: false });
  assert.equal(stopped.sensors.lidar.displayAvailable, true);
  assert.equal(stopped.sensors.lidar.displayRetained, true);
  assert.equal(stopped.detection.count, 0);
  assert.equal(stopped.detection.displayRetained, true);
});

test('unknown source metadata during interruption does not erase data, explicit generation replacement does', () => {
  const sampler = new ReadableTelemetrySampler();
  sampler.update(sensors(8), detection(), { ...options(0), rawSensors: { lidar: { generation: 1 } } });
  const disconnectedSensors = normalizeTelemetry(null, { connected: false, now: 100 });
  const retained = sampler.update(disconnectedSensors, null, { now: 100, connected: false });
  assert.equal(retained.sensors.lidar.values.point_count, 8);
  assert.equal(retained.sensors.lidar.status, 'not_connected');
  const replaced = sampler.update(sensors(9), detection(), { ...options(200), rawSensors: { lidar: { generation: 2 } } });
  assert.equal(replaced.sensors.lidar.displayAvailable, false);
});

test('no first measurement remains empty rather than inventing a retained value', () => {
  const sampler = new ReadableTelemetrySampler();
  const empty = sampler.update(normalizeTelemetry(null, { connected: true }), null, options(0));
  assert.equal(empty.sensors.lidar.displayAvailable, false);
  assert.deepEqual(empty.sensors.lidar.values, {});
});

test('a valid late first scan is displayed as retained stale data, and newer late frames can update it', () => {
  const sampler = new ReadableTelemetrySampler();
  const shown = sampler.update(sensors(18, { age_ms: 2400 }), detection(1, { status: 'stale', ageMs: 2400 }), options(0));
  assert.equal(shown.sensors.lidar.status, 'stale');
  assert.equal(shown.sensors.lidar.values.point_count, 18);
  assert.equal(shown.sensors.lidar.displayRetained, true);
  assert.equal(shown.detection.count, 1);
  assert.equal(shown.detection.displayRetained, true);
  const next = sampler.update(sensors(20, { age_ms: 2100 }), detection(2, { status: 'stale', ageMs: 2100 }), options(1000));
  assert.equal(next.sensors.lidar.values.point_count, 20);
  assert.equal(next.sensors.lidar.displayRetained, true);
  assert.equal(next.detection.count, 2);
});

test('waiting, missing measurement identity and empty summaries do not become retained scans', () => {
  for (const extra of [{ status: 'waiting' }, { frame: null }, { measurement_time: null }, { values: {} }]) {
    const sampler = new ReadableTelemetrySampler();
    const shown = sampler.update(sensors(1, extra), null, options(0));
    assert.equal(shown.sensors.lidar.displayAvailable, false);
  }
});
