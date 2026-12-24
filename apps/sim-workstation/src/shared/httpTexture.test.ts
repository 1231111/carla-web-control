import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadHttpTexture } from './httpTexture'

const image = () => new Response(new Blob(['jpeg'], { type: 'image/jpeg' }))
let create: ReturnType<typeof vi.fn>, revoke: ReturnType<typeof vi.fn>
beforeEach(() => {
  create = vi.fn(() => 'blob:fixture'); revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = revoke })
})
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

describe('authenticated image download lifecycle', () => {
  it.each([401, 403])('does not retry authentication or permission failures (%i)', async status => {
    const fetcher = vi.fn(async () => new Response('', { status })); vi.stubGlobal('fetch', fetcher)
    const decode = vi.fn()
    await expect(loadHttpTexture('/pano.jpg', decode, new AbortController().signal)).rejects.toThrow(String(status))
    expect(fetcher).toHaveBeenCalledTimes(1); expect(decode).not.toHaveBeenCalled(); expect(create).not.toHaveBeenCalled()
  })

  it('does not create a blob or decode after unmount while bytes are pending', async () => {
    let deliver!: (response: Response) => void
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(resolve => { deliver = resolve })))
    const owner = new AbortController(), decode = vi.fn()
    const pending = loadHttpTexture('/pano.jpg', decode, owner.signal)
    const rejected = expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    owner.abort(); deliver(image()); await rejected
    expect(create).not.toHaveBeenCalled(); expect(decode).not.toHaveBeenCalled()
  })

  it('revokes its local URL after decoding successfully', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => image()))
    const texture = { dispose: vi.fn() }
    const decode = vi.fn((_url, loaded) => loaded(texture))
    expect(await loadHttpTexture('/pano.jpg', decode, new AbortController().signal)).toBe(texture)
    expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture'); expect(texture.dispose).not.toHaveBeenCalled()
  })

  it('revokes its local URL on decode error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => image()))
    await expect(loadHttpTexture('/pano.jpg', (_url, _loaded, failed) => failed(), new AbortController().signal)).rejects.toThrow('decode')
    expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture')
  })

  it('times out decoding, revokes the local URL and disposes a late decoded texture', async () => {
    vi.useFakeTimers(); vi.stubGlobal('fetch', vi.fn(async () => image()))
    let loaded!: (texture: { dispose(): void }) => void
    const decode = vi.fn((_url, done) => { loaded = done })
    const pending = loadHttpTexture('/pano.jpg', decode, new AbortController().signal, 50)
    const rejected = expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    await vi.advanceTimersByTimeAsync(50); await rejected
    const texture = { dispose: vi.fn() }; loaded(texture)
    expect(texture.dispose).toHaveBeenCalledTimes(1); expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('recovers a missing original using the base64 copy through the same HTTP client', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response('', { status: 404 }))
      .mockResolvedValueOnce(new Response(btoa('jpeg')))
    vi.stubGlobal('fetch', fetcher)
    const texture = { dispose: vi.fn() }
    await loadHttpTexture('/pano.jpg', (_url, loaded) => loaded(texture), new AbortController().signal)
    expect(fetcher.mock.calls.map(call => call[0])).toEqual(['/pano.jpg', '/pano.jpg.b64'])
    expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:fixture')
  })
})
