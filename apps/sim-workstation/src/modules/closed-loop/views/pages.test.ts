import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'
import ClosedLoopView from './ClosedLoopView.vue'
import CloudControlView from '../../cloud-control/views/CloudControlView.vue'
import { getPrecisionReport } from '../services/precision'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: { getEngineStatus: vi.fn(), getRunState: vi.fn(), listScenarios: vi.fn(), getRun: vi.fn(),
    fleetReadiness: vi.fn(), fleetRuns: vi.fn(), fleetAction: vi.fn(),
    createRun: vi.fn(), startRun: vi.fn(), pauseRun: vi.fn(), resumeRun: vi.fn(), stopRun: vi.fn(), retryRun: vi.fn() },
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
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
    expect(page.find('[data-testid="closed-loop-restart"]').exists()).toBe(false)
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
  it('云控标明接入边界，不请求退役 BSM 或启动引擎', async () => {
    vi.mocked(api.fleetReadiness).mockResolvedValue({ ready: false, reason: '未接入隔离云控服务' })
    vi.mocked(api.fleetRuns).mockResolvedValue({ runs: [] })
    vi.useFakeTimers()
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    try {
      const page = mount(CloudControlView, { global: globals })
      wrappers.push(page)
      await vi.advanceTimersByTimeAsync(10_000)
      expect(page.get('[data-testid="cloud-control-view"]').text()).toContain('合成报文服务已停用')
      expect(page.text()).toContain('外部云控BSM注入')
      expect(page.text()).toContain('各VUT协同调度指令捕获')
      expect(page.text()).toContain('未接入')
      expect(page.text()).toContain('注入默认关闭')
      expect(api.fleetReadiness).toHaveBeenCalledOnce()
      expect(api.fleetAction).not.toHaveBeenCalled()
      expect(page.text()).toContain('配置四车任务')
      expect(fetch).not.toHaveBeenCalled()
      expect(api.getEngineStatus).not.toHaveBeenCalled()
      expect(api.startRun).not.toHaveBeenCalled()
    } finally {
      vi.unstubAllGlobals()
      vi.useRealTimers()
    }
  })
})
