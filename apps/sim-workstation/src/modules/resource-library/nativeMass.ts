/** 车辆动力学档案（nativePhysics）契约。
 * v1 `aw-hil.native-mass/1`：仅试验质量，旧档案继续可读。
 * v2 `aw-hil.native-dynamics/2`：稀疏 params，只存改过的参数；
 * Run 初始化时由后端写入引擎并回读核对，停止时恢复原值。 */
const models = new Map([['tesla-model3', 'vehicle.tesla.model3'], ['nissan-patrol', 'vehicle.nissan.patrol']])
export const nativeBlueprint = (model: string) => models.get(model)

export type WheelPosition = 'FL' | 'FR' | 'RL' | 'RR'
export interface NativeWheelParams {
  position: WheelPosition
  frictionMultiplier?: number
  radiusM?: number
  maxSteerAngleDeg?: number
  maxBrakeTorqueNm?: number
  maxHandbrakeTorqueNm?: number
  steeringEnabled?: boolean
  brakeEnabled?: boolean
  handbrakeEnabled?: boolean
  engineEnabled?: boolean
  absEnabled?: boolean
  tractionControlEnabled?: boolean
}
export interface NativeDynamicsParams {
  massKg?: number
  /** 绝对值语义：z 为引擎质心坐标绝对值，可只给 z；无回读时前端不发送此字段。 */
  centerOfMassM?: { x?: number; y?: number; z?: number }
  dragCoefficient?: number
  maxRpm?: number
  maxTorqueNm?: number
  torqueCurve?: [number, number][]
  finalRatio?: number
  forwardGearRatios?: number[]
  reverseGearRatios?: number[]
  useAutomaticGears?: boolean
  gearChangeTimeS?: number
  revUpMoi?: number
  steeringCurve?: [number, number][]
  wheels?: NativeWheelParams[]
}
export interface NativeDynamicsProfile {
  schemaVersion: 'aw-hil.native-dynamics/2'
  blueprintId: string
  source: string
  params: NativeDynamicsParams
}

/** 引擎回读（status.ego.geometry.dynamics），字段可能缺失；只读展示与基线对比用。 */
export interface DynamicsReadbackWheel {
  position?: string
  friction_multiplier?: number | null
  radius_m?: number | null
  max_steer_angle_deg?: number | null
  max_brake_torque_nm?: number | null
  max_handbrake_torque_nm?: number | null
  steering_enabled?: boolean | null
  brake_enabled?: boolean | null
  handbrake_enabled?: boolean | null
  engine_enabled?: boolean | null
  abs_enabled?: boolean | null
  traction_control_enabled?: boolean | null
  cornering_stiffness?: number | null
  spring_rate?: number | null
  suspension_damping_ratio?: number | null
  wheel_width_m?: number | null
}
export interface DynamicsReadback {
  /** 几何回读质心高度（geometry.cg_height_m，由 BenchTaskComposer 并入），质心配置换算用。 */
  cg_height_m?: number | null
  mass_kg?: number | null
  center_of_mass_m?: { x?: number | null; y?: number | null; z?: number | null } | null
  drag_coefficient?: number | null
  max_rpm?: number | null
  max_torque_nm?: number | null
  torque_curve?: [number, number][] | null
  final_ratio?: number | null
  forward_gear_ratios?: number[] | null
  reverse_gear_ratios?: number[] | null
  use_automatic_gears?: boolean | null
  gear_change_time_s?: number | null
  rev_up_moi?: number | null
  steering_curve?: [number, number][] | null
  wheels?: DynamicsReadbackWheel[] | null
}

/** 参数校验范围（与后端约定一致；UI 滑杆范围取其子集）。 */
export const DYNAMICS_PARAM_RANGES = {
  massKg: { min: 0, max: 10000, exclusiveMin: true },
  centerOfMassM: { min: -5, max: 5, exclusiveMin: false },
  dragCoefficient: { min: 0, max: 2, exclusiveMin: false },
  maxRpm: { min: 0, max: 30000, exclusiveMin: true },
  maxTorqueNm: { min: 0, max: 10000, exclusiveMin: true },
  finalRatio: { min: 0, max: 20, exclusiveMin: true },
  gearChangeTimeS: { min: 0, max: 5, exclusiveMin: false },
  revUpMoi: { min: 0, max: 10, exclusiveMin: true },
  frictionMultiplier: { min: 0, max: 3, exclusiveMin: false },
  radiusM: { min: 0.05, max: 1, exclusiveMin: true },
  maxSteerAngleDeg: { min: 0, max: 90, exclusiveMin: false },
  maxBrakeTorqueNm: { min: 0, max: 50000, exclusiveMin: false },
  maxHandbrakeTorqueNm: { min: 0, max: 50000, exclusiveMin: false },
} as const

type Range = { min: number; max: number; exclusiveMin: boolean }
const inRange = (value: unknown, range: Range): value is number =>
  typeof value === 'number' && Number.isFinite(value)
  && (range.exclusiveMin ? value > range.min : value >= range.min) && value <= range.max
const isRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value)
const exactKeys = (row: Record<string, unknown>, allowed: readonly string[]) =>
  Object.keys(row).every(key => allowed.includes(key))
const validSource = (source: unknown): source is string =>
  typeof source === 'string' && !!source.trim() && source.length <= 160 && !/[\x00-\x1f\x7f]/.test(source)

function curve(value: unknown, xRange: Range, yRange: Range,
  minPoints = 1, maxPoints = 64): [number, number][] | null {
  if (!Array.isArray(value) || value.length < minPoints || value.length > maxPoints) return null
  const result: [number, number][] = []
  for (const point of value) {
    if (!Array.isArray(point) || point.length !== 2
      || !inRange(point[0], xRange) || !inRange(point[1], yRange)) return null
    if (result.length && point[0] <= result[result.length - 1][0]) return null
    result.push([point[0], point[1]])
  }
  return result
}
function gearRatios(value: unknown, sign: 1 | -1, maxLength = 16): number[] | null {
  if (!Array.isArray(value) || value.length < 1 || value.length > maxLength) return null
  if (!value.every(item => typeof item === 'number' && Number.isFinite(item)
    && item !== 0 && Math.abs(item) <= 10)) return null
  const ratios = value as number[]
  return ratios.every(item => sign > 0 ? item > 0 : item < 0) ? [...ratios] : null
}
const WHEEL_NUMERIC = ['frictionMultiplier', 'radiusM', 'maxSteerAngleDeg',
  'maxBrakeTorqueNm', 'maxHandbrakeTorqueNm'] as const
const WHEEL_BOOLEAN = ['steeringEnabled', 'brakeEnabled', 'handbrakeEnabled',
  'engineEnabled', 'absEnabled', 'tractionControlEnabled'] as const
function wheels(value: unknown): NativeWheelParams[] | null {
  if (!Array.isArray(value) || value.length < 1 || value.length > 4) return null
  const seen = new Set<string>()
  const result: NativeWheelParams[] = []
  for (const item of value) {
    if (!isRecord(item) || !exactKeys(item, ['position', ...WHEEL_NUMERIC, ...WHEEL_BOOLEAN])) return null
    const position = item.position
    if (position !== 'FL' && position !== 'FR' && position !== 'RL' && position !== 'RR') return null
    if (seen.has(position) || Object.keys(item).length < 2) return null
    seen.add(position)
    const wheel: NativeWheelParams = { position }
    for (const key of WHEEL_NUMERIC) {
      if (key in item) {
        if (!inRange(item[key], DYNAMICS_PARAM_RANGES[key])) return null
        wheel[key] = item[key]
      }
    }
    for (const key of WHEEL_BOOLEAN) {
      if (key in item) {
        if (typeof item[key] !== 'boolean') return null
        wheel[key] = item[key]
      }
    }
    result.push(wheel)
  }
  return result
}

/** 校验并规范化稀疏 params；任一字段非法或含未知键返回 null。空 params 合法（沿用蓝图）。 */
export function validateDynamicsParams(params: unknown): NativeDynamicsParams | null {
  if (!isRecord(params)) return null
  const allowed = ['massKg', 'centerOfMassM', 'dragCoefficient', 'maxRpm', 'maxTorqueNm',
    'torqueCurve', 'finalRatio', 'forwardGearRatios', 'reverseGearRatios', 'useAutomaticGears',
    'gearChangeTimeS', 'revUpMoi', 'steeringCurve', 'wheels']
  if (!exactKeys(params, allowed)) return null
  const result: NativeDynamicsParams = {}
  for (const key of ['massKg', 'dragCoefficient', 'maxRpm', 'maxTorqueNm',
    'finalRatio', 'gearChangeTimeS', 'revUpMoi'] as const) {
    if (key in params) {
      if (!inRange(params[key], DYNAMICS_PARAM_RANGES[key])) return null
      result[key] = params[key]
    }
  }
  if ('centerOfMassM' in params) {
    const com = params.centerOfMassM
    if (!isRecord(com) || !exactKeys(com, ['x', 'y', 'z']) || !Object.keys(com).length) return null
    const center: { x?: number; y?: number; z?: number } = {}
    for (const axis of ['x', 'y', 'z'] as const) {
      if (axis in com) {
        if (!inRange(com[axis], DYNAMICS_PARAM_RANGES.centerOfMassM)) return null
        center[axis] = com[axis]
      }
    }
    result.centerOfMassM = center
  }
  if ('torqueCurve' in params) {
    const value = curve(params.torqueCurve, { min: 0, max: 30000, exclusiveMin: false },
      { min: 0, max: 10000, exclusiveMin: false }, 2, 32)
    if (!value) return null
    result.torqueCurve = value
  }
  if ('steeringCurve' in params) {
    const value = curve(params.steeringCurve, { min: 0, max: 400, exclusiveMin: false },
      { min: 0, max: 2, exclusiveMin: false })
    if (!value) return null
    result.steeringCurve = value
  }
  if ('forwardGearRatios' in params) {
    const value = gearRatios(params.forwardGearRatios, 1, 12)
    if (!value) return null
    result.forwardGearRatios = value
  }
  if ('reverseGearRatios' in params) {
    const value = gearRatios(params.reverseGearRatios, -1)
    if (!value) return null
    result.reverseGearRatios = value
  }
  if ('useAutomaticGears' in params) {
    if (typeof params.useAutomaticGears !== 'boolean') return null
    result.useAutomaticGears = params.useAutomaticGears
  }
  if ('wheels' in params) {
    const value = wheels(params.wheels)
    if (!value) return null
    result.wheels = value
  }
  return result
}

export function nativeMassSettings(model: string, kg: unknown, source: unknown) {
  const massKg = typeof kg === 'string' ? Number(kg) : kg
  const blueprintId = nativeBlueprint(model)
  if (!blueprintId || !inRange(massKg, DYNAMICS_PARAM_RANGES.massKg) || !validSource(source)) return null
  return { model, nativePhysics: { schemaVersion: 'aw-hil.native-mass/1', blueprintId, massKg, source } }
}

/** 生成 v2 动力学档案 config；params 稀疏，只含调用方传入的改动项。 */
export function nativeDynamicsSettings(model: string, params: unknown, source: unknown) {
  const blueprintId = nativeBlueprint(model)
  const validated = validateDynamicsParams(params)
  if (!blueprintId || !validated || !validSource(source)) return null
  return {
    model,
    nativePhysics: {
      schemaVersion: 'aw-hil.native-dynamics/2' as const, blueprintId, source, params: validated,
    } satisfies NativeDynamicsProfile,
  }
}

/** 读动力学档案：v2 原样返回 params；旧 v1 质量档案转 params { massKg }。非法返回 null。 */
export function readDynamics(config: unknown): NativeDynamicsProfile | null {
  if (!isRecord(config) || typeof config.model !== 'string'
    || Object.keys(config).length !== 2 || !('nativePhysics' in config)) return null
  const row = config.nativePhysics
  if (!isRecord(row) || row.blueprintId !== nativeBlueprint(config.model) || !validSource(row.source)) return null
  if (row.schemaVersion === 'aw-hil.native-mass/1') {
    if (Object.keys(row).length !== 4 || !inRange(row.massKg, DYNAMICS_PARAM_RANGES.massKg)) return null
    return {
      schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: nativeBlueprint(config.model) as string,
      source: row.source, params: { massKg: row.massKg },
    }
  }
  if (row.schemaVersion !== 'aw-hil.native-dynamics/2' || Object.keys(row).length !== 4) return null
  return nativeDynamicsSettings(config.model, row.params, row.source)?.nativePhysics ?? null
}

/** 兼容旧调用方：v1 返回质量档案；v2 返回蓝图/来源及 params 中的 massKg（可能缺失）。 */
export function readMass(config: unknown) {
  const profile = readDynamics(config)
  if (!profile) return null
  const row = (config as { nativePhysics: Record<string, unknown> }).nativePhysics
  return {
    schemaVersion: row.schemaVersion as string,
    blueprintId: profile.blueprintId,
    massKg: profile.params.massKg,
    source: profile.source,
  }
}
export interface MassReceipt {
  resourceId: string; resourceVersion: number; resourceSha256: string; blueprintId: string
  beforeMassKg: number; targetMassKg: number; readbackMassKg: number; driftDetected: boolean
  state: 'applied' | 'restored' | 'rolled-back'
  preparationFrames: { frame: number; simulationTime: number; readbackMassKg: number }[]
}
export interface MassReceipts { initialize: MassReceipt; stop?: MassReceipt }
