/** Sole-platform document sessions. One deadline, no retries, frozen target readback. */
import { acknowledgeComposerSave, installComposerDocument, installReadOnlySource, snapshot,
  type ComposerState, type MigrationDraft, type MigrationActorDraft } from './sceneComposer'
import { SCENE_CONTRACT, cloneSceneValue, isSceneRecord, normalizeEnvironment, normalizePoint, normalizeSceneDocument, sameSceneValue,
  type JsonValue, type SceneDocument, type ScenePose } from './sceneDocument'

const BASE = '/api/v1/scene-editor/documents', MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
const MAX_RECEIPT_BYTES = 12 * 1024 * 1024, TOTAL_TIMEOUT_MS = 15_000
export class SceneDocumentFailure extends Error {
  constructor(message: string, public outcomeUnknown = false, public status = 0, public superseded = false) { super(message); this.name = 'SceneDocumentFailure' }
}
export interface SceneDocumentReceipt {
  document: SceneDocument; sha256: string; scenarioId: string; versionId: string | null; version: string | number
  readOnly: boolean; storageVerified?: boolean; engineVerified: false; warnings: string[]
}
export type ComposerDocumentRead = { kind: 'authored'; receipt: SceneDocumentReceipt } | {
  kind: 'legacy' | 'native'; scenarioId: string; versionId: string | null; originalSnapshot: JsonValue
  warnings: string[]; migrationDraft?: MigrationDraft
}
export interface ComposerSceneSummary {
  id: string; name: string; version: number; currentVersionId: string | null; map: JsonValue; status: string; updatedAt: string
  sourceKind: 'authored' | 'legacy' | 'native'
}
export interface ComposerVersionSummary { id: string; scenarioId: string; version: string; createdAt: string }
export interface ScenePage { scenarios: ComposerSceneSummary[]; total: number; offset: number; limit: number }
const digest = (value: unknown): value is string => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)
function id(value: unknown): string { if (typeof value !== 'string' || !/^[\w-](?:[\w.-]{0,126}[\w-])?$/u.test(value)) throw new SceneDocumentFailure('场景或版本编号无效'); return value }
function string(value: unknown, label: string): string { if (typeof value !== 'string') throw new SceneDocumentFailure(label + '缺失或类型无效'); return value }
function jsonValue(value: unknown, depth = 0): JsonValue {
  if (depth > 64) throw new SceneDocumentFailure('场景回执嵌套过深')
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return value
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (Array.isArray(value)) return value.map(item => jsonValue(item, depth + 1))
  if (isSceneRecord(value)) return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, jsonValue(item, depth + 1)]))
  throw new SceneDocumentFailure('场景回执含非法JSON值')
}
function warnings(value: unknown): string[] {
  if (!Array.isArray(value) || value.some(item => typeof item !== 'string')) throw new SceneDocumentFailure('档案警告字段不完整')
  return [...value] as string[]
}
function strictJson(text: string): unknown {
  const value: unknown = JSON.parse(text)
  const stack: { object: boolean; key: boolean; names: Set<string> }[] = []
  for (let i = 0; i < text.length; i++) {
    const token = text[i]
    if (token === '"') {
      const start = i++
      while (i < text.length && text[i] !== '"') { if (text[i] === '\\') i++; i++ }
      const top = stack.at(-1)
      if (top?.object && top.key) {
        const name: unknown = JSON.parse(text.slice(start, i + 1))
        if (typeof name !== 'string' || top.names.has(name)) throw new SceneDocumentFailure('场景回执含重复JSON字段')
        top.names.add(name); top.key = false
      }
    } else if (token === '{' || token === '[') stack.push({ object: token === '{', key: token === '{', names: new Set() })
    else if (token === '}' || token === ']') stack.pop()
    else if (token === ',' && stack.at(-1)?.object) stack[stack.length - 1]!.key = true
  }
  jsonValue(value) // Full-tree depth and finite-number check, including unused fields.
  return value
}
interface Operation { signal: AbortSignal; attempted: boolean; close: () => void }
function operation(signal?: AbortSignal): Operation {
  const controller = new AbortController(), abort = () => controller.abort(signal?.reason)
  if (signal?.aborted) abort(); else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(() => controller.abort(new DOMException('场景请求总时限已到', 'TimeoutError')), TOTAL_TIMEOUT_MS)
  return { signal: controller.signal, attempted: false, close: () => { clearTimeout(timer); signal?.removeEventListener('abort', abort) } }
}
async function bounded(response: Response, signal: AbortSignal) {
  const reader = response.body?.getReader()
  if (!reader) throw new SceneDocumentFailure('场景服务未提供响应体')
  const chunks: Uint8Array[] = []; let size = 0
  const abort = () => { void reader.cancel().catch(() => undefined) }
  signal.addEventListener('abort', abort, { once: true })
  try {
    while (true) {
      if (signal.aborted) throw new SceneDocumentFailure('场景请求已取消或超时')
      const chunk = await reader.read()
      if (signal.aborted) throw new SceneDocumentFailure('场景请求已取消或超时')
      if (chunk.done) break
      size += chunk.value.length
      if (size > MAX_RECEIPT_BYTES) { await reader.cancel(); throw new SceneDocumentFailure('场景回执超过12 MiB') }
      chunks.push(chunk.value)
    }
  } finally { signal.removeEventListener('abort', abort); reader.releaseLock() }
  const bytes = new Uint8Array(size); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  return bytes
}
async function call(op: Operation, path: string, method = 'GET', body?: unknown) {
  if (op.signal.aborted) throw new SceneDocumentFailure('场景请求已取消或超时', op.attempted)
  const raw = body === undefined ? undefined : JSON.stringify(body)
  if (raw !== undefined && new TextEncoder().encode(raw).length > MAX_DOCUMENT_BYTES) throw new SceneDocumentFailure('制作文档超过4 MiB')
  const writing = method !== 'GET'
  // /validate is stateless; interruption before a write has a definite outcome.
  if (writing && path !== BASE + '/validate') op.attempted = true
  let response: Response
  try { response = await fetch(path, { method, credentials: 'same-origin', redirect: 'error', signal: op.signal,
    ...(raw === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: raw }) }) }
  catch { throw new SceneDocumentFailure(op.attempted ? '场景写入结果未知，请核对主平台，禁止自动重发' : '场景服务不可达或请求超时', op.attempted) }
  let envelope: unknown
  try {
    if (response.headers.get('content-type')?.split(';')[0].trim() !== 'application/json'
        || !['identity', null].includes(response.headers.get('content-encoding'))) throw new Error('响应类型不符')
    envelope = strictJson(new TextDecoder('utf-8', { fatal: true }).decode(await bounded(response, op.signal)))
  } catch { throw new SceneDocumentFailure('场景回执不完整或超限，请核对主平台', op.attempted) }
  if (!isSceneRecord(envelope) || typeof envelope.code !== 'number' || !Number.isInteger(envelope.code)) throw new SceneDocumentFailure('场景回执信封无效', op.attempted)
  if (!response.ok || envelope.code !== 0) {
    const definite = response.status >= 400 && response.status < 500 && envelope.code === response.status && envelope.outcomeUnknown === false
    const unknown = op.attempted && !definite
    throw new SceneDocumentFailure(typeof envelope.message === 'string' ? envelope.message : '场景服务拒绝请求', unknown, response.status)
  }
  if (!isSceneRecord(envelope.data)) throw new SceneDocumentFailure('场景回执缺少数据', op.attempted)
  return envelope.data
}
function envelope(value: Record<string, unknown>): { document: SceneDocument; sha256: string } {
  if (value.contract !== SCENE_CONTRACT || !digest(value.sha256)) throw new SceneDocumentFailure('场景标准化契约或摘要无效')
  const document = normalizeSceneDocument(value.document)
  if (!sameSceneValue(document, value.document)) throw new SceneDocumentFailure('场景回执并非完整标准化文档')
  return { document, sha256: value.sha256 }
}
function receipt(value: Record<string, unknown>, scenarioId: string, versionId: string | null): SceneDocumentReceipt {
  const target = envelope(value)
  if (value.scenarioId !== scenarioId || value.versionId !== versionId || value.engineVerified !== false
      || typeof value.readOnly !== 'boolean' || value.readOnly !== (versionId !== null)
      || !(typeof value.version === 'number' && Number.isInteger(value.version) && value.version >= 1 || typeof value.version === 'string' && /^v[1-9]\d*$/.test(value.version)))
    throw new SceneDocumentFailure('场景或精确版本读回身份无效')
  return { ...target, scenarioId, versionId, version: value.version, readOnly: value.readOnly, engineVerified: false,
    warnings: warnings(value.warnings), ...(value.storageVerified === true ? { storageVerified: true } : {}) }
}
function migration(value: unknown): MigrationDraft {
  if (!isSceneRecord(value) || !Array.isArray(value.actors) || !isSceneRecord(value.provenance)) throw new SceneDocumentFailure('历史解析草稿缺少完整对象及来源')
  const actors: MigrationActorDraft[] = value.actors.map(item => {
    if (!isSceneRecord(item) || !['ego', 'traffic', 'static'].includes(String(item.role)) || !isSceneRecord(item.pose)) throw new SceneDocumentFailure('历史对象身份或位姿不完整')
    const pose: ScenePose = { ...normalizePoint({ x: item.pose.x, y: item.pose.y, z: item.pose.z }), yawDeg: Number(item.pose.yawDeg) }
    if (typeof item.pose.yawDeg !== 'number' || !Number.isFinite(pose.yawDeg) || typeof item.speedMps !== 'number' || !Number.isFinite(item.speedMps) || !Array.isArray(item.route)) throw new SceneDocumentFailure('历史对象位姿、速度或路线非法')
    return { id: string(item.id, '对象编号'), role: item.role as MigrationActorDraft['role'],
      ...(typeof item.name === 'string' ? { name: item.name } : {}),
      ...(typeof item.kind === 'string' && ['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle'].includes(item.kind) ? { kind: item.kind as MigrationActorDraft['kind'] } : {}),
      ...(typeof item.blueprintId === 'string' ? { blueprintId: item.blueprintId } : {}), pose, speedMps: item.speedMps,
      route: item.route.map(point => normalizePoint(point)), behaviors: [], behaviorsResolved: false,
      legacyBehavior: jsonValue(item.legacyBehavior ?? null), legacyTrigger: jsonValue(item.legacyTrigger ?? null) }
  })
  let environment: MigrationDraft['environment']
  try { environment = normalizeEnvironment(value.environment) } catch { /* Keep invalid source in originalSnapshot for explicit review. */ }
  const provenance: MigrationDraft['provenance'] = { source: string(value.provenance.source, '迁移来源') }
  if (digest(value.provenance.sourceSha256)) provenance.sourceSha256 = value.provenance.sourceSha256
  return { actors, provenance, sourceRoad: jsonValue(value.road ?? null), ...(typeof value.name === 'string' ? { name: value.name } : {}),
    ...(typeof value.description === 'string' ? { description: value.description } : {}), ...(environment ? { environment } : {}),
    ...(typeof value.durationS === 'number' && Number.isFinite(value.durationS) ? { durationS: value.durationS } : {}) }
}
async function read(op: Operation, scenarioId: string, versionId?: string): Promise<ComposerDocumentRead> {
  const sid = id(scenarioId), vid = versionId === undefined ? null : id(versionId)
  const data = await call(op, `${BASE}/${encodeURIComponent(sid)}${vid === null ? '' : '/versions/' + encodeURIComponent(vid)}`)
  if ('document' in data) return { kind: 'authored', receipt: receipt(data, sid, vid) }
  if (data.readOnly !== true || !['legacy', 'native'].includes(String(data.source)) || data.scenarioId !== sid || data.versionId !== vid || data.engineVerified !== false)
    throw new SceneDocumentFailure('只读历史来源或身份未确认')
  const kind = data.source as 'legacy' | 'native'
  return { kind, scenarioId: sid, versionId: vid, originalSnapshot: jsonValue(data.originalSnapshot), warnings: warnings(data.warnings),
    ...(kind === 'legacy' ? { migrationDraft: migration(data.draft) } : {}) }
}
export async function readDocument(scenarioId: string, signal?: AbortSignal, versionId?: string) {
  const op = operation(signal)
  try {
    const result = await read(op, scenarioId, versionId)
    if (result.kind === 'authored') return result.receipt
    throw new SceneDocumentFailure('旧或原生档案请通过只读会话打开并显式解析，不可冒充完整制作文档')
  } finally { op.close() }
}
async function validatedTarget(op: Operation, document: SceneDocument) {
  const submitted = normalizeSceneDocument(cloneSceneValue(document))
  const canonical = envelope(await call(op, BASE + '/validate', 'POST', submitted))
  if (!sameSceneValue(submitted, canonical.document)) throw new SceneDocumentFailure('校验服务标准化目标与提交文档不同，禁止写入')
  return { document: cloneSceneValue(canonical.document), sha256: canonical.sha256 }
}
async function write(op: Operation, document: SceneDocument, targetSession?: { scenarioId: string; baseSha256: string }, publish = false) {
  const target = await validatedTarget(op, document)
  const path = targetSession ? `${BASE}/${encodeURIComponent(id(targetSession.scenarioId))}${publish ? '/versions' : ''}` : BASE
  const data = await call(op, path, targetSession && !publish ? 'PUT' : 'POST', publish ? { baseSha256: targetSession?.baseSha256 }
    : { document: target.document, ...(targetSession ? { baseSha256: targetSession.baseSha256 } : {}) })
  try {
    if (data.storageVerified !== true) throw new Error('存储未确认')
    const sid = id(data.scenarioId), vid = data.versionId === null ? null : id(data.versionId)
    if (targetSession && sid !== targetSession.scenarioId || targetSession && !publish && vid !== null || (!targetSession || publish) && vid === null)
      throw new Error('写入身份或版本类型不符')
    const saved = receipt(data, sid, vid)
    if (saved.sha256 !== target.sha256 || !sameSceneValue(saved.document, target.document)) throw new Error('写入目标不符')
    const independent = await read(op, sid, vid ?? undefined)
    if (independent.kind !== 'authored' || independent.receipt.sha256 !== target.sha256 || !sameSceneValue(independent.receipt.document, target.document)) throw new Error('独立读回不符')
    return saved
  } catch (cause) {
    if (cause instanceof SceneDocumentFailure && cause.outcomeUnknown) throw cause
    throw new SceneDocumentFailure('写入后的身份、文档或独立读回未匹配冻结目标，结果未知，禁止自动重发', true)
  }
}
export async function postDocument(document: SceneDocument, signal?: AbortSignal) {
  const op = operation(signal)
  try { return await write(op, document) } finally { op.close() }
}
const generations = new WeakMap<ComposerState, { generation: number; controller: AbortController }>()
function stateOperation(state: ComposerState, signal?: AbortSignal) {
  const previous = generations.get(state); previous?.controller.abort()
  const controller = new AbortController(), generation = (previous?.generation || 0) + 1
  generations.set(state, { generation, controller })
  const abort = () => controller.abort(signal?.reason)
  if (signal?.aborted) abort(); else signal?.addEventListener('abort', abort, { once: true })
  const op = operation(controller.signal)
  const session = state.session
  return { op, current: () => generations.get(state)?.generation === generation && state.session === session,
    close: () => { op.close(); signal?.removeEventListener('abort', abort) } }
}
export async function loadComposerDocument(state: ComposerState, scenarioId: string, options: { versionId?: string; signal?: AbortSignal } = {}) {
  if (['saving', 'validating'].includes(state.session.status)) throw new SceneDocumentFailure('当前写入尚未确认，不能切换场景')
  const task = stateOperation(state, options.signal), revision = state.revision; state.session.status = 'loading'
  try {
    const result = await read(task.op, scenarioId, options.versionId)
    if (!task.current() || state.revision !== revision) throw new SceneDocumentFailure('场景读取已被新的选择或本地编辑取代', false, 0, true)
    if (result.kind === 'authored') {
      const value = result.receipt
      installComposerDocument(state, value.document, { mode: value.readOnly ? 'history' : 'draft', readOnly: value.readOnly,
        status: 'idle', scenarioId: value.scenarioId, ...(value.versionId ? { versionId: value.versionId } : {}), baseSha256: value.sha256, warnings: value.warnings, dirty: false })
    } else installReadOnlySource(state, { mode: result.kind, readOnly: true, status: 'idle', scenarioId: result.scenarioId,
      ...(result.versionId ? { versionId: result.versionId } : {}), warnings: result.warnings, originalSnapshot: result.originalSnapshot,
      ...(result.migrationDraft ? { migrationDraft: result.migrationDraft } : {}), dirty: false })
    return result
  } catch (cause) { if (task.current()) state.session.status = 'error'; throw cause } finally { task.close() }
}
async function saveState(state: ComposerState, options: { signal?: AbortSignal }, asNew: boolean, publish: boolean) {
  if (state.session.readOnly && !asNew) throw new SceneDocumentFailure('历史档案只读，请显式另存为新场景')
  if (['validating', 'saving', 'loading'].includes(state.session.status)) throw new SceneDocumentFailure('当前场景请求尚未结束')
  if (state.session.status === 'unknown') throw new SceneDocumentFailure('上次写入结果未知，请先核对主平台，禁止自动重发', true)
  const document = snapshot(state), session = cloneSceneValue(state.session)
  if (publish && session.dirty) throw new SceneDocumentFailure('当前草稿有未保存修改，请先保存再发布')
  const existing = !asNew && session.mode === 'draft' ? { scenarioId: id(session.scenarioId), baseSha256: session.baseSha256 || '' } : undefined
  if (existing && !digest(existing.baseSha256)) throw new SceneDocumentFailure('当前草稿缺少有效基线摘要')
  if (publish && !existing) throw new SceneDocumentFailure('仅已保存的当前草稿可发布')
  const task = stateOperation(state, options.signal); state.session.status = 'validating'
  try {
    state.session.status = 'saving'
    const saved = await write(task.op, document, existing, publish)
    if (!task.current()) throw new SceneDocumentFailure('写入回执已被其他会话取代，请核对主平台', true, 0, true)
    acknowledgeComposerSave(state, saved.document, saved.scenarioId, saved.sha256)
    return saved
  } catch (cause) {
    if (task.current()) state.session.status = cause instanceof SceneDocumentFailure && cause.outcomeUnknown ? 'unknown'
      : cause instanceof SceneDocumentFailure && [409, 412, 428].includes(cause.status) ? 'conflict' : 'error'
    throw cause
  } finally { task.close() }
}
export function saveComposerDocument(state: ComposerState, options: { signal?: AbortSignal } = {}) { return saveState(state, options, false, false) }
export async function saveComposerAsNew(state: ComposerState, options: { signal?: AbortSignal } = {}) {
  if (state.session.mode === 'legacy' || state.session.mode === 'native' || state.session.mode === 'migration') throw new SceneDocumentFailure('请先完成所有旧字段解析，禁止用默认值另存')
  return saveState(state, options, true, false)
}
export function publishComposerDocument(state: ComposerState, options: { signal?: AbortSignal } = {}) { return saveState(state, options, false, true) }
export async function listComposerScenes(options: { offset?: number; limit?: number; signal?: AbortSignal } = {}): Promise<ScenePage> {
  const offset = options.offset ?? 0, limit = options.limit ?? 50
  if (!Number.isInteger(offset) || offset < 0 || !Number.isInteger(limit) || limit < 1 || limit > 100) throw new SceneDocumentFailure('场景分页范围无效')
  const op = operation(options.signal)
  try {
    const data = await call(op, `/api/v1/scenarios?summary=true&offset=${offset}&limit=${limit}`)
    if (!Array.isArray(data.scenarios) || data.scenarios.length > limit || data.offset !== offset || data.limit !== limit || typeof data.total !== 'number' || !Number.isInteger(data.total) || data.total < data.scenarios.length) throw new SceneDocumentFailure('场景分页回执无效')
    const scenarios = data.scenarios.map((item): ComposerSceneSummary => {
      if (!isSceneRecord(item) || !['authored', 'legacy', 'native'].includes(String(item.sourceKind)) || typeof item.version !== 'number' || !Number.isInteger(item.version) || item.version < 1) throw new SceneDocumentFailure('场景摘要类型或版本无效')
      return { id: id(item.id), name: string(item.name, '场景名'), version: item.version, currentVersionId: item.currentVersionId === null ? null : id(item.currentVersionId),
        map: jsonValue(item.map), status: string(item.status, '状态'), updatedAt: string(item.updatedAt, '更新时间'), sourceKind: item.sourceKind as ComposerSceneSummary['sourceKind'] }
    })
    return { scenarios, total: data.total, offset, limit }
  } finally { op.close() }
}
export async function listComposerVersions(scenarioId: string, options: { signal?: AbortSignal } = {}): Promise<ComposerVersionSummary[]> {
  const sid = id(scenarioId), op = operation(options.signal)
  try {
    const data = await call(op, `/api/v1/scenarios/${encodeURIComponent(sid)}/versions?summary=true`)
    if (!Array.isArray(data.versions) || typeof data.total !== 'number' || !Number.isInteger(data.total) || data.total !== data.versions.length) throw new SceneDocumentFailure('场景版本目录无效')
    const seen = new Set<string>()
    return data.versions.map(item => {
      if (!isSceneRecord(item) || item.scenarioId !== sid || typeof item.version !== 'string' || !/^v[1-9]\d*$/.test(item.version)) throw new SceneDocumentFailure('历史版本身份无效')
      const versionId = id(item.id)
      if (seen.has(versionId)) throw new SceneDocumentFailure('历史版本编号重复')
      seen.add(versionId)
      return { id: versionId, scenarioId: sid, version: item.version, createdAt: string(item.createdAt, '版本时间') }
    })
  } finally { op.close() }
}
