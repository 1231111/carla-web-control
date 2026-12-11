import { test } from 'node:test';
import assert from 'node:assert/strict';
import { actorPlacement, crosswalkTriangles, markingTriangles, roadTransform, surfaceTriangles, worldToLocal } from './worldOverlay.mjs';
import * as THREE from 'three';
import { WorldOverlay } from './WorldOverlay.js';

const ego = (x = 0, y = 0, yaw = 0) => ({ id: 1, location: { x, y, z: 0 }, rotation: { yaw } });
const near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-7, `${a} vs ${b}`));
test('world actor coordinates preserve forward and right when ego moves and rotates', () => {
  near(worldToLocal({ x: 10, y: 4, z: 2 }, ego()), [10, 4, 2]);
  near(worldToLocal({ x: 10, y: 4, z: 2 }, ego(3, 1, 90)), [3, -7, 2]);
});
test('cached road root is reprojected from the capture ego instead of following ego incorrectly', () => {
  const transform = roadTransform(ego(10, 2, 90), ego(13, 5, 0));
  near(transform.position, [-3, 0, 3]);
  near([transform.rotationY], [-Math.PI / 2]);
  // Capture-local forward 10m becomes target right 7m / forward -3m.
  const x = 0, z = -10, angle = transform.rotationY;
  near([Math.cos(angle) * x + Math.sin(angle) * z + transform.position[0],
    -Math.sin(angle) * x + Math.cos(angle) * z + transform.position[2]], [7, 3]);
});
test('surface strips use pairwise edges without a giant polygon triangle across curves', () => {
  const vertices = surfaceTriangles({ left: [[0, -2], [10, -2], [15, 3]], right: [[0, 2], [10, 2], [12, 6]] });
  assert.equal(vertices.length, 36); assert.ok(vertices.every(Number.isFinite));
  assert.deepEqual(surfaceTriangles({ left: [[0, 0]], right: [] }), []);
});
test('solid, broken and double markings produce bounded real map strips', () => {
  const source = { points: [[0, 0], [10, 0]], width: 0.15 };
  assert.equal(markingTriangles({ ...source, type: 'solid' }).length, 18);
  assert.equal(markingTriangles({ ...source, type: 'broken' }).length, 36);
  assert.equal(markingTriangles({ ...source, type: 'solid solid' }).length, 36);
  assert.deepEqual(markingTriangles({ ...source, type: 'none' }), []);
});
test('crosswalk white bands stay inside the supplied quadrilateral', () => {
  const vertices = crosswalkTriangles({ polygon: [[0, 0], [10, 0], [10, 3], [0, 3]] });
  assert.ok(vertices.length > 36);
  for (let i = 0; i < vertices.length; i += 3) {
    assert.ok(vertices[i] >= 0 && vertices[i] <= 3);
    assert.ok(vertices[i + 2] >= -10 && vertices[i + 2] <= 0);
  }
  assert.deepEqual(crosswalkTriangles({ polygon: [[NaN, 0]] }), []);
});
test('actor markers use measured extents, exclude ego and reject invalid/far coordinates', () => {
  const actor = { id: 2, type: 'walker.pedestrian.001', location: { x: 10, y: -3, z: 0 }, rotation: { yaw: 90 }, size: { width: 0.5, height: 1.7, length: 0.6 } };
  const result = actorPlacement(actor, ego());
  assert.equal(result.kind, 'pedestrian'); assert.equal(result.measuredSize, true);
  near(result.position, [-3, 0, -10]); near(result.size, [0.5, 1.7, 0.6]);
  assert.equal(actorPlacement({ ...actor, id: 1 }, ego()), null);
  assert.equal(actorPlacement({ ...actor, location: { x: 1000, y: 0 } }, ego()), null);
  assert.equal(actorPlacement({ ...actor, location: { x: NaN, y: 0 } }, ego()), null);
});
test('actual scene replaces road resources, follows ego, removes Actors, and releases on dispose', () => {
  const scene = new THREE.Scene(), overlay = new WorldOverlay(scene);
  const road = { ok: true, ego: ego(), surfaces: [{ left: [[0, -2], [10, -2]], right: [[0, 2], [10, 2]] }],
    markings: [{ type: 'solid', points: [[0, 0], [10, 0]] }], crosswalks: [{ polygon: [[10, -2], [10, 2], [13, 2], [13, -2]] }],
    traffic_lights: [{ fwd: 15, right: 4, color: 'red' }] };
  overlay.setRoad(road); assert.deepEqual(overlay.counts, { surfaces: 1, markings: 1, crosswalks: 1, directionArrows: 0, trafficLights: 1, actors: 0 });
  let disposed = 0; overlay.road.children[0].geometry.addEventListener('dispose', () => { disposed += 1; });
  overlay.setEgo(ego(3)); near(overlay.road.position.toArray(), [0, 0, 3]);
  overlay.setActors([{ id: 7, type: 'walker.pedestrian.001', location: { x: 10, y: 1, z: 0 }, rotation: { yaw: 0 } }], ego(3));
  assert.equal(overlay.counts.actors, 1); near(overlay.actorObjects.get('7').position.toArray(), [1, 0, -7]);
  overlay.setActors([], ego()); assert.equal(overlay.counts.actors, 0);
  overlay.setRoad(road); assert.equal(disposed, 1);
  overlay.setVisible(false); assert.equal(overlay.root.visible, false);
  overlay.dispose(); overlay.dispose(); assert.equal(scene.children.length, 0); assert.equal(overlay.materials.size, 0);
});
test('map without coordinate anchor stays hidden instead of attaching stale local coordinates to ego', () => {
  const overlay = new WorldOverlay(new THREE.Scene());
  overlay.setRoad({ ok: true, surfaces: [] }); assert.equal(overlay.road.visible, false);
  overlay.setEgo(ego()); assert.equal(overlay.road.visible, false); overlay.dispose();
});

test('signal heads use measured height and dimensions and replace the duplicate pole Actor box', () => {
  const overlay = new WorldOverlay(new THREE.Scene());
  overlay.setActors([{ id: 1130, type: 'traffic.traffic_light', location: { x: 27, y: 9, z: 0.25 }, rotation: { yaw: 0 } }], ego());
  assert.equal(overlay.counts.actors, 1);
  overlay.setRoad({ ok: true, ego: ego(), traffic_lights: [{ id: '1130:1', actor_id: 1130,
    fwd: 26.8, right: 0.11, up: 5.15, yaw: 90, color: 'red', position_source: 'carla_light_box',
    size: { width: 0.3, height: 0.9, length: 0.2 } }] });
  const lamp = overlay.road.getObjectByName('traffic-light-measured-head');
  near(lamp.position.toArray(), [0.11, 5.15, -26.8]);
  assert.equal(lamp.geometry.parameters.height, 0.9);
  assert.equal(lamp.geometry.parameters.width, 0.3);
  const outline = lamp.getObjectByName('traffic-light-truth-outline');
  assert.ok(outline?.isLineSegments, 'measured lamp uses its actual box outline rather than an opaque block');
  assert.ok(lamp.material.transparent && lamp.material.opacity < 0.1);
  assert.ok(outline.material.transparent && outline.material.opacity > lamp.material.opacity);
  assert.equal(overlay.actorObjects.has('1130'), false);
  assert.equal(overlay.counts.trafficLights, 1);
  overlay.setActors([{ id: 1130, type: 'traffic.traffic_light', traffic_light_state: 'Green',
    location: { x: 27, y: 9, z: 0.25 }, rotation: { yaw: 0 } }], ego());
  assert.equal(lamp.material.color.getHex(), 0x47ef9c, 'live state changes color without rebuilding map geometry');
  assert.equal(outline.material.color.getHex(), 0x47ef9c, 'the measured outline retains the live lamp state too');
  assert.equal(lamp.userData.actorId, 1130);
  assert.match(lamp.userData.tooltip, /真值/);
  let outlineReleased = 0;
  outline.geometry.addEventListener('dispose', () => { outlineReleased += 1; });
  overlay.setRoad(null);
  assert.equal(outlineReleased, 1, 'replacing road data disposes the added measured-head outline');
  overlay.dispose();
});

test('map and Actor truth stay visible as translucent aids without covering measured returns with solid glyphs', () => {
  const overlay = new WorldOverlay(new THREE.Scene());
  overlay.setRoad({ ok: true, ego: ego(), surfaces: [{ left: [[0, -2], [10, -2]], right: [[0, 2], [10, 2]] }],
    markings: [{ type: 'solid', points: [[0, 0], [10, 0]] }],
    crosswalks: [{ polygon: [[10, -2], [10, 2], [13, 2], [13, -2]] }] });
  assert.equal(overlay.root.visible, true);
  assert.equal(overlay.road.visible, true);
  assert.equal(overlay.counts.surfaces, 1); assert.equal(overlay.counts.markings, 1); assert.equal(overlay.counts.crosswalks, 1);
  const [batch] = overlay.road.children;
  assert.equal(overlay.road.children.length, 1);
  assert.ok(batch.material.transparent && batch.material.vertexColors);
  const colors = batch.geometry.getAttribute('color');
  const surface = colors.getW(0) * batch.material.opacity;
  const marking = colors.getW(6) * batch.material.opacity;
  const crossing = colors.getW(12) * batch.material.opacity;
  assert.ok(surface > 0 && surface < 0.2);
  assert.ok(marking > surface && marking < 0.5);
  assert.ok(crossing > marking && crossing < 0.5);
  for (let vertex = 0; vertex < colors.count; vertex += 1) {
    assert.equal(colors.getW(vertex) * batch.material.opacity, vertex < 6 ? surface : vertex < 12 ? marking : crossing);
  }
  assert.ok(overlay.road.children.every(object => object.material.depthWrite === false));
  overlay.setActors([{ id: 7, type: 'walker.pedestrian.001', location: { x: 10, y: 2, z: 0 }, rotation: { yaw: 0 } }], ego());
  const person = overlay.actorObjects.get('7');
  assert.ok(person.children[0].material.opacity > 0 && person.children[0].material.opacity < 0.6);
  const glyph = person.getObjectByName('pedestrian-truth-glyph');
  assert.ok(glyph.children.every(object => object.material.wireframe));
  assert.equal(person.userData.actorId, 7);
  assert.match(person.userData.source, /not a perception result/);
  overlay.setVisible(false); overlay.setVisible(true);
  assert.equal(overlay.road.visible, true);
  overlay.dispose();
});

test('measured Actor edge center is the transformed bbox center without a second height offset', () => {
  const overlay = new WorldOverlay(new THREE.Scene());
  overlay.setActors([{ id: 7, type: 'walker.pedestrian.001', location: { x: 10, y: 2, z: 0 }, rotation: { yaw: 0 },
    bounding_box: { location: { x: 0, y: 0, z: 0.9 }, extent: { x: 0.3, y: 0.25, z: 0.9 }, rotation: { yaw: 0 } } }], ego());
  overlay.root.updateMatrixWorld(true);
  const group = overlay.actorObjects.get('7'), center = new THREE.Vector3();
  group.children[0].getWorldPosition(center);
  near(center.toArray(), [2, 0.9, -10]);
  assert.equal(group.userData.measuredCenter, true);
  overlay.dispose();
});
