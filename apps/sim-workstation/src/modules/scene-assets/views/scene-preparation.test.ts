import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import ScenePreparation from './ScenePreparation.vue'
import { examApi } from '../../algorithms/api/index'
vi.mock('../../algorithms/api/index', () => ({ examApi: { scenarioPreflight: vi.fn() } }))
const detail = { contractVersion: 'aw-hil.scene-assets-reference/1', source: 'official-scene', id: 'official', version: 'exact',
  record: { scenarioId: 'official', versionId: 'exact', sourceKind: 'carla-official', plan: { document: {
    schemaVersion: 'aw-hil.scene-document/1', road: { source: 'carla-map', mapName: 'SoftwareTown' }, actors: [], environment: { weather: 'clear' } } } },
  engineVerified: false, productionAccepted: false, readiness: { ready: false, reason: 'catalog-only-not-execution-preflight' } }
afterEach(() => vi.clearAllMocks())
const mountPreparation = () => mount(ScenePreparation, { props: { detail: detail as any }, global: { stubs: { RouterLink: RouterLinkStub } } })
it('检查只调用既有只读精确预检，逐项显示阻断和下一步，不写任务/Run', async () => {
  vi.mocked(examApi.scenarioPreflight).mockResolvedValue({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: 'official', scenarioVersionId: 'exact',
    sourceKind: 'carla-official', readyToFreeze: false, checks: [{ code: 'asset_missing', field: 'assets', message: '缺少精确资产审核', nextStep: '完成审核后重新检查', blocking: true }], productionAccepted: false })
  const wrapper = mountPreparation()
  expect(examApi.scenarioPreflight).not.toHaveBeenCalled()
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  expect(examApi.scenarioPreflight).toHaveBeenCalledWith('official', 'exact', expect.any(AbortSignal))
  expect(wrapper.text()).toContain('缺少精确资产审核')
  expect(wrapper.text()).toContain('完成审核后重新检查')
  expect(wrapper.get('[data-testid="prepare-blocker"]').text().match(/下一步/g)).toHaveLength(1)
  expect(wrapper.text()).toContain('尚未完成算法、资源与运行预检')
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  wrapper.unmount()
})
it('真实阻断消息隐藏技术码并去掉已内嵌的下一步，只展示一次独立处理建议', async () => {
  const nextStep = '先完成该精确资产版本的来源、坐标和质量审核；质量审核不代替 CARLA 原生资格。'
  vi.mocked(examApi.scenarioPreflight).mockResolvedValueOnce({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: 'official', scenarioVersionId: 'exact',
    sourceKind: 'carla-official', readyToFreeze: false, checks: [{ code: 'quality_review_missing', field: 'assets.qualityReview',
      message: 'quality_review_missing：资产精确版本尚未通过人工质量审核；下一步：' + nextStep, nextStep, blocking: true }], productionAccepted: false })
  const wrapper = mountPreparation()
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  const blocker = wrapper.get('[data-testid="prepare-blocker"]')
  expect(blocker.text()).toContain('资产精确版本尚未通过人工质量审核')
  expect(blocker.text().match(/下一步/g)).toHaveLength(1)
  expect(blocker.text().split(nextStep)).toHaveLength(2)
  expect(wrapper.text()).not.toContain('quality_review_missing')
  expect(blocker.attributes('title')).toBe('quality_review_missing · assets.qualityReview')
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  wrapper.unmount()
})
it('切换版本后过期预检不能恢复上个版本的绿色状态', async () => {
  let finish!: (value: any) => void
  vi.mocked(examApi.scenarioPreflight).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const wrapper = mountPreparation()
  await wrapper.get('[data-testid="prepare-check"]').trigger('click')
  await wrapper.setProps({ detail: { ...detail, version: 'new', record: { ...detail.record, versionId: 'new' } } as any })
  finish({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: 'official', scenarioVersionId: 'exact', readyToFreeze: true, checks: [], productionAccepted: false })
  await flushPromises()
  expect(wrapper.text()).not.toContain('场景前置检查通过')
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  wrapper.unmount()
})
it('成功回执仅展示场景前置检查通过，HTTP失败或来源不符不产生绿色状态', async () => {
  const wrapper = mountPreparation()
  vi.mocked(examApi.scenarioPreflight).mockResolvedValueOnce({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: 'official', scenarioVersionId: 'exact',
    sourceKind: 'carla-official', readyToFreeze: true, checks: [], productionAccepted: false })
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  expect(wrapper.text()).toContain('场景前置检查通过')
  expect(wrapper.text()).toContain('不会冻结任务、启动 Run')
  expect(wrapper.getComponent(RouterLinkStub).props('to')).toEqual({ path: '/ai-exam', query: {
    sceneSource: 'official-scene', scenarioId: 'official', versionId: 'exact' } })
  vi.mocked(examApi.scenarioPreflight).mockRejectedValueOnce(new Error('服务不可达'))
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('服务不可达')
  expect(wrapper.text()).not.toContain('场景前置检查通过')
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  wrapper.unmount()
})
it('成功资格回执不沿用到新版本，归档时不提供考试下一步', async () => {
  vi.mocked(examApi.scenarioPreflight).mockResolvedValue({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: 'official', scenarioVersionId: 'exact',
    sourceKind: 'carla-official', readyToFreeze: true, checks: [], productionAccepted: false })
  const wrapper = mountPreparation()
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(true)
  await wrapper.setProps({ archived: true })
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  await wrapper.setProps({ archived: false, detail: { ...detail, version: 'new', record: { ...detail.record, versionId: 'new' } } as any })
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('请先检查这个精确版本')
  wrapper.unmount()
})
