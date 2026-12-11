/**
 * src/modules/simulation/models/vehicle.test.ts — P08 车辆编辑模型测试。
 * 覆盖：车辆模型目录（角色 × 引擎）、动力学参数校验（每字段范围 +
 * 前/后轴距交叉规则）、位姿校验、模型/行为校验、草稿车辆创建、
 * 快照校验接线（扩展动力学字段进 validateSnapshot）。
 */
import { describe, expect, it } from 'vitest'
import { fakeRunState } from '../../../test-helpers'
import type { SceneEditState } from './types'
import {
  captureSnapshot,
  createDraftVehicle,
  modelsForRole,
  validateDynamicsParams,
  validateSnapshot,
  validateVehicleBehavior,
  validateVehicleModel,
  validateVehiclePose,
  vehicleModelInfo,
  type DynamicsParams,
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

describe('车辆模型目录', () => {
  it('自车：草稿支持预览与 CARLA，原生模式只列 CARLA', () => {
    expect(modelsForRole('ego', false).map((m) => m.id)).toEqual(['ferrari-488', 'tesla-model3'])
    expect(modelsForRole('ego', true).map((m) => m.id)).toEqual(['tesla-model3'])
  })

  it('交通车辆：草稿保留预览模型，可选 CARLA 车辆库', () => {
    expect(modelsForRole('traffic', false).map((m) => m.id)).toEqual([
      'sedan',
      'suv',
      'van',
      'bus',
      'carla-vehicle',
    ])
    expect(modelsForRole('traffic', true).map((m) => m.id)).toEqual(['carla-vehicle'])
  })

  it('Ferrari 488 能力说明：实测尺寸 4.62×2.30，座位 2，汽油 V8', () => {
    const info = vehicleModelInfo('ferrari-488')
    expect(info?.lengthM).toBe(4.62)
    expect(info?.widthM).toBe(2.3)
    expect(info?.heightM).toBe(1.26)
    expect(info?.seats).toBe(2)
    expect(info?.powertrain).toBe('汽油 V8')
  })

  it('ToyCar/MilkTruck 无座位/动力概念，标 null（面板显示“—”）', () => {
    expect(vehicleModelInfo('sedan')?.seats).toBeNull()
    expect(vehicleModelInfo('sedan')?.powertrain).toBeNull()
    expect(vehicleModelInfo('van')?.seats).toBeNull()
  })

  it('未知模型返回 undefined', () => {
    expect(vehicleModelInfo('no-such-model')).toBeUndefined()
  })

  it('validateVehicleModel：角色与引擎不匹配时拒绝', () => {
    expect(validateVehicleModel('ferrari-488', 'ego', false)).toBeNull()
    expect(validateVehicleModel('ferrari-488', 'traffic', false)).not.toBeNull()
    expect(validateVehicleModel('tesla-model3', 'ego', false)).toBeNull()
    expect(validateVehicleModel('tesla-model3', 'ego', true)).toBeNull()
    expect(validateVehicleModel('sedan', 'traffic', false)).toBeNull()
    expect(validateVehicleModel('sedan', 'traffic', true)).not.toBeNull()
    expect(validateVehicleModel('no-such-model', 'traffic', false)).not.toBeNull()
  })

  it('validateVehicleBehavior：枚举内通过，枚举外拒绝', () => {
    expect(validateVehicleBehavior('cruise')).toBeNull()
    expect(validateVehicleBehavior('yield')).toBeNull()
    expect(validateVehicleBehavior('fly')).not.toBeNull()
  })
})

describe('动力学参数校验', () => {
  it('空对象与默认值通过', () => {
    expect(validateDynamicsParams({})).toEqual([])
    expect(
      validateDynamicsParams({
        massKg: 1500,
        wheelbaseM: 2.8,
        lfM: 1.2,
        lrM: 1.6,
        corneringStiffnessFrontNPerRad: 80000,
        corneringStiffnessRearNPerRad: 80000,
        cgHeightM: 0.55,
        maxEngineForceN: 8000,
        maxBrakeForceN: 12000,
        topSpeedMps: 30,
        dynamicsModel: 'bicycle',
      }),
    ).toEqual([])
  })

  it('质量：0 与 10001 失败，1 与 10000 通过', () => {
    expect(fields(validateDynamicsParams({ massKg: 0 }))).toContain('dynamics.massKg')
    expect(fields(validateDynamicsParams({ massKg: 10001 }))).toContain('dynamics.massKg')
    expect(validateDynamicsParams({ massKg: 1 })).toEqual([])
    expect(validateDynamicsParams({ massKg: 10000 })).toEqual([])
  })

  it('轴距：0.5 失败，10 通过，10.1 失败', () => {
    expect(fields(validateDynamicsParams({ wheelbaseM: 0.5 }))).toContain('dynamics.wheelbaseM')
    expect(validateDynamicsParams({ wheelbaseM: 10 })).toEqual([])
    expect(fields(validateDynamicsParams({ wheelbaseM: 10.1 }))).toContain('dynamics.wheelbaseM')
  })

  it('前/后轴距：0 失败；之和 ≠ 轴距时在 lrM 上报错，相等时通过', () => {
    expect(fields(validateDynamicsParams({ lfM: 0 }))).toContain('dynamics.lfM')
    const mismatch = validateDynamicsParams({ wheelbaseM: 2.8, lfM: 1.2, lrM: 1.7 })
    expect(fields(mismatch)).toContain('dynamics.lrM')
    expect(validateDynamicsParams({ wheelbaseM: 2.8, lfM: 1.2, lrM: 1.6 })).toEqual([])
    // 误差 ±0.05 内通过。
    expect(validateDynamicsParams({ wheelbaseM: 2.8, lfM: 1.2, lrM: 1.64 })).toEqual([])
    // 只给其一时不触发交叉规则。
    expect(validateDynamicsParams({ wheelbaseM: 2.8, lfM: 1.2 })).toEqual([])
  })

  it('侧偏刚度：0 与 500001 失败，500000 通过', () => {
    expect(fields(validateDynamicsParams({ corneringStiffnessFrontNPerRad: 0 }))).toContain(
      'dynamics.corneringStiffnessFrontNPerRad',
    )
    expect(fields(validateDynamicsParams({ corneringStiffnessRearNPerRad: 500001 }))).toContain(
      'dynamics.corneringStiffnessRearNPerRad',
    )
    expect(validateDynamicsParams({ corneringStiffnessFrontNPerRad: 500000 })).toEqual([])
  })

  it('质心高度：0.01 失败，0.05 与 1.5 通过，1.6 失败', () => {
    expect(fields(validateDynamicsParams({ cgHeightM: 0.01 }))).toContain('dynamics.cgHeightM')
    expect(validateDynamicsParams({ cgHeightM: 0.05 })).toEqual([])
    expect(validateDynamicsParams({ cgHeightM: 1.5 })).toEqual([])
    expect(fields(validateDynamicsParams({ cgHeightM: 1.6 }))).toContain('dynamics.cgHeightM')
  })

  it('驱动力/制动力/最高车速：0 失败，上限通过，超限失败', () => {
    expect(fields(validateDynamicsParams({ maxEngineForceN: 0 }))).toContain(
      'dynamics.maxEngineForceN',
    )
    expect(validateDynamicsParams({ maxEngineForceN: 100000 })).toEqual([])
    expect(fields(validateDynamicsParams({ maxBrakeForceN: 100001 }))).toContain(
      'dynamics.maxBrakeForceN',
    )
    expect(validateDynamicsParams({ topSpeedMps: 60 })).toEqual([])
    expect(fields(validateDynamicsParams({ topSpeedMps: 61 }))).toContain('dynamics.topSpeedMps')
  })

  it('动力学模型引用：kinematic/bicycle 通过，其他拒绝', () => {
    expect(validateDynamicsParams({ dynamicsModel: 'kinematic' } as DynamicsParams)).toEqual([])
    expect(
      fields(validateDynamicsParams({ dynamicsModel: 'rocket' } as unknown as DynamicsParams)),
    ).toContain('dynamics.dynamicsModel')
  })

  it('非对象输入报错，null/undefined 通过（缺省 = 后端默认）', () => {
    expect(fields(validateDynamicsParams('nope'))).toContain('dynamics')
    expect(validateDynamicsParams(null)).toEqual([])
    expect(validateDynamicsParams(undefined)).toEqual([])
  })

  it('扩展动力学字段进 validateSnapshot：轴距之和错时快照无效', () => {
    const s = mutableSnapshot()
    s.egoVehicle.dynamics = { massKg: 1500, wheelbaseM: 2.8, lfM: 1.2, lrM: 1.7 }
    expect(fields(validateSnapshot(s))).toContain('egoVehicle.dynamics.lrM')
    const ok = mutableSnapshot()
    ok.egoVehicle.dynamics = {
      massKg: 1500,
      wheelbaseM: 2.8,
      lfM: 1.2,
      lrM: 1.6,
      dynamicsModel: 'bicycle',
    }
    expect(validateSnapshot(ok)).toEqual([])
  })
})

describe('位姿校验', () => {
  it('边界内通过，边界外在 pose.x/pose.y 上报错', () => {
    expect(validateVehiclePose(0, 0, 90)).toEqual([])
    expect(fields(validateVehiclePose(100, -100, -180))).toEqual([])
    expect(fields(validateVehiclePose(100.1, 0))).toContain('pose.x')
    expect(fields(validateVehiclePose(0, -100.1))).toContain('pose.y')
    expect(fields(validateVehiclePose(NaN, 0))).toContain('pose.x')
  })

  it('偏航角 -180..180°，181° 失败', () => {
    expect(fields(validateVehiclePose(0, 0, 181))).toContain('pose.yaw')
    expect(validateVehiclePose(0, 0, -180)).toEqual([])
    expect(validateVehiclePose(0, 0)).toEqual([])
  })
})

describe('草稿车辆创建', () => {
  it('默认在北行车道（15, 3.5，朝向北 90°），行为巡航，无路线', () => {
    const v = createDraftVehicle('draft-npc-1', 'sedan')
    expect(v.id).toBe('draft-npc-1')
    expect(v.kind).toBe('vehicle')
    expect(v.model).toBe('sedan')
    expect(v.pose).toEqual({ x: 15, y: 3.5, z: 0, yaw: 90 })
    expect(v.speedMps).toBe(0)
    expect(v.behavior).toBe('cruise')
    expect(v.routeId).toBeNull()
  })

  it('可指定位姿', () => {
    const v = createDraftVehicle('draft-npc-2', 'van', { x: -20, y: -3.5, yawDeg: -90 })
    expect(v.pose).toEqual({ x: -20, y: -3.5, z: 0, yaw: -90 })
  })
})
