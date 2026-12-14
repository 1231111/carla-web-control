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
