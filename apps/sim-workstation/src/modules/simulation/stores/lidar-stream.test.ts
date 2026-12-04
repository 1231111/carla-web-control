import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { api } from '../../../api'
import { useSimulationStore } from './simulation'
import { LIDAR_HEADER_BYTES, LIDAR_MAGIC, LidarBinaryClient } from '../runtime/lidarBinary'
import type { LidarView } from '../views/lidarView'
import { fakeEngineStatus, fakeRunRecord, fakeRunState } from '../../../test-helpers'

vi.mock('../../../api', () => ({
  api: { getRunState: vi.fn(), getEngineStatus: vi.fn(), startRun: vi.fn() },
  RunWsClient: class { connect() {} close() {} },
}))

/** This transport fixture is test-only: no server or CARLA session is opened. */
class TestSocket {
  static OPEN = 1
  static CONNECTING = 0
  static CLOSED = 3
  static instances: TestSocket[] = []
  readyState = TestSocket.CONNECTING
  binaryType = ''
  onopen: (() => void) | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  sent: string[] = []
  constructor(readonly url: string) { TestSocket.instances.push(this) }
  open() { this.readyState = TestSocket.OPEN; this.onopen?.() }
  message(data: unknown) { this.onmessage?.({ data }) }
  send(data: string) { this.sent.push(data) }
  close() { this.readyState = TestSocket.CLOSED; this.onclose?.() }
}

function packet(sequence: number, count = 1) {
  const buffer = new ArrayBuffer(LIDAR_HEADER_BYTES + count * 16)
  const header = new DataView(buffer)
  header.setUint32(0, LIDAR_MAGIC, true)
  header.setUint32(4, 1, true)
  header.setUint32(8, sequence, true)
  header.setUint32(12, count, true)
  header.setFloat64(16, sequence / 10, true)
  header.setFloat32(32, 2.4, true)
  if (count) new Float32Array(buffer, LIDAR_HEADER_BYTES).set([1, 2, 3, 0.5])
  return buffer
}

function testView() {
  let consumed: ((sequence: number) => void) | null = null
  let pending: number | null = null
  let external = false
  const view = {
    setFrameConsumedHandler: vi.fn((callback: typeof consumed) => { consumed = callback }),
    setExternalMode: vi.fn((on: boolean) => { external = on }),
    setExternalBinaryFrame: vi.fn((_points: Float32Array, frame: { sequence: number }) => {
      pending = frame.sequence; external = true
    }),
    clearExternalFrame: vi.fn(() => { pending = null; external = true }),
    exitExternalMode: vi.fn(() => { pending = null; external = false }),
    update: vi.fn(),
    consume() { const sequence = pending; pending = null; if (sequence !== null) consumed?.(sequence) },
    get pending() { return pending },
    get external() { return external },
  }
  return view
}

const latestSocket = () => TestSocket.instances[TestSocket.instances.length - 1]!
let stores: ReturnType<typeof useSimulationStore>[] = []
let clients: LidarBinaryClient[] = []

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('WebSocket', TestSocket)
  TestSocket.instances = []
  setActivePinia(createPinia())
})

afterEach(() => {
  stores.forEach(store => { store.stopRuntime(); store.$dispose() })
  clients.forEach(client => client.close())
  stores = []; clients = []
  vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals()
})

async function liveStore() {
  const sim = useSimulationStore(); stores.push(sim)
  const view = testView()
  sim.engine = fakeEngineStatus({ adapter: 'carla', connected: true })
  sim.connected = true
  sim.registerLidar(view as unknown as LidarView)
  await nextTick()
  latestSocket().open()
  return { sim, view, socket: latestSocket() }
}

describe('binary LiDAR transport lifecycle', () => {
  it('ACKs once after consumption, counts skipped source sequences, and does not ACK on receipt', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(2))
    expect(view.pending).toBe(2)
    expect(socket.sent).toEqual([])
    view.consume(); view.consume()
    expect(socket.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 2 }])
    socket.message(packet(5)); view.consume()
    expect(sim.getLidarTransportStats()).toMatchObject({ received: 2, coalesced: 2, rejected: 0,
      bytes: 2 * (LIDAR_HEADER_BYTES + 16) })
  })

  it('source reset clears queued points, resets ordering, and accepts a new source sequence', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(50))
    socket.message(JSON.stringify({ type: 'lidar_reset', reason: 'source replaced' }))
    expect(view.pending).toBeNull(); expect(view.external).toBe(true)
    expect(sim.lidarStreamState).toBe('waiting')
    view.consume(); expect(socket.sent).toEqual([])
    socket.message(packet(1)); view.consume()
    expect(socket.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 1 }])
    expect(sim.getLidarTransportStats()).toMatchObject({ received: 2, coalesced: 0, rejected: 0 })
  })

  it('error status clears old inflight state and permits recovery without reconnect', () => {
    const client = new LidarBinaryClient(); clients.push(client)
    const reset = vi.fn(), frame = vi.fn()
    client.onReset = reset; client.onFrame = frame
    client.connect(); const socket = latestSocket(); socket.open()
    reset.mockClear()
    socket.message(packet(50))
    socket.message(JSON.stringify({ type: 'lidar_status', status: 'unavailable', reason: 'source absent' }))
    expect(reset).toHaveBeenCalledOnce()
    client.acknowledge(50)
    expect(socket.sent).toEqual([])
    socket.message(packet(1))
    expect(frame).toHaveBeenCalledTimes(2)
    expect(client.stats.rejected).toBe(0)
    client.acknowledge(1)
    expect(socket.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 1 }])
  })

  it('network close clears the viewport and reconnects after backoff without accepting late messages', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(10))
    const late = socket.onmessage!
    socket.close()
    expect(view.pending).toBeNull(); expect(view.external).toBe(true)
    expect(sim.lidarStreamState).toBe('connecting')
    const calls = view.setExternalBinaryFrame.mock.calls.length
    late({ data: packet(11) })
    expect(view.setExternalBinaryFrame).toHaveBeenCalledTimes(calls)
    await vi.advanceTimersByTimeAsync(500)
    expect(TestSocket.instances).toHaveLength(2)
    const reconnected = latestSocket(); reconnected.open(); reconnected.message(packet(1))
    view.consume()
    expect(reconnected.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 1 }])
  })

  it('replacing a view with an unconsumed frame closes the old stream and starts a fresh one', async () => {
    const { sim, view: oldView, socket } = await liveStore()
    socket.message(packet(7))
    const replacement = testView()
    sim.registerLidar(replacement as unknown as LidarView)
    await nextTick()
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(oldView.pending).toBeNull()
    expect(oldView.setFrameConsumedHandler).toHaveBeenLastCalledWith(null)
    expect(TestSocket.instances).toHaveLength(2)
    expect(replacement.external).toBe(true)
    const newSocket = latestSocket(); newSocket.open(); newSocket.message(packet(8))
    expect(newSocket.sent).toEqual([])
    replacement.consume()
    expect(newSocket.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 8 }])
  })

  it('unregister cancels the pending frame, removes the handler, and prevents reconnect', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(10))
    sim.registerLidar(null)
    await nextTick()
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(view.pending).toBeNull()
    expect(view.setFrameConsumedHandler).toHaveBeenLastCalledWith(null)
    view.consume(); expect(socket.sent).toEqual([])
    await vi.advanceTimersByTimeAsync(9000)
    expect(TestSocket.instances).toHaveLength(1)
    expect(sim.lidarStreamState).toBe('closed')
  })

  it('replay suspends live point delivery and returning to live opens a fresh stream', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(10)); const late = socket.onmessage!
    sim.replayActive = true
    await nextTick()
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(view.pending).toBeNull(); expect(view.external).toBe(false)
    const calls = view.setExternalBinaryFrame.mock.calls.length
    late({ data: packet(11) })
    expect(view.setExternalBinaryFrame).toHaveBeenCalledTimes(calls)
    sim.replayActive = false
    await nextTick()
    expect(TestSocket.instances).toHaveLength(2)
    expect(view.external).toBe(true)
  })

  it('disconnect clears the live frame, closes transport, and stops its retry timer', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(10))
    sim.connected = false
    await nextTick()
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(view.pending).toBeNull()
    expect(view.external).toBe(true)
    expect(sim.lidarStreamState).toBe('closed')
    await vi.advanceTimersByTimeAsync(9000)
    expect(TestSocket.instances).toHaveLength(1)
  })

  it('wrong or repeated ACKs do not release a different in-flight sequence', () => {
    const client = new LidarBinaryClient(); clients.push(client)
    client.connect(); const socket = latestSocket(); socket.open()
    socket.message(packet(20))
    client.acknowledge(19)
    expect(socket.sent).toEqual([])
    client.acknowledge(20); client.acknowledge(20)
    expect(socket.sent.map(value => JSON.parse(value))).toEqual([{ type: 'lidar_ack', sequence: 20 }])
  })

  it('malformed or out-of-order messages close the socket and clear queued frames', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(20))
    socket.message(packet(19))
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(view.pending).toBeNull()
    expect(sim.getLidarTransportStats().rejected).toBe(1)
    await vi.advanceTimersByTimeAsync(500)
    const retried = latestSocket(); retried.open()
    retried.message(new ArrayBuffer(10))
    expect(retried.readyState).toBe(TestSocket.CLOSED)
    expect(sim.getLidarTransportStats().rejected).toBe(2)
  })

  it('stopRuntime tears down the connection and startRuntime can reopen the same registered view', async () => {
    const { sim, view, socket } = await liveStore()
    socket.message(packet(10))
    sim.stopRuntime()
    expect(socket.readyState).toBe(TestSocket.CLOSED)
    expect(view.pending).toBeNull()
    expect(view.external).toBe(true)
    vi.mocked(api.getEngineStatus).mockResolvedValue(fakeEngineStatus({ adapter: 'carla', connected: true }))
    vi.mocked(api.startRun).mockResolvedValue(fakeRunRecord())
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
    vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
    sim.startRuntime()
    await nextTick(); await Promise.resolve(); await nextTick()
    expect(sim.connected).toBe(true)
    expect(TestSocket.instances).toHaveLength(2)
    expect(view.external).toBe(true)
  })
})
