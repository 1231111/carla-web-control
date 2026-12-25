import type { SceneDocument } from './sceneComposer'

export interface ExportIssue { field: string; code: string; message: string }
export interface ExportCheck { name: string; passed: boolean; detail?: string; message?: string }
export interface ExportReadiness {
  contract: 'aw-hil.authoring-export-readiness/1'; ready: boolean
  checks: ExportCheck[]; issues: ExportIssue[]
  engineVerified: false; productionAccepted: false
}

export async function downloadAuthoringPackage(document: SceneDocument, signal: AbortSignal): Promise<{ bytes: Uint8Array; sha256: string }> {
  const combined = AbortSignal.any([signal, AbortSignal.timeout(35_000)])
  const response = await fetch('/api/v1/scene-editor/exports/package', { method: 'POST', credentials: 'same-origin', redirect: 'error', signal: combined,
    headers: { 'content-type': 'application/json' }, body: JSON.stringify({ document }) })
  if (!response.ok) {
    if (response.headers.get('content-type')?.split(';')[0] !== 'application/json' || !response.body) throw new Error(`标准包生成失败（${response.status}）`)
    const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0
    try { while (true) { combined.throwIfAborted(); const part = await reader.read(); if (part.done) break; size += part.value.byteLength; if (size > 1024 * 1024) throw new Error('标准包错误回执超过 1 MiB'); chunks.push(part.value) } }
    finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
    const bytes = new Uint8Array(size); let at = 0; for (const part of chunks) { bytes.set(part, at); at += part.length }
    let message = `标准包生成失败（${response.status}）`
    try { const envelope = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes)); if (typeof envelope?.message === 'string') message = envelope.message } catch { /* Keep HTTP failure when the server's JSON is invalid. */ }
    combined.throwIfAborted(); throw new Error(message)
  }
  if (!response.body || response.headers.get('content-type')?.split(';')[0] !== 'application/zip') throw new Error('标准包回执不是 ZIP 附件')
  const reader = response.body.getReader(), chunks: Uint8Array[] = []; let length = 0
  try { while (true) { combined.throwIfAborted(); const part = await reader.read(); if (part.done) break; length += part.value.byteLength; if (length > 512 * 1024 * 1024) throw new Error('标准包超过 512 MiB'); chunks.push(part.value) } }
  finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
  combined.throwIfAborted()
  const bytes = new Uint8Array(length); let offset = 0; for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  if (bytes.length < 4 || bytes[0] !== 0x50 || bytes[1] !== 0x4b) throw new Error('标准包 ZIP 头无效')
  if (!globalThis.crypto?.subtle) throw new Error('当前连接无法核对标准包摘要')
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('')
  if (response.headers.get('x-authoring-sha256') !== digest) throw new Error('标准包摘要与回执不一致')
  if (response.headers.get('x-authoring-contract') !== 'aw-hil.authoring-export/1'
      || response.headers.get('x-engine-verified') !== 'false' || response.headers.get('x-production-accepted') !== 'false') throw new Error('标准包真实性标识不完整')
  return { bytes, sha256: digest }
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
  if (result?.contract !== 'aw-hil.authoring-export-readiness/1' || typeof result.ready !== 'boolean'
      || result.engineVerified !== false || result.productionAccepted !== false
      || !Array.isArray(result.checks) || !Array.isArray(result.issues)
      || (result.ready ? result.issues.length !== 0 || result.readyForExport !== true
        || !result.checks.some((check: any) => check?.name === 'esmini' && check.passed === true && check.status === 'passed'
          && typeof check.simEndTime === 'number' && check.simEndTime >= document.durationS)
        : !result.issues.length)
      || result.checks.some((check: ExportCheck) => !check || typeof check.name !== 'string' || !check.name
        || typeof check.passed !== 'boolean' || check.detail !== undefined && typeof check.detail !== 'string'
        || check.message !== undefined && typeof check.message !== 'string')
      || result.issues.some((issue: ExportIssue) => !issue || typeof issue.field !== 'string'
        || typeof issue.code !== 'string' || typeof issue.message !== 'string'))
    throw new Error('导出检查合同或当前能力标识不完整')
  combined.throwIfAborted()
  return result
}
