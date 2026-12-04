// Data stays outside Three.js. CARLA sensor coordinates: forward, right, up.
export const MAX_POINTS = 120000;
export const STALE_AFTER_MS = 3000;
export const SENSOR_HEIGHT = 2.4;

const STOPS = [
  [0, 0.035, 0.06, 1], [0.22, 0, 0.48, 1], [0.43, 0, 0.96, 0.94],
  [0.64, 0.2, 1, 0.13], [0.82, 1, 0.94, 0.025], [1, 1, 0.08, 0.025],
];

export function sampleColor(value) {
  const output = [0, 0, 0];
  writeColor(value, output, 0);
  return output;
}

// Called only when preparing a new/reprojected cloud, never by the render loop.
// Write directly into the reusable upload data without a small array per point.
function writeColor(value, output, offset, brightness = 1) {
  const t = Math.max(0, Math.min(1, value));
  for (let i = 1; i < STOPS.length; i += 1) {
    if (t <= STOPS[i][0]) {
      const a = STOPS[i - 1], b = STOPS[i], f = (t - a[0]) / (b[0] - a[0]);
      output[offset] = (a[1] + (b[1] - a[1]) * f) * brightness;
      output[offset + 1] = (a[2] + (b[2] - a[2]) * f) * brightness;
      output[offset + 2] = (a[3] + (b[3] - a[3]) * f) * brightness;
      return;
    }
  }
}

export function poseOf(ego) {
  const p = ego?.location;
  const r = ego?.rotation;
  if (!p || !r || ![p.x, p.y, p.z, r.yaw, r.pitch ?? 0, r.roll ?? 0].every(Number.isFinite)) return null;
  const yaw = r.yaw * Math.PI / 180, pitch = (r.pitch ?? 0) * Math.PI / 180, roll = (r.roll ?? 0) * Math.PI / 180;
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch), cr = Math.cos(roll), sr = Math.sin(roll);
  // CARLA Transform rotation (left handed world). Columns are forward/right/up.
  return { p, m: [cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr,
    cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr, sp, -cp * sr, cp * cr] };
}

export function localPointToWorld(point, transform) {
  const pose = poseOf(transform);
  if (!pose) return null;
  const m = pose.m;
  return [m[0] * point[0] + m[1] * point[1] + m[2] * point[2] + pose.p.x,
    m[3] * point[0] + m[4] * point[1] + m[5] * point[2] + pose.p.y,
    m[6] * point[0] + m[7] * point[1] + m[8] * point[2] + pose.p.z];
}

function projectorFor(sourceEgo, targetEgo, mountHeight) {
  const source = poseOf(sourceEgo), target = poseOf(targetEgo);
  if (!source || !target) return point => point.slice(0, 3);
  const a = source.m, b = target.m;
  return point => {
    const x = point[0], y = point[1], z = point[2] + mountHeight;
    const wx = a[0] * x + a[1] * y + a[2] * z + source.p.x - target.p.x;
    const wy = a[3] * x + a[4] * y + a[5] * z + source.p.y - target.p.y;
    const wz = a[6] * x + a[7] * y + a[8] * z + source.p.z - target.p.z;
    return [b[0] * wx + b[3] * wy + b[6] * wz, b[1] * wx + b[4] * wy + b[7] * wz,
      b[2] * wx + b[5] * wy + b[8] * wz - mountHeight];
  };
}

export function reprojectPoint(point, sourceEgo, targetEgo, mountHeight = SENSOR_HEIGHT) {
  return projectorFor(sourceEgo, targetEgo, mountHeight)(point);
}

export function normalizeFrame(data) {
  if (!data?.ok || !Array.isArray(data.points)) return null;
  const points = [], intensities = [];
  const stride = Math.max(1, Math.ceil(data.points.length / 60000));
  for (let i = 0; i < data.points.length; i += stride) {
    const p = data.points[i];
    if (!Array.isArray(p) || p.length < 3 || !p.slice(0, 3).every(Number.isFinite)) continue;
    points.push(p.slice(0, 3));
    const intensity = data.intensities?.[i];
    intensities.push(typeof intensity === 'number' && Number.isFinite(intensity) ? Math.max(0, Math.min(1, intensity)) : null);
  }
  const sensorHeight = data.metadata?.sensor_mount?.z;
  return { points, intensities, ego: data.ego, measurementPose: data.metadata?.measurement_pose, frame: data.frame, updatedAt: data.updated_at,
    mount: data.metadata?.sensor_mount,
    timestamp: Number.isFinite(data.metadata?.measurement_timestamp) ? data.metadata.measurement_timestamp : data.updated_at,
    height: Number.isFinite(sensorHeight) ? sensorHeight : SENSOR_HEIGHT, hasIntensity: points.length > 0 && intensities.every(v => v !== null) };
}

export function sourceMismatch(data) {
  const parent = data?.metadata?.parent_actor_id, ego = data?.ego;
  if (parent != null && ego?.id != null && String(parent) !== String(ego.id)) return true;
  const sensor = data?.metadata?.measurement_pose?.location;
  if (!sensor || !ego?.location || ![sensor.x, sensor.y, ego.location.x, ego.location.y].every(Number.isFinite)) return false;
  // Catch the confirmed orphan-at-world-origin failure. Allow normal capture/GET
  // time skew for moving cars; never translate an unrelated sensor onto ego.
  const tolerance = Math.max(3, Math.abs(ego.speed_mps || 0) * 3);
  return Math.hypot(sensor.x - ego.location.x, sensor.y - ego.location.y) > tolerance;
}

function stationaryTogether(a, b) {
  if (a?.id === undefined || a.id !== b?.id || !poseOf(a) || !poseOf(b)) return false;
  if (![a.speed_mps, b.speed_mps].every(v => Number.isFinite(v) && Math.abs(v) <= 0.01)) return false;
  const p = a.location, q = b.location;
  if (Math.hypot(p.x - q.x, p.y - q.y, p.z - q.z) > 0.02) return false;
  return ['yaw', 'pitch', 'roll'].every(key => {
    const delta = (a.rotation[key] ?? 0) - (b.rotation[key] ?? 0);
    return Math.abs(((delta + 540) % 360) - 180) <= 0.02;
  });
}

export function appendFrame(history, frame) {
  if (!frame || (frame.frame === history.at(-1)?.frame && frame.updatedAt === history.at(-1)?.updatedAt)) return history;
  const previous = history.at(-1);
  const sameSession = previous && frame.frame > previous.frame && frame.updatedAt >= previous.updatedAt && frame.timestamp >= previous.timestamp;
  // Capture-pose scans expire at 250 ms. Legacy XYZ may merge up to 500 ms only
  // while the reported vehicle pose and speed stay stationary. No invented points.
  const recent = !sameSession ? [] : poseOf(frame.measurementPose) ? history.filter(f => poseOf(f.measurementPose)
    && frame.timestamp - f.timestamp <= 0.25 && Math.abs(f.height - frame.height) < 0.01)
    : history.filter(f => !poseOf(f.measurementPose) && stationaryTogether(f.ego, frame.ego)
      && frame.updatedAt - f.updatedAt <= 0.5 && Math.abs(f.height - frame.height) < 0.01);
  return [...recent, frame].slice(-3);
}

export function buildCloud(history, mode = 'height', range = 80, targetEgo = null) {
  const newest = history.at(-1);
  if (!newest) return { positions: new Float32Array(0), colors: new Float32Array(0), count: 0, hasIntensity: false };
  const capacity = Math.min(MAX_POINTS, history.reduce((sum, f) => sum + f.points.length, 0));
  const positions = new Float32Array(capacity * 3), colors = new Float32Array(capacity * 3);
  const total = history.reduce((sum, f) => sum + f.points.length, 0);
  const stride = Math.max(1, Math.ceil(total / MAX_POINTS));
  let index = 0, seen = 0;
  for (const frame of history) {
    const target = poseOf(targetEgo);
    const captured = poseOf(frame.measurementPose);
    // A measured sensor world pose already includes its mount. Render all scans
    // in the SAME current ego origin used by map and Actor truth.
    const project = target && captured ? projectorFor(frame.measurementPose, targetEgo, 0)
      : !target && frame !== newest && captured ? projectorFor(frame.measurementPose, newest.measurementPose, 0) : null;
    const legacyProject = target && !captured && poseOf(frame.ego) ? projectorFor(frame.ego, targetEgo, 0) : null;
    for (let i = 0; i < frame.points.length; i += 1) {
      if (seen++ % stride) continue;
      let p = project ? project(frame.points[i]) : frame.points[i];
      let egoOrigin = !!(target && captured);
      if (legacyProject) {
        // Old XYZ only has a GET-time ego pose: a compatibility approximation,
        // not fabricated capture metadata. Never apply the mount twice.
        const mount = frame.mount || { x: 0, y: 0, z: frame.height };
        const mounted = localPointToWorld(frame.points[i], { location: { x: mount.x ?? 0, y: mount.y ?? 0, z: mount.z ?? frame.height },
          rotation: { pitch: mount.pitch ?? 0, yaw: mount.yaw ?? 0, roll: mount.roll ?? 0 } });
        p = legacyProject(mounted); egoOrigin = true;
      }
      const distance = Math.hypot(...p);
      if (distance > range || distance < 1 || index >= capacity) continue;
      const height = p[2] + (egoOrigin ? 0 : newest.height);
      positions.set([p[1], height, -p[0]], index * 3);
      const intensity = frame.intensities[i];
      const byHeight = mode !== 'distance' && !(mode === 'intensity' && intensity !== null);
      const t = mode === 'distance' ? distance / range : mode === 'intensity' && intensity !== null
        ? Math.sqrt(intensity) : height <= 0.35 ? Math.max(0, height) * 0.45
          : 0.28 + Math.sqrt(Math.min(1, (height - 0.35) / 14)) * 0.72;
      if (byHeight && height <= .35) {
        // Muted ground dots keep measured scan spacing visible; the colorful
        // vertical returns then carry the road-edge and facade structure.
        colors[index * 3] = .055;
        colors[index * 3 + 1] = .12;
        colors[index * 3 + 2] = .15;
      } else writeColor(t, colors, index * 3, height <= .35 && mode !== 'intensity' ? .3 : .9);
      index += 1;
    }
  }
  return { positions: positions.subarray(0, index * 3), colors: colors.subarray(0, index * 3), count: index,
    hasIntensity: history.every(f => f.hasIntensity) };
}
