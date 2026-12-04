import { describe, expect, it } from 'vitest'
import {
  findFrameIndexForFrameId,
  findFrameIndexForTime,
  replayCurvePoints,
  replayDurationSec,
  replayFrameToRunState,
  type ReplayFrame,
} from './replay'

function frame(frameId: number, simTime: number, speed = 5): ReplayFrame {
  return {
    frameId,
    simTime,
    ego: { x: frameId, y: 1, yaw: 0.1, speed, steer: 0.05, throttle: 0.4, brake: 0, gear: 'D', accel: 0.2 },
    npcs: [{ id: 'npc-1', type: 'sedan', x: 10, y: 2, yaw: 0.1, speed: 4, length: 4.4, width: 1.9, color: '#f00' }],
    participants: [],
    trafficLight: { phase: 'EW_GREEN', timeInPhase: 1 },
    collisions: 0,
    nearMisses: 1,
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0 },
  }
}

describe('replayFrameToRunState', () => {
  it('把帧还原为与实时快照同形的 RunState', () => {
    const rs = replayFrameToRunState(frame(7, 0.35, 6.5), 'run-x')
    expect(rs.runId).toBe('run-x')
    expect(rs.status).toBe('replay')
    expect(rs.frameId).toBe(7)
    expect(rs.simulationTime).toBe(0.35)
    expect(rs.ego.speed).toBe(6.5)
    expect(rs.npcs).toHaveLength(1)
    expect(rs.participants).toEqual([])
    expect(rs.trafficLight.phase).toBe('EW_GREEN')
    expect(rs.collisions).toBe(0)
    expect(rs.nearMisses).toBe(1)
    expect(rs.environment.friction).toBe(0.8)
    // 回放不冒充实时：算法名 Replay、状态 stopped、事件为空。
    expect(rs.algorithm.name).toBe('Replay')
    expect(rs.algorithm.status).toBe('stopped')
    expect(rs.events).toEqual([])
    expect(rs.ttc).toBeNull()
  })
})

describe('replayCurvePoints', () => {
  it('取 frames[0..endIndex] 的遥测，与 P14 曲线同形', () => {
    const frames = [frame(1, 0.05, 1), frame(2, 0.1, 2), frame(3, 0.15, 3)]
    const pts = replayCurvePoints(frames, 1)
    expect(pts).toHaveLength(2)
    expect(pts[0]).toEqual({ t: 0.05, speed: 1, steer: 0.05, accel: 0.2 })
    expect(pts[1].speed).toBe(2)
  })

  it('endIndex 越界时截断到末帧；空帧返回空', () => {
    const frames = [frame(1, 0.05)]
    expect(replayCurvePoints(frames, 99)).toHaveLength(1)
    expect(replayCurvePoints([], 0)).toEqual([])
    expect(replayCurvePoints(frames, -1)).toEqual([])
  })
})

describe('findFrameIndexForTime', () => {
  const frames = [frame(1, 0.05), frame(2, 0.1), frame(3, 0.15), frame(4, 0.2)]

  it('命中精确时间', () => {
    expect(findFrameIndexForTime(frames, 0.1)).toBe(1)
  })

  it('取最近帧（下界更近取下界，上界更近取上界）', () => {
    expect(findFrameIndexForTime(frames, 0.11)).toBe(1)
    expect(findFrameIndexForTime(frames, 0.14)).toBe(2)
  })

  it('超出范围时取首/末帧；空数组 -1', () => {
    expect(findFrameIndexForTime(frames, 0)).toBe(0)
    expect(findFrameIndexForTime(frames, 99)).toBe(3)
    expect(findFrameIndexForTime([], 1)).toBe(-1)
  })
})

describe('findFrameIndexForFrameId', () => {
  it('按 frameId 定位；缺失返回 -1', () => {
    const frames = [frame(1, 0.05), frame(2, 0.1), frame(5, 0.25)]
    expect(findFrameIndexForFrameId(frames, 5)).toBe(2)
    expect(findFrameIndexForFrameId(frames, 3)).toBe(-1)
  })
})

describe('replayDurationSec', () => {
  it('取末帧 simTime；空帧为 0', () => {
    expect(replayDurationSec([frame(1, 0.05), frame(2, 0.1)])).toBe(0.1)
    expect(replayDurationSec([])).toBe(0)
  })
})
