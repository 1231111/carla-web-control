import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { decodeLidarFrame, LIDAR_HEADER_BYTES, LIDAR_MAGIC, LidarBinaryClient } from './lidarBinary'

/** Protocol fixture only; never used as product/CARLA data. */
function packet(sequence = 1, count = 2) {
  const buffer = new ArrayBuffer(LIDAR_HEADER_BYTES + count * 16)
  const header = new DataView(buffer)
  header.setUint32(0, LIDAR_MAGIC, true); header.setUint32(4, 1, true)
  header.setUint32(8, sequence, true); header.setUint32(12, count, true)
  header.setFloat64(16, 12.5, true)
  ;[10, -20, 2.4, 5, 90, -3].forEach((n, i) => header.setFloat32(24 + i * 4, n, true))
  const points = new Float32Array(buffer, LIDAR_HEADER_BYTES)
  if (count) { points.set([1, 2, 3, 0.5]); points.set([-1, -2, -3, 0.75], points.length - 4) }
  return buffer
}

class Socket {
  static OPEN = 1
  static instances: Socket[] = []
  readyState = 0
  binaryType = 'blob'
  onopen: (() => void) | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  send = vi.fn()
  close = vi.fn(() => { this.readyState = 3; this.onclose?.() })
  constructor(public url: string) { Socket.instances.push(this) }
  open() { this.readyState = Socket.OPEN; this.onopen?.() }
  message(data: unknown) { this.onmessage?.({ data }) }
}

describe('binary LiDAR protocol', () => {
  it('keeps all 126,842 XYZI points as a zero-allocation payload view with capture pose', () => {
    const buffer = packet(42, 126842)
    const frame = decodeLidarFrame(buffer)
    expect(frame.points.buffer).toBe(buffer)
    expect(frame.points.byteOffset).toBe(48)
    expect(frame.points.length).toBe(126842 * 4)
    expect([...frame.points.subarray(0, 4)]).toEqual([1, 2, 3, 0.5])
    expect([...frame.points.subarray(-4)]).toEqual([-1, -2, -3, 0.75])
    expect(frame).toMatchObject({ sequence: 42, capturedAt: 12.5,
      pose: { x: 10, y: -20, pitch: 5, yaw: 90, roll: -3 } })
    expect(frame.pose.z).toBeCloseTo(2.4)
  })

  it('accepts a complete empty measurement so a renderer can clear it', () => {
    expect(decodeLidarFrame(packet(2, 0)).points.length).toBe(0)
  })

  it.each(['magic', 'version', 'count', 'time', 'pose', 'short', 'unaligned'])('rejects a malformed %s frame', kind => {
    let buffer = packet()
    const view = new DataView(buffer)
    if (kind === 'magic') view.setUint32(0, 0, true)
    if (kind === 'version') view.setUint32(4, 2, true)
    if (kind === 'count') view.setUint32(12, 126842, true)
    if (kind === 'time') view.setFloat64(16, NaN, true)
    if (kind === 'pose') view.setFloat32(24, Infinity, true)
    if (kind === 'short') buffer = buffer.slice(0, 40)
    if (kind === 'unaligned') buffer = buffer.slice(0, buffer.byteLength - 1)
    expect(() => decodeLidarFrame(buffer)).toThrow()
  })
})

describe('LidarBinaryClient transport lifecycle', () => {
  let client: LidarBinaryClient
  beforeEach(() => {
    vi.useFakeTimers(); Socket.instances = []
    vi.stubGlobal('WebSocket', Socket)
    client = new LidarBinaryClient()
  })
  afterEach(() => { client.close(); vi.useRealTimers(); vi.unstubAllGlobals() })
  const latest = () => Socket.instances[Socket.instances.length - 1]

  it('rejects non-local targets before opening a socket', () => {
    for (const path of ['ws://example.invalid/x', '//example.invalid', '@example.invalid', '/\\example.invalid/x']) {
      expect(() => new LidarBinaryClient(path)).toThrow(/same-origin/)
    }
    expect(Socket.instances).toHaveLength(0)
  })

  it('expires stalled handshakes, releases all timers and requires explicit restart after five retries', () => {
    client.onStatus = vi.fn()
    client.connect()
    const lateOpen = latest().onopen
    vi.advanceTimersByTime(5000)
    expect(latest().close).toHaveBeenCalledTimes(1)
    lateOpen?.()
    vi.advanceTimersByTime(60000)
    expect(Socket.instances).toHaveLength(6)
    expect(vi.getTimerCount()).toBe(0)
    expect(client.onStatus).toHaveBeenLastCalledWith('error', 'LiDAR retry limit reached')
    client.connect()
    expect(Socket.instances).toHaveLength(7)
    client.close()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('does not replenish retries on repeated handshake then disconnect', () => {
    client.connect()
    for (const delay of [500, 1000, 2000, 4000, 8000, 16000]) {
      latest().open(); latest().close()
      vi.advanceTimersByTime(delay)
    }
    expect(Socket.instances).toHaveLength(6)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('invalidates pending ACKs on malformed control and reports send failures without retrying an ACK', () => {
    client.onStatus = vi.fn()
    client.connect()
    const first = latest()
    first.open(); first.message(packet(1)); first.message('{"type":"unknown"}')
    client.acknowledge(1)
    expect(first.send).not.toHaveBeenCalled()
    expect(client.stats.rejected).toBe(1)
    vi.advanceTimersByTime(500)
    const second = latest()
    second.open(); second.message(packet(2))
    second.send.mockImplementationOnce(() => { throw new Error('send failed') })
    client.acknowledge(2); client.acknowledge(2)
    expect(client.onStatus).toHaveBeenLastCalledWith('error', expect.stringContaining('send failed'))
    expect(second.send).toHaveBeenCalledTimes(1)
    expect(second.close).toHaveBeenCalledTimes(1)
  })

  it('uses same-origin binary WS, sends ACK only after explicit consumption and only once', () => {
    client.onFrame = vi.fn(); client.connect(); client.connect()
    expect(Socket.instances.length).toBe(1)
    const ws = latest(); ws.open(); ws.message(packet(10))
    expect(ws.url).toContain('/ws/v1/engine/carla/lidar')
    expect(ws.binaryType).toBe('arraybuffer')
    expect(client.onFrame).toHaveBeenCalledTimes(1)
    expect(ws.send).not.toHaveBeenCalled()
    client.acknowledge(9); expect(ws.send).not.toHaveBeenCalled()
    client.acknowledge(10); client.acknowledge(10)
    expect(ws.send).toHaveBeenCalledExactlyOnceWith('{"type":"lidar_ack","sequence":10}')
  })

  it('counts skipped measurement sequences, preserves all points, and ACKs empty frames', () => {
    const frames: number[] = []
    client.onFrame = frame => { frames.push(frame.points.length / 4); client.acknowledge(frame.sequence) }
    client.connect(); const ws = latest(); ws.open()
    ws.message(packet(2, 126842)); ws.message(packet(5, 126842)); ws.message(packet(6, 0))
    expect(frames).toEqual([126842, 126842, 0])
    expect(client.stats).toMatchObject({ received: 3, coalesced: 2, rejected: 0 })
    expect(ws.send).toHaveBeenCalledTimes(3)
  })

  it('reset invalidates old ACKs and sequence history and clears arrival freshness', () => {
    client.onReset = vi.fn(); client.connect(); const ws = latest(); ws.open()
    ws.message(packet(100)); ws.message('{"type":"lidar_reset","epoch":2,"runId":"new"}')
    expect(client.stats.lastReceiveAt).toBe(0)
    client.acknowledge(100); expect(ws.send).not.toHaveBeenCalled()
    ws.message(packet(1)); client.acknowledge(1)
    expect(client.stats.coalesced).toBe(0)
    expect(client.onReset).toHaveBeenCalledTimes(2) // socket open and explicit reset
    expect(ws.send).toHaveBeenCalledWith('{"type":"lidar_ack","sequence":1}')
  })

  it('shows error/reset on unavailable pose without turning the error into a stale success', () => {
    client.onStatus = vi.fn(); client.onReset = vi.fn()
    client.connect(); const ws = latest(); ws.open(); ws.message(packet(8))
    ws.message('{"type":"lidar_status","status":"error","reason":"missing capture pose"}')
    client.acknowledge(8)
    expect(ws.send).not.toHaveBeenCalled()
    vi.advanceTimersByTime(4000)
    expect(client.onStatus).toHaveBeenLastCalledWith('error', 'missing capture pose')
  })

  it('marks frozen data stale, then recovers with a fresh binary measurement', () => {
    client.onStatus = vi.fn(); client.connect(); const ws = latest(); ws.open(); ws.message(packet(1))
    vi.advanceTimersByTime(3500)
    expect(client.onStatus).toHaveBeenLastCalledWith('stale', expect.any(String))
    expect(client.stats.receivedHz).toBe(0)
    ws.message(packet(2))
    expect(client.onStatus).toHaveBeenLastCalledWith('open', undefined)
  })

  it.each(['duplicate', 'corrupt', 'blob'])('rejects a %s message and closes the connection', kind => {
    client.connect(); const ws = latest(); ws.open()
    if (kind === 'duplicate') { ws.message(packet(5)); ws.message(packet(5)) }
    if (kind === 'corrupt') ws.message(new ArrayBuffer(16))
    if (kind === 'blob') ws.message(new Blob())
    expect(client.stats.rejected).toBe(1)
    expect(ws.close).toHaveBeenCalledTimes(1)
  })

  it('reconnects with backoff, ignores detached socket callbacks, and cancels retries on close', () => {
    client.onFrame = vi.fn(); client.connect(); const first = latest(); first.open()
    const oldMessage = first.onmessage
    first.close(); vi.advanceTimersByTime(499); expect(Socket.instances.length).toBe(1)
    vi.advanceTimersByTime(1); expect(Socket.instances.length).toBe(2)
    latest().open(); oldMessage?.({ data: packet(10) })
    expect(client.onFrame).not.toHaveBeenCalled()
    latest().close(); client.close(); vi.advanceTimersByTime(20000)
    expect(Socket.instances.length).toBe(2)
    expect(client.stats.lastReceiveAt).toBe(0)
  })
})
