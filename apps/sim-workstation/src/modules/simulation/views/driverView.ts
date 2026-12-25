// Driver / camera viewport — Three.js scene: city intersection, real GLB car models + procedural fallback.
// Sim coords: x east, y north (metres), intersection at (0,0). Three.js: (x, 0, -y).
// Models (vendored under public/models/, free/open sample assets, loaded at runtime):
//   ego/NPC sedan: concept-sedan GLB slot containing vinish.dev “Electric Fastback”
//        (CC BY 4.0, no brand design; see public/models/concept-sedan/SOURCE.md),
//        real scale in metres, forward = +Z, wheels = Wheel_FL/FR/RL/RR nodes.
//        Ego is repainted graphite silver and the fictional plate is blanked at runtime.
//   NPC van/bus: CesiumMilkTruck GLB (Khronos, forward = +Z, cab at +Z end).
import * as THREE from 'three'
import { loadGlbScene } from '../../../shared/glbLoader'
import type { RunState, NpcState, ParticipantState } from '../contracts/index'
import { EntityMap, tagEntity } from '../models/entityMap'
import { createSelectionGizmo, rayToGround, simFromThree, yawDegFromPointer } from './gizmo'
import type { GizmoAxis, SelectionGizmo } from './gizmo'
import {
  ROTATE_SNAP_DEG,
  isWithinBounds,
  snapAngleDeg,
} from '../models/commands'
import type { DraftPose, EditorTool } from '../models/commands'
import { disposeObject3D } from './dispose'

/** Gizmo 拖拽结束回调：to 为 null 表示取消（未移动 / 超出边界）。 */
export interface GizmoDragHandler {
  onGizmoDragEnd(
    entityId: string,
    from: DraftPose,
    to: DraftPose | null,
    reason?: 'out-of-bounds',
  ): void
}

/** P11：视口挂载标记规格（store 推入，视口只画）。 */
export interface SensorMountSpec {
  /** 挂载实体 id：'ego' | NPC/参与者 id | 'scene'（场景固定点）。 */
  mountEntityId: string
  /** 挂载点相对位姿（米；x 前向、y 左向、z 向上）；'scene' 时为世界坐标。 */
  position: { x: number; y: number; z: number }
  /** 标记颜色（十六进制）。 */
  color: number
  selected?: boolean
}

/**
 * Load a GLB once; resolves null on failure so callers can fall back to procedural models.
 * 直载失败时自动回退同名 .glb.b64 解码加载（远程缺模型本体时仍可显示）。
 */
function loadGlb(url: string): Promise<THREE.Group | null> {
  return loadGlbScene(url).catch(() => null)
}

/**
 * Fit a loaded car model into ego/NPC local space: forward = +X, up = +Y,
 * centred on the origin with its lowest point at y = 0, longest horizontal
 * axis scaled to `targetLength` metres. `frontAxis` tells which model-space
 * axis points forward: '+z' | '-z' | '+x' | '-x'.
 * Returns the wrapper group plus wheel spin/steer groups when `wheelNames` match.
 */
function prepareCarModel(scene: THREE.Group, targetLength: number, frontAxis: '+z' | '-z' | '+x' | '-x', paint?: { color: number; materials: string[] }, wheelNames?: string[], dropMaterials?: string[]): { group: THREE.Group; spin: THREE.Group[]; steer: THREE.Group[] } {
  // Drop non-vehicle parts first (e.g. ToyCar's display mat, which is wider
  // than the car and would corrupt the fit), then measure the real vehicle.
  if (dropMaterials) {
    const doomed: THREE.Object3D[] = []
    scene.traverse((o) => {
      const mesh = o as THREE.Mesh
      if (!mesh.isMesh) return
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      if (mats.some((m) => dropMaterials.includes((m as THREE.Material).name))) doomed.push(mesh)
    })
    for (const d of doomed) d.parent?.remove(d)
  }
  const inner = new THREE.Group()
  inner.add(scene)
  scene.updateMatrixWorld(true)
  const box = new THREE.Box3().setFromObject(scene)
  const size = new THREE.Vector3(); box.getSize(size)
  const center = new THREE.Vector3(); box.getCenter(center)
  const longAxis = size.x >= size.z ? 'x' : 'z'
  const longLen = Math.max(size.x, size.z)
  const s = longLen > 0 ? targetLength / longLen : 1
  // orient: rotate so the model's forward axis lands on local +X
  let rotY = 0
  if (longAxis === 'z') rotY = frontAxis === '+z' ? Math.PI / 2 : -Math.PI / 2
  else rotY = frontAxis === '+x' ? 0 : Math.PI
  inner.rotation.y = rotY
  inner.scale.setScalar(s)
  // centre horizontally on the origin and rest the lowest point on y = 0.
  // (Box is measured pre-rotation; for the near-symmetric cars here the
  // centre offset is small; recompute after rotation for correctness.)
  inner.updateMatrixWorld(true)
  const box2 = new THREE.Box3().setFromObject(inner)
  const c2 = new THREE.Vector3(); box2.getCenter(c2)
  inner.position.set(-c2.x, -box2.min.y, -c2.z)
  // Repaint only the named body-paint materials (cloned, so per-vehicle colours
  // don't leak into other clones sharing the source GLB). The fictional plate
  // texture is always blanked; glass/tyres are otherwise untouched.
  scene.traverse((o) => {
    const mesh = o as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    const next = mats.map((m) => {
      const mm = m as THREE.MeshStandardMaterial
      if (mm?.name === 'Plate' && 'color' in mm) {
        const c = mm.clone(); c.map = null; c.color.setHex(0xe8ecef); c.needsUpdate = true; return c
      }
      if (paint && mm && paint.materials.includes(mm.name) && 'color' in mm) {
        const c = mm.clone(); c.map = null; c.color.setHex(paint.color); c.needsUpdate = true; return c
      }
      return m
    })
    mesh.material = Array.isArray(mesh.material) ? next : next[0]
  })
  // wheel spin/steer wrappers: a steer group (Y, front wheels) around a spin
  // group (X = axle) at each wheel centre, so rolling/steering stay correct.
  const spin: THREE.Group[] = []; const steer: THREE.Group[] = []
  if (wheelNames) {
    const wheels: THREE.Object3D[] = []
    scene.traverse((o) => { if (wheelNames.some((n) => o.name === n)) wheels.push(o) })
    for (const w of wheels) {
      const parent = w.parent!
      const pos = w.position.clone()
      // steerG sits at the wheel centre (steering pivot); spinG shares that
      // origin — it must NOT also be offset by pos, or the wheel lands at 2x
      // its position (this bug shipped once: wheels scattered around the car).
      const spinG = new THREE.Group()
      const steerG = new THREE.Group(); steerG.position.copy(pos)
      parent.add(steerG); steerG.add(spinG)
      w.position.set(0, 0, 0)
      spinG.add(w)
      spin.push(spinG)
      if (/^(wheel_f|Wheel_F)/.test(w.name)) steer.push(steerG)
    }
  }
  const group = new THREE.Group()
  group.add(inner)
  return { group, spin, steer }
}

export type CameraMode = 'follow' | 'third' | 'top' | 'free'

function roadTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas'); c.width = 512; c.height = 512
  const g = c.getContext('2d')!
  g.fillStyle = '#23262b'; g.fillRect(0, 0, 512, 512)
  // asphalt noise
  for (let i = 0; i < 2500; i++) { g.fillStyle = `rgba(255,255,255,${Math.random() * 0.05})`; g.fillRect(Math.random() * 512, Math.random() * 512, 2, 2) }
  // centre dashed yellow/white line (vertical, road runs along canvas Y)
  g.fillStyle = '#d8c25a'
  for (let y = 0; y < 512; y += 64) g.fillRect(252, y, 8, 36)
  // lane dashes
  g.fillStyle = '#cfd3d8'
  for (let y = 0; y < 512; y += 64) { g.fillRect(128, y, 6, 30); g.fillRect(378, y, 6, 30) }
  // edge lines
  g.fillStyle = '#e8e8e8'; g.fillRect(8, 0, 6, 512); g.fillRect(498, 0, 6, 512)
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace
  return t
}
function buildingTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas'); c.width = 128; c.height = 256
  const g = c.getContext('2d')!
  g.fillStyle = '#4a4f55'; g.fillRect(0, 0, 128, 256)
  for (let y = 12; y < 244; y += 28) for (let x = 10; x < 118; x += 26) {
    g.fillStyle = Math.random() > 0.35 ? '#8fa3b0' : '#2b3138'; g.fillRect(x, y, 16, 18)
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t
}
function crosswalkTexture(): THREE.CanvasTexture {
  const c = document.createElement('canvas'); c.width = 256; c.height = 64
  const g = c.getContext('2d')!
  g.fillStyle = '#23262b'; g.fillRect(0, 0, 256, 64)
  g.fillStyle = '#e8e8e8'
  for (let x = 4; x < 256; x += 32) g.fillRect(x, 6, 18, 52)
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t
}

function makeWheel(): THREE.Group {
  const grp = new THREE.Group()
  const tyre = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, 0.28, 20), new THREE.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 }))
  tyre.rotation.x = Math.PI / 2
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.3, 12), new THREE.MeshStandardMaterial({ color: 0xb8bec8, metalness: 0.8, roughness: 0.3 }))
  hub.rotation.x = Math.PI / 2
  grp.add(tyre, hub); return grp
}

/** Detailed procedural ego vehicle: extruded curved body, glass cabin, steering/rolling wheels, lights. */
function makeEgo(): { group: THREE.Group; wheels: THREE.Group[]; frontWheels: THREE.Group[]; brakeLights: THREE.Mesh[]; headlights: THREE.Mesh[] } {
  const group = new THREE.Group()
  const paint = new THREE.MeshStandardMaterial({ color: 0x5b6670, metalness: 0.6, roughness: 0.35 })
  // curved body via extruded side profile
  const s = new THREE.Shape()
  s.moveTo(-2.2, 0.25); s.lineTo(-2.2, 0.75); s.quadraticCurveTo(-2.1, 0.95, -1.7, 1.0)
  s.lineTo(1.6, 1.0); s.quadraticCurveTo(2.15, 0.95, 2.2, 0.7); s.lineTo(2.2, 0.25); s.lineTo(-2.2, 0.25)
  const bodyGeo = new THREE.ExtrudeGeometry(s, { depth: 1.7, bevelEnabled: true, bevelThickness: 0.08, bevelSize: 0.08, bevelSegments: 2 })
  bodyGeo.translate(0, 0, -0.85)
  const body = new THREE.Mesh(bodyGeo, paint); body.castShadow = true; group.add(body)
  // glass cabin
  const cabin = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.55, 1.55),
    new THREE.MeshPhysicalMaterial({ color: 0x101c2e, metalness: 0.2, roughness: 0.05, transparent: true, opacity: 0.85 }))
  cabin.position.set(-0.15, 1.2, 0); cabin.castShadow = true; group.add(cabin)
  const roof = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.08, 1.5), paint); roof.position.set(-0.15, 1.5, 0); group.add(roof)
  // wheels
  const wheels: THREE.Group[] = []; const frontWheels: THREE.Group[] = []
  const pos: Array<[number, number, boolean]> = [[1.35, 0.85, true], [1.35, -0.85, true], [-1.35, 0.85, false], [-1.35, -0.85, false]]
  for (const [x, z, front] of pos) {
    const w = makeWheel(); w.position.set(x, 0.36, z); group.add(w); wheels.push(w); if (front) frontWheels.push(w)
  }
  // headlights (front = +x in local space)
  const headMat = new THREE.MeshStandardMaterial({ color: 0xfff6c8, emissive: 0xffe9a0, emissiveIntensity: 0.4 })
  const headlights: THREE.Mesh[] = []
  for (const z of [-0.6, 0.6]) {
    const h = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.18, 0.4), headMat); h.position.set(2.28, 0.72, z); group.add(h); headlights.push(h)
  }
  const brakeMat = new THREE.MeshStandardMaterial({ color: 0xaa0000, emissive: 0xff0000, emissiveIntensity: 0.15 })
  const brakeLights: THREE.Mesh[] = []
  for (const z of [-0.6, 0.6]) {
    const b = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.16, 0.4), brakeMat); b.position.set(-2.28, 0.72, z); group.add(b); brakeLights.push(b)
  }
  // LiDAR puck on roof
  const puck = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.16, 20), new THREE.MeshStandardMaterial({ color: 0x222222, roughness: 0.4 }))
  puck.position.set(-0.15, 1.62, 0); group.add(puck)
  return { group, wheels, frontWheels, brakeLights, headlights }
}

function makeNpc(npc: NpcState): THREE.Group {
  const group = new THREE.Group()
  const len = Math.max(2, npc.length || 4.4), wid = Math.max(1.5, npc.width || 1.9)
  const h = npc.type === 'bus' ? 2.9 : npc.type === 'van' ? 2.3 : npc.type === 'suv' ? 1.75 : 1.45
  const color = new THREE.Color(npc.color || '#888888')
  const body = new THREE.Mesh(new THREE.BoxGeometry(len, h * 0.55, wid),
    new THREE.MeshStandardMaterial({ color, metalness: 0.5, roughness: 0.4 }))
  body.position.y = 0.55 + h * 0.27; body.castShadow = true; group.add(body)
  if (npc.type !== 'bus') {
    const cab = new THREE.Mesh(new THREE.BoxGeometry(len * 0.5, h * 0.45, wid * 0.88),
      new THREE.MeshPhysicalMaterial({ color: 0x14202f, roughness: 0.1, metalness: 0.2 }))
    cab.position.set(-len * 0.05, 0.55 + h * 0.55 + h * 0.2, 0); cab.castShadow = true; group.add(cab)
  } else {
    for (let i = 0; i < 5; i++) {
      const win = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.6, 0.05), new THREE.MeshStandardMaterial({ color: 0x9fc4e8, roughness: 0.1 }))
      win.position.set(-len / 2 + 1 + i * 1.6, 1.9, wid / 2 + 0.01); group.add(win)
      const win2 = win.clone(); win2.position.z = -wid / 2 - 0.01; group.add(win2)
    }
  }
  for (const [x, z] of [[len * 0.32, wid / 2 - 0.1], [len * 0.32, -wid / 2 + 0.1], [-len * 0.32, wid / 2 - 0.1], [-len * 0.32, -wid / 2 + 0.1]] as const) {
    const w = makeWheel(); w.scale.setScalar(npc.type === 'bus' ? 1.25 : 0.9); w.position.set(x, 0.36, z); group.add(w)
  }
  const tail = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.18, wid * 0.7), new THREE.MeshStandardMaterial({ color: 0xcc0000, emissive: 0x550000 }))
  tail.position.set(-len / 2 - 0.03, 0.8, 0); group.add(tail)
  return group
}

/** NPC group: real GLB clone when the model cache has it, else the procedural fallback. */
function npcGroupFor(npc: NpcState, cache: Map<string, THREE.Group>): THREE.Group {
  const len = Math.max(2, npc.length || 4.4)
  const color = new THREE.Color(npc.color || '#888888').getHex()
  // Van: real MilkTruck GLB. Bus stays procedural: uniformly stretching the
  // 4.9 m truck to a 9.2 m bus would make it 5.3 m wide, so a boxy procedural
  // bus (with windows) reads better than a distorted truck.
  if (npc.type === 'van') {
    const src = cache.get('truck')
    if (src) {
      const g = prepareCarModel(src.clone(), len, '-z').group
      g.userData.sharedGlb = true // 克隆与缓存源共享几何体/材质，dispose 时跳过子树（见 dispose.ts）
      return g
    }
  } else if (npc.type !== 'bus') {
    const src = cache.get('car')
    if (src) {
      const g = prepareCarModel(src.clone(), len, '+z', { color, materials: ['Paint_Teal'] }).group
      g.userData.sharedGlb = true
      return g
    }
  }
  return makeNpc(npc)
}

// ---------------------------------------------------------------------------
// P09：交通参与者程序化模型（行人/自行车）。
// 明确：这些是简单几何体拼成的程序化模型，非真实扫描——与 GLB 车辆不同，
// 属性面板与模型目录中同样标注。朝向：局部 +X 为前方（与 NPC 一致）。
// ---------------------------------------------------------------------------

/** 行人：胶囊身体 + 头部球体；儿童按 0.7 缩放（1.2 m vs 成人 1.7 m）。 */
function makePedestrian(model: string): THREE.Group {
  const g = new THREE.Group()
  const scale = model === 'child' ? 0.7 : 1
  const mat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.8 })
  const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.18, 0.9, 6, 12), mat)
  body.position.y = 0.85
  body.castShadow = true
  const head = new THREE.Mesh(
    new THREE.SphereGeometry(0.13, 12, 10),
    new THREE.MeshStandardMaterial({ color: 0xe8b98a, roughness: 0.7 }),
  )
  head.position.y = 1.58
  head.castShadow = true
  g.add(body, head)
  g.scale.setScalar(scale)
  return g
}

/** 自行车：骑行人（小胶囊 + 头）+ 车架/车轮几何体。 */
function makeCyclist(): THREE.Group {
  const g = new THREE.Group()
  const frameMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.6, metalness: 0.3 })
  const personMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.8 })
  const wheelGeo = new THREE.TorusGeometry(0.33, 0.03, 8, 20)
  for (const wx of [-0.55, 0.55]) {
    const wheel = new THREE.Mesh(wheelGeo, frameMat)
    wheel.position.set(wx, 0.33, 0)
    wheel.castShadow = true
    g.add(wheel)
  }
  const bar = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.04, 0.04), frameMat)
  bar.position.set(0, 0.62, 0)
  g.add(bar)
  const seat = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.05, 0.18), frameMat)
  seat.position.set(-0.35, 0.95, 0)
  g.add(seat)
  const person = new THREE.Mesh(new THREE.CapsuleGeometry(0.16, 0.55, 6, 12), personMat)
  person.position.set(-0.15, 1.15, 0)
  person.castShadow = true
  const head = new THREE.Mesh(
    new THREE.SphereGeometry(0.12, 12, 10),
    new THREE.MeshStandardMaterial({ color: 0xe8b98a, roughness: 0.7 }),
  )
  head.position.set(-0.05, 1.62, 0)
  head.castShadow = true
  g.add(person, head)
  return g
}

function participantGroupFor(p: ParticipantState): THREE.Group {
  return p.kind === 'cyclist' ? makeCyclist() : makePedestrian(p.model)
}

export class DriverView {
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private camera: THREE.PerspectiveCamera
  private frontCam = new THREE.PerspectiveCamera(70, 16 / 9, 0.1, 300)
  private container: HTMLElement
  private raf = 0
  private disposed = false
  // Ego rig: starts as the procedural fallback, swapped for the real sedan
  // GLB as soon as it loads (async). `egoGroup` is positioned/rotated per state.
  private egoGroup = new THREE.Group()
  private egoFallback = makeEgo()
  private egoGlb: { group: THREE.Group; spin: THREE.Group[]; steer: THREE.Group[] } | null = null
  private egoSpeed = 0
  // NPC GLB cache (source scenes, cloned per vehicle) + rebuild tracking.
  private npcGlb = new Map<string, THREE.Group>()
  private npcGlbVersion = 0
  private npcBuildVersion = -1
  private npcs = new Map<string, THREE.Group>()
  // P09：交通参与者渲染对象（行人/自行车，程序化模型）+ 模型记录
  // （模型变化时重建该实体，避免缓存旧模型）。
  private participants = new Map<string, THREE.Group>()
  private participantModels = new Map<string, string>()
  // P09：轨迹预览（选中参与者的有效轨迹折线 + 航点，琥珀色）。
  private trajectoryGroup = new THREE.Group()
  private trajectoryLine: THREE.Line
  private trajectoryPoints: THREE.Points
  private trafficLights: Record<string, THREE.Mesh[]> = {}
  private lidarLines: THREE.LineSegments
  private lidarAngle = 0
  // P03 对象树同步：选中高亮环 + NPC 显隐（完整选取/Raycaster 是 P04 的事）。
  private selectedId: string | null = null
  private hiddenNpcIds = new Set<string>()
  private selectRing: THREE.Mesh
  // P04：实体 ID 映射、Raycaster 选取、网格/坐标轴、选择 Gizmo。
  private entityMap = new EntityMap()
  private raycaster = new THREE.Raycaster()
  private pickHandler: ((entityId: string | null) => void) | null = null
  private grid: THREE.GridHelper
  private axes: THREE.AxesHelper
  private gizmo: SelectionGizmo
  private rain: THREE.Points | null = null
  private sun: THREE.DirectionalLight
  private ambient: THREE.AmbientLight
  private headlightSpot: THREE.SpotLight
  mode: CameraMode = 'follow'
  private orbit = { theta: 0.6, phi: 1.05, dist: 16 }
  // P04：自由视角阻尼——拖动改目标值，render() 每帧向目标插值。
  private orbitTarget = { theta: 0.6, phi: 1.05, dist: 16 }
  private dragging = false
  private lastX = 0; private lastY = 0
  // P04：单击 vs 拖动判别（移动 < 6px 且 < 600ms 才算单击选取）。
  private downX = 0; private downY = 0; private downT = 0; private moved = false
  // P07：编辑工具（select/move/rotate/measure）与 Gizmo 拖拽、测量标记。
  private tool: EditorTool = 'select'
  /** 草稿位姿覆盖层（编辑预览）：渲染时优先于实时位姿（A56）。 */
  private draftPoses = new Map<string, DraftPose>()
  private gizmoDrag: {
    entityId: string
    axis: GizmoAxis
    startPose: DraftPose
    grabOffset: { x: number; y: number }
    startAngleDeg: number
    startYawDeg: number
    preview: DraftPose
  } | null = null
  private gizmoScale = 1
  private gizmoDragHandler: GizmoDragHandler | null = null
  private measureHandler: ((pt: { x: number; y: number }) => void) | null = null
  private measurePoints: Array<{ x: number; y: number }> = []
  private measureGroup = new THREE.Group()
  private measureLine: THREE.Line
  private measureSpheres: THREE.Mesh[] = []
  // P11：传感器挂载标记（按类型着色的小球；选中放大；每帧跟随挂载实体位姿）。
  private sensorMountGroup = new THREE.Group()
  private sensorMountSpecs: SensorMountSpec[] = []
  private sensorMountMeshes: THREE.Mesh[] = []
  private lastState: RunState | null = null
  private clock = new THREE.Clock()

  constructor(container: HTMLElement) {
    this.container = container
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    this.renderer.shadowMap.enabled = true
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping
    this.renderer.toneMappingExposure = 1.05
    this.renderer.outputColorSpace = THREE.SRGBColorSpace
    this.renderer.autoClear = false
    container.appendChild(this.renderer.domElement)
    this.camera = new THREE.PerspectiveCamera(60, 1, 0.1, 500)
    this.scene.background = new THREE.Color(0x9db3c4)
    this.scene.fog = new THREE.Fog(0x9db3c4, 70, 210)
    this.sun = new THREE.DirectionalLight(0xfff2d8, 2.2); this.sun.position.set(40, 60, 20)
    this.sun.castShadow = true; this.sun.shadow.mapSize.set(2048, 2048)
    this.sun.shadow.camera.left = -70; this.sun.shadow.camera.right = 70; this.sun.shadow.camera.top = 70; this.sun.shadow.camera.bottom = -70
    this.scene.add(this.sun)
    this.ambient = new THREE.AmbientLight(0xbfd4e6, 0.7); this.scene.add(this.ambient)
    this.headlightSpot = new THREE.SpotLight(0xffeebb, 0, 60, 0.5, 0.5, 1.2)
    this.scene.add(this.headlightSpot, this.headlightSpot.target)
    this.buildCity()
    // P04：网格/坐标轴（默认关闭，工具栏接线启用）与选择 Gizmo。
    this.grid = new THREE.GridHelper(240, 48, 0x3b82f6, 0x334155)
    this.grid.visible = false
    this.grid.position.y = 0.02
    this.scene.add(this.grid)
    this.axes = new THREE.AxesHelper(12)
    this.axes.visible = false
    this.axes.position.y = 0.05
    this.scene.add(this.axes)
    this.gizmo = createSelectionGizmo()
    this.scene.add(this.gizmo.group)
    // P04：自车挂实体标签，注册进映射表。
    tagEntity(this.egoGroup, 'ego')
    this.entityMap.register('ego', this.egoGroup)
    this.egoGroup.add(this.egoFallback.group)
    this.scene.add(this.egoGroup)
    // Real ego model: Electric Fastback GLB. On load, replace the fallback
    // and keep a LiDAR puck on the roof; on failure the fallback stays.
    loadGlb('/models/concept-sedan/concept-sedan.glb').then((scene) => {
      if (this.disposed || !scene) return
      scene.traverse((o) => { const m = o as THREE.Mesh; if (m.isMesh) { m.castShadow = true } })
      const rig = prepareCarModel(scene, 4.62, '+z', { color: 0x7e8894, materials: ['Paint_Teal'] }, ['Wheel_FL', 'Wheel_FR', 'Wheel_RL', 'Wheel_RR'])
      this.egoGroup.remove(this.egoFallback.group)
      disposeObject3D(this.egoFallback.group) // 过程兜底模型不再使用，释放其独占几何体/材质
      this.egoGroup.add(rig.group)
      const puck = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.16, 20), new THREE.MeshStandardMaterial({ color: 0x222222, roughness: 0.4 }))
      puck.position.set(-0.2, 1.27, 0); this.egoGroup.add(puck)
      this.egoGlb = rig
    })
    // Real NPC models, loaded once and cloned per vehicle.
    Promise.all([loadGlb('/models/concept-sedan/concept-sedan.glb'), loadGlb('/models/research-suv/ego-research-suv.glb')]).then(([sedan, truck]) => {
      if (this.disposed) return
      if (sedan) this.npcGlb.set('car', sedan)
      if (truck) this.npcGlb.set('truck', truck)
      this.npcGlbVersion++
    })
    // rotating red LiDAR fan
    const lineGeo = new THREE.BufferGeometry()
    const pts = new Float32Array(48 * 6) // 24 lines x 2 verts x 3
    lineGeo.setAttribute('position', new THREE.BufferAttribute(pts, 3))
    this.lidarLines = new THREE.LineSegments(lineGeo, new THREE.LineBasicMaterial({ color: 0xff2222, transparent: true, opacity: 0.85 }))
    this.scene.add(this.lidarLines)
    // selection ring (P03): shown under the entity selected in the object tree.
    this.selectRing = new THREE.Mesh(
      new THREE.RingGeometry(2.4, 2.8, 40),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, side: THREE.DoubleSide, transparent: true, opacity: 0.9 }),
    )
    this.selectRing.rotation.x = -Math.PI / 2
    this.selectRing.position.y = 0.06
    this.selectRing.visible = false
    this.scene.add(this.selectRing)
    // P07：测量标记（两点连线 + 端点球，琥珀色；单点时只画点、不画线）。
    const measureLineGeo = new THREE.BufferGeometry()
    measureLineGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(6), 3))
    this.measureLine = new THREE.Line(
      measureLineGeo,
      new THREE.LineBasicMaterial({ color: 0xf59e0b }),
    )
    this.measureGroup.add(this.measureLine)
    for (let i = 0; i < 2; i++) {
      const s = new THREE.Mesh(
        new THREE.SphereGeometry(0.35, 12, 10),
        new THREE.MeshBasicMaterial({ color: 0xf59e0b }),
      )
      s.visible = false
      this.measureGroup.add(s)
      this.measureSpheres.push(s)
    }
    this.measureGroup.visible = false
    this.scene.add(this.measureGroup)
    // P09：轨迹预览（折线 + 航点，琥珀色；最多 100 个航点，见 A68）。
    const trajLineGeo = new THREE.BufferGeometry()
    trajLineGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(100 * 3), 3))
    trajLineGeo.setDrawRange(0, 0)
    this.trajectoryLine = new THREE.Line(
      trajLineGeo,
      new THREE.LineBasicMaterial({ color: 0xf59e0b }),
    )
    this.trajectoryGroup.add(this.trajectoryLine)
    const trajPtsGeo = new THREE.BufferGeometry()
    trajPtsGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(100 * 3), 3))
    trajPtsGeo.setDrawRange(0, 0)
    this.trajectoryPoints = new THREE.Points(
      trajPtsGeo,
      new THREE.PointsMaterial({ color: 0xf59e0b, size: 0.5 }),
    )
    this.trajectoryGroup.add(this.trajectoryPoints)
    this.trajectoryGroup.visible = false
    this.scene.add(this.trajectoryGroup)
    // P11：传感器挂载标记组（默认隐藏，无标记时不显示）。
    this.sensorMountGroup.visible = false
    this.scene.add(this.sensorMountGroup)
    this.bindInput()
    this.resize()
    const loop = () => { if (this.disposed) return; this.render(); this.raf = requestAnimationFrame(loop) }
    this.raf = requestAnimationFrame(loop)
    window.addEventListener('resize', this.resize)
  }

  private resize = () => {
    const w = this.container.clientWidth || 800, h = this.container.clientHeight || 500
    this.renderer.setSize(w, h, false)
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix()
  }

  /** P03：面板拖动改变容器尺寸时由外层 ResizeObserver 调用（原只监听 window resize）。 */
  refreshSize() { this.resize() }

  private buildCity() {
    const tex = roadTexture()
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(240, 240), new THREE.MeshStandardMaterial({ color: 0x46543f, roughness: 1 }))
    ground.rotation.x = -Math.PI / 2; ground.position.y = -0.05; ground.receiveShadow = true; this.scene.add(ground)
    // roads along x and y, width 14 (4 lanes x 3.5)
    const roadMat = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.95 })
    const roadX = new THREE.Mesh(new THREE.PlaneGeometry(240, 14), roadMat.clone()); roadX.material.map = tex.clone(); (roadX.material.map as THREE.Texture).repeat.set(16, 1); (roadX.material.map as THREE.Texture).needsUpdate = true
    roadX.rotation.x = -Math.PI / 2; roadX.receiveShadow = true; this.scene.add(roadX)
    const roadY = new THREE.Mesh(new THREE.PlaneGeometry(14, 240), roadMat.clone()); roadY.material.map = tex.clone(); (roadY.material.map as THREE.Texture).repeat.set(16, 1); (roadY.material.map as THREE.Texture).rotation = Math.PI / 2; (roadY.material.map as THREE.Texture).center.set(0.5, 0.5); (roadY.material.map as THREE.Texture).needsUpdate = true
    roadY.rotation.x = -Math.PI / 2; roadY.receiveShadow = true; this.scene.add(roadY)
    // crosswalks
    const cwTex = crosswalkTexture()
    for (const [x, z, rot] of [[0, 9.5, 0], [0, -9.5, 0], [9.5, 0, Math.PI / 2], [-9.5, 0, Math.PI / 2]] as const) {
      const cw = new THREE.Mesh(new THREE.PlaneGeometry(14, 3.2), new THREE.MeshStandardMaterial({ map: cwTex, roughness: 0.9 }))
      cw.rotation.x = -Math.PI / 2; cw.rotation.z = rot; cw.position.set(x, 0.01, z); this.scene.add(cw)
    }
    // buildings
    const bTex = buildingTexture()
    const bMat = new THREE.MeshStandardMaterial({ map: bTex, roughness: 0.85 })
    const spots: Array<[number, number, number, number, number]> = [
      [22, 22, 16, 22, 14], [-24, 20, 14, 18, 12], [24, -22, 18, 26, 16], [-22, -24, 15, 20, 13],
      [45, 18, 14, 16, 11], [-45, -18, 16, 20, 12], [18, 45, 14, 14, 10], [-20, -46, 15, 18, 12]
    ]
    for (const [x, z, w, h, d] of spots) {
      const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), bMat)
      b.position.set(x, h / 2, z); b.castShadow = true; b.receiveShadow = true; this.scene.add(b)
    }
    // trees
    const trunkMat = new THREE.MeshStandardMaterial({ color: 0x5a3d24, roughness: 1 })
    const leafMat = new THREE.MeshStandardMaterial({ color: 0x3d5c3a, roughness: 1, flatShading: true })
    for (const [x, z] of [[14, 14], [-14, 14], [14, -14], [-14, -14], [30, 10], [-30, -10], [10, 30], [-10, -30]] as const) {
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.25, 1.6, 8), trunkMat); trunk.position.set(x, 0.8, z)
      const leaves = new THREE.Mesh(new THREE.IcosahedronGeometry(1.45, 1), leafMat); leaves.position.set(x, 2.7, z); leaves.scale.y = 1.25; leaves.castShadow = true
      const leaves2 = new THREE.Mesh(new THREE.IcosahedronGeometry(0.95, 1), leafMat); leaves2.position.set(x + 0.7, 3.5, z + 0.3); leaves2.castShadow = true; this.scene.add(leaves2)
      this.scene.add(trunk, leaves)
    }
    // traffic-light poles at 4 corners
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x333333, metalness: 0.6, roughness: 0.5 })
    const corners: Array<[number, number]> = [[9, 9], [-9, 9], [9, -9], [-9, -9]]
    corners.forEach(([x, z], i) => {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 5.5, 10), poleMat); pole.position.set(x, 2.75, z); pole.castShadow = true
      const arm = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.15, 0.15), poleMat); arm.position.set(x + (x > 0 ? -1.2 : 1.2), 5.4, z)
      const housing = new THREE.Mesh(new THREE.BoxGeometry(0.45, 1.1, 0.45), new THREE.MeshStandardMaterial({ color: 0x111111 })); housing.position.set(x + (x > 0 ? -2.4 : 2.4), 4.9, z)
      const lights: THREE.Mesh[] = []
      const cols = [0xff0000, 0xffcc00, 0x00cc44]
      cols.forEach((c, j) => {
        const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.16, 12, 10), new THREE.MeshStandardMaterial({ color: c, emissive: c, emissiveIntensity: 0.2 }))
        lamp.position.set(x + (x > 0 ? -2.4 : 2.4), 5.25 - j * 0.35, z + 0.24); this.scene.add(lamp); lights.push(lamp)
      })
      this.trafficLights[`tl${i}`] = lights
      this.scene.add(pole, arm, housing)
    })
    // rain points (hidden unless rain)
    const rainGeo = new THREE.BufferGeometry()
    const rp = new Float32Array(600 * 3)
    for (let i = 0; i < 600; i++) { rp[i * 3] = (Math.random() - 0.5) * 80; rp[i * 3 + 1] = Math.random() * 25; rp[i * 3 + 2] = (Math.random() - 0.5) * 80 }
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rp, 3))
    this.rain = new THREE.Points(rainGeo, new THREE.PointsMaterial({ color: 0xaaccee, size: 0.15, transparent: true, opacity: 0.7 }))
    this.rain.visible = false; this.scene.add(this.rain)
  }

  // P04：输入监听须存为字段，dispose 时才能解绑（匿名监听无法移除即泄漏）。
  private onPointerDown = (e: PointerEvent) => {
    // P07：移动/旋转工具下先试 Gizmo 轴柄；命中则进入 Gizmo 拖拽（不启动视角拖动）。
    if ((this.tool === 'move' || this.tool === 'rotate') && this.selectedId && this.gizmo.group.visible) {
      const axis = this.pickGizmoAxis(e.clientX, e.clientY)
      if (axis) {
        const from = this.effectiveDraftPose(this.selectedId)
        const plane = from ? this.groundPoint(e.clientX, e.clientY) : null
        if (from && plane) {
          const sim = simFromThree(plane.x, plane.z)
          this.gizmoDrag = {
            entityId: this.selectedId,
            axis,
            startPose: from,
            grabOffset: { x: sim.x - from.x, y: sim.y - from.y },
            startAngleDeg: yawDegFromPointer({ x: from.x, z: -from.y }, plane),
            startYawDeg: from.yawDeg ?? 0,
            preview: { ...from },
          }
          this.gizmo.setActiveAxis(axis)
          try { this.renderer.domElement.setPointerCapture(e.pointerId) } catch { /* headless 环境无 setPointerCapture */ }
          return
        }
      }
    }
    this.dragging = true
    this.lastX = e.clientX; this.lastY = e.clientY
    this.downX = e.clientX; this.downY = e.clientY; this.downT = performance.now()
    this.moved = false
    try { this.renderer.domElement.setPointerCapture(e.pointerId) } catch { /* headless 环境无 setPointerCapture */ }
  }
  private onPointerMove = (e: PointerEvent) => {
    // P07：Gizmo 拖拽中只更新拖拽预览，不动视角。
    if (this.gizmoDrag) {
      this.updateGizmoDrag(e)
      return
    }
    if (!this.dragging) return
    const dx = e.clientX - this.lastX, dy = e.clientY - this.lastY; this.lastX = e.clientX; this.lastY = e.clientY
    if (Math.abs(e.clientX - this.downX) > 6 || Math.abs(e.clientY - this.downY) > 6) this.moved = true
    this.orbitTarget.theta -= dx * 0.005
    this.orbitTarget.phi = THREE.MathUtils.clamp(this.orbitTarget.phi - dy * 0.005, 0.15, 1.45)
    if (this.mode === 'follow' || this.mode === 'third') this.mode = 'free'
  }
  private onPointerUp = (e: PointerEvent) => {
    // P07：Gizmo 拖拽结束——提交命令（位姿未变不提交；超出边界拒绝并回滚）。
    if (this.gizmoDrag) {
      const drag = this.gizmoDrag
      this.gizmoDrag = null
      this.gizmo.setActiveAxis(null)
      const to = drag.preview
      if (this.tool === 'move' && !isWithinBounds(to.x, to.y)) {
        this.applyPreviewToGroup(drag.entityId, drag.startPose)
        this.gizmoDragHandler?.onGizmoDragEnd(drag.entityId, drag.startPose, null, 'out-of-bounds')
        return
      }
      const changed =
        Math.abs(to.x - drag.startPose.x) > 1e-6 ||
        Math.abs(to.y - drag.startPose.y) > 1e-6 ||
        Math.abs((to.yawDeg ?? 0) - (drag.startPose.yawDeg ?? 0)) > 1e-6
      this.gizmoDragHandler?.onGizmoDragEnd(drag.entityId, drag.startPose, changed ? to : null)
      return
    }
    this.dragging = false
    // P07：测量模式下单击加测量点（不选取、不改选中）；拖动仍是视角操作。
    if (this.tool === 'measure' && !this.moved && performance.now() - this.downT < 600 && !this.isInPip(e.clientX, e.clientY)) {
      const plane = this.groundPoint(e.clientX, e.clientY)
      if (plane) {
        const sim = simFromThree(plane.x, plane.z)
        this.measureHandler?.({ x: sim.x, y: sim.y })
      }
      return
    }
    // 单击（未拖动、短按）→ Raycaster 选取；拖动是视角操作，不选取；
    // PiP 区域的点击完全忽略，不改变选中。
    if (!this.moved && performance.now() - this.downT < 600 && !this.isInPip(e.clientX, e.clientY)) {
      this.pickHandler?.(this.pick(e.clientX, e.clientY))
    }
  }
  private onWheel = (e: WheelEvent) => {
    e.preventDefault()
    this.orbitTarget.dist = THREE.MathUtils.clamp(this.orbitTarget.dist + e.deltaY * 0.02, 6, 60)
  }

  private bindInput() {
    const el = this.renderer.domElement
    el.addEventListener('pointerdown', this.onPointerDown)
    el.addEventListener('pointermove', this.onPointerMove)
    el.addEventListener('pointerup', this.onPointerUp)
    el.addEventListener('wheel', this.onWheel, { passive: false })
  }

  setMode(m: CameraMode) { this.mode = m }

  /** P04：注册视口点选回调（命中实体 id，未命中 null）。 */
  setPickHandler(fn: ((entityId: string | null) => void) | null) { this.pickHandler = fn }

  /** P04：按实体 id 查渲染对象（业务→渲染方向）。 */
  getEntityObject(entityId: string): THREE.Object3D | undefined {
    return this.entityMap.getObject(entityId)
  }

  /** P04：映射表内实体数（自车 + NPC）。 */
  get entityCount(): number { return this.entityMap.size }

  /** P04：网格开关（工具栏接线）。 */
  setGridVisible(v: boolean) { this.grid.visible = v }
  isGridVisible(): boolean { return this.grid.visible }

  /** P04：坐标轴开关（工具栏接线）。 */
  setAxesVisible(v: boolean) { this.axes.visible = v }
  isAxesVisible(): boolean { return this.axes.visible }

  /**
   * P04：客户端坐标 → Raycaster 求交 → 实体 id。
   * 只对自车与 NPC 求交（pickRoots），道路/建筑/辅助线不可选；PiP 区域不参与主相机选取。
   * 求交异常返回 null，不崩溃。
   */
  pick(clientX: number, clientY: number): string | null {
    try {
      if (this.isInPip(clientX, clientY)) return null
      const rect = this.renderer.domElement.getBoundingClientRect()
      const w = rect.width || this.container.clientWidth || 800
      const h = rect.height || this.container.clientHeight || 500
      const ndcX = ((clientX - rect.left) / w) * 2 - 1
      const ndcY = -((clientY - rect.top) / h) * 2 + 1
      return this.pickAt(ndcX, ndcY)
    } catch {
      return null
    }
  }

  /** PiP 在右下角（宽 min(320, 36%)、高 9:16，距右 12px、距下 12px）。 */
  private isInPip(clientX: number, clientY: number): boolean {
    const rect = this.renderer.domElement.getBoundingClientRect()
    const w = rect.width || this.container.clientWidth || 800
    const pw = Math.min(320, w * 0.36), ph = pw * 9 / 16
    const lx = rect.left + w - pw - 12, ty = rect.top + 12
    return clientX >= lx && clientX <= lx + pw && clientY >= ty && clientY <= ty + ph
  }

  /** P04：NDC 坐标（-1..1）→ 实体 id；未命中或异常返回 null。 */
  pickAt(ndcX: number, ndcY: number): string | null {
    try {
      if (!Number.isFinite(ndcX) || !Number.isFinite(ndcY)) return null
      // 选取可能发生在两帧之间：先刷新相机与场景世界矩阵，保证射线用最新位姿。
      this.camera.updateMatrixWorld()
      this.scene.updateMatrixWorld(true)
      this.raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), this.camera)
      const roots: THREE.Object3D[] = [this.egoGroup, ...this.npcs.values(), ...this.participants.values()]
      const hits = this.raycaster.intersectObjects(roots, true)
      for (const hit of hits) {
        const id = this.entityMap.resolve(hit.object)
        if (id) return id
      }
      return null
    } catch {
      return null
    }
  }

  /** P03：对象树选中实体（'ego' | NPC id | null），高亮环在 update() 里跟随实体。 */
  setSelectedEntity(id: string | null) { this.selectedId = id }

  /** P03：对象树显隐开关；隐藏只影响渲染，不影响仿真。 */
  setNpcVisible(id: string, visible: boolean) {
    if (visible) this.hiddenNpcIds.delete(id)
    else this.hiddenNpcIds.add(id)
    const g = this.npcs.get(id) ?? this.participants.get(id)
    if (g) g.visible = visible
  }

  // ---- P07：编辑工具 ----

  /** 当前编辑工具（select/move/rotate/measure）。 */
  setTool(tool: EditorTool): void {
    if (this.tool === tool) return
    // 离开移动/旋转：取消进行中的 Gizmo 拖拽并回滚预览（不提交命令）。
    if (this.gizmoDrag) {
      const drag = this.gizmoDrag
      this.gizmoDrag = null
      this.gizmo.setActiveAxis(null)
      this.applyPreviewToGroup(drag.entityId, drag.startPose)
    }
    this.tool = tool
    if (tool !== 'measure') this.setMeasurePoints([])
  }

  getTool(): EditorTool {
    return this.tool
  }

  /** 注册 Gizmo 拖拽结束回调（提交 Move/Rotate 命令用）。 */
  setGizmoDragHandler(fn: GizmoDragHandler | null): void {
    this.gizmoDragHandler = fn
  }

  /** 注册测量点回调（视口点 → store 记点并算距离）。 */
  setMeasureHandler(fn: ((pt: { x: number; y: number }) => void) | null): void {
    this.measureHandler = fn
  }

  /**
   * 草稿位姿覆盖层（编辑预览）：渲染时优先于实时位姿（A56）。
   * pose 为 null 时清除该实体的覆盖（渲染回实时位姿）。
   */
  setDraftPose(entityId: string, pose: DraftPose | null): void {
    if (pose) this.draftPoses.set(entityId, { ...pose })
    else this.draftPoses.delete(entityId)
    // 立即应用到已存在的渲染对象上（不等下一帧 update）；清除时回实时位姿。
    const group = this.entityGroup(entityId)
    if (!group) return
    if (pose) {
      group.position.set(pose.x, 0, -pose.y)
      if (pose.yawDeg !== undefined) group.rotation.y = (-pose.yawDeg * Math.PI) / 180
    } else {
      this.applyLivePose(entityId)
    }
  }

  getDraftPose(entityId: string): DraftPose | undefined {
    return this.draftPoses.get(entityId)
  }

  /** 清空全部草稿位姿覆盖（撤销到无编辑态时 store 调）。 */
  clearDraftPoses(): void {
    const ids = [...this.draftPoses.keys()]
    this.draftPoses.clear()
    for (const id of ids) this.applyLivePose(id)
  }

  /** 设置测量点（store 是数据源；视口只画标记与连线）。 */
  setMeasurePoints(points: ReadonlyArray<{ x: number; y: number }>): void {
    this.measurePoints = [...points]
    const n = this.measurePoints.length
    this.measureGroup.visible = n > 0
    const pos = this.measureLine.geometry.getAttribute('position') as THREE.BufferAttribute
    for (let i = 0; i < 2; i++) {
      const p = this.measurePoints[i]
      pos.setXYZ(i, p ? p.x : 0, 0.15, p ? -p.y : 0)
      this.measureSpheres[i].visible = !!p
      if (p) this.measureSpheres[i].position.set(p.x, 0.15, -p.y)
    }
    pos.needsUpdate = true
    // 单点时不画线（线退化为点）。
    this.measureLine.visible = n >= 2
  }

  /**
   * P09：设置轨迹预览（选中参与者的有效轨迹；store 是数据源，视口只画）。
   * 空数组 = 清除预览。航点多于 100 个时只画前 100 个（A68 上限）。
   */
  setTrajectoryPreview(points: ReadonlyArray<{ x: number; y: number }>): void {
    const n = Math.min(points.length, 100)
    this.trajectoryGroup.visible = n > 0
    const linePos = this.trajectoryLine.geometry.getAttribute('position') as THREE.BufferAttribute
    const ptsPos = this.trajectoryPoints.geometry.getAttribute('position') as THREE.BufferAttribute
    for (let i = 0; i < n; i++) {
      const p = points[i]
      linePos.setXYZ(i, p.x, 0.15, -p.y)
      ptsPos.setXYZ(i, p.x, 0.15, -p.y)
    }
    linePos.needsUpdate = true
    ptsPos.needsUpdate = true
    ;(this.trajectoryLine.geometry as THREE.BufferGeometry).setDrawRange(0, n)
    ;(this.trajectoryPoints.geometry as THREE.BufferGeometry).setDrawRange(0, n)
    // 单点时不画线（线退化为点）。
    this.trajectoryLine.visible = n >= 2
  }

  /**
   * P11：设置传感器挂载标记（store 推入规格，视口只画；空数组 = 清除）。
   * 标记每帧在 update() 里按挂载实体当前位姿重算（跟随车辆移动）。
   */
  setSensorMountMarkers(specs: ReadonlyArray<SensorMountSpec>): void {
    this.sensorMountSpecs = [...specs]
    for (const m of this.sensorMountMeshes) {
      this.sensorMountGroup.remove(m)
      disposeObject3D(m)
    }
    this.sensorMountMeshes = []
    for (const spec of this.sensorMountSpecs) {
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(spec.selected ? 0.45 : 0.28, 12, 10),
        new THREE.MeshBasicMaterial({ color: spec.color }),
      )
      mesh.visible = false
      this.sensorMountGroup.add(mesh)
      this.sensorMountMeshes.push(mesh)
    }
    this.sensorMountGroup.visible = this.sensorMountMeshes.length > 0
    this.updateSensorMountMarkers()
  }

  /** P11：按挂载实体当前位姿（草稿优先）重算每个标记的世界位置。 */
  private updateSensorMountMarkers(): void {
    this.sensorMountSpecs.forEach((spec, i) => {
      const mesh = this.sensorMountMeshes[i]
      if (!mesh) return
      if (spec.mountEntityId === 'scene') {
        mesh.position.set(spec.position.x, spec.position.z, -spec.position.y)
        mesh.visible = true
        return
      }
      const pose = this.effectiveDraftPose(spec.mountEntityId)
      if (!pose) {
        mesh.visible = false
        return
      }
      const yaw = ((pose.yawDeg ?? 0) * Math.PI) / 180
      const c = Math.cos(yaw), s = Math.sin(yaw)
      const lx = spec.position.x, ly = spec.position.y
      const wx = pose.x + lx * c - ly * s
      const wy = pose.y + lx * s + ly * c
      mesh.position.set(wx, spec.position.z, -wy)
      mesh.visible = true
    })
  }

  // ---- P07 私有辅助 ----

  private entityGroup(entityId: string): THREE.Group | undefined {
    if (entityId === 'ego') return this.egoGroup
    return this.npcs.get(entityId) ?? this.participants.get(entityId)
  }

  /** 实体当前有效位姿（草稿优先，否则实时位姿；无状态时 null）。 */
  private effectiveDraftPose(entityId: string): DraftPose | null {
    const draft = this.draftPoses.get(entityId)
    if (draft) return { ...draft }
    const st = this.lastState
    if (!st) return null
    if (entityId === 'ego') {
      return { x: st.ego.x, y: st.ego.y, yawDeg: (st.ego.yaw * 180) / Math.PI }
    }
    const npc = st.npcs.find((n) => n.id === entityId)
    if (npc) return { x: npc.x, y: npc.y, yawDeg: (npc.yaw * 180) / Math.PI }
    // P09：实时参与者（yaw 已是度，见 A69）。
    const part = st.participants?.find((p) => p.id === entityId)
    if (!part) return null
    return { x: part.x, y: part.y, yawDeg: part.yaw }
  }

  /** 渲染位姿：拖拽预览 > 草稿位姿 > 实时位姿（Three.js 坐标）。 */
  private renderPoseFor(
    entityId: string,
    liveX: number,
    liveZ: number,
    liveRotY: number,
  ): { x: number; z: number; rotY: number } {
    const drag = this.gizmoDrag
    if (drag && drag.entityId === entityId) {
      const p = drag.preview
      return {
        x: p.x,
        z: -p.y,
        rotY: p.yawDeg !== undefined ? (-p.yawDeg * Math.PI) / 180 : liveRotY,
      }
    }
    const draft = this.draftPoses.get(entityId)
    if (draft) {
      return {
        x: draft.x,
        z: -draft.y,
        rotY: draft.yawDeg !== undefined ? (-draft.yawDeg * Math.PI) / 180 : liveRotY,
      }
    }
    return { x: liveX, z: liveZ, rotY: liveRotY }
  }

  /** 把位姿直接写到渲染对象上（拖拽预览 / 回滚用，不经过 update）。 */
  private applyPreviewToGroup(entityId: string, pose: DraftPose): void {
    const group = this.entityGroup(entityId)
    if (!group) return
    group.position.set(pose.x, 0, -pose.y)
    if (pose.yawDeg !== undefined) group.rotation.y = (-pose.yawDeg * Math.PI) / 180
  }

  /** 按实时状态恢复某实体的渲染位姿（清除草稿覆盖后用）。 */
  private applyLivePose(entityId: string): void {
    const st = this.lastState
    if (!st) return
    if (entityId === 'ego') {
      this.egoGroup.position.set(st.ego.x, 0, -st.ego.y)
      this.egoGroup.rotation.y = -st.ego.yaw
      return
    }
    const npc = st.npcs.find((n) => n.id === entityId)
    const group = this.npcs.get(entityId) ?? this.participants.get(entityId)
    if (npc && group) {
      group.position.set(npc.x, 0, -npc.y)
      group.rotation.y = -npc.yaw
      return
    }
    // P09：实时参与者（yaw 是度，见 A69）。
    const part = st.participants?.find((p) => p.id === entityId)
    if (part && group) {
      group.position.set(part.x, 0, -part.y)
      group.rotation.y = (-part.yaw * Math.PI) / 180
    }
  }

  /** 客户端坐标 → NDC（-1..1）。 */
  private ndcFromClient(clientX: number, clientY: number): { x: number; y: number } {
    const rect = this.renderer.domElement.getBoundingClientRect()
    const w = rect.width || this.container.clientWidth || 800
    const h = rect.height || this.container.clientHeight || 500
    return {
      x: ((clientX - rect.left) / w) * 2 - 1,
      y: -((clientY - rect.top) / h) * 2 + 1,
    }
  }

  /** 客户端坐标 → 地面交点（Three.js 坐标）；无交点时 null。 */
  private groundPoint(clientX: number, clientY: number): { x: number; z: number } | null {
    const ndc = this.ndcFromClient(clientX, clientY)
    return rayToGround(ndc.x, ndc.y, this.camera)
  }

  /** 命中 Gizmo 轴柄（返回轴名；未命中 null）。 */
  private pickGizmoAxis(clientX: number, clientY: number): GizmoAxis | null {
    try {
      const ndc = this.ndcFromClient(clientX, clientY)
      this.camera.updateMatrixWorld()
      this.scene.updateMatrixWorld(true)
      this.raycaster.setFromCamera(new THREE.Vector2(ndc.x, ndc.y), this.camera)
      const hits = this.raycaster.intersectObjects(this.gizmo.getHitMeshes(), false)
      if (hits.length === 0) return null
      const axis = (hits[0].object.userData as { axis?: unknown }).axis
      return axis === 'x' || axis === 'y' || axis === 'z' || axis === 'center' ? axis : null
    } catch {
      return null
    }
  }

  /** Gizmo 拖拽中的预览更新（移动：地面平面；旋转：指针方位角 + 吸附）。 */
  private updateGizmoDrag(e: PointerEvent): void {
    const drag = this.gizmoDrag
    if (!drag) return
    const plane = this.groundPoint(e.clientX, e.clientY)
    if (!plane) return
    const group = this.entityGroup(drag.entityId)
    if (!group) return
    if (this.tool === 'move') {
      const sim = simFromThree(plane.x, plane.z)
      let nx = sim.x - drag.grabOffset.x
      let ny = sim.y - drag.grabOffset.y
      if (drag.axis === 'x') ny = drag.startPose.y
      else if (drag.axis === 'z') nx = drag.startPose.x
      drag.preview = { x: nx, y: ny, yawDeg: drag.startPose.yawDeg }
      group.position.set(nx, 0, -ny)
      this.gizmo.setPosition(nx, 0.1, -ny, this.gizmoScale)
    } else if (this.tool === 'rotate') {
      const angle = yawDegFromPointer({ x: drag.startPose.x, z: -drag.startPose.y }, plane)
      const yaw = snapAngleDeg(
        drag.startYawDeg + (angle - drag.startAngleDeg),
        ROTATE_SNAP_DEG,
        e.altKey,
      )
      drag.preview = { x: drag.startPose.x, y: drag.startPose.y, yawDeg: yaw }
      group.rotation.y = (-yaw * Math.PI) / 180
    }
  }

  update(state: RunState) {
    this.lastState = state
    const e = state.ego
    // Three.js: (x, 0, -y); heading: yaw in sim (rad, from +x, CCW in xy) -> rotation.y = -yaw? Local forward is +x.
    const ex = e.x, ez = -e.y
    this.egoSpeed = e.speed || 0
    // P07：草稿位姿覆盖（编辑预览）优先于实时位姿。
    const egoRender = this.renderPoseFor('ego', ex, ez, -e.yaw)
    this.egoGroup.position.set(egoRender.x, 0, egoRender.z)
    this.egoGroup.rotation.y = egoRender.rotY
    const steer = e.steer || 0
    if (this.egoGlb) {
      for (const s of this.egoGlb.steer) s.rotation.y = steer * 0.5
    } else {
      for (const w of this.egoFallback.frontWheels) w.rotation.y = steer * 0.5
      const roll = (e.speed * 0.016) / 0.36
      for (const w of this.egoFallback.wheels) w.rotation.z -= roll
      const braking = (e.brake || 0) > 0.05
      for (const b of this.egoFallback.brakeLights) (b.material as THREE.MeshStandardMaterial).emissiveIntensity = braking ? 2.5 : 0.15
    }
    const night = state.environment.timeOfDay === 'night' || state.environment.weather === 'night'
    if (!this.egoGlb) {
      for (const h of this.egoFallback.headlights) (h.material as THREE.MeshStandardMaterial).emissiveIntensity = night ? 2.5 : 0.4
    }
    this.headlightSpot.intensity = night ? 60 : 0
    if (night) { const fx = ex + Math.cos(e.yaw) * 8, fz = ez - Math.sin(e.yaw) * 8; this.headlightSpot.position.set(ex, 1, ez); this.headlightSpot.target.position.set(fx, 0, fz) }
    // NPCs — rebuild all once the GLB cache lands, so procedural stand-ins
    // are replaced by real models without waiting for a vehicle respawn.
    if (this.npcBuildVersion !== this.npcGlbVersion) {
      this.npcBuildVersion = this.npcGlbVersion
      for (const [id, g] of [...this.npcs]) {
        this.scene.remove(g)
        this.npcs.delete(id)
        this.entityMap.unregister(id)
        disposeObject3D(g) // GLB 克隆子树跳过（共享缓存源），过程模型逐项释放
      }
    }
    const seen = new Set<string>()
    for (const npc of state.npcs) {
      seen.add(npc.id)
      let g = this.npcs.get(npc.id)
      if (!g) {
        g = npcGroupFor(npc, this.npcGlb)
        g.visible = !this.hiddenNpcIds.has(npc.id)
        tagEntity(g, npc.id)
        this.entityMap.register(npc.id, g)
        this.scene.add(g)
        this.npcs.set(npc.id, g)
      }
      const npcRender = this.renderPoseFor(npc.id, npc.x, -npc.y, -npc.yaw)
      g.position.set(npcRender.x, 0, npcRender.z); g.rotation.y = npcRender.rotY
    }
    for (const [id, g] of [...this.npcs]) if (!seen.has(id)) {
      this.scene.remove(g)
      this.npcs.delete(id)
      this.entityMap.unregister(id)
      disposeObject3D(g)
    }
    // P09：行人/自行车（程序化模型；模型变化时重建该实体）。
    const seenP = new Set<string>()
    for (const p of state.participants ?? []) {
      seenP.add(p.id)
      let g = this.participants.get(p.id)
      if (!g || this.participantModels.get(p.id) !== p.model) {
        if (g) {
          this.scene.remove(g)
          this.entityMap.unregister(p.id)
          disposeObject3D(g)
        }
        g = participantGroupFor(p)
        g.visible = !this.hiddenNpcIds.has(p.id)
        tagEntity(g, p.id)
        this.entityMap.register(p.id, g)
        this.scene.add(g)
        this.participants.set(p.id, g)
        this.participantModels.set(p.id, p.model)
      }
      // ParticipantState.yaw 是度（后端 to_dict），NPC yaw 是弧度——
      // 换算后走同一 renderPoseFor（见 A69）。
      const pRender = this.renderPoseFor(p.id, p.x, -p.y, (-p.yaw * Math.PI) / 180)
      g.position.set(pRender.x, 0, pRender.z); g.rotation.y = pRender.rotY
    }
    for (const [id, g] of [...this.participants]) if (!seenP.has(id)) {
      this.scene.remove(g)
      this.participants.delete(id)
      this.participantModels.delete(id)
      this.entityMap.unregister(id)
      disposeObject3D(g)
    }
    // P03 选中高亮环 + P04 Gizmo：跟随自车或选中 NPC；选中实体消失时隐藏。
    // P07：跟随渲染位姿（草稿覆盖优先），与实体显示一致。
    let selPos: { x: number; z: number; scale: number } | null = null
    if (this.selectedId === 'ego') {
      const r = this.renderPoseFor('ego', ex, ez, -e.yaw)
      selPos = { x: r.x, z: r.z, scale: 1 }
    } else if (this.selectedId) {
      const npc = state.npcs.find((n) => n.id === this.selectedId)
      if (npc) {
        const r = this.renderPoseFor(npc.id, npc.x, -npc.y, -npc.yaw)
        selPos = { x: r.x, z: r.z, scale: Math.max(1, npc.length / 4.4) }
      } else {
        // P09：选中参与者时高亮环跟随它（行人小环，自行车中环）。
        const part = (state.participants ?? []).find((p) => p.id === this.selectedId)
        if (part) {
          const r = this.renderPoseFor(part.id, part.x, -part.y, (-part.yaw * Math.PI) / 180)
          selPos = { x: r.x, z: r.z, scale: part.kind === 'cyclist' ? 0.7 : 0.4 }
        }
      }
    }
    if (selPos) {
      this.gizmoScale = selPos.scale
      this.selectRing.visible = true
      this.selectRing.position.set(selPos.x, 0.06, selPos.z)
      this.selectRing.scale.setScalar(selPos.scale)
      this.gizmo.setPosition(selPos.x, 0.1, selPos.z, selPos.scale)
      this.gizmo.setVisible(true)
    } else {
      this.selectRing.visible = false
      this.gizmo.setVisible(false)
    }
    // traffic light
    const phase = (state.trafficLight?.phase || 'green').toLowerCase()
    const active = phase.includes('red') ? 0 : phase.includes('yellow') || phase.includes('amber') ? 1 : 2
    for (const lights of Object.values(this.trafficLights)) lights.forEach((l, i) => { (l.material as THREE.MeshStandardMaterial).emissiveIntensity = i === active ? 2.2 : 0.15 })
    // environment
    const env = state.environment
    const isNight = env.timeOfDay === 'night' || env.weather === 'night'
    const isFog = env.weather === 'fog' || (env.fog || 0) > 0.3
    this.scene.background = new THREE.Color(isNight ? 0x0a0f1e : isFog ? 0x9aa5ad : 0x87a8c8)
    this.scene.fog = new THREE.Fog(isNight ? 0x0a0f1e : isFog ? 0x9aa5ad : 0x87a8c8, isFog ? 25 : 80, isFog ? 120 : 220)
    this.sun.intensity = isNight ? 0.15 : 2.2
    this.ambient.intensity = isNight ? 0.25 : 0.7
    const raining = env.weather === 'rain' || (env.rain || 0) > 0.2
    if (this.rain) this.rain.visible = raining
    if (raining && this.rain) {
      const pos = (this.rain.geometry.getAttribute('position') as THREE.BufferAttribute)
      for (let i = 0; i < pos.count; i++) { let y = pos.getY(i) - 0.6; if (y < 0) y = 25; pos.setY(i, y) }
      pos.needsUpdate = true
    }
    // P11：传感器挂载标记跟随挂载实体（草稿位姿优先）。
    this.updateSensorMountMarkers()
  }

  private render() {
    const dt = this.clock.getDelta()
    // GLB ego wheels roll with speed (spin groups rotate about the axle).
    if (this.egoGlb) {
      const roll = (this.egoSpeed * dt) / 0.36
      for (const s of this.egoGlb.spin) s.rotation.x -= roll
    }
    const w = this.container.clientWidth || 800, h = this.container.clientHeight || 500
    const e = this.lastState?.ego
    // P07：相机跟随渲染位姿（草稿覆盖优先），拖拽自车时画面跟得上。
    const egoRender = this.renderPoseFor('ego', e?.x ?? 0, e ? -e.y : 0, e ? -e.yaw : 0)
    const ex = egoRender.x, ez = egoRender.z, yaw = -egoRender.rotY
    // P04：自由视角阻尼——每帧向拖动目标插值，缩放/平移有上下限。
    this.orbit.theta += (this.orbitTarget.theta - this.orbit.theta) * 0.2
    this.orbit.phi += (this.orbitTarget.phi - this.orbit.phi) * 0.2
    this.orbit.dist += (this.orbitTarget.dist - this.orbit.dist) * 0.2
    // camera placement
    if (this.mode === 'top') {
      this.camera.position.set(ex, 55, ez); this.camera.lookAt(ex, 0, ez)
    } else if (this.mode === 'free') {
      const t = this.orbit.theta, p = this.orbit.phi, d = this.orbit.dist
      this.camera.position.set(ex + d * Math.sin(p) * Math.cos(t), d * Math.cos(p) + 2, ez + d * Math.sin(p) * Math.sin(t))
      this.camera.lookAt(ex, 1, ez)
    } else {
      const dist = this.mode === 'third' ? 14 : 9
      const height = this.mode === 'third' ? 5 : 3.2
      const backX = ex - Math.cos(yaw) * dist, backZ = ez + Math.sin(yaw) * dist
      this.camera.position.lerp(new THREE.Vector3(backX, height, backZ), 0.12)
      this.camera.lookAt(ex + Math.cos(yaw) * 6, 1, ez - Math.sin(yaw) * 6)
    }
    // rotating LiDAR fan around ego
    this.lidarAngle += dt * 2.5
    const pos = this.lidarLines.geometry.getAttribute('position') as THREE.BufferAttribute
    for (let i = 0; i < 24; i++) {
      const a = this.lidarAngle + (i / 24) * Math.PI * 2
      pos.setXYZ(i * 2, ex, 1.6, ez)
      pos.setXYZ(i * 2 + 1, ex + Math.cos(a) * 12, 0.2, ez - Math.sin(a) * 12)
    }
    pos.needsUpdate = true
    this.lidarLines.position.set(0, 0, 0)
    // main render
    this.renderer.setViewport(0, 0, w, h); this.renderer.setScissor(0, 0, w, h); this.renderer.setScissorTest(false)
    this.renderer.clear()
    this.renderer.render(this.scene, this.camera)
    // Camera sensor PiP: real second render from a front camera, scissor viewport bottom-right
    const pw = Math.min(320, w * 0.36), ph = pw * 9 / 16
    this.frontCam.aspect = pw / ph; this.frontCam.updateProjectionMatrix()
    this.frontCam.position.set(ex + Math.cos(yaw) * 0.5, 1.6, ez - Math.sin(yaw) * 0.5)
    this.frontCam.lookAt(ex + Math.cos(yaw) * 20, 1.2, ez - Math.sin(yaw) * 20)
    this.renderer.setScissorTest(true)
    this.renderer.setViewport(w - pw - 12, 12, pw, ph); this.renderer.setScissor(w - pw - 12, 12, pw, ph)
    this.renderer.render(this.scene, this.frontCam)
    this.renderer.setScissorTest(false)
    this.renderer.setViewport(0, 0, w, h)
  }

  screenshot(): string { this.render(); return this.renderer.domElement.toDataURL('image/png') }
  dispose() {
    if (this.disposed) return // 幂等：重复调用安全
    this.disposed = true
    cancelAnimationFrame(this.raf)
    window.removeEventListener('resize', this.resize)
    const el = this.renderer.domElement
    el.removeEventListener('pointerdown', this.onPointerDown)
    el.removeEventListener('pointermove', this.onPointerMove)
    el.removeEventListener('pointerup', this.onPointerUp)
    el.removeEventListener('wheel', this.onWheel)
    this.pickHandler = null
    // 逐项释放场景资源（GLB 克隆子树跳过，共享缓存源随后释放）。
    disposeObject3D(this.scene)
    for (const src of this.npcGlb.values()) disposeObject3D(src)
    this.npcGlb.clear()
    this.npcs.clear()
    this.participants.clear()
    this.participantModels.clear()
    this.entityMap.clear()
    try { this.renderer.dispose() } catch { /* 忽略已销毁上下文的异常 */ }
    try { (this.renderer as unknown as { forceContextLoss?: () => void }).forceContextLoss?.() } catch { /* 忽略 */ }
    el.remove()
  }
}
