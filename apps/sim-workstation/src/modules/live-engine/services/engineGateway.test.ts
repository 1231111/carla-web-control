import { afterEach, describe, expect, it, vi } from 'vitest'
import { createGatewayObserver, currentGatewaySource, fetchEngineGateway, parseEngineGateway, sameGatewaySource } from './engineGateway'

export const gatewayEnvelope = () => ({ code: 0, message: 'success', data: {
  status: 'available', checkedAt: 100, roundTripMs: 2.5, executionReady: false,
  session: { schemaVersion: '1.0', gatewayId: 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', engine: 'carla', connected: true, observedAt: 100,
    source: { worldId: '13359419336507122940', egoId: 34, cameraId: 42 },
    clock: { frame: 17, simulationTime: .85, ageMs: 50 },
    sensors: [{ kind: 'camera', sensorId: 42, parentId: 34, generation: 1, frame: 17, ageMs: 50, status: 'live' }],
    detector: { model: 'YOLOX-S COCO', modelId: 'yolox_s', inputWidth: 640, inputHeight: 640, confidenceThreshold: .35, inferenceMs: 340, measuredHz: 2 },
    capabilities: { observe: true, runLifecycle: false, synchronousStep: false, pause: false, rawRecording: false, algorithmExecution: false },
    limitations: ['Run生命周期尚未接通', '20Hz尚未验证'] }
} })
const response = (value: unknown, code = 200) => new Response(JSON.stringify(value), { status: code, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

describe('统一引擎网关正式契约', () => {
  it('保留64位世界ID的原始字符串和能力false，不把API存活当运行接通', () => {
    const value = parseEngineGateway(gatewayEnvelope())
    expect(value.session.source.worldId).toBe('13359419336507122940')
    expect(value.executionReady).toBe(false)
    expect(value.session.capabilities.runLifecycle).toBe(false)
  })
  it('拒绝旧status、数字世界ID、布尔Actor、NaN和缺失字段，不自动适配冒充正式契约', () => {
    expect(() => parseEngineGateway({ connected: true, ego: { id: 34 } })).toThrow('契约无效')
    for (const change of [
      (v: any) => { v.data.session.schemaVersion = '2.0' },
      (v: any) => { v.data.session.source.worldId = 13359419336507122940 },
      (v: any) => { v.data.session.source.worldId = '013359419336507122940' },
      (v: any) => { v.data.session.source.worldId = '18446744073709551616' },
      (v: any) => { v.data.session.gatewayId = 'not-a-uuid' },
      (v: any) => { v.data.session.source.egoId = true },
      (v: any) => { v.data.session.clock.simulationTime = Number.NaN },
      (v: any) => { delete v.data.session.clock.ageMs },
      (v: any) => { v.data.session.capabilities.pause = 'false' },
      (v: any) => { delete v.data.session.detector.measuredHz },
      (v: any) => { v.data.session.detector.inputWidth = 0 },
      (v: any) => { v.data.executionReady = true },
    ]) {
      const value = gatewayEnvelope(); change(value)
      expect(() => parseEngineGateway(value)).toThrow('契约无效')
    }
  })
  it('独立升级可声明新能力，但观察响应仍不表示已就绪执行', () => {
    const value = gatewayEnvelope(); value.data.session.capabilities.runLifecycle = true
    const parsed = parseEngineGateway(value)
    expect(parsed.session.capabilities.runLifecycle).toBe(true); expect(parsed.executionReady).toBe(false)
  })
  it('仅GET管理端正式网关，503不回退legacy/演示，也不重试', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(gatewayEnvelope())).mockResolvedValueOnce(response({ message: '引擎网关未加载新接口' }, 503))
    vi.stubGlobal('fetch', fetch)
    expect((await fetchEngineGateway()).session.detector.modelId).toBe('yolox_s')
    await expect(fetchEngineGateway()).rejects.toThrow('未加载新接口')
    expect(fetch).toHaveBeenCalledTimes(2)
    for (const [url, options] of fetch.mock.calls) { expect(url).toBe('/api/v1/engine/gateway'); expect(options.method).toBe('GET') }
  })
  it('四秒截止且外部取消不留下计时器或发起重试', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn((_url, init) => new Promise<Response>((_resolve, reject) => init.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))))
    vi.stubGlobal('fetch', fetch)
    const pending = fetchEngineGateway(), rejected = expect(pending).rejects.toThrow('不会回退演示')
    await vi.advanceTimersByTimeAsync(4000); await rejected
    expect(fetch).toHaveBeenCalledTimes(1); expect(vi.getTimerCount()).toBe(0)
    const outside = new AbortController(), cancelled = fetchEngineGateway(outside.signal)
    const cancelledCheck = expect(cancelled).rejects.toMatchObject({ name: 'AbortError' })
    outside.abort(); await cancelledCheck
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('会话核验生命周期与来源保护', () => {
  it('单在途不排队，失效或卸载后的晚响应不得回写', async () => {
    let resolve!: (value: ReturnType<typeof parseEngineGateway>) => void
    const load = vi.fn((_signal?: AbortSignal) => new Promise<ReturnType<typeof parseEngineGateway>>(yes => { resolve = yes }))
    const observer = createGatewayObserver(load)
    const first = observer.refresh(), second = observer.refresh()
    expect(first).toBe(second)
    await Promise.resolve(); expect(load).toHaveBeenCalledTimes(1)
    observer.invalidate(); expect(load.mock.calls[0]?.[0]?.aborted).toBe(true)
    resolve(parseEngineGateway(gatewayEnvelope())); await first
    expect(observer.observation.value).toBeNull()
    const last = observer.refresh(); await Promise.resolve(); observer.dispose()
    resolve(parseEngineGateway(gatewayEnvelope())); await last
    expect(observer.observation.value).toBeNull(); expect(observer.receivedAt.value).toBeNull()
    await observer.refresh(); expect(load).toHaveBeenCalledTimes(2)
  })
  it('刷新立即清除旧确认，错误不保留上次成功值', async () => {
    const load = vi.fn().mockResolvedValueOnce(parseEngineGateway(gatewayEnvelope())).mockRejectedValueOnce(new Error('当前网关不可用'))
    const observer = createGatewayObserver(load, () => 50)
    await observer.refresh(); expect(observer.receivedAt.value).toBe(50)
    const next = observer.refresh(); expect(observer.observation.value).toBeNull()
    await next; expect(observer.observation.value).toBeNull(); expect(observer.error.value).toBe('当前网关不可用')
  })
  it('独立传感器来源优先，旧整包/失联/过期/精度丢失的世界ID不能误核验', () => {
    const current = { worldId: '13359419336507122940', egoId: 34, cameraId: 42 }
    const oldStatus = { connected: true, world_id: '100', ego: { id: 35 }, camera_geometry: { camera_id: 43 }, status_freshness: { age_ms: 20 } }
    const feed = { session: { world_id: current.worldId, ego_id: 34, camera_id: 42, active: true },
      engineHealth: { connected: true, world_id: current.worldId }, engineHealthReceivedAtMs: 100 }
    expect(currentGatewaySource(oldStatus, feed, 0, 200)).toEqual(current)
    expect(currentGatewaySource(oldStatus, { ...feed, session: { ...feed.session, active: false } }, 0, 200)).toBeNull()
    expect(currentGatewaySource(oldStatus, feed, 0, 3200)).toBeNull()
    expect(currentGatewaySource({ ...oldStatus, world_id: 13359419336507122940 }, null, 100, 200)).toBeNull()
    expect(currentGatewaySource(oldStatus, null, 0, 1600)).toBeNull()
    expect(sameGatewaySource(current, { ...current, cameraId: 43 })).toBe(false)
  })
})
