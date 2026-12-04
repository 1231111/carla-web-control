import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeDeliveredMessage } from './deliveryAge.mjs';
import { mergeSensorChannel } from './sensorChannel.mjs';
import { normalizeTelemetry } from '../telemetry/telemetry.mjs';
import { drivingMetrics } from './drivingMetrics.mjs';

const packet = () => ({ type: 'sensor_telemetry', delivery_age_ms: 600,
  sensor_session: { active: true, world_id: 'a', ego_id: 26, camera_id: 32 },
  engine_health: { rpc_age_ms: 10, frame_age_ms: 20, consecutive_failures: 1, rpc_observation_sequence: 9, last_rpc_ok: false },
  sensor_telemetry: { received_at: 100, sensors: { imu: { source: 'carla', status: 'live', age_ms: 1000,
    received_at: 99, frame: 10, measurement_time: 1, sensor_id: 31, parent_id: 26,
    config: { configured_hz: 20 }, values: { accelerometer_mps2: { x: 0 } } } } },
  vehicle_status: { connected: true, world_id: 'a', ego: { id: 26, speed_kmh: 0, rotation: { yaw: 0 } },
    status_freshness: { state: 'live', age_ms: 2500, updated_at: 98, sequence: 1 } },
  camera_detection: { age_ms: 40, image_frame: 10 } });

test('server delivery age increments age paths once without rewriting raw timestamps, sequence or status', () => {
  const raw = packet(), before = JSON.stringify(raw);
  const normalized = normalizeDeliveredMessage(raw);
  assert.equal(normalized.sensor_telemetry.sensors.imu.age_ms, 1600);
  assert.equal(normalized.vehicle_status.status_freshness.age_ms, 3100);
  assert.equal(normalized.camera_detection.age_ms, 640);
  assert.equal(normalized.engine_health.rpc_age_ms, 610);
  assert.equal(normalized.engine_health.frame_age_ms, 620);
  assert.equal(normalized.vehicle_status.status_freshness.sequence, 1);
  assert.equal(normalized.vehicle_status.status_freshness.updated_at, 98);
  assert.equal(normalized.vehicle_status.status_freshness.state, 'live');
  assert.equal(normalized.sensor_telemetry.sensors.imu.received_at, 99);
  assert.equal(normalized.engine_health.consecutive_failures, 1);
  assert.equal(normalizeDeliveredMessage(normalized), normalized);
  assert.equal(JSON.stringify(raw), before);
});

test('hello/state inner status normalizes and HTTP snapshots without envelope metadata are unchanged', () => {
  const raw = packet(), message = { type: 'state', delivery_age_ms: 600, status: { ...raw.vehicle_status,
    sensor_telemetry: raw.sensor_telemetry, connection_health: raw.engine_health, camera_detection: raw.camera_detection } };
  const normalized = normalizeDeliveredMessage(message);
  assert.equal(normalized.status.status_freshness.age_ms, 3100);
  assert.equal(normalized.status.sensor_telemetry.sensors.imu.age_ms, 1600);
  assert.equal(normalized.status.connection_health.rpc_age_ms, 610);
  assert.equal(normalizeDeliveredMessage(message.status), message.status);
});

test('main normalization then channel merge cannot add delivery age a second time', () => {
  const normalized = normalizeDeliveredMessage(packet());
  const merged = mergeSensorChannel(null, normalized, { receivedAtMs: 1000 });
  assert.equal(merged.telemetry.sensors.imu.age_ms, 1600);
  assert.equal(merged.vehicle.status_freshness.age_ms, 3100);
  assert.equal(merged.vehicleReceivedAtMs, 1000);
  assert.equal(normalizeTelemetry(merged.telemetry, { connected: true, now: 1000, snapshotReceivedAtMs: 1000 }).imu.status, 'stale');
  assert.equal(drivingMetrics(merged.vehicle, { connected: true, parentId: 26, now: 1000, statusReceivedAtMs: 1000 }).speedKmh, null);
});

test('negative, malformed, nonfinite or excessive delivery metadata explicitly rejects the envelope', () => {
  for (const delivery_age_ms of [-1, NaN, Infinity, null, '50', 60001, 1e20]) {
    assert.throws(() => normalizeDeliveredMessage({ ...packet(), delivery_age_ms }), /拒绝/);
  }
  const noMeasurements = normalizeDeliveredMessage({ delivery_age_ms: 60000,
    vehicle_status: { status_freshness: { state: 'waiting', age_ms: null } } });
  assert.equal(noMeasurements.vehicle_status.status_freshness.age_ms, null);
});
