import { describe, expect, it } from 'vitest'
import { WorldOverlay } from './WorldOverlay.js'

const ego = { id: 1, location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0, pitch: 0, roll: 0 } }

function actor(id: number, type: string, x: number) {
  return {
    id, type,
    location: { x, y: 0, z: 0 },
    rotation: { yaw: 0, pitch: 0, roll: 0 },
    bounding_box: {
      extent: type.startsWith('walker') ? { x: 0.3, y: 0.3, z: 0.9 } : { x: 2.35, y: 1.04, z: 0.72 },
      location: { x: 0, y: 0, z: type.startsWith('walker') ? 0 : 0.72 },
      rotation: { yaw: 0, pitch: 0, roll: 0 },
    },
  }
}

describe('车/人轮廓点阵', () => {
  it('车辆包围盒上撒出高亮点阵，并明确声明不是点云回波', () => {
    const overlay = new WorldOverlay()
    overlay.setActors([actor(2, 'vehicle.audi', 12)], ego)
    const group = overlay.actorObjects.get('2')!
    expect(group).toBeTruthy()
    const edges = group.children[0] as any
    expect(edges.name).toBe('truth-extent')
    const dots = edges.getObjectByName('truth-outline-dots')
    expect(dots?.isPoints).toBe(true)
    // 12 edges sampled with 13 points each, plus the 8 reinforced corners.
    expect(dots.geometry.getAttribute('position').count).toBe(12 * 13)
    expect(dots.userData.source).toMatch(/not LiDAR returns/)
    // 40 m 外一个 0.2 m 的世界尺寸点只有 1~2 个像素，所以点阵按屏幕像素定尺，
    // 不随距离缩小；否则远处的车辆框只剩一根细线，看不出轮廓。
    expect(dots.material.sizeAttenuation).toBe(false)
    expect(dots.material.size).toBeGreaterThan(3)
    const corners = edges.getObjectByName('truth-outline-corners')
    expect(corners?.isPoints).toBe(true)
    expect(corners.geometry.getAttribute('position').count).toBe(8)
    expect(overlay.counts.actors).toBe(1)
  })

  it('行人也描出轮廓，点比车辆更小以免压过车身', () => {
    const overlay = new WorldOverlay()
    overlay.setActors([actor(3, 'walker.pedestrian.0015', 9), actor(4, 'vehicle.audi', 12)], ego)
    const vehicleDots = (overlay.actorObjects.get('4')!.children[0] as any)
      .getObjectByName('truth-outline-dots')
    const walkerDots = (overlay.actorObjects.get('3')!.children[0] as any)
      .getObjectByName('truth-outline-dots')
    expect(vehicleDots.material.size).toBeGreaterThan(walkerDots.material.size)
    expect(vehicleDots.material.sizeAttenuation).toBe(false)
    expect(walkerDots.material.sizeAttenuation).toBe(false)
    expect(walkerDots.material.color.getHexString()).not.toBe(vehicleDots.material.color.getHexString())
  })

  it('移除 Actor 时同时释放点阵材质，不遗留共享材质', () => {
    const overlay = new WorldOverlay()
    overlay.setActors([actor(2, 'vehicle.audi', 12)], ego)
    const edges = overlay.actorObjects.get('2')!.children[0] as any
    const dots = edges.getObjectByName('truth-outline-dots')
    overlay.setActors([], ego)
    expect(overlay.counts.actors).toBe(0)
    expect(dots.material.type).toBe('PointsMaterial')
    // The whole actor group is detached, so no dot can still draw.
    expect(overlay.actors.getObjectByName('truth-outline-dots')).toBeUndefined()
  })
})
