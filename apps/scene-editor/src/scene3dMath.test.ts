import { describe, expect, it } from 'vitest'
import { roundTenth, sedanYawRad, suvYawRad, threeToWorld, worldToThree } from './scene3dMath'
describe('scene3dMath', () => {
  it('world/three round-trips', () => {
    const t = worldToThree(30, 3.5); expect(t).toEqual({ x: 30, z: -3.5 })
    expect(threeToWorld(t.x, t.z)).toEqual({ x: 30, y: 3.5 })
  })
  it('model head directions differ by 180 degrees', () => {
    expect(sedanYawRad(0) - suvYawRad(0)).toBeCloseTo(Math.PI)
    expect(sedanYawRad(90)).toBeCloseTo(Math.PI)
  })
  it('rounds drag positions to 0.1 m', () => {
    expect(roundTenth(1.26)).toBe(1.3); expect(roundTenth(-3.54)).toBe(-3.5)
  })
})
