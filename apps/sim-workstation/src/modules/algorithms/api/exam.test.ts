import { afterEach, expect, it, vi } from 'vitest'
import { examApi } from './exam'
afterEach(() => vi.unstubAllGlobals())
it('考试API走既有同源transport，编码ID，读证据不触发运行', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, message: '', data: { gaps: ['missing'] } }), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  expect(await examApi.evidence('run/one', 'evaluation')).toEqual({ gaps: ['missing'] })
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/exam/runs/run%2Fone/evaluation')
  expect(fetch.mock.calls[0][1]).toMatchObject({ credentials: 'omit', mode: 'same-origin', redirect: 'error' })
  expect(fetch.mock.calls[0][1].method).toBeUndefined()
})

it('场景预检只读精确发布版本，编码身份且不触发任务冻结', async () => {
  const data={contractVersion:'aw-hil.scene-execution-readiness/1',scenarioId:'s/1',scenarioVersionId:'v?1',readyToFreeze:false,checks:[{code:'engine_asset_binding_missing',field:'assets.nativeQualification',message:'缺精确原生资格',nextStep:'完成原生验证',blocking:true}],productionAccepted:false}
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({code:0,data}),{status:200}))
  vi.stubGlobal('fetch',fetch)
  expect(await examApi.scenarioPreflight('s/1','v?1')).toEqual(data)
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/exam/scenarios/s%2F1/versions/v%3F1/preflight')
  expect(fetch.mock.calls[0][1].method).toBeUndefined()
})

it('四车发布将被测编号与空脚本主车分开发送，不拼接JSON流程', async () => {
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({code:0,data:{id:'scene',versionId:'v'}}),{status:200}))
  vi.stubGlobal('fetch',fetch)
  await examApi.publishOfficial({actors:[{id:'vut-1',route:[]}]},undefined,['vut-1','vut-2','vut-3','vut-4'])
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({document:{actors:[{id:'vut-1',route:[]}]},testedVehicleIds:['vut-1','vut-2','vut-3','vut-4']})
})

it('官方精确历史版本只读编码场景与版本编号，不触发发布或冻结', async () => {
  const record={id:'scene/one',scenarioId:'scene/one',versionId:'v?2',plan:{testedVehicleIds:['A','B','C','D']}}
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({code:0,data:record}),{status:200}))
  vi.stubGlobal('fetch',fetch)
  expect(await examApi.officialScene('scene/one','v?2')).toEqual(record)
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/exam/official-scenes/scene%2Fone/versions/v%3F2')
  expect(fetch.mock.calls[0][1].method).toBeUndefined()
})

it('版本对比编码两个独立Run并保留可比性、规则与指标，不触发运行', async () => {
  const data = { comparable: false, reasons: ['sensor-config differs'], runs: [{ runId: 'one', algorithmVerdict: 'passed', sceneVerdict: 'inconclusive' }], metricDeltas: [] }
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data }), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  expect(await examApi.compare('run/one', 'run?two')).toEqual(data)
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/exam/runs/run%2Fone/comparison/run%3Ftwo')
  expect(fetch.mock.calls[0][1].method).toBeUndefined()
})

it('归档清单与页只读绑定同一封存和有界8帧，不取整段时间线', async () => {
  const fetch=vi.fn().mockImplementation(async () => new Response(JSON.stringify({code:0,data:{productionAccepted:false}}),{status:200}))
  vi.stubGlobal('fetch',fetch)
  await examApi.archiveManifest('run/one')
  await examApi.archivePage('run/one','a?b',8)
  expect(fetch.mock.calls.map(call=>call[0])).toEqual(['/api/v1/exam/runs/run%2Fone/archive/manifest','/api/v1/exam/runs/run%2Fone/archive/frames?sealSha256=a%3Fb&offset=8&limit=8'])
  expect(fetch.mock.calls.every(call=>call[1].method===undefined)).toBe(true)
})

function nativeCatalog() {
  const digest = 'd'.repeat(64)
  return { contractVersion: 'aw-hil.native-asset-catalog/1', sourceSha256: 'c'.repeat(64), productionAccepted: false,
    source: { schemaVersion: 'aw-hil.official-native-source/1', serverVersion: '1.0', worldId: '123', mapName: 'SoftwareTown', opendriveSha256: 'a'.repeat(64), blueprintsSha256: 'b'.repeat(64), blueprints: [{ id: 'vehicle.software.fixture' }], mapActors: [], weather: { cloudiness: 10 }, spawnPoints: [{ index: 7, poseENU: { x: 1, y: 2, z: .3, yawDeg: 0 } }] },
    assets: [{ assetId: 'carla-native-' + digest, assetVersion: 1, assetDigest: digest, blueprintId: 'vehicle.software.fixture', name: '软件规范车辆', kind: 'vehicle', sourceKind: 'blueprint' }] }
}
it('原生规范目录走既有鉴权只读资源端点，原nativeSource读接口保持兼容且不篡改raw source', async () => {
  const catalog = nativeCatalog(), original = structuredClone(catalog)
  const fetcher = vi.fn().mockImplementation(async (path: string) => new Response(JSON.stringify({ code: 0, data: path.includes('/resources/') ? catalog : catalog.source }), { status: 200 }))
  vi.stubGlobal('fetch', fetcher)
  expect(await examApi.nativeAssets()).toEqual(catalog)
  expect(await examApi.nativeSource()).toEqual(catalog.source)
  expect(fetcher.mock.calls.map(call => call[0])).toEqual(['/api/v1/resources/actor-assets/native-source', '/api/v1/exam/native-source'])
  expect(fetcher.mock.calls.every(call => call[1].method === undefined && call[1].credentials === 'omit' && call[1].mode === 'same-origin' && call[1].redirect === 'error')).toBe(true)
  expect(catalog).toEqual(original)
  expect(catalog.source).not.toHaveProperty('assets')
  expect(catalog.source).not.toHaveProperty('sourceSha256')
})

it('规范目录返回任意自制标签时拒绝，不回退旧source或替换蓝图', async () => {
  const catalog = nativeCatalog(); catalog.assets[0]!.assetId = 'uploaded:similar-model'
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data: catalog }), { status: 200 }))
  vi.stubGlobal('fetch', fetcher)
  await expect(examApi.nativeAssets()).rejects.toThrow('规范资产')
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls[0]![0]).toBe('/api/v1/resources/actor-assets/native-source')
})
