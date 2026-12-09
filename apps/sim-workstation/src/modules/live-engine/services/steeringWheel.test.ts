import { afterEach, describe, expect, it, vi } from 'vitest'
import { listWheelDevices, readWheelDevice, readWheelInput, validateWheelCalibration, type WheelCalibration } from './steeringWheel'

const fiveTurns = (): WheelCalibration => ({
  travelDegrees: 1800,
  steering: { axis: 0, left: -.9, center: .1, right: .8 },
  throttle: { axis: 1, released: 1, pressed: -1 },
  brake: { axis: 2, released: -.8, pressed: .9 },
})

afterEach(() => vi.unstubAllGlobals())

describe('physical steering wheel input', () => {
  it('derives signed angles on both sides of the calibrated center', () => {
    const config = fiveTurns()
    expect(readWheelInput({ axes: [-.4, 1, -.8] }, config)?.angleDegrees).toBeCloseTo(-450)
    expect(readWheelInput({ axes: [.45, 1, -.8] }, config)?.angleDegrees).toBeCloseTo(450)
    expect(readWheelInput({ axes: [.1, 1, -.8] }, config)?.angleDegrees).toBe(0)
    expect(readWheelInput({ axes: [-1, 1, -.8] }, config)?.control.steer).toBe(-1)
    expect(readWheelInput({ axes: [1, 1, -.8] }, config)?.control.steer).toBe(1)
    expect(readWheelInput({ axes: [.103, 1, -.8] }, config)).toEqual({
      angleDegrees: expect.any(Number),
      control: { steer: 0, throttle: 0, brake: 0, reverse: false, hand_brake: false },
    })
  })

  it('supports wheels that report right as a negative axis', () => {
    const config = fiveTurns()
    config.steering = { axis: 0, left: .8, center: .1, right: -.9 }
    expect(readWheelInput({ axes: [.8, 1, -.8] }, config)?.angleDegrees).toBe(-900)
    expect(readWheelInput({ axes: [-.9, 1, -.8] }, config)?.angleDegrees).toBe(900)
  })

  it('keeps analog throttle and brake proportionate and prioritizes brake', () => {
    const config = fiveTurns()
    const accelerating = readWheelInput({ axes: [.1, 0, -.8] }, config, true)!.control
    expect(accelerating.throttle).toBeCloseTo(.49)
    expect(accelerating.reverse).toBe(true)
    expect(accelerating.brake).toBe(0)
    expect(readWheelInput({ axes: [.1, -1, .05] }, config)!.control.throttle).toBe(0)
    expect(readWheelInput({ axes: [.1, -1, .05] }, config)!.control.brake).toBeCloseTo(.49)
    expect(readWheelInput({ axes: [.1, -1, .9] }, config)!.control.brake).toBe(1)
  })

  it('supports pedals on one axis and keeps the resting band neutral', () => {
    const config = fiveTurns()
    config.throttle = { axis: 1, released: .005, pressed: 1 }
    config.brake = { axis: 1, released: -.005, pressed: -1 }
    expect(validateWheelCalibration(config, 2)).toBeNull()
    expect(readWheelInput({ axes: [.1, .004] }, config)?.control).toMatchObject({ throttle: 0, brake: 0 })
    expect(readWheelInput({ axes: [.1, 1] }, config)?.control).toMatchObject({ throttle: 1, brake: 0 })
    expect(readWheelInput({ axes: [.1, -1] }, config)?.control).toMatchObject({ throttle: 0, brake: 1 })
  })

  it('rejects invalid calibration and missing or nonfinite readings', () => {
    const config = fiveTurns()
    expect(readWheelInput({ axes: [NaN, 1, -.8] }, config)).toBeNull()
    expect(readWheelInput({ axes: [.1, 1, 1.4] }, config)).toBeNull()
    expect(readWheelInput({ axes: [.1, 1] }, config)).toBeNull()
    expect(validateWheelCalibration({ ...config, travelDegrees: Infinity }, 3)).toMatch('总转角')
    expect(validateWheelCalibration({ ...config, steering: { ...config.steering, center: -1 } }, 3)).toMatch('中心')
    expect(validateWheelCalibration({ ...config, throttle: { ...config.throttle, axis: 0 } }, 3)).toMatch('独立')
    expect(validateWheelCalibration({ ...config, brake: { ...config.throttle } }, 3)).toMatch('共用轴')
  })

  it('binds to the selected connected device and rejects an index reused by a different one', () => {
    const target = { index: 2, id: 'Wheel', connected: true, axes: [0] }
    const gamepads = vi.fn(() => [null, null, target])
    vi.stubGlobal('navigator', { getGamepads: gamepads })
    expect(listWheelDevices()).toEqual([target])
    expect(readWheelDevice({ index: 2, id: 'Wheel' })).toBe(target)
    gamepads.mockReturnValue([null, null, { ...target, id: 'Controller' }])
    expect(readWheelDevice({ index: 2, id: 'Wheel' })).toBeNull()
    gamepads.mockReturnValue([null, null, { ...target, connected: false }])
    expect(readWheelDevice({ index: 2, id: 'Wheel' })).toBeNull()
    gamepads.mockImplementation(() => { throw new DOMException('Blocked', 'SecurityError') })
    expect(listWheelDevices()).toEqual([])
    vi.stubGlobal('navigator', {})
    expect(listWheelDevices()).toEqual([])
  })
})
