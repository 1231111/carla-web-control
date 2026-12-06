import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { liveEngineApi } from '../services/liveEngine'
import { useLiveEngineStore } from './liveEngine'

vi.mock('../services/liveEngine', () => ({ liveEngineApi: { getStatus: vi.fn() }, liveSourceKey: (value: any) => value ? String(value.ego?.id) : '' }))
class FakeSocket {
  static instances: FakeSocket[] = []
  onopen: (() => void) | null = null; onclose: (() => void) | null = null
  onerror: (() => void) | null = null; onmessage: ((event: { data: string }) => void) | null = null
  close = vi.fn(); send = vi.fn()
  constructor(readonly url: string) { FakeSocket.instances.push(this) }
  emit(value: any) { this.onmessage?.({ data: JSON.stringify(value) }) }
}
const snapshot = (extra = {}) => ({ connected: true, connected_at: 90, ego: { id: 34 },
  status_freshness: { updated_at: 100, sequence: 1, age_ms: 50 }, ...extra })
const stores: ReturnType<typeof useLiveEngineStore>[] = []
function make() { const store = useLiveEngineStore(); stores.push(store); return store }
beforeEach(() => {
  vi.useFakeTimers(); setActivePinia(createPinia()); FakeSocket.instances = []
  vi.stubGlobal('WebSocket', FakeSocket); vi.mocked(liveEngineApi.getStatus).mockReset().mockResolvedValue(snapshot())
})
afterEach(() => { stores.splice(0).forEach(s => s.$dispose()); vi.unstubAllGlobals(); vi.useRealTimers() })

describe('统一Pinia真实引擎订阅', () => {
  it('无订阅无请求；多人共用一次GET/一个WS，最后release释放且幂等', async () => {
    const store = make(); expect(store.status).toBeNull(); expect(store.connected).toBe(false)
    await store.refresh(); expect(liveEngineApi.getStatus).not.toHaveBeenCalled()
    const first = store.acquire(), second = store.acquire(); await Promise.resolve(); await Promise.resolve()
    expect(FakeSocket.instances).toHaveLength(1); expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(1)
    expect(FakeSocket.instances[0].url).toMatch(/\/engine-ws$/); expect(store.connected).toBe(true)
    first(); first(); expect(store.subscriberCount).toBe(1); expect(FakeSocket.instances[0].close).not.toHaveBeenCalled()
    second(); expect(store.subscriberCount).toBe(0); expect(FakeSocket.instances[0].close).toHaveBeenCalledTimes(1)
    expect(store.status).toBeNull(); expect(store.wsState).toBe('idle')
    await vi.advanceTimersByTimeAsync(30000); expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(1)
    expect(FakeSocket.instances[0].send).not.toHaveBeenCalled()
  })
  it('HTTP慢响应不能覆盖WS新状态或卸载后回写', async () => {
    let resolve!: (value: any) => void
    vi.mocked(liveEngineApi.getStatus).mockReturnValueOnce(new Promise(r => { resolve = r }))
    const store = make(), release = store.acquire(), socket = FakeSocket.instances[0]
    socket.emit({ type: 'state', status: snapshot({ ego: { id: 34, speed_kmh: 30 }, status_freshness: { updated_at: 110, sequence: 2, age_ms: 20 } }) })
    resolve(snapshot()); await Promise.resolve(); await Promise.resolve()
    expect(store.status?.ego.speed_kmh).toBe(30)
    release()
    vi.mocked(liveEngineApi.getStatus).mockReturnValueOnce(new Promise(r => { resolve = r }))
    const stop = store.acquire(); stop(); resolve(snapshot()); await Promise.resolve(); await Promise.resolve()
    expect(store.status).toBeNull()
  })
  it('Actor 通道独立于世界快照，慢状态不回退绿框位置', async () => {
    const store = make(); store.acquire(); await Promise.resolve(); await Promise.resolve()
    const socket = FakeSocket.instances[0]
    expect(store.actors).toEqual([])
    socket.emit({ type: 'state', status: snapshot({ world_id: 'world-a', frame_id: 100, actors: [{ id: 50, location: { x: 0 } }],
      status_freshness: { updated_at: 120, sequence: 3, age_ms: 20 } }) })
    expect(store.actors[0].location.x).toBe(0)
    socket.emit({ type: 'actors', world_id: 'world-a', ego_id: 34, frame_id: 140,
      ego: { id: 34, location: { x: 12, y: 0, z: 0 }, rotation: { yaw: 0 } }, actors: [{ id: 50, location: { x: 12 } }] })
    expect(store.actors[0].location.x).toBe(12); expect(store.actorEgo.location.x).toBe(12); expect(store.actorsFrame).toBe(140)
    socket.emit({ type: 'state', status: snapshot({ world_id: 'world-a', frame_id: 160, actors: [{ id: 50, location: { x: 0 } }],
      status_freshness: { updated_at: 121, sequence: 4, age_ms: 20 } }) })
    expect(store.actors[0].location.x).toBe(12)
    expect(store.rejectedMessages).toBe(0)
  })
  it('WS状态与独立telemetry分开推送，坏消息有诊断不伪造离线', async () => {
    const store = make(); store.acquire(); await Promise.resolve(); await Promise.resolve()
    const socket = FakeSocket.instances[0]; socket.onopen?.(); expect(store.wsState).toBe('open')
    socket.emit({ type: 'sensor_telemetry', sensor_telemetry: { received_at: 200, sensors: { imu: { sensor_id: 39, parent_id: 34, generation: 1, frame: 10, age_ms: 0, values: { compass_deg: 0 } } } } })
    expect(store.telemetry?.sensors.imu.values.compass_deg).toBe(0); expect(store.status?.ego.id).toBe(34)
    socket.onmessage?.({ data: 'invalid json' }); expect(store.rejectedMessages).toBe(1); expect(store.lastError).not.toBe(''); expect(store.connected).toBe(true)
  })
  it('WS断开后退避重连，last release取消等待而非泄漏新socket', async () => {
    const store = make(), release = store.acquire(); FakeSocket.instances[0].onclose?.()
    expect(store.wsState).toBe('reconnecting'); await vi.advanceTimersByTimeAsync(800); expect(FakeSocket.instances).toHaveLength(2)
    FakeSocket.instances[1].onclose?.(); release(); await vi.advanceTimersByTimeAsync(30000)
    expect(FakeSocket.instances).toHaveLength(2)
  })
  it('GET单并发合并，连接失败不自动connect或转Demo', async () => {
    let resolve!: (value: any) => void
    vi.mocked(liveEngineApi.getStatus).mockReturnValueOnce(new Promise(r => { resolve = r }))
    const store = make(); store.acquire(); const one = store.refresh(), two = store.refresh()
    expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(1); resolve(snapshot({ connected: false })); await Promise.all([one, two])
    expect(store.connected).toBe(false); expect(store.status?.connected).toBe(false)
    expect(FakeSocket.instances[0].send).not.toHaveBeenCalled()
  })
  it('poll在途释放并重新acquire后旧poll不能给新会话多加定时器', async () => {
    let resolve!: (value: any) => void
    vi.mocked(liveEngineApi.getStatus).mockResolvedValueOnce(snapshot())
      .mockReturnValueOnce(new Promise(r => { resolve = r })).mockResolvedValue(snapshot())
    const store = make(), release = store.acquire(); await Promise.resolve(); await Promise.resolve()
    await vi.advanceTimersByTimeAsync(3000); expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(2)
    release(); store.acquire(); await Promise.resolve(); await Promise.resolve()
    expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(3)
    resolve(snapshot()); await Promise.resolve(); await Promise.resolve()
    await vi.advanceTimersByTimeAsync(3000)
    expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(4)
    await vi.advanceTimersByTimeAsync(3000)
    expect(liveEngineApi.getStatus).toHaveBeenCalledTimes(5)
  })
})
