import { afterEach, describe, expect, it, vi } from 'vitest'
import { normalizeSceneDocument, cloneSceneValue, type SceneDocument } from './sceneDocument'
import { alignActors, composerDraft, copyActors, createComposerState, moveActors, redo, selectActors, setActorBehaviors,
  setActorRoute, setSceneFields, snapshot, resetComposer, undo, updateActor, type ComposerState } from './sceneComposer'
import { listComposerScenes, listComposerVersions, loadComposerDocument, postDocument, publishComposerDocument, saveComposerAsNew,
  saveComposerDocument, SceneDocumentFailure } from './sceneDocumentApi'

const BASE = '/api/v1/scene-editor/documents', SHA = 'a'.repeat(64), SHA_TWO = 'b'.repeat(64)
function document(): SceneDocument {
  return normalizeSceneDocument({ schemaVersion: 'aw-hil.scene-document/1', name: '完整目标', description: '',
    road: { source: 'carla-map', mapName: 'Town03', roadMu: .45 },
    actors: [{ id: 'ego', role: 'ego', kind: 'vehicle', name: '主车', assetId: 'car', assetVersion: 1, blueprintId: 'vehicle.verified',
      pose: { x: 1, y: 2, z: .5, yawDeg: 90 }, speedMps: 0 }],
    environment: { weather: 'rain', rain: .8, timeOfDay: 'evening', clockTime: '17:30', roadState: 'wet', lighting: 'dusk' },
    durationS: 60, provenance: { source: 'complete-origin', sourceSha256: 'c'.repeat(64), tool: '原工具', toolVersion: '1' } })
}
function envelope(target = document(), sha = SHA) { return { contract: 'aw-hil.scene-document/1', sha256: sha, document: target } }
function receipt(target = document(), versionId: string | null = 'version-1', sha = SHA) {
  return { ...envelope(target, sha), scenarioId: 'scene-1', versionId, version: versionId ? 'v1' : 1,
    readOnly: versionId !== null, engineVerified: false, warnings: [] }
}
function response(data: unknown, status = 200, extra = {}) { return new Response(JSON.stringify({ code: status === 200 ? 0 : status, data, ...extra }), { status, headers: { 'Content-Type': 'application/json' } }) }
type Handler = (path: string, init: RequestInit) => Response | Promise<Response>
function server(handler: Handler) {
  const calls: { path: string; method: string; body: unknown; signal: AbortSignal | null | undefined }[] = []
  vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input); calls.push({ path, method: init.method || 'GET', body: init.body ? JSON.parse(String(init.body)) : undefined, signal: init.signal })
    return handler(path, init)
  }))
  return calls
}
function wire(target = document(), sha = SHA) {
  return server((path, init) => {
    if (path === BASE + '/validate') return response(envelope(target, sha))
    if ((init.method || 'GET') !== 'GET') return response({ ...receipt(target, path.endsWith('/versions') ? 'version-2' : init.method === 'PUT' ? null : 'version-1', sha), storageVerified: true })
    return response(receipt(target, path.includes('/versions/') ? path.split('/').at(-1)! : null, sha))
  })
}
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('canonical目标、CAS与独立读回', () => {
  it('读取服务端省略未映射蓝图的设计候选，不补造字段破坏标准化回执', async () => {
    const target = document(); delete target.actors[0].blueprintId
    wire(target)
    const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    expect(state.actors[0]).not.toHaveProperty('blueprintId')
    expect(snapshot(state)).toEqual(target)
    await saveComposerDocument(state)
    expect(state.session.status).toBe('saved')
  })
  it('群组位姿/路线/三类触发/对齐/复制与历史组合保存后独立读回再重开逐字段一致', async () => {
    const initial = document()
    initial.actors.push({ ...cloneSceneValue(initial.actors[0]), id: 'npc-a', role: 'traffic', name: '交通车甲', pose: { x: 5, y: 7, z: .5, yawDeg: 20 } },
      { ...cloneSceneValue(initial.actors[0]), id: 'npc-b', role: 'traffic', name: '交通车乙', pose: { x: 15, y: 17, z: 1.5, yawDeg: 30 } })
    wire(initial); const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    selectActors(state, ['npc-a', 'npc-b'])
    moveActors(state, [{ id: 'npc-a', pose: { x: 8, y: 9, z: .5, yawDeg: 35 } }, { id: 'npc-b', pose: { x: 18, y: 19, z: 1.5, yawDeg: 45 } }])
    setActorRoute(state, 'npc-a', [{ x: 8, y: 9, z: .5 }, { x: 28, y: 29, z: .5 }])
    setActorBehaviors(state, 'npc-a', [
      { action: 'set-speed', speedMps: 2, trigger: { type: 'time', value: 1, comparison: 'at-least' } },
      { action: 'stop', trigger: { type: 'distance', targetId: 'npc-b', value: 3, comparison: 'at-most' } },
      { action: 'set-speed', speedMps: 1, trigger: { type: 'speed', value: 2, comparison: 'at-most' } }])
    alignActors(state, 'x'); const beforeCopy = composerDraft(state)
    copyActors(state, ['npc-a', 'npc-b']); const afterCopy = composerDraft(state)
    const copied = state.actors.filter(row => state.selectedIds.includes(row.id))
    expect(copied.find(row => row.name === '交通车甲')!.behaviors[1].trigger.targetId).toBe(copied.find(row => row.name === '交通车乙')!.id)
    undo(state); expect(composerDraft(state)).toEqual(beforeCopy)
    redo(state); expect(composerDraft(state)).toEqual(afterCopy)
    updateActor(state, 'npc-b', { name: '复核后的交通车乙' })
    const target = snapshot(state), calls = wire(target, SHA_TWO)
    await saveComposerDocument(state)
    expect(calls.map(row => [row.method, row.path])).toEqual([['POST', BASE + '/validate'], ['PUT', BASE + '/scene-1'], ['GET', BASE + '/scene-1']])
    expect(calls[1].body).toEqual({ document: target, baseSha256: SHA })
    const reopened = createComposerState(); await loadComposerDocument(reopened, 'scene-1')
    expect(snapshot(reopened)).toEqual(target); expect(reopened.session.baseSha256).toBe(SHA_TWO)
    expect(state.session.savedDocument).toEqual(target); expect(state.session.dirty).toBe(false)
  })
  it('新建前校验冻结完整目标，并读取精确不可变版本', async () => {
    const calls = wire(), target = document(), result = await postDocument(target)
    expect(result.document).toEqual(target)
    expect(calls.map(row => [row.method, row.path])).toEqual([['POST', BASE + '/validate'], ['POST', BASE], ['GET', BASE + '/scene-1/versions/version-1']])
    expect(calls[1]!.body).toEqual({ document: target })
  })
  it('canonical返回不同目标即拒绝，不以两个服务回执互相一致冒充提交一致', async () => {
    const changed = document(); changed.environment.rain = .1
    const calls = wire(changed)
    await expect(postDocument(document())).rejects.toThrow('标准化目标与提交文档不同')
    expect(calls).toHaveLength(1)
  })
  it.each(['write-target', 'independent-target', 'write-hash', 'independent-hash', 'wrong-id', 'wrong-version', 'not-verified'])('写后错回执必须未知且不重发：%s', async mode => {
    let writes = 0
    const calls = server((path, init) => {
      if (path.endsWith('/validate')) return response(envelope())
      const saved = { ...receipt(), storageVerified: true }
      if (init.method === 'POST') {
        writes++
        if (mode === 'write-target') saved.document = { ...document(), name: '写错目标' }
        if (mode === 'write-hash') saved.sha256 = SHA_TWO
        if (mode === 'wrong-id') saved.scenarioId = 'another-scene'
        if (mode === 'wrong-version') saved.versionId = null
        if (mode === 'not-verified') saved.storageVerified = false
        return response(saved)
      }
      if (mode === 'independent-target') saved.document = { ...document(), name: '读错目标' }
      if (mode === 'independent-hash') saved.sha256 = SHA_TWO
      return response(saved)
    })
    await expect(postDocument(document())).rejects.toMatchObject({ outcomeUnknown: true })
    expect(writes).toBe(1); expect(calls.length).toBeLessThanOrEqual(3)
  })
  it('加载草稿后PUT携带已读基线，保存确认不把当前会话锁成历史', async () => {
    wire(); const s = createComposerState(); await loadComposerDocument(s, 'scene-1')
    expect(s.session.mode).toBe('draft'); setSceneFields(s, { name: '新的草稿' })
    const target = snapshot(s), calls = wire(target, SHA_TWO)
    await saveComposerDocument(s)
    expect(calls[1]!.method).toBe('PUT'); expect(calls[1]!.body).toEqual({ document: target, baseSha256: SHA })
    expect(calls[2]!.path).toBe(BASE + '/scene-1'); expect(s.session.baseSha256).toBe(SHA_TWO)
    expect(s.session.readOnly).toBe(false); expect(s.session.dirty).toBe(false); expect(s.session.versionId).toBeUndefined()
  })
  it('服务端比较失败保留本地字段和旧基线，不自动改写条件或重发', async () => {
    wire(); const s = createComposerState(); await loadComposerDocument(s, 'scene-1'); setSceneFields(s, { name: '必须保留' })
    const target = snapshot(s), calls = server(path => path.endsWith('/validate') ? response(envelope(target)) : response(null, 412, { outcomeUnknown: false, message: '基线已变化' }))
    await expect(saveComposerDocument(s)).rejects.toMatchObject({ status: 412, outcomeUnknown: false })
    expect(s.session.status).toBe('conflict'); expect(s.name).toBe('必须保留'); expect(s.session.baseSha256).toBe(SHA); expect(calls).toHaveLength(2)
  })
  it('历史打开只读，另存新身份使用POST，发布当前草稿沿用CAS', async () => {
    wire(); const s = createComposerState(); await loadComposerDocument(s, 'scene-1', { versionId: 'version-1' })
    expect(s.session.mode).toBe('history'); await expect(saveComposerDocument(s)).rejects.toThrow('只读')
    const calls = wire(); await saveComposerAsNew(s); expect(calls[1]!.path).toBe(BASE); expect(calls[1]!.method).toBe('POST'); expect(s.session.readOnly).toBe(false)
    const publishCalls = wire(); await publishComposerDocument(s)
    expect(publishCalls[1]!.path).toBe(BASE + '/scene-1/versions'); expect(publishCalls[1]!.body).toEqual({ baseSha256: SHA })
  })
})

describe('故障、代次与有界调用', () => {
  it('unknown不能用直接加载或重置绕过未决写入身份，拒绝前不发网络请求', async () => {
    wire(); const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    state.session.status = 'unknown'
    const before = cloneSceneValue(state), calls = wire()
    await expect(loadComposerDocument(state, 'another-scene')).rejects.toMatchObject({ outcomeUnknown: true })
    expect(() => resetComposer(state)).toThrow(/未确认|核对/)
    expect(calls).toHaveLength(0); expect(state).toEqual(before)
  })
  it('保存中继续本地编辑，确认只推进保存目标基线而不覆盖新改动', async () => {
    wire(); const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    let release: (() => void) | undefined
    const gate = new Promise<void>(resolve => { release = resolve })
    server(async (path, init) => {
      if (path.endsWith('/validate')) return response(envelope())
      if (init.method === 'PUT') { await gate; return response({ ...receipt(document(), null), storageVerified: true }) }
      return response(receipt(document(), null))
    })
    const pending = saveComposerDocument(state); await vi.waitFor(() => expect(state.session.status).toBe('saving'))
    setSceneFields(state, { description: '保存发出之后的编辑' }); release!(); await pending
    expect(state.description).toBe('保存发出之后的编辑'); expect(state.session.dirty).toBe(true); expect(state.session.savedDocument?.description).toBe('')
  })
  it('写入断连标记未知，重复保存被拦截且不重发', async () => {
    wire(); const s = createComposerState(); await loadComposerDocument(s, 'scene-1')
    const calls = server((path) => { if (path.endsWith('/validate')) return response(envelope()); throw new TypeError('network disconnected') })
    await expect(saveComposerDocument(s)).rejects.toMatchObject({ outcomeUnknown: true }); expect(s.session.status).toBe('unknown')
    await expect(saveComposerDocument(s)).rejects.toThrow('禁止自动重发'); expect(calls).toHaveLength(2)
  })
  it('重置或后到的新加载使旧异步回执失效，不复活旧场景', async () => {
    let release: ((response: Response) => void) | undefined
    server(() => new Promise<Response>(resolve => { release = resolve }))
    const s = createComposerState(), pending = loadComposerDocument(s, 'scene-1')
    resetComposer(s); release!(response(receipt(document(), null)))
    await expect(pending).rejects.toMatchObject({ superseded: true }); expect(s.session.mode).toBe('new'); expect(s.actors).toHaveLength(0)
  })
  it('读取期间本地命令修改使旧目标失效，不能覆盖新编辑', async () => {
    let release: ((response: Response) => void) | undefined
    server(() => new Promise<Response>(resolve => { release = resolve }))
    const state = createComposerState(), pending = loadComposerDocument(state, 'scene-1')
    setSceneFields(state, { name: '读取期间保留的编辑' }); release!(response(receipt(document(), null)))
    await expect(pending).rejects.toMatchObject({ superseded: true })
    expect(state.name).toBe('读取期间保留的编辑'); expect(state.actors).toHaveLength(0)
  })
  it('写入未确认时不能重置或另存切换，以免丢失需要对账的会话', async () => {
    wire(); const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    let release: (() => void) | undefined
    const gate = new Promise<void>(resolve => { release = resolve })
    server(async (path, init) => {
      if (path.endsWith('/validate')) return response(envelope())
      if (init.method === 'PUT') await gate
      return response({ ...receipt(document(), null), storageVerified: true })
    })
    const pending = saveComposerDocument(state)
    expect(() => resetComposer(state)).toThrow('尚未确认')
    release!(); await pending; expect(state.session.status).toBe('saved')
  })
  it('一个15秒截止覆盖validate和写请求，不为每一步重置', async () => {
    vi.useFakeTimers()
    server(async (path, init) => {
      if (path.endsWith('/validate')) { await new Promise(resolve => setTimeout(resolve, 10_000)); return response(envelope()) }
      return new Promise<Response>((_, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('timeout', 'AbortError'))))
    })
    const result = postDocument(document()).then(() => null, error => error)
    await vi.advanceTimersByTimeAsync(10_001); await vi.advanceTimersByTimeAsync(4_999)
    expect(await result).toMatchObject({ outcomeUnknown: true })
  })
  it('取消流式回执释放reader，超过12MiB在有界读取后拒绝', async () => {
    let reads = 0, cancelled = false
    server(() => new Response(new ReadableStream<Uint8Array>({ pull(controller) { reads++; controller.enqueue(new Uint8Array(64 * 1024)) }, cancel() { cancelled = true } }), { headers: { 'Content-Type': 'application/json' } }))
    await expect(postDocument(document())).rejects.toMatchObject({ outcomeUnknown: false })
    expect(reads).toBeLessThanOrEqual(194); expect(cancelled).toBe(true)
  })
  it.each([4 * 1024 * 1024 + 1, 12 * 1024 * 1024])('信封元数据超过文档上限但未超过回执边界时完整读取：%i字节', async bytes => {
    const payload = JSON.stringify({ code: 0, data: receipt(document(), null) })
    const padding = bytes - new TextEncoder().encode(payload).length
    expect(padding).toBeGreaterThan(0)
    server(() => new Response(payload + ' '.repeat(padding), { headers: { 'Content-Type': 'application/json' } }))
    const state = createComposerState(); await loadComposerDocument(state, 'scene-1')
    expect(snapshot(state)).toEqual(document()); expect(state.session.mode).toBe('draft')
  })
  it('回执超过12MiB一个字节明确拒绝且不覆盖当前场景', async () => {
    const payload = JSON.stringify({ code: 0, data: receipt(document(), null) })
    const padding = 12 * 1024 * 1024 + 1 - new TextEncoder().encode(payload).length
    server(() => new Response(payload + ' '.repeat(padding), { headers: { 'Content-Type': 'application/json' } }))
    const state = createComposerState(), before = state.name
    await expect(loadComposerDocument(state, 'scene-1')).rejects.toMatchObject({ outcomeUnknown: false })
    expect(state.name).toBe(before); expect(state.actors).toHaveLength(0)
  })
  it.each(['duplicate', 'escaped-duplicate', 'nonfinite'])('整个回执严格拒绝重复或非有限值：%s', async mode => {
    const text = mode === 'duplicate' ? '{"code":0,"code":0,"data":{}}'
      : mode === 'escaped-duplicate' ? '{"code":0,"\\u0063ode":0,"data":{}}' : '{"code":0,"data":{},"hidden":1e400}'
    const calls = server(() => new Response(text, { headers: { 'Content-Type': 'application/json' } }))
    await expect(postDocument(document())).rejects.toMatchObject({ outcomeUnknown: false }); expect(calls).toHaveLength(1)
  })
})

describe('只读旧格式与可用目录', () => {
  it('旧格式完整保留原文和缺项，原生资料不伪装成制作文档', async () => {
    const original = { schemaVersion: '1.0', retained: ['exact evidence'] }
    server(() => response({ scenarioId: 'legacy-id', versionId: null, version: 1, readOnly: true, source: 'legacy', engineVerified: false,
      warnings: ['须核对资产与时长'], originalSnapshot: original, draft: { name: '旧记录', actors: [{ id: 'ego', role: 'ego', kind: 'vehicle', blueprintId: 'vehicle.legacy', pose: { x: 1, y: 2, z: 3, yawDeg: 10 }, speedMps: 0, route: [], assetId: null, assetVersion: null, legacyBehavior: 'idle', legacyTrigger: null }],
        road: { mapName: 'Town03', roadMu: .3 }, environment: { weather: 'rain' }, provenance: { source: 'legacy-snapshot', sourceSha256: SHA } } }))
    const s = createComposerState(); await loadComposerDocument(s, 'legacy-id')
    expect(s.session.mode).toBe('legacy'); expect(s.session.originalSnapshot).toEqual(original)
    expect(s.session.migrationDraft?.durationS).toBeUndefined(); expect(s.session.migrationDraft?.actors[0]?.assetVersion).toBeUndefined()
    await expect(saveComposerAsNew(s)).rejects.toThrow('解析'); expect(s.session.readOnly).toBe(true)
  })
  it('列表分页只取明确身份元数据，版本目录不使用snapshot来替代精确读取', async () => {
    const calls = server(path => path.startsWith('/api/v1/scenarios?') ? response({ scenarios: [{ id: 'scene-1', name: '主平台场景', version: 2, currentVersionId: 'version-2', map: { mapId: 'Town03' }, status: 'active', updatedAt: '2026-12-21', sourceKind: 'authored' }], total: 1, offset: 0, limit: 50 })
      : response({ versions: [{ id: 'version-2', scenarioId: 'scene-1', version: 'v2', createdAt: '2026-12-21', snapshot: { malicious: 'ignored' } }], total: 1 }))
    expect((await listComposerScenes()).scenarios[0]!.id).toBe('scene-1')
    expect(await listComposerVersions('scene-1')).toEqual([{ id: 'version-2', scenarioId: 'scene-1', version: 'v2', createdAt: '2026-12-21' }])
    expect(calls[0]!.path).toBe('/api/v1/scenarios?summary=true&offset=0&limit=50')
    expect(calls[1]!.path).toBe('/api/v1/scenarios/scene-1/versions?summary=true')
  })
  it('目录错误场景身份被拒绝，错误分页不会触发网络调用', async () => {
    const calls = server(() => response({ versions: [{ id: 'v1-id', scenarioId: 'other', version: 'v1', createdAt: '2026-12-21' }], total: 1 }))
    await expect(listComposerVersions('scene-1')).rejects.toThrow('身份')
    await expect(listComposerScenes({ offset: -1 })).rejects.toBeInstanceOf(SceneDocumentFailure); expect(calls).toHaveLength(1)
  })
})
