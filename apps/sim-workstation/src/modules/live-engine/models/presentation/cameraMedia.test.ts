import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { normalizeDetection } from './detection.mjs'
import { CAMERA_DOWNLOAD_TIMEOUT_MS, fetchDetectionImage, fetchRawCameraFrame } from './cameraMedia'

const packet = (extra = {}) => ({ status: 'live', source: 'onnx', age_ms: 20, camera_id: 42,
  parent_id: 34, generation: 1, image_frame: 100, image_width: 2560, image_height: 1440,
  preview_width: 2560, preview_height: 1440, preview_available: true, preview_frame: 100,
  configured_hz: 5, detections: [{ label: 'car', confidence: .8, bbox: [1000,500,1500,1000] }], ...extra })
const encoded = (extra = {}) => Buffer.from(JSON.stringify(packet(extra))).toString('base64')
const response = (header: string | null, status = 200) => new Response('offline jpeg fixture', {
  status, headers: header ? { 'X-AIStar-Detection': header } : {}
})
let imageSize = [2560,1440], autoDecode = true, lastImage: any
class OfflineImage {
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  naturalWidth = imageSize[0]
  naturalHeight = imageSize[1]
  currentSource = ''
  constructor() { lastImage = this }
  set src(value: string) { this.currentSource = value; if (value && autoDecode) queueMicrotask(() => this.onload?.()) }
  get src() { return this.currentSource }
}
const createUrl = vi.fn(() => 'blob:offline-image'), revokeUrl = vi.fn()
beforeEach(() => {
  imageSize = [2560,1440]; autoDecode = true; lastImage = null
  vi.stubGlobal('Image', OfflineImage)
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createUrl })
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeUrl })
  createUrl.mockClear(); revokeUrl.mockClear()
  vi.spyOn(performance, 'now').mockReturnValue(500)
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('read-only native camera frame', () => {
  const query = 'world_id=101&camera_id=26&parent_id=25&generation=1'
  it('reads the identified source and validates the native frame number before display', async () => {
    const api = vi.fn().mockResolvedValueOnce(new Response('frame', { headers: { 'X-AIStar-Frame': '42' } }))
      .mockResolvedValueOnce(new Response('untagged'))
    vi.stubGlobal('fetch', api)
    const signal = new AbortController().signal
    await expect(fetchRawCameraFrame(query, signal)).resolves.toEqual({ url: 'blob:offline-image', frame: 42 })
    expect(api).toHaveBeenCalledWith('/engine-api/camera/frame.jpg?' + query + '&wait_ms=200', { signal, cache: 'no-store' })
    await expect(fetchRawCameraFrame(query, signal)).rejects.toThrow('帧号')
  })
  it.each([204, 409])('does not display an empty frame or a different world (%i)', async code => {
    const api = vi.fn().mockResolvedValue(new Response(null, { status: code }))
    vi.stubGlobal('fetch', api)
    const signal = new AbortController().signal
    await expect(fetchRawCameraFrame(query, signal, 42)).resolves.toBeNull()
    expect(api).toHaveBeenCalledWith('/engine-api/camera/frame.jpg?' + query + '&after_frame=42&wait_ms=200', { signal, cache: 'no-store' })
    expect(createUrl).not.toHaveBeenCalled()
  })
  it.each([42, 41])('cancels duplicate or older frame %i before reading or decoding the JPEG', async frame => {
    const cancel = vi.fn()
    const body = new ReadableStream({ cancel })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: { 'X-AIStar-Frame': String(frame) } })))
    await expect(fetchRawCameraFrame(query, new AbortController().signal, 42)).resolves.toBeNull()
    expect(cancel).toHaveBeenCalledOnce()
    expect(createUrl).not.toHaveBeenCalled()
  })
})

describe('read-only paired detector JPEG transport', () => {
  it('uses the response frame and detections, rather than newer unrelated WS metadata', async () => {
    const fetcher = vi.fn().mockResolvedValue(response(encoded({ image_frame: 105, preview_frame: 105,
      detections: [{ label: 'person', confidence: .9, bbox: [900,300,1100,1000] }] })))
    vi.stubGlobal('fetch', fetcher)
    const image = await fetchDetectionImage(normalizeDetection(packet()), new AbortController().signal)
    expect(image.result.frame).toBe(105)
    expect(image.result.detections[0].label).toBe('person')
    expect(image.url).toBe('blob:offline-image')
    expect(fetcher.mock.calls[0]![0]).toMatch(/^\/engine-api\/camera\/detection\/frame.jpg\?.*latest=1$/)
    expect(fetcher.mock.calls[0]![1].cache).toBe('no-store')
    expect(fetcher.mock.calls.every(([url]) => !String(url).includes('mjpg'))).toBe(true)
  })
  it('falls back to an exact frame when a legacy response has no paired header and includes queue age', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(response(null)).mockResolvedValueOnce(response(null))
    vi.stubGlobal('fetch', fetcher)
    const requested = { ...normalizeDetection(packet()), observedAtMs: 100 }
    const image = await fetchDetectionImage(requested, new AbortController().signal)
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(fetcher.mock.calls[1]![0]).toContain('frame=100')
    expect(fetcher.mock.calls[1]![0]).not.toContain('latest=')
    expect(image.result.frame).toBe(100)
    expect(image.result.ageMs).toBe(420)
  })
  it('rejects source mismatch, absent frame pairing or malformed metadata before decoding', async () => {
    for (const header of [encoded({ camera_id: 43 }), encoded({ parent_id: 35 }), encoded({ generation: 2 }),
      encoded({ preview_frame: 99 }), encoded({ image_frame: 99, preview_frame: 99 }), 'invalid-base64']) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(header)))
      await expect(fetchDetectionImage(normalizeDetection(packet()), new AbortController().signal)).rejects.toThrow()
    }
    expect(createUrl).not.toHaveBeenCalled()
  })
  it('rejects a decoded image with wrong original dimensions and releases its URL', async () => {
    imageSize = [1280,720]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(encoded())))
    await expect(fetchDetectionImage(normalizeDetection(packet()), new AbortController().signal)).rejects.toThrow('尺寸不匹配')
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith('blob:offline-image')
  })
  it('aborts an in-flight image decode and releases both event handlers and blob URL', async () => {
    autoDecode = false
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(encoded())))
    const controller = new AbortController(), image = fetchDetectionImage(normalizeDetection(packet()), controller.signal)
    const rejection = expect(image).rejects.toThrow('Aborted')
    await flushPromises()
    expect(lastImage).not.toBeNull()
    controller.abort(); await rejection
    expect(lastImage.onload).toBeNull()
    expect(lastImage.onerror).toBeNull()
    expect(lastImage.src).toBe('')
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith('blob:offline-image')
  })
  it('reports HTTP errors without creating a bogus image', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(null,404)))
    await expect(fetchDetectionImage(normalizeDetection(packet()), new AbortController().signal)).rejects.toThrow('HTTP 404')
    expect(createUrl).not.toHaveBeenCalled()
  })
  it('bounds a stalled download so the latest-frame queue can recover, cleaning its timeout', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.stubGlobal('fetch', vi.fn((_url, options) => new Promise((_resolve,reject) => {
      options.signal.addEventListener('abort', () => reject(new DOMException('Aborted','AbortError')), { once: true })
    })))
    const image = fetchDetectionImage(normalizeDetection(packet()), new AbortController().signal)
    const rejection = expect(image).rejects.toThrow('Aborted')
    await vi.advanceTimersByTimeAsync(CAMERA_DOWNLOAD_TIMEOUT_MS); await rejection
    expect(vi.getTimerCount()).toBe(0)
    expect(createUrl).not.toHaveBeenCalled()
  })
})
