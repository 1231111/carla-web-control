import { describe, expect, it } from 'vitest'
import { interpolatePose, relativeTransform, samplePose, threePose } from './worldPose.mjs'
import { localPointToWorld, poseOf, reprojectPoint } from './pointCloud.mjs'

const pose = (x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0) =>
  ({ id: 1, location: { x, y, z }, rotation: { yaw, pitch, roll } })
const close = (value: number, expectd: number, digits = 6) => expect(value).toBeCloseTo(expectd, digits)
const expectBasis = (actual: number[][], expected: number[][]) =>
  expected.forEach((row, i) => row.forEach((value, j) => close(actual[i][j], value)))

describe('scene pose maths', () => {
  it('maps a CARLA pose into the right-handed scene axes', () => {
    const view = threePose(pose(2, 3, 1))
    expect(view!.position).toEqual([3, 1, -2])
    expectBasis(view!.basis, [[1, 0, 0], [0, 1, 0], [0, 0, 1]])
  })
  it('is the identity when the scan frame and the current frame agree', () => {
    const relative = relativeTransform(pose(4, 5, 0, 33, 2, -1), pose(4, 5, 0, 33, 2, -1))!
    expect(relative.position.map(v => Math.abs(v) < 1e-9)).toEqual([true, true, true])
    relative.basis.forEach((axis, i) => axis.forEach((v, j) => close(v, i === j ? 1 : 0)))
  })
  it('slides a held scan backwards by exactly the distance driven', () => {
    const relative = relativeTransform(pose(), pose(10))!
    // Scene front is -z, so a car 10 m ahead leaves the old world behind at +z.
    close(relative.position[0], 0); close(relative.position[1], 0); close(relative.position[2], 10)
    relative.basis.forEach((axis, i) => axis.forEach((v, j) => close(v, i === j ? 1 : 0)))
  })
  it('keeps the transform a pure rotation when the car also turns', () => {
    const relative = relativeTransform(pose(), pose(10, 0, 0, 90))!
    // After a 90° turn the scan origin sits 10 m along the car's right axis.
    close(relative.position[0], 10); close(relative.position[1], 0); close(relative.position[2], 0)
    expectBasis(relative.basis, [[0, 0, -1], [0, 1, 0], [1, 0, 0]])
    const determinant = relative.basis[0][0] * (relative.basis[1][1] * relative.basis[2][2] - relative.basis[1][2] * relative.basis[2][1])
      - relative.basis[0][1] * (relative.basis[1][0] * relative.basis[2][2] - relative.basis[1][2] * relative.basis[2][0])
      + relative.basis[0][2] * (relative.basis[1][0] * relative.basis[2][1] - relative.basis[1][1] * relative.basis[2][0])
    close(determinant, 1)
  })
  it('agrees with the existing reprojection for a tilted, rotated pair', () => {
    const anchor = pose(12, -7, 0.4, 128, 3.5, -2)
    const now = pose(19, -3, 0.45, 141, 2.5, 1.5)
    const relative = relativeTransform(anchor, now)!
    for (const local of [[3, 1, -1.2], [-8, 2.2, 0.3], [0, 0, 0], [21, -4, 2.4]]) {
      const scene = [local[1], local[2], -local[0]]
      const moved = [0, 1, 2].map(row => relative.basis[0][row] * scene[0] + relative.basis[1][row] * scene[1]
        + relative.basis[2][row] * scene[2] + relative.position[row])
      // Same point, expressed by the established world->local path.
      const world = localPointToWorld(local, anchor)!
      const expected = reprojectPoint(world, { location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0 } }, now, 0)!
      close(moved[0], expected[1]); close(moved[1], expected[2]); close(moved[2], -expected[0])
    }
  })
  it('interpolates through the shortest yaw arc and holds the last sample', () => {
    const middle = interpolatePose(pose(0, 0, 0, 179), pose(10, 0, 0, -179), .5)!
    close(middle.location.x, 5); close(Math.abs(middle.rotation.yaw), 180)
    // Prediction past the newest sample is allowed; negative time is not.
    close(interpolatePose(pose(), pose(1), 1.2)!.location.x, 1.2)
    expect(interpolatePose(pose(), pose(1), -0.1)).toBeNull()
    close(interpolatePose(pose(), pose(4, 0, 0, 90), .25)!.rotation.yaw, 22.5)
  })
  it('advances the world in small per-frame steps instead of one jump per scan', () => {
    // Two Actor-lane samples 120 ms apart while the car drives at 8 m/s.
    const samples = [{ t: 100, ego: pose(0) }, { t: 100.12, ego: pose(0.96) }]
    const offsets: number[] = []
    for (let frame = 0; frame < 31; frame += 1) {
      const t = 100 + (frame / 30) * 0.12
      offsets.push(relativeTransform(samples[0].ego, samplePose(samples, t)!)!.position[2])
    }
    // Monotone, and no step is a whole scan's worth of travel: the previous
    // behaviour held the cloud still for 120 ms and then moved it 0.96 m at once.
    for (let i = 1; i < offsets.length; i += 1) {
      expect(offsets[i]).toBeGreaterThan(offsets[i - 1])
      expect(offsets[i] - offsets[i - 1]).toBeLessThan(0.04)
    }
    close(offsets[offsets.length - 1], 0.96, 3)
  })
  it('samples a pose timeline and holds the newest measurement', () => {
    const samples = [{ t: 10, ego: pose(0, 0, 0, 0) }, { t: 11, ego: pose(10, 0, 0, 0) }]
    close(samplePose(samples, 10.5)!.location.x, 5)
    expect(samplePose(samples, 9)!.location.x).toBe(0)
    // Past the newest sample the last measurement is held: the render delay keeps
    // the render instant inside the window, so this only happens on a stall.
    expect(samplePose(samples, 11.4)!.location.x).toBe(10)
    expect(samplePose(samples, 20)!.location.x).toBe(10)
    expect(samplePose([], 1)).toBeNull()
    // A single sample has nothing to interpolate with; it must not throw (that
    // used to kill the whole animation loop on the first frame after a reset).
    const single = [{ t: 10, ego: pose(3, 4, 0, 15) }]
    expect(samplePose(single, 10.5)!.location.x).toBe(3)
    expect(samplePose(single, 9)!.location.x).toBe(3)
    expect(poseOf(samplePose(samples, 10.25))).not.toBeNull()
  })
})
