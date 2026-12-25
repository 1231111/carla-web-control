import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { confirmDialog } from '../../../shared/components'
import { fakeScenarioDetail } from '../../../test-helpers'
import { previewSceneFile, NATIVE_SCENE } from '../services/sceneImport'
import { fetchEngineGateway } from '../services/engineGateway'
import CarlaSceneImportPanel from './CarlaSceneImportPanel.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (async original => ({ ...await original<Record<string, unknown>>(),
  api: { importScenario: vi.fn(), importStandardSceneFile: vi.fn(), listStandardSceneFiles: vi.fn(), downloadStandardSceneFile: vi.fn(),
    loadOpenDrive: vi.fn(), getOpenDriveLoad: vi.fn() } }))((async <T = unknown>() => ({ ...transport, api: transport.composeModuleApi() }) as T))
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
vi.mock('../../../shared/components', async original => ({ ...await original<Record<string, unknown>>(), confirmDialog: vi.fn() }))
vi.mock('../services/engineGateway', () => ({ fetchEngineGateway: vi.fn() }))
const panel = (props: { worldId?: string; locked?: boolean } = {}) => mount(CarlaSceneImportPanel, { props, global: { stubs: {
  AwPanel: { template: '<section><slot /></section>' },
  AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
} } })
const json = (value: unknown) => new File([JSON.stringify(value)], 'scene.json')
const native = { schemaVersion: NATIVE_SCENE, metadata: { name: '原生场景' }, mode: 'bind-existing',
  identity: { gatewayId: 'gw', source: { worldId: '13359419336507122940' } },
  map: { nativeName: 'Town10HD_Opt' }, nativeSensors: [] }
const standard = (value: string) => new File([value], 'demo.xodr')
const road = standard('<OpenDRIVE><header revMajor="1" revMinor="04"/><road id="1"/><junction id="2"/></OpenDRIVE>')
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear() })

async function select(w: ReturnType<typeof panel>, file: File) {
  const field = w.get('input')
  Object.defineProperty(field.element, 'files', { configurable: true, value: [file] })
  await field.trigger('change')
  await flushPromises()
}
describe('CARLA 同页文件导入', () => {
  it('支持导出的场景和裸快照，预览不会写入', async () => {
    const scene = fakeScenarioDetail()
    for (const file of [json({ scenario: scene, versions: [] }), json(scene.snapshot)]) {
      const result = await previewSceneFile(file)
      expect(result.kind).toBe('json'); expect(result.map).toBe('Town03')
      expect(api.importScenario).not.toHaveBeenCalled()
    }
  })
  it('原生场景保存确认后提供版本给运行面板，防止双击重复导入', async () => {
    const w = panel()
    const result = { id: 's', name: '原生场景', version: 1, currentVersionId: 'version', snapshot: native }
    vi.mocked(api.importScenario).mockResolvedValue(result as never)
    await select(w, json(native))
    expect(w.get('[data-testid="scene-preview"]').text()).toContain('13359419336507122940')
    expect(w.emitted('imported')).toBeUndefined()
    await w.get('button').trigger('click'); await flushPromises()
    expect(w.emitted('imported')).toEqual([[result]])
    await w.get('button').trigger('click')
    expect(api.importScenario).toHaveBeenCalledTimes(1)
    w.unmount()
  })
  it('XOSC、XODR 解析数量和路网引用；标准文件只上传原文件', async () => {
    const xosc = new File(['<OpenSCENARIO><FileHeader revMajor="1" revMinor="2"/><RoadNetwork><LogicFile filepath="town.xodr"/></RoadNetwork><Entities><ScenarioObject name="p"/></Entities><Storyboard><Story/></Storyboard></OpenSCENARIO>'], 'p.xosc')
    expect(await previewSceneFile(xosc)).toMatchObject({ kind: 'xml', map: 'town.xodr', summary: 'OpenSCENARIO 1.2 · 1 个场景对象 · 1 段剧情' })
    const w = panel()
    await select(w, road)
    expect(w.text()).toContain('1 条道路')
    const result = { id: 'a'.repeat(64), fileName: road.name, format: 'OpenDRIVE', revision: '1.4', bytes: road.size }
    vi.mocked(api.importStandardSceneFile).mockResolvedValue(result as never)
    await w.get('button').trigger('click'); await flushPromises()
    expect(api.importStandardSceneFile).toHaveBeenCalledWith(road, expect.any(AbortSignal))
    // A native download navigation cannot set Authorization. The click must
    // use the HTTP client, which fetches the protected source before saving.
    expect(w.get('a').attributes('href')).toBe('#')
    await w.get('a').trigger('click'); await flushPromises()
    expect(api.downloadStandardSceneFile).toHaveBeenCalledWith(result.id, road.name)
    expect(w.emitted('imported')).toBeUndefined(); expect(api.importScenario).not.toHaveBeenCalled()
    w.unmount()
  })
  it('损坏的文件显示原因，覆盖旧预览；服务不可用时保留可核对的输入', async () => {
    const w = panel()
    await select(w, road)
    vi.mocked(api.importStandardSceneFile).mockRejectedValue(new Error('管理业务服务暂不可用'))
    await w.get('button').trigger('click'); await flushPromises()
    expect(w.get('[role="alert"]').text()).toContain('管理业务服务暂不可用')
    expect(w.get('[data-testid="scene-preview"]').text()).toContain('1 条道路')
    await select(w, standard('<OpenSCENARIO/>'))
    expect(w.get('[role="alert"]').text()).toContain('OpenDRIVE')
    expect(w.find('[data-testid="scene-preview"]').exists()).toBe(false)
    expect(w.get('button').attributes('disabled')).toBeDefined()
    await expect(previewSceneFile(json({ random: 1 }))).rejects.toThrow('snapshot')
    w.unmount()
  })
  it('显式确认后加载原始路网，丢失响应时只用原 ID 核对', async () => {
    const worldId = '13359419336507122940'
    const sha256 = 'a'.repeat(64)
    const file = { id: sha256, fileName: road.name, format: 'OpenDRIVE', revision: '1.4', bytes: road.size }
    vi.mocked(api.importStandardSceneFile).mockResolvedValue(file as never)
    const source = { worldId, egoId: 2, cameraId: 3 }
    vi.mocked(fetchEngineGateway).mockResolvedValue({ session: { gatewayId: 'gateway', source, sensors: [] } } as never)
    vi.mocked(confirmDialog).mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    vi.mocked(api.loadOpenDrive).mockRejectedValue(new Error('connection interrupted'))
    const w = panel({ worldId })
    await select(w, road)
    await w.get('button').trigger('click')
    await flushPromises()
    const load = w.get('[data-testid="load-opendrive"]')
    await load.trigger('click')
    await flushPromises()
    expect(api.loadOpenDrive).not.toHaveBeenCalled()
    await load.trigger('click')
    await flushPromises()
    expect(load.attributes('disabled')).toBeDefined()
    expect(api.loadOpenDrive).toHaveBeenCalledTimes(1)
    const [, { requestId, expectedGateway }] = vi.mocked(api.loadOpenDrive).mock.calls[0]!
    expect(expectedGateway).toEqual({ gatewayId: 'gateway', source, sensors: [] })
    vi.mocked(api.getOpenDriveLoad).mockResolvedValue({ requestId, operationId: 'operation', sha256,
      status: 'succeeded', code: null, world: { worldId: '123', mapName: 'OpenDriveMap', opendriveSha256: sha256 } })
    const reconcile = w.findAll('button').find(button => button.text() === '核对加载状态')!
    await reconcile.trigger('click')
    await flushPromises()
    expect(api.getOpenDriveLoad).toHaveBeenCalledExactlyOnceWith(sha256, requestId, expect.any(AbortSignal))
    expect(w.text()).toContain('OpenDriveMap')
    expect(w.emitted('changed')).toHaveLength(1)
    expect(api.loadOpenDrive).toHaveBeenCalledTimes(1)
    w.unmount()
  })
  it('恢复暂时不可读的已受理请求，自动查询始终沿用同一 ID', async () => {
    vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
    const request = { sha256: 'a'.repeat(64), requestId: crypto.randomUUID() }
    sessionStorage.setItem('aistar.opendrive.pending.v1', JSON.stringify(request))
    const receipt = { ...request, operationId: 'operation', status: 'succeeded' as const, code: null,
      world: { worldId: '123', mapName: 'OpenDriveMap', opendriveSha256: request.sha256 } }
    vi.mocked(api.getOpenDriveLoad)
      .mockRejectedValueOnce(new ApiResponseError('gateway_execution_unreachable', 503))
      .mockResolvedValueOnce({ ...receipt, status: 'unknown', code: 'opendrive_world_unconfirmed', world: null })
      .mockResolvedValueOnce(receipt)
    const w = panel()
    try {
      await flushPromises()
      expect(w.get('[role="alert"]').text()).toContain('gateway_execution_unreachable')
      await vi.advanceTimersByTimeAsync(1500)
      expect(w.get('[role="alert"]').text()).toContain('opendrive_world_unconfirmed')
      await vi.advanceTimersByTimeAsync(1500)
      expect(w.text()).toContain('OpenDriveMap')
      expect(w.emitted('changed')).toHaveLength(1)
      expect(vi.mocked(api.getOpenDriveLoad).mock.calls.map(call => call.slice(0, 2)))
        .toEqual(Array.from({ length: 3 }, () => [request.sha256, request.requestId]))
      expect(api.loadOpenDrive).not.toHaveBeenCalled()
      expect(sessionStorage.getItem('aistar.opendrive.pending.v1')).toBeNull()
    } finally { w.unmount(); vi.useRealTimers() }
  })
  it('状态读持续失败时停止自动查询并保留原请求供人工核对', async () => {
    vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
    const request = { sha256: 'b'.repeat(64), requestId: crypto.randomUUID() }
    sessionStorage.setItem('aistar.opendrive.pending.v1', JSON.stringify(request))
    vi.mocked(api.getOpenDriveLoad).mockRejectedValue(new ApiResponseError('gateway unavailable', 503))
    const w = panel()
    try {
      await flushPromises()
      await vi.advanceTimersByTimeAsync(60000)
      expect(api.getOpenDriveLoad).toHaveBeenCalledTimes(40)
      await vi.advanceTimersByTimeAsync(60000)
      expect(api.getOpenDriveLoad).toHaveBeenCalledTimes(40)
      expect(w.get('[role="alert"]').text()).toContain('按原请求继续只读核对')
      expect(sessionStorage.getItem('aistar.opendrive.pending.v1')).toBe(JSON.stringify(request))
      expect(api.loadOpenDrive).not.toHaveBeenCalled()
    } finally { w.unmount(); vi.useRealTimers() }
  })
})
