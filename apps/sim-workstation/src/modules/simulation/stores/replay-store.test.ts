import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useSimulationStore } from './simulation'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'
import type { ReplayFrame, ReplayRecord } from '../models/replay'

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
    listReplays: vi.fn(),
    getReplay: vi.fn(),
    deleteReplay: vi.fn(),
  },
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

function fakeFrame(frameId: number, simTime: number, speed = 5): ReplayFrame {
  return {
    frameId,
    simTime,
    ego: { x: frameId, y: 1, yaw: 0.1, speed, steer: 0.05, throttle: 0.4, brake: 0, gear: 'D', accel: 0.2 },
    npcs: [],
    participants: [],
    trafficLight: { phase: 'EW_GREEN', timeInPhase: 1 },
    collisions: 0,
    nearMisses: 0,
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0 },
  }
}

function fakeReplayRecord(frames: ReplayFrame[]): ReplayRecord {
  return {
    runId: 'run-replay-1',
    recordId: 'rec-1',
    scenarioId: 'sc-1',
    scenarioName: 'Urban Intersection',
    version: 'v2',
    engine: 'demo',
    terminalState: 'COMPLETED',
    terminalReason: 'planned duration 1s reached',
    sampleRateHz: 20,
    frameCount: frames.length,
    durationSec: frames.length ? frames[frames.length - 1].simTime : 0,
    truncated: false,
    gapCount: 0,
    createdAt: '2026-12-01T00:00:00Z',
    gaps: [],
    events: [
      { id: 'ev-1', time: 0.15, frame: 3, type: 'near_miss', message: '近碰' },
      { seq: 5, time: 0.2, type: 'traffic_light', message: '灯' },
    ],
    frames,
    fromFrame: 0,
    toFrame: frames.length - 1,
    totalFrames: frames.length,
  }
}

function mockPagedReplay(record: ReplayRecord) {
  vi.mocked(api.getReplay).mockImplementation(
    async (_runId: string, from = 0, to = 499) => ({
      ...record,
      frames: record.frames.slice(from, Math.min(to, record.totalFrames - 1) + 1),
      fromFrame: from,
      toFrame: Math.min(to, record.totalFrames - 1),
    }),
  )
}

describe('useSimulationStore — P15 回放', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('loadReplay 成功：进入回放、首帧落盘、标识与事件正确', async () => {
    const record = fakeReplayRecord([
      fakeFrame(1, 0.05), fakeFrame(2, 0.1), fakeFrame(3, 0.15),
    ])
    mockPagedReplay(record)
    const sim = useSimulationStore()
    expect(await sim.loadReplay('run-replay-1')).toBe(true)
    expect(sim.replayActive).toBe(true)
    expect(sim.replayTotalFrames).toBe(3)
    expect(sim.replayIndex).toBe(0)
    expect(sim.state?.frameId).toBe(1)
    expect(sim.state?.status).toBe('replay')
    expect(sim.state?.sensors).toEqual({ camera: '未记录', lidar: '未记录', radar: '未记录' })
    expect(sim.replayLabel).toContain('Urban Intersection')
    expect(sim.replayLabel).toContain('COMPLETED')
    expect(sim.replayDuration).toBe(0.15)
    expect(sim.replayMonitorEvents).toHaveLength(2)
    expect(sim.replayMonitorEvents[0].frame).toBe(3)
    expect(sim.replayCurvePointsUpTo).toHaveLength(1)
  })

  it('loadReplay 分页拉满：600 帧分两页取', async () => {
    const frames = Array.from({ length: 600 }, (_, i) => fakeFrame(i + 1, (i + 1) * 0.05))
    mockPagedReplay(fakeReplayRecord(frames))
    const sim = useSimulationStore()
    expect(await sim.loadReplay('run-replay-1')).toBe(true)
    expect(vi.mocked(api.getReplay)).toHaveBeenCalledTimes(2)
    expect(vi.mocked(api.getReplay)).toHaveBeenNthCalledWith(1, 'run-replay-1', 0, 499)
    expect(vi.mocked(api.getReplay)).toHaveBeenNthCalledWith(2, 'run-replay-1', 500, 599)
    expect(sim.replayTotalFrames).toBe(600)
    expect(sim.replayFrames[599].frameId).toBe(600)
  })

  it('实时 RUNNING 时拒绝进入回放（互斥：提示并保持实时运行）', async () => {
    const sim = useSimulationStore()
    sim.runRecord = fakeRunRecord({ state: 'RUNNING', engine: 'demo' })
    expect(await sim.loadReplay('run-replay-1')).toBe(false)
    expect(sim.replayActive).toBe(false)
    expect(sim.replayError).toContain('正在运行')
    expect(api.getReplay).not.toHaveBeenCalled()
  })

  it('播放/暂停/跳转/倍速：定时器按倍速推进，末帧自动停', async () => {
    const record = fakeReplayRecord([
      fakeFrame(1, 0.05), fakeFrame(2, 0.1), fakeFrame(3, 0.15),
      fakeFrame(4, 0.2), fakeFrame(5, 0.25),
    ])
    mockPagedReplay(record)
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    vi.useFakeTimers()
    try {
      sim.playReplay()
      expect(sim.replayPlaying).toBe(true)
      vi.advanceTimersByTime(100) // 2 拍 @1x → 帧 2
      expect(sim.replayIndex).toBe(2)
      expect(sim.state?.frameId).toBe(3)
      sim.setReplaySpeed(2)
      vi.advanceTimersByTime(50) // 1 拍 @2x → 末帧，自动停
      expect(sim.replayIndex).toBe(4)
      expect(sim.replayPlaying).toBe(false)
      // 暂停后时间再走也不推进。
      sim.playReplay()
      sim.pauseReplay()
      vi.advanceTimersByTime(500)
      expect(sim.replayIndex).toBe(0) // playReplay 从末帧重播：先回 0 再暂停
    } finally {
      vi.useRealTimers()
    }
    // 跳转与逐帧步进（不依赖定时器）。
    sim.seekReplay(1)
    expect(sim.replayIndex).toBe(1)
    expect(sim.state?.frameId).toBe(2)
    sim.stepReplayFrame(1)
    expect(sim.replayIndex).toBe(2)
    sim.stepReplayFrame(-1)
    expect(sim.replayIndex).toBe(1)
    // 越界跳转钳制到首/末帧。
    sim.seekReplay(99)
    expect(sim.replayIndex).toBe(4)
    sim.seekReplay(-5)
    expect(sim.replayIndex).toBe(0)
  })

  it('回放时迟到的运行快照不覆盖回放帧', async () => {
    const record = fakeReplayRecord([fakeFrame(1, 0.05), fakeFrame(2, 0.1)])
    mockPagedReplay(record)
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ state: 'READY', runId: 'run-test' }))
    let resolveState!: (value: ReturnType<typeof fakeRunState>) => void
    vi.mocked(api.getRunState).mockReturnValueOnce(new Promise(resolve => { resolveState = resolve }))
    const sim = useSimulationStore()
    const pending = sim.startRunRecord()
    await flushPromises()
    await sim.loadReplay('run-replay-1')
    expect(sim.state?.frameId).toBe(1)
    resolveState(fakeRunState({ frameId: 999, simulationTime: 50 }))
    await pending
    expect(sim.state?.frameId).toBe(1)
    expect(sim.state?.simulationTime).toBe(0.05)
  })

  it('网关退出回放后不读取无自车信息的快照，归档环境不覆盖草稿', async () => {
    const frame = fakeFrame(1, 0.05)
    frame.environment = { ...frame.environment!, friction: 0.35 }
    mockPagedReplay(fakeReplayRecord([frame, fakeFrame(2, 0.1)]))
    const sim = useSimulationStore()
    sim.engine = fakeEngineStatus({ adapter: 'carla-gateway', connected: true })
    const initialFriction = sim.env.friction
    await sim.loadReplay('run-replay-1')
    expect(sim.state?.environment?.friction).toBe(0.35)
    sim.playReplay()
    sim.stopRuntime()
    expect(sim.replayPlaying).toBe(false)
    sim.exitReplay()
    expect(sim.state).toBeNull()
    expect(sim.env.friction).toBe(initialFriction)
    expect(api.getRunState).not.toHaveBeenCalled()
  })

  it('退出回放：清空回放状态并恢复实时视图', async () => {
    const record = fakeReplayRecord([fakeFrame(1, 0.05), fakeFrame(2, 0.1)])
    mockPagedReplay(record)
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ frameId: 100 }))
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    expect(sim.replayActive).toBe(true)
    sim.exitReplay()
    expect(sim.replayActive).toBe(false)
    expect(sim.replayFrames).toHaveLength(0)
    expect(sim.replayIndex).toBe(0)
    await flushPromises()
    expect(api.getRunState).toHaveBeenCalled()
    expect(sim.state?.frameId).toBe(100)
  })

  it('开始新 Run 自动退出回放模式', async () => {
    const record = fakeReplayRecord([fakeFrame(1, 0.05), fakeFrame(2, 0.1)])
    mockPagedReplay(record)
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord({ state: 'READY', runId: 'run-new' }))
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ frameId: 100 }))
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    expect(sim.replayActive).toBe(true)
    await sim.startRunRecord()
    expect(sim.replayActive).toBe(false)
    expect(sim.replayFrames).toHaveLength(0)
  })

  it('事件定位：按 frame（Demo）与按时间（CARLA）跳转到最近帧', async () => {
    const record = fakeReplayRecord([
      fakeFrame(1, 0.05), fakeFrame(2, 0.1), fakeFrame(3, 0.15),
      fakeFrame(4, 0.2), fakeFrame(5, 0.25),
    ])
    mockPagedReplay(record)
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    // ev-1 带 frame=3 → 下标 2。
    sim.seekReplayToEvent(sim.replayMonitorEvents[0])
    expect(sim.replayIndex).toBe(2)
    expect(sim.replayPlaying).toBe(false)
    // ev-2 无 frame，按 time=0.2 → 帧 4（下标 3）。
    sim.seekReplayToEvent(sim.replayMonitorEvents[1])
    expect(sim.replayIndex).toBe(3)
  })

  it('回放曲线与当前帧同步：采样只到当前帧', async () => {
    const record = fakeReplayRecord([
      fakeFrame(1, 0.05, 1), fakeFrame(2, 0.1, 2), fakeFrame(3, 0.15, 3),
    ])
    mockPagedReplay(record)
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    expect(sim.replayCurvePointsUpTo).toHaveLength(1)
    sim.seekReplay(2)
    expect(sim.replayCurvePointsUpTo).toHaveLength(3)
    expect(sim.replayCurvePointsUpTo[2]).toEqual({ t: 0.15, speed: 3, steer: 0.05, accel: 0.2 })
  })

  it('deleteReplayEntry：删除归档后刷新列表；回放中删除先退出', async () => {
    const record = fakeReplayRecord([fakeFrame(1, 0.05)])
    mockPagedReplay(record)
    vi.mocked(api.deleteReplay).mockResolvedValue({ deleted: 'run-replay-1' })
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [] })
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState({ frameId: 100 }))
    const sim = useSimulationStore()
    await sim.loadReplay('run-replay-1')
    expect(await sim.deleteReplayEntry('run-replay-1')).toBe(true)
    expect(api.deleteReplay).toHaveBeenCalledWith('run-replay-1')
    expect(sim.replayActive).toBe(false)
    expect(api.listReplays).toHaveBeenCalled()
    expect(sim.replayList).toHaveLength(0)
  })

  it('refreshReplayList：空列表与失败都明确', async () => {
    const sim = useSimulationStore()
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [] })
    await sim.refreshReplayList()
    expect(sim.replayListStatus).toBe('ready')
    expect(sim.replayList).toHaveLength(0)
    vi.mocked(api.listReplays).mockRejectedValue(new Error('network down'))
    await sim.refreshReplayList()
    expect(sim.replayListStatus).toBe('error')
    expect(sim.replayListError).toContain('network down')
  })

  it('loadReplay 失败：保留当前界面状态（不进入回放）', async () => {
    const sim = useSimulationStore()
    vi.mocked(api.getReplay).mockRejectedValue(new Error('replay not found'))
    expect(await sim.loadReplay('run-missing')).toBe(false)
    expect(sim.replayActive).toBe(false)
    expect(sim.replayError).toContain('replay not found')
  })
})
