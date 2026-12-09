import test from 'node:test';
import assert from 'node:assert/strict';
import { drivingMetrics, formatDrivingValue, RetainedDrivingMetrics, steeringDisplayAngle } from './drivingMetrics.mjs';

const world = () => ({ connected: true, ego: { id: 26, speed_kmh: 36.1, rotation: { yaw: -179.4 },
  longitudinal_acceleration_mps2: -1.25, acceleration_source: 'carla_actor_snapshot' },
  status_freshness: { state: 'live', age_ms: 100 } });
const telemetry = () => ({ received_at: 1000, sensors: { imu: {
  source: 'carla', status: 'live', sensor_id: 31, parent_id: 26, received_at: 999.9, age_ms: 100,
  config: { configured_hz: 20 }, values: { accelerometer_mps2: { x: .09, y: 3, z: 9.81 } }
} } });
const options = () => ({ connected: true, telemetry: telemetry(), parentId: 26,
  now: 1000, statusReceivedAtMs: 1000, telemetryReceivedAtMs: 1000 });

test('driving HUD uses true speed, body yaw and signed longitudinal motion from the same world frame', () => {
  const value = drivingMetrics(world(), options());
  assert.equal(value.speedKmh, 36.1);
  assert.equal(value.yawDegrees, -179.4);
  assert.equal(value.longitudinalAccelerationMps2, -1.25);
});

test('zero speed, zero yaw and zero acceleration remain real zero readings', () => {
  const state = world(); state.ego.speed_kmh = 0; state.ego.rotation.yaw = 0;
  state.ego.longitudinal_acceleration_mps2 = 0;
  assert.deepEqual(Object.values(drivingMetrics(state, options())).slice(0, 3), [0, 0, 0]);
  assert.equal(formatDrivingValue(0), '0.0');
  assert.equal(formatDrivingValue(-0.001), '0.0');
});

test('zero displayed speed does not force a valid nonzero acceleration to zero', () => {
  const state = world(); state.ego.speed_kmh = 0; state.ego.longitudinal_acceleration_mps2 = 1.05;
  assert.equal(drivingMetrics(state, options()).longitudinalAccelerationMps2, 1.05);
});

test('disconnect and a changed ego source clear every measured value', () => {
  for (const config of [{ ...options(), connected: false }, { ...options(), parentId: 99 }]) {
    const result = drivingMetrics(world(), config);
    assert.equal(result.speedKmh, null);
    assert.equal(result.yawDegrees, null);
    assert.equal(result.longitudinalAccelerationMps2, null);
  }
});

test('world age advances locally; fresh IMU does not refresh old motion measurements', () => {
  const config = options(); config.now = 3900; config.telemetryReceivedAtMs = 3900;
  const result = drivingMetrics(world(), config);
  assert.equal(result.worldAgeMs, 3000);
  assert.equal(result.speedKmh, null);
  assert.equal(result.yawDegrees, null);
  assert.equal(result.longitudinalAccelerationMps2, null);
});

test('expired IMU does not erase a fresh world motion measurement', () => {
  const config = options(); config.now = 2400; config.statusReceivedAtMs = 2400;
  const result = drivingMetrics(world(), config);
  assert.equal(result.speedKmh, 36.1);
  assert.equal(result.yawDegrees, -179.4);
  assert.equal(result.longitudinalAccelerationMps2, -1.25);
});

test('raw IMU and unverified acceleration cannot substitute for a missing motion measurement', () => {
  const state = world();
  delete state.ego.longitudinal_acceleration_mps2;
  assert.equal(drivingMetrics(state, options()).longitudinalAccelerationMps2, null);
  state.ego.longitudinal_acceleration_mps2 = .09;
  state.ego.acceleration_source = 'carla_imu';
  assert.equal(drivingMetrics(state, options()).longitudinalAccelerationMps2, null);
});

test('missing freshness, fault and invalid numbers are unavailable rather than fabricated', () => {
  for (const value of [null, undefined, NaN, Infinity, '36']) {
    const state = world(); state.ego.speed_kmh = value; state.ego.rotation.yaw = value;
    state.ego.longitudinal_acceleration_mps2 = value;
    const result = drivingMetrics(state, options());
    assert.deepEqual(Object.values(result).slice(0, 3), [null, null, null]);
    assert.equal(formatDrivingValue(value), '--');
  }
  const state = world(); delete state.status_freshness;
  assert.equal(drivingMetrics(state, options()).speedKmh, null);
  state.status_freshness = { state: 'fault', age_ms: 10 };
  assert.equal(drivingMetrics(state, options()).yawDegrees, null);
  assert.equal(drivingMetrics(state, options()).longitudinalAccelerationMps2, null);
});

test('HUD preserves same-source last genuine measurements through stale and offline states with explicit status', () => {
  const retained = new RetainedDrivingMetrics();
  const source = { connected: true, worldId: 'world-a', parentId: 26, imuId: 31 };
  retained.update(drivingMetrics(world(), options()), { ...source, now: 0 });
  const stale = drivingMetrics(world(), { ...options(), now: 6000 });
  const shown = retained.update(stale, { ...source, now: 5000 });
  assert.deepEqual([shown.speedKmh, shown.yawDegrees, shown.longitudinalAccelerationMps2], [36.1, -179.4, -1.25]);
  assert.equal(shown.worldFresh, false);
  assert.match(shown.displayStatus, /数据延迟.*保留末次值/);
  const offline = retained.update(stale, { ...source, connected: false, now: 5100 });
  assert.equal(offline.speedKmh, 36.1);
  assert.match(offline.displayStatus, /连接中断/);
});

test('HUD clears motion measurements on world or ego replacement while retaining through IMU replacement', () => {
  for (const changed of [{ worldId: 'world-b' }, { parentId: 99 }]) {
    const retained = new RetainedDrivingMetrics();
    const source = { connected: true, worldId: 'world-a', parentId: 26, imuId: 31 };
    retained.update(drivingMetrics(world(), options()), { ...source, now: 0 });
    const value = retained.update({ worldFresh: false, imuFresh: false }, { ...source, ...changed, now: 100 });
    assert.deepEqual([value.speedKmh, value.yawDegrees, value.longitudinalAccelerationMps2], [null, null, null]);
  }
  const retained = new RetainedDrivingMetrics();
  retained.update(drivingMetrics(world(), options()), { connected: true, worldId: 'a', parentId: 26, imuId: 31, now: 0 });
  const value = retained.update({ worldFresh: false, imuFresh: false }, { connected: true, worldId: 'a', parentId: 26, imuId: 32, now: 100 });
  assert.equal(value.speedKmh, 36.1);
  assert.equal(value.longitudinalAccelerationMps2, -1.25);
});

test('HUD numerical changes remain sampled at 500ms while warning updates immediately', () => {
  const retained = new RetainedDrivingMetrics();
  const source = { connected: true, worldId: 'a', parentId: 26, now: 0 };
  const measured = drivingMetrics(world(), options());
  retained.update(measured, source);
  assert.equal(retained.update({ ...measured, speedKmh: 70 }, { ...source, now: 100 }).speedKmh, 36.1);
  assert.equal(retained.update({ ...measured, speedKmh: 70 }, { ...source, now: 500 }).speedKmh, 70);
  assert.match(retained.update({ ...measured, worldFresh: false }, { ...source, now: 600 }).displayStatus, /数据延迟/);
});

test('steering accepts only a fresh same-ego CARLA control observation and preserves true zero', () => {
  const state = world(); state.ego.control = { steer: .6 }; state.ego.control_source = 'carla_vehicle_control';
  assert.equal(drivingMetrics(state, options()).steeringInput, .6);
  state.ego.control.steer = 0;
  assert.equal(drivingMetrics(state, options()).steeringInput, 0);
  for (const steer of [null, '0.4', NaN, Infinity, 1.01, -1.01]) {
    state.ego.control.steer = steer;
    assert.equal(drivingMetrics(state, options()).steeringInput, null);
  }
  state.ego.control.steer = .6;
  assert.equal(drivingMetrics(state, { ...options(), parentId: 99 }).steeringInput, null);
  assert.equal(drivingMetrics(state, { ...options(), now: 6000 }).steeringInput, null);
  state.ego.control_source = 'local_slider';
  assert.equal(drivingMetrics(state, options()).steeringInput, null);
});

test('CARLA steering tracks each observation, retains on delay and clears at world/ego replacement', () => {
  const state = world(); state.ego.control = { steer: .4 }; state.ego.control_source = 'carla_vehicle_control';
  const retained = new RetainedDrivingMetrics(), source = { connected: true, worldId: 'a', parentId: 26 };
  assert.equal(retained.update(drivingMetrics(state, options()), { ...source, now: 0 }).steeringInput, .4);
  state.ego.control.steer = -.5;
  assert.equal(retained.update(drivingMetrics(state, options()), { ...source, now: 100 }).steeringInput, -.5);
  const stale = retained.update(drivingMetrics(state, { ...options(), now: 6000 }), { ...source, now: 200 });
  assert.equal(stale.steeringInput, -.5);
  assert.equal(stale.steeringRetained, true);
  const replaced = retained.update({ worldFresh: false, imuFresh: false }, { ...source, worldId: 'b', now: 300 });
  assert.equal(replaced.steeringInput, null);
});

test('steering display maps positive right turn clockwise and remains bounded without a running clock', () => {
  assert.equal(steeringDisplayAngle(.5), 67.5);
  assert.equal(steeringDisplayAngle(-.5), -67.5);
  assert.equal(steeringDisplayAngle(2), 135);
  assert.equal(steeringDisplayAngle(-2), -135);
  for (const value of [null, undefined, NaN, Infinity, '1']) assert.equal(steeringDisplayAngle(value), 0);
  assert.equal(steeringDisplayAngle(.5), steeringDisplayAngle(.5));
});
