/**
 * src/modules/simulation/models/scene-poses.test.ts — P07 草稿位姿覆盖层测试。
 */
import { describe, expect, it } from 'vitest'
import { applyDraftPoses } from './scene'
import type { SceneSnapshot } from './scene'

function baseSnapshot(): SceneSnapshot {
  return {
    schemaVersion: '1.0',
    sceneId: 'scene-1',
    map: { mapId: 'Town03' },
    egoVehicle: {
      id: 'ego',
      role: 'ego',
      model: 'vehicle.tesla.model3',
      pose: { x: 0, y: 0, z: 0, yaw: 0 },
    },
    traffic: [
      {
        id: 'npc-1',
        kind: 'vehicle',
        model: 'sedan',
        pose: { x: 10, y: 5, z: 0, yaw: 90 },
        speedMps: 5,
      },
      {
        id: 'npc-2',
        kind: 'vehicle',
        model: 'suv',
        pose: { x: -8, y: 3, z: 0, yaw: 0 },
        speedMps: 0,
      },
    ],
    sensors: [],
    metadata: { name: 'test' },
  }
}

describe('applyDraftPoses', () => {
  it('空覆盖层返回原快照（同一引用，不复制）', () => {
    const snap = baseSnapshot()
    expect(applyDraftPoses(snap, new Map())).toBe(snap)
  })

  it('移动自车与 NPC：位置与偏航都改写，其余字段不动', () => {
    const snap = baseSnapshot()
    const out = applyDraftPoses(
      snap,
      new Map([
        ['ego', { x: 3, y: -2, yawDeg: 45 }],
        ['npc-1', { x: 12, y: 6, yawDeg: 180 }],
      ]),
    )
    expect(out).not.toBe(snap)
    expect(out.egoVehicle.pose).toEqual({ x: 3, y: -2, z: 0, yaw: 45 })
    expect(out.traffic?.[0].pose).toEqual({ x: 12, y: 6, z: 0, yaw: 180 })
    expect(out.traffic?.[1].pose).toEqual({ x: -8, y: 3, z: 0, yaw: 0 })
    expect(out.traffic?.[0].speedMps).toBe(5)
    // 原快照不动。
    expect(snap.egoVehicle.pose).toEqual({ x: 0, y: 0, z: 0, yaw: 0 })
    expect(snap.traffic?.[0].pose.x).toBe(10)
  })

  it('yawDeg 未给时只改位置、不改朝向', () => {
    const snap = baseSnapshot()
    const out = applyDraftPoses(snap, new Map([['npc-2', { x: 1, y: 2 }]]))
    expect(out.traffic?.[1].pose).toEqual({ x: 1, y: 2, z: 0, yaw: 0 })
  })

  it('无对应实体的位姿被忽略', () => {
    const snap = baseSnapshot()
    const out = applyDraftPoses(snap, new Map([['npc-999', { x: 1, y: 1, yawDeg: 0 }]]))
    expect(out.traffic?.[0].pose.x).toBe(10)
    expect(out.egoVehicle.pose.x).toBe(0)
  })
})
