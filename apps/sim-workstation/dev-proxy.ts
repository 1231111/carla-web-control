import type { ServerResponse } from 'node:http'
import type { ProxyOptions } from 'vite'

const unavailableCodes = new Set(['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'ETIMEDOUT',
  'ECONNRESET', 'EHOSTUNREACH', 'ENETUNREACH', 'EPIPE'])

/** Handle transport failures only. Actual upstream HTTP errors pass through. */
export function managementProxyFailure(error: NodeJS.ErrnoException, response: unknown): void {
  if (!response || typeof (response as ServerResponse).writeHead !== 'function') return
  const outgoing = response as ServerResponse
  if (outgoing.headersSent || outgoing.writableEnded || outgoing.destroyed) return
  const unavailable = unavailableCodes.has(error.code ?? '')
  const status = unavailable ? 503 : 502
  outgoing.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  outgoing.end(JSON.stringify({ code: status, data: null,
    reason: unavailable ? 'management_service_unavailable' : 'management_proxy_failed',
    message: unavailable ? '管理服务未启动或暂时不可达，请检查服务状态。'
      : '管理服务连接失败，未能确认请求结果，请检查服务日志。' }))
}

export const EXAM_LONG_READ_PATTERN = '^/api/v1/exam/runs/[A-Za-z0-9_.:@%-]+/(?:evaluation|archive|replay|comparison/[A-Za-z0-9_.:@%-]+)(?:\\?|$)'
export const EXAM_PAGE_READ_PATTERN = '^/api/v1/exam/runs/[A-Za-z0-9_.:@%-]+/archive/(?:manifest|frames)(?:\\?|$)'

export function managementProxy(target: string, timeoutMs = 12000): ProxyOptions {
  return { target, changeOrigin: true, proxyTimeout: timeoutMs,
    configure(proxy) {
      proxy.on('error', (error, _request, response) => managementProxyFailure(error, response))
    } }
}
