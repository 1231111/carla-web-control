import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { loadComposerResources } from './composerResources'
import type { ActorAssetRecord } from './assetTypes'
import type { RoadArtifact, RoadReference } from './roads'
import type { SceneActor, SceneDocument } from './sceneComposer'

const sha = (bytes: Uint8Array) => createHash('sha256').update(bytes).digest('hex')
const encode = (text: string) => new TextEncoder().encode(text)
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
const assetBase = '/api/v1/scene-editor/assets'
const units = { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' } as const
function glb(version = 1) {
  const binary = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer)
  const document = { asset: { version: '2.0', generator: 'offline-resource-fixture-' + version },
    buffers: [{ byteLength: binary.length }], bufferViews: [{ buffer: 0, byteLength: binary.length }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3' }], meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    nodes: [{ mesh: 0 }], scenes: [{ nodes: [0] }], scene: 0 }
  const text = encode(JSON.stringify(document)), padded = new Uint8Array(Math.ceil(text.length / 4) * 4).fill(32); padded.set(text)
  const bytes = new Uint8Array(28 + padded.length + binary.length), header = new DataView(bytes.buffer)
  header.setUint32(0, 0x46546c67, true); header.setUint32(4, 2, true); header.setUint32(8, bytes.length, true)
  header.setUint32(12, padded.length, true); header.setUint32(16, 0x4e4f534a, true); bytes.set(padded, 20)
  header.setUint32(20 + padded.length, binary.length, true); header.setUint32(24 + padded.length, 0x004e4942, true); bytes.set(binary, 28 + padded.length)
  return bytes
}
function asset(id = 'car', version = 1): ActorAssetRecord {
  const dimensions = { lengthM: 4, widthM: 2, heightM: 1.5 }
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: id, version, kind: 'vehicle', blueprintId: 'vehicle.fixture', name: '离线资源夹具',
    dimensions, collision: { shape: 'box', dimensions, center: { x: 0, y: 0, z: .75 } },
    physics: ['wheelWidthM', 'corneringStiffness', 'springRate', 'suspensionDampingRatio'].map(key => ({
      key, value: null, unit: 'fixture-unit', source: 'offline-resource-fixture', effect: 'unavailable', reason: '测试夹具不声明引擎参数' })),
    license: { name: '仅限协议测试', reference: 'fixture/LICENSE' },
    source: { fileName: 'fixture.glb', sha256: sha(glb(version)), origin: 'offline-resource-fixture' },
    status: 'active', available: true, versionNumbers: Array.from({ length: Math.max(version, 2) }, (_, i) => i + 1) }
}
function actor(value = asset(), id = 'ego'): SceneActor {
  return { id, role: id === 'ego' ? 'ego' : 'traffic', kind: value.kind, assetId: value.assetId, assetVersion: value.version,
    blueprintId: value.blueprintId, name: '测试对象' + id, pose: { x: 0, y: 0, z: 0, yawDeg: 0 }, speedMps: 0, route: [], behaviors: [],
    ...(value.dynamicsProfile ? { dynamicsProfile: clone(value.dynamicsProfile) } : {}) }
}
function road(): RoadArtifact {
  const xodr = '\uFEFF<OpenDRIVE><road id="0" length="20" name="offline-fixture" /></OpenDRIVE>', digest = sha(encode(xodr))
  return { xodr, sha256: digest, engineVerified: false, storageVerified: false,
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', sourceFileId: digest, fileSha256: digest,
      roadMu: .8, segments: [{ roadId: '0', startM: 2, endM: 5, roadMu: .4 }] },
    validation: { passed: true, sha256: digest, checks: [{ name: 'offline-protocol-fixture', passed: true }], roads: 1, lengthM: 20, junctions: 0, connections: 0 },
    preview: { roads: [{ id: '0', name: '离线路段', junctionId: '-1', lengthM: 20, centerline: [[0, 0], [20, 0]],
      lanes: [{ id: -1, type: 'driving', widthM: 3.5, marking: 'none', centerline: [[0, -1.75], [20, -1.75]],
        leftEdge: [[0, 0], [20, 0]], rightEdge: [[0, -3.5], [20, -3.5]] }] }], signals: [] } }
}
function scene(roadRef: SceneDocument['road'] = road().road, actors = [actor()]): SceneDocument {
  return { schemaVersion: 'aw-hil.scene-document/1', name: '资源恢复测试', coordinateSystem: units, road: roadRef, actors,
    environment: { weather: 'clear' }, durationS: 60, provenance: { source: 'offline-resource-fixture' } }
}
const carlaRoad = () => ({ schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town03', roadMu: .8, segments: [] }) as SceneDocument['road']
const json = (data: unknown, contract: string) => new Response(JSON.stringify({ code: 0, data, contract }), { headers: { 'content-type': 'application/json' } })
function route(records = [asset()], network = road(), edit?: (url: string, init: RequestInit, normal: Response) => Response | Promise<Response>) {
  const calls: { url: string; init: RequestInit }[] = []
  const fetcher = vi.fn(async (url: string, init: RequestInit = {}) => {
    calls.push({ url, init })
    let normal: Response
    if (url.startsWith('/api/v1/scenarios/source-files/')) normal = new Response(encode(network.xodr))
    else if (url.endsWith('/roads/import')) normal = json({ ...network, contract: 'aw-hil.road-authoring/1' }, 'unused')
    else if (url.includes('/versions/')) {
      const version = Number(url.match(/\/versions\/(\d+)\//)?.[1])
      const row = records.find(record => record.version === version && url.includes('/' + encodeURIComponent(record.assetId) + '/'))
      if (!row) return new Response(null, { status: 410 })
      normal = new Response(glb(row.version), { headers: { 'content-type': 'model/gltf-binary', etag: '"' + row.source.sha256 + '"' } })
    } else {
      const row = records.find(record => url === assetBase + '/' + encodeURIComponent(record.assetId) + '?version=' + record.version)
      if (!row) return new Response(null, { status: 404 })
      normal = json(row, 'aw-hil.actor-assets/1')
    }
    return edit ? edit(url, init, normal) : normal
  })
  vi.stubGlobal('fetch', fetcher)
  return { calls, fetcher }
}
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('场景重开的真实道路资源', () => {
  it('按原件字节核对含BOM的道路并保留已存参数和摩擦分段', async () => {
    const network = road(), document = scene(network.road)
    ;(document.road as RoadReference).parameters = { template: 'straight', lengthM: 20, lanesPerDirection: 1, laneWidthM: 3.5, signals: [] }
    const before = clone(document), { calls } = route([asset()], network)
    const result = await loadComposerResources(document, new AbortController().signal)
    expect(document).toEqual(before); expect(result.roadArtifact?.road).toEqual(before.road)
    expect(result.roadArtifact?.storageVerified).toBe(true); expect(result.roadArtifact?.engineVerified).toBe(false)
    const imported = calls.find(call => call.url.endsWith('/roads/import'))!
    expect(JSON.parse(String(imported.init.body))).toEqual({ xodr: network.xodr, sha256: network.sha256, roadMu: .8, segments: network.road.segments })
    expect(result.assets[0].version).toBe(1); expect(result.warnings).toEqual([])
    expect(calls.every(call => call.init.credentials === 'same-origin' && call.init.redirect === 'error')).toBe(true)
  })
  it('内置CARLA地图仅保留真实引用，明确没有路网预览', async () => {
    const { calls } = route(), result = await loadComposerResources(scene(carlaRoad()), new AbortController().signal)
    expect(result.roadArtifact).toBeNull(); expect(result.warnings.join('')).toContain('未接入该地图的真实路网预览')
    expect(calls.every(call => call.url.startsWith(assetBase))).toBe(true)
  })
  it.each(['hash', 'missing', 'oversize', 'encoding'])('道路原件%s失败不会改造或伪造路网', async mode => {
    const network = road()
    if (mode === 'encoding') { const invalid = new Uint8Array([0xff, 0xfe]); network.sha256 = sha(invalid); network.road.sourceFileId = network.road.fileSha256 = network.sha256 }
    const { calls } = route([], network, (url, _init, normal) => {
      if (!url.includes('/source-files/')) return normal
      if (mode === 'hash') return new Response(encode(network.xodr + 'changed'))
      if (mode === 'missing') return new Response(null, { status: 410 })
      if (mode === 'oversize') return new Response('x', { headers: { 'content-length': String(2 * 1024 * 1024 + 1) } })
      return new Response(new Uint8Array([0xff, 0xfe]))
    })
    await expect(loadComposerResources(scene(network.road, []), new AbortController().signal)).rejects.toThrow()
    expect(calls).toHaveLength(1)
  })
  it.each(['contract', 'sha', 'xodr', 'mu', 'segments', 'parameters', 'geometry'])('道路回执%s错配不能恢复可用路网', async mode => {
    const network = road(), changed = clone(network)
    if (mode === 'sha') changed.sha256 = 'f'.repeat(64)
    if (mode === 'xodr') changed.xodr += ' '
    if (mode === 'mu') changed.road.roadMu = .5
    if (mode === 'segments') changed.road.segments = []
    if (mode === 'parameters') changed.road.parameters = { template: 'curve', lengthM: 20, radiusM: 30, lanesPerDirection: 1, laneWidthM: 3.5, signals: [] }
    if (mode === 'geometry') changed.preview.roads[0].lanes[0].leftEdge = [[NaN, 0], [1, 0]]
    route([], network, (url, _init, normal) => url.endsWith('/roads/import')
      ? json({ ...changed, contract: mode === 'contract' ? 'wrong/1' : 'aw-hil.road-authoring/1' }, 'unused') : normal)
    await expect(loadComposerResources(scene(network.road, []), new AbortController().signal)).rejects.toThrow()
  })
})

describe('Actor精确资产版本与整体恢复门禁', () => {
  it('同一资产多版本共存且重复实例只读取一次对应版本，不查询最新', async () => {
    const one = asset('car', 1), two = asset('car', 2), { calls } = route([one, two])
    const document = scene(carlaRoad(), [actor(one), actor(two, 'second'), actor(one, 'third')])
    const result = await loadComposerResources(document, new AbortController().signal)
    expect(result.assets.map(row => [row.assetId, row.version])).toEqual([['car', 1], ['car', 2]])
    expect(calls.map(call => call.url).sort()).toEqual([
      assetBase + '/car?version=1', assetBase + '/car?version=2',
      assetBase + '/car/versions/1/files/' + one.source.sha256, assetBase + '/car/versions/2/files/' + two.source.sha256,
    ].sort())
  })
  it.each(['kind', 'blueprint', 'dynamics', 'retired', 'missing', 'version'])('资产%s不符时不静默跳过或用新版替代', async mode => {
    const value = asset(), bound = actor(value)
    if (mode === 'kind') bound.kind = 'pedestrian'
    if (mode === 'blueprint') bound.blueprintId = 'vehicle.wrong'
    if (mode === 'dynamics') bound.dynamicsProfile = { resourceId: 'vehicle-fixture', resourceVersion: 3, resourceType: 'vehicle' }
    if (mode === 'retired') { value.status = 'retired'; value.available = false }
    if (mode === 'missing') value.available = false
    if (mode === 'version') value.version = 2
    const { calls } = route([value])
    await expect(loadComposerResources(scene(carlaRoad(), [bound]), new AbortController().signal)).rejects.toThrow()
    expect(calls).toHaveLength(1); expect(calls[0].url).toContain('?version=1')
  })
  it('相同动力学精确引用按字段比较，不受JSON键顺序影响', async () => {
    const value = asset(); value.dynamicsProfile = { resourceId: 'vehicle-fixture', resourceVersion: 2, resourceType: 'vehicle' }
    const bound = actor(value); bound.dynamicsProfile = { resourceType: 'vehicle', resourceVersion: 2, resourceId: 'vehicle-fixture' }
    route([value])
    const result = await loadComposerResources(scene(carlaRoad(), [bound]), new AbortController().signal)
    expect(result.assets[0].dynamicsProfile).toEqual(bound.dynamicsProfile)
  })
  it('原件独立读取损坏则整体失败，已存文档不被改变', async () => {
    const document = scene(carlaRoad()), before = clone(document)
    route([asset()], road(), (url, _init, normal) => url.includes('/versions/')
      ? new Response(glb(2), { headers: { 'content-type': 'model/gltf-binary', etag: '"' + asset().source.sha256 + '"' } }) : normal)
    await expect(loadComposerResources(document, new AbortController().signal)).rejects.toThrow('摘要')
    expect(document).toEqual(before)
  })
  it('最多四个唯一资源并行读取，取消后不启动后续批次', async () => {
    const records = Array.from({ length: 9 }, (_, i) => asset('car-' + i))
    const controller = new AbortController(), seen: AbortSignal[] = []
    vi.stubGlobal('fetch', vi.fn((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
      const current = init.signal as AbortSignal; seen.push(current)
      current.addEventListener('abort', () => reject(current.reason), { once: true })
    })))
    const task = loadComposerResources(scene(carlaRoad(), records.map((row, i) => actor(row, 'actor-' + i))), controller.signal)
    await vi.waitFor(() => expect(seen.length).toBe(4))
    controller.abort()
    await expect(task).rejects.toMatchObject({ name: 'AbortError' })
    expect(seen).toHaveLength(4); expect(seen.every(current => current.aborted)).toBe(true)
  })
  it('进入前已经取消时没有网络请求', async () => {
    const { fetcher } = route(), controller = new AbortController(); controller.abort()
    await expect(loadComposerResources(scene(), controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetcher).not.toHaveBeenCalled()
  })
})