/** Algorithm input injection only. The native stream and its identity stay unchanged. */
const schemaVersion = 'aw-hil.sensor-fault/1'
export const faultLabels = {
  failure: '失灵', drop: '丢帧', range: '量程衰减', occlusion: '前向遮挡',
  delay: '延迟交付', freeze: '测量冻结', distortion: '距离畸变', soiling: '表面脏污',
} as const
export const sensorLabels = { lidar: '激光雷达', radar: '毫米波雷达' } as const
type Kind = keyof typeof sensorLabels
type Effect = keyof typeof faultLabels
export interface FaultDraft {
  kind: Kind | ''
  effect: Effect | ''
  startStep: number | ''
  length: number | ''
  maxRangeM: number | ''
  halfAngleDeg: number | ''
  delayMs: number | ''
  rangeScale: number | ''
  transmission: number | ''
}
export const blankFault = (): FaultDraft =>
  ({ kind: '', effect: '', startStep: 1, length: 1, maxRangeM: '', halfAngleDeg: '',
    delayMs: '', rangeScale: '', transmission: '' })
const parameter: Record<Effect, keyof FaultDraft | null> = {
  failure: null, drop: null, range: 'maxRangeM', occlusion: 'halfAngleDeg',
  delay: 'delayMs', freeze: null, distortion: 'rangeScale', soiling: 'transmission',
}
export type SensorFault = {
  schemaVersion: typeof schemaVersion
  kind: Kind
  startStep: number
  length: number
} & ({ effect: 'failure' | 'drop' | 'freeze' }
  | { effect: 'range'; maxRangeM: number }
  | { effect: 'occlusion'; halfAngleDeg: number }
  | { effect: 'delay'; delayMs: number }
  | { effect: 'distortion'; rangeScale: number }
  | { effect: 'soiling'; kind: 'lidar'; transmission: number })

export function readFault(value: unknown): SensorFault {
  const item = value as Record<string, unknown> | null
  if (!item || typeof item !== 'object' || Array.isArray(item) || item.schemaVersion !== schemaVersion
      || typeof item.effect !== 'string' || !Object.prototype.hasOwnProperty.call(faultLabels, item.effect)
      || Object.keys(item).length !== (parameter[item.effect as Effect] ? 6 : 5)) {
    throw new Error('传感器故障版本、类型或字段不受支持')
  }
  if (item.kind !== 'lidar' && item.kind !== 'radar') throw new Error('请选择激光雷达或毫米波雷达')
  const { startStep, length } = item
  if (typeof startStep !== 'number' || !Number.isInteger(startStep) || startStep < 1 || startStep > 239) {
    throw new Error('故障起始步必须为 1–239 的整数')
  }
  if (typeof length !== 'number' || !Number.isInteger(length) || length < 1 || length > 240 - startStep) {
    throw new Error('故障持续步数必须为正整数，末步不可超过 239')
  }
  if (item.effect === 'range') {
    if (typeof item.maxRangeM !== 'number' || !(item.maxRangeM > 0 && item.maxRangeM <= 1000)) {
      throw new Error('请填写有效的量程上限，范围 (0, 1000] m')
    }
  } else if (item.effect === 'occlusion') {
    if (typeof item.halfAngleDeg !== 'number' || !(item.halfAngleDeg > 0 && item.halfAngleDeg <= 180)) {
      throw new Error('请填写有效的前向遮挡半角，范围 (0, 180]°')
    }
  } else if (item.effect === 'delay') {
    if (typeof item.delayMs !== 'number' || !Number.isInteger(item.delayMs) || item.delayMs < 1 || item.delayMs > 40) {
      throw new Error('交付延迟必须为 1–40 ms 的整数')
    }
  } else if (item.effect === 'freeze') {
    if (startStep < 2) throw new Error('冻结需要前一步的测量内容，起始步必须 ≥2')
  } else if (item.effect === 'distortion') {
    if (typeof item.rangeScale !== 'number' || !(item.rangeScale >= 0.5 && item.rangeScale <= 1.5) || item.rangeScale === 1) {
      throw new Error('径向距离倍率必须在 [0.5, 1.5] 之间且不能为 1')
    }
  } else if (item.effect === 'soiling') {
    if (item.kind !== 'lidar') throw new Error('合成表面脏污仅支持激光雷达')
    if (typeof item.transmission !== 'number' || !(item.transmission >= 0 && item.transmission < 1)) {
      throw new Error('反射强度保留比例必须在 [0, 1) 之间')
    }
  } else if (length !== 1) throw new Error('失灵和丢帧仅可持续 1 步，触发后全制动锁停')
  return value as SensorFault
}

export function draftFault(draft: FaultDraft) {
  const { kind, effect, startStep, length } = draft
  if (effect === '') return undefined
  const key = parameter[effect]
  const extra = key ? { [key]: draft[key] } : {}
  return readFault({ schemaVersion, kind, effect, startStep, length, ...extra })
}

export function describeFault(value: unknown) {
  if (value === undefined) return '未启用'
  const plan = readFault(value)
  const detail = plan.effect === 'range' ? '上限 ' + plan.maxRangeM + ' m'
    : plan.effect === 'occlusion' ? '前方 ±' + plan.halfAngleDeg + '°'
    : plan.effect === 'delay' ? '整组输入延后 ' + plan.delayMs + ' ms，截止时间不变'
    : plan.effect === 'freeze' ? '保持冻结前一步的测量，使用当前步观测时钟'
    : plan.effect === 'distortion' ? '径向距离 × ' + plan.rangeScale
    : plan.effect === 'soiling' ? '全视场反射强度 × ' + plan.transmission
    : '触发全制动锁停'
  return sensorLabels[plan.kind] + ' · ' + faultLabels[plan.effect] + ' · 第 ' + plan.startStep + ' 步起，持续 '
    + plan.length + ' 步 · ' + detail
}

export function faultChannel(rows: unknown, kind: Kind, parentId: unknown) {
  if (!Array.isArray(rows) || typeof parentId !== 'number' || !Number.isSafeInteger(parentId) || parentId <= 0) return
  const matches = rows.filter(row => row?.kind === kind)
  const row = matches[0]
  if (matches.length === 1 && row.parentId === parentId && Number.isSafeInteger(row.sensorId) && row.sensorId > 0
      && Number.isSafeInteger(row.generation) && row.generation >= 0) {
    return { kind, sensorId: row.sensorId, parentId, generation: row.generation }
  }
}
