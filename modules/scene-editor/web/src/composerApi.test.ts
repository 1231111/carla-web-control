import { createHash } from 'node:crypto'
import { describe, expect, it, vi } from 'vitest'
import { comparableDocument, ComposerFailure, createComposerApi } from './composerApi'
import type { SceneDocument } from './sceneComposer'

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value))
export function sceneDocument(): SceneDocument {
  return { schemaVersion: 'aw-hil.scene-document/1', name: '生产场景草稿',
    coordinateSystem: { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' },
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .8, segments: [] },
    actors: [{ id: 'ego', role: 'ego', kind: 'vehicle', name: '测试主车', assetId: 'vehicle-1', assetVersion: 1,
      blueprintId: 'vehicle.tesla.model3', dynamicsProfile: { resourceId: 'profile-1', resourceVersion: 3, resourceType: 'vehicle' },
      pose: { x: 0, y: 0, z: 0, yawDeg: 90 }, speedMps: 0, route: [], behaviors: [] }],
    environment: { weather: 'clear' }, durationS: 60, provenance: { source: 'test-fixture' } }
}
export const validated = (document: SceneDocument) => ({ contract: 'aw-hil.scene-document/1' as const,
  sha256: createHash('sha256').update(comparableDocument(document)).digest('hex'), document: clone(document) })
const reply = (data: unknown, status = 200, extra = {}) => new Response(JSON.stringify({ code: status === 200 ? 0 : status,
  message: '测试回执', data, ...extra }), { status, headers: { 'Content-Type': 'application/json' } })
function fixture() {
  let draft = sceneDocument(), version = 1
  const calls: { path: string; method: string; body?: any; signal?: AbortSignal | null }[] = []
  const versions = new Map<string, SceneDocument>([['version-1', clone(draft)]])
  function record(doc: SceneDocument, id: string | null = null) {
    return { ...validated(doc), scenarioId: 'scene-1', versionId: id, version: id ? `v${id.split('-')[1]}` : null,
      readOnly: id !== null, engineVerified: false }
  }
  const fetcher = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input), method = init.method || 'GET', body = init.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, method, body, signal: init.signal })
    if (path.endsWith('/validate')) return reply(validated(body))
    if (path === '/api/v1/scenarios') return reply({ scenarios: [
      { id: 'scene-1', name: draft.name, snapshot: { metadata: { source: 'scene-editor-document/1', authoringDocument: validated(draft) } }, currentVersionId: `version-${version}`, updatedAt: '2026-12-22T00:00:00Z' },
      { id: 'native-scene', name: '原生场景', snapshot: { metadata: { source: 'native' } } }] })
    if (path === '/api/v1/scenarios/scene-1/versions') return reply({ versions: [...versions].map(([id, doc]) => ({ id, scenarioId: 'scene-1', version: 'v' + id.split('-')[1], snapshot: { metadata: { authoringDocument: validated(doc) } } })) })
    if (method === 'POST' && path === '/api/v1/scene-editor/documents') {
      draft = clone(body.document); versions.set('version-1', clone(draft))
      return reply({ ...record(draft, 'version-1'), storageVerified: true })
    }
    if (method === 'PUT') {
      if (body.baseSha256 !== validated(draft).sha256) return reply(null, 409, { outcomeUnknown: false })
      draft = clone(body.document); return reply({ ...record(draft), storageVerified: true })
    }
    if (method === 'POST' && path.endsWith('/versions')) {
      if (body.baseSha256 !== validated(draft).sha256) return reply(null, 412, { outcomeUnknown: false })
      const id = `version-${++version}`; versions.set(id, clone(draft)); return reply({ ...record(draft, id), storageVerified: true })
    }
    const match = path.match(/\/documents\/scene-1(?:\/versions\/([^/]+))?$/)
    if (match) return reply(record(match[1] ? versions.get(match[1])! : draft, match[1] || null))
    throw new Error('Unexpected fixture path ' + path)
  }) as unknown as typeof fetch
  return { api: createComposerApi(fetcher), fetcher, calls, record, setDraft: (value: SceneDocument) => { draft = clone(value) } }
}

describe('场景库受控通信', () => {
  it('首次创建独立读首版和草稿，后续更新同一编号而不重复创建', async () => {
    const f = fixture(), created = await f.api.create(sceneDocument())
    expect(created.scenarioId).toBe('scene-1'); expect(created.readOnly).toBe(false)
    expect(created.lastPublishedVersionId).toBe('version-1')
    const changed = sceneDocument(); changed.actors[0]!.pose.x = 10
    const saved = await f.api.update(created.scenarioId, changed, created.sha256)
    expect(saved.document.actors[0]!.pose.x).toBe(10)
    expect(f.calls.filter(call => call.method === 'POST' && call.path === '/api/v1/scene-editor/documents')).toHaveLength(1)
    const write = f.calls.find(call => call.method === 'PUT')!
    expect(write.path).toBe('/api/v1/scene-editor/documents/scene-1'); expect(write.body.baseSha256).toBe(created.sha256)
    expect(f.calls.some(call => call.method === 'GET' && call.path.endsWith('/versions/version-1'))).toBe(true)
    expect(f.calls.every(call => call.signal instanceof AbortSignal)).toBe(true)
  })
  it('列表只返回制作场景，历史只读并保留不可变编号', async () => {
    const f = fixture()
    expect((await f.api.listScenes()).map(row => row.id)).toEqual(['scene-1'])
    const history = await f.api.read('scene-1', 'version-1')
    expect(history.readOnly).toBe(true); expect(history.versionId).toBe('version-1')
    expect(history.document.actors[0]!.dynamicsProfile?.resourceVersion).toBe(3)
    expect((await f.api.listVersions('scene-1'))[0]?.id).toBe('version-1')
  })
  it('发布当前草稿后独立读指定版本，不冒充更新草稿', async () => {
    const f = fixture(), draft = await f.api.read('scene-1')
    const published = await f.api.publish('scene-1', draft.sha256)
    expect(published.readOnly).toBe(true); expect(published.versionId).toBe('version-2')
    expect(f.calls.filter(call => call.method === 'POST' && call.path.endsWith('/versions'))).toHaveLength(1)
    expect(f.calls.at(-2)?.path).toBe('/api/v1/scene-editor/documents/scene-1/versions/version-2')
  })
  it('409冲突明确未写，不自动重试', async () => {
    const f = fixture(), doc = sceneDocument()
    await expect(f.api.update('scene-1', doc, '0'.repeat(64))).rejects.toMatchObject({ status: 409, outcomeUnknown: false })
    expect(f.calls.filter(call => call.method === 'PUT')).toHaveLength(1)
  })
  it('读回文档与服务端规范化或摘要不一致时拒绝', async () => {
    const f = fixture(), good = f.record(sceneDocument())
    const fetcher = vi.fn(async (input: RequestInfo | URL) => String(input).endsWith('/validate')
      ? reply(validated(sceneDocument())) : reply({ ...good, sha256: '0'.repeat(64) })) as unknown as typeof fetch
    await expect(createComposerApi(fetcher).read('scene-1')).rejects.toThrow('摘要')
  })
  it('同一内容返回错误场景或历史身份仍拒绝', async () => {
    const f = fixture()
    for (const patch of [{ scenarioId: 'another-scene' }, { versionId: 'version-1' }, { readOnly: true }, { engineVerified: true }]) {
      await expect(createComposerApi((async () => reply({ ...f.record(sceneDocument()), ...patch })) as typeof fetch).read('scene-1')).rejects.toThrow('身份')
    }
  })
  it('写后独立读回损坏会保留目标摘要并标记未知，不重发POST', async () => {
    const f = fixture(), doc = sceneDocument(), calls: string[] = []
    const fetcher = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const method = init.method || 'GET'; calls.push(method + ' ' + input)
      if (String(input).endsWith('/validate')) return reply(validated(JSON.parse(String(init.body))))
      if (method === 'POST') return reply({ ...f.record(doc, 'version-1'), storageVerified: true })
      const bad = clone(doc); bad.name = '损坏场景'
      return reply(f.record(bad, 'version-1'))
    }) as unknown as typeof fetch
    await expect(createComposerApi(fetcher).create(doc)).rejects.toMatchObject({ outcomeUnknown: true, scenarioId: 'scene-1', versionId: 'version-1', expected: validated(doc) })
    expect(calls.filter(call => call === 'POST /api/v1/scene-editor/documents')).toHaveLength(1)
  })
  it('发送后断线标未知，预先取消不会开始写入', async () => {
    const doc = sceneDocument(), sent: string[] = []
    const fetcher = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
      sent.push(String(input))
      if (String(input).endsWith('/validate')) return reply(validated(doc))
      throw new TypeError('network interrupted')
    }) as typeof fetch
    await expect(createComposerApi(fetcher).create(doc)).rejects.toMatchObject({ outcomeUnknown: true })
    const controller = new AbortController(); controller.abort()
    await expect(createComposerApi(fetcher).create(doc, controller.signal)).rejects.toMatchObject({ outcomeUnknown: false })
    expect(sent.filter(path => path === '/api/v1/scene-editor/documents')).toHaveLength(1)
  })
  it('超限回执、非JSON和非有限输入均拒绝', async () => {
    const oversized = (async () => new Response('x', { headers: { 'Content-Type': 'application/json', 'Content-Length': '9999999' } })) as typeof fetch
    await expect(createComposerApi(oversized).read('scene-1')).rejects.toThrow('大小')
    await expect(createComposerApi((async () => new Response('<html/>')) as typeof fetch).read('scene-1')).rejects.toThrow('类型')
    expect(() => comparableDocument({ n: NaN })).toThrow('非有限')
  })
  it('字段顺序不产生伪修改，数值和动力学精确版本变化可比较', () => {
    expect(comparableDocument({ a: 1, b: { x: -0, y: 2 }, absent: undefined })).toBe(comparableDocument({ b: { y: 2, x: 0 }, a: 1 }))
    expect(comparableDocument({ reference: { resourceVersion: 1 } })).not.toBe(comparableDocument({ reference: { resourceVersion: 2 } }))
  })
})


it('身份校验明确未转发的503不锁未知写，普通业务503仍保留未知', async () => {
  const doc = sceneDocument()
  for (const identity of [true, false]) {
    const fetcher = vi.fn(async (input: RequestInfo | URL) => String(input).endsWith('/validate')
      ? reply(validated(doc)) : reply(null, 503, { outcomeUnknown: false, ...(identity ? { contract: 'aw-hil.scene-editor-session/1' } : {}) })) as unknown as typeof fetch
    await expect(createComposerApi(fetcher).create(doc)).rejects.toMatchObject({ status: 503, outcomeUnknown: !identity })
    expect(fetcher).toHaveBeenCalledTimes(2)
  }
})
