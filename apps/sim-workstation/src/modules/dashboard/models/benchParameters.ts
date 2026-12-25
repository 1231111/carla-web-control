import type { ManagedResource } from '../../resource-library/contracts/index'
import { readMass } from '../../resource-library/nativeMass'
import { DYNAMICS_DEFAULTS, DYNAMICS_RANGES, ENVIRONMENT_DRAFT_DEFAULTS, SENSOR_TYPES, createDraftSensor,
  sensorSceneParams, type ScenarioVersion, type SensorEntity } from '../../simulation/models/scene'

const fields = (item: unknown): Record<string, unknown> =>
  item && typeof item === 'object' && !Array.isArray(item) ? item as Record<string, unknown> : {}

export function sceneInfo(version?: ScenarioVersion) {
  const scene = fields(version?.snapshot)
  const native = scene.schemaVersion === 'carla-native-bind-existing/1.0'
  const map = fields(scene.map)
  return { scene, native, digest: map.opendriveSha256,
    ego: fields(native ? scene.ego : scene.egoVehicle),
    environment: fields(native ? scene.nativeWeather : scene.environment) }
}

const sensorTypeNames: Record<string, string> = {
  camera: '相机', lidar: '激光雷达', radar: '毫米波雷达',
  gnss: '卫星定位', imu: '惯性测量', ultrasonic: '超声波雷达',
}
const unitNames: Record<string, string> = { Hz: '帧/秒', px: '像素', s: '秒', m: '米', kg: '千克' }

export type ParameterSource = '官方规格' | '用户填写' | '经验估计' | '引擎回读' | '未标注'
export type ParameterEffect = '运行时直接生效' | '换资产生效' | '模型层生效' | '只读核验'
export interface Parameter { label: string; value: string | number; unit: string; range: string; fallback: string | number
  source: ParameterSource; effect: ParameterEffect
  /** 可编辑传感器参数：kind + 覆盖键 + 数值与范围，弹窗直接改并应用到引擎。 */
  sensorKind?: string; sensorKey?: 'frequencyHz' | 'fovDeg' | 'rangeM' | 'noiseSigma'
  numeric?: number; min?: number; max?: number; step?: number }

export function parameters(version: ScenarioVersion | undefined, slot: string, asset?: ManagedResource) {
  const { scene, ego, environment, native } = sceneInfo(version)
  const result: Parameter[] = []
  function add(label: string, value: unknown, unit: string, range = '只读', fallback: string | number = '沿用快照',
    source: ParameterSource = asset ? '用户填写' : native ? '引擎回读' : '未标注',
    effect: ParameterEffect = range === '只读' ? '只读核验'
      : /轴距|轮距|尺寸/.test(label) ? '换资产生效'
      : slot === 'environments' || slot === 'sensors' ? '模型层生效' : '运行时直接生效') {
    result.push({ label, value: typeof value === 'number' || typeof value === 'string' ? value : '未提供', unit: unitNames[unit] ?? unit, range, fallback, source, effect })
  }
  if (slot === 'vehicles') {
    const mass = readMass(asset?.config)
    if (mass) {
      add('试验质量', mass.massKg, 'kg', '(0, 10000]', String(fields(ego.physics).massKg ?? '沿用车辆回读'))
      add('参数来源', mass.source, '—')
      return result
    }
    const physics = fields(asset ? asset.config.physicsProfile : native ? ego.physics : ego.dynamics)
    if (native && !asset) {
      add('原生质量', physics.massKg, 'kg')
    } else if (Object.keys(physics).length) {
      for (const key of ['massKg', 'wheelbaseM'] as const) {
        const rule = DYNAMICS_RANGES[key]
        add(rule.label, physics[key], rule.unit, '(' + rule.min + ', ' + rule.max + ']', asset ? '无默认' : DYNAMICS_DEFAULTS[key])
      }
    }
  } else if (slot === 'environments') {
    if (native && !asset) {
      add('降水', environment.precipitation, '%')
      add('雾浓度', environment.fog_density, '%')
      add('太阳高度角', environment.sun_altitude_angle, '°')
    } else if (version || asset) {
      add('路面附着设定', asset ? asset.config.friction : environment.roadFriction, '无量纲', '[0.1, 0.9]',
        asset ? '无默认' : ENVIRONMENT_DRAFT_DEFAULTS.friction)
    }
  } else if (slot === 'sensors') {
    if (native && !asset && Array.isArray(scene.nativeSensors)) {
      const counts: Record<string, number> = {}
      for (const item of scene.nativeSensors) {
        const sensor = fields(item), attrs = fields(sensor.attributes)
        const kindName = sensorTypeNames[String(sensor.kind)] ?? '传感器'
        counts[kindName] = (counts[kindName] ?? 0) + 1
        const kind = String(sensor.kind)
        const editable: [string, string, string, Parameter['sensorKey'], number, number, number][] = [
          ['sensor_tick', '帧率', 'Hz', 'frequencyHz', 0.1, 200, 1],
          ['range', '量程', 'm', 'rangeM', 0.1, 500, 1],
          ['fov', '视场角', '°', 'fovDeg', 1, 360, 1],
          ['horizontal_fov', '视场角', '°', 'fovDeg', 1, 360, 1],
          ['rotation_frequency', '帧率', 'Hz', 'frequencyHz', 0.1, 200, 1],
          ['noise_stddev', '噪声 σ', 'm', 'noiseSigma', 0, 5, 0.01],
        ]
        const done = new Set<string>()
        for (const [key, label, unit, sensorKey, min, max, step] of editable) {
          if (!(key in attrs) || done.has(sensorKey!)) continue
          done.add(sensorKey!)
          const raw = Number(attrs[key])
          const numeric = sensorKey === 'frequencyHz' && key === 'sensor_tick' && raw > 0 ? 1 / raw : raw
          add(kindName + '（第 ' + counts[kindName] + ' 路）· ' + label,
            Math.round(numeric * 100) / 100, unit, '[' + min + ', ' + max + ']', '沿用快照', '引擎回读', '运行时直接生效')
          Object.assign(result[result.length - 1],
            { sensorKind: kind, sensorKey, numeric: Math.round(numeric * 100) / 100, min, max, step })
        }
        for (const [key, label] of [['image_size_x', '图像宽度'], ['image_size_y', '图像高度']] as const) {
          if (key in attrs) add(kindName + '（第 ' + counts[kindName] + ' 路）· ' + label, attrs[key], 'px')
        }
      }
    } else {
      const sensors = asset ? [asset.config] : Array.isArray(scene.sensors) ? scene.sensors : []
      const counts: Record<string, number> = {}
      for (const item of sensors) {
        const row = fields(item), kind = (asset ? row.sensorType : row.type) as SensorEntity['type']
        if (!SENSOR_TYPES.includes(kind)) continue
        const kindName = sensorTypeNames[kind] ?? '传感器'
        counts[kindName] = (counts[kindName] ?? 0) + 1
        const shown = typeof row.name === 'string' && /[\u4e00-\u9fff]/.test(row.name)
          ? row.name : kindName + '（第 ' + counts[kindName] + ' 路）'
        const defaults = fields(createDraftSensor(kind, 0))
        for (const { label, key, min, max, unit, step } of sensorSceneParams(kind)) {
          add(shown + ' · ' + label, row[key], unit, '[' + min + ', ' + max + ']',
            asset ? '无默认' : String(defaults[key] ?? '无默认'), asset ? '用户填写' : '未标注', '运行时直接生效')
          if (typeof row[key] === 'number') Object.assign(result[result.length - 1],
            { sensorKind: kind, sensorKey: key, numeric: row[key] as number, min, max, step })
        }
      }
    }
  }
  return result
}
