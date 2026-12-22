/** Immutable platform references only. Offline validation never controls CARLA. */
import { shallowRef } from 'vue'
import { editorJsonRequest, EditorHttpFailure, parseEditorJson } from './editorHttp'
import { authoringWriteState, beginAuthoringWrite, finishAuthoringWrite, beginAuthoringCheck,
  finishAuthoringCheck, interruptAuthoringWrite, writeBlocked } from './authoringWriteState'

export const EXPORT_CONTRACT = 'aw-hil.scene-export/1'
const BASE = '/api/v1/scene-export', JOBS = '/api/v1/scene-editor/tool-jobs/'
const MAX_XML = 2 * 1024 * 1024, MAX_MANIFEST = 256 * 1024, TIMEOUT = 15_000
export const MAX_EXPORT_BUNDLE_BYTES = MAX_XML * 2 + MAX_MANIFEST + 4096
const SHA = /^[0-9a-f]{64}$/, ID = /^[\w-](?:[\w.-]{0,126}[\w-])?$/u
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
const TERMINAL = ['SUCCEEDED', 'FAILED', 'TIMED_OUT', 'CANCELLED']
export interface ExportReference { scenarioId: string; scenarioVersionId: string }
export interface ValidationLevel { status: string; passed: boolean | null }
export interface ExportValidation {
  reference: ExportReference; xoscSha256: string; structure: ValidationLevel; xsd: ValidationLevel
  esmini: ValidationLevel; scenarioRunner: ValidationLevel; checks: unknown[]
}
export interface ExportJob {
  jobId: string; status: string; inputSha256: string; cleanupConfirmed: boolean; cancelRequested: boolean
  createdAt: string; startedAt: string | null; finishedAt: string | null
  result: Record<string, unknown> | null; toolEvidence: Record<string, unknown>
}
export class ExportFailure extends Error {
  constructor(message: string, public outcomeUnknown = false, public status = 0) { super(message); this.name = 'ExportFailure' }
}
const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)
function need(value: unknown, message: string): asserts value { if (!value) throw new ExportFailure(message) }
export function exportReference(value: ExportReference): ExportReference {
  need(object(value) && Object.keys(value).length === 2 && typeof value.scenarioId === 'string' && ID.test(value.scenarioId)
    && typeof value.scenarioVersionId === 'string' && ID.test(value.scenarioVersionId), '请明确选择主平台不可变场景版本')
  return { scenarioId: value.scenarioId, scenarioVersionId: value.scenarioVersionId }
}
function submission(value: ExportReference) { return { ...exportReference(value), options: {} } }
function reject(response: Response, value: unknown, writing = false): never {
  if (object(value) && value.contract === EXPORT_CONTRACT && typeof value.code === 'string'
      && value.category === 'non-retryable' && typeof value.messageZh === 'string' && typeof value.documentPath === 'string')
    throw new ExportFailure(`${value.messageZh}${value.documentPath ? `（${value.documentPath}）` : ''}`, false, response.status)
  throw new ExportFailure(`导出服务回执未确认（HTTP ${response.status}）`, writing, response.status)
}
async function json(path: string, init?: RequestInit, writing = false, signal?: AbortSignal) {
  try {
    const { response, envelope } = await editorJsonRequest(path, { timeoutMs: TIMEOUT,
      maxBytes: 8 * 1024 * 1024, init, signal, writing })
    if (!response.ok) reject(response, envelope, writing)
    return { response, envelope }
  } catch (cause) {
    if (cause instanceof EditorHttpFailure) throw new ExportFailure(cause.message, cause.outcomeUnknown)
    throw cause
  }
}
function level(value: unknown, label: string): ValidationLevel {
  need(object(value) && ['passed', 'failed', 'not-run', 'unavailable'].includes(String(value.status))
    && (value.passed === true || value.passed === false || value.passed === null), `${label}校验层回执无效`)
  need(value.status === 'passed' ? value.passed === true : value.status === 'failed' ? value.passed === false : value.passed === null,
    `${label}校验状态与结果矛盾`)
  return { status: String(value.status), passed: value.passed as boolean | null }
}
export async function validateExport(reference: ExportReference, signal?: AbortSignal): Promise<ExportValidation> {
  const target = exportReference(reference), { response, envelope: data } = await json(BASE + '/validate',
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(submission(target)) }, false, signal)
  need(response.status === 200 && object(data) && data.contract === EXPORT_CONTRACT && data.engineVerified === false
    && object(data.export) && typeof data.export.sha256 === 'string' && SHA.test(data.export.sha256) && object(data.validation), '标准校验契约或输入摘要无效')
  const value = data.validation
  need(value.contract === EXPORT_CONTRACT && value.engineVerified === false && typeof value.passed === 'boolean'
    && Array.isArray(value.checks), '标准校验分级结果缺失')
  const structure = level(value.structure, '结构'), xsd = level(value.xsd, 'XSD')
  const esmini = level(value.esmini, '离线播放器'), scenarioRunner = level(value.scenarioRunner, 'ScenarioRunner')
  need(value.structuralPassed === structure.passed && value.xsdPassed === xsd.passed
    && esmini.status === 'not-run' && scenarioRunner.status === 'not-run', '标准校验不能冒充离线执行或CARLA验证')
  return { reference: target, xoscSha256: data.export.sha256, structure, xsd, esmini, scenarioRunner, checks: value.checks }
}
function timestamp(value: unknown, nullable = false): boolean {
  return nullable && value === null || typeof value === 'string' && value.length <= 64
    && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value))
}
export function normalizeExportJob(value: unknown, expectedSha: string, expectedId?: string): ExportJob {
  need(object(value) && typeof value.jobId === 'string' && UUID.test(value.jobId)
    && (!expectedId || value.jobId === expectedId) && value.inputSha256 === expectedSha && SHA.test(expectedSha)
    && ['QUEUED', 'RUNNING', 'VALIDATING', ...TERMINAL].includes(String(value.status))
    && typeof value.cleanupConfirmed === 'boolean' && typeof value.cancelRequested === 'boolean'
    && timestamp(value.createdAt) && timestamp(value.startedAt, true) && timestamp(value.finishedAt, true)
    && object(value.toolEvidence) && (value.result === null || object(value.result)), '离线作业身份、输入摘要或状态无效')
  const path = JOBS + value.jobId
  need((value.statusUrl === undefined || value.statusUrl === path)
    && (value.cancelUrl === undefined || value.cancelUrl === path + '/cancel'), '离线作业URL不属于同源固定查询路径')
  const result = value.result as Record<string, unknown> | null, terminal = TERMINAL.includes(String(value.status))
  need(terminal ? value.finishedAt !== null && result !== null : value.finishedAt === null && result === null,
    '离线作业完成状态缺少对应回执')
  need(terminal || value.cleanupConfirmed === false, '未结束作业不能声称已释放清理所有权')
  if (result) {
    need(result.engineVerified !== true && result.productionAccepted !== true
      && (result.xoscSha256 === undefined || result.xoscSha256 === expectedSha)
      && result.cleanupConfirmed === value.cleanupConfirmed, '离线结果不能冒充原生验证或不同输入')
    if (value.status === 'SUCCEEDED') need(value.cleanupConfirmed === true && result.passed === true
      && result.contract === EXPORT_CONTRACT && result.engineVerified === false && result.productionAccepted === false
      && result.xoscSha256 === expectedSha && typeof result.roadSha256 === 'string' && SHA.test(result.roadSha256)
      && object(result.recordValidation) && result.recordValidation.passed === true,
      '离线成功需要产物复验与清理确认，不能仅凭进程退出')
    if (value.status === 'SUCCEEDED') {
      const record = result.recordValidation as Record<string, unknown>
      need(Number.isSafeInteger(record.frames) && Number(record.frames) >= 2 && record.startTimeS === 0
        && typeof record.endTimeS === 'number' && Number.isFinite(record.endTimeS) && record.endTimeS > 0
        && typeof record.durationS === 'number' && Number.isFinite(record.durationS) && record.durationS > 0
        && record.scope === 'pinned-offline-record-structure-time-entities-and-speed-actions'
        && record.routeTrackingVerified === false && record.nativeAssetsVerified === false && record.physicalAccuracyVerified === false,
        '离线成功缺少有界产物范围和真实性声明')
      for (const key of ['csv','record']) {
        const evidence = record[key]
        need(object(evidence) && typeof evidence.sha256 === 'string' && SHA.test(evidence.sha256)
          && Number.isSafeInteger(evidence.bytes) && Number(evidence.bytes) > 0 && Number(evidence.bytes) <= 8 * 1024 * 1024,
          '离线成功缺少CSV或记录文件的摘要证据')
      }
    }
  }
  return structuredClone({ jobId: value.jobId, status: value.status, inputSha256: value.inputSha256,
    cleanupConfirmed: value.cleanupConfirmed, cancelRequested: value.cancelRequested, createdAt: value.createdAt,
    startedAt: value.startedAt, finishedAt: value.finishedAt, result, toolEvidence: value.toolEvidence }) as ExportJob
}
export async function submitExportJob(reference: ExportReference, expectedSha: string, signal?: AbortSignal) {
  need(SHA.test(expectedSha), '请先核验所选版本的标准摘要')
  const { response, envelope } = await json(BASE + '/esmini', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(submission(reference)) }, true, signal)
  try { need(response.status === 202, '离线提交未返回202受理回执'); return normalizeExportJob(envelope, expectedSha) }
  catch (cause) { throw new ExportFailure(cause instanceof Error ? cause.message : '离线提交回执不完整', true) }
}
async function jobRequest(jobId: string, expectedSha: string, cancel: boolean, signal?: AbortSignal) {
  need(UUID.test(jobId), '离线作业编号无效')
  const { response, envelope } = await json(JOBS + jobId + (cancel ? '/cancel' : ''), cancel ? { method: 'POST' } : undefined, cancel, signal)
  need(response.status === 200, '离线查询或取消回执状态无效')
  return normalizeExportJob(envelope, expectedSha, jobId)
}
interface ExportJobTarget { reference: ExportReference; xoscSha256: string; jobId: string | null; cancelAttempted: boolean }
/** Reuse the bounded session journal, so closing a dialog never forgets an uncertain POST. */
export function createExportJobSession(scope: string) {
  const state = authoringWriteState<ExportJobTarget>(scope), snapshot = shallowRef<ExportJob | null>(null)
  const clean = (job: ExportJob) => TERMINAL.includes(job.status) && job.cleanupConfirmed
  return { state, snapshot, blocked: () => writeBlocked(state),
    interrupt: () => interruptAuthoringWrite(state),
    async submit(reference: ExportReference, xoscSha256: string, signal?: AbortSignal) {
      need(SHA.test(xoscSha256), '请先核验所选版本的标准导出摘要')
      const generation = beginAuthoringWrite(state, { reference: exportReference(reference), xoscSha256, jobId: null, cancelAttempted: false })
      snapshot.value = null
      try {
        const job = await submitExportJob(reference, xoscSha256, signal)
        if (state.generation !== generation || state.phase !== 'pending' || signal?.aborted) return
        state.target!.jobId = job.jobId; snapshot.value = job
        finishAuthoringWrite(state, generation, clean(job) ? 'confirmed' : 'unknown', '作业已受理，只查询原编号直到完成并确认清理')
      } catch (cause) {
        finishAuthoringWrite(state, generation, cause instanceof ExportFailure && !cause.outcomeUnknown ? 'rejected' : 'unknown',
          cause instanceof Error ? cause.message : '离线作业提交未确认')
        throw cause
      }
    },
    async read(signal?: AbortSignal, cancel = false) {
      need(state.phase === 'unknown' && state.target?.jobId, '没有可只读核对的离线作业编号；未知提交禁止重发')
      const target = state.target
      if (cancel) { need(!target.cancelAttempted, '取消请求已发出或结果未确认，请只读查询原作业'); target.cancelAttempted = true }
      const generation = beginAuthoringCheck(state)
      try {
        const job = await jobRequest(target.jobId!, target.xoscSha256, cancel, signal)
        if (state.generation !== generation || String(state.phase) !== 'checking' || signal?.aborted) return
        snapshot.value = job
        finishAuthoringCheck(state, generation, clean(job), job.cleanupConfirmed ? '已确认作业结束及清理' : '作业仍未确认清理，只读查询原编号')
      } catch (cause) {
        finishAuthoringCheck(state, generation, false, cause instanceof Error ? cause.message : '作业查询未确认')
        throw cause
      }
    },
  }
}
export const exportJobSession = createExportJobSession('scene-export/esmini')

async function untilAbort<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  signal.throwIfAborted(); let abort!: () => void
  const interrupted = new Promise<never>((_, reject) => { abort = () => reject(signal.reason); signal.addEventListener('abort', abort, { once: true }) })
  try { return await Promise.race([promise, interrupted]) } finally { signal.removeEventListener('abort', abort) }
}
async function collect(response: Response, signal: AbortSignal): Promise<Uint8Array> {
  const length = response.headers.get('content-length'), reader = response.body?.getReader()
  need(reader, '导出包没有正文')
  const chunks: Uint8Array[] = []; let size = 0, complete = false
  const cancel = () => { void reader.cancel().catch(() => undefined) }
  signal.addEventListener('abort', cancel, { once: true })
  try {
    need(length === null || /^\d+$/.test(length) && Number(length) <= MAX_EXPORT_BUNDLE_BYTES, '导出包声明长度超限')
    while (true) {
      const part = await untilAbort(reader.read(), signal); signal.throwIfAborted()
      if (part.done) { complete = true; break }
      size += part.value.length; need(size <= MAX_EXPORT_BUNDLE_BYTES, '导出包超过有限字节上限'); chunks.push(part.value)
    }
  } finally { if (!complete) cancel(); signal.removeEventListener('abort', cancel); reader.releaseLock() }
  const bytes = new Uint8Array(size); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  return bytes
}
const crcTable = Uint32Array.from({ length: 256 }, (_, index) => { let c = index; for (let bit = 0; bit < 8; bit++) c = c & 1 ? 0xedb88320 ^ c >>> 1 : c >>> 1; return c >>> 0 })
function crc32(bytes: Uint8Array) { let crc = 0xffffffff; for (const byte of bytes) crc = crcTable[(crc ^ byte) & 255]! ^ crc >>> 8; return (crc ^ 0xffffffff) >>> 0 }
async function hash(bytes: Uint8Array) { return [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(value => value.toString(16).padStart(2, '0')).join('') }
/** The export service emits exactly three uncompressed files; reject every other ZIP dialect. */
export async function verifyExportZip(bytes: Uint8Array, reference: ExportReference, expectedSha: string, signal: AbortSignal) {
  need(bytes.length >= 22 && bytes.length <= MAX_EXPORT_BUNDLE_BYTES, '导出ZIP为空或超限')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), end = bytes.length - 22
  const u16 = (at: number) => view.getUint16(at, true), u32 = (at: number) => view.getUint32(at, true)
  need(u32(end) === 0x06054b50 && !u16(end + 4) && !u16(end + 6) && u16(end + 8) === 3 && u16(end + 10) === 3 && !u16(end + 20), '导出ZIP成员数、分卷或结尾无效')
  const start = u32(end + 16); need(start + u32(end + 12) === end, '导出ZIP目录越界或含附加数据')
  const members: Record<string, Uint8Array> = Object.create(null); let at = start, cursor = 0
  for (let index = 0; index < 3; index++) {
    signal.throwIfAborted(); need(at + 46 <= end && u32(at) === 0x02014b50, '导出ZIP目录不完整')
    const flags = u16(at + 8), nameLength = u16(at + 28), size = u32(at + 24), local = u32(at + 42), attributes = u32(at + 38)
    need(u16(at + 6) <= 20 && !(flags & ~0x800) && u16(at + 10) === 0 && u32(at + 20) === size
      && !u16(at + 30) && !u16(at + 32) && !u16(at + 34) && !(attributes & 0x10)
      && ((attributes >>> 16) & 0xf000) !== 0xa000 && at + 46 + nameLength <= end, '导出ZIP压缩、链接或扩展格式不符合契约')
    const name = new TextDecoder('utf-8', { fatal: true }).decode(bytes.subarray(at + 46, at + 46 + nameLength))
    need((name === 'scene.xosc' || name === 'manifest.json' || name === 'road.xodr')
      && !members[name] && size > 0 && size <= (name === 'manifest.json' ? MAX_MANIFEST : MAX_XML), '导出ZIP文件名、唯一性或长度无效')
    need(local === cursor && local + 30 <= start && u32(local) === 0x04034b50, '导出ZIP文件重叠、填充或本地头无效')
    const dataStart = local + 30 + nameLength
    need(u16(local + 4) === u16(at + 6) && u16(local + 6) === flags && !u16(local + 8)
      && u32(local + 14) === u32(at + 16) && u32(local + 18) === size && u32(local + 22) === size
      && u16(local + 26) === nameLength && !u16(local + 28) && dataStart + size <= start
      && bytes.subarray(local + 30, dataStart).every((value, i) => value === bytes[at + 46 + i]), '导出ZIP本地头与目录不符')
    const raw = bytes.subarray(dataStart, dataStart + size); need(crc32(raw) === u32(at + 16), '导出ZIP成员CRC不符')
    members[name] = raw; cursor = dataStart + size; at += 46 + nameLength
  }
  need(at === end && cursor === start && members['scene.xosc'] && members['manifest.json'], '导出ZIP存在未登记内容或缺件')
  const manifest: unknown = parseEditorJson(new TextDecoder('utf-8', { fatal: true }).decode(members['manifest.json']))
  need(object(manifest) && manifest.contract === EXPORT_CONTRACT && manifest.scenarioId === reference.scenarioId
    && manifest.scenarioVersionId === reference.scenarioVersionId && manifest.engineVerified === false
    && manifest.productionAccepted === false && object(manifest.members) && Object.keys(manifest.members).length === 2,
    '导出清单不属于所选精确版本或真实性标记无效')
  const actualNames = Object.keys(members).filter(name => name !== 'manifest.json')
  need(actualNames.includes('road.xodr'), '导出ZIP缺少权威道路原件')
  need(actualNames.every(name => Object.prototype.hasOwnProperty.call(manifest.members, name)), '导出清单成员不匹配')
  for (const name of actualNames) {
    signal.throwIfAborted(); const expected = manifest.members[name]
    need(typeof expected === 'string' && SHA.test(expected) && await hash(members[name]!) === expected, '导出包成员SHA与清单不符')
  }
  need(manifest.members['scene.xosc'] === expectedSha && await hash(members['scene.xosc']) === expectedSha, '导出包与已核验版本的XOSC摘要不符')
  const road = actualNames.find(name => name.endsWith('.xodr'))!
  need(manifest.roadSha256 === manifest.members[road], '道路原件SHA与导出清单不符')
  signal.throwIfAborted(); return manifest
}
export async function downloadExportBundle(reference: ExportReference, expectedSha: string, signal?: AbortSignal) {
  const target = exportReference(reference); need(SHA.test(expectedSha), '请先核验所选版本标准摘要')
  const controller = new AbortController(), abort = () => controller.abort(signal?.reason)
  if (signal?.aborted) abort(); else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(() => controller.abort(new DOMException('导出下载总时限已到', 'TimeoutError')), TIMEOUT)
  try {
    controller.signal.throwIfAborted()
    const pending = fetch(BASE + '/bundle', { method: 'POST', credentials: 'same-origin', redirect: 'error', signal: controller.signal,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(submission(target)) })
    void pending.then(response => { if (controller.signal.aborted && !response.body?.locked) void response.body?.cancel().catch(() => undefined) }, () => undefined)
    const response = await untilAbort(pending, controller.signal)
    if (!response.ok) {
      const bytes = await collect(response, controller.signal)
      reject(response, parseEditorJson(new TextDecoder('utf-8', { fatal: true }).decode(bytes)))
    }
    if (response.status !== 200 || response.headers.get('content-type')?.split(';')[0].trim() !== 'application/zip'
      || ![null, 'identity'].includes(response.headers.get('content-encoding')) || response.headers.get('x-scene-export') !== EXPORT_CONTRACT
      || response.headers.get('x-scene-xosc-sha256') !== expectedSha
      || !/^attachment(?:;|$)/i.test(response.headers.get('content-disposition') ?? '')) {
      void response.body?.cancel().catch(() => undefined); throw new ExportFailure('导出包类型、附件或版本摘要回执无效')
    }
    const bytes = await collect(response, controller.signal)
    const manifest = await verifyExportZip(bytes, target, expectedSha, controller.signal)
    return { bytes, manifest }
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}
