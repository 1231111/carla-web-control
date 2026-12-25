<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { geometryBounds, meshStrip, type RoadPreviewData, type RoadRequest } from './roads'
import { brokenMarking } from './roadRendering'

const props = defineProps<{ preview: RoadPreviewData | null; request: RoadRequest | null; stale: boolean }>()
const emit = defineEmits<{ resize: [handle: 'length' | 'radius' | 'approach', value: number]; road: [id: string] }>()
const host = ref<HTMLDivElement>()
const error = ref('')
const fps = ref(0)
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls, geometryRoot: THREE.Group, handleRoot: THREE.Group
let lastTemplate = '', asphalt: THREE.Texture, normal: THREE.Texture, concrete: THREE.Texture
let resize: ResizeObserver, frame = 0, fitted = false, previous = 0, count = 0
let dragging: 'length' | 'radius' | 'approach' | null = null
let downX = 0, downY = 0
const dragStart = new THREE.Vector3()
const ray = new THREE.Raycaster(), pointer = new THREE.Vector2(), plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)
const hit = new THREE.Vector3()

function clear(root: THREE.Group) {
  root.traverse(obj => {
    const mesh = obj as THREE.Mesh
    mesh.geometry?.dispose()
    if (mesh.material) for (const m of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) m.dispose()
  })
  root.clear()
}
function line(points: [number, number][], color: number, elevation: number) {
  const geometry = new THREE.BufferGeometry().setFromPoints(points.map(([x, y]) => new THREE.Vector3(x, elevation, -y)))
  return new THREE.Line(geometry, new THREE.LineBasicMaterial({ color }))
}
function fit() {
  const bounds = props.preview && geometryBounds(props.preview)
  if (!renderer || !bounds) return
  controls.target.set(bounds.x, 0, -bounds.y)
  camera.position.set(bounds.x + bounds.span * .4, bounds.span * .75, -bounds.y + bounds.span * .65)
  camera.near = .05; camera.far = Math.max(10000, bounds.span * 10); camera.updateProjectionMatrix()
  controls.update(); fitted = true
}
function handle(kind: 'length' | 'radius' | 'approach', x: number, y: number, scale: number) {
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(scale, 18, 12),
    new THREE.MeshStandardMaterial({ color: 0x60a5fa, emissive: 0x102b52 }))
  mesh.position.set(x, .35, -y); mesh.userData.handle = kind; handleRoot.add(mesh)
}
function rebuild() {
  if (!renderer) return
  clear(geometryRoot); clear(handleRoot)
  const preview = props.preview
  if (!preview) return
  for (const road of preview.roads) {
    for (const lane of road.lanes) {
      if (lane.leftEdge.length < 2) continue
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.BufferAttribute(meshStrip(lane.leftEdge, lane.rightEdge, lane.type === 'sidewalk' ? .12 : .01), 3))
      const positions = geometry.getAttribute('position')
      const uv = new Float32Array(positions.count * 2)
      for (let i = 0; i < positions.count; i++) { uv[i * 2] = positions.getX(i) / 6; uv[i * 2 + 1] = positions.getZ(i) / 6 }
      geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); geometry.computeVertexNormals()
      const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
        color: lane.type === 'sidewalk' ? 0xe0e2df : lane.type === 'shoulder' ? 0x969c98 : 0x899392,
        map: lane.type === 'sidewalk' ? concrete : asphalt,
        normalMap: lane.type === 'driving' ? normal : null,
        roughness: .95, metalness: 0, side: THREE.DoubleSide,
      }))
      mesh.userData.roadId = road.id; geometryRoot.add(mesh)
      if (lane.marking !== 'none' && lane.type === 'driving') {
        for (const edge of [lane.leftEdge, lane.rightEdge]) {
          // Physical road marks are narrow strips, so perspective width stays in metres.
          const inner = edge.map((p, i) => {
            const c = lane.centerline[i] || p, dx = c[0] - p[0], dy = c[1] - p[1], d = Math.hypot(dx, dy) || 1
            return [p[0] + dx / d * .10, p[1] + dy / d * .10] as [number, number]
          })
          if (lane.marking === 'broken') {
            const g = new THREE.BufferGeometry()
            g.setAttribute('position', new THREE.BufferAttribute(brokenMarking(edge, inner), 3))
            geometryRoot.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xe8e8de, side: THREE.DoubleSide })))
          } else {
            const g = new THREE.BufferGeometry()
            g.setAttribute('position', new THREE.BufferAttribute(meshStrip(edge, inner, .025), 3))
            geometryRoot.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xe8e8de, side: THREE.DoubleSide })))
          }
        }
      }
    }
    geometryRoot.add(line(road.centerline, 0x559eae, .035))
  }
  const p = props.request?.parameters
  if (p && !props.stale) {
    const span = geometryBounds(preview)?.span || 100, size = Math.max(.3, span / 160)
    if (p.template === 'straight' || p.template === 'merge') handle('length', (p.lengthM || 0) / 2, 0, size)
    if (p.template === 'curve') {
      const radius = p.radiusM || 1, theta = (p.lengthM || 0) / radius
      handle('radius', 0, radius, size)
      handle('length', radius * Math.sin(theta), radius * (1 - Math.cos(theta)), size)
    }
    if (['cross', 't-junction', 'roundabout'].includes(p.template)) {
      const half = p.lanesPerDirection * p.laneWidthM + (p.shoulderWidthM || 0) + (p.sidewalkWidthM || 0)
      const gap = p.template === 'roundabout' ? (p.radiusM || 0) + half + 7 : half + 8
      handle('approach', gap + (p.approachLengthM || 0), 0, size)
    }
  }
  const template = props.request?.parameters.template || 'import'
  if (!props.stale && (!fitted || lastTemplate !== template)) { fit(); lastTemplate = template }
}
function locate(event: PointerEvent) {
  const rect = host.value!.getBoundingClientRect()
  pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1)
  ray.setFromCamera(pointer, camera)
}
function down(event: PointerEvent) {
  if (!renderer || event.button !== 0) return
  locate(event)
  const selected = ray.intersectObjects(handleRoot.children)[0]
  if (selected && !props.stale) {
    plane.constant = -.35
    if (!ray.ray.intersectPlane(plane, dragStart)) return
    downX = event.clientX; downY = event.clientY
    dragging = selected.object.userData.handle; controls.enabled = false
    renderer.domElement.setPointerCapture(event.pointerId)
    return
  }
  const road = ray.intersectObjects(geometryRoot.children).find(h => h.object.userData.roadId)
  if (road) emit('road', road.object.userData.roadId)
}
function up(event: PointerEvent) {
  if (!dragging || !props.request) return
  locate(event)
  const kind = dragging, p = props.request.parameters
  dragging = null; controls.enabled = true
  renderer!.domElement.releasePointerCapture(event.pointerId)
  if (Math.hypot(event.clientX - downX, event.clientY - downY) < 4) return
  if (!ray.ray.intersectPlane(plane, hit)) return
  let value = (p.lengthM || 0) + (hit.x - dragStart.x) * 2
  if (kind === 'radius') value = (p.radiusM || 0) - hit.z + dragStart.z
  if (p.template === 'curve' && kind === 'length') {
    const radius = p.radiusM || 1
    const delta = Math.atan2(hit.x, radius + hit.z) - Math.atan2(dragStart.x, radius + dragStart.z)
    value = (p.lengthM || 0) + radius * Math.atan2(Math.sin(delta), Math.cos(delta))
  }
  if (kind === 'approach') value = (p.approachLengthM || 0) + hit.x - dragStart.x
  emit('resize', kind, value)
}
function cancelled() { dragging = null; if (controls) controls.enabled = true }
onMounted(() => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x162228)
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false })
    renderer.setPixelRatio(window.devicePixelRatio)
    renderer.outputColorSpace = THREE.SRGBColorSpace
    const loader = new THREE.TextureLoader()
    asphalt = loader.load('/textures/clean_asphalt_diff_1k.jpg'); asphalt.colorSpace = THREE.SRGBColorSpace
    normal = loader.load('/textures/clean_asphalt_nor_gl_1k.jpg')
    concrete = loader.load('/textures/concrete_pavement_diff_1k.jpg'); concrete.colorSpace = THREE.SRGBColorSpace
    for (const texture of [asphalt, normal, concrete]) {
      texture.wrapS = texture.wrapT = THREE.RepeatWrapping
      texture.anisotropy = renderer.capabilities.getMaxAnisotropy()
    }
    host.value!.appendChild(renderer.domElement)
    camera = new THREE.PerspectiveCamera(45, 1, .05, 10000); camera.position.set(60, 100, 100)
    controls = new OrbitControls(camera, renderer.domElement); controls.target.set(0, 0, 0)
    controls.maxPolarAngle = Math.PI / 2 - .02
    scene.add(new THREE.HemisphereLight(0xc9e7ff, 0x5e6252, 2.4))
    const sun = new THREE.DirectionalLight(0xffffff, 2.8); sun.position.set(80, 160, 70); scene.add(sun)
    scene.add(new THREE.GridHelper(2000, 200, 0x33444b, 0x25353d))
    geometryRoot = new THREE.Group(); handleRoot = new THREE.Group(); scene.add(geometryRoot, handleRoot)
    resize = new ResizeObserver(() => {
      const { width, height } = host.value!.getBoundingClientRect()
      renderer!.setSize(width, height); camera.aspect = width / Math.max(height, 1); camera.updateProjectionMatrix()
    }); resize.observe(host.value!)
    const canvas = renderer.domElement
    canvas.addEventListener('pointerdown', down); canvas.addEventListener('pointerup', up)
    canvas.addEventListener('pointercancel', cancelled)
    function draw(time: number) {
      if (!renderer) return
      frame = requestAnimationFrame(draw); controls.update(); renderer.render(scene, camera)
      count++; if (time - previous >= 1000) { fps.value = Math.round(count * 1000 / (time - previous)); previous = time; count = 0 }
    }
    frame = requestAnimationFrame(draw); rebuild()
  } catch { error.value = '三维道路预览不可用，请检查浏览器图形加速。道路生成和文件校验仍可使用。' }
})
watch(() => [props.preview, props.stale], rebuild)
onBeforeUnmount(() => {
  cancelAnimationFrame(frame); resize?.disconnect(); controls?.dispose()
  if (geometryRoot) clear(geometryRoot); if (handleRoot) clear(handleRoot)
  scene?.traverse(o => { const g = (o as THREE.Mesh).geometry; if (g) g.dispose() })
  renderer?.dispose(); renderer?.domElement.remove(); renderer = undefined
  for (const texture of [asphalt, normal, concrete]) texture?.dispose()
})
defineExpose({ fit })
</script>

<template>
  <div ref="host" class="road-viewport" aria-label="真实道路几何编辑预览" />
  <p v-if="error" class="viewport-error" role="alert">{{ error }}</p>
  <div class="view-tools"><span>{{ fps }} 帧/秒 · 编辑预览，非引擎画面</span><button @click="fit">适配路网</button></div>
</template>
<style scoped>
.road-viewport{position:absolute;inset:0}.road-viewport :deep(canvas){display:block;touch-action:none}
.view-tools{position:absolute;bottom:24px;left:24px;display:flex;align-items:center;gap:16px;color:#b0c6d0;font-size:12px}
.view-tools button{background:#1e3444aa;border:0;border-radius:7px;color:#e0eaf0;padding:7px 12px;cursor:pointer}
.viewport-error{position:absolute;top:45%;left:25%;right:25%;padding:20px;background:#381d1dcc;color:#fecaca;border-radius:12px}
</style>
