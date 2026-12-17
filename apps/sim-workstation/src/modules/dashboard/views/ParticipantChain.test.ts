import { describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import ParticipantChain from './ParticipantChain.vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'

describe('参与者责任链', () => {
  it('默认折叠汇总一行，展开后中文名主显示、蓝图标识悬停', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const live = useLiveEngineStore()
    live.status = {
      connected: true,
      ego: { id: 26, type: 'vehicle.nissan.patrol' },
      actors: [
        { id: 8, type: 'traffic.unknown' },
        { id: 9, type: 'traffic.traffic_light' },
      ],
    } as never
    const wrapper = mount(ParticipantChain, {
      props: { mode: 'single-ai' },
      global: { plugins: [pinia], stubs: { Teleport: true } },
    })
    expect(wrapper.get('[data-testid=chain-summary]').text()).toContain('3 个参与者')
    expect(wrapper.find('.chains').exists()).toBe(false)
    await wrapper.get('[data-testid=chain-summary]').trigger('click')
    const text = wrapper.text()
    expect(text).toContain('越野型多用途车')
    expect(text).toContain('交通信号灯')
    expect(text).not.toContain('vehicle.nissan.patrol')
    expect(text).not.toContain('TrafficManager')
    expect(wrapper.find('small[title="vehicle.nissan.patrol"]').exists()).toBe(true)
  })
})
