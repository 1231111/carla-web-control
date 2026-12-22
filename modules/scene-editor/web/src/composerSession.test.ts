import { describe, expect, it, vi } from 'vitest'
import { createComposerSession } from './composerSession'
import { ComposerFailure, type ComposerApi, type ComposerRecord } from './composerApi'
import { comparableDocument } from './composerApi'
import { createHash } from 'node:crypto'
import type { SceneDocument } from './sceneComposer'

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value))
function memoryStorage() {
  const memory = new Map<string, string>()
  return { getItem: (key: string) => memory.get(key) || null,
    setItem: (key: string, value: string) => { memory.set(key, value) }, removeItem: (key: string) => { memory.delete(key) } }
}
function sceneDocument(): SceneDocument {
  return { schemaVersion: 'aw-hil.scene-document/1', name: '测试场景',
    coordinateSystem: { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' },
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .8, segments: [] },
    actors: [], environment: { weather: 'clear' }, durationS: 60, provenance: { source: 'fixture' } }
}
const validated = (document: SceneDocument) => ({ contract: 'aw-hil.scene-document/1' as const,
  sha256: createHash('sha256').update(comparableDocument(document)).digest('hex'), document: clone(document) })
function record(doc = sceneDocument(), id = 'scene-1', versionId: string | null = null): ComposerRecord {
  return { ...validated(doc), scenarioId: id, versionId, version: versionId ? 'v1' : null, readOnly: versionId !== null, engineVerified: false }
}
function setup() {
  let local = sceneDocument(), server = clone(local)
  const api = { validate: vi.fn<ComposerApi['validate']>(async value => validated(value as SceneDocument)),
    read: vi.fn<ComposerApi['read']>(async (id, versionId) => record(server, id, versionId || null)),
    create: vi.fn<ComposerApi['create']>(async value => { server = clone(value as SceneDocument); return { ...record(server), storageVerified: true as const } }),
    update: vi.fn<ComposerApi['update']>(async (id, value) => { server = clone(value as SceneDocument); return { ...record(server, id), storageVerified: true as const } }),
    publish: vi.fn<ComposerApi['publish']>(async id => ({ ...record(server, id, 'version-2'), version: 'v2', storageVerified: true as const })),
    listScenes: vi.fn<ComposerApi['listScenes']>(async () => []), listVersions: vi.fn<ComposerApi['listVersions']>(async () => []) } satisfies ComposerApi
  const restore = vi.fn(async (doc: SceneDocument) => { local = clone(doc) })
  const session = createComposerSession({ api, capture: () => local, captureDraft: () => local, restore, storage: memoryStorage() })
  return { session, api, restore, get local() { return local }, setLocal: (value: SceneDocument) => { local = clone(value) } }
}
describe('场景编排会话', () => {
  it('第一次保存新建，后续保留id/base并更新；另存才再次创建', async () => {
    const f = setup()
    expect(f.session.state.dirty).toBe(false)
    f.local.name = '手动编辑'; expect(f.session.state.dirty).toBe(true)
    await f.session.save()
    expect(f.api.create).toHaveBeenCalledTimes(1); expect(f.session.state.scenarioId).toBe('scene-1')
    expect(f.session.state.dirty).toBe(false)
    const base = f.session.state.baseSha256
    f.local.durationS = 90; await f.session.save()
    expect(f.api.update).toHaveBeenCalledWith('scene-1', expect.objectContaining({ durationS: 90 }), base, expect.any(AbortSignal))
    expect(f.api.create).toHaveBeenCalledTimes(1)
    await f.session.saveAs(); expect(f.api.create).toHaveBeenCalledTimes(2)
  })
  it('历史只读保留编号，必须明确另存或打开当前草稿', async () => {
    const f = setup(); await f.session.open('scene-1', 'version-1')
    expect(f.session.state.readOnly).toBe(true); expect(f.session.state.versionId).toBe('version-1')
    await expect(f.session.save()).rejects.toThrow('历史版本只读')
    expect(f.api.update).not.toHaveBeenCalled()
    await f.session.openCurrent(); expect(f.session.state.readOnly).toBe(false)
  })
  it('发布要求先保存草稿，发布后仍编辑当前草稿', async () => {
    const f = setup(); await f.session.save()
    f.local.name = '尚未保存'; await expect(f.session.publish()).rejects.toThrow('先保存')
    await f.session.save(); await f.session.publish()
    expect(f.session.state.lastPublishedVersionId).toBe('version-2')
    expect(f.session.state.versionId).toBeNull(); expect(f.session.state.readOnly).toBe(false)
  })
  it('冲突保留本地编辑、原场景和基线，不自动覆盖或重试', async () => {
    const f = setup(); await f.session.open('scene-1')
    const base = f.session.state.baseSha256; f.local.name = '本地重要修改'
    f.api.update.mockRejectedValueOnce(new ComposerFailure('主平台已变化', 412, false))
    await expect(f.session.save()).rejects.toThrow('已变化')
    expect(f.local.name).toBe('本地重要修改'); expect(f.session.state.baseSha256).toBe(base)
    expect(f.session.state.dirty).toBe(true); expect(f.session.state.writeBlocked).toBe(false)
    expect(f.api.update).toHaveBeenCalledTimes(1)
  })
  it('未知写锁重复提交，只读查证相同目标后解除', async () => {
    const f = setup(); await f.session.open('scene-1'); f.local.name = '待核对目标'
    const expected = validated(f.local)
    f.api.update.mockRejectedValueOnce(new ComposerFailure('未知结果', 0, true, 'scene-1', undefined, expected))
    await expect(f.session.save()).rejects.toThrow('未知')
    await expect(f.session.save()).rejects.toThrow('禁止重复')
    expect(f.api.update).toHaveBeenCalledTimes(1)
    f.api.read.mockResolvedValueOnce(record(expected.document))
    await f.session.reconcile()
    expect(f.session.state.writeBlocked).toBe(false)
    expect(f.session.state.dirty).toBe(false); expect(f.api.update).toHaveBeenCalledTimes(1)
  })
  it('未知首建没id只列库查证，不能自动重发；不匹配仍锁定', async () => {
    const f = setup(), expected = validated(f.local)
    f.api.create.mockRejectedValueOnce(new ComposerFailure('未知首建', 0, true, undefined, undefined, expected))
    await expect(f.session.save()).rejects.toThrow('未知')
    await f.session.reconcile(); expect(f.api.listScenes).toHaveBeenCalledTimes(1)
    expect(f.session.state.writeBlocked).toBe(true)
    const other = sceneDocument(); other.name = '其他场景'; f.api.read.mockResolvedValueOnce(record(other))
    await expect(f.session.reconcile('scene-1')).rejects.toThrow('不一致')
    expect(f.session.state.writeBlocked).toBe(true); expect(f.api.create).toHaveBeenCalledTimes(1)
    expect(() => f.session.reset()).toThrow('禁止重复')
    await expect(f.session.saveAs()).rejects.toThrow('禁止重复')
    await expect(f.session.open('scene-1')).rejects.toThrow('禁止重复')
  })
  it('未知发布没有版本编号时只列版本，不能拿相同草稿解除锁', async () => {
    const f = setup(); await f.session.open('scene-1')
    f.api.publish.mockRejectedValueOnce(new ComposerFailure('发布回执丢失', 0, true, 'scene-1', undefined, validated(f.local)))
    await expect(f.session.publish()).rejects.toThrow('回执丢失')
    const reads = f.api.read.mock.calls.length
    await f.session.reconcile()
    expect(f.api.listVersions).toHaveBeenCalledWith('scene-1', expect.any(AbortSignal))
    expect(f.api.read.mock.calls.length).toBe(reads)
    expect(f.session.state.writeBlocked).toBe(true)
    f.api.read.mockResolvedValueOnce(record(f.local, 'scene-1', 'version-2'))
    await f.session.reconcile(undefined, 'version-2')
    expect(f.session.state.writeBlocked).toBe(true); expect(f.session.state.error).toContain('无法证明本次发布结果')
    expect(f.api.publish).toHaveBeenCalledTimes(1)
  })
  it('未知PUT不能使用历史同值版本证明当前草稿已更新', async () => {
    const f = setup(); await f.session.open('scene-1'); f.local.name = '提交的更新'
    const expected = validated(f.local)
    f.api.update.mockRejectedValueOnce(new ComposerFailure('未知更新', 0, true, 'scene-1', undefined, expected))
    await expect(f.session.save()).rejects.toThrow('未知更新')
    const oldCurrent = sceneDocument()
    f.api.read.mockResolvedValueOnce(record(oldCurrent))
    await expect(f.session.reconcile(undefined, 'historical-same-content')).rejects.toThrow('不一致')
    expect(f.api.read).toHaveBeenLastCalledWith('scene-1', null, expect.any(AbortSignal))
    expect(f.session.state.writeBlocked).toBe(true)
  })
  it('异步打开旧请求晚到不会覆盖新场景', async () => {
    const f = setup(); let resolve!: (row: ComposerRecord) => void
    f.api.read.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const first = f.session.open('scene-old')
    const next = sceneDocument(); next.name = '新场景'; f.api.read.mockResolvedValueOnce(record(next, 'scene-new'))
    await f.session.open('scene-new')
    resolve(record(sceneDocument(), 'scene-old')); await first
    expect(f.local.name).toBe('新场景'); expect(f.session.state.scenarioId).toBe('scene-new')
    expect(f.restore).toHaveBeenCalledTimes(1)
  })
  it('写入期间不能再次保存或打开，保存前后新增输入不会被回执覆盖', async () => {
    const f = setup(); let resolve!: (row: ComposerRecord) => void
    f.api.create.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const sent = clone(f.local), saving = f.session.save()
    await expect(f.session.open('other')).rejects.toThrow('写入进行中')
    await expect(f.session.save()).rejects.toThrow('写入进行中')
    f.local.name = '发送后新增的输入'; resolve(record(sent)); await saving
    expect(f.local.name).toBe('发送后新增的输入'); expect(f.session.state.dirty).toBe(true)
  })
  it('dispose取消并隔离在途打开，reset仅显式清metadata基线', async () => {
    const f = setup(); let resolve!: (row: ComposerRecord) => void
    f.api.read.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const opening = f.session.open('scene-1'); f.session.dispose(); resolve(record()); await opening
    expect(f.restore).not.toHaveBeenCalled()
    const fresh = setup(); await fresh.session.open('scene-1'); fresh.setLocal(sceneDocument()); fresh.session.reset()
    expect(fresh.session.state.scenarioId).toBeNull(); expect(fresh.session.state.baseSha256).toBeNull()
    expect(fresh.session.state.dirty).toBe(false)
  })
  it('发送前持久记录意图，刷新后仍禁止重复写入并能只读对账', async () => {
    const memory = new Map<string, string>(), storage = { getItem: (key: string) => memory.get(key) || null,
      setItem: (key: string, value: string) => memory.set(key, value), removeItem: (key: string) => memory.delete(key) }
    const f = setup(), doc = sceneDocument()
    f.api.create.mockImplementationOnce(async () => {
      expect(memory.size).toBe(1)
      throw new ComposerFailure('未返回回执', 0, true, 'scene-1', undefined, validated(doc))
    })
    const first = createComposerSession({ api: f.api, capture: () => doc, restore: () => {}, storage })
    await expect(first.save()).rejects.toThrow('未返回')
    first.dispose()
    const reopened = createComposerSession({ api: f.api, capture: () => doc, restore: () => {}, storage })
    expect(reopened.state.writeBlocked).toBe(true)
    await expect(reopened.save()).rejects.toThrow('禁止重复')
    await reopened.reconcile()
    expect(memory.size).toBe(0); expect(reopened.state.writeBlocked).toBe(false)
    expect(f.api.create).toHaveBeenCalledTimes(1)
  })
  it('无法保存恢复记录时不发送任何写操作', async () => {
    const f = setup(), storage = { getItem: () => null, setItem: () => { throw new Error('quota') }, removeItem: () => {} }
    const session = createComposerSession({ api: f.api, capture: () => f.local, restore: () => {}, storage })
    await expect(session.save()).rejects.toThrow('无法保存本机写入恢复记录')
    expect(f.api.create).not.toHaveBeenCalled(); expect(session.state.writeBlocked).toBe(false)
  })
  it('会话存储缺失或写入后未保留时拒绝真实写入', async () => {
    const f = setup()
    for (const storage of [null, { getItem: () => null, setItem: () => {}, removeItem: () => {} }]) {
      const session = createComposerSession({ api: f.api, capture: () => f.local, restore: () => {}, storage })
      await expect(session.save()).rejects.toThrow(/会话存储不可用|无法保存本机写入恢复记录/)
    }
    expect(f.api.create).not.toHaveBeenCalled()
  })
  it('刷新后对账成功恢复原提交文档，避免空草稿成为已确认场景', async () => {
    const memory = new Map<string, string>(), storage = { getItem: (key: string) => memory.get(key) || null,
      setItem: (key: string, value: string) => memory.set(key, value), removeItem: (key: string) => memory.delete(key) }
    const f = setup(), submitted = sceneDocument(); submitted.name = '刷新前的完整制作文档'
    f.api.create.mockRejectedValueOnce(new ComposerFailure('断线', 0, true, 'scene-1', undefined, validated(submitted)))
    const first = createComposerSession({ api: f.api, capture: () => submitted, restore: () => {}, storage })
    await expect(first.save()).rejects.toThrow('断线'); first.dispose()
    let local: SceneDocument = { ...sceneDocument(), actors: [], name: '新空草稿' }
    const restore = vi.fn(async (doc: SceneDocument) => { local = clone(doc) })
    const reopened = createComposerSession({ api: f.api, capture: () => local, restore, storage })
    expect(reopened.pendingDocument()?.name).toBe(submitted.name)
    f.api.read.mockResolvedValueOnce(record(submitted))
    await reopened.reconcile()
    expect(restore).toHaveBeenCalledTimes(1); expect(local).toEqual(submitted)
    expect(reopened.state.dirty).toBe(false); expect(reopened.state.writeBlocked).toBe(false)
  })
  it('刷新后的对账仍保留期间新增的本地输入，不被远程目标覆盖', async () => {
    const f = setup(), expected = validated(sceneDocument())
    const raw = JSON.stringify({ schemaVersion: 'aw-hil.scene-composer.pending-write/1', kind: 'update', scenarioId: 'scene-1', expected })
    const storage = { getItem: () => raw, setItem: () => {}, removeItem: () => {} }
    let local = sceneDocument()
    const restore = vi.fn(async (doc: SceneDocument) => { local = clone(doc) })
    const reopened = createComposerSession({ api: f.api, capture: () => local, restore, storage })
    local.name = '刷新后仍保留的本地输入'
    f.api.read.mockResolvedValueOnce(record(expected.document))
    await reopened.reconcile()
    expect(restore).not.toHaveBeenCalled(); expect(local.name).toBe('刷新后仍保留的本地输入')
    expect(reopened.state.dirty).toBe(true)
  })
})
