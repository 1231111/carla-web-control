import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { liveRequest } from '../services/liveEngine'
import ManualTrafficReview from './ManualTrafficReview.vue'

vi.mock('../services/liveEngine', () => ({ liveRequest: vi.fn() }))

const original = { worldId: '9007199254740993', egoId: 27, sessionId: 'takeover-1', active: true }
const example = { id: 'evt-51', kind: 'red-stop-line', status: 'review-required',
  worldId: original.worldId, egoId: original.egoId, frame: 51, simulationTime: 5.1 }
const report = () => ({ ...original, scope: 'manual-driving', coverage: 'observing', coveredTransitions: 8,
  turnRuleJunctionId: 23, counts: { confirmed: 0, reviewRequired: 1 }, events: [example] })
const request = vi.mocked(liveRequest)

afterEach(() => { vi.useRealTimers(); vi.resetAllMocks() })

describe('人工接管交通规则评估', () => {
  it('区分红灯越线待核对和确认违规，并在释放后显示最后的评估', async () => {
    const final = { ...report(), active: false, coverage: 'inactive', counts: { confirmed: 1, reviewRequired: 1 },
      events: [example, { ...example, id: 'evt-55', kind: 'wrong-turn', status: 'confirmed', frame: 55 }] }
    request.mockResolvedValueOnce(report()).mockResolvedValueOnce(final)
    const wrapper = mount(ManualTrafficReview, { props: original })
    try {
      await flushPromises()
      expect(request).toHaveBeenCalledWith('/manual-driving/traffic-review',
        { signal: expect.any(AbortSignal), cache: 'no-store' }, 2500)
      expect(wrapper.get('[role="alert"]').text()).toContain('红灯时越过停止线 · 待核对')
      expect(wrapper.get('[role="status"]').text()).toContain('确认 0 · 待核对 1')
      expect(wrapper.get('[role="status"]').text()).toContain('已核对转向 8 次')
      expect(wrapper.get('[role="status"]').text()).toContain('转向规则 · 路口 #23')
      await wrapper.setProps({ active: false })
      await flushPromises()
      expect(wrapper.findAll('[role="alert"]').map(alert => alert.text())).toEqual([
        '未按车道规定转向帧 55', '红灯时越过停止线 · 待核对帧 51',
      ])
      expect(wrapper.get('[role="status"]').text()).toContain('确认 1 · 待核对 1')
    } finally { wrapper.unmount() }
  })

  it('换世界时中断旧请求并拒绝晚到结果，即使自车编号未变', async () => {
    let finish!: (value: ReturnType<typeof report>) => void
    request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    request.mockResolvedValueOnce({ ...report(), worldId: '9007199254740994', sessionId: 'takeover-2',
      turnRuleJunctionId: null, counts: { confirmed: 0, reviewRequired: 0 }, events: [] })
    const wrapper = mount(ManualTrafficReview, { props: original })
    try {
      const previousSignal = request.mock.calls[0]![1]!.signal
      await wrapper.setProps({ worldId: '9007199254740994', sessionId: 'takeover-2' })
      expect(previousSignal?.aborted).toBe(true)
      finish(report())
      await flushPromises()
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.get('[role="status"]').text()).toContain('暂无已记录事件')
      expect(wrapper.get('[role="status"]').text()).toContain('当前地图暂无已核验转向规则')
    } finally { wrapper.unmount() }
  })

  it('只在接管期间串行轮询，错会话结果和通信故障会清除旧告警', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    request.mockResolvedValueOnce(report()).mockResolvedValueOnce({ ...report(), sessionId: 'somebody-else' })
      .mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ ...report(), active: false, coverage: 'inactive' })
    const wrapper = mount(ManualTrafficReview, { props: original })
    try {
      await flushPromises()
      expect(wrapper.find('[role="alert"]').exists()).toBe(true)
      await vi.advanceTimersByTimeAsync(1000)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('交通规则观测暂不可用')
      await vi.advanceTimersByTimeAsync(1000)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      await wrapper.setProps({ active: false })
      await flushPromises()
      await vi.advanceTimersByTimeAsync(5000)
      expect(request).toHaveBeenCalledTimes(4)
    } finally { wrapper.unmount() }
  })
})
