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
    const strip = wrapper.get('[data-testid=status-strip]').text()
    expect(strip).toContain('动力档案未绑定')
    expect(strip).toContain('轴距 / 前后轮距')
    expect(strip).toContain('动力输出')
    expect(strip).toContain('详细参数')
    await wrapper.get('[data-testid=status-strip]').trigger('click')
    const text = wrapper.text()
    expect(text).toContain('几何与动力学详细参数')
    expect(text).toContain('车辆几何')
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
          dynamics: {
            mass_kg: 1611, center_of_mass_m: { x: 0.1, y: 0, z: -0.2 },
            drag_coefficient: 0.23, max_rpm: 6000, max_torque_nm: 400,
            torque_curve: [[0, 200], [6000, 400]], final_ratio: 9.1,
            forward_gear_ratios: [1], reverse_gear_ratios: [1],
            use_automatic_gears: true, gear_change_time_s: 0.1, rev_up_moi: 1,
            steering_curve: [[0, 1], [120, 0.5]],
            wheels: ['FL', 'FR', 'RL', 'RR'].map(position => ({
              position, friction_multiplier: 1, radius_m: 0.35, wheel_width_m: 0.24,
              max_steer_angle_deg: position.startsWith('F') ? 40 : 0,
              max_brake_torque_nm: 1500, max_handbrake_torque_nm: 3000,
              cornering_stiffness: 50000, spring_rate: 30000, suspension_damping_ratio: 0.5,
              steering_enabled: position.startsWith('F'), brake_enabled: true,
              handbrake_enabled: position.startsWith('R'), engine_enabled: true,
              abs_enabled: true, traction_control_enabled: true,
            })),
          },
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
    expect(text).toContain('等效换算逐轮写入 · 当前会话回读未接入')
    expect(text).toContain('转向开 · 制动开 · 驻车关 · 驱动开 · 防抱死开 · 牵引力开')
    expect(text).toContain('最大扭矩')
    expect(text).toContain('400 N·m')
    expect(text).toContain('逐轮参数')
    expect(text).toContain('左前轮')
    expect(text).toContain('右后轮')
    expect(text).toContain('侧偏刚度')
    expect(wrapper.findAll('.wheel-table tbody tr')).toHaveLength(4)
  })
})
