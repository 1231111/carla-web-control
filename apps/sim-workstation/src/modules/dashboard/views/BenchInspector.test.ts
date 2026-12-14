import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { AwSelect } from '../../../shared/components'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import BenchInspector from './BenchInspector.vue'

function status() {
  return {
    connected: true, world_id: '18446744073709551612', status_freshness: { state: 'live', age_ms: 20 },
    ego: {
      id: 34, type: 'vehicle.tesla.model3', speed_kmh: 0, location: { x: -15.4, y: 0, z: 0.5 }, rotation: { yaw: 90 },
      control_source: 'carla_vehicle_control', control: { throttle: 0, brake: 1, steer: -0.3 },
    },
    actors: [{ id: 62, type: 'walker.pedestrian.0001', speed_kmh: 3.2 }],
    safety: { emergency_stop: true, reason: '碰撞停车' }, autopilot_enabled: false,
  }
}
function show() {
  const pinia = createPinia()
  const live = useLiveEngineStore(pinia)
  const acquire = vi.spyOn(live, 'acquire'), refresh = vi.spyOn(live, 'refresh')
  live.status = status()
  live.statusReceivedAtMs = live.telemetryReceivedAtMs = performance.now()
  const wrapper = mount(BenchInspector, {
    global: { plugins: [pinia], stubs: { RouterLink: RouterLinkStub } },
  })
  return { wrapper, live, acquire, refresh }
}

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

describe('工作台检查器', () => {
  it('从现有会话读取自车控制与安全状态，零值保留，不发起订阅或请求', async () => {
    const { wrapper, live, acquire, refresh } = show()
    expect(wrapper.getComponent(AwSelect).props('modelValue')).toBe(34)
    expect(wrapper.text()).toContain('vehicle.tesla.model3')
    expect(wrapper.text()).toContain('-15.40 / 0.00 / 0.50')
    expect(wrapper.findAll('.control b').map(row => row.text())).toEqual(['0%', '100%', '-30%'])
    expect(wrapper.text()).toContain('碰撞停车')
    expect(wrapper.findAllComponents(RouterLinkStub).map(link => link.props('to'))).toEqual(['/vehicles', '/sensors', '/sim-workstation'])
    await wrapper.get('[data-testid="bench-inspector-collapse"]').trigger('click')
    expect(wrapper.emitted('collapse')).toHaveLength(1)
    wrapper.unmount()
    expect(acquire).not.toHaveBeenCalled()
    expect(refresh).not.toHaveBeenCalled()
    expect(live.subscriberCount).toBe(0)
  })

  it('周围对象不显示自车踏板，换世界或移除对象时恢复自车选择', async () => {
    const { wrapper, live } = show()
    const select = wrapper.getComponent(AwSelect)
    select.vm.$emit('update:modelValue', 62)
    await nextTick()
    expect(wrapper.text()).toContain('walker.pedestrian.0001')
    expect(wrapper.text()).toContain('3.2')
    expect(wrapper.find('.control').exists()).toBe(false)
    live.status = { ...status(), world_id: '18446744073709551613' }
    await nextTick()
    expect(select.props('modelValue')).toBe(34)
    select.vm.$emit('update:modelValue', 62)
    await nextTick()
    live.status = { ...live.status, actors: [] }
    await nextTick()
    expect(select.props('modelValue')).toBe(34)
    wrapper.unmount()
  })

  it('优先展示同源快速通道的对象，切换世界后拒绝旧帧', async () => {
    const { wrapper, live } = show()
    live.actorsFeed = { world_id: live.status?.world_id, ego_id: '34', actors: [{ id: 70, type: 'vehicle.audi.tt' }] }
    live.actorsReceivedAtMs = performance.now()
    await nextTick()
    const select = wrapper.getComponent(AwSelect)
    select.vm.$emit('update:modelValue', 70)
    await nextTick()
    expect(wrapper.text()).toContain('vehicle.audi.tt')
    live.status = { ...status(), world_id: '18446744073709551613' }
    await nextTick()
    expect(select.props('modelValue')).toBe(34)
    expect(select.props('options')?.map(option => option.value)).toEqual([34, 62])
    wrapper.unmount()
  })

  it('快速读数与传感器区分来源，测量过期后撤销实时和安全确认', async () => {
    vi.useFakeTimers()
    const { wrapper, live } = show()
    const snapshot = status()
    live.sensorFeed = { vehicle: { ...snapshot, ego: { ...snapshot.ego, speed_kmh: 22.4, control_source: null } },
      vehicleReceivedAtMs: performance.now() }
    const camera = { source: 'carla', parent_id: 34, sensor_id: 46, status: 'live', age_ms: 0, received_at: 101 }
    live.telemetry = { sensors: { camera, radar: { ...camera, parent_id: 100, sensor_id: 88 } } }
    await nextTick()
    expect(wrapper.text()).toContain('22.4')
    expect(wrapper.findAll('.control b').map(row => row.text())).toEqual(['—', '—', '—'])
    expect(wrapper.text()).toContain('#46')
    expect(wrapper.text()).not.toContain('#88')
    expect(wrapper.text()).toContain('来源待核验')
    expect(wrapper.text()).toContain('更新中')
    await vi.advanceTimersByTimeAsync(3500)
    expect(wrapper.text()).toContain('已停止更新')
    expect(wrapper.text()).not.toContain('22.4')
    expect(wrapper.text()).toContain('数据延迟')
    expect(wrapper.text()).toContain('待核验')
    expect(wrapper.text()).not.toContain('碰撞停车')
    wrapper.unmount()
  })

  it('无车、引擎断开和初始等待均不保留前次自车信息', async () => {
    const { wrapper, live } = show()
    live.sensorFeed = { session: { ego_id: null } }
    live.status = { ...status(), actors: [] }
    await nextTick()
    expect(wrapper.text()).toContain('暂无可观察对象')
    live.status = { ...status(), connected: false }
    await nextTick()
    expect(wrapper.text()).toContain('引擎未连接')
    expect(wrapper.findComponent(AwSelect).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('model3')
    live.status = null
    await nextTick()
    expect(wrapper.text()).toContain('等待引擎状态')
    wrapper.unmount()
  })
})
