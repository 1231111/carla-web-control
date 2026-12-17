/** 车辆动力学档案（nativePhysics）契约 —— 前端单一事实源。
 * v1 `aw-hil.native-mass/1`：仅试验质量，旧档案继续可读。
 * v2 `aw-hil.native-dynamics/2`：稀疏 params，只存改过的参数；
 * Run 初始化时由后端写入引擎并回读核对，停止时恢复原值。
 * 正式任务必须绑定动力学档案（冻结 id+version）；档案声明
 * targetCarlaVersion（'1.0' | '0.9.16'，旧档案缺失时为未声明），
 * 参数是否可用于目标版本只看 DYNAMICS_CAPABILITY_MATRIX，不得在
 * 各入口另写一份版本判断。needsVerification 表示字段名/语义来自
 * 公开 API 形态推断、尚需真机核验，界面必须如实标注。 */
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
export type TargetCarlaVersion = '1.0' | '0.9.16'
export const TARGET_CARLA_VERSIONS: readonly TargetCarlaVersion[] = ['1.0', '0.9.16']
export const isTargetCarlaVersion = (value: unknown): value is TargetCarlaVersion =>
  value === '1.0' || value === '0.9.16'
export interface NativeDynamicsProfile {
  schemaVersion: 'aw-hil.native-dynamics/2'
  blueprintId: string
  source: string
  /** 旧档案可能缺失（未声明）；新保存必须写入。 */
  targetCarlaVersion?: TargetCarlaVersion
  params: NativeDynamicsParams
}

/** 冻结绑定：任务/Run 只认这一对 id+version，档案后续升版不影响已绑定任务。 */
export interface DynamicsBinding { type: 'vehicle'; id: string; version: number }
export const dynamicsBindingOf = (id: string, version: number): DynamicsBinding =>
  ({ type: 'vehicle', id, version })
export function readDynamicsBinding(value: unknown): DynamicsBinding | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const row = value as Record<string, unknown>
  if (row.type !== 'vehicle' || typeof row.id !== 'string' || !row.id.trim()
    || !Number.isSafeInteger(row.version) || (row.version as number) < 1) return null
  return dynamicsBindingOf(row.id, row.version as number)
}
/** 从 executionConfig.resourceVersions 里取唯一的车辆动力学绑定；多份/非法返回 null。 */
export function dynamicsBindingFromResourceVersions(value: unknown): DynamicsBinding | null {
  if (!Array.isArray(value)) return null
  const vehicles = value.filter(row => row && typeof row === 'object'
    && (row as Record<string, unknown>).type === 'vehicle')
  return vehicles.length === 1 ? readDynamicsBinding(vehicles[0]) : null
}

/** 后端统一绑定契约 aw-hil.dynamics-binding/1（executionConfig.dynamicsBinding）。
 * single=单车 ego；per-vehicle=V1..V4 逐车；uniform=统一档案，冻结时展开。
 * 前端内部仍用 DynamicsBinding {type,id,version} 表示一份档案，写入正式
 * 任务/Run 时必须转成此形态；读取时兼容任务约定里的 dynamicsBindings
 * 数组与旧 resourceVersions。 */
export const DYNAMICS_BINDING_SCHEMA = 'aw-hil.dynamics-binding/1' as const
export interface CanonicalDynamicsVehicle {
  vehicleKey: string; resourceId: string; resourceVersion: number; resourceType: 'vehicle'
}
export interface CanonicalDynamicsBinding {
  schemaVersion: typeof DYNAMICS_BINDING_SCHEMA
  mode: 'single' | 'per-vehicle' | 'uniform'
  vehicles: CanonicalDynamicsVehicle[]
}
const canonicalVehicle = (vehicleKey: string, binding: DynamicsBinding): CanonicalDynamicsVehicle => ({
  vehicleKey, resourceId: binding.id, resourceVersion: binding.version, resourceType: 'vehicle',
})
export const singleDynamicsBinding = (binding: DynamicsBinding): CanonicalDynamicsBinding => ({
  schemaVersion: DYNAMICS_BINDING_SCHEMA, mode: 'single', vehicles: [canonicalVehicle('ego', binding)],
})
export const uniformDynamicsBinding = (binding: DynamicsBinding): CanonicalDynamicsBinding => ({
  schemaVersion: DYNAMICS_BINDING_SCHEMA, mode: 'uniform', vehicles: [canonicalVehicle('V1', binding)],
})
export const perVehicleDynamicsBinding = (
  rows: { vutId: string; resourceVersion: DynamicsBinding }[],
): CanonicalDynamicsBinding => ({
  schemaVersion: DYNAMICS_BINDING_SCHEMA, mode: 'per-vehicle',
  vehicles: rows.map(row => canonicalVehicle(row.vutId, row.resourceVersion)),
})
/** 解析后端统一绑定并规范化：uniform 展开为 V1..V4 per-vehicle。非法返回 null。 */
export function readCanonicalDynamicsBinding(value: unknown): CanonicalDynamicsBinding | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const row = value as Record<string, unknown>
  if (row.schemaVersion !== DYNAMICS_BINDING_SCHEMA
    || !['single', 'per-vehicle', 'uniform'].includes(row.mode as string)
    || !Array.isArray(row.vehicles) || !row.vehicles.length) return null
  const vehicles: CanonicalDynamicsVehicle[] = []
  for (const item of row.vehicles) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null
    const v = item as Record<string, unknown>
    if (typeof v.vehicleKey !== 'string' || !v.vehicleKey
      || typeof v.resourceId !== 'string' || !v.resourceId.trim()
      || !Number.isSafeInteger(v.resourceVersion) || (v.resourceVersion as number) < 1
      || v.resourceType !== 'vehicle') return null
    vehicles.push({
      vehicleKey: v.vehicleKey, resourceId: v.resourceId,
      resourceVersion: v.resourceVersion as number, resourceType: 'vehicle',
    })
  }
  if (row.mode === 'uniform') {
    if (vehicles.length !== 1) return null
    return {
      schemaVersion: DYNAMICS_BINDING_SCHEMA, mode: 'per-vehicle',
      vehicles: ['V1', 'V2', 'V3', 'V4'].map(vehicleKey => ({ ...vehicles[0], vehicleKey })),
    }
  }
  if (row.mode === 'single' && (vehicles.length !== 1 || vehicles[0].vehicleKey !== 'ego')) return null
  if (row.mode === 'per-vehicle'
    && vehicles.map(v => v.vehicleKey).join(',') !== 'V1,V2,V3,V4') return null
  return { schemaVersion: DYNAMICS_BINDING_SCHEMA, mode: row.mode as 'single' | 'per-vehicle', vehicles }
}
/** 从任意绑定形态取某辆车的冻结档案：统一绑定 / dynamicsBindings 数组 /
 * 单份 {type,id,version} / resourceVersions。 */
export function dynamicsBindingForVehicle(
  config: Record<string, unknown> | null | undefined, vehicleKey = 'ego',
): DynamicsBinding | null {
  if (!config) return null
  const canonical = readCanonicalDynamicsBinding(config.dynamicsBinding)
  if (canonical) {
    const row = canonical.vehicles.find(v => v.vehicleKey === vehicleKey)
    return row ? dynamicsBindingOf(row.resourceId, row.resourceVersion) : null
  }
  const legacy = readDynamicsBinding(config.dynamicsBinding)
  if (legacy && vehicleKey === 'ego') return legacy
  if (Array.isArray(config.dynamicsBindings)) {
    for (const item of config.dynamicsBindings) {
      if (item && typeof item === 'object'
        && (item as Record<string, unknown>).vutId === vehicleKey) {
        return readDynamicsBinding((item as Record<string, unknown>).resourceVersion)
      }
    }
    return null
  }
  return vehicleKey === 'ego' ? dynamicsBindingFromResourceVersions(config.resourceVersions) : null
}
export const fleetDynamicsBindings = (config: Record<string, unknown> | null | undefined) =>
  ['V1', 'V2', 'V3', 'V4'].map(vutId => ({
    vutId: vutId as 'V1' | 'V2' | 'V3' | 'V4',
    resourceVersion: dynamicsBindingForVehicle(config, vutId),
  }))

export interface DynamicsParamSupport {
  supported: boolean
  status?: 'supported' | 'unsupported' | 'needs-verification'
  /** 字段存在性/语义尚需真机核验（界面标注，不冒充已验证）。 */
  needsVerification?: boolean
  note: string
}
export interface DynamicsParamCapability {
  label: string
  unit: string
  versions: Record<TargetCarlaVersion, DynamicsParamSupport>
}
export type DynamicsParamStatus = 'supported' | 'unsupported' | 'needs-verification'
const cap = (label: string, unit: string, status0916: DynamicsParamStatus,
  note0916: string, wheel = false): DynamicsParamCapability => ({
  label, unit,
  versions: {
    '1.0': { supported: true, status: 'supported',
      note: wheel ? 'native_dynamics 车轮字段表与离线夹具；网关写入前逐字段预检'
        : 'native_dynamics 事务字段表与离线夹具；网关写入前逐字段预检' },
    '0.9.16': {
      supported: status0916 === 'supported', status: status0916,
      needsVerification: status0916 === 'needs-verification', note: note0916,
    },
  },
})
const NV = '代码内无 0.9.16 字段存在性证据，需真机核验'
const ALIAS = 'backend physics_fields 旧版字段别名表（两版同义字段）'
/** 能力矩阵（前端单一事实源，与后端 dynamics_contract.CAPABILITY_MATRIX 一致）：
 * 1.0 全部 supported；0.9.16 仅质量/自动换挡/换挡时间/轮胎摩擦倍率/
 * 车轮半径/驻车制动力矩 supported，逐轮 ABS unsupported，其余
 * needs-verification（保存前拦截，待真机核验后由后端矩阵升级）。 */
export const DYNAMICS_CAPABILITY_MATRIX: Record<string, DynamicsParamCapability> = {
  massKg: cap('整车质量', 'kg', 'supported', 'native-mass/1 旧档案与网关质量事务在两版共用'),
  centerOfMassM: cap('重心位置', 'm', 'needs-verification', NV),
  dragCoefficient: cap('风阻系数', '', 'needs-verification', NV),
  maxRpm: cap('发动机最高转速', 'r/min', 'needs-verification', NV),
  maxTorqueNm: cap('最大扭矩', 'N·m', 'needs-verification', NV),
  torqueCurve: cap('扭矩曲线', 'r/min → N·m', 'needs-verification', NV),
  finalRatio: cap('主减速比', '', 'needs-verification', NV),
  forwardGearRatios: cap('前进挡齿比', '', 'needs-verification', NV),
  reverseGearRatios: cap('倒挡齿比', '', 'needs-verification', NV),
  useAutomaticGears: cap('自动换挡', '', 'supported', ALIAS),
  gearChangeTimeS: cap('换挡时间', 's', 'supported', ALIAS),
  revUpMoi: cap('发动机转动惯量', 'kg·m²', 'needs-verification', NV),
  steeringCurve: cap('转向曲线', 'km/h → 倍率', 'needs-verification', NV),
  'wheels.frictionMultiplier': cap('轮胎摩擦倍率', '', 'supported', ALIAS, true),
  'wheels.radiusM': cap('车轮半径', 'm', 'supported', ALIAS, true),
  'wheels.maxSteerAngleDeg': cap('最大转向角', '°', 'needs-verification', NV, true),
  'wheels.maxBrakeTorqueNm': cap('最大制动力矩', 'N·m', 'needs-verification', NV, true),
  'wheels.maxHandbrakeTorqueNm': cap('最大驻车制动力矩', 'N·m', 'supported', ALIAS, true),
  'wheels.steeringEnabled': cap('受转向影响', '', 'needs-verification', NV, true),
  'wheels.brakeEnabled': cap('受行车制动影响', '', 'needs-verification', NV, true),
  'wheels.handbrakeEnabled': cap('受驻车制动影响', '', 'needs-verification', NV, true),
  'wheels.engineEnabled': cap('受驱动影响', '', 'needs-verification', NV, true),
  'wheels.absEnabled': cap('防抱死制动（ABS）', '', 'unsupported',
    'backend physics_fields 注明逐轮 ABS 在旧版无对应字段、无回退', true),
  'wheels.tractionControlEnabled': cap('牵引力控制', '', 'needs-verification', NV, true),
}
/** GET /api/v1/dynamics/capability-matrix 的后端形状（单一事实源的输出）。 */
export interface DynamicsCapabilityMatrix {
  schemaVersion: 'aw-hil.dynamics-capability-matrix/1'
  targetCarlaVersions: TargetCarlaVersion[]
  parameters: {
    key: string; labelZh: string; unit: string
    versions: Record<TargetCarlaVersion, { status: DynamicsParamStatus; evidence: string }>
  }[]
  productionAccepted: false
  note: string
}
export function dynamicsParamCapability(key: string): DynamicsParamCapability | null {
  return DYNAMICS_CAPABILITY_MATRIX[key]
    ?? DYNAMICS_CAPABILITY_MATRIX[key.replace(/^wheels\.(FL|FR|RL|RR)\./, 'wheels.')]
    ?? null
}
export function dynamicsParamSupport(key: string, version: TargetCarlaVersion): DynamicsParamSupport {
  const capability = dynamicsParamCapability(key)
  if (!capability) return { supported: false, note: `未知动力学参数 ${key}，禁止保存` }
  return capability.versions[version]
}
/** params 中不被目标版本支持的参数（中文名+原因），保存前拦截用。 */
export function unsupportedDynamicsParams(
  params: NativeDynamicsParams, version: TargetCarlaVersion,
): { key: string; label: string; note: string }[] {
  const found: { key: string; label: string; note: string }[] = []
  const check = (key: string) => {
    const support = dynamicsParamSupport(key, version)
    if (!support.supported && !found.some(row => row.key === key)) {
      found.push({ key, label: dynamicsParamCapability(key)?.label ?? key, note: support.note })
    }
  }
  for (const key of Object.keys(params)) {
    if (key === 'wheels') {
      for (const wheel of params.wheels ?? []) {
        for (const field of Object.keys(wheel)) {
          if (field !== 'position') check(`wheels.${field}`)
        }
      }
    } else check(key)
  }
  return found
}
export const dynamicsParamLabel = (key: string) => {
  const wheel = /^wheels\.(FL|FR|RL|RR)\.(.+)$/.exec(key)
  const capability = dynamicsParamCapability(key)
  if (!capability) return key
  const positions: Record<string, string> = { FL: '左前轮', FR: '右前轮', RL: '左后轮', RR: '右后轮' }
  return wheel ? `${positions[wheel[1]]}${capability.label}` : capability.label
}
export const dynamicsParamUnit = (key: string) => dynamicsParamCapability(key)?.unit ?? ''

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

export function nativeMassSettings(model: string, kg: unknown, source: unknown,
  targetCarlaVersion: TargetCarlaVersion = '1.0') {
  const massKg = typeof kg === 'string' ? Number(kg) : kg
  const blueprintId = nativeBlueprint(model)
  if (!blueprintId || !inRange(massKg, DYNAMICS_PARAM_RANGES.massKg) || !validSource(source)
    || !isTargetCarlaVersion(targetCarlaVersion)) return null
  return {
    model,
    nativePhysics: {
      schemaVersion: 'aw-hil.native-mass/1', blueprintId, massKg, source, targetCarlaVersion,
    },
  }
}

/** 生成 v2 动力学档案 config；params 稀疏，只含调用方传入的改动项。
 * 含目标版本不支持的参数时返回 null（保存前拦截，原因见
 * unsupportedDynamicsParams）。 */
export function nativeDynamicsSettings(model: string, params: unknown, source: unknown,
  targetCarlaVersion: TargetCarlaVersion = '1.0') {
  const blueprintId = nativeBlueprint(model)
  const validated = validateDynamicsParams(params)
  if (!blueprintId || !validated || !validSource(source)
    || !isTargetCarlaVersion(targetCarlaVersion)
    || unsupportedDynamicsParams(validated, targetCarlaVersion).length) return null
  return {
    model,
    nativePhysics: {
      schemaVersion: 'aw-hil.native-dynamics/2' as const, blueprintId, source,
      targetCarlaVersion, params: validated,
    } satisfies NativeDynamicsProfile,
  }
}

/** 读动力学档案：v2 原样返回 params；旧 v1 质量档案转 params { massKg }。
 * targetCarlaVersion 可缺失（旧档案未声明）；出现时必须是合法版本，
 * 且 params 不得含该版本不支持的参数。非法返回 null。 */
export function readDynamics(config: unknown): NativeDynamicsProfile | null {
  if (!isRecord(config) || typeof config.model !== 'string'
    || Object.keys(config).length !== 2 || !('nativePhysics' in config)) return null
  const row = config.nativePhysics
  if (!isRecord(row) || row.blueprintId !== nativeBlueprint(config.model) || !validSource(row.source)) return null
  const declared = 'targetCarlaVersion' in row ? row.targetCarlaVersion : undefined
  if (declared !== undefined && !isTargetCarlaVersion(declared)) return null
  const target = declared as TargetCarlaVersion | undefined
  if (row.schemaVersion === 'aw-hil.native-mass/1') {
    if (Object.keys(row).length !== (target ? 5 : 4)
      || !inRange(row.massKg, DYNAMICS_PARAM_RANGES.massKg)) return null
    return {
      schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: nativeBlueprint(config.model) as string,
      source: row.source, ...(target ? { targetCarlaVersion: target } : {}),
      params: { massKg: row.massKg },
    }
  }
  if (row.schemaVersion !== 'aw-hil.native-dynamics/2'
    || Object.keys(row).length !== (target ? 5 : 4)) return null
  const validated = validateDynamicsParams(row.params)
  if (!validated || (target && unsupportedDynamicsParams(validated, target).length)) return null
  return {
    schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: nativeBlueprint(config.model) as string,
    source: row.source, ...(target ? { targetCarlaVersion: target } : {}), params: validated,
  }
}

/** 资源的一个可绑定版本（当前版或历史版），历史版用于冻结复现。 */
export interface DynamicsProfileVersion {
  version: number
  config: Record<string, unknown>
  profile: NativeDynamicsProfile
  current: boolean
}
/** 从 ManagedResource 形态（当前 config+version 与 history[{version,config}]）
 * 提取全部可绑定的动力学档案版本，新版在前；非法/非动力学版本跳过。 */
export function dynamicsProfileVersions(resource: {
  version: number; config: Record<string, unknown>; history?: unknown
}): DynamicsProfileVersion[] {
  const rows: DynamicsProfileVersion[] = []
  const current = readDynamics(resource.config)
  if (current) rows.push({ version: resource.version, config: resource.config, profile: current, current: true })
  if (Array.isArray(resource.history)) {
    for (const item of resource.history) {
      if (!isRecord(item) || !Number.isSafeInteger(item.version) || (item.version as number) < 1
        || (item.version as number) >= resource.version || !isRecord(item.config)) continue
      const profile = readDynamics(item.config)
      if (profile && !rows.some(row => row.version === item.version)) {
        rows.push({ version: item.version as number, config: item.config, profile, current: false })
      }
    }
  }
  return rows.sort((a, b) => b.version - a.version)
}
export const dynamicsProfileSummary = (profile: NativeDynamicsProfile) => {
  const count = Object.keys(profile.params).length
  const mass = profile.params.massKg != null ? `质量 ${profile.params.massKg} kg · ` : ''
  return `${mass}${count} 项参数 · CARLA ${profile.targetCarlaVersion ?? '未声明（旧档案）'}`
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

/** 全参数证据行（后端 dynamicsEvidence 契约）：原始/目标/回读/恢复。 */
export interface DynamicsEvidenceRow {
  key: string
  label: string
  unit: string
  original: unknown
  target: unknown
  readback: unknown
  restored: unknown
  applied?: boolean
  readbackMatched?: boolean | null
  restoredMatched?: boolean | null
}
export interface DynamicsEvidenceRound {
  id: string
  label: string
  rows: DynamicsEvidenceRow[]
  /** 旧质量回执的逐帧回读（兼容渲染），新证据无此项。 */
  frames?: { frame: number; simulationTime?: number; readbackMassKg: number }[]
  driftDetected?: boolean
}
/** 后端 dynamicsReport（aw-hil.dynamics-report/1）完整形状；参数行用
 * baseline 表示原始值、labelZh 中文名。dynamicsEvidence 参数行形态
 * （original/label）仍由 parseDynamicsEvidence 兼容读取。 */
export interface DynamicsReportParameter {
  key: string; labelZh: string; unit: string
  baseline: unknown; target: unknown; readback: unknown; restored: unknown
  applied: boolean; readbackMatched: boolean | null; restoredMatched: boolean | null
}
export interface DynamicsReportVehicle {
  vehicleKey: string; resourceId: string; resourceVersion: number
  resourceSha256: string; blueprintId: string; schemaVersion: string; source: string
  targetCarlaVersion: TargetCarlaVersion | null
  legacyMassOnlyReceipt: boolean
  parameters: DynamicsReportParameter[]
  initialize: Record<string, unknown> | null
  stop: Record<string, unknown> | null
}
export type DynamicsReportStatus =
  | 'applied-and-restored' | 'legacy-mass-only' | 'bound-not-applied'
  | 'incomplete' | 'legacy-unbound'
export interface DynamicsReport {
  schemaVersion: 'aw-hil.dynamics-report/1'
  status: DynamicsReportStatus
  binding: CanonicalDynamicsBinding | null
  vehicles: DynamicsReportVehicle[]
  productionAccepted: false
  note: string
}
export const DYNAMICS_REPORT_STATUS_LABELS: Record<DynamicsReportStatus, string> = {
  'applied-and-restored': '已应用并恢复',
  'legacy-mass-only': '旧质量回执',
  'bound-not-applied': '已绑定，未应用',
  incomplete: '证据不完整',
  'legacy-unbound': '历史未绑定',
}
/** 报告状态摘要（无参数行时也要如实展示，如 legacy-unbound）。 */
export function dynamicsReportSummary(evidence: unknown):
  { status: string; label: string; note: string } | null {
  if (!isRecord(evidence) || evidence.schemaVersion !== 'aw-hil.dynamics-report/1') return null
  const status = typeof evidence.status === 'string' ? evidence.status : ''
  return {
    status,
    label: DYNAMICS_REPORT_STATUS_LABELS[status as DynamicsReportStatus] ?? status,
    note: typeof evidence.note === 'string' ? evidence.note : '',
  }
}
export type DynamicsEvidenceInput = DynamicsEvidenceRow[] | DynamicsReport | {
  rows?: DynamicsEvidenceRow[]
  rounds?: { round?: number | string; label?: string; vutId?: string; rows?: DynamicsEvidenceRow[] }[]
} | { round?: number | string; label?: string; vutId?: string; rows?: DynamicsEvidenceRow[] }[]

function evidenceRow(value: unknown): DynamicsEvidenceRow | null {
  if (!isRecord(value) || typeof value.key !== 'string' || !value.key.trim()) return null
  const key = value.key.trim()
  return {
    key,
    label: typeof value.label === 'string' && value.label.trim() ? value.label
      : typeof value.labelZh === 'string' && value.labelZh.trim() ? value.labelZh
      : dynamicsParamLabel(key),
    unit: typeof value.unit === 'string' && value.unit.trim() ? value.unit : dynamicsParamUnit(key),
    original: 'original' in value ? value.original : 'baseline' in value ? value.baseline : null,
    target: 'target' in value ? value.target : null,
    readback: 'readback' in value ? value.readback : null,
    restored: 'restored' in value ? value.restored : null,
    ...(typeof value.applied === 'boolean' ? { applied: value.applied } : {}),
    ...('readbackMatched' in value
      ? { readbackMatched: value.readbackMatched as boolean | null } : {}),
    ...('restoredMatched' in value
      ? { restoredMatched: value.restoredMatched as boolean | null } : {}),
  }
}
function evidenceRows(value: unknown): DynamicsEvidenceRow[] {
  return Array.isArray(value)
    ? value.map(evidenceRow).filter((row): row is DynamicsEvidenceRow => !!row)
    : []
}
/** 归一化 dynamicsEvidence 为逐轮结构。接受契约形态（参数行数组），
 * 也兼容 {rows} / {rounds:[{rows}]} / [{vutId|round,rows}] 分轮形态；
 * 无新证据时用旧质量回执合成质量行（兼容渲染，不冒充全参数）。 */
export function parseDynamicsEvidence(
  evidence: unknown, legacy?: MassReceipts | null,
): DynamicsEvidenceRound[] {
  const rounds: DynamicsEvidenceRound[] = []
  const pushRound = (label: string, rows: DynamicsEvidenceRow[], id: string) => {
    if (rows.length) rounds.push({ id, label, rows })
  }
  if (Array.isArray(evidence)) {
    const direct = evidenceRows(evidence)
    if (direct.length) pushRound('动力学参数', direct, 'all')
    else evidence.forEach((item, index) => {
      if (!isRecord(item)) return
      const name = typeof item.vutId === 'string' ? item.vutId
        : typeof item.label === 'string' && item.label.trim() ? item.label
        : `第 ${item.round ?? index + 1} 轮`
      pushRound(name, evidenceRows(item.rows ?? item.parameters), `round-${index}`)
    })
  } else if (isRecord(evidence)) {
    if (Array.isArray(evidence.vehicles)) {
      evidence.vehicles.forEach((vehicle, index) => {
        if (!isRecord(vehicle)) return
        const name = typeof vehicle.vehicleKey === 'string' && vehicle.vehicleKey !== 'ego'
          ? vehicle.vehicleKey : '动力学参数'
        pushRound(name, evidenceRows(vehicle.parameters), `vehicle-${index}`)
      })
    }
    pushRound('动力学参数', evidenceRows(evidence.rows), 'all')
    if (Array.isArray(evidence.rounds)) {
      evidence.rounds.forEach((item, index) => {
        if (!isRecord(item)) return
        const name = typeof item.vutId === 'string' ? item.vutId
          : typeof item.label === 'string' && item.label.trim() ? item.label
          : `第 ${item.round ?? index + 1} 轮`
        pushRound(name, evidenceRows(item.rows), `round-${index}`)
      })
    }
  }
  if (rounds.length) return rounds
  const init = legacy?.initialize
  if (!init || !Array.isArray(init.preparationFrames)) return []
  const stop = legacy?.stop
  const massRow: DynamicsEvidenceRow = {
    key: 'massKg', label: '整车质量', unit: 'kg',
    original: init.beforeMassKg, target: init.targetMassKg,
    readback: init.readbackMassKg, restored: stop ? stop.readbackMassKg : null,
  }
  const legacyRounds: DynamicsEvidenceRound[] = [{
    id: 'initialize', label: '初始化（旧质量回执）', rows: [massRow],
    frames: init.preparationFrames, driftDetected: init.driftDetected,
  }]
  if (stop) {
    legacyRounds.push({
      id: 'stop',
      label: stop.state === 'rolled-back' ? '失败回滚（旧质量回执）' : '停止恢复（旧质量回执）',
      rows: [{ ...massRow, readback: stop.readbackMassKg }],
      frames: stop.preparationFrames, driftDetected: stop.driftDetected,
    })
  }
  return legacyRounds
}
export function formatDynamicsEvidenceValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '—'
    return String(Number(value.toFixed(6)))
  }
  if (typeof value === 'string') return value
  if (Array.isArray(value)) {
    if (!value.length) return '—'
    if (value.every(item => Array.isArray(item))) {
      return value.map(point => `(${(point as unknown[]).map(formatDynamicsEvidenceValue).join(', ')})`).join(' ')
    }
    return value.map(formatDynamicsEvidenceValue).join('、')
  }
  if (isRecord(value)) {
    const parts = Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined)
      .map(([key, item]) => `${key}=${formatDynamicsEvidenceValue(item)}`)
    return parts.length ? parts.join(' · ') : '—'
  }
  return String(value)
}
