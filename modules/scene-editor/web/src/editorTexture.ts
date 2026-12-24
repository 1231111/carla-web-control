import { Texture, TextureLoader } from 'three'

/** Native Image requests cannot set headers: read through the identity transport, then decode a local blob. */
export function loadEditorTexture(path: string, signal: AbortSignal, invalidate: () => void, failed: () => void): Texture {
  const texture = new Texture()
  const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(20_000)])
  void (async () => {
    let local: string | undefined
    const release = () => { if (local) { URL.revokeObjectURL(local); local = undefined } }
    const aborted = () => { release(); if (!signal.aborted) failed() }
    try {
      const response = await fetch(path, { signal: requestSignal, credentials: 'omit', redirect: 'error' })
      if (!response.ok) throw new Error('Texture request rejected')
      const image = await response.blob()
      requestSignal.throwIfAborted()
      local = URL.createObjectURL(image)
      requestSignal.addEventListener('abort', aborted, { once: true })
      new TextureLoader().load(local, loaded => {
        requestSignal.removeEventListener('abort', aborted)
        release()
        if (!requestSignal.aborted) { texture.image = loaded.image; texture.needsUpdate = true; invalidate() }
        loaded.dispose()
      }, undefined, () => {
        requestSignal.removeEventListener('abort', aborted); release()
        if (!requestSignal.aborted) failed()
      })
    } catch {
      requestSignal.removeEventListener('abort', aborted); release()
      if (!signal.aborted) failed()
    }
  })()
  return texture
}
