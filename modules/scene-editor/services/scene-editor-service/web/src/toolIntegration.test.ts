import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AssetFailure, validateAssetDocument } from './assetTypes'
import { verifyBlenderPackage, type BlenderProfile } from './blenderAssets'
import { convertModel, readOpenTools, registerBlenderCandidate } from './toolIntegration'

const hash = (raw: Uint8Array) => createHash('sha256').update(raw).digest('hex')
const encode = (value: unknown) => new TextEncoder().encode(JSON.stringify(value))
const base = '/api/v1/scene-editor/assets', contract = 'aw-hil.actor-assets/1'
const signal = () => new AbortController().signal
const identity = { assetId: 'review-car', name: '审核车辆', blueprintId: 'vehicle.review-car' }
function glb() {
  const binary = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer)
  const document = { asset: { version: '2.0' }, buffers: [{ byteLength: binary.length }], bufferViews: [{ buffer: 0, byteLength: binary.length }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3' }], meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    nodes: [{ mesh: 0 }], scenes: [{ nodes: [0] }], scene: 0 }
  const json = encode(document), padded = new Uint8Array(Math.ceil(json.length / 4) * 4).fill(32); padded.set(json)
  const bytes = new Uint8Array(28 + padded.length + binary.length), v = new DataView(bytes.buffer)
  v.setUint32(0, 0x46546c67, true); v.setUint32(4, 2, true); v.setUint32(8, bytes.length, true)
  v.setUint32(12, padded.length, true); v.setUint32(16, 0x4e4f534a, true); bytes.set(padded, 20)
  v.setUint32(20 + padded.length, binary.length, true); v.setUint32(24 + padded.length, 0x004e4942, true); bytes.set(binary, 28 + padded.length)
  return bytes
}
function crc(raw: Uint8Array) {
  let result = 0xffffffff
  for (const byte of raw) { result ^= byte; for (let i = 0; i < 8; i++) result = result & 1 ? result >>> 1 ^ 0xedb88320 : result >>> 1 }
  return (result ^ 0xffffffff) >>> 0
}
function zip(entries: [string, Uint8Array][]) {
  const parts: Uint8Array[] = [], headers: Uint8Array[] = []; let offset = 0
  for (const [name, bytes] of entries) {
    const n = new TextEncoder().encode(name), local = new Uint8Array(30 + n.length + bytes.length), l = new DataView(local.buffer)
    l.setUint32(0, 0x04034b50, true); l.setUint16(4, 20, true); l.setUint32(14, crc(bytes), true)
    l.setUint32(18, bytes.length, true); l.setUint32(22, bytes.length, true); l.setUint16(26, n.length, true); local.set(n, 30); local.set(bytes, 30 + n.length)
    const central = new Uint8Array(46 + n.length), c = new DataView(central.buffer)
    c.setUint32(0, 0x02014b50, true); c.setUint16(6, 20, true); c.setUint32(16, crc(bytes), true); c.setUint32(20, bytes.length, true)
    c.setUint32(24, bytes.length, true); c.setUint16(28, n.length, true); c.setUint32(42, offset, true); central.set(n, 46)
    parts.push(local); headers.push(central); offset += local.length
  }
  const size = headers.reduce((total, part) => total + part.length, 0), end = new Uint8Array(22), e = new DataView(end.buffer)
  e.setUint32(0, 0x06054b50, true); e.setUint16(8, entries.length, true); e.setUint16(10, entries.length, true); e.setUint32(12, size, true); e.setUint32(16, offset, true)
  const all = new Uint8Array(offset + size + 22); let at = 0
  for (const part of [...parts, ...headers, end]) { all.set(part, at); at += part.length } return all
}
async function candidate() {
  const preview = glb(), sourceSha256 = hash(preview), license = { name: '隔离协议测试许可', reference: 'fixture/LICENSE', origin: 'offline-contract-fixture' }
  const profile: BlenderProfile = { id: 'vehicle', name: '车辆', kind: 'vehicle', available: true, sourceSha256, license }
  const fbx = new TextEncoder().encode('Kaydara FBX Binary  \0\x1a\0PROTOCOL-TEST-not-engine-asset')
  const artifact = (fileName: string, raw: Uint8Array) => ({ fileName, sha256: hash(raw), bytes: raw.length })
  const dimensions = { lengthM: 4, widthM: 2, heightM: 1.5 }
  const evidence = { kind: 'vehicle', status: 'passed', license, sourceSha256, profileSha256: '1'.repeat(64), colliderSha256: '2'.repeat(64),
    blender: '4.5.18 LTS', dimensions, collision: { shape: 'box', dimensions, center: { x: 0, y: 0, z: .75 } },
    outputSha256: hash(preview), fbxSha256: hash(fbx), productionAccepted: false, engineVerified: false }
  const artifacts = { preview: artifact('candidate.glb', preview), fbx: artifact('candidate.fbx', fbx) }
  const manifest = { ...evidence, schemaVersion: 'aw-hil.blender-manifest/1', artifacts }, manifestBytes = encode(manifest)
  const report = { ...evidence, schemaVersion: 'aw-hil.blender-report/1', executableSha256: '3'.repeat(64), artifacts: { ...artifacts, manifest: artifact('candidate.manifest.json', manifestBytes) } }
  const bytes = zip([['candidate.glb', preview], ['candidate.fbx', fbx], ['candidate.manifest.json', manifestBytes], ['report.json', encode(report)]])
  return verifyBlenderPackage(bytes, hash(bytes), profile, sourceSha256, signal())
}
function json(data: unknown, status = 200) { return new Response(JSON.stringify({ code: status === 200 ? 0 : status, contract, data }), { status, headers: { 'content-type': 'application/json' } }) }

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('工具状态与旧入口拒绝', () => {
  it('道路工具占用是明确非就绪状态，不使其他工具状态被丢弃', async () => {
    const tools = ['roadgen', 'blender', 'scenariogeneration', 'esmini'].map(id => ({ id, name: id, version: 'fixture', license: 'fixture', detail: '隔离状态', status: id === 'roadgen' ? 'busy' : 'ready' }))
    vi.stubGlobal('fetch', vi.fn(async () => json({ tools })))
    expect(await readOpenTools()).toEqual(tools)
  })
  it('工具响应头已到而正文永不结束时仍在15秒总时限内失败并取消读取', async () => {
    vi.useFakeTimers(); const canceled = vi.fn()
    const stream = new ReadableStream<Uint8Array>({ cancel: canceled })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })))
    let completed = false
    const pending = readOpenTools().catch(() => { completed = true })
    await vi.advanceTimersByTimeAsync(15_001)
    expect(completed).toBe(true); expect(canceled).toHaveBeenCalledTimes(1)
    await pending
  })
  it('缺少或重复的工具状态不能显示全部就绪', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ tools: [] })))
    await expect(readOpenTools()).rejects.toThrow('工具状态不完整')
    vi.stubGlobal('fetch', vi.fn(async () => json({ tools: Array(4).fill({ id: 'roadgen', status: 'ready' }) })))
    await expect(readOpenTools()).rejects.toThrow('工具状态不完整')
  })
  it('旧GLB转换不再发送请求或丢弃完整包证据', async () => {
    const transport = vi.fn(); vi.stubGlobal('fetch', transport)
    await expect(convertModel(new File(['invalid'], 'wrong.txt'), 'vehicle')).rejects.toThrow('已审核配置')
    await expect(convertModel(new File([glb()], 'original.glb'), 'obstacle')).rejects.toThrow('已停用')
    expect(transport).not.toHaveBeenCalled()
  })
  it('制作候选保留真实来源和四项未接入物理参数', async () => {
    const value = await candidate()
    expect(value.document.source.sha256).toBe(value.bundle.previewSha256)
    expect(value.document.physics).toHaveLength(4)
    expect(value.document.physics.every(p => p.effect === 'unavailable' && p.value === null && p.reason)).toBe(true)
    expect(value.report.engineVerified).toBe(false); expect(value.report.productionAccepted).toBe(false)
  })
})

describe('工具工作台复用完整包和精确版本登记', () => {
  async function transportFor(value: Awaited<ReturnType<typeof candidate>>, mode = '') {
    const document = validateAssetDocument({ ...value.document, ...identity })
    const metadata = { ...document, status: 'active', available: true, versionNumbers: [1], storageVerified: true,
      productionBundle: { ...value.bundle, bytes: value.packageBytes.length, url: base + '/' + identity.assetId + '/versions/1/bundles/' + value.packageSha256, available: true, availabilityError: null } }
    const calls: { url: string; method: string; headers: Headers }[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method || 'GET'; calls.push({ url, method, headers: new Headers(init.headers) })
      if (url.endsWith('/files') && method === 'POST') return json({ sha256: document.source.sha256, storageVerified: true, bytes: value.file.size })
      if (url.endsWith('/bundles') && method === 'POST') return json({ sha256: value.packageSha256, storageVerified: true, bytes: value.packageBytes.length })
      if (url === base && method === 'POST') {
        expect(JSON.parse(String(init.body))).toEqual({ asset: document, bundleSha256: value.packageSha256 })
        if (mode === 'unknown') throw new TypeError('connection closed')
        return json(metadata)
      }
      if (url.includes('/files/')) {
        const bytes = new Uint8Array(await value.file.arrayBuffer())
        if (mode === 'corrupt-original' && url.includes('/versions/')) bytes[bytes.length - 1] ^= 1
        return new Response(bytes, { headers: { 'content-type': 'model/gltf-binary', etag: '"' + document.source.sha256 + '"' } })
      }
      if (url.includes('/bundles/')) return new Response(value.packageBytes, { headers: { 'content-type': 'application/zip', etag: '"' + value.packageSha256 + '"', 'x-asset-sha256': value.packageSha256 } })
      return json(metadata)
    }))
    return { calls, document }
  }
  it('完整包随资产保存，复用元数据及原件的独立精确版本回读', async () => {
    const value = await candidate(), { calls, document } = await transportFor(value)
    const result = await registerBlenderCandidate(value, identity, signal())
    expect(result.assetId).toBe(identity.assetId); expect(result.source).toEqual(document.source)
    expect(calls.map(call => call.method)).toEqual(['POST', 'GET', 'POST', 'GET', 'POST', 'GET', 'GET', 'GET'])
    expect(calls[5].url).toBe(base + '/' + identity.assetId + '?version=1')
    expect(calls[6].url).toContain('/versions/1/files/')
    expect(calls[7].url).toContain('/versions/1/bundles/')
    expect(calls.every(call => !call.headers.has('x-aw-user'))).toBe(true)
  })
  it('提交前重验完整包，篡改不触发任何上传', async () => {
    const value = await candidate(); value.packageBytes[value.packageBytes.length - 1] ^= 1
    const transport = vi.fn(); vi.stubGlobal('fetch', transport)
    await expect(registerBlenderCandidate(value, identity, signal())).rejects.toThrow('制作包摘要')
    expect(transport).not.toHaveBeenCalled()
  })
  it('无效资产身份在提交前被现有资产契约拒绝', async () => {
    const value = await candidate(), transport = vi.fn(); vi.stubGlobal('fetch', transport)
    await expect(registerBlenderCandidate(value, { ...identity, name: 'English only' }, signal())).rejects.toThrow('中文')
    expect(transport).not.toHaveBeenCalled()
  })
  it('创建结果未知时保持结果未知且不自动重发', async () => {
    const value = await candidate(), { calls } = await transportFor(value, 'unknown')
    await expect(registerBlenderCandidate(value, identity, signal())).rejects.toMatchObject({ outcomeUnknown: true })
    expect(calls.filter(call => call.url === base && call.method === 'POST')).toHaveLength(1)
    expect(calls).toHaveLength(5)
  })
  it('登记后精确版本原件损坏不会确认登记成功', async () => {
    const value = await candidate(), { calls } = await transportFor(value, 'corrupt-original')
    await expect(registerBlenderCandidate(value, identity, signal())).rejects.toBeInstanceOf(AssetFailure)
    expect(calls).toHaveLength(7)
  })
})
