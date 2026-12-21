import { describe, expect, it } from 'vitest'
import { geometryBounds, meshStrip, resizeFromHandle, type RoadRequest } from './roads'

describe('真实路网预览坐标与模板尺寸', () => {
  it('ENU 转换保持三角面朝向和原始尺寸，不归一化道路宽度', () => {
    const mesh = meshStrip([[0, 2], [10, 2]], [[0, -2], [10, -2]])
    expect([...mesh.slice(0, 9)]).toEqual([0, 0, -2, 0, 0, 2, 10, 0, -2])
    expect(mesh.length).toBe(18)
    expect(() => meshStrip([[0, 0]], [])).toThrow('采样不一致')
    expect(() => meshStrip([[0, 0], [NaN, 0]], [[0, 1], [1, 1]])).toThrow('非法坐标')
  })
  it('尺寸手柄产生新制作参数，边界由生成器明确拒绝而非暗自截断', () => {
    const value: RoadRequest = { parameters: { template: 'curve', lengthM: 100, radiusM: 60,
      lanesPerDirection: 2, laneWidthM: 3.5, signals: [] }, roadMu: .4, segments: [] }
    const next = resizeFromHandle(value, 'radius', 25)
    expect(next.parameters.radiusM).toBe(25)
    expect(value.parameters.radiusM).toBe(60)
    expect(next.roadMu).toBe(.4)
    expect(() => resizeFromHandle(value, 'length', Infinity)).toThrow('有限')
  })
  it('空道路没有伪造默认路网', () => {
    expect(geometryBounds({ roads: [], signals: [] })).toBeNull()
  })
})
