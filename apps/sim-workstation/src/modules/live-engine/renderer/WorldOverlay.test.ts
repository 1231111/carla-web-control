import { describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { WorldOverlay } from './WorldOverlay.js'

const ego = { id: 1, location: { x: 0, y: 0, z: 0 }, rotation: { yaw: 0, pitch: 0, roll: 0 } }

describe('OpenDRIVE 半透明静态几何', () => {
  const surface = { left: [[0, 0], [4, 0]], right: [[0, 2], [4, 2]] }
  const road = {
    ok: true, ego, surfaces: [surface, { ...surface, kind: 'walk' }], markings: [
      { points: [[1, 0], [4, 0]], type: 'solid', color: 'yellow' },
      { points: [[1, 2], [4, 2]], type: 'solid', color: 'white' },
      { points: [], type: 'none' },
    ], crosswalks: [{ polygon: [[0, 0], [0, 1], [1, 1], [1, 0]] }],
  }

  it('合并相交路面、标线和斑马线，保留每个顶点的层高、线性颜色和透明度', () => {
    const overlay = new WorldOverlay()
    overlay.setRoad(road)
    expect(overlay.counts).toMatchObject({ surfaces: 2, markings: 2, crosswalks: 1 })
    expect(overlay.road.children).toHaveLength(1)
    const batch = overlay.road.children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>
    expect(batch.renderOrder).toBe(-2)
    expect(batch.material).toMatchObject({ side: THREE.DoubleSide, transparent: true, depthWrite: false, forceSinglePass: true })
    const positions = batch.geometry.getAttribute('position'), colors = batch.geometry.getAttribute('color')
    expect(positions.count).toBe(36)
    expect(colors.count).toBe(positions.count)
    const groups = [[6, -0.035, 0x17283f, 0.1], [6, -0.035, 0x43536a, 0.1], [6, 0.015, 0xffd74f, 0.28],
      [6, 0.015, 0xc8e4ff, 0.28], [12, 0.025, 0xd9ecff, 0.36]]
    let start = 0
    for (const [count, y, color, opacity] of groups) {
      const linear = new THREE.Color(color)
      for (let i = start; i < start + count; i += 1) {
        expect(positions.getY(i)).toBeCloseTo(y)
        expect(colors.getX(i)).toBeCloseTo(linear.r)
        expect(colors.getY(i)).toBeCloseTo(linear.g)
        expect(colors.getZ(i)).toBeCloseTo(linear.b)
        expect(colors.getW(i)).toBeCloseTo(opacity)
      }
      start += count
    }
    const dispose = vi.fn()
    batch.geometry.addEventListener('dispose', dispose)
    overlay.setRoad(null)
    expect(dispose).toHaveBeenCalledOnce()
    expect(overlay.road.visible).toBe(false)
    overlay.dispose()
  })

  it('转动视角按每个要素的深度稳定排序，同一视角不重复上传索引', () => {
    const overlay = new WorldOverlay()
    const behind = { left: [[-6, 0], [-2, 0]], right: [[-6, 2], [-2, 2]] }
    overlay.setRoad({ ok: true, ego, surfaces: [behind, surface, { ...surface, junction: true }] })
    const batch = overlay.road.children[0] as THREE.Mesh
    const index = batch.geometry.index!
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 200)
    const face = (z: number) => {
      camera.position.set(0, 1, z)
      camera.lookAt(0, 1, 0)
      camera.updateMatrixWorld()
      batch.onBeforeRender({} as THREE.WebGLRenderer, new THREE.Scene(), camera, batch.geometry,
        batch.material as THREE.Material, {} as THREE.Group)
      return Array.from(index.array)
    }
    const ordered = Array.from({ length: 18 }, (_, i) => i)
    expect(face(10)).toEqual([...ordered.slice(6), ...ordered.slice(0, 6)])
    const version = index.version
    face(10)
    expect(index.version).toBe(version)
    expect(face(-10)).toEqual(ordered)
    overlay.dispose()
  })

  it('按真实位置、尺寸和旋转镜像绘制左右转向箭头', () => {
    const arrow = { id: 'a', road_id: 5, center: [10, 3], forward: [0, 1], length: 4, width: 2 }
    const overlay = new WorldOverlay()
    const verticesOf = (direction: 'left' | 'right') => {
      overlay.setRoad({ ok: true, ego, direction_arrows: [{ ...arrow, direction }] })
      const mesh = overlay.road.children[0] as THREE.Mesh<THREE.BufferGeometry>
      return Array.from(mesh.geometry.getAttribute('position').array)
    }
    const right = verticesOf('right'), left = verticesOf('left')
    expect(right.length).toBe(45)
    expect(left.length).toBe(45)
    expect(right.slice(-3)).toEqual([Math.fround(3.88), Math.fround(0.035), -9])
    expect(left.slice(-3)).toEqual([Math.fround(3.88), Math.fround(0.035), -11])
    const vertices = right.map((x, i) => [x, right[i + 2]]).filter((_, i) => i % 3 === 0)
    expect([Math.min(...vertices.map(p => p[0])), Math.max(...vertices.map(p => p[0]))]).toEqual([1, 5])
    expect([Math.min(...vertices.map(p => p[1])), Math.max(...vertices.map(p => p[1]))]).toEqual([-11, -9])
    overlay.dispose()
  })

  it('箭头只进入地图真值图层，隐藏、旧网关与无效数据都不会留下箭头', () => {
    const overlay = new WorldOverlay()
    const arrow = { id: 'a', road_id: 5, direction: 'right', center: [10, 0], forward: [1, 0], length: 4, width: 2 }
    overlay.setRoad({ ok: true, ego, direction_arrows: [arrow, { ...arrow, forward: [0, 0] }, { ...arrow, direction: 'unknown' }] })
    expect(overlay.counts.directionArrows).toBe(1)
    const batch = overlay.road.children[0] as THREE.Mesh<THREE.BufferGeometry>
    expect(batch.geometry.getAttribute('position').count).toBe(15)
    expect(overlay.road.parent).toBe(overlay.root)
    overlay.setVisible(false)
    expect(overlay.root.visible).toBe(false)
    overlay.setVisible(true)
    expect(overlay.root.visible).toBe(true)
    const dispose = vi.fn()
    batch.geometry.addEventListener('dispose', dispose)
    overlay.setRoad(road)
    expect(dispose).toHaveBeenCalledOnce()
    expect(overlay.counts.directionArrows).toBe(0)
    expect(overlay.counts.surfaces).toBe(2)
    overlay.dispose()
  })
})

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
