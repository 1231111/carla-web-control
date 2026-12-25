import { describe, expect, it } from 'vitest'
import { brokenMarking } from './roadRendering'

describe('道路虚线按实际里程切割', () => {
  it('两采样点直路也保持三米实段与三米空段', () => {
    const vertices = brokenMarking([[0, 0], [12, 0]], [[0, .1], [12, .1]])
    expect(vertices.length).toBe(36)
    const x = [...vertices].filter((_, i) => i % 3 === 0)
    expect(new Set(x)).toEqual(new Set([0, 3, 6, 9]))
  })
  it('跨采样段不重新开始虚线周期', () => {
    const vertices = brokenMarking([[0, 0], [4, 0], [8, 0]], [[0, .1], [4, .1], [8, .1]])
    expect([...vertices].filter((_, i) => i % 3 === 0)).toContain(6)
    expect([...vertices].filter((_, i) => i % 3 === 0)).not.toContain(4)
  })
})
