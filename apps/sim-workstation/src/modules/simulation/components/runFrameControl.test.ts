import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../api/index'
import { type RunTimelinePage } from '../contracts/index'
import { frameControl } from '../models/runFrameControl'
import RunTimeline from './RunTimeline.vue'

const runId = '49ae01ce-a2ea-49ba-a1b3-b1d3fe6e909f'
const commandId = '8492bea9-f296-4273-ae80-b38560ac4df7'
const entry = { frame: 103, step: 1, simulationTime: 2.5, objectSha256: 'c'.repeat(64), events: [], alerts: [] }
function single(frame = entry.frame, source: 'algorithm' | 'external' = 'external') {
  const simulationTime = entry.simulationTime + .05 * (frame - entry.frame)
  return { frame, simulationTime, frameId: frame, simTime: .05, commandId,
    recordedFrame: { schemaVersion: 'aw-hil.carla-run-frame/1', frame, simulationTime, wallStepMs: 10, ego: { actorId: 34 },
      control: { source, throttle: .25, brake: 0, steer: -.45 } } }
}
function fleet() {
  const inputFrame = entry.frame - 1
  return { frame: entry.frame, step: entry.step, simulationTime: entry.simulationTime, inputFrame, alerts: [], status: 'normal',
    vehicles: ['V1', 'V2', 'V3', 'V4'].map((vutId, i) => {
      const id = [runId, inputFrame, vutId].join('.')
      return { vutId, actorId: 37 + i, speedMps: 2, acknowledged: true,
        bsm: { vutId, frame: inputFrame, seq: 1 },
        command: { vutId, commandId: id, id, frame: inputFrame, action: 'follow', targetSpeedMps: 4 },
        ack: { vutId, commandId: id, frame: inputFrame, speedMps: 2, applied: true },
        requestedControl: { throttle: .45, brake: 0, steer: .02 },
        control: { throttle: .44999, brake: 0, steer: .02001 } }
    }) }
}
async function open(mode: RunTimelinePage['mode'] = 'single-ai') {
  vi.spyOn(api, 'runTimeline').mockImplementation(async (id, offset) => ({
    runId: id, mode, total: 26, offset, frames: Array.from({ length: offset ? 1 : 25 }, (_, i) => ({
      ...entry, frame: entry.frame + offset + i, step: offset + i + 1, simulationTime: entry.simulationTime + (offset + i) * .05,
    })),
  }))
  const w = mount(RunTimeline, { props: { runId, mode } })
  await w.get('button').trigger('click')
  await flushPromises()
  const toggle = (frame: number) => w.get('[aria-label$="帧 ' + frame + ' 控制量"]').trigger('click')
  return { w, toggle }
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('归档帧控制量', () => {
  it('仅点击时读取所选原生帧，区分外部与算法来源，缺少下发值时禁止复用先前数据', async () => {
    const last = single(105)
    const samples = [single(), single(104, 'algorithm'), { ...last, recordedFrame: { ...last.recordedFrame, control: null } }]
    const send = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ code: 0, data: samples.shift() })))
    vi.stubGlobal('fetch', send)
    const { w, toggle } = await open()
    expect(send).not.toHaveBeenCalled()
    await toggle(103)
    await flushPromises()
    expect(send.mock.calls[0][0]).toContain('/api/v1/runs/' + runId + '/frames/103')
    expect(send.mock.calls[0][1].method).toBeUndefined()
    expect(w.text()).toContain('外部下发指令')
    expect(w.text()).toContain('0.25000 / 0.00000 / -0.45000')
    expect(w.text()).toContain('缺少原生执行器回读')
    await toggle(104)
    await flushPromises()
    expect(w.text()).toContain('算法下发指令')
    await toggle(105)
    await flushPromises()
    expect(w.text()).toContain('本帧没有归档下发控制量')
    expect(w.text()).not.toContain('0.25000 /')
    await toggle(105)
    expect(w.find('[data-testid=run-frame-control]').exists()).toBe(false)
    expect(send).toHaveBeenCalledTimes(3)
    w.unmount()
  })
  it('四辆车逐一显示目标、实测、下发值和原生回读，失败后仅重读本帧', async () => {
    const read = vi.spyOn(api, 'runFrame').mockRejectedValueOnce(new Error('索引不可读')).mockResolvedValueOnce(fleet())
    const { w, toggle } = await open('multi-vut')
    await toggle(103)
    await flushPromises()
    expect(w.get('[role=alert]').text()).toContain('索引不可读')
    expect(read).toHaveBeenCalledTimes(1)
    await w.get('[role=alert] button').trigger('click')
    await flushPromises()
    const rows = w.findAll('[aria-label="逐车调度指令与原生回读"] tbody tr')
    expect(rows).toHaveLength(4)
    for (const [i, row] of rows.entries()) {
      expect(row.text()).toContain(runId + '.102.V' + (i + 1))
      expect(row.text()).toContain('跟车')
      expect(row.findAll('td')[2].text()).toBe('0.45000 / 0.00000 / 0.02000')
      expect(row.findAll('td')[3].text()).toBe('0.44999 / 0.00000 / 0.02001')
    }
    w.unmount()
  })
  it('拒绝跨模式、时钟、身份、控制值或指令确认漂移', () => {
    const s = single(), f = fleet()
    for (const bad of [f, { ...s, frame: 102 }, { ...s, runId: 'other' }, { ...s, mode: 'multi-vut' },
      { ...s, objectSha256: 'a'.repeat(64) }, { ...s, simulationTime: 2.51 }, { ...s, commandId: '' },
      ...[{ frame: 102 }, { simulationTime: 2.51 }, { control: undefined }, { control: { ...s.recordedFrame.control, source: 'carla' } },
        { control: { ...s.recordedFrame.control, brake: 1.01 } }].map(change => ({ ...s, recordedFrame: { ...s.recordedFrame, ...change } }))]) {
      expect(() => frameControl(bad, runId, 'single-ai', entry)).toThrow()
    }
    const v = f.vehicles[0]
    for (const bad of [s, { ...f, step: 2 }, { ...f, inputFrame: 103 }, { ...f, status: 'degraded' },
      ...[{ actorId: 38 }, { vutId: 'V2' }, { acknowledged: false }, { ack: { ...v.ack, applied: false } },
        { ack: { ...v.ack, speedMps: 4 } }, { bsm: { ...v.bsm, frame: 100 } }, { command: { ...v.command, commandId: 'other' } },
        { control: { ...v.control, steer: .05001 } }, { requestedControl: null }].map(change =>
        ({ ...f, vehicles: [{ ...v, ...change }, ...f.vehicles.slice(1)] }))]) {
      expect(() => frameControl(bad, runId, 'multi-vut', entry)).toThrow()
    }
  })
  it('快速切换时忽略迟到响应，切页、折叠、切换 Run 及离开页面均终止请求', async () => {
    let release!: (value: unknown) => void
    const read = vi.spyOn(api, 'runFrame').mockReturnValueOnce(new Promise(resolve => { release = resolve }))
      .mockResolvedValueOnce(single(104, 'algorithm')).mockImplementation(() => new Promise(() => {}))
    const { w, toggle } = await open()
    await toggle(103)
    await toggle(104)
    release(single())
    await flushPromises()
    expect(read.mock.calls[0][2]?.aborted).toBe(true)
    expect(w.text()).toContain('算法下发指令')
    expect(w.text()).not.toContain('外部下发指令')
    await toggle(105)
    await w.findAll('nav button')[1].trigger('click')
    await flushPromises()
    expect(read.mock.calls[2][2]?.aborted).toBe(true)
    expect(w.find('[data-testid=run-frame-control]').exists()).toBe(false)
    await toggle(128)
    await w.get('button').trigger('click')
    expect(read.mock.calls[3][2]?.aborted).toBe(true)
    await w.get('button').trigger('click')
    await flushPromises()
    await toggle(103)
    await w.setProps({ runId: 'another' })
    await flushPromises()
    expect(read.mock.calls[4][2]?.aborted).toBe(true)
    await toggle(103)
    w.unmount()
    expect(read.mock.calls[5][2]?.aborted).toBe(true)
  })
})
