import { afterEach, describe, expect, it, vi } from 'vitest'
import { assertSameLiveSource, hasPendingSpawn, liveEngineApi, liveRequest, liveSourceKey, reconcileEgoSpawn, type EgoBlueprint } from './liveEngine'
import { setApiActor } from '../../../shared/http/index'
const status = { connected: true, connected_at: 90, ego: { id: 34 }, camera_geometry: { camera_id: 42 } }
const response = (value: any, code = 200) => new Response(JSON.stringify(value), { status: code, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { sessionStorage.clear(); vi.unstubAllGlobals(); vi.useRealTimers() })

function spawnFixture(blueprint: EgoBlueprint = 'vehicle.tesla.model3') {
  const world = '10810360700293057947'
  const empty = { ...status, ego: null }
  const sensors = { camera: 'sensor.camera.rgb', collision: 'sensor.other.collision', imu: 'sensor.other.imu' }
  const preview = { ok: true, worldId: world, connectedAt: 90, blueprint, sensors, spawnPoints: 2 }
  const committed = (operationId: string) => ({ ...preview, operationId, state: 'committed',
    actorId: 42, ego: { id: 42, type: blueprint }, sensors: Object.fromEntries(
      Object.entries(sensors).map(([k, type], i) => [k, { type, id: i + 43, parentId: 42 }])) })
  const fetch = vi.fn().mockResolvedValueOnce(response(empty))
    .mockResolvedValueOnce(response({ engine: 'carla', source: { egoId: null, worldId: world } }))
    .mockResolvedValueOnce(response(preview))
  vi.stubGlobal('fetch', fetch)
  return { world, empty, fetch, committed }
}

describe('平台转发的真实车辆控制服务', () => {
  it('写操作使用当前账号，拒绝伪造请求头覆盖 viewer 且不重试 403', async () => {
    const send = vi.fn().mockResolvedValue(response({ message: '只读用户' }, 403))
    vi.stubGlobal('fetch', send)
    setApiActor('viewer')
    try {
      await expect(liveRequest('/control', { method: 'POST', headers: { 'x-aw-user': 'admin' } })).rejects.toThrow('只读用户')
      expect(send).toHaveBeenCalledTimes(1)
      expect(new Headers(send.mock.calls[0][1].headers).get('X-AW-User')).toBe('viewer')
      setApiActor(' ')
      await expect(liveRequest('/stream', { method: 'POST' })).rejects.toThrow('身份无效')
      expect(send).toHaveBeenCalledTimes(1)
    } finally { setApiActor(null) }
  })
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
  it.each(['vehicle.tesla.model3', 'vehicle.nissan.patrol'] as const)('仅为空世界显式创建 %s，保留原生世界编号精度', async blueprint => {
    const { world, empty, fetch, committed } = spawnFixture(blueprint)
    fetch.mockImplementationOnce((_url, init) => response(committed(JSON.parse(init.body).operation_id)))
    await expect(liveEngineApi.createEgoIfEmpty(empty, world, undefined, blueprint)).resolves.toBe(42)
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/engine-api/status', '/engine-api/engine/session',
      `/engine-api/spawn/if-empty/check?expected_world_id=${world}&expected_connected_at=90&blueprint_filter=${blueprint}`,
      '/engine-api/spawn/if-empty/verified'])
    expect(JSON.parse(fetch.mock.calls[3][1].body)).toEqual({ expected_world_id: world, expected_connected_at: 90,
      blueprint_filter: blueprint, operation_id: expect.stringMatching(/^[0-9a-f-]{36}$/) })
    expect(hasPendingSpawn(world)).toBe(false)
  })
  it('旧网关不能确认目标蓝图时禁止写入', async () => {
    const { world, empty, fetch } = spawnFixture()
    await expect(liveEngineApi.createEgoIfEmpty(empty, world, undefined, 'vehicle.nissan.patrol')).rejects.toThrow('预检不一致')
    expect(fetch).toHaveBeenCalledTimes(3)
    expect(hasPendingSpawn(world)).toBe(false)
  })
  it('挂载回执不匹配时只允许按原操作号核对，不重发', async () => {
    const { world, empty, fetch, committed } = spawnFixture()
    fetch.mockImplementationOnce((_url, init) => {
      const bad = committed(JSON.parse(init.body).operation_id)
      bad.sensors.camera.parentId = 88
      return response(bad)
    })
    await expect(liveEngineApi.createEgoIfEmpty(empty, world)).rejects.toThrow('传感器挂载')
    expect(hasPendingSpawn(world)).toBe(true)
    await expect(liveEngineApi.createEgoIfEmpty(empty, world)).rejects.toThrow('对账')
    const id = JSON.parse(fetch.mock.calls[3][1].body).operation_id
    const source = { worldId: world, egoId: 42, cameraId: 43 }
    fetch.mockResolvedValueOnce(response(committed(id))).mockResolvedValueOnce(response({ engine: 'demo', source }))
    await expect(reconcileEgoSpawn(world)).rejects.toThrow('会话')
    expect(hasPendingSpawn(world)).toBe(true)
    const current = { ...empty, world_id: world, ego: { id: 42, type: 'vehicle.tesla.model3' } }
    const session = { engine: 'carla', connected: true, source }
    fetch.mockResolvedValueOnce(response(committed(id))).mockResolvedValueOnce(response({ ...session, connected: false }))
    await expect(reconcileEgoSpawn(world)).rejects.toThrow('会话')
    fetch.mockResolvedValueOnce(response(committed(id))).mockResolvedValueOnce(response(session))
      .mockResolvedValueOnce(response({ ...current, connected_at: 91 }))
    await expect(reconcileEgoSpawn(world)).rejects.toThrow('连接')
    expect(hasPendingSpawn(world)).toBe(true)
    fetch.mockResolvedValueOnce(response(committed(id))).mockResolvedValueOnce(response(session)).mockResolvedValueOnce(response(current))
    await expect(reconcileEgoSpawn(world)).resolves.toBe(42)
    expect(fetch.mock.calls[4][0]).toBe('/engine-api/spawn/if-empty/operations/' + id)
    expect(fetch.mock.calls.filter(call => call[1].method === 'POST')).toHaveLength(1)
    expect(hasPendingSpawn(world)).toBe(false)
  })
  it('篡改挂载预检或存储不可用时保留待核对状态且不发送创建', async () => {
    const { world, empty, fetch } = spawnFixture()
    sessionStorage.setItem('aw-hil:ego-spawn:' + world, JSON.stringify({ operationId: crypto.randomUUID(),
      worldId: world, connectedAt: 90, blueprint: 'vehicle.nissan.patrol', sensors: {} }))
    await expect(reconcileEgoSpawn(world)).rejects.toThrow('缺少原始操作号')
    const suspended = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('storage denied') })
    try {
      expect(hasPendingSpawn(world)).toBe(true)
      await expect(liveEngineApi.createEgoIfEmpty(empty, world)).rejects.toThrow('只读对账')
      await expect(reconcileEgoSpawn(world)).rejects.toThrow('浏览器')
      expect(fetch).not.toHaveBeenCalled()
    } finally { suspended.mockRestore() }
  })
  it('已确认回滚解除待核对标记，响应中断保持锁定', async () => {
    const first = spawnFixture()
    first.fetch.mockImplementationOnce((_url, init) => response({ ...first.committed(JSON.parse(init.body).operation_id),
      state: 'rolledBack', ok: false, error: '挂载失败' }))
    await expect(liveEngineApi.createEgoIfEmpty(first.empty, first.world)).rejects.toThrow('已回滚')
    expect(hasPendingSpawn(first.world)).toBe(false)
    const second = spawnFixture()
    second.fetch.mockRejectedValueOnce(new Error('network disconnected'))
    await expect(liveEngineApi.createEgoIfEmpty(second.empty, second.world)).rejects.toThrow()
    expect(hasPendingSpawn(second.world)).toBe(true)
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
