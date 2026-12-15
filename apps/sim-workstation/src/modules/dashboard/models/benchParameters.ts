import type { ManagedResource } from '../../../api'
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

export type ParameterSource = '官方规格' | '用户填写' | '经验估计' | '引擎回读' | '未标注'
export type ParameterEffect = '运行时直接生效' | '换资产生效' | '模型层生效' | '只读核验'
interface Parameter { label: string; value: string | number; unit: string; range: string; fallback: string | number
  source: ParameterSource; effect: ParameterEffect }

export function parameters(version: ScenarioVersion | undefined, slot: string, asset?: ManagedResource) {
  const { scene, ego, environment, native } = sceneInfo(version)
  const result: Parameter[] = []
  function add(label: string, value: unknown, unit: string, range = '只读', fallback: string | number = '沿用快照',
    source: ParameterSource = asset ? '用户填写' : native ? '引擎回读' : '未标注',
    effect: ParameterEffect = range === '只读' ? '只读核验'
      : /轴距|轮距|尺寸/.test(label) ? '换资产生效'
      : slot === 'environments' || slot === 'sensors' ? '模型层生效' : '运行时直接生效') {
    result.push({ label, value: typeof value === 'number' || typeof value === 'string' ? value : '未提供', unit, range, fallback, source, effect })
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
      for (const item of scene.nativeSensors) {
        const sensor = fields(item), attrs = fields(sensor.attributes)
        const keys = [['sensor_tick', '采样间隔', 's'], ['range', '量程', 'm'], ['fov', '视场角', '°'],
          ['image_size_x', '图像宽度', 'px'], ['image_size_y', '图像高度', 'px']]
        for (const [key, label, unit] of keys) {
          if (key in attrs) add(sensor.kind + ' #' + sensor.sensorId + ' · ' + label, attrs[key], unit)
        }
      }
    } else {
      const sensors = asset ? [asset.config] : Array.isArray(scene.sensors) ? scene.sensors : []
      for (const item of sensors) {
        const row = fields(item), kind = (asset ? row.sensorType : row.type) as SensorEntity['type']
        if (!SENSOR_TYPES.includes(kind)) continue
        const defaults = fields(createDraftSensor(kind, 0))
        for (const { label, key, min, max, unit } of sensorSceneParams(kind)) {
          add((row.name || row.id || kind) + ' · ' + label, row[key], unit, '[' + min + ', ' + max + ']',
            asset ? '无默认' : String(defaults[key] ?? '无默认'))
        }
      }
    }
  }
  return result
}
