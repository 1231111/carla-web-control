import { afterEach, describe, expect, it, vi } from 'vitest'
import { EditorHttpFailure } from './editorHttp'
import { fetchModelGlb, type ModelDraft, type ModelingGenerated } from './modeling'
import { modelingDraftFromOperation, modelingGeneratedKey, modelingWriteJournal } from './modelingWorkflow'
import { validateAssetDocument } from './assetTypes'
import { asset } from './sceneViewport.fixture'
import { addActor, createComposerState, normalizeActor, restoreDocument, setRoad, snapshot } from './sceneComposer'

let serial = 0
const storage = () => {
  const rows = new Map<string, string>()
  return { rows, getItem: (key: string) => rows.get(key) ?? null, setItem: (key: string, value: string) => { rows.set(key, value) }, removeItem: (key: string) => { rows.delete(key) } }
}
const generated: ModelingGenerated = { jobId: 'job-exact', inputRevision: 4, modelSha256: 'a'.repeat(64), modelBytes: 12,
  sourceSha256: 'b'.repeat(64), packageSha256: 'c'.repeat(64), deliverySha256: 'd'.repeat(64) }
function draft(): ModelDraft { return { id: 'draft-exact', revision: 6, generated: { ...generated }, job: { jobId: 'job-exact', draftId: 'draft-exact',
  inputRevision: 4, inputSha256: 'e'.repeat(64), status: 'SUCCEEDED' } } as ModelDraft }
afterEach(() => vi.unstubAllGlobals())

describe('durable modeling mutation identity', () => {
  it('registers before dispatch, freezes target, prevents duplicate writes and reconciles only by the original key', async () => {
    const saved = storage(), journal = modelingWriteJournal(`workflow-${++serial}`, saved), input = draft()
    let reject!: (cause: unknown) => void
    const invoke = vi.fn((_key: string) => new Promise<never>((_, fail) => { reject = fail }))
    const pending = journal.mutate('submit', input, invoke)
    const key = journal.state.target!.key
    expect(saved.rows.size).toBe(1); expect(invoke).toHaveBeenCalledExactlyOnceWith(key)
    input.id = 'other-draft'; input.revision = 100
    expect(journal.state.target).toMatchObject({ draftId: 'draft-exact', inputRevision: 6 })
    await expect(journal.mutate('submit', input, invoke)).rejects.toThrow('已有写入')
    reject(new EditorHttpFailure('lost response', true)); await expect(pending).rejects.toThrow('lost response')
    expect(journal.state.phase).toBe('unknown'); expect(saved.rows.size).toBe(1)
    const read = vi.fn(async (_key: string) => ({ status: 'PENDING', action: 'submit', draftId: 'draft-exact' }))
    await journal.reconcile(read); expect(read).toHaveBeenCalledExactlyOnceWith(key)
    expect(journal.state.phase).toBe('unknown'); expect(invoke).toHaveBeenCalledTimes(1)
    await journal.reconcile(async () => ({ status: 'SUCCEEDED', action: 'submit', draftId: 'draft-exact', result: draft() }))
    expect(journal.state.phase).toBe('confirmed'); expect(saved.rows.size).toBe(0); expect(invoke).toHaveBeenCalledTimes(1)
  })
  it('preserves a missing or mismatched operation, and clears only an explicit server rejection', async () => {
    const saved = storage(), journal = modelingWriteJournal(`workflow-${++serial}`, saved)
    await expect(journal.mutate('update', draft(), async () => { throw new EditorHttpFailure('unknown', true) })).rejects.toThrow()
    await expect(journal.reconcile(async () => { throw new Error('404 receipt missing') })).rejects.toThrow('404')
    await expect(journal.reconcile(async () => ({ status: 'SUCCEEDED', action: 'publish', draftId: 'draft-exact' }))).rejects.toThrow('身份')
    expect(journal.state.phase).toBe('unknown'); expect(saved.rows.size).toBe(1)
    await journal.reconcile(async () => ({ status: 'FAILED', action: 'update', draftId: 'draft-exact' }))
    expect(saved.rows.size).toBe(0)
    await expect(journal.mutate('update', draft(), async () => { throw new EditorHttpFailure('conflict', false) })).rejects.toThrow('conflict')
    expect(journal.state.phase).toBe('rejected'); expect(saved.rows.size).toBe(0)
  })
  it('restores a persisted create identity after reopen and never dispatches when storage cannot register it', async () => {
    const saved = storage(), user = `workflow-${++serial}`
    saved.setItem('aw-hil.modeling-operation/1:' + user, JSON.stringify({ key: 'original-key', action: 'create', draftId: null, createdAt: '2026-12-23' }))
    const journal = modelingWriteJournal(user, saved)
    expect(journal.state.phase).toBe('unknown'); expect(journal.state.target?.key).toBe('original-key')
    const receipt = await journal.reconcile(async key => ({ status: 'SUCCEEDED', action: 'create', result: draft(), draftId: null, operationId: key }))
    expect(modelingDraftFromOperation(receipt)?.id).toBe('draft-exact')
    const invoke = vi.fn(), unavailable = modelingWriteJournal(`workflow-${++serial}`, { ...saved, setItem() { throw new Error('storage disabled') } })
    await expect(unavailable.mutate('create', null, invoke)).rejects.toThrow('storage disabled'); expect(invoke).not.toHaveBeenCalled()
  })
})

describe('generated artifact identity', () => {
  it('keeps an unmapped design asset explicit through placement, snapshot and reopen', () => {
    const candidate = { ...asset(), blueprintId: null }
    const { available: _available, status: _status, frameDeclaration: _frame, ...document } = candidate
    expect(validateAssetDocument(document).blueprintId).toBeNull()
    const state = createComposerState()
    setRoad(state, { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town01', roadMu: .8, segments: [] })
    addActor(state, { ...asset(), assetId: 'known-ego', kind: 'vehicle' }, 'ego')
    const placed = addActor(state, candidate, 'static')
    expect(placed.blueprintId).toBeUndefined()
    const reopened = createComposerState(); restoreDocument(reopened, snapshot(state))
    expect(reopened.actors.find(actor => actor.id === placed.id)!.blueprintId).toBeUndefined()
    const { blueprintId: _blueprint, ...withoutBlueprint } = placed
    expect(normalizeActor(withoutBlueprint).blueprintId).toBeUndefined()
    expect(normalizeActor(withoutBlueprint)).not.toHaveProperty('blueprintId')
  })
  it('invalidates preview for a different job, input revision, failed job or absent generation', () => {
    expect(modelingGeneratedKey(draft())).toContain('job-exact:4:')
    const changed = draft(); changed.job!.jobId = 'job-other'; expect(modelingGeneratedKey(changed)).toBe('')
    changed.job!.jobId = generated.jobId; changed.job!.inputRevision++; expect(modelingGeneratedKey(changed)).toBe('')
    changed.job!.inputRevision--; changed.job!.status = 'RUNNING'; expect(modelingGeneratedKey(changed)).toBe('')
    changed.generated = null; expect(modelingGeneratedKey(changed)).toBe('')
  })
  it('requires exact job query, hash, byte count and response job before exposing GLB', async () => {
    const bytes = new Uint8Array([0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0, 12, 0, 0, 0]).buffer
    const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(byte => byte.toString(16).padStart(2, '0')).join('')
    const exact = { ...generated, modelSha256: digest }
    const fetch = vi.fn(async (_url: string, _init?: RequestInit) => new Response(bytes.slice(0), { headers: { 'Content-Type': 'model/gltf-binary', 'X-Model-Job': exact.jobId, 'X-Model-Sha256': digest, 'Content-Length': '12' } }))
    vi.stubGlobal('fetch', fetch)
    await expect(fetchModelGlb('draft-exact', exact)).resolves.toMatchObject({ computedSha256: digest, byteLength: 12 })
    expect(fetch.mock.calls[0][0]).toContain('?jobId=job-exact')
    await expect(fetchModelGlb('draft-exact', { ...exact, modelBytes: 13 })).rejects.toThrow('字节数')
    await expect(fetchModelGlb('draft-exact', { ...exact, jobId: 'other' })).rejects.toThrow('身份')
    await expect(fetchModelGlb('draft-exact', { ...exact, modelSha256: 'f'.repeat(64) })).rejects.toThrow('哈希')
  })
})
