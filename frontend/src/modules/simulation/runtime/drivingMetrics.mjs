import { finiteNumber } from '../telemetry/telemetry.mjs';

export const VEHICLE_STALE_AFTER_MS = 3000;

const age = (value, elapsed) => {
  const number = finiteNumber(value);
  return number !== null && number >= 0 ? number + elapsed : null;
};

// Speed, yaw and motion acceleration belong to the same ego world snapshot.
export function drivingMetrics(status, {
  connected = false, parentId = null, now = 0, statusReceivedAtMs = now
} = {}) {
  const elapsed = Math.max(0, (finiteNumber(now) ?? 0) - (finiteNumber(statusReceivedAtMs) ?? 0));
  const expectedParent = finiteNumber(parentId);
  const egoId = finiteNumber(status?.ego?.id);
  const currentEgo = egoId !== null && (expectedParent === null || egoId === expectedParent);
  const worldAgeMs = age(status?.status_freshness?.age_ms, elapsed);
  const worldFresh = connected && status?.connected === true && currentEgo &&
    status?.status_freshness?.state === 'live' && worldAgeMs !== null && worldAgeMs < VEHICLE_STALE_AFTER_MS;
  const speed = finiteNumber(status?.ego?.speed_kmh);
  const yaw = finiteNumber(status?.ego?.rotation?.yaw);
  const acceleration = status?.ego?.acceleration_source === 'carla_actor_snapshot'
    ? finiteNumber(status.ego.longitudinal_acceleration_mps2) : null;
  const rawSteer = finiteNumber(status?.ego?.control?.steer);
  const steer = status?.ego?.control_source === 'carla_vehicle_control' && rawSteer !== null && Math.abs(rawSteer) <= 1
    ? rawSteer : null;
  return {
    speedKmh: worldFresh && speed !== null && speed >= 0 ? speed : null,
    // CARLA yaw is the actual vehicle body heading in degrees, not steer.
    yawDegrees: worldFresh ? yaw : null,
    longitudinalAccelerationMps2: worldFresh ? acceleration : null,
    steeringInput: worldFresh ? steer : null,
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

// Preserve the latest genuine measurement during same-source interruptions.
// Freshness remains separate from displayed values and is never rewritten.
export class RetainedDrivingMetrics {
  constructor() {
    this.identity = {};
    this.values = { speedKmh: null, yawDegrees: null, longitudinalAccelerationMps2: null, steeringInput: null };
  }

  update(metrics, { now = 0, connected = false, worldId = null, parentId = null } = {}) {
    const identity = { worldId, parentId };
    const known = value => value !== null && value !== undefined && value !== '';
    const replaced = key => known(identity[key]) && known(this.identity[key]) && identity[key] !== this.identity[key];
    if (replaced('worldId') || replaced('parentId')) {
      this.values = { speedKmh: null, yawDegrees: null, longitudinalAccelerationMps2: null, steeringInput: null };
    }
    for (const [key, value] of Object.entries(identity)) if (known(value)) this.identity[key] = value;
    // Steering follows 100ms observations; numeric driving readouts stay 500ms.
    if (connected && metrics.worldFresh && finiteNumber(metrics.steeringInput) !== null) this.values.steeringInput = metrics.steeringInput;
    const sampleDue = this.lastSampleAt === undefined || now - this.lastSampleAt >= 500;
    if (sampleDue) {
      this.lastSampleAt = now;
      if (connected && metrics.worldFresh) {
        for (const key of ['speedKmh', 'yawDegrees', 'longitudinalAccelerationMps2']) {
          if (finiteNumber(metrics[key]) !== null) this.values[key] = metrics[key];
        }
      }
    }
    const hasValues = Object.values(this.values).some(value => value !== null);
    const retained = hasValues && (!connected ||
      (this.values.speedKmh !== null && (!metrics.worldFresh || finiteNumber(metrics.speedKmh) === null)) ||
      (this.values.yawDegrees !== null && (!metrics.worldFresh || finiteNumber(metrics.yawDegrees) === null)) ||
      (this.values.longitudinalAccelerationMps2 !== null && (!metrics.worldFresh || finiteNumber(metrics.longitudinalAccelerationMps2) === null)));
    return { ...metrics, ...this.values, retained,
      steeringRetained: this.values.steeringInput !== null && (!connected || !metrics.worldFresh || finiteNumber(metrics.steeringInput) === null),
      displayStatus: retained ? connected ? '数据延迟 · 保留末次值' : '连接中断 · 保留末次值' : '' };
  }
}
