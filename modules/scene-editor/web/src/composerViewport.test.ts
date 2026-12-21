import { describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { ActorObjectLoader, makeRoadMeshes } from './composerViewport'
import { roadDigest } from './toolRoadTransfer'
import type { ActorAssetRecord } from './assetTypes'
import type { SceneActor } from './sceneComposer'

const actor = (): SceneActor => ({ id: 'actor', role: 'ego', kind: 'vehicle', name: '离线夹具', assetId: 'car', assetVersion: 1,
  blueprintId: 'vehicle.fixture', pose: { x: 5, y: 6, z: 1, yawDeg: 90 }, speedMps: 0, route: [], behaviors: [] })
async function fixture() {
  const bytes = new TextEncoder().encode('isolated loader fixture').buffer
  const asset = { assetId: 'car', version: 1, available: true, previewUrl: '/api/v1/scene-editor/assets/car/files/test',
    source: { sha256: await roadDigest(new Uint8Array(bytes)) } } as ActorAssetRecord
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, arrayBuffer: async () => bytes })))
  return asset
}
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

describe('真实路网与异步模型实例', () => {
  it('使用车道边缘生成米制 ENU 对应的可点放网格', () => {
    const root = makeRoadMeshes({ roads: [{ id: 'r', name: '路段', lengthM: 20, junctionId: '-1', centerline: [[10, 30], [30, 30]],
      lanes: [{ id: -1, type: 'driving', widthM: 4, marking: 'none', centerline: [[10, 28], [30, 28]],
        leftEdge: [[10, 30], [30, 30]], rightEdge: [[10, 26], [30, 26]] }] }], signals: [] })
    const mesh = root.children[0] as THREE.Mesh
    expect(mesh.userData).toEqual({ roadId: 'r', laneId: -1, roadSurface: true })
    const position = mesh.geometry.getAttribute('position')
    expect([position.getX(0), position.getZ(0)]).toEqual([10, -30])
    expect([position.getX(1), position.getZ(1)]).toEqual([10, -26])
    mesh.geometry.dispose(); (mesh.material as THREE.Material).dispose()
  })
  it('重叠刷新只有一个在途加载和一个视口实例', async () => {
    const asset = await fixture(), root = new THREE.Group(), pending = deferred<THREE.Object3D>()
    const parse = vi.fn(() => pending.promise), actors = [actor()]
    const loader = new ActorObjectLoader(root, () => actors, () => [asset], vi.fn(), parse)
    loader.sync(); loader.sync(); loader.sync()
    await vi.waitFor(() => expect(parse).toHaveBeenCalledTimes(1))
    const object = new THREE.Group(); pending.resolve(object)
    await vi.waitFor(() => expect(root.children.length).toBe(1))
    loader.sync()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(object.position.toArray()).toEqual([5, 1, -6])
    expect(object.rotation.y).toBeCloseTo(-Math.PI / 2)
    loader.close(); expect(root.children.length).toBe(0)
  })
  it('加载中删除或卸载后，迟到模型释放且不会回填视口', async () => {
    for (const close of [false, true]) {
      const asset = await fixture(), root = new THREE.Group(), pending = deferred<THREE.Object3D>()
      const actors = [actor()], parse = vi.fn(() => pending.promise)
      const loader = new ActorObjectLoader(root, () => actors, () => [asset], vi.fn(), parse)
      loader.sync(); await vi.waitFor(() => expect(parse).toHaveBeenCalledTimes(1))
      if (close) loader.close()
      else { actors.length = 0; loader.sync() }
      const geometry = new THREE.BoxGeometry(), material = new THREE.MeshBasicMaterial()
      const disposed = vi.spyOn(geometry, 'dispose'), object = new THREE.Mesh(geometry, material)
      pending.resolve(object)
      await vi.waitFor(() => expect(disposed).toHaveBeenCalledTimes(1))
      expect(root.children.length).toBe(0); expect(loader.loaded.size).toBe(0)
      loader.close()
    }
  })
})
