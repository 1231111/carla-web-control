import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { useLiveEngineStore } from '../stores/liveEngine'
import { liveEngineApi } from '../services/liveEngine'
import LiveControlView from './LiveControlView.vue'
import LiveWorkstationView from './LiveWorkstationView.vue'
vi.mock('../services/liveEngine', async importOriginal => ({ ...await importOriginal<any>(),
  liveEngineApi: { getStatus: vi.fn(), createEgoIfEmpty: vi.fn(), manualControl: vi.fn(), keyboardControl: vi.fn(), setAutopilot: vi.fn(), resetSafety: vi.fn() },
}))
const session = () => ({ connected: true, connected_at: 100, world_id: '1001', current_map: 'Town10HD_Opt', ego: { id: 34, speed_mps: 0 }, actors: [],
  camera_geometry: { camera_id: 42 }, autopilot_enabled: false, ai_loop: { enabled: false }, safety: { emergency_stop: false } })
function setup(component: any, realRunPanel = false) {
  const pinia = createPinia(); setActivePinia(pinia)
  const live = useLiveEngineStore(); live.status = session()
  const release = vi.fn(); vi.spyOn(live, 'acquire').mockReturnValue(release)
  vi.spyOn(live, 'release').mockImplementation(release)
  vi.spyOn(live, 'refresh').mockResolvedValue(undefined)
  const wrapper = mount(component, { global: { plugins: [pinia, ElementPlus], stubs: {
    RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
    LiveDrivingViewport: { props: ['status', 'manualSteering'], template: '<div data-testid="native-driver" :data-keyboard-angle="manualSteering?.angle">{{ status?.ego?.id }}<slot name="takeover" /></div>' },
    LiveLidarViewport: { props: ['ego'], template: '<div data-testid="native-lidar">{{ ego?.id }}</div>' },
    LiveSensorPanel: { template: '<div data-testid="native-sensors" />' },
    EngineGatewayPanel: { template: '<div data-testid="gateway-panel" />' },
    CarlaRuntimePanel: { template: '<div data-testid="runtime-panel" />' },
    CarlaVersionPanel: { props: ['active', 'runLocked'], template: '<div data-testid="version-panel" :data-run-locked="runLocked" />' },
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
  it('旧控制链接打开现有抽屉且不自动创建或控制车辆', async () => {
    const { wrapper, live, release } = setup(LiveWorkstationView)
    await wrapper.setProps({ showControls: true })
    expect(wrapper.get('[data-testid="live-controls-toggle"]').attributes('aria-expanded')).toBe('true')
    expect(wrapper.find('[data-testid="live-controls-drawer"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="native-driver"]').exists()).toBe(true)
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled()
    expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    wrapper.unmount()
    expect(release).toHaveBeenCalledTimes(1)
  })
  it('顶栏引擎版本与各项配置同页可达，切换保留参与者草稿、租约与双视口', async () => {
    const { wrapper, live } = setup(LiveWorkstationView)
    for (const [tab, panel] of [['version','version-panel'],['braking','brake-config'],['traffic','traffic'],['pedestrians','pedestrians'],['import','scene-file-input']]) {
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
    expect(wrapper.get('[data-testid="version-panel"]').attributes('data-run-locked')).toBe('true')
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('native驾驶/点云/六卡共享同一Actor，没有iframe或React子页面；mount不发送控制', () => {
    const { wrapper, live, release } = setup(LiveWorkstationView)
    expect(wrapper.find('[data-testid="native-driver"]').text()).toContain('34')
    expect(wrapper.find('[data-testid="native-lidar"]').text()).toBe('34')
    expect(wrapper.find('[data-testid="native-sensors"]').exists()).toBe(true)
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(live.acquire).toHaveBeenCalledTimes(1)
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled(); expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
    wrapper.unmount(); expect(release).toHaveBeenCalledTimes(1)
  })
  it('空地图显示创建入口，只有明确点击才向当前世界创建自车', async () => {
    const { wrapper, live } = setup(LiveControlView)
    expect(wrapper.find('[data-testid="live-create-ego"]').exists()).toBe(false)
    live.status = { ...session(), world_id: '123', ego: null, camera_geometry: { camera_id: 42, world_id: '123' } }
    await flushPromises()
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
    const empty = live.status
    let finish!: (id: number) => void
    vi.mocked(liveEngineApi.createEgoIfEmpty).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await wrapper.get('[data-testid="live-create-ego"]').trigger('click')
    live.status = { ...live.status, ego: { id: 67 }, camera_geometry: { camera_id: 68, world_id: '123' } }
    await flushPromises()
    const signal = vi.mocked(liveEngineApi.createEgoIfEmpty).mock.lastCall?.[2]
    expect(signal?.aborted).toBe(false)
    finish(67)
    await flushPromises()
    expect(liveEngineApi.createEgoIfEmpty).toHaveBeenCalledWith(empty, '123', expect.any(AbortSignal), 'vehicle.tesla.model3')
    expect(wrapper.text()).toContain('已创建自车 #67')
    wrapper.unmount()
  })
  it('独立工作站显式选择 Patrol，不以选择值替代原生蓝图回读', async () => {
    const { wrapper, live } = setup(LiveWorkstationView)
    live.status = { ...session(), world_id: '123', ego: null }
    await wrapper.get('[data-testid="live-controls-toggle"]').trigger('click')
    await wrapper.get('[data-testid="live-ego-blueprint"]').setValue('vehicle.nissan.patrol')
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="live-ego-readback"]').exists()).toBe(false)
    vi.mocked(liveEngineApi.createEgoIfEmpty).mockResolvedValueOnce(67)
    await wrapper.get('[data-testid="live-create-ego"]').trigger('click')
    expect(liveEngineApi.createEgoIfEmpty).toHaveBeenCalledWith(live.status, '123', expect.any(AbortSignal), 'vehicle.nissan.patrol')
    live.status = { ...live.status, ego: { id: 67, type: 'vehicle.nissan.patrol' } }
    await flushPromises()
    expect(wrapper.get('[data-testid="live-ego-readback"]').text()).toContain('vehicle.nissan.patrol')
    wrapper.unmount()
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
  it('创建记录待核实且已观察到车辆时只开放对账和制动', async () => {
    sessionStorage.setItem('aw-hil:ego-spawn:1001', '{}')
    const { wrapper } = setup(LiveControlView)
    try {
      expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeDefined()
      expect(wrapper.get('[data-testid="run-panel"]').attributes('inert')).toBeDefined()
      await wrapper.get('[data-testid="live-reconcile-ego"]').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('缺少原始操作号')
      await wrapper.get('[data-testid="live-brake"]').trigger('click')
      await flushPromises()
      expect(liveEngineApi.manualControl).toHaveBeenCalledExactlyOnceWith(
        { throttle: 0, steer: 0, brake: 1, reverse: false, hand_brake: false }, expect.anything(), expect.any(AbortSignal))
      expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); sessionStorage.removeItem('aw-hil:ego-spawn:1001') }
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
    expect(wrapper.get('[data-testid="manual-takeover-toggle"]').attributes('disabled')).toBeDefined()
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
    await wrapper.get('[data-testid="live-brake"]').trigger('click')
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
    expect(wrapper.find('[data-testid="manual-takeover-toggle"]').exists()).toBe(false)
    await wrapper.get('[data-testid="live-autopilot-start"]').trigger('click'); await flushPromises()
    expect(liveEngineApi.setAutopilot).toHaveBeenCalledWith(true, live.status, expect.any(AbortSignal))
    wrapper.unmount()
  })
  it('引擎拒绝控制时保留错误原因，不显示成功', async () => {
    vi.mocked(liveEngineApi.manualControl).mockRejectedValue(new Error('车辆来源已变化'))
    const { wrapper } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-brake"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('车辆来源已变化')
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('安全停车锁死时给出解除入口，点击只清锁不销毁车辆', async () => {
    const { wrapper, live } = setup(LiveControlView)
    live.status = { ...session(), safety: { emergency_stop: true, reason: '安全停车：被测车辆发生碰撞，目标=static.car' } }
    await flushPromises()
    expect(wrapper.find('[data-testid="manual-takeover-toggle"]').exists()).toBe(false)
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
  it('引擎确认可人工接管的碰撞锁只开放驾驶视口，自动行驶仍禁用', async () => {
    const { wrapper, live } = setup(LiveWorkstationView)
    const toggle = wrapper.get('[data-testid="manual-takeover-toggle"]')
    const stopped = { ...session(), safety: { emergency_stop: true } }
    live.status = stopped
    await flushPromises()
    expect(toggle.attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('安全停车锁已触发')
    live.status = { ...stopped, safety: { emergency_stop: true, manual_takeover_allowed: true } }
    await flushPromises()
    expect(toggle.attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('碰撞后可人工接管，自动运行仍锁定')
    await wrapper.get('[data-testid="live-controls-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="live-autopilot-start"]').attributes('disabled')).toBeDefined()
    expect(liveEngineApi.keyboardControl).not.toHaveBeenCalled()
    expect(liveEngineApi.resetSafety).not.toHaveBeenCalled()

    await toggle.trigger('click')
    await flushPromises()
    expect(toggle.attributes('aria-checked')).toBe('true')
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ ego_id: 34, seq: 1, release: false }))
    live.status = { ...stopped, safety: { emergency_stop: true, manual_takeover_allowed: false } }
    await flushPromises()
    expect(toggle.attributes('aria-checked')).toBe('false')
    expect(toggle.attributes('disabled')).toBeDefined()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ ego_id: 34, release: true, brake: 1 }))
    wrapper.unmount()
  })
  it('键盘驾驶默认关闭，松开油门同挡滑行，空格制动，失焦释放', async () => {
    const { wrapper } = setup(LiveWorkstationView)
    const toggle = wrapper.get('[data-testid="manual-takeover-toggle"]')
    const driver = wrapper.get('[data-testid="native-driver"]')
    expect(driver.find('[data-testid="manual-takeover-toggle"]').exists()).toBe(true)
    const key = (type: string, code: string) => window.dispatchEvent(new KeyboardEvent(type, { code, cancelable: true }))
    key('keydown', 'KeyS')
    expect(liveEngineApi.keyboardControl).not.toHaveBeenCalled()
    await toggle.trigger('click')
    await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({
      seq: 1, world_id: '1001', ego_id: 34, connected_at: 100, throttle: 0, brake: 1, release: false,
    }))
    key('keydown', 'KeyA'); await flushPromises()
    expect(driver.attributes('data-keyboard-angle')).toBe('-180')
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ steer: -.45, throttle: 0, brake: 0 }))
    key('keyup', 'KeyA'); await flushPromises()
    expect(driver.attributes('data-keyboard-angle')).toBe('0')
    key('keydown', 'KeyD'); await flushPromises()
    expect(driver.attributes('data-keyboard-angle')).toBe('180')
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ steer: .45, throttle: 0, brake: 0, reverse: false }))
    key('keyup', 'KeyD'); await flushPromises()
    key('keydown', 'KeyW'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ reverse: false, throttle: .25, brake: 0 }))
    key('keyup', 'KeyW'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ reverse: false, throttle: 0, brake: 0, release: false }))
    key('keydown', 'KeyS'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ reverse: true, steer: 0, throttle: .25, brake: 0 }))
    key('keydown', 'KeyA'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ reverse: true, steer: -.45, throttle: .25 }))
    key('keyup', 'KeyS'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ throttle: 0, brake: 0, steer: -.45, reverse: true, release: false }))
    key('keydown', 'Space'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ throttle: 0, brake: 1, reverse: true, release: false }))
    key('keyup', 'Space'); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ throttle: 0, brake: 0, reverse: true, release: false }))
    window.dispatchEvent(new Event('blur')); await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ throttle: 0, brake: 1, release: true }))
    expect(toggle.attributes('aria-checked')).toBe('false')
    expect(driver.attributes('data-keyboard-angle')).toBeUndefined()
    wrapper.unmount()
  })
  it('接管首帧等待回执时本地按键独立高亮，兼容方向键和同时按键，失焦后清空', async () => {
    let confirm!: () => void
    vi.mocked(liveEngineApi.keyboardControl).mockImplementationOnce(() => new Promise<void>(resolve => { confirm = resolve }))
    const { wrapper } = setup(LiveWorkstationView)
    const toggle = wrapper.get('[data-testid="manual-takeover-toggle"]')
    const key = (type: string, code: string) => window.dispatchEvent(new KeyboardEvent(type, { code, cancelable: true }))
    const highlighted = () => wrapper.findAll('.local-keys kbd.pressed').map(item => item.text())
    try {
      expect(wrapper.find('.local-keys').exists()).toBe(false)
      await toggle.trigger('click')
      expect(wrapper.get('.local-keys').text()).toContain('本地按键')
      expect(highlighted()).toEqual([])
      key('keydown', 'KeyW'); key('keydown', 'ArrowUp'); key('keydown', 'ArrowLeft'); key('keydown', 'Space')
      await flushPromises()
      expect(highlighted()).toEqual(['W↑', 'A←', '空格'])
      key('keyup', 'KeyW'); key('keyup', 'Space'); await flushPromises()
      expect(highlighted()).toEqual(['W↑', 'A←'])
      key('keyup', 'ArrowUp'); key('keyup', 'ArrowLeft'); key('keydown', 'ArrowDown'); key('keydown', 'ArrowRight')
      await flushPromises()
      expect(highlighted()).toEqual(['S↓', 'D→'])
      expect(liveEngineApi.keyboardControl).toHaveBeenCalledTimes(1)
      window.dispatchEvent(new Event('blur')); confirm(); await flushPromises()
      expect(wrapper.find('.local-keys').exists()).toBe(false)
      expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ release: true, throttle: 0, brake: 1 }))
      await toggle.trigger('click')
      expect(highlighted()).toEqual([])
    } finally { wrapper.unmount() }
  })
  it('前进指令未返回时松键并更换车辆，只向原来源发终止制动', async () => {
    const { wrapper, live } = setup(LiveWorkstationView)
    await wrapper.get('[data-testid="manual-takeover-toggle"]').trigger('click'); await flushPromises()
    let finish!: () => void
    vi.mocked(liveEngineApi.keyboardControl).mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
    window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyW' }))
    window.dispatchEvent(new KeyboardEvent('keyup', { code: 'KeyW' }))
    live.status = { ...session(), ego: { id: 91, speed_mps: 0 } }
    finish()
    await flushPromises()
    expect(liveEngineApi.keyboardControl).toHaveBeenCalledTimes(3)
    expect(liveEngineApi.keyboardControl).toHaveBeenLastCalledWith(expect.objectContaining({ ego_id: 34, release: true, throttle: 0, brake: 1 }))
    wrapper.unmount()
  })
  it('人工驾驶评估等待接管回执，释放后保留报告并在换源时清空', async () => {
    let confirm!: () => void
    vi.mocked(liveEngineApi.keyboardControl).mockImplementationOnce(() => new Promise<void>(resolve => { confirm = resolve }))
    const fetchReview = vi.fn(async () => {
      const command = vi.mocked(liveEngineApi.keyboardControl).mock.lastCall![0]
      return new Response(JSON.stringify({ scope: 'manual-driving', worldId: command.world_id, egoId: command.ego_id,
        sessionId: command.session_id, active: !command.release, coverage: command.release ? 'inactive' : 'observing',
        counts: { confirmed: 1, reviewRequired: 0 }, coveredTransitions: 1,
        events: [{ id: 'evt-51', kind: 'red-stop-line', status: 'confirmed', worldId: command.world_id,
          egoId: command.ego_id, frame: 51, simulationTime: 5.1 }] }))
    })
    vi.stubGlobal('fetch', fetchReview)
    const { wrapper, live } = setup(LiveWorkstationView)
    try {
      const toggle = wrapper.get('[data-testid="manual-takeover-toggle"]')
      const review = '[data-testid="manual-traffic-review"]'
      await toggle.trigger('click'); await flushPromises()
      expect(wrapper.find(review).exists()).toBe(false)
      expect(fetchReview).not.toHaveBeenCalled()
      confirm(); await flushPromises()
      expect(wrapper.get('[data-testid="native-driver"]').get(review).text()).toContain('闯红灯')
      expect(fetchReview).toHaveBeenLastCalledWith('/engine-api/manual-driving/traffic-review', expect.any(Object))
      await toggle.trigger('click'); await flushPromises()
      expect(wrapper.get(review).text()).toContain('确认 1')
      expect(fetchReview).toHaveBeenCalledTimes(2)
      live.status = { ...session(), world_id: '1002' }; await flushPromises()
      expect(wrapper.find(review).exists()).toBe(false)
    } finally { wrapper.unmount() }
  })
  it('引擎门禁的英文原因翻成中文，不给操作员裸英文', async () => {
    vi.mocked(liveEngineApi.manualControl).mockRejectedValue(new Error('Safety stop requires an explicit reset'))
    const { wrapper } = setup(LiveControlView)
    await wrapper.get('[data-testid="live-brake"]').trigger('click'); await flushPromises()
    const alert = wrapper.get('[role="alert"]').text()
    expect(alert).toContain('安全停车锁未解除')
    expect(alert).not.toContain('Safety stop')
    wrapper.unmount()
  })
})
