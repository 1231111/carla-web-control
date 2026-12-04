export const SENSOR_KEYS = Object.freeze(["lidar", "camera", "radar", "gnss", "imu", "ultrasonic"]);
export const STALE_AFTER_MS = 3000;

export const STATUS_LABELS = Object.freeze({
  live: "更新中", delayed: "更新延迟", stale: "已停止更新", disabled: "已关闭", waiting: "等待数据",
  not_connected: "未接入", fault: "传感器故障"
});

const VALID_STATUSES = new Set(Object.keys(STATUS_LABELS));
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value) ? value : {};

export function hasTelemetrySnapshot(telemetry) {
  return telemetry !== null && typeof telemetry === "object" && !Array.isArray(telemetry) &&
    telemetry.sensors !== null && typeof telemetry.sensors === "object" && !Array.isArray(telemetry.sensors);
}

export function finiteNumber(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function formatNumber(value, digits = 1) {
  const number = finiteNumber(value);
  return number === null ? "—" : number.toLocaleString("en-US", {
    minimumFractionDigits: digits, maximumFractionDigits: digits
  });
}

export function formatCount(value) {
  const number = finiteNumber(value);
  return number !== null && number >= 0 && Number.isInteger(number) ? formatNumber(number, 0) : "—";
}

export function formatVector(value, digits = 2) {
  const vector = object(value);
  return `[${[vector.x, vector.y, vector.z].map((item) => formatNumber(item, digits)).join(", ")}]`;
}

export function formatAge(value) {
  const age = finiteNumber(value);
  if (age === null || age < 0) return "尚无数据";
  return age < 1000 ? `${formatNumber(age, 0)} ms 前` : `${formatNumber(age / 1000, 1)} s 前`;
}

export function sensorTiming(key, config) {
  const settings = object(config);
  const configured = finiteNumber(settings.configured_hz) ??
    (key === "lidar" ? finiteNumber(settings.rotation_hz) : null);
  const configuredHz = configured !== null && configured > 0 ? configured : null;
  const periodMs = configuredHz === null ? null : 1000 / configuredHz;
  return { configuredHz, periodMs,
    delayedAfterMs: periodMs === null ? null : Math.max(3 * periodMs, 500),
    staleAfterMs: periodMs === null ? STALE_AFTER_MS : Math.max(10 * periodMs, 1500) };
}

export function validatedHistogram(value) {
  const histogram = object(value);
  if (histogram.metric !== "range_m" || histogram.source !== "sampled_returns" ||
      !Array.isArray(histogram.bins) || histogram.bins.length !== 16 ||
      histogram.bins.some((count) => finiteNumber(count) === null || count < 0 || !Number.isInteger(count)) ||
      finiteNumber(histogram.min) === null || finiteNumber(histogram.max) === null || histogram.max <= histogram.min) return null;
  return { min: histogram.min, max: histogram.max, bins: [...histogram.bins] };
}

// Both local clock inputs are monotonic performance.now() readings, not wall-clock timestamps.
export function normalizeTelemetry(telemetry, { connected = false, now = performance.now(), snapshotReceivedAtMs = now } = {}) {
  const snapshot = object(telemetry);
  const sensors = object(snapshot.sensors);
  const elapsed = Math.max(0, (finiteNumber(now) ?? 0) - (finiteNumber(snapshotReceivedAtMs) ?? 0));
  return Object.fromEntries(SENSOR_KEYS.map((key) => {
    const sensor = object(sensors[key]);
    const receivedAtValue = finiteNumber(sensor.received_at);
    const receivedAt = receivedAtValue !== null && receivedAtValue >= 0 ? receivedAtValue : null;
    const snapshotTime = finiteNumber(snapshot.received_at);
    const suppliedAge = finiteNumber(sensor.age_ms);
    const baseAge = suppliedAge !== null && suppliedAge >= 0 ? suppliedAge
      : snapshotTime !== null && receivedAt !== null ? Math.max(0, (snapshotTime - receivedAt) * 1000) : null;
    let ageMs = baseAge === null ? null : baseAge + elapsed;
    let status = VALID_STATUSES.has(sensor.status) ? sensor.status : key === "ultrasonic" ? "not_connected" : "waiting";
    let message = typeof sensor.message === "string" ? sensor.message : "";
    const config = object(sensor.config);
    const timing = sensorTiming(key, config);
    const proximity = key === "ultrasonic" && sensor.source === "carla_ray_cast" &&
      config.model === "geometric_proximity_approximation";
    const validSource = sensor.source === "carla" && key !== "ultrasonic" || proximity;
    if (!connected) {
      status = "not_connected";
      message = "CARLA 未连接";
    } else if (key === "ultrasonic" && !proximity) {
      status = "not_connected";
      message = "未接入超声波传感器";
    } else if (["live", "delayed", "stale"].includes(status) && (!validSource || receivedAt === null || baseAge === null)) {
      status = "waiting";
      message = "等待有效的 CARLA 传感器数据";
    } else if (["live", "delayed"].includes(status) && ageMs >= timing.staleAfterMs) {
      status = "stale";
      message = `后端接收已间隔 ${formatNumber(ageMs, 0)} ms；停更门槛 ${formatNumber(timing.staleAfterMs, 0)} ms`;
    } else if (status === "live" && timing.delayedAfterMs !== null && ageMs >= timing.delayedAfterMs) {
      status = "delayed";
      message = `更新间隔已超过 ${formatNumber(timing.delayedAfterMs, 0)} ms 延迟门槛`;
    }
    const hasMeasurement = connected && ["live", "delayed", "stale"].includes(status);
    if (!hasMeasurement) ageMs = null;
    return [key, {
      key, status, label: STATUS_LABELS[status], message, ageMs,
      source: connected && validSource ? (proximity ? "CARLA 几何射线" : "CARLA") : null,
      sensorId: connected ? finiteNumber(sensor.sensor_id) : null,
      parentId: connected ? finiteNumber(sensor.parent_id) : null,
      frame: hasMeasurement ? finiteNumber(sensor.frame) : null,
      measurementTime: hasMeasurement ? finiteNumber(sensor.measurement_time) : null,
      measuredHz: hasMeasurement ? (finiteNumber(sensor.measured_hz) ?? finiteNumber(sensor.measurement_hz)) : null,
      config: connected ? config : {}, timing, transportAgeMs: elapsed,
      values: hasMeasurement ? object(sensor.values) : {}
    }];
  }));
}

export const PROXIMITY_POSITIONS = Object.freeze(["FL", "FC", "FR", "RL", "RC", "RR"]);

export function proximityReadings(sensor) {
  const readings = object(sensor?.values?.readings);
  const range = finiteNumber(sensor?.config?.range_m);
  const minimum = finiteNumber(sensor?.config?.min_range_m);
  return PROXIMITY_POSITIONS.map((position) => {
    const reading = object(readings[position]);
    const distance = finiteNumber(reading.distance_m);
    let label = "—";
    if (reading.status === "origin_overlap") label = "测量受阻";
    else if (reading.status === "clear" && range !== null && range > 0) label = `>${formatNumber(range, 1)} m`;
    else if (reading.status === "below_min_range" && minimum !== null && minimum > 0) label = `<${formatNumber(minimum, 1)} m`;
    else if (reading.status === "hit" && distance !== null && distance >= 0 && (range === null || distance <= range)) label = `${formatNumber(distance, 2)} m`;
    return { position, label, status: reading.status || "waiting" };
  });
}

const EVENT_KINDS = Object.freeze({
  runtime: "运行", sensor: "传感器", environment: "环境", scenario: "场景",
  safety: "安全", ai: "算法", bsm: "车辆消息"
});

export function normalizeEvents(events, limit = 10) {
  if (!Array.isArray(events) || !Number.isInteger(limit) || limit <= 0) return [];
  const seen = new Set();
  const result = [];
  for (const [index, input] of events.entries()) {
    const event = object(input);
    if (typeof event.message !== "string" || !event.message.trim()) continue;
    const time = typeof event.time === "string" && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(event.time) ? event.time : "";
    const kind = typeof event.kind === "string" ? event.kind : "";
    const id = typeof event.id === "string" && event.id ? event.id : `${time}|${kind}|${event.message}`;
    if (seen.has(id)) continue;
    seen.add(id);
    result.push({ id, time, shortTime: time ? time.slice(11) : "—", kind, category: EVENT_KINDS[kind] || "事件", message: event.message, index });
  }
  return result.sort((a, b) => a.time.localeCompare(b.time) || b.index - a.index).slice(-limit);
}
