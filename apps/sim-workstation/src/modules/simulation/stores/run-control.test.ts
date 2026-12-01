import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../../../api'
import type { RunRecord } from '../../../api'
import { useSimulationStore } from './simulation'
import { fakeRunRecord, fakeRunState } from '../../../test-helpers'

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(),
    connect: vi.fn(),
    startRun: vi.fn(),
    createRun: vi.fn(),
    getRun: vi.fn(),
    retryRun: vi.fn(),
    triggerParticipant: vi.fn(),
    getRunState: vi.fn(),
    disconnect: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    restartRun: vi.fn(),
    setEnvironment: vi.fn(),
    setVehicleControl: vi.fn(),
    listScenarios: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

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
    expect(sim.canRestart).toBe(false)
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
    expect(ready.canRestart).toBe(false)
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
    expect(paused.canRestart).toBe(true)
    expect(paused.canPause).toBe(false)
    expect(paused.runDisabledReason('start')).toContain('READY')
  })

  it('FAILED：仅重试/重启可用；STOPPED：仅重启/创建可用；CREATED：仅创建可用', () => {
    const failed = setRecord('FAILED', { stateReason: 'engine disconnected' })
    expect(failed.canRetry).toBe(true)
    expect(failed.canRestart).toBe(true)
    expect(failed.canStart).toBe(false)
    expect(failed.runStateText).toBe('失败')

    const stopped = setRecord('STOPPED')
    expect(stopped.canRestart).toBe(true)
    expect(stopped.canCreateRun).toBe(true)
    expect(stopped.canRetry).toBe(false)
    expect(stopped.canStop).toBe(false)

    const created = setRecord('CREATED')
    expect(created.canCreateRun).toBe(true)
    expect(created.canStart).toBe(false)
    expect(created.canRetry).toBe(false)
  })

  it('绑定显示：场景名 + 版本；Demo 标演示；未绑定显示“未绑定场景”', () => {
    const sim = setRecord('RUNNING')
    expect(sim.runBindingLabel).toBe('Urban Intersection v2')
    expect(sim.isDemoRun).toBe(true)
    const unbound = setRecord('READY', { scenarioId: null, scenarioName: null, version: null })
    expect(unbound.runBindingLabel).toBe('未绑定场景')
    const carla = setRecord('RUNNING', { engine: 'carla' })
    expect(carla.isDemoRun).toBe(false)
  })

  it('manualWaiting：仅 manual 且未开始、未完成的参与者；门禁随状态变化', () => {
    const sim = useSimulationStore()
    sim.runRecord = fakeRunRecord({ state: 'RUNNING' })
    sim.state = fakeRunState({
      participants: [
        { id: 'ped-1', kind: 'pedestrian', model: 'adult', x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing', active: false, finished: false, waypointIndex: 0, triggerType: 'manual' },
        { id: 'ped-2', kind: 'pedestrian', model: 'adult', x: 0, y: 0, yaw: 0, speed: 1.2, behavior: 'crossing', active: true, finished: false, waypointIndex: 1, triggerType: 'manual' },
        { id: 'ped-3', kind: 'pedestrian', model: 'adult', x: 0, y: 0, yaw: 0, speed: 1.2, behavior: 'crossing', active: false, finished: false, waypointIndex: 0, triggerType: 'none' },
      ],
    })
    expect(sim.manualWaiting.map((p) => p.id)).toEqual(['ped-1'])
    expect(sim.canTriggerManual).toBe(true)
    expect(sim.runDisabledReason('trigger')).toBe('')
    sim.runRecord = fakeRunRecord({ state: 'READY' })
    expect(sim.canTriggerManual).toBe(false)
    expect(sim.runDisabledReason('trigger')).toContain('RUNNING')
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

  it('pause/resume/step/stop/restart/retry/trigger：成功更新记录，失败写 lastError 并返回 null/false', async () => {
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

    sim.runRecord = fakeRunRecord({ state: 'STOPPED' })
    vi.mocked(api.restartRun).mockResolvedValue(fakeRunRecord({ state: 'RUNNING' }))
    const restarted = await sim.restartRunRecord()
    expect(restarted?.state).toBe('RUNNING')
    expect(restarted?.id).toBe('run-rec-1')
    expect(api.restartRun).toHaveBeenCalledWith()

    sim.runRecord = fakeRunRecord({ state: 'FAILED' })
    vi.mocked(api.retryRun).mockResolvedValue(fakeRunRecord({ state: 'READY' }))
    const retried = await sim.retryRunRecord()
    expect(retried?.state).toBe('READY')
    expect(api.retryRun).toHaveBeenCalledWith('run-rec-1')

    sim.runRecord = fakeRunRecord({ state: 'RUNNING' })
    vi.mocked(api.triggerParticipant).mockResolvedValue({
      participant: { id: 'ped-1' } as never,
      run: fakeRunRecord({ state: 'RUNNING' }),
    })
    expect(await sim.triggerParticipant('ped-1')).toBe(true)
    expect(api.triggerParticipant).toHaveBeenCalledWith('ped-1')

    vi.mocked(api.pauseRun).mockRejectedValue(new Error('state: cannot pause a run in state PAUSED (expected RUNNING)'))
    sim.runRecord = fakeRunRecord({ state: 'PAUSED' })
    expect(await sim.pauseRun()).toBeNull()
    expect(sim.lastError).toContain('cannot pause')
  })
})
