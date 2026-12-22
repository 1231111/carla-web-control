/** Scene library boundary. The platform owns persistence and normalization. */
import type { SceneDocument } from './sceneComposer'

const BASE = '/api/v1/scene-editor/documents'
const CONTRACT = 'aw-hil.scene-document/1'
const ID = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/
const SHA = /^[0-9a-f]{64}$/
const LIMIT = 5 * 1024 * 1024
const TIMEOUT_MS = 20_000

export interface ValidatedComposerDocument { contract: typeof CONTRACT; sha256: string; document: SceneDocument }
export interface ComposerRecord extends ValidatedComposerDocument {
  scenarioId: string; versionId: string | null; version: string | null
  readOnly: boolean; engineVerified: false; storageVerified?: true; lastPublishedVersionId?: string
}
export interface ComposerSceneSummary { id: string; name: string; updatedAt: string | null; currentVersionId: string | null }
export interface ComposerVersionSummary { id: string; scenarioId: string; version: string; sha256: string; createdAt: string | null }
export class ComposerFailure extends Error {
  constructor(message: string, public status = 0, public outcomeUnknown = false,
    public scenarioId?: string, public versionId?: string, public expected?: ValidatedComposerDocument) {
    super(message); this.name = 'ComposerFailure'
  }
}
const object = (value: unknown): value is Record<string, any> => !!value && typeof value === 'object' && !Array.isArray(value)
const copy = <T>(value: T): T => JSON.parse(JSON.stringify(value))
function assert(value: unknown, message: string): asserts value { if (!value) throw new ComposerFailure(message) }
function identifier(value: unknown, where: string): string { assert(typeof value === 'string' && ID.test(value), `${where}无效`); return value }

/** Comparable JSON, independent of object key order; no render objects or hashes. */
export function comparableDocument(value: unknown): string {
  function plain(input: unknown): unknown {
    if (input === null || typeof input === 'string' || typeof input === 'boolean') return input
    if (typeof input === 'number') { assert(Number.isFinite(input), '文档含非有限数字'); return Object.is(input, -0) ? 0 : input }
    if (Array.isArray(input)) return input.map(item => { assert(item !== undefined, '文档数组含缺失项'); return plain(item) })
    assert(object(input) && (Object.getPrototypeOf(input) === Object.prototype || Object.getPrototypeOf(input) === null), '文档必须为普通 JSON 数据')
    return Object.fromEntries(Object.keys(input).sort().filter(key => input[key] !== undefined).map(key => [key, plain(input[key])]))
  }
  return JSON.stringify(plain(value))
}

export function createComposerApi(fetcher: typeof fetch = (...args) => fetch(...args)) {
  async function request(path: string, payload?: unknown, signal?: AbortSignal, method?: string, writing = false): Promise<any> {
    let sent = false
    try {
      const body = payload === undefined ? undefined : JSON.stringify(payload)
      assert(body === undefined || new TextEncoder().encode(body).length <= 4 * 1024 * 1024, '场景请求超过 4 MiB')
      const combined = AbortSignal.any([...(signal ? [signal] : []), AbortSignal.timeout(TIMEOUT_MS)])
      combined.throwIfAborted()
      sent = writing
      const response = await fetcher(path, { method: method || (body === undefined ? 'GET' : 'POST'),
        credentials: 'same-origin', redirect: 'error', signal: combined,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' }, body })
      assert(response.headers.get('content-type')?.split(';')[0] === 'application/json', '场景服务回执类型无效')
      const declared = response.headers.get('content-length')
      assert(declared === null || /^\d+$/.test(declared) && Number(declared) <= LIMIT, '场景服务回执超过约定大小')
      assert(response.body, '场景服务未返回回执')
      const reader = response.body.getReader(), chunks: Uint8Array[] = []
      let size = 0
      try {
        while (true) {
          combined.throwIfAborted()
          const part = await reader.read()
          if (part.done) break
          size += part.value.byteLength
          assert(size <= LIMIT, '场景服务回执超过 5 MiB')
          chunks.push(part.value)
        }
      } finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
      const raw = new Uint8Array(size); let offset = 0
      for (const chunk of chunks) { raw.set(chunk, offset); offset += chunk.byteLength }
      const envelope = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(raw))
      assert(object(envelope) && Number.isInteger(envelope.code), '场景服务 JSON 回执无效')
      if (!response.ok || envelope.code !== 0) {
        const identityRejected = envelope.contract === 'aw-hil.scene-editor-session/1' && envelope.code === response.status && response.status >= 400 && envelope.outcomeUnknown === false
        const known = identityRejected || response.status >= 400 && response.status < 500 && response.status !== 408 && envelope.outcomeUnknown === false
        const details = Array.isArray(envelope.issues) ? envelope.issues.map((issue: any) => `${issue.field || ''}：${issue.message || ''}`).join('；') : ''
        throw new ComposerFailure((envelope.message || `场景请求失败（${response.status}）`) + (details ? `。${details}` : ''),
          response.status, writing && !known)
      }
      assert(object(envelope.data), '场景成功回执缺少数据')
      return envelope.data
    } catch (error) {
      if (error instanceof ComposerFailure) {
        if (writing && sent && error.status === 0) error.outcomeUnknown = true
        throw error
      }
      throw new ComposerFailure(signal?.aborted ? '场景请求已取消' : '场景服务不可达、超时或回执无效', 0, writing && sent)
    }
  }

  function envelope(value: unknown): ValidatedComposerDocument {
    assert(object(value) && value.contract === CONTRACT && typeof value.sha256 === 'string' && SHA.test(value.sha256)
      && object(value.document) && value.document.schemaVersion === CONTRACT, '场景文档版本、摘要或规范文档缺失')
    return { contract: CONTRACT, sha256: value.sha256, document: copy(value.document) as SceneDocument }
  }
  async function validate(document: unknown, signal?: AbortSignal): Promise<ValidatedComposerDocument> {
    comparableDocument(document)
    return envelope(await request(BASE + '/validate', document, signal))
  }
  async function record(data: unknown, scenarioId: string, versionId: string | null, signal?: AbortSignal): Promise<ComposerRecord> {
    assert(object(data), '场景读回数据缺失')
    assert(data.scenarioId === scenarioId && data.versionId === versionId && data.readOnly === (versionId !== null)
      && data.engineVerified === false, '场景读回身份、版本或只读标识不符')
    if (versionId !== null) assert(typeof data.version === 'string' && /^v[1-9][0-9]*$/.test(data.version), '历史版本编号不完整')
    const declared = envelope(data), normalized = await validate(declared.document, signal)
    assert(normalized.sha256 === declared.sha256 && comparableDocument(normalized.document) === comparableDocument(declared.document),
      '场景读回摘要或规范字段不一致')
    return { ...declared, scenarioId, versionId, version: typeof data.version === 'string' ? data.version : null,
      readOnly: versionId !== null, engineVerified: false }
  }
  async function read(scenarioId: string, versionId: string | null = null, signal?: AbortSignal): Promise<ComposerRecord> {
    identifier(scenarioId, '场景编号'); if (versionId !== null) identifier(versionId, '场景版本编号')
    return record(await request(BASE + '/' + encodeURIComponent(scenarioId) + (versionId ? '/versions/' + encodeURIComponent(versionId) : ''), undefined, signal), scenarioId, versionId, signal)
  }
  async function write(kind: 'create' | 'update' | 'publish', document: unknown, scenarioId?: string, baseSha256?: string, signal?: AbortSignal): Promise<ComposerRecord> {
    if (kind !== 'create') { identifier(scenarioId, '场景编号'); assert(typeof baseSha256 === 'string' && SHA.test(baseSha256), '缺少草稿基线摘要') }
    let expected: ValidatedComposerDocument
    if (kind === 'publish') {
      const draft = await read(scenarioId!, null, signal)
      assert(draft.sha256 === baseSha256, '主平台草稿已变化，请重新核对后发布')
      expected = draft
    } else expected = await validate(document, signal)
    let accepted = false, returnedId = scenarioId, returnedVersion: string | undefined
    try {
      const path = BASE + (scenarioId ? '/' + encodeURIComponent(scenarioId) : '') + (kind === 'publish' ? '/versions' : '')
      const payload = kind === 'publish' ? { baseSha256 } : { document: expected.document, ...(kind === 'update' ? { baseSha256 } : {}) }
      const data = await request(path, payload, signal, kind === 'update' ? 'PUT' : 'POST', true)
      accepted = true
      returnedId = identifier(data.scenarioId, '保存回执场景编号')
      assert(scenarioId === undefined || returnedId === scenarioId, '保存回执场景编号不符')
      returnedVersion = data.versionId === null ? undefined : identifier(data.versionId, '保存回执版本编号')
      assert(data.storageVerified === true && (kind === 'update' ? data.versionId === null : !!returnedVersion), '主平台尚未确认场景写入')
      const receipt = await record(data, returnedId, returnedVersion || null, signal)
      assert(receipt.sha256 === expected.sha256 && comparableDocument(receipt.document) === comparableDocument(expected.document), '写入回执与提交场景不一致')
      const back = await read(returnedId, returnedVersion || null, signal)
      assert(back.sha256 === expected.sha256 && comparableDocument(back.document) === comparableDocument(expected.document), '主平台独立读回与写入目标不一致')
      if (kind === 'create') {
        const draft = await read(returnedId, null, signal)
        assert(draft.sha256 === expected.sha256 && comparableDocument(draft.document) === comparableDocument(expected.document), '首建后的当前草稿与首版不一致')
        return { ...draft, storageVerified: true, lastPublishedVersionId: returnedVersion }
      }
      return { ...back, storageVerified: true, ...(kind === 'publish' ? { lastPublishedVersionId: returnedVersion } : {}) }
    } catch (error) {
      const failure = error instanceof ComposerFailure ? error : new ComposerFailure('保存场景未确认', 0, true)
      if (accepted) failure.outcomeUnknown = true
      failure.scenarioId = returnedId; failure.versionId = returnedVersion; failure.expected = expected
      throw failure
    }
  }
  async function listScenes(signal?: AbortSignal): Promise<ComposerSceneSummary[]> {
    const data = await request('/api/v1/scenarios', undefined, signal)
    assert(Array.isArray(data.scenarios), '场景库列表回执无效')
    const rows: ComposerSceneSummary[] = []
    for (const row of data.scenarios) {
      if (!object(row) || row.snapshot?.metadata?.source !== 'scene-editor-document/1') continue
      identifier(row.id, '场景列表编号'); assert(typeof row.name === 'string' && row.name.trim(), '场景列表名称缺失')
      envelope(row.snapshot.metadata.authoringDocument)
      rows.push({ id: row.id, name: row.name, updatedAt: typeof row.updatedAt === 'string' ? row.updatedAt : null,
        currentVersionId: row.currentVersionId == null ? null : identifier(row.currentVersionId, '当前版本编号') })
    }
    assert(new Set(rows.map(row => row.id)).size === rows.length, '场景库编号重复')
    return rows
  }
  async function listVersions(scenarioId: string, signal?: AbortSignal): Promise<ComposerVersionSummary[]> {
    identifier(scenarioId, '场景编号')
    const data = await request('/api/v1/scenarios/' + encodeURIComponent(scenarioId) + '/versions', undefined, signal)
    assert(Array.isArray(data.versions), '场景版本列表回执无效')
    const rows = data.versions.map((row: unknown) => {
      assert(object(row) && row.scenarioId === scenarioId && typeof row.version === 'string' && /^v[1-9][0-9]*$/.test(row.version), '历史版本身份不符')
      const doc = envelope(row.snapshot?.metadata?.authoringDocument)
      return { id: identifier(row.id, '版本编号'), scenarioId, version: row.version, sha256: doc.sha256,
        createdAt: typeof row.createdAt === 'string' ? row.createdAt : null }
    })
    assert(new Set(rows.map((row: ComposerVersionSummary) => row.id)).size === rows.length, '历史版本编号重复')
    return rows
  }
  return { validate, read, listScenes, listVersions,
    create: (document: unknown, signal?: AbortSignal) => write('create', document, undefined, undefined, signal),
    update: (scenarioId: string, document: unknown, baseSha256: string, signal?: AbortSignal) => write('update', document, scenarioId, baseSha256, signal),
    publish: (scenarioId: string, baseSha256: string, signal?: AbortSignal) => write('publish', undefined, scenarioId, baseSha256, signal) }
}
export type ComposerApi = ReturnType<typeof createComposerApi>
export const readDocument = (id: string, signal?: AbortSignal) => createComposerApi().read(id, null, signal)
export const postDocument = (document: SceneDocument, signal?: AbortSignal) => createComposerApi().create(document, signal)
