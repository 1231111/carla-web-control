import { describe, expect, it } from 'vitest'
import { decodeLidarFrame, LIDAR_HEADER_BYTES, LIDAR_MAGIC } from './lidarBinary'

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
