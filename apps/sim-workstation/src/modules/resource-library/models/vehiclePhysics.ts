import type { ManagedResource } from '../contracts/index'

type Fields = Record<string, unknown>
const positions = ['FL', 'FR', 'RL', 'RR'] as const

function fields(value: unknown): Fields {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Fields : {}
}

/** Only the current and retained resource versions, never inferred from a scene or another car. */
export function physicsVersions(resource: ManagedResource) {
  if (resource.type !== 'vehicle') return []
  const versions = [{ version: resource.version, config: resource.config }]
  for (const item of resource.history) {
    const { version, config } = item
    if (typeof version === 'number' && Number.isSafeInteger(version) && version > 0 && version < resource.version
        && fields(config).physicsProfile && !versions.some(entry => entry.version === version)) {
      versions.push({ version, config: fields(config) })
    }
  }
  return versions.some(entry => entry.config.physicsProfile != null) ? versions : []
}

function number(value: unknown, unit = '') {
  return typeof value === 'number' && Number.isFinite(value)
    ? String(Number(value.toPrecision(7))) + unit : '缺测'
}

function flag(value: unknown) {
  return value === true ? '启用' : value === false ? '关闭' : '缺测'
}

function text(value: unknown) {
  return typeof value === 'string' && value.trim() ? value : '未提供'
}

/** Projection only. The server checks the original document, units, wheel identities and digest. */
export function physicsSummary(value: unknown) {
  const profile = fields(value)
  const source = fields(profile.source)
  const native = source.kind === 'carla-native'
  if (profile.schemaVersion !== 'aw-hil.vehicle-physics/1' || (!native && source.kind !== 'reference')) return null
  const center = fields(native ? profile.centerOfMassSettingM : profile.centerOfMassM)
  const dimensions = [
    ['质量', number(profile.massKg, ' kg')],
    [native ? '轴距（轮心几何估算）' : '参考轴距', number(profile.wheelbaseM, ' m')],
    [native ? '重心设置（车体坐标）' : '参考重心（后轴中心地面投影为原点）',
      ['x', 'y', 'z'].map(axis => axis.toUpperCase() + ' ' + number(center[axis], ' m')).join(' · ')],
  ]
  const provenance = native ? [
    ['模拟器', 'CARLA ' + text(source.engineVersion)],
    ['采集时间', text(source.observedAt)],
    ['采集帧范围', [source.frameStart, source.frameEnd].map(value => Number.isSafeInteger(value) ? value : '缺测').join(' – ')],
    ['世界 ID', text(source.worldId)],
    ['车辆 ID', Number.isSafeInteger(source.actorId) ? String(source.actorId) : '缺测'],
    ['网关 ID', text(source.gatewayId)],
  ] : [
    ['文件编号', text(source.documentId)],
    ['车辆版本', text(source.vehicleVersion)],
    ['载荷工况', text(source.loadCase)],
    ['前轴载荷', number(source.frontAxleLoadKg, ' kg')],
    ['后轴载荷', number(source.rearAxleLoadKg, ' kg')],
    ['轮胎规格', text(source.tireSpec)],
    ['胎压', number(source.tirePressureKPa, ' kPa')],
    ['胎温', number(source.tireTemperatureC, ' °C')],
    ['车身稳定控制（ESC）', flag(source.escEnabled)],
    ['制动系统', text(source.brakeSystem)],
    ['转向系统', text(source.steeringSystem)],
    ['驱动标定编号', text(source.driveCalibrationId)],
  ]
  const wheels = Array.isArray(profile.wheels) ? profile.wheels.map(fields) : []
  function row(label: string, field: string, format: (value: unknown) => string = number) {
    return { label, ...Object.fromEntries(positions.map(position => {
      const matches = wheels.filter(wheel => wheel.position === position)
      return [position, matches.length === 1 ? format(matches[0][field]) : '缺测']
    })) }
  }
  const wheelRows = [
    ...(native ? [row('CARLA 车轮索引', 'wheelIndex')] : []),
    row('半径 (m)', 'radiusM'), row('胎宽 (m)', 'widthM'),
    row('轮胎摩擦倍率', 'frictionMultiplier', value => !native && value === null ? '不适用' : number(value)),
    row('最大制动力矩 (N·m)', 'maxBrakeTorqueNm'), row('最大驻车制动力矩 (N·m)', 'maxHandbrakeTorqueNm'),
    row('最大转角 (°)', 'maxSteerAngleDeg'),
    row('转向', 'steeringEnabled', flag), row('行车制动', 'brakeEnabled', flag),
    row('驻车制动', 'handbrakeEnabled', flag), row('防抱死制动（ABS）', 'absEnabled', flag),
    row('牵引力控制', 'tractionControlEnabled', flag),
  ]
  return { native, dimensions, wheelRows, blueprint: text(source.blueprintId), provenance,
    sha256: text(profile.sha256), documentSha256: text(source.documentSha256) }
}
