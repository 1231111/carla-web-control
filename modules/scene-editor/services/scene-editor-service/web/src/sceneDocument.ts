/** SceneDocument/1 codecs: domain data only, no renderer or transport objects. */
import type { ActorKind } from './assetTypes'
import { validateDynamicsProfileRef, type DynamicsProfileRef } from './vehicleDynamics'
import type { FrictionSegment, RoadParameters, RoadReference } from './roads'
import { validateEnvironmentConsistency, validateStandardEnvironment, type StandardEnvironment } from './standardEnvironment'
import { normalizeSceneScript, validateScriptLinks, type SceneScript } from './sceneScript'

export const SCENE_CONTRACT = 'aw-hil.scene-document/1' as const
export type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue }
export interface ScenePoint { x: number; y: number; z: number }
export interface ScenePose extends ScenePoint { yawDeg: number }
export type ActorRole = 'ego' | 'traffic' | 'static'
export type BehaviorAction = 'follow' | 'cut-in' | 'cross' | 'wrong-way' | 'run-red-light' | 'set-speed' | 'stop'
export type TriggerType = 'distance' | 'time' | 'speed'
export interface SceneTrigger { type: TriggerType; value: number; targetId?: string; comparison: 'at-least' | 'at-most' }
export interface SceneBehavior { action: BehaviorAction; trigger: SceneTrigger; targetId?: string; speedMps?: number }
export interface SceneActor {
  id: string; role: ActorRole; kind: ActorKind; name: string; assetId: string; assetVersion: number; blueprintId?: string | null
  dynamicsProfile?: DynamicsProfileRef
  assetDigest?: string; evaluationRefs?: string[]
  nativeBinding?: { schemaVersion: 'aw-hil.native-actor-binding/1'; nativeActorId: number; worldId: string; nativeMapName: string; opendriveSha256: string }
  pose: ScenePose; speedMps: number; route: ScenePoint[]; behaviors: SceneBehavior[]
}
export interface SceneOpenScenarioEnvironment {
  source: string; dateTime: string
  cloudState: 'skyOff' | 'free' | 'cloudy' | 'overcast' | 'rainy'
  /** azimuth/elevation in radians; intensity is illuminance in lux. */
  sun: { azimuthRad: number; elevationRad: number; intensity: number }
  fogVisualRangeM: number
  /** Dimensionless OpenSCENARIO scale, distinct from roadMu; covered by source evidence. */
  roadFrictionScaleFactor: number
}
export interface SceneEnvironment {
  weather: 'clear' | 'cloudy' | 'rain' | 'snow' | 'fog' | 'dust' | 'night' | 'dawn' | 'dusk'
  timeOfDay?: 'day' | 'night' | 'dawn' | 'dusk' | 'morning' | 'afternoon' | 'evening'
  clockTime?: string; rain?: number; snow?: number; fog?: number
  roadState?: 'dry' | 'wet' | 'standing-water' | 'snow-covered' | 'icy'; lighting?: 'day' | 'dusk' | 'night'
  openScenario?: SceneOpenScenarioEnvironment
  nativeWeather?: { source: string; targetCarlaVersion: '1.0' | '0.9.16'; parameters: Record<string, number> }
  standardDefinition?: StandardEnvironment
}
export interface SceneProvenance { source: string; sourceSha256?: string; tool?: string; toolVersion?: string }
export interface SceneCoordinates { type: 'ENU'; unit: 'm'; yawConvention: 'ccw-from-east'; yawUnit: 'deg'; speedUnit: 'm/s'; timeUnit: 's' }
export type SceneRoadReference = RoadReference | {
  schemaVersion: 'aw-hil.road-reference/1'; source: 'carla-map'; mapName: string
  roadMu: number; segments: FrictionSegment[]; fileSha256?: undefined; sourceFileId?: undefined; parameters?: undefined
}
export interface SceneDocument {
  schemaVersion: typeof SCENE_CONTRACT; name: string; description?: string; coordinateSystem: SceneCoordinates
  road: SceneRoadReference; actors: SceneActor[]; environment: SceneEnvironment; durationS: number; provenance: SceneProvenance
  script?: SceneScript
}
export interface SceneDraft extends Omit<SceneDocument, 'road'> { road: SceneRoadReference | null }
export interface SceneIssue { field: string; message: string }
export class SceneValidationError extends Error {
  constructor(public issues: SceneIssue[]) { super(issues.map(i => `${i.field}：${i.message}`).join('；')); this.name = 'SceneValidationError' }
}
export const SCENE_COORDINATES: SceneCoordinates = { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' }
export function cloneSceneValue<T>(value: T): T {
  if (Array.isArray(value)) return value.map(item => cloneSceneValue(item)) as T
  if (value !== null && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, cloneSceneValue(item)])) as T
  return value
}
export function sameSceneValue(left: unknown, right: unknown): boolean {
  if (Object.is(left, right) || typeof left === 'number' && typeof right === 'number' && left === right) return true
  if (Array.isArray(left) || Array.isArray(right)) return Array.isArray(left) && Array.isArray(right) && left.length === right.length && left.every((v, i) => sameSceneValue(v, right[i]))
  if (!isSceneRecord(left) || !isSceneRecord(right)) return false
  const keys = Object.keys(left)
  return keys.length === Object.keys(right).length && keys.every(key => Object.prototype.hasOwnProperty.call(right, key) && sameSceneValue(left[key], right[key]))
}
export function isSceneRecord(value: unknown): value is Record<string, unknown> { return value !== null && typeof value === 'object' && !Array.isArray(value) }
function check(condition: unknown, field: string, message: string): asserts condition { if (!condition) throw new SceneValidationError([{ field, message }]) }
function row(value: unknown, allowed: string[], field: string) {
  check(isSceneRecord(value), field, '须为对象')
  check(Object.keys(value).every(key => allowed.includes(key)), field, '包含不支持的字段')
  return value
}
function text(value: unknown, field: string, max = 256, empty = false): string {
  check(typeof value === 'string' && [...value].length <= max && (empty || /\S/u.test(value)) && !/\p{Surrogate}/u.test(value), field, '须提供有效文字，长度不能超限')
  return value
}
function number(value: unknown, field: string, min: number, max: number): number {
  check(typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max, field, '数值须有限且在允许范围内')
  return value
}
function choice<T extends string>(value: unknown, choices: readonly T[], field: string): T {
  check(typeof value === 'string' && choices.some(candidate => candidate === value), field, '不支持此值')
  return value as T
}
function identifier(value: unknown, field: string): string {
  check(typeof value === 'string' && /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(value), field, '编号格式无效')
  return value
}
function sha(value: unknown, field: string): string { check(typeof value === 'string' && /^[0-9a-f]{64}$/.test(value), field, '须为64位小写摘要'); return value }
function list(value: unknown, max: number, field: string): unknown[] { check(Array.isArray(value) && value.length <= max, field, '须为未超限列表'); return value }
const present = (value: unknown) => value !== null && value !== undefined
export function normalizePoint(value: unknown, field = 'point'): ScenePoint {
  const v = row(value, ['x', 'y', 'z'], field)
  return { x: number(v.x, field + '.x', -1e6, 1e6), y: number(v.y, field + '.y', -1e6, 1e6), z: number(v.z === undefined ? 0 : v.z, field + '.z', -1e6, 1e6) }
}
export function normalizePose(value: unknown, field = 'pose'): ScenePose {
  const v = row(value, ['x', 'y', 'z', 'yawDeg'], field)
  check(typeof v.yawDeg === 'number' && Number.isFinite(v.yawDeg) && v.yawDeg >= -180 && v.yawDeg <= 180, field + '.yawDeg', '航向无效，须为-180至180度')
  return { ...normalizePoint({ x: v.x, y: v.y, ...(v.z === undefined ? {} : { z: v.z }) }, field), yawDeg: v.yawDeg }
}
function normalizeParameters(value: unknown): RoadParameters {
  const p = row(value, ['template', 'lengthM', 'radiusM', 'approachLengthM', 'lanesPerDirection', 'laneWidthM', 'shoulderWidthM', 'sidewalkWidthM', 'marking', 'signals'], 'road.parameters')
  const result: RoadParameters = { template: choice(p.template, ['straight', 'curve', 'cross', 't-junction', 'roundabout', 'merge'], 'road.parameters.template'),
    lanesPerDirection: number(p.lanesPerDirection, 'road.parameters.lanesPerDirection', 1, 3), laneWidthM: number(p.laneWidthM, 'road.parameters.laneWidthM', 2.5, 5),
    signals: list(p.signals === undefined ? [] : p.signals, 256, 'road.parameters.signals').map((s, i) => normalizePose(s, `road.parameters.signals.${i}`)) }
  check(Number.isInteger(result.lanesPerDirection), 'road.parameters.lanesPerDirection', '须为整数')
  if (present(p.lengthM)) result.lengthM = number(p.lengthM, 'road.parameters.lengthM', 20, 2000)
  if (present(p.radiusM)) result.radiusM = number(p.radiusM, 'road.parameters.radiusM', 30, 1000)
  if (present(p.approachLengthM)) result.approachLengthM = number(p.approachLengthM, 'road.parameters.approachLengthM', 20, 500)
  if (present(p.shoulderWidthM)) result.shoulderWidthM = number(p.shoulderWidthM, 'road.parameters.shoulderWidthM', 0, 10)
  if (present(p.sidewalkWidthM)) result.sidewalkWidthM = number(p.sidewalkWidthM, 'road.parameters.sidewalkWidthM', 0, 10)
  if (present(p.marking)) result.marking = choice(p.marking, ['solid', 'broken', 'none'] as const, 'road.parameters.marking')
  check(!['straight', 'curve', 'merge'].includes(result.template) || result.lengthM !== undefined, 'road.parameters.lengthM', '此模板缺少长度')
  check(!['curve', 'roundabout'].includes(result.template) || result.radiusM !== undefined, 'road.parameters.radiusM', '此模板缺少半径')
  check(!['cross', 't-junction', 'roundabout'].includes(result.template) || result.approachLengthM !== undefined, 'road.parameters.approachLengthM', '此模板缺少进口长度')
  check(result.template !== 'curve' || result.lengthM === undefined || result.radiusM === undefined || result.lengthM <= Math.PI * result.radiusM, 'road.parameters', '弯路转角超过180度')
  return result
}
export function normalizeRoad(value: unknown): SceneRoadReference {
  const v = row(value, ['schemaVersion', 'source', 'mapName', 'fileSha256', 'sourceFileId', 'parameters', 'roadMu', 'segments'], 'road')
  check(v.schemaVersion === undefined || v.schemaVersion === 'aw-hil.road-reference/1', 'road.schemaVersion', '道路契约版本无效')
  const roadMu = number(v.roadMu, 'road.roadMu', .1, .9), ends = new Map<string, number>()
  const segments = list(v.segments === undefined ? [] : v.segments, 4096, 'road.segments').map((item, i): FrictionSegment => {
    const s = row(item, ['roadId', 'startM', 'endM', 'roadMu'], `road.segments.${i}`), roadId = identifier(s.roadId, `road.segments.${i}.roadId`)
    const startM = number(s.startM, `road.segments.${i}.startM`, 0, 1e6), endM = number(s.endM, `road.segments.${i}.endM`, 0, 1e6)
    check(startM < 1e6 && endM > startM && startM >= (ends.get(roadId) || 0), `road.segments.${i}`, '分段重叠、未排序或里程无效')
    ends.set(roadId, endM); return { roadId, startM, endM, roadMu: number(s.roadMu, `road.segments.${i}.roadMu`, .1, .9) }
  })
  if (v.source === 'carla-map') {
    check(!present(v.fileSha256) && !present(v.sourceFileId) && !present(v.parameters), 'road', '内置地图不能同时绑定外部原件或生成参数')
    return { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: text(v.mapName, 'road.mapName'), roadMu, segments }
  }
  check(v.source === 'opendrive' && !present(v.mapName), 'road.source', '外部道路来源或地图字段无效')
  const fileSha256 = sha(v.fileSha256, 'road.fileSha256')
  check(v.sourceFileId === fileSha256, 'road.sourceFileId', '源文件编号与内容摘要不一致')
  return { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256, sourceFileId: fileSha256, roadMu, segments,
    ...(present(v.parameters) ? { parameters: normalizeParameters(v.parameters) } : {}) }
}
function normalizeEnvironmentCatalog(value: unknown): SceneOpenScenarioEnvironment {
  const field = 'environment.openScenario', v = row(value, ['source', 'cloudState', 'dateTime', 'sun', 'fogVisualRangeM', 'roadFrictionScaleFactor'], field)
  const source = text(v.source, field + '.source')
  check(typeof v.dateTime === 'string' && v.dateTime.length <= 64, field + '.dateTime', '须提供无时区的 ISO 8601 本地日期时间')
  const matched = /^(\d{4})-(\d{2})-(\d{2})T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?$/.exec(v.dateTime)
  check(matched, field + '.dateTime', '须为 YYYY-MM-DDTHH:MM:SS 格式，可带小数秒，不含时区')
  const year = Number(matched[1]), month = Number(matched[2]), day = Number(matched[3])
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  check(year >= 1 && month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1]!, field + '.dateTime', '须为真实日历日期')
  const sun = row(v.sun, ['azimuthRad', 'elevationRad', 'intensity'], field + '.sun')
  return { source, dateTime: v.dateTime, cloudState: choice(v.cloudState, ['skyOff', 'free', 'cloudy', 'overcast', 'rainy'], field + '.cloudState'),
    sun: { azimuthRad: number(sun.azimuthRad, field + '.sun.azimuthRad', 0, 2 * Math.PI),
      elevationRad: number(sun.elevationRad, field + '.sun.elevationRad', -Math.PI / 2, Math.PI / 2),
      intensity: number(sun.intensity, field + '.sun.intensity', 0, Number.MAX_VALUE) },
    fogVisualRangeM: number(v.fogVisualRangeM, field + '.fogVisualRangeM', Number.MIN_VALUE, Number.MAX_VALUE),
    roadFrictionScaleFactor: number(v.roadFrictionScaleFactor, field + '.roadFrictionScaleFactor', Number.MIN_VALUE, Number.MAX_VALUE) }
}
export function normalizeEnvironment(value: unknown): SceneEnvironment {
  const v = row(value, ['weather', 'timeOfDay', 'clockTime', 'rain', 'snow', 'fog', 'roadState', 'lighting', 'openScenario', 'nativeWeather', 'standardDefinition'], 'environment')
  const result: SceneEnvironment = { weather: choice(v.weather, ['clear', 'cloudy', 'rain', 'snow', 'fog', 'dust', 'night', 'dawn', 'dusk'], 'environment.weather') }
  if (present(v.timeOfDay)) result.timeOfDay = choice(v.timeOfDay, ['day', 'night', 'dawn', 'dusk', 'morning', 'afternoon', 'evening'] as const, 'environment.timeOfDay')
  if (present(v.clockTime)) { check(typeof v.clockTime === 'string' && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(v.clockTime), 'environment.clockTime', '须为有效HH:MM时间'); result.clockTime = v.clockTime }
  for (const key of ['rain', 'snow', 'fog'] as const) if (present(v[key])) result[key] = number(v[key], 'environment.' + key, 0, 1)
  if (present(v.roadState)) result.roadState = choice(v.roadState, ['dry', 'wet', 'standing-water', 'snow-covered', 'icy'] as const, 'environment.roadState')
  if (present(v.lighting)) result.lighting = choice(v.lighting, ['day', 'dusk', 'night'] as const, 'environment.lighting')
  if (present(v.openScenario)) result.openScenario = normalizeEnvironmentCatalog(v.openScenario)
  if (present(v.nativeWeather)) {
    const field = 'environment.nativeWeather', native = row(v.nativeWeather, ['source', 'targetCarlaVersion', 'parameters'], field)
    const required = ['precipitation', 'fog_density', 'sun_altitude_angle', 'sun_azimuth_angle', 'wetness', 'cloudiness', 'wind_intensity']
    const allowed = [...required, 'precipitation_deposits', 'fog_distance', 'fog_falloff', 'scattering_intensity', 'mie_scattering_scale', 'rayleigh_scattering_scale', 'dust_storm']
    const parameters = row(native.parameters, allowed, field + '.parameters'), normalized: Record<string, number> = {}
    for (const key of required) check(parameters[key] !== undefined, field + '.parameters.' + key, '缺少基础原生天气回读字段')
    for (const [key, value] of Object.entries(parameters)) {
      const percentage = ['precipitation', 'fog_density', 'wetness', 'cloudiness', 'wind_intensity', 'precipitation_deposits', 'dust_storm'].includes(key)
      normalized[key] = number(value, field + '.parameters.' + key, key === 'sun_altitude_angle' ? -90 : 0,
        key === 'sun_altitude_angle' ? 90 : key === 'sun_azimuth_angle' ? 360 : percentage ? 100 : 1_000_000)
    }
    result.nativeWeather = { source: text(native.source, field + '.source'),
      targetCarlaVersion: choice(native.targetCarlaVersion, ['1.0', '0.9.16'] as const, field + '.targetCarlaVersion'), parameters: normalized }
  }
  if (present(v.standardDefinition)) result.standardDefinition = validateStandardEnvironment(v.standardDefinition)
  validateEnvironmentConsistency(result)
  check(result.clockTime === undefined || result.openScenario === undefined || result.clockTime === result.openScenario.dateTime.slice(11, 16), 'environment.clockTime', '须与 OpenSCENARIO dateTime 的时分一致')
  return result
}
export function normalizeBehavior(value: unknown, field = 'behavior'): SceneBehavior {
  const v = row(value, ['action', 'trigger', 'targetId', 'speedMps'], field), t = row(v.trigger, ['type', 'value', 'targetId', 'comparison'], field + '.trigger')
  const trigger: SceneTrigger = { type: choice(t.type, ['distance', 'time', 'speed'], field + '.trigger.type'),
    value: number(t.value, field + '.trigger.value', 0, 1e6), comparison: choice(t.comparison, ['at-least', 'at-most'], field + '.trigger.comparison') }
  if (present(t.targetId)) trigger.targetId = identifier(t.targetId, field + '.trigger.targetId')
  check((trigger.type === 'distance') === (trigger.targetId !== undefined), field + '.trigger.targetId', '仅距离触发必须指定参照对象')
  check(trigger.type !== 'speed' || trigger.value <= 60, field + '.trigger.value', '触发车速超过60米/秒')
  const result: SceneBehavior = { action: choice(v.action, ['follow', 'cut-in', 'cross', 'wrong-way', 'run-red-light', 'set-speed', 'stop'], field + '.action'), trigger }
  if (present(v.targetId)) result.targetId = identifier(v.targetId, field + '.targetId')
  if (present(v.speedMps)) result.speedMps = number(v.speedMps, field + '.speedMps', 0, 60)
  check(result.action !== 'follow' || result.targetId !== undefined, field + '.targetId', '跟车须指定目标车辆')
  check(result.action !== 'set-speed' || result.speedMps !== undefined, field + '.speedMps', '变速动作缺少目标速度')
  check(result.action !== 'stop' || result.speedMps === undefined || result.speedMps === 0, field + '.speedMps', '停车动作不能残留非零目标速度')
  return result
}
export function normalizeBehaviorAction(behavior: SceneBehavior, action: BehaviorAction): SceneBehavior {
  const result = cloneSceneValue(behavior); result.action = action
  if (action === 'stop' && result.speedMps !== 0) delete result.speedMps
  return result
}
export function normalizeBehaviorTrigger(behavior: SceneBehavior, type: TriggerType): SceneBehavior {
  const result = cloneSceneValue(behavior); result.trigger.type = type
  if (type !== 'distance') delete result.trigger.targetId
  return result
}
export function normalizeActor(value: unknown, field = 'actor'): SceneActor {
  const v = row(value, ['id', 'role', 'kind', 'name', 'assetId', 'assetVersion', 'blueprintId', 'dynamicsProfile', 'assetDigest', 'evaluationRefs', 'nativeBinding', 'pose', 'speedMps', 'route', 'behaviors'], field)
  check(typeof v.assetVersion === 'number' && Number.isInteger(v.assetVersion) && v.assetVersion >= 1 && v.assetVersion <= 2 ** 31 - 1, field + '.assetVersion', '资产版本须为必填正整数')
  let dynamicsProfile: DynamicsProfileRef | undefined
  if (v.dynamicsProfile !== undefined) {
    try { dynamicsProfile = validateDynamicsProfileRef(v.dynamicsProfile) }
    catch (error) { throw new SceneValidationError([{ field: field + '.dynamicsProfile', message: error instanceof Error ? error.message : '动力学档案无效' }]) }
  }
  const actor: SceneActor = { id: identifier(v.id, field + '.id'), role: choice(v.role, ['ego', 'traffic', 'static'], field + '.role'),
    kind: choice(v.kind, ['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle', 'road-marking'], field + '.kind'), name: text(v.name, field + '.name'),
    assetId: identifier(v.assetId, field + '.assetId'), assetVersion: number(v.assetVersion, field + '.assetVersion', 1, 2 ** 31 - 1),
    ...(v.blueprintId == null ? {} : { blueprintId: identifier(v.blueprintId, field + '.blueprintId') }),
    ...(dynamicsProfile === undefined ? {} : { dynamicsProfile }),
    pose: normalizePose(v.pose, field + '.pose'), speedMps: number(v.speedMps, field + '.speedMps', 0, 60),
    route: list(v.route === undefined ? [] : v.route, 4096, field + '.route').map((p, i) => normalizePoint(p, `${field}.route.${i}`)),
    behaviors: list(v.behaviors === undefined ? [] : v.behaviors, 256, field + '.behaviors').map((b, i) => normalizeBehavior(b, `${field}.behaviors.${i}`)) }
  check(Number.isInteger(actor.assetVersion), field + '.assetVersion', '资产版本须为整数')
  check(actor.id !== 'scene' && !actor.id.startsWith('route:'), field + '.id', '对象编号占用平台保留名称')
  check(actor.role !== 'ego' || actor.kind === 'vehicle', field + '.role', '主车必须使用车辆资产')
  check(actor.dynamicsProfile === undefined || actor.kind === 'vehicle', field + '.dynamicsProfile', '只有车辆可绑定动力学档案')
  check((actor.role === 'static') === ['traffic-light', 'obstacle', 'road-marking'].includes(actor.kind), field + '.role', '静态角色仅用于交通灯、障碍物或路面标线')
  check(actor.role !== 'static' || !actor.speedMps && !actor.route.length && !actor.behaviors.length, field, '静态对象不能设置速度、路线或驾驶动作')
  check(actor.route.length !== 1 && !actor.route.some((point, i) => i > 0 && sameSceneValue(point, actor.route[i - 1])), field + '.route', '路线至少两个点且相邻点不能重复')
  const limit = actor.kind === 'pedestrian' ? 3 : actor.kind === 'cyclist' ? 10 : 60
  check(actor.speedMps <= limit && actor.behaviors.every(b => b.speedMps === undefined || b.speedMps <= limit), field + '.speedMps', `该对象速度不能超过${limit}米/秒`)
  if (present(v.assetDigest)) actor.assetDigest = sha(v.assetDigest, field + '.assetDigest')
  if (present(v.evaluationRefs)) actor.evaluationRefs = list(v.evaluationRefs, 256, field + '.evaluationRefs').map(ref => identifier(ref, field + '.evaluationRefs'))
  if (present(v.nativeBinding)) {
    const b = row(v.nativeBinding, ['schemaVersion', 'nativeActorId', 'worldId', 'nativeMapName', 'opendriveSha256'], field + '.nativeBinding')
    check(actor.kind === 'traffic-light', field + '.nativeBinding', '只有交通灯可绑定当前地图原生对象')
    check(b.schemaVersion === 'aw-hil.native-actor-binding/1' && Number.isSafeInteger(b.nativeActorId) && Number(b.nativeActorId) > 0, field + '.nativeBinding', '原生对象版本或编号无效')
    check(typeof b.worldId === 'string' && /^[0-9]{1,32}$/.test(b.worldId), field + '.nativeBinding.worldId', '必须指定当前原生世界编号')
    actor.nativeBinding = { schemaVersion: 'aw-hil.native-actor-binding/1', nativeActorId: Number(b.nativeActorId), worldId: String(b.worldId), nativeMapName: text(b.nativeMapName, field + '.nativeBinding.nativeMapName'), opendriveSha256: sha(b.opendriveSha256, field + '.nativeBinding.opendriveSha256') }
  }
  return actor
}
function normalizeProvenance(value: unknown): SceneProvenance {
  const v = row(value, ['source', 'sourceSha256', 'tool', 'toolVersion'], 'provenance'), result: SceneProvenance = { source: text(v.source, 'provenance.source') }
  if (present(v.sourceSha256)) result.sourceSha256 = sha(v.sourceSha256, 'provenance.sourceSha256')
  if (present(v.tool)) result.tool = text(v.tool, 'provenance.tool')
  if (present(v.toolVersion)) result.toolVersion = text(v.toolVersion, 'provenance.toolVersion')
  return result
}
export function normalizeSceneDocument(value: unknown): SceneDocument {
  const v = row(value, ['schemaVersion', 'name', 'description', 'coordinateSystem', 'road', 'actors', 'environment', 'durationS', 'provenance', 'script'], 'document')
  check(v.schemaVersion === SCENE_CONTRACT, 'schemaVersion', '不支持的制作文档版本')
  const coordinates = v.coordinateSystem === undefined ? SCENE_COORDINATES : row(v.coordinateSystem, Object.keys(SCENE_COORDINATES), 'coordinateSystem')
  for (const [key, constant] of Object.entries(SCENE_COORDINATES)) check(coordinates[key as keyof SceneCoordinates] === undefined || coordinates[key as keyof SceneCoordinates] === constant, 'coordinateSystem.' + key, '坐标系或单位不受支持')
  const document: SceneDocument = { schemaVersion: SCENE_CONTRACT, name: text(v.name, 'name'), coordinateSystem: cloneSceneValue(SCENE_COORDINATES), road: normalizeRoad(v.road),
    actors: list(v.actors, 4096, 'actors').map((actor, i) => normalizeActor(actor, `actors.${i}`)), environment: normalizeEnvironment(v.environment),
    durationS: number(v.durationS, 'durationS', 0, 86400), provenance: normalizeProvenance(v.provenance) }
  if (present(v.description)) document.description = text(v.description, 'description', 4096, true)
  if (present(v.script)) document.script = normalizeSceneScript(v.script)
  check(document.durationS > 0, 'durationS', '时长须大于零')
  check(document.actors.length > 0, 'actors', '缺少主车')
  check(document.actors.filter(actor => actor.role === 'ego').length === 1, 'actors', '场景必须且只能有一辆主车')
  const actors = new Map<string, SceneActor>(), assets = new Map<string, string>()
  for (const actor of document.actors) {
    check(!actors.has(actor.id), 'actors', '对象编号重复'); actors.set(actor.id, actor)
    const key = JSON.stringify([actor.assetId, actor.assetVersion]), identity = JSON.stringify([actor.kind, actor.blueprintId])
    check(!assets.has(key) || assets.get(key) === identity, 'actors', '相同资产版本的种类或蓝图不一致'); assets.set(key, identity)
  }
  for (const actor of document.actors) for (const behavior of actor.behaviors) {
    for (const target of [behavior.targetId, behavior.trigger.targetId]) check(target === undefined || target !== actor.id && actors.has(target), 'actors.' + actor.id + '.behaviors', '动作引用自身或不存在的对象')
    check(behavior.action !== 'follow' || actors.get(behavior.targetId || '')?.kind === 'vehicle', 'actors.' + actor.id + '.behaviors', '跟车目标必须是车辆')
    check(behavior.trigger.type !== 'time' || behavior.trigger.value <= document.durationS, 'actors.' + actor.id + '.behaviors', '触发时间超过场景时长')
  }
  if (document.script) validateScriptLinks(document.script, document.actors, document.durationS)
  return document
}
