// Pose maths for the scrolling world. Kept free of Three.js so the interesting
// part — how a stale scan must move while the car keeps driving — is unit
// testable. CARLA poses come from poseOf(); its `m` is row-major, columns are
// forward/right/up. The scene is right-handed (x right, y up, z back), so every
// vector maps (x, y, z) -> (y, z, -x).
import { poseOf } from './pointCloud.mjs';

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
// Shortest arc, result in (-180, 180].
const wrap = deg => ((deg + 540) % 360) - 180;

/** Scene-space position + column basis (x right, y up, z back) for one CARLA pose. */
export function threePose(ego) {
  const pose = poseOf(ego);
  if (!pose) return null;
  const m = pose.m;
  return {
    position: [pose.p.y, pose.p.z, -pose.p.x],
    basis: [[m[4], m[7], -m[1]], [m[5], m[8], -m[2]], [-m[3], -m[6], m[0]]],
  };
}

/** Transform that re-expresses geometry anchored at `anchor` in `now`'s frame.
 * A scan is only valid in the frame it was captured in; this is the rigid
 * inverse that keeps it in the world while the car drives on. Identity when
 * both poses match, so a fresh scan is placed exactly where it was captured. */
export function relativeTransform(anchor, now) {
  const a = threePose(anchor), n = threePose(now);
  if (!a || !n) return null;
  const [r0, u0, b0] = n.basis, d = [
    a.position[0] - n.position[0], a.position[1] - n.position[1], a.position[2] - n.position[2]];
  // R_now^T * (p_anchor - p_now) and R_now^T * R_anchor.
  return {
    position: [dot(r0, d), dot(u0, d), dot(b0, d)],
    basis: [0, 1, 2].map(i => [dot(r0, a.basis[i]), dot(u0, a.basis[i]), dot(b0, a.basis[i])]),
  };
}

/** Linear blend of two poses; yaw takes the shortest arc, pitch/roll are small
 * enough that a straight blend cannot introduce a visible artefact. `f` may
 * exceed 1: that is how a held scan is predicted forward to the present. */
export function interpolatePose(a, b, f) {
  const pa = a?.location, pb = b?.location;
  if (!pa || !pb || !Number.isFinite(f) || f < 0
    || ![pa.x, pa.y, pa.z, pb.x, pb.y, pb.z].every(Number.isFinite)) return null;
  const ra = a.rotation || {}, rb = b.rotation || {};
  const angle = key => {
    const from = Number.isFinite(ra[key]) ? ra[key] : 0, to = Number.isFinite(rb[key]) ? rb[key] : 0;
    return from + (key === 'yaw' ? wrap(to - from) : to - from) * f;
  };
  return {
    location: { x: pa.x + (pb.x - pa.x) * f, y: pa.y + (pb.y - pa.y) * f, z: pa.z + (pb.z - pa.z) * f },
    rotation: { yaw: angle('yaw'), pitch: angle('pitch'), roll: angle('roll') },
  };
}

/** Pose at time `t` (seconds) from ascending samples. Beyond the newest sample
 * the last measurement is held: predicting instead would correct itself at the
 * next sample boundary, and that correction is a visible step. The caller
 * renders a little behind `now` so `t` stays inside the newest window. */
export function samplePose(samples, t) {
  if (!Array.isArray(samples) || !samples.length) return null;
  if (!(t > samples[0].t)) return samples[0].ego;
  for (let i = 1; i < samples.length; i += 1) {
    const previous = samples[i - 1], next = samples[i];
    if (t <= next.t) {
      const span = next.t - previous.t;
      return span > 0 ? interpolatePose(previous.ego, next.ego, (t - previous.t) / span) : next.ego;
    }
  }
  return samples[samples.length - 1].ego;
}
