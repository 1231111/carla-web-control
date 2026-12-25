import { createHash } from 'node:crypto'
import { effectScope, reactive } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { geometryBounds, meshStrip, readRoadFile, resizeFromHandle, roadDownload, useRoadDraft,
  type RoadArtifact, type RoadRequest, type XY } from './roads'

describe('真实路网预览坐标与模板尺寸', () => {
  it('ENU 转换保持三角面朝向和原始尺寸，不归一化道路宽度', () => {
    const mesh = meshStrip([[0, 2], [10, 2]], [[0, -2], [10, -2]])
    expect([...mesh.slice(0, 9)]).toEqual([0, 0, -2, 0, 0, 2, 10, 0, -2])
    expect(mesh.length).toBe(18)
    expect(() => meshStrip([[0, 0]], [])).toThrow('采样不一致')
    expect(() => meshStrip([[0, 0], [NaN, 0]], [[0, 1], [1, 1]])).toThrow('非法坐标')
  })
  it('尺寸手柄产生新制作参数，边界由生成器明确拒绝而非暗自截断', () => {
    const value: RoadRequest = { parameters: { template: 'curve', lengthM: 100, radiusM: 60,
      lanesPerDirection: 2, laneWidthM: 3.5, signals: [] }, roadMu: .4, segments: [] }
    const next = resizeFromHandle(value, 'radius', 25)
    expect(next.parameters.radiusM).toBe(25)
    expect(value.parameters.radiusM).toBe(60)
    expect(next.roadMu).toBe(.4)
    expect(() => resizeFromHandle(value, 'length', Infinity)).toThrow('有限')
  })
  it('空道路没有伪造默认路网', () => {
    expect(geometryBounds({ roads: [], signals: [] })).toBeNull()
  })
  it('大路网逐点求边界，不会因展开坐标数组导致调用栈溢出', () => {
    const edge = Array.from({ length: 75000 }, (_, i): XY => [i, 1])
    const lane = { id: 1, widthM: 3.5, type: 'driving', marking: 'solid', centerline: [], leftEdge: edge, rightEdge: edge }
    expect(geometryBounds({ roads: [{ id: '0', name: '', junctionId: '-1', lengthM: 74999,
      centerline: [], lanes: [lane] }], signals: [] })).toEqual({ x: 37499.5, y: 1, span: 74999 })
  })
})

// In-memory transport fixtures test browser state transitions only. The offline XML validator is tested by the API.
const contract = 'aw-hil.road-authoring/1'
const defaults: RoadRequest = { parameters: { template: 'straight', lengthM: 120, lanesPerDirection: 1,
  laneWidthM: 3.5, marking: 'solid', signals: [] }, roadMu: .8, segments: [] }
const digest = (text: string) => createHash('sha256').update(text).digest('hex')
const xml = '\uFEFF<OpenDRIVE><!--外部原件--></OpenDRIVE>\r\n'
function fixture(input: RoadRequest, imported?: string): RoadArtifact {
  const xodr = imported || `<OpenDRIVE><!--${input.parameters.lengthM}--></OpenDRIVE>`
  const sha256 = digest(xodr)
  return {
    xodr, sha256, engineVerified: false, storageVerified: false,
    ...(!imported && { sourceToolVersion: 'fixture', sourceXodr: 'source', sourceXodrSha256: digest('source') }),
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: sha256,
      sourceFileId: sha256, roadMu: input.roadMu, segments: input.segments,
      ...(!imported && { parameters: input.parameters }) },
    validation: { passed: true, sha256, checks: [{ name: 'fixture', passed: true }],
      roads: 1, lengthM: 120, junctions: 0, connections: 0 },
    preview: { roads: [{ id: '0', name: '', junctionId: '-1', lengthM: 120, centerline: [], lanes: [] }], signals: [] },
  }
}
function ok(data: object) {
  return Response.json({ code: 0, data: { contract, engineVerified: false, ...data } })
}
function deferred() {
  let respond!: (value: Response) => void
  const promise = new Promise<Response>(resolve => { respond = resolve })
  return { promise, respond }
}
function setup(handler: (path: string, init: RequestInit) => Response | Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    const path = url.split('/').pop()!
    if (path === 'templates') return ok({ templates: [{ name: '直路', id: 'straight', defaults }] })
    return handler(path, init)
  }))
  const scope = effectScope()
  scopes.push(scope)
  return scope.run(useRoadDraft)!
}
const scopes: ReturnType<typeof effectScope>[] = []
afterEach(() => { while (scopes.length) scopes.pop()!.stop() })

describe('道路原件字节与摘要', () => {
  it('保留 UTF-8 字节序标记、中文和换行，拒绝非法字节', async () => {
    expect(await readRoadFile(new File([xml], '道路.XODR'))).toEqual({ xodr: xml, sha256: digest(xml) })
    await expect(readRoadFile(new File([new Uint8Array([255])], '错误.xodr'))).rejects.toThrow('无效 UTF-8')
  })
  it('下载必须同时核对版本、摘要头和实际原件字节', async () => {
    const target = fixture(defaults, xml), signal = new AbortController().signal
    const send = (text: string, sha: string) => vi.stubGlobal('fetch', async () =>
      new Response(text, { headers: { 'X-Road-Contract': contract, 'X-Road-Sha256': sha } }))
    send(xml, target.sha256)
    const file = await roadDownload(target, signal)
    expect(new Uint8Array(await file.blob.arrayBuffer())).toEqual(new TextEncoder().encode(xml))
    send(xml.slice(1), target.sha256)
    await expect(roadDownload(target, signal)).rejects.toThrow('已取消下载')
    send(xml, '0'.repeat(64))
    await expect(roadDownload(target, signal)).rejects.toThrow('已取消下载')
  })
})

describe('道路编辑的并发与失败边界', () => {
  it('初次模板断连后可手工重连，自动生成经过原件校验的道路', async () => {
    let templateReads = 0, generations = 0
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      if (url.endsWith('/templates')) {
        if (++templateReads === 1) throw new TypeError('service disconnected')
        return ok({ templates: [{ name: '直路', id: 'straight', defaults }] })
      }
      expect(url).toBe('/api/v1/scene-editor/roads/generate')
      generations++
      return ok(fixture(JSON.parse(String(init.body))))
    }))
    const scope = effectScope(); scopes.push(scope)
    const draft = scope.run(useRoadDraft)!
    await draft.loadTemplates()
    expect(draft.error.value).toBe('道路服务不可用')
    expect(draft.request.value).toBeNull()
    expect(generations).toBe(0)
    await draft.loadTemplates()
    expect(draft.error.value).toBe('')
    expect(draft.connecting.value).toBe(false)
    await vi.waitFor(() => expect(draft.usable.value).toBe(true))
    expect(templateReads).toBe(2)
    expect(generations).toBe(1)
    expect(draft.artifact.value!.sha256).toBe(digest(draft.artifact.value!.xodr))
  })
  it('真实响应式参数可复制，旧生成完成时只应用最新请求', async () => {
    const first = deferred()
    const draft = setup((_, init) => {
      const input = JSON.parse(String(init.body))
      return input.parameters.lengthM === 120 ? first.promise : ok(fixture(input))
    })
    await draft.loadTemplates()
    const pending = draft.generate()
    draft.request.value = resizeFromHandle(reactive(draft.request.value!), 'length', 150)
    first.respond(ok(fixture(defaults)))
    await pending
    expect(draft.artifact.value).toBeNull()
    await vi.waitFor(() => expect(draft.usable.value).toBe(true))
    expect(draft.artifact.value!.road.parameters!.lengthM).toBe(150)
  })
  it('参数改回原值后重新校验，失败不能启用旧原件', async () => {
    let valid = true
    const draft = setup(() => ok({ ...fixture(defaults), ...(!valid && { sha256: 'a'.repeat(64) }) }))
    await draft.loadTemplates()
    await draft.generate()
    expect(draft.usable.value).toBe(true)
    draft.request.value!.parameters.lengthM = 150
    draft.request.value!.parameters.lengthM = 120
    expect(draft.usable.value).toBe(false)
    valid = false
    await draft.generate()
    expect(draft.error.value).toContain('摘要不一致')
    expect(draft.usable.value).toBe(false)
  })
  it('导入携带文件原始摘要，编辑摩擦声明仍使用原件，显式选模板才恢复生成', async () => {
    const calls: string[] = []
    const draft = setup((path, init) => {
      calls.push(path)
      const input = JSON.parse(String(init.body))
      if (path === 'import') {
        expect(input.sha256).toBe(digest(xml))
        expect(input.xodr).toBe(xml)
        expect(input).not.toHaveProperty('parameters')
      }
      return ok(fixture(input, input.xodr))
    })
    await draft.loadTemplates()
    draft.external.value = new File([xml], '归档.xodr')
    await draft.generate()
    expect(draft.usable.value).toBe(true)
    draft.request.value!.roadMu = .5
    await draft.generate()
    expect(draft.artifact.value!.road.roadMu).toBe(.5)
    expect(draft.artifact.value!.road.parameters).toBeUndefined()
    draft.choose('straight')
    expect(draft.external.value).toBeNull()
    await draft.generate()
    expect(calls).toEqual(['import', 'import', 'generate'])
  })
  it('保存旧原件时切换道路，即使原回执有效也不把新原件标为已保存', async () => {
    const delayed = deferred()
    const draft = setup((path, init) => path === 'store' ? delayed.promise : ok(fixture(JSON.parse(String(init.body)))))
    await draft.loadTemplates()
    await draft.generate()
    const original = draft.artifact.value!
    const pending = draft.store()
    draft.request.value!.parameters.lengthM = 140
    await draft.generate()
    delayed.respond(ok({ ...original, storageVerified: true }))
    await pending
    expect(draft.artifact.value!.sha256).not.toBe(original.sha256)
    expect(draft.artifact.value!.storageVerified).toBe(false)
    expect(draft.message.value).not.toContain('已保存')
  })
  it.each(['wrong-id', 'wrong-hash', 'unverified', 'timeout', 'unauthorized', 'verified'])(
    '保存不伪造身份或重发，唯有一致回执可确认 %s', async reason => {
      const original = fixture(defaults)
      let writes = 0
      const draft = setup((path, init) => {
        if (path === 'generate') return ok(original)
        writes++
        expect(new Headers(init.headers).has('X-AW-User')).toBe(false)
        if (reason === 'timeout') throw new TypeError('disconnected')
        if (reason === 'unauthorized') return Response.json({ code: 401, outcomeUnknown: false }, { status: 401 })
        return ok({ storageVerified: reason !== 'unverified', sha256: reason === 'wrong-hash' ? '' : original.sha256,
          road: reason === 'wrong-id' ? { ...original.road, sourceFileId: '0'.repeat(64) } : original.road })
      })
      await draft.loadTemplates()
      await draft.generate()
      await draft.store()
      expect(writes).toBe(1)
      expect(draft.artifact.value!.storageVerified).toBe(reason === 'verified')
      if (reason !== 'verified') expect(draft.writeError.value).toContain(reason === 'unauthorized' ? '登录身份' : '结果未知')
    })
})
