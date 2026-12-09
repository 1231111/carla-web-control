import { onScopeDispose, ref, shallowRef, watch, type Ref } from 'vue'
import { CAMERA_DOWNLOAD_TIMEOUT_MS, fetchRawCameraFrame, type RawCameraFrame } from './cameraMedia'

/** Poll the existing JPEG cache at the camera cadence, with one read/decode in flight. */
export function useRawCameraPreview(query: Readonly<Ref<string | null>>, needed: Readonly<Ref<boolean>>, periodMs: Readonly<Ref<number | null>>) {
  const image = shallowRef<(RawCameraFrame & { receivedAt: number }) | null>(null)
  const error = ref('')
  function clear() {
    if (image.value) URL.revokeObjectURL(image.value.url)
    image.value = null
    error.value = ''
  }
  watch(query, clear, { flush: 'sync' })
  watch([query, needed], ([source, read], _, onCleanup) => {
    if (!source || !read) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let controller: AbortController | undefined
    let misses = 0
    async function sample() {
      const started = performance.now()
      controller = new AbortController()
      const owned = controller
      const deadline = setTimeout(() => owned.abort(), CAMERA_DOWNLOAD_TIMEOUT_MS)
      try {
        const frame = await fetchRawCameraFrame(source!, owned.signal, image.value?.frame ?? -1)
        misses++
        if (frame && !stopped && !owned.signal.aborted && (!image.value || frame.frame > image.value.frame)) {
          if (image.value) URL.revokeObjectURL(image.value.url)
          image.value = { ...frame, receivedAt: started }
          misses = 0
        } else if (frame) URL.revokeObjectURL(frame.url)
        if (!stopped) error.value = ''
      } catch (cause) {
        misses++
        if (!stopped) error.value = owned.signal.aborted ? '相机图像读取超时'
          : cause instanceof Error ? cause.message : String(cause)
      } finally {
        clearTimeout(deadline)
        if (!stopped) {
          const period = periodMs.value ?? 100
          const backoff = misses < 2 ? period : Math.min(1000, period * 2 ** Math.min(misses - 1, 5))
          timer = setTimeout(sample, Math.max(0, Math.max(period, backoff) - (performance.now() - started)))
        }
      }
    }
    onCleanup(() => { stopped = true; controller?.abort(); clearTimeout(timer) })
    void sample()
  }, { immediate: true, flush: 'sync' })
  onScopeDispose(clear)
  return { image, error }
}
