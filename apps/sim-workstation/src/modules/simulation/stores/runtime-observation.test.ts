import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { api } from '../../../api'
import type { EngineStatus, RunState } from '../../../api'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'
import { useSimulationStore } from './simulation'

const { clients, rafCallbacks } = vi.hoisted(() => ({
  clients: [] as Array<Record<string, any>>,
  rafCallbacks: [] as Array<(time: number) => void>,
}))
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(), getRunState: vi.fn(), startRun: vi.fn(),
    createRun: vi.fn(), setVehicleControl: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: any; onStatus: any; onEvent: any; onGap: any; onResync: any; onConnectionState: any
    connect = vi.fn(); close = vi.fn(); reconnectNow = vi.fn()
    constructor(readonly runId: string) { clients.push(this) }
  },
}))

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}
function status(run: string | null, adapter = 'carla') {
  return fakeEngineStatus({ connected: true, adapter, status: 'running',
    runRecord: run ? fakeRunRecord({ id: `record-${run}`, runId: run, engine: adapter, state: 'RUNNING' }) : null })
}
const snapshot = (run = 'run-1', frameId = 1) => fakeRunState({ runId: run, frameId })
async function settle() { for (let i = 0; i < 12; i++) await Promise.resolve(); await nextTick() }
let sim: ReturnType<typeof useSimulationStore>
beforeEach(() => {
  vi.useFakeTimers(); vi.resetAllMocks(); clients.length = 0; rafCallbacks.length = 0
  vi.stubGlobal('requestAnimationFrame', vi.fn((callback) => { rafCallbacks.push(callback); return rafCallbacks.length }))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  setActivePinia(createPinia()); sim = useSimulationStore()
  vi.mocked(api.getEngineStatus).mockResolvedValue(status('run-1'))
  vi.mocked(api.getRunState).mockResolvedValue(snapshot())
})
afterEach(() => { sim.stopRuntime(); sim.$dispose(); vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('read-only workstation runtime observation lifecycle', () => {
  it('mount observes an existing Run without mutations and repeated mount starts only one set of observers', async () => {
    sim.startRuntime(); sim.startRuntime(); await settle()
    expect(api.getEngineStatus).toHaveBeenCalledTimes(1)
    expect(api.getRunState).toHaveBeenCalledTimes(1)
    expect(clients).toHaveLength(1)
    expect(sim.runId).toBe('run-1'); expect(sim.state?.frameId).toBe(1)
    expect(api.startRun).not.toHaveBeenCalled()
    expect(api.createRun).not.toHaveBeenCalled(); expect(api.setVehicleControl).not.toHaveBeenCalled()
    expect(rafCallbacks).toHaveLength(1)
  })

  it('keeps a native Run record when its snapshot has no measured ego', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValue(status('run-native', 'carla-gateway'))
    vi.mocked(api.getRunState).mockResolvedValue({ ...snapshot('run-native'), ego: null } as unknown as RunState)
    sim.startRuntime(); await settle()
    expect(sim.connected).toBe(true)
    expect(sim.runRecord?.runId).toBe('run-native')
    expect(sim.state).toBeNull()
  })

  it('discards initial engine response after unmount, and a queued RAF cannot restart the loop', async () => {
    const pending = deferred<EngineStatus>()
    vi.mocked(api.getEngineStatus).mockReturnValueOnce(pending.promise)
    sim.startRuntime(); const lateFrame = rafCallbacks[0]
    sim.stopRuntime(); pending.resolve(status('late', 'carla')); lateFrame(30); await settle()
    expect(sim.engine).toBeNull(); expect(sim.runRecord).toBeNull(); expect(sim.state).toBeNull()
    expect(api.getRunState).not.toHaveBeenCalled(); expect(clients).toHaveLength(0)
    expect(rafCallbacks).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(10000)
    expect(api.getEngineStatus).toHaveBeenCalledTimes(1); expect(api.setVehicleControl).not.toHaveBeenCalled()
  })

  it('keeps only one slow state request in flight, and ignores its response after unmount', async () => {
    const pending = deferred<RunState>()
    vi.mocked(api.getRunState).mockResolvedValueOnce(snapshot()).mockReturnValueOnce(pending.promise)
    sim.startRuntime(); await settle(); await vi.advanceTimersByTimeAsync(500)
    expect(api.getRunState).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(10000)
    expect(api.getRunState).toHaveBeenCalledTimes(2)
    sim.stopRuntime(); pending.resolve(snapshot('run-1', 999)); await settle()
    expect(sim.state?.frameId).toBe(1)
    await vi.advanceTimersByTimeAsync(3000)
    expect(api.getRunState).toHaveBeenCalledTimes(2)
  })

  it('keeps one slow engine poll in flight and never applies it or opens media after unmount', async () => {
    const pending = deferred<EngineStatus>()
    vi.mocked(api.getEngineStatus).mockResolvedValueOnce(status('run-1')).mockReturnValueOnce(pending.promise)
    sim.startRuntime(); await settle(); clients[0].onStatus(true)
    await vi.advanceTimersByTimeAsync(2000); await vi.advanceTimersByTimeAsync(10000)
    expect(api.getEngineStatus).toHaveBeenCalledTimes(2)
    sim.stopRuntime(); pending.resolve(status('carla-late', 'carla')); await settle()
    expect(sim.engine?.adapter).toBe('carla'); expect(sim.runId).toBe('run-1')
    expect(clients).toHaveLength(1); expect(sim.camSrc).toBe('')
  })

  it('a new Run clears old state and rejects old pending state and closed-client callbacks', async () => {
    const oldState = deferred<RunState>(), newState = deferred<RunState>()
    vi.mocked(api.getEngineStatus).mockResolvedValueOnce(status('run-1')).mockResolvedValue(status('run-2'))
    vi.mocked(api.getRunState).mockResolvedValueOnce(snapshot()).mockReturnValueOnce(oldState.promise).mockReturnValueOnce(newState.promise)
    sim.startRuntime(); await settle(); const oldClient = clients[0]
    await vi.advanceTimersByTimeAsync(500)
    await vi.advanceTimersByTimeAsync(1500)
    expect(sim.runId).toBe('run-2'); expect(sim.state).toBeNull()
    expect(clients).toHaveLength(2); expect(oldClient.close).toHaveBeenCalled()
    oldClient.onSnapshot(snapshot('run-1', 800)); oldClient.onStatus(true)
    oldClient.onGap({ from: 1, to: 3, count: 3 }); oldClient.onConnectionState('reconnecting')
    oldState.resolve(snapshot('run-1', 900)); await settle()
    expect(sim.state).toBeNull(); expect(sim.wsOpen).toBe(false); expect(sim.wsMissedFrames).toBe(0)
    expect(sim.wsReconnecting).toBe(false)
    await vi.advanceTimersByTimeAsync(500)
    newState.resolve(snapshot('run-2', 2)); await settle()
    expect(sim.state?.runId).toBe('run-2'); expect(sim.state?.frameId).toBe(2)
  })

  it('authoritative no-Run status clears prior record, Run id, snapshots and old websocket authority', async () => {
    vi.mocked(api.getEngineStatus).mockResolvedValueOnce(status('run-1')).mockResolvedValue(status(null))
    sim.startRuntime(); await settle(); const oldClient = clients[0]; oldClient.onStatus(true)
    await vi.advanceTimersByTimeAsync(2000)
    expect(sim.engine?.connected).toBe(true)
    expect(sim.runRecord).toBeNull(); expect(sim.runId).toBeNull(); expect(sim.state).toBeNull()
    oldClient.onSnapshot(snapshot('run-1', 900)); oldClient.onStatus(true)
    expect(sim.state).toBeNull(); expect(sim.wsOpen).toBe(false)
    expect(api.startRun).not.toHaveBeenCalled()
  })

  it('an adapter replacement invalidates an old snapshot even when the backend reuses the same Run id', async () => {
    const pending = deferred<RunState>(), fresh = deferred<RunState>()
    vi.mocked(api.getEngineStatus).mockResolvedValueOnce(status('run-1')).mockResolvedValue(status('run-1', 'carla-gateway'))
    vi.mocked(api.getRunState).mockResolvedValueOnce(snapshot()).mockReturnValueOnce(pending.promise).mockReturnValueOnce(fresh.promise)
    sim.startRuntime(); await settle(); const oldClient = clients[0]
    await vi.advanceTimersByTimeAsync(2000)
    expect(sim.engine?.adapter).toBe('carla-gateway'); expect(sim.state).toBeNull()
    pending.resolve(snapshot('run-1', 999)); oldClient.onSnapshot(snapshot('run-1', 888)); await settle()
    expect(sim.state).toBeNull()
    await vi.advanceTimersByTimeAsync(500)
    fresh.resolve(snapshot('run-1', 3)); await settle()
    expect(sim.state?.frameId).toBe(3)
  })

  it('remount serializes a pending old engine read and then observes the current source without old writes', async () => {
    const pending = deferred<EngineStatus>()
    vi.mocked(api.getEngineStatus).mockReturnValueOnce(pending.promise).mockResolvedValue(status('run-2'))
    vi.mocked(api.getRunState).mockResolvedValue(snapshot('run-2', 2))
    sim.startRuntime(); sim.stopRuntime(); sim.startRuntime()
    expect(api.getEngineStatus).toHaveBeenCalledTimes(1)
    pending.resolve(status('run-1')); await settle()
    expect(sim.engine).toBeNull(); expect(clients).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(2000)
    expect(sim.runId).toBe('run-2'); expect(sim.state?.frameId).toBe(2)
    expect(api.getEngineStatus).toHaveBeenCalledTimes(2); expect(clients).toHaveLength(1)
  })

  it('real-time observation cannot clear or overwrite a replay when the live Run changes', async () => {
    sim.startRuntime(); await settle()
    sim.replayActive = true; sim.state = snapshot('archived-replay', 700)
    vi.mocked(api.getEngineStatus).mockResolvedValue(status(null, 'carla'))
    await vi.advanceTimersByTimeAsync(2000)
    expect(sim.engine?.adapter).toBe('carla')
    expect(sim.state?.runId).toBe('archived-replay'); expect(sim.state?.frameId).toBe(700)
    expect(sim.runRecord?.runId).toBe('run-1')
    expect(api.getRunState).toHaveBeenCalledTimes(1)
  })
})
