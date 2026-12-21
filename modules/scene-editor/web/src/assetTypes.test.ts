import { createHash } from 'node:crypto'
import { effectScope } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { AssetFailure, assetDocument, assetFilePath, assetRequest, byteSha256, getAssetVersion, inspectGlb, loadAssetBytes,
  normalizeAsset, readAssetFile, retireAsset, saveAssetDocument, useActorAssets, validateAssetDocument } from './assetTypes'
import { createAssetPreviewLoader, disposeAssetModel } from './assetPreviewModel'

const base = '/api/v1/scene-editor/assets', contract = 'aw-hil.actor-assets/1'
const scopes: ReturnType<typeof effectScope>[] = []
afterEach(() => { scopes.forEach(s => s.stop()); scopes.length = 0; vi.unstubAllGlobals(); vi.restoreAllMocks() })
function glb(extra = {}) {
  const binary = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer)
  const document = { asset: { version: '2.0' }, buffers: [{ byteLength: binary.length }], bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: binary.length }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, 0, 0], max: [1, 1, 0] }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }], nodes: [{ mesh: 0 }], scenes: [{ nodes: [0] }], scene: 0, ...extra }
  const text = JSON.stringify(document), json = new TextEncoder().encode(text + ' '.repeat((4 - text.length % 4) % 4))
  const bytes = new Uint8Array(12 + 8 + json.length + 8 + binary.length), view = new DataView(bytes.buffer)
  view.setUint32(0, 0x46546c67, true); view.setUint32(4, 2, true); view.setUint32(8, bytes.length, true)
  view.setUint32(12, json.length, true); view.setUint32(16, 0x4e4f534a, true); bytes.set(json, 20)
  view.setUint32(20 + json.length, binary.length, true); view.setUint32(24 + json.length, 0x004e4942, true); bytes.set(binary, 28 + json.length)
  return bytes
}
const raw = glb(), digest = createHash('sha256').update(raw).digest('hex')
function doc(id = 'fixture-asset', version = 1): any {
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: id, version, kind: 'obstacle', name: '契约测试物件', blueprintId: 'static.prop.fixture',
    dimensions: { lengthM: 1, widthM: 1, heightM: .1 }, collision: { shape: 'box', dimensions: { lengthM: 1, widthM: 1, heightM: .1 }, center: { x: 0, y: 0, z: 0 } },
    physics: [], license: { name: '仅用于契约夹具', reference: 'fixture/LICENSE' }, source: { fileName: 'fixture.glb', sha256: digest, origin: 'offline-contract-fixture' } }
}
function record(id = 'fixture-asset', version = 1, extra = {}) { return { ...validateAssetDocument(doc(id, version)), available: true, status: 'active', versionNumbers: Array.from({ length: version }, (_, i) => i + 1), ...extra } }
function json(data: unknown, status = 200, extra = {}) { return new Response(JSON.stringify({ contract, code: status === 200 ? 0 : status, data, ...extra }), { status, headers: { 'content-type': 'application/json' } }) }
function file(bytes = raw, etag = digest, type = 'model/gltf-binary') { return new Response(bytes, { status: 200, headers: { 'content-type': type, etag: `"${etag}"` } }) }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }

describe('资产文档与可信回执', () => {
  it('拒绝缺许可、伪造物理可写、字符串尺寸和未知字段，不补猜测数值', () => {
    const a = doc(); a.license.reference = ''; expect(() => validateAssetDocument(a)).toThrow('许可')
    const b = doc(); b.dimensions.lengthM = '1'; expect(() => validateAssetDocument(b)).toThrow('长宽高')
    const c = doc(); c.unrecognized = true; expect(() => validateAssetDocument(c)).toThrow('不支持')
    const d = doc(); d.kind = 'vehicle'; expect(() => validateAssetDocument(d)).toThrow('四项')
    d.physics = [{ key: 'wheelWidthM', value: .2, unit: '米', source: 'fixture', effect: 'runtime' }]
    expect(() => validateAssetDocument(d)).toThrow('只读')
  })
  it('原件可用必须显式为真，任意返回网址被忽略，版本文件路径由身份和摘要生成', () => {
    const a = normalizeAsset(record('asset:1', 2, { available: undefined, versionNumbers: [1, 2], previewUrl: 'https://untrusted.invalid/model.glb' }))
    expect(a.available).toBe(false)
    expect(a.previewUrl).toBe(`${base}/asset%3A1/versions/2/files/${digest}`)
    expect(assetFilePath(a)).toContain('/versions/2/')
    expect(() => normalizeAsset(record('fixture-asset', 1, { versionNumbers: [] }))).toThrow('版本清单')
    expect(() => normalizeAsset(record('fixture-asset', 1, { versionNumbers: [1, 3] }))).toThrow('连续')
    expect(normalizeAsset(record('fixture-asset', 1, { status: 'retired' })).available).toBe(false)
  })
  it('契约错误与缺身份明确失败，未把空响应当空资产库', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: { assets: [] } }))))
    await expect(assetRequest('', new AbortController().signal)).rejects.toThrow('契约版本')
    vi.stubGlobal('fetch', vi.fn(async () => json(null, 401, { outcomeUnknown: false })))
    await expect(assetRequest('', new AbortController().signal)).rejects.toThrow('身份')
  })
  it('选择版本时拒绝错误资产或错误版本回执', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(record('other', 1))))
    await expect(getAssetVersion('fixture-asset', 1, new AbortController().signal)).rejects.toThrow('错误的资产或版本')
  })
})

describe('资产文件实际字节门禁', () => {
  it('验证真实 GLB 分块、字节摘要，自包含模型不经过文本转换', async () => {
    const result = await readAssetFile(new File([raw], 'fixture.glb'))
    expect(result.bytes).toEqual(raw); expect(result.sha256).toBe(digest); expect(await byteSha256(raw)).toBe(digest)
    expect(inspectGlb(raw).meshes).toHaveLength(1)
  })
  it('外链、分块越界、缓冲越界和错误长度原件均被拒绝', () => {
    expect(() => inspectGlb(glb({ images: [{ uri: 'https://external.invalid/image.png' }] }))).toThrow('外部')
    expect(() => inspectGlb(glb({ extensions: { future: { uri: '../hidden.bin' } } }))).toThrow('外部')
    const broken = raw.slice(); new DataView(broken.buffer).setUint32(12, 0xfffffffc, true)
    expect(() => inspectGlb(broken)).toThrow('分块长度')
    expect(() => inspectGlb(glb({ bufferViews: [{ buffer: 0, byteLength: 99999 }] }))).toThrow('越界')
    expect(() => inspectGlb(raw.slice(0, -1))).toThrow('长度')
  })
  it.each(['hash', 'etag', 'type', 'size', 'missing'])('原件 %s 错误不交给模型解析器', async mode => {
    const a = normalizeAsset(record())
    vi.stubGlobal('fetch', vi.fn(async () => mode === 'missing' ? new Response('', { status: 410 })
      : mode === 'size' ? new Response('x', { headers: { 'content-type': 'model/gltf-binary', etag: `"${digest}"`, 'content-length': String(16 * 1024 * 1024 + 1) } })
      : file(mode === 'hash' ? glb({ generator: 'different-byte-fixture' }) : raw, mode === 'etag' ? '0'.repeat(64) : digest, mode === 'type' ? 'text/html' : 'model/gltf-binary')))
    await expect(loadAssetBytes(a, new AbortController().signal)).rejects.toBeInstanceOf(AssetFailure)
    expect(fetch).toHaveBeenCalledOnce()
  })
  it('只从本地绑定版本路径取原件，使用可取消且有时限的传输', async () => {
    const a = normalizeAsset(record('item', 3)); a.previewUrl = 'https://untrusted.invalid/model.glb'
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => file()); vi.stubGlobal('fetch', transport)
    expect(await loadAssetBytes(a, new AbortController().signal)).toEqual(raw)
    expect(transport.mock.calls[0][0]).toBe(`${base}/item/versions/3/files/${digest}`)
    expect(transport.mock.calls[0][1]).toEqual(expect.objectContaining({ credentials: 'same-origin', redirect: 'error', signal: expect.any(AbortSignal) }))
  })
})

describe('列表与模型选择生命周期', () => {
  it('旧查询迟到不能覆盖新分类，卸载后不回填资料', async () => {
    const first = deferred<Response>(), second = deferred<Response>(), third = deferred<Response>()
    vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise).mockReturnValueOnce(third.promise))
    const scope = effectScope(); scopes.push(scope); const state = scope.run(() => useActorAssets())!
    const old = state.load('vehicle'), next = state.load('obstacle')
    second.resolve(json({ assets: [record('new')], total: 1 })); await next
    first.resolve(json({ assets: [record('old')], total: 1 })); await old
    expect(state.assets.value.map(a => a.assetId)).toEqual(['new'])
    const pending = state.load(); scope.stop(); third.resolve(json({ assets: [record('after-close')], total: 1 })); await pending
    expect(state.assets.value).toEqual([])
  })
  it('模型解析迟到后释放，不插入新版本视口；关闭取消在途读取', async () => {
    const parsed = deferred<string>(), released: string[] = [], attached: (string | null)[] = [], signals: AbortSignal[] = []
    let count = 0
    const loader = createAssetPreviewLoader({ read: async (_a, signal) => { signals.push(signal); return raw },
      parse: async () => ++count === 1 ? parsed.promise : 'new-model', release: m => released.push(m), onModel: m => attached.push(m), onStatus: () => {} })
    const old = loader.select(normalizeAsset(record('old'))); await vi.waitFor(() => expect(count).toBe(1))
    await loader.select(normalizeAsset(record('new')))
    parsed.resolve('old-model'); await old
    expect(released).toContain('old-model'); expect(attached).not.toContain('old-model'); expect(attached).toContain('new-model')
    loader.close(); expect(released).toContain('new-model'); expect(signals.every(s => s.aborted)).toBe(true)
  })
  it('共用材质、几何、纹理和图像只释放一次', () => {
    const root = new THREE.Group(), geometry = new THREE.BoxGeometry(), material = new THREE.MeshStandardMaterial(), image = { close: vi.fn() }
    const texture = new THREE.Texture(); texture.source.data = image; material.map = texture
    root.add(new THREE.Mesh(geometry, material), new THREE.Mesh(geometry, material))
    const g = vi.spyOn(geometry, 'dispose'), m = vi.spyOn(material, 'dispose'), t = vi.spyOn(texture, 'dispose')
    disposeAssetModel(root); expect(g).toHaveBeenCalledOnce(); expect(m).toHaveBeenCalledOnce(); expect(t).toHaveBeenCalledOnce(); expect(image.close).toHaveBeenCalledOnce()
  })
})

describe('登记、独立读回与引用删除保护', () => {
  it('依次上传原字节、读回原件、登记文档、精确版本及原件复读', async () => {
    const methods: string[] = [], paths: string[] = [], a = validateAssetDocument(doc())
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      methods.push(init?.method || 'GET'); paths.push(String(url))
      if (init?.method === 'POST' && String(url).endsWith('/files')) { expect(new Uint8Array(init.body)).toEqual(raw); expect(init.headers['X-Asset-Sha256']).toBe(digest); return json({ storageVerified: true, sha256: digest, bytes: raw.length }) }
      if (String(url).endsWith(`/files/${digest}`)) return file()
      if (init?.method === 'POST') { expect(JSON.parse(init.body).asset).toEqual(a); return json({ storageVerified: true }) }
      return json(record())
    }))
    const back = await saveAssetDocument(a, new File([raw], 'fixture.glb'), undefined, new AbortController().signal)
    expect(assetDocument(back)).toEqual(a); expect(methods).toEqual(['POST', 'GET', 'POST', 'GET', 'GET'])
    expect(paths[3]).toBe(`${base}/fixture-asset?version=1`); expect(paths[4]).toContain('/versions/1/files/')
  })
  it('元数据写后断连只报结果未知，不自动重发', async () => {
    let posts = 0
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      if (String(url).includes('/files/')) return file()
      if (String(url).endsWith('/files')) return json({ storageVerified: true, sha256: digest, bytes: raw.length })
      if (init?.method === 'POST') { posts++; throw new TypeError('offline') }
      throw new Error('unexpected fixture request')
    }))
    await expect(saveAssetDocument(doc(), new File([raw], 'fixture.glb'), undefined, new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(posts).toBe(1)
  })
  it('新版本复用原件须核对上一版，更新携带 expectedVersion', async () => {
    let changed = false
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      if (String(url).includes('/files/')) return file()
      if (init?.method === 'PUT') { expect(JSON.parse(init.body).expectedVersion).toBe(1); changed = true; return json({ storageVerified: true }) }
      return json(record('fixture-asset', changed ? 2 : 1, { versionNumbers: changed ? [1, 2] : [1] }))
    }))
    expect((await saveAssetDocument(doc('fixture-asset', 2), null, 1, new AbortController().signal)).version).toBe(2)
  })
  it('引用保护拒绝删除，不覆盖或清除当前版本', async () => {
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => json(null, 409, { message: '资产仍被历史场景引用，禁止删除', outcomeUnknown: false })); vi.stubGlobal('fetch', transport)
    await expect(retireAsset(normalizeAsset(record()), new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: false, status: 409 })
    expect(transport).toHaveBeenCalledOnce(); expect(transport.mock.calls[0][0]).toContain('expectedVersion=1')
  })
})
