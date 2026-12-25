import { describe, expect, it } from 'vitest'
import { creationEntry, modelCreationPath, selfAuthoredSource } from './modelCreation'
import type { ModelingSpecs } from './modeling'

const specs = { types: { vehicle: { label: '车辆' }, person: { label: '行人' }, 'traffic-light': { label: '交通灯' } } } as ModelingSpecs

describe('自主建模与原件制作声明', () => {
  it.each([['vehicle', 'vehicle'], ['pedestrian', 'person'], ['traffic-light', 'traffic-light']] as const)('从%s进入独立建模，保留准确类型', (kind, type) => {
    expect(modelCreationPath(kind)).toBe(`/modeling?type=${type}`)
    expect(creationEntry(type, specs)).toEqual({ type, name: `新建${specs.types[type].label}` })
  })
  it('未知或重复类型不能静默选择其他模型', () => {
    for (const value of ['unknown', '__proto__', '', ['vehicle', 'person'], null]) expect(() => creationEntry(value, specs)).toThrow('类型无效')
    expect(creationEntry(undefined, specs).type).toBe('person')
  })
  it('自主声明绑定实际原件，并保留工具元数据，不伪造外部许可证', () => {
    const source = { fileName: 'own.glb', sha256: 'a'.repeat(64), origin: '', tool: 'Blender' }
    const result = selfAuthoredSource(source)
    expect(result.license).toEqual({ name: 'user-authored', reference: `用户自主制作声明；原件 SHA-256：${source.sha256}` })
    expect(result.source).toEqual({ ...source, origin: '用户自主制作：own.glb' })
    expect(source.origin).toBe('')
    expect(selfAuthoredSource({ ...source, sha256: 'b'.repeat(64) }).license.reference).not.toBe(result.license.reference)
  })
  it('未核验原件不能产生自主制作声明', () => {
    for (const source of [{ fileName: '', sha256: 'a'.repeat(64), origin: '' }, { fileName: 'own.glb', sha256: '', origin: '' }]) {
      expect(() => selfAuthoredSource(source)).toThrow('核验')
    }
  })
})
