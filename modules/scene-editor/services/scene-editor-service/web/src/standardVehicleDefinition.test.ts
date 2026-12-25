import { reactive } from 'vue'
import { describe, expect, it } from 'vitest'
import { validateStandardVehicleDefinition, type StandardVehicleDefinition } from './assetTypes'
import { createStandardVehicleDraft, parseStandardVehicleJson, serializeStandardVehicleDraft } from './standardVehicleDefinition'

const hash = 'a'.repeat(64)
function definition(): StandardVehicleDefinition {
  const source = { kind: 'design' as const, reference: '离线界面契约夹具，非车型实测', sourceSha256: 'b'.repeat(64) }
  return { schemaVersion: 'aw-hil.standard-vehicle-definition/1', modelSha256: hash, vehicleCategory: 'car',
    referenceFrame: { unit: 'm', handedness: 'right', forward: '+X', left: '+Y', up: '+Z', origin: '夹具文档中的车辆原点' },
    modelToVehicle: { translationM: { x: 0, y: 0, z: 0 }, rotationDeg: { x: 0, y: 0, z: 0 }, rotationOrder: 'XYZ' },
    boundingBox: { center: { x: 0, y: 0, z: .7 }, dimensions: { lengthM: 4.3, widthM: 1.9, heightM: 1.5 } },
    axles: { front: { positionX: 1.3, positionZ: .3, trackWidth: 1.6, wheelDiameter: .7, maxSteeringRad: .5 },
      rear: { positionX: -1.3, positionZ: .3, trackWidth: 1.6, wheelDiameter: .7, maxSteeringRad: 0 } },
    performance: { maxSpeedMps: 40, maxAccelerationMps2: 4, maxDecelerationMps2: 8 },
    sources: { coordinates: { ...source }, boundingBox: { ...source }, axles: { ...source }, performance: { ...source } } }
}
describe('标准车辆定义表单与后端合同一致', () => {
  it('空白表单没有车辆类别、绑定摘要或数值默认值，留空不被强制转为零', () => {
    const draft = createStandardVehicleDraft()
    expect(draft.modelSha256).toBe(''); expect(draft.vehicleCategory).toBe('')
    expect(draft.translationM).toEqual({ x: null, y: null, z: null })
    expect(Object.values(draft.performance)).toEqual([null, null, null])
    expect(Object.values(draft.axles.front).every(value => value === null)).toBe(true)
    expect(() => serializeStandardVehicleDraft(draft, hash)).toThrow('原件摘要')
    draft.modelSha256 = hash
    expect(() => serializeStandardVehicleDraft(draft, hash)).toThrow('类别')
  })
  it('完整响应式表单输出独立可保存定义，0值须明确输入并保持原值', () => {
    const input = definition(), draft = reactive(createStandardVehicleDraft(input))
    const saved = serializeStandardVehicleDraft(draft, hash)
    expect(saved).toEqual(input)
    expect(saved.axles.rear.maxSteeringRad).toBe(0)
    expect(() => structuredClone(saved)).not.toThrow()
    draft.axles.front.positionX = 9
    expect(saved.axles.front.positionX).toBe(1.3); expect(input.axles.front.positionX).toBe(1.3)
  })
  it('模型更换后保留原摘要而不静默重绑，保存及JSON导入均要求匹配新原件', () => {
    const draft = createStandardVehicleDraft(definition()), other = 'c'.repeat(64)
    expect(() => serializeStandardVehicleDraft(draft, other)).toThrow('原件摘要')
    expect(draft.modelSha256).toBe(hash)
    expect(() => parseStandardVehicleJson(JSON.stringify(definition()), other)).toThrow('原件摘要')
    draft.modelSha256 = other
    expect(serializeStandardVehicleDraft(draft, other).modelSha256).toBe(other)
  })
  it('关键几何、性能与旋转上界和Python合同一致', () => {
    const row = definition()
    row.modelToVehicle.rotationDeg = { x: -180, y: 180, z: 0 }
    row.modelToVehicle.translationM = { x: -1_000_000, y: 1_000_000, z: 0 }
    row.axles.front.positionX = 1000; row.axles.rear.positionX = -1000
    row.axles.front.positionZ = -1000; row.axles.rear.positionZ = 1000
    row.axles.front.trackWidth = 20; row.axles.front.wheelDiameter = 10; row.axles.front.maxSteeringRad = Math.PI
    row.performance = { maxSpeedMps: 1000, maxAccelerationMps2: 100, maxDecelerationMps2: 100 }
    expect(validateStandardVehicleDefinition(row, hash)).toEqual(row)
  })
  it.each([
    (value: any) => { value.modelToVehicle.rotationDeg.z = 180.01 },
    (value: any) => { value.axles.front.positionX = 1000.01 },
    (value: any) => { value.axles.front.trackWidth = 20.01 },
    (value: any) => { value.axles.front.wheelDiameter = 10.01 },
    (value: any) => { value.performance.maxSpeedMps = 1000.01 },
    (value: any) => { value.performance.maxAccelerationMps2 = 100.01 },
    (value: any) => { value.performance.maxDecelerationMps2 = 100.01 },
    (value: any) => { value.axles.front.positionX = value.axles.rear.positionX },
    (value: any) => { value.modelToVehicle.translationM.x = null },
    (value: any) => { value.performance.maxAccelerationMps2 = '4' },
    (value: any) => { value.performance.maxDecelerationMps2 = Infinity },
    (value: any) => { value.sources.axles.reference = '' },
    (value: any) => { value.sources.coordinates.kind = '' },
    (value: any) => { value.sources.performance.sourceSha256 = ['b'.repeat(64)] },
  ])('拒绝越界、不完整、伪字符串数值及不可追溯来源 %#', mutate => {
    const row = definition(); mutate(row)
    expect(() => validateStandardVehicleDefinition(row, hash)).toThrow()
  })
  it('辅助JSON导入验证完整字段、单位、身份与预算，失败不改原草稿', () => {
    const draft = createStandardVehicleDraft(definition()), before = JSON.stringify(draft)
    expect(parseStandardVehicleJson(JSON.stringify(definition()), hash)).toEqual(definition())
    expect(() => parseStandardVehicleJson('{broken', hash)).toThrow('有效 JSON')
    expect(() => parseStandardVehicleJson(' '.repeat(64 * 1024 + 1), hash)).toThrow('64 KiB')
    expect(() => parseStandardVehicleJson(JSON.stringify({ ...definition(), unknown: 1 }), hash)).toThrow('不支持')
    expect(JSON.stringify(draft)).toBe(before)
  })
})
