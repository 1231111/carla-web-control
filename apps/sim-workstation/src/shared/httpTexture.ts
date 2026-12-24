/** Fetch image bytes with the application's HTTP transport before local decoding. */
export async function loadHttpTexture<T extends { dispose(): void }>(
  url: string,
  decode: (localUrl: string, loaded: (texture: T) => void, failed: () => void) => void,
  signal: AbortSignal,
  timeoutMs = 8000,
): Promise<T> {
  const controller = new AbortController()
  const abort = () => controller.abort()
  if (signal.aborted) abort()
  else signal.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, timeoutMs)
  const active = () => { if (controller.signal.aborted) throw new DOMException('Aborted', 'AbortError') }
  try {
    active()
    let response: Response | undefined
    try { response = await fetch(url, { signal: controller.signal, redirect: 'error' }) }
    catch (cause) {
      active()
      if (!(cause instanceof TypeError)) throw cause
    }
    active()
    let blob: Blob
    if (!response || response.status === 404 || response.status === 410) {
      // Only a missing original or network failure may use the shipped base64
      // copy. Authentication/permission failures must not issue another call.
      response = await fetch(url + '.b64', { signal: controller.signal, redirect: 'error' })
      active()
      if (!response.ok) throw new Error(`Image HTTP ${response.status}`)
      const text = await response.text()
      active()
      const bin = atob(text.trim()), bytes = new Uint8Array(bin.length)
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
      blob = new Blob([bytes], { type: 'image/jpeg' })
    } else {
      if (!response.ok) throw new Error(`Image HTTP ${response.status}`)
      blob = await response.blob()
    }
    active()
    return await new Promise<T>((resolve, reject) => {
      const localUrl = URL.createObjectURL(blob)
      let settled = false
      const clean = () => {
        URL.revokeObjectURL(localUrl)
        controller.signal.removeEventListener('abort', cancelled)
      }
      const cancelled = () => {
        if (settled) return
        settled = true; clean(); reject(new DOMException('Aborted', 'AbortError'))
      }
      controller.signal.addEventListener('abort', cancelled, { once: true })
      const loaded = (texture: T) => {
        if (settled || controller.signal.aborted) { texture.dispose(); return }
        settled = true; clean(); resolve(texture)
      }
      const failed = () => {
        if (settled) return
        settled = true; clean(); reject(new Error('Image decode failed'))
      }
      try { decode(localUrl, loaded, failed) } catch { failed() }
    })
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', abort)
  }
}
