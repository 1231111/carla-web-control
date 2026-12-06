import { describe, expect, it } from 'vitest'
import { appendFrame, buildCloud, CONTOUR_BAND, GROUND_LEVEL, type NormalizedFrame } from './pointCloud.mjs'

const frame = (points: number[][]): NormalizedFrame => ({
  points, intensities: points.map(() => 0.9), ego: null, measurementPose: null, frame: 1,
  updatedAt: 1, timestamp: 1, height: 2.4, mount: null, hasIntensity: true,
  sweepComplete: false, sweep: null,
})

const revolution = (points: number[][], id: number): NormalizedFrame => ({
  ...frame(points), frame: id, updatedAt: id, timestamp: id,
  sweepComplete: true, sweep: { complete: true, slices: 7, covered_bins: 36, bins: 36 },
})

describe('点云高度着色', () => {
  it('只有路面压暗，高于0.15 m的低矮目标也进入彩色段', () => {
    expect(GROUND_LEVEL).toBe(0.15)
    // Both points sit 5 m ahead so neither is dropped by the 1 m near-field guard.
    // z is sensor-local: +2.4 m mount puts them at 0.05 m (road) and 0.60 m (kerb/body).
    const cloud = buildCloud([frame([[5, 0, -2.35], [5, 0, -1.8]])], 'height', 80)
    expect(cloud.count).toBe(2)
    const road = [cloud.colors[0], cloud.colors[1], cloud.colors[2]]
    const lowTarget = [cloud.colors[3], cloud.colors[4], cloud.colors[5]]
    expect(road[0]).toBeCloseTo(0.04, 3)
    expect(road[1]).toBeCloseTo(0.09, 3)
    expect(road[2]).toBeCloseTo(0.11, 3)
    // The 0.6 m return must be visibly above the road's near-black instead of the
    // old identical dot, and must carry real blue/green chroma.
    expect(lowTarget[0] + lowTarget[1] + lowTarget[2]).toBeGreaterThan(0.8)
    expect(lowTarget[2]).toBeGreaterThan(0.5)
    expect(lowTarget[1]).toBeGreaterThan(road[1] + 0.2)
  })

  it('强度模式不被路面压暗分支吞掉', () => {
    const cloud = buildCloud([frame([[5, 0, -2.35]])], 'intensity', 80)
    expect(cloud.colors[0] + cloud.colors[1] + cloud.colors[2]).toBeGreaterThan(0.8)
  })
})

describe('整圈替换 vs 多帧合并', () => {
  it('网关声明整圈已扫完时只渲染最新一圈，不再叠加近似重复的旧圈', () => {
    let history: NormalizedFrame[] = []
    history = appendFrame(history, revolution([[5, 0, -2]], 1))
    expect(history).toHaveLength(1)
    history = appendFrame(history, revolution([[5, 0, -2], [6, 0, -2]], 2))
    // 旧行为会保留 2~3 帧，点云数量在 16k/32k/48k 之间来回跳，看起来就是闪烁。
    expect(history).toHaveLength(1)
    expect(history[0].frame).toBe(2)
    expect(history[0].points).toHaveLength(2)
  })

  it('半圈/旧格式载荷仍按时间合并，保持原有兼容语义', () => {
    // 旧载荷没有 sweep 声明，只能沿用"停着就合并 500 ms 内几帧"的兼容语义。
    const ego = { id: 1, location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0, pitch: 0, roll: 0 }, speed_mps: 0 }
    const first = { ...frame([[5, 0, -2]]), ego }
    const second = { ...frame([[6, 0, -2]]), ego, frame: 2, updatedAt: 1.2, timestamp: 1.2 }
    let history = appendFrame([], first)
    history = appendFrame(history, second)
    expect(history).toHaveLength(2)
  })

  it('同一帧重复轮询不会重复入栈', () => {
    const once = revolution([[5, 0, -2]], 1)
    expect(appendFrame([once], once)).toHaveLength(1)
  })
})

describe('车/人轮廓权重', () => {
  it('同一水平格内跨越高度的回波被判为竖直结构，得到最强轮廓权重', () => {
    // Two returns in one 1.2 m cell: 0.20 m and 1.50 m above the road.
    const cloud = buildCloud([frame([[5, 0, -2.2], [5, 0, -0.9]])], 'height', 80)
    expect(cloud.count).toBe(2)
    expect(cloud.emphasis[0]).toBe(1)
    expect(cloud.emphasis[1]).toBe(1)
  })

  it('纯路面回波永不被当成轮廓', () => {
    const cloud = buildCloud([frame([[5, 0, -2.35], [6, 0, -2.34], [7, 0, -2.36]])], 'height', 80)
    expect(Array.from(cloud.emphasis)).toEqual([0, 0, 0])
  })

  it('高于目标带的竖直面只提亮一半，不能盖过车身与行人', () => {
    // Same cell: 0.40 m kerb plus a 2.80 m facade return at the same range.
    const cloud = buildCloud([frame([[5, 0, -2.0], [5, 0, 0.4]])], 'height', 80)
    expect(cloud.emphasis[0]).toBe(1)
    expect(cloud.emphasis[1]).toBeCloseTo(0.62, 5)
    expect(CONTOUR_BAND).toBe(2.6)
  })

  it('离地孤立回波保持中间权重，不被误判成竖直结构', () => {
    const cloud = buildCloud([frame([[5, 0, -1.9]])], 'height', 80)
    expect(cloud.emphasis[0]).toBe(0.5)
  })
})
