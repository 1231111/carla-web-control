import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import Dashboard from './DashboardView.vue'
vi.mock('./BenchViewport.vue', () => ({ default: { props: ['sensors'], template: '<div><slot name="hud" /><slot /><div v-if="sensors" data-testid="bench-sensors" /></div>' } }))
import { useAppStore } from '../../../app/stores/app'
import { api } from '../api/index'
import { fakeProject, fakeScenario, fakeAlgorithm, fakeTestTask, fakeEngineStatus } from '../../../test-helpers'
const live = vi.hoisted(() => ({ status: null as any, lastError: '', sensorFeed: null, statusReceivedAtMs: 0, acquire: vi.fn(() => vi.fn()), refresh: vi.fn(async () => {}) }))
vi.mock('../../live-engine/stores/liveEngine', () => ({ useLiveEngineStore: () => live }))
vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: {
  listProjects: vi.fn(), listScenarios: vi.fn(), listAlgorithms: vi.fn(), listTestTasks: vi.fn(), getEngineStatus: vi.fn(),
} }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
async function show() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }] })
  await router.push('/')
  const wrapper = mount(Dashboard, { global: { plugins: [createPinia(), router, ElementPlus], stubs: { Teleport: true } } })
  await flushPromises()
  await wrapper.get('[data-testid=open-overview]').trigger('click')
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
  it('统计接口返回的记录，真实零值可见；真实会话与管理状态分开且没有自动写操作', async () => {
    const wrapper = await show()
    expect(wrapper.find('[data-testid="overview-projects"] strong').text()).toBe('1')
    expect(wrapper.find('[data-testid="overview-scenarios"] strong').text()).toBe('2')
    expect(wrapper.find('[data-testid="overview-algorithms"] strong').text()).toBe('0')
    expect(wrapper.find('[data-testid="overview-tasks"] strong').text()).toBe('1')
    expect(wrapper.text()).toContain('已连接')
    expect(wrapper.text()).toContain('城镇道路场景')
    expect(wrapper.text()).not.toContain('Town10HD_Opt')
    expect(api.getEngineStatus).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('管理首页占位')
    expect(api.listProjects).toHaveBeenCalled()
    wrapper.unmount()
  })
  it('传感器小窗和检查器默认隐藏，可按需打开和关闭', async () => {
    const wrapper = await show()
    expect(wrapper.find('[data-testid=bench-sensors]').exists()).toBe(false)
    expect(wrapper.find('[data-testid=bench-inspector]').exists()).toBe(false)
    await wrapper.get('[data-testid=toggle-sensors]').trigger('click')
    expect(wrapper.find('[data-testid=bench-sensors]').exists()).toBe(true)
    await wrapper.get('.hud-actions button').trigger('click')
    expect(wrapper.find('[data-testid=bench-inspector]').exists()).toBe(true)
    await wrapper.get('[data-testid=bench-inspector-collapse]').trigger('click')
    expect(wrapper.find('[data-testid=bench-inspector]').exists()).toBe(false)
    await wrapper.get('[data-testid=toggle-sensors]').trigger('click')
    expect(wrapper.find('[data-testid=bench-sensors]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('只在运行标识匹配时显示绑定任务', async () => {
    vi.mocked(api.listTestTasks).mockResolvedValue({ testTasks: [fakeTestTask({ name: '绑定测试', runIds: ['run-A'] })] })
    const wrapper = await show()
    const app = useAppStore()
    app.run = { id: 'r1', runId: 'run-B', engine: 'carla', dynamicsModel: 'native' }
    await flushPromises()
    expect(wrapper.find('.session').exists()).toBe(false)
    app.run.runId = 'run-A'
    await flushPromises()
    expect(wrapper.get('.session').text()).toContain('绑定测试')
    expect(wrapper.get('.session').attributes('href')).toContain('/tasks?select=')
    wrapper.unmount()
  })
  it('运行绑定只使用与档案版本匹配的模型名称', async () => {
    vi.mocked(api.listAlgorithms).mockResolvedValue({ algorithms: [fakeAlgorithm({ id: 'a1', name: '当前模型', version: 2 })] })
    const wrapper = await show()
    const app = useAppStore()
    app.run = { id: 'r1', runId: null, engine: 'carla-gateway', dynamicsModel: 'carla', algorithmVersionId: 'a1', algorithmVersion: 1 }
    await flushPromises()
    expect(wrapper.get('[aria-label="配置算法模型"]').text()).not.toContain('当前模型')
    app.run.algorithmVersion = 2
    await flushPromises()
    expect(wrapper.get('[aria-label="配置算法模型"]').text()).toContain('当前模型 · 第 2 版')
    wrapper.unmount()
  })
  it('离开页面时取消未完成的请求', async () => {
    vi.mocked(api.listAlgorithms).mockReturnValue(new Promise(() => {}))
    const wrapper = await show()
    const signal = vi.mocked(api.listAlgorithms).mock.calls[0][0]
    expect(signal?.aborted).toBe(false)
    wrapper.unmount()
    expect(signal?.aborted).toBe(true)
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
    expect(wrapper.text()).toContain('连接中')
    expect(wrapper.find('[data-testid=hud-reconnect]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('当前仿真会话')
    expect(wrapper.text()).not.toContain('帧 #')
    expect(wrapper.text()).toContain('服务不可用')
    wrapper.unmount()
  })
})
