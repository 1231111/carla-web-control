import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../../api'
import { fakeScenarioDetail } from '../../../test-helpers'
import { previewSceneFile, NATIVE_SCENE } from '../services/sceneImport'
import CarlaSceneImportPanel from './CarlaSceneImportPanel.vue'

vi.mock('../../../api', () => ({ api: { importScenario: vi.fn(), importStandardSceneFile: vi.fn(), listStandardSceneFiles: vi.fn() } }))
const panel = () => mount(CarlaSceneImportPanel, { global: { stubs: {
  AwPanel: { template: '<section><slot /></section>' },
  AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
} } })
const json = (value: unknown) => new File([JSON.stringify(value)], 'scene.json')
const native = { schemaVersion: NATIVE_SCENE, metadata: { name: '原生场景' }, mode: 'bind-existing',
  identity: { gatewayId: 'gw', source: { worldId: '13359419336507122940' } },
  map: { nativeName: 'Town10HD_Opt' }, nativeSensors: [] }
const standard = (value: string) => new File([value], 'demo.xodr')
const road = standard('<OpenDRIVE><header revMajor="1" revMinor="04"/><road id="1"/><junction id="2"/></OpenDRIVE>')
beforeEach(() => vi.resetAllMocks())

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
    expect(w.get('a').attributes('href')).toBe(`/api/v1/scenarios/source-files/${result.id}/original`)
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
})
