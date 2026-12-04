import { SENSOR_KEYS, finiteNumber } from './telemetry.mjs';

export const DELAY_DISPLAY_INTERVAL_MS = 3000;
export const UPDATE_DELAY_EXPLANATION = '当前数字是后端接收至页面的可测数据年龄：后端 age_ms + 已知发送前等待 + 页面经过时间。每3秒更新；不包含未知的引擎采集至后端传输、网络发送耗时，不是完整采集到显示的端到端延迟。近距测距从扫描起点计时。';
const known = value => value !== null && value !== undefined && value !== '';
const replacement = (previous, next) => previous && Object.keys(next).some(key => known(previous[key]) && known(next[key]) && previous[key] !== next[key]);
const identity = (raw, world) => ({ world, source: raw?.source, sensor: raw?.sensor_id,
  parent: raw?.parent_id, generation: raw?.generation, model: raw?.config?.model });
const integer = value => Number.isInteger(value) && value >= 0;

export function formatUpdateDelay(value) {
  const number = finiteNumber(value);
  if (number === null || number < 0) return '--';
  return number < 1000 ? `${Math.round(number)} ms` : `${(number / 1000).toFixed(1)} s`;
}

export class UpdateDelaySampler {
  constructor() { this.nextAt = null; this.sources = {}; this.samples = {}; this.display = {}; }

  update(telemetry, { now = 0, receivedAtMs = now, connected = false, sourceKey = null } = {}) {
    if (this.nextAt === null) this.nextAt = now;
    const sampleDue = now >= this.nextAt;
    if (sampleDue) this.nextAt = now + DELAY_DISPLAY_INTERVAL_MS;
    const elapsed = Math.max(0, now - receivedAtMs);
    const sensors = telemetry?.sensors ?? {};
    return Object.fromEntries(SENSOR_KEYS.map(key => {
      const raw = sensors[key] ?? {}, incoming = identity(raw, sourceKey);
      const replaced = replacement(this.sources[key], incoming);
      if (replaced) { delete this.samples[key]; delete this.display[key]; }
      this.sources[key] = { ...this.sources[key], ...Object.fromEntries(Object.entries(incoming).filter(([, value]) => known(value))) };
      const sourceValid = key === 'ultrasonic'
        ? raw.source === 'carla_ray_cast' && raw.config?.model === 'geometric_proximity_approximation'
        : raw.source === 'carla' && integer(raw.sensor_id);
      const suppliedAge = finiteNumber(raw.age_ms);
      const malformed = Object.hasOwn(raw, 'age_ms') && raw.age_ms !== null && (suppliedAge === null || suppliedAge < 0);
      if (malformed || known(raw.source) && !sourceValid) {
        delete this.samples[key]; delete this.display[key];
      }
      const measurement = connected && sourceValid && ['live', 'delayed', 'stale', 'fault'].includes(raw.status) && integer(raw.parent_id) && integer(raw.frame) &&
        finiteNumber(raw.measurement_time) !== null && raw.measurement_time >= 0 &&
        finiteNumber(raw.received_at) !== null && raw.received_at >= 0 && suppliedAge !== null && suppliedAge >= 0 &&
        raw.values && typeof raw.values === 'object' && !Array.isArray(raw.values) && Object.keys(raw.values).length > 0;
      if (measurement) {
        const previous = this.samples[key];
        // Only a newer engine frame can renew the measurement anchor. A replayed
        // frame cannot become younger by arriving in another envelope.
        if (!previous || raw.frame >= previous.frame) {
          const sameFrame = previous?.frame === raw.frame;
          const lowerBound = sameFrame ? previous.age + Math.max(0, now - previous.at) : 0;
          this.samples[key] = { frame: raw.frame,
            receivedAt: sameFrame ? Math.max(previous.receivedAt, raw.received_at) : raw.received_at,
            age: Math.max(suppliedAge + elapsed, lowerBound), at: now };
        }
      }
      const held = this.samples[key];
      if (sampleDue) this.display[key] = held ? held.age + Math.max(0, now - held.at) : null;
      return [key, { ageMs: this.display[key] ?? null, text: formatUpdateDelay(this.display[key]),
        sampledAtMs: sampleDue ? now : undefined }];
    }));
  }
}
