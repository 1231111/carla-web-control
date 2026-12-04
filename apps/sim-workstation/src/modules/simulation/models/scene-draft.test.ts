import { describe, expect, it } from 'vitest'
import { applyDraftOverlays, captureSnapshot, collectAssociatedIds } from './scene'
import type { SceneSnapshot } from './scene'
import type { SceneEditState } from './types'
import { fakeRunState } from '../../../test-helpers'

const editState: SceneEditState = {
  name: '测试场景',
  mapId: 'town01',
  environment: {
    timeOfDay: 'day',
    weather: 'clear',
    friction: 0.8,
  },
  traffic: { npcCount: 2, seed: 7, timeScale: 1 },
}

/** captureSnapshot 返回冻结快照；需要改动的测试先深拷贝一份可变副本。 */
function mutableSnapshot(): SceneSnapshot {
  return JSON.parse(JSON.stringify(captureSnapshot(editState, fakeRunState()))) as SceneSnapshot
}

describe('collectAssociatedIds', () => {
  it('车辆的传感器 + 仅被它引用的路线 + 引用它的事件都会列出', () => {
    const snapshot = mutableSnapshot()
    const npc1 = snapshot.traffic!.find((p) => p.id === 'npc-1')!
    const npc2 = snapshot.traffic!.find((p) => p.id === 'npc-2')!
    npc1.routeId = 'route-npc-1'
    npc2.routeId = 'route-shared'
    snapshot.sensors!.push({
      id: 'sensor-camera-npc-1',
      type: 'camera',
      mountEntityId: 'npc-1',
    })
    snapshot.routes!.push(
      {
        id: 'route-npc-1',
        name: '路线 npc-1',
        waypoints: [{ x: 0, y: 0, z: 0 }],
      },
      {
        id: 'route-shared',
        name: '共用路线',
        waypoints: [{ x: 0, y: 0, z: 0 }],
      },
    )
    snapshot.events!.push({
      id: 'event-1',
      type: 'near_miss',
      trigger: { entityId: 'npc-1' },
      action: { type: 'log' },
    })
    const ids = collectAssociatedIds(snapshot, 'npc-1')
    expect(ids).toContain('sensor-camera-npc-1')
    expect(ids).toContain('route-npc-1')
    expect(ids).toContain('event-1')
    expect(ids).not.toContain('sensor-lidar-ego')
    expect(ids).not.toContain('route-shared')
  })

  it('Demo 捕获快照（传感器挂自车、无路线/事件）删除车辆无关联对象', () => {
    const snapshot = captureSnapshot(editState, fakeRunState())
    expect(collectAssociatedIds(snapshot, 'npc-1')).toEqual([])
    expect(collectAssociatedIds(snapshot, 'no-such')).toEqual([])
  })
})

describe('applyDraftOverlays', () => {
  it('删除实体并清理幸存实体的悬空路线引用；不改动原快照', () => {
    const snapshot = mutableSnapshot()
    const npc1 = snapshot.traffic!.find((p) => p.id === 'npc-1')!
    npc1.routeId = 'route-npc-1'
    snapshot.routes!.push({
      id: 'route-npc-1',
      name: '路线 npc-1',
      waypoints: [{ x: 0, y: 0, z: 0 }],
    })
    const next = applyDraftOverlays(snapshot, { deletedEntityIds: ['npc-1'] })
    expect(next).not.toBe(snapshot)
    expect(next.traffic!.find((p) => p.id === 'npc-1')).toBeUndefined()
    expect(next.traffic!.find((p) => p.id === 'npc-2')).toBeDefined()
    // 路线本身不随车辆删除而消失（删除路线要单独列 id）；原快照不动。
    expect(next.routes!.find((r) => r.id === 'route-npc-1')).toBeDefined()
    expect(snapshot.traffic!.find((p) => p.id === 'npc-1')).toBeDefined()
  })

  it('删除路线 id 时路线移除，且幸存参与者的 routeId 被清空', () => {
    const snapshot = mutableSnapshot()
    const npc1 = snapshot.traffic!.find((p) => p.id === 'npc-1')!
    npc1.routeId = 'route-npc-1'
    snapshot.routes!.push({
      id: 'route-npc-1',
      name: '路线 npc-1',
      waypoints: [{ x: 0, y: 0, z: 0 }],
    })
    const next = applyDraftOverlays(snapshot, { deletedEntityIds: ['route-npc-1'] })
    expect(next.routes).toEqual([])
    expect(next.traffic!.find((p) => p.id === 'npc-1')!.routeId).toBeNull()
  })

  it('交通顺序按 overlays 重排，未列出的保留原顺序追加', () => {
    const snapshot = captureSnapshot(editState, fakeRunState())
    const ids = snapshot.traffic!.map((p) => p.id)
    expect(ids.length).toBe(2)
    const next = applyDraftOverlays(snapshot, { trafficOrder: [...ids].reverse() })
    expect(next.traffic!.map((p) => p.id)).toEqual([...ids].reverse())
  })

  it('传感器换挂更新 mountEntityId', () => {
    const snapshot = captureSnapshot(editState, fakeRunState())
    const next = applyDraftOverlays(snapshot, {
      sensorMounts: new Map([['sensor-lidar-ego', 'npc-1']]),
    })
    expect(next.sensors!.find((s) => s.id === 'sensor-lidar-ego')?.mountEntityId).toBe('npc-1')
    expect(snapshot.sensors!.find((s) => s.id === 'sensor-lidar-ego')?.mountEntityId).toBe('ego')
  })

  it('空 overlays 返回内容相同的全新快照', () => {
    const snapshot = captureSnapshot(editState, fakeRunState())
    const next = applyDraftOverlays(snapshot, {})
    expect(next).not.toBe(snapshot)
    expect(next).toEqual(snapshot)
  })
})
