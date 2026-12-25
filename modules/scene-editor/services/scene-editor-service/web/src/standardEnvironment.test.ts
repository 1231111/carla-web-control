import { describe, expect, it } from 'vitest'
import { validateStandardEnvironment, validateEnvironmentConsistency } from './standardEnvironment'
import { createComposerState, editScene, undo, redo } from './sceneComposer'
function definition(): any { return { schemaVersion: 'aw-hil.standard-environment-definition/1', dateTime: '2026-12-23T08:30:00', animation: false, cloudState: 'free', sun: { intensityLux: 12000, azimuthRad: 1.2, elevationRad: .4 }, fogVisualRangeM: 2000, precipitation: { type: 'dry', intensity: 0 }, source: { kind: 'design', reference: '显式软件验证设计，非天气实测' } } }
describe('标准环境设计合同', () => {
  it('完整字段保留并与天气时刻一致，旧场景不补定义', () => {
    const value = definition(); expect(validateStandardEnvironment(value)).toEqual(value)
    expect(() => validateEnvironmentConsistency({ weather: 'clear', clockTime: '08:30', standardDefinition: value })).not.toThrow()
    const state = createComposerState(); expect(state.environment).not.toHaveProperty('standardDefinition')
  })
  it.each([
    (value: any) => { value.dateTime = '2026-02-30T12:00:00' },
    (value: any) => { value.sun.intensityLux = null },
    (value: any) => { value.sun.elevationRad = Math.PI },
    (value: any) => { value.fogVisualRangeM = 0 },
    (value: any) => { value.source.reference = '' },
    (value: any) => { value.precipitation = { type: 'rain', intensity: 0 } },
    (value: any) => { value.precipitation = { type: 'dry', intensity: .5 } },
  ])('拒绝不完整或矛盾物理设计', mutate => { const value = definition(); mutate(value); expect(() => validateStandardEnvironment(value)).toThrow() })
  it('雨雪强度和时刻不一致时拒绝', () => {
    const value = definition()
    expect(() => validateEnvironmentConsistency({ weather: 'clear', clockTime: '09:00', standardDefinition: value })).toThrow('时刻')
    expect(() => validateEnvironmentConsistency({ weather: 'rain', rain: .3, standardDefinition: value })).toThrow()
    value.cloudState = 'rainy'; value.precipitation = { type: 'rain', intensity: .3 }
    expect(() => validateEnvironmentConsistency({ weather: 'rain', rain: .3, standardDefinition: value })).not.toThrow()
  })
  it('标准环境作为一次历史命令，撤销重做完整恢复且失败原子拒绝', () => {
    const state = createComposerState(), before = JSON.stringify(state.environment)
    editScene(state, { environment: { weather: 'clear', clockTime: '08:30', standardDefinition: definition() } })
    expect(state.undo).toHaveLength(1); undo(state); expect(JSON.stringify(state.environment)).toBe(before)
    redo(state); expect(state.environment.standardDefinition!.dateTime).toBe('2026-12-23T08:30:00')
    const saved = JSON.stringify(state)
    expect(() => editScene(state, { environment: { clockTime: '09:00' } })).toThrow('时刻')
    expect(JSON.stringify(state)).toBe(saved)
  })
})
