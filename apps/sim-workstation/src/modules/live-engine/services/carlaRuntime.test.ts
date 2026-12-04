import { afterEach, describe, expect, it, vi } from 'vitest'
import { carlaRuntimeApi } from './carlaRuntime'
const status = { connected: false, ego: null, camera_geometry: null, connected_at: null }
const runtime = (running = true, rpc = true) => ({ running, rpc_port_open: rpc })
const response = (value: unknown, code = 200) => new Response(JSON.stringify(value), { status: code, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { vi.unstubAllGlobals() })

describe('显式CARLA启动连接协议', () => {
  it('运行状态仅读，契约缺失不能冒充未启动', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(runtime(false, false))).mockResolvedValueOnce(response({}))
    vi.stubGlobal('fetch', fetch)
    expect(await carlaRuntimeApi.getStatus()).toEqual(runtime(false, false))
    expect(fetch.mock.calls[0][0]).toBe('/engine-api/runtime/status')
    await expect(carlaRuntimeApi.getStatus()).rejects.toThrow('缺少真实进程或RPC观测')
  })
  it('连接前复核现有会话和RPC，只发送一次明确连接POST', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response(runtime()))
      .mockResolvedValueOnce(response({ ok: true, accepted: true, operation: { id: 'op1', status: 'queued' } }))
    vi.stubGlobal('fetch', fetch)
    await carlaRuntimeApi.connect(status)
    expect(fetch.mock.calls.map(c => c[0])).toEqual(['/engine-api/status', '/engine-api/runtime/status', '/engine-api/connect'])
    expect(fetch.mock.calls.map(c => c[1].method)).toEqual([undefined, undefined, 'POST'])
  })
  it('已连接、换来源或RPC未就绪时不POST，不会接管现有世界', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response({ ...status, connected: true, ego: { id: 3 } }))
      .mockResolvedValueOnce(response({ ...status, ego: { id: 5 } }))
      .mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response(runtime(true, false)))
    vi.stubGlobal('fetch', fetch)
    await expect(carlaRuntimeApi.connect(status)).rejects.toThrow('已有真实会话')
    await expect(carlaRuntimeApi.connect(status)).rejects.toThrow('来源已变化')
    await expect(carlaRuntimeApi.connect(status)).rejects.toThrow('RPC尚不可用')
    expect(fetch.mock.calls.every(c => c[1].method !== 'POST')).toBe(true)
  })
  it('已运行不重复启动，显式启动需收到实际runtime回执', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response(runtime()))
      .mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response(runtime(false, false)))
      .mockResolvedValueOnce(response({ ok: true, runtime: runtime(true, false) }))
    vi.stubGlobal('fetch', fetch)
    await expect(carlaRuntimeApi.start(status)).rejects.toThrow('后台已运行')
    await carlaRuntimeApi.start(status)
    expect(fetch.mock.calls.filter(c => c[1].method === 'POST').map(c => c[0])).toEqual(['/engine-api/runtime/start'])
  })
  it('全局单在途不排队；只读预检取消后不能继续POST', async () => {
    let resolve!: (value: Response) => void
    const fetch = vi.fn().mockReturnValueOnce(new Promise<Response>(yes => { resolve = yes }))
    vi.stubGlobal('fetch', fetch)
    const controller = new AbortController(), first = carlaRuntimeApi.connect(status, controller.signal)
    await expect(carlaRuntimeApi.start(status)).rejects.toThrow('未将新操作排队')
    const check = expect(first).rejects.toMatchObject({ name: 'AbortError' })
    controller.abort(); resolve(response(status)); await check
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})
