import { afterEach, expect, it, vi } from 'vitest'
import { checkedNativeCatalog, loadNativeAssets, nativeActorPose, nativeDocument, nativeReference } from './nativeAssets'
import { nativeCatalogFixture, nativeCatalogResponse } from './nativeAssets.fixture'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('目录只接受内容寻址精确版本与同世界原生来源，不给GLB或动力学生成替身', () => {
  const catalog = nativeCatalogFixture(), before = structuredClone(catalog)
  expect(checkedNativeCatalog(catalog)).toEqual(catalog)
  expect(catalog).toEqual(before)
  expect(nativeReference({ assetId: catalog.assets[0]!.assetId, assetVersion: 1, assetDigest: catalog.assets[0]!.assetDigest })).toBe(true)
  expect(nativeReference({ assetId: 'software:custom', assetVersion: 1, assetDigest: catalog.assets[0]!.assetDigest })).toBe(false)
  expect(nativeReference({ assetId: catalog.assets[0]!.assetId, assetVersion: 2, assetDigest: catalog.assets[0]!.assetDigest })).toBe(false)
  expect(nativeDocument({ provenance: { source: 'carla-official-editor/1', sourceSha256: catalog.sourceSha256 } })).toBe(true)
  expect(nativeDocument({ provenance: { source: 'carla-official-editor/1' } })).toBe(false)
  for (const asset of catalog.assets) for (const field of ['dimensions', 'glb', 'previewUrl', 'dynamicsProfile', 'engineVerified']) expect(asset).not.toHaveProperty(field)
})

const invalidCatalogCases: Array<[string, (value: any) => void]> = [
  ['合同', value => { value.contractVersion = 'unknown/1' }],
  ['生产宣称', value => { value.productionAccepted = true }],
  ['目录摘要', value => { value.sourceSha256 = 'bad' }],
  ['世界', value => { value.source.worldId = 'unknown-world' }],
  ['地图', value => { value.source.mapName = '' }],
  ['道路摘要', value => { value.source.opendriveSha256 = 'bad' }],
  ['出生点有限值', value => { value.source.spawnPoints[0].poseENU.x = Infinity }],
  ['天气有限值', value => { value.source.weather.fog_density = NaN }],
  ['空资产', value => { value.assets = [] }],
  ['自制ID洗原生', value => { value.assets[0].assetId = 'uploaded:similar-model' }],
  ['错误版本', value => { value.assets[0].assetVersion = 2 }],
  ['内容摘要', value => { value.assets[0].assetDigest = 'e'.repeat(64) }],
  ['标线冒充接入', value => { value.assets[0].kind = 'road-marking' }],
  ['重复ID', value => { value.assets.push(structuredClone(value.assets[0])) }],
  ['不存在蓝图', value => { value.assets[0].blueprintId = 'vehicle.missing' }],
  ['蓝图混地图绑定', value => { value.assets[0].nativeBinding = structuredClone(value.assets[2].nativeBinding) }],
  ['异世界地图灯', value => { value.assets[2].nativeBinding.worldId = '102' }],
  ['不存在地图灯', value => { value.assets[2].nativeBinding.nativeActorId = 32 }],
]
it.each(invalidCatalogCases)('拒绝%s，无原生资格回退', (_name, change) => {
  const catalog = nativeCatalogFixture(); change(catalog)
  expect(() => checkedNativeCatalog(catalog)).toThrow('原生目录拒绝')
})

it('位置仅来自明确的实际出生点或同世界地图对象，返回值不共享原件引用', () => {
  const catalog = nativeCatalogFixture()
  const pose = nativeActorPose(catalog, catalog.assets[0]!, 7)
  expect(pose).toEqual(catalog.source.spawnPoints[0]!.poseENU)
  pose.x = 999; expect(catalog.source.spawnPoints[0]!.poseENU.x).toBe(10)
  expect(() => nativeActorPose(catalog, catalog.assets[0]!, -1)).toThrow('实际出生点')
  expect(() => nativeActorPose({ ...catalog, source: { ...catalog.source, spawnPoints: [] } }, catalog.assets[0]!, 7)).toThrow('实际出生点')
  expect(nativeActorPose(catalog, catalog.assets[2]!, -1)).toEqual(catalog.source.mapActors[0]!.poseENU)
})

it('读取固定目录端点沿用同源/禁止重定向，精确返回服务器目录且不调用GLB API', async () => {
  const catalog = nativeCatalogFixture(), fetcher = vi.fn().mockResolvedValue(nativeCatalogResponse(catalog))
  vi.stubGlobal('fetch', fetcher)
  expect(await loadNativeAssets()).toEqual(catalog)
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher).toHaveBeenCalledWith('/api/v1/scene-editor/assets/native-source', expect.objectContaining({ credentials: 'same-origin', redirect: 'error', signal: expect.any(AbortSignal) }))
})

const rejectedTransportHeaders: Array<[string, Record<string, string>]> = [
  ['非JSON', { 'Content-Type': 'text/plain' }],
  ['压缩编码', { 'Content-Type': 'application/json', 'Content-Encoding': 'gzip' }],
  ['声明超限', { 'Content-Type': 'application/json', 'Content-Length': String(8 * 1024 * 1024 + 1) }],
]
it.each(rejectedTransportHeaders)('目录%s响应拒绝，不能沿用旧目录', async (_label, headers) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data: nativeCatalogFixture() }), { headers })))
  await expect(loadNativeAssets()).rejects.toThrow()
})

it('8MiB确切有效JSON通过，超限流被取消且拒绝', async () => {
  const raw = JSON.stringify({ code: 0, data: nativeCatalogFixture() }), bytes = new TextEncoder().encode(raw).length
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(raw + ' '.repeat(8 * 1024 * 1024 - bytes), { headers: { 'Content-Type': 'application/json' } })))
  expect((await loadNativeAssets()).source.mapName).toBe('SoftwareFixture/Town')
  const cancel = vi.fn()
  const body = new ReadableStream<Uint8Array>({ start(controller) { controller.enqueue(new Uint8Array(8 * 1024 * 1024 + 1)) }, cancel })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: { 'Content-Type': 'application/json' } })))
  await expect(loadNativeAssets()).rejects.toThrow('上限')
  expect(cancel).toHaveBeenCalledTimes(1)
})

it.each(['{"code":0,"code":0,"data":{}}', '{"code":0,"data":{},"unused":1e999}'])('目录JSON重复键或非有限值不被接受', async raw => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(raw, { headers: { 'Content-Type': 'application/json' } })))
  await expect(loadNativeAssets()).rejects.toThrow()
})

it('服务器明确拒绝保留原因，不返回已读旧来源', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 409, message: '原生来源已经漂移' }), { status: 409, headers: { 'Content-Type': 'application/json' } })))
  await expect(loadNativeAssets()).rejects.toThrow('原生来源已经漂移')
})

it('取消覆盖挂起fetch和挂起body，释放读取资源且不重试', async () => {
  const fetcher = vi.fn(() => new Promise<Response>(() => undefined)), first = new AbortController()
  vi.stubGlobal('fetch', fetcher)
  const fetching = loadNativeAssets(first.signal); first.abort()
  await expect(fetching).rejects.toThrow('取消')
  expect(fetcher).toHaveBeenCalledTimes(1)
  const cancel = vi.fn(), body = new ReadableStream<Uint8Array>({ cancel })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: { 'Content-Type': 'application/json' } })))
  const second = new AbortController(), reading = loadNativeAssets(second.signal)
  await Promise.resolve(); await Promise.resolve(); second.abort()
  await expect(reading).rejects.toThrow('取消')
  expect(cancel).toHaveBeenCalledTimes(1)
})

it('原生目录15秒总预算到期拒绝挂起请求，不重试或返回旧目录', async () => {
  vi.useFakeTimers()
  const fetcher = vi.fn(() => new Promise<Response>(() => undefined)); vi.stubGlobal('fetch', fetcher)
  const rejected = expect(loadNativeAssets()).rejects.toThrow('总时限')
  await vi.advanceTimersByTimeAsync(15000); await rejected
  expect(fetcher).toHaveBeenCalledTimes(1)
})
