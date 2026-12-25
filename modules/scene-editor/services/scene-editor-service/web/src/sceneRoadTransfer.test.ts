import { describe, expect, it, vi } from 'vitest'
import { applyComposerRoadTransfer, prepareComposerRoadTransfer } from './sceneRoadTransfer'
import { createComposerState, editScene, setRoad, undo } from './sceneComposer'
import { roadDigest, storeRoadForComposer } from './toolRoadTransfer'
import type { BoundSceneRoad } from './sceneRoadBinding'
import type { RoadArtifact } from './roads'
function memory() {
  const entries = new Map<string, string>()
  return { entries, getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value) }, removeItem: (key: string) => { entries.delete(key) } }
}
async function fixture() {
  const xodr = '<OpenDRIVE><road id="only-session-fixture" /></OpenDRIVE>', sha = await roadDigest(new TextEncoder().encode(xodr))
  const road: RoadArtifact['road'] = { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', sourceFileId: sha, fileSha256: sha, roadMu: .8, segments: [] }
  const preview: RoadArtifact['preview'] = { roads: [{ id: '0', name: '真实读回测试路段', junctionId: '-1', lengthM: 20, centerline: [[0, 0], [20, 0]],
    lanes: [{ id: -1, type: 'driving', widthM: 3.5, marking: 'solid', centerline: [[0, -1.75], [20, -1.75]], leftEdge: [[0, 0], [20, 0]], rightEdge: [[0, -3.5], [20, -3.5]] }] }], signals: [] }
  const artifact: RoadArtifact = { xodr, sha256: sha, road, preview, storageVerified: true, engineVerified: false,
    validation: { passed: true, sha256: sha, roads: 1, lengthM: 20, junctions: 0, connections: 0, checks: [{ name: 'fixture', passed: true }] } }
  const binding: BoundSceneRoad = { road: { ...road, roadMu: .62 }, preview: structuredClone(preview) }
  return { artifact, binding, sha }
}
describe('道路交接到严格编排模型', () => {
  it('只准备确认意图，独立权威读回替代会话材料与预览；不自动修改当前场景', async () => {
    const { artifact, binding, sha } = await fixture(), storage = memory(), state = createComposerState(), load = vi.fn().mockResolvedValue(binding)
    editScene(state, { fields: { name: '当前未保存编辑' } }); const before = structuredClone(state)
    await storeRoadForComposer(artifact, storage)
    const offer = await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })
    expect(load).toHaveBeenCalledWith(sha, undefined); expect(offer?.binding.road.roadMu).toBe(.62)
    expect(state).toEqual(before); expect(storage.entries.size).toBe(0)
    expect(offer?.hadUnsavedChanges).toBe(true); expect(await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })).toBeNull()
  })
  it('明确场景深链接丢弃甚至损坏的交接，不读取道路、不覆盖指定场景', async () => {
    const { artifact } = await fixture(), storage = memory(), state = createComposerState(), load = vi.fn()
    await storeRoadForComposer(artifact, storage); const key = [...storage.entries.keys()][0]; storage.setItem(key, 'corrupt')
    expect(await prepareComposerRoadTransfer(state, { incomingScene: true, storage, load })).toBeNull()
    expect(load).not.toHaveBeenCalled(); expect(storage.entries.size).toBe(0); expect(state.road).toBeNull()
  })
  it('未保存或独立读回失败的道路拒绝交接且不重复消费', async () => {
    const { artifact } = await fixture(), storage = memory(), state = createComposerState(), load = vi.fn().mockRejectedValue(new Error('原件缺失'))
    await storeRoadForComposer({ ...artifact, storageVerified: false }, storage)
    await expect(prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })).rejects.toThrow('尚未保存')
    expect(load).not.toHaveBeenCalled(); await storeRoadForComposer(artifact, storage)
    await expect(prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })).rejects.toThrow('原件缺失')
    expect(storage.entries.size).toBe(0); expect(state.road).toBeNull()
  })
  it('确认时再次读回并通过单次可撤销命令绑定，保留其他编辑', async () => {
    const { artifact, binding } = await fixture(), storage = memory(), state = createComposerState(), load = vi.fn().mockResolvedValue(binding)
    setRoad(state, { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town01', roadMu: .8, segments: [] }); editScene(state, { fields: { name: '保留名称' } })
    const oldRoad = structuredClone(state.road), previousHistory = state.undo.length
    await storeRoadForComposer(artifact, storage); const offer = await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })
    const result = await applyComposerRoadTransfer(state, offer!, undefined, load)
    expect(load).toHaveBeenCalledTimes(2); expect(state.road).toEqual(result.road); expect(state.name).toBe('保留名称'); expect(state.undo).toHaveLength(previousHistory + 1)
    undo(state); expect(state.road).toEqual(oldRoad); expect(state.name).toBe('保留名称')
  })
  it('准备或确认读回期间的编辑变化拦截迟到结果，取消的请求不落模型', async () => {
    const { artifact, binding } = await fixture(), storage = memory(), state = createComposerState()
    let resolve!: (value: BoundSceneRoad) => void
    const load = vi.fn().mockImplementationOnce(() => new Promise<BoundSceneRoad>(done => { resolve = done }))
    await storeRoadForComposer(artifact, storage); const preparing = prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })
    await vi.waitFor(() => expect(load).toHaveBeenCalledOnce()); editScene(state, { fields: { name: '较新的编辑' } }); resolve(binding)
    await expect(preparing).rejects.toThrow('已变化'); expect(state.road).toBeNull()
    await storeRoadForComposer(artifact, storage); const offer = await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load: vi.fn().mockResolvedValue(binding) })
    const controller = new AbortController(), pending = new Promise<BoundSceneRoad>(done => { resolve = done }), applying = applyComposerRoadTransfer(state, offer!, controller.signal, vi.fn().mockReturnValue(pending))
    controller.abort(); resolve(binding); await expect(applying).rejects.toThrow(); expect(state.road).toBeNull()
  })
  it('确认前切换场景、变只读或读回错身份时拒绝绑定', async () => {
    const { artifact, binding } = await fixture(), storage = memory(), state = createComposerState(), load = vi.fn().mockResolvedValue(binding)
    await storeRoadForComposer(artifact, storage); const offer = await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load })
    state.session.scenarioId = 'other-scene'
    await expect(applyComposerRoadTransfer(state, offer!, undefined, load)).rejects.toThrow('已变化')
    delete state.session.scenarioId; state.session.readOnly = true
    await expect(applyComposerRoadTransfer(state, offer!, undefined, load)).rejects.toThrow('只读')
    state.session.readOnly = false
    const wrongIdentity = vi.fn().mockResolvedValue({ ...binding, road: { ...binding.road, fileSha256: 'b'.repeat(64) } })
    await expect(applyComposerRoadTransfer(state, offer!, undefined, wrongIdentity)).rejects.toThrow('身份不一致')
    expect(state.road).toBeNull()
  })
  it('确认后的异步读回迟到时也核对文档修订，不覆盖期间的新编辑', async () => {
    const { artifact, binding } = await fixture(), storage = memory(), state = createComposerState()
    await storeRoadForComposer(artifact, storage)
    const offer = await prepareComposerRoadTransfer(state, { incomingScene: false, storage, load: vi.fn().mockResolvedValue(binding) })
    let resolve!: (value: BoundSceneRoad) => void
    const waiting = new Promise<BoundSceneRoad>(done => { resolve = done })
    const operation = applyComposerRoadTransfer(state, offer!, undefined, vi.fn().mockReturnValue(waiting))
    editScene(state, { fields: { name: '确认期间的新编辑' } }); resolve(binding)
    await expect(operation).rejects.toThrow('已变化')
    expect(state.name).toBe('确认期间的新编辑'); expect(state.road).toBeNull(); expect(state.undo).toHaveLength(1)
  })
})
