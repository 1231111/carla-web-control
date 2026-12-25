import { afterEach, describe, expect, it, vi } from 'vitest'
import { Texture } from 'three'
import { loadEditorTexture } from './editorTexture'
import { bindEditorIdentity, clearEditorIdentity, installEditorIdentityTransport } from './editorIdentity'

const decode = vi.hoisted(() => vi.fn())
vi.mock('three', async original => ({ ...await original<typeof import('three')>(), TextureLoader: class { load = decode } }))
afterEach(() => { clearEditorIdentity(); decode.mockReset(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('authenticated texture transport', () => {
  it('reads the original with Bearer and only decodes a local blob, then releases it', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(new Blob(['fixture'], { type: 'image/jpeg' })))
    vi.stubGlobal('fetch', fetcher)
    vi.stubGlobal('document', { baseURI: 'http://127.0.0.1:8010/compose' })
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:8010' } })
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fixture')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    bindEditorIdentity('fixture', 'b'.repeat(43))
    const restore = installEditorIdentityTransport(), invalidate = vi.fn(), failed = vi.fn()
    try {
      const map = loadEditorTexture('/textures/road.jpg', new AbortController().signal, invalidate, failed)
      await vi.waitFor(() => expect(decode).toHaveBeenCalledOnce())
      expect(fetcher.mock.calls[0][0]).toBe('/textures/road.jpg')
      expect(new Headers(fetcher.mock.calls[0][1].headers).get('Authorization')).toBe('Bearer ' + 'b'.repeat(43))
      expect(create).toHaveBeenCalledOnce()
      expect(decode.mock.calls[0][0]).toBe('blob:fixture')
      const loaded = new Texture({ width: 1, height: 1 } as any), disposed = vi.spyOn(loaded, 'dispose')
      decode.mock.calls[0][1](loaded)
      expect(map.image).toBe(loaded.image)
      expect(invalidate).toHaveBeenCalledOnce(); expect(failed).not.toHaveBeenCalled()
      expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture'); expect(disposed).toHaveBeenCalledOnce()
      map.dispose()
    } finally { restore() }
  })

  it('cancels decoding ownership on viewport disposal and disposes a late texture', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('fixture')))
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fixture')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const controller = new AbortController(), invalidate = vi.fn(), failed = vi.fn()
    const map = loadEditorTexture('/textures/road.jpg', controller.signal, invalidate, failed)
    await vi.waitFor(() => expect(decode).toHaveBeenCalledOnce())
    controller.abort(); map.dispose()
    const late = new Texture(), disposed = vi.spyOn(late, 'dispose')
    decode.mock.calls[0][1](late)
    expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture')
    expect(disposed).toHaveBeenCalledOnce(); expect(invalidate).not.toHaveBeenCalled(); expect(failed).not.toHaveBeenCalled()
  })

  it('does not retry a rejected HTTP read through an unauthenticated Image URL', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}', { status: 401 }))
    vi.stubGlobal('fetch', fetcher)
    const failed = vi.fn(), invalidate = vi.fn()
    const map = loadEditorTexture('/textures/road.jpg', new AbortController().signal, invalidate, failed)
    await vi.waitFor(() => expect(failed).toHaveBeenCalledOnce())
    expect(fetcher).toHaveBeenCalledOnce(); expect(decode).not.toHaveBeenCalled(); expect(invalidate).not.toHaveBeenCalled()
    map.dispose()
  })

  it('reports a decode deadline and releases its local URL and late texture', async () => {
    const deadline = new AbortController()
    vi.spyOn(AbortSignal, 'timeout').mockReturnValue(deadline.signal)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('fixture')))
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fixture')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const failed = vi.fn(), invalidate = vi.fn()
    const map = loadEditorTexture('/textures/road.jpg', new AbortController().signal, invalidate, failed)
    await vi.waitFor(() => expect(decode).toHaveBeenCalledOnce())
    deadline.abort()
    expect(failed).toHaveBeenCalledOnce(); expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture')
    const late = new Texture(), disposed = vi.spyOn(late, 'dispose')
    decode.mock.calls[0][1](late)
    expect(disposed).toHaveBeenCalledOnce(); expect(invalidate).not.toHaveBeenCalled()
    map.dispose()
  })
})
