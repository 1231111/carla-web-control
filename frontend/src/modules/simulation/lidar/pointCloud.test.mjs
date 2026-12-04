import { test } from 'node:test';
import assert from 'node:assert/strict';
import { appendFrame, buildCloud, MAX_POINTS, normalizeFrame, reprojectPoint, sampleColor, sourceMismatch } from './pointCloud.mjs';

const pose = (x = 0, y = 0, yaw = 0) => ({ location: { x, y, z: 2.4 }, rotation: { yaw, pitch: 0, roll: 0 } });
const frame = (id, timestamp = id / 10, measurementPose = pose()) => normalizeFrame({ ok: true, frame: id, updated_at: timestamp,
  points: [[10, 4, -2.4]], intensities: [0.25], metadata: { measurement_pose: measurementPose, measurement_timestamp: timestamp } });
const close = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-6, `${v} != ${b[i]}`));

test('XYZ axis mapping keeps right/height/forward and sensor mounting height', () => {
  const cloud = buildCloud([frame(1)]);
  close([...cloud.positions], [4, 0, -10]);
  assert.equal(cloud.count, 1);
});
test('measurement pose reprojection holds a fixed world return steady when ego moves or turns', () => {
  close(reprojectPoint([10, 4, -2.4], pose(), pose(3), 0), [7, 4, -2.4]);
  close(reprojectPoint([10, 4, -2.4], pose(), pose(0, 0, 90), 0), [4, -10, -2.4]);
});
test('pitch/roll and yaw transforms round trip', () => {
  const a = { location: { x: 1, y: -2, z: 3 }, rotation: { yaw: 57, pitch: 12, roll: -6 } };
  const b = { location: { x: 4, y: 5, z: 2 }, rotation: { yaw: -23, pitch: -8, roll: 3 } };
  close(reprojectPoint(reprojectPoint([12, 2, 7], a, b, 0), b, a, 0), [12, 2, 7]);
});
test('bad coordinates are removed without shifting real intensity indexes', () => {
  const f = normalizeFrame({ ok: true, points: [[NaN, 0, 0], [8, 2, 1], [3, Infinity, 0]], intensities: [0.9, 0.4, 0.2] });
  assert.deepEqual(f.points, [[8, 2, 1]]); assert.deepEqual(f.intensities, [0.4]);
});
test('old XYZ-only backend is supported and does not fabricate intensity', () => {
  const f = normalizeFrame({ ok: true, points: [[10, 0, 0]] });
  assert.equal(f.hasIntensity, false); assert.equal(f.intensities[0], null);
  assert.deepEqual(buildCloud([f], 'height').colors, buildCloud([f], 'intensity').colors);
});
test('history deduplicates and expires scans; missing measurement poses force one frame', () => {
  let history = appendFrame([], frame(1));
  assert.equal(appendFrame(history, frame(1)), history);
  history = appendFrame(history, frame(2));
  assert.equal(history.length, 2);
  history = appendFrame(history, frame(3));
  assert.equal(history.length, 3);
  assert.equal(appendFrame(history, frame(10)).length, 1);
  assert.equal(appendFrame(history, frame(4, 0.4, null)).length, 1);
  assert.equal(appendFrame(history, frame(0, 0)).length, 1);
});
test('range filtering only keeps measured returns, without filling holes', () => {
  const f = normalizeFrame({ ok: true, points: [[10, 0, 0], [100, 0, 0], [0.1, 0, 0]] });
  assert.equal(buildCloud([f], 'height', 80).count, 1);
  assert.equal(buildCloud([], 'height').count, 0);
  assert.equal(normalizeFrame({ ok: false, points: [] }), null);
});
test('legacy XYZ merges only briefly stationary poses and clears immediately on motion or ego change', () => {
  const make = (id, time, x = 0, speed = 0, egoId = 9) => normalizeFrame({ ok: true, frame: id, updated_at: time,
    points: [[10, 0, -2.4]], ego: { ...pose(x), id: egoId, speed_mps: speed } });
  let history = appendFrame([], make(1, 1));
  history = appendFrame(history, make(2, 1.2));
  assert.equal(history.length, 2);
  assert.equal(appendFrame(history, make(3, 1.4)).length, 3);
  assert.equal(appendFrame(history, make(3, 1.6)).length, 2);
  assert.equal(appendFrame(history, make(3, 1.4, 0.03)).length, 1);
  assert.equal(appendFrame(history, make(3, 1.4, 0, 0.1)).length, 1);
  assert.equal(appendFrame(history, make(3, 1.4, 0, 0, 10)).length, 1);
  const turn = make(3, 1.4); turn.ego.rotation.yaw = 0.03;
  assert.equal(appendFrame(history, turn).length, 1);
});
test('unrelated world-origin LiDAR and mismatched parent cannot masquerade as ego scans', () => {
  const ego = { ...pose(100, -6, 90), id: 5, speed_mps: 0 };
  assert.equal(sourceMismatch({ ego, metadata: { measurement_pose: pose() } }), true);
  assert.equal(sourceMismatch({ ego, metadata: { measurement_pose: pose(100, -6, 90), parent_actor_id: 4 } }), true);
  assert.equal(sourceMismatch({ ego, metadata: { measurement_pose: pose(100, -6, 90), parent_actor_id: 5 } }), false);
  assert.equal(sourceMismatch({ ego }), false);
});
test('point buffer stays bounded for large sensor frames', () => {
  const f = normalizeFrame({ ok: true, points: Array.from({ length: 180001 }, () => [12, 0, 0]) });
  assert.ok(f.points.length <= 60000);
  const cloud = buildCloud([f, f, f]);
  assert.ok(cloud.count <= MAX_POINTS); assert.equal(cloud.positions.length, cloud.count * 3);
});
test('colour ramp is continuous and reaches blue/cyan/green/yellow/red', () => {
  close(sampleColor(-1), sampleColor(0)); close(sampleColor(2), sampleColor(1));
  const before = sampleColor(0.43 - 0.00001), after = sampleColor(0.43 + 0.00001);
  assert.ok(before.every((v, i) => Math.abs(v - after[i]) < 0.001));
  const f = frame(1);
  assert.notDeepEqual(buildCloud([f], 'height').colors, buildCloud([f], 'intensity').colors);
});
