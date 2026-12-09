import { afterEach, describe, expect, it, vi } from 'vitest'
import { assertSameLiveSource, liveEngineApi, liveSourceKey } from './liveEngine'
const status = { connected: true, connected_at: 90, ego: { id: 34 }, camera_geometry: { camera_id: 42 } }
const response = (value: any, code = 200) => new Response(JSON.stringify(value), { status: code, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

describe('既有8001真实车辆控制服务', () => {
  it('相机档提交检查当前来源，只接受所选档位的有界队列回执', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response({
      ok: true, stream: { preset: '720p30' }, accepted: true, operation: { id: 'op-720p30' },
    })).mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response({ ok: true, stream: { preset: 'balanced' } }))
    vi.stubGlobal('fetch', fetch)
    await expect(liveEngineApi.setCameraPreset('720p30', status)).resolves.toBe('op-720p30')
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/engine-api/status', '/engine-api/stream'])
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ preset: '720p30' })
    await expect(liveEngineApi.setCameraPreset('720p30', status)).rejects.toThrow('未确认相机重挂请求')
  })
  it('仅为空世界显式创建自车，保留原生世界编号精度', async () => {
    const empty = { ...status, ego: null }, world = '10810360700293057947'
    const fetch = vi.fn().mockResolvedValueOnce(response(empty))
      .mockResolvedValueOnce(response({ engine: 'carla', source: { egoId: null, worldId: world } }))
      .mockResolvedValueOnce(response({ ok: true, ego: { id: 42 } }))
    vi.stubGlobal('fetch', fetch)
    await expect(liveEngineApi.createEgoIfEmpty(empty, world)).resolves.toBe(42)
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/engine-api/status', '/engine-api/engine/session', '/engine-api/spawn/if-empty'])
    expect(JSON.parse(fetch.mock.calls[2][1].body)).toEqual({ expected_world_id: world })
  })
  it('读取会话期间世界变化时拒绝创建', async () => {
    const empty = { ...status, ego: null }
    const fetch = vi.fn().mockResolvedValueOnce(response(empty))
      .mockResolvedValueOnce(response({ engine: 'carla', source: { egoId: null, worldId: '2' } }))
    vi.stubGlobal('fetch', fetch)
    await expect(liveEngineApi.createEgoIfEmpty(empty, '1')).rejects.toThrow('空车世界')
    expect(fetch).toHaveBeenCalledTimes(2)
  })
  it('旧status无world_id仍可核ego/camera/connection，明确换车就拒绝', () => {
    expect(() => assertSameLiveSource(status, status)).not.toThrow()
    expect(() => assertSameLiveSource(status, { ...status, ego: { id: 35 } })).toThrow('来源已变化')
    expect(() => assertSameLiveSource(liveSourceKey(status), status)).not.toThrow()
    expect(() => assertSameLiveSource({ ego_id: 34, world_id: 'a' }, { ...status, world_id: 'b' })).toThrow('来源已变化')
    expect(() => assertSameLiveSource(status, { ...status, connected: false })).toThrow('尚未就绪')
  })
  it('显式手动控制前GET核当前车辆，POST只一次且不排队', async () => {
    let resolve!: (value: Response) => void
    const waiting = new Promise<Response>(r => { resolve = r })
    const fetch = vi.fn().mockResolvedValueOnce(response(status)).mockReturnValueOnce(waiting)
    vi.stubGlobal('fetch', fetch)
    const first = liveEngineApi.manualControl({ throttle: .2, steer: -.1, brake: 0 }, status)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    await expect(liveEngineApi.setAutopilot(true, status)).rejects.toThrow('未将新指令排队')
    resolve(response({ ok: true })); await first
    expect(fetch.mock.calls.map(c => c[0])).toEqual(['/engine-api/status', '/engine-api/control'])
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ throttle: .2, steer: -.1, brake: 0, reverse: false, hand_brake: false })
  })
  it('来源替换或非法输入不发送POST', async () => {
    const fetch = vi.fn().mockResolvedValue(response({ ...status, ego: { id: 35 } })); vi.stubGlobal('fetch', fetch)
    await expect(liveEngineApi.manualControl({ throttle: Number.NaN, steer: 0, brake: 0 }, status)).rejects.toThrow('有限数值')
    expect(fetch).not.toHaveBeenCalled()
    await expect(liveEngineApi.setAutopilot(true, status)).rejects.toThrow('来源已变化')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('后端HTTP200 ok=false仍是失败，不把错误当执行成功', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(response(status)).mockResolvedValueOnce(response({ ok: false, error: 'RPC control failed' })))
    await expect(liveEngineApi.setAutopilot(true, status)).rejects.toThrow('RPC control failed')
  })
  it('离页或换源取消预检时不继续POST，即使GET迟到仍返回有效状态', async () => {
    let finish!: (value: Response) => void
    const fetch = vi.fn().mockReturnValue(new Promise<Response>(resolve => { finish = resolve })); vi.stubGlobal('fetch', fetch)
    const controller = new AbortController()
    const command = liveEngineApi.manualControl({ throttle: .2, steer: 0, brake: 0 }, status, controller.signal)
    const rejected = expect(command).rejects.toThrow()
    controller.abort(); finish(response(status)); await rejected
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('HTTP错误/超时有边界且不自动重试', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response({ error: 'unavailable' }, 503)); vi.stubGlobal('fetch', fetch)
    await expect(liveEngineApi.getStatus()).rejects.toThrow('unavailable'); expect(fetch).toHaveBeenCalledTimes(1)
    vi.useFakeTimers()
    fetch.mockImplementation((_path, opts) => new Promise((_resolve, reject) => opts.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))))
    const read = liveEngineApi.getStatus(); const check = expect(read).rejects.toThrow('不会自动重发')
    await vi.advanceTimersByTimeAsync(8100); await check
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
