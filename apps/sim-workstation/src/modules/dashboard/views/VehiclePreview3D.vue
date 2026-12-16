<script setup lang="ts">
/** 车辆 3D 预览：真实车辆 GLB 模型（轿车 Khronos CarConcept CC-BY 4.0，
 * 已去除车牌/轮胎侧壁 logo 贴图并隐藏方向盘徽标节点；
 * SUV Autoware Lexus Apache-2.0，贴图无品牌字样，见 public/models 下 SOURCE.md）。
 * 渲染按赛车游戏展厅规格：清漆车漆、影棚环境反射、反射展台、轮廓光。
 * 参数编辑时对应部位高亮/形变，数值标签浮在部位旁。
 * 仅为配置预览可视化，不冒充真实 CARLA 渲染或已生效参数；
 * 模型加载失败时明确降级提示，不退回程序化造型。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { loadGlbScene } from '../../../shared/glbLoader'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'

export type PreviewHighlight =
  | 'mass' | 'tire' | 'brake' | 'steer' | 'power' | 'geometry' | 'cg' | 'road' | 'suspension' | 'body'
export interface PreviewValues {
  massKg?: number; tireFriction?: number; brakeForceN?: number; steerDeg?: number
  engineForceN?: number; wheelbaseM?: number; trackM?: number
  lengthM?: number; widthM?: number; heightM?: number; cgHeightM?: number; roadMu?: number; highlightStrength?: number
}
const props = withDefaults(defineProps<{
  model?: string
  highlight?: PreviewHighlight
  label?: string
  values?: PreviewValues
}>(), { model: 'tesla-model3', highlight: 'body', label: '', values: () => ({}) })

const host = ref<HTMLElement | null>(null)
const failed = ref(false)
const loading = ref(true)
const loadPct = ref(0)
const reduced = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
  && window.matchMedia('(prefers-reduced-motion: reduce)').matches
const isSuv = computed(() => props.model.includes('patrol'))
const credit = computed(() => isSuv.value
  ? '模型：Autoware SUV（Apache-2.0，无品牌字样）'
  : '模型：概念轿车（CC-BY 4.0，已去 logo）')

let renderer: THREE.WebGLRenderer | undefined
let scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined
let raf = 0
let resizeObserver: ResizeObserver | undefined
let loadToken = 0
let carGroup: THREE.Group | undefined
let bodyGroup: THREE.Group | undefined
interface WheelPivot { pivot: THREE.Group; base: THREE.Vector3; front: boolean }
let wheelPivots: WheelPivot[] = []
let springGroups: THREE.Group[] = []
let brakeOverlays: THREE.Mesh[] = []
interface MatEntry { mat: THREE.MeshStandardMaterial; emissive: THREE.Color; intensity: number }
let tireMats: MatEntry[] = []
let brakeMats: MatEntry[] = []
let bodyMats: MatEntry[] = []
let engineMats: MatEntry[] = []
let springMats: THREE.MeshStandardMaterial[] = []
let engineOverlay: THREE.Mesh | undefined
let cgMarker: THREE.Group | undefined
let roadMat: THREE.MeshPhysicalMaterial | undefined
let labelSprite: THREE.Sprite | undefined
let labelCanvas: HTMLCanvasElement | undefined
let labelTexture: THREE.CanvasTexture | undefined
let theta = Math.PI / 4.2
let phi = 1.06
let radius = 7.8
let dragging = false
let lastX = 0, lastY = 0
let baseWheelbase = 2.8
let baseTrack = 1.58
const current = { mass: 1500, steer: 0, wheelbase: 2.8, track: 1.58, length: 4.7, width: 1.85, height: 1.45, cg: 0.55, mu: 0.8 }
const BASES = {
  sedan: { length: 4.7, width: 1.85, height: 1.45 },
  suv: { length: 5.0, width: 2.0, height: 1.85 },
}
const base = () => (isSuv.value ? BASES.suv : BASES.sedan)

function targets() {
  const v = props.values
  const b = base()
  return {
    mass: v.massKg ?? 1500, steer: v.steerDeg ?? 0,
    wheelbase: v.wheelbaseM ?? 2.8, track: v.trackM ?? 1.58,
    length: v.lengthM ?? b.length, width: v.widthM ?? b.width,
    height: v.heightM ?? b.height, cg: v.cgHeightM ?? 0.55, mu: v.roadMu ?? 0.8,
  }
}

function matEntry(mat: THREE.Material): MatEntry | undefined {
  const m = mat as THREE.MeshStandardMaterial
  if (!m || !('emissive' in m) || !m.emissive) return undefined
  return { mat: m, emissive: m.emissive.clone(), intensity: m.emissiveIntensity ?? 1 }
}

function buildSpring() {
  const mat = new THREE.MeshStandardMaterial({ color: 0x6b7680, roughness: 0.4, metalness: 0.85, emissive: 0x53c7c0, emissiveIntensity: 0 })
  springMats.push(mat)
  const group = new THREE.Group()
  for (let i = 0; i < 5; i++) {
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.085, 0.016, 10, 24), mat)
    ring.rotation.x = Math.PI / 2
    ring.position.y = i * 0.075
    group.add(ring)
  }
  group.visible = false
  return group
}

function disposeObject(root: THREE.Object3D) {
  root.traverse(obj => {
    const mesh = obj as THREE.Mesh
    mesh.geometry?.dispose()
    const mat = mesh.material as THREE.Material | THREE.Material[] | undefined
    if (Array.isArray(mat)) mat.forEach(m => { (m as THREE.MeshStandardMaterial).map?.dispose(); m.dispose() })
    else if (mat) { (mat as THREE.MeshStandardMaterial).map?.dispose(); mat.dispose() }
  })
}

function setupModel(modelScene: THREE.Group) {
  if (!scene) return
  const suv = isSuv.value
  carGroup = new THREE.Group()
  bodyGroup = new THREE.Group()
  carGroup.add(bodyGroup)
  // 归一化：车长沿 +X（车头 +X）、Y 向上、底部贴地、中心对齐原点
  const inner = new THREE.Group()
  inner.rotation.y = suv ? -Math.PI / 2 : Math.PI / 2
  inner.add(modelScene)
  const normalize = new THREE.Group()
  normalize.add(inner)
  bodyGroup.add(normalize)
  scene.add(carGroup)
  carGroup.updateMatrixWorld(true)
  const box = new THREE.Box3().setFromObject(modelScene)
  const size = box.getSize(new THREE.Vector3())
  const s = base().length / Math.max(size.x, 0.001)
  normalize.scale.setScalar(s)
  carGroup.updateMatrixWorld(true)
  const box2 = new THREE.Box3().setFromObject(modelScene)
  const center = box2.getCenter(new THREE.Vector3())
  normalize.position.set(-center.x, -box2.min.y, -center.z)
  carGroup.updateMatrixWorld(true)

  // 识别车轮根节点并克隆材质按类别登记（高亮不污染共享材质）
  const wheelRoots: THREE.Object3D[] = []
  modelScene.traverse(obj => {
    if (/^Wheel(Front|Rear)[LR]$/.test(obj.name) || /^wheel-rim-/.test(obj.name)) wheelRoots.push(obj)
  })
  const wheelSet = new Set<THREE.Object3D>()
  wheelRoots.forEach(root => root.traverse(o => wheelSet.add(o)))
  tireMats = []; brakeMats = []; bodyMats = []; engineMats = []
  modelScene.traverse(obj => {
    if (obj.name === 'InteriorSteeringEmblem') obj.visible = false
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    mesh.castShadow = true
    mesh.receiveShadow = true
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    const cloned = mats.map(m => {
      const c = m.clone() as THREE.MeshStandardMaterial
      // 展厅级车漆：物理清漆层 + 环境反射，赛车游戏展厅质感
      if (/Paint/.test(`${obj.name} ${m.name || ''}`) || obj.name === 'licensed-suv-body-mesh') {
        const phys = new THREE.MeshPhysicalMaterial({
          color: c.color?.clone(), map: c.map ?? null,
          normalMap: c.normalMap ?? null, roughnessMap: c.roughnessMap ?? null,
          metalnessMap: c.metalnessMap ?? null, emissiveMap: c.emissiveMap ?? null,
          emissive: c.emissive?.clone(), emissiveIntensity: c.emissiveIntensity,
          transparent: c.transparent, opacity: c.opacity, side: c.side,
        })
        phys.clearcoat = 1
        phys.clearcoatRoughness = 0.06
        phys.metalness = Math.min(c.metalness ?? 0.2, 0.35)
        phys.roughness = 0.32
        phys.envMapIntensity = 1.25
        return phys
      }
      if ('envMapIntensity' in c) c.envMapIntensity = 1.15
      if (/Glass|Window/.test(`${obj.name} ${m.name || ''}`)) { c.roughness = 0.05; c.envMapIntensity = 1.8 }
      if (/Headlight|Taillight|Brakelight|Signallight/.test(`${obj.name} ${m.name || ''}`)) {
        c.emissiveIntensity = Math.max(c.emissiveIntensity ?? 1, 1.6)
      }
      return c
    })
    mesh.material = Array.isArray(mesh.material) ? cloned : cloned[0]
    const inWheel = wheelSet.has(obj)
    cloned.forEach(m => {
      const entry = matEntry(m)
      if (!entry) return
      const name = `${obj.name} ${m.name || ''}`
      if (/Brake(Disc|Pad)/.test(name)) brakeMats.push(entry)
      else if (inWheel) tireMats.push(entry)
      else if (obj.name === 'Engine') engineMats.push(entry)
      else if (/Paint/.test(name) || obj.name === 'licensed-suv-body-mesh') { if (/Paint/.test(name)) entry.mat.color.setHex(0x7e8a94); bodyMats.push(entry) }
    })
  })

  // 车轮抽到独立枢轴：转向/轴距/轮距联动，车身下沉时车轮不动
  wheelPivots = []
  for (const root of wheelRoots) {
    const wbox = new THREE.Box3().setFromObject(root)
    const centerW = wbox.getCenter(new THREE.Vector3())
    const pivot = new THREE.Group()
    pivot.position.copy(centerW)
    carGroup.add(pivot)
    pivot.attach(root)
    wheelPivots.push({ pivot, base: centerW.clone(), front: centerW.x > 0 })
  }
  if (wheelPivots.length >= 4) {
    const frontX = wheelPivots.filter(w => w.front).reduce((a, w) => a + w.base.x, 0) / 2
    const rearX = wheelPivots.filter(w => !w.front).reduce((a, w) => a + w.base.x, 0) / 2
    baseWheelbase = Math.max(frontX - rearX, 0.1)
    baseTrack = Math.max(...wheelPivots.map(w => Math.abs(w.base.z))) * 2
  }

  // 悬架弹簧示意（仅悬架/质量高亮时显示，不冒充模型本体）
  springMats = []; springGroups = []
  for (let i = 0; i < wheelPivots.length; i++) {
    const spring = buildSpring()
    springGroups.push(spring)
    carGroup.add(spring)
  }
  // 无制动盘节点的模型（SUV）用高亮盘示意制动部位
  brakeOverlays = []
  if (!brakeMats.length) {
    for (let i = 0; i < wheelPivots.length; i++) {
      const disc = new THREE.Mesh(
        new THREE.CylinderGeometry(0.19, 0.19, 0.03, 32),
        new THREE.MeshStandardMaterial({ color: 0xff7a1a, emissive: 0xff7a1a, emissiveIntensity: 0.9, transparent: true, opacity: 0.85 }),
      )
      disc.rotation.x = Math.PI / 2
      disc.visible = false
      brakeOverlays.push(disc)
      carGroup.add(disc)
    }
  }
  // 无发动机节点的模型（SUV）用动力舱高亮罩示意
  engineOverlay = undefined
  if (!engineMats.length) {
    engineOverlay = new THREE.Mesh(
      new THREE.BoxGeometry(1.1, 0.4, 1.3),
      new THREE.MeshStandardMaterial({ color: 0xffb020, emissive: 0xff9500, emissiveIntensity: 0.9, transparent: true, opacity: 0, depthWrite: false }),
    )
    engineOverlay.position.set(base().length * 0.32, base().height * 0.52, 0)
    carGroup.add(engineOverlay)
  }
  // 质心标记
  cgMarker = new THREE.Group()
  const cgMat = new THREE.MeshStandardMaterial({ color: 0xffb020, emissive: 0xff9500, emissiveIntensity: 1.4 })
  cgMarker.add(new THREE.Mesh(new THREE.SphereGeometry(0.07, 20, 14), cgMat))
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.16, 0.012, 10, 36), cgMat)
  ring.rotation.x = Math.PI / 2
  cgMarker.add(ring)
  cgMarker.visible = false
  carGroup.add(cgMarker)
  applyState(1)
}

function loadModel() {
  if (!scene) return
  const token = ++loadToken
  if (carGroup) {
    scene.remove(carGroup)
    disposeObject(carGroup)
    carGroup = undefined; bodyGroup = undefined; wheelPivots = []
  }
  loading.value = true
  loadPct.value = 0
  failed.value = false
  const url = isSuv.value ? '/models/research-suv/ego-research-suv.glb' : '/models/concept-sedan/concept-sedan.glb'
  // 直载 .glb 失败时自动回退同名 .glb.b64 解码加载（远程缺模型本体时仍可显示）
  loadGlbScene(url, (loaded, total) => {
    if (token === loadToken && total > 0) loadPct.value = Math.round(loaded / total * 100)
  }).then(modelScene => {
    if (token !== loadToken || !scene) { disposeObject(modelScene); return }
    loading.value = false
    failed.value = false
    setupModel(modelScene)
  }).catch(() => {
    if (token !== loadToken) return
    loading.value = false
    failed.value = true
  })
}

function drawLabel(text: string) {
  if (!labelCanvas || !labelTexture) return
  const ctx = labelCanvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, 640, 160)
  ctx.fillStyle = 'rgba(10,16,13,0.88)'
  ctx.strokeStyle = 'rgba(53,208,127,0.9)'
  ctx.lineWidth = 3
  ctx.beginPath()
  ctx.roundRect(6, 26, 628, 108, 18)
  ctx.fill(); ctx.stroke()
  ctx.fillStyle = '#eafff2'
  ctx.font = '600 44px system-ui, sans-serif'
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
  ctx.fillText(text, 320, 82, 600)
  labelTexture.needsUpdate = true
}

function anchorFor(highlight: PreviewHighlight): THREE.Vector3 {
  const front = wheelPivots.find(w => w.front && w.base.z > 0) || wheelPivots[0]
  const fx = front ? front.pivot.position.x : current.wheelbase / 2
  const fz = front ? Math.abs(front.pivot.position.z) : current.track / 2
  switch (highlight) {
    case 'tire': case 'brake': return new THREE.Vector3(fx, 1.0, fz + 0.4)
    case 'steer': return new THREE.Vector3(fx + 0.3, 1.05, fz + 0.35)
    case 'power': return new THREE.Vector3(current.length * 0.32, current.height * 0.85, 0)
    case 'cg': return new THREE.Vector3(0, current.cg + 0.55, 0)
    case 'road': return new THREE.Vector3(2.6, 0.55, 1.4)
    case 'suspension': return new THREE.Vector3(-fx, 1.1, fz + 0.35)
    case 'geometry': return new THREE.Vector3(0, current.height + 0.55, 0)
    default: return new THREE.Vector3(0, current.height + 0.5, 0)
  }
}

function setEmissive(entries: MatEntry[], active: boolean, color: number, intensity: number) {
  for (const e of entries) {
    if (active) { e.mat.emissive.setHex(color); e.mat.emissiveIntensity = intensity }
    else { e.mat.emissive.copy(e.emissive); e.mat.emissiveIntensity = e.intensity }
  }
}

function applyState(t: number) {
  const strength = 0.45 + 0.75 * Math.min(1, Math.max(0, props.values.highlightStrength ?? 0.6))
  const pulse = (reduced ? 0.85 : 0.65 + 0.35 * Math.sin(t * 0.006)) * strength
  const hl = props.highlight
  setEmissive(tireMats, hl === 'tire', 0x35d07f, 1.5 * pulse + 0.4)
  setEmissive(brakeMats, hl === 'brake', 0xff7a1a, 1.2 * pulse + 0.3)
  setEmissive(engineMats, hl === 'power', 0xff9500, 0.9 * pulse + 0.2)
  setEmissive(bodyMats, hl === 'mass' || hl === 'body', 0x35d07f, 0.10 * pulse)
  for (const m of springMats) m.emissiveIntensity = hl === 'suspension' || hl === 'mass' ? 0.9 * pulse : 0
  if (engineOverlay) (engineOverlay.material as THREE.MeshStandardMaterial).opacity = hl === 'power' ? 0.5 * pulse + 0.15 : 0
  if (cgMarker) {
    cgMarker.visible = hl === 'cg' || hl === 'geometry'
    cgMarker.position.set(0, current.cg, 0)
    cgMarker.scale.setScalar(reduced ? 1 : 1 + 0.12 * Math.sin(t * 0.006))
  }
  const b = base()
  const compressionRatio = THREE.MathUtils.clamp((current.mass - 1100) / 2600, 0, 1)
  if (bodyGroup) {
    bodyGroup.scale.set(current.length / b.length, current.height / b.height, current.width / b.width)
    const bounce = !reduced && (hl === 'suspension' || hl === 'mass') ? Math.sin(t * 0.008) * 0.008 : 0
    bodyGroup.position.y = -compressionRatio * 0.085 + bounce
  }
  wheelPivots.forEach((w, i) => {
    w.pivot.position.set(
      w.base.x * (current.wheelbase / Math.max(baseWheelbase, 0.1)),
      w.base.y,
      w.base.z * (current.track / Math.max(baseTrack, 0.1)),
    )
    w.pivot.rotation.y = w.front ? THREE.MathUtils.degToRad(current.steer) : 0
    const spring = springGroups[i]
    if (spring) {
      spring.visible = hl === 'suspension' || hl === 'mass'
      spring.position.set(w.pivot.position.x, w.base.y + 0.1, w.pivot.position.z * 0.82)
      spring.scale.y = 1 - compressionRatio * 0.38
    }
    const disc = brakeOverlays[i]
    if (disc) {
      disc.visible = hl === 'brake'
      disc.position.set(w.pivot.position.x, w.base.y, w.pivot.position.z + Math.sign(w.base.z || 1) * 0.06)
    }
  })
  if (roadMat) {
    const dry = new THREE.Color(0x15181b), wet = new THREE.Color(0x1d2c36), ice = new THREE.Color(0x7e97a6)
    const mu = THREE.MathUtils.clamp(current.mu, 0.1, 0.9)
    roadMat.color.copy(mu < 0.45 ? ice.clone().lerp(wet, (mu - 0.1) / 0.35) : wet.clone().lerp(dry, (mu - 0.45) / 0.45))
    roadMat.roughness = 0.18 + (mu - 0.1) * 0.75
    roadMat.clearcoat = 1 - (mu - 0.1) * 0.8
    roadMat.emissiveIntensity = hl === 'road' ? 0.35 * pulse : 0
  }
  if (labelSprite) {
    labelSprite.visible = !!props.label
    labelSprite.position.copy(anchorFor(hl))
  }
}

function frame(t: number) {
  raf = requestAnimationFrame(frame)
  const goal = targets()
  const k = reduced ? 1 : 0.14
  for (const key of Object.keys(current) as (keyof typeof current)[]) {
    current[key] += (goal[key] - current[key]) * k
  }
  if (!reduced && !dragging) theta += 0.0007
  if (camera) {
    camera.position.set(
      radius * Math.sin(phi) * Math.cos(theta),
      radius * Math.cos(phi) + 0.4,
      radius * Math.sin(phi) * Math.sin(theta),
    )
    camera.lookAt(0, 0.55, 0)
  }
  applyState(t)
  if (renderer && scene && camera) renderer.render(scene, camera)
}


/**
 * 车辆加工厂 / 整车装配车间背景：真实 3D 程序化场景元素（非贴图），
 * 相机旋转时有空间感。低饱和深石墨色调，不抢车辆主体；无动画，
 * 减动效下同样静止。车辆槽位与动力学弹层共用同一背景。
 */
function buildFactoryBackground(target: THREE.Scene) {
  const g = new THREE.Group()
  const steel = new THREE.MeshStandardMaterial({ color: 0x2b343a, roughness: 0.55, metalness: 0.65 })
  const steelDark = new THREE.MeshStandardMaterial({ color: 0x1c2329, roughness: 0.7, metalness: 0.5 })
  const wallMat = new THREE.MeshStandardMaterial({ color: 0x141b20, roughness: 0.95, metalness: 0.05 })
  const floorMat = new THREE.MeshStandardMaterial({ color: 0x11161a, roughness: 0.9, metalness: 0.08 })
  const safetyMat = new THREE.MeshBasicMaterial({ color: 0x8a6d1f })
  const lightMat = new THREE.MeshBasicMaterial({ color: 0xd9e6ea })
  const windowMat = new THREE.MeshBasicMaterial({ color: 0x2e424c })
  const accentMat = new THREE.MeshStandardMaterial({ color: 0x6e4a26, roughness: 0.6, metalness: 0.4 })
  const box = (w: number, h: number, d: number, mat: THREE.Material, x: number, y: number, z: number, ry = 0) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat)
    m.position.set(x, y, z); m.rotation.y = ry; g.add(m); return m
  }
  // 车间地面（混凝土）+ 装配线传送带与安全标线
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(46, 30), floorMat)
  floor.rotation.x = -Math.PI / 2; floor.position.y = -0.09; floor.receiveShadow = true; g.add(floor)
  box(30, 0.06, 3.4, steelDark, 0, -0.05, 0) // 传送带基座
  for (let i = -7; i <= 7; i++) box(0.18, 0.03, 3.2, steel, i * 1.9, -0.005, 0) // 传送带滚筒分隔
  for (const z of [-2.6, 2.6]) box(30, 0.012, 0.14, safetyMat, 0, -0.015, z) // 安全黄线
  for (let i = -6; i <= 6; i++) for (const z of [-3.4, 3.4]) box(0.9, 0.012, 0.12, safetyMat, i * 2.2, -0.015, z)
  // 厂房钢结构立柱（两侧）+ 横梁
  for (let i = -3; i <= 3; i++) {
    for (const z of [-10, 10]) {
      box(0.42, 9, 0.42, steel, i * 6.5, 4.5, z)
      box(0.7, 0.25, 0.7, steelDark, i * 6.5, 0.12, z)
    }
    box(0.3, 0.5, 20.4, steel, i * 6.5, 8.7, 0) // 屋顶横梁
  }
  for (const z of [-10, 10]) box(40, 0.45, 0.3, steel, 0, 8.45, z) // 纵梁
  // 屋顶桁架斜撑
  for (let i = -3; i < 3; i++) {
    for (const z of [-5, 0, 5]) {
      const brace = box(6.6, 0.14, 0.14, steelDark, i * 6.5 + 3.25, 8.15, z)
      brace.rotation.z = (i % 2 === 0 ? 1 : -1) * 0.1
    }
  }
  // 采光窗带（后墙高窗 + 两侧高窗）与墙面
  box(42, 9, 0.25, wallMat, 0, 4.5, -11.2)
  for (let i = -4; i <= 4; i++) box(3.4, 1.7, 0.06, windowMat, i * 4.4, 6.9, -11.05)
  for (const z of [-10.15, 10.15]) for (let i = -3; i <= 3; i++) box(4.6, 1.5, 0.06, windowMat, i * 6.5, 7.0, z)
  // 顶部工业灯带（吊杆 + 灯管）
  for (const z of [-5.5, 0, 5.5]) {
    for (let i = -3; i <= 3; i++) {
      box(0.05, 1.1, 0.05, steelDark, i * 5.6, 7.9, z)
      box(3.6, 0.09, 0.34, lightMat, i * 5.6, 7.32, z)
      box(3.8, 0.06, 0.5, steelDark, i * 5.6, 7.42, z)
    }
  }
  // 装配机械臂（两台，静止姿态）
  const robotArm = (x: number, z: number, ry: number) => {
    const arm = new THREE.Group(); arm.position.set(x, 0, z); arm.rotation.y = ry
    const baseM = new THREE.Mesh(new THREE.CylinderGeometry(0.55, 0.7, 0.9, 20), accentMat)
    baseM.position.y = 0.45; arm.add(baseM)
    const seg = (w: number, h: number, px: number, py: number, rz: number) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.42), accentMat)
      m.position.set(px, py, 0); m.rotation.z = rz; arm.add(m)
    }
    seg(0.5, 2.4, 0.35, 1.9, -0.35)
    seg(0.42, 2.1, 1.35, 3.15, 0.85)
    seg(0.3, 1.1, 2.15, 2.45, 0.25)
    for (const [jx, jy] of [[0, 0.95], [0.78, 2.95], [1.95, 3.55]] as const) {
      const joint = new THREE.Mesh(new THREE.SphereGeometry(0.34, 18, 14), steel)
      joint.position.set(jx, jy, 0); arm.add(joint)
    }
    g.add(arm)
  }
  robotArm(-6.2, -4.6, 0.5)
  robotArm(6.4, -4.8, Math.PI - 0.5)
  // 举升机立柱（车辆两侧后方）
  for (const x of [-3.4, 3.4]) {
    box(0.34, 3.6, 0.34, steel, x, 1.8, -3.6)
    box(1.5, 0.16, 0.3, steelDark, x * 0.82, 0.35, -3.6)
  }
  // 工具柜与货架（后墙一排）
  for (let i = -3; i <= 3; i++) {
    if (i === 0) continue
    const x = i * 4.6
    box(2.6, 2.1, 0.7, steelDark, x, 1.05, -9.6)
    for (let r = 0; r < 4; r++) box(2.3, 0.07, 0.06, steel, x, 0.45 + r * 0.45, -9.22)
    box(1.8, 0.5, 0.5, accentMat, x, 2.4, -9.6)
  }
  // 远景其它车辆剪影（装配线远端两台，低饱和）
  const silhouette = (x: number, z: number, ry: number, color: number) => {
    const car = new THREE.Group(); car.position.set(x, 0, z); car.rotation.y = ry
    const mat = new THREE.MeshStandardMaterial({ color, roughness: 0.5, metalness: 0.5 })
    const body = new THREE.Mesh(new THREE.BoxGeometry(4.6, 0.72, 1.85), mat); body.position.y = 0.62; car.add(body)
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.62, 1.65), steelDark); cabin.position.set(-0.25, 1.24, 0); car.add(cabin)
    for (const wx of [-1.55, 1.55]) for (const wz of [-0.85, 0.85]) {
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, 0.24, 20), steelDark)
      wheel.rotation.x = Math.PI / 2; wheel.position.set(wx, 0.36, wz); car.add(wheel)
    }
    g.add(car)
  }
  silhouette(-11.5, -6.4, 0.12, 0x27313a)
  silhouette(11.8, -6.8, -0.1, 0x2c2f33)
  silhouette(-13.5, 5.8, Math.PI + 0.08, 0x232b31)
  target.add(g)
}

onMounted(() => {
  if (!host.value) return
  if (typeof WebGLRenderingContext === 'undefined') { failed.value = true; loading.value = false; return }
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  } catch {
    failed.value = true
    loading.value = false
    return
  }
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.02
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  host.value.appendChild(renderer.domElement)
  renderer.domElement.style.display = 'block'
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  renderer.domElement.style.touchAction = 'none'
  renderer.domElement.style.cursor = 'grab'
  scene = new THREE.Scene()
  const pmrem = new THREE.PMREMGenerator(renderer)
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
  pmrem.dispose()
  scene.fog = new THREE.Fog(0x0d1114, 20, 52)
  scene.environmentIntensity = 0.62
  camera = new THREE.PerspectiveCamera(34, 1.6, 0.1, 80)
  scene.add(new THREE.HemisphereLight(0xdfeaf2, 0x1a2018, 1.5))
  const sun = new THREE.DirectionalLight(0xffffff, 2.6)
  sun.position.set(6, 9, 4)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  sun.shadow.camera.left = -6; sun.shadow.camera.right = 6
  sun.shadow.camera.top = 6; sun.shadow.camera.bottom = -6
  scene.add(sun)
  const rim = new THREE.DirectionalLight(0x53c7c0, 1.1)
  rim.position.set(-7, 3, -6)
  scene.add(rim)
  const rimWarm = new THREE.DirectionalLight(0xffd9a8, 0.55)
  rimWarm.position.set(-6, 2.2, 7)
  scene.add(rimWarm)
  const spot = new THREE.SpotLight(0xffffff, 60, 30, 0.7, 0.55)
  spot.position.set(0, 9, 0)
  spot.castShadow = true
  spot.shadow.mapSize.set(2048, 2048)
  spot.shadow.radius = 6
  scene.add(spot)
  // 影棚柔光箱（仅作反射高光来源，车漆/玻璃反射出展厅条形高光）
  const softboxMat = new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide })
  for (const [x, y, z, ry] of [[0, 6.5, -5, 0], [-7, 4, 0, Math.PI / 2], [7, 4, 0, -Math.PI / 2]] as const) {
    const box = new THREE.Mesh(new THREE.PlaneGeometry(9, 1.6), softboxMat)
    box.position.set(x, y, z)
    box.rotation.y = ry
    box.rotation.x = y > 6 ? 0.9 : 0
    box.visible = false
    scene.add(box)
  }
  // 地面：路面板（μ 联动）+ 网格 + 车道线
  roadMat = new THREE.MeshPhysicalMaterial({
    color: 0x23272c, roughness: 0.85, metalness: 0.05,
    clearcoat: 0.7, clearcoatRoughness: 0.25, envMapIntensity: 1.1,
    emissive: 0x35d07f, emissiveIntensity: 0,
  })
  const road = new THREE.Mesh(new THREE.PlaneGeometry(9.2, 3.8), roadMat)
  road.rotation.x = -Math.PI / 2
  road.position.y = 0.001
  road.receiveShadow = true
  scene.add(road)
  const lineMat = new THREE.MeshBasicMaterial({ color: 0xd8dee2 })
  for (let i = -3; i <= 3; i++) {
    const dash = new THREE.Mesh(new THREE.PlaneGeometry(0.7, 0.09), lineMat)
    dash.rotation.x = -Math.PI / 2
    dash.position.set(i * 1.25, 0.004, 0)
    scene.add(dash)
  }
  // 展厅展台：高光反射圆台 + 发光环，车身倒影感
  const platform = new THREE.Mesh(
    new THREE.CylinderGeometry(4.6, 4.75, 0.09, 72),
    new THREE.MeshPhysicalMaterial({
      color: 0x0d1013, roughness: 0.16, metalness: 0.1,
      clearcoat: 1, clearcoatRoughness: 0.08, envMapIntensity: 1.0,
    }),
  )
  platform.position.y = -0.048
  platform.receiveShadow = true
  scene.add(platform)
  const ringGlow = new THREE.Mesh(
    new THREE.TorusGeometry(4.62, 0.018, 10, 96),
    new THREE.MeshBasicMaterial({ color: 0x35d07f }),
  )
  ringGlow.rotation.x = Math.PI / 2
  ringGlow.position.y = -0.005
  scene.add(ringGlow)
  const grid = new THREE.GridHelper(18, 36, 0x232d31, 0x161d20)
  grid.position.y = -0.002
  scene.add(grid)
  buildFactoryBackground(scene) // 车辆加工厂背景
  const shadowCatcher = new THREE.Mesh(
    new THREE.PlaneGeometry(16, 16), new THREE.ShadowMaterial({ opacity: 0.38 }),
  )
  shadowCatcher.rotation.x = -Math.PI / 2
  shadowCatcher.position.y = 0.006
  shadowCatcher.receiveShadow = true
  scene.add(shadowCatcher)
  // 数值标签精灵
  labelCanvas = document.createElement('canvas')
  labelCanvas.width = 640; labelCanvas.height = 160
  labelTexture = new THREE.CanvasTexture(labelCanvas)
  labelSprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: labelTexture, transparent: true, depthTest: false }))
  labelSprite.scale.set(2.5, 0.625, 1)
  scene.add(labelSprite)
  drawLabel(props.label)
  loadModel()
  const resize = () => {
    if (!host.value || !renderer || !camera) return
    const w = host.value.clientWidth || 480
    const h = host.value.clientHeight || 300
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
  }
  resize()
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(resize)
    resizeObserver.observe(host.value)
  }
  const el = renderer.domElement
  el.addEventListener('pointerdown', e => { dragging = true; lastX = e.clientX; lastY = e.clientY; el.setPointerCapture(e.pointerId) })
  el.addEventListener('pointermove', e => {
    if (!dragging) return
    theta -= (e.clientX - lastX) * 0.008
    phi = THREE.MathUtils.clamp(phi - (e.clientY - lastY) * 0.006, 0.35, 1.45)
    lastX = e.clientX; lastY = e.clientY
  })
  const endDrag = () => { dragging = false }
  el.addEventListener('pointerup', endDrag)
  el.addEventListener('pointercancel', endDrag)
  el.addEventListener('wheel', e => {
    e.preventDefault()
    radius = THREE.MathUtils.clamp(radius + Math.sign(e.deltaY) * 0.7, 5.2, 13)
  }, { passive: false })
  raf = requestAnimationFrame(frame)
})

watch(() => props.model, () => { if (scene) loadModel() })
watch(() => props.label, text => drawLabel(text))

onBeforeUnmount(() => {
  loadToken++
  cancelAnimationFrame(raf)
  resizeObserver?.disconnect()
  if (scene) disposeObject(scene)
  labelTexture?.dispose()
  renderer?.dispose()
  renderer?.domElement.remove()
  renderer = undefined; scene = undefined; camera = undefined; carGroup = undefined
})
</script>

<template>
  <div class="preview3d" data-testid="vehicle-preview-3d" :data-highlight="highlight">
    <div ref="host" class="stage" role="img"
      :aria-label="'车辆 3D 预览' + (label ? '：' + label : '')"></div>
    <p v-if="loading && !failed" class="fallback">真实车辆模型加载中…{{ loadPct ? ' ' + loadPct + '%' : '' }}{{ label ? ' · ' + label : '' }}</p>
    <p v-else-if="failed" class="fallback">真实车辆模型加载失败，未显示替代造型{{ label ? ' · ' + label : '' }}</p>
    <p class="hint">{{ credit }} · 拖拽旋转 · 滚轮缩放 · 预览可视化，不代表已写入引擎</p>
  </div>
</template>

<style scoped>
.preview3d { position: relative; border: 1px solid var(--bench-line); border-radius: 4px; overflow: hidden;
  background: radial-gradient(120% 130% at 50% 0%, #1c262b 0%, #10161a 55%, #0b0f12 100%); }
.stage { height: 320px; }
.hint { position: absolute; left: 10px; bottom: 8px; margin: 0; font-size: 11px; color: var(--bench-muted);
  pointer-events: none; }
.fallback { position: absolute; inset: 0; display: grid; place-items: center; margin: 0;
  color: var(--bench-muted); font-size: 12.5px; padding: 16px; text-align: center; pointer-events: none; }
@media (max-width: 900px) { .stage { height: 260px; } }
</style>
