import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { clearPlatformToken, PLATFORM_SESSION_EXPIRED_EVENT, setPlatformToken } from './app/platformAuth'

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('platform session expiry handling', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/scenarios?select=sc-4#versions')
  })
  afterEach(() => { clearPlatformToken(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

  it('redirect event preserves the safe internal route when Redis reports an expired session', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(401, {
      code: 401, reason: 'session-expired', message: '登录状态已失效。', data: null,
    })))
    const dispatch = vi.spyOn(window, 'dispatchEvent')
    await expect(api.listProjects()).rejects.toMatchObject({ status: 401 })
    const expiryEvent = dispatch.mock.calls.map(([event]) => event)
      .find(event => event.type === PLATFORM_SESSION_EXPIRED_EVENT) as CustomEvent | undefined
    expect(expiryEvent?.detail).toEqual({ redirect: '/scenarios?select=sc-4#versions' })
  })

  it('redirects every protected API 401, while ordinary 403 stays in place', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(401, {
      code: 401, reason: 'run_identity_invalid', message: 'request denied', data: null,
    })))
    const dispatch = vi.spyOn(window, 'dispatchEvent')
    await expect(api.listProjects()).rejects.toMatchObject({ status: 401 })
    expect(dispatch.mock.calls.map(([event]) => event.type)).toContain(PLATFORM_SESSION_EXPIRED_EVENT)
    dispatch.mockClear()
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(403, {
      code: 403, reason: 'permission_denied', message: 'request denied', data: null,
    })))
    await expect(api.listProjects()).rejects.toMatchObject({ status: 403 })
    expect(dispatch.mock.calls.map(([event]) => event.type)).not.toContain(PLATFORM_SESSION_EXPIRED_EVENT)
  })

  it('sends reads and writes with the login bearer token, without cookie credentials', async () => {
    const fetch = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      jsonResponse(200, { code: 0, data: { projects: [] } }))
    vi.stubGlobal('fetch', fetch)
    setPlatformToken('T'.repeat(43))
    await api.listProjects()
    expect(new Headers(fetch.mock.calls[0]?.[1]?.headers).get('Authorization')).toBe('Bearer ' + 'T'.repeat(43))
    expect(fetch.mock.calls[0]?.[1]?.credentials).toBe('omit')
    expect(fetch.mock.calls[0]?.[1]?.mode).toBe('same-origin')
  })
})
