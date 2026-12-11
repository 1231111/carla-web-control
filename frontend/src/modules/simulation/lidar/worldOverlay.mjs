// Map and Actor ground truth, kept separate from measured LiDAR returns.
import { localPointToWorld, poseOf, reprojectPoint } from './pointCloud.mjs';
const rad = Math.PI / 180;
export function planarPose(ego) {
  const p = ego?.location, yaw = ego?.rotation?.yaw;
  return p && [p.x, p.y, p.z ?? 0, yaw].every(Number.isFinite)
    ? { x: p.x, y: p.y, z: p.z ?? 0, yaw: yaw * rad } : null;
}
export function worldToLocal(location, ego) {
  if (!poseOf(ego) || !location || ![location.x, location.y, location.z ?? 0].every(Number.isFinite)) return null;
  return reprojectPoint([location.x, location.y, location.z ?? 0],
    { location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0 } }, ego, 0);
}
export function roadTransform(anchor, ego) {
  const a = planarPose(anchor), b = planarPose(ego), p = worldToLocal(anchor?.location, ego);
  return a && b && p ? { position: [p[1], p[2], -p[0]], rotationY: b.yaw - a.yaw,
    basis: relativeBasis({ location: anchor.location, rotation: { yaw: anchor.rotation.yaw } }, ego) } : null;
}
export function relativeBasis(source, target, localRotation = { yaw: 0 }) {
  const local = { location: { x: 0, y: 0, z: 0 }, rotation: localRotation };
  const origin = reprojectPoint([0, 0, 0], source, target, 0);
  return [[0, 1, 0], [0, 0, 1], [-1, 0, 0]].map(axis => {
    const rotated = localPointToWorld(axis, local);
    const endpoint = reprojectPoint(rotated, source, target, 0);
    return [endpoint[1] - origin[1], endpoint[2] - origin[2], -(endpoint[0] - origin[0])];
  });
}
export function localToThree(point, height = 0) { return [point[1], height, -point[0]]; }
const valid2 = p => Array.isArray(p) && p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1]);
function quadTriangles(a, b, c, d, height) {
  return [a, b, c, a, c, d].flatMap(p => localToThree(p, height));
}
export function surfaceTriangles(surface, height = -0.035) {
  const left = surface?.left, right = surface?.right;
  if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) return [];
  const vertices = [];
  for (let i = 1; i < Math.min(left.length, 4096); i += 1) {
    const quad = [left[i - 1], right[i - 1], right[i], left[i]];
    if (quad.every(valid2)) vertices.push(...quadTriangles(...quad, height));
  }
  return vertices;
}
function offsetPath(points, offset) {
  return points.map((p, i) => {
    const a = points[Math.max(0, i - 1)], b = points[Math.min(points.length - 1, i + 1)];
    const dx = b[0] - a[0], dy = b[1] - a[1], length = Math.hypot(dx, dy) || 1;
    return [p[0] - dy / length * offset, p[1] + dx / length * offset];
  });
}
function lineStrip(points, width, broken, height) {
  const out = []; let along = 0;
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1], b = points[i], df = b[0] - a[0], dr = b[1] - a[1], length = Math.hypot(df, dr);
    if (length < 0.0001 || length > 1000) continue;
    const nf = -dr / length * width / 2, nr = df / length * width / 2;
    let at = 0;
    while (at < length - 0.00001) {
      const phase = (along + at) % 8;
      const next = broken ? Math.min(length, at + (phase < 4 ? 4 - phase : 8 - phase)) : length;
      if (!broken || phase < 4) {
        const f0 = a[0] + df * at / length, r0 = a[1] + dr * at / length;
        const f1 = a[0] + df * next / length, r1 = a[1] + dr * next / length;
        out.push(...quadTriangles([f0 + nf, r0 + nr], [f0 - nf, r0 - nr], [f1 - nf, r1 - nr], [f1 + nf, r1 + nr], height));
      }
      at = Math.max(next, at + 0.00001);
    }
    along += length;
  }
  return out;
}
export function markingTriangles(mark) {
  const type = String(mark?.type || '').toLowerCase();
  if (type === 'none' || type === 'edge' || !Array.isArray(mark?.points)) return [];
  const points = mark.points.slice(0, 4096);
  if (points.length < 2 || !points.every(valid2)) return [];
  const width = Number.isFinite(mark.width) ? Math.max(0.08, Math.min(0.5, mark.width)) : 0.125;
  if (type === 'solid solid') {
    const gap = width / 2 + 0.06;
    return [...lineStrip(offsetPath(points, gap), width, false, 0.015), ...lineStrip(offsetPath(points, -gap), width, false, 0.015)];
  }
  return lineStrip(points, width, type.includes('broken'), 0.015);
}
export function crosswalkTriangles(crosswalk) {
  let quad = crosswalk?.polygon;
  if (!Array.isArray(quad) || quad.length < 4 || !quad.slice(0, 4).every(valid2)) return [];
  quad = quad.slice(0, 4);
  let longest = 0, length = 0;
  for (let i = 0; i < 4; i += 1) {
    const n = Math.hypot(quad[(i + 1) % 4][0] - quad[i][0], quad[(i + 1) % 4][1] - quad[i][1]);
    if (n > length) { length = n; longest = i; }
  }
  if (length < 0.1 || length > 250) return [];
  const a = quad[longest], b = quad[(longest + 1) % 4], c = quad[(longest + 2) % 4], d = quad[(longest + 3) % 4];
  const lerp = (p, q, t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
  const out = [];
  for (let distance = 0; distance < length; distance += 0.9) {
    const t0 = distance / length, t1 = Math.min(1, (distance + 0.55) / length);
    out.push(...quadTriangles(lerp(a, b, t0), lerp(d, c, t0), lerp(d, c, t1), lerp(a, b, t1), 0.025));
  }
  return out;
}
export function directionArrowTriangles(arrow) {
  const { center, forward, direction, length, width } = arrow ?? {};
  if ((!valid2(center) || !valid2(forward)) || !['left', 'right'].includes(direction)
    || ![length, width].every(value => Number.isFinite(value) && value > 0 && value <= 20)) return [];
  const magnitude = Math.hypot(...forward.slice(0, 2));
  if (Math.abs(magnitude - 1) > 0.02) return [];
  const f = forward[0] / magnitude, r = forward[1] / magnitude;
  const side = direction === 'right' ? 1 : -1;
  // The map contains an object pose and dimensions. Draw one mirrored
  // symbol for each turn without altering these measured bounds.
  const at = (along, across) => [
    center[0] + f * along * length - r * across * width * side,
    center[1] + r * along * length + f * across * width * side,
  ];
  const height = 0.035;
  const tail = [at(-0.5, -0.5), at(0.12, -0.5), at(0.12, -0.3), at(-0.5, -0.3)];
  const bend = [at(0.12, -0.5), at(0.32, -0.5), at(0.32, 0.17), at(0.12, 0.17)];
  const tip = [at(-0.06, 0.17), at(0.5, 0.17), at(0.22, 0.5)];
  return [...quadTriangles(...tail, height), ...quadTriangles(...bend, height), ...tip.flatMap(p => localToThree(p, height))];
}
export function actorKind(type) {
  const text = String(type || '').toLowerCase();
  return text.startsWith('walker') || text.startsWith('pedestrian') ? 'pedestrian'
    : text.startsWith('vehicle') ? 'vehicle' : text.includes('traffic_light') ? 'trafficLight'
      : text.startsWith('traffic') ? 'sign' : 'obstacle';
}
export const ACTOR_STYLES = {
  pedestrian: { color: 0xee68ff, label: '行人', size: [0.6, 1.8, 0.6] },
  vehicle: { color: 0x25e6ff, label: '车辆', size: [1.9, 1.6, 4.5] },
  trafficLight: { color: 0xffd75c, label: '信号灯', size: [0.5, 2.5, 0.5] },
  sign: { color: 0x68bbff, label: '交通标志', size: [0.5, 1.8, 0.5] },
  obstacle: { color: 0xff9b56, label: '障碍物', size: [0.9, 1.1, 0.9] },
};
export function actorPlacement(actor, ego, radius = 150) {
  const box = actor?.bounding_box, extent = box?.extent, center = box?.location;
  const measuredCenter = !!(center && [center.x, center.y, center.z].every(Number.isFinite) && poseOf(actor));
  const worldCenter = measuredCenter ? localPointToWorld([center.x, center.y, center.z], actor) : null;
  const point = worldToLocal(worldCenter ? { x: worldCenter[0], y: worldCenter[1], z: worldCenter[2] } : actor?.location, ego), p = planarPose(ego);
  if (!point || !p || actor?.id === ego?.id || Math.hypot(point[0], point[1]) > radius) return null;
  const kind = actorKind(actor.type), style = ACTOR_STYLES[kind];
  const supplied = extent ? [extent.y * 2, extent.z * 2, extent.x * 2] : [actor.size?.width, actor.size?.height, actor.size?.length];
  const measuredSize = supplied.every(v => Number.isFinite(v) && v > 0 && v < 100);
  const size = measuredSize ? supplied : style.size;
  // Mesh axes are right/up/back. Transform those three directions through the
  // real local bbox, Actor and target ego rotations (constant work per Actor).
  let basis = null;
  if (measuredCenter) {
    basis = relativeBasis(actor, ego, box.rotation || { yaw: 0 });
  }
  return { kind, size, measuredSize, measuredCenter, position: [point[1], point[2], -point[0]],
    basis, rotationY: p.yaw - (Number.isFinite(actor.rotation?.yaw) ? actor.rotation.yaw * rad : p.yaw), style };
}
