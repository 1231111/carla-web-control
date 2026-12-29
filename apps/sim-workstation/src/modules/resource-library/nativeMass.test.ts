import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nativeDynamicsSettings, nativeMassSettings, readDynamics, readMass } from './nativeMass'
import { matchedResources } from '../dashboard/models/benchTask'
import DynamicsEvidence from './views/DynamicsEvidence.vue'

describe('质量档案与独占回读', () => {
  it('拒绝错误车型、单位范围、混合参数和无来源记录', () => {
    for (const value of [true, 0, '10000.01', '1kg', Infinity, null]) {
      expect(nativeMassSettings('tesla-model3', value, '合成测试')).toBeNull()
    }
    expect(nativeMassSettings('suv', 1800, '合成测试')).toBeNull()
    expect(nativeMassSettings('tesla-model3', '1800', '  ')).toBeNull()
    const config = nativeMassSettings('nissan-patrol', '2100', '合成工况')
    expect(readMass(config)?.blueprintId).toBe('vehicle.nissan.patrol')
    expect(readMass({ ...config, dynamics: {} })).toBeNull()
    expect(readMass({ ...config, model: 'tesla-model3' })).toBeNull()
  })
  it('校验冻结后的资源版本、蓝图和源类型', () => {
    const asset = { id: 'r', version: 3, kind: 'vehicle', sha256: 'b'.repeat(64),
      value: nativeMassSettings('nissan-patrol', '2300', '合成测试') }
    const refs = [{ id: 'r', version: 3, type: 'vehicle' }]
    const ego = { typeId: 'vehicle.nissan.patrol' }
    expect(matchedResources([asset], refs, ego)).toBe(true)
    expect(matchedResources([asset], refs, { typeId: 'vehicle.tesla.model3' })).toBe(false)
    expect(matchedResources([{ ...asset, version: 2 }], refs, ego)).toBe(false)
    expect(matchedResources([{ ...asset, kind: 'sensor' }], refs, ego)).toBe(false)
    expect(matchedResources([], refs, ego)).toBe(false)
  })
  it('恢复值与应用值分别展示，回滚及漂移不显示通过', () => {
    const common = { resourceId: 'id', resourceVersion: 1, resourceSha256: 'f'.repeat(64),
      blueprintId: 'vehicle.nissan.patrol', beforeMassKg: 2000, targetMassKg: 2050, driftDetected: false }
    const page = mount(DynamicsEvidence, { props: { legacy: {
      initialize: { ...common, state: 'applied', readbackMassKg: 2050,
        preparationFrames: [{ frame: 1, simulationTime: 1, readbackMassKg: 2050 }] },
      stop: { ...common, state: 'restored', readbackMassKg: 2000, driftDetected: true,
        preparationFrames: [{ frame: 11, simulationTime: 1.5, readbackMassKg: 2000 }] },
    } } })
    expect(page.text()).toContain('帧 11 2000 kg')
    expect(page.text()).toContain('检出漂移')
    expect(page.text()).not.toContain('通过')
  })
})

describe('动力学档案 v2', () => {
  it('生成稀疏 params 并可回读，旧 v1 转 params', () => {
    const config = nativeDynamicsSettings('tesla-model3', {
      massKg: 1900, centerOfMassM: { z: 0.2 }, dragCoefficient: 0.28,
      torqueCurve: [[0, 100], [6000, 500]], forwardGearRatios: [3.1, 2.0],
      reverseGearRatios: [-3.1], useAutomaticGears: true,
      wheels: [{ position: 'FL', frictionMultiplier: 1.1, absEnabled: false }],
    }, '用户填写 · 合成工况')
    expect(config?.nativePhysics.schemaVersion).toBe('aw-hil.native-dynamics/2')
    expect(readDynamics(config)?.params.wheels?.[0].frictionMultiplier).toBe(1.1)
    expect(readMass(config)).toMatchObject({ blueprintId: 'vehicle.tesla.model3', massKg: 1900 })
    const v1 = nativeMassSettings('nissan-patrol', 2100, '合成工况')
    expect(readDynamics(v1)?.params).toEqual({ massKg: 2100 })
    const noMass = nativeDynamicsSettings('tesla-model3', { maxTorqueNm: 600 }, '合成工况')
    expect(readMass(noMass)?.massKg).toBeUndefined()
    expect(readMass(noMass)?.blueprintId).toBe('vehicle.tesla.model3')
  })
  it('拒绝未知键、越界、重复车轮与曲线/齿比长度违规', () => {
    const bad: unknown[] = [
      { unknown: 1 }, { massKg: 10001 }, { dragCoefficient: 3 }, { centerOfMassM: {} },
      { torqueCurve: [[0, 100]] },
      { torqueCurve: Array.from({ length: 33 }, (_, i) => [i * 100, 100]) },
      { torqueCurve: [[100, 1], [100, 2]] },
      { forwardGearRatios: Array(13).fill(2) }, { forwardGearRatios: [-2] },
      { reverseGearRatios: [3.1] }, { useAutomaticGears: 'yes' },
      { wheels: [{ position: 'FL' }] },
      { wheels: [{ position: 'FL', radiusM: 0.35 }, { position: 'FL', radiusM: 0.36 }] },
      { wheels: [{ position: 'XX', radiusM: 0.35 }] },
      { wheels: [{ position: 'FL', frictionMultiplier: 4 }] },
    ]
    for (const params of bad) {
      expect(nativeDynamicsSettings('tesla-model3', params, '合成工况')).toBeNull()
    }
    expect(nativeDynamicsSettings('tesla-model3', {}, '合成工况')).not.toBeNull()
    expect(nativeDynamicsSettings('suv', { massKg: 1 }, '合成工况')).toBeNull()
    expect(nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, ' ')).toBeNull()
  })
})
