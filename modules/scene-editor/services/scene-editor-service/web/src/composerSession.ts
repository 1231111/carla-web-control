/** One editable scene, its optimistic base, immutable versions and pending writes. */
import { reactive } from 'vue'
import { comparableDocument, ComposerFailure, createComposerApi, type ComposerApi,
  type ComposerRecord, type ComposerSceneSummary, type ComposerVersionSummary,
  type ValidatedComposerDocument } from './composerApi'
import type { SceneDocument } from './sceneComposer'

interface SessionOptions {
  capture: () => unknown
  /** Plain incomplete draft for dirty detection before road/ego exist. */
  captureDraft?: () => unknown
  restore: (document: SceneDocument, record: ComposerRecord, signal: AbortSignal) => void | Promise<void>
  api?: ComposerApi
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null
}
interface PendingWrite {
  kind: 'create' | 'update' | 'publish'; scenarioId?: string; versionId?: string
  expected?: ValidatedComposerDocument
}
const PENDING_KEY = 'aw-hil.scene-composer.pending-write/1'
const PENDING_LIMIT = 4 * 1024 * 1024 + 64 * 1024
export function createComposerSession(options: SessionOptions) {
  const api = options.api || createComposerApi()
  let generation = 0, readController: AbortController | undefined, writeController: AbortController | undefined
  let sceneListGeneration = 0, versionListGeneration = 0
  let sceneListController: AbortController | undefined, versionListController: AbortController | undefined
  let closed = false, pending: PendingWrite | null = null
  let invalidPending = false
  let storage = options.storage
  if (storage === undefined) {
    try { storage = typeof sessionStorage !== 'undefined' ? sessionStorage : null } catch { storage = null }
  }
  if (storage) {
    try {
      const raw = storage.getItem(PENDING_KEY)
      if (raw !== null) {
        if (new TextEncoder().encode(raw).length > PENDING_LIMIT) throw new Error()
        const saved = JSON.parse(raw)
        if (saved.schemaVersion !== PENDING_KEY || !['create', 'update', 'publish'].includes(saved.kind)
            || saved.scenarioId !== undefined && (typeof saved.scenarioId !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(saved.scenarioId))
            || saved.versionId !== undefined && (typeof saved.versionId !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(saved.versionId))
            || saved.expected?.contract !== 'aw-hil.scene-document/1' || !/^[0-9a-f]{64}$/.test(saved.expected?.sha256)
            || saved.expected?.document?.schemaVersion !== 'aw-hil.scene-document/1') throw new Error()
        pending = { kind: saved.kind, scenarioId: saved.scenarioId, versionId: saved.versionId, expected: saved.expected }
      }
    } catch { invalidPending = true }
  }
  function persistPending(value: PendingWrite | null) {
    if (!storage) throw new ComposerFailure('浏览器会话存储不可用，无法保留未知写入恢复记录，禁止发送写入')
    if (value === null) { storage.removeItem(PENDING_KEY); return }
    const raw = JSON.stringify({ schemaVersion: PENDING_KEY, ...value })
    if (new TextEncoder().encode(raw).length > PENDING_LIMIT) throw new ComposerFailure('待核对文档超过本机恢复记录上限，未发送写入')
    try {
      storage.setItem(PENDING_KEY, raw)
      if (storage.getItem(PENDING_KEY) !== raw) throw new Error('Storage did not retain the recovery record')
    } catch { throw new ComposerFailure('无法保存本机写入恢复记录，未发送写入；请检查浏览器存储空间') }
  }
  let baseline = fingerprint(), savedDocument: SceneDocument | null = null
  const recoveryBaseline = baseline
  let restoredPending = !!pending
  function fingerprint(): string {
    try { return comparableDocument((options.captureDraft || options.capture)()) }
    catch { return 'invalid-draft' }
  }
  const state = reactive({
    scenarioId: null as string | null, baseSha256: null as string | null,
    versionId: null as string | null, version: null as string | null,
    lastPublishedVersionId: null as string | null, readOnly: false,
    loading: false, writing: false, writeBlocked: !!pending || invalidPending,
    error: invalidPending ? '本机待核对记录损坏，请先人工核对主平台；禁止重复写入' : '',
    message: pending ? '检测到上次未确认写入，请只读查证主平台后再继续' : '新场景尚未保存',
    scenes: [] as ComposerSceneSummary[], versions: [] as ComposerVersionSummary[],
    get busy() { return this.loading || this.writing },
    get dirty() { return fingerprint() !== baseline },
  })
  function requireReady(write = false) {
    if (closed) throw new ComposerFailure('场景编辑会话已关闭')
    if (state.writing) throw new ComposerFailure('场景写入进行中，请等待回执')
    if (write && state.loading) throw new ComposerFailure('场景正在加载，请等待文档和资源恢复')
    if (state.writeBlocked) throw new ComposerFailure('上次写入结果未知，请先查证主平台，禁止重复写入', 0, true)
  }
  function startRead() {
    readController?.abort()
    readController = new AbortController()
    const current = ++generation
    return { signal: readController.signal, current: () => !closed && current === generation && !readController?.signal.aborted }
  }
  function describe(error: unknown) { return error instanceof Error ? error.message : '场景操作失败' }
  function metadata(record: ComposerRecord, history = record.readOnly) {
    state.scenarioId = record.scenarioId; state.baseSha256 = record.sha256
    state.versionId = history ? record.versionId : null; state.version = record.version
    state.readOnly = history
    if (record.lastPublishedVersionId) state.lastPublishedVersionId = record.lastPublishedVersionId
    savedDocument = JSON.parse(JSON.stringify(record.document))
  }
  async function listScenes() {
    if (closed) return []
    sceneListController?.abort(); sceneListController = new AbortController()
    const current = ++sceneListGeneration
    const result = await api.listScenes(sceneListController.signal)
    if (!closed && current === sceneListGeneration) state.scenes = result
    return result
  }
  async function listVersions(scenarioId = state.scenarioId) {
    if (!scenarioId) { state.versions = []; return [] }
    versionListController?.abort(); versionListController = new AbortController()
    const current = ++versionListGeneration
    const result = await api.listVersions(scenarioId, versionListController.signal)
    if (!closed && current === versionListGeneration && (scenarioId === state.scenarioId || scenarioId === pending?.scenarioId)) state.versions = result
    return result
  }
  async function open(scenarioId: string, versionId: string | null = null) {
    requireReady()
    const read = startRead(); state.loading = true; state.error = ''
    try {
      const record = await api.read(scenarioId, versionId, read.signal)
      if (!read.current()) return undefined
      // Metadata is retained even if a referenced render asset cannot load.
      metadata(record)
      await options.restore(record.document, record, read.signal)
      if (!read.current()) return undefined
      baseline = fingerprint()
      state.message = record.readOnly ? `已打开只读历史版本 ${record.version || record.versionId}` : '已打开当前草稿'
      return record
    } catch (error) {
      if (read.current()) { state.error = describe(error); throw error }
      return undefined
    } finally { if (read.current()) state.loading = false }
  }
  async function saveOperation(kind: PendingWrite['kind']) {
    requireReady(true)
    if (state.readOnly && kind !== 'create') throw new ComposerFailure('历史版本只读，请另存为新场景或打开当前草稿')
    if (kind === 'publish' && (!state.scenarioId || !state.baseSha256 || state.dirty)) throw new ComposerFailure('请先保存当前草稿，再发布不可变版本')
    const original = fingerprint(), local = kind === 'publish' ? null : JSON.parse(comparableDocument(options.capture()))
    const identity = state.scenarioId, base = state.baseSha256
    state.writing = true; state.error = ''; writeController = new AbortController()
    const signal = writeController.signal
    let intent: PendingWrite | null = null
    try {
      const expected = kind === 'publish'
        ? savedDocument && base ? { contract: 'aw-hil.scene-document/1' as const, sha256: base, document: savedDocument } : undefined
        : await api.validate(local, signal)
      if (!expected) throw new ComposerFailure('缺少可核对的已保存草稿，禁止发布')
      if (closed) return undefined
      intent = { kind, scenarioId: kind === 'create' ? undefined : identity || undefined, expected }
      persistPending(intent)
      const record = kind === 'publish'
        ? await api.publish(identity!, base!, signal)
        : kind === 'create' || !identity
          ? await api.create(local, signal)
          : await api.update(identity, local, base!, signal)
      if (closed) return undefined
      persistPending(null)
      const unchanged = fingerprint() === original
      // Publishing creates an immutable version but keeps the current editor on
      // its draft. Opening a history record is always a separate explicit action.
      metadata(record, false)
      if (record.versionId) state.lastPublishedVersionId = record.versionId
      if (unchanged && kind !== 'publish') {
        await options.restore(record.document, { ...record, readOnly: false, versionId: null }, signal)
        if (closed) return undefined
        baseline = fingerprint()
      } else if (kind !== 'publish') baseline = comparableDocument(record.document)
      pending = null; state.writeBlocked = false
      state.message = kind === 'publish' ? `已发布 ${record.version || '新版本'}` : unchanged ? '草稿已保存并独立读回' : '提交时的草稿已保存，后续本地修改尚未保存'
      return record
    } catch (error) {
      if (closed) return undefined
      const failure = error instanceof ComposerFailure ? error : new ComposerFailure(describe(error))
      state.error = failure.message
      if (failure.outcomeUnknown) {
        state.writeBlocked = true
        pending = { kind: kind === 'update' && !identity ? 'create' : kind,
          scenarioId: failure.scenarioId || intent?.scenarioId, versionId: failure.versionId,
          expected: failure.expected || intent?.expected }
        // A pre-written intent remains if updating this local record fails.
        try { persistPending(pending) } catch { /* Keep the in-memory lock and the durable pre-write intent. */ }
        state.message = '写入结果未知，保留本地文档并锁定重复写入；请只读查证'
      } else if (intent) persistPending(null)
      throw failure
    } finally { state.writing = false; writeController = undefined }
  }
  const save = () => saveOperation(state.scenarioId ? 'update' : 'create')
  const saveAs = () => saveOperation('create')
  const publish = () => saveOperation('publish')

  async function reconcile(candidateScenarioId?: string, candidateVersionId?: string) {
    if (closed || state.writing || state.loading) throw new ComposerFailure('请等待当前场景操作完成')
    if (!pending || !state.writeBlocked) return undefined
    const identity = pending.scenarioId || candidateScenarioId
    if (!identity || !pending.expected) {
      state.error = '首建写入未返回可核对的场景编号，请查看场景库并按名称和内容查证；确认目标后再核对，禁止重新提交'
      await listScenes()
      return undefined
    }
    // A historical copy cannot prove that an uncertain PUT changed today's
    // draft. Only an uncertain publish may be reconciled against a user-chosen
    // immutable version. Creation uses a received first-version id or the
    // explicitly selected scene's current draft.
    const versionId = pending.kind === 'update' ? null
      : pending.versionId || (pending.kind === 'publish' ? candidateVersionId : undefined) || null
    if (pending.kind === 'publish' && !versionId) {
      state.error = '发布未返回版本编号，请查看版本列表，选择待核对版本；当前草稿相同不能证明发布完成'
      await listVersions(identity)
      return undefined
    }
    const expected = pending.expected, read = startRead()
    state.loading = true; state.error = ''
    try {
      const record = await api.read(identity, versionId, read.signal)
      if (!read.current()) return undefined
      if (record.sha256 !== expected.sha256 || comparableDocument(record.document) !== comparableDocument(expected.document))
        throw new ComposerFailure('主平台内容与上次提交目标不一致，结果仍未确认；保留本地文档和写入锁')
      if (pending.kind === 'publish') {
        state.error = '已核对所选发布版本的内容，但当前服务没有发布操作回执编号，无法证明本次发布结果；保留写入锁并请人工核对'
        state.message = '所选版本存在且内容一致，本次发布仍未确认，未重发写操作'
        return undefined
      }
      const restoreRecovered = restoredPending && fingerprint() === recoveryBaseline
      metadata(record, false)
      if (record.versionId) state.lastPublishedVersionId = record.versionId
      if (restoreRecovered) {
        await options.restore(record.document, { ...record, readOnly: false, versionId: null }, read.signal)
        if (!read.current()) return undefined
        baseline = fingerprint()
      } else baseline = comparableDocument(record.document)
      persistPending(null)
      pending = null; restoredPending = false; state.writeBlocked = false; state.message = '已通过只读查询核对提交目标，未重发写操作'
      return record
    } catch (error) {
      if (read.current()) { state.error = describe(error); throw error }
      return undefined
    } finally { if (read.current()) state.loading = false }
  }
  function dispose() {
    closed = true; generation++; readController?.abort(); writeController?.abort()
    sceneListController?.abort(); versionListController?.abort()
    state.loading = false
  }
  /** Caller explicitly resets the pure model first; no implicit document deletion. */
  function reset() {
    requireReady(true)
    generation++; readController?.abort()
    state.scenarioId = state.baseSha256 = state.versionId = state.version = state.lastPublishedVersionId = null
    state.readOnly = false; state.error = ''; state.message = '新场景尚未保存'; state.versions = []
    savedDocument = null; baseline = fingerprint()
  }
  return { state, open, save, saveAs, publish, listScenes, listVersions, reconcile, dispose,
    reset,
    pendingDocument: () => pending?.expected?.document && JSON.parse(JSON.stringify(pending.expected.document)) as SceneDocument,
    openCurrent: () => { if (!state.scenarioId) throw new ComposerFailure('尚未选择场景'); return open(state.scenarioId) },
    savedDocument: () => savedDocument && JSON.parse(JSON.stringify(savedDocument)) as SceneDocument }
}
export type ComposerSession = ReturnType<typeof createComposerSession>
