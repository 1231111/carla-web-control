import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import Dashboard from './DashboardView.vue'
import { api } from '../../../api'
import { fakeProject, fakeScenario, fakeAlgorithm, fakeTestTask, fakeEngineStatus } from '../../../test-helpers'
const live = vi.hoisted(() => ({ status: null as any, lastError: '', sensorFeed: null, statusReceivedAtMs: 0, acquire: vi.fn(() => vi.fn()), refresh: vi.fn(async () => {}) }))
vi.mock('../../live-engine/stores/liveEngine', () => ({ useLiveEngineStore: () => live }))
vi.mock('../../../api', () => ({ api: {
  listProjects: vi.fn(), listScenarios: vi.fn(), listAlgorithms: vi.fn(), listTestTasks: vi.fn(), getEngineStatus: vi.fn(),
} }))
async function show() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }] })
  await router.push('/')
  const wrapper = mount(Dashboard, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  return wrapper
}
beforeEach(() => {
  vi.resetAllMocks()
  live.status = { connected: true, current_map: 'Town10HD_Opt', ego: { id: 34 }, autopilot_enabled: false }; live.lastError = ''; live.acquire.mockReturnValue(vi.fn()); live.refresh.mockResolvedValue(undefined)
  vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [fakeScenario(), fakeScenario({ id: 'second' })] })
  vi.mocked(api.listAlgorithms).mockResolvedValue({ algorithms: [] })
  vi.mocked(api.listTestTasks).mockResolvedValue({ testTasks: [fakeTestTask()] })
  vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'demo', connected: true }))
})
describe('真实业务概览', () => {
  it('统计接口返回的记录，真实零值可见；Demo来源明确且没有自动写操作', async () => {
    const wrapper = await show()
    expect(wrapper.find('[data-testid="overview-projects"] strong').text()).toBe('1')
    expect(wrapper.find('[data-testid="overview-scenarios"] strong').text()).toBe('2')
    expect(wrapper.find('[data-testid="overview-algorithms"] strong').text()).toBe('0')
    expect(wrapper.find('[data-testid="overview-tasks"] strong').text()).toBe('1')
    expect(wrapper.text()).toContain('真实引擎会话')
    expect(wrapper.text()).toContain('Town10HD_Opt')
    expect(api.getEngineStatus).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('管理首页占位')
    expect(api.listProjects).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
  it('单项失败不清空其他业务结果，不把失败显示成0', async () => {
    vi.mocked(api.listScenarios).mockRejectedValue(new Error('权限不足'))
    const wrapper = await show()
    expect(wrapper.find('[data-testid="overview-scenarios"] strong').text()).toBe('—')
    expect(wrapper.find('[data-testid="overview-scenarios"]').text()).toContain('权限不足')
    expect(wrapper.find('[data-testid="overview-projects"] strong').text()).toBe('1')
    wrapper.unmount()
  })
  it('畸形响应拒绝计数，引擎离线不伪装已连接', async () => {
    vi.mocked(api.listProjects).mockResolvedValue({} as Awaited<ReturnType<typeof api.listProjects>>)
    live.status = null; live.lastError = '服务不可用'
    const wrapper = await show()
    expect(wrapper.find('[data-testid="overview-projects"] strong').text()).toBe('—')
    expect(wrapper.text()).toContain('业务接口缺少记录列表')
    expect(wrapper.text()).toContain('等待真实会话状态')
    expect(wrapper.text()).toContain('服务不可用')
    wrapper.unmount()
  })
})
