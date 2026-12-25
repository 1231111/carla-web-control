<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { hideCollisionNodes } from './glbPreview'
import type { ModelCandidate } from './toolIntegration'

const props = defineProps<{ candidate: ModelCandidate | null }>()
const host = ref<HTMLDivElement>(), status = ref('上传 GLB 后，Blender 处理结果会显示在这里')
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls | undefined, resize: ResizeObserver | undefined, object: THREE.Object3D | undefined
let generation = 0, frame = 0, closed = false

function release(root: THREE.Object3D | undefined) {
  if (!root) return
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>()
  root.traverse(node => {
    const mesh = node as THREE.Mesh
    if (mesh.geometry) geometries.add(mesh.geometry)
    for (const material of mesh.material ? (Array.isArray(mesh.material) ? mesh.material : [mesh.material]) : []) {
      materials.add(material)
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) textures.add(value)
    }
  })
  root.removeFromParent()
  textures.forEach(texture => texture.dispose()); materials.forEach(material => material.dispose()); geometries.forEach(geometry => geometry.dispose())
}
async function load() {
  const current = ++generation
  release(object); object = undefined
  if (!renderer || closed) return
  if (!props.candidate) { status.value = '上传 GLB 后，Blender 处理结果会显示在这里'; return }
  status.value = '正在解析 Blender 导出的真实模型…'
  try {
    const manager = new THREE.LoadingManager()
    manager.setURLModifier(url => {
      if (!url.startsWith('blob:') && !url.startsWith('data:')) throw new Error('预览拒绝模型引用的外部文件')
      return url
    })
    const loaded = await new GLTFLoader(manager).parseAsync(props.candidate.bytes.slice().buffer as ArrayBuffer, '')
    hideCollisionNodes(loaded.scene) // 碰撞占位体不渲染，GLB 本体与节点保留
    if (closed || current !== generation) { release(loaded.scene); return }
    object = loaded.scene
    const box = new THREE.Box3().setFromObject(object), span = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
    if (box.isEmpty() || ![span.x, span.y, span.z].every(Number.isFinite)) throw new Error('导出模型没有有效网格范围')
    const radius = Math.max(span.x, span.y, span.z, .1)
    scene.add(object); controls!.target.copy(center)
    camera.position.set(center.x + radius * 1.4, center.y + radius * .9, center.z + radius * 1.4)
    camera.near = Math.max(.001, radius / 1000); camera.far = radius * 100; camera.updateProjectionMatrix(); controls!.update()
    status.value = 'Blender 导出候选预览 · 尚未证明 CARLA 可运行'
  } catch (cause) {
    if (current === generation && !closed) { release(object); object = undefined; status.value = cause instanceof Error ? cause.message : '模型预览失败' }
  }
}
onMounted(() => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x101b24)
    camera = new THREE.PerspectiveCamera(42, 1, .01, 1000)
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2)); renderer.outputColorSpace = THREE.SRGBColorSpace
    host.value!.appendChild(renderer.domElement); controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xd9efff, 0x45594f, 2.2))
    const light = new THREE.DirectionalLight(0xffffff, 2.5); light.position.set(4, 8, 5); scene.add(light)
    resize = new ResizeObserver(() => {
      if (!renderer || !host.value) return
      const rect = host.value.getBoundingClientRect(); renderer.setSize(rect.width, rect.height)
      camera.aspect = rect.width / Math.max(rect.height, 1); camera.updateProjectionMatrix()
    }); resize.observe(host.value!)
    const draw = () => { frame = requestAnimationFrame(draw); controls!.update(); renderer!.render(scene, camera) }; draw(); void load()
  } catch { status.value = '浏览器未提供图形加速，仍可查看真实处理报告及下载产物' }
})
watch(() => props.candidate, () => { void load() })
onBeforeUnmount(() => {
  closed = true; generation++; cancelAnimationFrame(frame); resize?.disconnect(); controls?.dispose()
  release(object); renderer?.dispose(); renderer?.domElement.remove()
})
</script>
<template><section class="candidate-preview"><div ref="host" class="canvas" aria-label="Blender 候选模型预览" /><p class="status" role="status">{{ status }}</p></section></template>
<style scoped>
.candidate-preview{position:relative;min-height:340px;border:1px solid #304858;border-radius:12px;overflow:hidden;background:#101b24}.canvas{position:absolute;inset:0}.canvas :deep(canvas){display:block}.status{position:absolute;left:14px;right:14px;bottom:0;margin:0;padding:12px;color:#b9cbd7;font-size:12px;background:#10212ddd;pointer-events:none}
</style>
