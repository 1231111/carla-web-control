import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'
import { readBsm } from '../../cloud-control/services/bsm'
import ClosedLoopView from './ClosedLoopView.vue'
import CloudControlView from '../../cloud-control/views/CloudControlView.vue'
import { getPrecisionReport } from '../services/precision'

vi.mock('../../../api', () => ({
  api: { getEngineStatus: vi.fn(), getRunState: vi.fn(), listScenarios: vi.fn(), getRun: vi.fn(),
    createRun: vi.fn(), startRun: vi.fn(), pauseRun: vi.fn(), resumeRun: vi.fn(), stopRun: vi.fn(), retryRun: vi.fn() },
  getApiActor: vi.fn(() => null),
}))
vi.mock('../../cloud-control/services/bsm', () => ({ readBsm: vi.fn(), readBsmExport: vi.fn() }))
vi.mock('../services/precision', () => ({ getPrecisionReport: vi.fn() }))
const wrappers: VueWrapper[] = []
const globals = { plugins: [ElementPlus], stubs: { RouterLink: { props: ['to'], template: '<a :href="to"><slot /></a>' } } }
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'carla', connected: false }))
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [] })
})
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()) })

describe('多页闭环与云控独立视图', () => {
  it('闭环离线页面加载/空态可读且不自动连接或创建Run', async () => {
    const page = mount(ClosedLoopView, { global: globals }); wrappers.push(page); await flushPromises()
    expect(page.get('[data-testid="closed-loop-view"]').text()).toContain('本页不会自动连接或启动引擎')
    expect(page.text()).toContain('当前没有 Run'); expect(page.text()).toContain('真实引擎数据')
    expect(page.get('[data-testid="closed-loop-create"]').attributes('disabled')).toBeDefined()
    expect(api.startRun).not.toHaveBeenCalled()
  })
  it('暂停调用真实动作但不乐观伪造PAUSED状态', async () => {
    const record = fakeRunRecord({ engine: 'carla', state: 'RUNNING' })
    vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'carla', connected: true, runRecord: record }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ runId: record.runId! }))
    const page = mount(ClosedLoopView, { global: globals }); wrappers.push(page); await flushPromises()
    await page.get('[data-testid="closed-loop-pause"]').trigger('click'); await flushPromises()
    expect(api.pauseRun).toHaveBeenCalledTimes(1)
    expect(page.get('[data-testid="closed-loop-run-state"]').text()).toBe('运行中')
    expect(page.text()).toContain('实际网络传输速率'); expect(page.text()).toContain('未测量')
  })
  it('读取同一 CARLA 网关 Run 时标明传感器精度尚无实测', async () => {
    const record = fakeRunRecord({ state: 'RUNNING', engine: 'carla-gateway' })
    vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'carla-gateway', connected: false, runRecord: record }))
    vi.mocked(getPrecisionReport).mockResolvedValue({ source: 'carla-gateway', runId: record.runId, status: 'incomplete', measurementStatus: 'not_measured', timing: null })
    const page = mount(ClosedLoopView, { global: globals }); wrappers.push(page); await flushPromises()
    const button = page.get('[data-testid="closed-loop-timing"]')
    expect(button.attributes('disabled')).toBeUndefined()
    await button.trigger('click'); await flushPromises()
    expect(page.text()).toContain('当前 CARLA Run 的传感器精度尚无标定实测')
    expect(page.text()).not.toContain('后端步进平均计算耗时')
  })
  it('云控从真实接口显示零值，注入与下行捕获明确未接入', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'carla', connected: true, runRecord: fakeRunRecord() }))
    vi.mocked(readBsm).mockResolvedValue({ vehicleIds: ['ego'], count: 1, records: [{ vehicleId: 'ego', frameId: 1, simTime: 0, x: 0, y: 0, speed: 0, accel: 0, headingDeg: 0 }] })
    const page = mount(CloudControlView, { global: globals }); wrappers.push(page); await flushPromises()
    expect(page.get('[data-testid="cloud-control-view"]').text()).toContain('引擎适配器缓冲报文')
    expect(page.text()).toContain('0.000'); expect(page.text()).toContain('外部云控BSM注入')
    expect(page.text()).toContain('各VUT协同调度指令捕获'); expect(page.text()).toContain('未接入')
    expect(page.get('[data-testid="cloud-control-coverage"]').text()).toContain('Run归属与四车同时运行均未验证')
    expect(page.get('[data-testid="cloud-control-attribution"]').text()).toContain('Run归属未提供，未验证')
    expect(page.text()).toContain('观察上下文 Run（非报文归属）')
    expect(page.text()).not.toContain('可归属于当前会话')
    expect(api.startRun).not.toHaveBeenCalled()
  })
})
