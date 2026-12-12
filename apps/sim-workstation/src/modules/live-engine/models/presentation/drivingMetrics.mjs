import { finiteNumber } from './telemetry.mjs';

export const VEHICLE_STALE_AFTER_MS = 3000;

const age = (value, elapsed) => {
  const number = finiteNumber(value);
  return number !== null && number >= 0 ? number + elapsed : null;
};

function controlInput(value, minimum = 0) {
  const number = finiteNumber(value);
  return number !== null && number >= minimum && number <= 1 ? number : null;
}

// Speed, yaw and motion acceleration belong to the same ego world snapshot.
export function drivingMetrics(status, {
  connected = false, worldId = null, parentId = null, now = 0, statusReceivedAtMs = now
} = {}) {
  const elapsed = Math.max(0, (finiteNumber(now) ?? 0) - (finiteNumber(statusReceivedAtMs) ?? 0));
  const expectedParent = finiteNumber(parentId);
  const egoId = finiteNumber(status?.ego?.id);
  const currentEgo = egoId !== null && (expectedParent === null || egoId === expectedParent);
  const currentWorld = worldId == null || status?.world_id == null || String(status.world_id) === String(worldId);
  const worldAgeMs = age(status?.status_freshness?.age_ms, elapsed);
  const worldFresh = connected && status?.connected === true && currentWorld && currentEgo &&
    status?.status_freshness?.state === 'live' && worldAgeMs !== null && worldAgeMs < VEHICLE_STALE_AFTER_MS;
  const speed = finiteNumber(status?.ego?.speed_kmh);
  const yaw = finiteNumber(status?.ego?.rotation?.yaw);
  const acceleration = status?.ego?.acceleration_source === 'carla_actor_snapshot'
    ? finiteNumber(status.ego.longitudinal_acceleration_mps2) : null;
  const control = worldFresh && status?.ego?.control_source === 'carla_vehicle_control' ? status.ego.control : null;
  return {
    speedKmh: worldFresh && speed !== null && speed >= 0 ? speed : null,
    // CARLA yaw is the actual vehicle body heading in degrees, not steer.
    yawDegrees: worldFresh ? yaw : null,
    longitudinalAccelerationMps2: worldFresh ? acceleration : null,
    steeringInput: controlInput(control?.steer, -1),
    throttleInput: controlInput(control?.throttle),
    brakeInput: controlInput(control?.brake),
    worldAgeMs,
    worldFresh
  };
}

export function formatDrivingValue(value, digits = 1) {
  const number = finiteNumber(value);
  if (number === null) return '--';
  const rounded = Number(number.toFixed(digits));
  return (Object.is(rounded, -0) ? 0 : rounded).toFixed(digits);
}

// This is a bounded display mapping, never a physical steering-wheel angle.
export function steeringDisplayAngle(input) {
  const value = finiteNumber(input);
  return value === null ? 0 : Math.max(-1, Math.min(1, value)) * 135;
}

const motionKeys = ['speedKmh', 'yawDegrees', 'longitudinalAccelerationMps2'];
const controlKeys = ['steeringInput', 'throttleInput', 'brakeInput'];
const emptyValues = () => Object.fromEntries([...motionKeys, ...controlKeys].map(key => [key, null]));

// Preserve the latest genuine measurement during same-source interruptions.
// Freshness remains separate from displayed values and is never rewritten.
export class RetainedDrivingMetrics {
  constructor() {
    this.identity = {};
    this.values = emptyValues();
  }

  update(metrics, { now = 0, connected = false, worldId = null, parentId = null } = {}) {
    const identity = { worldId, parentId };
    const known = value => value !== null && value !== undefined && value !== '';
    const replaced = key => known(identity[key]) && known(this.identity[key]) && identity[key] !== this.identity[key];
    if (replaced('worldId') || replaced('parentId')) {
      this.values = emptyValues();
    }
    for (const [key, value] of Object.entries(identity)) if (known(value)) this.identity[key] = value;
    // Control readbacks follow every observation. Motion stays on its 500 ms cadence.
    const current = key => connected && metrics.worldFresh && finiteNumber(metrics[key]) !== null;
    for (const key of controlKeys) if (current(key)) this.values[key] = metrics[key];
    const sampleDue = this.lastSampleAt === undefined || now - this.lastSampleAt >= 500;
    if (sampleDue) {
      this.lastSampleAt = now;
      for (const key of motionKeys) if (current(key)) this.values[key] = metrics[key];
    }
    const isRetained = key => this.values[key] !== null && !current(key);
    const retained = Object.keys(this.values).some(isRetained);
    return { ...metrics, ...this.values, retained,
      steeringRetained: isRetained('steeringInput'),
      throttleRetained: isRetained('throttleInput'),
      brakeRetained: isRetained('brakeInput'),
      displayStatus: retained ? connected ? '数据延迟 · 保留末次值' : '连接中断 · 保留末次值' : '' };
  }
}
