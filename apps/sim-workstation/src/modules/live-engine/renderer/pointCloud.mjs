// Data stays outside Three.js. CARLA sensor coordinates: forward, right, up.
export const MAX_POINTS = 120000;
export const STALE_AFTER_MS = 3000;
export const SENSOR_HEIGHT = 2.4;
// Only a true road plane is muted. 0.35 m used to swallow kerbs, wheels, pedestrian
// legs and every low vertical return into the same near-black dot, which made the
// scan look like flat fog; 0.15 m keeps the ground recessive and lets those objects
// reach the colour ramp.
export const GROUND_LEVEL = 0.15;
// Cars, pedestrians, poles, kerbs and walls all present a vertical face to the
// scanner; a road cell has almost no height spread. Measuring that spread per
// horizontal cell is the one contour cue that comes from real returns instead of
// guessing semantics. Cells grow with range because returns thin out: a fixed
// 1.2 m cell already loses vertical detection past 40 m on this hardware.
export const CONTOUR_BAND = 2.6;
export const CONTOUR_SPAN = 0.4;
const LANE_CELL = [1.2, 1.8, 2.6];
const LANE_KEY = 8192;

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

// Per-point contour weight, computed from the already assembled render buffer.
// 0 = road, 0.5 = flat/lone return, 1 = vertical structure. The shader uses it
// for point size and luminance, so the outline of a car or a pedestrian is drawn
// with bigger, brighter dots than the road it stands on. Nothing is invented:
// a cell only qualifies when its own returns span CONTOUR_SPAN vertically.
export function buildEmphasis(positions, count) {
  const emphasis = new Float32Array(count);
  if (count === 0) return emphasis;
  const low = new Float32Array(count), high = new Float32Array(count), hits = new Int32Array(count);
  const slotOf = new Int32Array(count);
  const slots = new Map();
  let used = 0;
  for (let i = 0; i < count; i += 1) {
    const x = positions[i * 3], y = positions[i * 3 + 1], z = positions[i * 3 + 2];
    const distance = Math.hypot(x, z);
    const lane = distance < 30 ? 0 : distance < 50 ? 1 : 2;
    const size = LANE_CELL[lane];
    const key = ((lane * LANE_KEY + Math.floor(x / size) + 4096) * LANE_KEY) + Math.floor(z / size) + 4096;
    let slot = slots.get(key);
    if (slot === undefined) {
      slot = used; slots.set(key, slot); used += 1;
      low[slot] = y; high[slot] = y;
    } else if (y < low[slot]) low[slot] = y;
    else if (y > high[slot]) high[slot] = y;
    hits[slot] += 1;
    slotOf[i] = slot;
  }
  for (let i = 0; i < count; i += 1) {
    const y = positions[i * 3 + 1];
    if (y <= GROUND_LEVEL) continue;
    const slot = slotOf[i];
    if (hits[slot] > 1 && high[slot] - low[slot] >= CONTOUR_SPAN) {
      // Vehicles, pedestrians, kerbs and guard rails live below CONTOUR_BAND;
      // everything vertical above it is facade/tree mass and only lifts halfway
      // so a distant wall cannot outshine the car the user is looking at.
      emphasis[i] = y <= CONTOUR_BAND ? 1 : 0.62;
    } else emphasis[i] = 0.5;
  }
  return emphasis;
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
  // A single payload already holds a full revolution now that the gateway gates
  // publication on 36/36 azimuth cells. Merging two of those would stack a
  // second, near-identical copy on top of the first: the doubled dots z-fight
  // and the count pulses every time the oldest copy expires.
  const sweep = data.metadata?.sweep;
  const age = data.metadata?.measurement_age_s;
  return { points, intensities, ego: data.ego, measurementPose: data.metadata?.measurement_pose, frame: data.frame, updatedAt: data.updated_at,
    age: typeof age === 'number' && Number.isFinite(age) && age >= 0 ? age : null,
    mount: data.metadata?.sensor_mount,
    timestamp: Number.isFinite(data.metadata?.measurement_timestamp) ? data.metadata.measurement_timestamp : data.updated_at,
    height: Number.isFinite(sensorHeight) ? sensorHeight : SENSOR_HEIGHT, hasIntensity: points.length > 0 && intensities.every(v => v !== null),
    sweepComplete: sweep?.complete === true, sweep: sweep || null };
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
  // One complete revolution per payload: render that revolution alone. Older
  // behaviour stacked up to three near-duplicate scans, so every expiry stepped
  // the point count 48k -> 32k -> 16k and the overlapping dot layers shivered.
  if (frame.sweepComplete) return [frame];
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
  if (!newest) return { positions: new Float32Array(0), colors: new Float32Array(0), emphasis: new Float32Array(0), count: 0, hasIntensity: false };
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
        ? Math.sqrt(intensity) : height <= GROUND_LEVEL ? Math.max(0, height) * 0.45
          : 0.3 + Math.sqrt(Math.min(1, (height - GROUND_LEVEL) / 14)) * 0.7;
      if (byHeight && height <= GROUND_LEVEL) {
        // Muted ground dots keep measured scan spacing visible; the colorful
        // vertical returns then carry the road-edge and facade structure.
        colors[index * 3] = .04;
        colors[index * 3 + 1] = .09;
        colors[index * 3 + 2] = .11;
      } else writeColor(t, colors, index * 3, height <= GROUND_LEVEL && mode !== 'intensity' ? .25 : 1);
      index += 1;
    }
  }
  return { positions: positions.subarray(0, index * 3), colors: colors.subarray(0, index * 3),
    emphasis: buildEmphasis(positions, index), count: index, hasIntensity: history.every(f => f.hasIntensity) };
}
