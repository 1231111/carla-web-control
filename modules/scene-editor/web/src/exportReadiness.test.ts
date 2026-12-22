import { afterEach, describe, expect, it, vi } from 'vitest'
import { checkExportReadiness } from './exportReadiness'
import type { SceneDocument } from './sceneComposer'

const document = { name: '检查文档保持原样' } as SceneDocument
const diagnostics = () => ({ contract: 'aw-hil.authoring-export-readiness/1', ready: false,
  checks: [{ name: 'document-contract', passed: true, detail: '完整文档已核对' }],
  issues: [{ field: 'export.compiler', code: 'full-compiler-not-implemented', message: '完整编译尚未实现' }],
  engineVerified: false, productionAccepted: false })
const reply = (data: unknown, status = 200) => new Response(JSON.stringify({ code: status === 200 ? 0 : status,
  message: status === 200 ? '检查完成' : '读取无权限', data }), { status, headers: { 'content-type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())

describe('标准导出只读诊断', () => {
  it('只发送一次完整文档并保留明确的未验证标识', async () => {
    const fetcher = vi.fn(async () => reply(diagnostics()))
    vi.stubGlobal('fetch', fetcher)
    const before = JSON.stringify(document), result = await checkExportReadiness(document, new AbortController().signal)
    expect(result.ready).toBe(false); expect(result.checks[0]?.passed).toBe(true)
    expect(JSON.stringify(document)).toBe(before); expect(fetcher).toHaveBeenCalledTimes(1)
    const [path, options] = fetcher.mock.calls[0] as unknown as [string, RequestInit]
    expect(path).toBe('/api/v1/scene-editor/exports/preflight')
    expect(options.method).toBe('POST'); expect(options.redirect).toBe('error')
    expect(options.credentials).toBe('same-origin'); expect(JSON.parse(String(options.body))).toEqual({ document })
    expect(options.signal).toBeInstanceOf(AbortSignal)
    expect(options.headers).not.toHaveProperty('X-AW-User')
  })
  it('拒绝虚假的可导出、引擎已验收和不完整诊断回执', async () => {
    for (const patch of [{ ready: true }, { engineVerified: true }, { productionAccepted: true },
      { issues: [] }, { checks: [null] }, { checks: [{ name: 'asset', passed: 'yes' }] },
      { issues: [{ field: 'asset', code: 'missing', message: null }] }]) {
      vi.stubGlobal('fetch', vi.fn(async () => reply({ ...diagnostics(), ...patch })))
      await expect(checkExportReadiness(document, new AbortController().signal)).rejects.toThrow('合同')
    }
  })
  it('权限错误明确失败且不重试', async () => {
    const fetcher = vi.fn(async () => reply(null, 403)); vi.stubGlobal('fetch', fetcher)
    await expect(checkExportReadiness(document, new AbortController().signal)).rejects.toThrow('读取无权限')
    expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('拒绝附件或HTML，避免把错误页面当成导出检查', async () => {
    for (const mime of ['text/html', 'application/octet-stream']) {
      vi.stubGlobal('fetch', vi.fn(async () => new Response('not JSON', { headers: { 'content-type': mime } })))
      await expect(checkExportReadiness(document, new AbortController().signal)).rejects.toThrow('类型')
    }
  })
  it('超过回执预算即取消流而不继续累积', async () => {
    const cancel = vi.fn()
    const stream = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(new Uint8Array(1024 * 1024 + 1)) }, cancel,
    })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })))
    await expect(checkExportReadiness(document, new AbortController().signal)).rejects.toThrow('1 MiB')
    expect(cancel).toHaveBeenCalledTimes(1)
  })
  it('文档变化取消后不能接受迟到回执', async () => {
    const controller = new AbortController()
    vi.stubGlobal('fetch', vi.fn(async () => { controller.abort(); return reply(diagnostics()) }))
    await expect(checkExportReadiness(document, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
  })
  it('读取结束前发生取消仍拒绝完整成功回执', async () => {
    const controller = new AbortController(), encoded = new TextEncoder().encode(JSON.stringify({ code: 0, data: diagnostics() }))
    let sent = false
    const stream = new ReadableStream<Uint8Array>({ pull(output) {
      if (!sent) { output.enqueue(encoded); sent = true }
      else { controller.abort(); output.close() }
    } })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })))
    await expect(checkExportReadiness(document, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
  })
})
