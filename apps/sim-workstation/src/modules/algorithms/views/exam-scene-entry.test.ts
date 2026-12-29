import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ExamCenterView from './ExamCenterView.vue'
import { examApi } from '../api/exam'
vi.mock('../api/exam', () => ({ examApi: Object.fromEntries(['catalog', 'algorithms', 'tasks', 'scenarios', 'metrics', 'officialScenes', 'officialScene', 'versions', 'freeze', 'start', 'scenarioPreflight'].map(key => [key, vi.fn()])) }))
const wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(examApi.catalog).mockResolvedValue({ inputs: [] })
  vi.mocked(examApi.algorithms).mockResolvedValue({ algorithms: [] })
  vi.mocked(examApi.tasks).mockResolvedValue({ tasks: [] })
  vi.mocked(examApi.metrics).mockResolvedValue({ metrics: {} })
  vi.mocked(examApi.scenarios).mockResolvedValue({ scenarios: [{ id: 'authored', name: '软件制作题' }] })
  vi.mocked(examApi.versions).mockResolvedValue({ versions: [{ id: 'old-exact', version: 'v1' }, { id: 'current', version: 'v2' }] })
  vi.mocked(examApi.officialScenes).mockResolvedValue({ scenarios: [{ id: 'official', name: '软件官方题', versionId: 'official-exact' }] })
  vi.mocked(examApi.officialScene).mockImplementation(async (id, version) => ({ id, scenarioId: id, versionId: version, name: '软件题', sourceKind: 'carla-official', sha256: 'a'.repeat(64), plan: {}, productionAccepted: false }))
})
afterEach(() => wrappers.splice(0).forEach(wrapper => wrapper.unmount()))
async function page(query: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/ai-exam', component: ExamCenterView }, { path: '/algorithms', component: { template: '<div />' } }] })
  await router.push('/ai-exam' + query); await router.isReady()
  const wrapper = mount(ExamCenterView, { global: { plugins: [router], stubs: { AdminPageContainer: { template: '<main><slot /></main>' }, ExamArchiveReplay: true } } })
  wrappers.push(wrapper); await flushPromises(); return { wrapper, router }
}
const sceneSelect = (wrapper: ReturnType<typeof mount>) => wrapper.get('[aria-label="考试场景"]')
const versionSelect = (wrapper: ReturnType<typeof mount>) => wrapper.get('[aria-label="考试场景精确版本"]')
it('准备页转入制作场景历史精确版本，仅选择不自动预检、冻结或启动', async () => {
  const { wrapper } = await page('?sceneSource=scenario&scenarioId=authored&versionId=old-exact')
  expect((sceneSelect(wrapper).element as HTMLSelectElement).value).toBe('authored')
  expect((versionSelect(wrapper).element as HTMLSelectElement).value).toBe('old-exact')
  expect(wrapper.text()).toContain('已带入准备页的精确场景版本')
  expect(examApi.scenarioPreflight).not.toHaveBeenCalled(); expect(examApi.freeze).not.toHaveBeenCalled(); expect(examApi.start).not.toHaveBeenCalled()
})
it('官方来源按同一不可变身份读回，普通同名来源不得被自动替代', async () => {
  const { wrapper } = await page('?sceneSource=official-scene&scenarioId=official&versionId=official-exact')
  expect((versionSelect(wrapper).element as HTMLSelectElement).value).toBe('official-exact')
  expect(examApi.officialScene).toHaveBeenCalledWith('official', 'official-exact', expect.any(AbortSignal))
  expect(examApi.freeze).not.toHaveBeenCalled()
})
it('多值、未知来源、缺失ID或缺失版本不回退到当前版本', async () => {
  for (const query of ['sceneSource=unknown&scenarioId=authored&versionId=old-exact', 'sceneSource=scenario&scenarioId=authored',
    'sceneSource=scenario&sceneSource=official-scene&scenarioId=authored&versionId=old-exact',
    'sceneSource=scenario&scenarioId=authored&scenarioId=official&versionId=old-exact',
    'sceneSource=scenario&scenarioId=authored&versionId=old-exact&versionId=current',
    'sceneSource=scenario&scenarioId=missing&versionId=old-exact', 'sceneSource=scenario&scenarioId=authored&versionId=missing']) {
    const { wrapper } = await page('?' + query)
    expect((versionSelect(wrapper).element as HTMLSelectElement).value).toBe('')
    expect(wrapper.get('[data-testid="scene-entry-error"]').text()).toMatch(/未|缺少/)
  }
  expect(examApi.freeze).not.toHaveBeenCalled(); expect(examApi.start).not.toHaveBeenCalled()
})
it('两个来源同编号明确阻断；旧异步版本结果不能覆盖新query引用', async () => {
  vi.mocked(examApi.officialScenes).mockResolvedValueOnce({ scenarios: [{ id: 'authored', name: '同名官方', versionId: 'old-exact' }] })
  const blocked = await page('?sceneSource=scenario&scenarioId=authored&versionId=old-exact')
  expect(blocked.wrapper.get('[data-testid="scene-entry-error"]').text()).toContain('两个来源')
  let finish!: (value: any) => void
  vi.mocked(examApi.versions).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { wrapper, router } = await page('?sceneSource=scenario&scenarioId=authored&versionId=old-exact')
  await router.replace('/ai-exam?sceneSource=official-scene&scenarioId=official&versionId=official-exact'); await flushPromises()
  finish({ versions: [{ id: 'old-exact', version: 'v1' }] }); await flushPromises()
  expect((sceneSelect(wrapper).element as HTMLSelectElement).value).toBe('official')
  expect((versionSelect(wrapper).element as HTMLSelectElement).value).toBe('official-exact')
})
