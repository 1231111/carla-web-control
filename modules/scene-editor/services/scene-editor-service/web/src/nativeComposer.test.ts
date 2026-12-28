import { afterEach, expect, it, vi } from 'vitest'
import { addActor, addNativeActor, alignActors, copyActors, bindNativeRoad, composerDraft, createComposerState, initializeNativeScript, moveActors, redo, selectActors, setActorRoute, snapshot, undo, updateActor, updateScript } from './sceneComposer'
import { nativeReference } from './nativeAssets'
import { publishComposerDocument, saveComposerDocument } from './sceneDocumentApi'
import { customLightFixture, nativeCatalogFixture } from './nativeAssets.fixture'

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

function nativeScene() {
  const catalog = nativeCatalogFixture(), state = createComposerState()
  bindNativeRoad(state, catalog, .45)
  const ego = addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7)
  return { state, catalog, ego }
}

it.each([['1.0.0', '1.0'], ['0.9.16-release', '0.9.16']])('保留SDK版本%s的目录原文和摘要，仅天气目标归一为%s', (version, family) => {
  const state = createComposerState(), catalog = nativeCatalogFixture()
  catalog.source.serverVersion = version!
  const original = JSON.stringify(catalog.source), digest = catalog.sourceSha256
  bindNativeRoad(state, catalog, .4)
  expect(state.environment.nativeWeather?.targetCarlaVersion).toBe(family)
  expect(state.provenance.sourceSha256).toBe(digest)
  expect(catalog.source.serverVersion).toBe(version)
  expect(JSON.stringify(catalog.source)).toBe(original)
})

it('固定地图灯不能经复制或对齐形成重新摆放的原生对象，整组与历史保持', () => {
  const { state, catalog, ego } = nativeScene()
  const light = addNativeActor(state, catalog, catalog.assets[2]!, 'static', -1)
  const before = composerDraft(state), history = state.undo.length
  expect(() => copyActors(state, [light.id])).toThrow('不能复制')
  selectActors(state, [ego.id, light.id])
  expect(() => alignActors(state, 'x')).toThrow('位姿固定')
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
})

it('原生地图/Actor/路线/触发/判定在同一文档固定精确引用与原生天气，不生成GLB或动力学', () => {
  const fetcher = vi.fn(() => { throw new Error('软件模型测试不得请求GLB或任何服务') }); vi.stubGlobal('fetch', fetcher)
  const { state, catalog, ego } = nativeScene()
  const npc = addNativeActor(state, catalog, catalog.assets[0]!, 'traffic', 9)
  setActorRoute(state, ego.id, [{ x: 10, y: 20, z: .4 }, { x: 50, y: 20, z: .4 }])
  setActorRoute(state, npc.id, [{ x: 30, y: 40, z: .5 }, { x: 70, y: 40, z: .5 }])
  initializeNativeScript(state)
  updateScript(state, { ...state.script!, events: [{ id: 'software-event', name: '软件夹具NPC保持', actorId: npc.id, trigger: { type: 'time', value: 1, comparison: 'at-least' }, action: { type: 'hold' }, durationS: 1 }],
    evaluations: [{ id: 'software-collision-zero', metric: 'collision-count', actorId: ego.id, comparison: 'at-most', threshold: 0, required: true }] })
  const document = snapshot(state)
  expect(document.road).toEqual({ schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: catalog.source.mapName, roadMu: .45, segments: [] })
  expect(document.provenance).toMatchObject({ source: 'carla-official-editor/1', sourceSha256: catalog.sourceSha256 })
  expect(document.environment.nativeWeather).toEqual({ source: 'CARLA native-source ' + catalog.sourceSha256, targetCarlaVersion: '1.0', parameters: catalog.source.weather })
  expect(document.actors[0]).toMatchObject({ id: ego.id, assetId: catalog.assets[0]!.assetId, assetVersion: 1, assetDigest: catalog.assets[0]!.assetDigest, blueprintId: catalog.assets[0]!.blueprintId, pose: catalog.source.spawnPoints[0]!.poseENU, evaluationRefs: ['software-collision-zero'] })
  expect(document.actors[0]!.route).toHaveLength(2)
  expect(document.script?.events[0]!.trigger).toEqual({ type: 'time', value: 1, comparison: 'at-least' })
  expect(document.script?.evaluations[0]!.threshold).toBe(0)
  for (const actor of document.actors) for (const field of ['dynamicsProfile', 'glb', 'dimensions', 'frameDeclaration', 'engineVerified']) expect(actor).not.toHaveProperty(field)
  catalog.source.weather.cloudiness = 99; catalog.source.spawnPoints[0]!.poseENU.x = 999
  expect(state.environment.nativeWeather!.parameters.cloudiness).toBe(10)
  expect(state.actors[0]!.pose.x).toBe(10)
  expect(fetcher).not.toHaveBeenCalled()
})

it('原生主车与真实格式自制灯可混合保存，保留自制精确身份且不洗成native', () => {
  const state = createComposerState(), custom = customLightFixture(), light = addActor(state, custom, 'static', { x: 15, y: 3, z: 0 }), before = structuredClone(light), catalog = nativeCatalogFixture()
  bindNativeRoad(state, catalog, .5)
  const ego = addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7)
  initializeNativeScript(state)
  const document = snapshot(state), stored = document.actors.find(actor => actor.id === light.id)!
  expect(stored).toMatchObject(before)
  expect(stored.assetId).toBe('software:unverified-light'); expect(stored.assetVersion).toBe(3)
  expect(stored.assetDigest).toBe(custom.source.sha256)
  expect(stored).not.toHaveProperty('nativeBinding')
  expect(nativeReference(stored)).toBe(false); expect(nativeReference(document.actors.find(actor => actor.id === ego.id)!)).toBe(true)
  expect(custom.frameDeclaration!.engineVerified).toBe(false)
})

it('原生来源漂移或伪造精确引用拒绝，草稿与命令历史完整保留', () => {
  const { state, catalog } = nativeScene(), before = composerDraft(state), history = state.undo.length
  const changed = structuredClone(catalog); changed.sourceSha256 = '4'.repeat(64); changed.source.worldId = '102'; changed.assets[2]!.nativeBinding!.worldId = '102'
  expect(() => bindNativeRoad(state, changed, .5)).toThrow('漂移')
  expect(() => addNativeActor(state, changed, changed.assets[0]!, 'traffic', 9)).toThrow('同一')
  for (const fake of [
    { ...catalog.assets[0]!, assetId: 'uploaded:similar-model' },
    { ...catalog.assets[0]!, assetDigest: 'f'.repeat(64) },
    { ...catalog.assets[0]!, blueprintId: 'vehicle.not-in-source' },
  ]) expect(() => addNativeActor(state, catalog, fake, 'traffic', 9)).toThrow()
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
})

it('原生创建仍拒绝缺地图、缺出生点、重复主车和角色不符，不猜零坐标', () => {
  const catalog = nativeCatalogFixture(), empty = createComposerState()
  expect(() => addNativeActor(empty, catalog, catalog.assets[0]!, 'ego', 7)).toThrow('先绑定')
  expect(() => initializeNativeScript(empty)).toThrow('先绑定')
  for (const mu of [NaN, .09, .91]) expect(() => bindNativeRoad(empty, catalog, mu)).toThrow('设计')
  const { state } = nativeScene(), before = composerDraft(state)
  expect(() => addNativeActor(state, catalog, catalog.assets[0]!, 'traffic', -1)).toThrow('出生点')
  expect(() => addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 9)).toThrow('主车')
  expect(() => addNativeActor(state, catalog, catalog.assets[2]!, 'traffic', -1)).toThrow()
  expect(composerDraft(state)).toEqual(before)
})

it('原生地图/Actor/自定义剧本均进入现有撤销重做，旧判定不被再次初始化覆盖', () => {
  const catalog = nativeCatalogFixture(), state = createComposerState(), empty = composerDraft(state)
  bindNativeRoad(state, catalog, .45); const mapped = composerDraft(state)
  undo(state); expect(composerDraft(state)).toEqual(empty)
  redo(state); expect(composerDraft(state)).toEqual(mapped)
  addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7); const withEgo = composerDraft(state)
  undo(state); expect(composerDraft(state)).toEqual(mapped)
  redo(state); expect(composerDraft(state)).toEqual(withEgo)
  initializeNativeScript(state); const scripted = composerDraft(state)
  expect(() => initializeNativeScript(state)).toThrow('已有剧本')
  expect(composerDraft(state)).toEqual(scripted)
  undo(state); expect(composerDraft(state)).toEqual(withEgo)
  redo(state); expect(composerDraft(state)).toEqual(scripted)
})

it('借用原生灯位姿固定：直接修改或整组移动拒绝；原生车/道具和自制灯仍可设计移动', () => {
  const { state, catalog, ego } = nativeScene()
  const nativeLight = addNativeActor(state, catalog, catalog.assets[2]!, 'static', -1)
  const prop = addNativeActor(state, catalog, catalog.assets[3]!, 'static', 9)
  const custom = addActor(state, customLightFixture(), 'static', { x: 8, y: 8, z: 0 })
  const before = composerDraft(state), history = state.undo.length
  expect(nativeLight.pose).toEqual(catalog.source.mapActors[0]!.poseENU)
  expect(() => updateActor(state, nativeLight.id, { pose: { ...nativeLight.pose, yawDeg: 0 } })).toThrow()
  expect(() => moveActors(state, [{ id: ego.id, pose: { ...ego.pose, x: 55 } }, { id: nativeLight.id, pose: { ...nativeLight.pose, x: 55 } }])).toThrow()
  expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
  moveActors(state, [{ id: ego.id, pose: { ...ego.pose, x: 55, yawDeg: 15 } }, { id: prop.id, pose: { ...prop.pose, y: 66 } }, { id: custom.id, pose: { ...custom.pose, x: 77 } }])
  expect(state.actors.find(actor => actor.id === ego.id)!.pose.x).toBe(55)
  expect(state.actors.find(actor => actor.id === prop.id)!.pose.y).toBe(66)
  expect(state.actors.find(actor => actor.id === custom.id)!.pose.x).toBe(77)
  expect(state.actors.find(actor => actor.id === nativeLight.id)!.pose).toEqual(nativeLight.pose)
  expect(nativeReference(state.actors.find(actor => actor.id === custom.id)!)).toBe(false)
  expect(state.actors.find(actor => actor.id === custom.id)!.assetId).toBe('software:unverified-light')
})

it('显式原生换绑固定原UUID和角色，保留已有路线/行为且不引入动力学', () => {
  const { state, catalog, ego } = nativeScene()
  setActorRoute(state, ego.id, [{ x: 10, y: 20, z: .4 }, { x: 60, y: 20, z: .4 }])
  updateActor(state, ego.id, { speedMps: 2 })
  const reference = structuredClone(state.actors[0]!), changed = addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 9, ego.id)
  expect(changed.id).toBe(ego.id); expect(changed.role).toBe('ego'); expect(changed.route).toEqual(reference.route)
  expect(changed.speedMps).toBe(2); expect(changed.behaviors).toEqual(reference.behaviors)
  expect(changed).not.toHaveProperty('dynamicsProfile')
  const before = composerDraft(state)
  expect(() => addNativeActor(state, catalog, catalog.assets[0]!, 'traffic', 7, ego.id)).toThrow('角色')
  expect(composerDraft(state)).toEqual(before)
})

const BASE = '/api/v1/scene-editor/documents', SHA = 'f'.repeat(64)
it('同一原生/自制混合文档沿原API保存、发布及精确版本独立读回，不经exam另发版本', async () => {
  const { state } = nativeScene(); addActor(state, customLightFixture(), 'static', { x: 8, y: 3, z: 0 }); initializeNativeScript(state)
  const target = snapshot(state), calls: Array<{ path: string; method: string; body?: unknown }> = []
  const envelope = { contract: 'aw-hil.scene-document/1', sha256: SHA, document: target }
  const receipt = (versionId: string | null) => ({ ...envelope, scenarioId: 'software-scene', versionId, version: versionId === 'software-v2' ? 'v2' : versionId ? 'v1' : 1, readOnly: versionId !== null, engineVerified: false, warnings: [] })
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input), method = init.method || 'GET'; calls.push({ path, method, ...(init.body ? { body: JSON.parse(String(init.body)) } : {}) })
    const data = path.endsWith('/validate') ? envelope : method === 'POST' ? { ...receipt(path.endsWith('/versions') ? 'software-v2' : 'software-v1'), storageVerified: true } : receipt(path.endsWith('software-v2') ? 'software-v2' : path.includes('/versions/') ? 'software-v1' : null)
    return Promise.resolve(new Response(JSON.stringify({ code: 0, data }), { headers: { 'Content-Type': 'application/json' } }))
  }))
  const saved = await saveComposerDocument(state)
  expect(saved.scenarioId).toBe('software-scene'); expect(saved.versionId).toBe('software-v1')
  const published = await publishComposerDocument(state)
  expect(published.scenarioId).toBe(saved.scenarioId); expect(published.versionId).toBe('software-v2')
  expect(snapshot(state)).toEqual(target)
  expect(calls.map(call => [call.method, call.path])).toEqual([['POST', BASE + '/validate'], ['POST', BASE], ['GET', BASE + '/software-scene/versions/software-v1'], ['POST', BASE + '/validate'], ['POST', BASE + '/software-scene/versions'], ['GET', BASE + '/software-scene/versions/software-v2']])
  expect(calls[1]!.body).toEqual({ document: target })
  expect(calls[4]!.body).toEqual({ baseSha256: SHA })
  expect(calls.some(call => call.path.includes('/exam/'))).toBe(false)
})

it('服务端canonical若换掉原生资产身份则写前拒绝，不把相似蓝图替换当成功', async () => {
  const { state } = nativeScene(), target = snapshot(state), changed = structuredClone(target)
  changed.actors[0]!.assetId = 'uploaded:similar-model'
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data: { contract: 'aw-hil.scene-document/1', sha256: SHA, document: changed } }), { headers: { 'Content-Type': 'application/json' } }))
  vi.stubGlobal('fetch', fetcher)
  await expect(saveComposerDocument(state)).rejects.toThrow('标准化目标与提交文档不同')
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(snapshot(state)).toEqual(target)
  expect(state.session.scenarioId).toBeUndefined()
})
