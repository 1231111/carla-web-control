/** Binary LiDAR v1. The Float32Array is a view over the received message, not
 * an array of point objects. WebGL still uploads/copies data to GPU memory. */
export const LIDAR_MAGIC = 0x314c4841
export const LIDAR_HEADER_BYTES = 48
export const LIDAR_MAX_FRAME_BYTES = 64 * 1024 * 1024

export interface LidarSensorPose {
  x: number; y: number; z: number; pitch: number; yaw: number; roll: number
}
export interface BinaryLidarFrame {
  points: Float32Array
  sequence: number
  capturedAt: number
  pose: LidarSensorPose
}

const littleEndian = new Uint8Array(new Uint32Array([1]).buffer)[0] === 1

export function decodeLidarFrame(buffer: ArrayBuffer): BinaryLidarFrame {
  if (!littleEndian) throw new Error('LiDAR float32 transport requires a little-endian client')
  if (buffer.byteLength < LIDAR_HEADER_BYTES || buffer.byteLength > LIDAR_MAX_FRAME_BYTES) {
    throw new Error('Invalid LiDAR frame length')
  }
  const view = new DataView(buffer)
  if (view.getUint32(0, true) !== LIDAR_MAGIC || view.getUint32(4, true) !== 1) {
    throw new Error('Unsupported LiDAR binary protocol')
  }
  const count = view.getUint32(12, true)
  if (buffer.byteLength !== LIDAR_HEADER_BYTES + count * 16) throw new Error('LiDAR point count does not match payload')
  const capturedAt = view.getFloat64(16, true)
  const pose = {
    x: view.getFloat32(24, true), y: view.getFloat32(28, true), z: view.getFloat32(32, true),
    pitch: view.getFloat32(36, true), yaw: view.getFloat32(40, true), roll: view.getFloat32(44, true),
  }
  if (!Number.isFinite(capturedAt) || !Object.values(pose).every(Number.isFinite)) throw new Error('Invalid LiDAR capture pose/time')
  return { points: new Float32Array(buffer, LIDAR_HEADER_BYTES, count * 4), sequence: view.getUint32(8, true), capturedAt, pose }
}

export type LidarStreamState = 'closed' | 'connecting' | 'open' | 'waiting' | 'stale' | 'error'

const CONNECT_TIMEOUT_MS = 5000
const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000] as const

/** One unacknowledged frame per connection. ACK means renderer submission,
 * not GPU completion. The server coalesces measurements while waiting. */
export class LidarBinaryClient {
  private socket: WebSocket | null = null
  private closed = true
  private handshake: ReturnType<typeof setTimeout> | null = null
  private retry: ReturnType<typeof setTimeout> | null = null
  private freshness: ReturnType<typeof setInterval> | null = null
  private attempt = 0
  private latestSequence: number | null = null
  private inFlightSequence: number | null = null
  private openedAt = 0
  private lastAt = 0
  private rateAt = 0
  private rateCount = 0
  private state: LidarStreamState = 'closed'
  readonly stats = { received: 0, receivedHz: 0, coalesced: 0, rejected: 0, bytes: 0, lastReceiveAt: 0 }
  onFrame: (frame: BinaryLidarFrame) => void = () => {}
  onReset: () => void = () => {}
  onStatus: (state: LidarStreamState, reason?: string) => void = () => {}

  constructor(private readonly path = '/ws/v1/engine/carla/lidar') {
    if (!path.startsWith('/') || path.startsWith('//') || path.includes('\\') ||
        new URL(path, location.href).origin !== location.origin) {
      throw new Error('LiDAR WebSocket requires a same-origin absolute path')
    }
  }

  private report(state: LidarStreamState, reason?: string) {
    this.state = state
    this.onStatus(state, reason)
  }

  private resetFrame() {
    this.latestSequence = null; this.inFlightSequence = null; this.lastAt = 0
    this.stats.lastReceiveAt = 0; this.stats.receivedHz = 0
    this.rateAt = performance.now(); this.rateCount = 0
    this.onReset()
  }

  connect() {
    if (this.socket || !this.closed) return
    this.closed = false
    this.attempt = 0
    this.freshness = setInterval(() => {
      if (this.socket?.readyState !== WebSocket.OPEN) return
      const now = performance.now()
      if (this.state !== 'error' && this.state !== 'stale' && now - (this.lastAt || this.openedAt) > 3000) {
        this.stats.receivedHz = 0
        this.report('stale', 'No new LiDAR measurement for 3 seconds')
      }
    }, 500)
    this.openSocket()
  }

  private clearHandshake() {
    if (this.handshake !== null) clearTimeout(this.handshake)
    this.handshake = null
  }

  private detach() {
    this.clearHandshake()
    const socket = this.socket
    this.socket = null
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null
      if (socket.readyState <= WebSocket.OPEN) socket.close()
    }
    this.resetFrame()
  }

  private disconnected(reason: string) {
    this.detach()
    if (this.closed) return
    this.report('error', reason)
    this.scheduleRetry()
  }

  private openSocket() {
    if (this.closed) return
    this.report('connecting')
    if (this.closed) return
    let socket: WebSocket
    try {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${this.path}`)
    } catch (error) {
      this.disconnected(String(error)); return
    }
    this.socket = socket
    this.handshake = setTimeout(() => {
      if (this.socket === socket) this.disconnected('LiDAR WebSocket connection timed out')
    }, CONNECT_TIMEOUT_MS)
    socket.binaryType = 'arraybuffer'
    socket.onopen = () => {
      if (this.socket !== socket || this.closed) return
      this.clearHandshake()
      this.openedAt = performance.now()
      this.resetFrame()
      this.report('waiting', 'Connected; waiting for a real LiDAR measurement')
    }
    socket.onmessage = event => {
      if (this.socket !== socket || this.closed) return
      if (typeof event.data === 'string') {
        try {
          const message = JSON.parse(event.data) as { type?: string; status?: string; reason?: string }
          if (message.reason !== undefined && typeof message.reason !== 'string') throw new Error('Invalid LiDAR reason')
          if (message.type === 'lidar_reset' || (message.type === 'lidar_status' && message.status === 'reset')) {
            this.resetFrame(); this.openedAt = performance.now()
            this.report('waiting', message.reason || 'LiDAR source changed')
          } else if (message.type === 'lidar_status') {
            if (['unavailable', 'disconnected', 'invalid_pose', 'error'].includes(message.status || '')) {
              this.resetFrame(); this.report('error', message.reason || message.status)
            } else if (message.status === 'waiting') this.report('waiting', message.reason || message.status)
            else throw new Error('Invalid LiDAR status')
          } else throw new Error('Invalid LiDAR control message')
        } catch (error) { this.stats.rejected++; this.disconnected(String(error)) }
        return
      }
      if (!(event.data instanceof ArrayBuffer)) {
        this.stats.rejected++; this.disconnected('LiDAR binary payload is not an ArrayBuffer'); return
      }
      try {
        const frame = decodeLidarFrame(event.data)
        if (this.latestSequence !== null && frame.sequence <= this.latestSequence) {
          throw new Error('Out-of-order LiDAR measurement')
        }
        if (this.latestSequence !== null) this.stats.coalesced += Math.max(0, frame.sequence - this.latestSequence - 1)
        this.latestSequence = frame.sequence; this.inFlightSequence = frame.sequence
        this.lastAt = performance.now(); this.stats.lastReceiveAt = this.lastAt
        this.stats.received++; this.stats.bytes += event.data.byteLength; this.rateCount++
        if (this.lastAt - this.rateAt >= 1000) {
          this.stats.receivedHz = this.rateCount * 1000 / (this.lastAt - this.rateAt)
          this.rateAt = this.lastAt; this.rateCount = 0
        }
        this.report('open')
        if (this.socket === socket) this.onFrame(frame)
      } catch (error) {
        this.stats.rejected++
        if (this.socket === socket) this.disconnected(String(error))
      }
    }
    socket.onerror = () => { if (this.socket === socket) this.disconnected('LiDAR WebSocket connection failed') }
    socket.onclose = () => {
      if (this.socket === socket) this.disconnected('LiDAR WebSocket closed')
    }
  }

  acknowledge(sequence: number) {
    if (this.inFlightSequence !== sequence || this.socket?.readyState !== WebSocket.OPEN) return
    this.inFlightSequence = null
    try {
      this.socket.send(JSON.stringify({ type: 'lidar_ack', sequence }))
    } catch (error) {
      this.disconnected(String(error))
    }
  }

  private scheduleRetry() {
    if (this.closed || this.retry !== null) return
    // A successful handshake alone cannot prove the stream is healthy.
    // Only an explicit connect starts a new retry budget.
    if (this.attempt >= RECONNECT_DELAYS_MS.length) {
      this.closed = true
      this.stopTimers()
      this.report('error', 'LiDAR retry limit reached')
      return
    }
    const delay = RECONNECT_DELAYS_MS[this.attempt++]
    this.retry = setTimeout(() => { this.retry = null; this.openSocket() }, delay)
  }

  private stopTimers() {
    if (this.retry !== null) clearTimeout(this.retry)
    if (this.freshness !== null) clearInterval(this.freshness)
    this.retry = null; this.freshness = null
  }

  close() {
    if (this.closed && this.state === 'closed') return
    this.closed = true
    this.stopTimers()
    this.detach()
    this.report('closed')
  }
}
