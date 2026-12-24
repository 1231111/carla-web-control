import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, type RouteRecordRaw } from 'vue-router'
import { installPlatformAuthGuard } from '../router'
import { clearPlatformToken, getPlatformToken, loginPlatform, PLATFORM_TOKEN_STORAGE_KEY,
  PLATFORM_VERIFY_PATH, setPlatformToken, PlatformAuthError, installPlatformTokenTransport } from './platformAuth'
import type { PlatformSession } from './platformAuth'

const protectedRoutes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: { template: '<div />' } },
  { path: '/', name: 'dashboard', component: { template: '<div />' } },
  { path: '/scenarios', name: 'scenarios', component: { template: '<div />' } },
  { path: '/scenario-editor', name: 'scenario-editor', component: { template: '<div />' } },
]
const activeUser: PlatformSession = {
  authenticated: true,
  user: { id: 'operator-1', name: '测试操作员', role: 'operator' },
}

function harness(session: () => Promise<PlatformSession>) {
  const router = createRouter({ history: createMemoryHistory(), routes: protectedRoutes })
  const grant = vi.fn(async () => 'A'.repeat(43))
  const setActor = vi.fn()
  const navigateExternal = vi.fn()
  installPlatformAuthGuard(router, {
    session, grant, setActor,
    externalUrl: (query, hash) => {
      const target = new URL('http://127.0.0.1:8010/compose')
      for (const [key, value] of Object.entries(query)) {
        if (typeof value === 'string') target.searchParams.set(key, value)
      }
      target.hash = hash
      return target.toString()
    },
    navigateExternal,
    origin: 'http://127.0.0.1:5173',
  })
  return { router, grant, setActor, navigateExternal }
}

describe('central platform session guard', () => {
  beforeEach(() => { vi.restoreAllMocks(); clearPlatformToken() })
  afterEach(() => { clearPlatformToken(); vi.unstubAllGlobals() })

  it('sends an absent/expired Redis session to login with the original internal route', async () => {
    const { router, grant } = harness(async () => ({ authenticated: false }))
    await router.push('/scenarios?select=sc-42#versions')
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/scenarios?select=sc-42#versions')
    expect(grant).not.toHaveBeenCalled()
  })

  it('treats a rejected Redis token as expired login state, not a Redis outage', async () => {
    const { router } = harness(async () => { throw new PlatformAuthError('expired', 401) })
    await router.push('/scenarios?select=sc-42')
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/scenarios?select=sc-42')
    expect(router.currentRoute.value.query.authError).toBeUndefined()
  })

  it('allows a valid session and binds the authenticated user in memory', async () => {
    const { router, setActor } = harness(async () => activeUser)
    await router.push('/scenarios')
    expect(router.currentRoute.value.path).toBe('/scenarios')
    expect(setActor).toHaveBeenCalledWith('operator-1')
  })

  it('returns an already-authenticated user from login to a safe same-origin route', async () => {
    const { router } = harness(async () => activeUser)
    await router.push('/login?redirect=%2Fscenarios%3Fselect%3Dsc-42')
    expect(router.currentRoute.value.fullPath).toBe('/scenarios?select=sc-42')
  })

  it('rejects external and malformed redirect destinations', async () => {
    const { router } = harness(async () => activeUser)
    await router.push('/login?redirect=https%3A%2F%2Fevil.example')
    expect(router.currentRoute.value.fullPath).toBe('/')
    await router.push('/login?redirect=%2F%2Fevil.example')
    expect(router.currentRoute.value.fullPath).toBe('/')
  })

  it('requests a short-lived grant and passes it only in the editor URL fragment', async () => {
    const { router, grant, navigateExternal } = harness(async () => activeUser)
    await router.push('/scenario-editor?scenarioId=sc-1&versionId=v-3#actor-2')
    expect(grant).toHaveBeenCalledTimes(1)
    const [target] = navigateExternal.mock.calls[0]
    expect(target).toContain('/compose?scenarioId=sc-1&versionId=v-3')
    expect(target).toContain('#sso_code=')
    expect(target).toContain('return_hash')
    expect(target).not.toMatch(/[?&]sso_code=/)
    expect(router.currentRoute.value.path).toBe('/')
  })

  it('routes an expired session back to login before issuing an SSO grant', async () => {
    const { router, grant } = harness(async () => ({ authenticated: false }))
    await router.push('/scenario-editor?scenarioId=sc-1')
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/scenario-editor?scenarioId=sc-1')
    expect(grant).not.toHaveBeenCalled()
  })
})

describe('Bearer platform token client', () => {
  beforeEach(() => { clearPlatformToken(); vi.restoreAllMocks() })
  afterEach(() => { clearPlatformToken(); vi.unstubAllGlobals() })
  it('logs in without an old token and persists only the returned bearer token for this tab', async () => {
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: 0, data: {
      token: 'T'.repeat(43), user: activeUser.user, expiresAt: 'future', expiresInSeconds: 1_296_000,
    } }), { headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetcher)
    await loginPlatform('operator-1', 'C'.repeat(43))
    expect(new Headers(fetcher.mock.calls[0]?.[1]?.headers).has('Authorization')).toBe(false)
    expect(fetcher.mock.calls[0]?.[1]?.credentials).toBe('omit')
    expect(getPlatformToken()).toBe('T'.repeat(43))
    expect(sessionStorage.getItem(PLATFORM_TOKEN_STORAGE_KEY)).toBe('T'.repeat(43))
  })

  it('verification sends exactly one token parameter and protected follow-up APIs receive Bearer', async () => {
    setPlatformToken('T'.repeat(43))
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: 0, data: {
      valid: true, user: activeUser.user, expiresAt: 'future', expiresInSeconds: 1_296_000,
    } }), { headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetcher)
    const { getPlatformSession, createSceneEditorGrant } = await import('./platformAuth')
    await getPlatformSession()
    expect(fetcher.mock.calls[0]?.[0]).toBe(PLATFORM_VERIFY_PATH)
    expect(JSON.parse(String(fetcher.mock.calls[0]?.[1]?.body))).toEqual({ token: 'T'.repeat(43) })
    expect(new Headers(fetcher.mock.calls[0]?.[1]?.headers).has('Authorization')).toBe(false)
    fetcher.mockResolvedValueOnce(new Response(JSON.stringify({ code: 0, data: { code: 'G'.repeat(43) } }),
      { headers: { 'Content-Type': 'application/json' } }))
    await createSceneEditorGrant()
    expect(new Headers(fetcher.mock.calls[1]?.[1]?.headers).get('Authorization')).toBe('Bearer ' + 'T'.repeat(43))
  })

  it('intercepts every same-origin HTTP request without leaking token to login or third parties', async () => {
    const token = 'T'.repeat(43)
    setPlatformToken(token)
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    const restore = installPlatformTokenTransport()
    try {
      await fetch('/api/v1/scenarios/s1/export')
      await fetch('/engine-api/camera/frame.jpg')
      await fetch('/models/vehicle.glb')
      await fetch('/api/v1/auth/login', { method: 'POST', body: '{}' })
      await fetch('https://external.example/api/v1/scenarios')
      for (const call of fetcher.mock.calls.slice(0, 3)) {
        expect(new Headers(call[1]?.headers).get('Authorization')).toBe('Bearer ' + token)
        expect(call[1]?.credentials).toBe('omit')
      }
      expect(new Headers(fetcher.mock.calls[3]?.[1]?.headers).has('Authorization')).toBe(false)
      expect(new Headers(fetcher.mock.calls[4]?.[1]?.headers).has('Authorization')).toBe(false)
    } finally { restore() }
  })

  it('preserves Request headers and uses the latest session when callers provide a stale bearer', async () => {
    setPlatformToken('T'.repeat(43))
    const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response('{}'))
    vi.stubGlobal('fetch', fetcher)
    const restore = installPlatformTokenTransport()
    try {
      const request = new Request(new URL('/api/v1/scenarios', window.location.origin), {
        method: 'POST', headers: { Authorization: 'Bearer stale', 'If-Match': 'revision-1' }, body: '{}',
      })
      await fetch(request)
      const headers = new Headers(fetcher.mock.calls[0][1]?.headers)
      expect(headers.get('Authorization')).toBe('Bearer ' + 'T'.repeat(43))
      expect(headers.get('If-Match')).toBe('revision-1')
    } finally { restore() }
  })

  it('adds exactly one current bearer to XHR, excludes foreign/bootstrap requests and handles reuse/401', () => {
    class FixtureXhr extends EventTarget {
      status = 200
      headers = new Headers()
      open(_method: string, _url: string | URL) { this.headers = new Headers() }
      setRequestHeader(name: string, value: string) { this.headers.append(name, value) }
      send() {}
    }
    vi.stubGlobal('XMLHttpRequest', FixtureXhr)
    const originalOpen = FixtureXhr.prototype.open, originalSend = FixtureXhr.prototype.send
    const originalHeader = FixtureXhr.prototype.setRequestHeader
    setPlatformToken('A'.repeat(43))
    const restore = installPlatformTokenTransport()
    try {
      const xhr = new FixtureXhr()
      xhr.open('GET', '/api/v1/scenarios')
      xhr.setRequestHeader('Authorization', 'Bearer stale')
      xhr.setRequestHeader('X-Trace', 'request-1')
      setPlatformToken('B'.repeat(43))
      xhr.send()
      expect(xhr.headers.get('Authorization')).toBe('Bearer ' + 'B'.repeat(43))
      expect(xhr.headers.get('X-Trace')).toBe('request-1')
      xhr.dispatchEvent(new Event('loadend'))
      xhr.open('GET', '/models/vehicle.glb')
      xhr.send()
      expect(xhr.headers.get('Authorization')).toBe('Bearer ' + 'B'.repeat(43))
      setPlatformToken('C'.repeat(43))
      xhr.status = 401; xhr.dispatchEvent(new Event('loadend'))
      expect(getPlatformToken()).toBe('C'.repeat(43))

      for (const path of ['https://external.example/api/v1/scenarios', '/api/v1/auth/login', PLATFORM_VERIFY_PATH, '/api/v1/auth/ready']) {
        xhr.open('GET', path); xhr.send()
        expect(xhr.headers.has('Authorization')).toBe(false)
      }
      xhr.open('GET', '/engine-api/status'); xhr.send()
      expect(xhr.headers.get('Authorization')).toBe('Bearer ' + 'C'.repeat(43))
      xhr.status = 401; xhr.dispatchEvent(new Event('loadend'))
      expect(getPlatformToken()).toBeNull()
    } finally { restore() }
    expect(FixtureXhr.prototype.open).toBe(originalOpen)
    expect(FixtureXhr.prototype.send).toBe(originalSend)
    expect(FixtureXhr.prototype.setRequestHeader).toBe(originalHeader)
  })
})
