<script setup lang="ts">
// Three.js 3D viewport for the self-developed scene editor.
// Realism v3: photo facade textures (ambientCG CC0), real CC0 street-lamp/shrub GLB models, CC0 photo sky (background + IBL), CC0 PBR photo textures for
// road/grass/walls/bark, alpha leaf-cluster cards cut from CC0 leaf photos,
// geometric window/balcony/storefront depth (instanced), real GLB vehicles.
// Assets and licences: public/backgrounds/SOURCE.md,
// public/textures/SOURCE.md, model SOURCE.md files.
// Business data lives in canvasModel; this component only renders/edits pose.
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { loadGlbScene } from '@aw-hil/editor-foundation/glbLoader'
import type { CanvasParticipant, CanvasScene } from './canvasModel'
import { roundTenth, sedanYawRad, suvYawRad, threeToWorld, worldToThree } from './scene3dMath'

const props = defineProps<{ scene: CanvasScene; selectedId: string }>()
const emit = defineEmits<{ select: [id: string]; status: [msg: string] }>()
const host = ref<HTMLDivElement>()
let renderer: THREE.WebGLRenderer, three: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls, raf = 0, disposed = false
const vehicles = new Map<string, THREE.Group>()
const templates = new Map<string, THREE.Group>()
const ray = new THREE.Raycaster(), ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
let dragId: string | null = null
let seed = 20261218
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
const pick = <T,>(a: T[]) => a[Math.floor(rnd() * a.length)]

function tex(url: string, rx: number, ry: number, srgb = true) {
  const t = new THREE.TextureLoader().load(url)
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(rx, ry)
  t.anisotropy = renderer.capabilities.getMaxAnisotropy()
  if (srgb) t.colorSpace = THREE.SRGBColorSpace
  return t
}
/** CC0 PBR set: {name}_diff/nor_gl + roughness from _arm (G) or _rough. */
function pbr(name: string, rx: number, ry: number, arm = true) {
  const m = new THREE.MeshStandardMaterial({
    map: tex(`/textures/${name}_diff_1k.jpg`, rx, ry),
    normalMap: tex(`/textures/${name}_nor_gl_1k.jpg`, rx, ry, false),
    roughnessMap: tex(`/textures/${name}_${arm ? 'arm' : 'rough'}_1k.jpg`, rx, ry, false),
    roughness: 1, envMapIntensity: 0.35 })
  m.normalScale.set(0.65, 0.65)
  return m
}
function box(w: number, h: number, d: number, mat: THREE.Material,
  x: number, y: number, z: number, parent: THREE.Object3D) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat)
  m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true
  parent.add(m); return m
}
function canvasTex(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void) {
  const c = document.createElement('canvas'); c.width = w; c.height = h
  draw(c.getContext('2d')!)
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace
  t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t
}
// ---- instanced facade parts (window reveals/glass/sills/balconies/AC) ----
interface Part { x: number; y: number; z: number; ry: number
  sx: number; sy: number; sz: number; color?: THREE.Color; rx?: number; rz?: number }
const parts = new Map<string, Part[]>()
function part(name: string, x: number, y: number, z: number, ry: number,
  sx: number, sy: number, sz: number, color?: THREE.Color) {
  if (!parts.has(name)) parts.set(name, [])
  parts.get(name)!.push({ x, y, z, ry, sx, sy, sz, color })
}
function flushParts(env: THREE.Group) {
  const railTex = canvasTex(128, 64, (g) => { // balcony railing bars
    g.clearRect(0, 0, 128, 64); g.fillStyle = '#2e3438'
    g.fillRect(0, 0, 128, 6); g.fillRect(0, 58, 128, 6)
    for (let x = 2; x < 128; x += 14) g.fillRect(x, 0, 4, 64) })
  railTex.wrapS = THREE.RepeatWrapping
  const defs: Record<string, [THREE.BufferGeometry, THREE.Material]> = {
    reveal: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0x22282c, roughness: 0.8 })],
    glass: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ roughness: 0.07, metalness: 0.25,
        envMapIntensity: 1.5 })],
    blind: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0xd8d2c2, roughness: 0.9 })],
    mullion: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0x2b3136, roughness: 0.5, metalness: 0.5 })],
    sill: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0xb9bab2, roughness: 0.85 })],
    slab: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0xa9aaa2, roughness: 0.9 })],
    rail: [new THREE.PlaneGeometry(1, 1),
      new THREE.MeshStandardMaterial({ map: railTex, alphaTest: 0.45,
        side: THREE.DoubleSide, roughness: 0.55, metalness: 0.6 })],
    ac: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0xc4c7c2, roughness: 0.55, metalness: 0.35 })],
    fin: [new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshStandardMaterial({ color: 0x8d9296, roughness: 0.6, metalness: 0.3 })],
  }
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler()
  for (const [name, list] of parts) {
    const [geo, mat] = defs[name]
    const im = new THREE.InstancedMesh(geo, mat, list.length)
    list.forEach((p, i) => {
      q.setFromEuler(e.set(0, p.ry, 0))
      m4.compose(new THREE.Vector3(p.x, p.y, p.z), q,
        new THREE.Vector3(p.sx, p.sy, p.sz))
      im.setMatrixAt(i, m4)
      if (p.color) im.setColorAt(i, p.color) })
    im.castShadow = name !== 'glass' && name !== 'blind'
    im.receiveShadow = true; env.add(im)
  }
  parts.clear()
}
// Generic instancing for repeated street geometry (canopy cards, trunks,
// lamp parts): hundreds of meshes -> a handful of draw calls.
interface Inst { geo: THREE.BufferGeometry; mat: THREE.Material; list: Part[] }
const instanced = new Map<string, Inst>()
function addInst(key: string, geo: THREE.BufferGeometry, mat: THREE.Material,
  x: number, y: number, z: number, rx: number, ry: number, rz: number,
  sx: number, sy: number, sz: number) {
  if (!instanced.has(key)) instanced.set(key, { geo, mat, list: [] })
  instanced.get(key)!.list.push({ x, y, z, ry, sx, sy, sz, rx, rz } as Part) }
function flushInstanced(env: THREE.Group) {
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler()
  for (const [key, { geo, mat, list }] of instanced) {
    const im = new THREE.InstancedMesh(geo, mat, list.length)
    list.forEach((pt, i) => {
      q.setFromEuler(e.set(pt.rx ?? 0, pt.ry, pt.rz ?? 0))
      m4.compose(new THREE.Vector3(pt.x, pt.y, pt.z), q,
        new THREE.Vector3(pt.sx, pt.sy, pt.sz))
      im.setMatrixAt(i, m4) })
    im.castShadow = true; im.receiveShadow = true
    if (key.startsWith('card'))
      im.customDepthMaterial = new THREE.MeshDepthMaterial({
        depthPacking: THREE.RGBADepthPacking,
        map: (mat as THREE.MeshStandardMaterial).map ?? undefined, alphaTest: 0.42 })
    env.add(im) }
  instanced.clear()
}
function wornPaint(color: string) { // road paint, heavily worn speckle
  const c = document.createElement('canvas'); c.width = 128; c.height = 32
  const g = c.getContext('2d')!; g.fillStyle = color; g.fillRect(0, 0, 128, 32)
  g.globalCompositeOperation = 'destination-out'
  for (let i = 0; i < 1500; i++) { g.fillStyle = `rgba(0,0,0,${rnd() * .9})`
    g.fillRect(rnd() * 128, rnd() * 32, 1 + rnd() * 3, 1 + rnd() * 2) }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace
  t.wrapS = t.wrapT = THREE.RepeatWrapping; return t
}
function buildEnvironment() {
  const env = new THREE.Group(); three.add(env)
  // Ground: photo urban grass (CC0, colour-graded) at 6 m tiles + macro
  // patchiness overlay so no large uniform colour field remains.
  const grassMat = pbr('urban_grass', 120, 74); grassMat.color.set(0x6d7c5c)
  const grass = new THREE.Mesh(new THREE.PlaneGeometry(420, 260), grassMat)
  grass.rotation.x = -Math.PI / 2; grass.position.set(20, -0.03, 0)
  grass.receiveShadow = true; env.add(grass)
  const macro = canvasTex(512, 512, (g) => {
    g.clearRect(0, 0, 512, 512)
    g.fillStyle = 'rgba(52,70,36,0.24)' // mowing stripes (6 m bands)
    for (let x = 0; x < 512; x += 77) g.fillRect(x, 0, 38, 512)
    for (let i = 0; i < 260; i++) {
      const x = rnd() * 512, y = rnd() * 512, r = 18 + rnd() * 90
      const rg = g.createRadialGradient(x, y, 0, x, y, r)
      const c = pick(['92,112,58', '128,134,74', '104,96,58', '70,92,52'])
      rg.addColorStop(0, `rgba(${c},${0.16 + rnd() * 0.22})`)
      rg.addColorStop(1, `rgba(${c},0)`)
      g.fillStyle = rg; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill() } })
  macro.wrapS = macro.wrapT = THREE.RepeatWrapping; macro.repeat.set(3, 1)
  for (const side of [-1, 1]) { // verge between sidewalk and buildings
    const vergeMat = pbr('urban_grass', 80, 5.2); vergeMat.color.set(0x75835e)
    const verge = new THREE.Mesh(new THREE.PlaneGeometry(240, 15.5), vergeMat)
    verge.rotation.x = -Math.PI / 2; verge.position.set(20, 0.005, side * 17.9)
    verge.receiveShadow = true; env.add(verge)
    const patch = new THREE.Mesh(new THREE.PlaneGeometry(240, 15.5),
      new THREE.MeshBasicMaterial({ map: macro, transparent: true, depthWrite: false }))
    patch.rotation.x = -Math.PI / 2; patch.position.set(20, 0.02, side * 17.9)
    env.add(patch)
    const dirt = new THREE.Mesh(new THREE.PlaneGeometry(240, 0.7),
      new THREE.MeshStandardMaterial({ map: tex('/textures/mulch_diff_1k.jpg', 90, 0.4),
        color: 0xb3a48c, roughness: 1 }))
    dirt.rotation.x = -Math.PI / 2; dirt.position.set(20, 0.03, side * 10.85)
    dirt.receiveShadow = true; env.add(dirt) }
  // Road: CC0 asphalt diff/normal/rough/AO
  const roadMat = pbr('clean_asphalt', 58, 3.4, false); roadMat.color.set(0xc2c7cb)
  roadMat.aoMap = tex('/textures/clean_asphalt_ao_1k.jpg', 58, 3.4, false)
  const road = new THREE.Mesh(new THREE.PlaneGeometry(240, 14), roadMat)
  road.rotation.x = -Math.PI / 2; road.position.set(20, 0, 0)
  road.receiveShadow = true; env.add(road)
  // Faint oil stains / patching — subtle, never black holes
  const stain = new THREE.MeshBasicMaterial({ color: 0x23211d, transparent: true,
    opacity: 0.07, depthWrite: false })
  for (let i = 0; i < 30; i++) {
    const s = new THREE.Mesh(new THREE.CircleGeometry(0.5 + rnd() * 1.3, 20), stain)
    s.rotation.x = -Math.PI / 2; s.scale.y = 0.4 + rnd() * 0.4
    s.position.set(-85 + rnd() * 210, 0.006, -6 + rnd() * 12); env.add(s) }
  // Polished tyre tracks along each lane + tar-sealed cracks
  const track = new THREE.MeshBasicMaterial({ color: 0x1e2022, transparent: true,
    opacity: 0.13, depthWrite: false })
  for (const z of [-5.25, -1.75, 1.75, 5.25]) for (const off of [-0.8, 0.8]) {
    const t = new THREE.Mesh(new THREE.PlaneGeometry(240, 0.55), track)
    t.rotation.x = -Math.PI / 2; t.position.set(20, 0.004, z + off); env.add(t) }
  const crackTex = canvasTex(1024, 256, (g) => {
    g.clearRect(0, 0, 1024, 256); g.strokeStyle = 'rgba(18,18,18,0.55)'
    for (let i = 0; i < 26; i++) { g.lineWidth = 1 + rnd() * 2.4
      g.beginPath(); let x = rnd() * 1024, y = rnd() * 256; g.moveTo(x, y)
      for (let j = 0; j < 7; j++) { x += (rnd() - .3) * 90; y += (rnd() - .5) * 36
        g.lineTo(x, y) } g.stroke() } })
  crackTex.wrapS = crackTex.wrapT = THREE.RepeatWrapping; crackTex.repeat.set(6, 1)
  const cracks = new THREE.Mesh(new THREE.PlaneGeometry(240, 14),
    new THREE.MeshBasicMaterial({ map: crackTex, transparent: true,
      opacity: 0.16, depthWrite: false }))
  cracks.rotation.x = -Math.PI / 2; cracks.position.set(20, 0.008, 0); env.add(cracks)
  // Worn markings, slightly translucent like aged paint
  const white = new THREE.MeshStandardMaterial({ map: wornPaint('#e6e6de'),
    transparent: true, opacity: 0.85, roughness: 0.9,
    polygonOffset: true, polygonOffsetFactor: -1 })
  const yellow = white.clone(); yellow.map = wornPaint('#cfa02e'); yellow.opacity = 0.8
  const mark = (w: number, d: number, mat: THREE.Material, x: number, z: number) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d), mat)
    m.rotation.x = -Math.PI / 2; m.position.set(x, 0.012, z)
    m.receiveShadow = true; env.add(m) }
  for (let x = -88; x < 128; x += 6) for (const z of [-3.5, 3.5]) mark(3, 0.15, white, x, z)
  for (let x = -88; x < 128; x += 6) mark(3, 0.15, yellow, x, 0)
  for (const z of [-6.8, 6.8]) mark(240, 0.14, white, 20, z)
  for (let i = 0; i < 7; i++) mark(0.65, 1.15, white, 55, -5.4 + i * 1.8) // crosswalk
  mark(0.45, 6.4, white, 52.6, -3.5) // stop line
  const iron = new THREE.MeshStandardMaterial({ color: 0x33373b, roughness: 0.55, metalness: 0.75 })
  for (let x = -60; x < 120; x += 34) { // manholes + drain grates
    const mh = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, 0.025, 24), iron)
    mh.position.set(x + rnd() * 8, 0.012, (rnd() - .5) * 9); mh.receiveShadow = true; env.add(mh)
    box(0.9, 0.03, 0.4, iron, x + 12, 0.015, 6.5, env)
    box(0.9, 0.03, 0.4, iron, x + 24, 0.015, -6.5, env) }
  // Sidewalks: photo concrete pavement, curb, tactile paving strip
  const walkMat = pbr('concrete_pavement', 150, 2.1, false); walkMat.color.set(0xbfc0b8)
  const curbMat = pbr('concrete_wall_004', 110, 0.25, false); curbMat.color.set(0xb2b3ac)
  const tactileTex = canvasTex(64, 64, (g) => {
    g.fillStyle = '#8f7f4c'; g.fillRect(0, 0, 64, 64)
    g.fillStyle = '#c8ae62'
    for (let y = 8; y < 64; y += 16) for (let x = 8; x < 64; x += 16) {
      g.beginPath(); g.arc(x, y, 4.5, 0, 7); g.fill() } })
  tactileTex.wrapS = tactileTex.wrapT = THREE.RepeatWrapping; tactileTex.repeat.set(170, 1)
  const tactile = new THREE.MeshStandardMaterial({ map: tactileTex, color: 0xb8a888, roughness: 0.95 })
  for (const side of [-1, 1]) {
    box(240, 0.16, 3.4, walkMat, 20, 0.08, side * 8.75, env).castShadow = false
    box(240, 0.17, 0.22, curbMat, 20, 0.085, side * 7.12, env).castShadow = false
    box(240, 0.02, 0.3, tactile, 20, 0.17, side * 7.8, env).castShadow = false
    // black/yellow curb paint near the crosswalk
    for (let i = 0; i < 10; i++)
      box(1.4, 0.18, 0.06, new THREE.MeshStandardMaterial(
        { color: i % 2 ? 0x222222 : 0xd9a92c, roughness: 0.8 }),
        49 + i * 1.45, 0.09, side * 7.0, env).castShadow = false }
  buildBuildings(env); buildTrees(env); buildStreetFurniture(env)
  flushParts(env); flushInstanced(env)
}
const SHOPS: Array<[string, string, string]> = [
  ['便利店', 'CONVENIENCE', '#1d6b4f'], ['咖啡馆', 'COFFEE', '#4a3428'],
  ['药房', 'PHARMACY', '#1f5f8b'], ['面包房', 'BAKERY', '#8a5a2b'],
  ['书店', 'BOOKS', '#37415c'], ['花店', 'FLORIST', '#6b3a54'],
  ['健身房', 'GYM', '#333a40'], ['面馆', 'NOODLES', '#7a2e26']]
function shopSign(name: string, en: string, bg: string) {
  return canvasTex(1024, 128, (g) => {
    g.fillStyle = bg; g.fillRect(0, 0, 1024, 128)
    g.fillStyle = 'rgba(255,255,255,0.92)'
    g.font = 'bold 64px "Noto Sans CJK SC","Microsoft YaHei",sans-serif'
    g.textBaseline = 'middle'; g.fillText(name, 48, 66)
    g.font = '28px sans-serif'; g.fillStyle = 'rgba(255,255,255,0.55)'
    g.fillText(en, 420, 70) })
}
function buildBuildings(env: THREE.Group) {
  // Photo wall finishes, each building a different one/tint/rhythm.
  const walls: Array<[string, boolean, number]> = [
    ['rectangular_facade_tiles', true, 0xffffff], ['plastered_wall_02', true, 0xf2e8d8],
    ['grey_plaster_02', true, 0xd8d5cc], ['brick_wall_10', true, 0xcbb9a8],
    ['brick_wall_005', false, 0xd6c4b2], ['concrete_wall_004', false, 0xcfd4d6],
    ['plastered_wall_02', true, 0xdde4e2], ['rectangular_facade_tiles', true, 0xd9e2e8]]
  const roofMat = pbr('concrete_wall_004', 4, 4, false); roofMat.color.set(0x7a756c)
  const shopGlass = new THREE.MeshStandardMaterial({ color: 0x31454f, roughness: 0.06,
    metalness: 0.3, envMapIntensity: 1.5 })
  const acMat = new THREE.MeshStandardMaterial({ color: 0xb9bcba, roughness: 0.6, metalness: 0.35 })
  const glassTints = [0x6d8794, 0x546e7c, 0x7e97a2, 0x425864, 0x748c94, 0x5d7684]
    .map((c) => new THREE.Color(c))
  let shopIdx = Math.floor(rnd() * SHOPS.length)
  for (const side of [-1, 1]) for (let x = -84; x < 128; x += 20.5) {
    const h = 15 + rnd() * 23, w = 15 + rnd() * 4.5, d = 12 + rnd() * 4
    const z = side * (31.5 + rnd() * 6), cx = x + rnd() * 3
    const front = z - side * d / 2 // facade plane facing the road
    const [wallName, arm, tint] = pick(walls)
    const residential0 = rnd() < 0.55
    let wall: THREE.MeshStandardMaterial
    if (!residential0) { // photo curtain-wall facade (ambientCG CC0)
      const f = pick(['facade001', 'facade005', 'facade006'])
      wall = new THREE.MeshStandardMaterial({
        map: tex(`/textures/${f}_color.jpg`, w / 16, h / 16),
        normalMap: tex(`/textures/${f}_normalgl.jpg`, w / 16, h / 16, false),
        roughnessMap: tex(`/textures/${f}_roughness.jpg`, w / 16, h / 16, false),
        roughness: 0.55, metalness: 0.18, envMapIntensity: 0.9 })
    } else { wall = pbr(wallName, w / 5.5, h / 5.5, arm); wall.color.set(tint)
      wall.envMapIntensity = 0.3 }
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d),
      [wall, wall, roofMat, roofMat, wall, wall])
    b.position.set(cx, h / 2, z); b.castShadow = b.receiveShadow = true; env.add(b)
    box(w + 0.4, 0.6, d + 0.4, roofMat, cx, h + 0.3, z, env) // parapet cap
    for (let i = 0; i < 3; i++) // rooftop plant / water tank
      if (rnd() < 0.3) {
        const tank = new THREE.Mesh(new THREE.CylinderGeometry(1.1, 1.1, 1.8, 14), acMat)
        tank.position.set(cx + (rnd() - .5) * (w - 5), h + 1.4, z + (rnd() - .5) * (d - 5))
        tank.castShadow = true; env.add(tank)
      } else box(1.6 + rnd() * 2.4, 1 + rnd(), 1.4 + rnd() * 1.8, acMat,
        cx + (rnd() - .5) * (w - 4), h + 0.9, z + (rnd() - .5) * (d - 4), env)
    // --- geometric windows on the road facade ---
    const residential = residential0
    const cols = Math.max(5, Math.floor(w / 2.45)), rows = residential ? Math.floor((h - 4.6) / 3.05) : 0
    const ry = side > 0 ? Math.PI : 0
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
      const wx = cx - w / 2 + (c + 0.5) * (w / cols), wy = 5.4 + r * 3.05
      const lit = rnd() < 0.03
      part('reveal', wx, wy, front - side * 0.02, ry, 1.44, 1.72, 0.14)
      part('glass', wx, wy, front - side * 0.1, ry, 1.26, 1.54, 0.05,
        lit ? new THREE.Color(0xf0cf96) : pick(glassTints))
      if (!lit && rnd() < 0.26) // roller blind, partly down
        part('blind', wx, wy + 0.4, front - side * 0.13, ry, 1.2, 0.78, 0.03)
      part('mullion', wx, wy, front - side * 0.14, ry, 0.06, 1.54, 0.04)
      part('mullion', wx, wy + 0.16, front - side * 0.14, ry, 1.26, 0.06, 0.04)
      part('sill', wx, wy - 0.92, front - side * 0.1, ry, 1.58, 0.09, 0.3)
      if (residential && r > 0 && c % 2 === 0) { // balcony with railing
        part('slab', wx, wy - 1.12, front - side * 0.62, ry, 2.3, 0.13, 1.15)
        part('rail', wx, wy - 0.62, front - side * 1.16, ry, 2.3, 0.95, 1)
        part('rail', wx - 1.14, wy - 0.62, front - side * 0.62, ry + Math.PI / 2, 1.1, 0.95, 1)
        part('rail', wx + 1.14, wy - 0.62, front - side * 0.62, ry + Math.PI / 2, 1.1, 0.95, 1)
      } else if (rnd() < 0.3) // wall AC unit under the window
        part('ac', wx + 0.55, wy - 1.32, front - side * 0.28, ry, 0.85, 0.6, 0.34)
    }
    if (false) // office fins removed: photo facade carries the rhythm
      for (let c = 0; c <= cols; c++)
        part('fin', cx - w / 2 + c * (w / cols), (h + 4.4) / 2,
          front - side * 0.16, ry, 0.22, h - 4.6, 0.3)
    // side windows (near buildings only, keeps instance count sane)
    if (Math.abs(cx) < 78) for (const sx of [-1, 1]) {
      const scols = Math.max(3, Math.floor(d / 3))
      for (let r = 0; r < rows; r++) for (let c = 0; c < scols; c++) {
        const wz = z - d / 2 + (c + 0.5) * (d / scols), wy = 5.4 + r * 3.05
        part('reveal', cx + sx * (w / 2 + 0.02), wy, wz, sx * Math.PI / 2, 1.5, 1.8, 0.14)
        part('glass', cx + sx * (w / 2 + 0.1), wy, wz, sx * Math.PI / 2,
          1.32, 1.62, 0.05, pick(glassTints)) } }
    // --- ground-floor storefront: glass, mullions, sign band, awning ---
    const [shopName, shopEn, shopBg] = SHOPS[shopIdx++ % SHOPS.length]
    box(w * 0.94, 3.3, 0.14, shopGlass, cx, 1.8, front - side * 0.12, env).castShadow = false
    for (let i = 0; i <= 6; i++)
      box(0.09, 3.3, 0.06, acMat, cx - w * 0.47 + i * (w * 0.94 / 6),
        1.8, front - side * 0.22, env).castShadow = false
    const sign = new THREE.Mesh(new THREE.BoxGeometry(w * 0.94, 0.95, 0.18),
      new THREE.MeshStandardMaterial({ map: shopSign(shopName, shopEn, shopBg),
        roughness: 0.55 }))
    sign.position.set(cx, 3.95, front - side * 0.16); env.add(sign)
    const awning = box(w * 0.9, 0.07, 1.5, new THREE.MeshStandardMaterial(
      { color: new THREE.Color(shopBg).multiplyScalar(0.75), roughness: 0.9 }),
      cx, 3.32, front - side * 0.85, env)
    awning.rotation.x = side * 0.32
    box(w * 0.98, 0.24, 2.2, curbStepMat(), cx, 0.12, front - side * 1.15, env)
      .castShadow = false // storefront step / forecourt slab
  }
  // Distant skyline: facade-tile texture, aerial haze does the depth work
  for (const side of [-1, 1]) for (let x = -118; x < 168; x += 25) {
    const h = 30 + rnd() * 44, w = 16 + rnd() * 9
    const mat = pbr('rectangular_facade_tiles', w / 6, h / 6)
    mat.color.set(pick([0x9fb2bd, 0xaebbc0, 0x93a7b4]))
    const b = box(w, h, 15, mat, x + rnd() * 5, h / 2, side * (74 + rnd() * 28), env)
    b.castShadow = false }
}
let _stepMat: THREE.Material | undefined
function curbStepMat() {
  if (!_stepMat) { const m = pbr('concrete_pavement', 8, 1, false)
    m.color.set(0xc2c2ba); _stepMat = m }
  return _stepMat
}
// ---- trees: bark trunk/branches + crossed alpha leaf-cluster cards ----
let leafMats: THREE.MeshStandardMaterial[] = []
function leafMaterials() {
  if (leafMats.length) return leafMats
  leafMats = ['a', 'b'].map((v) => {
    const map = tex(`/textures/leaf-cluster-${v}.webp`, 1, 1)
    map.wrapS = map.wrapT = THREE.ClampToEdgeWrapping
    const m = new THREE.MeshStandardMaterial({ map, alphaTest: 0.42,
      side: THREE.DoubleSide, roughness: 1, envMapIntensity: 0.18, color: v === 'a' ? 0xd8e2cc : 0xc2d2b2 })
    return m })
  return leafMats
}
function buildTrees(env: THREE.Group) {
  const bark = pbr('bark_brown_01', 1.4, 2.2); bark.color.set(0x8a7a68)
  const hedgeMat = new THREE.MeshStandardMaterial({
    map: tex('/textures/leaf_hedge_diff_1k.jpg', 10, 1), color: 0xc4cfb2, roughness: 1,
    bumpMap: tex('/textures/leaf_hedge_diff_1k.jpg', 6, 1, false), bumpScale: 0.6 })
  const mulchMat = new THREE.MeshStandardMaterial({
    map: tex('/textures/mulch_diff_1k.jpg', 1.6, 1.6), roughness: 1 })
  const mats = leafMaterials()
  const trunkGeo = new THREE.CylinderGeometry(0.48, 1, 1, 9)
  const branchGeo = new THREE.CylinderGeometry(0.42, 1, 1, 6)
  const pitGeo = new THREE.CircleGeometry(1, 20)
  const cardGeo = new THREE.PlaneGeometry(1, 0.92)
  const tree = (x: number, z: number, s: number) => {
    const rot = rnd() * 6.28, cos = Math.cos(rot), sin = Math.sin(rot)
    const lx = (ox: number, oz: number) => x + ox * cos - oz * sin
    const lz = (ox: number, oz: number) => z + ox * sin + oz * cos
    addInst('pit', pitGeo, mulchMat, x, 0.03, z, -Math.PI / 2, 0, 0,
      1.05 * s, 1.05 * s, 1)
    const trunkH = (3.0 + rnd() * 0.8) * s
    addInst('trunk', trunkGeo, bark, x, trunkH / 2, z, 0, rot, 0,
      0.21 * s, trunkH, 0.21 * s)
    const crownY = trunkH + 1.55 * s
    for (let i = 0; i < 5; i++) { // branches reaching into the crown
      const a = i * 1.35 + rnd() * 0.5
      addInst('branch', branchGeo, bark,
        lx(Math.cos(a) * 0.62 * s, Math.sin(a) * 0.62 * s), trunkH + 0.62 * s,
        lz(Math.cos(a) * 0.62 * s, Math.sin(a) * 0.62 * s),
        Math.sin(a) * 0.72, rot, -Math.cos(a) * 0.72,
        0.085 * s, 1.9 * s, 0.085 * s) }
    for (let i = 0; i < 24; i++) { // crossed alpha cards, varied pose
      const size = (2.5 + rnd() * 1.9) * s
      const a = rnd() * 6.28, rr = (0.25 + rnd() * 1.25) * s
      const ox = Math.cos(a) * rr, oz = Math.sin(a) * rr
      const vi = Math.floor(rnd() * 2)
      addInst(`card${vi}`, cardGeo, mats[vi], lx(ox, oz),
        crownY + (rnd() - 0.45) * 2.0 * s, lz(ox, oz),
        (rnd() - .5) * 0.55, rnd() * 6.28, (rnd() - .5) * 0.55, size, size, 1) }
  }
  for (let x = -66; x < 124; x += 16.5) {
    tree(x + rnd() * 2, -12.7, 0.92 + rnd() * 0.3)
    if (x > -4) tree(x + 7 + rnd() * 2, 12.7, 0.9 + rnd() * 0.28) // keep camera foreground clear
  }
  tree(-30, 14.5, 1.05); tree(-46, -13.5, 1.1)
  // trimmed hedge rows in front of the storefronts, with gaps
  for (const side of [-1, 1]) for (let x = -70; x < 120; x += 13) {
    if (rnd() < 0.22) continue
    const hedge = box(9.5, 0.68, 0.85, hedgeMat, x + 4, 0.34, side * 22.4, env)
    hedge.castShadow = true }
  // shrubs: small cross-card clusters along the sidewalk edge
  for (let x = -58; x < 118; x += 11) for (const side of [-1, 1]) {
    if (rnd() < 0.3) continue
    const gx = x + rnd() * 3, gz = side * 10.9
    for (let i = 0; i < 4; i++) {
      const size = 1.15 + rnd() * 0.5, vi = Math.floor(rnd() * 2)
      addInst(`card${vi}`, cardGeo, mats[vi], gx, 0.55, gz,
        0, i * Math.PI / 4 + rnd() * 0.4, 0, size, size, 1) } }
}
function roadSign(kind: 'speed' | 'crossing' | 'nopark') {
  return canvasTex(256, 256, (g) => {
    if (kind === 'speed') {
      g.fillStyle = '#f4f4f0'; g.beginPath(); g.arc(128, 128, 122, 0, 7); g.fill()
      g.lineWidth = 26; g.strokeStyle = '#c62f24'
      g.beginPath(); g.arc(128, 128, 104, 0, 7); g.stroke()
      g.fillStyle = '#181818'; g.font = 'bold 118px sans-serif'
      g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('40', 128, 134)
    } else if (kind === 'crossing') {
      g.fillStyle = '#1c5fa8'; g.fillRect(8, 8, 240, 240)
      g.fillStyle = '#fff'; g.beginPath()
      g.moveTo(128, 34); g.lineTo(222, 190); g.lineTo(34, 190); g.closePath(); g.fill()
      g.fillStyle = '#181818'
      g.beginPath(); g.arc(128, 96, 15, 0, 7); g.fill()
      g.fillRect(118, 110, 20, 44); g.fillRect(102, 150, 14, 34); g.fillRect(140, 150, 14, 34)
      g.font = 'bold 30px "Noto Sans CJK SC","Microsoft YaHei",sans-serif'
      g.textAlign = 'center'; g.fillStyle = '#fff'; g.fillText('人行横道', 128, 224)
    } else {
      g.fillStyle = '#1c5fa8'; g.beginPath(); g.arc(128, 128, 122, 0, 7); g.fill()
      g.fillStyle = '#fff'; g.font = 'bold 150px sans-serif'
      g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('P', 128, 136)
      g.lineWidth = 24; g.strokeStyle = '#c62f24'
      g.beginPath(); g.arc(128, 128, 106, 0, 7); g.stroke()
      g.beginPath(); g.moveTo(52, 204); g.lineTo(204, 52); g.stroke() } })
}
function buildStreetFurniture(env: THREE.Group) {
  const pole = new THREE.MeshStandardMaterial({ color: 0x42484e, roughness: 0.42, metalness: 0.8 })
  const darkMetal = new THREE.MeshStandardMaterial({ color: 0x2c3134, roughness: 0.5, metalness: 0.7 })
  const lampBaseGeo = new THREE.CylinderGeometry(0.17, 0.23, 0.7, 10)
  const lampPoleGeo = new THREE.CylinderGeometry(0.055, 0.1, 6.4, 10)
  const armGeo = (side: number) => new THREE.TubeGeometry(
    new THREE.QuadraticBezierCurve3(new THREE.Vector3(0, 6.35, 0),
      new THREE.Vector3(0, 6.85, -side * 1.1),
      new THREE.Vector3(0, 6.8, -side * 2.1)), 12, 0.045, 8)
  const armGeos = { '-1': armGeo(-1), '1': armGeo(1) }
  const headGeo = new THREE.BoxGeometry(0.24, 0.11, 0.85)
  const lensGeo = new THREE.BoxGeometry(0.17, 0.03, 0.68)
  const lensMat = new THREE.MeshStandardMaterial(
    { color: 0xf5ecd2, emissive: 0x8a7a4a, emissiveIntensity: 0.3, roughness: 0.3 })
  void addRealLampsAndShrubs(env)
  // traffic signals both sides of the crosswalk
  for (const side of [-1, 1]) {
    const tl = new THREE.Group(); tl.position.set(58.5, 0, side * 7.7)
    tl.rotation.y = side > 0 ? Math.PI : 0; env.add(tl)
    const tp = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.12, 6, 10), pole)
    tp.position.y = 3; tp.castShadow = true; tl.add(tp)
    const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 4.6, 8), pole)
    mast.rotation.x = Math.PI / 2; mast.position.set(0, 5.9, 2.3); tl.add(mast)
    const housing = new THREE.MeshStandardMaterial(
      { color: 0x191c1e, roughness: 0.55, metalness: 0.3 })
    box(0.44, 1.24, 0.34, housing, 0, 5.05, 4.4, tl)
    ;[0xd43a2e, 0xe8a33a, 0x2e9e4f].forEach((c, i) => {
      const y = 5.45 - i * 0.4
      const lens = new THREE.Mesh(new THREE.CircleGeometry(0.135, 24),
        new THREE.MeshStandardMaterial({ color: c, emissive: c,
          emissiveIntensity: i === 2 ? 1.6 : 0.12, roughness: 0.25 }))
      lens.position.set(0, y, 4.58); tl.add(lens)
      const visor = new THREE.Mesh(
        new THREE.CylinderGeometry(0.16, 0.17, 0.3, 16, 1, true),
        new THREE.MeshStandardMaterial({ color: 0x191c1e,
          side: THREE.DoubleSide, roughness: 0.6 }))
      visor.rotation.x = Math.PI / 2; visor.position.set(0, y + 0.03, 4.68); tl.add(visor) })
    box(0.34, 0.42, 0.2, housing, 0, 2.9, 0.22, tl)
    const ped = new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.2),
      new THREE.MeshStandardMaterial({ color: 0x2e9e4f, emissive: 0x2e9e4f,
        emissiveIntensity: 0.8 }))
    ped.position.set(0, 2.9, 0.33); tl.add(ped)
  }
  // road signs on posts
  const signAt = (kind: 'speed' | 'crossing' | 'nopark', x: number, z: number, ry: number) => {
    const g = new THREE.Group(); g.position.set(x, 0, z); g.rotation.y = ry; env.add(g)
    const p = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 2.6, 8), pole)
    p.position.y = 1.3; p.castShadow = true; g.add(p)
    const geometry = kind === 'crossing'
      ? new THREE.PlaneGeometry(0.85, 0.85)
      : new THREE.CircleGeometry(0.42, 28)
    const plate = new THREE.Mesh(geometry,
      new THREE.MeshStandardMaterial({ map: roadSign(kind), roughness: 0.4,
        transparent: kind !== 'crossing', alphaTest: kind !== 'crossing' ? 0.5 : 0 }))
    plate.position.y = 2.55; g.add(plate)
    const back = plate.clone(); back.rotation.y = Math.PI; back.position.z = -0.02; g.add(back) }
  signAt('speed', -18, -7.6, Math.PI); signAt('crossing', 51.5, -7.6, Math.PI)
  signAt('crossing', 58.5, 7.6, 0); signAt('nopark', 24, 7.6, 0)
  signAt('speed', 84, 7.6, 0)
  // bollards guarding the crosswalk corners
  const bollard = new THREE.MeshStandardMaterial({ color: 0x3a4046, roughness: 0.45, metalness: 0.7 })
  const band = new THREE.MeshStandardMaterial({ color: 0xe8e8e2, roughness: 0.4,
    emissive: 0x555550, emissiveIntensity: 0.4 })
  for (const side of [-1, 1]) for (let i = 0; i < 4; i++) {
    const b = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 0.85, 12), bollard)
    b.position.set(52.8 + i * 1.5, 0.42, side * 7.45); b.castShadow = true; env.add(b)
    const r = new THREE.Mesh(new THREE.CylinderGeometry(0.095, 0.095, 0.12, 12), band)
    r.position.set(52.8 + i * 1.5, 0.68, side * 7.45); env.add(r) }
  // guardrail along the far verge near the crossing
  const railMat = new THREE.MeshStandardMaterial({ color: 0x9aa2a8, roughness: 0.35, metalness: 0.85 })
  for (const side of [-1, 1]) {
    box(26, 0.32, 0.06, railMat, 40, 0.62, side * 10.35, env)
    for (let i = 0; i < 7; i++)
      box(0.12, 0.72, 0.12, pole, 28 + i * 4, 0.36, side * 10.45, env) }
  // bus stop: shelter, bench, sign pole
  const bus = new THREE.Group(); bus.position.set(-26, 0, -9.6); env.add(bus)
  const shelterGlass = new THREE.MeshStandardMaterial({ color: 0xaac4ce, roughness: 0.08,
    metalness: 0.2, transparent: true, opacity: 0.35, envMapIntensity: 1.2 })
  box(5.2, 0.1, 1.7, darkMetal, 0, 2.55, 0, bus)
  box(5.2, 1.9, 0.05, shelterGlass, 0, 1.25, -0.78, bus).castShadow = false
  for (const sx of [-2.5, 2.5]) {
    box(0.09, 2.55, 0.09, darkMetal, sx, 1.27, 0.72, bus)
    box(0.09, 2.55, 0.09, darkMetal, sx, 1.27, -0.72, bus) }
  box(4.4, 0.09, 0.45, new THREE.MeshStandardMaterial(
    { color: 0x7a5c3e, roughness: 0.85 }), 0, 0.62, -0.45, bus)
  const busSign = canvasTex(256, 340, (g) => {
    g.fillStyle = '#14532d'; g.fillRect(0, 0, 256, 340)
    g.fillStyle = '#fff'; g.textAlign = 'center'
    g.font = 'bold 64px "Noto Sans CJK SC","Microsoft YaHei",sans-serif'
    g.fillText('公交站', 128, 96)
    g.font = '30px sans-serif'; g.fillText('BUS STOP', 128, 150)
    g.font = 'bold 44px sans-serif'; g.fillText('12 · 48 · 210', 128, 240) })
  const bp = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.04, 3.1, 8), pole)
  bp.position.set(3.4, 1.55, 0.6); bp.castShadow = true; bus.add(bp)
  const bplate = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.82),
    new THREE.MeshStandardMaterial({ map: busSign, side: THREE.DoubleSide, roughness: 0.5 }))
  bplate.position.set(3.4, 2.55, 0.6); bus.add(bplate)
  // litter bins + planters with shrubs
  const binMat = new THREE.MeshStandardMaterial({ color: 0x2e4a3a, roughness: 0.6, metalness: 0.4 })
  for (const [x, side] of [[-8, -1], [18, 1], [46, -1], [70, 1]] as const) {
    const bin = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.26, 0.78, 14), binMat)
    bin.position.set(x, 0.55, side * 7.85); bin.castShadow = true; env.add(bin)
    const rim = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.035, 8, 18), darkMetal)
    rim.rotation.x = Math.PI / 2; rim.position.set(x, 0.95, side * 7.85); env.add(rim) }
  const planterMat = pbr('concrete_wall_004', 2, 0.5, false); planterMat.color.set(0xb8b4aa)
  const hedgeMat = new THREE.MeshStandardMaterial({
    map: tex('/textures/leaf_hedge_diff_1k.jpg', 3, 1), roughness: 1 })
  for (const [x, side] of [[-14, 1], [8, -1], [34, 1], [64, -1]] as const) {
    box(2.4, 0.55, 0.8, planterMat, x, 0.44, side * 9.9, env)
    box(2.25, 0.5, 0.65, hedgeMat, x, 0.92, side * 9.9, env) }
}
async function addRealLampsAndShrubs(env: THREE.Group) {
  // Real CC0 models (Poly Haven): street lamp + shrubs replace procedural
  // lamp instancing / hedge boxes. Failure leaves the street usable.
  try {
    const lamp = await loadGlbScene('/models/street_lamp_01/street_lamp_01.gltf')
    const lb = new THREE.Box3().setFromObject(lamp), ls = lb.getSize(new THREE.Vector3())
    lamp.scale.setScalar(5.3 / ls.y)
    const lb2 = new THREE.Box3().setFromObject(lamp); lamp.position.y -= lb2.min.y
    const wrap = new THREE.Group(); wrap.add(lamp)
    wrap.traverse((o) => { if (o instanceof THREE.Mesh) {
      o.castShadow = true; o.receiveShadow = true } })
    for (let x = -44; x < 122; x += 18) for (const side of [-1, 1]) {
      const g = wrap.clone(true)
      g.position.set(x + 3.5, 0, side * 7.7)
      g.rotation.y = side > 0 ? Math.PI : 0
      env.add(g) }
  } catch { emit('status', '真实路灯模型加载失败，街景其余部分不受影响。') }
  for (const [slug, spots] of [['shrub_03', 14], ['shrub_04', 14]] as const) {
    try {
      const shrub = await loadGlbScene(`/models/${slug}/${slug}.gltf`)
      const sb = new THREE.Box3().setFromObject(shrub), ss = sb.getSize(new THREE.Vector3())
      shrub.scale.setScalar(1.15 / Math.max(ss.x, ss.z))
      const sb2 = new THREE.Box3().setFromObject(shrub); shrub.position.y -= sb2.min.y
      const wrap = new THREE.Group(); wrap.add(shrub)
      wrap.traverse((o) => { if (o instanceof THREE.Mesh) {
        o.castShadow = true; o.receiveShadow = true } })
      for (let i = 0; i < spots; i++) {
        const g = wrap.clone(true)
        const side = i % 2 ? 1 : -1
        g.position.set(-58 + i * 12.5 + rnd() * 3, 0.05, side * (10.9 + rnd() * 0.4))
        g.rotation.y = rnd() * 6.28
        const sc = 0.85 + rnd() * 0.6; g.scale.setScalar(sc)
        env.add(g) }
      renderer.shadowMap.needsUpdate = true
    } catch { /* shrubs are decoration */ }
  }
}
function normalize(obj: THREE.Group, targetLen: number) {
  const b = new THREE.Box3().setFromObject(obj), size = b.getSize(new THREE.Vector3())
  obj.scale.setScalar(targetLen / Math.max(size.x, size.z))
  const b2 = new THREE.Box3().setFromObject(obj)
  obj.position.y -= b2.min.y
  const wrap = new THREE.Group(); wrap.add(obj); return wrap
}
async function template(kind: 'sedan' | 'suv'): Promise<THREE.Group> {
  if (!templates.has(kind)) {
    const url = kind === 'sedan' ? '/models/concept-sedan/concept-sedan.glb'
      : '/models/research-suv/ego-research-suv.glb'
    const g = normalize(await loadGlbScene(url), kind === 'sedan' ? 4.6 : 4.9)
    g.traverse((o) => { // paint/glass realism: env reflection + clearcoat
      if (o instanceof THREE.Mesh) {
        const mats = Array.isArray(o.material) ? o.material : [o.material]
        for (const m of mats) if (m instanceof THREE.MeshStandardMaterial) {
          m.envMapIntensity = 1.25
          if (m instanceof THREE.MeshPhysicalMaterial) {
            m.clearcoat = Math.max(m.clearcoat, 0.7); m.clearcoatRoughness = 0.12 } } } })
    templates.set(kind, g)
  }
  return templates.get(kind)!
}
function contactShadow() { // soft AO blob grounding the vehicle
  const c = document.createElement('canvas'); c.width = c.height = 128
  const g = c.getContext('2d')!
  const rg = g.createRadialGradient(64, 64, 8, 64, 64, 62)
  rg.addColorStop(0, 'rgba(0,0,0,0.5)'); rg.addColorStop(0.7, 'rgba(0,0,0,0.28)')
  rg.addColorStop(1, 'rgba(0,0,0,0)')
  g.fillStyle = rg; g.fillRect(0, 0, 128, 128)
  const m = new THREE.Mesh(new THREE.PlaneGeometry(5.6, 2.9),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(c),
      transparent: true, depthWrite: false }))
  m.rotation.x = -Math.PI / 2; m.position.y = 0.02; m.name = 'contact-shadow'
  return m
}
/** Parked street cars (visual reference only, not editable participants). */
async function addParkedCars() {
  const spots: Array<[number, number, number, number]> = [ // x, z, yawDeg, paint
    [-24, 5.85, 0, 0xd8dadd], [14, 5.85, 0, 0x2c3540], [38, -5.85, 180, 0x7a2e2a],
    [72, 5.85, 0, 0xb9c0c6], [-44, -5.85, 180, 0x3d4a55]]
  for (const [x, z, yaw, paint] of spots) {
    try {
      const g = (await template('sedan')).clone(true)
      g.traverse((o) => {
        if (o instanceof THREE.Mesh) {
          o.castShadow = true; o.receiveShadow = true
          const mats = Array.isArray(o.material) ? o.material : [o.material]
          const cloned = mats.map((m) => {
            if (m.name === 'Paint_Teal' || m.name === 'Mirror_Case') {
              const c = m.clone() as THREE.MeshPhysicalMaterial
              c.color.set(paint); return c }
            return m })
          o.material = Array.isArray(o.material) ? cloned : cloned[0] } })
      g.position.set(x, 0, z); g.rotation.y = sedanYawRad(yaw)
      g.add(contactShadow()); three.add(g)
    } catch { /* parked cars are decoration; absence is not an error state */ }
  }
}
function fallbackCar(p: CanvasParticipant): THREE.Group {
  const g = new THREE.Group()
  box(4.5, 0.62, 1.85, new THREE.MeshPhysicalMaterial(
    { color: p.role === 'ego' ? 0x0d7a43 : 0x3b82f6, roughness: 0.3,
      metalness: 0.4, clearcoat: 0.8 }), 0, 0.55, 0, g)
  box(2.3, 0.55, 1.7, new THREE.MeshStandardMaterial(
    { color: 0x1c2833, roughness: 0.12, metalness: 0.3 }), -0.2, 1.1, 0, g)
  return g
}
async function syncVehicles() {
  const ids = new Set(props.scene.participants.map((p) => p.id))
  for (const [id, g] of vehicles) if (!ids.has(id)) { three.remove(g); vehicles.delete(id) }
  for (const [i, p] of props.scene.participants.entries()) {
    if (!vehicles.has(p.id)) {
      const kind = p.role === 'ego' || i % 2 === 0 ? 'sedan' : 'suv'
      let g: THREE.Group
      try { g = (await template(kind)).clone(true) }
      catch { g = fallbackCar(p)
        emit('status', '车辆模型加载失败，已用占位车体显示（位姿编辑不受影响）。') }
      g.traverse((o) => { o.userData.participantId = p.id
        if (o instanceof THREE.Mesh) { o.castShadow = true; o.receiveShadow = true } })
      const ring = new THREE.Mesh(new THREE.RingGeometry(2.56, 2.67, 64),
        new THREE.MeshBasicMaterial({ color: 0xf5a623, transparent: true,
          opacity: 0.9, side: THREE.DoubleSide, depthWrite: false }))
      ring.rotation.x = -Math.PI / 2; ring.position.y = 0.03; ring.name = 'sel-ring'
      g.add(contactShadow()); g.add(ring); vehicles.set(p.id, g); three.add(g)
    }
    const g = vehicles.get(p.id)!, t = worldToThree(p.x, p.y)
    g.position.set(t.x, 0, t.z)
    const isSuv = p.role !== 'ego' && props.scene.participants.indexOf(p) % 2 === 1
    g.rotation.y = isSuv ? suvYawRad(p.yawDeg) : sedanYawRad(p.yawDeg)
    if (renderer) renderer.shadowMap.needsUpdate = true
    const ring = g.getObjectByName('sel-ring')
    if (ring) ring.visible = p.id === props.selectedId
  }
}
function pointerNdc(e: PointerEvent) {
  const r = renderer.domElement.getBoundingClientRect()
  return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1,
    -((e.clientY - r.top) / r.height) * 2 + 1)
}
function onDown(e: PointerEvent) {
  ray.setFromCamera(pointerNdc(e), camera)
  const hit = ray.intersectObjects([...vehicles.values()], true)
    .find((h) => h.object.userData.participantId
      && h.object.name !== 'contact-shadow' && h.object.name !== 'sel-ring')
  const participantId = hit?.object.userData.participantId
  if (typeof participantId === 'string') { dragId = participantId
    emit('select', participantId); controls.enabled = false
    renderer.domElement.setPointerCapture(e.pointerId) }
}
function onMove(e: PointerEvent) {
  if (!dragId) return
  ray.setFromCamera(pointerNdc(e), camera)
  const pt = new THREE.Vector3()
  if (ray.ray.intersectPlane(ground, pt)) {
    const p = props.scene.participants.find((i) => i.id === dragId)
    if (p) { const w = threeToWorld(pt.x, pt.z)
      p.x = roundTenth(w.x); p.y = roundTenth(w.y) }
  }
}
function onUp() { dragId = null; if (controls) controls.enabled = true }
onMounted(async () => {
  const el = host.value!
  renderer = new THREE.WebGLRenderer({ antialias: true })
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.shadowMap.autoUpdate = false // static street; rebake on pose change
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.04
  el.appendChild(renderer.domElement)
  three = new THREE.Scene()
  three.background = new THREE.Color(0xc3d5e0)
  three.fog = new THREE.FogExp2(0xc2d2dc, 0.0015) // aerial haze / depth cue
  camera = new THREE.PerspectiveCamera(42, 1, 0.1, 900)
  camera.position.set(-16.5, 7.6, 13.8)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.target.set(15, 0.5, 0); controls.maxPolarAngle = Math.PI / 2 - 0.04
  controls.maxDistance = 180; controls.enableDamping = true
  three.add(new THREE.HemisphereLight(0xdcecf6, 0x5c6650, 0.42))
  const sun = new THREE.DirectionalLight(0xfff0da, 3.6)
  sun.position.set(-42, 62, 34); sun.castShadow = true
  sun.shadow.mapSize.set(4096, 4096)
  Object.assign(sun.shadow.camera, { left: -58, right: 82, top: 58, bottom: -58, far: 220 })
  sun.shadow.bias = -0.0002; sun.shadow.normalBias = 0.03; sun.shadow.radius = 2
  three.add(sun)
  // CC0 photo sky: visible backdrop + image-based lighting for paint/glass.
  new THREE.TextureLoader().load('/backgrounds/sky-puresky.jpg', (t) => {
    t.mapping = THREE.EquirectangularReflectionMapping
    t.colorSpace = THREE.SRGBColorSpace
    three.background = t; three.environment = t
    three.backgroundIntensity = 1.0; three.environmentIntensity = 0.5
  }, undefined, () => emit('status', '天空全景加载失败，已用纯色天空显示。'))
  buildEnvironment()
  const resize = () => { const w = el.clientWidth, h = el.clientHeight
    renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix() }
  resize(); new ResizeObserver(resize).observe(el)
  renderer.domElement.addEventListener('pointerdown', onDown)
  renderer.domElement.addEventListener('pointermove', onMove)
  renderer.domElement.addEventListener('pointerup', onUp)
  const loop = () => { if (disposed) return; raf = requestAnimationFrame(loop)
    controls.update(); renderer.render(three, camera) }
  loop(); await syncVehicles(); void addParkedCars()
  renderer.shadowMap.needsUpdate = true
  setTimeout(() => { renderer.shadowMap.needsUpdate = true }, 3000) // after textures/GLB
  watch(() => [props.scene.participants.map((p) =>
    [p.id, p.x, p.y, p.yawDeg].join(':')).join('|'), props.selectedId],
    () => { void syncVehicles() })
})
onBeforeUnmount(() => { disposed = true; cancelAnimationFrame(raf)
  controls?.dispose(); renderer?.dispose(); host.value?.replaceChildren() })
</script>
<template><div ref="host" class="scene3d" aria-label="三维场景编辑视口" /></template>
<style scoped>
.scene3d{position:absolute;inset:0;overflow:hidden;background:#c3d5e0}
.scene3d :deep(canvas){display:block;cursor:grab}
</style>
