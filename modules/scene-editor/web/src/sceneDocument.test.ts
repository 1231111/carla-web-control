import { describe, expect, it } from 'vitest'
import { cloneSceneValue, normalizeActor, normalizeBehaviorAction, normalizeBehaviorTrigger, normalizeSceneDocument, sameSceneValue,
  type SceneDocument, type SceneBehavior } from './sceneDocument'

function document(): SceneDocument {
  return { schemaVersion: 'aw-hil.scene-document/1', name: '完整制作文档', description: '',
    coordinateSystem: { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' },
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .45,
      segments: [{ roadId: '1', startM: 10, endM: 20, roadMu: .3 }],
      parameters: { template: 'straight', lengthM: 100, lanesPerDirection: 2, laneWidthM: 3.5, shoulderWidthM: 1,
        sidewalkWidthM: 2, marking: 'broken', signals: [{ x: 1, y: 2, z: 3, yawDeg: 45 }] } },
    actors: [{ id: 'ego', name: '主车', role: 'ego', kind: 'vehicle', assetId: 'car', assetVersion: 3, blueprintId: 'vehicle.verified',
      pose: { x: 1.25, y: 2, z: .5, yawDeg: 90 }, speedMps: 5, route: [{ x: 1, y: 2, z: 3 }, { x: 20, y: 40, z: 5 }],
      behaviors: [{ action: 'cut-in', targetId: 'other', speedMps: 4, trigger: { type: 'distance', targetId: 'other', comparison: 'at-most', value: 4 } }] },
      { id: 'other', name: '其他车辆', role: 'traffic', kind: 'vehicle', assetId: 'car', assetVersion: 3, blueprintId: 'vehicle.verified',
        pose: { x: 20, y: 40, z: 5, yawDeg: -90 }, speedMps: 2, route: [], behaviors: [] }],
    environment: { weather: 'snow', timeOfDay: 'morning', clockTime: '07:30', rain: .1, snow: .8, fog: .4, roadState: 'snow-covered', lighting: 'dusk' },
    durationS: 400, provenance: { source: 'reviewed-file', sourceSha256: 'b'.repeat(64), tool: '编辑器', toolVersion: '1.0' } }
}

describe('SceneDocument完整类型与既有契约', () => {
  it('所有环境、道路、来源及契约允许的行为字段无损往返', () => {
    const original = document(); expect(normalizeSceneDocument(original)).toEqual(original)
    const copy = cloneSceneValue(original); copy.actors[0]!.pose.x = 999
    expect(original.actors[0]!.pose.x).toBe(1.25)
    expect(normalizeSceneDocument({ ...original, description: undefined }).description).toBeUndefined()
    expect(normalizeSceneDocument({ ...original, description: '' }).description).toBe('')
  })
  it('只补合同明确默认值，绝不补道路、资产版本或时长', () => {
    const input: Record<string, unknown> = cloneSceneValue(document()) as unknown as Record<string, unknown>
    delete input.coordinateSystem
    const actors = input.actors as Record<string, unknown>[]; delete actors[1]!.route; delete actors[1]!.behaviors
    const normalized = normalizeSceneDocument(input)
    expect(normalized.coordinateSystem.type).toBe('ENU'); expect(normalized.actors[1]!.route).toEqual([])
    for (const key of ['road', 'durationS', 'provenance']) {
      const missing = { ...input }; delete missing[key]
      expect(() => normalizeSceneDocument(missing)).toThrow()
    }
    delete actors[0]!.assetVersion; expect(() => normalizeSceneDocument(input)).toThrow('资产')
  })
  it('内置地图与外部引用保持互斥，μ分段和道路参数严格验证', () => {
    const original = document(); original.road = { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town03', roadMu: .6, segments: [] }
    expect(normalizeSceneDocument(original).road).toEqual(original.road)
    expect(() => normalizeSceneDocument({ ...original, road: { ...original.road, fileSha256: 'a'.repeat(64) } })).toThrow('内置地图')
    const bad = document(); bad.road.segments.push({ roadId: '1', startM: 12, endM: 15, roadMu: .3 })
    expect(() => normalizeSceneDocument(bad)).toThrow('分段')
  })
  it.each(['NaN', 'boolean', 'extra', 'role', 'one-point', 'static', 'cyclist', 'self', 'follow-kind', 'late-time'])('拒绝非法文档：%s', mode => {
    const d = document()
    if (mode === 'NaN') d.actors[0]!.pose.y = Number.NaN
    if (mode === 'boolean') Object.assign(d.actors[0]!, { assetVersion: true })
    if (mode === 'extra') Object.assign(d.environment, { injected: 1 })
    if (mode === 'role') d.actors[0]!.kind = 'pedestrian'
    if (mode === 'one-point') d.actors[0]!.route.pop()
    if (mode === 'static') Object.assign(d.actors[1]!, { kind: 'traffic-light', role: 'static' })
    if (mode === 'cyclist') Object.assign(d.actors[1]!, { kind: 'cyclist', assetId: 'bike', blueprintId: 'vehicle.bike', speedMps: 11 })
    if (mode === 'self') d.actors[0]!.behaviors[0]!.trigger.targetId = 'ego'
    if (mode === 'follow-kind') { d.actors[0]!.behaviors[0]!.action = 'follow'; Object.assign(d.actors[1]!, { kind: 'pedestrian', assetId: 'person', blueprintId: 'walker.person' }) }
    if (mode === 'late-time') d.actors[0]!.behaviors[0]!.trigger = { type: 'time', value: 401, comparison: 'at-least' }
    expect(() => normalizeSceneDocument(d)).toThrow()
  })
  it('切换触发清除非法参照，动作保留契约允许字段但stop移除非零速度', () => {
    const original: SceneBehavior = { action: 'cut-in', targetId: 'other', speedMps: 4, trigger: { type: 'distance', value: 2, targetId: 'other', comparison: 'at-most' } }
    const changed = normalizeBehaviorTrigger(original, 'time')
    expect(changed.trigger.targetId).toBeUndefined(); expect(original.trigger.targetId).toBe('other')
    expect(normalizeBehaviorAction(original, 'wrong-way')).toEqual({ ...original, action: 'wrong-way' })
    expect(normalizeBehaviorAction(original, 'stop').speedMps).toBeUndefined()
    const follow = normalizeBehaviorAction({ action: 'stop', trigger: { type: 'time', value: 0, comparison: 'at-least' } }, 'follow')
    expect(() => normalizeActor({ ...document().actors[0], behaviors: [follow] })).toThrow('跟车')
  })
  it('车辆动力学引用按精确资源版本往返，旧文档不生成空字段', () => {
    const original = document(); const profile = { resourceId: 'vehicle-profile', resourceVersion: 7, resourceType: 'vehicle' as const }
    original.actors[0]!.dynamicsProfile = profile
    expect(normalizeSceneDocument(original).actors[0]!.dynamicsProfile).toEqual(profile)
    const old = normalizeSceneDocument(document()); expect(Object.prototype.hasOwnProperty.call(old.actors[0]!, 'dynamicsProfile')).toBe(false)
  })
  it('拒绝非车辆或非正整数动力学引用', () => {
    const bad = document(); Object.assign(bad.actors[1]!, { dynamicsProfile: { resourceId: 'profile', resourceVersion: 0, resourceType: 'vehicle' } })
    expect(() => normalizeSceneDocument(bad)).toThrow('动力学档案')
    const wrongKind = document(); Object.assign(wrongKind.actors[1]!, { kind: 'pedestrian', dynamicsProfile: { resourceId: 'profile', resourceVersion: 1, resourceType: 'vehicle' } })
    expect(() => normalizeSceneDocument(wrongKind)).toThrow('动力学档案')
  })
  it('比较忽略键顺序但不忽略数组顺序、缺字段与bool数值差异', () => {
    expect(sameSceneValue({ a: 1, b: 2 }, { b: 2, a: 1 })).toBe(true)
    expect(sameSceneValue({ a: undefined }, {})).toBe(false)
    expect(sameSceneValue([1, 2], [2, 1])).toBe(false)
    expect(sameSceneValue({ a: true }, { a: 1 })).toBe(false)
  })
})
