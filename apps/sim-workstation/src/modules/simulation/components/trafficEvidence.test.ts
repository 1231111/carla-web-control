import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../api/index'
import { type RunTimelinePage } from '../contracts/index'
import { trafficTemplate, type TrafficCoverage, type TrafficFrame, type TrafficPreparation, type TrafficCleanup } from '../models/trafficPlan'
import TrafficEvidence from './TrafficEvidence.vue'
import RunTimeline from './RunTimeline.vue'

const hash = 'c'.repeat(64)
function evidence() {
  const plan = trafficTemplate('following')
  const { id, blueprint, category, behavior } = plan.actors[0]
  const identity = { id, actorId: 72, blueprint, category, behavior }
  const draw = { draw: 76, selected: true }
  const sample = { ...identity, x: 1, y: 2, z: 0, yawDeg: 25, speedMps: 2, control: { throttle: 0, brake: 1, steer: 0 } }
  const preparation: TrafficPreparation = { frame: 30, preparationTicks: 5, actors: [{ ...sample, ...draw, speedMps: 0 }] }
  const measurement: TrafficFrame = { step: 10, frame: 40, actors: [{ ...sample, active: true }] }
  const coverage: TrafficCoverage = { status: 'verified', plan, planSha256: hash, evidenceSha256: 'a'.repeat(64),
    observedFrames: 17, expectedFrames: 17, activeFrames: 8, actorCount: 1, selectedCount: 1, restored: true, productionAccepted: false,
    actors: [{ ...identity, ...draw, expectedActiveSteps: 8, activeSteps: 8 }] }
  const cleanup: TrafficCleanup = { frame: 50, restored: true, brakeConfirmed: true, brakeTicks: 1, destroyedActorIds: [72],
    cleanupChecks: [{ frame: 49, remaining: [] }, { frame: 50, remaining: [] }], errors: [] }
  return { planHash: hash, preparation, measurement, coverage, cleanup, clockFrame: 40 }
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })
describe('同场交通回读', () => {
  it('保留旧记录，草稿和回读分别展示，待对账时隐藏实测数据', async () => {
    const props = evidence()
    const w = mount(TrafficEvidence, { props: { plan: null as unknown, planHash: hash } })
    expect(w.find('[data-testid=traffic-evidence]').exists()).toBe(false)
    await w.setProps({ plan: [{ id: 'historical-actor' }] })
    expect(w.find('[data-testid=traffic-evidence]').exists()).toBe(false)
    await w.setProps({ plan: props.coverage.plan })
    expect(w.text()).toContain('仅配置计划')
    await w.setProps({ preparation: props.preparation, clockFrame: 40, measurement: props.measurement })
    expect(w.text()).toContain('本步激活 1 个')
    expect(w.text()).toContain('1.00 / 2.00 m')
    expect(w.text()).not.toContain('完整覆盖')
    await w.setProps({ ...props, pending: true })
    expect(w.text()).not.toContain('本步激活')
    await w.setProps({ pending: false, stopped: true })
    expect(w.text()).toContain('完整覆盖')
    expect(w.text()).toContain('连续两帧确认移除')
    expect(w.text()).toContain('不代表生产验收通过')
    w.unmount()
  })
  it('未选中、窗口未执行及不完整归档不会报告完整覆盖', async () => {
    const { coverage } = evidence()
    const w = mount(TrafficEvidence, { props: { coverage, stopped: true } })
    const partial = { ...coverage, status: 'partial' as const, activeFrames: 2, observedFrames: 11, expectedFrames: 11,
      actors: [{ ...coverage.actors[0], activeSteps: 2 }] }
    await w.setProps({ coverage: partial })
    expect(w.text()).toContain('部分覆盖')
    const early = { ...partial, status: 'unverified' as const, activeFrames: 0, observedFrames: 4, expectedFrames: 4,
      actors: [{ ...coverage.actors[0], activeSteps: 0 }] }
    await w.setProps({ coverage: early })
    expect(w.text()).toContain('未到触发步')
    const disabled = structuredClone(early)
    disabled.selectedCount = 0
    disabled.plan.actors[0].probabilityPct = 0
    disabled.actors[0].selected = false
    disabled.actors[0].expectedActiveSteps = 0
    await w.setProps({ coverage: disabled })
    expect(w.text()).toContain('未选中')
    expect(w.text()).toContain('证据不足')
    expect(w.text()).not.toContain('完整覆盖')
    w.unmount()
  })
  it('拒绝帧、原生身份、摘要、激活窗口和回收状态不一致的回执', () => {
    const damage: ((p: ReturnType<typeof evidence>) => void)[] = [
      p => { p.clockFrame++ }, p => { p.measurement.actors[0].actorId++ },
      p => { p.planHash = 'b'.repeat(64) }, p => { p.coverage.actors[0].activeSteps-- },
      p => { p.coverage.restored = false }, p => { p.measurement.actors[0].active = false },
      p => { p.cleanup.cleanupChecks[0].remaining.push(72) }, p => { p.cleanup.destroyedActorIds = [] },
      p => { p.coverage.evidenceSha256 = null },
    ]
    for (const change of damage) {
      const props = evidence()
      change(props)
      const w = mount(TrafficEvidence, { props })
      expect(w.text()).toContain('无法核验')
      expect(w.text()).not.toContain('完整覆盖')
      w.unmount()
    }
  })
})

function timeline(mode: RunTimelinePage['mode'], offset = 0): RunTimelinePage {
  return { runId: 'sample+1', mode, total: 26, offset, frames: Array.from({ length: Math.min(25, 26 - offset) }, (_, i) => ({
    frame: 71 + i + offset, step: 1 + i + offset, simulationTime: 10 + (i + offset) / 20,
    events: ['npc-1.lead-brake'], alerts: [mode === 'multi-vut' ? 'V1.position' : 'sensor.safe-stop'], objectSha256: hash,
  })) }
}
describe('统一逐帧时间线', () => {
  it.each(['single-ai', 'multi-vut'] as const)('通过统一只读接口查询 %s 的真实帧与事件，按需翻页', async mode => {
    const send = vi.fn().mockImplementation(async (url: string) => new Response(JSON.stringify({
      code: 0, data: timeline(mode, url.includes('offset=25') ? 25 : 0),
    })))
    vi.stubGlobal('fetch', send)
    const w = mount(RunTimeline, { props: { runId: 'sample+1', mode } })
    expect(send).not.toHaveBeenCalled()
    await w.get('button').trigger('click')
    await flushPromises()
    expect(send.mock.calls[0][0]).toContain('/api/v1/runs/sample%2B1/timeline?offset=0&limit=25')
    expect(w.findAll('tbody tr')).toHaveLength(25)
    expect(w.text()).toContain(mode === 'multi-vut' ? 'V1.position' : 'sensor.safe-stop')
    expect(w.text()).toContain('npc-1.lead-brake')
    await w.findAll('nav button')[1].trigger('click')
    await flushPromises()
    expect(w.findAll('tbody tr')).toHaveLength(1)
    expect(w.get('tbody tr').text()).toContain('96')
    w.unmount()
  })
  it('切换 Run 取消旧请求，错误模式、旧帧和服务不可用均不冒充有效归档', async () => {
    let release!: (v: RunTimelinePage) => void
    const query = vi.spyOn(api, 'runTimeline').mockReturnValueOnce(new Promise(resolve => { release = resolve }))
      .mockResolvedValueOnce({ ...timeline('multi-vut'), runId: 'new' })
      .mockRejectedValueOnce(new Error('索引不可用'))
    const w = mount(RunTimeline, { props: { runId: 'sample+1', mode: 'single-ai' } })
    await w.get('button').trigger('click')
    await w.setProps({ runId: 'new' })
    release(timeline('single-ai'))
    await flushPromises()
    expect(query.mock.calls[0][3]?.aborted).toBe(true)
    expect(w.text()).toContain('时间线不可用')
    expect(w.find('table').exists()).toBe(false)
    await w.get('[role=alert] button').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('索引不可用')
    expect(w.find('table').exists()).toBe(false)
    w.unmount()
  })
})
