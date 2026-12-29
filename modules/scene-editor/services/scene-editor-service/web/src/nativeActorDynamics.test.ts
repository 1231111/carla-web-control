import { afterEach, expect, it, vi } from 'vitest'
import { addActor, addNativeActor, bindNativeActorDynamics, bindNativeRoad, composerDraft, createComposerState, redo, undo, updateActor } from './sceneComposer'
import { applyNativeActorDynamics } from './nativeActorDynamics'
import { customLightFixture, nativeCatalogFixture } from './nativeAssets.fixture'
import type { VehicleDynamicsProfile } from './vehicleDynamics'

function fixture() {
  const state = createComposerState(), catalog = nativeCatalogFixture()
  bindNativeRoad(state, catalog, .4)
  const actor = addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7)
  return { state, actor, catalog }
}
function profile(): VehicleDynamicsProfile {
  return { resourceId: 'software-dynamics', resourceVersion: 3, resourceType: 'vehicle', name: '离线动力学夹具', blueprintId: 'vehicle.software.fixture', sha256: '9'.repeat(64),
    config: { model: 'software-fixture', nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: 'vehicle.software.fixture', targetCarlaVersion: '1.0', source: '软件测试，不是真机参数', params: { massKg: 1800 } } } }
}
const reference = () => ({ resourceId: profile().resourceId, resourceVersion: 3, resourceType: 'vehicle' as const })
function response(value: unknown = profile()) { return new Response(JSON.stringify({ code: 0, contract: 'aw-hil.vehicle-dynamics/1', data: value }), { headers: { 'content-type': 'application/json' } }) }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(accept => { resolve = accept }); return { promise, resolve } }
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('原生动力学引用与常规属性作为一次事务应用、清除并撤销重做，不改变资产身份', () => {
  const { state, actor } = fixture(), before = composerDraft(state), history = state.undo.length, resource = profile()
  bindNativeActorDynamics(state, actor.id, resource, { name: '已设计原生车', speedMps: 3 })
  expect(state.undo).toHaveLength(history + 1); expect(state.session.dirty).toBe(true)
  expect(state.actors[0]).toMatchObject({ assetId: actor.assetId, assetDigest: actor.assetDigest, blueprintId: actor.blueprintId, name: '已设计原生车', speedMps: 3, dynamicsProfile: reference() })
  resource.resourceVersion = 99
  expect(state.actors[0]!.dynamicsProfile).toEqual(reference())
  const bound = composerDraft(state)
  undo(state); expect(composerDraft(state)).toEqual(before)
  redo(state); expect(composerDraft(state)).toEqual(bound)
  bindNativeActorDynamics(state, actor.id)
  expect(state.actors[0]).not.toHaveProperty('dynamicsProfile')
  undo(state); expect(composerDraft(state)).toEqual(bound)
})

it('拒绝自制资产、非车辆、蓝图不符、畸形精确版本与伪装身份，保留全部历史', () => {
  const { state, actor, catalog } = fixture(), light = addNativeActor(state, catalog, catalog.assets[2]!, 'static', -1)
  const custom = addActor(state, { ...customLightFixture(), kind: 'vehicle', blueprintId: actor.blueprintId! }, 'traffic')
  const before = composerDraft(state), history = state.undo.length
  expect(() => bindNativeActorDynamics(state, custom.id, profile())).toThrow('自制资产')
  expect(() => bindNativeActorDynamics(state, light.id, profile())).toThrow('原生车辆')
  expect(() => bindNativeActorDynamics(state, actor.id, { ...profile(), blueprintId: 'other', config: { ...profile().config, nativePhysics: { ...profile().config.nativePhysics, blueprintId: 'other' } } })).toThrow('蓝图')
  expect(() => bindNativeActorDynamics(state, actor.id, { ...profile(), resourceVersion: 0 })).toThrow('精确')
  expect(() => bindNativeActorDynamics(state, actor.id, profile(), { assetId: 'other' })).toThrow('身份')
  expect(() => updateActor(state, actor.id, { dynamicsProfile: reference() })).toThrow('身份')
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
})

it.each(['readOnly', 'unknown'] as const)('%s时显式动力学命令仍禁止写入', mode => {
  const { state, actor } = fixture(), before = composerDraft(state), history = state.undo.length
  if (mode === 'readOnly') state.session.readOnly = true
  else state.session.status = 'unknown'
  expect(() => bindNativeActorDynamics(state, actor.id, profile())).toThrow()
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
})

it('应用前独立读取精确版本，失败不改对象；成功只保存三字段引用', async () => {
  const { state, actor } = fixture(), fetcher = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(response())
  vi.stubGlobal('fetch', fetcher)
  const before = composerDraft(state)
  await expect(applyNativeActorDynamics(state, actor.id, reference(), { speedMps: 4 }, new AbortController().signal)).rejects.toThrow()
  expect(composerDraft(state)).toEqual(before)
  await applyNativeActorDynamics(state, actor.id, reference(), { speedMps: 4 }, new AbortController().signal)
  expect(fetcher.mock.lastCall![0]).toBe('/api/v1/scene-editor/vehicle-dynamics/software-dynamics/versions/3')
  expect(state.actors[0]!.dynamicsProfile).toEqual(reference()); expect(state.actors[0]!.speedMps).toBe(4)
})

it.each(['revision', 'session', 'cancel', 'dialog', 'readOnly', 'unknown'] as const)('独立读取期间%s变化时丢弃晚回执，不覆盖新状态', async change => {
  const { state, actor } = fixture(), pending = deferred<Response>(), controller = new AbortController()
  vi.stubGlobal('fetch', vi.fn(() => pending.promise)); let current = true
  const result = applyNativeActorDynamics(state, actor.id, reference(), { speedMps: 4 }, controller.signal, () => current)
  const rejected = expect(result).rejects.toThrow()
  if (change === 'revision') updateActor(state, actor.id, { name: '后续修改' })
  if (change === 'session') state.session.scenarioId = 'different-scene'
  if (change === 'cancel') controller.abort()
  if (change === 'dialog') current = false
  if (change === 'readOnly') state.session.readOnly = true
  if (change === 'unknown') state.session.status = 'unknown'
  const before = composerDraft(state), history = state.undo.length
  pending.resolve(response()); await rejected
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
})
