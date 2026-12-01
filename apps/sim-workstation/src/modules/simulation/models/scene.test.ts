/**
 * src/modules/simulation/models/scene.test.ts — P05 Scene 模型测试。
 * 覆盖：本地校验（有效 + 每条规则一个无效用例）、序列化往返、
 * 快照捕获（有/无实时状态）、深冻结、api.ts 场景方法（fetch 打桩）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../../api'
import { fakeRunState } from '../../../test-helpers'
import type { SceneEditState } from './types'
import {
  applyDraftOverlays,
  applyDraftVehicles,
  captureSnapshot,
  checkUnknownKeys,
  deserializeSnapshot,
  freezeSnapshot,
  isValidSnapshot,
  mergeSaveDrafts,
  serializeSnapshot,
  validateSnapshot,
  type SceneSnapshot,
} from './scene'

function fakeEdit(overrides: Partial<SceneEditState> = {}): SceneEditState {
  return {
    name: 'Test Scene',
    mapId: 'Town03',
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day' },
    traffic: { npcCount: 14, seed: 42, timeScale: 1 },
    ...overrides,
  }
}

/** 可变副本：captureSnapshot 返回冻结快照，无效用例需先深拷贝。 */
function mutableSnapshot(): SceneSnapshot {
  return JSON.parse(
    JSON.stringify(captureSnapshot(fakeEdit(), fakeRunState())),
  ) as SceneSnapshot
}

function fields(issues: Array<{ field: string }>): string[] {
  return issues.map((i) => i.field)
}

describe('validateSnapshot', () => {
  it('捕获的有效快照校验通过', () => {
    expect(validateSnapshot(captureSnapshot(fakeEdit(), fakeRunState()))).toEqual([])
    expect(isValidSnapshot(captureSnapshot(fakeEdit(), fakeRunState()))).toBe(true)
  })

  it('schemaVersion 错误', () => {
    const s = mutableSnapshot()
    s.schemaVersion = '2.0'
    expect(fields(validateSnapshot(s))).toContain('schemaVersion')
  })

  it('摩擦系数边界 0.1/0.9 通过，0.05/0.95 失败', () => {
    for (const v of [0.1, 0.9]) {
      const s = mutableSnapshot()
      s.environment!.roadFriction = v
      expect(validateSnapshot(s)).toEqual([])
    }
    for (const v of [0.05, 0.95]) {
      const s = mutableSnapshot()
      s.environment!.roadFriction = v
      expect(fields(validateSnapshot(s))).toContain('environment.roadFriction')
    }
  })

  it('未知地图/天气/时段', () => {
    const s1 = mutableSnapshot()
    s1.map.mapId = 'Town99'
    expect(fields(validateSnapshot(s1))).toContain('map.mapId')
    const s2 = mutableSnapshot()
    s2.environment!.weather = 'meteor-shower'
    expect(fields(validateSnapshot(s2))).toContain('environment.weather')
    const s3 = mutableSnapshot()
    s3.environment!.timeOfDay = 'midnight-snack'
    expect(fields(validateSnapshot(s3))).toContain('environment.timeOfDay')
  })

  it('实体 ID 重复', () => {
    const s = mutableSnapshot()
    s.traffic!.push({
      id: 'ego', kind: 'vehicle', model: 'sedan',
      pose: { x: 1, y: 1 }, speedMps: 0,
    })
    expect(fields(validateSnapshot(s))).toContain('traffic[2].id')
  })

  it('传感器挂载实体不存在', () => {
    const s = mutableSnapshot()
    s.sensors![0].mountEntityId = 'ghost'
    expect(fields(validateSnapshot(s))).toContain('sensors[0].mountEntityId')
  })

  it('NPC 路线引用不存在', () => {
    const s = mutableSnapshot()
    s.traffic![0].routeId = 'route-missing'
    expect(fields(validateSnapshot(s))).toContain('traffic[0].routeId')
  })

  it('传感器频率与速度越界', () => {
    const s1 = mutableSnapshot()
    s1.sensors![0].frequencyHz = 0
    expect(fields(validateSnapshot(s1))).toContain('sensors[0].frequencyHz')
    const s2 = mutableSnapshot()
    s2.traffic![0].speedMps = 61
    expect(fields(validateSnapshot(s2))).toContain('traffic[0].speedMps')
  })

  it('路线少于 2 个航点、障碍物尺寸为 0', () => {
    const s1 = mutableSnapshot()
    s1.routes = [{ id: 'route-1', waypoints: [{ x: 0, y: 0 }] }]
    expect(fields(validateSnapshot(s1))).toContain('routes[0].waypoints')
    const s2 = mutableSnapshot()
    s2.obstacles = [{ id: 'obs-1', kind: 'barrier', pose: { x: 1, y: 1 }, size: { x: 0, y: 1, z: 1 } }]
    expect(fields(validateSnapshot(s2))).toContain('obstacles[0].size.x')
  })

  it('非对象输入', () => {
    expect(fields(validateSnapshot('nope'))).toEqual(['snapshot'])
    expect(fields(validateSnapshot(null))).toEqual(['snapshot'])
  })

  it('多条问题一次全报', () => {
    const s = mutableSnapshot()
    s.environment!.roadFriction = 0.05
    s.sensors![0].mountEntityId = 'ghost'
    const found = fields(validateSnapshot(s))
    expect(found).toContain('environment.roadFriction')
    expect(found).toContain('sensors[0].mountEntityId')
  })
})

describe('serialize / deserialize', () => {
  it('JSON 往返一致', () => {
    const s = captureSnapshot(fakeEdit(), fakeRunState())
    const s2 = deserializeSnapshot(serializeSnapshot(s))
    expect(s2).toEqual(s)
  })

  it('非法 JSON 与无效快照抛错且带字段路径', () => {
    expect(() => deserializeSnapshot('{nope')).toThrow(/invalid snapshot JSON/)
    const s = mutableSnapshot()
    s.environment!.roadFriction = 0.05
    expect(() => deserializeSnapshot(JSON.stringify(s))).toThrow(/environment\.roadFriction/)
  })
})

describe('captureSnapshot / freezeSnapshot', () => {
  it('有实时状态：自车与 NPC 取自真实运行状态', () => {
    const s = captureSnapshot(fakeEdit(), fakeRunState())
    expect(s.egoVehicle.pose.x).toBe(3.4)
    expect(s.egoVehicle.pose.y).toBe(1.3)
    expect(s.egoVehicle.speedMps).toBe(6.5)
    expect(s.traffic).toHaveLength(2)
    expect(s.traffic![0].id).toBe('npc-1')
    expect(s.traffic![0].speedMps).toBe(5)
    expect(s.sensors).toHaveLength(4)
    expect(s.map.mapId).toBe('Town03')
    expect(s.metadata.name).toBe('Test Scene')
  })

  it('无实时状态：自车在原点、交通为空（不编造 NPC）', () => {
    const s = captureSnapshot(fakeEdit(), null)
    expect(s.egoVehicle.pose).toEqual({ x: 0, y: 0, z: 0, yaw: 0 })
    expect(s.traffic).toEqual([])
  })

  it('捕获的快照深冻结，改写不生效', () => {
    const s = captureSnapshot(fakeEdit(), fakeRunState())
    expect(Object.isFrozen(s)).toBe(true)
    expect(Object.isFrozen(s.egoVehicle)).toBe(true)
    expect(Object.isFrozen(s.egoVehicle.pose)).toBe(true)
    expect(Object.isFrozen(s.traffic![0])).toBe(true)
    expect(() => {
      ;(s as { sceneId: string }).sceneId = 'tampered'
    }).toThrow()
    expect(s.sceneId).not.toBe('tampered')
  })

  it('freezeSnapshot 不改原对象，返回冻结副本', () => {
    const s = mutableSnapshot()
    const frozen = freezeSnapshot(s)
    expect(Object.isFrozen(frozen)).toBe(true)
    expect(Object.isFrozen(s)).toBe(false)
    expect(frozen).toEqual(s)
  })
})

describe('api 场景方法（fetch 打桩）', () => {
  const fetchMock = vi.fn()
  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  function okResponse(data: unknown) {
    return {
      ok: true,
      json: async () => ({ code: 0, message: 'success', data, traceId: 't1' }),
    } as unknown as Response
  }

  function stubFetch(data: unknown) {
    fetchMock.mockResolvedValue(okResponse(data))
    vi.stubGlobal('fetch', fetchMock)
  }

  it('getScenario 请求正确路径并解析详情', async () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    const detail = {
      id: 'sc-1', name: 'Test', category: 'urban', tags: [], version: 1,
      engine: 'DEMO', map: { mapId: 'Town03' },
      environment: { weather: 'clear', roadFriction: 0.8 },
      snapshot: JSON.parse(JSON.stringify(snap)) as SceneSnapshot,
      currentVersionId: 'v1-id',
      createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    }
    stubFetch(detail)
    const got = await api.getScenario('sc-1')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/scenarios/sc-1',
      expect.objectContaining({}),
    )
    expect(got.snapshot.schemaVersion).toBe('1.0')
    expect(got.currentVersionId).toBe('v1-id')
  })

  it('listScenarioVersions / publishScenarioVersion', async () => {
    stubFetch({ versions: [{ id: 'v1-id', version: 'v1' }] })
    const list = await api.listScenarioVersions('sc-1')
    expect(list.versions).toHaveLength(1)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/scenarios/sc-1/versions',
      expect.objectContaining({}),
    )
    stubFetch({ scenario: { id: 'sc-1' }, version: 2, id: 'sc-1', versionRecord: { id: 'v2-id', version: 'v2' } })
    const pub = await api.publishScenarioVersion('sc-1')
    expect(pub.version).toBe(2)
    expect(pub.versionRecord.version).toBe('v2')
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/v1/scenarios/sc-1/versions',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('validateScenario 返回字段级问题对象', async () => {
    stubFetch({
      valid: false,
      issues: [{ field: 'environment.roadFriction', message: 'must be between 0.1 and 0.9' }],
      scenarioId: 'sc-1',
    })
    const v = await api.validateScenario('sc-1')
    expect(v.valid).toBe(false)
    expect(v.issues[0].field).toBe('environment.roadFriction')
  })

  it('createScenario 可带快照；code 非 0 抛错', async () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    stubFetch({ id: 'sc-9', snapshot: snap })
    await api.createScenario({ name: 'With Snap', snapshot: snap })
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string) as Record<string, unknown>
    expect((body.snapshot as { schemaVersion: string }).schemaVersion).toBe('1.0')
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({ code: 400, message: 'bad', data: {}, traceId: 't' }),
    } as unknown as Response)
    await expect(api.createScenario({ name: 'Bad' })).rejects.toThrow('bad')
  })
})

describe('P12 未知字段收紧（A86）', () => {
  it('参与者误用 waypoints：报 traffic[0].waypoints，提示应为 trajectory', () => {
    const snap = mutableSnapshot()
    const first = (snap.traffic as unknown[])[0] as Record<string, unknown>
    first.waypoints = [{ x: 1, y: 2 }]
    const issues = validateSnapshot(snap)
    expect(fields(issues)).toContain('traffic[0].waypoints')
    expect(issues.find((i) => i.field === 'traffic[0].waypoints')?.message).toContain('trajectory')
  })

  it('快照环境误用 friction：报 environment.friction，提示快照字段是 roadFriction', () => {
    const snap = mutableSnapshot()
    const env = snap.environment as unknown as Record<string, unknown>
    env.friction = 0.5
    const issues = validateSnapshot(snap)
    expect(fields(issues)).toContain('environment.friction')
    expect(issues.find((i) => i.field === 'environment.friction')?.message).toContain('roadFriction')
  })

  it('未知字段与结构问题一次全报；合法快照无未知字段问题', () => {
    const snap = mutableSnapshot()
    ;(snap as unknown as Record<string, unknown>).typoField = 1
    const env = snap.environment as unknown as Record<string, unknown>
    env.roadFriction = 0.05 // 结构问题（超出 0.1–0.9）
    const issues = validateSnapshot(snap)
    expect(fields(issues)).toContain('typoField')
    expect(fields(issues)).toContain('environment.roadFriction')
    expect(validateSnapshot(mutableSnapshot())).toEqual([])
  })

  it('checkUnknownKeys：空基路径报裸键名；无提示键只报未知字段', () => {
    const issues = checkUnknownKeys({ a: 1, b: 2 }, new Set(['a']), '')
    expect(issues).toEqual([{ field: 'b', message: "未知字段 'b'" }])
  })
})

describe('P12 草稿合并（mergeSaveDrafts / applyDraftVehicles）', () => {
  it('applyDraftVehicles：自车模型+动力学、NPC 模型打补丁；新增车辆追加；已删跳过', () => {
    const snap = mutableSnapshot()
    const npcId = (snap.traffic as { id: string }[])[0].id
    const out = applyDraftVehicles(
      snap,
      new Map([
        ['ego', { model: 'ferrari-488', dynamics: { massKg: 1600 } }],
        [npcId, { model: 'suv' }],
      ]),
      [{
        id: 'draft-veh-1', kind: 'vehicle', model: 'van',
        pose: { x: 15, y: 3.5, z: 0, yaw: 90 }, speedMps: 0, behavior: 'parked',
      }],
      new Set(['draft-veh-2']),
    )
    expect(out.egoVehicle.model).toBe('ferrari-488')
    expect(out.egoVehicle.dynamics?.massKg).toBe(1600)
    expect(out.traffic?.[0].model).toBe('suv')
    expect(out.traffic?.some((p) => p.id === 'draft-veh-1')).toBe(true)
    expect(out.traffic?.some((p) => p.id === 'draft-veh-2')).toBe(false)
    // 原快照不动。
    expect(snap.egoVehicle.model).not.toBe('ferrari-488')
  })

  it('applyDraftOverlays 的 names：重命名写进实体 name 字段；无对应实体时忽略', () => {
    const snap = mutableSnapshot()
    const sensorId = (snap.sensors as { id: string }[])[0].id
    const out = applyDraftOverlays(snap, {
      names: new Map([
        ['ego', '主车改名'],
        [sensorId, '主激光雷达'],
        ['no-such-entity', '幽灵'],
      ]),
    })
    expect(out.egoVehicle.name).toBe('主车改名')
    expect(out.sensors?.[0].name).toBe('主激光雷达')
    expect(out.traffic?.every((p) => p.name === undefined)).toBe(true)
  })

  it('mergeSaveDrafts：位姿 + 重命名 + 车辆编辑一次合并；原快照不动', () => {
    const snap = mutableSnapshot()
    const npcId = (snap.traffic as { id: string }[])[0].id
    const out = mergeSaveDrafts(snap, {
      poses: new Map([['ego', { x: 1, y: 2, yawDeg: 45 }]]),
      overlays: { names: new Map([['ego', '合并后的车']]) },
      vehicleEdits: new Map([[npcId, { behavior: 'follow' }]]),
      addedVehicles: [],
    })
    expect(out.egoVehicle.pose.x).toBe(1)
    expect(out.egoVehicle.name).toBe('合并后的车')
    expect(out.traffic?.[0].behavior).toBe('follow')
    expect(snap.egoVehicle.pose.x).not.toBe(1)
    expect(isValidSnapshot(out)).toBe(true)
  })
})
