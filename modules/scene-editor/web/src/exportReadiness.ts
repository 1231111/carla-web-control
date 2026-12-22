import type { SceneDocument } from './sceneComposer'

export interface ExportIssue { field: string; code: string; message: string }
export interface ExportCheck { name: string; passed: boolean; detail?: string; message?: string }
export interface ExportReadiness {
  contract: 'aw-hil.authoring-export-readiness/1'; ready: false
  checks: ExportCheck[]; issues: ExportIssue[]
  engineVerified: false; productionAccepted: false
}

export async function checkExportReadiness(document: SceneDocument, signal: AbortSignal): Promise<ExportReadiness> {
  const combined = AbortSignal.any([signal, AbortSignal.timeout(35_000)])
  const response = await fetch('/api/v1/scene-editor/exports/preflight', {
    method: 'POST', credentials: 'same-origin', redirect: 'error', signal: combined,
    headers: { 'content-type': 'application/json' }, body: JSON.stringify({ document }),
  })
  if (!response.body || response.headers.get('content-type')?.split(';')[0] !== 'application/json')
    throw new Error('导出检查回执类型无效')
  const reader = response.body.getReader(), chunks: Uint8Array[] = []; let length = 0
  try {
    while (true) {
      combined.throwIfAborted(); const part = await reader.read(); if (part.done) break
      length += part.value.byteLength
      if (length > 1024 * 1024) throw new Error('导出检查回执超过 1 MiB')
      chunks.push(part.value)
    }
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
  combined.throwIfAborted()
  const bytes = new Uint8Array(length); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  const envelope = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes)), result = envelope?.data
  if (!response.ok || envelope?.code !== 0) throw new Error(envelope?.message || `导出检查失败（${response.status}）`)
  if (result?.contract !== 'aw-hil.authoring-export-readiness/1' || result.ready !== false
      || result.engineVerified !== false || result.productionAccepted !== false
      || !Array.isArray(result.checks) || !Array.isArray(result.issues) || !result.issues.length
      || result.checks.some((check: ExportCheck) => !check || typeof check.name !== 'string' || !check.name
        || typeof check.passed !== 'boolean' || check.detail !== undefined && typeof check.detail !== 'string'
        || check.message !== undefined && typeof check.message !== 'string')
      || result.issues.some((issue: ExportIssue) => !issue || typeof issue.field !== 'string'
        || typeof issue.code !== 'string' || typeof issue.message !== 'string'))
    throw new Error('导出检查合同或当前能力标识不完整')
  combined.throwIfAborted()
  return result
}
