<script setup lang="ts">
/** 车辆 3D 预览：真实车辆 GLB 模型（轿车为 vinish.dev “Electric Fastback”，
 * CC BY 4.0、无品牌设计，运行时改石墨银车漆并清空虚构车牌；
 * SUV Autoware Lexus Apache-2.0，贴图无品牌字样，见 public/models 下 SOURCE.md）。
 * 车辆停在三维工厂场景里：真实汽车车间 360° 全景照片（Poly Haven “Autoshop 01”，
 * Oliksiy Yakovlyev，CC0，见 public/backgrounds/SOURCE.md）经 GroundedSkybox 投影成
 * 三维地面与厂房空间，拖动旋转时厂房随相机环绕一起转，地面为照片混凝土地面；
 * 同一张全景作环境反射，车漆/玻璃反射厂房光线。路面 μ 面与接触阴影叠在地面上。
 * 参数编辑时对应部位高亮/形变，数值标签浮在部位旁。
 * 仅为配置预览可视化，不冒充真实 CARLA 渲染或已生效参数；
 * 模型加载失败时明确降级提示，不退回程序化造型。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { loadGlbScene } from '../../../shared/glbLoader'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { GroundedSkybox } from 'three/addons/objects/GroundedSkybox.js'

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
const isSuv = computed(() => props.model.includes('patrol'))
const credit = computed(() => (isSuv.value
  ? '模型：Autoware SUV（Apache-2.0，无品牌字样）'
  : '模型：Electric Fastback by vinish.dev（CC BY 4.0，已改石墨银/空车牌）')
  + ' · 三维工厂：Autoshop 01 by Oliksiy Yakovlyev / Poly Haven（CC0 全景）')
let panoObjectUrl = ''
/** 三维工厂全景：直载 jpg，失败时回退同名 .jpg.b64 解码（远程缺图片本体时仍可显示）。
 *  全景投影为三维地面+厂房（GroundedSkybox），旋转时背景随相机一起转；
 *  同时作环境贴图，车辆反射厂房光线。加载失败保留影棚环境与深色底，不退回积木场景。 */
function applyPanorama(tex: THREE.Texture) {
  if (!scene || !renderer) { tex.dispose(); return }
  tex.mapping = THREE.EquirectangularReflectionMapping
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy())
  const pmrem = new THREE.PMREMGenerator(renderer)
  const env = pmrem.fromEquirectangular(tex).texture
  pmrem.dispose()
  scene.environment?.dispose()
  scene.environment = env
  scene.environmentIntensity = 0.78
  // GroundedSkybox 的 height 是拍摄全景的相机离地高度，投影地面位于
  // 对象中心下方 height 处；中心必须抬高 height，照片地面才与车辆 y=0 平面重合。
  // 此前中心放在 y=0.01，照片地面实际在 y=-2.39，侧面低角度看车辆悬空 2.39m。
  const panoHeight = 2.4
  const sky = new GroundedSkybox(tex, panoHeight, 36)
  sky.position.y = panoHeight
  sky.rotation.y = 0.6
  ;(sky.material as THREE.MeshBasicMaterial).color.setScalar(0.94)
  scene.add(sky)
}
function loadFactoryPanorama() {
  const direct = '/backgrounds/factory-panorama.jpg'
  new THREE.TextureLoader().load(direct, applyPanorama, undefined, () => {
    fetch(direct + '.b64').then(r => (r.ok ? r.text() : Promise.reject(new Error('pano'))))
      .then(text => {
        const bin = atob(text.trim())
        const bytes = new Uint8Array(bin.length)
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
        panoObjectUrl = URL.createObjectURL(new Blob([bytes], { type: 'image/jpeg' }))
        new THREE.TextureLoader().load(panoObjectUrl, applyPanorama, undefined, () => {})
      }).catch(() => { /* 全景缺失时保留影棚环境与深色渐变底 */ })
  })
}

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
/** 相机贴近人眼高度的低角度 3/4 视角：phi 1.36 时机位高约 1.45m，
 *  车占画面主体、轮胎落点与全景地面透视对齐，不再高空俯瞰显悬浮。 */
let phi = 1.36
let radius = 7.0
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
    if (/^Wheel(Front|Rear)[LR]$/.test(obj.name) || /^Wheel_[FR][LR]$/.test(obj.name) || /^wheel-rim-/.test(obj.name)) wheelRoots.push(obj)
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
      const materialName = m.name || ''
      // 车牌只保留空白牌面，不显示上游虚构号码，也不引入任何品牌标识。
      if (materialName === 'Plate') {
        c.map = null
        c.color.setHex(0xe8ecef)
        c.roughness = 0.45
        c.metalness = 0
        c.needsUpdate = true
        return c
      }
      // 展厅级车漆：物理清漆层 + 环境反射，赛车游戏展厅质感。
      // 轿车默认石墨银；必须移除原色贴图，避免颜色相乘后仍残留原车漆色。
      if (/Paint/.test(`${obj.name} ${materialName}`) || obj.name === 'licensed-suv-body-mesh') {
        const phys = new THREE.MeshPhysicalMaterial({
          color: suv ? c.color?.clone() : new THREE.Color(0x7e8894),
          map: suv ? c.map ?? null : null,
          normalMap: c.normalMap ?? null, roughnessMap: c.roughnessMap ?? null,
          metalnessMap: c.metalnessMap ?? null, emissiveMap: c.emissiveMap ?? null,
          emissive: c.emissive?.clone(), emissiveIntensity: c.emissiveIntensity,
          transparent: c.transparent, opacity: c.opacity, side: c.side,
        })
        phys.clearcoat = 1
        phys.clearcoatRoughness = 0.035
        phys.metalness = suv ? Math.min(c.metalness ?? 0.2, 0.35) : 0.48
        phys.roughness = suv ? 0.32 : 0.24
        phys.envMapIntensity = 1.55
        phys.specularIntensity = 1.1
        return phys
      }
      if ('envMapIntensity' in c) c.envMapIntensity = 1.2
      if (c.map && renderer) c.map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy())
      if (/Glass|Window/.test(`${obj.name} ${materialName}`)) {
        c.roughness = 0.035
        c.metalness = Math.max(c.metalness ?? 0, 0.08)
        c.envMapIntensity = 2.0
      }
      if (/Headlight|Taillight|Brakelight|Signallight|LED|Projector|Lamp_Amber/.test(`${obj.name} ${materialName}`)) {
        c.emissiveIntensity = Math.max(c.emissiveIntensity ?? 1, 1.7)
        c.envMapIntensity = Math.max(c.envMapIntensity ?? 1, 1.6)
      }
      if (/Chrome|Alloy|Mirror|Steel/.test(materialName)) c.envMapIntensity = Math.max(c.envMapIntensity ?? 1, 1.65)
      return c
    })
    mesh.material = Array.isArray(mesh.material) ? cloned : cloned[0]
    const inWheel = wheelSet.has(obj)
    cloned.forEach(m => {
      const entry = matEntry(m)
      if (!entry) return
      const name = `${obj.name} ${m.name || ''}`
      if (/(Brake|Disc|Pad|Caliper)/.test(name)) brakeMats.push(entry)
      else if (inWheel) tireMats.push(entry)
      else if (obj.name === 'Engine') engineMats.push(entry)
      else if (/Paint/.test(name) || obj.name === 'licensed-suv-body-mesh') bodyMats.push(entry)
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
  applyState()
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

function applyState() {
  const strength = 0.45 + 0.75 * Math.min(1, Math.max(0, props.values.highlightStrength ?? 0.6))
  // 高亮强度固定，不做呼吸/脉冲动画，避免车辆与标签看起来持续漂浮。
  const pulse = 0.85 * strength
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
    cgMarker.scale.setScalar(1)
  }
  const b = base()
  const compressionRatio = THREE.MathUtils.clamp((current.mass - 1100) / 2600, 0, 1)
  // 几何预览防变形：车身与车轮同比例同步缩放（轴距↔车长、轮距↔车宽），
  // 轮子始终留在轮拱内；每轴预览缩放封顶 ±15%，超出只改标签数值不再拉模型。
  // 质心高度只移动质心标记（上方 cgMarker），不参与车身缩放。
  const capRatio = (v: number) => THREE.MathUtils.clamp(v, 0.85, 1.15)
  // 轴距与车长取平均比例，避免两项同向变化时双重拉伸；车轮与车身共用同一比例。
  const scaleX = capRatio(((current.wheelbase / Math.max(baseWheelbase, 0.1)) + (current.length / b.length)) / 2)
  const scaleZ = capRatio(((current.track / Math.max(baseTrack, 0.1)) + (current.width / b.width)) / 2)
  const scaleY = capRatio(current.height / b.height)
  if (bodyGroup) {
    bodyGroup.scale.set(scaleX, scaleY, scaleZ)
    // 质量下沉只由当前参数决定并固定到位，不叠加上下浮动/弹跳。
    bodyGroup.position.y = -compressionRatio * 0.085
  }
  wheelPivots.forEach((w, i) => {
    w.pivot.position.set(
      w.base.x * scaleX,
      w.base.y,
      w.base.z * scaleZ,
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
    roadMat.opacity = hl === 'road' ? 0.8 : 0.26
  }
  if (labelSprite) {
    labelSprite.visible = !!props.label
    labelSprite.position.copy(anchorFor(hl))
  }
}

function frame() {
  raf = requestAnimationFrame(frame)
  const goal = targets()
  // 参数直接到位，不做逐帧追赶；相机也不自动旋转。
  // 只有用户拖动时 theta/phi 才变化，松手后停在原地，无惯性与自动回正。
  for (const key of Object.keys(current) as (keyof typeof current)[]) {
    current[key] = goal[key]
  }
  if (camera) {
    camera.position.set(
      radius * Math.sin(phi) * Math.cos(theta),
      radius * Math.cos(phi),
      radius * Math.sin(phi) * Math.sin(theta),
    )
    camera.lookAt(0, 0.45, 0)
  }
  applyState()
  if (renderer && scene && camera) renderer.render(scene, camera)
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
  renderer.toneMappingExposure = 1.08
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
  scene.environmentIntensity = 0.72
  camera = new THREE.PerspectiveCamera(34, 1.6, 0.1, 80)
  scene.add(new THREE.HemisphereLight(0xdfeaf2, 0x3a3f38, 0.95))
  const sun = new THREE.DirectionalLight(0xffffff, 2.25)
  sun.position.set(6, 9, 4)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  sun.shadow.camera.left = -6; sun.shadow.camera.right = 6
  sun.shadow.camera.top = 6; sun.shadow.camera.bottom = -6
  scene.add(sun)
  const rim = new THREE.DirectionalLight(0x53c7c0, 1.25)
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
  // 混凝土地面承接盘：与全景照片地面同色调的大圆盘，边缘羽化融入厂房地面。
  // 轮胎落在真实几何平面（y≈0）上，任意旋转角度都接地，不依赖全景投影对齐。
  const concreteCanvas = document.createElement('canvas')
  concreteCanvas.width = 512; concreteCanvas.height = 512
  const cctx = concreteCanvas.getContext('2d')
  if (cctx) {
    cctx.fillStyle = '#8d8474'
    cctx.fillRect(0, 0, 512, 512)
    // 确定性噪点模拟混凝土骨料与污渍，避免纯色塑料感
    let seed = 1234567
    const rand = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff }
    for (let i = 0; i < 9000; i++) {
      const v = 140 + Math.floor(rand() * 70)
      cctx.fillStyle = `rgba(${v},${v - 6},${v - 18},${0.12 + rand() * 0.2})`
      cctx.fillRect(rand() * 512, rand() * 512, 1 + rand() * 2.5, 1 + rand() * 2.5)
    }
    for (let i = 0; i < 26; i++) {
      const x = rand() * 512, y = rand() * 512, r = 24 + rand() * 80
      const stain = cctx.createRadialGradient(x, y, 0, x, y, r)
      stain.addColorStop(0, `rgba(88,82,72,${0.05 + rand() * 0.08})`)
      stain.addColorStop(1, 'rgba(88,82,72,0)')
      cctx.fillStyle = stain
      cctx.beginPath(); cctx.arc(x, y, r, 0, Math.PI * 2); cctx.fill()
    }
    // 伸缩缝
    cctx.strokeStyle = 'rgba(70,66,60,0.34)'
    cctx.lineWidth = 2
    for (const p of [0, 256, 512]) {
      cctx.beginPath(); cctx.moveTo(p, 0); cctx.lineTo(p, 512); cctx.stroke()
      cctx.beginPath(); cctx.moveTo(0, p); cctx.lineTo(512, p); cctx.stroke()
    }
  }
  const concreteTex = new THREE.CanvasTexture(concreteCanvas)
  concreteTex.wrapS = concreteTex.wrapT = THREE.RepeatWrapping
  concreteTex.repeat.set(5, 5)
  concreteTex.colorSpace = THREE.SRGBColorSpace
  concreteTex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy())
  const featherCanvas = document.createElement('canvas')
  featherCanvas.width = 256; featherCanvas.height = 256
  const gctx = featherCanvas.getContext('2d')
  if (gctx) {
    const fg = gctx.createRadialGradient(128, 128, 52, 128, 128, 128)
    fg.addColorStop(0, '#ffffff'); fg.addColorStop(0.62, '#ffffff')
    fg.addColorStop(0.85, '#8a8a8a'); fg.addColorStop(1, '#000000')
    gctx.fillStyle = fg
    gctx.fillRect(0, 0, 256, 256)
  }
  const groundDisc = new THREE.Mesh(
    new THREE.CircleGeometry(13, 96),
    new THREE.MeshStandardMaterial({
      map: concreteTex, color: 0xb8b0a2, alphaMap: new THREE.CanvasTexture(featherCanvas),
      transparent: true, depthWrite: false,
      roughness: 0.96, metalness: 0, envMapIntensity: 0.35,
    }),
  )
  groundDisc.rotation.x = -Math.PI / 2
  groundDisc.position.y = -0.002
  groundDisc.receiveShadow = true
  groundDisc.renderOrder = 0
  scene.add(groundDisc)
  // 地面衔接三维工厂：半透明路面板（μ 联动变色，透出全景混凝土地面）+ 接触阴影
  roadMat = new THREE.MeshPhysicalMaterial({
    color: 0x23272c, roughness: 0.85, metalness: 0.05,
    clearcoat: 0.7, clearcoatRoughness: 0.25, envMapIntensity: 1.1,
    emissive: 0x35d07f, emissiveIntensity: 0,
    transparent: true, opacity: 0.38, depthWrite: false,
  })
  // 路面板边缘羽化，与照片地面融为一体（μ 变色仍可见，无硬边矩形）
  const fadeCanvas = document.createElement('canvas')
  fadeCanvas.width = 256; fadeCanvas.height = 128
  const fctx = fadeCanvas.getContext('2d')
  if (fctx) {
    const fg = fctx.createRadialGradient(128, 64, 20, 128, 64, 128)
    fg.addColorStop(0, '#ffffff'); fg.addColorStop(0.72, '#9a9a9a'); fg.addColorStop(1, '#000000')
    fctx.fillStyle = fg
    fctx.save(); fctx.translate(128, 64); fctx.scale(1, 0.5); fctx.translate(-128, -64)
    fctx.beginPath(); fctx.arc(128, 64, 128, 0, Math.PI * 2); fctx.fill(); fctx.restore()
  }
  roadMat.alphaMap = new THREE.CanvasTexture(fadeCanvas)
  const road = new THREE.Mesh(new THREE.PlaneGeometry(7.6, 3.1), roadMat)
  road.rotation.x = -Math.PI / 2
  road.position.y = 0.001
  road.renderOrder = 1
  road.receiveShadow = true
  scene.add(road)
  // 椭圆接触阴影：车辆与工厂地面落点衔接，避免悬浮贴图感
  const shadowCanvas = document.createElement('canvas')
  shadowCanvas.width = 256; shadowCanvas.height = 128
  const sctx = shadowCanvas.getContext('2d')
  if (sctx) {
    const grad = sctx.createRadialGradient(128, 64, 8, 128, 64, 126)
    grad.addColorStop(0, 'rgba(0,0,0,0.9)')
    grad.addColorStop(0.62, 'rgba(0,0,0,0.6)')
    grad.addColorStop(1, 'rgba(0,0,0,0)')
    sctx.fillStyle = grad
    sctx.save(); sctx.translate(128, 64); sctx.scale(1, 0.5); sctx.translate(-128, -64)
    sctx.beginPath(); sctx.arc(128, 64, 126, 0, Math.PI * 2); sctx.fill(); sctx.restore()
  }
  const contactShadow = new THREE.Mesh(
    new THREE.PlaneGeometry(6.1, 2.95),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(shadowCanvas), transparent: true, depthWrite: false }),
  )
  contactShadow.rotation.x = -Math.PI / 2
  contactShadow.position.y = 0.004
  contactShadow.renderOrder = 2
  scene.add(contactShadow)
  const shadowCatcher = new THREE.Mesh(
    new THREE.PlaneGeometry(16, 16), new THREE.ShadowMaterial({ opacity: 0.52 }),
  )
  shadowCatcher.rotation.x = -Math.PI / 2
  shadowCatcher.position.y = 0.006
  shadowCatcher.renderOrder = 3
  shadowCatcher.receiveShadow = true
  scene.add(shadowCatcher)
  // 数值标签精灵
  labelCanvas = document.createElement('canvas')
  labelCanvas.width = 640; labelCanvas.height = 160
  labelTexture = new THREE.CanvasTexture(labelCanvas)
  labelSprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: labelTexture, transparent: true, depthTest: false }))
  labelSprite.scale.set(1.9, 0.475, 1)
  scene.add(labelSprite)
  drawLabel(props.label)
  loadFactoryPanorama() // 三维工厂全景（地面投影+厂房空间，旋转跟随）
  loadModel()
  const resize = () => {
    if (!host.value || !renderer || !camera) return
    const w = host.value.clientWidth || 480
    const h = host.value.clientHeight || 300
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    // 预览区放大后接近方形：按宽高比放宽垂直视角，保证整车与工厂背景完整入画不裁切
    camera.fov = camera.aspect >= 1.4 ? 34 : camera.aspect >= 1.1 ? 43 : 52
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
    // 俯角限制：最高约 30° 俯瞰、最低机位约 1.05m，避免贴地平视暴露全景投影弯曲
    phi = THREE.MathUtils.clamp(phi - (e.clientY - lastY) * 0.006, 1.05, 1.42)
    lastX = e.clientX; lastY = e.clientY
  })
  const endDrag = () => { dragging = false }
  el.addEventListener('pointerup', endDrag)
  el.addEventListener('pointercancel', endDrag)
  el.addEventListener('wheel', e => {
    e.preventDefault()
    radius = THREE.MathUtils.clamp(radius + Math.sign(e.deltaY) * 0.7, 4.8, 10.5)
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
  if (panoObjectUrl) URL.revokeObjectURL(panoObjectUrl)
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
.preview3d { position: relative; border-radius: 14px; overflow: hidden;
  background: radial-gradient(120% 130% at 50% 0%, #1c262b 0%, #10161a 55%, #0b0f12 100%); }
.stage { position: relative; height: 320px; }
.hint { position: absolute; left: 10px; bottom: 8px; margin: 0; font-size: 11px; color: #c7d2d6;
  text-shadow: 0 1px 6px rgba(0,0,0,0.85); pointer-events: none; }
.fallback { position: absolute; inset: 0; display: grid; place-items: center; margin: 0;
  color: var(--bench-muted); font-size: 12.5px; padding: 16px; text-align: center; pointer-events: none; }
@media (max-width: 900px) { .stage { height: 260px; } }
</style>
