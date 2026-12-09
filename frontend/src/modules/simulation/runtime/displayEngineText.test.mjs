import test from 'node:test';
import assert from 'node:assert/strict';
import { displayEngineText } from './displayEngineText.mjs';
import { normalizeTelemetry } from '../telemetry/telemetry.mjs';
import { drivingMetrics } from './drivingMetrics.mjs';

test('display wording handles every case and repeated dynamic engine messages', () => {
  assert.equal(displayEngineText('CARLA 连接失败 / Carla timeout / carla RPC'), '仿真引擎 连接失败 / 仿真引擎 timeout / 仿真引擎 RPC');
  assert.equal(displayEngineText('Town10HD_Opt / 0.000893° / 126,842'), 'Town10HD_Opt / 0.000893° / 126,842');
});

test('presentation preserves zero, false, null, numeric measurements and original raw objects', () => {
  const raw = { source: 'carla', map: 'Carla/Maps/Town10HD_Opt', amount: 0 };
  for (const value of [raw, 0, 1.23, false, null, undefined]) assert.equal(displayEngineText(value), value);
  assert.equal(displayEngineText(raw.map), '仿真引擎/Maps/Town10HD_Opt');
  assert.equal(raw.map, 'Carla/Maps/Town10HD_Opt');
  assert.equal(raw.source, 'carla');
});

test('internal sensor and control source guards remain genuine after presentation cleaning', () => {
  const sensor = { source: 'carla', status: 'live', sensor_id: 31, parent_id: 26, received_at: 1, age_ms: 10,
    config: { configured_hz: 20 }, values: { accelerometer_mps2: { x: 0, y: 0, z: 9.81 } } };
  const telemetry = { received_at: 1, sensors: { imu: sensor } };
  const normalized = normalizeTelemetry(telemetry, { connected: true, now: 0, snapshotReceivedAtMs: 0 }).imu;
  assert.equal(normalized.status, 'live');
  assert.equal(displayEngineText(normalized.source), '仿真引擎');
  const value = drivingMetrics({ connected: true, ego: { id: 26, speed_kmh: 0, rotation: { yaw: 0 },
    control: { steer: .5 }, control_source: 'carla_vehicle_control',
    longitudinal_acceleration_mps2: 0, acceleration_source: 'carla_actor_snapshot' },
    status_freshness: { state: 'live', age_ms: 10 } },
    { connected: true, parentId: 26, telemetry, now: 0, statusReceivedAtMs: 0, telemetryReceivedAtMs: 0 });
  assert.equal(value.steeringInput, .5);
  assert.equal(value.longitudinalAccelerationMps2, 0);
  assert.equal(sensor.source, 'carla');
});
