/** Pure editable draft, explicit commands and bounded reversible transactions. */
import { validateFrameDeclaration, type ActorAssetRecord } from './assetTypes'
import { validateVehicleDynamicsProfile, type VehicleDynamicsProfile } from './vehicleDynamics'
import { normalizeSceneScript, scriptEvaluationRefs, validateScriptLinks, type SceneScript } from './sceneScript'
import { checkedNativeCatalog, nativeDocument, nativeReference, nativeActorPose, nativeCarlaFamily, NATIVE_EDITOR_SOURCE, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
import { SCENE_CONTRACT, SCENE_COORDINATES, cloneSceneValue, normalizeActor, normalizeEnvironment, normalizeSceneDocument, sameSceneValue,
  type ActorRole, type JsonValue, type SceneActor, type SceneDocument, type SceneDraft, type SceneEnvironment,
  type ScenePoint, type ScenePose, type SceneProvenance, type SceneRoadReference, type SceneBehavior } from './sceneDocument'
export * from './sceneDocument'
export { readDocument, postDocument } from './sceneDocumentApi'

export type SceneFields = Partial<Pick<SceneDraft, 'name' | 'description' | 'environment' | 'durationS' | 'provenance' | 'script'>>
export type ComposerMode = 'new' | 'draft' | 'history' | 'legacy' | 'native' | 'migration'
export interface MigrationActorDraft {
  id: string; name?: string; role: ActorRole; kind?: SceneActor['kind']; blueprintId?: string | null
  dynamicsProfile?: SceneActor['dynamicsProfile']
  pose: ScenePose; speedMps: number; route: ScenePoint[]; behaviors: SceneBehavior[]; behaviorsResolved: boolean
  assetId?: string; assetVersion?: number; legacyBehavior: JsonValue; legacyTrigger: JsonValue
}
export interface MigrationDraft {
  name?: string; description?: string; environment?: SceneEnvironment; durationS?: number; road?: SceneRoadReference | null
  provenance: SceneProvenance; actors: MigrationActorDraft[]; sourceRoad: JsonValue
}
export interface ComposerSession {
  mode: ComposerMode; readOnly: boolean; status: 'idle' | 'loading' | 'validating' | 'saving' | 'saved' | 'unknown' | 'conflict' | 'error'
  scenarioId?: string; versionId?: string; baseSha256?: string; warnings: string[]; dirty: boolean
  savedDocument?: SceneDocument; originalSnapshot?: JsonValue; migrationDraft?: MigrationDraft; historyTruncated?: boolean
}
export interface HistoryEntry { before: SceneDraft; after: SceneDraft; selectedBefore: string[]; selectedAfter: string[]; bytes: number; label: string; migrationBefore?: MigrationDraft; migrationAfter?: MigrationDraft }
export interface ComposerState extends SceneDraft { selectedIds: string[]; undo: HistoryEntry[]; redo: HistoryEntry[]; revision: number; session: ComposerSession }
export type ComposerCommand =
  | { type: 'native.road'; catalog: NativeAssetCatalog; roadMu: number }
  | { type: 'native.actor'; catalog: NativeAssetCatalog; asset: NativeAssetRef; actor: SceneActor; targetId?: string }
  | { type: 'actor.native-dynamics'; id: string; profile?: VehicleDynamicsProfile; patch?: Partial<SceneActor> }
  | { type: 'script.install'; actors: SceneActor[]; assets: ActorAssetRecord[]; script: SceneScript }
  | { type: 'script.update'; script: SceneScript }
  | { type: 'scene.update'; patch: SceneFields }
  | { type: 'scene.edit'; fields?: SceneFields; road?: SceneRoadReference | null }
  | { type: 'road.bind'; road: SceneRoadReference | null }
  | { type: 'actors.add'; actors: SceneActor[]; asset: ActorAssetRecord }
  | { type: 'actors.update'; updates: { id: string; patch: Partial<SceneActor> }[] }
  | { type: 'actors.move'; poses: { id: string; pose: ScenePose }[] }
  | { type: 'actors.remove'; ids: string[] }
  | { type: 'actors.copy'; ids: string[]; offset?: ScenePoint }
  | { type: 'actors.align'; ids?: string[]; axis: 'x' | 'y' | 'z' }
  | { type: 'actor.route'; id: string; route: ScenePoint[] }
  | { type: 'actor.behaviors'; id: string; behaviors: SceneBehavior[] }
  | { type: 'actor.asset'; id: string; asset: ActorAssetRecord }
  | { type: 'migration.fields'; patch: MigrationFields }
  | { type: 'migration.actor'; id: string; patch: MigrationActorFields }
  | { type: 'migration.asset'; id: string; asset: ActorAssetRecord }
export type MigrationFields = Partial<Pick<MigrationDraft, 'name' | 'description' | 'environment' | 'durationS' | 'road'>>
export type MigrationActorFields = Partial<Pick<MigrationActorDraft, 'name' | 'pose' | 'speedMps' | 'route' | 'behaviors' | 'behaviorsResolved'>>
const MAX_HISTORY_ENTRIES = 128, MAX_HISTORY_BYTES = 32 * 1024 * 1024, MAX_DRAFT_BYTES = 4 * 1024 * 1024
function freshDraft(): SceneDraft {
  return { schemaVersion: SCENE_CONTRACT, name: '未命名真实场景', coordinateSystem: cloneSceneValue(SCENE_COORDINATES),
    road: null, actors: [], environment: { weather: 'clear', roadState: 'dry' }, durationS: 60,
    provenance: { source: 'scene-editor-composer', tool: 'web', toolVersion: '1' } }
}
function freshSession(): ComposerSession { return { mode: 'new', readOnly: false, status: 'idle', warnings: [], dirty: false } }
function noPendingWrite(state: ComposerState) { if (['saving', 'validating', 'unknown'].includes(state.session.status)) throw new Error('场景写入尚未确认，请先等待并核对结果') }
export function createComposerState(): ComposerState { return { ...freshDraft(), selectedIds: [], undo: [], redo: [], revision: 0, session: freshSession() } }
export function resetComposer(state: ComposerState) {
  noPendingWrite(state)
  assignDraft(state, freshDraft()); state.selectedIds = []; state.undo = []; state.redo = []; state.session = freshSession(); state.revision++
}
export function composerDraft(state: ComposerState): SceneDraft {
  return cloneSceneValue({ schemaVersion: state.schemaVersion, name: state.name,
    ...(state.description === undefined ? {} : { description: state.description }), coordinateSystem: state.coordinateSystem,
    ...(state.script === undefined ? {} : { script: state.script }),
    road: state.road, actors: state.actors, environment: state.environment, durationS: state.durationS, provenance: state.provenance })
}
export const draftSnapshot = composerDraft
function assignDraft(state: ComposerState, draft: SceneDraft) {
  const copy = cloneSceneValue(draft)
  if (copy.description === undefined) delete state.description
  if (copy.script === undefined) delete state.script
  Object.assign(state, copy)
}
function editable(state: ComposerState) {
  if (state.session.status === 'unknown') throw new Error('场景写入结果未知，请先核对主平台，不能提交本地编辑或改变历史')
  if (state.session.readOnly) throw new Error('历史或原生档案只读，请显式解析后另存为新场景')
}
function dirty(state: ComposerState) { state.session.dirty = !sameSceneValue(composerDraft(state), state.session.savedDocument || freshDraft()) }
function actor(draft: SceneDraft, id: string) {
  const value = draft.actors.find(row => row.id === id)
  if (!value) throw new Error('对象不存在：' + id)
  return value
}
function actorTargets(draft: SceneDraft, ids: readonly string[]) {
  for (const id of ids) actor(draft, id)
  return draft.actors.filter(row => ids.includes(row.id))
}
function uniqueIds(draft: SceneDraft) {
  const ids = new Set(draft.actors.map(row => row.id))
  if (ids.size !== draft.actors.length) throw new Error('对象编号重复')
  if (draft.actors.filter(row => row.role === 'ego').length > 1) throw new Error('场景只能有一辆主车')
  for (const row of draft.actors) {
    if (row.role === 'ego' && row.kind !== 'vehicle') throw new Error('主车必须使用车辆资产')
    if ((row.role === 'static') !== ['traffic-light', 'obstacle', 'road-marking'].includes(row.kind)) throw new Error('静态角色仅用于交通灯、障碍物或路面标线')
    for (const behavior of row.behaviors) for (const target of [behavior.targetId, behavior.trigger.targetId]) {
      if (target !== undefined && (target === row.id || !ids.has(target))) throw new Error(`${row.name}的行为引用自身或不存在的对象`)
    }
  }
  if (draft.script) validateScriptLinks(normalizeSceneScript(draft.script), draft.actors, draft.durationS)
}
function newId(draft: SceneDraft) {
  if (!globalThis.crypto?.randomUUID) throw new Error('创建对象需要安全上下文中的唯一编号能力')
  const id = 'actor-' + crypto.randomUUID()
  if (draft.actors.some(row => row.id === id)) throw new Error('对象编号冲突，请重试本地创建')
  return id
}
function checkedAsset(asset: ActorAssetRecord) {
  if (asset.available !== true || asset.status === 'retired') throw new Error('资产原件不可用或已退役')
  if (asset.placementReady === false) throw new Error(asset.frameError || '资产坐标或制作证据尚未通过摆放核验')
  if (asset.productionBundle && asset.productionBundle.available !== true) throw new Error('资产制作包缺失或未通过核验')
  validateFrameDeclaration(asset.frameDeclaration, asset.source.sha256)
}
function patchActor(draft: SceneDraft, id: string, patch: Partial<SceneActor>) {
  const current = actor(draft, id)
  if (current.nativeBinding && patch.pose && !sameSceneValue(patch.pose, current.pose)) throw new Error('当前地图原生灯位姿固定，不支持重定位；未修改原生对象或文档位置')
  for (const key of ['id', 'role', 'kind', 'assetId', 'assetVersion', 'blueprintId', 'dynamicsProfile', 'assetDigest', 'evaluationRefs', 'nativeBinding'] as const) {
    if (Object.prototype.hasOwnProperty.call(patch, key) && !sameSceneValue(patch[key], current[key])) throw new Error('资产身份与角色不能通过普通属性修改，请显式换绑已审核资产')
  }
  Object.assign(current, cloneSceneValue(patch))
}
function apply(draft: SceneDraft, selected: string[], command: ComposerCommand): string[] {
  switch (command.type) {
    case 'native.road': {
      const catalog = checkedNativeCatalog(command.catalog)
      if (draft.actors.some(nativeReference) && (!nativeDocument(draft) || draft.provenance.sourceSha256 !== catalog.sourceSha256)) throw new Error('原生来源已漂移；当前参与者和原件保留，请新建场景或重新核对原来源，禁止静默换绑')
      draft.road = { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: catalog.source.mapName, roadMu: command.roadMu, segments: [] }
      draft.provenance = { source: NATIVE_EDITOR_SOURCE, sourceSha256: catalog.sourceSha256, tool: 'scene-editor-web', toolVersion: '1' }
      draft.environment = { ...draft.environment, nativeWeather: { source: 'CARLA native-source ' + catalog.sourceSha256, targetCarlaVersion: nativeCarlaFamily(catalog.source.serverVersion), parameters: { ...catalog.source.weather } } }
      return selected
    }
    case 'native.actor': {
      const catalog = checkedNativeCatalog(command.catalog)
      if (!nativeDocument(draft) || draft.provenance.sourceSha256 !== catalog.sourceSha256 || draft.road?.source !== 'carla-map' || draft.road.mapName !== catalog.source.mapName) throw new Error('请先绑定同一当前 CARLA 原生地图；来源不符时不能换用其他模型')
      const exact = catalog.assets.find(asset => asset.assetId === command.asset.assetId)
      if (!exact || !sameSceneValue(exact, command.asset) || !nativeReference(command.actor)
        || command.actor.assetId !== exact.assetId || command.actor.assetDigest !== exact.assetDigest || command.actor.blueprintId !== exact.blueprintId || command.actor.kind !== exact.kind || !sameSceneValue(command.actor.nativeBinding, exact.nativeBinding)) throw new Error('原生参与者未绑定当前目录的同一内容寻址版本')
      if (exact.nativeBinding && !sameSceneValue(command.actor.pose, nativeActorPose(catalog, exact, -1))) throw new Error('借用地图原生灯须保持来源中的固定位置')
      if (command.targetId) {
        const previous = actor(draft, command.targetId)
        if (previous.id !== command.actor.id || previous.role !== command.actor.role) throw new Error('显式换绑不能改变对象身份或角色')
        draft.actors[draft.actors.indexOf(previous)] = normalizeActor(command.actor)
      } else draft.actors.push(normalizeActor(command.actor))
      return [command.actor.id]
    }
    case 'actor.native-dynamics': {
      const current = actor(draft, command.id)
      if (!nativeDocument(draft) || !nativeReference(current) || current.kind !== 'vehicle' || current.nativeBinding) throw new Error('只有当前原生场景的原生车辆可显式设计动力学；自制资产须继承精确资产版本')
      const profile = command.profile === undefined ? undefined : validateVehicleDynamicsProfile(command.profile)
      if (profile && profile.blueprintId !== current.blueprintId) throw new Error('动力学档案与原生车辆蓝图不一致')
      if (command.patch) patchActor(draft, command.id, command.patch)
      const replacement = normalizeActor({ ...current, dynamicsProfile: profile ? { resourceId: profile.resourceId, resourceVersion: profile.resourceVersion, resourceType: 'vehicle' } : undefined })
      draft.actors[draft.actors.indexOf(current)] = replacement
      return selected
    }
    case 'script.install': {
      for (const asset of command.assets) checkedAsset(asset)
      const actors = command.actors.map(a => normalizeActor(a))
      for (const a of actors) {
        const asset = command.assets.find(s => s.assetId === a.assetId && s.version === a.assetVersion)
        if (!asset || asset.kind !== a.kind || (asset.blueprintId ?? null) !== (a.blueprintId ?? null) || asset.source.sha256 !== a.assetDigest || !sameSceneValue(asset.dynamicsProfile, a.dynamicsProfile)) throw new Error('剧本参与者未绑定已读回的同一精确资产')
      }
      draft.actors = actors; draft.script = normalizeSceneScript(command.script)
      return actors.filter(a => a.role === 'ego').map(a => a.id)
    }
    case 'script.update':
      draft.script = normalizeSceneScript(command.script)
      for (const a of draft.actors) a.evaluationRefs = scriptEvaluationRefs(draft.script, a.id)
      return selected
    case 'scene.update': Object.assign(draft, cloneSceneValue(command.patch)); return selected
    case 'scene.edit':
      if (command.fields) Object.assign(draft, cloneSceneValue(command.fields))
      if (Object.prototype.hasOwnProperty.call(command, 'road')) draft.road = cloneSceneValue(command.road ?? null)
      return selected
    case 'road.bind': draft.road = cloneSceneValue(command.road); return selected
    case 'actors.add':
      checkedAsset(command.asset)
      for (const row of command.actors) if (row.assetId !== command.asset.assetId || row.assetVersion !== command.asset.version || row.kind !== command.asset.kind || (row.blueprintId ?? null) !== (command.asset.blueprintId ?? null) || !sameSceneValue(row.dynamicsProfile, command.asset.dynamicsProfile))
        throw new Error('新对象与已审核资产身份不一致')
      draft.actors.push(...command.actors.map(row => normalizeActor(row))); return command.actors.map(row => row.id)
    case 'actors.update': for (const update of command.updates) patchActor(draft, update.id, update.patch); return selected
    case 'actors.move':
      actorTargets(draft, command.poses.map(update => update.id))
      if (command.poses.some(update => actor(draft, update.id).nativeBinding && !sameSceneValue(actor(draft, update.id).pose, update.pose))) throw new Error('所选组含位姿固定的地图原生灯，整组未移动；请移除该灯的选中后再编辑')
      for (const update of command.poses) actor(draft, update.id).pose = cloneSceneValue(update.pose)
      return selected
    case 'actor.route': actor(draft, command.id).route = cloneSceneValue(command.route); return selected
    case 'actor.behaviors': actor(draft, command.id).behaviors = cloneSceneValue(command.behaviors); return selected
    case 'actor.asset': {
      checkedAsset(command.asset)
      const old = actor(draft, command.id), asset = command.asset
      const replacement = normalizeActor({ ...old, kind: asset.kind, assetId: asset.assetId, assetVersion: asset.version, blueprintId: asset.blueprintId,
        assetDigest: asset.source.sha256,
        dynamicsProfile: asset.dynamicsProfile, nativeBinding: undefined })
      // The normalized actor is complete. Replacing it also removes optional fields
      // omitted by the newly bound asset instead of retaining the previous version.
      draft.actors[draft.actors.indexOf(old)] = replacement; return selected
    }
    case 'actors.remove': {
      actorTargets(draft, command.ids)
      if (draft.actors.some(row => command.ids.includes(row.id) && row.role === 'ego')) throw new Error('主车不能删除')
      const removed = new Set(command.ids)
      for (const row of draft.actors.filter(item => !removed.has(item.id))) for (const behavior of row.behaviors) {
        if ([behavior.targetId, behavior.trigger.targetId].some(target => target !== undefined && removed.has(target)))
          throw new Error(`对象被${row.name}的行为引用，请先解除引用后删除`)
      }
      draft.actors = draft.actors.filter(row => !removed.has(row.id)); return selected.filter(id => !removed.has(id))
    }
    case 'actors.copy': {
      const rows = actorTargets(draft, command.ids)
      if (rows.some(row => row.nativeBinding)) throw new Error('借用地图原生灯不能复制为新的可移动对象；原引用保留')
      if (rows.some(row => row.role === 'ego')) throw new Error('主车不能复制')
      const mapping = new Map<string, string>(), offset = command.offset || { x: 2, y: 2, z: 0 }
      for (const row of rows) mapping.set(row.id, newId(draft))
      const copies = rows.map(row => {
        const value = cloneSceneValue(row), id = mapping.get(row.id)
        if (!id) throw new Error('复制对象编号未生成')
        value.id = id; value.pose = { ...value.pose, x: value.pose.x + offset.x, y: value.pose.y + offset.y, z: value.pose.z + offset.z }
        if (draft.script) value.evaluationRefs = []
        for (const behavior of value.behaviors) {
          if (behavior.targetId && mapping.has(behavior.targetId)) behavior.targetId = mapping.get(behavior.targetId)
          if (behavior.trigger.targetId && mapping.has(behavior.trigger.targetId)) behavior.trigger.targetId = mapping.get(behavior.trigger.targetId)
        }
        return value
      })
      draft.actors.push(...copies); return copies.map(row => row.id)
    }
    case 'actors.align': {
      const rows = actorTargets(draft, command.ids || selected)
      if (rows.some(row => row.nativeBinding)) throw new Error('所选组含位姿固定的地图原生灯，整组未对齐或重定位')
      if (rows.length > 1) for (const row of rows.slice(1)) row.pose[command.axis] = rows[0]!.pose[command.axis]
      return selected
    }
    case 'migration.fields': case 'migration.actor': case 'migration.asset': return selected
  }
}
function projectedMigration(migration: MigrationDraft): SceneDraft {
  const draft = freshDraft(); draft.name = migration.name ?? ''; delete draft.description
  if (migration.description !== undefined) draft.description = migration.description
  draft.road = cloneSceneValue(migration.road ?? null); draft.provenance = cloneSceneValue(migration.provenance)
  // Missing values remain visibly incomplete, never valid save defaults.
  draft.durationS = migration.durationS ?? Number.NaN
  draft.environment = migration.environment ? cloneSceneValue(migration.environment) : { weather: 'clear' }
  draft.actors = migration.actors.filter(row => row.assetId !== undefined && row.assetVersion !== undefined && row.kind !== undefined).map(row => ({
    id: row.id, name: row.name ?? '', role: row.role, kind: row.kind!, blueprintId: row.blueprintId!, assetId: row.assetId!, assetVersion: row.assetVersion!,
    ...(row.dynamicsProfile === undefined ? {} : { dynamicsProfile: cloneSceneValue(row.dynamicsProfile) }),
    pose: cloneSceneValue(row.pose), speedMps: row.speedMps, route: cloneSceneValue(row.route), behaviors: cloneSceneValue(row.behaviors) }))
  return draft
}
function applyMigration(migration: MigrationDraft, command: ComposerCommand) {
  const get = (id: string) => { const row = migration.actors.find(item => item.id === id); if (!row) throw new Error('迁移对象不存在'); return row }
  switch (command.type) {
    case 'migration.fields': Object.assign(migration, cloneSceneValue(command.patch)); return
    case 'migration.actor': Object.assign(get(command.id), cloneSceneValue(command.patch)); return
    case 'migration.asset': {
      checkedAsset(command.asset); const row = get(command.id), asset = command.asset
      const normalized = normalizeActor({ id: row.id, role: row.role, name: row.name || asset.name, kind: asset.kind, assetId: asset.assetId, assetVersion: asset.version,
        blueprintId: asset.blueprintId, dynamicsProfile: asset.dynamicsProfile, pose: row.pose, speedMps: row.speedMps, route: row.route, behaviors: row.behaviors })
      migration.actors[migration.actors.indexOf(row)] = { ...normalized, behaviorsResolved: row.behaviorsResolved,
        legacyBehavior: cloneSceneValue(row.legacyBehavior), legacyTrigger: cloneSceneValue(row.legacyTrigger) }; return
    }
    case 'actors.move':
      command.poses.forEach(item => get(item.id))
      for (const item of command.poses) get(item.id).pose = cloneSceneValue(item.pose)
      return
    case 'actor.route': get(command.id).route = cloneSceneValue(command.route); return
    case 'actor.behaviors': get(command.id).behaviors = cloneSceneValue(command.behaviors); return
    default: throw new Error('解析副本请使用专用迁移命令，完成核对后再普通编辑')
  }
}
export function executeCommand(state: ComposerState, command: ComposerCommand) {
  editable(state)
  const before = composerDraft(state), after = cloneSceneValue(before), selectedBefore = [...state.selectedIds]
  const migrationBefore = state.session.mode === 'migration' ? cloneSceneValue(state.session.migrationDraft) : undefined
  let migrationAfter: MigrationDraft | undefined, selectedAfter: string[]
  if (migrationBefore) {
    migrationAfter = cloneSceneValue(migrationBefore); applyMigration(migrationAfter, command)
    const projected = projectedMigration(migrationAfter)
    if (projected.description === undefined) delete after.description
    Object.assign(after, projected); selectedAfter = selectedBefore
  } else {
    if (command.type.startsWith('migration.')) throw new Error('请先显式开始旧场景解析')
    selectedAfter = apply(after, selectedBefore, command); uniqueIds(after)
  }
  const size = new TextEncoder().encode(JSON.stringify(after)).length
  if (size > MAX_DRAFT_BYTES) throw new Error('场景草稿超过4 MiB，不能继续扩展当前文档')
  if (sameSceneValue(before, after) && sameSceneValue(migrationBefore, migrationAfter)) { state.selectedIds = [...selectedAfter]; return }
  const entry: HistoryEntry = { before, after, selectedBefore, selectedAfter, bytes: size + new TextEncoder().encode(JSON.stringify(before)).length, label: command.type,
    ...(migrationBefore && migrationAfter ? { migrationBefore, migrationAfter } : {}) }
  state.undo.push(entry); state.redo = []
  let bytes = state.undo.reduce((total, item) => total + item.bytes, 0)
  while (state.undo.length > MAX_HISTORY_ENTRIES || bytes > MAX_HISTORY_BYTES) {
    const removed = state.undo.shift(); if (removed) bytes -= removed.bytes
    state.session.historyTruncated = true
  }
  assignDraft(state, after); if (migrationAfter) state.session.migrationDraft = migrationAfter
  state.selectedIds = [...selectedAfter]; state.revision++; dirty(state)
}
export const execute = executeCommand
export function setSceneFields(state: ComposerState, patch: SceneFields) { executeCommand(state, { type: 'scene.update', patch }) }
export function editScene(state: ComposerState, edit: { fields?: SceneFields; road?: SceneRoadReference | null; environment?: Partial<SceneEnvironment> } & Omit<SceneFields, 'environment'>) {
  const { fields, road, ...direct } = edit
  const merged = { ...direct, ...fields }
  if (merged.environment) merged.environment = normalizeEnvironment(fields && Object.prototype.hasOwnProperty.call(fields, 'environment')
    ? merged.environment : { ...state.environment, ...merged.environment })
  executeCommand(state, { type: 'scene.edit', fields: merged as SceneFields, ...('road' in edit ? { road } : {}) })
}
export function setSceneAndRoad(state: ComposerState, fields: SceneFields, road: SceneRoadReference | null) { editScene(state, { fields, road }) }
export function setRoad(state: ComposerState, road: SceneRoadReference | null) { executeCommand(state, { type: 'road.bind', road }) }
export function selectActors(state: ComposerState, ids: readonly string[]) { state.selectedIds = [...new Set(ids)].filter(id => (state.session.mode === 'migration' ? state.session.migrationDraft?.actors : state.actors)?.some(row => row.id === id)) }
export function addActor(state: ComposerState, asset: ActorAssetRecord, role: ActorRole, at: ScenePoint & { yawDeg?: number } = { x: 0, y: 0, z: 0 }): SceneActor {
  checkedAsset(asset)
  const value = normalizeActor({ id: newId(state), role, kind: asset.kind, name: asset.name, assetId: asset.assetId, assetVersion: asset.version,
    assetDigest: asset.source.sha256, ...(state.script ? { evaluationRefs: [] } : {}),
    blueprintId: asset.blueprintId, ...(asset.dynamicsProfile === undefined ? {} : { dynamicsProfile: asset.dynamicsProfile }), pose: { ...at, yawDeg: at.yawDeg ?? 0 }, speedMps: 0, route: [], behaviors: [] })
  executeCommand(state, { type: 'actors.add', actors: [value], asset }); return state.actors.find(row => row.id === value.id)!
}
export function bindNativeRoad(state: ComposerState, catalog: NativeAssetCatalog, roadMu: number) {
  if (!Number.isFinite(roadMu) || roadMu < .1 || roadMu > .9) throw new Error('请明确填写0.1至0.9的路面设计 μ；此值不是原生材料回读')
  executeCommand(state, { type: 'native.road', catalog, roadMu })
}
export function addNativeActor(state: ComposerState, catalog: NativeAssetCatalog, asset: NativeAssetRef, role: ActorRole, spawnIndex: number, targetId?: string) {
  const previous = targetId ? state.actors.find(actor => actor.id === targetId) : undefined
  if (targetId && !previous) throw new Error('显式换绑对象不存在')
  const actor = normalizeActor({ ...previous, id: previous?.id ?? newId(state), role, kind: asset.kind, name: previous?.name ?? asset.name, assetId: asset.assetId, assetVersion: asset.assetVersion,
    assetDigest: asset.assetDigest, blueprintId: asset.blueprintId,
    nativeBinding: asset.nativeBinding ? cloneSceneValue(asset.nativeBinding) : undefined, dynamicsProfile: undefined,
    pose: nativeActorPose(catalog, asset, spawnIndex), speedMps: previous?.speedMps ?? 0, route: previous?.route ?? [], behaviors: previous?.behaviors ?? [], ...(state.script ? { evaluationRefs: previous?.evaluationRefs ?? [] } : {}) })
  executeCommand(state, { type: 'native.actor', catalog, asset, actor, ...(targetId ? { targetId } : {}) }); return state.actors.find(value => value.id === actor.id)!
}
export function initializeNativeScript(state: ComposerState) {
  const ego = state.actors.find(actor => actor.role === 'ego')
  if (!nativeDocument(state) || state.road?.source !== 'carla-map' || !ego) throw new Error('请先绑定当前原生地图并添加主车，再建立自定义剧本')
  if (state.script) throw new Error('当前已有剧本，请直接编辑；未覆盖现有事件和判定')
  updateScript(state, { schemaVersion: 'aw-hil.scene-script/1', template: 'custom', stopLines: [], events: [], evaluations: [
    { id: 'collision-zero', actorId: ego.id, metric: 'collision-count', comparison: 'at-most', threshold: 0, required: true },
  ] })
}
export function bindNativeActorDynamics(state: ComposerState, id: string, profile?: VehicleDynamicsProfile, patch?: Partial<SceneActor>) {
  executeCommand(state, { type: 'actor.native-dynamics', id, profile, patch })
}
export function updateActor(state: ComposerState, id: string, patch: Partial<SceneActor>) { executeCommand(state, { type: 'actors.update', updates: [{ id, patch }] }) }
export function installScript(state: ComposerState, actors: SceneActor[], assets: ActorAssetRecord[], script: SceneScript) { executeCommand(state, { type: 'script.install', actors, assets, script }) }
export function updateScript(state: ComposerState, script: SceneScript) { executeCommand(state, { type: 'script.update', script }) }
export function editActor(state: ComposerState, id: string, patch: Omit<Partial<SceneActor>, 'pose'> & { pose?: Partial<ScenePose> }) {
  const current = state.actors.find(row => row.id === id)
  if (!current) throw new Error('对象不存在')
  updateActor(state, id, { ...patch, ...(patch.pose ? { pose: { ...current.pose, ...patch.pose } } : {}) } as Partial<SceneActor>)
}
export function moveActors(state: ComposerState, poses: { id: string; pose: ScenePose }[]) { executeCommand(state, { type: 'actors.move', poses }) }
export function bindActorAsset(state: ComposerState, id: string, asset: ActorAssetRecord) { executeCommand(state, { type: 'actor.asset', id, asset }) }
/** Explicit immutable version replacement. Keeps the actor identity, pose, route and behaviors. */
export function replaceActorAssetVersion(state: ComposerState, id: string, asset: ActorAssetRecord) {
  const actor = state.actors.find(row => row.id === id)
  if (!actor) throw new Error('对象不存在')
  if (asset.available !== true || asset.status !== 'active') throw new Error('只能使用已登记且原件可用的有效资产版本')
  if (asset.assetId !== actor.assetId || asset.kind !== actor.kind) throw new Error('版本替换只能使用同一资产和同一种类')
  if (asset.version === actor.assetVersion) throw new Error('对象已使用该资产版本')
  bindActorAsset(state, id, asset)
}
export function setActorRoute(state: ComposerState, id: string, route: ScenePoint[]) { executeCommand(state, { type: 'actor.route', id, route }) }
export function setActorBehaviors(state: ComposerState, id: string, behaviors: SceneBehavior[]) { executeCommand(state, { type: 'actor.behaviors', id, behaviors }) }
export function removeActors(state: ComposerState, ids: string[]) { executeCommand(state, { type: 'actors.remove', ids }) }
export function copyActors(state: ComposerState, ids: string[], offset?: ScenePoint) { executeCommand(state, { type: 'actors.copy', ids, offset }) }
export function alignActors(state: ComposerState, axis: 'x' | 'y' | 'z') { executeCommand(state, { type: 'actors.align', axis }) }
export function undo(state: ComposerState) {
  editable(state); const entry = state.undo.pop(); if (!entry) return
  state.redo.push(entry); assignDraft(state, entry.before); if (entry.migrationBefore) state.session.migrationDraft = cloneSceneValue(entry.migrationBefore)
  state.selectedIds = [...entry.selectedBefore]; state.revision++; dirty(state)
}
export function redo(state: ComposerState) {
  editable(state); const entry = state.redo.pop(); if (!entry) return
  state.undo.push(entry); assignDraft(state, entry.after); if (entry.migrationAfter) state.session.migrationDraft = cloneSceneValue(entry.migrationAfter)
  state.selectedIds = [...entry.selectedAfter]; state.revision++; dirty(state)
}
export function snapshot(state: ComposerState): SceneDocument {
  if (state.session.mode === 'migration' || state.session.mode === 'legacy' || state.session.mode === 'native') throw new Error('档案仍有未解析字段，请完成显式解析后另存')
  return normalizeSceneDocument(composerDraft(state))
}
export function validateComposer(state: ComposerState): string[] {
  const issues: string[] = []
  if (!state.road) issues.push('未绑定道路')
  if (!state.actors.some(row => row.role === 'ego')) issues.push('缺少主车')
  if (issues.length) return issues
  try { snapshot(state) } catch (error) { issues.push(error instanceof Error ? error.message : '场景内容无效') }
  return issues
}
export function installComposerDocument(state: ComposerState, document: SceneDocument, session: ComposerSession) {
  const canonical = normalizeSceneDocument(document)
  assignDraft(state, canonical); state.selectedIds = []; state.undo = []; state.redo = []; state.revision++
  state.session = cloneSceneValue(session); state.session.savedDocument = cloneSceneValue(canonical); state.session.dirty = false
}
export function installReadOnlySource(state: ComposerState, session: ComposerSession) {
  assignDraft(state, freshDraft()); state.selectedIds = []; state.undo = []; state.redo = []; state.revision++; state.session = cloneSceneValue(session)
}
export function restoreDocument(state: ComposerState, document: SceneDocument) {
  editable(state); noPendingWrite(state); const normalized = normalizeSceneDocument(document)
  assignDraft(state, normalized); state.selectedIds = []; state.undo = []; state.redo = []; state.revision++; state.session = freshSession(); dirty(state)
}
export function forkComposer(state: ComposerState, resolvedDocument?: SceneDocument) {
  noPendingWrite(state)
  if (!resolvedDocument && (state.session.mode === 'legacy' || state.session.mode === 'native')) throw new Error('旧或原生档案缺少完整制作文档，请显式解析全部缺项后另存')
  const document = normalizeSceneDocument(resolvedDocument || composerDraft(state))
  assignDraft(state, document); state.selectedIds = []; state.undo = []; state.redo = []; state.revision++; state.session = freshSession(); dirty(state)
}
export function acknowledgeComposerSave(state: ComposerState, document: SceneDocument, scenarioId: string, sha256: string) {
  state.session = { ...state.session, mode: 'draft', readOnly: false, status: 'saved', scenarioId, baseSha256: sha256,
    savedDocument: cloneSceneValue(document), warnings: [], dirty: !sameSceneValue(composerDraft(state), document) }
  delete state.session.versionId
}
export function beginLegacyMigration(state: ComposerState) {
  noPendingWrite(state)
  if (state.session.mode !== 'legacy' || !state.session.migrationDraft) throw new Error('只有旧普通场景可开始显式解析，原生采集档案保持只读')
  state.session = { ...state.session, mode: 'migration', readOnly: false, status: 'idle', dirty: true }
  delete state.session.scenarioId; delete state.session.versionId; delete state.session.baseSha256; delete state.session.savedDocument
  assignDraft(state, projectedMigration(state.session.migrationDraft!)); state.undo = []; state.redo = []; state.selectedIds = []; state.revision++
}
export function resolveMigrationActor(state: ComposerState, id: string, asset: ActorAssetRecord) { executeCommand(state, { type: 'migration.asset', id, asset }) }
export function setMigrationActor(state: ComposerState, id: string, patch: MigrationActorFields) { executeCommand(state, { type: 'migration.actor', id, patch }) }
export function setMigrationFields(state: ComposerState, patch: MigrationFields) { executeCommand(state, { type: 'migration.fields', patch }) }
export function finishMigration(state: ComposerState) {
  editable(state); noPendingWrite(state)
  const migration = state.session.migrationDraft
  if (state.session.mode !== 'migration' || !migration) throw new Error('未开始旧场景解析')
  if (!migration.environment || migration.durationS === undefined || !migration.road) throw new Error('请明确核对环境、道路与时长，不能自动补全')
  if (migration.actors.some(row => !row.assetId || row.assetVersion === undefined || !row.behaviorsResolved)) throw new Error('每个旧对象都须明确绑定资产版本并复核原始行为')
  const resolved = projectedMigration(migration), document = normalizeSceneDocument(resolved)
  forkComposer(state, document)
}
