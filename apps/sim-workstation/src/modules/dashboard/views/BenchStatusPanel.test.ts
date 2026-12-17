import { describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import BenchStatusPanel from './BenchStatusPanel.vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'

describe('大屏常驻仪表区', () => {
  it('几何/动力/运行状态三区齐全，未接入如实标注', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const live = useLiveEngineStore()
    live.status = { connected: true, frame_id: 42, ego: { id: 7, type: 'vehicle.tesla.model3', speed_kmh: 36 } }
    const wrapper = mount(BenchStatusPanel, {
      props: { mode: 'single-ai', vehicle: '纯电轿车' },
      global: { plugins: [pinia], stubs: { Teleport: true } },
    })
    expect(wrapper.get('[data-testid=status-strip]').text()).toContain('动力档案未绑定')
    await wrapper.get('[data-testid=status-strip]').trigger('click')
    const text = wrapper.text()
    expect(text).toContain('车辆几何系数')
    expect(text).toContain('4.69 m × 1.85 m × 1.44 m')
    expect(text).toContain('轴距 / 轮距')
    expect(text).toContain('未接入')
    expect(text).toContain('动力档案')
    expect(text).toContain('运行状态')
    expect(text).toContain('单车 AI 在环')
    expect(text).toContain('#42')
    expect(text).toContain('36.0 km/h')
    // 未接入值弱化（虚线列表中以 dim 区分真实回读）
    const dimmed = wrapper.findAll('dd.dim').map(node => node.text())
    expect(dimmed.length).toBeGreaterThan(0)
    expect(dimmed.every(value => value.includes('未接入') || value.includes('待核验'))).toBe(true)
  })

  it('有引擎回读时三区显示真数并标来源帧号', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const live = useLiveEngineStore()
    live.status = {
      connected: true, frame_id: 100,
      ego: {
        id: 7, type: 'vehicle.tesla.model3', speed_kmh: 0,
        geometry: {
          source: 'carla_physics_control', source_label: '引擎回读', frame_id: 98,
          length_m: 4.69, width_m: 1.85, height_m: 1.44,
          wheelbase_m: 2.87, front_track_m: 1.58, rear_track_m: 1.60,
          cg_height_m: 0.5, tire_radius_m: 0.35, max_steer_angle_deg: 40,
          max_brake_torque_nm: 1500, tire_friction_multiplier: 1.0,
          tire_friction_per_wheel: [1, 1, 1, 1], mass_kg: 1611,
        },
      },
    }
    const wrapper = mount(BenchStatusPanel, {
      props: { mode: 'single-ai', vehicle: '纯电轿车' },
      global: { plugins: [pinia], stubs: { Teleport: true } },
    })
    await wrapper.get('[data-testid=status-strip]').trigger('click')
    const text = wrapper.text()
    expect(text).toContain('2.87 / 前 1.58 · 后 1.60 m')
    expect(text).toContain('0.50 m')
    expect(text).toContain('1611 kg（引擎回读）')
    expect(text).toContain('轮胎因子 1.00')
    expect(text).toContain('制动 1500 N·m')
    expect(text).toContain('几何来源：引擎回读 · 帧 #98')
    expect(text).toContain('路面摩擦 μ')
    expect(text).toContain('逐轮回读未接入')
  })
})
