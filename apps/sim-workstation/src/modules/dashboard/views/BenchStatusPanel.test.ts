import { describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import BenchStatusPanel from './BenchStatusPanel.vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'

describe('大屏常驻仪表区', () => {
  it('几何/动力/运行状态三区齐全，未接入如实标注', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const live = useLiveEngineStore()
    live.status = { connected: true, frame_id: 42, ego: { id: 7, type: 'vehicle.tesla.model3', speed_kmh: 36 } }
    const wrapper = mount(BenchStatusPanel, {
      props: { mode: 'single-ai', vehicle: 'Tesla Model 3' },
      global: { plugins: [pinia] },
    })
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
  })
})
