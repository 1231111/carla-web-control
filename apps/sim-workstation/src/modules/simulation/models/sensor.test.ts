/**
 * src/modules/simulation/models/sensor.test.ts — P11 传感器测试。
 * 覆盖：类型标签/参数规格/标定规格/能力表完整性、标定校验、补丁校验
 * （合并后校验）、草稿传感器工厂、草稿覆盖层（传感器编辑 + 新增）、
 * 快照校验的 P11 规则（标定、gnss/imu 视场角、'scene' 挂载）。
 */
import { describe, expect, it } from 'vitest'
import { fakeRunState } from '../../../test-helpers'
import type { SceneEditState } from './types'
import {
  SENSOR_CALIBRATION_SPECS,
  SENSOR_CAPABILITY,
  SENSOR_RUNTIME_PARAMS,
  SENSOR_TYPE_LABELS,
  applyDraftOverlays,
  captureSnapshot,
  createDraftSensor,
  sensorSceneParams,
  validateSensorCalibration,
  validateSensorPatch,
  validateSnapshot,
  type SensorEntity,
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

function mutableSnapshot(): SceneSnapshot {
  return JSON.parse(
    JSON.stringify(captureSnapshot(fakeEdit(), fakeRunState())),
  ) as SceneSnapshot
}

function fields(issues: Array<{ field: string }>): string[] {
  return issues.map((i) => i.field)
}

/** 默认套件里的传感器（camera/lidar/radar/gnss）；imu/超声波用工厂建。 */
function defaultSensor(type: SensorEntity['type']): SensorEntity {
  const s = captureSnapshot(fakeEdit(), fakeRunState()).sensors!.find(
    (x) => x.type === type,
  )
  if (s) return JSON.parse(JSON.stringify(s)) as SensorEntity
  return createDraftSensor(type, 1)
}

describe('P11 传感器规格表', () => {
  it('六类传感器都有中文标签', () => {
    for (const t of ['camera', 'lidar', 'radar', 'gnss', 'imu', 'ultrasonic'] as const) {
      expect(SENSOR_TYPE_LABELS[t]).toBeTruthy()
    }
  })

  it('场景层参数：光学/超声波 4 项，gnss/imu 只有帧率 + 噪声', () => {
    for (const t of ['camera', 'lidar', 'radar', 'ultrasonic'] as const) {
      const keys = sensorSceneParams(t).map((s) => s.key)
      expect(keys).toEqual(['frequencyHz', 'fovDeg', 'rangeM', 'noiseSigma'])
    }
    for (const t of ['gnss', 'imu'] as const) {
      const keys = sensorSceneParams(t).map((s) => s.key)
      expect(keys).toEqual(['frequencyHz', 'noiseSigma'])
    }
    const lidar = sensorSceneParams('lidar')
    expect(lidar.find((s) => s.key === 'fovDeg')).toMatchObject({ min: 1, max: 360 })
    expect(lidar.find((s) => s.key === 'rangeM')).toMatchObject({ max: 500 })
    expect(lidar.find((s) => s.key === 'frequencyHz')).toMatchObject({ max: 200 })
  })

  it('运行层参数范围与后端一致（线数/畸变/丢点率/零偏）', () => {
    expect(SENSOR_RUNTIME_PARAMS.lidar.find((s) => s.key === 'channels'))
      .toMatchObject({ min: 1, max: 128, integer: true })
    expect(SENSOR_RUNTIME_PARAMS.camera.find((s) => s.key === 'distortion'))
      .toMatchObject({ min: -1, max: 1 })
    expect(SENSOR_RUNTIME_PARAMS.lidar.find((s) => s.key === 'dropout'))
      .toMatchObject({ min: 0, max: 1 })
    expect(SENSOR_RUNTIME_PARAMS.imu.find((s) => s.key === 'accelBias'))
      .toMatchObject({ min: -1, max: 1 })
    expect(SENSOR_RUNTIME_PARAMS.imu.find((s) => s.key === 'gyroBiasDeg'))
      .toMatchObject({ min: -10, max: 10 })
    expect(SENSOR_RUNTIME_PARAMS.gnss.find((s) => s.key === 'positionSigma'))
      .toMatchObject({ min: 0, max: 10 })
    expect(SENSOR_RUNTIME_PARAMS.radar.find((s) => s.key === 'velocityResolution'))
      .toMatchObject({ min: 0, max: 5 })
    expect(SENSOR_RUNTIME_PARAMS.ultrasonic.find((s) => s.key === 'maxRange'))
      .toMatchObject({ min: 0.2, max: 10 })
  })

  it('标定规格与后端一致（焦距/主点/线数/时间偏移）', () => {
    expect(SENSOR_CALIBRATION_SPECS.camera.find((s) => s.key === 'focalLengthPx'))
      .toMatchObject({ min: 100, max: 10000 })
    expect(SENSOR_CALIBRATION_SPECS.camera.find((s) => s.key === 'principalPointX'))
      .toMatchObject({ min: 0, max: 10000 })
    expect(SENSOR_CALIBRATION_SPECS.lidar.find((s) => s.key === 'channels'))
      .toMatchObject({ min: 1, max: 128, integer: true })
    for (const t of ['camera', 'lidar', 'radar', 'gnss', 'imu', 'ultrasonic'] as const) {
      expect(SENSOR_CALIBRATION_SPECS[t].find((s) => s.key === 'timeOffsetMs'))
        .toMatchObject({ min: -1000, max: 1000 })
    }
    expect(SENSOR_CALIBRATION_SPECS.radar).toHaveLength(1) // 只有时间偏移
  })

  it('能力表：六类齐全；imu/超声波 CARLA 不支持，其余双引擎支持', () => {
    expect(SENSOR_CAPABILITY.map((r) => r.type)).toEqual(
      ['camera', 'lidar', 'radar', 'gnss', 'imu', 'ultrasonic'],
    )
    for (const row of SENSOR_CAPABILITY) expect(row.demo).toBe('supported')
    expect(SENSOR_CAPABILITY.find((r) => r.type === 'imu')?.carla).toBe('unsupported')
    expect(SENSOR_CAPABILITY.find((r) => r.type === 'ultrasonic')?.carla).toBe('unsupported')
    for (const t of ['camera', 'lidar', 'radar', 'gnss'] as const) {
      expect(SENSOR_CAPABILITY.find((r) => r.type === t)?.carla).toBe('supported')
    }
  })
})

describe('P11 标定校验', () => {
  it('合法标定通过（Camera 内参 + 时间偏移；LiDAR 线数）', () => {
    expect(validateSensorCalibration('camera', {
      focalLengthPx: 1200, principalPointX: 960, principalPointY: 540, timeOffsetMs: 5,
    }, 'calibration')).toEqual([])
    expect(validateSensorCalibration('lidar', { channels: 64, timeOffsetMs: -2 }, 'calibration')).toEqual([])
  })

  it('未知键、越界值、非整数线数都报字段级错误', () => {
    expect(fields(validateSensorCalibration('camera', { foo: 1 }, 'calibration')))
      .toContain('calibration.foo')
    expect(fields(validateSensorCalibration('camera', { focalLengthPx: 50 }, 'calibration')))
      .toContain('calibration.focalLengthPx')
    expect(fields(validateSensorCalibration('lidar', { channels: 200 }, 'calibration')))
      .toContain('calibration.channels')
    expect(fields(validateSensorCalibration('lidar', { channels: 32.5 }, 'calibration')))
      .toContain('calibration.channels')
    expect(fields(validateSensorCalibration('radar', { timeOffsetMs: 2000 }, 'calibration')))
      .toContain('calibration.timeOffsetMs')
  })
})

describe('P11 传感器补丁校验（合并后）', () => {
  it('合法挂载/位置/旋转/帧率通过', () => {
    const s = defaultSensor('lidar')
    const known = new Set(['ego', 'npc-1'])
    expect(validateSensorPatch(s, { position: { x: 1.5 } }, known)).toEqual([])
    expect(validateSensorPatch(s, { mountEntityId: 'npc-1' }, known)).toEqual([])
    expect(validateSensorPatch(s, { mountEntityId: 'scene' }, known)).toEqual([])
    expect(validateSensorPatch(s, { rotation: { yaw: 90 } }, known)).toEqual([])
    expect(validateSensorPatch(s, { frequencyHz: 20 }, known)).toEqual([])
  })

  it('未知挂载实体拒绝', () => {
    const s = defaultSensor('lidar')
    expect(fields(validateSensorPatch(s, { mountEntityId: 'no-such' }, new Set(['ego']))))
      .toContain('mountEntityId')
  })

  it('位置/旋转越界拒绝', () => {
    const s = defaultSensor('lidar')
    const known = new Set(['ego'])
    expect(fields(validateSensorPatch(s, { position: { x: 200 } }, known))).toContain('position.x')
    expect(fields(validateSensorPatch(s, { position: { z: 200 } }, known))).toContain('position.z')
    expect(fields(validateSensorPatch(s, { rotation: { yaw: 200 } }, known))).toContain('rotation.yaw')
  })

  it('gnss/imu 的视场角必须为 null；频率/噪声越界拒绝', () => {
    const gnss = defaultSensor('gnss')
    expect(fields(validateSensorPatch(gnss, { fovDeg: 90 }, new Set(['ego'])))).toContain('fovDeg')
    expect(fields(validateSensorPatch(gnss, { frequencyHz: 0 }, new Set(['ego'])))).toContain('frequencyHz')
    expect(fields(validateSensorPatch(gnss, { frequencyHz: 201 }, new Set(['ego'])))).toContain('frequencyHz')
    expect(fields(validateSensorPatch(gnss, { noiseSigma: -1 }, new Set(['ego'])))).toContain('noiseSigma')
  })

  it('标定键非法时补丁拒绝（合并后校验）', () => {
    const s = defaultSensor('camera')
    expect(fields(validateSensorPatch(s, { calibration: { foo: 1 } }, new Set(['ego']))))
      .toContain('calibration.foo')
    expect(fields(validateSensorPatch(s, { calibration: { focalLengthPx: 50 } }, new Set(['ego']))))
      .toContain('calibration.focalLengthPx')
  })
})

describe('P11 草稿传感器工厂', () => {
  it('各类型默认值与默认套件/后端一致', () => {
    const imu = createDraftSensor('imu', 1)
    expect(imu.frequencyHz).toBe(100)
    expect(imu.fovDeg).toBeNull()
    expect(imu.rangeM).toBeNull()
    const ultra = createDraftSensor('ultrasonic', 1)
    expect(ultra.fovDeg).toBe(60)
    expect(ultra.rangeM).toBe(5)
    const lidar = createDraftSensor('lidar', 1)
    expect(lidar.calibration).toEqual({ channels: 32 })
    const gnss = createDraftSensor('gnss', 1)
    expect(gnss.frequencyHz).toBe(10)
  })

  it('序号不同则 id 不同', () => {
    expect(createDraftSensor('imu', 1).id).not.toBe(createDraftSensor('imu', 2).id)
  })
})

describe('P11 草稿覆盖层（传感器）', () => {
  it('传感器编辑：位置合并、标定合并、挂载改动都应用，原快照不动', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    const out = applyDraftOverlays(snap, {
      sensorEdits: new Map([
        ['sensor-lidar-ego', { position: { x: 1.5 }, calibration: { channels: 64 } }],
        ['sensor-camera-ego', { mountEntityId: 'npc-1' }],
      ]),
    })
    const lidar = out.sensors!.find((s) => s.id === 'sensor-lidar-ego')!
    expect(lidar.position?.x).toBe(1.5)
    expect(lidar.position?.y).toBe(0) // 未改字段保留
    expect(lidar.calibration).toEqual({ channels: 64 })
    const camera = out.sensors!.find((s) => s.id === 'sensor-camera-ego')!
    expect(camera.mountEntityId).toBe('npc-1')
    expect(snap.sensors!.find((s) => s.id === 'sensor-lidar-ego')?.position?.x).toBe(0)
  })

  it('新增传感器追加进快照，重复应用不重复', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    const added = createDraftSensor('imu', 1)
    const once = applyDraftOverlays(snap, { addedSensors: [added] })
    expect(once.sensors!).toHaveLength(5)
    expect(once.sensors![4].type).toBe('imu')
    const twice = applyDraftOverlays(once, { addedSensors: [added] })
    expect(twice.sensors!).toHaveLength(5)
  })

  it('已删传感器不参与编辑（删除优先）', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    const out = applyDraftOverlays(snap, {
      deletedEntityIds: ['sensor-lidar-ego'],
      sensorEdits: new Map([['sensor-lidar-ego', { position: { x: 1.5 } }]]),
    })
    expect(out.sensors!.map((s) => s.id)).not.toContain('sensor-lidar-ego')
  })
})

describe('P11 快照校验（传感器规则）', () => {
  it('捕获的有效快照校验通过', () => {
    expect(validateSnapshot(captureSnapshot(fakeEdit(), fakeRunState()))).toEqual([])
  })

  it('gnss 视场角非空拒绝', () => {
    const s = mutableSnapshot()
    s.sensors![3].fovDeg = 90 // gnss
    expect(fields(validateSnapshot(s))).toContain('sensors[3].fovDeg')
  })

  it('标定非法拒绝（未知键 / 越界）', () => {
    const s = mutableSnapshot()
    s.sensors![0].calibration = { foo: 1 }
    expect(fields(validateSnapshot(s))).toContain('sensors[0].calibration.foo')
    const s2 = mutableSnapshot()
    s2.sensors![0].calibration = { focalLengthPx: 50 }
    expect(fields(validateSnapshot(s2))).toContain('sensors[0].calibration.focalLengthPx')
  })

  it('挂载到场景固定点合法，挂载到未知实体拒绝', () => {
    const s = mutableSnapshot()
    s.sensors![0].mountEntityId = 'scene'
    expect(validateSnapshot(s)).toEqual([])
    const s2 = mutableSnapshot()
    s2.sensors![0].mountEntityId = 'no-such-entity'
    expect(fields(validateSnapshot(s2))).toContain('sensors[0].mountEntityId')
  })

  it('新增 IMU/超声波传感器后快照仍有效', () => {
    const s = mutableSnapshot()
    s.sensors!.push(createDraftSensor('imu', 1))
    s.sensors!.push(createDraftSensor('ultrasonic', 1))
    expect(validateSnapshot(s)).toEqual([])
  })
})
