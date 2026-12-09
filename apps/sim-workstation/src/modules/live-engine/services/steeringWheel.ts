import type { ManualControl } from './liveEngine'

export interface WheelDevice {
  index: number
  id: string
}

export interface PedalCalibration {
  axis: number
  released: number
  pressed: number
}

export interface WheelCalibration {
  travelDegrees: number
  steering: { axis: number; left: number; center: number; right: number }
  throttle: PedalCalibration
  brake: PedalCalibration
}

export interface WheelInput {
  angleDegrees: number
  control: Required<ManualControl>
}

const minimumSpan = .08
const pedalDeadzone = .02
const steeringDeadzone = .01
const axisValue = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 1
const clampUnit = (value: number) => Math.max(0, Math.min(1, value))

export function listWheelDevices(): Gamepad[] {
  try {
    return Array.from(globalThis.navigator?.getGamepads?.() ?? []).filter(
      (device): device is Gamepad => !!device?.connected && device.axes.length > 0)
  } catch {
    // The browser can refuse access before an activation or due to its permissions policy.
    return []
  }
}

export function readWheelDevice(device: WheelDevice): Gamepad | null {
  return listWheelDevices().find(current => current.index === device.index && current.id === device.id) ?? null
}

export function validateWheelCalibration(calibration: WheelCalibration, axisCount: number): string | null {
  if (!Number.isFinite(calibration?.travelDegrees) || calibration.travelDegrees <= 0) return '请输入方向盘标称总转角。'
  const validAxis = (axis: number) => Number.isInteger(axis) && axis >= 0 && axis < axisCount
  const { steering, throttle, brake } = calibration
  if (!steering || !validAxis(steering.axis)
    || ![steering.left, steering.center, steering.right].every(axisValue)) return '请记录方向盘左限位、中心和右限位。'
  const leftOffset = steering.left - steering.center, rightOffset = steering.right - steering.center
  if (leftOffset * rightOffset >= 0 || Math.min(Math.abs(leftOffset), Math.abs(rightOffset)) < minimumSpan) {
    return '方向盘中心应在两个限位之间。请转至左右限位后重新记录。'
  }
  const validPedal = (pedal: PedalCalibration) => pedal && validAxis(pedal.axis)
    && axisValue(pedal.released) && axisValue(pedal.pressed) && Math.abs(pedal.pressed - pedal.released) >= minimumSpan
  if (!validPedal(throttle) || !validPedal(brake)) return '请记录油门和制动踏板松开及踩到底的位置。'
  if (steering.axis === throttle.axis || steering.axis === brake.axis) return '请为方向盘选择独立的轴。'
  if (throttle.axis === brake.axis
    && (Math.abs(throttle.released - brake.released) > pedalDeadzone
      || (throttle.pressed - throttle.released) * (brake.pressed - brake.released) >= 0)) {
    return '共用轴的油门和制动须从同一松开位置向相反方向变化。'
  }
  return null
}

export function readWheelInput(gamepad: Pick<Gamepad, 'axes'>, calibration: WheelCalibration,
  reverse = false): WheelInput | null {
  if (validateWheelCalibration(calibration, gamepad.axes.length)) return null
  const { steering, throttle, brake, travelDegrees } = calibration
  const steeringValue = gamepad.axes[steering.axis], throttleValue = gamepad.axes[throttle.axis]
  const brakeValue = gamepad.axes[brake.axis]
  if (!axisValue(steeringValue) || !axisValue(throttleValue) || !axisValue(brakeValue)) return null

  // The signed physical reading is calibrated from the reported axis and the
  // configured lock-to-lock range. The control dead zone does not affect it.
  const offset = steeringValue - steering.center, rightOffset = steering.right - steering.center
  const normalized = offset * rightOffset >= 0
    ? clampUnit(offset / rightOffset) : -clampUnit(offset / (steering.left - steering.center))
  function pedalPosition(value: number, pedal: PedalCalibration) {
    // Small differences between two recordings of the shared rest position
    // define a neutral band. Neither pedal should activate inside it.
    const released = throttle.axis !== brake.axis ? pedal.released
      : pedal.pressed > pedal.released ? Math.max(throttle.released, brake.released)
        : Math.min(throttle.released, brake.released)
    return clampUnit(((value - released) / (pedal.pressed - released) - pedalDeadzone) / (1 - pedalDeadzone))
  }
  const brakePosition = pedalPosition(brakeValue, brake)
  const steer = Math.sign(normalized) * clampUnit((Math.abs(normalized) - steeringDeadzone) / (1 - steeringDeadzone))
  return {
    angleDegrees: normalized * (travelDegrees / 2),
    control: {
      steer, throttle: brakePosition > 0 ? 0 : pedalPosition(throttleValue, throttle),
      brake: brakePosition, reverse, hand_brake: false,
    },
  }
}
