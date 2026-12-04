const APPLIED = Symbol('delivery age normalized');
export const MAX_DELIVERY_AGE_MS = 60000;
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const age = (value, delta) => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value + delta : value;

function health(value, delta) {
  return object(value) ? { ...value, rpc_age_ms: age(value.rpc_age_ms, delta), frame_age_ms: age(value.frame_age_ms, delta) } : value;
}

function snapshot(value, delta) {
  if (!object(value)) return value;
  const result = { ...value };
  if (object(value.status_freshness)) result.status_freshness = { ...value.status_freshness, age_ms: age(value.status_freshness.age_ms, delta) };
  if (object(value.connection_health)) result.connection_health = health(value.connection_health, delta);
  if (object(value.engine_health)) result.engine_health = health(value.engine_health, delta);
  if (object(value.sensor_telemetry?.sensors)) result.sensor_telemetry = { ...value.sensor_telemetry,
    sensors: Object.fromEntries(Object.entries(value.sensor_telemetry.sensors).map(([key, sensor]) => [key,
      object(sensor) ? { ...sensor, age_ms: age(sensor.age_ms, delta) } : sensor])) };
  if (object(value.camera_detection)) result.camera_detection = { ...value.camera_detection, age_ms: age(value.camera_detection.age_ms, delta) };
  return result;
}

// Server read/encode/queue duration ends before send_text. Network sending and
// browser delay remain unmeasured. Raw capture timestamps and flags stay raw.
export function normalizeDeliveredMessage(message) {
  if (!object(message) || message[APPLIED] || !Object.hasOwn(message, 'delivery_age_ms')) return message;
  const delta = message.delivery_age_ms;
  if (typeof delta !== 'number' || !Number.isFinite(delta) || delta < 0 || delta > MAX_DELIVERY_AGE_MS) {
    throw new Error('消息投递年龄无效，拒绝使用该消息');
  }
  const result = snapshot(message, delta);
  if (object(message.vehicle_status)) result.vehicle_status = snapshot(message.vehicle_status, delta);
  if (object(message.status)) result.status = snapshot(message.status, delta);
  Object.defineProperty(result, APPLIED, { value: true });
  return result;
}
