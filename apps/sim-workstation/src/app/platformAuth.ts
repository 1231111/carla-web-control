export const PLATFORM_VERIFY_PATH = '/api/v1/auth/verify'
export const PLATFORM_LOGIN_PATH = '/api/v1/auth/login'
export const PLATFORM_SESSION_PATH = '/api/v1/auth/session'
export const PLATFORM_SSO_PATH = '/api/v1/auth/sso-grants'
export const PLATFORM_SESSION_EXPIRED_EVENT = 'aw-hil:platform-session-expired'
export const PLATFORM_TOKEN_STORAGE_KEY = 'aw_hil_session_token'

export interface PlatformUser {
  id: string
  name: string
  role: 'admin' | 'operator' | 'viewer'
}

export interface PlatformSession {
  authenticated: boolean
  user?: PlatformUser
  expiresAt?: string
  expiresInSeconds?: number
}

interface ApiEnvelope<T> {
  code: number
  data: T | null
  reason?: string
  message?: string
}

const TOKEN = /^[A-Za-z0-9_-]{43,128}$/

function persistedToken(): string | null {
  try {
    if (typeof window === 'undefined') return null
    const value = window.sessionStorage.getItem(PLATFORM_TOKEN_STORAGE_KEY)
    return value && TOKEN.test(value) ? value : null
  } catch {
    return null
  }
}

let activeToken = persistedToken()

export function getPlatformToken(): string | null { return activeToken }

export function setPlatformToken(token: string): void {
  if (!TOKEN.test(token)) throw new Error('平台登录 token 格式无效。')
  activeToken = token
  try { window.sessionStorage.setItem(PLATFORM_TOKEN_STORAGE_KEY, token) }
  catch { activeToken = null; throw new Error('无法保存当前标签页登录状态，请检查浏览器存储设置。') }
}

export function clearPlatformToken(expected?: string | null): void {
  if (expected !== undefined && activeToken !== expected) return
  activeToken = null
  try { window.sessionStorage.removeItem(PLATFORM_TOKEN_STORAGE_KEY) } catch { /* in-memory token is already cleared */ }
}

export function rejectPlatformToken(token: string | null): void {
  if (token !== getPlatformToken()) return
  clearPlatformToken(token)
  if (typeof window !== 'undefined' && window.location.pathname === '/login') return
  window.dispatchEvent(new CustomEvent(PLATFORM_SESSION_EXPIRED_EVENT, { detail: {
    redirect: safeInternalRedirect(window.location.pathname + window.location.search + window.location.hash),
  } }))
}

/**
 * Enforce the platform header/401 contract for every same-origin HTTP client.
 * REST/download paths and model loaders use fetch; older clients may use XHR. Both
 * must carry the current token, while cross-origin requests never receive it.
 */
export function installPlatformTokenTransport(): () => void {
  const originalFetch = globalThis.fetch
  const isSameOrigin = (url: URL) => /^https?:$/.test(url.protocol) && url.origin === window.location.origin
  const isPublicPath = (url: URL) => [PLATFORM_LOGIN_PATH, PLATFORM_VERIFY_PATH, '/api/v1/auth/ready'].includes(url.pathname)
  const shouldAttach = (url: URL) => isSameOrigin(url) && !isPublicPath(url)
  const wrapped: typeof fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input.toString(), document.baseURI)
    if (!isSameOrigin(url)) return originalFetch(input, init)
    const publicPath = isPublicPath(url)
    const token = publicPath ? null : getPlatformToken()
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined))
    headers.delete('Authorization')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const response = await originalFetch(input, { ...init, headers, credentials: 'omit', mode: 'same-origin', redirect: 'error' })
    if (response.status === 401 && !publicPath) rejectPlatformToken(token)
    return response
  }
  globalThis.fetch = wrapped

  const xhrPrototype = typeof XMLHttpRequest !== 'undefined' ? XMLHttpRequest.prototype : null
  const originalOpen = xhrPrototype?.open
  const originalSend = xhrPrototype?.send
  const originalSetRequestHeader = xhrPrototype?.setRequestHeader
  type XhrState = { url: URL | null; token: string | null }
  const xhrStates = new WeakMap<XMLHttpRequest, XhrState>()
  if (xhrPrototype && originalOpen && originalSend && originalSetRequestHeader) {
    xhrPrototype.open = function (this: XMLHttpRequest, method: string, url: string | URL, ...rest: any[]) {
      let parsed: URL | null = null
      try { parsed = new URL(String(url), document.baseURI) } catch { /* XHR reports malformed URL itself */ }
      xhrStates.set(this, { url: parsed, token: null })
      return Reflect.apply(originalOpen, this, [method, url, ...rest])
    } as typeof XMLHttpRequest.prototype.open
    xhrPrototype.setRequestHeader = function (this: XMLHttpRequest, name: string, value: string) {
      const state = xhrStates.get(this)
      // XHR appends repeated headers. Ignore stale caller-provided credentials
      // so send() can attach exactly one current session header.
      if (state?.url && isSameOrigin(state.url) && name.toLowerCase() === 'authorization') return
      return originalSetRequestHeader.call(this, name, value)
    }
    xhrPrototype.send = function (this: XMLHttpRequest, body?: Document | XMLHttpRequestBodyInit | null) {
      const state = xhrStates.get(this)
      if (state?.url && shouldAttach(state.url)) {
        state.token = getPlatformToken()
        if (state.token) originalSetRequestHeader.call(this, 'Authorization', `Bearer ${state.token}`)
        this.addEventListener('loadend', () => {
          if (this.status === 401) rejectPlatformToken(state.token)
        }, { once: true })
      }
      return originalSend.call(this, body)
    } as typeof XMLHttpRequest.prototype.send
  }
  return () => {
    if (globalThis.fetch === wrapped) globalThis.fetch = originalFetch
    if (xhrPrototype && originalOpen && originalSend && originalSetRequestHeader && xhrPrototype.open !== originalOpen) {
      xhrPrototype.open = originalOpen
      xhrPrototype.send = originalSend
      xhrPrototype.setRequestHeader = originalSetRequestHeader
    }
  }
}

async function readEnvelope<T>(response: Response): Promise<ApiEnvelope<T>> {
  if (response.headers.get('content-type')?.split(';')[0] !== 'application/json') {
    throw new Error('平台身份接口回执无效。')
  }
  const raw = await response.text()
  if (raw.length > 16_384) throw new Error('平台身份接口回执超过大小限制。')
  return JSON.parse(raw) as ApiEnvelope<T>
}

async function request<T>(path: string, method: 'GET' | 'POST' | 'DELETE', body?: unknown,
  authToken: string | null = null): Promise<T> {
  let response: Response
  const headers: Record<string, string> = body === undefined ? {} : { 'Content-Type': 'application/json' }
  if (authToken) headers.Authorization = `Bearer ${authToken}`
  try {
    response = await fetch(path, {
      method,
      credentials: 'omit',
      mode: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      headers,
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(8_000),
    })
  } catch {
    throw new Error('平台身份服务暂不可达，请检查管理服务和 Redis。')
  }
  const result = await readEnvelope<T>(response)
  if (!response.ok || result.code !== 0 || result.data === null) {
    if (response.status === 401) throw new PlatformAuthError('登录状态已失效，请重新登录。', 401, result.reason)
    throw new PlatformAuthError(result.message || '平台身份验证失败，请检查登录凭据。', response.status, result.reason)
  }
  return result.data
}

export class PlatformAuthError extends Error {
  constructor(message: string, public readonly status: number, public readonly reason?: string) {
    super(message); this.name = 'PlatformAuthError'
  }
}

export async function getPlatformSession(): Promise<PlatformSession> {
  const token = getPlatformToken()
  if (!token) return { authenticated: false }
  try {
    const result = await request<{ valid: boolean; user?: PlatformUser; expiresAt?: string;
      expiresInSeconds?: number }>(PLATFORM_VERIFY_PATH, 'POST', { token })
    if (!result.valid || !result.user?.id) {
      clearPlatformToken(token)
      return { authenticated: false }
    }
    return { authenticated: true, user: result.user, expiresAt: result.expiresAt,
      expiresInSeconds: result.expiresInSeconds }
  } catch (cause) {
    if (cause instanceof PlatformAuthError && cause.status === 401) clearPlatformToken(token)
    throw cause
  }
}

export async function loginPlatform(userId: string, credential: string): Promise<PlatformSession> {
  clearPlatformToken()
  const result = await request<{ token: string; user: PlatformUser; expiresAt: string; expiresInSeconds: number }>(
    PLATFORM_LOGIN_PATH, 'POST', { userId, credential })
  setPlatformToken(result.token)
  return { authenticated: true, user: result.user, expiresAt: result.expiresAt,
    expiresInSeconds: result.expiresInSeconds }
}

export async function logoutPlatform(): Promise<void> {
  const token = getPlatformToken()
  if (!token) return
  try { await request<{ revoked: boolean }>(PLATFORM_SESSION_PATH, 'DELETE', undefined, token) }
  finally { clearPlatformToken(token) }
}

export async function createSceneEditorGrant(): Promise<string> {
  const token = getPlatformToken()
  if (!token) throw new PlatformAuthError('登录状态已失效，请重新登录。', 401, 'session-expired')
  let result: { code: string }
  try {
    result = await request<{ code: string }>(PLATFORM_SSO_PATH, 'POST', { client: 'scene-editor' }, token)
  } catch (cause) {
    if (cause instanceof PlatformAuthError && cause.status === 401) {
      rejectPlatformToken(token)
    }
    throw cause
  }
  if (!result.code || !/^[A-Za-z0-9_-]{40,128}$/.test(result.code)) {
    throw new Error('场景编辑单点登录回执无效。')
  }
  return result.code
}

/** Accept only a same-origin path. Never navigate to a caller-supplied URL. */
export function safeInternalRedirect(value: unknown, origin = window.location.origin): string {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return '/'
  try {
    const url = new URL(value, origin)
    if (url.origin !== origin || url.pathname === '/login') return '/'
    return url.pathname + url.search + url.hash
  } catch {
    return '/'
  }
}
