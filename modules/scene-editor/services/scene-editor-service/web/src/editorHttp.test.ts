import { afterEach, describe, expect, it, vi } from 'vitest'
import { editorJsonRequest, parseEditorJson } from './editorHttp'

const options = { timeoutMs: 20_000, maxBytes: 1024 }
const bytes = (text: string) => new TextEncoder().encode(text)
function response(text = '{"code":0}', headers: HeadersInit = { 'content-type': 'application/json' }) { return new Response(text, { headers }) }
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('编辑器有限JSON请求', () => {
  it('正文读取包含在单个总时限内，超时取消永不结束流且释放reader', async () => {
    vi.useFakeTimers(); const cancel = vi.fn(), stream = new ReadableStream<Uint8Array>({ cancel })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })))
    const pending = editorJsonRequest('/fixture', options); const rejected = expect(pending).rejects.toMatchObject({ outcomeUnknown: false })
    await vi.advanceTimersByTimeAsync(20_000); await rejected
    expect(cancel).toHaveBeenCalledTimes(1); expect(stream.locked).toBe(false); expect(vi.getTimerCount()).toBe(0)
  })
  it('即使transport不响应abort也有限结束，迟到正文被取消', async () => {
    vi.useFakeTimers(); let resolve!: (value: Response) => void
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(done => { resolve = done })))
    const pending = editorJsonRequest('/fixture', options), rejected = expect(pending).rejects.toThrow('总时限')
    await vi.advanceTimersByTimeAsync(20_001); await rejected
    const cancel = vi.fn(); resolve(new Response(new ReadableStream<Uint8Array>({ cancel })))
    await Promise.resolve(); expect(cancel).toHaveBeenCalledTimes(1); expect(vi.getTimerCount()).toBe(0)
  })
  it('读取中取消会取消stream，预取消不发请求且写结果确定未提交', async () => {
    const controller = new AbortController(), cancel = vi.fn(), stream = new ReadableStream<Uint8Array>({ cancel })
    const transport = vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })); vi.stubGlobal('fetch', transport)
    const pending = editorJsonRequest('/fixture', { ...options, signal: controller.signal, writing: true })
    const rejected = expect(pending).rejects.toMatchObject({ outcomeUnknown: true })
    await Promise.resolve(); await Promise.resolve(); controller.abort(); await rejected
    expect(cancel).toHaveBeenCalledTimes(1); expect(stream.locked).toBe(false)
    await expect(editorJsonRequest('/fixture', { ...options, signal: controller.signal, writing: true })).rejects.toMatchObject({ outcomeUnknown: false })
    expect(transport).toHaveBeenCalledTimes(1)
  })
  it('无Content-Length仍逐块阻止超限并释放流', async () => {
    const cancel = vi.fn(); let index = 0
    const stream = new ReadableStream<Uint8Array>({ pull(controller) { controller.enqueue(bytes(index++ ? 'x'.repeat(600) : 'x'.repeat(600))) }, cancel })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })))
    await expect(editorJsonRequest('/fixture', { ...options, writing: true })).rejects.toMatchObject({ outcomeUnknown: true })
    expect(cancel).toHaveBeenCalledTimes(1); expect(stream.locked).toBe(false)
  })
  it.each<Record<string, string>>([
    { 'content-type': 'text/html' }, { 'content-type': 'application/json', 'content-encoding': 'gzip' },
    { 'content-type': 'application/json', 'content-length': '1025' }, { 'content-type': 'application/json', 'content-length': 'invalid' },
  ])('拒绝错误media/encoding/声明长度并取消正文：%j', async headers => {
    const cancel = vi.fn(), stream = new ReadableStream<Uint8Array>({ cancel })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(stream, { headers })))
    await expect(editorJsonRequest('/fixture', options)).rejects.toThrow()
    expect(cancel).toHaveBeenCalledTimes(1); expect(stream.locked).toBe(false)
  })
  it('读取故障和非法UTF8/JSON不能变成成功写回', async () => {
    const cancel = vi.fn(), stream = new ReadableStream<Uint8Array>({ start(controller) { controller.error(new Error('body disconnected')) }, cancel })
    const transport = vi.fn().mockResolvedValueOnce(new Response(stream, { headers: { 'content-type': 'application/json' } }))
      .mockResolvedValueOnce(new Response(new Uint8Array([0xff]), { headers: { 'content-type': 'application/json' } })).mockResolvedValueOnce(response('{'))
    vi.stubGlobal('fetch', transport)
    for (let i = 0; i < 3; i++) await expect(editorJsonRequest('/fixture', { ...options, writing: true })).rejects.toMatchObject({ outcomeUnknown: true })
    expect(stream.locked).toBe(false); expect(transport).toHaveBeenCalledTimes(3)
  })
  it('成功与明确HTTP拒绝均保留原status和信封，由领域契约决定写入分类', async () => {
    const transport = vi.fn().mockResolvedValueOnce(response('{"code":0,"data":{}}'))
      .mockResolvedValueOnce(new Response('{"code":409,"outcomeUnknown":false}', { status: 409, headers: { 'content-type': 'application/json' } }))
    vi.stubGlobal('fetch', transport)
    expect((await editorJsonRequest('/fixture', options)).envelope).toEqual({ code: 0, data: {} })
    const rejected = await editorJsonRequest('/fixture', { ...options, writing: true }); expect(rejected.response.status).toBe(409)
    expect(rejected.envelope).toEqual({ code: 409, outcomeUnknown: false }); expect(transport).toHaveBeenCalledTimes(2)
  })
  it('成功完成清理timer及外部abort监听，后续取消不影响已确认读回', async () => {
    vi.useFakeTimers(); const controller = new AbortController(), remove = vi.spyOn(controller.signal, 'removeEventListener')
    vi.stubGlobal('fetch', vi.fn(async () => response()))
    expect((await editorJsonRequest('/fixture', { ...options, signal: controller.signal })).envelope).toEqual({ code: 0 })
    expect(remove).toHaveBeenCalledWith('abort', expect.any(Function)); expect(vi.getTimerCount()).toBe(0)
    controller.abort(); await vi.advanceTimersByTimeAsync(20_001)
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('共用严格JSON解析', () => {
  it.each(['{"a":0,"a":1}', '{"code":0,"\\u0063ode":0}', '{"hidden":1e400}', '{"x":NaN}', '['.repeat(65)+'0'+']'.repeat(65)])('拒绝重复键、非有限值和深度超限：%s', text => {
    expect(() => parseEditorJson(text)).toThrow()
  })
  it('对象字符串中的括号/转义引号不干扰键检查，零与false保留', () => {
    expect(parseEditorJson('{"text":"a}\\\"[,b", "nested":[{"zero":0,"false":false}]}')).toEqual({ text:'a}"[,b', nested:[{ zero:0, false:false }] })
  })
})
