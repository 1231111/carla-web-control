/**
 * 环境（P10）模型测试：校验 / 时钟派生 / 交叉提示 / 能力映射表。
 * 不碰渲染、不碰后端。
 */
import { describe, expect, it } from 'vitest'
import {
  CAPABILITY_LEVEL_LABELS,
  ENVIRONMENT_CAPABILITY,
  deriveTimeOfDay,
  deriveTimeOfDayFromClock,
  environmentCrossWarnings,
  validateEnvironmentPatch,
} from './scene'
import type { EnvironmentDraft } from './scene'

describe('validateEnvironmentPatch', () => {
  it('空补丁通过', () => {
    expect(validateEnvironmentPatch({})).toEqual([])
  })

  it('全部有效字段通过', () => {
    expect(validateEnvironmentPatch({
      weather: 'rain',
      lighting: 'night',
      clockTime: '22:30',
      timeOfDay: 'night',
      rain: 0.5,
      fog: 0.25,
      snow: 0.1,
      roadState: 'wet',
      friction: 0.5,
    })).toEqual([])
  })

  it('非法天气报 weather 字段', () => {
    const issues = validateEnvironmentPatch({ weather: 'hurricane' })
    expect(issues).toHaveLength(1)
    expect(issues[0].field).toBe('weather')
  })

  it('非法光照/时段/道路状态各报自己的字段', () => {
    expect(validateEnvironmentPatch({ lighting: 'noon' })[0].field).toBe('lighting')
    expect(validateEnvironmentPatch({ timeOfDay: 'midnight' })[0].field).toBe('timeOfDay')
    expect(validateEnvironmentPatch({ roadState: 'muddy' })[0].field).toBe('roadState')
  })

  it('雨/雾/雪超出 0–1 各报自己的字段', () => {
    expect(validateEnvironmentPatch({ rain: 1.2 })[0].field).toBe('rain')
    expect(validateEnvironmentPatch({ fog: -0.1 })[0].field).toBe('fog')
    expect(validateEnvironmentPatch({ snow: 2 })[0].field).toBe('snow')
  })

  it('附着系数超出 0.1–0.9 报 friction 字段', () => {
    expect(validateEnvironmentPatch({ friction: 0.05 })[0].field).toBe('friction')
    expect(validateEnvironmentPatch({ friction: 1 })[0].field).toBe('friction')
  })

  it('时刻格式错误报 clockTime 字段', () => {
    expect(validateEnvironmentPatch({ clockTime: '25:00' })[0].field).toBe('clockTime')
    expect(validateEnvironmentPatch({ clockTime: '9:30' })[0].field).toBe('clockTime')
    expect(validateEnvironmentPatch({ clockTime: 'ab:cd' })[0].field).toBe('clockTime')
  })

  it('多个非法字段一次全部报出', () => {
    const issues = validateEnvironmentPatch({ weather: 'x', friction: 5, clockTime: '99:99' })
    expect(issues.map((i) => i.field).sort()).toEqual(['clockTime', 'friction', 'weather'])
  })

  it('null 时刻表示清除，不报错', () => {
    expect(validateEnvironmentPatch({ clockTime: null })).toEqual([])
  })

  it('边界值通过', () => {
    expect(validateEnvironmentPatch({ rain: 0, fog: 1, snow: 1, friction: 0.1 })).toEqual([])
    expect(validateEnvironmentPatch({ friction: 0.9, clockTime: '00:00' })).toEqual([])
    expect(validateEnvironmentPatch({ clockTime: '23:59' })).toEqual([])
  })
})

describe('deriveTimeOfDayFromClock', () => {
  it.each([
    ['05:00', 'dawn'],
    ['07:59', 'dawn'],
    ['08:00', 'day'],
    ['16:59', 'day'],
    ['17:00', 'dusk'],
    ['18:59', 'dusk'],
    ['19:00', 'night'],
    ['04:59', 'night'],
    ['00:00', 'night'],
    ['23:59', 'night'],
  ])('%s → %s', (clock, expected) => {
    expect(deriveTimeOfDayFromClock(clock)).toBe(expected)
  })

  it('非法格式由 validateEnvironmentPatch 拦截，不进派生（派生假设输入已校验，与后端同规则）', () => {
    expect(validateEnvironmentPatch({ clockTime: '25:00' })).toHaveLength(1)
    expect(validateEnvironmentPatch({ clockTime: '9:30' })).toHaveLength(1)
    expect(validateEnvironmentPatch({ clockTime: '' })).toHaveLength(1)
  })
})

describe('deriveTimeOfDay', () => {
  it('时刻优先于光照', () => {
    expect(deriveTimeOfDay({ clockTime: '06:00', lighting: 'night' })).toBe('dawn')
    expect(deriveTimeOfDay({ clockTime: '22:00', lighting: 'day' })).toBe('night')
  })

  it('无时刻时由光照派生', () => {
    expect(deriveTimeOfDay({ lighting: 'day' })).toBe('day')
    expect(deriveTimeOfDay({ lighting: 'dusk' })).toBe('dusk')
    expect(deriveTimeOfDay({ lighting: 'night' })).toBe('night')
  })

  it('两者都缺返回 null', () => {
    expect(deriveTimeOfDay({})).toBeNull()
    expect(deriveTimeOfDay({ lighting: null, clockTime: null })).toBeNull()
  })
})

describe('environmentCrossWarnings', () => {
  const base: EnvironmentDraft = {
    weather: 'clear',
    timeOfDay: 'day',
    rain: 0,
    fog: 0,
    snow: 0,
    roadState: 'dry',
    friction: 0.8,
    lighting: null,
    clockTime: null,
  }

  it('结冰路面摩擦 > 0.30 提示', () => {
    const ws = environmentCrossWarnings({ ...base, roadState: 'icy', friction: 0.5 })
    expect(ws).toHaveLength(1)
    expect(ws[0]).toContain('0.30')
  })

  it('结冰路面摩擦 ≤ 0.30 无提示', () => {
    expect(environmentCrossWarnings({ ...base, roadState: 'icy', friction: 0.3 })).toEqual([])
  })

  it('积雪路面摩擦 > 0.50 提示', () => {
    expect(environmentCrossWarnings({ ...base, roadState: 'snow-covered', friction: 0.6 })).toHaveLength(1)
    expect(environmentCrossWarnings({ ...base, roadState: 'snow-covered', friction: 0.5 })).toEqual([])
  })

  it('干燥路面不提示', () => {
    expect(environmentCrossWarnings(base)).toEqual([])
  })
})

describe('ENVIRONMENT_CAPABILITY', () => {
  it('覆盖 8 项能力，每项有 Demo/CARLA 级别与说明', () => {
    expect(ENVIRONMENT_CAPABILITY).toHaveLength(8)
    for (const row of ENVIRONMENT_CAPABILITY) {
      expect(['supported', 'partial', 'unsupported']).toContain(row.demo)
      expect(['supported', 'partial', 'unsupported']).toContain(row.carla)
      expect(row.note.length).toBeGreaterThan(0)
    }
  })

  it('附着系数：Demo 支持，CARLA 不支持', () => {
    const row = ENVIRONMENT_CAPABILITY.find((r) => r.key === 'roadFriction')!
    expect(row.demo).toBe('supported')
    expect(row.carla).toBe('unsupported')
  })

  it('天气：Demo 支持，CARLA 部分支持', () => {
    const row = ENVIRONMENT_CAPABILITY.find((r) => r.key === 'weather')!
    expect(row.demo).toBe('supported')
    expect(row.carla).toBe('partial')
  })

  it('光照/时刻/雪/道路状态：CARLA 不支持', () => {
    for (const key of ['lighting', 'clockTime', 'snow', 'roadState']) {
      const row = ENVIRONMENT_CAPABILITY.find((r) => r.key === key)!
      expect(row.carla).toBe('unsupported')
    }
  })

  it('级别标签齐全', () => {
    expect(CAPABILITY_LEVEL_LABELS.supported).toBe('支持')
    expect(CAPABILITY_LEVEL_LABELS.partial).toBe('部分支持')
    expect(CAPABILITY_LEVEL_LABELS.unsupported).toBe('不支持')
  })
})
