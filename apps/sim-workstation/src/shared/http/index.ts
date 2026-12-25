/** Shared HTTP transport; no domain endpoints or domain contracts live here. */
import { getPlatformToken, rejectPlatformToken } from '../../app/platformAuth'
export interface Envelope<T> { code: number; message: string; data: T; traceId?: string }

const BASE = '' // same-origin via Vite proxy (/api -> localhost:8000)

// Session token is the single credential for every protected same-origin API.
export let apiActor: string | null = null
export function setApiActor(userId: string | null): void {
  apiActor = userId
}
export function getApiActor(): string | null { return apiActor }
export class ApiResponseError extends Error {
  constructor(message: string, public readonly status: number, public readonly code?: number) { super(message); this.name = 'ApiResponseError' }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getPlatformToken()
  const redact = (message: string) => token ? message.split(token).join('[已隐藏]') : message
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(apiActor ? { 'X-AW-User': apiActor } : {}),
    ...(init?.headers as Record<string, string> | undefined ?? {}),
    ...(token ? { Authorization: 'Bearer ' + token } : {}),
  }
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init, headers, credentials: 'omit', mode: 'same-origin', redirect: 'error',
    })
  } catch (cause) {
    if (init?.signal?.aborted || (cause instanceof Error && cause.name === 'AbortError')) throw cause
    throw new Error('管理业务服务不可达，请恢复服务连接后点击刷新。')
  }
  if (!res.ok) {
    // P13：透传后端信封里的字段级原因（如 409 状态机拒绝），而不是只
    // 剩 "HTTP 409 /path"，这样 toast 才能说明原因与所属状态。
    let message = `HTTP ${res.status} ${path}`
    let body: Record<string, unknown> | null = null
    try {
      const value: unknown = JSON.parse(await res.text())
      if (value !== null && typeof value === 'object' && !Array.isArray(value)) body = value as Record<string, unknown>
    } catch { /* 非 JSON 错误体时保留默认消息 */ }
    const bootstrapAuthPath = path === '/api/v1/auth/login' || path === '/api/v1/auth/verify'
    if (res.status === 401 && !bootstrapAuthPath && token === getPlatformToken()) {
      rejectPlatformToken(token)
    }
    // Only the proxy's explicit transport-failure envelope identifies an
    // unavailable management service. A genuine upstream 500 stays a 500.
    if (res.status === 503 && body?.reason === 'management_service_unavailable') {
      message = '管理业务服务暂不可用，请恢复服务后点击刷新。'
    } else if (typeof body?.message === 'string' && body.message.trim()) message = body.message
    throw new ApiResponseError(redact(message), res.status)
  }
  const json = (await res.json()) as Envelope<T>
  if (json.code !== 0) throw new ApiResponseError(redact(json.message || `API error ${json.code}`), res.status, json.code)
  return json.data
}

export async function boundedRequest<T>(path: string, init: RequestInit = {}, signal?: AbortSignal, timeoutMs = 12000): Promise<T> {
  const controller = new AbortController(), abort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, timeoutMs)
  try { return await request<T>(path, { ...init, signal: controller.signal }) }
  finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}


/** One legacy facade object preserves spies and old callers while implementations stay module owned. */
const compatibilityApi: Record<string, unknown> = {}
export function registerModuleApi<T extends object>(methods: T): T {
  Object.assign(compatibilityApi, methods)
  return compatibilityApi as T
}
type UnionToIntersection<U> = (U extends unknown ? (value: U) => void : never) extends ((value: infer I) => void) ? I : never
export function composeModuleApi<T extends readonly object[]>(...sources: T): UnionToIntersection<T[number]> {
  Object.assign(compatibilityApi, ...sources)
  return compatibilityApi as UnionToIntersection<T[number]>
}
