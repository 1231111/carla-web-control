import { pairedDetectionHeader } from './drivingFrames.mjs'
import { previewGeometryMatches } from './detection.mjs'

export interface DetectionImage { url: string; result: any; receivedAt: number }
export const CAMERA_DOWNLOAD_TIMEOUT_MS = 8000

export function decodeCameraImage(url: string, signal: AbortSignal): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    const clean = () => { image.onload = image.onerror = null; signal.removeEventListener('abort', abort) }
    const abort = () => { clean(); image.src = ''; reject(new DOMException('Aborted', 'AbortError')) }
    image.onload = () => { clean(); resolve(image) }
    image.onerror = () => { clean(); reject(new Error('相机图像解码失败')) }
    signal.addEventListener('abort', abort, { once: true })
    if (signal.aborted) abort(); else image.src = url
  })
}

// This endpoint reads the detector's bounded JPEG cache and never creates a
// camera. The multipart endpoint also calls ensure_camera_operation, so it is
// deliberately not used by this observation-only workstation.
export async function fetchDetectionImage(result: any, signal: AbortSignal,
  endpoint = '/engine-api/camera/detection/frame.jpg'): Promise<DetectionImage> {
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError')
  const controller = new AbortController()
  const cancel = () => controller.abort()
  signal.addEventListener('abort', cancel, { once: true })
  const deadline = setTimeout(cancel, CAMERA_DOWNLOAD_TIMEOUT_MS)
  try { return await readDetectionImage(result, controller.signal, endpoint) }
  finally { clearTimeout(deadline); signal.removeEventListener('abort', cancel) }
}

async function readDetectionImage(result: any, signal: AbortSignal, endpoint: string): Promise<DetectionImage> {
  const requestedAt = performance.now()
  const params = new URLSearchParams({ frame: String(result.frame), camera_id: String(result.cameraId),
    generation: String(result.generation), parent_id: String(result.parentId), latest: '1' })
  const request = () => fetch(`${endpoint}?${params}`, { signal, cache: 'no-store' })
  let response = await request()
  if (!response.ok) throw new Error(`相机图像 HTTP ${response.status}`)
  let receivedAt = performance.now()
  const header = response.headers.get('X-AIStar-Detection')
  let paired = pairedDetectionHeader(header, result, receivedAt)
  if (!paired) {
    // Without response metadata, latest=1 cannot prove image/box alignment.
    // Re-request the exact frame on older compatible backends.
    await response.body?.cancel()
    params.delete('latest')
    response = await request()
    if (!response.ok) throw new Error(`相机图像 HTTP ${response.status}`)
    receivedAt = performance.now()
    paired = pairedDetectionHeader(response.headers.get('X-AIStar-Detection'), result, receivedAt) ?? {
      ...result, ageMs: result.ageMs + Math.max(0, receivedAt - (result.observedAtMs ?? requestedAt))
    }
  }
  const blob = await response.blob()
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError')
  const url = URL.createObjectURL(blob)
  try {
    const image = await decodeCameraImage(url, signal)
    if (!previewGeometryMatches(paired, image.naturalWidth, image.naturalHeight)) throw new Error('相机图像与检测尺寸不匹配')
    return { url, result: paired, receivedAt }
  } catch (cause) { URL.revokeObjectURL(url); throw cause }
}
