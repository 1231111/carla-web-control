import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/index'
import { fakeEngineStatus, fakeRunRecord, fakeRunState, fakeScenario } from '../../../test-helpers'
import { actionBlockedReason, createClosedLoopMonitor, numberText } from './runtime'
import type { PrecisionReport } from '../services/precision'

function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }
function fixture() {
  const record = fakeRunRecord({ state: 'RUNNING' })
  const status = fakeEngineStatus({ connected: true, adapter: 'demo', runRecord: record })
  const methods = {
    getEngineStatus: vi.fn().mockResolvedValue(status), getRunState: vi.fn().mockResolvedValue(fakeRunState({ runId: record.runId! })),
    listScenarios: vi.fn().mockResolvedValue({ scenarios: [fakeScenario()] }), getRun: vi.fn(), connect: vi.fn(),
    createRun: vi.fn(), startRun: vi.fn(), pauseRun: vi.fn(), resumeRun: vi.fn(), stopRun: vi.fn(), retryRun: vi.fn(),
  }
  const getPrecisionReport = vi.fn().mockResolvedValue({ source: 'demo', runId: record.runId } as PrecisionReport)
  const monitor = createClosedLoopMonitor({ api: methods as unknown as typeof api, getPrecisionReport })
  return { monitor, methods, status, record, getPrecisionReport }
}
const monitors: ReturnType<typeof fixture>['monitor'][] = []
function setup() { const f = fixture(); monitors.push(f.monitor); return f }
beforeEach(() => vi.useFakeTimers())
afterEach(() => { monitors.splice(0).forEach(m => m.dispose()); vi.useRealTimers() })

describe('独立闭环页面的控制安全与真实状态', () => {
  it('首次进入只读状态与场景，轮询不自动连接或运行', async () => {
    const { monitor, methods } = setup()
    await monitor.mount(); await vi.advanceTimersByTimeAsync(4100)
    expect(methods.getEngineStatus).toHaveBeenCalledTimes(3)
    expect(methods.connect).not.toHaveBeenCalled(); expect(methods.startRun).not.toHaveBeenCalled(); expect(methods.createRun).not.toHaveBeenCalled()
    expect(monitor.state.value?.runId).toBe('run-test')
  })
  it('断开时不读旧Run快照且不能发送控制', async () => {
    const { monitor, methods, status } = setup(); status.connected = false
    await monitor.mount(); await monitor.perform('pause')
    expect(methods.getRunState).not.toHaveBeenCalled(); expect(methods.pauseRun).not.toHaveBeenCalled()
    expect(monitor.error.value).toContain('显式连接')
  })
  it('历史记录和不合法状态禁用，合法初始化中可停止', () => {
    const { status, record } = setup()
    expect(actionBlockedReason('start', status, record)).toContain('不允许')
    expect(actionBlockedReason('pause', status, fakeRunRecord({ id: 'old' }))).toContain('历史记录只读')
    expect(actionBlockedReason('stop', status, { ...record, state: 'INITIALIZING' })).toBe('')
    expect(actionBlockedReason('pause', { ...status, adapter: 'carla' }, record)).toContain('来源不一致')
  })
  it('点击后再次核活动Run，其他客户端替换后不误控制新Run', async () => {
    const { monitor, methods, status } = setup(); await monitor.refresh()
    methods.getEngineStatus.mockResolvedValue({ ...status, runRecord: fakeRunRecord({ id: 'replacement', runId: 'run-new' }) })
    await monitor.perform('pause')
    expect(methods.pauseRun).not.toHaveBeenCalled(); expect(monitor.error.value).toContain('历史记录只读')
  })
  it('同一操作在途不重复发送，后端拒绝原因可见', async () => {
    const { monitor, methods } = setup(); await monitor.refresh()
    const pending = deferred<unknown>(); methods.pauseRun.mockReturnValue(pending.promise)
    const first = monitor.perform('pause'); await Promise.resolve(); await monitor.perform('pause')
    expect(methods.pauseRun).toHaveBeenCalledTimes(1)
    pending.resolve({}); await first
    methods.pauseRun.mockRejectedValue(new Error('409 engine run changed'))
    await monitor.perform('pause')
    // A successful refresh must not erase an operation failure.
    expect(monitor.error.value).toContain('409')
    await monitor.refresh(); expect(monitor.error.value).toContain('409')
    monitor.dismissError(); expect(monitor.error.value).toBe('')
  })
  it('同一Run状态被他端改变后按最新状态拒绝，而非旧selected状态', async () => {
    const { monitor, methods, status, record } = setup(); await monitor.refresh()
    methods.getEngineStatus.mockResolvedValue({ ...status, runRecord: { ...record, state: 'PAUSED' } })
    await monitor.perform('pause'); expect(methods.pauseRun).not.toHaveBeenCalled()
    expect(monitor.error.value).toContain('已暂停')
  })
  it('遗留重启指令不会被执行或转成重试、创建、启动', async () => {
    const { monitor, methods } = setup()
    await monitor.refresh()
    // @ts-expect-error 模拟旧调用方传入已移除的动作
    await monitor.perform('restart')
    expect(monitor.error.value).toContain('不支持')
    expect(methods.createRun).not.toHaveBeenCalled()
    expect(methods.retryRun).not.toHaveBeenCalled()
    expect(methods.startRun).not.toHaveBeenCalled()
    expect(methods.stopRun).not.toHaveBeenCalled()
  })
  it('创建前验证数值并检查运行占用，不自动开始新Run', async () => {
    const { monitor, methods, status } = setup(); await monitor.mount()
    await monitor.createRun('sc-1', 4.5, 42, { type: 'vehicle', id: 'dyn-1', version: 2 }); expect(methods.createRun).not.toHaveBeenCalled()
    await monitor.createRun('sc-1', 4, 42, null); expect(methods.createRun).not.toHaveBeenCalled()
    expect(monitor.error.value).toContain('未绑定动力学档案')
    await monitor.createRun('sc-1', 4, 42, { type: 'vehicle', id: 'dyn-1', version: 2 }); expect(methods.createRun).not.toHaveBeenCalled()
    methods.getEngineStatus.mockResolvedValue({ ...status, runRecord: null })
    methods.createRun.mockResolvedValue(fakeRunRecord({ state: 'READY' }))
    await monitor.createRun('sc-1', 4, 42, { type: 'vehicle', id: 'dyn-1', version: 2 })
    expect(methods.createRun).toHaveBeenCalledWith({ scenarioId: 'sc-1', npcCount: 4, seed: 42, timeScale: 1,
      mode: 'single-ai',
      resourceVersions: [{ type: 'vehicle', id: 'dyn-1', version: 2 }],
      dynamicsBinding: { schemaVersion: 'aw-hil.dynamics-binding/1', mode: 'single',
        vehicles: [{ vehicleKey: 'ego', resourceId: 'dyn-1', resourceVersion: 2, resourceType: 'vehicle' }] } })
    expect(methods.startRun).not.toHaveBeenCalled()
  })
  it('实时快照Run不匹配就清空，不把新Run数据贴旧记录', async () => {
    const { monitor, methods } = setup(); methods.getRunState.mockResolvedValue(fakeRunState({ runId: 'other' }))
    await monitor.refresh(); expect(monitor.state.value).toBeNull(); expect(monitor.stateError.value).toContain('来源已变化')
  })
  it('已知CARLA下拒绝source=demo统计，不冒充真实闭环延迟', async () => {
    const { monitor, methods, status } = setup()
    methods.getEngineStatus.mockResolvedValue({ ...status, adapter: 'carla', runRecord: { ...status.runRecord, engine: 'carla' } })
    await monitor.refresh(); await monitor.loadReport()
    expect(monitor.report.value).toBeNull(); expect(monitor.reportError.value).toContain('来源')
  })
  it('只接受同一 CARLA Run 的未实测报告', async () => {
    const { monitor, methods, status, getPrecisionReport } = setup()
    methods.getEngineStatus.mockResolvedValue({ ...status, connected: false, adapter: 'carla-gateway', runRecord: { ...status.runRecord, engine: 'carla-gateway' } })
    const nativeReport = { source: 'carla-gateway', runId: status.runRecord?.runId, status: 'incomplete', measurementStatus: 'not_measured', timing: null }
    getPrecisionReport.mockResolvedValue(nativeReport)
    await monitor.refresh(); await monitor.loadReport()
    expect(monitor.report.value).toEqual(nativeReport)
    getPrecisionReport.mockResolvedValue({ ...nativeReport, runId: 'previous-run' })
    await monitor.loadReport()
    expect(monitor.report.value).toBeNull(); expect(monitor.reportError.value).toContain('来源')
  })
  it('卸载期间返回的状态不更新，也不再安排轮询', async () => {
    const { monitor, methods, status } = setup(); const pending = deferred<typeof status>()
    methods.getEngineStatus.mockReturnValue(pending.promise)
    const mount = monitor.mount(); monitor.dispose(); pending.resolve(status); await mount
    expect(monitor.engine.value).toBeNull(); await vi.advanceTimersByTimeAsync(9000)
    expect(methods.getEngineStatus).toHaveBeenCalledTimes(1)
  })
  it('0读数合法，缺失非有限值不变成0', () => {
    expect(numberText(0)).toBe('0.00'); expect(numberText(null)).toBe('—'); expect(numberText(Number.NaN)).toBe('—')
  })
})
