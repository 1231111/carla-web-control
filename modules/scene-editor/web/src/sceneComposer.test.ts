import { reactive } from 'vue'
import { describe, expect, it } from 'vitest'
import { addActor, alignActors, COMPOSER_HISTORY_LIMIT, copyActors, createComposerState, draftSnapshot, editActor, editScene,
  removeActors, replaceActorAssetVersion, undo, redo, snapshot, restoreDocument, selectActors, updateActor, validateComposer,
  type ComposerState, type SceneActor, type SceneDocument } from './sceneComposer'
import type { ActorAssetRecord } from './assetTypes'

const asset = (kind: ActorAssetRecord['kind'] = 'vehicle', id = 'car'): ActorAssetRecord => ({
  schemaVersion: 'aw-hil.actor-asset/1', assetId: id, version: 1, kind, blueprintId: `${kind}.real`,
  name: kind === 'vehicle' ? '测试车辆' : kind === 'pedestrian' ? '测试行人' : '测试静态物',
  dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 },
  collision: { shape: 'box', dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 }, center: { x: 0, y: 0, z: 0 } },
  physics: [], license: { name: '已核验', reference: 'fixture' },
  source: { fileName: 'real.glb', sha256: 'a'.repeat(64), origin: 'fixture' }, available: true,
})
const road = () => ({ schemaVersion: 'aw-hil.road-reference/1' as const, source: 'opendrive' as const,
  fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .8, segments: [] })
function ready() { const state = createComposerState(); editScene(state, { road: road() }); const ego = addActor(state, asset(), 'ego'); return { state, egoId: ego.id } }
const actor = (state: ComposerState, id: string) => state.actors.find(row => row.id === id)!
const route = () => [{ x: 0, y: 0, z: 0 }, { x: 20, y: 0, z: 0 }]
const speedBehavior = () => ({ action: 'set-speed', speedMps: 10, trigger: { type: 'time', value: 5, comparison: 'at-least' } })
function stable(state: ComposerState) { return JSON.stringify(state) }

describe('真实场景文档编排 · 原子编辑和草稿历史', () => {
  it('无道路或无主车可以编辑草稿，禁止导出为完整文档', () => {
    const state = createComposerState()
    expect(validateComposer(state)).toEqual(['未绑定道路', '缺少主车'])
    editScene(state, { name: '', description: '未完成草稿' })
    expect(state.description).toBe('未完成草稿')
    expect(() => snapshot(state)).toThrow('场景名称')
    undo(state); expect(state.description).toBe(''); expect(state.name).toBe('未命名真实场景')
  })
  it('首个主车和道路的撤销、重做能精确回到初始无主车/无路状态', () => {
    const state = createComposerState(), initial = stable(state)
    const ego = addActor(state, asset(), 'ego'); editScene(state, { road: road() })
    undo(state); expect(state.road).toBeNull(); expect(state.actors[0]?.id).toBe(ego.id)
    undo(state); expect(state.actors).toHaveLength(0); expect(state.road).toBeNull()
    redo(state); redo(state); expect(snapshot(state).actors[0]?.id).toBe(ego.id)
    expect(initial).toContain('"road":null')
  })
  it('点放位姿及航向原子提交，草稿快照不包含选择与历史也不伪装完整文档', () => {
    const state = createComposerState(), before = draftSnapshot(state)
    expect(before.road).toBeNull(); expect(before.actors).toEqual([])
    const placed = addActor(state, asset(), 'ego', { x: 10, y: 20, z: 0, yawDeg: 75 })
    expect(placed.pose.yawDeg).toBe(75); expect(state.undo).toHaveLength(1)
    expect(Object.keys(draftSnapshot(state))).not.toContain('selectedIds')
    expect(() => snapshot(state)).toThrow('未绑定道路')
    undo(state); expect(draftSnapshot(state)).toEqual(before)
  })
  it('名称、部分位姿、速度、路线及行为在一次命令内原子修改，撤销恢复全部字段', () => {
    const { state, egoId } = ready(), before = snapshot(state), count = state.undo.length
    editActor(state, egoId, { name: '重命名主车', pose: { x: 10, yawDeg: 40 }, speedMps: 12, route: route(), behaviors: [speedBehavior()] })
    expect(state.undo.length).toBe(count + 1)
    expect(actor(state, egoId).pose).toEqual({ x: 10, y: 0, z: 0, yawDeg: 40 })
    undo(state); expect(snapshot(state)).toEqual(before)
    redo(state); expect(actor(state, egoId).behaviors[0]?.action).toBe('set-speed'); expect(actor(state, egoId).route).toHaveLength(2)
  })
  it('环境、时长、说明与道路摩擦同一次编辑可撤销且保留未改环境字段', () => {
    const { state } = ready(), original = snapshot(state)
    editScene(state, { name: '雨天场景', description: '人工设计记录', durationS: 120,
      environment: { weather: 'rain', rain: .6, fog: .2, clockTime: '18:30', lighting: 'dusk' }, road: { ...road(), roadMu: .35 } })
    expect(state.environment.roadState).toBe('dry'); expect(state.environment.clockTime).toBe('18:30')
    expect(state.road?.roadMu).toBe(.35)
    undo(state); expect(snapshot(state)).toEqual(original)
    redo(state); expect(state.durationS).toBe(120); expect(state.road?.roadMu).toBe(.35)
  })
  it('单路线点及未补跟车目标可作中间草稿，完整校验指出未完成项', () => {
    const { state, egoId } = ready()
    editActor(state, egoId, { route: [route()[0]!], behaviors: [{ action: 'follow', trigger: { type: 'distance', value: 10, comparison: 'at-most' } }] })
    expect(actor(state, egoId).route).toHaveLength(1)
    expect(validateComposer(state).join('；')).toContain('路线至少需要两个点')
    expect(validateComposer(state).join('；')).toContain('跟车须指定目标车辆')
    expect(validateComposer(state).join('；')).toContain('距离触发')
    expect(() => snapshot(state)).toThrow('路线')
  })
  it('非法数值编辑及未知字段在提交前拒绝，不修改场景、undo或redo', () => {
    const { state, egoId } = ready(); editActor(state, egoId, { name: '曾编辑' }); undo(state)
    const before = stable(state)
    expect(() => updateActor(state, egoId, { speedMps: 4, pose: { x: 10, yawDeg: 200 } })).toThrow('航向无效')
    expect(() => editActor(state, egoId, { pose: { y: Infinity } })).toThrow('有限米制')
    expect(() => editScene(state, { environment: { rain: 2 } })).toThrow('0 至 1')
    expect(() => editScene(state, { durationS: 0 })).toThrow('时长')
    expect(() => editScene(state, { road: { ...road(), roadMu: .95 } })).toThrow('摩擦')
    expect(() => editActor(state, egoId, { unknown: true } as any)).toThrow('不支持')
    expect(stable(state)).toBe(before)
  })
  it('零变化编辑和空多选操作不堆积历史，撤销后新修改清空redo', () => {
    const { state, egoId } = ready(), count = state.undo.length
    editActor(state, egoId, { pose: { x: 0 } }); editScene(state, { name: state.name }); copyActors(state, []); removeActors(state, []); alignActors(state, 'x')
    expect(state.undo.length).toBe(count)
    editActor(state, egoId, { speedMps: 5 }); undo(state); expect(state.redo).toHaveLength(1)
    editScene(state, { description: '新分支' }); expect(state.redo).toHaveLength(0)
  })
  it('选择不是业务修改，去重/过滤过期ID；对齐是单次可撤销命令', () => {
    const { state } = ready(); const a = addActor(state, asset('vehicle', 'car-a'), 'traffic', { x: 4, y: 3, z: 0 })
    const b = addActor(state, asset('vehicle', 'car-b'), 'traffic', { x: 8, y: 6, z: 0 }), count = state.undo.length
    selectActors(state, [a.id, b.id, a.id, 'missing'])
    expect(state.selectedIds).toEqual([a.id, b.id]); expect(state.undo.length).toBe(count)
    alignActors(state, 'x'); expect(actor(state, b.id).pose.x).toBe(4)
    undo(state); expect(actor(state, b.id).pose.x).toBe(8); expect(state.selectedIds).toEqual([a.id, b.id])
  })
  it('主车不能删除复制，静态对象不得成为驾驶角色或携带路线', () => {
    const { state, egoId } = ready(), before = stable(state)
    expect(() => removeActors(state, [egoId])).toThrow('主车')
    expect(() => copyActors(state, [egoId])).toThrow('主车')
    expect(() => addActor(state, asset('obstacle', 'barrier'), 'traffic')).toThrow('静态角色')
    expect(stable(state)).toBe(before)
    const barrier = addActor(state, asset('obstacle', 'barrier'), 'static')
    expect(() => editActor(state, barrier.id, { speedMps: 1 })).toThrow('静态对象')
    expect(() => editActor(state, barrier.id, { route: route() })).toThrow('静态对象')
  })
  it('删除被引用对象默认拒绝，明确删除关联行为后可整体撤销', () => {
    const { state, egoId } = ready(), target = addActor(state, asset('vehicle', 'lead'), 'traffic')
    editActor(state, egoId, { behaviors: [{ action: 'follow', targetId: target.id, trigger: { type: 'distance', value: 10, targetId: target.id, comparison: 'at-most' } }, speedBehavior()] })
    const before = snapshot(state), history = state.undo.length
    expect(() => removeActors(state, [target.id])).toThrow('行为引用')
    expect(state.undo.length).toBe(history)
    removeActors(state, [target.id], { removeReferences: true })
    expect(state.actors).toHaveLength(1); expect(actor(state, egoId).behaviors).toEqual([speedBehavior()])
    undo(state); expect(snapshot(state)).toEqual(before)
    redo(state); expect(state.actors).toHaveLength(1)
  })
  it('拒绝行为引用自身/缺失对象或跟随行人，降低时长保留草稿但阻止保存', () => {
    const { state, egoId } = ready(), pedestrian = addActor(state, asset('pedestrian', 'walker'), 'traffic')
    const action = (targetId: string) => ({ action: 'follow', targetId, trigger: { type: 'time', value: 5, comparison: 'at-least' } })
    expect(() => editActor(state, egoId, { behaviors: [action(egoId)] })).toThrow('自身')
    expect(() => editActor(state, egoId, { behaviors: [action('absent')] })).toThrow('不存在')
    expect(() => editActor(state, egoId, { behaviors: [action(pedestrian.id)] })).toThrow('车辆')
    editActor(state, egoId, { behaviors: [speedBehavior()] }); editScene(state, { durationS: 3 })
    expect(validateComposer(state).join('')).toContain('触发时间超过')
  })
  it('多选复制重新映射组内引用、保留外部引用并平移路线，撤销恢复选区', () => {
    const { state, egoId } = ready(), leader = addActor(state, asset('vehicle', 'lead'), 'traffic')
    const follower = addActor(state, asset('vehicle', 'follow'), 'traffic')
    editActor(state, follower.id, { route: route(), behaviors: [{ action: 'follow', targetId: leader.id, trigger: { type: 'distance', targetId: egoId, value: 10, comparison: 'at-most' } }] })
    selectActors(state, [leader.id, follower.id])
    const copies = copyActors(state, state.selectedIds), copiedFollower = copies.find(row => row.assetId === 'follow')!, copiedLeader = copies.find(row => row.assetId === 'lead')!
    expect(copiedFollower.behaviors[0].targetId).toBe(copiedLeader.id)
    expect(copiedFollower.behaviors[0].trigger.targetId).toBe(egoId)
    expect(copiedFollower.route).toEqual([{ x: 2, y: 2, z: 0 }, { x: 22, y: 2, z: 0 }])
    undo(state); expect(state.selectedIds).toEqual([leader.id, follower.id]); expect(state.actors).toHaveLength(3)
  })
  it('100个真实资产实例可编辑对齐复制，历史长度有界且undo/redo独立', () => {
    const { state } = ready()
    for (let i = 0; i < 99; i++) addActor(state, asset('pedestrian', `ped-${i}`), 'traffic', { x: i, y: i, z: 0 })
    expect(state.actors).toHaveLength(100); expect(state.undo.length).toBeLessThanOrEqual(COMPOSER_HISTORY_LIMIT)
    selectActors(state, state.actors.slice(1, 4).map(row => row.id)); alignActors(state, 'x'); copyActors(state, state.selectedIds)
    expect(state.actors).toHaveLength(103); undo(state); expect(state.actors).toHaveLength(100)
    redo(state); expect(state.actors).toHaveLength(103)
  })
  it('Vue响应式草稿和传入数组均可安全复制，命令结果不被外部修改污染', () => {
    const state = reactive(createComposerState()), vehicle = reactive(asset()), suppliedRoute = reactive(route())
    editScene(state, { road: reactive(road()) }); const ego = addActor(state, vehicle, 'ego')
    editActor(state, ego.id, { route: suppliedRoute, behaviors: reactive([speedBehavior()]) })
    suppliedRoute[0]!.x = 999
    expect(actor(state, ego.id).route[0]!.x).toBe(0)
    expect(() => structuredClone(snapshot(state))).not.toThrow()
    undo(state); expect(actor(state, ego.id).route).toEqual([])
  })
})

describe('精确资产、动力学绑定与文档恢复', () => {
  it('点放复制精确动力学版本，不给旧资产补绑，不向原资产回写', () => {
    const state = createComposerState(), vehicle = asset()
    vehicle.dynamicsProfile = { resourceId: 'dynamics-car', resourceVersion: 2, resourceType: 'vehicle' }
    const ego = addActor(state, vehicle, 'ego'); vehicle.dynamicsProfile.resourceVersion = 3
    expect(ego.dynamicsProfile?.resourceVersion).toBe(2)
    const legacy = addActor(state, asset('vehicle', 'legacy'), 'traffic')
    expect(Object.prototype.hasOwnProperty.call(legacy, 'dynamicsProfile')).toBe(false)
  })
  it('资产身份和动力学引用不能经属性更换或清空，失败历史不变', () => {
    const state = createComposerState(), vehicle = asset(); vehicle.dynamicsProfile = { resourceId: 'dynamics-car', resourceVersion: 1, resourceType: 'vehicle' }
    const ego = addActor(state, vehicle, 'ego'), before = stable(state)
    expect(() => updateActor(state, ego.id, { dynamicsProfile: { ...vehicle.dynamicsProfile!, resourceVersion: 2 } })).toThrow('资产库创建新版本')
    expect(() => updateActor(state, ego.id, { dynamicsProfile: undefined })).toThrow('资产库创建新版本')
    expect(() => editActor(state, ego.id, { assetVersion: 2 })).toThrow('资产身份')
    expect(stable(state)).toBe(before)
  })
  it('非车辆资产不能携带动力学档案，非法主车种类不进入历史', () => {
    const state = createComposerState(), pedestrian = asset('pedestrian')
    pedestrian.dynamicsProfile = { resourceId: 'dynamics-car', resourceVersion: 1, resourceType: 'vehicle' }
    expect(() => addActor(state, pedestrian, 'traffic')).toThrow('只有车辆资产')
    delete pedestrian.dynamicsProfile
    expect(() => addActor(state, pedestrian, 'ego')).toThrow('主车必须')
    expect(state.actors).toHaveLength(0); expect(state.undo).toHaveLength(0)
  })
  it('动力学绑定随复制、撤销、重做及完整文档恢复保留', () => {
    const { state } = ready(), vehicle = asset('vehicle', 'bound')
    vehicle.dynamicsProfile = { resourceId: 'dynamics-car', resourceVersion: 1, resourceType: 'vehicle' }
    const traffic = addActor(state, vehicle, 'traffic'); copyActors(state, [traffic.id])
    expect(state.actors[2]?.dynamicsProfile).toEqual(vehicle.dynamicsProfile)
    undo(state); redo(state)
    const restored = createComposerState(); restoreDocument(restored, snapshot(state))
    expect(restored.actors.map(row => row.dynamicsProfile)).toEqual(state.actors.map(row => row.dynamicsProfile))
    expect(restored.undo).toEqual([]); expect(restored.redo).toEqual([])
  })
  it('内置地图与外部道路都可恢复，元数据、环境和坐标约定无损保留', () => {
    const { state } = ready(), document = snapshot(state)
    document.road = { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town03', roadMu: .6, segments: [] }
    document.provenance = { source: '经确认的制作来源', sourceSha256: 'b'.repeat(64), tool: 'authoring-tool', toolVersion: '2' }
    document.environment = { weather: 'fog', timeOfDay: 'morning', clockTime: '07:30', rain: .1, snow: 0, fog: .5, roadState: 'wet', lighting: 'day' }
    document.description = '恢复记录'; restoreDocument(state, document)
    expect(snapshot(state)).toEqual(document)
    document.actors[0]!.pose.x = 999
    expect(state.actors[0]?.pose.x).toBe(0)
    const external = { ...snapshot(state), road: road() }; restoreDocument(state, external); expect(snapshot(state)).toEqual(external)
  })
  it('明确的空说明与省略说明分别恢复，不在读回后静默改变文档字段', () => {
    const { state } = ready(), document = snapshot(state)
    expect(Object.prototype.hasOwnProperty.call(document, 'description')).toBe(false)
    restoreDocument(state, { ...document, description: '' })
    expect(Object.prototype.hasOwnProperty.call(snapshot(state), 'description')).toBe(true)
    expect(snapshot(state).description).toBe('')
    restoreDocument(state, document)
    expect(Object.prototype.hasOwnProperty.call(snapshot(state), 'description')).toBe(false)
  })
  it('恢复坏schema、字段或引用时保留当前场景和全部历史', () => {
    const { state, egoId } = ready(); editActor(state, egoId, { speedMps: 5 }); undo(state)
    const before = stable(state), document = snapshot(state)
    expect(() => restoreDocument(state, { ...document, schemaVersion: 'wrong' } as any)).toThrow('不支持')
    expect(() => restoreDocument(state, { ...document, unknown: true } as any)).toThrow('不支持')
    expect(() => restoreDocument(state, { ...document, coordinateSystem: { ...document.coordinateSystem, yawUnit: 'rad' } } as any)).toThrow('坐标约定')
    const bad = JSON.parse(JSON.stringify(document)) as SceneDocument; bad.actors[0]!.behaviors = [{ action: 'follow', targetId: 'missing', trigger: { type: 'time', value: 0, comparison: 'at-least' } }]
    expect(() => restoreDocument(state, bad)).toThrow('不存在')
    expect(stable(state)).toBe(before)
  })
  it('恢复后首次编辑可撤回至完整原文档，未完成草稿不被误作读回通过', () => {
    const { state } = ready(), original = snapshot(state), restored = createComposerState()
    restoreDocument(restored, original); editScene(restored, { name: '修改后' }); undo(restored)
    expect(snapshot(restored)).toEqual(original)
    const incomplete = { ...original, actors: [] }
    expect(() => restoreDocument(restored, incomplete)).toThrow('缺少主车')
  })
})


describe('精确资产版本替换', () => {
  const replacement = () => ({ ...asset(), status: 'active' as const, physics: ['wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio'].map(key => ({ key, value: null, unit: '未接入', source: 'fixture', effect: 'unavailable' as const, reason: '未接入' })) })
  it('保留主车身份、位姿、路线和行为引用，版本及动力学整体替换并可撤销重做', () => {
    const { state, egoId } = ready()
    const other = addActor(state, asset('vehicle', 'lead'), 'traffic')
    editActor(state, egoId, { pose: { x: 12, yawDeg: 25 }, route: route(), behaviors: [speedBehavior()] })
    editActor(state, other.id, { behaviors: [{ action: 'follow', targetId: egoId, trigger: { type: 'distance', value: 4, comparison: 'at-most', targetId: egoId } }] })
    const before = snapshot(state), next = { ...replacement(), version: 2, blueprintId: 'vehicle.updated', dynamicsProfile: { resourceId: 'dyn', resourceVersion: 3, resourceType: 'vehicle' as const } }
    replaceActorAssetVersion(state, egoId, next)
    expect(actor(state, egoId)).toEqual({ ...before.actors[0], assetVersion: 2, blueprintId: 'vehicle.updated', dynamicsProfile: next.dynamicsProfile })
    expect(actor(state, other.id).behaviors[0].targetId).toBe(egoId)
    undo(state); expect(snapshot(state)).toEqual(before)
    redo(state); expect(actor(state, egoId).assetVersion).toBe(2)
    replaceActorAssetVersion(state, egoId, replacement())
    expect(actor(state, egoId).dynamicsProfile).toBeUndefined()
  })
  it('无效、退役、缺件、跨资产、跨种类和相同版本均原子拒绝', () => {
    const { state, egoId } = ready(), before = stable(state), next = { ...replacement(), version: 2 }
    for (const bad of [{ ...next, status: 'retired' }, { ...next, available: false }, { ...next, assetId: 'elsewhere' }, { ...next, kind: 'pedestrian' }, { ...next, version: 1 }, { ...next, version: 0 }]) {
      expect(() => replaceActorAssetVersion(state, egoId, bad as ActorAssetRecord)).toThrow()
      expect(stable(state)).toBe(before)
    }
  })
})
