import { afterEach, describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { ActorObjectLoader, disposeObject, makeRoadMeshes } from './composerViewport'
import { roadDigest } from './toolRoadTransfer'
import type { ActorAssetRecord } from './assetTypes'
import type { SceneActor } from './sceneComposer'
import { actorWorld } from './assetFrame'

const actor = (version = 1, id = 'actor'): SceneActor => ({ id, role: 'ego', kind: 'vehicle', name: '离线夹具', assetId: 'car', assetVersion: version,
  blueprintId: 'vehicle.fixture', pose: { x: 5, y: 6, z: 1, yawDeg: 90 }, speedMps: 0, route: [], behaviors: [] })
function glb(version = 1) {
  const json = new TextEncoder().encode(JSON.stringify({ asset: { version: '2.0', generator: 'loader-protocol-fixture-' + version },
    scenes: [{ nodes: [] }], scene: 0 }))
  const padded = new Uint8Array(Math.ceil(json.length / 4) * 4).fill(32); padded.set(json)
  const bytes = new Uint8Array(20 + padded.length), header = new DataView(bytes.buffer)
  header.setUint32(0, 0x46546c67, true); header.setUint32(4, 2, true); header.setUint32(8, bytes.length, true)
  header.setUint32(12, padded.length, true); header.setUint32(16, 0x4e4f534a, true); bytes.set(padded, 20)
  return bytes
}
async function fixture(version = 1) {
  const bytes = glb(version), digest = await roadDigest(bytes)
  return { assetId: 'car', version, available: true, status: 'active', kind: 'vehicle', blueprintId: 'vehicle.fixture',
    previewUrl: 'https://untrusted.invalid/not-used', source: { sha256: digest }, collision: { center: { x: 0, y: 0, z: 0 } },
    frameDeclaration: { schemaVersion: 'aw-hil.actor-frame/1', glbSha256: digest, unit: 'm', handedness: 'right',
      glb: { forward: [1,0,0], left: [0,1,0], up: [0,0,1], origin: [0,0,0] }, collision: { forward: [1,0,0], left: [0,1,0], up: [0,0,1], origin: [0,0,0] },
      source: { method: 'manual-review', reference: 'explicit isolated fixture axes' }, engineVerified: false } } as ActorAssetRecord
}
function transport(records: ActorAssetRecord[]) {
  const fetcher = vi.fn(async (url: string) => {
    const asset = records.find(row => url === '/api/v1/scene-editor/assets/' + row.assetId + '/versions/' + row.version + '/files/' + row.source.sha256)
    if (!asset) return new Response(null, { status: 410 })
    return new Response(glb(asset.version), { headers: { 'content-type': 'model/gltf-binary', etag: '"' + asset.source.sha256 + '"' } })
  })
  vi.stubGlobal('fetch', fetcher); return fetcher
}
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}
const loaders: ActorObjectLoader[] = []
afterEach(() => { loaders.forEach(loader => loader.close()); loaders.length = 0; vi.unstubAllGlobals(); vi.restoreAllMocks() })
function loader(...args: ConstructorParameters<typeof ActorObjectLoader>) {
  const value = new ActorObjectLoader(...args); loaders.push(value); return value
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
    disposeObject(root)
  })
  it('重叠刷新只有一个在途加载和一个视口实例，保留模型原点/旋转/比例', async () => {
    const asset = await fixture(), fetcher = transport([asset]), root = new THREE.Group(), pending = deferred<THREE.Object3D>()
    const parse = vi.fn(() => pending.promise), actors = [actor()], value = loader(root, () => actors, () => [asset], vi.fn(), parse)
    value.sync(); value.sync(); value.sync()
    expect(value.status).toEqual({ ready: 0, pending: 1, failed: 0, total: 1 })
    await vi.waitFor(() => expect(parse).toHaveBeenCalledTimes(1))
    const object = new THREE.Group(); object.position.set(3, 4, 5); object.rotation.set(.2, .4, .6); object.scale.set(2, 3, 4)
    const intrinsic = { position: object.position.toArray(), rotation: object.rotation.toArray(), scale: object.scale.toArray() }
    pending.resolve(object); await value.whenSettled()
    value.sync()
    expect(fetcher).toHaveBeenCalledTimes(1)
    const instance = value.loaded.get('actor')!.object
    expect(instance.position.toArray()).toEqual([5, 1, -6]); instance.updateMatrix(); instance.matrix.elements.forEach((value, i) => expect(value).toBeCloseTo(actorWorld(actors[0]!.pose).elements[i], 12))
    const cloned = instance.children[0].children[0]
    expect(cloned).not.toBe(object)
    expect(cloned.position.toArray()).toEqual(intrinsic.position); expect(cloned.scale.toArray()).toEqual(intrinsic.scale)
    cloned.quaternion.toArray().forEach((value, index) => expect(value).toBeCloseTo(object.quaternion.toArray()[index], 12))
    expect({ position: object.position.toArray(), rotation: object.rotation.toArray(), scale: object.scale.toArray() }).toEqual(intrinsic)
    expect(value.status).toEqual({ ready: 1, pending: 0, failed: 0, total: 1 })
    value.close(); expect(root.children.length).toBe(0)
  })
  it('加载中删除或卸载后，迟到模型释放且不会回填视口', async () => {
    for (const close of [false, true]) {
      const asset = await fixture(); transport([asset])
      const root = new THREE.Group(), pending = deferred<THREE.Object3D>(), actors = [actor()], parse = vi.fn(() => pending.promise)
      const value = loader(root, () => actors, () => [asset], vi.fn(), parse)
      value.sync(); await vi.waitFor(() => expect(parse).toHaveBeenCalledTimes(1))
      if (close) value.close()
      else { actors.length = 0; value.sync() }
      const geometry = new THREE.BoxGeometry(), material = new THREE.MeshBasicMaterial()
      const disposed = vi.spyOn(geometry, 'dispose'), object = new THREE.Mesh(geometry, material)
      pending.resolve(object)
      await vi.waitFor(() => expect(disposed).toHaveBeenCalledTimes(1))
      expect(root.children.length).toBe(0); expect(value.loaded.size).toBe(0); expect(value.status.pending).toBe(0)
    }
  })
  it('共享网格/材质/纹理及ImageBitmap只释放一次', () => {
    const root = new THREE.Group(), geometry = new THREE.BoxGeometry(), close = vi.fn(), image = { close }
    const texture = new THREE.Texture(image as unknown as HTMLImageElement), material = new THREE.MeshBasicMaterial({ map: texture })
    root.add(new THREE.Mesh(geometry, material), new THREE.Mesh(geometry, material))
    const geometryDispose = vi.spyOn(geometry, 'dispose'), materialDispose = vi.spyOn(material, 'dispose'), textureDispose = vi.spyOn(texture, 'dispose')
    disposeObject(root)
    expect(geometryDispose).toHaveBeenCalledOnce(); expect(materialDispose).toHaveBeenCalledOnce()
    expect(textureDispose).toHaveBeenCalledOnce(); expect(close).toHaveBeenCalledOnce()
  })
  it('行人预览共享骨骼的GPU骨纹理在清理时只释放一次', () => {
    const root = new THREE.Group(), skeleton = new THREE.Skeleton([new THREE.Bone()])
    skeleton.computeBoneTexture()
    const texture = skeleton.boneTexture!, release = vi.spyOn(texture, 'dispose')
    for (let i = 0; i < 2; i++) {
      const mesh = new THREE.SkinnedMesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial())
      mesh.skeleton = skeleton; root.add(mesh)
    }
    disposeObject(root)
    expect(release).toHaveBeenCalledOnce(); expect(skeleton.boneTexture).toBeNull()
  })
  it('100个同版本Actor只读取/解析一次，完成状态对应100个独立实例', async () => {
    const asset = await fixture(), fetcher = transport([asset]), actors = Array.from({ length: 100 }, (_, i) => actor(1, 'actor-' + i))
    const root = new THREE.Group(); let active = 0, max = 0
    const parse = vi.fn(async () => {
      active++; max = Math.max(active, max); await Promise.resolve(); active--
      return new THREE.Mesh(new THREE.BoxGeometry(.2, .2, .2), new THREE.MeshBasicMaterial())
    })
    const value = loader(root, () => actors, () => [asset], vi.fn(), parse); value.sync()
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(value.status.pending).toBe(100)
    await value.whenSettled()
    expect(max).toBe(1); expect(parse).toHaveBeenCalledTimes(1); expect(root.children).toHaveLength(100)
    expect(new Set(root.children.map(object => object.userData.actorId)).size).toBe(100)
    expect(value.status).toEqual({ ready: 100, pending: 0, failed: 0, total: 100 })
    expect(root.children[0].children[0].children[0]).not.toBe(root.children[1].children[0].children[0])
    expect((root.children[0].children[0].children[0] as THREE.Mesh).geometry).toBe((root.children[1].children[0].children[0] as THREE.Mesh).geometry)
  })
  it('同一资产精确版本同时加载，各自使用固定版本的原件地址', async () => {
    const one = await fixture(1), two = await fixture(2), fetcher = transport([one, two]), root = new THREE.Group()
    const actors = [actor(1, 'one'), actor(2, 'two')]
    const value = loader(root, () => actors, () => [two, one], vi.fn(), async () => new THREE.Group())
    await value.whenSettled()
    expect(fetcher.mock.calls.map(call => call[0]).sort()).toEqual([
      '/api/v1/scene-editor/assets/car/versions/1/files/' + one.source.sha256,
      '/api/v1/scene-editor/assets/car/versions/2/files/' + two.source.sha256,
    ])
    expect(value.status.ready).toBe(2)
  })
  it('失败状态可观察，反复render不自动重发，手工重试才再次读取', async () => {
    const asset = await fixture(), root = new THREE.Group(), error = vi.fn()
    const fetcher = vi.fn(async () => new Response(glb(2), { headers: { 'content-type': 'model/gltf-binary', etag: '"' + asset.source.sha256 + '"' } }))
    vi.stubGlobal('fetch', fetcher)
    const parse = vi.fn(async () => new THREE.Group()), value = loader(root, () => [actor()], () => [asset], error, parse)
    await expect(value.whenSettled()).rejects.toThrow('摘要')
    expect(value.status).toEqual({ ready: 0, pending: 0, failed: 1, total: 1 }); expect(parse).not.toHaveBeenCalled()
    value.sync(); value.sync(); expect(fetcher).toHaveBeenCalledOnce(); expect(error).toHaveBeenCalledOnce()
    transport([asset]); value.retryFailed(); await value.whenSettled()
    expect(value.status.ready).toBe(1); expect(value.status.failed).toBe(0)
  })
  it('已退役/不可用/蓝图或动力学不匹配的资产不恢复可用画面', async () => {
    for (const mode of ['retired', 'missing', 'blueprint', 'dynamics']) {
      const asset = await fixture(), actors = [actor()], fetcher = transport([asset])
      if (mode === 'retired') asset.status = 'retired'
      if (mode === 'missing') asset.available = false
      if (mode === 'blueprint') asset.blueprintId = 'vehicle.other'
      if (mode === 'dynamics') actors[0].dynamicsProfile = { resourceId: 'car-physics', resourceVersion: 1, resourceType: 'vehicle' }
      const value = loader(new THREE.Group(), () => actors, () => [asset], vi.fn(), async () => new THREE.Group())
      await expect(value.whenSettled()).rejects.toThrow('精确版本')
      expect(fetcher).not.toHaveBeenCalled(); expect(value.status.ready).toBe(0)
    }
  })
  it('关闭会取消在途读取，排队对象不会再启动，等待者收到明确取消', async () => {
    const asset = await fixture(), actors = Array.from({ length: 12 }, (_, i) => actor(1, String(i))), seen: AbortSignal[] = []
    const fetcher = vi.fn((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
      const signal = init.signal as AbortSignal; seen.push(signal); signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    }))
    vi.stubGlobal('fetch', fetcher)
    const value = loader(new THREE.Group(), () => actors, () => [asset], vi.fn(), async () => new THREE.Group())
    const pending = expect(value.whenSettled()).rejects.toThrow('已关闭')
    value.close(); await pending
    await vi.waitFor(() => expect(value.status.pending).toBe(0))
    expect(seen).toHaveLength(1); expect(seen.every(signal => signal.aborted)).toBe(true)
  })
  it('同版本引用共享显存，最后一个引用删除才销毁，版本切换不误释放旧实例', async () => {
    const one = await fixture(1), two = await fixture(2), fetcher = transport([one, two]), root = new THREE.Group()
    const actors = [actor(1, 'a'), actor(1, 'b')], geometries: THREE.BoxGeometry[] = [], disposals: ReturnType<typeof vi.spyOn>[] = []
    const value = loader(root, () => actors, () => [one, two], vi.fn(), async () => {
      const geometry = new THREE.BoxGeometry(); geometries.push(geometry); disposals.push(vi.spyOn(geometry, 'dispose'))
      return new THREE.Mesh(geometry, new THREE.MeshBasicMaterial())
    })
    await value.whenSettled(); expect(fetcher).toHaveBeenCalledTimes(1)
    actors[0].assetVersion = 2; actors[0].pose.x = 35; await value.whenSettled()
    expect(fetcher).toHaveBeenCalledTimes(2); expect(disposals[0]).not.toHaveBeenCalled()
    expect(value.loaded.get('a')!.object.position.x).toBe(35); expect(value.loaded.get('b')!.object.position.x).toBe(5)
    actors.splice(1, 1); value.sync()
    expect(disposals[0]).toHaveBeenCalledOnce(); expect(disposals[1]).not.toHaveBeenCalled()
    value.close(); expect(disposals[0]).toHaveBeenCalledOnce(); expect(disposals[1]).toHaveBeenCalledOnce()
  })
  it('骨架实例姿态互不串扰，共享材质网格只在最后引用释放一次', async () => {
    const asset = await fixture(); transport([asset]); const actors = [actor(1, 'a'), actor(1, 'b')]
    const geometry = new THREE.BoxGeometry(), count = geometry.getAttribute('position').count
    geometry.setAttribute('skinIndex', new THREE.Uint16BufferAttribute(new Uint16Array(count * 4), 4))
    const weights = new Float32Array(count * 4); for (let i = 0; i < count; i++) weights[i * 4] = 1
    geometry.setAttribute('skinWeight', new THREE.Float32BufferAttribute(weights, 4))
    const material = new THREE.MeshBasicMaterial(), template = new THREE.Group(), mesh = new THREE.SkinnedMesh(geometry, material)
    const bone = new THREE.Bone(); mesh.name = 'fixture-skin'; mesh.add(bone); mesh.bind(new THREE.Skeleton([bone])); template.add(mesh)
    const released = vi.spyOn(geometry, 'dispose'), materialReleased = vi.spyOn(material, 'dispose')
    const value = loader(new THREE.Group(), () => actors, () => [asset], vi.fn(), async () => template)
    await value.whenSettled()
    const a = value.loaded.get('a')!.object.getObjectByName('fixture-skin') as THREE.SkinnedMesh
    const b = value.loaded.get('b')!.object.getObjectByName('fixture-skin') as THREE.SkinnedMesh
    expect(a.geometry).toBe(b.geometry); expect(a.material).toBe(b.material)
    expect(a.skeleton).not.toBe(b.skeleton); expect(a.skeleton.bones[0]).not.toBe(b.skeleton.bones[0])
    a.skeleton.bones[0].rotation.z = .6; expect(b.skeleton.bones[0].rotation.z).toBeCloseTo(0, 12)
    expect(bone.rotation.z).toBe(0)
    a.skeleton.computeBoneTexture(); const boneTextureReleased = vi.spyOn(a.skeleton.boneTexture!, 'dispose')
    actors.shift(); value.sync()
    expect(boneTextureReleased).toHaveBeenCalledOnce(); expect(released).not.toHaveBeenCalled()
    value.close(); expect(released).toHaveBeenCalledOnce(); expect(materialReleased).toHaveBeenCalledOnce()
  })
  it('不同版本最多四项读取并行，关闭不会启动排队模板', async () => {
    const records = await Promise.all(Array.from({ length: 9 }, (_, i) => fixture(i + 1)))
    const actors = records.map((record, i) => actor(record.version, String(i))), seen: AbortSignal[] = []
    vi.stubGlobal('fetch', vi.fn((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
      const signal = init.signal as AbortSignal; seen.push(signal); signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    })))
    const value = loader(new THREE.Group(), () => actors, () => records, vi.fn(), async () => new THREE.Group())
    const pending = expect(value.whenSettled()).rejects.toThrow('已关闭')
    expect(seen).toHaveLength(4); value.close(); await pending
    await vi.waitFor(() => expect(value.status.pending).toBe(0)); expect(seen).toHaveLength(4)
  })
  it('切换版本后迟到的旧解析释放，不能覆盖已就绪的新版本', async () => {
    const one = await fixture(1), two = await fixture(2); transport([one, two])
    const old = deferred<THREE.Object3D>(), actors = [actor()], root = new THREE.Group()
    const parse = vi.fn().mockImplementationOnce(() => old.promise).mockImplementationOnce(async () => new THREE.Group())
    const value = loader(root, () => actors, () => [one, two], vi.fn(), parse)
    value.sync(); await vi.waitFor(() => expect(parse).toHaveBeenCalledTimes(1))
    actors[0].assetVersion = 2; value.sync()
    await vi.waitFor(() => expect(value.loaded.size).toBe(1))
    const current = value.loaded.get('actor')!.object, geometry = new THREE.BoxGeometry(), released = vi.spyOn(geometry, 'dispose')
    old.resolve(new THREE.Mesh(geometry, new THREE.MeshBasicMaterial())); await value.whenSettled()
    expect(released).toHaveBeenCalledOnce(); expect(value.loaded.get('actor')!.object).toBe(current)
    expect(root.children).toEqual([current]); expect(value.status).toEqual({ ready: 1, pending: 0, failed: 0, total: 1 })
  })
})
