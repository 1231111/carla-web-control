import { describe, expect, it } from 'vitest'
import { LiveMessageReducer, actorsSnapshotFresh, normalizeDeliveredMessage } from './merge'

const sensor = (frame = 10, extra = {}) => ({ status: 'live', source: 'carla', frame, received_at: 100 + frame,
  age_ms: 20, measurement_time: frame / 10, sensor_id: 36, parent_id: 34, generation: 1, values: { point_count: 37247 }, ...extra })
const telemetry = (received = 200, value = sensor()) => ({ received_at: received, sensors: { lidar: value } })
const status = (extra = {}) => ({ connected: true, connected_at: 90, current_map: 'Town10HD_Opt', frame_id: 167491,
  ego: { id: 34, speed_kmh: 0 }, camera_geometry: { camera_id: 42, parent_actor_id: 34 },
  status_freshness: { updated_at: 100, sequence: 10, age_ms: 30, state: 'live' }, sensor_telemetry: telemetry(), ...extra })
const fast = (extra = {}) => ({ type: 'sensor_telemetry', sensor_session: { active: true, world_id: 'world-a', ego_id: 34, camera_id: 42, observed_at: 210 }, sensor_telemetry: telemetry(210), ...extra })

describe('真实引擎原包合并与来源保护', () => {
  it('旧真实API没有world字段也可连接并展示真实ego/传感器', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    expect(merge.status?.connected).toBe(true); expect(merge.status?.ego.id).toBe(34)
    expect(merge.telemetry?.sensors.lidar.values.point_count).toBe(37247)
  })
  it('等待hello不能伪造连接成功，零速度合法', () => {
    const merge = new LiveMessageReducer(); merge.accept({ type: 'hello', status: { connected: null, status_freshness: { state: 'waiting', age_ms: null } } }, 0)
    expect(merge.status?.connected).toBeNull()
    merge.accept({ type: 'state', status: status() }, 1000); expect(merge.status?.ego.speed_kmh).toBe(0)
  })
  it('服务投递年龄只补偿一次且原对象/采集时间不变', () => {
    const original = { type: 'state', delivery_age_ms: 50, status: status() }
    const result = normalizeDeliveredMessage(original)
    expect(result.status.status_freshness.age_ms).toBe(80); expect(result.status.sensor_telemetry.sensors.lidar.age_ms).toBe(70)
    expect(original.status.status_freshness.age_ms).toBe(30)
    expect(result.status.sensor_telemetry.sensors.lidar.received_at).toBe(110)
    expect(normalizeDeliveredMessage(result)).toBe(result)
    for (const age of [-1, Number.NaN, 60001, '30']) expect(() => normalizeDeliveredMessage({ delivery_age_ms: age })).toThrow('投递年龄')
  })
  it('世界重复快照不能修改不可变速度或让快照变年轻', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    merge.accept(status({ ego: { id: 34, speed_kmh: 999 } }), 1500, true)
    expect(merge.status?.ego.speed_kmh).toBe(0); expect(merge.status?.status_freshness.age_ms).toBe(530)
    merge.accept(status({ status_freshness: { updated_at: 99, sequence: 999, age_ms: 0 } }), 2000, true)
    expect(merge.status?.status_freshness.updated_at).toBe(100)
  })
  it('快传感器不会被慢status中的旧遥测覆盖；世界状态仍更新', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    merge.accept(fast({ sensor_telemetry: telemetry(300, sensor(12)) }), 1100)
    merge.accept({ type: 'state', status: status({ status_freshness: { updated_at: 101, sequence: 11, age_ms: 30 }, sensor_telemetry: telemetry(250, sensor(11)) }) }, 1200)
    expect(merge.status?.status_freshness.sequence).toBe(11); expect(merge.telemetry?.sensors.lidar.frame).toBe(12)
    expect(merge.telemetryReceivedAtMs).toBe(1100)
  })
  it('同帧重复投递和瞬时缺测保留测量但不重置年龄', () => {
    const merge = new LiveMessageReducer(); merge.accept(fast(), 1000)
    merge.accept(fast({ sensor_telemetry: telemetry(211, sensor(10, { values: { point_count: 1 }, age_ms: 0 })) }), 1500)
    expect(merge.telemetry?.sensors.lidar.values.point_count).toBe(37247); expect(merge.telemetry?.sensors.lidar.age_ms).toBe(520)
    merge.accept(fast({ sensor_telemetry: telemetry(212, sensor(10, { frame: null, received_at: null, values: {}, status: 'waiting', age_ms: null })) }), 2000)
    expect(merge.telemetry?.sensors.lidar.values.point_count).toBe(37247); expect(merge.telemetry?.sensors.lidar.status).toBe('waiting')
    expect(merge.telemetry?.sensors.lidar.age_ms).toBe(1020)
  })
  it('单传感器旧frame/旧generation与不匹配parent被拒绝', () => {
    const merge = new LiveMessageReducer(); merge.accept(fast(), 1000)
    merge.accept(fast({ sensor_telemetry: telemetry(220, sensor(9)) }), 1100)
    expect(merge.telemetry?.sensors.lidar.frame).toBe(10)
    merge.accept(fast({ sensor_telemetry: telemetry(221, sensor(1, { sensor_id: 60, generation: 2 })) }), 1200)
    expect(merge.telemetry?.sensors.lidar.sensor_id).toBe(60)
    merge.accept(fast({ sensor_telemetry: telemetry(222, sensor(99)) }), 1300)
    expect(merge.telemetry?.sensors.lidar.sensor_id).toBe(60)
    merge.accept(fast({ sensor_telemetry: telemetry(223, sensor(100, { parent_id: 999, generation: 3 })) }), 1400)
    expect(merge.telemetry?.sensors.lidar.sensor_id).toBe(60)
  })
  it('世界替换清除旧源，即便重复actor id也不接旧世界倒灌', () => {
    const merge = new LiveMessageReducer(); merge.accept(status({ world_id: 'world-a' }), 1000, true)
    merge.accept(fast({ sensor_session: { active: true, world_id: 'world-b', ego_id: 34, observed_at: 220 }, sensor_telemetry: telemetry(220, sensor(1)) }), 1100)
    expect(merge.status).toBeNull(); expect(merge.sourceGeneration).toBe(1)
    expect(merge.accept(fast({ sensor_session: { active: true, world_id: 'world-a', ego_id: 34, observed_at: 230 } }), 1200)).toBe(false)
    expect(merge.source.world).toBe('world-b')
  })
  it('明确源替换但尚无遥测也立即清掉旧来源状态', () => {
    const merge = new LiveMessageReducer(); merge.accept(status({ world_id: 'world-a' }), 1000, true)
    expect(merge.accept({ type: 'sensor_telemetry', sensor_session: { world_id: 'world-b', ego_id: 34, observed_at: 220 } }, 1100)).toBe(true)
    expect(merge.status).toBeNull(); expect(merge.telemetry).toBeNull(); expect(merge.sourceGeneration).toBe(1)
  })
  it('ego替换后旧HTTP慢响应不能恢复被替换车辆', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    merge.accept(fast({ sensor_session: { active: true, world_id: 'world-a', ego_id: 50, observed_at: 220 }, sensor_telemetry: telemetry(220, sensor(1, { parent_id: 50 })) }), 1100)
    expect(merge.status).toBeNull()
    expect(merge.accept(status(), 1500, true)).toBe(false)
    expect(merge.source.ego).toBe('50')
  })
  it('新collector真实采集时间前进允许sequence重置而非永远锁旧值', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    merge.accept(status({ ego: { id: 34, speed_kmh: 20 }, status_freshness: { updated_at: 101, sequence: 1, age_ms: 20 } }), 1100, true)
    expect(merge.status?.ego.speed_kmh).toBe(20)
  })
  it('fast vehicle与慢世界分开且严格绑定world/ego', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    const vehicle = { world_id: 'world-a', connected: true, ego: { id: 34, speed_kmh: 36 }, status_freshness: { updated_at: 120, sequence: 5, age_ms: 20 } }
    merge.accept(fast({ vehicle_status: vehicle }), 1100)
    expect(merge.sensorFeed?.vehicle.ego.speed_kmh).toBe(36); expect(merge.status?.ego.speed_kmh).toBe(0)
    merge.accept(fast({ sensor_telemetry: telemetry(211), vehicle_status: { ...vehicle, world_id: 'bad', ego: { id: 999 } } }), 1200)
    expect(merge.sensorFeed?.vehicle.ego.id).toBe(34)
  })
  it('重复检测帧不续命，切换camera立即清旧检测且拒绝旧generation', () => {
    const merge = new LiveMessageReducer()
    const camera = sensor(10, { sensor_id: 42 })
    merge.accept(fast({ sensor_telemetry: { received_at: 210, sensors: { camera } },
      camera_detection: { camera_id: 42, parent_id: 34, generation: 1, image_frame: 10, age_ms: 20, detections: [{ label: 'car' }] } }), 1000)
    merge.accept(fast({ sensor_telemetry: { received_at: 211, sensors: { camera } },
      camera_detection: { camera_id: 42, parent_id: 34, generation: 1, image_frame: 10, age_ms: 0, detections: [] } }), 2000)
    expect(merge.sensorFeed?.detection.age_ms).toBe(1020)
    expect(merge.sensorFeed?.detection.detections).toEqual([{ label: 'car' }])
    expect(merge.sensorFeed?.detectionReceivedAtMs).toBe(2000)
    merge.accept(fast({ sensor_telemetry: { received_at: 212, sensors: { camera: { ...camera, sensor_id: 60, generation: 2 } } },
      camera_detection: { camera_id: 42, parent_id: 34, generation: 1, image_frame: 11, age_ms: 0 } }), 2100)
    expect(merge.sensorFeed?.detection).toBeNull()
  })
  it('瞬时未知sensor身份不清掉同源最后测量或制造新generation', () => {
    const merge = new LiveMessageReducer(); merge.accept(fast(), 1000)
    merge.accept(fast({ sensor_telemetry: telemetry(211, { status: 'waiting', values: {}, age_ms: null, frame: null } as any) }), 1500)
    expect(merge.telemetry?.sensors.lidar.sensor_id).toBe(36)
    expect(merge.telemetry?.sensors.lidar.generation).toBe(1)
    expect(merge.telemetry?.sensors.lidar.values.point_count).toBe(37247)
  })
})

const actorFrame = (frame: number, extra = {}) => ({ type: 'actors', time: 210, world_id: 'world-a', ego_id: 34,
  frame_id: frame, simulation_time: frame / 20, ego: { id: 34, location: { x: frame, y: 0, z: 0 }, rotation: { yaw: 0 } },
  actors: [{ id: 50, location: { x: frame, y: 0.5, z: 0 }, size: { length: 4.6, width: 2, height: 1.6 } }], ...extra })

describe('Actor 高频通道', () => {
  it('Actor 帧带同帧自车位姿，独立于两秒世界快照', () => {
    const merge = new LiveMessageReducer(); merge.accept(status({ world_id: 'world-a', actors: [{ id: 50, location: { x: 0 } }] }), 1000, true)
    expect(merge.accept(actorFrame(420), 1100)).toBe(true)
    expect(merge.actorsFeed?.actors[0].location.x).toBe(420)
    expect(merge.actorsFeed?.ego.location.x).toBe(420)
    expect(merge.actorsFeed?.frame_id).toBe(420)
    expect(merge.actorsReceivedAtMs).toBe(1100)
    // A two-second world snapshot still carrying old boxes must not rewind them.
    merge.accept(status({ world_id: 'world-a', frame_id: 167500, actors: [{ id: 50, location: { x: 0 } }] }), 1200, true)
    expect(merge.actorsFeed?.actors[0].location.x).toBe(420)
  })
  it('旧帧不倒退；同帧心跳只续新鲜度不重设数据', () => {
    const merge = new LiveMessageReducer(); merge.accept(status(), 1000, true)
    merge.accept(actorFrame(420), 1100)
    const feed = merge.actorsFeed
    expect(merge.accept(actorFrame(419), 1150)).toBe(false)
    expect(merge.actorsFeed).toBe(feed); expect(merge.actorsReceivedAtMs).toBe(1100)
    expect(merge.accept(actorFrame(420), 1200)).toBe(true)
    expect(merge.actorsFeed).toBe(feed); expect(merge.actorsReceivedAtMs).toBe(1200)
  })
  it('世界或自车切换后不残留旧 Actor 帧，旧源倒灌同 id 也不接', () => {
    const merge = new LiveMessageReducer(); merge.accept(status({ world_id: 'world-a' }), 1000, true)
    merge.accept(actorFrame(420), 1100)
    merge.accept(actorFrame(421, { world_id: 'world-b' }), 1200)
    expect(merge.actorsFeed?.frame_id).toBe(421); expect(merge.actorsFeed?.world_id).toBe('world-b')
    expect(merge.accept(actorFrame(422, { world_id: 'world-a' }), 1300)).toBe(false)
    expect(merge.actorsFeed?.frame_id).toBe(421)
  })
  it('Actor 载荷非数组立即报错，不静默清空渲染', () => {
    const merge = new LiveMessageReducer()
    expect(() => merge.accept({ type: 'actors', frame_id: 1, actors: null }, 1000)).toThrow('Actor 通道')
  })
  it('通道停推三秒算过期，静止世界的 0.5 秒心跳不算', () => {
    const feed = { actors: [], frame_id: 1 }
    expect(actorsSnapshotFresh(null, 0, 5000)).toBe(false)
    expect(actorsSnapshotFresh(feed, 1000, 1499)).toBe(true)
    expect(actorsSnapshotFresh(feed, 1000, 3500)).toBe(true)
    expect(actorsSnapshotFresh(feed, 1000, 4000)).toBe(false)
  })
})
