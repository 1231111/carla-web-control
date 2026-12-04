/**
 * src/modules/simulation/views/gizmo.test.ts — P07 Gizmo 拖拽辅助测试。
 * 纯数学 + 命中体结构测试（不依赖 WebGL 上下文）。
 */
import { describe, expect, it } from 'vitest'
import * as THREE from 'three'
import {
  createSelectionGizmo,
  rayToGround,
  simFromThree,
  threeFromSim,
  yawDegFromPointer,
} from './gizmo'

describe('createSelectionGizmo（P07 命中体）', () => {
  it('每轴一条命中圆柱 + 中心命中球，userData.axis 标注正确', () => {
    const gizmo = createSelectionGizmo()
    const hits = gizmo.getHitMeshes()
    expect(hits).toHaveLength(4)
    const axes = hits.map((h) => (h.userData as { axis?: string }).axis).sort()
    expect(axes).toEqual(['center', 'x', 'y', 'z'])
    // 命中体在 Gizmo 组内（跟随 Gizmo 移动/缩放）。
    for (const h of hits) expect(h.parent).toBe(gizmo.group)
  })

  it('setActiveAxis 高亮指定轴、恢复默认色不抛错', () => {
    const gizmo = createSelectionGizmo()
    expect(() => gizmo.setActiveAxis('x')).not.toThrow()
    expect(() => gizmo.setActiveAxis(null)).not.toThrow()
  })
})

describe('rayToGround', () => {
  // 相机在 (0, 10, 10) 俯视原点：屏幕中心射线应落在原点附近。
  function topCamera(): THREE.PerspectiveCamera {
    const cam = new THREE.PerspectiveCamera(60, 1, 0.1, 500)
    cam.position.set(0, 10, 10)
    cam.lookAt(0, 0, 0)
    cam.updateMatrixWorld()
    return cam
  }

  it('屏幕中心射线落在地面原点附近', () => {
    const p = rayToGround(0, 0, topCamera())
    expect(p).not.toBeNull()
    expect(Math.abs(p!.x)).toBeLessThan(0.01)
    expect(Math.abs(p!.z)).toBeLessThan(0.01)
  })

  it('射线与地面平行且不在平面上时返回 null（相机在 5 m 高水平看）', () => {
    const cam = new THREE.PerspectiveCamera(60, 1, 0.1, 500)
    cam.position.set(0, 5, 10)
    cam.lookAt(0, 5, 0) // 视线水平，平行于地面，且起点不在平面上
    cam.updateMatrixWorld()
    expect(rayToGround(0, 0, cam)).toBeNull()
  })
})

describe('坐标换算与指针方位角', () => {
  it('simFromThree / threeFromSim 互逆（y = -z）', () => {
    expect(simFromThree(3, -4)).toEqual({ x: 3, y: 4 })
    expect(threeFromSim(3, 4)).toEqual({ x: 3, z: -4 })
    expect(simFromThree(-5, 2)).toEqual({ x: -5, y: -2 })
  })

  it('yawDegFromPointer：东 0°、北 90°、西 ±180°、南 -90°', () => {
    const c = { x: 0, z: 0 }
    expect(yawDegFromPointer(c, { x: 1, z: 0 })).toBeCloseTo(0, 5)
    expect(yawDegFromPointer(c, { x: 0, z: -1 })).toBeCloseTo(90, 5)
    // 西向：atan2 返回 -180，与 +180 等价。
    expect(Math.abs(yawDegFromPointer(c, { x: -1, z: 0 }))).toBeCloseTo(180, 5)
    expect(yawDegFromPointer(c, { x: 0, z: 1 })).toBeCloseTo(-90, 5)
    expect(yawDegFromPointer(c, { x: 1, z: -1 })).toBeCloseTo(45, 5)
  })
})
