import { describe, expect, it, vi } from 'vitest'
import * as T from 'three'
import { assetKey, bakeEditingPose, preparePrototype, SceneAssetCache } from './sceneAssetCache'
import { asset, pending } from './sceneViewport.fixture'

describe('精确版本的并发与资源所有权', () => {
  it('100 份引用只读一次、只解析一次、最后一份释放一次', async () => {
    const load = vi.fn(async () => new Uint8Array([1]))
    const parse = vi.fn(async (bytes: Uint8Array) => ({ byte: bytes[0] }))
    const dispose = vi.fn(), pool = new SceneAssetCache({ load, parse, dispose })
    const refs = Array.from({ length: 100 }, () => pool.acquire(asset()))
    expect(pool.pending).toBe(1)
    const values = await Promise.all(refs.map(item => item.ready))
    expect(new Set(values).size).toBe(1)
    expect(load).toHaveBeenCalledOnce()
    expect(parse).toHaveBeenCalledOnce()
    expect(pool.pending).toBe(0)
    refs.slice(1).forEach(ref => ref.release())
    expect(dispose).not.toHaveBeenCalled()
    refs[0].release()
    refs[0].release()
    pool.dispose()
    expect(dispose).toHaveBeenCalledExactlyOnceWith(values[0])
    expect(pool.size).toBe(0)
    expect(() => pool.acquire(asset())).toThrow('释放')
  })

  it('同名跨版或摘要改变均不复用，退役、缺失或路径异常立即拒绝', async () => {
    const row = asset(), dispose = vi.fn()
    const pool = new SceneAssetCache({ load: async () => new Uint8Array(), parse: async () => ({}), dispose })
    expect(assetKey(row)).toBe('/test%3Amodel/versions/3/files/' + row.source.sha256)
    const refs = [row, { ...row, version: 4 }, { ...row, source: { ...row.source, sha256: 'a'.repeat(64) } }].map(item => pool.acquire(item))
    expect(new Set(await Promise.all(refs.map(ref => ref.ready))).size).toBe(3)
    expect(() => pool.acquire({ ...row, status: 'retired' })).toThrow('退役')
    expect(() => pool.acquire({ ...row, available: false })).toThrow('不可用')
    expect(() => pool.acquire({ ...row, assetId: '../other' })).toThrow('无效')
    pool.dispose()
    refs.forEach(ref => ref.release())
    expect(dispose).toHaveBeenCalledTimes(3)
  })

  it('移除最后一份引用才取消传输，尚未开始的任务不得下载', async () => {
    const read = pending<Uint8Array>(), started = pending<AbortSignal>(), parse = vi.fn(async () => ({}))
    const load = vi.fn(async (_: unknown, signal: AbortSignal) => { started.resolve(signal); return read.promise })
    const pool = new SceneAssetCache({ load, parse, dispose: vi.fn() })
    const first = pool.acquire(asset())
    first.release()
    await expect(first.ready).rejects.toMatchObject({ name: 'AbortError' })
    expect(load).not.toHaveBeenCalled()
    const a = pool.acquire(asset()), b = pool.acquire(asset())
    const signal = await started.promise
    a.release()
    expect(signal.aborted).toBe(false)
    b.release()
    expect(signal.aborted).toBe(true)
    read.resolve(new Uint8Array())
    await expect(b.ready).rejects.toMatchObject({ name: 'AbortError' })
    expect(parse).not.toHaveBeenCalled()
  })

  it('同键重新申请后，迟到解析只销毁旧结果，不覆盖新结果', async () => {
    const parsing = pending<void>(), late = pending<{ version: number }>(), dispose = vi.fn()
    const parse = vi.fn(async () => ({ version: 2 })).mockImplementationOnce(() => { parsing.resolve(); return late.promise })
    const pool = new SceneAssetCache({ load: async () => new Uint8Array(), parse, dispose })
    const first = pool.acquire(asset())
    await parsing.promise
    first.release()
    const second = pool.acquire(asset())
    const value = await second.ready
    late.resolve({ version: 1 })
    await expect(first.ready).rejects.toMatchObject({ name: 'AbortError' })
    expect(dispose).toHaveBeenCalledExactlyOnceWith({ version: 1 })
    const third = pool.acquire(asset())
    expect(await third.ready).toBe(value)
    expect(parse).toHaveBeenCalledTimes(2)
    pool.dispose()
    expect(dispose).toHaveBeenLastCalledWith(value)
  })

  it('共享错误不会无限重试，显式重试打开新代次', async () => {
    const parse = vi.fn(async () => ({ ok: true })).mockRejectedValueOnce(new Error('GLB损坏'))
    const pool = new SceneAssetCache({ load: async () => new Uint8Array(), parse, dispose: vi.fn() })
    const a = pool.acquire(asset()), b = pool.acquire(asset())
    await expect(a.ready).rejects.toThrow('GLB损坏')
    await expect(b.ready).rejects.toThrow('GLB损坏')
    expect(pool.size).toBe(0)
    expect(parse).toHaveBeenCalledOnce()
    const next = pool.acquire(asset())
    a.release()
    b.release()
    await expect(next.ready).resolves.toEqual({ ok: true })
    next.release()
  })
})

function rig() {
  const geometry = new T.BufferGeometry()
  geometry.setAttribute('position', new T.Float32BufferAttribute([1,0,0, 2,0,0, 1,0,1], 3))
  geometry.setAttribute('normal', new T.Float32BufferAttribute([0,1,0, 0,1,0, 0,1,0], 3))
  geometry.setAttribute('tangent', new T.Float32BufferAttribute([1,0,0,-1, 1,0,0,-1, 1,0,0,-1], 4))
  geometry.setAttribute('skinIndex', new T.Uint16BufferAttribute([0,1,0,0, 0,1,0,0, 0,1,0,0], 4))
  const interleaved = new T.InterleavedBuffer(new Float32Array([1,0,0,0,0, .25,.75,0,0,0, 1,0,0,0,0]), 5)
  geometry.setAttribute('skinWeight', new T.InterleavedBufferAttribute(interleaved, 4, 0))
  const material = new T.MeshStandardMaterial(), mesh = new T.SkinnedMesh(geometry, material)
  const a = new T.Bone(), b = new T.Bone(), root = new T.Group()
  root.position.set(4,5,6)
  root.add(mesh)
  mesh.add(a, b)
  root.updateMatrixWorld(true)
  mesh.bind(new T.Skeleton([a, b]))
  a.rotation.z = Math.PI / 2
  b.position.set(3,4,0)
  root.updateMatrixWorld(true)
  return { root, mesh, geometry, material }
}

describe('编辑用静态骨骼姿态', () => {
  it('混合关节、非零根节点与法线切线完整保留，资源仅释放一次', () => {
    const { root, mesh, geometry, material } = rig()
    const proto = preparePrototype(root)
    expect(proto.skinnedParts).toBe(1)
    const [{ geometry: baked, local }] = proto.parts
    expect(baked.attributes.skinWeight).toBeUndefined()
    expect(baked.attributes.skinIndex).toBeUndefined()
    expect(geometry.attributes.skinWeight).toBeDefined()
    for (let i = 0; i < 3; i++) {
      const reference = mesh.getVertexPosition(i, new T.Vector3()).applyMatrix4(mesh.matrixWorld)
      const actual = new T.Vector3().fromBufferAttribute(baked.attributes.position, i).applyMatrix4(local)
      expect(actual.distanceTo(reference)).toBeLessThan(1e-6)
    }
    expect(baked.attributes.normal.getX(0)).toBeCloseTo(-1)
    expect(baked.attributes.tangent.getY(0)).toBeCloseTo(1)
    expect(baked.attributes.tangent.getW(0)).toBe(-1)
    const release = [geometry, material, baked, mesh.skeleton].map(item => vi.spyOn(item, 'dispose'))
    proto.dispose()
    proto.dispose()
    release.forEach(spy => expect(spy).toHaveBeenCalledOnce())
  })

  it('非法关节引用、权重与奇异变换失败，不留下半成品', () => {
    const a = rig()
    a.geometry.attributes.skinIndex.setX(1, 99)
    const release = vi.spyOn(a.material, 'dispose')
    expect(() => preparePrototype(a.root)).toThrow('关节引用')
    expect(release).toHaveBeenCalledOnce()
    const b = rig()
    b.geometry.attributes.skinWeight.setX(1, .1)
    expect(() => bakeEditingPose(b.mesh)).toThrow('归一')
    b.root.scale.x = 0
    expect(() => preparePrototype(b.root)).toThrow('奇异')
  })
})
