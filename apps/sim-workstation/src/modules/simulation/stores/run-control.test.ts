import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import type { RunRecord } from '../contracts/index'
import { useSimulationStore } from './simulation'
import { fakeRunRecord, fakeRunState } from '../../../test-helpers'

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    getEngineStatus: vi.fn(),
    startRun: vi.fn(),
    createRun: vi.fn(),
    getRun: vi.fn(),
    retryRun: vi.fn(),
    getRunState: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    listScenarios: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
  },
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('P13 Run 控制（simulation store）', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
  })

  function setRecord(state: RunRecord['state'], overrides: Partial<RunRecord> = {}) {
    const sim = useSimulationStore()
    sim.runRecord = fakeRunRecord({ state, ...overrides })
    return sim
  }

  it('无记录时：runStateText 为“未创建 Run”，全部动作门禁关闭（除创建）', () => {
    const sim = useSimulationStore()
    expect(sim.runRecord).toBeNull()
    expect(sim.runStateText).toBe('未创建 Run')
    expect(sim.runBindingLabel).toBe('')
    expect(sim.canStart).toBe(false)
    expect(sim.canPause).toBe(false)
    expect(sim.canResume).toBe(false)
    expect(sim.canStep).toBe(false)
    expect(sim.canStop).toBe(false)
    expect(sim.canRetry).toBe(false)
    expect(sim.canCreateRun).toBe(true)
    expect(sim.runDisabledReason('start')).toContain('未创建 Run')
  })

  it('READY：仅开始/停止可用；RUNNING：仅暂停/停止可用；PAUSED：恢复/单步/停止可用', () => {
    const ready = setRecord('READY')
    expect(ready.canStart).toBe(true)
    expect(ready.canStop).toBe(true)
    expect(ready.canPause).toBe(false)
    expect(ready.canStep).toBe(false)
    expect(ready.runDisabledReason('pause')).toContain('RUNNING')
    expect(ready.runDisabledReason('pause')).toContain('READY')

    const running = setRecord('RUNNING')
    expect(running.canPause).toBe(true)
    expect(running.canStop).toBe(true)
    expect(running.canStart).toBe(false)
    expect(running.canStep).toBe(false)
    expect(running.runDisabledReason('step')).toContain('PAUSED')

    const paused = setRecord('PAUSED')
    expect(paused.canResume).toBe(true)
    expect(paused.canStep).toBe(true)
    expect(paused.canStop).toBe(true)
    expect(paused.canPause).toBe(false)
    expect(paused.runDisabledReason('start')).toContain('READY')
  })

  it('FAILED 可重试，STOPPED 和 CREATED 可显式创建', () => {
    const failed = setRecord('FAILED', { stateReason: 'engine disconnected' })
    expect(failed.canRetry).toBe(true)
    expect(failed.canStart).toBe(false)
    expect(failed.runStateText).toBe('失败')

    const stopped = setRecord('STOPPED')
    expect(stopped.canCreateRun).toBe(true)
    expect(stopped.canRetry).toBe(false)
    expect(stopped.canStop).toBe(false)

    const created = setRecord('CREATED')
    expect(created.canCreateRun).toBe(true)
    expect(created.canStart).toBe(false)
    expect(created.canRetry).toBe(false)
  })

  it('已结束 Run 不暴露重启入口，点击运行不会隐式新建或启动 Run', async () => {
    const sim = setRecord('STOPPED')
    expect(sim).not.toHaveProperty('onRestart')
    expect(sim).not.toHaveProperty('restartRunRecord')
    await sim.onRun()
    expect(sim.runState).toBe('STOPPED')
    expect(sim.lastError).toContain('READY')
    expect(api.createRun).not.toHaveBeenCalled()
    expect(api.startRun).not.toHaveBeenCalled()
    expect(api.retryRun).not.toHaveBeenCalled()
  })

  it('绑定显示：场景名 + 版本；未绑定显示“未绑定场景”', () => {
    const sim = setRecord('RUNNING')
    expect(sim.runBindingLabel).toBe('Urban Intersection v2')
    const unbound = setRecord('READY', { scenarioId: null, scenarioName: null, version: null })
    expect(unbound.runBindingLabel).toBe('未绑定场景')
  })

  it('createRunRecord：带场景绑定创建，READY 落盘；precheck 失败停在 CREATED 并写 lastError', async () => {
    const sim = useSimulationStore()
    sim.setRunScenarioProvider(() => ({ scenarioId: 'sc-1' }))
    vi.mocked(api.createRun).mockResolvedValue(fakeRunRecord({ state: 'READY' }))
    const rec = await sim.createRunRecord()
    expect(rec?.state).toBe('READY')
    expect(api.createRun).toHaveBeenCalledWith(
      expect.objectContaining({ scenarioId: 'sc-1', npcCount: 14, seed: 42 }),
    )
    expect(sim.runRecord?.state).toBe('READY')

    vi.mocked(api.createRun).mockResolvedValue(
      fakeRunRecord({
        state: 'CREATED',
        stateReason: 'precheck failed: engine_connected',
        precheck: { passed: false, checks: [{ name: 'engine_connected', passed: false, detail: 'x' }] },
      }),
    )
    const rec2 = await sim.createRunRecord()
    expect(rec2?.state).toBe('CREATED')
    expect(sim.lastError).toContain('engine_connected')
  })

  it('startRunRecord：无记录时 legacy 一键启动（带场景绑定）；READY 时直接启动', async () => {
    const sim = useSimulationStore()
    sim.setRunScenarioProvider(() => ({ scenarioId: 'sc-1' }))
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ state: 'RUNNING' }))
    const rec = await sim.startRunRecord()
    expect(rec?.state).toBe('RUNNING')
    expect(api.startRun).toHaveBeenCalledWith(
      expect.objectContaining({ scenarioId: 'sc-1' }),
    )
    expect(sim.runId).toBe('run-test')

    // READY 记录：startRun 不带创建参数。
    sim.runRecord = fakeRunRecord({ state: 'READY' })
    vi.mocked(api.startRun).mockClear()
    await sim.startRunRecord()
    expect(api.startRun).toHaveBeenCalledWith({})
  })

  it('pause/resume/step/stop/retry：成功更新记录，失败写 lastError 并返回 null', async () => {
    const sim = setRecord('RUNNING')
    vi.mocked(api.pauseRun).mockResolvedValue({
      runId: 'run-test', status: 'paused', frameId: 101, simulationTime: 5.05,
      run: fakeRunRecord({ state: 'PAUSED' }),
    })
    expect((await sim.pauseRun())?.state).toBe('PAUSED')
    expect(sim.runRecord?.state).toBe('PAUSED')

    vi.mocked(api.resumeRun).mockResolvedValue({
      runId: 'run-test', status: 'running', frameId: 102, simulationTime: 5.1,
      run: fakeRunRecord({ state: 'RUNNING' }),
    })
    expect((await sim.resumeRun())?.state).toBe('RUNNING')

    vi.mocked(api.stepRun).mockResolvedValue({
      runId: 'run-test', status: 'paused', frameId: 103, simulationTime: 5.15,
      state: fakeRunState({ frameId: 103 }), run: fakeRunRecord({ state: 'PAUSED' }),
    })
    sim.runRecord = fakeRunRecord({ state: 'PAUSED' })
    expect((await sim.stepRun())?.state).toBe('PAUSED')

    vi.mocked(api.stopRun).mockResolvedValue(fakeRunRecord({ state: 'STOPPED' }))
    expect((await sim.stopRun())?.state).toBe('STOPPED')

    expect(api.createRun).not.toHaveBeenCalled()
    expect(api.startRun).not.toHaveBeenCalled()

    sim.runRecord = fakeRunRecord({ state: 'FAILED' })
    vi.mocked(api.retryRun).mockResolvedValue(fakeRunRecord({ state: 'READY' }))
    const retried = await sim.retryRunRecord()
    expect(retried?.state).toBe('READY')
    expect(api.retryRun).toHaveBeenCalledWith('run-rec-1')

    vi.mocked(api.pauseRun).mockRejectedValue(new Error('state: cannot pause a run in state PAUSED (expected RUNNING)'))
    sim.runRecord = fakeRunRecord({ state: 'PAUSED' })
    expect(await sim.pauseRun()).toBeNull()
    expect(sim.lastError).toContain('cannot pause')
  })
})
