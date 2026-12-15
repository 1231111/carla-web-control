import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nativeMassSettings, readMass } from './nativeMass'
import { matchedResources } from '../dashboard/models/benchTask'
import MassEvidence from './views/MassEvidence.vue'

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
    const page = mount(MassEvidence, { props: { evidence: {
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
