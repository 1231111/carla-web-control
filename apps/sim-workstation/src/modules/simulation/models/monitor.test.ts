import { describe, expect, it } from 'vitest'
import {
  eventFilterOf,
  lidarHistogram,
  mergeMonitorEvents,
  nearestCurveSample,
  normalizeRunTransition,
  normalizeSimEvent,
  type MonitorEvent,
} from './monitor'

describe('monitor model (P14)', () => {
  it('normalizeSimEvent：Demo 事件原样归一化；CARLA 事件无 id/frame 时用 seq 派生 id、frame 为 null', () => {
    const demo = normalizeSimEvent(
      { id: 'ev-1', seq: 3, time: 2.0, frame: 40, type: 'near_miss', message: '近碰' },
      'fallback',
    )
    expect(demo).toMatchObject({ id: 'ev-1', kind: 'sim', time: 2.0, frame: 40, seq: 3 })
    const carla = normalizeSimEvent(
      { seq: 7, time: 1.5, type: 'collision', message: '碰撞' },
      'fallback',
    )
    expect(carla).toMatchObject({ id: 'seq-7', kind: 'sim', time: 1.5, frame: null })
    const noSeq = normalizeSimEvent({ time: 0, type: 'x', message: 'm' }, 'fallback-9')
    expect(noSeq.id).toBe('fallback-9')
  })

  it('normalizeRunTransition：state@at 作 id，时间只记墙钟', () => {
    const e = normalizeRunTransition({ state: 'RUNNING', reason: 'run started', at: '2026-12-01T07:00:00Z' })
    expect(e).toMatchObject({
      id: 'run:RUNNING@2026-12-01T07:00:00Z',
      kind: 'run', time: null, wallAt: '2026-12-01T07:00:00Z', frame: null,
      type: 'run:RUNNING', message: 'run started',
    })
  })

  it('mergeMonitorEvents：按 id 去重、按观测顺序追加、超 cap 丢最旧', () => {
    const a: MonitorEvent = { id: 'a', kind: 'sim', time: 1, wallAt: null, frame: 10, type: 'near_miss', message: 'm' }
    const b: MonitorEvent = { id: 'b', kind: 'sim', time: 2, wallAt: null, frame: 20, type: 'collision', message: 'm' }
    const dup: MonitorEvent = { ...a, message: 'changed' }
    const merged = mergeMonitorEvents([a], [dup, b], 10)
    expect(merged.map((e) => e.id)).toEqual(['a', 'b'])
    expect(merged[0].message).toBe('m') // 旧条目保留，不覆盖
    const capped = mergeMonitorEvents([a, b], [
      { id: 'c', kind: 'sim', time: 3, wallAt: null, frame: 30, type: 'x', message: 'm' },
    ], 2)
    expect(capped.map((e) => e.id)).toEqual(['b', 'c'])
  })

  it('eventFilterOf：Run 转换归 run，未知类型归 other', () => {
    const run: MonitorEvent = { id: 'r', kind: 'run', time: null, wallAt: 'x', frame: null, type: 'run:FAILED', message: 'm' }
    expect(eventFilterOf(run)).toBe('run')
    expect(eventFilterOf({ id: '1', kind: 'sim', time: 1, wallAt: null, frame: 1, type: 'collision', message: 'm' })).toBe('collision')
    expect(eventFilterOf({ id: '2', kind: 'sim', time: 1, wallAt: null, frame: 1, type: 'run_start', message: 'm' })).toBe('other')
  })

  it('lidarHistogram：与 P11 同款分桶（含 80 m 以上）', () => {
    const hist = lidarHistogram([
      { range: 5 }, { range: 15 }, { range: 25 }, { range: 50 }, { range: 90 },
    ])
    expect(hist.map((b) => b.count)).toEqual([1, 1, 1, 1, 1])
    expect(lidarHistogram([]).every((b) => b.count === 0)).toBe(true)
  })

  it('nearestCurveSample：找最近采样点；空缓存返回 null', () => {
    const points = [
      { t: 1.0, speed: 5, steer: 0, accel: 0.5 },
      { t: 2.0, speed: 6, steer: 0.1, accel: 0.6 },
      { t: 3.0, speed: 7, steer: 0, accel: 0.4 },
    ]
    const nearest = nearestCurveSample(points, 2.1)
    expect(nearest?.point).toEqual(points[1])
    expect(nearest?.delta).toBeCloseTo(0.1)
    expect(nearestCurveSample(points, 10)?.point).toEqual(points[2])
    expect(nearestCurveSample(points, 10)?.delta).toBeCloseTo(7)
    expect(nearestCurveSample([], 1)).toBeNull()
  })
})
