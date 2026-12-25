export interface EditorIdentity {
  authenticated: boolean
  mode?: 'sso' | 'trusted-proxy'
  token?: string
  userId?: string
  name?: string
  role?: 'admin' | 'operator' | 'viewer'
  expiresInSeconds?: number
}
export interface EditorLoginCredentials { userId: string; credential: string }
export const SESSION_PATH = '/api/v1/scene-editor/session'
export const SSO_PATH = SESSION_PATH + '/sso'
export const SESSION_CONTRACT = 'aw-hil.scene-editor-session/1'
const SECRET = /^[A-Za-z0-9_-]{43,128}$/
const TOKEN_STORAGE = 'aw-hil.scene-editor-token.v1'
export const SCENE_SESSION_EXPIRED_EVENT = 'aw-hil:scene-session-expired'
let expectedUser: string | null = null
let sessionToken: string | null = null

export function getEditorToken(): string | null {
  if (sessionToken) return sessionToken
  try {
    const saved = window.sessionStorage.getItem(TOKEN_STORAGE)
    if (saved && SECRET.test(saved)) sessionToken = saved
    else if (saved) window.sessionStorage.removeItem(TOKEN_STORAGE)
  } catch { /* storage can be disabled; memory login remains available in this tab */ }
  return sessionToken
}
export function setEditorToken(value: string): void {
  if (!SECRET.test(value)) throw new Error('场景登录令牌格式无效。')
  sessionToken = value
  try { window.sessionStorage.setItem(TOKEN_STORAGE, value) } catch { /* server remains authority */ }
}

/** Bind the mounted editor's draft to its original verified user. */
export function bindEditorIdentity(userId: string, token?: string): void {
  if (expectedUser !== null && expectedUser !== userId) {
    throw new Error('其他页面已更换登录用户。当前编辑内容已保留，请用原用户重新登录并保存后再退出更换身份。')
  }
  expectedUser = userId
  if (token) setEditorToken(token)
}
export function clearEditorIdentity(): void {
  expectedUser = null
  sessionToken = null
  try { window.sessionStorage.removeItem(TOKEN_STORAGE) } catch { /* storage unavailable */ }
}

/** Read a one-use SSO code from the non-HTTP fragment and immediately remove it from browser history. */
export function readAndClearEditorSsoCode(): string | null {
  const current = new URL(window.location.href)
  const params = new URLSearchParams(current.hash.slice(1))
  if (!params.has('sso_code')) return null
  const codes = params.getAll('sso_code')
  const returnHash = params.getAll('return_hash')
  const hash = returnHash.length === 1 && /^#[^\s#]*$/.test(returnHash[0]) ? returnHash[0] : ''
  window.history.replaceState(window.history.state, '', current.pathname + current.search + hash)
  return codes.length === 1 ? codes[0] : ''
}

/** All editor HTTP reads and writes share the current bearer; API writes also assert the draft owner. */
export function installEditorIdentityTransport(): () => void {
  const original = globalThis.fetch
  const wrapped: typeof fetch = (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input.toString(), document.baseURI)
    const method = (init?.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase()
    const api = url.pathname.startsWith('/api/v1/')
    const bootstrap = url.pathname === SSO_PATH
      || url.pathname === SESSION_PATH && method === 'POST'
    const needsSession = api && !bootstrap
    if (['http:', 'https:'].includes(url.protocol) && url.origin === window.location.origin) {
      const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined))
      headers.delete('Authorization')
      headers.delete('X-AW-Scene-User')
      if (needsSession && expectedUser !== null && url.pathname !== SESSION_PATH) headers.set('X-AW-Scene-User', expectedUser)
      const token = bootstrap ? null : getEditorToken()
      if (token) headers.set('Authorization', 'Bearer ' + token)
      const result = original(input, { ...init, headers, credentials: 'omit', mode: 'same-origin', redirect: 'error' })
      return result.then(response => {
        if (response.status === 401 && !bootstrap && token === getEditorToken()) {
          clearEditorIdentity()
          window.dispatchEvent(new CustomEvent(SCENE_SESSION_EXPIRED_EVENT))
        }
        return response
      })
    }
    return original(input, init)
  }
  globalThis.fetch = wrapped
  return () => { if (globalThis.fetch === wrapped) globalThis.fetch = original }
}

export async function editorIdentityRequest(method: 'GET' | 'POST' | 'DELETE',
  credentials?: EditorLoginCredentials, signal?: AbortSignal): Promise<EditorIdentity> {
  return identityRequest(SESSION_PATH, method, credentials ? { ...credentials } : undefined, signal)
}

export async function exchangeEditorSso(code: string, signal?: AbortSignal): Promise<EditorIdentity> {
  if (!SECRET.test(code)) throw new Error('单点登录凭证格式无效，请从主平台重新进入。')
  return identityRequest(SSO_PATH, 'POST', { code }, signal)
}

async function identityRequest(path: string, method: 'GET' | 'POST' | 'DELETE',
  payload?: Record<string, string>, signal?: AbortSignal): Promise<EditorIdentity> {
  let response: Response
  try {
    const currentToken = getEditorToken()
    const headers = new Headers(payload ? { 'Content-Type': 'application/json' } : undefined)
    if (currentToken && path !== SSO_PATH && !(path === SESSION_PATH && method === 'POST')) headers.set('Authorization', 'Bearer ' + currentToken)
    if (expectedUser && path !== SESSION_PATH) headers.set('X-AW-Scene-User', expectedUser)
    response = await fetch(path, {
      method, credentials: 'omit', redirect: 'error', mode: 'same-origin', headers,
      signal: AbortSignal.any([AbortSignal.timeout(8_000), ...(signal ? [signal] : [])]),
      ...(payload ? { body: JSON.stringify(payload) } : {}),
    })
  } catch {
    throw new Error('场景身份服务暂不可达，请恢复服务后重试。')
  }
  let body: any
  try {
    if (response.headers.get('content-type')?.split(';')[0] !== 'application/json') throw new Error()
    const raw = await response.text()
    if (raw.length > 8192) throw new Error()
    body = JSON.parse(raw)
  } catch {
    throw new Error('场景身份接口尚未部署或回执无效，请更新场景服务。')
  }
  if (!response.ok || body.code !== 0) {
    // Never display arbitrary upstream errors which could echo submitted credentials or SSO codes.
    const messages: Record<string, string> = {
      'identity-invalid': '平台登录态无效、已到期或权限已撤销。请重新登录主平台。',
      'identity-policy-unavailable': '主平台身份策略未配置或暂不可用，请联系管理员。',
      'identity-store-unavailable': '主平台 Redis 身份会话服务暂不可用，请恢复服务后重试。',
      'identity-route-unavailable': '主平台 SSO 接口尚未部署，请更新并重载管理服务。',
      'identity-transport-insecure': '跨机身份验证需要 HTTPS 主平台地址。请配置安全入口或使用既有受信代理。',
      'login-rate-limited': '登录尝试过多，请稍后重试。',
      'session-capacity': '场景会话数量已达上限，请稍后登录。',
      'session-expired': '场景会话已退出或过期，请重新从主平台进入。',
      'sso-code-invalid': '单点登录凭证无效或已过期，请从主平台重新进入。',
      'source-invalid': '登录请求来源不匹配，请从当前场景编辑器页面重试。',
      'https-required': '请使用 HTTPS 或本机回环地址登录。',
      'identity-ambiguous': '检测到会话与代理身份混用，请使用一种身份入口。',
    }
    throw new Error(messages[body.reason] ?? '场景身份验证失败，请检查平台服务和会话状态后重试。')
  }
  const data = body.data
  if (body.contract !== SESSION_CONTRACT || !data || typeof data.authenticated !== 'boolean'
    || data.authenticated && (typeof data.userId !== 'string' || !['sso', 'trusted-proxy'].includes(data.mode))) {
    throw new Error('场景身份回执不完整，请检查服务版本。')
  }
  return data as EditorIdentity
}
