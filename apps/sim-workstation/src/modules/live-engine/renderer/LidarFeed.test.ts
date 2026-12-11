import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LidarFeed } from './LidarFeed'
import type { LidarContext, LiveLidarRenderer } from './LidarFeed'

const ego = { id: 34, speed_mps: 0, location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0, pitch: 0, roll: 0 } }
const context: LidarContext = { connected: true, actors: [], ego, currentMap: 'Town10HD_Opt', cameraGeometry: null }
const measured = (frame = 1) => ({ ok: true, ego, frame, updated_at: frame, points: [[5, 1, 2], [8, 2, 0]],
  intensities: [0.6, 0.4], metadata: { parent_actor_id: 34, measurement_pose: ego, measurement_timestamp: frame } })
const road = { ok: true, map: 'Town10HD_Opt', ego, surfaces: [], crosswalks: [] }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }
const response = (data: unknown) => ({ ok: true, json: async () => data } as Response)
async function flush() { for (let i = 0; i < 12; i++) await Promise.resolve() }
let feed: LidarFeed
let scene: LiveLidarRenderer
let request: ReturnType<typeof vi.fn>
const callbacks = { meta: vi.fn(), feed: vi.fn(), road: vi.fn(), overlay: vi.fn() }
beforeEach(() => {
  vi.useFakeTimers(); vi.resetAllMocks()
  scene = { setCloud: vi.fn(), setEgoVisible: vi.fn(), setActors: vi.fn(), setAnchorPose: vi.fn(), setPoseSamples: vi.fn(), setCameraGeometry: vi.fn(), setRoad: vi.fn(),
    renderer: { domElement: document.createElement('canvas') }, overlay: { counts: { surfaces: 0, crosswalks: 0, actors: 0 }, setEgo: vi.fn() } }
  request = vi.fn(async (path: string) => response(path.endsWith('/road') ? road : measured()))
  feed = new LidarFeed(scene, callbacks, request as typeof fetch)
})
afterEach(() => { feed.dispose(); vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('native live LiDAR observation', () => {
  it('binds the default native fetch to the browser global instead of invoking it as a class member', async () => {
    feed.dispose()
    const browserFetch = vi.fn(function(this: unknown, path: RequestInfo | URL) {
      expect(this).toBe(globalThis)
      return Promise.resolve(response(String(path).endsWith('/road') ? road : measured()))
    })
    vi.stubGlobal('fetch', browserFetch)
    feed = new LidarFeed(scene, callbacks)
    feed.setContext(context); await flush()
    expect(browserFetch).toHaveBeenCalledTimes(2)
    expect(callbacks.meta.mock.lastCall![0].count).toBe(2)
  })
  it('uses only the live engine proxy reads and submits unchanged measured count once per new frame', async () => {
    feed.setContext(context); await flush()
    expect(request.mock.calls.map(call => call[0])).toEqual(['/engine-api/lidar', '/engine-api/lidar/road'])
    expect(request.mock.calls.every(call => !('method' in (call[1] as object)))).toBe(true)
    expect(callbacks.meta).toHaveBeenLastCalledWith({ count: 2, frame: 1, intensity: true, scans: 1 })
    const uploads = vi.mocked(scene.setCloud).mock.calls.length
    await vi.advanceTimersByTimeAsync(200)
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads)
    expect(scene.renderer.domElement.dataset.scanFrame).toBe('1')
  })
  it('sends a valid scan cursor and skips empty unchanged responses without renewing freshness', async () => {
    const scan = measured()
    const unchangedBody = vi.fn()
    request.mockImplementation(async (path: string) => {
      if (path.endsWith('/road')) return response(road)
      if (path.includes('after_scan=')) return { ok: true, status: 204, json: unchangedBody }
      return response({ ...scan, metadata: { ...scan.metadata, scan_cursor: 'gateway:map:source:1' } })
    })
    feed.setContext(context); await flush()
    const uploads = vi.mocked(scene.setCloud).mock.calls.length
    const received = callbacks.feed.mock.lastCall![0].received
    await vi.advanceTimersByTimeAsync(3500)
    expect(request.mock.calls[2][0]).toBe('/engine-api/lidar?after_scan=gateway%3Amap%3Asource%3A1')
    expect(unchangedBody).not.toHaveBeenCalled()
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads)
    expect(callbacks.feed).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'stale', received }))
    feed.setContext({ ...context, currentMap: 'Town03' }); await flush()
    expect(request.mock.calls[request.mock.calls.length - 2]?.[0]).toBe('/engine-api/lidar')
  })
  it('does not overlap a slow endpoint and aborts both requests on dispose, ignoring late results', async () => {
    const cloud = deferred<Response>(), map = deferred<Response>()
    request.mockImplementation((path: string) => path.endsWith('/road') ? map.promise : cloud.promise)
    feed.setContext(context); const signals = request.mock.calls.map(call => (call[1] as RequestInit).signal!)
    await vi.advanceTimersByTimeAsync(5000)
    expect(request).toHaveBeenCalledTimes(2)
    feed.dispose(); expect(signals.every(signal => signal.aborted)).toBe(true)
    const uploads = vi.mocked(scene.setCloud).mock.calls.length, roads = vi.mocked(scene.setRoad).mock.calls.length
    cloud.resolve(response(measured())); map.resolve(response(road)); await flush()
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads); expect(scene.setRoad).toHaveBeenCalledTimes(roads)
    await vi.advanceTimersByTimeAsync(10000); expect(request).toHaveBeenCalledTimes(2)
  })
  it('clears wrong sensor parents and wrong current ego instead of translating their points', async () => {
    request.mockImplementation(async (path: string) => response(path.endsWith('/road') ? road : { ...measured(), metadata: { parent_actor_id: 999 } }))
    feed.setContext(context); await flush()
    expect(callbacks.meta).toHaveBeenLastCalledWith({ count: 0, frame: null, intensity: false, scans: 0 })
    expect(callbacks.feed).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'waiting', message: expect.stringContaining('来源与自车不一致') }))
    request.mockImplementation(async (path: string) => response(path.endsWith('/road') ? road : { ...measured(2), ego: { ...ego, id: 55 }, metadata: {} }))
    await vi.advanceTimersByTimeAsync(100)
    expect(callbacks.feed).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'waiting', message: expect.stringContaining('点云车辆与当前自车不一致') }))
  })
  it('distinguishes an empty world from a vehicle waiting for its first LiDAR scan', async () => {
    request.mockImplementation(async (path: string) => response(path.endsWith('/road') ? road : { ok: false, ego: null, points: [] }))
    feed.setContext({ ...context, ego: null }); await flush()
    expect(callbacks.feed.mock.lastCall![0].message).toContain('在「车辆运行控制」中创建自车')
    feed.setContext(context); await flush()
    expect(callbacks.feed.mock.lastCall![0].message).toContain('等待车载激光雷达数据')
  })
  it('preserves a frozen last real frame and labels it stale without renewing receipt time', async () => {
    feed.setContext(context); await flush(); const received = callbacks.feed.mock.lastCall![0].received
    const uploads = vi.mocked(scene.setCloud).mock.calls.length
    await vi.advanceTimersByTimeAsync(3500)
    expect(callbacks.feed).toHaveBeenLastCalledWith({ state: 'stale', message: '点云未更新 · 保留最后一帧', received })
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads)
    expect(scene.renderer.domElement.dataset.pointCount ?? callbacks.meta.mock.lastCall![0].count).toBe(2)
  })
  it('keeps the scan fixed and feeds the scroll timeline when only the pose moves', async () => {
    feed.setContext(context); await flush()
    const before = vi.mocked(scene.setCloud).mock.lastCall![0].positions.slice()
    const uploads = vi.mocked(scene.setCloud).mock.calls.length
    feed.setContext({ ...context, ego: { ...ego, location: { x: 1, y: 0, z: 0 }, rotation: { yaw: 20, pitch: 3, roll: 2 } } })
    // No rebuild: the returned cloud is the scan as captured, and the scene is
    // told to slide it. Reprojecting here is what used to freeze then jump.
    expect([...vi.mocked(scene.setCloud).mock.lastCall![0].positions]).toEqual([...before])
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads)
    const samples = vi.mocked(scene.setPoseSamples).mock.lastCall![0]
    expect(samples).toHaveLength(2)
    expect(samples[1].ego.location.x).toBe(1)
    expect(request).toHaveBeenCalledTimes(2)
  })
  it('anchors a new scan on the fast Actor-lane ego and never on telemetry', async () => {
    const fast = { ...ego, location: { x: 0, y: 0, z: 0 } }
    feed.setContext({ ...context, actorEgo: fast }); await flush()
    const anchor = vi.mocked(scene.setAnchorPose).mock.lastCall![0]
    expect(anchor.id).toBe(fast.id)
    expect(anchor.location).toEqual(fast.location)
    // The overlay is moved with the cloud, to the very same anchor object.
    expect(vi.mocked(scene.setActors).mock.lastCall![1]).toBe(anchor)
  })
  it('never anchors on another actor when the fast lane reports a different vehicle', async () => {
    const foreign = { ...ego, id: 999, location: { x: 40, y: 40, z: 0 } }
    feed.setContext({ ...context, actorEgo: foreign }); await flush()
    const anchored = vi.mocked(scene.setAnchorPose).mock.lastCall![0]
    expect(anchored).not.toBe(foreign)
    expect(anchored.id).toBe(ego.id)
    // Moving that foreign pose must not rebuild or re-anchor the real scan.
    const uploads = vi.mocked(scene.setCloud).mock.calls.length
    feed.setContext({ ...context, actorEgo: { ...foreign, location: { x: 41, y: 40, z: 0 } }, ego: { ...ego, location: { x: 0.5, y: 0, z: 0 } } })
    expect(scene.setCloud).toHaveBeenCalledTimes(uploads)
    expect(vi.mocked(scene.setAnchorPose).mock.lastCall![0].id).toBe(ego.id)
  })
  it('clears the anchor and the timeline when the scan source changes', async () => {
    feed.setContext(context); await flush()
    feed.setContext({ ...context, currentMap: 'Town03', ego: { ...ego, id: 56 } }); await flush()
    const anchors = vi.mocked(scene.setAnchorPose).mock.calls.map(call => call[0])
    expect(anchors).toContain(null)
    expect(vi.mocked(scene.setPoseSamples).mock.calls.some(call => Array.isArray(call[0]) && call[0].length === 0)).toBe(true)
  })
  it('a source change aborts old requests and rejects their late scan/map values', async () => {
    const pending = deferred<Response>()
    request.mockImplementationOnce(() => pending.promise)
    feed.setContext(context)
    const signal = (request.mock.calls[0][1] as RequestInit).signal!
    feed.setContext({ ...context, currentMap: 'Town03', ego: { ...ego, id: 56 } }); await flush()
    expect(signal.aborted).toBe(true)
    const count = vi.mocked(scene.setCloud).mock.calls.length
    pending.resolve(response(measured())); await flush()
    expect(scene.setCloud).toHaveBeenCalledTimes(count)
    expect(callbacks.feed).not.toHaveBeenLastCalledWith(expect.objectContaining({ state: 'live' }))
  })
  it('clears old world arrows and rejects late road data when a reload reuses the same map and ego IDs', async () => {
    const oldRoad = deferred<Response>()
    const arrow = { id: '27', direction: 'left' }
    const fromOldWorld = { ...road, world_id: '100', direction_arrows: [arrow] }
    const fromNewWorld = { ...road, world_id: '101', direction_arrows: [{ ...arrow, id: '28' }] }
    let nextRoad: Promise<Response> = oldRoad.promise
    request.mockImplementation(async (path: string) => path.endsWith('/road') ? nextRoad : response(measured()))
    feed.setContext({ ...context, worldId: '100' })
    const oldSignal = (request.mock.calls[1][1] as RequestInit).signal!
    nextRoad = Promise.resolve(response(fromOldWorld))
    feed.setContext({ ...context, worldId: '101' }); await flush()
    expect(oldSignal.aborted).toBe(true)
    expect(scene.setRoad).toHaveBeenLastCalledWith(null)
    expect(callbacks.road).toHaveBeenLastCalledWith('missing', expect.stringContaining('世界来源已改变'))
    const roadCalls = vi.mocked(scene.setRoad).mock.calls.length
    oldRoad.resolve(response(fromOldWorld)); await flush()
    expect(scene.setRoad).toHaveBeenCalledTimes(roadCalls)
    nextRoad = Promise.resolve(response(fromNewWorld))
    await vi.advanceTimersByTimeAsync(1500)
    expect(scene.setRoad).toHaveBeenLastCalledWith(fromNewWorld)
  })
  it('retains legacy surfaces but does not show arrows from a source lacking world identity', async () => {
    const unverified = { ...road, direction_arrows: [{ id: 'unknown' }] }
    request.mockImplementation(async (path: string) => response(path.endsWith('/road') ? unverified : measured()))
    feed.setContext({ ...context, worldId: '101' }); await flush()
    expect(scene.setRoad).toHaveBeenLastCalledWith({ ...unverified, direction_arrows: [] })
    expect(callbacks.road).toHaveBeenLastCalledWith('ready', '')
  })
  it('road errors preserve existing truth geometry while mismatch explicitly clears it', async () => {
    feed.setContext(context); await flush()
    const count = vi.mocked(scene.setRoad).mock.calls.length
    request.mockImplementation(async (path: string) => { if (path.endsWith('/road')) throw new Error('offline'); return response(measured()) })
    await vi.advanceTimersByTimeAsync(1500)
    expect(scene.setRoad).toHaveBeenCalledTimes(count)
    expect(callbacks.road).toHaveBeenLastCalledWith('error', expect.stringContaining('offline'))
    request.mockImplementation(async (path: string) => response(path.endsWith('/road') ? { ...road, map: 'Town03' } : measured()))
    await vi.advanceTimersByTimeAsync(1500)
    expect(scene.setRoad).toHaveBeenLastCalledWith(null)
    expect(callbacks.road).toHaveBeenLastCalledWith('missing', expect.stringContaining('来源已改变'))
  })
  it('settings change only display filters; disconnected observations make no engine request', async () => {
    feed.setContext({ ...context, connected: false }); await flush()
    expect(request).not.toHaveBeenCalled(); expect(callbacks.road).toHaveBeenLastCalledWith('offline', '')
    feed.setContext(context); await flush()
    feed.setRange(40); feed.setColor('distance')
    expect(callbacks.meta.mock.lastCall![0].count).toBe(2)
    expect(request).toHaveBeenCalledTimes(2)
  })
})
