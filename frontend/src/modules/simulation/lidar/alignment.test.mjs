// Synthetic geometry regression only; these fixtures are not CARLA run evidence.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { buildCloud, normalizeFrame } from './pointCloud.mjs';
import { actorPlacement, roadTransform } from './worldOverlay.mjs';

const rad = Math.PI / 180;
const pose = (x, y, z, yaw = 0, pitch = 0, roll = 0, id = 1) => ({
  id, location: { x, y, z }, rotation: { yaw, pitch, roll }, speed_mps: 0,
});
const near = (actual, expected, tolerance = 2e-5) => {
  assert.equal(actual.length, expected.length);
  actual.forEach((value, index) => assert.ok(Math.abs(value - expected[index]) < tolerance,
    `component ${index}: ${value} != ${expected[index]}`));
};

// Independent CARLA transform oracle, composed from elementary rotations rather
// than any production coordinate helper. Local x=forward, y=right, z=up.
function rotate([x, y, z], rotation = {}) {
  const roll = (rotation.roll || 0) * rad;
  const pitch = (rotation.pitch || 0) * rad;
  const yaw = (rotation.yaw || 0) * rad;
  const yr = Math.cos(roll) * y + Math.sin(roll) * z;
  const zr = -Math.sin(roll) * y + Math.cos(roll) * z;
  const xp = Math.cos(pitch) * x - Math.sin(pitch) * zr;
  const zp = Math.sin(pitch) * x + Math.cos(pitch) * zr;
  return [Math.cos(yaw) * xp - Math.sin(yaw) * yr,
    Math.sin(yaw) * xp + Math.cos(yaw) * yr, zp];
}
function toWorld(point, transform) {
  const rotated = rotate(point, transform.rotation);
  return rotated.map((value, index) => value + transform.location[['x', 'y', 'z'][index]]);
}
function fromWorld(point, transform) {
  const relative = point.map((value, index) => value - transform.location[['x', 'y', 'z'][index]]);
  // The inverse of a rigid rotation is its transpose. Use independently rotated
  // unit axes to avoid relying on the production Euler/matrix convention.
  return [[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(axis =>
    rotate(axis, transform.rotation).reduce((sum, value, index) => sum + value * relative[index], 0));
}
const three = point => [point[1], point[2], -point[0]];
const scan = (capture, points, frame = 1, mount = { x: 0, y: 0, z: 2.4 }) => normalizeFrame({
  ok: true, frame, updated_at: frame / 10, points,
  intensities: points.map(() => .5),
  metadata: { measurement_pose: capture, measurement_timestamp: frame / 10, sensor_mount: mount },
});

test('newest scan also transforms capture sensor coordinates into the current ego origin', () => {
  const captured = pose(10, -5, 4), current = pose(13, -4, 1);
  const cloud = buildCloud([scan(captured, [[10, 2, -1]])], 'height', 120, current);
  assert.equal(cloud.count, 1);
  near([...cloud.positions], [1, 2, -7]);
});

test('sensor-to-current ego reprojection includes capture and target yaw, pitch, roll and height', () => {
  const captured = pose(15, -8, 4.3, 57, 12, -6);
  const current = pose(19, -3, 1.1, -23, -8, 3);
  const point = [14, -2, -1.8];
  // Deliberately wrong mount metadata catches double-application of the mount:
  // measurement_pose is already the actual sensor's full world transform.
  const frame = scan(captured, [point], 1, { x: 2, y: 1, z: 9 });
  const cloud = buildCloud([frame], 'height', 120, current);
  near([...cloud.positions], three(fromWorld(toWorld(point, captured), current)));
});

test('multiple capture poses put a fixed world return at the same current-ego position', () => {
  const world = [30, -7, 3.5];
  const first = pose(12, -8, 3.1, 42, 7, -3);
  const second = pose(14, -6, 3.2, 56, 3, 2);
  const current = pose(17, -4, .9, 68, -4, 5);
  const frames = [scan(first, [fromWorld(world, first)], 1), scan(second, [fromWorld(world, second)], 2)];
  const cloud = buildCloud(frames, 'height', 120, current);
  const expected = three(fromWorld(world, current));
  assert.equal(cloud.count, 2);
  near([...cloud.positions], [...expected, ...expected]);
});

test('current ego can move while the same captured frame remains unchanged and reusable', () => {
  const captured = pose(11, -8, 3.1, 42, 7, -3);
  const frame = scan(captured, [[18, 3, -1.4]]);
  const original = structuredClone(frame);
  for (const current of [pose(12, -7, .6, 45), pose(14, -6, 1.1, 70, 3, -2)]) {
    const cloud = buildCloud([frame], 'height', 120, current);
    near([...cloud.positions], three(fromWorld(toWorld(frame.points[0], captured), current)));
  }
  assert.deepEqual(frame, original, 'rendering must not mutate capture points or their metadata');
});

test('omitting target ego preserves the previous sensor-local visualization contract', () => {
  const frame = scan(pose(100, -80, 4, 64, 3, 2), [[10, 2, -1.4]]);
  near([...buildCloud([frame], 'height', 120).positions], [2, 1, -10]);
});

test('legacy XYZ cannot acquire fabricated measurement-pose metadata during normalization', () => {
  const data = { ok: true, frame: 1, updated_at: .1, points: [[10, 2, -1.4]],
    ego: pose(100, -80, .3, 64), metadata: { sensor_mount: { x: .5, y: 0, z: 2.4 } } };
  const original = structuredClone(data);
  const frame = normalizeFrame(data);
  assert.equal(frame.measurementPose, undefined);
  buildCloud([frame], 'height', 120, pose(101, -80, .3, 65));
  assert.equal(frame.measurementPose, undefined);
  assert.deepEqual(data, original);
});

test('measured bbox center includes actor rotation and measured extents instead of origin plus half-height', () => {
  const ego = pose(8, -4, .7, 37, 5, -3);
  const actor = { ...pose(25, 6, .8, -62, 11, 8, 2), type: 'vehicle.test',
    size: { width: 99, height: 99, length: 99 },
    bounding_box: { location: { x: .6, y: -.3, z: 1.2 },
      rotation: { yaw: 13, pitch: -2, roll: 4 }, extent: { x: 2.2, y: .95, z: .8 } } };
  const placement = actorPlacement(actor, ego);
  const worldCenter = toWorld([.6, -.3, 1.2], actor);
  near(placement.position, three(fromWorld(worldCenter, ego)));
  near(placement.size, [1.9, 1.6, 4.4]);
  assert.equal(placement.measuredCenter, true);
  assert.equal(placement.measuredSize, true);
});

test('bbox center is not itself rotated about the actor origin by the bbox local orientation', () => {
  const ego = pose(0, 0, 0), actor = { ...pose(20, 3, .5, 90, 0, 0, 2), type: 'vehicle.test',
    bounding_box: { location: { x: 2, y: 1, z: .8 }, rotation: { yaw: 70, pitch: 12, roll: -3 },
      extent: { x: 2, y: 1, z: .8 } } };
  near(actorPlacement(actor, ego).position, [5, 1.3, -19]);
});

test('bbox basis applies bbox, actor and current-ego full rotations to the right/up/back mesh axes', () => {
  const ego = pose(8, -4, .7, 37, 5, -3);
  const actor = { ...pose(25, 6, .8, -62, 11, 8, 2), type: 'vehicle.test',
    bounding_box: { location: { x: .6, y: -.3, z: 1.2 },
      rotation: { yaw: 13, pitch: -2, roll: 4 }, extent: { x: 2.2, y: .95, z: .8 } } };
  const placement = actorPlacement(actor, ego);
  const targetRotationOnly = { location: { x: 0, y: 0, z: 0 }, rotation: ego.rotation };
  const expected = [[0, 1, 0], [0, 0, 1], [-1, 0, 0]].map(axis =>
    three(fromWorld(rotate(rotate(axis, actor.bounding_box.rotation), actor.rotation), targetRotationOnly)));
  assert.equal(placement.basis.length, 3);
  placement.basis.forEach((axis, index) => {
    near(axis, expected[index]);
    near([Math.hypot(...axis)], [1]);
  });
});

test('cached 2D map plane and captured point share the same full-pose target coordinate transform', () => {
  const anchor = pose(12, -8, .4, 42, 0, 0), current = pose(17, -4, .9, 68, -4, 5);
  const roadLocal = [18, -3, 0], worldPoint = toWorld(roadLocal, anchor);
  const transform = roadTransform(anchor, current), localMesh = three(roadLocal);
  const roadPosition = transform.position.map((value, row) => value +
    transform.basis.reduce((sum, axis, column) => sum + axis[row] * localMesh[column], 0));
  const expected = three(fromWorld(worldPoint, current));
  near(roadPosition, expected);
  const captured = pose(15, -8, 2.8, 48, 2, -1);
  const cloud = buildCloud([scan(captured, [fromWorld(worldPoint, captured)])], 'height', 120, current);
  near([...cloud.positions], expected);
});

test('actors without bbox metadata remain explicitly approximate and do not invent a measured center', () => {
  const placement = actorPlacement({ ...pose(20, 3, 0, 0, 0, 0, 2), type: 'vehicle.test',
    size: { length: 4.4, width: 1.9, height: 1.6 } }, pose(0, 0, 0));
  assert.equal(placement.measuredCenter, false);
  assert.equal(placement.measuredSize, true);
});

test('recorded CARLA matrices agree with sensor and bbox projection without a CARLA connection', () => {
  const fixture = JSON.parse(readFileSync(new URL('../../../../scripts/fixtures/carla-alignment-transforms.json', import.meta.url), 'utf8'));
  const sensor = fixture.sensors.find(item => item.type === 'sensor.lidar.ray_cast');
  assert.ok(sensor, 'read-only metadata fixture needs an existing LiDAR transform');
  const multiply = (matrix, point) => matrix.slice(0, 3).map(row =>
    row[0] * point[0] + row[1] * point[1] + row[2] * point[2] + row[3]);
  // These are mathematical probe vectors, not measured CARLA returns.
  const points = [[10, 2, -1], [40, -6, 8], [8, 14, 2]];
  const expected = points.flatMap(point => three(multiply(fixture.ego.inverse_matrix, multiply(sensor.matrix, point))));
  const cloud = buildCloud([scan(sensor, points)], 'height', 120, fixture.ego);
  // CARLA exports float32 matrix coefficients, so allow their rounding error.
  near([...cloud.positions], expected, 5e-5);
  const actor = fixture.actors.find(item => item.type.startsWith('vehicle.'));
  const center = actor.bounding_box.location;
  const worldCenter = multiply(actor.matrix, [center.x, center.y, center.z]);
  near(actorPlacement(actor, fixture.ego).position,
    three(multiply(fixture.ego.inverse_matrix, worldCenter)), 5e-5);
});
