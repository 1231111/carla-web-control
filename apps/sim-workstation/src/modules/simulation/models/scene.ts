/**
 * src/modules/simulation/models/scene.ts — P05 Scene 模型（前端）。
 *
 * SceneSnapshot + Scenario / ScenarioVersion 的 TypeScript 模型，与后端
 * `services/platform-api/app/scene_models.py` 字段一一对应（同名字段、
 * 同名校验规则、同格式字段路径）。后端改字段时这里必须同步改。
 *
 * 另提供：本地校验 validateSnapshot（与后端同一规则集，字段路径一致）、
 * 序列化 serialize/deserialize、快照捕获 captureSnapshot（从当前仿真/
 * 编辑状态生成不可变快照，供 P12 保存与 P13 Run 绑定用）、深冻结
 * freezeSnapshot。
 *
 * 校验结果必须是真实校验，不得写死通过；Demo 数据必须标 Demo。
 */
import type { RunState } from '../../../api'
import type { SceneEditState } from './types'
import type { DraftPose } from './commands'
import { SCENE_BOUND_M } from './commands'

export const SCHEMA_VERSION = '1.0'
export const KNOWN_MAP_IDS = ['Town01', 'Town03', 'Town05'] as const
export const WEATHERS = ['clear', 'cloudy', 'rain', 'snow', 'fog', 'dust', 'night', 'dawn', 'dusk'] as const
export const TIMES_OF_DAY = ['day', 'night', 'dawn', 'dusk', 'morning', 'afternoon', 'evening'] as const
/** P10 环境枚举（我方提议，见 A73；规格书只给概念名，未给枚举值）。 */
export const ROAD_STATES = ['dry', 'wet', 'standing-water', 'snow-covered', 'icy'] as const
export const LIGHTINGS = ['day', 'dusk', 'night'] as const
export const WEATHER_LABELS: Readonly<Record<string, string>> = {
  clear: '晴', cloudy: '多云', rain: '雨', snow: '雪', fog: '雾', dust: '沙尘',
  night: '夜间', dawn: '黎明', dusk: '黄昏',
}
export const TIME_OF_DAY_LABELS: Readonly<Record<string, string>> = {
  day: '日间', night: '夜间', dawn: '黎明', dusk: '黄昏',
  morning: '上午', afternoon: '下午', evening: '傍晚',
}
export const ROAD_STATE_LABELS: Readonly<Record<string, string>> = {
  dry: '干燥', wet: '潮湿', 'standing-water': '积水', 'snow-covered': '积雪', icy: '结冰',
}
export const LIGHTING_LABELS: Readonly<Record<string, string>> = {
  day: '日间', dusk: '黄昏', night: '夜间',
}
/** 校验规则中我方提议的数值（A48）：规格书只给摩擦 0.1–0.9，其余无数字。 */
export const MAX_SPEED_MPS = 60
export const MAX_SENSOR_FREQUENCY_HZ = 200
export const MAX_SENSOR_RANGE_M = 500

export const PARTICIPANT_KINDS = ['vehicle', 'pedestrian', 'cyclist'] as const
export const PARTICIPANT_BEHAVIORS = ['cruise', 'follow', 'stop', 'parked', 'crossing', 'idle', 'yield'] as const
export const SENSOR_TYPES = ['camera', 'lidar', 'radar', 'gnss', 'imu', 'ultrasonic'] as const

export interface ValidationIssue {
  field: string
  message: string
}

export interface Pose3D {
  x: number
  y: number
  z?: number
  /** 偏航角（度），平台约定：从 +X 逆时针为正（A47）。 */
  yaw?: number
}

export interface RotationDeg {
  roll?: number
  pitch?: number
  yaw?: number
}

export interface Vec3 {
  x: number
  y: number
  z?: number
}

export interface DynamicsParams {
  massKg?: number
  wheelbaseM?: number
  corneringStiffnessNPerRad?: number | null
  maxDecelMps2?: number | null
  /** P08：前轴距（m，质心到前轴）。与 lrM 之和须等于 wheelbaseM（±0.05 m，见 A62）。 */
  lfM?: number | null
  /** P08：后轴距（m，质心到后轴）。 */
  lrM?: number | null
  /** P08：前轮胎侧偏刚度（N/rad）；存在时优先于 corneringStiffnessNPerRad。 */
  corneringStiffnessFrontNPerRad?: number | null
  /** P08：后轮胎侧偏刚度（N/rad）。 */
  corneringStiffnessRearNPerRad?: number | null
  /** P08：质心高度（m），纵向载荷转移用；横向载荷转移只上报、不改刚度（后端 dynamics.py 同）。 */
  cgHeightM?: number | null
  /** P08：最大驱动力（N）。 */
  maxEngineForceN?: number | null
  /** P08：最大制动力（N）。 */
  maxBrakeForceN?: number | null
  /** P08：最高车速（m/s）。 */
  topSpeedMps?: number | null
  /** P08：动力学模型引用：'kinematic'（默认）或 'bicycle'（3-DOF）。草稿字段，下次 Run 启动生效（A63）。 */
  dynamicsModel?: 'kinematic' | 'bicycle'
}

/** 动力学模型引用。 */
export type DynamicsModelRef = 'kinematic' | 'bicycle'

/** 后端 BicycleParams（dynamics.py）的默认值；表单无草稿值时显示它。 */
export const DYNAMICS_DEFAULTS: Required<{
  massKg: number
  wheelbaseM: number
  lfM: number
  lrM: number
  corneringStiffnessFrontNPerRad: number
  corneringStiffnessRearNPerRad: number
  cgHeightM: number
  maxEngineForceN: number
  maxBrakeForceN: number
  topSpeedMps: number
  dynamicsModel: DynamicsModelRef
}> = {
  massKg: 1500,
  wheelbaseM: 2.8,
  lfM: 1.2,
  lrM: 1.6,
  corneringStiffnessFrontNPerRad: 80000,
  corneringStiffnessRearNPerRad: 80000,
  cgHeightM: 0.55,
  maxEngineForceN: 8000,
  maxBrakeForceN: 12000,
  topSpeedMps: 30,
  dynamicsModel: 'kinematic',
}

/** 动力学字段的范围/单位/标签（我方提议，见 A61；与后端 scene_models.py 同值）。 */
export const DYNAMICS_RANGES: Readonly<Record<
  keyof Omit<DynamicsParams, 'dynamicsModel' | 'corneringStiffnessNPerRad' | 'maxDecelMps2'>,
  { min: number; max: number; exclusiveMin: boolean; unit: string; label: string }
>> = {
  massKg: { min: 0, max: 10000, exclusiveMin: true, unit: 'kg', label: '质量' },
  wheelbaseM: { min: 0.5, max: 10, exclusiveMin: true, unit: 'm', label: '轴距' },
  lfM: { min: 0, max: 10, exclusiveMin: true, unit: 'm', label: '前轴距' },
  lrM: { min: 0, max: 10, exclusiveMin: true, unit: 'm', label: '后轴距' },
  corneringStiffnessFrontNPerRad: { min: 0, max: 500000, exclusiveMin: true, unit: 'N/rad', label: '前轮胎侧偏刚度' },
  corneringStiffnessRearNPerRad: { min: 0, max: 500000, exclusiveMin: true, unit: 'N/rad', label: '后轮胎侧偏刚度' },
  cgHeightM: { min: 0.05, max: 1.5, exclusiveMin: false, unit: 'm', label: '质心高度' },
  maxEngineForceN: { min: 0, max: 100000, exclusiveMin: true, unit: 'N', label: '最大驱动力' },
  maxBrakeForceN: { min: 0, max: 100000, exclusiveMin: true, unit: 'N', label: '最大制动力' },
  topSpeedMps: { min: 0, max: 60, exclusiveMin: true, unit: 'm/s', label: '最高车速' },
}

/** 前/后轴距之和与轴距的允许误差（m，见 A62；与后端同值）。 */
export const AXLE_SUM_TOLERANCE_M = 0.05

/**
 * 校验动力学参数（字段级问题，字段路径如 "dynamics.massKg"）。
 * 前/后轴距交叉规则：两者都给时，lfM + lrM 须等于 wheelbaseM（±0.05 m），
 * 否则在 dynamics.lrM 上报错。与后端 scene_models.py 同规则。
 */
export function validateDynamicsParams(
  input: unknown,
  fieldPrefix = 'dynamics',
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (input === undefined || input === null) return issues
  if (!isRecord(input)) {
    issues.push({ field: fieldPrefix, message: 'dynamics must be an object' })
    return issues
  }
  const d = input as Record<string, unknown>
  const checkRange = (
    key: keyof typeof DYNAMICS_RANGES,
  ) => {
    const { min, max, exclusiveMin } = DYNAMICS_RANGES[key]
    const v = d[key]
    if (v === undefined || v === null) return
    const message = `must be ${exclusiveMin ? '>' : '>='} ${min} and <= ${max}`
    if (!isFiniteNumber(v)) {
      issues.push({ field: `${fieldPrefix}.${key}`, message })
      return
    }
    const lo = exclusiveMin ? v <= min : v < min
    if (lo || v > max) {
      issues.push({ field: `${fieldPrefix}.${key}`, message })
    }
  }
  checkRange('massKg')
  checkRange('wheelbaseM')
  checkRange('lfM')
  checkRange('lrM')
  checkRange('corneringStiffnessFrontNPerRad')
  checkRange('corneringStiffnessRearNPerRad')
  checkRange('cgHeightM')
  checkRange('maxEngineForceN')
  checkRange('maxBrakeForceN')
  checkRange('topSpeedMps')
  if (d.corneringStiffnessNPerRad !== undefined && d.corneringStiffnessNPerRad !== null) {
    if (!isFiniteNumber(d.corneringStiffnessNPerRad) || (d.corneringStiffnessNPerRad as number) <= 0) {
      issues.push({ field: `${fieldPrefix}.corneringStiffnessNPerRad`, message: 'must be > 0' })
    }
  }
  if (d.maxDecelMps2 !== undefined && d.maxDecelMps2 !== null) {
    if (!isFiniteNumber(d.maxDecelMps2) || (d.maxDecelMps2 as number) <= 0) {
      issues.push({ field: `${fieldPrefix}.maxDecelMps2`, message: 'must be > 0' })
    }
  }
  if (d.dynamicsModel !== undefined && d.dynamicsModel !== 'kinematic' && d.dynamicsModel !== 'bicycle') {
    issues.push({ field: `${fieldPrefix}.dynamicsModel`, message: "must be 'kinematic' or 'bicycle'" })
  }
  // 交叉规则：前/后轴距之和 = 轴距（轴距本身非法时跳过，避免重复报错）。
  const lf = d.lfM
  const lr = d.lrM
  const wb = d.wheelbaseM
  if (
    isFiniteNumber(lf) &&
    isFiniteNumber(lr) &&
    isFiniteNumber(wb) &&
    (wb as number) > 0.5 &&
    (wb as number) <= 10 &&
    Math.abs((lf as number) + (lr as number) - (wb as number)) > AXLE_SUM_TOLERANCE_M
  ) {
    issues.push({
      field: `${fieldPrefix}.lrM`,
      message: `lfM + lrM (${((lf as number) + (lr as number)).toFixed(2)}) must equal wheelbaseM (${(wb as number).toFixed(2)})`,
    })
  }
  return issues
}

export interface VehicleEntity {
  id: string
  role: 'ego'
  model: string
  pose: Pose3D
  speedMps?: number
  dynamics?: DynamicsParams
  behavior?: string
  routeId?: string | null
  color?: string | null
  /** P12：显示名（重命名草稿，A50/A86；缺省 = 默认标签）。 */
  name?: string | null
}

export interface ParticipantEntity {
  id: string
  kind: 'vehicle' | 'pedestrian' | 'cyclist'
  model: string
  pose: Pose3D
  speedMps?: number
  behavior?: string
  routeId?: string | null
  trajectory?: Vec3[]
  trigger?: Record<string, unknown> | null
  /** P09：到达轨迹终点后是否循环；false（默认）= 停止。 */
  loop?: boolean
  /** P12：显示名（重命名草稿，A50/A86；缺省 = 默认标签）。 */
  name?: string | null
}

export interface SensorEntity {
  id: string
  type: 'camera' | 'lidar' | 'radar' | 'gnss' | 'imu' | 'ultrasonic'
  mountEntityId: string
  position?: Vec3
  rotation?: RotationDeg
  frequencyHz?: number
  /** 光学传感器才有视场角；gnss/imu 为 null。 */
  fovDeg?: number | null
  rangeM?: number | null
  noiseSigma?: number
  /** false = 引擎提供不了该传感器；场景仍记录它（不支持项明确标识）。 */
  supported?: boolean
  calibration?: Record<string, unknown>
  /** P12：显示名（重命名草稿，A50/A86；缺省 = 默认标签）。 */
  name?: string | null
}

/** P11：场景固定挂载点的伪实体 id（与后端 SENSOR_MOUNT_SCENE_ID 同值）。 */
export const SENSOR_MOUNT_SCENE_ID = 'scene'

export const SENSOR_TYPE_LABELS: Readonly<Record<SensorEntity['type'], string>> = {
  camera: 'Camera',
  lidar: 'LiDAR',
  radar: 'Radar',
  gnss: 'GNSS',
  imu: 'IMU',
  ultrasonic: 'Ultrasonic',
}

/** P11：视口挂载标记颜色（按类型；driverView 共用）。 */
export const SENSOR_TYPE_COLORS: Readonly<Record<SensorEntity['type'], number>> = {
  camera: 0x38bdf8,
  lidar: 0x22c55e,
  radar: 0xf59e0b,
  gnss: 0xa78bfa,
  imu: 0xfacc15,
  ultrasonic: 0xec4899,
}

/** P11：传感器草稿编辑（P07 命令栈的载荷；只含可改字段）。 */
export interface SensorDraftEdit {
  mountEntityId?: string
  position?: Partial<Vec3>
  rotation?: Partial<RotationDeg>
  frequencyHz?: number
  fovDeg?: number | null
  rangeM?: number | null
  noiseSigma?: number
  calibration?: Record<string, unknown>
}

/** P11：场景层参数字段（快照 SensorEntity 的字段；与后端同规则）。 */
export interface SensorParamSpec {
  key: 'frequencyHz' | 'fovDeg' | 'rangeM' | 'noiseSigma'
  label: string
  unit: string
  min: number
  max: number
  step: number
}

/** P11：按类型返回适用的场景层参数（gnss/imu 无视场角/量程）。 */
export function sensorSceneParams(type: SensorEntity['type']): SensorParamSpec[] {
  const common: SensorParamSpec[] = [
    { key: 'frequencyHz', label: '帧率', unit: 'Hz', min: 0.1, max: MAX_SENSOR_FREQUENCY_HZ, step: 1 },
  ]
  if (type === 'gnss' || type === 'imu') {
    return [
      ...common,
      { key: 'noiseSigma', label: type === 'imu' ? '加速度噪声 σ' : '定位噪声 σ', unit: type === 'imu' ? 'm/s²' : 'm', min: 0, max: 10, step: 0.01 },
    ]
  }
  return [
    ...common,
    { key: 'fovDeg', label: '视场角', unit: '°', min: 1, max: 360, step: 1 },
    { key: 'rangeM', label: '量程', unit: 'm', min: 0.1, max: MAX_SENSOR_RANGE_M, step: 1 },
    { key: 'noiseSigma', label: '噪声 σ', unit: 'm', min: 0, max: 5, step: 0.01 },
  ]
}

/** P11：引擎运行层参数（后端 suite 配置字段；范围与后端 validate_sensor_config 同值）。 */
export interface SensorRuntimeParamSpec {
  key: string
  label: string
  unit: string
  min: number
  max: number
  step: number
  integer?: boolean
}
export const SENSOR_RUNTIME_PARAMS: Readonly<Record<SensorEntity['type'], readonly SensorRuntimeParamSpec[]>> = {
  camera: [
    { key: 'resolutionPx', label: '水平分辨率', unit: 'px', min: 64, max: 8192, step: 1, integer: true },
    { key: 'distortion', label: '畸变系数 k1', unit: '', min: -1, max: 1, step: 0.05 },
    { key: 'dropout', label: '丢帧率', unit: '', min: 0, max: 1, step: 0.05 },
    { key: 'angleSigmaDeg', label: '方位角噪声 σ', unit: '°', min: 0, max: 10, step: 0.1 },
    { key: 'rangeSigma', label: '距离噪声 σ', unit: 'm', min: 0, max: 5, step: 0.1 },
    { key: 'maxRange', label: '最大量程', unit: 'm', min: 1, max: 300, step: 1 },
  ],
  lidar: [
    { key: 'channels', label: '线数', unit: '线', min: 1, max: 128, step: 1, integer: true },
    { key: 'rangeSigma', label: '距离噪声 σ', unit: 'm', min: 0, max: 5, step: 0.01 },
    { key: 'dropout', label: '丢点率', unit: '', min: 0, max: 1, step: 0.05 },
    { key: 'maxRange', label: '最大量程', unit: 'm', min: 1, max: 300, step: 1 },
  ],
  radar: [
    { key: 'fovDeg', label: '视场角', unit: '°', min: 10, max: 360, step: 1 },
    { key: 'velocityResolution', label: '速度分辨率', unit: 'm/s', min: 0, max: 5, step: 0.05 },
    { key: 'rangeSigma', label: '距离噪声 σ', unit: 'm', min: 0, max: 5, step: 0.1 },
    { key: 'velocitySigma', label: '径向速度噪声 σ', unit: 'm/s', min: 0, max: 5, step: 0.05 },
    { key: 'azimuthSigmaDeg', label: '方位角噪声 σ', unit: '°', min: 0, max: 10, step: 0.1 },
    { key: 'dropout', label: '丢帧率', unit: '', min: 0, max: 1, step: 0.05 },
    { key: 'maxRange', label: '最大量程', unit: 'm', min: 1, max: 300, step: 1 },
  ],
  gnss: [
    { key: 'positionSigma', label: '定位噪声 σ', unit: 'm', min: 0, max: 10, step: 0.1 },
  ],
  imu: [
    { key: 'accelSigma', label: '加速度噪声 σ', unit: 'm/s²', min: 0, max: 5, step: 0.01 },
    { key: 'gyroSigmaDeg', label: '角速度噪声 σ', unit: '°/s', min: 0, max: 10, step: 0.05 },
    { key: 'accelBias', label: '加速度零偏', unit: 'm/s²', min: -1, max: 1, step: 0.05 },
    { key: 'gyroBiasDeg', label: '角速度零偏', unit: '°/s', min: -10, max: 10, step: 0.1 },
  ],
  ultrasonic: [
    { key: 'maxRange', label: '最大量程', unit: 'm', min: 0.2, max: 10, step: 0.1 },
    { key: 'rangeSigma', label: '距离噪声 σ', unit: 'm', min: 0, max: 5, step: 0.01 },
    { key: 'dropout', label: '丢帧率', unit: '', min: 0, max: 1, step: 0.05 },
  ],
}

/** P11：标定参数字段（与后端 CALIBRATION_KEYS/RANGES 同值）。 */
export interface SensorCalibrationSpec {
  key: string
  label: string
  unit: string
  min: number
  max: number
  step: number
  integer?: boolean
}
export const SENSOR_CALIBRATION_SPECS: Readonly<Record<SensorEntity['type'], readonly SensorCalibrationSpec[]>> = {
  camera: [
    { key: 'focalLengthPx', label: '焦距', unit: 'px', min: 100, max: 10000, step: 10 },
    { key: 'principalPointX', label: '主点 X', unit: 'px', min: 0, max: 10000, step: 1 },
    { key: 'principalPointY', label: '主点 Y', unit: 'px', min: 0, max: 10000, step: 1 },
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
  lidar: [
    { key: 'channels', label: '线数', unit: '线', min: 1, max: 128, step: 1, integer: true },
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
  radar: [
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
  gnss: [
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
  imu: [
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
  ultrasonic: [
    { key: 'timeOffsetMs', label: '时间戳偏移', unit: 'ms', min: -1000, max: 1000, step: 1 },
  ],
}

/** P11：传感器引擎能力映射（级别来自真实代码核查，不得虚构，见 A82）。 */
export type SensorCapabilityLevel = 'supported' | 'partial' | 'unsupported'
export interface SensorCapabilityRow {
  type: SensorEntity['type']
  demo: SensorCapabilityLevel
  carla: SensorCapabilityLevel
  note: string
}
export const SENSOR_CAPABILITY: readonly SensorCapabilityRow[] = [
  { type: 'camera', demo: 'supported', carla: 'supported', note: 'Demo：检测列表模型；CARLA：真实 RGB 图像（800×600）' },
  { type: 'lidar', demo: 'supported', carla: 'supported', note: 'Demo：2D 射线模型（32 线）；CARLA：真实 32 线点云' },
  { type: 'radar', demo: 'supported', carla: 'supported', note: 'Demo：距离/径向速度/方位角模型；CARLA：真实毫米波雷达' },
  { type: 'gnss', demo: 'supported', carla: 'supported', note: 'Demo：位姿 + 高斯噪声；CARLA：真实 GNSS 传感器' },
  { type: 'imu', demo: 'supported', carla: 'unsupported', note: 'Demo：加速度/角速度模型（噪声 + 零偏）；CARLA 未挂载 IMU（sensor.other.imu 未接入）' },
  { type: 'ultrasonic', demo: 'supported', carla: 'unsupported', note: 'Demo：最近障碍物距离模型；CARLA 无超声波蓝图' },
]

/** P11：标定参数校验（与后端 validate_snapshot 的标定段同规则）。 */
export function validateSensorCalibration(
  type: SensorEntity['type'],
  calibration: Record<string, unknown>,
  base: string,
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  const specs = SENSOR_CALIBRATION_SPECS[type] ?? []
  const byKey = new Map(specs.map((s) => [s.key, s]))
  for (const [key, val] of Object.entries(calibration)) {
    const spec = byKey.get(key)
    const field = `${base}.${key}`
    if (!spec) {
      issues.push({ field, message: `unknown calibration key '${key}' for ${type}` })
      continue
    }
    if (!isFiniteNumber(val)) {
      issues.push({ field, message: 'must be a finite number' })
      continue
    }
    if (spec.integer && !Number.isInteger(val)) {
      issues.push({ field, message: `must be an integer ${spec.min}..${spec.max}` })
      continue
    }
    if ((val as number) < spec.min || (val as number) > spec.max) {
      issues.push({ field, message: `must be ${spec.min}..${spec.max}` })
    }
  }
  return issues
}

/**
 * P11：传感器补丁校验（对“合并后”的完整实体做校验，与 P08 动力学同模式）。
 * knownEntityIds：实时运行中的可挂载实体 id（ego/NPC/参与者）；'scene' 始终合法。
 */
export function validateSensorPatch(
  sensor: SensorEntity,
  patch: SensorDraftEdit,
  knownEntityIds: ReadonlySet<string>,
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  const merged: SensorEntity = {
    ...sensor,
    ...patch,
    position: { ...(sensor.position ?? { x: 0, y: 0, z: 0 }), ...(patch.position ?? {}) },
    rotation: { ...(sensor.rotation ?? {}), ...(patch.rotation ?? {}) },
    calibration: { ...(sensor.calibration ?? {}), ...(patch.calibration ?? {}) },
  }
  if (patch.mountEntityId !== undefined) {
    if (merged.mountEntityId !== SENSOR_MOUNT_SCENE_ID && !knownEntityIds.has(merged.mountEntityId)) {
      issues.push({ field: 'mountEntityId', message: `unknown mount entity '${merged.mountEntityId}'` })
    }
  }
  const pos = merged.position ?? { x: 0, y: 0, z: 0 }
  // 挂载位置边界：与编辑边界一致（±100 m，A55）；z 允许 -10..100 m。
  for (const axis of ['x', 'y'] as const) {
    if (!isFiniteNumber(pos[axis]) || (pos[axis] as number) < -100 || (pos[axis] as number) > 100) {
      issues.push({ field: `position.${axis}`, message: 'must be between -100 and 100' })
    }
  }
  if (!isFiniteNumber(pos.z) || (pos.z as number) < -10 || (pos.z as number) > 100) {
    issues.push({ field: 'position.z', message: 'must be between -10 and 100' })
  }
  const rot = merged.rotation ?? {}
  for (const axis of ['roll', 'pitch', 'yaw'] as const) {
    const v = rot[axis]
    if (v !== undefined && (!isFiniteNumber(v) || (v as number) < -180 || (v as number) > 180)) {
      issues.push({ field: `rotation.${axis}`, message: 'must be between -180 and 180' })
    }
  }
  if (merged.frequencyHz !== undefined && (!isFiniteNumber(merged.frequencyHz) || (merged.frequencyHz as number) <= 0 || (merged.frequencyHz as number) > MAX_SENSOR_FREQUENCY_HZ)) {
    issues.push({ field: 'frequencyHz', message: `must be > 0 and <= ${MAX_SENSOR_FREQUENCY_HZ}` })
  }
  if (merged.type === 'gnss' || merged.type === 'imu') {
    if (merged.fovDeg !== undefined && merged.fovDeg !== null) {
      issues.push({ field: 'fovDeg', message: `${merged.type} has no field of view (must be null)` })
    }
  } else if (merged.fovDeg !== undefined && merged.fovDeg !== null && (!isFiniteNumber(merged.fovDeg) || (merged.fovDeg as number) <= 0 || (merged.fovDeg as number) > 360)) {
    issues.push({ field: 'fovDeg', message: 'must be > 0 and <= 360' })
  }
  if (merged.rangeM !== undefined && merged.rangeM !== null && (!isFiniteNumber(merged.rangeM) || (merged.rangeM as number) <= 0 || (merged.rangeM as number) > MAX_SENSOR_RANGE_M)) {
    issues.push({ field: 'rangeM', message: `must be > 0 and <= ${MAX_SENSOR_RANGE_M}` })
  }
  if (merged.noiseSigma !== undefined && (!isFiniteNumber(merged.noiseSigma) || (merged.noiseSigma as number) < 0)) {
    issues.push({ field: 'noiseSigma', message: 'must be >= 0' })
  }
  issues.push(...validateSensorCalibration(merged.type, merged.calibration ?? {}, 'calibration'))
  return issues
}

/** P11：新建草稿传感器（默认值与默认套件 / 后端 suite 配置一致）。 */
export function createDraftSensor(type: SensorEntity['type'], seq: number): SensorEntity {
  const base: SensorEntity = {
    id: `draft-sensor-${type}-${seq}`,
    type,
    mountEntityId: 'ego',
    position: { x: 0, y: 0, z: 1.5 },
    rotation: {},
    frequencyHz: 10,
    fovDeg: null,
    rangeM: null,
    noiseSigma: 0,
    supported: true,
    calibration: {},
  }
  switch (type) {
    case 'camera':
      return { ...base, position: { x: 1.8, y: 0, z: 1.5 }, frequencyHz: 20, fovDeg: 90, rangeM: 100, noiseSigma: 0.3 }
    case 'lidar':
      return { ...base, position: { x: 0, y: 0, z: 1.8 }, frequencyHz: 10, fovDeg: 360, rangeM: 80, noiseSigma: 0.05, calibration: { channels: 32 } }
    case 'radar':
      return { ...base, position: { x: 2.2, y: 0, z: 0.6 }, frequencyHz: 10, fovDeg: 60, rangeM: 100, noiseSigma: 0.1 }
    case 'gnss':
      return { ...base, frequencyHz: 10, noiseSigma: 0.02 }
    case 'imu':
      return { ...base, frequencyHz: 100, noiseSigma: 0.05 }
    case 'ultrasonic':
      return { ...base, position: { x: 2.3, y: 0, z: 0.5 }, frequencyHz: 10, fovDeg: 60, rangeM: 5, noiseSigma: 0.02 }
  }
}

export interface EnvironmentModel {
  weather?: string
  roadFriction?: number
  timeOfDay?: string
  rain?: number
  fog?: number
  lighting?: string | null
  /** P10：降雪强度 0–1（与雨/雾同量纲）；道路状态；时刻 HH:MM。 */
  snow?: number
  roadState?: string
  clockTime?: string | null
}

/** 前端工作草稿环境（仿真 store 的 env 形状；摩擦键名 friction，与后端 RunState.environment 对应）。 */
export interface EnvironmentDraft {
  weather: string
  friction: number
  timeOfDay: string
  rain: number
  fog: number
  snow: number
  roadState: string
  clockTime: string | null
  lighting: string | null
}

export const ENVIRONMENT_DRAFT_DEFAULTS: EnvironmentDraft = {
  weather: 'clear',
  friction: 0.8,
  timeOfDay: 'day',
  rain: 0,
  fog: 0,
  snow: 0,
  roadState: 'dry',
  clockTime: null,
  lighting: null,
}

export type EnvironmentCapabilityLevel = 'supported' | 'partial' | 'unsupported'
export interface EnvironmentCapabilityRow {
  key: string
  label: string
  demo: EnvironmentCapabilityLevel
  carla: EnvironmentCapabilityLevel
  note: string
}
/**
 * P10 引擎能力映射表（A77）：每行一个环境维度，Demo/CARLA 各一列。
 * 级别来自真实代码核查，不得虚构——
 * - Demo 天气/雾/雨/附着：RunState.environment 承载，driverView 已有对应
 *   渲染反应（夜间车灯、雾效、雨点）；附着进刹车制动（Phase 4 实测）。
 * - Demo 雪/道路状态：只记录进状态，无降雪渲染、无除摩擦外的物理效应。
 * - Demo 光照/时刻：经 timeOfDay 派生进引擎（A74）。
 * - CARLA 天气：只有 clear/rain/fog/night/cloudy 有真实预设
 *   （ClearNoon/HardRainNoon/FoggyNoon/ClearNight/CloudyNoon），其余
 *   回落 ClearNoon；雾/雨不可直接设，由预设反推；光照/时刻/雪/
 *   道路状态/附着无对应参数（附着见 A19）。
 * - 降雨/雾不影响传感器噪声：sensors.py 的噪声参数与天气无耦合（A77）。
 */
export const ENVIRONMENT_CAPABILITY: readonly EnvironmentCapabilityRow[] = [
  { key: 'weather', label: '天气', demo: 'supported', carla: 'partial', note: 'CARLA 仅 clear/rain/fog/night/cloudy 有真实预设，其余回落 ClearNoon' },
  { key: 'lighting', label: '光照', demo: 'partial', carla: 'unsupported', note: 'Demo 经 timeOfDay 派生；CARLA 光照由天气预设的太阳高度决定' },
  { key: 'clockTime', label: '时刻', demo: 'partial', carla: 'unsupported', note: 'Demo 记录并派生 timeOfDay；CARLA 时间由天气预设决定' },
  { key: 'fog', label: '雾', demo: 'supported', carla: 'partial', note: 'CARLA 雾浓度由预设反推，不可直接设置' },
  { key: 'rain', label: '雨', demo: 'supported', carla: 'partial', note: 'CARLA 降雨量由预设反推，不可直接设置' },
  { key: 'snow', label: '雪', demo: 'partial', carla: 'unsupported', note: 'Demo 仅记录，无降雪渲染；CARLA 无雪预设' },
  { key: 'roadState', label: '道路状态', demo: 'partial', carla: 'unsupported', note: 'Demo 仅记录 + 附着系数交叉提示，除摩擦外无物理效应' },
  { key: 'roadFriction', label: '附着系数', demo: 'supported', carla: 'unsupported', note: 'Demo 进刹车制动（Phase 4 实测）；CARLA 无全局摩擦设置' },
]
export const CAPABILITY_LEVEL_LABELS: Readonly<Record<EnvironmentCapabilityLevel, string>> = {
  supported: '支持',
  partial: '部分支持',
  unsupported: '不支持',
}

/** P10：HH:MM -> 粗粒度时段（与后端 derive_time_of_day_from_clock 同规则，A74）。 */
export function deriveTimeOfDayFromClock(clock: string): string {
  const hour = Number(clock.split(':')[0])
  if (hour >= 5 && hour < 8) return 'dawn'
  if (hour >= 8 && hour < 17) return 'day'
  if (hour >= 17 && hour < 19) return 'dusk'
  return 'night'
}

/** P10：由光照/时刻派生时段（时刻优先，A74）；两者都无则返回 null。 */
export function deriveTimeOfDay(opts: { lighting?: string | null; clockTime?: string | null }): string | null {
  if (opts.clockTime) return deriveTimeOfDayFromClock(opts.clockTime)
  if (opts.lighting) return ({ day: 'day', dusk: 'dusk', night: 'night' } as Record<string, string>)[opts.lighting] ?? null
  return null
}

/**
 * P10：环境补丁校验（与后端 PUT /engine/environment 同规则；字段路径
 * 用补丁键名，如 'snow'、'clockTime'——与快照校验的 'environment.snow'
 * 前缀不同，各自上下文内一致）。
 */
export function validateEnvironmentPatch(patch: unknown): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (!isRecord(patch)) {
    issues.push({ field: 'environment', message: 'environment must be an object' })
    return issues
  }
  const p = patch as Record<string, unknown>
  if (p.weather !== undefined && !(WEATHERS as readonly string[]).includes(String(p.weather))) {
    issues.push({ field: 'weather', message: `unknown weather ${String(p.weather)}` })
  }
  if (p.friction !== undefined && (!isFiniteNumber(p.friction) || (p.friction as number) < 0.1 || (p.friction as number) > 0.9)) {
    issues.push({ field: 'friction', message: 'must be between 0.1 and 0.9' })
  }
  if (p.timeOfDay !== undefined && !(TIMES_OF_DAY as readonly string[]).includes(String(p.timeOfDay))) {
    issues.push({ field: 'timeOfDay', message: `unknown timeOfDay ${String(p.timeOfDay)}` })
  }
  for (const k of ['rain', 'fog', 'snow'] as const) {
    if (p[k] !== undefined && (!isFiniteNumber(p[k]) || (p[k] as number) < 0 || (p[k] as number) > 1)) {
      issues.push({ field: k, message: 'must be between 0 and 1' })
    }
  }
  if (p.roadState !== undefined && !(ROAD_STATES as readonly string[]).includes(String(p.roadState))) {
    issues.push({ field: 'roadState', message: `unknown roadState ${String(p.roadState)}` })
  }
  if (p.lighting !== undefined && p.lighting !== null && !(LIGHTINGS as readonly string[]).includes(String(p.lighting))) {
    issues.push({ field: 'lighting', message: `unknown lighting ${String(p.lighting)}` })
  }
  if (p.clockTime !== undefined && p.clockTime !== null && !/^([01]\d|2[0-3]):[0-5]\d$/.test(String(p.clockTime))) {
    issues.push({ field: 'clockTime', message: 'clockTime must be HH:MM' })
  }
  return issues
}

/**
 * P10：环境交叉提示（面板级警告，非后端校验错误，A76；只提示、不强制）。
 * 结冰路面附着系数建议 ≤ 0.30，积雪路面建议 ≤ 0.50。
 */
export function environmentCrossWarnings(env: { roadState?: string | null; friction?: number | null }): string[] {
  const warnings: string[] = []
  const f = env.friction
  if (typeof f === 'number' && Number.isFinite(f)) {
    if (env.roadState === 'icy' && f > 0.3) {
      warnings.push(`结冰路面建议附着系数 ≤ 0.30（当前 ${f.toFixed(2)}），否则制动距离与仿真不符`)
    } else if (env.roadState === 'snow-covered' && f > 0.5) {
      warnings.push(`积雪路面建议附着系数 ≤ 0.50（当前 ${f.toFixed(2)}）`)
    }
  }
  return warnings
}

export interface ObstacleEntity {
  id: string
  kind: string
  pose: Pose3D
  size: Vec3
  color?: string | null
  /** P12：显示名（重命名草稿，A50/A86；缺省 = 默认标签）。 */
  name?: string | null
}

export interface Waypoint {
  x: number
  y: number
  z?: number
}

export interface RouteEntity {
  id: string
  name?: string | null
  waypoints: Waypoint[]
}

export interface SceneEvent {
  id: string
  type: string
  trigger: Record<string, unknown>
  action: Record<string, unknown>
}

export interface MapRef {
  mapId: string
  name?: string | null
}

export interface CoordinateSystem {
  /** 平台约定（A47）：ENU，x 东、y 北、偏航从 +X 逆时针为正。 */
  type: 'ENU'
  origin?: Vec3
  unit?: 'm'
  yawConvention?: string
}

export interface SceneMetadata {
  name: string
  description?: string | null
  tags?: string[]
  createdBy?: string | null
  createdAt?: string | null
  source?: string | null
}

export interface SceneSnapshot {
  schemaVersion: string
  sceneId: string
  map: MapRef
  coordinateSystem?: CoordinateSystem
  egoVehicle: VehicleEntity
  traffic?: ParticipantEntity[]
  sensors?: SensorEntity[]
  environment?: EnvironmentModel
  obstacles?: ObstacleEntity[]
  routes?: RouteEntity[]
  events?: SceneEvent[]
  metadata: SceneMetadata
}

/** 总规格 §11 Scenario（概念基线；projectId/code/status 后端暂未存，P16 补）。 */
export interface Scenario {
  id: string
  projectId?: string
  name: string
  code?: string
  description?: string | null
  status?: string
  currentVersionId?: string | null
  createdAt: string
  updatedAt: string
}

/** 总规格 §11 ScenarioVersion。version 为字符串（"v<n>"，与场景 int 版本对应）。 */
export interface ScenarioVersion {
  id: string
  scenarioId: string
  version: string
  mapId: string
  snapshot: SceneSnapshot
  validationStatus: 'valid' | 'invalid' | 'unknown'
  createdAt: string
  createdBy: string
}

// ---------------------------------------------------------------------------
// 校验（与后端 validate_snapshot 同一规则集、同一字段路径格式）
// ---------------------------------------------------------------------------

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

function isFiniteNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v)
}

function checkPose(issues: ValidationIssue[], value: unknown, field: string): void {
  if (!isRecord(value)) {
    issues.push({ field, message: 'pose must be an object' })
    return
  }
  for (const axis of ['x', 'y'] as const) {
    if (!isFiniteNumber(value[axis])) {
      issues.push({ field: `${field}.${axis}`, message: 'must be a finite number' })
    }
  }
  if (value.z !== undefined && !isFiniteNumber(value.z)) {
    issues.push({ field: `${field}.z`, message: 'must be a finite number' })
  }
  if (value.yaw !== undefined && !isFiniteNumber(value.yaw)) {
    issues.push({ field: `${field}.yaw`, message: 'must be a finite number' })
  }
}

function checkId(issues: ValidationIssue[], value: unknown, field: string): void {
  if (typeof value !== 'string' || value.length === 0) {
    issues.push({ field, message: 'id must be a non-empty string' })
  }
}

// ---------------------------------------------------------------------------
// 未知字段收紧（P12，A86；与后端 scene_models._unknown_keys 同规则集、
// 同字段路径、同一提示。Pydantic 默认忽略多余键，拼错的键会被静默丢弃
// ——P09 的参与者 "waypoints"（应为 "trajectory"）、P10 的环境
// "roadFriction"（/engine/environment 的字段是 "friction"）都栽过。
// 前端发送侧（保存/导入前）做同一检查。
// ---------------------------------------------------------------------------

const UNKNOWN_KEY_HINTS: Readonly<Record<string, string>> = {
  waypoints: '应为 "trajectory"？',
  friction: '快照字段是 "roadFriction"',
  roadFriction: '/engine/environment 的字段是 "friction"',
}
const SNAPSHOT_KEYS = new Set([
  'schemaVersion', 'sceneId', 'map', 'coordinateSystem', 'egoVehicle',
  'traffic', 'sensors', 'environment', 'obstacles', 'routes', 'events',
  'metadata',
])
const MAP_KEYS = new Set(['mapId', 'name'])
const COORD_KEYS = new Set(['type', 'origin', 'unit', 'yawConvention'])
const METADATA_KEYS = new Set(['name', 'description', 'tags', 'createdBy', 'createdAt', 'source'])
const POSE_KEYS = new Set(['x', 'y', 'z', 'yaw'])
const VEC3_KEYS = new Set(['x', 'y', 'z'])
const ROTATION_KEYS = new Set(['roll', 'pitch', 'yaw'])
const DYNAMICS_KEYS = new Set([
  'massKg', 'wheelbaseM', 'corneringStiffnessNPerRad', 'maxDecelMps2',
  'lfM', 'lrM', 'corneringStiffnessFrontNPerRad',
  'corneringStiffnessRearNPerRad', 'cgHeightM', 'maxEngineForceN',
  'maxBrakeForceN', 'topSpeedMps', 'dynamicsModel',
])
const VEHICLE_KEYS = new Set([
  'id', 'role', 'model', 'pose', 'speedMps', 'dynamics', 'behavior',
  'routeId', 'color', 'name',
])
const PARTICIPANT_KEYS = new Set([
  'id', 'kind', 'model', 'pose', 'speedMps', 'behavior', 'routeId',
  'trajectory', 'trigger', 'loop', 'name',
])
const SENSOR_KEYS = new Set([
  'id', 'type', 'mountEntityId', 'position', 'rotation', 'frequencyHz',
  'fovDeg', 'rangeM', 'noiseSigma', 'supported', 'calibration', 'name',
])
const ENVIRONMENT_KEYS = new Set([
  'weather', 'roadFriction', 'timeOfDay', 'rain', 'fog', 'lighting',
  'snow', 'roadState', 'clockTime',
])
const OBSTACLE_KEYS = new Set(['id', 'kind', 'pose', 'size', 'color', 'name'])
const ROUTE_KEYS = new Set(['id', 'name', 'waypoints'])
const EVENT_KEYS = new Set(['id', 'type', 'trigger', 'action'])

export function checkUnknownKeys(
  data: unknown, allowed: ReadonlySet<string>, base: string,
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (!isRecord(data)) return issues
  for (const key of Object.keys(data)) {
    if (allowed.has(key)) continue
    const hint = UNKNOWN_KEY_HINTS[key]
    issues.push({
      field: base ? `${base}.${key}` : key,
      message: hint ? `未知字段 '${key}'（${hint}）` : `未知字段 '${key}'`,
    })
  }
  return issues
}

function checkSnapshotUnknownKeys(snap: Record<string, unknown>): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  issues.push(...checkUnknownKeys(snap, SNAPSHOT_KEYS, ''))
  if (isRecord(snap.map)) issues.push(...checkUnknownKeys(snap.map, MAP_KEYS, 'map'))
  if (isRecord(snap.coordinateSystem)) {
    issues.push(...checkUnknownKeys(snap.coordinateSystem, COORD_KEYS, 'coordinateSystem'))
  }
  if (isRecord(snap.metadata)) {
    issues.push(...checkUnknownKeys(snap.metadata, METADATA_KEYS, 'metadata'))
  }
  if (isRecord(snap.egoVehicle)) {
    const ego = snap.egoVehicle
    issues.push(...checkUnknownKeys(ego, VEHICLE_KEYS, 'egoVehicle'))
    if (isRecord(ego.pose)) issues.push(...checkUnknownKeys(ego.pose, POSE_KEYS, 'egoVehicle.pose'))
    if (isRecord(ego.dynamics)) {
      issues.push(...checkUnknownKeys(ego.dynamics, DYNAMICS_KEYS, 'egoVehicle.dynamics'))
    }
  }
  if (isRecord(snap.environment)) {
    issues.push(...checkUnknownKeys(snap.environment, ENVIRONMENT_KEYS, 'environment'))
  }
  if (Array.isArray(snap.traffic)) {
    snap.traffic.forEach((p, i) => {
      issues.push(...checkUnknownKeys(p, PARTICIPANT_KEYS, `traffic[${i}]`))
      if (isRecord(p) && isRecord(p.pose)) {
        issues.push(...checkUnknownKeys(p.pose, POSE_KEYS, `traffic[${i}].pose`))
      }
    })
  }
  if (Array.isArray(snap.sensors)) {
    snap.sensors.forEach((s, i) => {
      issues.push(...checkUnknownKeys(s, SENSOR_KEYS, `sensors[${i}]`))
      if (isRecord(s) && isRecord(s.position)) {
        issues.push(...checkUnknownKeys(s.position, VEC3_KEYS, `sensors[${i}].position`))
      }
      if (isRecord(s) && isRecord(s.rotation)) {
        issues.push(...checkUnknownKeys(s.rotation, ROTATION_KEYS, `sensors[${i}].rotation`))
      }
    })
  }
  if (Array.isArray(snap.obstacles)) {
    snap.obstacles.forEach((o, i) => {
      issues.push(...checkUnknownKeys(o, OBSTACLE_KEYS, `obstacles[${i}]`))
      if (isRecord(o) && isRecord(o.pose)) {
        issues.push(...checkUnknownKeys(o.pose, POSE_KEYS, `obstacles[${i}].pose`))
      }
      if (isRecord(o) && isRecord(o.size)) {
        issues.push(...checkUnknownKeys(o.size, VEC3_KEYS, `obstacles[${i}].size`))
      }
    })
  }
  if (Array.isArray(snap.routes)) {
    snap.routes.forEach((r, i) => {
      issues.push(...checkUnknownKeys(r, ROUTE_KEYS, `routes[${i}]`))
    })
  }
  if (Array.isArray(snap.events)) {
    snap.events.forEach((e, i) => {
      issues.push(...checkUnknownKeys(e, EVENT_KEYS, `events[${i}]`))
    })
  }
  return issues
}

/**
 * 校验快照（不抛错：任何输入都返回字段级问题列表，空 = 有效）。
 * 规则与后端 `validate_snapshot` 一致；字段路径格式一致
 * （如 "environment.roadFriction"、"traffic[0].speedMps"）。
 */
export function validateSnapshot(input: unknown): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (!isRecord(input)) {
    return [{ field: 'snapshot', message: 'snapshot must be an object' }]
  }
  const snap = input as Record<string, unknown>
  // P12：未知字段先报（A86，与后端同一规则集）；结构校验继续跑，
  // 一次返回全部问题。
  issues.push(...checkSnapshotUnknownKeys(snap))

  if (snap.schemaVersion !== SCHEMA_VERSION) {
    issues.push({ field: 'schemaVersion', message: `must be "${SCHEMA_VERSION}"` })
  }
  checkId(issues, snap.sceneId, 'sceneId')

  // map
  if (!isRecord(snap.map)) {
    issues.push({ field: 'map', message: 'map must be an object' })
  } else {
    if (typeof snap.map.mapId !== 'string' || snap.map.mapId.length === 0) {
      issues.push({ field: 'map.mapId', message: 'mapId must be a non-empty string' })
    } else if (!(KNOWN_MAP_IDS as readonly string[]).includes(snap.map.mapId)) {
      issues.push({ field: 'map.mapId', message: `unknown map ${snap.map.mapId}` })
    }
  }

  // coordinateSystem
  if (snap.coordinateSystem !== undefined) {
    if (!isRecord(snap.coordinateSystem) || snap.coordinateSystem.type !== 'ENU') {
      issues.push({ field: 'coordinateSystem.type', message: 'must be "ENU"' })
    }
  }

  // egoVehicle
  if (!isRecord(snap.egoVehicle)) {
    issues.push({ field: 'egoVehicle', message: 'egoVehicle must be an object' })
  } else {
    const ego = snap.egoVehicle
    checkId(issues, ego.id, 'egoVehicle.id')
    if (ego.role !== 'ego') {
      issues.push({ field: 'egoVehicle.role', message: 'must be "ego"' })
    }
    if (typeof ego.model !== 'string' || ego.model.length === 0) {
      issues.push({ field: 'egoVehicle.model', message: 'model must be a non-empty string' })
    }
    checkPose(issues, ego.pose, 'egoVehicle.pose')
    if (ego.speedMps !== undefined && (!isFiniteNumber(ego.speedMps) || ego.speedMps < 0 || ego.speedMps > MAX_SPEED_MPS)) {
      issues.push({ field: 'egoVehicle.speedMps', message: `must be between 0 and ${MAX_SPEED_MPS}` })
    }
    if (ego.dynamics !== undefined) {
      issues.push(...validateDynamicsParams(ego.dynamics, 'egoVehicle.dynamics'))
    }
  }

  // traffic
  const traffic = Array.isArray(snap.traffic) ? snap.traffic : []
  if (snap.traffic !== undefined && !Array.isArray(snap.traffic)) {
    issues.push({ field: 'traffic', message: 'traffic must be an array' })
  }
  traffic.forEach((p, i) => {
    const base = `traffic[${i}]`
    if (!isRecord(p)) {
      issues.push({ field: base, message: 'participant must be an object' })
      return
    }
    checkId(issues, p.id, `${base}.id`)
    if (!(PARTICIPANT_KINDS as readonly string[]).includes(p.kind as string)) {
      issues.push({ field: `${base}.kind`, message: `unknown kind ${String(p.kind)}` })
    }
    if (typeof p.model !== 'string' || p.model.length === 0) {
      issues.push({ field: `${base}.model`, message: 'model must be a non-empty string' })
    }
    checkPose(issues, p.pose, `${base}.pose`)
    if (p.speedMps !== undefined && (!isFiniteNumber(p.speedMps) || p.speedMps < 0 || p.speedMps > MAX_SPEED_MPS)) {
      issues.push({ field: `${base}.speedMps`, message: `must be between 0 and ${MAX_SPEED_MPS}` })
    } else if (typeof p.speedMps === 'number') {
      // P09：按种类限速（与后端 _validate_participant_dict 同规则）。
      const err = validateParticipantSpeed(
        p.kind as 'vehicle' | 'pedestrian' | 'cyclist',
        p.speedMps,
      )
      if (err) issues.push({ field: `${base}.speedMps`, message: err })
    }
    if (p.behavior !== undefined && !(PARTICIPANT_BEHAVIORS as readonly string[]).includes(p.behavior as string)) {
      issues.push({ field: `${base}.behavior`, message: `unknown behavior ${String(p.behavior)}` })
    }
    // P09：轨迹与触发条件（与后端同规则）。
    issues.push(...validateTrajectory(p.trajectory ?? [], `${base}.trajectory`))
    const triggerErr = validateParticipantTrigger(
      p.trigger as Record<string, unknown> | null | undefined,
    )
    if (triggerErr) issues.push({ field: `${base}.trigger`, message: triggerErr })
  })

  // sensors
  const sensors = Array.isArray(snap.sensors) ? snap.sensors : []
  if (snap.sensors !== undefined && !Array.isArray(snap.sensors)) {
    issues.push({ field: 'sensors', message: 'sensors must be an array' })
  }
  sensors.forEach((s, i) => {
    const base = `sensors[${i}]`
    if (!isRecord(s)) {
      issues.push({ field: base, message: 'sensor must be an object' })
      return
    }
    checkId(issues, s.id, `${base}.id`)
    if (!(SENSOR_TYPES as readonly string[]).includes(s.type as string)) {
      issues.push({ field: `${base}.type`, message: `unknown sensor type ${String(s.type)}` })
    }
    checkId(issues, s.mountEntityId, `${base}.mountEntityId`)
    if (s.frequencyHz !== undefined && (!isFiniteNumber(s.frequencyHz) || s.frequencyHz <= 0 || s.frequencyHz > MAX_SENSOR_FREQUENCY_HZ)) {
      issues.push({ field: `${base}.frequencyHz`, message: `must be > 0 and <= ${MAX_SENSOR_FREQUENCY_HZ}` })
    }
    if (s.fovDeg !== undefined && s.fovDeg !== null && (!isFiniteNumber(s.fovDeg) || s.fovDeg <= 0 || s.fovDeg > 360)) {
      issues.push({ field: `${base}.fovDeg`, message: 'must be > 0 and <= 360' })
    }
    if (s.rangeM !== undefined && s.rangeM !== null && (!isFiniteNumber(s.rangeM) || s.rangeM <= 0 || s.rangeM > MAX_SENSOR_RANGE_M)) {
      issues.push({ field: `${base}.rangeM`, message: `must be > 0 and <= ${MAX_SENSOR_RANGE_M}` })
    }
    if (s.noiseSigma !== undefined && (!isFiniteNumber(s.noiseSigma) || s.noiseSigma < 0)) {
      issues.push({ field: `${base}.noiseSigma`, message: 'must be >= 0' })
    }
    // P11：gnss/imu 无视场角（必须为 null）；标定参数按类型校验。
    if ((s.type === 'gnss' || s.type === 'imu') && s.fovDeg !== undefined && s.fovDeg !== null) {
      issues.push({ field: `${base}.fovDeg`, message: `${s.type} has no field of view (must be null)` })
    }
    if (isRecord(s.calibration)) {
      issues.push(...validateSensorCalibration(s.type as SensorEntity['type'], s.calibration as Record<string, unknown>, `${base}.calibration`))
    } else if (s.calibration !== undefined) {
      issues.push({ field: `${base}.calibration`, message: 'calibration must be an object' })
    }
    if (s.position !== undefined) {
      if (!isRecord(s.position)) {
        issues.push({ field: `${base}.position`, message: 'position must be an object' })
      } else {
        for (const axis of ['x', 'y'] as const) {
          if (!isFiniteNumber(s.position[axis])) {
            issues.push({ field: `${base}.position.${axis}`, message: 'must be a finite number' })
          }
        }
      }
    }
    if (isRecord(s.rotation)) {
      for (const axis of ['roll', 'pitch', 'yaw'] as const) {
        const v = s.rotation[axis]
        if (v !== undefined && (!isFiniteNumber(v) || v < -180 || v > 180)) {
          issues.push({ field: `${base}.rotation.${axis}`, message: 'must be between -180 and 180' })
        }
      }
    }
  })

  // environment
  if (snap.environment !== undefined) {
    if (!isRecord(snap.environment)) {
      issues.push({ field: 'environment', message: 'environment must be an object' })
    } else {
      const env = snap.environment
      if (env.weather !== undefined && !(WEATHERS as readonly string[]).includes(env.weather as string)) {
        issues.push({ field: 'environment.weather', message: `unknown weather ${String(env.weather)}` })
      }
      if (env.roadFriction !== undefined && (!isFiniteNumber(env.roadFriction) || env.roadFriction < 0.1 || env.roadFriction > 0.9)) {
        issues.push({ field: 'environment.roadFriction', message: 'must be between 0.1 and 0.9' })
      }
      if (env.timeOfDay !== undefined && !(TIMES_OF_DAY as readonly string[]).includes(env.timeOfDay as string)) {
        issues.push({ field: 'environment.timeOfDay', message: `unknown timeOfDay ${String(env.timeOfDay)}` })
      }
      for (const k of ['rain', 'fog', 'snow'] as const) {
        if (env[k] !== undefined && (!isFiniteNumber(env[k]) || (env[k] as number) < 0 || (env[k] as number) > 1)) {
          issues.push({ field: `environment.${k}`, message: 'must be between 0 and 1' })
        }
      }
      // P10：新增环境字段（与后端 EnvironmentModel 同规则、同字段路径）。
      if (env.roadState !== undefined && !(ROAD_STATES as readonly string[]).includes(env.roadState as string)) {
        issues.push({ field: 'environment.roadState', message: `unknown roadState ${String(env.roadState)}` })
      }
      if (env.lighting !== undefined && env.lighting !== null && !(LIGHTINGS as readonly string[]).includes(env.lighting as string)) {
        issues.push({ field: 'environment.lighting', message: `unknown lighting ${String(env.lighting)}` })
      }
      if (env.clockTime !== undefined && env.clockTime !== null && !/^([01]\d|2[0-3]):[0-5]\d$/.test(String(env.clockTime))) {
        issues.push({ field: 'environment.clockTime', message: 'clockTime must be HH:MM' })
      }
    }
  }

  // obstacles
  const obstacles = Array.isArray(snap.obstacles) ? snap.obstacles : []
  if (snap.obstacles !== undefined && !Array.isArray(snap.obstacles)) {
    issues.push({ field: 'obstacles', message: 'obstacles must be an array' })
  }
  obstacles.forEach((o, i) => {
    const base = `obstacles[${i}]`
    if (!isRecord(o)) {
      issues.push({ field: base, message: 'obstacle must be an object' })
      return
    }
    checkId(issues, o.id, `${base}.id`)
    if (typeof o.kind !== 'string' || o.kind.length === 0) {
      issues.push({ field: `${base}.kind`, message: 'kind must be a non-empty string' })
    }
    checkPose(issues, o.pose, `${base}.pose`)
    if (!isRecord(o.size)) {
      issues.push({ field: `${base}.size`, message: 'size must be an object' })
    } else {
      for (const axis of ['x', 'y', 'z'] as const) {
        if (!isFiniteNumber(o.size[axis]) || (o.size[axis] as number) <= 0) {
          issues.push({ field: `${base}.size.${axis}`, message: 'obstacle size must be > 0' })
        }
      }
    }
  })

  // routes
  const routes = Array.isArray(snap.routes) ? snap.routes : []
  if (snap.routes !== undefined && !Array.isArray(snap.routes)) {
    issues.push({ field: 'routes', message: 'routes must be an array' })
  }
  routes.forEach((r, i) => {
    const base = `routes[${i}]`
    if (!isRecord(r)) {
      issues.push({ field: base, message: 'route must be an object' })
      return
    }
    checkId(issues, r.id, `${base}.id`)
    if (!Array.isArray(r.waypoints) || r.waypoints.length < 2) {
      issues.push({ field: `${base}.waypoints`, message: 'route needs at least 2 waypoints' })
    } else {
      r.waypoints.forEach((w, j) => {
        if (!isRecord(w) || !isFiniteNumber(w.x) || !isFiniteNumber(w.y)) {
          issues.push({ field: `${base}.waypoints[${j}]`, message: 'waypoint needs finite x and y' })
        }
      })
    }
  })

  // events
  const events = Array.isArray(snap.events) ? snap.events : []
  if (snap.events !== undefined && !Array.isArray(snap.events)) {
    issues.push({ field: 'events', message: 'events must be an array' })
  }
  events.forEach((e, i) => {
    const base = `events[${i}]`
    if (!isRecord(e)) {
      issues.push({ field: base, message: 'event must be an object' })
      return
    }
    checkId(issues, e.id, `${base}.id`)
    if (typeof e.type !== 'string' || e.type.length === 0) {
      issues.push({ field: `${base}.type`, message: 'type must be a non-empty string' })
    }
    if (!isRecord(e.trigger)) {
      issues.push({ field: `${base}.trigger`, message: 'trigger must be an object' })
    }
    if (!isRecord(e.action)) {
      issues.push({ field: `${base}.action`, message: 'action must be an object' })
    }
  })

  // metadata
  if (!isRecord(snap.metadata)) {
    issues.push({ field: 'metadata', message: 'metadata must be an object' })
  } else if (typeof snap.metadata.name !== 'string' || snap.metadata.name.length === 0) {
    issues.push({ field: 'metadata.name', message: 'name must be a non-empty string' })
  }

  // --- cross-references (same rules as backend) ---
  const seen = new Map<string, string>()
  const entities: Array<[unknown, string]> = []
  if (isRecord(snap.egoVehicle)) entities.push([snap.egoVehicle.id, 'egoVehicle.id'])
  traffic.forEach((p, i) => {
    if (isRecord(p)) entities.push([p.id, `traffic[${i}].id`])
  })
  sensors.forEach((s, i) => {
    if (isRecord(s)) entities.push([s.id, `sensors[${i}].id`])
  })
  obstacles.forEach((o, i) => {
    if (isRecord(o)) entities.push([o.id, `obstacles[${i}].id`])
  })
  routes.forEach((r, i) => {
    if (isRecord(r)) entities.push([r.id, `routes[${i}].id`])
  })
  events.forEach((e, i) => {
    if (isRecord(e)) entities.push([e.id, `events[${i}].id`])
  })
  for (const [id, field] of entities) {
    if (typeof id !== 'string' || id.length === 0) continue // already reported
    if (seen.has(id)) {
      issues.push({ field, message: `duplicate entity id '${id}' (also at ${seen.get(id)})` })
    } else {
      seen.set(id, field)
    }
  }
  const routeIds = new Set(
    routes.filter((r): r is Record<string, unknown> => isRecord(r)).map((r) => r.id as string),
  )
  if (isRecord(snap.egoVehicle) && typeof snap.egoVehicle.routeId === 'string' && !routeIds.has(snap.egoVehicle.routeId)) {
    issues.push({ field: 'egoVehicle.routeId', message: `unknown route '${snap.egoVehicle.routeId}'` })
  }
  traffic.forEach((p, i) => {
    if (isRecord(p) && typeof p.routeId === 'string' && !routeIds.has(p.routeId)) {
      issues.push({ field: `traffic[${i}].routeId`, message: `unknown route '${p.routeId}'` })
    }
  })
  // P11：'scene' 是场景固定挂载点的伪实体 id（挂载引用合法）。
  seen.set(SENSOR_MOUNT_SCENE_ID, 'mount:scene')
  sensors.forEach((s, i) => {
    if (isRecord(s) && typeof s.mountEntityId === 'string' && !seen.has(s.mountEntityId)) {
      issues.push({ field: `sensors[${i}].mountEntityId`, message: `unknown mount entity '${s.mountEntityId}'` })
    }
  })

  return issues
}

export function isValidSnapshot(input: unknown): input is SceneSnapshot {
  return validateSnapshot(input).length === 0
}

// ---------------------------------------------------------------------------
// P08：车辆模型目录（能力说明必须是真实能力，不得虚构参数，见 A67）
// ---------------------------------------------------------------------------

export interface VehicleModelInfo {
  /** 模型 id（快照 VehicleEntity.model / ParticipantEntity.model 的值）。 */
  id: string
  label: string
  /** 适用的引擎：'demo' | 'carla' | 'both'。 */
  engine: 'demo' | 'carla' | 'both'
  /** 适用的角色：'ego' | 'traffic' | 'both'。 */
  role: 'ego' | 'traffic' | 'both'
  lengthM: number | null
  widthM: number | null
  heightM: number | null
  /** 座位数；null = 该模型无此概念（玩具车/程序化模型），面板显示“—”。 */
  seats: number | null
  /** 动力类型；null 同上。 */
  powertrain: string | null
  /** 模型来源（GLB 文件 / CARLA 蓝图 / 程序化）。 */
  source: string
  notes?: string
}

/**
 * 车辆模型目录。尺寸来源：
 * - Ferrari 488：GLB 实测拟合尺寸（P11 报告：4.62 × 1.26 × 2.30 m）；
 * - sedan/suv/van/bus：后端 NPC_TYPES（simulation.py）的仿真尺寸；
 * - Tesla Model 3：实车参数（CARLA 蓝图 vehicle.tesla.model3）；
 * - CARLA 车辆库：尺寸因蓝图而异，标 null。
 */
export const VEHICLE_MODEL_CATALOG: readonly VehicleModelInfo[] = [
  {
    id: 'ferrari-488', label: 'Ferrari 488（自车）', engine: 'demo', role: 'ego',
    lengthM: 4.62, widthM: 2.3, heightM: 1.26, seats: 2, powertrain: '汽油 V8',
    source: 'three.js 官方示例 GLB（已去 Draco、重漆平台蓝）',
  },
  {
    id: 'tesla-model3', label: 'Tesla Model 3（自车）', engine: 'carla', role: 'ego',
    lengthM: 4.69, widthM: 1.85, heightM: 1.44, seats: 5, powertrain: '纯电动',
    source: 'CARLA 内置蓝图 vehicle.tesla.model3',
  },
  {
    id: 'sedan', label: '轿车', engine: 'demo', role: 'traffic',
    lengthM: 4.62, widthM: 1.86, heightM: null, seats: null, powertrain: null,
    source: 'ToyCar GLB（Khronos glTF-Sample-Models），按仿真尺寸缩放',
  },
  {
    id: 'suv', label: 'SUV', engine: 'demo', role: 'traffic',
    lengthM: 4.75, widthM: 1.9, heightM: null, seats: null, powertrain: null,
    source: 'ToyCar GLB（Khronos glTF-Sample-Models），按仿真尺寸缩放',
  },
  {
    id: 'van', label: '厢式货车', engine: 'demo', role: 'traffic',
    lengthM: 5.1, widthM: 2.0, heightM: null, seats: null, powertrain: null,
    source: 'CesiumMilkTruck GLB（Khronos），按仿真尺寸缩放',
  },
  {
    id: 'bus', label: '公交车', engine: 'demo', role: 'traffic',
    lengthM: 9.2, widthM: 2.5, heightM: null, seats: null, powertrain: null,
    source: '程序化模型（拉伸卡车会失真，见 P11 记录）',
    notes: '公交无真实 GLB 模型，使用程序化方块车身。',
  },
  {
    id: 'carla-vehicle', label: 'CARLA 车辆库', engine: 'carla', role: 'traffic',
    lengthM: null, widthM: null, heightM: null, seats: null, powertrain: null,
    source: 'CARLA 内置车辆蓝图 vehicle.*（TrafficManager 自动驾驶）',
    notes: '尺寸、座位、动力因所选蓝图而异，运行中由 CARLA 决定。',
  },
]

export function vehicleModelInfo(modelId: string): VehicleModelInfo | undefined {
  return VEHICLE_MODEL_CATALOG.find((m) => m.id === modelId)
}

/** 给定角色与引擎可用的模型列表（自车/交通 + 引擎过滤）。 */
export function modelsForRole(
  role: 'ego' | 'traffic',
  isCarla: boolean,
): VehicleModelInfo[] {
  const engine: 'demo' | 'carla' = isCarla ? 'carla' : 'demo'
  return VEHICLE_MODEL_CATALOG.filter(
    (m) => (m.role === role || m.role === 'both') && (m.engine === engine || m.engine === 'both'),
  )
}

/** 校验模型是否可用于该角色与引擎；通过返回 null，否则返回错误文案。 */
export function validateVehicleModel(
  model: string,
  role: 'ego' | 'traffic',
  isCarla: boolean,
): string | null {
  const info = vehicleModelInfo(model)
  if (!info) return `未知模型 ${model}`
  const engine: 'demo' | 'carla' = isCarla ? 'carla' : 'demo'
  if (info.engine !== engine && info.engine !== 'both') {
    return `模型 ${info.label} 在${isCarla ? 'CARLA' : 'Demo'}模式下不可用`
  }
  if (info.role !== role && info.role !== 'both') {
    return `模型 ${info.label} 不能用作${role === 'ego' ? '自车' : '交通车辆'}`
  }
  return null
}

// ---------------------------------------------------------------------------
// P09：交通参与者（行人 / 自行车）模型目录与校验。
// ---------------------------------------------------------------------------

/** 行人/自行车模型信息。行人/自行车一律是程序化模型（简单几何体），非真实扫描——必须明确标识。 */
export interface ParticipantModelInfo {
  id: string
  label: string
  kind: 'pedestrian' | 'cyclist'
  /** 模型来源说明；行人/自行车均为“程序化模型，非真实扫描”。 */
  source: string
  /** 典型身高/车长（米），用于属性面板展示。 */
  heightM: number | null
  notes?: string
}

export const PARTICIPANT_MODEL_CATALOG: readonly ParticipantModelInfo[] = [
  {
    id: 'adult', label: '成人', kind: 'pedestrian',
    source: '程序化模型，非真实扫描（胶囊体 + 头部球体）',
    heightM: 1.7,
  },
  {
    id: 'child', label: '儿童', kind: 'pedestrian',
    source: '程序化模型，非真实扫描（胶囊体 + 头部球体）',
    heightM: 1.2,
  },
  {
    id: 'standard', label: '普通自行车', kind: 'cyclist',
    source: '程序化模型，非真实扫描（骑行人 + 车架/车轮几何体）',
    heightM: null,
    notes: '骑行人 1.7 m，车长约 1.8 m。',
  },
  {
    id: 'electric', label: '电动自行车', kind: 'cyclist',
    source: '程序化模型，非真实扫描（骑行人 + 车架/车轮几何体）',
    heightM: null,
    notes: '骑行人 1.7 m，车长约 1.8 m；与普通自行车外观相同，速度上限相同。',
  },
]

export function participantModelInfo(modelId: string): ParticipantModelInfo | undefined {
  return PARTICIPANT_MODEL_CATALOG.find((m) => m.id === modelId)
}

/** 给定种类可用的参与者模型列表。 */
export function modelsForParticipantKind(
  kind: 'pedestrian' | 'cyclist',
): ParticipantModelInfo[] {
  return PARTICIPANT_MODEL_CATALOG.filter((m) => m.kind === kind)
}

/** 校验模型是否可用于该参与者种类；通过返回 null，否则返回错误文案。 */
export function validateParticipantModel(
  model: string,
  kind: 'pedestrian' | 'cyclist',
): string | null {
  const info = participantModelInfo(model)
  if (!info) return `未知模型 ${model}`
  if (info.kind !== kind) {
    return `模型 ${info.label} 不能用作${kind === 'pedestrian' ? '行人' : '自行车'}`
  }
  return null
}

/**
 * P09：按种类的速度上限（m/s，我方提议，见 A68；规格书只给车辆 ≤60 m/s）。
 * 行人步行 0–3 m/s，自行车骑行 0–10 m/s，交通车辆沿用 60 m/s。
 */
export const PARTICIPANT_SPEED_LIMITS: Readonly<Record<string, number>> = {
  pedestrian: 3,
  cyclist: 10,
  vehicle: 60,
}

/** P09：触发类型。none = 无触发条件，Run 启动即运动；manual = 手动触发（P09 无触发动作，参与者保持等待）。 */
export const PARTICIPANT_TRIGGER_TYPES = ['none', 'time', 'distance', 'manual'] as const
export type ParticipantTriggerType = (typeof PARTICIPANT_TRIGGER_TYPES)[number]

/** P09：单条轨迹最多航点数（我方提议，见 A68）。 */
export const MAX_TRAJECTORY_POINTS = 100

/** P09：轨迹航点须在场景编辑边界内（±100 m，A55）。 */
export const TRAJECTORY_BOUND_M = 100

/** 校验参与者速度是否在该种类的范围内；通过返回 null，否则返回错误文案。 */
export function validateParticipantSpeed(
  kind: 'vehicle' | 'pedestrian' | 'cyclist',
  speed: number,
): string | null {
  if (!Number.isFinite(speed) || speed < 0) return '速度不能为负数'
  const limit = PARTICIPANT_SPEED_LIMITS[kind] ?? 60
  if (speed > limit) {
    return `${kind === 'pedestrian' ? '行人' : kind === 'cyclist' ? '自行车' : '车辆'}速度不能超过 ${limit} m/s`
  }
  return null
}

/** 校验触发条件；通过返回 null，否则返回错误文案（与后端 _validate_trigger 同规则）。 */
export function validateParticipantTrigger(
  trigger: Record<string, unknown> | null | undefined,
): string | null {
  if (trigger == null) return null
  const type = trigger.type as string | undefined
  if (!PARTICIPANT_TRIGGER_TYPES.includes(type as ParticipantTriggerType)) {
    return `不支持的触发类型 ${String(type)}`
  }
  if (type === 'time') {
    const at = trigger.atSeconds as number | undefined
    if (typeof at !== 'number' || !Number.isFinite(at) || at < 0) {
      return '时间触发的 atSeconds 必须 ≥ 0'
    }
  }
  if (type === 'distance') {
    const within = trigger.withinM as number | undefined
    if (typeof within !== 'number' || !Number.isFinite(within) || within <= 0) {
      return '距离触发的 withinM 必须 > 0'
    }
    const entityId = trigger.entityId as string | undefined
    if (entityId != null && (typeof entityId !== 'string' || !entityId)) {
      return '距离触发的 entityId 必须是非空字符串'
    }
  }
  return null
}

/**
 * 校验轨迹航点列表；返回字段级问题（与后端 _validate_trajectory 同规则）。
 * 空轨迹合法（参与者静止）；非法航点逐个报告。
 */
export function validateTrajectory(
  trajectory: unknown,
  base = 'trajectory',
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (trajectory == null) return issues
  if (!Array.isArray(trajectory)) {
    return [{ field: base, message: '轨迹必须是航点数组' }]
  }
  if (trajectory.length > MAX_TRAJECTORY_POINTS) {
    issues.push({ field: base, message: `轨迹最多 ${MAX_TRAJECTORY_POINTS} 个航点` })
  }
  trajectory.forEach((w, j) => {
    const f = `${base}[${j}]`
    const x = (w as { x?: unknown } | null)?.x
    const y = (w as { y?: unknown } | null)?.y
    if (typeof x !== 'number' || typeof y !== 'number' || !Number.isFinite(x) || !Number.isFinite(y)) {
      issues.push({ field: f, message: '航点需要有限的 x 和 y' })
    } else if (Math.abs(x) > TRAJECTORY_BOUND_M || Math.abs(y) > TRAJECTORY_BOUND_M) {
      issues.push({ field: f, message: `航点必须在 ±${TRAJECTORY_BOUND_M} m 内` })
    }
  })
  return issues
}

/**
 * 校验单个参与者实体（结构 + 引用层）；返回字段级问题。
 * 与后端 validate_participant_configs / validate_snapshot 交通循环同规则。
 */
export function validateParticipant(
  p: ParticipantEntity,
  base = 'participant',
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (!PARTICIPANT_KINDS.includes(p.kind)) {
    issues.push({ field: `${base}.kind`, message: `未知类型 ${p.kind}` })
  }
  if (p.behavior != null && !PARTICIPANT_BEHAVIORS.includes(p.behavior as never)) {
    issues.push({ field: `${base}.behavior`, message: `未知行为 ${p.behavior}` })
  }
  if (typeof p.speedMps === 'number') {
    const err = validateParticipantSpeed(p.kind, p.speedMps)
    if (err) issues.push({ field: `${base}.speedMps`, message: err })
  }
  issues.push(...validateTrajectory(p.trajectory ?? [], `${base}.trajectory`))
  const triggerErr = validateParticipantTrigger(p.trigger)
  if (triggerErr) issues.push({ field: `${base}.trigger`, message: triggerErr })
  return issues
}

/** 每种参与者默认轨迹与触发条件（我方提议，见 A68）。 */
export function defaultParticipantConfig(
  kind: 'pedestrian' | 'cyclist',
): { speedMps: number; behavior: string; trajectory: Vec3[]; trigger: Record<string, unknown> } {
  if (kind === 'pedestrian') {
    return {
      speedMps: 1.2,
      behavior: 'crossing',
      trajectory: [{ x: 12, y: 3.5, z: 0 }, { x: -12, y: 3.5, z: 0 }],
      trigger: { type: 'time', atSeconds: 5 },
    }
  }
  return {
    speedMps: 3,
    behavior: 'cruise',
    trajectory: [{ x: 20, y: -3.5, z: 0 }, { x: -20, y: -3.5, z: 0 }],
    trigger: { type: 'time', atSeconds: 3 },
  }
}

/** 创建一个草稿参与者实体（默认 pose = 轨迹起点，朝向轨迹方向）。 */
export function createDraftParticipant(
  id: string,
  kind: 'pedestrian' | 'cyclist',
  model: string,
): ParticipantEntity {
  const cfg = defaultParticipantConfig(kind)
  const first = cfg.trajectory[0]
  const second = cfg.trajectory[1] ?? first
  const yaw = Math.atan2(second.y - first.y, second.x - first.x) * 180 / Math.PI
  return {
    id,
    kind,
    model,
    pose: { x: first.x, y: first.y, z: 0, yaw },
    speedMps: cfg.speedMps,
    behavior: cfg.behavior,
    trajectory: cfg.trajectory,
    trigger: cfg.trigger,
    loop: false,
  }
}

/** 校验行为枚举（A48）；通过返回 null。 */
export function validateVehicleBehavior(behavior: string): string | null {
  if (!(PARTICIPANT_BEHAVIORS as readonly string[]).includes(behavior)) {
    return `未知行为 ${behavior}`
  }
  return null
}

/**
 * 校验车辆位姿（字段级问题，字段路径如 "pose.x"）。
 * X/Y 须在场景编辑边界内（±100 m，A55）；偏航角 -180..180°。
 */
export function validateVehiclePose(
  x: unknown,
  y: unknown,
  yawDeg?: unknown,
): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  if (!isFiniteNumber(x) || (x as number) < -SCENE_BOUND_M || (x as number) > SCENE_BOUND_M) {
    issues.push({ field: 'pose.x', message: `must be between -${SCENE_BOUND_M} and ${SCENE_BOUND_M}` })
  }
  if (!isFiniteNumber(y) || (y as number) < -SCENE_BOUND_M || (y as number) > SCENE_BOUND_M) {
    issues.push({ field: 'pose.y', message: `must be between -${SCENE_BOUND_M} and ${SCENE_BOUND_M}` })
  }
  if (yawDeg !== undefined && (!isFiniteNumber(yawDeg) || (yawDeg as number) < -180 || (yawDeg as number) > 180)) {
    issues.push({ field: 'pose.yaw', message: 'must be between -180 and 180' })
  }
  return issues
}

/**
 * 新建草稿交通车辆（P08 添加车辆；只建数据对象，不碰运行状态与后端）。
 * 默认位姿在北行车道（x=15, y=3.5，朝向北 90°，见 A64）；调用方须先用
 * validateVehicleModel 校验模型。id 由调用方传入（store 的草稿序号）。
 */
export function createDraftVehicle(
  id: string,
  model: string,
  pose: { x: number; y: number; yawDeg?: number } = { x: 15, y: 3.5, yawDeg: 90 },
): ParticipantEntity {
  return {
    id,
    kind: 'vehicle',
    model,
    pose: { x: pose.x, y: pose.y, z: 0, yaw: pose.yawDeg ?? 90 },
    speedMps: 0,
    behavior: 'cruise',
    routeId: null,
  }
}

// ---------------------------------------------------------------------------
// 序列化
// ---------------------------------------------------------------------------

export function serializeSnapshot(snapshot: SceneSnapshot): string {
  return JSON.stringify(snapshot)
}

/** 反序列化：解析失败或校验不通过时抛错（错误信息含字段路径列表）。 */
export function deserializeSnapshot(raw: string): SceneSnapshot {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw) as unknown
  } catch (e) {
    throw new Error(`invalid snapshot JSON: ${e instanceof Error ? e.message : String(e)}`)
  }
  const issues = validateSnapshot(parsed)
  if (issues.length > 0) {
    throw new Error(
      `invalid snapshot: ${issues.map((i) => `${i.field}: ${i.message}`).join('; ')}`,
    )
  }
  return parsed as SceneSnapshot
}

// ---------------------------------------------------------------------------
// P06 草稿实体操作（只改前端工作草稿，不碰后端与实时运行状态）
// ---------------------------------------------------------------------------

/** 递归判断一个值（对象/数组/标量）里是否出现过目标实体 id。 */
function deepContainsId(value: unknown, entityId: string, depth = 0): boolean {
  if (depth > 6) return false
  if (value === entityId) return true
  if (Array.isArray(value)) return value.some((v) => deepContainsId(v, entityId, depth + 1))
  if (isRecord(value)) {
    return Object.values(value).some((v) => deepContainsId(v, entityId, depth + 1))
  }
  return false
}

/**
 * 收集与某实体关联、删除时应一并删除的其他实体 id（不含自身）。
 * - 挂载在该实体上的传感器（mountEntityId == id）；
 * - 仅被该实体引用的路线（routeId == route.id，且无其他实体引用它）；
 * - trigger/action 里出现过该实体 id 的事件。
 * 快照里没有对应物时返回 []（如 Demo 捕获的 routes/events 为空时）。
 */
export function collectAssociatedIds(snapshot: SceneSnapshot, entityId: string): string[] {
  const out = new Set<string>()
  for (const s of snapshot.sensors ?? []) {
    if (s.mountEntityId === entityId) out.add(s.id)
  }
  const routes = snapshot.routes ?? []
  for (const r of routes) {
    const referencedByOthers =
      (snapshot.egoVehicle.routeId === r.id && snapshot.egoVehicle.id !== entityId) ||
      (snapshot.traffic ?? []).some((p) => p.routeId === r.id && p.id !== entityId)
    const referencedByTarget =
      snapshot.egoVehicle.id === entityId
        ? snapshot.egoVehicle.routeId === r.id
        : (snapshot.traffic ?? []).some((p) => p.id === entityId && p.routeId === r.id)
    if (referencedByTarget && !referencedByOthers) out.add(r.id)
  }
  for (const e of snapshot.events ?? []) {
    if (deepContainsId(e.trigger, entityId) || deepContainsId(e.action, entityId)) out.add(e.id)
  }
  return [...out]
}

/**
 * P06 草稿覆盖层（快照空间；由工作站 store 把树节点 id 翻译过来）。
 * - deletedEntityIds：已删除的快照实体 id；
 * - trafficOrder：排好序的交通参与者 id 列表；
 * - sensorMounts：快照传感器 id → 挂载目标实体 id。
 * 显示名不在快照实体模型里（见 A50），不在此应用。
 */
export interface DraftOverlays {
  deletedEntityIds?: readonly string[]
  trafficOrder?: readonly string[]
  sensorMounts?: ReadonlyMap<string, string>
  /** P11：传感器参数/标定编辑（按快照传感器 id）。 */
  sensorEdits?: ReadonlyMap<string, SensorDraftEdit>
  /** P11：草稿新增的传感器（完整实体）。 */
  addedSensors?: readonly SensorEntity[]
  /** P12：重命名（按快照实体 id → 显示名；A50/A86）。 */
  names?: ReadonlyMap<string, string>
}

/**
 * 把草稿覆盖层应用到快照上，返回新快照（原快照不动）。
 * P06 只提供函数并测试；接入保存流程是 P12 的事（A49 同理）。
 */
export function applyDraftOverlays(snapshot: SceneSnapshot, overlays: DraftOverlays): SceneSnapshot {
  const clone: SceneSnapshot = JSON.parse(JSON.stringify(snapshot)) as SceneSnapshot
  const deleted = new Set(overlays.deletedEntityIds ?? [])
  if (deleted.size > 0) {
    clone.traffic = (clone.traffic ?? []).filter((p) => !deleted.has(p.id))
    clone.sensors = (clone.sensors ?? []).filter((s) => !deleted.has(s.id))
    clone.obstacles = (clone.obstacles ?? []).filter((o) => !deleted.has(o.id))
    clone.routes = (clone.routes ?? []).filter((r) => !deleted.has(r.id))
    clone.events = (clone.events ?? []).filter((e) => !deleted.has(e.id))
    // 清掉幸存实体对已删路线的引用。
    for (const p of clone.traffic ?? []) {
      if (p.routeId && deleted.has(p.routeId)) p.routeId = null
    }
    if (clone.egoVehicle.routeId && deleted.has(clone.egoVehicle.routeId)) {
      clone.egoVehicle.routeId = null
    }
  }
  const order = overlays.trafficOrder ?? []
  if (order.length > 0 && clone.traffic) {
    const rank = new Map(order.map((id, i) => [id, i]))
    clone.traffic = [...clone.traffic].sort((a, b) => {
      const ra = rank.get(a.id)
      const rb = rank.get(b.id)
      if (ra === undefined && rb === undefined) return 0
      if (ra === undefined) return 1
      if (rb === undefined) return -1
      return ra - rb
    })
  }
  const mounts = overlays.sensorMounts
  if (mounts && mounts.size > 0) {
    for (const s of clone.sensors ?? []) {
      const target = mounts.get(s.id)
      if (target !== undefined) s.mountEntityId = target
    }
  }
  // P11：传感器参数/标定编辑 + 草稿新增传感器（P12 保存时用）。
  const sensorEdits = overlays.sensorEdits
  if (sensorEdits && sensorEdits.size > 0) {
    for (const s of clone.sensors ?? []) {
      const edit = sensorEdits.get(s.id)
      if (!edit) continue
      if (edit.mountEntityId !== undefined) s.mountEntityId = edit.mountEntityId
      if (edit.position !== undefined) s.position = { ...(s.position ?? { x: 0, y: 0, z: 0 }), ...edit.position }
      if (edit.rotation !== undefined) s.rotation = { ...(s.rotation ?? {}), ...edit.rotation }
      if (edit.frequencyHz !== undefined) s.frequencyHz = edit.frequencyHz
      if (edit.fovDeg !== undefined) s.fovDeg = edit.fovDeg
      if (edit.rangeM !== undefined) s.rangeM = edit.rangeM
      if (edit.noiseSigma !== undefined) s.noiseSigma = edit.noiseSigma
      if (edit.calibration !== undefined) s.calibration = { ...(s.calibration ?? {}), ...edit.calibration }
    }
  }
  if (overlays.addedSensors && overlays.addedSensors.length > 0) {
    const ids = new Set((clone.sensors ?? []).map((s) => s.id))
    for (const s of overlays.addedSensors) {
      if (!ids.has(s.id)) {
        clone.sensors = [...(clone.sensors ?? []), JSON.parse(JSON.stringify(s)) as SensorEntity]
        ids.add(s.id)
      }
    }
  }
  // P12：重命名（显示名写进实体 name 字段；无对应实体时忽略）。
  const names = overlays.names
  if (names && names.size > 0) {
    const egoName = names.get(clone.egoVehicle.id)
    if (egoName !== undefined) clone.egoVehicle.name = egoName
    for (const p of clone.traffic ?? []) {
      const n = names.get(p.id)
      if (n !== undefined) p.name = n
    }
    for (const s of clone.sensors ?? []) {
      const n = names.get(s.id)
      if (n !== undefined) s.name = n
    }
    for (const o of clone.obstacles ?? []) {
      const n = names.get(o.id)
      if (n !== undefined) o.name = n
    }
  }
  return clone
}

/**
 * P12：车辆编辑补丁（与工作站 store 的 VehicleDraftEdit 同构；放这里
 * 避免 simulation 模型反向依赖 workstation store）。
 * 只含可改字段：模型、行为、路线引用、动力学参数。
 */
export interface VehiclePatch {
  model?: string
  behavior?: string
  routeId?: string | null
  dynamics?: DynamicsParams
}

/**
 * 把 P08 车辆编辑草稿应用到快照上（P12 保存时用）。
 * - 自车与实时交通车辆（traffic 中 kind === 'vehicle'）按 id 打补丁；
 * - 草稿新增车辆追加进 traffic（已存在或已删除的不重复追加）；
 * - 原快照不动。
 */
export function applyDraftVehicles(
  snapshot: SceneSnapshot,
  edits: ReadonlyMap<string, VehiclePatch>,
  addedVehicles: readonly ParticipantEntity[],
  deletedIds: ReadonlySet<string> = new Set(),
): SceneSnapshot {
  if (edits.size === 0 && addedVehicles.length === 0) return snapshot
  const clone: SceneSnapshot = JSON.parse(JSON.stringify(snapshot)) as SceneSnapshot
  // 自车：模型/行为/路线/动力学（动力学仅自车有效，A63）。
  const egoPatch = edits.get(clone.egoVehicle.id)
  if (egoPatch) {
    if (egoPatch.model !== undefined) clone.egoVehicle.model = egoPatch.model
    if (egoPatch.behavior !== undefined) clone.egoVehicle.behavior = egoPatch.behavior
    if (egoPatch.routeId !== undefined) clone.egoVehicle.routeId = egoPatch.routeId
    if (egoPatch.dynamics !== undefined) {
      clone.egoVehicle.dynamics = {
        ...(clone.egoVehicle.dynamics ?? {}), ...egoPatch.dynamics,
      } as DynamicsParams
    }
  }
  const traffic = clone.traffic ?? []
  for (const p of traffic) {
    if (p.kind !== 'vehicle') continue
    const patch = edits.get(p.id)
    if (!patch) continue
    if (patch.model !== undefined) p.model = patch.model
    if (patch.behavior !== undefined) p.behavior = patch.behavior
    if (patch.routeId !== undefined) p.routeId = patch.routeId
    // 动力学不适用：NPC 用运动学跟驰（A65），store 已拒绝 NPC 动力学补丁。
  }
  const ids = new Set(traffic.map((p) => p.id))
  for (const v of addedVehicles) {
    if (deletedIds.has(v.id) || ids.has(v.id)) continue
    const patch = edits.get(v.id)
    const merged: ParticipantEntity = JSON.parse(JSON.stringify(v)) as ParticipantEntity
    if (patch) {
      if (patch.model !== undefined) merged.model = patch.model
      if (patch.behavior !== undefined) merged.behavior = patch.behavior
      if (patch.routeId !== undefined) merged.routeId = patch.routeId
    }
    traffic.push(merged)
    ids.add(v.id)
  }
  clone.traffic = traffic
  return clone
}

/** P12：保存时合并全部草稿的输入（位姿 + 树覆盖层 + 车辆编辑）。 */
export interface SaveDraftInput {
  poses: ReadonlyMap<string, DraftPose>
  overlays: DraftOverlays
  vehicleEdits: ReadonlyMap<string, VehiclePatch>
  addedVehicles: readonly ParticipantEntity[]
}

/**
 * 把 P06–P11 的全部工作草稿合并进快照（P12 保存流程的唯一合成点）。
 * 顺序：位姿 → 树覆盖层（删除/排序/换挂/传感器/重命名）→ 车辆编辑
 * （新增车辆跳过已删 id）。原快照不动；返回新快照。
 */
export function mergeSaveDrafts(snapshot: SceneSnapshot, input: SaveDraftInput): SceneSnapshot {
  let out = applyDraftPoses(snapshot, input.poses)
  out = applyDraftOverlays(out, input.overlays)
  out = applyDraftVehicles(
    out,
    input.vehicleEdits,
    input.addedVehicles,
    new Set(input.overlays.deletedEntityIds ?? []),
  )
  return out
}

/**
 * 把草稿位姿覆盖层应用到快照上（P07 移动/旋转编辑；P12 保存时用）。
 * 只改 egoVehicle.pose 与 traffic[].pose；原快照不动；无对应实体时忽略。
 */
export function applyDraftPoses(
  snapshot: SceneSnapshot,
  poses: ReadonlyMap<string, DraftPose>,
): SceneSnapshot {
  if (poses.size === 0) return snapshot
  const clone: SceneSnapshot = JSON.parse(JSON.stringify(snapshot)) as SceneSnapshot
  const applyTo = (pose: Pose3D, draft: DraftPose): Pose3D => ({
    ...pose,
    x: draft.x,
    y: draft.y,
    ...(draft.yawDeg !== undefined ? { yaw: draft.yawDeg } : {}),
  })
  const egoPose = poses.get(clone.egoVehicle.id)
  if (egoPose) clone.egoVehicle.pose = applyTo(clone.egoVehicle.pose, egoPose)
  for (const p of clone.traffic ?? []) {
    const pose = poses.get(p.id)
    if (pose) p.pose = applyTo(p.pose, pose)
  }
  return clone
}

// ---------------------------------------------------------------------------
// 快照捕获与冻结
// ---------------------------------------------------------------------------

function newSceneId(): string {
  const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  return `scene-${Date.now()}-${Math.floor(Math.random() * 1e9)}`
}

function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === 'object') {
    for (const v of Object.values(value as Record<string, unknown>)) deepFreeze(v)
    Object.freeze(value)
  }
  return value
}

/** 深冻结一份快照（结构化克隆后逐层 Object.freeze），返回冻结副本。 */
export function freezeSnapshot(snapshot: SceneSnapshot): SceneSnapshot {
  const clone: SceneSnapshot =
    typeof structuredClone === 'function'
      ? structuredClone(snapshot)
      : (JSON.parse(JSON.stringify(snapshot)) as SceneSnapshot)
  return deepFreeze(clone)
}

function defaultSensorSuite(): SensorEntity[] {
  return [
    {
      id: 'sensor-camera-ego', type: 'camera', mountEntityId: 'ego',
      position: { x: 1.8, y: 0, z: 1.5 }, rotation: {},
      frequencyHz: 20, fovDeg: 90, rangeM: 100, noiseSigma: 0.3,
      supported: true, calibration: {},
    },
    {
      id: 'sensor-lidar-ego', type: 'lidar', mountEntityId: 'ego',
      position: { x: 0, y: 0, z: 1.8 }, rotation: {},
      frequencyHz: 10, fovDeg: 360, rangeM: 80, noiseSigma: 0.05,
      supported: true, calibration: { channels: 32 },
    },
    {
      id: 'sensor-radar-ego', type: 'radar', mountEntityId: 'ego',
      position: { x: 2.2, y: 0, z: 0.6 }, rotation: {},
      frequencyHz: 10, fovDeg: 60, rangeM: 100, noiseSigma: 0.1,
      supported: true, calibration: {},
    },
    {
      id: 'sensor-gnss-ego', type: 'gnss', mountEntityId: 'ego',
      position: { x: 0, y: 0, z: 1.5 }, rotation: {},
      frequencyHz: 10, fovDeg: null, rangeM: null, noiseSigma: 0.02,
      supported: true, calibration: {},
    },
  ]
}

/**
 * 从当前仿真/编辑状态捕获快照（P13 Run 绑定与 P12 保存用）。
 * - 有实时 RunState 时：自车位姿/速度与 NPC 列表取自真实运行状态；
 *   无运行时：自车在地图原点、交通为空（不编造 NPC）。
 * - 传感器为自车默认挂载套件（与后端 default_snapshot 一致）。
 * - routes/events/obstacles 为空：路线/触发器由 P09 编辑器填；
 *   捕获只保留编辑器/运行已提供的内容，不编造几何。
 * - P09：opts.draftTraffic（草稿行人/自行车，含轨迹与触发条件）
 *   追加进 traffic（P12 保存接线用）；实时参与者不单独捕获，
 *   它们是草稿配置在运行中的回显。
 * 返回深冻结的快照（不可变，Run 绑定用）。
 */
export function captureSnapshot(
  edit: SceneEditState,
  live: RunState | null = null,
  opts: { createdBy?: string; sceneId?: string; draftTraffic?: ParticipantEntity[] } = {},
): SceneSnapshot {
  const ego = live?.ego
  const snapshot: SceneSnapshot = {
    schemaVersion: SCHEMA_VERSION,
    sceneId: opts.sceneId ?? newSceneId(),
    map: { mapId: edit.mapId, name: edit.mapId },
    coordinateSystem: { type: 'ENU', origin: { x: 0, y: 0, z: 0 }, unit: 'm', yawConvention: 'ccw-from-east' },
    egoVehicle: {
      id: 'ego',
      role: 'ego',
      model: 'vehicle.tesla.model3',
      pose: {
        x: ego?.x ?? 0,
        y: ego?.y ?? 0,
        z: 0,
        yaw: ego?.yaw ?? 0,
      },
      speedMps: ego?.speed ?? 0,
      dynamics: { massKg: 1500, wheelbaseM: 2.8 },
      behavior: 'cruise',
      routeId: null,
    },
    traffic: [
      ...(live?.npcs ?? []).map((npc) => ({
        id: npc.id,
        kind: 'vehicle' as const,
        model: npc.type,
        pose: { x: npc.x, y: npc.y, z: 0, yaw: npc.yaw },
        speedMps: npc.speed,
        behavior: 'cruise',
        routeId: null,
      })),
      // P09：草稿参与者（行人/自行车）随快照一起保存（P12 接线用）。
      ...((opts.draftTraffic ?? []).map((p) => ({
        id: p.id,
        kind: p.kind,
        model: p.model,
        pose: p.pose,
        speedMps: p.speedMps,
        behavior: p.behavior,
        routeId: p.routeId ?? null,
        trajectory: p.trajectory,
        trigger: p.trigger,
        loop: p.loop,
      })) as ParticipantEntity[]),
    ],
    sensors: defaultSensorSuite(),
    environment: {
      weather: edit.environment.weather,
      roadFriction: edit.environment.friction,
      timeOfDay: edit.environment.timeOfDay,
      // P10：雨/雾/雪独立量值（A75，旧的 weather→0.7 自动派生已取消，
      // 只在编辑态缺失时保留旧派生作回退）；道路状态/时刻/光照进快照。
      rain: edit.environment.rain ?? (edit.environment.weather === 'rain' ? 0.7 : 0),
      fog: edit.environment.fog ?? (edit.environment.weather === 'fog' ? 0.7 : 0),
      snow: edit.environment.snow ?? 0,
      roadState: edit.environment.roadState ?? 'dry',
      clockTime: edit.environment.clockTime ?? null,
      lighting: edit.environment.lighting ?? null,
    },
    obstacles: [],
    routes: [],
    events: [],
    metadata: {
      name: edit.name,
      tags: ['workstation'],
      createdBy: opts.createdBy ?? 'user',
      createdAt: new Date().toISOString(),
      source: 'workstation-capture',
    },
  }
  return freezeSnapshot(snapshot)
}
