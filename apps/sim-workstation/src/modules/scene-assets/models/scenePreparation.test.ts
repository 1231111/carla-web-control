import { expect, it } from 'vitest'
import { scenePreparation, checkedSceneReadiness } from './scenePreparation'
const boundary = { engineVerified: false as const, productionAccepted: false as const,
  readiness: { ready: false as const, reason: 'catalog-only-not-execution-preflight' as const } }
const document = { schemaVersion: 'aw-hil.scene-document/1', name: '软件制作题', durationS: 15,
  road: { source: 'opendrive', mapId: 'software-map', fileSha256: 'a'.repeat(64), roadMu: .5 },
  actors: [{ id: 'ego', name: '测试主车', role: 'ego', kind: 'vehicle', assetId: 'asset-car', assetVersion: 2, route: [{}, {}] },
    { id: 'barrier', name: '静态障碍', role: 'static', kind: 'obstacle', assetId: 'asset-barrier', assetVersion: 1, route: [] }],
  environment: { weather: 'rain', rain: .4 }, script: { template: 'custom', events: [{ id: 'brake' }], evaluations: [{ id: 'safe', metric: 'collision-count' }] } }
const authored = () => ({ contractVersion: 'aw-hil.scene-assets-reference/1' as const, source: 'scenario' as const, id: 'scene-1', version: 'version-2',
  record: { id: 'version-2', scenarioId: 'scene-1', validationStatus: 'valid', snapshot: { schemaVersion: '1.0', traffic: [], events: [],
    metadata: { source: 'scene-editor-document/1', authoringDocument: { contract: 'aw-hil.scene-document/1', sha256: 'b'.repeat(64), document: structuredClone(document) } } } }, ...boundary })
it('摘要读取权威制作文档，保留静态参与者与真实剧本，不用投影空数组替代', () => {
  const result = scenePreparation(authored())!
  expect(result.actors.map(row => row.name)).toEqual(['测试主车', '静态障碍'])
  expect(result.rows).toContainEqual({ label: '地图 / 道路', value: 'software-map · OpenDRIVE 原件' })
  expect(result.rows.find(row => row.label === '环境')!.value).toContain('雨天')
  expect(result.rows).toContainEqual({ label: '剧本与规则', value: '1 个事件 · 1 项判定规则' })
  expect(result.canInspect).toBe(true)
  expect(result.examTarget).toEqual({ path: '/ai-exam', query: { sceneSource: 'scenario', scenarioId: 'scene-1', versionId: 'version-2' } })
})
it('官方精确文档从plan读取，未发布/普通投影/原生capture不冒充可正式检查', () => {
  const original = authored()
  expect(scenePreparation({ ...original, source: 'official-scene', record: { sourceKind: 'carla-official', scenarioId: original.id,
    versionId: original.version, plan: { document } } })!.canInspect).toBe(true)
  expect(scenePreparation({ ...original, record: { ...original.record, validationStatus: 'unknown' } })!.canInspect).toBe(false)
  expect(scenePreparation({ ...original, record: { snapshot: { schemaVersion: 'carla-native-bind-existing/1.0' } } })!.canInspect).toBe(false)
  expect(scenePreparation({ ...original, source: 'official-scene', record: { sourceKind: 'carla-official', scenarioId: original.id,
    versionId: original.version, plan: { document: { schemaVersion: 'aw-hil.scene-document/1' } } } })!.rows.find(row => row.label === '剧本与规则')!.value).toContain('未提供')
  const missing = scenePreparation({ ...original, source: 'official-scene', record: { sourceKind: 'carla-official', scenarioId: original.id,
    versionId: original.version, plan: { document: { schemaVersion: 'aw-hil.scene-document/1' } } } })!
  expect(missing.rows.find(row => row.label === '参与者')!.value).toContain('未提供')
  expect(missing.rows.map(row => row.value).join(' ')).not.toContain('0 个')
  expect(scenePreparation({ ...original, source: 'resource' })).toBeNull()
})
it('正式资格回执必须匹配精确身份且不抬生产资格，ready只表示场景前置', () => {
  const reference = authored()
  const value = { contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: reference.id, scenarioVersionId: reference.version,
    sourceKind: 'authored', readyToFreeze: false, checks: [{ code: 'asset_missing', field: 'assets', message: '缺原件', nextStep: '补审核', blocking: true }], productionAccepted: false }
  expect(checkedSceneReadiness(value, reference)).toBe(value)
  for (const patch of [{ scenarioId: 'other' }, { scenarioVersionId: 'current' }, { sourceKind: 'carla-official' }, { productionAccepted: true }, { readyToFreeze: true }]) {
    expect(() => checkedSceneReadiness({ ...value, ...patch }, reference)).toThrow()
  }
})
