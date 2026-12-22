import { assetDocument, type ActorAssetRecord } from './assetTypes'
import type { FrictionSegment, RoadReference } from './roads'
import type { DynamicsProfileRef } from './vehicleDynamics'
import { validateEnvironmentConsistency } from './standardEnvironment'

export interface ScenePoint { x: number; y: number; z: number }
export interface SceneActor {
  id: string; role: 'ego' | 'traffic' | 'static'; kind: ActorAssetRecord['kind']; name: string
  assetId: string; assetVersion: number; blueprintId: string; dynamicsProfile?: DynamicsProfileRef
  pose: ScenePoint & { yawDeg: number }; speedMps: number; route: ScenePoint[]; behaviors: any[]
}
export type ComposerRoad = RoadReference | {
  schemaVersion: 'aw-hil.road-reference/1'; source: 'carla-map'; mapName: 'Town01' | 'Town03' | 'Town05'
  roadMu: number; segments: FrictionSegment[]
}
export interface SceneCoordinates {
  type: 'ENU'; unit: 'm'; yawConvention: 'ccw-from-east'; yawUnit: 'deg'; speedUnit: 'm/s'; timeUnit: 's'
}
export interface SceneProvenance { source: string; sourceSha256?: string; tool?: string; toolVersion?: string }
export interface SceneDocument {
  schemaVersion: 'aw-hil.scene-document/1'; name: string; description?: string
  coordinateSystem: SceneCoordinates; road: ComposerRoad; actors: SceneActor[]
  environment: any; durationS: number; provenance: SceneProvenance
}
/** Draft frames can precede the first road/ego. They are never serialized as a valid document. */
export interface ComposerFrame {
  name: string; description: string; descriptionPresent?: boolean; road: ComposerRoad | null; actors: SceneActor[]
  environment: any; durationS: number; coordinateSystem: SceneCoordinates; provenance: SceneProvenance
  selectedIds: string[]
}
export interface ComposerState extends ComposerFrame { undo: ComposerFrame[]; redo: ComposerFrame[] }
export type ActorEdit = Omit<Partial<SceneActor>, 'pose'> & { pose?: Partial<SceneActor['pose']> }
export type SceneEdit = Partial<Pick<ComposerFrame, 'name' | 'description' | 'road' | 'durationS'>> & { environment?: Record<string, unknown> }
/** Count bound applies to both undo and redo; it does not change the scene/document schema. */
export const COMPOSER_HISTORY_LIMIT = 100
const units: SceneCoordinates = { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' }
const defaultProvenance: SceneProvenance = { source: 'scene-editor-composer', tool: 'web', toolVersion: '1' }
const object = (value: unknown): value is Record<string, any> => !!value && typeof value === 'object' && !Array.isArray(value)
const own = (value: object, key: PropertyKey) => Object.prototype.hasOwnProperty.call(value, key)
const identifier = (value: unknown): value is string => typeof value === 'string' && /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(value)
const hash = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const numeric = (value: unknown, min: number, max: number): value is number => typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max
const nonempty = (value: unknown, max = 256): value is string => typeof value === 'string' && !!value.trim() && value.length <= max
function clone<T>(value: T): T {
  if (Array.isArray(value)) return value.map(item => clone(item)) as T
  if (object(value)) return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, clone(item)])) as T
  return value
}
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a)) return Array.isArray(b) && a.length === b.length && a.every((item, index) => same(item, b[index]))
  return object(a) && object(b) && Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([key, item]) => own(b, key) && same(item, b[key]))
}
function exact(value: Record<string, any>, keys: string[], label: string, issues: string[]) {
  if (Object.keys(value).some(key => !keys.includes(key))) issues.push(`${label}含不支持的字段`)
}
function validatePoint(value: unknown, label: string, issues: string[], pose = false) {
  if (!object(value)) { issues.push(`${label}坐标缺失`); return }
  exact(value, pose ? ['x', 'y', 'z', 'yawDeg'] : ['x', 'y', 'z'], label, issues)
  if (!['x', 'y', 'z'].every(axis => numeric(value[axis], -1_000_000, 1_000_000))) issues.push(`${label}坐标须为有限米制数值`)
  if (pose && !numeric(value.yawDeg, -180, 180)) issues.push(`${label}航向无效`)
}
function validateRoad(road: ComposerRoad, issues: string[]) {
  if (!object(road)) { issues.push('道路引用无效'); return }
  const row = road as unknown as Record<string, any>
  exact(row, ['schemaVersion', 'source', 'mapName', 'fileSha256', 'sourceFileId', 'parameters', 'roadMu', 'segments'], '道路', issues)
  if (row.schemaVersion !== 'aw-hil.road-reference/1') issues.push('道路引用版本不受支持')
  if (row.source === 'carla-map') {
    if (!['Town01', 'Town03', 'Town05'].includes(row.mapName) || row.fileSha256 || row.sourceFileId || row.parameters) issues.push('内置地图引用无效或混入外部原件')
  } else if (row.source !== 'opendrive' || row.mapName || !hash(row.fileSha256) || row.sourceFileId !== row.fileSha256) issues.push('外部道路须绑定一致的原件摘要')
  if (!numeric(row.roadMu, .1, .9)) issues.push('路面摩擦系数须在 0.1 至 0.9 内')
  if (!Array.isArray(row.segments) || row.segments.length > 4096) issues.push('道路摩擦分段格式无效')
  else {
    const ends = new Map<string, number>()
    for (const segment of row.segments) {
      if (!object(segment)) { issues.push('道路摩擦分段格式无效'); continue }
      exact(segment, ['roadId', 'startM', 'endM', 'roadMu'], '道路摩擦分段', issues)
      if (!identifier(segment.roadId) || !numeric(segment.startM, 0, 999_999.999999) || !numeric(segment.endM, 0, 1_000_000)
        || segment.endM <= segment.startM || !numeric(segment.roadMu, .1, .9)) issues.push('道路摩擦分段范围或引用无效')
      else if (segment.startM < (ends.get(segment.roadId) ?? 0)) issues.push('道路摩擦分段重叠或未按里程排序')
      ends.set(segment.roadId, segment.endM)
    }
  }
  if (row.parameters !== undefined && row.parameters !== null) {
    const p = row.parameters
    if (!object(p)) { issues.push('道路模板参数无效'); return }
    exact(p, ['template','lengthM','radiusM','approachLengthM','lanesPerDirection','laneWidthM','shoulderWidthM','sidewalkWidthM','marking','signals'], '道路模板', issues)
    if (!['straight','curve','cross','t-junction','roundabout','merge'].includes(p.template)) issues.push('道路模板无效')
    if (!Number.isInteger(p.lanesPerDirection) || !numeric(p.lanesPerDirection, 1, 3) || !numeric(p.laneWidthM, 2.5, 5)) issues.push('道路车道数量或宽度无效')
    for (const [field, min, max] of [['lengthM',20,2000],['radiusM',30,1000],['approachLengthM',20,500],['shoulderWidthM',0,10],['sidewalkWidthM',0,10]] as const) {
      if (p[field] !== undefined && p[field] !== null && !numeric(p[field], min, max)) issues.push(`道路 ${field} 超出范围`)
    }
    if (['straight','curve','merge'].includes(p.template) && p.lengthM == null || ['curve','roundabout'].includes(p.template) && p.radiusM == null
      || ['cross','t-junction','roundabout'].includes(p.template) && p.approachLengthM == null) issues.push('道路模板缺少尺寸')
    if (p.template === 'curve' && p.lengthM > Math.PI * p.radiusM) issues.push('弯路转角超过 180 度')
    if (p.marking != null && !['solid','broken','none'].includes(p.marking)) issues.push('道路标线无效')
    if (!Array.isArray(p.signals) || p.signals.length > 256) issues.push('道路信号位置无效')
    else for (const signal of p.signals) validatePoint(signal, '信号位置', issues, true)
  }
}
function validateEnvironment(environment: unknown, issues: string[]) {
  if (!object(environment)) { issues.push('环境设置无效'); return }
  exact(environment, ['weather','timeOfDay','clockTime','rain','snow','fog','roadState','lighting','standardDefinition'], '环境', issues)
  const enums: Record<string, string[]> = {
    weather: ['clear','cloudy','rain','snow','fog','dust','night','dawn','dusk'],
    timeOfDay: ['day','night','dawn','dusk','morning','afternoon','evening'],
    roadState: ['dry','wet','standing-water','snow-covered','icy'], lighting: ['day','dusk','night'],
  }
  if (!enums.weather!.includes(environment.weather)) issues.push('天气设置无效')
  for (const key of ['timeOfDay','roadState','lighting']) if (environment[key] != null && !enums[key]!.includes(environment[key])) issues.push(`环境 ${key} 无效`)
  for (const key of ['rain','snow','fog']) if (environment[key] != null && !numeric(environment[key], 0, 1)) issues.push(`环境 ${key} 须在 0 至 1 内`)
  if (environment.clockTime != null && (typeof environment.clockTime !== 'string' || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(environment.clockTime))) issues.push('环境时刻须为 HH:MM')
  try { validateEnvironmentConsistency(environment) } catch (cause) { issues.push(cause instanceof Error ? cause.message : '标准环境无效') }
}
function validateActor(actor: SceneActor, actors: Map<string, SceneActor>, duration: number, complete: boolean, issues: string[]) {
  if (!object(actor)) { issues.push('对象格式无效'); return }
  exact(actor, ['id','role','kind','name','assetId','assetVersion','blueprintId','dynamicsProfile','pose','speedMps','route','behaviors'], '对象', issues)
  const label = typeof actor.name === 'string' ? actor.name || actor.id : '对象'
  if (!identifier(actor.id) || actor.id === 'scene' || actor.id.startsWith('route:')) issues.push('对象编号无效或与保留编号冲突')
  if (typeof actor.name !== 'string' || actor.name.length > 256 || complete && !actor.name.trim()) issues.push('对象名称无效')
  if (!identifier(actor.assetId) || !identifier(actor.blueprintId) || !Number.isInteger(actor.assetVersion) || !numeric(actor.assetVersion, 1, 2 ** 31 - 1)) issues.push(`${label}资产版本引用无效`)
  if (!['ego','traffic','static'].includes(actor.role) || !['vehicle','pedestrian','cyclist','traffic-light','obstacle'].includes(actor.kind)) issues.push(`${label}角色或种类无效`)
  if (actor.role === 'ego' && actor.kind !== 'vehicle') issues.push('主车必须使用车辆资产')
  if ((actor.role === 'static') !== ['traffic-light','obstacle'].includes(actor.kind)) issues.push('静态角色仅用于交通灯或障碍物')
  const limit = actor.kind === 'pedestrian' ? 3 : actor.kind === 'cyclist' ? 10 : 60
  if (!numeric(actor.speedMps, 0, limit)) issues.push(`${label}速度须在 0 至 ${limit} 米/秒内`)
  validatePoint(actor.pose, label, issues, true)
  if (actor.dynamicsProfile !== undefined) {
    const ref = actor.dynamicsProfile
    if (actor.kind !== 'vehicle') issues.push('只有车辆资产可绑定动力学档案')
    if (!object(ref) || Object.keys(ref).length !== 3 || ref.resourceType !== 'vehicle' || !identifier(ref.resourceId)
      || !Number.isInteger(ref.resourceVersion) || !numeric(ref.resourceVersion, 1, 2 ** 31 - 1)) issues.push(`${label}动力学档案须绑定精确版本`)
  }
  if (!Array.isArray(actor.route) || actor.route.length > 4096) issues.push(`${label}路线点格式无效`)
  else {
    if (complete && actor.route.length === 1) issues.push(`${label}路线至少需要两个点`)
    actor.route.forEach(point => validatePoint(point, `${label}路线`, issues))
    if (complete && actor.route.some((point, index) => index > 0 && same(point, actor.route[index - 1]))) issues.push(`${label}相邻路线点不能重复`)
  }
  if (!Array.isArray(actor.behaviors) || actor.behaviors.length > 256) { issues.push(`${label}行为列表无效`); return }
  if (actor.role === 'static' && (actor.speedMps || actor.route?.length || actor.behaviors.length)) issues.push('静态对象不能设置速度、路线或驾驶动作')
  for (const behavior of actor.behaviors) {
    if (!object(behavior) || !object(behavior.trigger)) { issues.push(`${label}行为或触发条件缺失`); continue }
    exact(behavior, ['action','trigger','targetId','speedMps'], '行为', issues)
    const trigger = behavior.trigger
    exact(trigger, ['type','value','targetId','comparison'], '触发条件', issues)
    if (!['follow','cut-in','cross','wrong-way','run-red-light','set-speed','stop'].includes(behavior.action)) issues.push(`${label}动作无效`)
    if (!['distance','time','speed'].includes(trigger.type) || !['at-most','at-least'].includes(trigger.comparison)
      || !numeric(trigger.value, 0, trigger.type === 'speed' ? 60 : 1_000_000)) issues.push(`${label}触发条件无效`)
    if (behavior.speedMps != null && !numeric(behavior.speedMps, 0, limit)) issues.push(`${label}动作速度超出范围`)
    if (behavior.action === 'stop' && behavior.speedMps != null && behavior.speedMps !== 0) issues.push('停车动作的目标速度必须为零')
    if (complete && behavior.action === 'set-speed' && behavior.speedMps == null) issues.push('变速动作缺少目标速度')
    if (complete && behavior.action === 'follow' && !behavior.targetId) issues.push('跟车须指定目标车辆')
    if (complete && ((trigger.type === 'distance') !== !!trigger.targetId)) issues.push('仅距离触发必须指定参照对象')
    if (complete && trigger.type === 'time' && trigger.value > duration) issues.push(`${label}触发时间超过场景时长`)
    for (const ref of [behavior.targetId, trigger.targetId]) if (ref != null) {
      if (!identifier(ref) || ref === actor.id || !actors.has(ref)) issues.push(`${label}行为引用了自身或不存在的对象`)
    }
    if (behavior.action === 'follow' && behavior.targetId && actors.has(behavior.targetId) && actors.get(behavior.targetId)!.kind !== 'vehicle') issues.push('跟车目标必须是车辆')
  }
}
function issuesFor(frame: ComposerFrame, complete: boolean): string[] {
  const issues: string[] = []
  if (typeof frame.name !== 'string' || frame.name.length > 256 || complete && !frame.name.trim()) issues.push('场景名称不能为空且不超过 256 字')
  if (typeof frame.description !== 'string' || frame.description.length > 4096) issues.push('场景说明不能超过 4096 字')
  if (!same(frame.coordinateSystem, units)) issues.push('仅支持 ENU 米制、逆时针度数和秒制坐标约定')
  if (!object(frame.provenance) || !nonempty(frame.provenance.source)) issues.push('场景来源缺失')
  else {
    exact(frame.provenance, ['source','sourceSha256','tool','toolVersion'], '场景来源', issues)
    if (frame.provenance.sourceSha256 != null && !hash(frame.provenance.sourceSha256)) issues.push('场景来源摘要无效')
    for (const key of ['tool','toolVersion'] as const) if (frame.provenance[key] != null && !nonempty(frame.provenance[key])) issues.push('场景来源工具或版本无效')
  }
  if (!numeric(frame.durationS, Number.MIN_VALUE, 86400)) issues.push('时长必须大于零且不超过 86400 秒')
  if (!frame.road) { if (complete) issues.push('未绑定道路') } else validateRoad(frame.road, issues)
  validateEnvironment(frame.environment, issues)
  if (!Array.isArray(frame.actors) || frame.actors.length > 4096) { issues.push('对象列表无效或超过 4096 个'); return issues }
  const actors = new Map<string, SceneActor>()
  for (const actor of frame.actors) {
    if (object(actor) && actors.has(actor.id)) issues.push('对象编号重复')
    if (object(actor)) actors.set(actor.id, actor)
  }
  const egoCount = frame.actors.filter(actor => actor?.role === 'ego').length
  if (!egoCount && complete) issues.push('缺少主车')
  if (egoCount > 1) issues.push('主车重复')
  const identities = new Map<string, unknown>()
  for (const actor of frame.actors) {
    validateActor(actor, actors, frame.durationS, complete, issues)
    if (!object(actor)) continue
    const key = `${actor.assetId}@${actor.assetVersion}`, identity = { kind: actor.kind, blueprintId: actor.blueprintId, dynamicsProfile: actor.dynamicsProfile }
    if (identities.has(key) && !same(identities.get(key), identity)) issues.push('相同资产版本的种类、蓝图或动力学绑定不一致')
    identities.set(key, identity)
  }
  return [...new Set(issues)]
}
function requireDraft(frame: ComposerFrame) { const issues = issuesFor(frame, false); if (issues.length) throw new Error(issues.join('；')) }
function frameOf(state: ComposerState): ComposerFrame {
  return clone({ name: state.name, description: state.description, descriptionPresent: state.descriptionPresent ?? false, road: state.road, actors: state.actors,
    environment: state.environment, durationS: state.durationS, coordinateSystem: state.coordinateSystem ?? units,
    provenance: state.provenance ?? defaultProvenance, selectedIds: state.selectedIds })
}
function boundPush(stack: ComposerFrame[], frame: ComposerFrame) { stack.push(frame); if (stack.length > COMPOSER_HISTORY_LIMIT) stack.splice(0, stack.length - COMPOSER_HISTORY_LIMIT) }
function content(frame: ComposerFrame) { const { selectedIds: _selected, ...document } = frame; return document }
function applyFrame(state: ComposerState, frame: ComposerFrame) {
  const next = clone(frame), validIds = new Set(next.actors.map(actor => actor.id))
  next.selectedIds = [...new Set(next.selectedIds)].filter(id => validIds.has(id))
  Object.assign(state, next)
}
function command(state: ComposerState, change: (next: ComposerFrame) => void) {
  const before = frameOf(state), next = clone(before)
  change(next); requireDraft(next)
  if (same(content(before), content(next))) { state.selectedIds = next.selectedIds; return false }
  boundPush(state.undo, before); state.redo.splice(0); applyFrame(state, next); return true
}
export function createComposerState(): ComposerState {
  return { name: '未命名真实场景', description: '', descriptionPresent: false, road: null, actors: [], environment: { weather: 'clear', roadState: 'dry' },
    durationS: 60, coordinateSystem: clone(units), provenance: clone(defaultProvenance), selectedIds: [], undo: [], redo: [] }
}
export function validateComposer(state: ComposerState) { return issuesFor(frameOf(state), true) }
export type ComposerDraftDocument = Omit<SceneDocument, 'road'> & { road: ComposerRoad | null }
/** Stable plain authoring content for dirty-state comparisons; not a save-ready document. */
export function draftSnapshot(state: ComposerState): ComposerDraftDocument {
  const frame = frameOf(state); requireDraft(frame)
  return { schemaVersion: 'aw-hil.scene-document/1', name: frame.name, ...(frame.descriptionPresent || frame.description ? { description: frame.description } : {}),
    coordinateSystem: frame.coordinateSystem, road: frame.road, actors: frame.actors, environment: frame.environment, durationS: frame.durationS, provenance: frame.provenance }
}
export function snapshot(state: ComposerState): SceneDocument {
  const frame = frameOf(state), issues = issuesFor(frame, true)
  if (issues.length) throw new Error(issues.join('；'))
  return { schemaVersion: 'aw-hil.scene-document/1', name: frame.name, ...(frame.descriptionPresent || frame.description ? { description: frame.description } : {}),
    coordinateSystem: frame.coordinateSystem, road: frame.road!, actors: frame.actors, environment: frame.environment, durationS: frame.durationS, provenance: frame.provenance }
}
let instanceSequence = 0
function actorId(existing: Set<string>) { let id: string; do { id = `actor-${Date.now()}-${++instanceSequence}` } while (existing.has(id)); existing.add(id); return id }
export function addActor(state: ComposerState, asset: ActorAssetRecord, role: SceneActor['role'], at: ScenePoint & { yawDeg?: number } = { x: 0, y: 0, z: 0 }): SceneActor {
  if (role === 'ego' && state.actors.some(actor => actor.role === 'ego')) throw new Error('场景只能有一辆主车')
  if (asset.dynamicsProfile && asset.kind !== 'vehicle') throw new Error('只有车辆资产可绑定动力学档案')
  const id = actorId(new Set(state.actors.map(actor => actor.id)))
  command(state, next => {
    next.actors.push({ id, role, kind: asset.kind, name: asset.name, assetId: asset.assetId, assetVersion: asset.version,
      blueprintId: asset.blueprintId, ...(asset.dynamicsProfile ? { dynamicsProfile: clone(asset.dynamicsProfile) } : {}),
      pose: { ...clone(at), yawDeg: at.yawDeg ?? 0 }, speedMps: 0, route: [], behaviors: [] })
    next.selectedIds = [id]
  })
  return state.actors.find(actor => actor.id === id)!
}
export function editActor(state: ComposerState, id: string, patch: ActorEdit) {
  const actor = state.actors.find(row => row.id === id)
  if (!actor) throw new Error('对象不存在')
  if (!object(patch)) throw new Error('对象修改格式无效')
  for (const field of ['id','assetId','assetVersion','kind','blueprintId','dynamicsProfile'] as const) {
    if (own(patch, field) && !same(patch[field], actor[field])) throw new Error(field === 'dynamicsProfile'
      ? '动力学档案跟随车辆资产版本，请先在资产库创建新版本' : '资产身份、蓝图和版本不能通过对象属性修改，请从资产库重新添加')
  }
  command(state, next => {
    const target = next.actors.find(row => row.id === id)!
    const { pose, ...fields } = patch
    Object.assign(target, clone(fields))
    if (pose !== undefined) {
      if (!object(pose)) throw new Error('对象位姿修改无效')
      target.pose = { ...target.pose, ...clone(pose) }
    }
  })
}
/** Explicit immutable-version replacement; actor identity and references stay intact. */
export function replaceActorAssetVersion(state: ComposerState, id: string, asset: ActorAssetRecord) {
  const actor = state.actors.find(row => row.id === id)
  if (!actor) throw new Error('对象不存在')
  const document = assetDocument(asset)
  if (asset.available !== true || asset.status !== 'active') throw new Error('只能使用已登记且原件可用的有效资产版本')
  if (document.assetId !== actor.assetId || document.kind !== actor.kind) throw new Error('版本替换只能使用同一资产和同一种类')
  if (document.version === actor.assetVersion) throw new Error('对象已使用该资产版本')
  return command(state, next => {
    const target = next.actors.find(row => row.id === id)!
    target.assetVersion = document.version; target.blueprintId = document.blueprintId
    delete target.dynamicsProfile
    if (document.dynamicsProfile) target.dynamicsProfile = clone(document.dynamicsProfile)
  })
}
export const updateActor = editActor
export function editScene(state: ComposerState, patch: SceneEdit) {
  if (!object(patch)) throw new Error('场景修改格式无效')
  const unknown = Object.keys(patch).filter(key => !['name','description','road','durationS','environment'].includes(key))
  if (unknown.length) throw new Error('场景修改含不支持的字段')
  command(state, next => {
    const { environment, ...fields } = patch
    Object.assign(next, clone(fields))
    if (own(patch, 'description')) next.descriptionPresent = true
    if (environment !== undefined) {
      if (!object(environment)) throw new Error('环境修改格式无效')
      next.environment = { ...next.environment, ...clone(environment) }
    }
  })
}
export function selectActors(state: ComposerState, ids: string[]) {
  const available = new Set(state.actors.map(actor => actor.id))
  state.selectedIds = [...new Set(ids)].filter(id => available.has(id))
}
export function removeActors(state: ComposerState, ids: string[], options: { removeReferences?: boolean } = {}) {
  const selected = new Set(ids), rows = state.actors.filter(actor => selected.has(actor.id))
  if (rows.some(actor => actor.role === 'ego')) throw new Error('主车不能删除')
  if (!rows.length) return
  const referencing = state.actors.filter(actor => !selected.has(actor.id)).filter(actor => actor.behaviors.some(behavior => selected.has(behavior.targetId) || selected.has(behavior.trigger?.targetId)))
  if (referencing.length && !options.removeReferences) throw new Error(`对象被 ${referencing.map(actor => actor.name).join('、')} 的行为引用；请先移除引用，或确认一并删除关联行为`)
  command(state, next => {
    next.actors = next.actors.filter(actor => !selected.has(actor.id))
    if (options.removeReferences) for (const actor of next.actors) actor.behaviors = actor.behaviors.filter(behavior => !selected.has(behavior.targetId) && !selected.has(behavior.trigger?.targetId))
    next.selectedIds = next.selectedIds.filter(id => !selected.has(id))
  })
}
export function copyActors(state: ComposerState, ids: string[]): SceneActor[] {
  const wanted = new Set(ids), rows = state.actors.filter(actor => wanted.has(actor.id))
  if (rows.some(actor => actor.role === 'ego')) throw new Error('主车不能复制')
  if (!rows.length) return []
  const existing = new Set(state.actors.map(actor => actor.id)), mapping = new Map(rows.map(actor => [actor.id, actorId(existing)]))
  command(state, next => {
    const copies = rows.map(actor => {
      const copy = clone(actor); copy.id = mapping.get(actor.id)!; copy.pose.x += 2; copy.pose.y += 2
      copy.route = copy.route.map(point => ({ ...point, x: point.x + 2, y: point.y + 2 }))
      for (const behavior of copy.behaviors) {
        if (mapping.has(behavior.targetId)) behavior.targetId = mapping.get(behavior.targetId)
        if (mapping.has(behavior.trigger?.targetId)) behavior.trigger.targetId = mapping.get(behavior.trigger.targetId)
      }
      return copy
    })
    next.actors.push(...copies); next.selectedIds = copies.map(actor => actor.id)
  })
  return state.actors.filter(actor => [...mapping.values()].includes(actor.id))
}
export function alignActors(state: ComposerState, axis: 'x' | 'y') {
  if (axis !== 'x' && axis !== 'y') throw new Error('对齐轴无效')
  const rows = state.actors.filter(actor => state.selectedIds.includes(actor.id))
  if (rows.length < 2) return
  command(state, next => {
    const value = rows[0]!.pose[axis]
    for (const actor of next.actors) if (state.selectedIds.includes(actor.id)) actor.pose[axis] = value
  })
}
export function undo(state: ComposerState) {
  const previous = state.undo[state.undo.length - 1]; if (!previous) return
  const next = clone(previous); requireDraft(next)
  state.undo.pop(); boundPush(state.redo, frameOf(state)); applyFrame(state, next)
}
export function redo(state: ComposerState) {
  const following = state.redo[state.redo.length - 1]; if (!following) return
  const next = clone(following); requireDraft(next)
  state.redo.pop(); boundPush(state.undo, frameOf(state)); applyFrame(state, next)
}
export function restoreDocument(state: ComposerState, document: SceneDocument) {
  if (!object(document) || document.schemaVersion !== 'aw-hil.scene-document/1') throw new Error('不支持的制作文档版本')
  const issues: string[] = []
  exact(document, ['schemaVersion','name','description','coordinateSystem','road','actors','environment','durationS','provenance'], '制作文档', issues)
  const next: ComposerFrame = clone({ name: document.name, description: document.description ?? '', descriptionPresent: own(document, 'description') && document.description !== undefined,
    coordinateSystem: document.coordinateSystem ?? units,
    road: document.road, actors: document.actors, environment: document.environment, durationS: document.durationS, provenance: document.provenance, selectedIds: [] })
  issues.push(...issuesFor(next, true))
  if (issues.length) throw new Error([...new Set(issues)].join('；'))
  applyFrame(state, next); state.undo.splice(0); state.redo.splice(0)
}

// Compatibility exports use the single bounded/verified transport implementation.
export { readDocument, postDocument } from './composerApi'
