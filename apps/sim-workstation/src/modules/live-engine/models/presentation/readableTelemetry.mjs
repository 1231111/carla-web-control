import { SENSOR_KEYS, finiteNumber } from './telemetry.mjs';

export const READOUT_INTERVAL_MS = 1000;
const updating = value => ['live', 'delayed'].includes(value?.status);
const sensorMeasurement = value => ['live', 'delayed', 'stale'].includes(value?.status) &&
  ['CARLA', 'CARLA 几何射线'].includes(value?.source) && Number.isInteger(value?.frame) && value.frame >= 0 &&
  finiteNumber(value?.measurementTime) !== null && value.measurementTime >= 0 &&
  finiteNumber(value?.ageMs) !== null && value.ageMs >= 0 && value.values && Object.keys(value.values).length > 0;
const detectionMeasurement = value => ['live', 'delayed', 'stale'].includes(value?.status) &&
  Number.isInteger(value?.frame) && value.frame >= 0 && finiteNumber(value?.ageMs) !== null && value.ageMs >= 0 &&
  Number.isInteger(value?.count) && value.count >= 0 && Array.isArray(value?.detections);
const known = value => value !== null && value !== undefined && value !== '';
const changed = (previous, incoming) => previous && incoming && Object.keys(incoming)
  .some(key => known(previous[key]) && known(incoming[key]) && previous[key] !== incoming[key]);
const mergeIdentity = (previous, incoming) => ({ ...previous, ...Object.fromEntries(
  Object.entries(incoming).filter(([, value]) => known(value))) });
const sensorIdentity = (value, sourceKey, raw) => ({ world: sourceKey, source: raw?.source,
  sensor: raw?.sensor_id ?? value?.sensorId, parent: raw?.parent_id ?? value?.parentId,
  generation: raw?.generation, model: raw?.config?.model });
const detectionIdentity = (value, sourceKey) => ({ world: sourceKey, camera: value?.cameraId,
  parent: value?.parentId, generation: value?.generation });

// Sampling affects readability only. Current status/source and the held
// measurement's own clock are checked on every call, independently of 1 Hz.
// A delayed reading remains explicitly a last measurement, never a new one.
export class ReadableTelemetrySampler {
  constructor() {
    this.lastSampleAt = -Infinity;
    this.samples = {};
    this.detection = null;
    this.identities = {};
    this.detectionIdentity = null;
  }

  update(sensors, detection, { now = 0, connected = false, sourceKey = null, rawSensors = {} } = {}) {
    const sampleDue = now - this.lastSampleAt >= READOUT_INTERVAL_MS;
    if (sampleDue) this.lastSampleAt = now;
    const result = Object.fromEntries(SENSOR_KEYS.map(key => {
      const current = sensors[key];
      const identity = sensorIdentity(current, sourceKey, rawSensors[key]);
      if (changed(this.identities[key], identity)) delete this.samples[key];
      this.identities[key] = mergeIdentity(this.identities[key], identity);
      if (sampleDue && connected && sensorMeasurement(current)) this.samples[key] = { value: current, at: now };
      const sample = this.samples[key];
      const available = Boolean(sample);
      const retained = available && (!connected || !updating(current) ||
        sample.value.ageMs + Math.max(0, now - sample.at) >= sample.value.timing.staleAfterMs);
      return [key, { ...current, displayAvailable: Boolean(available),
        displayRetained: retained,
        values: available ? sample.value.values : {}, measuredHz: available ? sample.value.measuredHz : null,
        config: available ? sample.value.config : current.config,
        displaySource: available ? sample.value.source : current.source,
        displayFrame: available ? sample.value.frame : null,
        displayMeasurementTime: available ? sample.value.measurementTime : null }];
    }));
    const identity = detectionIdentity(detection, sourceKey);
    if (changed(this.detectionIdentity, identity)) this.detection = null;
    this.detectionIdentity = mergeIdentity(this.detectionIdentity, identity);
    if (sampleDue && connected && detectionMeasurement(detection)) this.detection = { value: detection, at: now };
    const available = Boolean(this.detection);
    return { sensors: result, detection: detection ? { ...detection, displayAvailable: Boolean(available),
      displayRetained: available && (!connected || !updating(detection) ||
        this.detection.value.ageMs + Math.max(0, now - this.detection.at) >= this.detection.value.timing.staleAfterMs),
      detections: available ? this.detection.value.detections : [],
      count: available ? this.detection.value.count : null,
      measuredHz: available ? this.detection.value.measuredHz : null,
      inferenceMs: available ? this.detection.value.inferenceMs : null } : null };
  }
}
