import test from 'node:test';
import assert from 'node:assert/strict';
import { mergeSensorChannel } from './sensorChannel.mjs';
import { drivingMetrics } from './drivingMetrics.mjs';

const session = { active: true, world_id: 'world-a', ego_id: 26, camera_id: 32 };
const vehicle = (extra = {}, freshness = {}) => ({ world_id: 'world-a', connected: true,
  ego: { id: 26, speed_kmh: 36, rotation: { yaw: 90 } }, frame_id: 10,
  status_freshness: { state: 'live', sequence: 10, updated_at: 100, age_ms: 100, ...freshness }, ...extra });
const packet = (time, value, source = session) => ({ sensor_telemetry: { received_at: time, sensors: {} },
  sensor_session: source, vehicle_status: value });

test('new callback channel cannot be replaced by an older world snapshot', () => {
  const message = { sensor_telemetry: { received_at: 20, sensors: { camera: { frame: 10 } } },
    camera_detection: { image_frame: 10 }, sensor_session: { ego_id: 26, camera_id: 32, active: true } };
  const current = mergeSensorChannel(null, message);
  assert.equal(mergeSensorChannel(current, { sensor_telemetry: { received_at: 19, sensors: {} } }), current);
  assert.equal(current.detection.image_frame, 10);
});

test('source changes and empty disabled states replace old results without fabrication', () => {
  const current = mergeSensorChannel(null, { sensor_telemetry: { received_at: 20, sensors: {} }, camera_detection: { image_frame: 10 } });
  const next = mergeSensorChannel(current, { sensor_telemetry: { received_at: 21, sensors: { radar: { status: 'disabled' } } },
    sensor_session: { active: false, ego_id: null }, camera_detection: { status: 'disabled', detections: [] } });
  assert.equal(next.session.active, false);
  assert.equal(next.detection.image_frame, undefined);
  assert.equal(mergeSensorChannel(next, null), next);
  assert.equal(mergeSensorChannel(next, { sensor_telemetry: { received_at: NaN, sensors: {} } }), next);
});

test('world status without detection fields preserves the newer same-camera result', () => {
  const current = mergeSensorChannel(null, { sensor_telemetry: { received_at: 20, sensors: { camera: { sensor_id: 32 } } },
    camera_detection: { image_frame: 10 }, sensor_session: { camera_id: 32, ego_id: 26, active: true } });
  const next = mergeSensorChannel(current, { connected: true,
    sensor_telemetry: { received_at: 21, sensors: { camera: { sensor_id: 32 } } } });
  assert.equal(next.detection, current.detection);
  assert.equal(next.session, current.session);
  const disconnected = mergeSensorChannel(next, { connected: false, sensor_telemetry: { received_at: 22, sensors: {} } });
  assert.equal(disconnected.session.active, false);
  assert.equal(disconnected.detection, null);
});

test('a slow world packet cannot replace or refresh the fast vehicle observation', () => {
  const current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  const next = mergeSensorChannel(current, { connected: true, ego: { id: 26, speed_kmh: 1 },
    sensor_telemetry: { received_at: 21, sensors: {} } }, { receivedAtMs: 2000 });
  assert.equal(next.vehicle, current.vehicle);
  assert.equal(next.vehicleReceivedAtMs, 1000);
  const metrics = drivingMetrics(next.vehicle, { connected: true, parentId: 26, now: 2000,
    statusReceivedAtMs: next.vehicleReceivedAtMs });
  assert.equal(metrics.speedKmh, 36);
  assert.equal(metrics.worldAgeMs, 1100);
});

test('repeated sequence cannot reset capture age or change immutable speed and pose', () => {
  let current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  for (let index = 1; index <= 12; index++) current = mergeSensorChannel(current,
    packet(20 + index, vehicle({ ego: { id: 26, speed_kmh: 999, rotation: { yaw: -1 } } })),
    { receivedAtMs: 1000 + index * 250 });
  assert.equal(current.vehicle.ego.speed_kmh, 36);
  assert.equal(current.vehicle.ego.rotation.yaw, 90);
  assert.equal(current.vehicle.status_freshness.age_ms, 3100);
  assert.equal(current.vehicle.status_freshness.state, 'stale');
  const metrics = drivingMetrics(current.vehicle, { connected: true, parentId: 26, now: 4000,
    statusReceivedAtMs: current.vehicleReceivedAtMs });
  assert.equal(metrics.speedKmh, null);
  assert.equal(metrics.yawDegrees, null);
});

test('capture timestamp and sequence prevent rollback while a restarted collector can advance', () => {
  const current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  for (const freshness of [{ updated_at: 99, sequence: 100 }, { updated_at: 100, sequence: 9 }]) {
    const next = mergeSensorChannel(current, packet(21, vehicle({}, freshness)), { receivedAtMs: 1100 });
    assert.equal(next.vehicle, current.vehicle);
    assert.equal(next.vehicleReceivedAtMs, 1000);
  }
  const restarted = mergeSensorChannel(current, packet(21, vehicle({ frame_id: 11 },
    { updated_at: 101, sequence: 1, age_ms: 25 })), { receivedAtMs: 2000 });
  assert.equal(restarted.vehicle.frame_id, 11);
  assert.equal(restarted.vehicle.status_freshness.age_ms, 25);
});

test('fast vehicle is bound to the exact world and ego, including reused actor IDs', () => {
  const current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  for (const value of [vehicle({ world_id: 'world-b' }), vehicle({ ego: { id: 99, speed_kmh: 36 } })]) {
    const next = mergeSensorChannel(current, packet(21, value), { receivedAtMs: 1200 });
    assert.equal(next.vehicle, current.vehicle);
  }
  const changedSession = { ...session, world_id: 'world-b' };
  const waiting = mergeSensorChannel(current, { sensor_session: changedSession,
    sensor_telemetry: { received_at: 21, sensors: {} } }, { receivedAtMs: 1200 });
  assert.equal(waiting.vehicle, null);
  assert.equal(drivingMetrics(waiting.vehicle, { connected: true, parentId: 26 }).speedKmh, null);
  const valid = mergeSensorChannel(waiting, packet(22, vehicle({ world_id: 'world-b' },
    { updated_at: 10, sequence: 1, age_ms: 10 }), changedSession), { receivedAtMs: 1300 });
  assert.equal(valid.vehicle.world_id, 'world-b');
});

test('inactive fast sessions and explicit waiting observations immediately clear the measured HUD', () => {
  const current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  const inactive = mergeSensorChannel(current, packet(21, vehicle(), { ...session, active: false }), { receivedAtMs: 1100 });
  assert.equal(inactive.vehicle, null);
  const waiting = mergeSensorChannel(current, packet(21, vehicle({ ego: null, connected: false },
    { state: 'waiting', sequence: 0, updated_at: null, age_ms: null })), { receivedAtMs: 1100 });
  assert.equal(waiting.vehicle.ego, null);
  assert.equal(drivingMetrics(waiting.vehicle, { connected: true, parentId: 26 }).speedKmh, null);
});

test('legacy disconnected state retains its disconnect behavior without erasing vehicle capture history', () => {
  const current = mergeSensorChannel(null, packet(20, vehicle()), { receivedAtMs: 1000 });
  const disconnected = mergeSensorChannel(current, { connected: false,
    sensor_telemetry: { received_at: 21, sensors: {} } }, { receivedAtMs: 1200 });
  assert.equal(disconnected.session.active, false);
  assert.equal(disconnected.vehicle, current.vehicle);
  const resumed = mergeSensorChannel(disconnected, packet(22, vehicle()), { receivedAtMs: 1500 });
  assert.equal(resumed.vehicle.status_freshness.age_ms, 600);
});

const enginePacket = (received, observed, world = 'world-health') => ({
  sensor_telemetry: { received_at: received, sensors: {} },
  sensor_session: { world_id: world, ego_id: 26, active: true },
  engine_health: { source: 'local_connection_health', world_id: world,
    observed_at: observed, status: 'healthy', connected: true, rpc_age_ms: 1000, frame_age_ms: 1000 }
});

test('fast engine health survives an older business-state observation without resetting its clock', () => {
  const current = mergeSensorChannel(null, enginePacket(100, 50), { receivedAtMs: 1000 });
  const next = mergeSensorChannel(current, { sensor_telemetry: { received_at: 101, sensors: {} } }, { receivedAtMs: 3000 });
  assert.equal(next.engineHealth, current.engineHealth);
  assert.equal(next.engineHealthReceivedAtMs, 1000);
  const duplicate = mergeSensorChannel(next, enginePacket(102, 50), { receivedAtMs: 5000 });
  assert.equal(duplicate.engineHealthReceivedAtMs, 1000);
  const newer = mergeSensorChannel(duplicate, enginePacket(103, 51), { receivedAtMs: 6000 });
  assert.equal(newer.engineHealthReceivedAtMs, 6000);
});

test('engine health rejects a wrong world or older health timestamp and clears at world replacement', () => {
  const current = mergeSensorChannel(null, enginePacket(100, 50), { receivedAtMs: 1000 });
  const older = mergeSensorChannel(current, enginePacket(101, 49), { receivedAtMs: 2000 });
  assert.equal(older.engineHealth, current.engineHealth);
  const wrong = enginePacket(102, 60); wrong.engine_health.world_id = 'wrong-world';
  assert.equal(mergeSensorChannel(older, wrong).engineHealth, current.engineHealth);
  const replacement = { sensor_telemetry: { received_at: 103, sensors: {} },
    sensor_session: { world_id: 'new-world', ego_id: 26, active: true } };
  assert.equal(mergeSensorChannel(older, replacement).engineHealth, null);
});
