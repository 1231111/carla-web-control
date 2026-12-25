import { createHash } from 'node:crypto'
import { deflateRawSync } from 'node:zlib'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { loadBlenderProfiles, processBlenderAsset, readProductionLicense, unpackBlenderZip, verifyBlenderPackage, type BlenderProfile } from './blenderAssets'
import { validateAssetDocument, type ActorAssetRecord } from './assetTypes'
const encode = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)), sha = (v: Uint8Array) => createHash('sha256').update(v).digest('hex')
const contract = 'aw-hil.blender-assets/1', signal = () => new AbortController().signal
function glb() {
  const json = encode({ asset: { version: '2.0' }, scenes: [{ nodes: [] }], scene: 0 }), length = Math.ceil(json.length / 4) * 4
  const bytes = new Uint8Array(20 + length); bytes.fill(32, 20); const view = new DataView(bytes.buffer)
  view.setUint32(0, 0x46546c67, true); view.setUint32(4, 2, true); view.setUint32(8, bytes.length, true); view.setUint32(12, length, true); view.setUint32(16, 0x4e4f534a, true); bytes.set(json, 20); return bytes
}
const source = glb(), sourceSha = sha(source), profile: BlenderProfile = { id: 'vehicle', name: '车辆', kind: 'vehicle', available: true, sourceSha256: sourceSha, license: { name: '离线测试许可', reference: 'fixture/LICENSE', origin: 'offline-test-fixture' } }
function crc(raw: Uint8Array) { let c = 0xffffffff; for (const byte of raw) { c ^= byte; for (let bit = 0; bit < 8; bit++) c = c & 1 ? c >>> 1 ^ 0xedb88320 : c >>> 1 } return (c ^ 0xffffffff) >>> 0 }
function zip(entries: [string, Uint8Array][], compressed = false) {
  const locals: Uint8Array[] = [], centrals: Uint8Array[] = []; let offset = 0
  for (const [name, raw] of entries) {
    const nameBytes = new TextEncoder().encode(name), packed = compressed ? deflateRawSync(raw) : raw, method = compressed ? 8 : 0
    const local = new Uint8Array(30 + nameBytes.length + packed.length), l = new DataView(local.buffer)
    l.setUint32(0, 0x04034b50, true); l.setUint16(4, 20, true); l.setUint16(8, method, true); l.setUint32(14, crc(raw), true); l.setUint32(18, packed.length, true); l.setUint32(22, raw.length, true); l.setUint16(26, nameBytes.length, true); local.set(nameBytes, 30); local.set(packed, 30 + nameBytes.length)
    const central = new Uint8Array(46 + nameBytes.length), c = new DataView(central.buffer)
    c.setUint32(0, 0x02014b50, true); c.setUint16(6, 20, true); c.setUint16(10, method, true); c.setUint32(16, crc(raw), true); c.setUint32(20, packed.length, true); c.setUint32(24, raw.length, true); c.setUint16(28, nameBytes.length, true); c.setUint32(42, offset, true); central.set(nameBytes, 46)
    locals.push(local); centrals.push(central); offset += local.length
  }
  const centralLength = centrals.reduce((n, b) => n + b.length, 0), end = new Uint8Array(22), e = new DataView(end.buffer)
  e.setUint32(0, 0x06054b50, true); e.setUint16(8, entries.length, true); e.setUint16(10, entries.length, true); e.setUint32(12, centralLength, true); e.setUint32(16, offset, true)
  const out = new Uint8Array(offset + centralLength + 22); let at = 0; for (const bytes of [...locals, ...centrals, end]) { out.set(bytes, at); at += bytes.length } return out
}
function fixture(edit?: (report: Record<string, any>, manifest: Record<string, any>) => void, compressed = false) {
  const preview = glb(), fbx = new TextEncoder().encode('Kaydara FBX Binary  \0\x1a\0TEST-FIXTURE-not-a-model'), artifact = (fileName: string, bytes: Uint8Array) => ({ fileName, sha256: sha(bytes), bytes: bytes.length })
  const dimensions = { lengthM: 4, widthM: 2, heightM: 1.5 }, evidence = { status: 'passed', kind: 'vehicle', sourceSha256: sourceSha, profileSha256: '1'.repeat(64), colliderSha256: '6'.repeat(64), license: profile.license, blender: '4.5.18 LTS', engineVerified: false, productionAccepted: false, dimensions, collision: { shape: 'box', dimensions, center: { x: 0, y: 0, z: .75 } }, outputSha256: sha(preview), fbxSha256: sha(fbx) }
  const manifest: Record<string, any> = { ...evidence, schemaVersion: 'aw-hil.blender-manifest/1', artifacts: { preview: artifact('candidate.glb', preview), fbx: artifact('candidate.fbx', fbx) } }
  const report: Record<string, any> = { ...evidence, schemaVersion: 'aw-hil.blender-report/1', executableSha256: '2'.repeat(64), artifacts: { ...manifest.artifacts } }
  edit?.(report, manifest)
  const manifestBytes = encode(manifest); report.artifacts.manifest = artifact('candidate.manifest.json', manifestBytes)
  const entries: [string, Uint8Array][] = [['candidate.glb', preview], ['candidate.fbx', fbx], ['candidate.manifest.json', manifestBytes], ['report.json', encode(report)]]
  return { bytes: zip(entries, compressed), entries, report, manifest }
}
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
describe('Blender 配置与真实制作请求', () => {
  it('未安装显式不可用，客户端不自行补配置或身份', async () => {
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: 0, contract, data: { contract, engineVerified: false, profiles: [{ id: 'vehicle', name: '车辆', available: false, reason: 'Blender 未接入' }] } }), { headers: { 'content-type': 'application/json' } })); vi.stubGlobal('fetch', transport)
    expect(await loadBlenderProfiles(signal())).toEqual([{ id: 'vehicle', name: '车辆', available: false, reason: 'Blender 未接入' }])
    expect(transport.mock.calls[0]).toEqual(['/api/v1/scene-editor/blender/profiles', expect.objectContaining({ credentials: 'same-origin', redirect: 'error', signal: expect.any(AbortSignal) })])
    expect((transport.mock.calls[0][1] as RequestInit).headers).toBeUndefined()
  })
  it('可用配置缺少许可、原件摘要或未验收边界时拒绝', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, contract, data: { contract, engineVerified: false, profiles: [{ ...profile, license: undefined }] } }), { headers: { 'content-type': 'application/json' } })))
    await expect(loadBlenderProfiles(signal())).rejects.toThrow('许可证')
  })
  it('源摘要不匹配直接阻断且不发送请求', async () => {
    const transport = vi.fn(); vi.stubGlobal('fetch', transport)
    await expect(processBlenderAsset(profile, new File(['wrong-source'], 'source.fbx'), signal())).rejects.toThrow('原件摘要')
    expect(transport).not.toHaveBeenCalled()
  })
  it.each([501, 503, 504, 403])('HTTP %s 分类明确且不自动重试', async status => {
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: status, contract, message: '可复核的服务失败原因' }), { status, headers: { 'content-type': 'application/json' } })); vi.stubGlobal('fetch', transport)
    await expect(processBlenderAsset(profile, new File([source], 'source.glb'), signal())).rejects.toThrow('可复核的服务失败原因')
    expect(transport).toHaveBeenCalledOnce()
    expect(transport.mock.calls[0][1]).toEqual(expect.objectContaining({ redirect: 'error', headers: expect.objectContaining({ 'X-Asset-Sha256': sourceSha, 'X-Asset-Filename': 'source.glb' }) }))
  })
  it('真实字节请求返回的 ZIP 经摘要与固定成员检查后才交接登记', async () => {
    const { bytes } = fixture(undefined, true)
    vi.stubGlobal('fetch', vi.fn(async () => new Response(bytes, { headers: { 'content-type': 'application/zip', 'x-asset-contract': contract, 'x-engine-verified': 'false', 'x-asset-sha256': sha(bytes) } })))
    const result = await processBlenderAsset(profile, new File([source], 'source.glb'), signal())
    expect(result.document.assetId).toBe(''); expect(result.document.name).toBe(''); expect(result.document.blueprintId).toBe('')
    expect(result.document.physics.every(p => p.effect === 'unavailable' && p.value === null)).toBe(true)
    expect(() => validateAssetDocument(result.document)).toThrow('资产编号')
    expect(result.bundle.sha256).toBe(sha(bytes)); expect(result.bundle.bytes).toEqual(bytes)
    expect(result.report.engineVerified).toBe(false)
  })
})
describe('制作包边界与证据绑定', () => {
  it('完整许可从精确版本包读取，作者、变更、版权与限制不截断', async () => {
    const terms = { ...profile.license!, author: '离线契约测试作者', changes: '逐项记录真实制作变更。'.repeat(40), copyright: '测试版权原文'.repeat(60), restrictions: ['测试限制原文'.repeat(80)] }
    const { bytes } = fixture((report, manifest) => { report.license = manifest.license = terms })
    const candidate = await verifyBlenderPackage(bytes, sha(bytes), { ...profile, license: terms }, sourceSha, signal())
    const asset: ActorAssetRecord = { ...candidate.document, assetId: 'fixture-license', name: '许可读取测试车', available: true, status: 'active', versionNumbers: [1], productionBundle: { ...candidate.bundle, bytes: bytes.length, url: 'https://untrusted.invalid/bundle.zip', available: true, availabilityError: null } }
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(bytes, { headers: { 'content-type': 'application/zip', etag: `"${sha(bytes)}"`, 'x-asset-sha256': sha(bytes) } })); vi.stubGlobal('fetch', transport)
    expect(await readProductionLicense(asset, signal())).toEqual(terms)
    expect(transport.mock.calls[0][0]).toBe(`/api/v1/scene-editor/assets/fixture-license/versions/1/bundles/${sha(bytes)}`)
    asset.productionBundle!.profileSha256 = '7'.repeat(64)
    await expect(readProductionLicense(asset, signal())).rejects.toThrow('当前版本元数据')
    asset.productionBundle!.profileSha256 = candidate.bundle.profileSha256; asset.dimensions = { ...asset.dimensions, lengthM: 10 }
    await expect(readProductionLicense(asset, signal())).rejects.toThrow('当前资产声明')
  })
  it('来源链接超限明确失败，不截断为可登记元数据', async () => {
    const terms = { ...profile.license!, origin: 'https://example.invalid/' + 'x'.repeat(256) }, { bytes } = fixture((report, manifest) => { report.license = manifest.license = terms })
    await expect(verifyBlenderPackage(bytes, sha(bytes), { ...profile, license: terms }, sourceSha, signal())).rejects.toThrow('来源记录缺失或超限')
  })
  it.each([false, true])('核验固定四成员、包与每成员摘要（压缩=%s）', async compressed => {
    const { bytes, entries } = fixture(undefined, compressed), result = await verifyBlenderPackage(bytes, sha(bytes), profile, sourceSha, signal())
    for (const [name, original] of entries) expect(result.memberSha256[name as keyof typeof result.memberSha256]).toBe(sha(original))
    expect(new Uint8Array(await result.file.arrayBuffer())).toEqual(entries[0][1])
  })
  it('错误包摘要、超限声明、路径、重复成员、尾随数据与 CRC 损坏均拒绝', async () => {
    const { bytes, entries } = fixture()
    await expect(verifyBlenderPackage(bytes, '0'.repeat(64), profile, sourceSha, signal())).rejects.toThrow('包摘要')
    const tooLarge = bytes.slice(), view = new DataView(tooLarge.buffer), central = view.getUint32(tooLarge.length - 6, true); view.setUint32(central + 24, 128 * 1024 * 1024 + 1, true)
    await expect(unpackBlenderZip(tooLarge, signal())).rejects.toThrow('超限')
    await expect(unpackBlenderZip(zip([['../candidate.glb', entries[0][1]], ...entries.slice(1)]), signal())).rejects.toThrow('成员名')
    await expect(unpackBlenderZip(zip([entries[0], entries[0], ...entries.slice(2)]), signal())).rejects.toThrow('成员名')
    await expect(unpackBlenderZip(new Uint8Array([...bytes, 0]), signal())).rejects.toThrow('目录')
    const bad = bytes.slice(); bad[30 + 'candidate.glb'.length + 1] ^= 1; await expect(unpackBlenderZip(bad, signal())).rejects.toThrow('CRC')
  })
  it.each(['source', 'license', 'acceptance', 'member', 'evidence'])('%s 篡改即使重算包摘要也被拒绝', async mode => {
    const { bytes } = fixture((report, manifest) => {
      if (mode === 'source') report.sourceSha256 = '3'.repeat(64)
      if (mode === 'license') report.license = { name: 'another', reference: 'wrong' }
      if (mode === 'acceptance') report.engineVerified = true
      if (mode === 'member') report.artifacts.preview = { ...report.artifacts.preview, sha256: '4'.repeat(64) }
      if (mode === 'evidence') manifest.profileSha256 = '5'.repeat(64)
    })
    await expect(verifyBlenderPackage(bytes, sha(bytes), profile, sourceSha, signal())).rejects.toThrow()
  })
  it('拒绝重复 JSON 字段和解压长度不一致', async () => {
    const { entries } = fixture(), invalid = entries.map(([name, bytes]) => [name, name === 'report.json' ? new TextEncoder().encode('{"status":"failed","status":"passed"}') : bytes] as [string, Uint8Array]), bytes = zip(invalid)
    await expect(verifyBlenderPackage(bytes, sha(bytes), profile, sourceSha, signal())).rejects.toThrow('重复字段')
    const compressed = zip(entries, true), v = new DataView(compressed.buffer), at = v.getUint32(compressed.length - 6, true), original = v.getUint32(at + 24, true); v.setUint32(at + 24, original - 1, true); v.setUint32(22, original - 1, true)
    await expect(unpackBlenderZip(compressed, signal())).rejects.toThrow('上限')
  })
})
