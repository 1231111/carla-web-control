export interface EditorIdentity {
  authenticated: boolean
  mode?: 'session' | 'trusted-proxy'
  userId?: string
  name?: string
  role?: 'operator' | 'viewer'
  expiresInSeconds?: number
}
export const SESSION_PATH = '/api/v1/scene-editor/session'
export const SESSION_CONTRACT = 'aw-hil.scene-editor-session/1'
let expectedUser: string | null = null

/** Bind the mounted editor's draft to its original user, never to a shared-cookie replacement. */
export function bindEditorIdentity(userId: string): void {
  if (expectedUser !== null && expectedUser !== userId) {
    throw new Error('其他页面已更换登录用户。当前编辑内容已保留，请用原用户重新登录并保存后再退出更换身份。')
  }
  expectedUser = userId
}
export function clearEditorIdentity(): void { expectedUser = null }

/** All existing editor clients use fetch; add a draft-owner assertion only to same-origin APIs. */
export function installEditorIdentityTransport(): () => void {
  const original = globalThis.fetch
  const wrapped: typeof fetch = (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input.toString(), document.baseURI)
    if (expectedUser !== null && url.origin === window.location.origin
      && url.pathname.startsWith('/api/v1/') && url.pathname !== SESSION_PATH) {
      const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined))
      headers.set('X-AW-Scene-User', expectedUser)
      return original(input, { ...init, headers })
    }
    return original(input, init)
  }
  globalThis.fetch = wrapped
  return () => { if (globalThis.fetch === wrapped) globalThis.fetch = original }
}

export async function editorIdentityRequest(method: 'GET' | 'POST' | 'DELETE',
  credentials?: { userId: string; credential: string }, signal?: AbortSignal): Promise<EditorIdentity> {
  let response: Response
  try {
    response = await fetch(SESSION_PATH, {
      method, credentials: 'same-origin', redirect: 'error', mode: 'same-origin',
      signal: AbortSignal.any([AbortSignal.timeout(8_000), ...(signal ? [signal] : [])]),
      ...(credentials ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(credentials) } : {}),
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
    // Never display arbitrary upstream errors which could echo submitted credentials.
    const messages: Record<string, string> = {
      'identity-invalid': '用户编号或凭据无效，或权限已撤销。请使用管理员签发的既有运行凭据。',
      'identity-policy-unavailable': '主平台身份策略未配置或暂不可用，请联系管理员配置既有用户的运行凭据。',
      'identity-route-unavailable': '主平台身份验证接口尚未部署，请更新并重载管理服务。',
      'identity-transport-insecure': '跨机身份验证需要 HTTPS 主平台地址。请配置安全入口或使用既有受信代理。',
      'login-rate-limited': '登录尝试过多，请稍后重试。',
      'session-capacity': '场景会话数量已达上限，请稍后登录。',
      'session-expired': '场景会话已过期或服务已重启，请重新登录。',
      'source-invalid': '登录请求来源不匹配，请从当前场景编辑器页面重试。',
      'https-required': '请使用 HTTPS 或本机回环地址登录。',
      'identity-ambiguous': '检测到会话与代理身份混用，请使用一种身份入口。',
    }
    throw new Error(messages[body.reason] ?? '场景身份验证失败，请检查平台服务与凭据配置后重试。')
  }
  const data = body.data
  if (body.contract !== SESSION_CONTRACT || !data || typeof data.authenticated !== 'boolean'
    || data.authenticated && (typeof data.userId !== 'string' || !['session', 'trusted-proxy'].includes(data.mode))) {
    throw new Error('场景身份回执不完整，请检查服务版本。')
  }
  return data as EditorIdentity
}
