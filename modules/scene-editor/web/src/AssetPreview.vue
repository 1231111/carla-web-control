<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import type { ActorAssetRecord } from './assetTypes'

const props = defineProps<{ asset: ActorAssetRecord | null }>()
const host = ref<HTMLDivElement>(), status = ref('请选择已登记资产'), error = ref('')
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls, root: THREE.Group | undefined, raf = 0, generation = 0
let resizeObserver: ResizeObserver | undefined

function disposeObject(object: THREE.Object3D | undefined) {
  if (!object) return
  object.traverse(node => {
    const mesh = node as THREE.Mesh
    mesh.geometry?.dispose()
    const materials = mesh.material ? (Array.isArray(mesh.material) ? mesh.material : [mesh.material]) : []
    for (const material of materials) {
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) value.dispose()
      material.dispose()
    }
  })
}
function frame(object: THREE.Object3D) {
  const box = new THREE.Box3().setFromObject(object), size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
  const span = Math.max(size.x, size.y, size.z, .1)
  controls.target.copy(center); camera.position.set(center.x + span * 1.4, center.y + span * .8, center.z + span * 1.4)
  camera.near = span / 1000; camera.far = span * 100; camera.updateProjectionMatrix(); controls.update()
}
async function load() {
  const current = ++generation; error.value = ''; status.value = '正在读取真实资产原件…'
  if (root) { disposeObject(root); root.removeFromParent(); root = undefined }
  if (!props.asset) { status.value = '请选择已登记资产'; return }
  if (!props.asset.available || !props.asset.previewUrl) { status.value = '资产原件不可用，未伪造预览'; error.value = '平台未提供已登记的缩略图或原件'; return }
  try {
    const response = await fetch(props.asset.previewUrl, { credentials: 'same-origin', redirect: 'error' })
    if (!response.ok) throw new Error(response.status === 410 ? '资产原件已缺失' : `原件读取失败（${response.status}）`)
    const bytes = await response.arrayBuffer()
    if (current !== generation) return
    const loader = new GLTFLoader()
    const gltf = await new Promise<any>((resolve, reject) => loader.parse(bytes, '', resolve, reject))
    if (current !== generation) { disposeObject(gltf.scene); return }
    const loaded = gltf.scene as THREE.Group
    root = loaded; loaded.traverse((node: any) => { if (node.isMesh) { node.castShadow = true; node.receiveShadow = true } })
    scene.add(loaded); frame(loaded); status.value = '已加载登记原件（只读预览）'
  } catch (cause) { if (current === generation) { error.value = cause instanceof Error ? cause.message : '资产解析失败'; status.value = '资产预览不可用' } }
}
onMounted(() => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x13212a)
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(window.devicePixelRatio); renderer.outputColorSpace = THREE.SRGBColorSpace
    host.value!.appendChild(renderer.domElement); camera = new THREE.PerspectiveCamera(42, 1, .01, 1000)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xd8ecff, 0x40504f, 2.2)); const key = new THREE.DirectionalLight(0xffffff, 2.5); key.position.set(4, 8, 5); scene.add(key)
    resizeObserver = new ResizeObserver(() => { const rect = host.value!.getBoundingClientRect(); renderer!.setSize(rect.width, rect.height); camera.aspect = rect.width / Math.max(rect.height, 1); camera.updateProjectionMatrix() }); resizeObserver.observe(host.value!)
    const draw = () => { raf = requestAnimationFrame(draw); controls.update(); renderer!.render(scene, camera) }; draw(); void load()
  } catch { status.value = '三维预览不可用'; error.value = '浏览器未提供图形加速，未伪造资产画面' }
})
watch(() => props.asset, () => { void load() })
onBeforeUnmount(() => { generation++; cancelAnimationFrame(raf); resizeObserver?.disconnect(); controls?.dispose(); disposeObject(root); renderer?.dispose(); renderer?.domElement.remove() })
</script>
<template>
  <div ref="host" class="preview" aria-label="真实资产只读预览" />
  <div class="preview-state">{{ status }}</div>
  <p v-if="error" class="preview-error" role="alert">{{ error }}</p>
</template>
<style scoped>
.preview{position:absolute;inset:0}.preview :deep(canvas){display:block}.preview-state{position:absolute;left:16px;bottom:14px;color:#b8cad5;font-size:12px}.preview-error{position:absolute;left:16px;right:16px;top:18px;margin:0;padding:9px 11px;border-radius:7px;background:#512927dd;color:#ffd0c6;font-size:12px}
</style>
