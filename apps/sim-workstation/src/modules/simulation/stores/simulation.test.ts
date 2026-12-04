import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../../../api'
import { useSimulationStore } from './simulation'
import { ENVIRONMENT_DRAFT_DEFAULTS } from '../models/scene'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'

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
    scanSensors: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    onEvent: unknown = null
    onGap: unknown = null
    onResync: unknown = null
    onConnectionState: unknown = null
    connect = vi.fn()
    close = vi.fn()
    reconnectNow = vi.fn()
    constructor() {
      // P14：测试用例通过这里取到 store 内部创建的 WS 实例并驱动回调。
      const g = globalThis as Record<string, unknown>
      const arr = (g.__mockWsInstances ??= []) as unknown[]
      arr.push(this)
    }
  },
}))

describe('useSimulationStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('boot：引擎未连接时走 connect(demo) → startRun → getRunState，状态落盘', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(
      fakeEngineStatus({ connected: false, adapter: 'DemoAdapter', status: 'idle' }),
    )
    vi.mocked(api.connect).mockResolvedValue(
      fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
    )
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-test', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())

    const sim = useSimulationStore()
    await sim.boot()

    expect(sim.connected).toBe(true)
    expect(api.connect).toHaveBeenCalledWith('demo')
    // P09：boot 透传参与者配置（无草稿时为空数组）。
    expect(api.startRun).toHaveBeenCalledWith({ npcCount: 14, seed: 42, timeScale: 1, participants: [] })
    expect(sim.runId).toBe('run-test')
    expect(sim.state?.frameId).toBe(100)
    expect(sim.state?.ego.speed).toBe(6.5)
    expect(sim.env.friction).toBe(0.8)
  })

  it('boot：引擎已连接时跳过 connect，但仍 startRun 取状态', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(
      fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
    )
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-live', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ runId: 'run-live' }))

    const sim = useSimulationStore()
    await sim.boot()

    expect(sim.connected).toBe(true)
    expect(api.connect).not.toHaveBeenCalled()
    expect(api.startRun).toHaveBeenCalledTimes(1)
    expect(sim.state?.runId).toBe('run-live')
  })

  it('boot 失败时 connected 为 false，lastError 记录原因', async () => {
    vi.mocked(api.getEngineStatus).mockRejectedValue(new Error('ECONNREFUSED'))
    const sim = useSimulationStore()
    await sim.boot()
    expect(sim.connected).toBe(false)
    expect(sim.lastError).toContain('ECONNREFUSED')
  })

  it('retryConnect 失败时 connected 仍为 false 并记录错误', async () => {
    vi.mocked(api.getEngineStatus).mockRejectedValue(new Error('ECONNREFUSED'))
    const sim = useSimulationStore()
    await sim.retryConnect()
    expect(sim.connected).toBe(false)
    expect(sim.lastError).toContain('ECONNREFUSED')
  })

  it('setEnv：下发失败时抛错；本地环境已乐观更新', async () => {
    vi.mocked(api.setEnvironment).mockRejectedValue(new Error('bad friction'))
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    await expect(sim.setEnv({ friction: 0.5 })).rejects.toThrow('bad friction')
    expect(sim.env.friction).toBe(0.5)
    expect(sim.lastError).toContain('bad friction')
  })

  it('setEnv：成功时把完整环境原样下发到引擎（P10：不再由天气派生雨/雾）', async () => {
    vi.mocked(api.setEnvironment).mockResolvedValue(undefined)
    const sim = useSimulationStore()
    await sim.setEnv({ weather: 'rain' })
    expect(sim.env.weather).toBe('rain')
    expect(api.setEnvironment).toHaveBeenCalledWith(
      expect.objectContaining({ weather: 'rain', rain: 0, fog: 0 }),
    )
  })

  it('env 初始值：完整草稿默认值（P10）', () => {
    const sim = useSimulationStore()
    expect(sim.env).toEqual(ENVIRONMENT_DRAFT_DEFAULTS)
  })

  it('applyState：映射新环境字段（雪/道路状态/时刻/光照）', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(
      fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
    )
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-env', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({
      runId: 'run-env',
      environment: {
        weather: 'rain', friction: 0.6, timeOfDay: 'night',
        rain: 0.5, fog: 0.3, snow: 0.2, roadState: 'wet',
        clockTime: '22:30', lighting: 'night',
      },
    }))
    const sim = useSimulationStore()
    await sim.boot()
    expect(sim.env.weather).toBe('rain')
    expect(sim.env.friction).toBe(0.6)
    expect(sim.env.rain).toBe(0.5)
    expect(sim.env.fog).toBe(0.3)
    expect(sim.env.snow).toBe(0.2)
    expect(sim.env.roadState).toBe('wet')
    expect(sim.env.clockTime).toBe('22:30')
    expect(sim.env.lighting).toBe('night')
  })

  it('applyState：后端缺失新字段时保留既有值（CARLA 不回传这些键，A77）', async () => {
    vi.mocked(api.setEnvironment).mockResolvedValue(undefined)
    vi.mocked(api.getEngineStatus).mockResolvedValue(
      fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
    )
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-env2', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({
      runId: 'run-env2',
      environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0 },
    }))
    const sim = useSimulationStore()
    await sim.setEnv({ snow: 0.4, roadState: 'icy', clockTime: '06:00', lighting: 'dusk' })
    await sim.boot()
    expect(sim.env.snow).toBe(0.4)
    expect(sim.env.roadState).toBe('icy')
    expect(sim.env.clockTime).toBe('06:00')
    expect(sim.env.lighting).toBe('dusk')
  })

  it('confirmEmergency：调用 stopRun + 取最新状态，emergency 置 true', async () => {
    vi.mocked(api.stopRun).mockResolvedValue(fakeRunRecord({ state: 'STOPPED' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ emergency: true }))
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    await sim.confirmEmergency()
    expect(api.stopRun).toHaveBeenCalledTimes(1)
    expect(sim.emergency).toBe(true)
    expect(sim.state?.emergency).toBe(true)
  })

  it('confirmEmergency：stopRun 失败时 emergency 仍置 true，lastError 记录', async () => {
    vi.mocked(api.stopRun).mockRejectedValue(new Error('stop failed'))
    const sim = useSimulationStore()
    await sim.confirmEmergency()
    expect(sim.emergency).toBe(true)
    expect(sim.lastError).toContain('stop failed')
  })
})

/** P14：事件 feed 合并、WS 缺口/重同步、计划时长、传感器扫描。 */
describe('useSimulationStore — P14 realtime monitoring', () => {
  function lastWs() {
    const arr = (globalThis as Record<string, unknown>).__mockWsInstances as Array<Record<string, (...args: never[]) => void>>
    return arr[arr.length - 1] as {
      onSnapshot: (s: unknown) => void
      onStatus: (open: boolean) => void
      onEvent: (m: unknown) => void
      onGap: (g: { from: number; to: number; count: number }) => void
      onResync: (info: unknown) => void
      onConnectionState: (s: 'open' | 'reconnecting' | 'closed') => void
    }
  }
  function fakeScan() {
    return {
      frameId: 100, simTime: 5.0, truth: [],
      lidar: { status: 'ok', points: [{ actorId: 'npc-1', angleDeg: 0, range: 6.6, x: 6.6, y: 0 }], channels: 32 },
      radar: { status: 'ok', detections: [{ actorId: 'npc-1', range: 6.6, bearingDeg: 0, radialVelocity: -1 }] },
      camera: { status: 'ok', detections: [{ actorId: 'npc-1', range: 6.6, bearingDeg: 0 }] },
      gnss: { status: 'ok', position: { x: 3.4, y: 1.3 }, positionTruth: { x: 3.4, y: 1.3 } },
      imu: { status: 'ok', accel: { x: 0.8, y: 0 }, gyro: { z: 0 }, accelTruth: { x: 0.8, y: 0 }, gyroTruth: { z: 0 } },
      ultrasonic: { status: 'ok', distance: 6.6, actorId: 'npc-1', truthDistance: 6.6 },
      errorStats: {},
    }
  }
  async function bootWithWs() {
    vi.mocked(api.getEngineStatus).mockResolvedValue(
      fakeEngineStatus({ connected: true, adapter: 'DemoAdapter', status: 'running' }),
    )
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-test', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
    const sim = useSimulationStore()
    await sim.boot()
    return sim
  }

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
    ;(globalThis as Record<string, unknown>).__mockWsInstances = []
  })

  it('applyState：快照事件并入 monitorEvents，重复快照去重', async () => {
    const sim = await bootWithWs()
    // boot 已取过一次状态（ev-1/ev-2 各一次；另有 4 条 Run 转换）。
    const simIds = () => sim.monitorEvents.filter((e) => e.kind === 'sim').map((e) => e.id)
    expect(simIds()).toEqual(['ev-1', 'ev-2'])
    // 同一快照再来一次：不重复。
    lastWs().onSnapshot(fakeRunState())
    expect(simIds()).toEqual(['ev-1', 'ev-2'])
    // 新事件追加。
    lastWs().onSnapshot(fakeRunState({
      events: [{ id: 'ev-3', time: 5.5, frame: 110, type: 'collision', message: '碰撞' }],
    }))
    expect(simIds()).toEqual(['ev-1', 'ev-2', 'ev-3'])
  })

  it('applyRunRecord：history 状态转换并入 monitorEvents（kind=run）', async () => {
    const sim = await bootWithWs()
    const runs = sim.monitorEvents.filter((e) => e.kind === 'run')
    expect(runs.map((e) => e.type)).toEqual([
      'run:CREATED', 'run:VALIDATING', 'run:INITIALIZING', 'run:READY',
    ])
    expect(runs[0].time).toBeNull()
    expect(runs[0].wallAt).toBe('2026-12-01T00:00:00Z')
  })

  it('WS onEvent：单条事件消息并入 feed；onGap 计数缺失帧并记 warn 日志', async () => {
    const sim = await bootWithWs()
    lastWs().onEvent({
      type: 'event', runId: 'run-test', frameId: 90, simulationTime: 4.5, timestamp: 0,
      payload: { id: 'ev-9', seq: 9, time: 4.5, frame: 90, type: 'manual_trigger', message: '手动触发' },
    })
    expect(sim.monitorEvents.some((e) => e.id === 'ev-9')).toBe(true)
    lastWs().onGap({ from: 11, to: 13, count: 3 })
    expect(sim.wsMissedFrames).toBe(3)
    expect(sim.logs.some((l) => l.level === 'warn' && l.message.includes('缺失 3 帧'))).toBe(true)
  })

  it('WS onResync：用当前状态 + Run 记录重同步，漏掉的事件并入 feed', async () => {
    const sim = await bootWithWs()
    lastWs().onResync({
      type: 'resync', sequence: 20, runId: 'run-test', frameId: 120, simulationTime: 6,
      timestamp: 0, runRecord: fakeRunRecord({ state: 'RUNNING' }),
      payload: { state: fakeRunState({ frameId: 120, simulationTime: 6 }) },
      missedCount: 2,
      missedEvents: [{ id: 'ev-10', seq: 10, time: 5.8, frame: 116, type: 'collision', message: '碰撞' }],
    })
    expect(sim.state?.frameId).toBe(120)
    expect(sim.monitorEvents.some((e) => e.id === 'ev-10')).toBe(true)
    // resync 的 missedCount 只记日志，不与 onGap 重复累加。
    expect(sim.wsMissedFrames).toBe(0)
    expect(sim.logs.some((l) => l.message.includes('重同步'))).toBe(true)
  })

  it('WS onConnectionState：reconnecting 置 wsReconnecting，open 清除', async () => {
    const sim = await bootWithWs()
    expect(sim.wsReconnecting).toBe(false)
    lastWs().onConnectionState('reconnecting')
    expect(sim.wsReconnecting).toBe(true)
    lastWs().onConnectionState('open')
    expect(sim.wsReconnecting).toBe(false)
  })

  it('durationSec：设置时随 createRun/startRun 透传；未设置时不传（旧断言不变）', async () => {
    const sim = useSimulationStore()
    sim.durationSec = 120
    vi.mocked(api.createRun).mockResolvedValue(fakeRunRecord({ state: 'READY' }))
    await sim.createRunRecord()
    expect(api.createRun).toHaveBeenCalledWith(expect.objectContaining({ durationSec: 120 }))
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ runId: 'run-test', state: 'RUNNING' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
    await sim.startRunRecord()
    expect(api.startRun).toHaveBeenCalledWith({ durationSec: 120 })
  })

  it('refreshSensorScan：未运行时不发请求（idle）；运行时取真实扫描；失败时 error 且不留假数据', async () => {
    const sim = useSimulationStore()
    await sim.refreshSensorScan()
    expect(api.scanSensors).not.toHaveBeenCalled()
    expect(sim.sensorScanStatus).toBe('idle')
    expect(sim.sensorScan).toBeNull()

    sim.runRecord = fakeRunRecord({ state: 'RUNNING' })
    vi.mocked(api.scanSensors).mockResolvedValue(fakeScan())
    await sim.refreshSensorScan()
    expect(api.scanSensors).toHaveBeenCalledTimes(1)
    expect(sim.sensorScanStatus).toBe('ready')
    expect(sim.sensorScan?.lidar.points).toHaveLength(1)

    vi.mocked(api.scanSensors).mockRejectedValue(new Error('scan boom'))
    await sim.refreshSensorScan()
    expect(sim.sensorScanStatus).toBe('error')
    expect(sim.sensorScan).toBeNull()
    expect(sim.sensorScanError).toContain('scan boom')
  })
})
