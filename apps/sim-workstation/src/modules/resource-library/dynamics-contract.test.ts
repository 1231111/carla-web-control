import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import {
  dynamicsBindingFromResourceVersions, dynamicsProfileVersions, nativeDynamicsSettings,
  parseDynamicsEvidence, readDynamics, singleDynamicsBinding, uniformDynamicsBinding,
  unsupportedDynamicsParams, dynamicsBindingForVehicle,
} from './nativeMass'
import DynamicsProfileSelect from './views/DynamicsProfileSelect.vue'
import DynamicsEvidence from './views/DynamicsEvidence.vue'
import { checkConfig, cloudVersion, expandUnifiedDynamicsBinding, policyVersion } from '../cloud-control/models/fleet'
import { prepareTrial } from '../dashboard/models/brakeTrial'
import { fakeManagedResource } from '../../test-helpers'

const tesla = (params: Record<string, unknown>, target: '1.0' | '0.9.16' = '1.0') =>
  nativeDynamicsSettings('tesla-model3', params, '用户填写 · 合成工况', target)!

describe('动力学契约：目标版本与能力矩阵', () => {
  it('档案写入 targetCarlaVersion，旧档案未声明仍可读，非法版本拒绝', () => {
    const config = tesla({ massKg: 1900 }, '0.9.16')
    expect(readDynamics(config)?.targetCarlaVersion).toBe('0.9.16')
    const legacy = structuredClone(config) as { nativePhysics: Record<string, unknown> }
    delete legacy.nativePhysics.targetCarlaVersion
    expect(readDynamics(legacy)?.targetCarlaVersion).toBeUndefined()
    const bad = structuredClone(config) as { nativePhysics: Record<string, unknown> }
    bad.nativePhysics.targetCarlaVersion = '0.9'
    expect(readDynamics(bad)).toBeNull()
  })
  it('0.9.16 不支持 ABS/TCS/最大扭矩/齿比，保存前拦截且中文说明', () => {
    const params = {
      maxTorqueNm: 600, forwardGearRatios: [3.1],
      wheels: [{ position: 'FL' as const, absEnabled: false, tractionControlEnabled: true, frictionMultiplier: 1.1 }],
    }
    const unsupported = unsupportedDynamicsParams(params, '0.9.16')
    expect(unsupported.map(row => row.label)).toEqual(
      expect.arrayContaining(['最大扭矩', '前进挡齿比', '防抱死制动（ABS）', '牵引力控制']))
    expect(unsupported[0].note).toContain('0.9.16')
    expect(nativeDynamicsSettings('tesla-model3', params, '合成', '0.9.16')).toBeNull()
    expect(nativeDynamicsSettings('tesla-model3', params, '合成', '1.0')).not.toBeNull()
    expect(unsupportedDynamicsParams({ massKg: 1900 }, '0.9.16')).toEqual([])
    expect(unsupportedDynamicsParams({ useAutomaticGears: true, gearChangeTimeS: 0.2 }, '0.9.16')).toEqual([])
    const nv = unsupportedDynamicsParams({ centerOfMassM: { z: 0.5 }, dragCoefficient: 0.3 }, '0.9.16')
    expect(nv.map(row => row.label)).toEqual(['重心位置', '风阻系数'])
    expect(nv[0].note).toContain('需真机核验')
  })
  it('历史版本可提取并冻结复现，绑定解析严格', () => {
    const resource = fakeManagedResource({
      id: 'dyn-1', version: 3,
      config: tesla({ massKg: 2000 }) as unknown as Record<string, unknown>,
      history: [
        { version: 1, config: tesla({ massKg: 1800 }, '0.9.16') },
        { version: 2, config: { model: 'sedan' } },
        { version: 3, config: tesla({ massKg: 1 }) },
      ],
    })
    const versions = dynamicsProfileVersions(resource)
    expect(versions.map(row => row.version)).toEqual([3, 1])
    expect(versions[1].profile.targetCarlaVersion).toBe('0.9.16')
    expect(dynamicsBindingFromResourceVersions([{ type: 'vehicle', id: 'dyn-1', version: 1 }]))
      .toEqual({ type: 'vehicle', id: 'dyn-1', version: 1 })
    expect(dynamicsBindingFromResourceVersions([])).toBeNull()
    expect(dynamicsBindingFromResourceVersions([
      { type: 'vehicle', id: 'a', version: 1 }, { type: 'vehicle', id: 'b', version: 1 },
    ])).toBeNull()
  })
})

describe('动力学统一选择组件', () => {
  const resource = fakeManagedResource({
    id: 'dyn-1', name: '纯电动力学', version: 2,
    config: tesla({ massKg: 2000 }) as unknown as Record<string, unknown>,
    history: [{ version: 1, config: tesla({ massKg: 1800 }) }],
  })
  it('未绑定中文拦截，选历史版冻结复现并上抛绑定', async () => {
    const wrapper = mount(DynamicsProfileSelect, {
      props: { resources: [resource], modelValue: null, label: '动力学档案' },
    })
    expect(wrapper.text()).toContain('未绑定动力学档案')
    expect(wrapper.text()).toContain('历史版 · 冻结复现')
    await wrapper.get('select').setValue('dyn-1@1')
    expect(wrapper.emitted('update:modelValue')).toEqual([[{ type: 'vehicle', id: 'dyn-1', version: 1 }]])
    await wrapper.setProps({ modelValue: { type: 'vehicle', id: 'dyn-1', version: 1 } })
    expect(wrapper.text()).toContain('已冻结绑定')
    expect(wrapper.text()).toContain('历史版复现')
  })
  it('蓝图不一致的档案禁用并说明', () => {
    const wrapper = mount(DynamicsProfileSelect, {
      props: { resources: [resource], modelValue: null, blueprintId: 'vehicle.nissan.patrol' },
    })
    expect(wrapper.get('option[value="dyn-1@2"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('蓝图不一致')
  })
})

describe('全参数证据', () => {
  it('参数行数组渲染原始/目标/回读/恢复，中文名单位齐全', () => {
    const wrapper = mount(DynamicsEvidence, {
      props: {
        evidence: [
          { key: 'massKg', label: '整车质量', unit: 'kg', original: 1800, target: 1900, readback: 1900, restored: 1800 },
          { key: 'wheels.FL.absEnabled', original: true, target: false, readback: false, restored: true },
          { key: 'torqueCurve', unit: 'r/min → N·m', original: [[0, 100]], target: [[0, 120], [6000, 500]], readback: [[0, 120]], restored: null },
        ],
      },
    })
    const text = wrapper.text()
    for (const expected of ['整车质量', 'kg', '1800', '1900', '左前轮防抱死制动（ABS）', '开启', '关闭', '原始', '目标', '回读', '恢复']) {
      expect(text).toContain(expected)
    }
  })
  it('逐轮展开（云控四车分轮）与旧质量回执兼容', () => {
    const rounds = parseDynamicsEvidence([
      { vutId: 'V1', rows: [{ key: 'massKg', original: 1, target: 2, readback: 2, restored: 1 }] },
      { vutId: 'V2', rows: [{ key: 'massKg', original: 3, target: 4, readback: 4, restored: 3 }] },
    ])
    expect(rounds.map(row => row.label)).toEqual(['V1', 'V2'])
    const wrapper = mount(DynamicsEvidence, {
      props: {
        legacy: {
          initialize: {
            resourceId: 'dyn-1', resourceVersion: 2, resourceSha256: 'f'.repeat(64),
            blueprintId: 'vehicle.tesla.model3', beforeMassKg: 1800, targetMassKg: 1900,
            readbackMassKg: 1900, driftDetected: false, state: 'applied',
            preparationFrames: [{ frame: 1, simulationTime: 1, readbackMassKg: 1900 }],
          },
        },
      },
    })
    expect(wrapper.text()).toContain('旧质量回执')
    expect(wrapper.text()).toContain('帧 1 1900 kg')
    expect(wrapper.text()).toContain('尚无停止恢复回执')
    const report = parseDynamicsEvidence({
      schemaVersion: 'aw-hil.dynamics-report/1', status: 'applied-and-restored',
      vehicles: [{ vehicleKey: 'V2', parameters: [
        { key: 'massKg', labelZh: '整车质量', unit: 'kg', baseline: 1800, target: 1900, readback: 1900, restored: 1800 },
      ] }],
    })
    expect(report[0].label).toBe('V2')
    expect(report[0].rows[0]).toEqual(expect.objectContaining(
      { label: '整车质量', original: 1800, target: 1900, restored: 1800 }))
    expect(dynamicsBindingForVehicle({ dynamicsBinding: singleDynamicsBinding(
      { type: 'vehicle', id: 'dyn-1', version: 2 }) }))
      .toEqual({ type: 'vehicle', id: 'dyn-1', version: 2 })
    const unbound = mount(DynamicsEvidence, {
      props: { evidence: {
        schemaVersion: 'aw-hil.dynamics-report/1', status: 'legacy-unbound',
        binding: null, vehicles: [], productionAccepted: false,
        note: '该 Run 未绑定动力学档案（历史/非正式入口），无应用与回读证据',
      } },
    })
    expect(unbound.text()).toContain('历史未绑定')
    expect(unbound.text()).toContain('无应用与回读证据')
  })
})

describe('云控与制动绑定契约', () => {
  const base = {
    mode: 'multi-vut', executionTarget: 'carla-gateway',
    cloudControl: {
      cloudVersion, policyVersion, steps: 12,
      blueprints: Array(4).fill('vehicle.tesla.model3'),
    },
    bsm: null,
  }
  it('云控缺绑定/缺一车拦截，统一档案展开四份', () => {
    expect(() => checkConfig(base)).toThrow()
    expect(() => checkConfig({
      ...base, dynamicsBindings: expandUnifiedDynamicsBinding({ type: 'vehicle', id: 'dyn-1', version: 2 }).slice(0, 3),
    })).toThrow('每辆都必须')
    const config = checkConfig({
      ...base, dynamicsBindings: expandUnifiedDynamicsBinding({ type: 'vehicle', id: 'dyn-1', version: 2 }),
    })
    expect(config.dynamicsBinding.mode).toBe('per-vehicle')
    expect(config.dynamicsBinding.vehicles).toHaveLength(4)
    expect(new Set(config.dynamicsBinding.vehicles.map(row => row.resourceVersion))).toEqual(new Set([2]))
    const uniform = checkConfig({ ...base, dynamicsBinding: uniformDynamicsBinding(
      { type: 'vehicle', id: 'dyn-1', version: 3 }) })
    expect(uniform.dynamicsBinding.vehicles.map(row => row.vehicleKey)).toEqual(['V1', 'V2', 'V3', 'V4'])
  })
  it('制动未绑定在任何写入前拦截', async () => {
    await expect(prepareTrial({
      name: '制动', projectId: 'p', baseline: null, dynamicsBinding: null,
      ruleId: 'r', ruleVersion: 'v1',
    }, () => {}, new AbortController().signal)).rejects.toThrow('未绑定动力学档案')
  })
})
