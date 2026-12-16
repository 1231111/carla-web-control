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
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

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
const hoodOpen = ref(false)
const isSuv = computed(() => props.model.includes('patrol'))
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
let hoodPivot: THREE.Group | undefined
let hoodTrimGroup: THREE.Group | undefined
/** 合盖/开盖双网格状态：合盖恢复原车身三角面（严丝合缝、无黑框轮廓），
 *  开盖瞬间切到切口网格 + 独立平滑盖板。独立盖板剖面再准也只是近似，
 *  合盖时露出密封条/裙边/色差就会像盖子没盖严，故合盖不用它。 */
interface HoodMeshSwap {
  geometry: THREE.BufferGeometry
  closedIndex: THREE.BufferAttribute | null
  closedGroups: { start: number; count: number; materialIndex?: number }[]
  openIndex: THREE.BufferAttribute | null
  openGroups: { start: number; count: number; materialIndex?: number }[]
}
let hoodMeshSwaps: HoodMeshSwap[] = []
let hoodSwapOpen = false
function setHoodSwap(open: boolean) {
  if (open === hoodSwapOpen) return
  hoodSwapOpen = open
  for (const swap of hoodMeshSwaps) {
    swap.geometry.setIndex(open ? swap.openIndex : swap.closedIndex)
    swap.geometry.clearGroups()
    for (const g of open ? swap.openGroups : swap.closedGroups) {
      swap.geometry.addGroup(g.start, g.count, g.materialIndex)
    }
    swap.geometry.computeBoundingBox()
    swap.geometry.computeBoundingSphere()
  }
}
let powertrainGroup: THREE.Group | undefined
let powertrainMats: MatEntry[] = []
let hoodHinge = new THREE.Vector3()
let hoodBayDims: { hingeX: number; frontX: number; midHalf: number; topY: number } | undefined
interface HoodStrut { outer: THREE.Mesh; piston: THREE.Mesh; bodyAnchor: THREE.Vector3; hoodAnchor: THREE.Vector3 }
let hoodStruts: HoodStrut[] = []
let bayLight: THREE.PointLight | undefined
let hoodProgress = 0
let hoodFrom = 0
let hoodTarget = 0
let hoodAnimStart = 0
const HOOD_OPEN_ANGLE = 0.66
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


/** 两台 GLB 均无独立引擎盖/动力舱节点。盖板不再按三角面质心粗暴分离：
 *  先定义平滑闭合的盖板轮廓（俯视圆角梯形），轮廓内原模型面移除形成舱口，
 *  盖板用按实测顶面剖面生成的独立平滑网格覆盖，边缘是干净曲线而非锯齿。
 *  舱口再加橡胶密封条与宽翻边
 *  遮住内层结构切口；盖板带内衬、裙边、铰链与双段气弹簧撑杆。
 *  舱内动力总成为补建几何（电驱/发动机及周边件），仅作配置预览。 */
function extractHood(modelScene: THREE.Group) {
  if (!carGroup || !bodyGroup) return false
  hoodMeshSwaps = []
  hoodSwapOpen = false
  hoodTrimGroup = new THREE.Group()
  hoodTrimGroup.visible = false
  bodyGroup.add(hoodTrimGroup)
  const b = base()
  const suv = isSuv.value
  // 盖板范围按模型实测顶面剖面定：后缘在风挡根部，前缘止于灯带/格栅之前，
  // 两侧止于翼子板折线内侧，避免把 A 柱与翼子板顶面一并掀起。
  const hingeX = suv ? 1.08 : 0.98
  const frontX = suv ? 2.34 : 2.18
  const rearHalf = suv ? 0.70 : 0.64
  const midHalf = suv ? 0.74 : 0.68
  const frontHalf = suv ? 0.58 : 0.52
  const hinge = new THREE.Vector3(hingeX, suv ? 1.10 : 0.96, 0)
  hoodHinge = hinge.clone()
  // 车顶面中心线高度剖面（实测采样），横向按抛物线落差；供裙边/内衬/密封条贴合。
  const profilePts: [number, number][] = suv
    ? [[1.08, 1.09], [1.4, 1.085], [1.8, 1.045], [2.2, 0.945], [2.34, 0.885]]
    : [[0.98, 0.975], [1.2, 0.968], [1.6, 0.900], [2.0, 0.815], [2.18, 0.755]]
  const halfAt = (x: number) => {
    const t = THREE.MathUtils.clamp((x - hingeX) / (frontX - hingeX), 0, 1)
    const smooth = (u: number) => u * u * (3 - 2 * u)
    return t < 0.45
      ? THREE.MathUtils.lerp(rearHalf, midHalf, smooth(t / 0.45))
      : THREE.MathUtils.lerp(midHalf, frontHalf, smooth((t - 0.45) / 0.55))
  }
  const profileY = (x: number, z: number) => {
    let y = profilePts[profilePts.length - 1][1]
    for (let i = 0; i < profilePts.length - 1; i++) {
      const [x0, y0] = profilePts[i]
      const [x1, y1] = profilePts[i + 1]
      if (x <= x1) { y = THREE.MathUtils.lerp(y0, y1, THREE.MathUtils.clamp((x - x0) / (x1 - x0), 0, 1)); break }
    }
    const ratio = Math.min(Math.abs(z) / Math.max(halfAt(x), 0.01), 1)
    return y - (suv ? 0.016 : 0.028) * ratio * ratio
  }
  hoodBayDims = { hingeX, frontX, midHalf, topY: profileY((hingeX + frontX) / 2, 0) - 0.02 }
  // 平滑盖板轮廓：控制点经闭合 Catmull-Rom 采样，凸性足够半平面裁切。
  const midX = (hingeX + frontX) / 2
  const outline: THREE.Vector2[] = []
  for (let i = 0; i <= 18; i++) {
    const x = THREE.MathUtils.lerp(hingeX, frontX, i / 18)
    outline.push(new THREE.Vector2(x, -halfAt(x)))
  }
  outline.push(new THREE.Vector2(frontX + 0.030, -frontHalf * 0.55))
  outline.push(new THREE.Vector2(frontX + 0.045, 0))
  outline.push(new THREE.Vector2(frontX + 0.030, frontHalf * 0.55))
  for (let i = 18; i >= 0; i--) {
    const x = THREE.MathUtils.lerp(hingeX, frontX, i / 18)
    outline.push(new THREE.Vector2(x, halfAt(x)))
  }
  outline.push(new THREE.Vector2(hingeX - 0.030, rearHalf * 0.55))
  outline.push(new THREE.Vector2(hingeX - 0.045, 0))
  outline.push(new THREE.Vector2(hingeX - 0.030, -rearHalf * 0.55))
  const centroid = new THREE.Vector2(midX, 0)
  const carInverse = new THREE.Matrix4().copy(carGroup.matrixWorld).invert()
  let hoodMaterial: THREE.Material | undefined
  const floorY = suv ? 0.62 : 0.50
  const meshes: THREE.Mesh[] = []
  modelScene.traverse(obj => { if ((obj as THREE.Mesh).isMesh) meshes.push(obj as THREE.Mesh) })
  // 原车漆顶面采样：盖板曲面按真实顶点高度重建，减小开盖切换时的形变跳变。
  const paintSamples: number[] = []
  const seenGeometries = new Set<THREE.BufferGeometry>()

  for (const mesh of meshes) {
    if (seenGeometries.has(mesh.geometry)) mesh.geometry = mesh.geometry.clone()
    seenGeometries.add(mesh.geometry)
    const geometry = mesh.geometry
    const pos = geometry.getAttribute('position')
    const nor = geometry.getAttribute('normal')
    if (!pos) continue
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    const matNames = mats.map(m => m.name || '').join(' ')
    const isPaint = mesh.name === 'licensed-suv-body-mesh' || /Paint/.test(matNames)
    // 只切漆面与舱内结构层；玻璃、灯具、格栅、内饰不参与，避免误切。
    const removable = isPaint || /Gap|Arch|Under|Seal|Plastic|Piano|Dark|Chassis|Trim/.test(matNames)
    if (!removable) continue
    const toCar = new THREE.Matrix4().multiplyMatrices(carInverse, mesh.matrixWorld)
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(toCar)
    // 预变换全部顶点到车身坐标，后续只对相交三角面做对象级裁切。
    const carPos = new Float32Array(pos.count * 3)
    const carNor = new Float32Array(pos.count * 3)
    const tmpV = new THREE.Vector3()
    const tmpN = new THREE.Vector3()
    for (let i = 0; i < pos.count; i++) {
      tmpV.fromBufferAttribute(pos, i).applyMatrix4(toCar)
      carPos.set([tmpV.x, tmpV.y, tmpV.z], i * 3)
      if (nor) {
        tmpN.fromBufferAttribute(nor, i).applyMatrix3(normalMatrix).normalize()
        carNor.set([tmpN.x, tmpN.y, tmpN.z], i * 3)
      } else carNor.set([0, 1, 0], i * 3)
    }
    if (isPaint && !hoodMaterial) hoodMaterial = mats[0].clone()
    if (isPaint) {
      for (let i = 0; i < pos.count; i++) {
        const x = carPos[i * 3], y = carPos[i * 3 + 1], z = carPos[i * 3 + 2]
        if (x < hingeX - 0.06 || x > frontX + 0.06 || Math.abs(z) > 0.95) continue
        if (carNor[i * 3 + 1] < 0.25) continue
        if (Math.abs(y - profileY(THREE.MathUtils.clamp(x, hingeX, frontX), z)) > 0.09) continue
        paintSamples.push(x, y, z)
      }
    }
    const index = geometry.getIndex()
    const triCount = Math.floor((index ? index.count : pos.count) / 3)
    const groups = geometry.groups.length
      ? geometry.groups
      : [{ start: 0, count: triCount * 3, materialIndex: 0 }]
    const triMaterial = new Int32Array(triCount)
    for (const g of groups) {
      const start = Math.floor(g.start / 3)
      const end = Math.min(triCount, Math.floor((g.start + g.count) / 3))
      for (let t = start; t < end; t++) triMaterial[t] = g.materialIndex ?? 0
    }
    const keptByMaterial = new Map<number, number[]>()
    const keptFor = (mi: number) => {
      let arr = keptByMaterial.get(mi)
      if (!arr) { arr = []; keptByMaterial.set(mi, arr) }
      return arr
    }
    let changed = false
    for (let t = 0; t < triCount; t++) {
      const ids = [0, 1, 2].map(k => index ? index.getX(t * 3 + k) : t * 3 + k)
      const cx = (carPos[ids[0] * 3] + carPos[ids[1] * 3] + carPos[ids[2] * 3]) / 3
      const cy = (carPos[ids[0] * 3 + 1] + carPos[ids[1] * 3 + 1] + carPos[ids[2] * 3 + 1]) / 3
      const cz = (carPos[ids[0] * 3 + 2] + carPos[ids[1] * 3 + 2] + carPos[ids[2] * 3 + 2]) / 3
      const ny = (carNor[ids[0] * 3 + 1] + carNor[ids[1] * 3 + 1] + carNor[ids[2] * 3 + 1]) / 3
      const eligible = cx > hingeX - 0.08 && cx < frontX + 0.12 && Math.abs(cz) < 0.90
        && cy > floorY && (isPaint ? ny > 0.10 : ny > -0.20 && cy > floorY + 0.06)
      if (!eligible) { keptFor(triMaterial[t]).push(...ids); continue }
      // 舱口开孔：轮廓内及跨轮廓的三角面整面移除，缺口由密封条与宽翻边覆盖；
      // 盖板本身是独立平滑网格（见下），边缘不依赖原模型三角面形状。
      const insidePoint = (x: number, z: number) =>
        x >= hingeX - 0.02 && x <= frontX + 0.02 && Math.abs(z) <= halfAt(THREE.MathUtils.clamp(x, hingeX, frontX))
      const anyInside = ids.some(id => insidePoint(carPos[id * 3], carPos[id * 3 + 2]))
      if (anyInside || insidePoint(cx, cz)) { changed = true; continue }
      keptFor(triMaterial[t]).push(...ids)
    }
    if (!changed) continue
    const closedIndex = geometry.getIndex()
    const closedGroups = geometry.groups.map(g => ({ ...g }))
    const allIndices: number[] = []
    geometry.clearGroups()
    for (const [mi, arr] of [...keptByMaterial.entries()].sort((a, b) => a[0] - b[0])) {
      if (!arr.length) continue
      geometry.addGroup(allIndices.length, arr.length, mi)
      allIndices.push(...arr)
    }
    geometry.setIndex(allIndices)
    geometry.computeBoundingBox()
    geometry.computeBoundingSphere()
    hoodMeshSwaps.push({
      geometry, closedIndex, closedGroups,
      openIndex: geometry.getIndex(),
      openGroups: geometry.groups.map(g => ({ ...g })),
    })
  }
  if (!hoodMaterial) return false
  // 初始合盖：恢复原车身网格，独立盖板与舱口饰件全部隐藏。
  hoodSwapOpen = true
  setHoodSwap(false)
  // 采样高度场：0.05m 网格取格内最高漆面点，邻域反距离加权插值；
  // 无采样处回退解析剖面。盖板/裙边/密封条统一用它贴合真实顶面。
  const cell = 0.05
  const heightCells = new Map<string, number>()
  for (let i = 0; i < paintSamples.length; i += 3) {
    const key = `${Math.round(paintSamples[i] / cell)},${Math.round(paintSamples[i + 2] / cell)}`
    const prev = heightCells.get(key)
    if (prev === undefined || paintSamples[i + 1] > prev) heightCells.set(key, paintSamples[i + 1])
  }
  const surfaceY = (x: number, z: number) => {
    const cx = Math.round(x / cell), cz = Math.round(z / cell)
    let sum = 0, weight = 0
    for (let dx = -2; dx <= 2; dx++) {
      for (let dz = -2; dz <= 2; dz++) {
        const v = heightCells.get(`${cx + dx},${cz + dz}`)
        if (v === undefined) continue
        const d2 = (cx + dx - x / cell) ** 2 + (cz + dz - z / cell) ** 2
        const w = 1 / (0.25 + d2)
        sum += v * w; weight += w
      }
    }
    return weight > 0 ? sum / weight : profileY(x, z)
  }

  hoodPivot = new THREE.Group()
  hoodPivot.visible = false
  hoodPivot.position.copy(hinge)
  // 独立盖板网格：按实测顶面剖面生成的平滑曲面，轮廓为圆角梯形，
  // 合盖时覆盖舱口与车身齐平，开盖时边缘干净利落。
  const hoodGeometry = new THREE.BufferGeometry()
  {
    const segX = 44
    const segZ = 26
    const positions: number[] = []
    const uvs: number[] = []
    const indices: number[] = []
    for (let i = 0; i <= segX; i++) {
      const x = THREE.MathUtils.lerp(hingeX, frontX, i / segX)
      for (let j = 0; j <= segZ; j++) {
        const frac = j / segZ * 2 - 1
        const z = frac * halfAt(x) * 0.995
        positions.push(x - hinge.x, surfaceY(x, z) + 0.0015 - hinge.y, z)
        uvs.push(i / segX, j / segZ)
      }
    }
    for (let i = 0; i < segX; i++) {
      for (let j = 0; j < segZ; j++) {
        const a = i * (segZ + 1) + j
        const c = a + segZ + 1
        indices.push(a, c, a + 1, c, c + 1, a + 1)
      }
    }
    hoodGeometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
    hoodGeometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2))
    hoodGeometry.setIndex(indices)
    hoodGeometry.computeVertexNormals()
  }
  const paint = hoodMaterial as THREE.MeshStandardMaterial
  paint.side = THREE.FrontSide
  // 生成网格的 UV 与原模型无关，贴图只会造成盖板与车身色差/斑驳，全部去掉，
  // 只保留与车身一致的漆面颜色、清漆与粗糙度参数。
  paint.map = null; paint.normalMap = null; paint.roughnessMap = null
  paint.metalnessMap = null; paint.emissiveMap = null
  paint.needsUpdate = true
  const hood = new THREE.Mesh(hoodGeometry, paint)
  hood.castShadow = true
  hood.receiveShadow = true
  hoodPivot.add(hood)

  // 盖板裙边：沿平滑轮廓下折 5cm，遮住盖板薄边，开盖后是完整板件厚度。
  const skirtMat = new THREE.MeshStandardMaterial({
    color: paint.color.clone().multiplyScalar(0.55), roughness: 0.62, metalness: 0.35, side: THREE.DoubleSide,
  })
  const skirtPos: number[] = []
  const skirtIdx: number[] = []
  outline.forEach((p, i) => {
    const inward = new THREE.Vector2(centroid.x - p.x, centroid.y - p.y).normalize()
    const topY = surfaceY(p.x, p.y) + 0.0005
    skirtPos.push(p.x - hinge.x, topY - hinge.y, p.y)
    skirtPos.push(p.x + inward.x * 0.018 - hinge.x, topY - 0.050 - hinge.y, p.y + inward.y * 0.018)
    const a = i * 2
    const c = ((i + 1) % outline.length) * 2
    skirtIdx.push(a, c, a + 1, c, c + 1, a + 1)
  })
  const skirtGeo = new THREE.BufferGeometry()
  skirtGeo.setAttribute('position', new THREE.Float32BufferAttribute(skirtPos, 3))
  skirtGeo.setIndex(skirtIdx)
  skirtGeo.computeVertexNormals()
  const skirt = new THREE.Mesh(skirtGeo, skirtMat)
  skirt.castShadow = true
  hoodPivot.add(skirt)

  // 内衬：贴合盖板下表面的隔音毡面 + 纵向加强筋 + 周边骨架框。
  const linerGeo = new THREE.PlaneGeometry(frontX - hingeX - 0.04, midHalf * 2 - 0.05, 36, 24)
  linerGeo.rotateX(-Math.PI / 2)
  const linerPos = linerGeo.getAttribute('position')
  for (let i = 0; i < linerPos.count; i++) {
    const lx = linerPos.getX(i) + midX
    const lz = linerPos.getZ(i) * (halfAt(lx) / midHalf) * 0.94
    linerPos.setXYZ(i, lx - hinge.x, surfaceY(lx, lz) - 0.055 - hinge.y, lz)
  }
  linerGeo.computeVertexNormals()
  const liner = new THREE.Mesh(linerGeo, new THREE.MeshStandardMaterial({
    color: 0x4b5359, roughness: 0.96, metalness: 0.02, side: THREE.DoubleSide,
  }))
  hoodPivot.add(liner)
  // 舱口密封条与翻边（固定在车身）：开盖后舱口一圈干净利落，合盖即盖板缝。
  const sealPts = outline.map(p => new THREE.Vector3(p.x, surfaceY(p.x, p.y) - 0.020, p.y))
  const seal = new THREE.Mesh(
    new THREE.TubeGeometry(new THREE.CatmullRomCurve3(sealPts, true), 160, 0.017, 10, true),
    new THREE.MeshStandardMaterial({ color: 0x14171a, roughness: 0.92, metalness: 0.02 }))
  seal.receiveShadow = true
  hoodTrimGroup.add(seal)
  const flangePos: number[] = []
  const flangeIdx: number[] = []
  outline.forEach((p, i) => {
    const inward = new THREE.Vector2(centroid.x - p.x, centroid.y - p.y).normalize()
    flangePos.push(p.x - inward.x * 0.040, surfaceY(p.x, p.y) - 0.010, p.y - inward.y * 0.040)
    flangePos.push(p.x + inward.x * 0.095, surfaceY(p.x, p.y) - 0.055, p.y + inward.y * 0.095)
    const a = i * 2
    const c = ((i + 1) % outline.length) * 2
    flangeIdx.push(a, a + 1, c, c, a + 1, c + 1)
  })
  const flangeGeo = new THREE.BufferGeometry()
  flangeGeo.setAttribute('position', new THREE.Float32BufferAttribute(flangePos, 3))
  flangeGeo.setIndex(flangeIdx)
  flangeGeo.computeVertexNormals()
  const flange = new THREE.Mesh(flangeGeo, new THREE.MeshStandardMaterial({
    color: 0x424b52, roughness: 0.58, metalness: 0.45, side: THREE.DoubleSide,
  }))
  flange.receiveShadow = true
  hoodTrimGroup.add(flange)

  // 铰链：车身侧支座 + 盖板侧铰链臂；气弹簧撑杆双段式，长度随开盖角伸缩。
  const steel = new THREE.MeshStandardMaterial({ color: 0x8b949c, roughness: 0.32, metalness: 0.9 })
  const darkSteel = new THREE.MeshStandardMaterial({ color: 0x2c3134, roughness: 0.45, metalness: 0.75 })
  hoodStruts = []
  for (const side of [-1, 1]) {
    const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.10, 0.05), darkSteel)
    bracket.position.set(hingeX - 0.03, hinge.y - 0.09, side * 0.47)
    hoodTrimGroup.add(bracket)
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.30, 0.022, 0.042), steel)
    arm.position.set(0.13, -0.045, side * 0.47)
    arm.rotation.z = -0.10
    hoodPivot.add(arm)
    const outerGeo = new THREE.CylinderGeometry(0.016, 0.016, 1, 12)
    outerGeo.translate(0, 0.5, 0)
    const pistonGeo = new THREE.CylinderGeometry(0.0085, 0.0085, 1, 10)
    pistonGeo.translate(0, 0.5, 0)
    const outer = new THREE.Mesh(outerGeo, darkSteel)
    const piston = new THREE.Mesh(pistonGeo, steel)
    outer.castShadow = true
    hoodTrimGroup.add(outer, piston)
    hoodStruts.push({
      outer, piston,
      bodyAnchor: new THREE.Vector3(hingeX + 0.20, hinge.y - 0.24, side * 0.58),
      hoodAnchor: new THREE.Vector3(0.58, -0.055, side * 0.56),
    })
  }
  void b
  bodyGroup.add(hoodPivot)
  return true
}

function buildPowertrainBay() {
  if (!bodyGroup || !hoodBayDims) return
  const suv = isSuv.value
  const { hingeX, frontX, midHalf } = hoodBayDims
  const x0 = hingeX + 0.05
  const x1 = frontX - 0.05
  const cx = (x0 + x1) / 2
  const bayLen = x1 - x0
  const top = hoodBayDims.topY
  const floor = suv ? 0.56 : 0.46
  const bay = new THREE.Group()
  powertrainMats = []
  const mat = (color: number, roughness = 0.55, metalness = 0.35, highlightable = false) => {
    const m = new THREE.MeshStandardMaterial({ color, roughness, metalness, envMapIntensity: 1.05 })
    if (highlightable) {
      const e = matEntry(m)
      if (e) powertrainMats.push(e)
    }
    return m
  }
  const cast = mat(0xa8b0b6, 0.38, 0.85)
  const core = mat(0xb8c0c6, 0.34, 0.88, true)
  const castDark = mat(0x565e64, 0.46, 0.8)
  const alu = mat(0xc3c9cd, 0.30, 0.9)
  const plastic = mat(0x1d2124, 0.8, 0.06)
  const plasticLight = mat(0x2e3438, 0.72, 0.08)
  const rubber = mat(0x111416, 0.94, 0.02)
  const orange = mat(0xf26419, 0.46, 0.1, true)
  const steel = mat(0x9aa3ab, 0.28, 0.92)
  const innerPaint = mat(suv ? 0x4c565e : 0x5d686f, 0.5, 0.45)
  const insulation = mat(0x23272a, 0.95, 0.02)
  const coolant = new THREE.MeshPhysicalMaterial({
    color: 0x86c9dc, roughness: 0.16, metalness: 0, transparent: true, opacity: 0.78,
  })
  const washerFluid = new THREE.MeshPhysicalMaterial({
    color: 0x3f7fbf, roughness: 0.16, metalness: 0, transparent: true, opacity: 0.8,
  })
  const add = (mesh: THREE.Mesh, x: number, y: number, z: number, rx = 0, ry = 0, rz = 0) => {
    mesh.position.set(x, y, z)
    mesh.rotation.set(rx, ry, rz)
    mesh.castShadow = false
    mesh.receiveShadow = true
    bay.add(mesh)
    return mesh
  }
  const rbox = (w: number, h: number, d: number, r: number, m: THREE.Material) =>
    new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 3, Math.min(r, Math.min(w, h, d) / 2.01)), m)
  const box = (w: number, h: number, d: number, m: THREE.Material) =>
    new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m)
  const cyl = (r: number, len: number, m: THREE.Material, axis: 'x' | 'y' | 'z' = 'y', seg = 28) => {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, seg), m)
    if (axis === 'x') mesh.rotation.z = Math.PI / 2
    if (axis === 'z') mesh.rotation.x = Math.PI / 2
    return mesh
  }
  const tube = (points: [number, number, number][], r: number, m: THREE.Material) => {
    const curve = new THREE.CatmullRomCurve3(points.map(p => new THREE.Vector3(...p)))
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 40, r, 10), m)
    mesh.castShadow = false
    mesh.receiveShadow = true
    bay.add(mesh)
    return mesh
  }
  const bolts = (x: number, y: number, z: number, radius: number, count = 6) => {
    for (let i = 0; i < count; i++) {
      const a = i / count * Math.PI * 2
      add(cyl(0.011, 0.018, steel, 'y', 6), x + Math.cos(a) * radius, y, z + Math.sin(a) * radius)
    }
  }

  // ---- 舱体结构：底盘托盘、防火墙+隔音、内翼子板、减震塔、前围与散热器 ----
  add(rbox(bayLen, 0.06, midHalf * 2 - 0.04, 0.02, innerPaint), cx, floor, 0)
  for (let i = 0; i < 5; i++) add(box(bayLen - 0.1, 0.018, 0.05, castDark), cx, floor + 0.035, -0.48 + i * 0.24)
  add(box(0.06, top - floor + 0.10, midHalf * 2 - 0.02, innerPaint), x0 + 0.02, (top + floor) / 2, 0)
  add(box(0.03, top - floor - 0.02, midHalf * 2 - 0.16, insulation), x0 + 0.065, (top + floor) / 2, 0)
  for (let i = 0; i < 4; i++) add(box(0.012, 0.03, midHalf * 2 - 0.24, plasticLight), x0 + 0.085, floor + 0.14 + i * 0.11, 0)
  // 风挡下沿集雨板（塑料盖板带排水格栅）
  add(rbox(0.26, 0.04, midHalf * 2 + 0.06, 0.015, plastic), x0 + 0.10, top + 0.035, 0)
  for (let i = 0; i < 9; i++) add(box(0.16, 0.012, 0.035, rubber), x0 + 0.10, top + 0.058, -0.52 + i * 0.13)
  for (const side of [-1, 1]) {
    // 内翼子板立面 + 上纵梁
    add(box(bayLen - 0.22, top - floor - 0.12, 0.045, innerPaint), cx - 0.06, (top + floor) / 2 - 0.03, side * (midHalf - 0.03))
    add(rbox(bayLen - 0.30, 0.045, 0.09, 0.02, innerPaint), cx - 0.08, top - 0.075, side * (midHalf - 0.055))
    // 减震塔：塔体、顶盖、中心螺母与三颗固定螺栓
    const towerX = hingeX + 0.24
    add(cyl(0.145, top - floor - 0.14, innerPaint, 'y', 28), towerX, (top + floor) / 2 - 0.05, side * 0.54)
    add(cyl(0.152, 0.030, castDark, 'y', 28), towerX, top - 0.105, side * 0.54)
    add(cyl(0.042, 0.04, rubber, 'y', 20), towerX, top - 0.075, side * 0.54)
    bolts(towerX, top - 0.085, side * 0.54, 0.105, 3)
  }
  // 前围上盖板 + 锁扣 + 散热器芯体与电子风扇
  add(rbox(0.18, 0.035, midHalf * 2 - 0.14, 0.015, plastic), x1 - 0.08, top - 0.075, 0)
  add(box(0.07, 0.05, 0.10, steel), x1 - 0.07, top - 0.085, 0)
  add(box(0.06, 0.32, 0.98, castDark), x1 - 0.12, floor + 0.19, 0)
  for (let i = 0; i < 13; i++) add(box(0.015, 0.28, 0.02, alu), x1 - 0.155, floor + 0.19, -0.44 + i * 0.073)
  const fanRing = add(new THREE.Mesh(new THREE.TorusGeometry(0.21, 0.028, 10, 36), plastic), x1 - 0.17, floor + 0.25, 0, 0, Math.PI / 2)
  void fanRing
  add(cyl(0.065, 0.07, plasticLight, 'x', 20), x1 - 0.17, floor + 0.25, 0)
  for (let i = 0; i < 7; i++) {
    const blade = box(0.015, 0.15, 0.075, plasticLight)
    const a = i / 7 * Math.PI * 2
    add(blade, x1 - 0.17, floor + 0.25 + Math.cos(a) * 0.125, Math.sin(a) * 0.125, a, 0, 0.5)
  }

  if (!suv) {
    // ---- 纯电轿车前舱：逆变器在后、电驱横置在前，周边件按真实布局排布 ----
    // 逆变器/电控箱：铝壳 + 顶部散热翅片 + 高压接口与警示标
    const invX = hingeX + 0.42
    add(rbox(0.50, 0.15, 0.78, 0.03, core), invX, top - 0.13, -0.02)
    for (let i = 0; i < 9; i++) add(box(0.42, 0.016, 0.034, alu), invX, top - 0.048, -0.32 + i * 0.075)
    bolts(invX, top - 0.052, -0.02, 0.30, 4)
    add(box(0.10, 0.010, 0.10, mat(0xf2c230, 0.6, 0.05)), invX - 0.12, top - 0.032, 0.24)
    for (const dz of [-0.24, 0.02, 0.28]) add(cyl(0.038, 0.09, orange, 'x', 16), invX + 0.28, top - 0.14, dz)
    // 横置电驱：电机壳体（散热筋环）+ 端盖 + 减速器/差速器 + 半轴
    const motorX = frontX - 0.52
    const motorY = floor + 0.19
    add(cyl(0.185, 0.56, core, 'z', 36), motorX, motorY, -0.14)
    for (let i = 0; i < 10; i++) {
      const fin = new THREE.Mesh(new THREE.TorusGeometry(0.188, 0.011, 8, 40), castDark)
      add(fin, motorX, motorY, -0.38 + i * 0.053)
    }
    add(cyl(0.145, 0.09, castDark, 'z', 28), motorX, motorY, -0.455)
    add(rbox(0.34, 0.34, 0.30, 0.07, castDark), motorX, motorY, 0.28)
    add(cyl(0.13, 0.10, cast, 'z', 24), motorX, motorY, 0.47)
    add(rbox(0.26, 0.11, 0.34, 0.03, plastic), motorX, motorY + 0.21, -0.10)
    for (const side of [-1, 1]) {
      tube([[motorX, motorY, side * 0.42], [motorX - 0.03, motorY - 0.02, side * 0.62], [motorX - 0.05, motorY - 0.03, side * 0.78]], 0.032, steel)
      add(cyl(0.055, 0.10, rubber, 'z', 16), motorX - 0.02, motorY - 0.015, side * 0.55)
    }
    // 车载充电机/直流变换器（右前）与高压配电盒（左前）
    add(rbox(0.36, 0.13, 0.34, 0.025, castDark), frontX - 0.42, top - 0.16, -0.44)
    for (let i = 0; i < 6; i++) add(box(0.30, 0.022, 0.028, cast), frontX - 0.42, top - 0.09, -0.56 + i * 0.05)
    add(rbox(0.30, 0.12, 0.30, 0.025, plastic), frontX - 0.40, top - 0.17, 0.46)
    add(cyl(0.035, 0.08, orange, 'y', 14), frontX - 0.40, top - 0.08, 0.46)
    // 高压橙色线束：逆变器→电机、逆变器→充电机、配电盒→逆变器
    tube([[invX + 0.30, top - 0.14, -0.22], [motorX - 0.10, top - 0.16, -0.30], [motorX - 0.05, motorY + 0.24, -0.16]], 0.034, orange)
    tube([[invX + 0.30, top - 0.14, 0.04], [frontX - 0.62, top - 0.12, -0.20], [frontX - 0.46, top - 0.13, -0.40]], 0.030, orange)
    tube([[frontX - 0.42, top - 0.10, 0.42], [invX + 0.42, top - 0.10, 0.34], [invX + 0.30, top - 0.13, 0.28]], 0.028, orange)
    // 冷却回路：水泵、膨胀水壶、橡胶水管与卡箍
    add(cyl(0.075, 0.12, plasticLight, 'x', 20), hingeX + 0.30, floor + 0.16, -0.50)
    tube([[hingeX + 0.24, top - 0.18, -0.52], [hingeX + 0.34, floor + 0.24, -0.52], [invX - 0.12, top - 0.20, -0.40]], 0.026, rubber)
    tube([[motorX + 0.12, motorY + 0.12, -0.42], [frontX - 0.28, floor + 0.30, -0.40], [x1 - 0.16, floor + 0.38, -0.30]], 0.030, rubber)
  } else {
    // ---- 燃油多用途车前舱：纵置发动机 + 进气/排气/冷却/附件 ----
    const engX = cx + 0.02
    const engY = floor + 0.26
    add(rbox(0.82, 0.40, 0.62, 0.05, core), engX, engY, 0)
    add(rbox(0.62, 0.16, 0.44, 0.04, plastic), engX, floor + 0.05, 0)
    for (const side of [-1, 1]) {
      // 气缸盖罩（带加强筋与点火线圈）向两侧倾斜
      const cover = add(rbox(0.74, 0.13, 0.30, 0.04, core), engX, top - 0.14, side * 0.25, side * 0.42)
      void cover
      for (let i = 0; i < 4; i++) {
        add(rbox(0.09, 0.07, 0.09, 0.02, plastic), engX - 0.27 + i * 0.18, top - 0.055, side * 0.30)
        tube([[engX - 0.27 + i * 0.18, top - 0.10, side * 0.12],
          [engX - 0.27 + i * 0.18, top - 0.015, side * 0.22],
          [engX - 0.27 + i * 0.18, top - 0.12, side * 0.34]], 0.032, cast)
      }
      // 排气歧管隔热罩
      add(rbox(0.66, 0.16, 0.06, 0.02, alu), engX, engY + 0.02, side * 0.36, side * 0.25)
    }
    // 进气总管与节气门、发动机装饰罩
    add(rbox(0.56, 0.10, 0.34, 0.04, plasticLight), engX - 0.02, top - 0.075, 0)
    for (let i = 0; i < 5; i++) add(box(0.48, 0.018, 0.035, plastic), engX - 0.02, top - 0.02, -0.12 + i * 0.06)
    add(cyl(0.075, 0.12, alu, 'x', 22), engX + 0.42, top - 0.13, 0.05)
    // 空滤盒 + 进气管
    add(rbox(0.44, 0.20, 0.40, 0.04, plastic), frontX - 0.48, top - 0.20, -0.42)
    for (let i = 0; i < 4; i++) add(box(0.38, 0.02, 0.04, plasticLight), frontX - 0.48, top - 0.09, -0.54 + i * 0.08)
    tube([[frontX - 0.52, top - 0.16, -0.28], [engX + 0.48, top - 0.10, -0.12], [engX + 0.44, top - 0.13, 0.02]], 0.062, rubber)
    // 发电机、空调压缩机与附件皮带轮
    add(cyl(0.105, 0.20, cast, 'x', 24), engX + 0.48, engY + 0.08, 0.30)
    add(cyl(0.095, 0.18, castDark, 'x', 24), engX + 0.48, engY - 0.14, -0.28)
    add(cyl(0.13, 0.045, plastic, 'x', 28), engX + 0.50, engY - 0.02, 0)
    // 上下水管
    tube([[engX + 0.40, top - 0.18, 0.24], [frontX - 0.30, top - 0.22, 0.34], [x1 - 0.16, floor + 0.40, 0.30]], 0.040, rubber)
    tube([[engX + 0.42, floor + 0.18, -0.24], [frontX - 0.34, floor + 0.16, -0.34], [x1 - 0.16, floor + 0.14, -0.28]], 0.040, rubber)
  }

  // ---- 共通周边件：蓄电池、冷却液壶、玻璃水壶、制动助力器、制动防抱死泵、线束 ----
  const battX = suv ? hingeX + 0.34 : frontX - 0.38
  const battZ = suv ? 0.48 : 0.50
  add(rbox(0.27, 0.21, 0.19, 0.02, plastic), battX, top - 0.20, battZ)
  add(box(0.29, 0.03, 0.21, plasticLight), battX, top - 0.085, battZ)
  add(box(0.05, 0.018, 0.23, steel), battX, top - 0.065, battZ)
  add(cyl(0.024, 0.05, steel, 'y', 12), battX - 0.08, top - 0.045, battZ - 0.05)
  add(cyl(0.028, 0.045, mat(0xb03030, 0.55, 0.2), 'y', 12), battX + 0.08, top - 0.045, battZ + 0.05)
  tube([[battX + 0.08, top - 0.05, battZ + 0.05], [battX - 0.05, top - 0.12, battZ - 0.16], [hingeX + 0.30, top - 0.16, 0.30]], 0.020, rubber)
  // 冷却液膨胀水壶（半透明带液面与压力盖）
  const resX = hingeX + 0.30
  const reservoir = add(rbox(0.24, 0.19, 0.17, 0.035, coolant), resX, top - 0.17, -0.52)
  reservoir.castShadow = false
  add(rbox(0.20, 0.09, 0.13, 0.03, mat(0x2e7fa8, 0.3, 0.05)), resX, top - 0.21, -0.52)
  add(cyl(0.042, 0.045, plastic, 'y', 16), resX, top - 0.055, -0.52)
  // 玻璃水壶（蓝色半透明，右前角）
  const washer = add(rbox(0.20, 0.16, 0.15, 0.03, washerFluid), frontX - 0.30, top - 0.20, -0.54)
  washer.castShadow = false
  add(cyl(0.035, 0.04, mat(0x2b5ea8, 0.6, 0.05), 'y', 14), frontX - 0.30, top - 0.10, -0.54)
  // 制动真空助力器 + 制动主缸 + 制动液壶（防火墙左侧）
  add(cyl(0.155, 0.13, plasticLight, 'x', 30), x0 + 0.14, top - 0.17, 0.40)
  add(cyl(0.045, 0.20, alu, 'x', 18), x0 + 0.28, top - 0.15, 0.40)
  const brakeRes = add(rbox(0.15, 0.09, 0.11, 0.025, coolant), x0 + 0.28, top - 0.065, 0.40)
  brakeRes.castShadow = false
  add(cyl(0.032, 0.035, plastic, 'y', 14), x0 + 0.28, top - 0.005, 0.40)
  // 制动防抱死液压泵：铝块 + 电机圆筒 + 六根制动硬管
  add(rbox(0.17, 0.11, 0.15, 0.02, alu), hingeX + 0.34, top - 0.24, 0.52)
  add(cyl(0.05, 0.13, castDark, 'y', 18), hingeX + 0.34, top - 0.12, 0.52)
  for (let i = 0; i < 4; i++) {
    tube([[hingeX + 0.34, top - 0.20, 0.47 + i * 0.035],
      [hingeX + 0.48, top - 0.26, 0.44 + i * 0.035],
      [hingeX + 0.62, top - 0.30, 0.40 + i * 0.035]], 0.0075, steel)
  }
  // 沿防火墙与纵梁的线束
  tube([[x0 + 0.12, top - 0.26, -0.56], [cx, top - 0.30, -0.58], [x1 - 0.24, top - 0.30, -0.50]], 0.021, rubber)
  tube([[x0 + 0.12, top - 0.30, 0.56], [cx + 0.1, top - 0.33, 0.58], [x1 - 0.30, top - 0.32, 0.48]], 0.018, rubber)
  // 舱内照明：开盖时点亮，部件不再沉在黑洞里
  bayLight = new THREE.PointLight(0xfff1dc, 0, 3.4, 1.7)
  bayLight.position.set(cx, top + 0.62, 0)
  bay.add(bayLight)
  bay.visible = false
  powertrainGroup = bay
  bodyGroup.add(bay)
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
        phys.name = materialName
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

  const hoodExtracted = extractHood(modelScene)
  if (hoodExtracted) buildPowertrainBay()
  hoodProgress = 0; hoodFrom = 0; hoodTarget = 0; hoodOpen.value = false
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
  if (!engineMats.length && !hoodExtracted) {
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
    carGroup = undefined; bodyGroup = undefined; wheelPivots = []; hoodPivot = undefined; hoodTrimGroup = undefined; hoodMeshSwaps = []; hoodSwapOpen = false; powertrainGroup = undefined; powertrainMats = []; hoodStruts = []; bayLight = undefined; hoodBayDims = undefined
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
    case 'power': return new THREE.Vector3(current.length * 0.34, current.height + 0.62, 0)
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
  setEmissive(bodyMats, hl === 'body', 0x35d07f, 0.10 * pulse)
  for (const m of springMats) m.emissiveIntensity = hl === 'suspension' ? 0.9 * pulse : hl === 'mass' ? 0.35 * pulse : 0
  if (engineOverlay) (engineOverlay.material as THREE.MeshStandardMaterial).opacity = hl === 'power' ? 0.5 * pulse + 0.15 : 0
  // 合盖（progress=0）恢复原车身网格且隐藏盖板/密封条/裙边/撑杆，
  // 盖板轮廓黑线与错位只可能出现在开盖过程，合盖严丝合缝。
  const hoodShown = hoodProgress > 0.001
  setHoodSwap(hoodShown)
  if (hoodPivot) { hoodPivot.visible = hoodShown; hoodPivot.rotation.z = hoodProgress * HOOD_OPEN_ANGLE }
  if (hoodTrimGroup) hoodTrimGroup.visible = hoodShown
  if (powertrainGroup) powertrainGroup.visible = hoodProgress > 0.03
  if (bayLight) bayLight.intensity = hoodProgress * 4.2
  // 气弹簧撑杆：外筒固定车身锚点，活塞杆随盖板锚点伸缩并对齐方向
  for (const strut of hoodStruts) {
    const end = hoodHinge.clone().add(
      strut.hoodAnchor.clone().applyAxisAngle(new THREE.Vector3(0, 0, 1), hoodProgress * HOOD_OPEN_ANGLE))
    const dir = end.clone().sub(strut.bodyAnchor)
    const len = Math.max(dir.length(), 0.01)
    dir.normalize()
    const quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir)
    strut.outer.position.copy(strut.bodyAnchor)
    strut.outer.quaternion.copy(quat)
    strut.outer.scale.set(1, len * 0.58, 1)
    strut.piston.position.copy(strut.bodyAnchor).addScaledVector(dir, len * 0.52)
    strut.piston.quaternion.copy(quat)
    strut.piston.scale.set(1, len * 0.50, 1)
  }
  setEmissive(powertrainMats, hl === 'power', 0xff9500, 0.07 * pulse)
  if (cgMarker) {
    cgMarker.visible = hl === 'cg' || hl === 'geometry'
    cgMarker.position.set(0, current.cg, 0)
    cgMarker.scale.setScalar(1)
  }
  const b = base()
  // 质量预览封顶：以车型基准质量为零点，超载下沉最多约 6cm、轮胎压扁最多 4%，
  // 质量再大也不继续压，避免车身塌进轮拱、轮胎变形发绿。
  const massBase = isSuv.value ? 2300 : 1500
  const compressionRatio = THREE.MathUtils.clamp((current.mass - massBase) / 900, 0, 1)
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
    bodyGroup.position.y = -compressionRatio * 0.06
  }
  wheelPivots.forEach((w, i) => {
    const tireSquash = 1 - compressionRatio * 0.04
    w.pivot.scale.set(1, tireSquash, 1)
    w.pivot.position.set(
      w.base.x * scaleX,
      w.base.y * tireSquash,
      w.base.z * scaleZ,
    )
    // 转向预览封顶 35°：参数值可到 50°，预览转角过大前轮会穿出轮拱显变形；
    // 绕车轮中心主销轴旋转，封顶后轮胎始终在轮拱内。
    w.pivot.rotation.y = w.front
      ? THREE.MathUtils.degToRad(THREE.MathUtils.clamp(current.steer, -35, 35)) : 0
    const spring = springGroups[i]
    if (spring) {
      spring.visible = hl === 'suspension' || hl === 'mass'
      spring.position.set(w.pivot.position.x, w.base.y + 0.1, w.pivot.position.z * 0.82)
      spring.scale.y = 1 - compressionRatio * 0.22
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
    roadMat.opacity = hl === 'road' ? 0.55 : 0.10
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
  const desiredHood = props.highlight === 'power' && hoodPivot ? 1 : 0
  if (desiredHood !== hoodTarget) {
    hoodTarget = desiredHood
    hoodFrom = hoodProgress
    hoodAnimStart = performance.now()
    hoodOpen.value = desiredHood === 1
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) hoodProgress = hoodTarget
  }
  if (hoodProgress !== hoodTarget) {
    const t = Math.min(1, (performance.now() - hoodAnimStart) / 600)
    const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2
    hoodProgress = hoodFrom + (hoodTarget - hoodFrom) * eased
    if (t >= 1) hoodProgress = hoodTarget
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
  // 工厂顶灯为主光：近正上方略偏，阴影落在车底偏后，与全景光线一致。
  // 只保留这一盏投影灯，双投影灯叠加会形成深色硬边影块。
  const sun = new THREE.DirectionalLight(0xffffff, 2.25)
  sun.position.set(3.5, 10, 2.5)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  sun.shadow.camera.left = -5; sun.shadow.camera.right = 5
  sun.shadow.camera.top = 5; sun.shadow.camera.bottom = -5
  sun.shadow.camera.near = 2; sun.shadow.camera.far = 25
  sun.shadow.bias = -0.0004
  sun.shadow.normalBias = 0.025
  sun.shadow.radius = 4
  scene.add(sun)
  const rim = new THREE.DirectionalLight(0x53c7c0, 1.25)
  rim.position.set(-7, 3, -6)
  scene.add(rim)
  const rimWarm = new THREE.DirectionalLight(0xffd9a8, 0.55)
  rimWarm.position.set(-6, 2.2, 7)
  scene.add(rimWarm)
  const spot = new THREE.SpotLight(0xffffff, 60, 30, 0.7, 0.55)
  spot.position.set(0, 9, 0)
  spot.castShadow = false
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
    const fg = fctx.createRadialGradient(128, 64, 12, 128, 64, 128)
    fg.addColorStop(0, '#c8c8c8'); fg.addColorStop(0.55, '#6a6a6a'); fg.addColorStop(0.85, '#1a1a1a'); fg.addColorStop(1, '#000000')
    fctx.fillStyle = fg
    fctx.save(); fctx.translate(128, 64); fctx.scale(1, 0.5); fctx.translate(-128, -64)
    fctx.beginPath(); fctx.arc(128, 64, 128, 0, Math.PI * 2); fctx.fill(); fctx.restore()
  }
  roadMat.alphaMap = new THREE.CanvasTexture(fadeCanvas)
  const road = new THREE.Mesh(new THREE.PlaneGeometry(7.6, 3.1), roadMat)
  road.rotation.x = -Math.PI / 2
  road.position.y = 0.001
  road.renderOrder = 1
  road.receiveShadow = false
  scene.add(road)
  // 椭圆接触阴影：车辆与工厂地面落点衔接，避免悬浮贴图感
  const shadowCanvas = document.createElement('canvas')
  shadowCanvas.width = 512; shadowCanvas.height = 256
  const sctx = shadowCanvas.getContext('2d')
  if (sctx) {
    // 车底最暗、向外多级渐淡的柔和椭圆，无硬边无矩形感
    const grad = sctx.createRadialGradient(256, 128, 10, 256, 128, 252)
    grad.addColorStop(0, 'rgba(0,0,0,0.58)')
    grad.addColorStop(0.42, 'rgba(0,0,0,0.36)')
    grad.addColorStop(0.72, 'rgba(0,0,0,0.14)')
    grad.addColorStop(1, 'rgba(0,0,0,0)')
    sctx.fillStyle = grad
    sctx.save(); sctx.translate(256, 128); sctx.scale(1, 0.5); sctx.translate(-256, -128)
    sctx.beginPath(); sctx.arc(256, 128, 252, 0, Math.PI * 2); sctx.fill(); sctx.restore()
  }
  const contactShadow = new THREE.Mesh(
    new THREE.PlaneGeometry(6.9, 3.5),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(shadowCanvas), transparent: true, depthWrite: false, opacity: 0.85 }),
  )
  contactShadow.rotation.x = -Math.PI / 2
  contactShadow.position.y = 0.004
  contactShadow.renderOrder = 2
  scene.add(contactShadow)
  // 不再叠 ShadowMaterial 承影面：混凝土地面盘本身接收实时阴影，
  // 多层叠加只会把影子压成深色硬块。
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
  <div class="preview3d" data-testid="vehicle-preview-3d" :data-highlight="highlight" :data-hood="hoodOpen ? 'open' : 'closed'">
    <div ref="host" class="stage" role="img"
      :aria-label="'车辆 3D 预览' + (label ? '：' + label : '')"></div>
    <p v-if="loading && !failed" class="fallback">真实车辆模型加载中…{{ loadPct ? ' ' + loadPct + '%' : '' }}{{ label ? ' · ' + label : '' }}</p>
    <p v-else-if="failed" class="fallback">真实车辆模型加载失败，未显示替代造型{{ label ? ' · ' + label : '' }}</p>
    <p class="hint">拖拽旋转 · 滚轮缩放</p>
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
