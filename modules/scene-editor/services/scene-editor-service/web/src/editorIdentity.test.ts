import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { bindEditorIdentity, clearEditorIdentity, editorIdentityRequest, exchangeEditorSso,
  getEditorToken, installEditorIdentityTransport, readAndClearEditorSsoCode, SCENE_SESSION_EXPIRED_EVENT,
  SESSION_CONTRACT, SESSION_PATH, SSO_PATH } from './editorIdentity'

const token = 'b'.repeat(43)
const credential = 'a'.repeat(43)
function ok(data: unknown) {
  return new Response(JSON.stringify({ code: 0, contract: SESSION_CONTRACT, data }), { headers: { 'Content-Type': 'application/json' } })
}
beforeEach(() => clearEditorIdentity())
afterEach(() => { clearEditorIdentity(); vi.unstubAllGlobals() })

describe('scene header-token identity client', () => {
  it('login uses fixed endpoint and returns a token without cookies or URL credentials', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({ authenticated: true, mode: 'sso', token, userId: 'fixture', role: 'operator', expiresInSeconds: 1296000 }))
    vi.stubGlobal('fetch', fetcher)
    const logged = await editorIdentityRequest('POST', { userId: 'fixture', credential })
    expect(logged.token).toBe(token)
    const [path, init] = fetcher.mock.calls[0]
    expect(path).toBe(SESSION_PATH)
    expect(init.credentials).toBe('omit')
    expect(new Headers(init.headers).get('Authorization')).toBeNull()
    expect(init.redirect).toBe('error')
    expect(init.mode).toBe('same-origin')
    expect(JSON.parse(init.body)).toEqual({ userId: 'fixture', credential })
  })

  it('keeps only the session token in tab storage and attaches Authorization for status and logout', async () => {
    const values = new Map<string, string>()
    const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value) }, removeItem: (key: string) => { values.delete(key) } }
    vi.stubGlobal('window', { sessionStorage: storage })
    bindEditorIdentity('fixture', token)
    expect(getEditorToken()).toBe(token)
    expect([...values.values()]).toEqual([token])
    expect([...values.values()].join()).not.toContain(credential)
    const fetcher = vi.fn().mockImplementation(async () => ok({ authenticated: true, mode: 'sso', userId: 'fixture', role: 'operator' }))
    vi.stubGlobal('fetch', fetcher)
    await editorIdentityRequest('GET')
    await editorIdentityRequest('DELETE')
    for (const call of fetcher.mock.calls) {
      expect(new Headers(call[1].headers).get('Authorization')).toBe('Bearer ' + token)
      expect(call[1].credentials).toBe('omit')
    }
    clearEditorIdentity()
    expect(getEditorToken()).toBeNull()
  })

  it('does not show arbitrary upstream text or submitted credentials', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 401, message: credential, reason: 'identity-invalid' }), { status: 401, headers: { 'Content-Type': 'application/json' } })))
    await expect(editorIdentityRequest('POST', { userId: 'fixture', credential })).rejects.toThrow('登录态无效')
    await expect(editorIdentityRequest('POST', { userId: 'fixture', credential })).rejects.not.toThrow(credential)
  })

  it('exchanges only one-use SSO code through editor endpoint without an existing session', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({ authenticated: true, mode: 'sso', token, userId: 'fixture', role: 'operator', expiresInSeconds: 1296000 }))
    vi.stubGlobal('fetch', fetcher)
    expect((await exchangeEditorSso('c'.repeat(43))).mode).toBe('sso')
    const [path, init] = fetcher.mock.calls[0]
    expect(path).toBe(SSO_PATH)
    expect(JSON.parse(init.body)).toEqual({ code: 'c'.repeat(43) })
    expect(init.credentials).toBe('omit')
    await expect(exchangeEditorSso('bad')).rejects.toThrow('格式无效')
    expect(fetcher).toHaveBeenCalledTimes(1)
  })

  it('removes the SSO code fragment before exchange while preserving the non-secret anchor', () => {
    const replaceState = vi.fn()
    vi.stubGlobal('window', { location: { href: 'http://127.0.0.1:8010/compose?scenarioId=s1#sso_code=' + 'c'.repeat(43) + '&return_hash=%23actor-2' },
      history: { state: null, replaceState } })
    expect(readAndClearEditorSsoCode()).toBe('c'.repeat(43))
    expect(replaceState).toHaveBeenCalledWith(null, '', '/compose?scenarioId=s1#actor-2')
  })

  it('rejects duplicate SSO code parameters and still removes them', () => {
    const replaceState = vi.fn()
    vi.stubGlobal('window', { location: { href: 'http://127.0.0.1:8010/compose#sso_code=' + 'c'.repeat(43) + '&sso_code=' + 'd'.repeat(43) }, history: { state: null, replaceState } })
    expect(readAndClearEditorSsoCode()).toBe('')
    expect(replaceState).toHaveBeenCalledOnce()
  })

  it('attaches the bearer token to every same-origin business API and clears it on 401', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    vi.stubGlobal('document', { baseURI: 'http://127.0.0.1:8010/compose' })
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:8010' }, dispatchEvent })
    const restore = installEditorIdentityTransport()
    try {
      bindEditorIdentity('fixture', token)
      expect(() => bindEditorIdentity('other')).toThrow('当前编辑内容已保留')
      await fetch('/api/v1/scene-editor/assets')
      await fetch('/api/v1/scenarios', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-AW-Scene-User': 'other' }, body: '{}' })
      await fetch(new Request('http://127.0.0.1:8010/api/v1/scene-editor/documents'))
      for (const path of [
        '/api/v1/scene-editor/roads/templates', '/api/v1/scene-editor/tools',
        '/api/v1/scene-editor/vehicle-dynamics', '/api/v1/scene-editor/exports/preflight',
        '/api/v1/scene-pipeline/status', '/api/v1/scenarios/source-files/fixture/original',
      ]) await fetch(path)
      for (const call of fetcher.mock.calls) {
        expect(new Headers(call[1].headers).get('X-AW-Scene-User')).toBe('fixture')
        expect(new Headers(call[1].headers).get('Authorization')).toBe('Bearer ' + token)
      }
      const count = fetcher.mock.calls.length
      await fetch('/models/source-catalog/cesium-man/CesiumMan.glb')
      expect(new Headers(fetcher.mock.calls[count][1]?.headers).get('Authorization')).toBe('Bearer ' + token)
      expect(new Headers(fetcher.mock.calls[count][1]?.headers).has('X-AW-Scene-User')).toBe(false)
      await fetch('https://external.example/api/v1/scenarios')
      await fetch('blob:http://127.0.0.1:8010/embedded-image')
      for (const call of fetcher.mock.calls.slice(count + 1)) expect(new Headers(call[1]?.headers).has('Authorization')).toBe(false)
      fetcher.mockResolvedValueOnce(new Response('{}', { status: 401 }))
      await fetch('/api/v1/scenarios')
      expect(getEditorToken()).toBeNull()
      expect(dispatchEvent).toHaveBeenCalledWith(expect.objectContaining({ type: SCENE_SESSION_EXPIRED_EVENT }))
    } finally { restore() }
  })

  it('does not mix old bearer headers into login or SSO exchange', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    vi.stubGlobal('document', { baseURI: 'http://127.0.0.1:8010/compose' })
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:8010' } })
    bindEditorIdentity('fixture', token)
    const restore = installEditorIdentityTransport()
    try {
      for (const path of [SESSION_PATH, SSO_PATH]) {
        await fetch(path, { method: 'POST', headers: { Authorization: 'Bearer stale', 'X-AW-Scene-User': 'other' } })
      }
      for (const call of fetcher.mock.calls) {
        expect(new Headers(call[1]?.headers).has('Authorization')).toBe(false)
        expect(new Headers(call[1]?.headers).has('X-AW-Scene-User')).toBe(false)
      }
    } finally { restore() }
  })

  it('does not clear a renewed session when an older request returns 401', async () => {
    let finish!: (value: Response) => void
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(resolve => { finish = resolve })))
    vi.stubGlobal('document', { baseURI: 'http://127.0.0.1:8010/compose' })
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:8010' }, dispatchEvent })
    bindEditorIdentity('fixture', token)
    const restore = installEditorIdentityTransport()
    try {
      const pending = fetch('/api/v1/scenarios')
      const renewed = 'r'.repeat(43)
      bindEditorIdentity('fixture', renewed)
      finish(new Response('{}', { status: 401 }))
      await pending
      expect(getEditorToken()).toBe(renewed)
      expect(dispatchEvent).not.toHaveBeenCalled()
    } finally { restore() }
  })
})
