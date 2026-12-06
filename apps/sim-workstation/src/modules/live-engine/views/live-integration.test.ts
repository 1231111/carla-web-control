import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { useLiveEngineStore } from '../stores/liveEngine'
import { liveEngineApi } from '../services/liveEngine'
import LiveControlView from './LiveControlView.vue'
import LiveWorkstationView from './LiveWorkstationView.vue'
vi.mock('../services/liveEngine', async importOriginal => ({ ...await importOriginal<any>(),
  liveEngineApi: { getStatus: vi.fn(), manualControl: vi.fn(), setAutopilot: vi.fn(), resetSafety: vi.fn() },
}))
const session = () => ({ connected: true, connected_at: 100, current_map: 'Town10HD_Opt', ego: { id: 34, speed_mps: 0 }, actors: [],
  camera_geometry: { camera_id: 42 }, autopilot_enabled: false, ai_loop: { enabled: false }, safety: { emergency_stop: false } })
function setup(component: any, realRunPanel = false) {
  const pinia = createPinia(); setActivePinia(pinia)
  const live = useLiveEngineStore(); live.status = session()
  const release = vi.fn(); vi.spyOn(live, 'acquire').mockReturnValue(release)
  vi.spyOn(live, 'release').mockImplementation(release)
  vi.spyOn(live, 'refresh').mockResolvedValue(undefined)
  const wrapper = mount(component, { global: { plugins: [pinia, ElementPlus], stubs: {
    RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
    LiveDrivingViewport: { props: ['status'], template: '<div data-testid="native-driver">{{ status?.ego?.id }}</div>' },
    LiveLidarViewport: { props: ['ego'], template: '<div data-testid="native-lidar">{{ ego?.id }}</div>' },
    LiveSensorPanel: { template: '<div data-testid="native-sensors" />' },
    EngineGatewayPanel: { template: '<div data-testid="gateway-panel" />' },
    CarlaRuntimePanel: { template: '<div data-testid="runtime-panel" />' },
    BrakeAlgorithmPanel: { template: '<aside data-testid="brake-config" />' },
    CarlaTrafficPanel: { props: ['mode', 'locked'], template: '<aside :data-testid="mode" :data-locked="locked" />' },
    CarlaSceneImportPanel: { template: '<aside data-testid="scene-file-input" />' },
    CarlaRunPanel: realRunPanel ? false : { name: 'CarlaRunPanel', emits: ['ownership'], created() { (this as any).$emit('ownership', false) }, template: '<div data-testid="run-panel" />' },
  } } })
  return { wrapper, live, release }
}
beforeEach(() => { vi.resetAllMocks(); vi.mocked(liveEngineApi.manualControl).mockResolvedValue({ ok: true }); vi.mocked(liveEngineApi.setAutopilot).mockResolvedValue({ ok: true }); vi.mocked(liveEngineApi.resetSafety).mockResolvedValue({ ok: true }) })
afterEach(() => vi.unstubAllGlobals())
describe('Vue统一真实工作站与车辆运行', () => {
  it('顶栏四项配置同页可达，切换保留参与者草稿、租约与双视口', async () => {
    const { wrapper, live } = setup(LiveWorkstationView)
    for (const [tab, panel] of [['braking','brake-config'],['traffic','traffic'],['pedestrians','pedestrians'],['import','scene-file-input']]) {
      await wrapper.get(`[data-testid="live-config-${tab}"]`).trigger('click')
      expect(wrapper.get(`[data-testid="${panel}"]`).isVisible()).toBe(true)
      expect(wrapper.get('[data-testid="native-driver"]').isVisible()).toBe(true)
    }
    expect(wrapper.get('[data-section="traffic"]').attributes('style')).toContain('display: none')
    const previous = wrapper.get('[data-testid="traffic"]').element
    wrapper.findComponent({name: 'CarlaRunPanel'}).vm.$emit('ownership', true)
    await wrapper.get('[data-testid="live-config-traffic"]').trigger('click')
    expect(wrapper.get('[data-section="traffic"]').attributes('style') || '').not.toContain('display: none')
    expect(wrapper.get('[data-testid="traffic"]').element).toBe(previous)
    expect(wrapper.get('[data-testid="traffic"]').attributes('data-locked')).toBe('true')
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('native驾驶/点云/六卡共享同一Actor，没有iframe或React子页面；mount不发送控制', () => {
    const { wrapper, live, release } = setup(LiveWorkstationView)
    expect(wrapper.find('[data-testid="native-driver"]').text()).toBe('34')
    expect(wrapper.find('[data-testid="native-lidar"]').text()).toBe('34')
    expect(wrapper.find('[data-testid="native-sensors"]').exists()).toBe(true)
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled(); expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    wrapper.unmount(); expect(release).toHaveBeenCalledTimes(1)
  })
  it('真实控制页显示相同map/actor，只有点击才发送真实接口指令', async () => {
    const { wrapper, live } = setup(LiveControlView)
    expect(wrapper.text()).toContain('Town10HD_Opt'); expect(wrapper.text()).toContain('34')
    expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="live-autopilot-start"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.setAutopilot).toHaveBeenCalledWith(true, live.status, expect.any(AbortSignal))
    expect(live.refresh).toHaveBeenCalledTimes(1)
    await wrapper.get('[data-testid="live-brake"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.manualControl).toHaveBeenCalledWith({ throttle: 0, steer: 0, brake: 1, reverse: false, hand_brake: false }, live.status, expect.any(AbortSignal))
    wrapper.unmount()
  })
  it('工作站本页展开相同控制，无路由跳转/新订阅；收起保留控制组件和运行所有权', async () => {
    const { wrapper, live, release } = setup(LiveWorkstationView)
    expect(wrapper.find('[data-testid="live-controls-drawer"]').exists()).toBe(false)
    expect(wrapper.find('a[href="/closed-loop"]').exists()).toBe(false)
    await wrapper.get('[data-testid="live-controls-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="live-controls-toggle"]').attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('[data-testid="live-carla-controls"]').classes()).toContain('compact')
    expect(wrapper.find('[data-testid="run-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="runtime-panel"]').exists()).toBe(true)
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="live-autopilot-start"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.setAutopilot).toHaveBeenCalledWith(true, live.status, expect.any(AbortSignal))
    wrapper.findComponent({ name: 'CarlaRunPanel' }).vm.$emit('ownership', true); await flushPromises()
    expect(wrapper.get('[data-testid="live-manual-send"]').attributes('disabled')).toBeDefined()
    const controls = wrapper.get('[data-testid="live-carla-controls"]').element
    await wrapper.get('[data-testid="live-controls-close"]').trigger('click')
    expect(wrapper.get('[data-testid="live-controls-drawer"]').attributes('style')).toContain('display: none')
    await wrapper.get('[data-testid="live-controls-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="live-carla-controls"]').element).toBe(controls)
    expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeDefined()
    expect(live.acquire).toHaveBeenCalledTimes(1)
    wrapper.unmount(); expect(release).toHaveBeenCalledTimes(1)
  })
  it('手动控制响应迟到遇换源不宣称新世界已执行', async () => {
    let finish!: (value: any) => void
    vi.mocked(liveEngineApi.manualControl).mockReturnValue(new Promise(yes => { finish = yes }))
    const { wrapper, live } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-manual-send"]').trigger('click')
    live.status = { ...session(), ego: { id: 99, speed_mps: 0 } }; await flushPromises()
    expect(vi.mocked(liveEngineApi.manualControl).mock.calls[0][2]?.aborted).toBe(true)
    finish({ ok: true }); await flushPromises()
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    expect(live.refresh).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it.each([[1920, 1080], [1366, 768]])('%i×%i下默认主区完整，展开仍保留双视口和独立控制侧栏', async (width, height) => {
    vi.stubGlobal('innerWidth', width); vi.stubGlobal('innerHeight', height)
    const { wrapper } = setup(LiveWorkstationView)
    expect(wrapper.get('.live-content').classes()).not.toContain('controls-open')
    expect(wrapper.find('.carla-control-panel').exists()).toBe(false)
    await wrapper.get('[data-testid="live-controls-toggle"]').trigger('click')
    expect(wrapper.get('.live-content').classes()).toContain('controls-open')
    expect(wrapper.get('.live-viewports').findAll('[data-testid^="native-"]')).toHaveLength(2)
    expect(wrapper.get('.live-main').find('.carla-control-panel').exists()).toBe(false)
    expect(wrapper.get('.controls-body').find('[data-testid="live-carla-controls"]').exists()).toBe(true)
    expect(wrapper.find('iframe').exists()).toBe(false)
    wrapper.unmount()
  })
  it('真实引擎未连接/无ego时控制禁用，不替换成演示Run', async () => {
    const { wrapper, live } = setup(LiveControlView)
    live.status = { connected: false, ego: null }; await flushPromises()
    expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid="live-autopilot-start"]').trigger('click')
    expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('8000管理观察失败不冒充持有租约，8001健康时旧车辆控制仍由引擎门禁核验', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ message: '平台业务服务不可用' }), { status: 503 })))
    const { wrapper, live } = setup(LiveControlView, true)
    await flushPromises()
    expect(wrapper.text()).toContain('平台业务服务不可用')
    expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[data-testid="live-manual-send"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-testid="live-autopilot-start"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.setAutopilot).toHaveBeenCalledWith(true, live.status, expect.any(AbortSignal))
    wrapper.unmount()
  })
  it('引擎拒绝控制时保留错误原因，不显示成功', async () => {
    vi.mocked(liveEngineApi.manualControl).mockRejectedValue(new Error('车辆来源已变化'))
    const { wrapper } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-manual-send"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('车辆来源已变化')
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('安全停车锁死时给出解除入口，点击只清锁不销毁车辆', async () => {
    const { wrapper, live } = setup(LiveControlView)
    live.status = { ...session(), safety: { emergency_stop: true, reason: '安全停车：被测车辆发生碰撞，目标=static.car' } }
    await flushPromises()
    expect(wrapper.get('[data-testid="live-manual-send"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeDefined()
    const banner = wrapper.get('[data-testid="live-safety-reset"]')
    expect(banner.text()).toContain('解除安全停车')
    expect(wrapper.text()).toContain('目标=static.car')
    await banner.trigger('click'); await flushPromises()
    expect(liveEngineApi.resetSafety).toHaveBeenCalledWith(live.status, expect.any(AbortSignal))
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled()
    expect(wrapper.get('[role="status"]').text()).toContain('安全停车锁已解除')
    wrapper.unmount()
  })
  it('倒车挡把 reverse=true 交给引擎，制动按钮仍固定为空挡', async () => {
    const { wrapper, live } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-reverse-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="live-reverse-toggle"]').text()).toContain('倒车')
    await wrapper.get('[data-testid="live-manual-send"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.manualControl).toHaveBeenCalledWith({ throttle: 0, steer: 0, brake: 0, reverse: true, hand_brake: false }, live.status, expect.any(AbortSignal))
    expect(wrapper.get('[role="status"]').text()).toContain('倒车')
    wrapper.unmount()
  })
  it('引擎门禁的英文原因翻成中文，不给操作员裸英文', async () => {
    vi.mocked(liveEngineApi.manualControl).mockRejectedValue(new Error('Safety stop requires an explicit reset'))
    const { wrapper } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-manual-send"]').trigger('click'); await flushPromises()
    const alert = wrapper.get('[role="alert"]').text()
    expect(alert).toContain('安全停车锁未解除')
    expect(alert).not.toContain('Safety stop')
    wrapper.unmount()
  })
})
