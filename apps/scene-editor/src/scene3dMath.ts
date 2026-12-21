// World (x east, y north, metres) <-> Three.js (x east, z south) mapping.
// Pure functions, unit-tested; business data stays in canvasModel.
export const worldToThree = (x: number, y: number) => ({ x, z: -y })
export const threeToWorld = (x: number, z: number) => ({ x, y: -z })
const rad = (d: number) => (d * Math.PI) / 180
/** Sedan GLB head faces +Z; SUV GLB head faces -Z (see model SOURCE.md). */
export const sedanYawRad = (yawDeg: number) => rad(yawDeg + 90)
export const suvYawRad = (yawDeg: number) => rad(yawDeg - 90)
export const roundTenth = (v: number) => Math.round(v * 10) / 10
