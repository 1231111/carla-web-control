/**
 * src/modules/simulation/views/gizmo.ts — P04 选择 Gizmo + P07 拖拽编辑。
 *
 * 选中对象时出现在该实体位置的三轴指示（X 红 / Y 绿 / Z 蓝 + 中心球）。
 * P04 只做显示；P07 加可拖拽轴柄：
 * - 每轴一条不可见命中圆柱（粗 0.35 m，便于点中）+ 中心命中球；
 * - 移动模式：X 柄沿 X（东西）、Z 柄沿 Z（南北）、中心球自由平面拖动；
 * - 旋转模式：拖拽 Gizmo 任意部位，偏航角跟随指针相对实体中心的方位角。
 * 本模块不参与 Raycaster 选取（不进 pickRoots）；轴柄命中由 DriverView
 * 单独对 getHitMeshes() 求交。
 *
 * 纯数学辅助（rayToGround / simFromThree / yawDegFromPointer）不依赖
 * WebGL，可单元测试。
 */
import * as THREE from 'three'

export type GizmoAxis = 'x' | 'y' | 'z' | 'center'

export interface SelectionGizmo {
  group: THREE.Group
  setPosition(x: number, y: number, z: number, scale?: number): void
  setVisible(visible: boolean): void
  /** P07：可拖拽的轴柄命中体（不可见但可求交）。 */
  getHitMeshes(): THREE.Object3D[]
  /** P07：高亮当前拖拽的轴（null = 恢复默认色）。 */
  setActiveAxis(axis: GizmoAxis | null): void
}

const AXIS_COLORS: Record<'x' | 'y' | 'z', number> = {
  x: 0xef4444, // X 红
  y: 0x22c55e, // Y 绿
  z: 0x3b82f6, // Z 蓝
}
const ACTIVE_COLOR = 0xf59e0b // 拖拽中高亮为琥珀色

export function createSelectionGizmo(): SelectionGizmo {
  const group = new THREE.Group()
  const len = 3.2
  const headLen = len * 0.28
  const headWidth = len * 0.14
  const axes: Array<{ dir: THREE.Vector3; color: number; axis: 'x' | 'y' | 'z' }> = [
    { dir: new THREE.Vector3(1, 0, 0), color: AXIS_COLORS.x, axis: 'x' },
    { dir: new THREE.Vector3(0, 1, 0), color: AXIS_COLORS.y, axis: 'y' },
    { dir: new THREE.Vector3(0, 0, 1), color: AXIS_COLORS.z, axis: 'z' },
  ]
  const arrows = new Map<'x' | 'y' | 'z', THREE.ArrowHelper>()
  for (const { dir, color, axis } of axes) {
    const arrow = new THREE.ArrowHelper(dir, new THREE.Vector3(0, 0, 0), len, color, headLen, headWidth)
    arrows.set(axis, arrow)
    group.add(arrow)
  }
  const center = new THREE.Mesh(
    new THREE.SphereGeometry(0.18, 12, 10),
    new THREE.MeshBasicMaterial({ color: 0xffffff }),
  )
  group.add(center)

  // P07：轴柄命中体——全透明（不画出来）但可求交；比箭头粗得多，便于点中。
  // 注意：不能用 visible=false（Raycaster 会跳过不可见对象），用 opacity 0。
  const hitMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false })
  const hitMeshes: THREE.Object3D[] = []
  const hitRadius = 0.35
  for (const { dir, axis } of axes) {
    const hit = new THREE.Mesh(new THREE.CylinderGeometry(hitRadius, hitRadius, len, 8), hitMat)
    hit.position.copy(dir.clone().multiplyScalar(len / 2))
    if (axis === 'x') hit.rotation.z = -Math.PI / 2
    else if (axis === 'z') hit.rotation.x = Math.PI / 2
    hit.userData.axis = axis satisfies GizmoAxis
    hitMeshes.push(hit)
    group.add(hit)
  }
  const centerHit = new THREE.Mesh(new THREE.SphereGeometry(0.6, 12, 10), hitMat)
  centerHit.userData.axis = 'center' satisfies GizmoAxis
  hitMeshes.push(centerHit)
  group.add(centerHit)

  group.visible = false
  return {
    group,
    setPosition(x: number, y: number, z: number, scale = 1): void {
      group.position.set(x, y, z)
      group.scale.setScalar(scale)
    },
    setVisible(visible: boolean): void {
      group.visible = visible
    },
    getHitMeshes(): THREE.Object3D[] {
      return hitMeshes
    },
    setActiveAxis(axis: GizmoAxis | null): void {
      for (const [key, arrow] of arrows) {
        arrow.setColor(new THREE.Color(axis === key ? ACTIVE_COLOR : AXIS_COLORS[key]))
      }
    },
  }
}

// ---------------------------------------------------------------------------
// 纯数学辅助（P07 拖拽/测量用；不依赖 WebGL）
// ---------------------------------------------------------------------------

export interface GroundPoint {
  /** Three.js 地面坐标 x（= 仿真 x，东）。 */
  x: number
  /** Three.js 地面坐标 z（= -仿真 y）。 */
  z: number
}

/**
 * 屏幕 NDC 坐标（-1..1）→ 地面（y=0 平面）交点（Three.js 坐标）。
 * 射线与地面平行时返回 null。
 */
export function rayToGround(
  ndcX: number,
  ndcY: number,
  camera: THREE.Camera,
): GroundPoint | null {
  const raycaster = new THREE.Raycaster()
  raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), camera)
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
  const hit = new THREE.Vector3()
  const p = raycaster.ray.intersectPlane(plane, hit)
  if (!p) return null
  return { x: p.x, z: p.z }
}

/** Three.js 地面坐标 → 仿真坐标（x 东、y 北）。 */
export function simFromThree(x: number, z: number): { x: number; y: number } {
  return { x, y: -z }
}

/** 仿真坐标 → Three.js 地面坐标。 */
export function threeFromSim(x: number, y: number): { x: number; z: number } {
  return { x, z: -y }
}

/**
 * 指针相对实体中心的方位角（仿真系：从 +X 逆时针为正，单位度，-180..180）。
 * 旋转模式用：实体朝向跟随指针方位。
 */
export function yawDegFromPointer(
  center: { x: number; z: number },
  point: { x: number; z: number },
): number {
  const dx = point.x - center.x
  const dz = point.z - center.z
  return (Math.atan2(-dz, dx) * 180) / Math.PI
}
