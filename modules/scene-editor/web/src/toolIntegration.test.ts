import { afterEach, describe, expect, it, vi } from 'vitest'
import { candidateAsset, convertModel, readOpenTools, registerModel, UnconfirmedRegistration,
  type CandidateDetails, type ModelCandidate } from './toolIntegration'

function model() {
  const json = new TextEncoder().encode('{"asset":{"version":"2.0"}} ')
  const padded = new Uint8Array(Math.ceil(json.length / 4) * 4).fill(32); padded.set(json)
  const bytes = new Uint8Array(20 + padded.length), header = new DataView(bytes.buffer)
  bytes.set([0x67, 0x6c, 0x54, 0x46]); header.setUint32(4, 2, true); header.setUint32(8, bytes.length, true)
  header.setUint32(12, padded.length, true); header.setUint32(16, 0x4e4f534a, true); bytes.set(padded, 20)
  return bytes
}
async function digest(bytes: Uint8Array) {
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes.slice().buffer as ArrayBuffer)), byte => byte.toString(16).padStart(2, '0')).join('')
}
const response = (data: unknown, status = 200) => new Response(JSON.stringify({ code: status === 200 ? 0 : status, data }), { status })
const details: CandidateDetails = { assetId: 'test-obstacle', name: '审查测试道具', blueprintId: 'static.test-obstacle', licenseName: '测试夹具许可', licenseReference: 'fixture-license', origin: 'isolated-fixture' }
async function candidate(): Promise<ModelCandidate> {
  const bytes = model(), sha256 = await digest(bytes)
  const dimensions = { lengthM: 4, widthM: 2, heightM: 1.5 }
  return { kind: 'obstacle', fileName: 'fixture.glb', bytes, sha256, sourceSha256: sha256,
    report: { kind: 'obstacle', sourceSha256: sha256, outputSha256: sha256, dimensions,
      collision: { shape: 'box', dimensions, center: { x: 0, y: 0, z: .75 } }, meshCount: 1, materials: [],
      blender: '4.5.18 LTS', productionAccepted: false, engineVerified: false } }
}
afterEach(() => vi.unstubAllGlobals())

describe('开源工具真实产物边界', () => {
  it('缺少工具状态时不会把工具显示为接入成功', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({ tools: [] })))
    await expect(readOpenTools()).rejects.toThrow('工具状态不完整')
  })
  it('核对输入与导出摘要，不为不匹配产物生成预览', async () => {
    const result = await candidate()
    const resultBody = { glbBase64: btoa(String.fromCharCode(...result.bytes)), sha256: result.sha256,
      sourceSha256: result.sourceSha256, bytes: result.bytes.length, report: result.report }
    const fetcher = vi.fn(async () => response(resultBody)); vi.stubGlobal('fetch', fetcher)
    const file = new File([result.bytes.slice().buffer as ArrayBuffer], 'fixture.glb')
    expect((await convertModel(file, 'obstacle')).sha256).toBe(result.sha256)
    expect(fetcher).toHaveBeenCalledWith('/api/v1/scene-editor/tools/blender/convert?kind=obstacle', expect.objectContaining({ method: 'POST', credentials: 'same-origin' }))
    fetcher.mockImplementation(async () => response({ ...resultBody, sha256: 'b'.repeat(64) }))
    await expect(convertModel(file, 'obstacle')).rejects.toThrow('摘要不一致')
    fetcher.mockImplementation(async () => response({ ...resultBody, sourceSha256: 'b'.repeat(64) }))
    await expect(convertModel(file, 'obstacle')).rejects.toThrow('上传原件不一致')
    fetcher.mockImplementation(async () => response({ ...resultBody, report: { ...result.report, productionAccepted: true } }))
    await expect(convertModel(file, 'obstacle')).rejects.toThrow('运行能力标识')
  })
  it('拒绝无效GLB，不触发工具执行', async () => {
    const fetcher = vi.fn(); vi.stubGlobal('fetch', fetcher)
    await expect(convertModel(new File([model()], 'wrong.txt'), 'obstacle')).rejects.toThrow('GLB 原件')
    const invalid = model(); invalid[8] = 0
    await expect(convertModel(new File([invalid], 'wrong.glb'), 'obstacle')).rejects.toThrow('文件长度')
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('车辆只登记已知几何和未接入物理状态，不推定真实参数', async () => {
    const value = await candidate(); value.kind = 'vehicle'; value.report.kind = 'vehicle'
    Object.assign(value.report.collision, { source: 'Blender headless mesh bounds candidate' })
    const asset = candidateAsset(value, details)
    expect(asset.physics).toHaveLength(4)
    expect(asset.physics.every(item => item.effect === 'unavailable' && item.value === null && !!item.reason)).toBe(true)
    expect(asset.source.sha256).toBe(value.sha256)
    expect(asset).not.toHaveProperty('productionAccepted')
    expect(asset.collision).not.toHaveProperty('source')
  })
})

describe('Blender候选登记到唯一主库', () => {
  it('先上传未绑定原件，再登记，元数据和原件均独立读回', async () => {
    const value = await candidate(), asset = candidateAsset(value, details)
    const calls: { url: string; method: string; headers?: HeadersInit }[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, method: init.method || 'GET', headers: init.headers })
      if (url.endsWith('/files')) return response({ sha256: value.sha256, storageVerified: true, bytes: value.bytes.length })
      if (init.method === 'POST') { expect(JSON.parse(String(init.body)).asset).toEqual(asset); return response({ config: asset }) }
      if (url.endsWith('/files/' + value.sha256)) return new Response(value.bytes.slice().buffer as ArrayBuffer)
      return response({ ...asset, available: true })
    }))
    expect((await registerModel(value, details)).assetId).toBe(asset.assetId)
    expect(calls.map(call => call.method)).toEqual(['POST', 'POST', 'GET', 'GET'])
    expect(calls[0].url).toBe('/api/v1/scene-editor/assets/files')
    expect(calls.every(call => !Object.keys(call.headers || {}).some(header => header.toLowerCase() === 'x-aw-user'))).toBe(true)
  })
  it('创建结果未知时拒绝自动重发', async () => {
    const value = await candidate()
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith('/files')) return response({ sha256: value.sha256, storageVerified: true, bytes: value.bytes.length })
      throw new TypeError('connection closed')
    }); vi.stubGlobal('fetch', fetcher)
    await expect(registerModel(value, details)).rejects.toBeInstanceOf(UnconfirmedRegistration)
    expect(fetcher).toHaveBeenCalledTimes(2)
  })
  it('登记后原件损坏或历史回包错配时不会宣称登记完成', async () => {
    const value = await candidate(), asset = candidateAsset(value, details)
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      if (url.endsWith('/files')) return response({ sha256: value.sha256, storageVerified: true, bytes: value.bytes.length })
      if (init.method === 'POST') return response({ config: asset })
      if (url.endsWith('/files/' + value.sha256)) { const damaged = value.bytes.slice(); damaged[damaged.length - 1] ^= 1; return new Response(damaged.buffer as ArrayBuffer) }
      return response({ ...asset, available: true })
    }))
    await expect(registerModel(value, details)).rejects.toThrow('原件摘要')
  })
})
