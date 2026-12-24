import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck,
  finishAuthoringWrite, interruptAuthoringWrite, writeBlocked } from './authoringWriteState'
import { EditorHttpFailure } from './editorHttp'
import type { ModelDraft, ModelingAssetRef, ModelingOperation } from './modeling'
import { modelingAssetIdentity } from './modelingAssetIdentity'

export interface ModelingWriteTarget { key: string; action: string; draftId: string | null; inputRevision?: number; createdAt: string
  contentTarget?: { modelId: string; version: number; assetRef: ModelingAssetRef } }
const JOURNAL = 'aw-hil.modeling-operation/1:'
/** One durable unresolved write per authenticated user. Never persist credentials or request bodies. */
export function modelingWriteJournal(userId: string, storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = sessionStorage) {
  if (!userId || userId.length > 128) throw new Error('建模写入需要已确认的用户身份')
  const name = JOURNAL + encodeURIComponent(userId), state = authoringWriteState<ModelingWriteTarget>(name)
  const saved = storage.getItem(name)
  if (saved && !writeBlocked(state)) {
    try {
      const target = JSON.parse(saved) as ModelingWriteTarget
      if (!target || typeof target.key !== 'string' || target.key.length > 128 || !target.key
        || typeof target.action !== 'string' || target.action.length > 64
        || !(target.draftId === null || typeof target.draftId === 'string') || typeof target.createdAt !== 'string') throw new Error()
      if (target.contentTarget && (!modelingAssetIdentity(target.contentTarget.assetRef) || target.contentTarget.version !== target.contentTarget.assetRef.version
        || typeof target.contentTarget.modelId !== 'string' || !target.contentTarget.modelId)) throw new Error()
      const generation = beginAuthoringWrite(state, target)
      finishAuthoringWrite(state, generation, 'unknown', '检测到上次未确认操作，请只读核对结果，禁止重发。')
    } catch { state.phase = 'blocked'; state.detail = '建模操作登记损坏，当前只读；请保留会话并由管理员核对服务端操作记录。' }
  }
  async function mutate<T>(action: string, draft: Pick<ModelDraft, 'id' | 'revision'> | null, invoke: (key: string) => Promise<T>, contentTarget?: ModelingWriteTarget['contentTarget']): Promise<T> {
    if (writeBlocked(state)) throw new Error('已有写入待确认，请先只读核对，禁止重复提交')
    const target: ModelingWriteTarget = { key: crypto.randomUUID(), action, draftId: draft?.id ?? null,
      ...(draft ? { inputRevision: draft.revision } : {}), createdAt: new Date().toISOString(), ...(contentTarget ? { contentTarget: JSON.parse(JSON.stringify(contentTarget)) } : {}) }
    // Fail before dispatch if durable registration is unavailable.
    storage.setItem(name, JSON.stringify(target))
    const generation = beginAuthoringWrite(state, target)
    try {
      const result = await invoke(target.key)
      if (finishAuthoringWrite(state, generation, 'confirmed')) storage.removeItem(name)
      return result
    } catch (cause) {
      const unknown = !(cause instanceof EditorHttpFailure) || cause.outcomeUnknown
      const detail = cause instanceof Error ? cause.message : '写入结果未知'
      if (finishAuthoringWrite(state, generation, unknown ? 'unknown' : 'rejected', detail) && !unknown) storage.removeItem(name)
      throw cause
    }
  }
  async function reconcile(read: (key: string) => Promise<ModelingOperation>): Promise<ModelingOperation> {
    const target = state.target
    if (!target) throw new Error('没有待核对操作')
    const generation = beginAuthoringCheck(state)
    try {
      const receipt = await read(target.key)
      if (receipt.action !== target.action || target.draftId && receipt.draftId !== target.draftId) throw new Error('操作回执身份不一致，保持锁定')
      const terminal = ['SUCCEEDED', 'FAILED', 'REJECTED', 'CONFIRMED', 'COMPLETED'].includes(receipt.status.toUpperCase())
      if (finishAuthoringCheck(state, generation, terminal, terminal ? '操作已由服务端记录确认' : '服务端尚未确认，请稍后只读核对') && terminal) storage.removeItem(name)
      return receipt
    } catch (cause) {
      finishAuthoringCheck(state, generation, false, cause instanceof Error ? cause.message : '操作仍未确认')
      throw cause
    }
  }
  return { state, mutate, reconcile, interrupt: () => interruptAuthoringWrite(state) }
}
export function modelingGeneratedKey(draft: ModelDraft | null): string {
  const g = draft?.generated
  if (!draft || !g || draft.job?.status !== 'SUCCEEDED' || draft.job.jobId !== g.jobId
    || draft.job.inputRevision !== g.inputRevision || draft.job.draftId !== draft.id
    || ![g.modelSha256, g.packageSha256, g.deliverySha256, g.sourceSha256].every(value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value))
    || !Number.isSafeInteger(g.modelBytes) || g.modelBytes <= 0) return ''
  return [draft.id, g.jobId, g.inputRevision, g.modelSha256, g.sourceSha256].join(':')
}
export function modelingDraftFromOperation(receipt: ModelingOperation): ModelDraft | null {
  const value = receipt.result as Partial<ModelDraft> | undefined
  return value && typeof value.id === 'string' && (value.id === receipt.draftId || ['create', 'duplicate'].includes(receipt.action))
    && Number.isSafeInteger(value.revision) ? value as ModelDraft : null
}
