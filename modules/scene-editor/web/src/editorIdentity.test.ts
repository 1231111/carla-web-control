import { afterEach, describe, expect, it, vi } from 'vitest'
import { bindEditorIdentity, clearEditorIdentity, editorIdentityRequest, installEditorIdentityTransport, SESSION_CONTRACT, SESSION_PATH } from './editorIdentity'

afterEach(() => { clearEditorIdentity(); vi.unstubAllGlobals() })
describe('scene identity client', () => {
  it('uses a fixed same-origin endpoint and exposes no credentials in URLs or headers', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, contract: SESSION_CONTRACT,
      data: { authenticated: true, mode: 'session', userId: 'fixture', role: 'operator' } }), { headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetcher)
    expect((await editorIdentityRequest('POST', { userId: 'fixture', credential: 'a'.repeat(43) })).authenticated).toBe(true)
    const [path, init] = fetcher.mock.calls[0]
    expect(path).toBe(SESSION_PATH)
    expect(init.credentials).toBe('same-origin'); expect(init.redirect).toBe('error'); expect(init.mode).toBe('same-origin')
    expect(init.headers).toEqual({ 'Content-Type': 'application/json' })
  })
  it('does not show arbitrary upstream text or submitted credentials', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 401, message: 'private-secret', reason: 'identity-invalid' }), { status: 401, headers: { 'Content-Type': 'application/json' } })))
    await expect(editorIdentityRequest('POST', { userId: 'fixture', credential: 'private-secret' })).rejects.toThrow('用户编号或凭据无效')
    await expect(editorIdentityRequest('POST', { userId: 'fixture', credential: 'private-secret' })).rejects.not.toThrow('private-secret')
  })
  it('distinguishes missing deployed route and missing existing policy', async () => {
    for (const [reason, text] of [['identity-route-unavailable', '尚未部署'], ['identity-policy-unavailable', '未配置']]) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 503, reason }), { status: 503, headers: { 'Content-Type': 'application/json' } })))
      await expect(editorIdentityRequest('GET')).rejects.toThrow(text)
    }
  })
  it('pins all editor API clients to the mounted user while excluding session and source requests', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    vi.stubGlobal('document', { baseURI: 'http://127.0.0.1:8010/compose' })
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:8010' } })
    const restore = installEditorIdentityTransport()
    try {
      bindEditorIdentity('fixture')
      expect(() => bindEditorIdentity('other')).toThrow('当前编辑内容已保留')
      await fetch('/api/v1/scene-editor/assets')
      await fetch('/api/v1/scenarios', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-AW-Scene-User': 'other' }, body: '{}' })
      await fetch(new Request('http://127.0.0.1:8010/api/v1/scene-editor/documents'))
      for (const call of fetcher.mock.calls.slice(0, 3)) expect(new Headers(call[1].headers).get('X-AW-Scene-User')).toBe('fixture')
      expect(new Headers(fetcher.mock.calls[1][1].headers).get('Content-Type')).toBe('application/json')
      await fetch(SESSION_PATH)
      await fetch('/models/source-catalog/cesium-man/CesiumMan.glb')
      await fetch('https://external.example/api/v1/scenarios')
      for (const call of fetcher.mock.calls.slice(3)) expect(new Headers(call[1]?.headers).has('X-AW-Scene-User')).toBe(false)
      clearEditorIdentity()
      await fetch('/api/v1/scenarios')
      expect(fetcher.mock.calls.at(-1)![1]).toBeUndefined()
    } finally { restore() }
  })
})
