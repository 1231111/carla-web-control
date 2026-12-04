import test from "node:test";
import assert from "node:assert/strict";
import {
  finiteNumber, formatAge, formatCount, formatNumber, formatVector, hasTelemetrySnapshot,
  normalizeEvents, normalizeTelemetry, proximityReadings, sensorTiming, validatedHistogram
} from "./telemetry.mjs";

const live = (extra = {}) => ({ status: "live", source: "carla", received_at: 100, age_ms: 0, frame: 0, measured_hz: 0, values: { point_count: 0 }, config: { channels: 64 }, ...extra });
const snapshot = (sensor) => ({ received_at: 100, sensors: { lidar: sensor } });
const connectedOptions = { connected: true, now: 10000, snapshotReceivedAtMs: 10000 };

test("legacy or missing telemetry can be distinguished from a backend sensor snapshot", () => {
  for (const value of [undefined, null, [], {}, { sensors: null }, { sensors: [] }, { sensors: "bad" }]) {
    assert.equal(hasTelemetrySnapshot(value), false);
  }
  assert.equal(hasTelemetrySnapshot(snapshot(live())), true);
  assert.equal(hasTelemetrySnapshot({ sensors: {} }), true);
});

test("numeric formatting preserves real zero and refuses missing, string or non-finite data", () => {
  assert.equal(finiteNumber(0), 0);
  for (const value of [null, undefined, NaN, Infinity, "1", false, ""]) {
    assert.equal(finiteNumber(value), null);
    assert.equal(formatNumber(value), "—");
  }
  assert.equal(formatCount(0), "0");
  assert.equal(formatCount(-1), "—");
  assert.equal(formatCount(1.2), "—");
  assert.equal(formatNumber(0, 2), "0.00");
  assert.equal(formatVector({ x: 0, y: null, z: -0.3 }), "[0.00, —, -0.30]");
  assert.equal(formatVector(null), "[—, —, —]");
});

test("valid callback zero values remain visible while disconnect clears the last measurements", () => {
  const data = snapshot(live());
  const active = normalizeTelemetry(data, connectedOptions).lidar;
  assert.equal(active.status, "live");
  assert.equal(active.values.point_count, 0);
  assert.equal(active.frame, 0);
  assert.equal(active.measuredHz, 0);
  const disconnected = normalizeTelemetry(data, { ...connectedOptions, connected: false }).lidar;
  assert.equal(disconnected.status, "not_connected");
  assert.deepEqual(disconnected.values, {});
  assert.deepEqual(disconnected.config, {});
  assert.equal(disconnected.frame, null);
  assert.equal(disconnected.ageMs, null);
});

test("aging uses local elapsed time relative to a server age and marks missing frames stale", () => {
  const data = snapshot(live({ age_ms: 100 }));
  assert.equal(normalizeTelemetry(data, { ...connectedOptions, now: 12899 }).lidar.status, "live");
  const stale = normalizeTelemetry(data, { ...connectedOptions, now: 12900 }).lidar;
  assert.equal(stale.status, "stale");
  assert.equal(stale.ageMs, 3000);
  assert.equal(stale.values.point_count, 0);
  assert.equal(formatAge(stale.ageMs), "3.0 s 前");
  const fallback = normalizeTelemetry({ received_at: 104, sensors: { lidar: live({ age_ms: null }) } }, connectedOptions).lidar;
  assert.equal(fallback.ageMs, 4000);
  assert.equal(fallback.status, "stale");
});

test("local aging uses a monotonic clock even if the system time jumps", (context) => {
  context.mock.method(performance, "now", () => 13000);
  const wallClock = context.mock.method(Date, "now", () => 1);
  const data = snapshot(live());
  const options = { connected: true, snapshotReceivedAtMs: 10000 };
  const first = normalizeTelemetry(data, options).lidar;
  wallClock.mock.mockImplementation(() => 9999999999999);
  const second = normalizeTelemetry(data, options).lidar;
  assert.equal(first.ageMs, 3000);
  assert.equal(second.ageMs, 3000);
  assert.equal(second.status, "stale");
});

test("configured sample periods define delay and stop thresholds without following a slow measured rate", () => {
  assert.deepEqual(sensorTiming('lidar', { rotation_hz: 10 }), { configuredHz: 10, periodMs: 100, delayedAfterMs: 500, staleAfterMs: 1500 });
  assert.deepEqual(sensorTiming('imu', { configured_hz: 20 }), { configuredHz: 20, periodMs: 50, delayedAfterMs: 500, staleAfterMs: 1500 });
  assert.deepEqual(sensorTiming('ultrasonic', { configured_hz: 5 }), { configuredHz: 5, periodMs: 200, delayedAfterMs: 600, staleAfterMs: 2000 });
  assert.deepEqual(sensorTiming('radar', { configured_hz: 1 }), { configuredHz: 1, periodMs: 1000, delayedAfterMs: 3000, staleAfterMs: 10000 });
  const data = snapshot(live({ config: { rotation_hz: 10 }, measured_hz: .1, age_ms: 499 }));
  assert.equal(normalizeTelemetry(data, connectedOptions).lidar.status, 'live');
  data.sensors.lidar.age_ms = 500;
  assert.equal(normalizeTelemetry(data, connectedOptions).lidar.status, 'delayed');
  data.sensors.lidar.age_ms = 1500;
  assert.equal(normalizeTelemetry(data, connectedOptions).lidar.status, 'stale');
  assert.equal(normalizeTelemetry(data, connectedOptions).lidar.timing.periodMs, 100);
});

test("unknown sample period preserves explicit unknown timing instead of inventing a rate", () => {
  for (const configured_hz of [undefined, null, 0, -10, Infinity, '20']) {
    const timing = sensorTiming('camera', { configured_hz });
    assert.equal(timing.periodMs, null);
    assert.equal(timing.delayedAfterMs, null);
    assert.equal(timing.staleAfterMs, 3000);
  }
  const delayed = normalizeTelemetry(snapshot(live({ status: 'delayed', config: { rotation_hz: 10 }, age_ms: 600 })), connectedOptions).lidar;
  assert.equal(delayed.values.point_count, 0);
  assert.equal(delayed.label, '更新延迟');
});

test("live and stale require a valid source, timestamp and age; disabled/fault hide old values", () => {
  for (const status of ["live", "stale"]) {
    for (const sensor of [live({ status, source: "demo" }), live({ status, received_at: null }), live({ status, received_at: -1 }), live({ status, age_ms: null, received_at: null })]) {
      const result = normalizeTelemetry(snapshot(sensor), connectedOptions).lidar;
      assert.equal(result.status, "waiting");
      assert.deepEqual(result.values, {});
    }
    const noAge = normalizeTelemetry({ sensors: { lidar: live({ status, age_ms: null }) } }, connectedOptions).lidar;
    assert.equal(noAge.status, "waiting");
    assert.deepEqual(noAge.values, {});
  }
  for (const status of ["disabled", "waiting", "fault", "not_connected"]) {
    const result = normalizeTelemetry(snapshot(live({ status })), connectedOptions).lidar;
    assert.equal(result.status, status);
    assert.deepEqual(result.values, {});
  }
});

test("callback source identity and simulation time remain available for inspecting sensor frames", () => {
  const data = snapshot(live({ sensor_id: 0, parent_id: 12, measurement_time: 0 }));
  const active = normalizeTelemetry(data, connectedOptions).lidar;
  assert.equal(active.source, "CARLA");
  assert.equal(active.sensorId, 0);
  assert.equal(active.parentId, 12);
  assert.equal(active.measurementTime, 0);
  const disconnected = normalizeTelemetry(data, { ...connectedOptions, connected: false }).lidar;
  assert.equal(disconnected.source, null);
  assert.equal(disconnected.sensorId, null);
  assert.equal(disconnected.parentId, null);
  assert.equal(disconnected.measurementTime, null);
});

test("malformed snapshots are safe and unsupported ultrasonic always remains not connected", () => {
  for (const data of [null, [], {}, { sensors: [] }, "bad"]) {
    const result = normalizeTelemetry(data, connectedOptions);
    assert.equal(Object.keys(result).length, 6);
    assert.equal(result.lidar.status, "waiting");
    assert.equal(result.ultrasonic.status, "not_connected");
  }
  const result = normalizeTelemetry({ sensors: { ultrasonic: live({ values: { distance: 1 } }) } }, connectedOptions);
  assert.equal(result.ultrasonic.status, "not_connected");
  assert.deepEqual(result.ultrasonic.values, {});
});

test("geometric proximity readings require declared source and model, with clear and blind-zone meanings", () => {
  const sensor = live({ source: 'carla_ray_cast', sensor_id: null, parent_id: 26,
    config: { model: 'geometric_proximity_approximation', configured_hz: 5, range_m: 5, min_range_m: .2 },
    values: { readings: { FL: { status: 'hit', distance_m: 1.25 }, FC: { status: 'clear', distance_m: null },
      FR: { status: 'below_min_range', distance_m: .1 }, RL: { status: 'origin_overlap', distance_m: null },
      RC: { status: 'hit', distance_m: 9 }, RR: { status: 'hit', distance_m: NaN } } } });
  const snapshot = { sensors: { ultrasonic: sensor } };
  const normalized = normalizeTelemetry(snapshot, connectedOptions).ultrasonic;
  assert.equal(normalized.source, 'CARLA 几何射线');
  assert.equal(normalized.sensorId, null);
  assert.equal(normalized.status, 'live');
  assert.deepEqual(proximityReadings(normalized).map(row => row.label), ['1.25 m', '>5.0 m', '<0.2 m', '测量受阻', '—', '—']);
  sensor.source = 'carla';
  assert.equal(normalizeTelemetry(snapshot, connectedOptions).ultrasonic.status, 'not_connected');
  sensor.source = 'carla_ray_cast'; sensor.config.model = 'unknown';
  assert.deepEqual(normalizeTelemetry(snapshot, connectedOptions).ultrasonic.values, {});
});

test("histograms require 16 measured nonnegative bins and a valid distance range", () => {
  const histogram = { metric: "range_m", source: "sampled_returns", min: 0, max: 60, bins: Array(16).fill(0) };
  const validated = validatedHistogram(histogram);
  assert.deepEqual(validated.bins, histogram.bins);
  assert.notEqual(validated.bins, histogram.bins);
  for (const bad of [null, { ...histogram, bins: [1] }, { ...histogram, bins: Array(16).fill(-1) }, { ...histogram, max: 0 }, { ...histogram, source: "generated" }, { ...histogram, bins: Array(16).fill("2") }]) assert.equal(validatedHistogram(bad), null);
});

test("events are deduplicated, shown in chronological server time and capped to the latest events", () => {
  const events = [
    { id: "3", time: "2026-12-02 10:10:03", kind: "sensor", message: "相机开启" },
    { id: "2", time: "2026-12-02 10:10:02", kind: "safety", message: "车辆停车" },
    { id: "2", time: "2026-12-02 10:10:02", kind: "safety", message: "重复事件" },
    { id: "1", time: "2026-12-02 10:10:01", kind: "runtime", message: "仿真连接" }, null
  ];
  const result = normalizeEvents(events, 2);
  assert.deepEqual(result.map((item) => item.id), ["2", "3"]);
  assert.equal(result[0].shortTime, "10:10:02");
  assert.equal(result[0].message, "车辆停车");
  assert.equal(result[1].category, "传感器");
  assert.deepEqual(normalizeEvents(null), []);
  assert.deepEqual(normalizeEvents(events, 0), []);
});

test("events without known time do not get fabricated timestamps or duplicate fallback records", () => {
  const result = normalizeEvents([{ message: "状态改变" }, { message: "状态改变" }, { message: "" }, { time: "bad", kind: "custom", message: "其他事件" }]);
  assert.equal(result.length, 2);
  assert.equal(result[0].shortTime, "—");
  assert.equal(result[0].category, "事件");
});
