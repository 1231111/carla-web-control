import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../../../api'
import { useWorkstationStore } from '../stores/workstation'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'
import Workstation from './Workstation.vue'

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(),
    connect: vi.fn(),
    startRun: vi.fn(),
    createRun: vi.fn(),
    getRun: vi.fn(),
    retryRun: vi.fn(),
    triggerParticipant: vi.fn(),
    getRunState: vi.fn(),
    disconnect: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    restartRun: vi.fn(),
    setEnvironment: vi.fn(),
    setVehicleControl: vi.fn(),
    listScenarios: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

/** 只排空微任务（不依赖 setImmediate/setTimeout，与假时钟共存）。
 * 路由导航 + 对话框关闭的 promise 链需要几十跳，20 轮不够，取 100 轮。 */
async function flushMicrotasks() {
  for (let i = 0; i < 100; i++) await Promise.resolve()
}

function mockDemoBoot() {
  vi.mocked(api.getEngineStatus).mockResolvedValue(
    fakeEngineStatus({ connected: true, adapter: 'demo', status: 'running',
      runRecord: fakeRunRecord({ runId: 'run-test', state: 'RUNNING' }) }),
  )
  vi.mocked(api.connect).mockResolvedValue(
    fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
  )
  vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-test', state: 'RUNNING' }))
  vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
}

let pinia: ReturnType<typeof createPinia>
let router: ReturnType<typeof createRouter>

beforeEach(async () => {
  vi.useFakeTimers()
  pinia = createPinia()
  setActivePinia(pinia)
  router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div>home</div>' } },
      { path: '/sim-workstation', component: Workstation },
    ],
  })
  await router.push('/sim-workstation')
  await router.isReady()
  vi.resetAllMocks()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('Workstation shell', () => {
  it('挂载不崩；顶栏/工具栏/对象树/属性/底部/状态栏齐全；Demo 运行后树里出现真实 NPC', async () => {
    mockDemoBoot()
    const wrapper = mount(Workstation, { global: { plugins: [pinia, router] } })
    await flushMicrotasks()
    // 对象树每 1 s 重建一次；推进时钟让它取到 boot 后的状态。
    vi.advanceTimersByTime(1100)
    await wrapper.vm.$nextTick()

    const sim = useSimulationStore()
    expect(sim.connected).toBe(true)
    expect(api.connect).not.toHaveBeenCalled()
    expect(api.startRun).not.toHaveBeenCalled()
    expect(sim.state?.frameId).toBe(100)
    expect(wrapper.find('[data-testid="ws-tree-pane"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="ws-props-pane"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="bottom-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="workstation-statusbar"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('npc-1')
    expect(wrapper.text()).toContain('自车')
    // 无管理侧栏：AdminLayout 的侧栏 testid 不应出现。
    expect(wrapper.html()).not.toContain('admin-layout')
    wrapper.unmount()
  })

  it('jsdom 无 WebGL：显示 3D 渲染不可用横幅，不误报后端断开', async () => {
    mockDemoBoot()
    const wrapper = mount(Workstation, { global: { plugins: [pinia, router] } })
    await flushMicrotasks()
    await wrapper.vm.$nextTick()

    const sim = useSimulationStore()
    expect(sim.webglError).not.toBeNull()
    expect(wrapper.find('[data-testid="webgl-banner"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('3D rendering unavailable')
    // 后端已连接：不显示断开横幅。
    expect(wrapper.find('[data-testid="disconnected-banner"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('后端连不上：显示断开横幅，带 Retry', async () => {
    vi.mocked(api.getEngineStatus).mockRejectedValue(new Error('ECONNREFUSED'))
    const wrapper = mount(Workstation, { global: { plugins: [pinia, router] } })
    await flushMicrotasks()
    await wrapper.vm.$nextTick()

    const sim = useSimulationStore()
    expect(sim.connected).toBe(false)
    expect(wrapper.find('[data-testid="disconnected-banner"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Retry')
    wrapper.unmount()
  })

  it('打开未连接引擎的工作站只观察，不隐式切Demo或开始新Run', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ connected: false, adapter: 'carla', runRecord: null }))
    const wrapper = mount(Workstation, { global: { plugins: [pinia, router] } })
    await flushMicrotasks()
    expect(useSimulationStore().connected).toBe(false)
    expect(api.connect).not.toHaveBeenCalled()
    expect(api.startRun).not.toHaveBeenCalled()
    expect(api.getRunState).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('未保存退出：点退出弹三选；点“放弃更改，直接退出”回管理首页', async () => {
    mockDemoBoot()
    const ws = useWorkstationStore()
    const wrapper = mount(Workstation, {
      global: { plugins: [pinia, router] },
      attachTo: document.body,
    })
    await flushMicrotasks()
    await wrapper.vm.$nextTick()

    ws.markDirty()
    await wrapper.find('[aria-label="退出工作站"]').trigger('click')
    expect(ws.showExitDialog).toBe(true)
    // el-dialog 透传到 document.body，且打开路径内部用了定时器（假时钟下须推进）；
    // 轮询等它出现。
    let discard: HTMLButtonElement | undefined
    for (let i = 0; i < 10 && !discard; i++) {
      vi.advanceTimersByTime(50)
      await wrapper.vm.$nextTick()
      await flushMicrotasks()
      discard = [...document.body.querySelectorAll('button')].find((b) =>
        b.textContent?.includes('放弃更改，直接退出'),
      ) as HTMLButtonElement | undefined
    }
    expect(discard).toBeDefined()
    discard?.click()
    await wrapper.vm.$nextTick()
    await flushMicrotasks()
    expect(router.currentRoute.value.path).toBe('/')
    wrapper.unmount()
  })

  it('对象树折叠后出现展开按钮；LiDAR 折叠后驾驶视口占满', async () => {
    mockDemoBoot()
    const ws = useWorkstationStore()
    const wrapper = mount(Workstation, { global: { plugins: [pinia, router] } })
    await flushMicrotasks()
    await wrapper.vm.$nextTick()

    ws.treeCollapsed = true
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="ws-tree-pane"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="展开对象树"]').exists()).toBe(true)

    ws.lidarCollapsed = true
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="ws-lidar-pane"]').exists()).toBe(false)
    const driver = wrapper.find('[data-testid="ws-driver-pane"]')
    expect(driver.attributes('style')).toContain('100%')
    wrapper.unmount()
  })
})
