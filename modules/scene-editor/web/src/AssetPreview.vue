<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { createAssetPreviewLoader, disposeAssetModel, parseAssetModel } from './assetPreviewModel'
import type { ActorAssetRecord } from './assetTypes'

const props = defineProps<{ asset?: ActorAssetRecord | null; bytes?: Uint8Array | null; previewDirection?: readonly [number, number, number] }>()
const host = ref<HTMLDivElement>(), status = ref('请选择已登记资产'), error = ref('')
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls | undefined, observer: ResizeObserver | undefined, raf = 0
let environment: THREE.WebGLRenderTarget | undefined
let loader: ReturnType<typeof createAssetPreviewLoader<THREE.Group>> | undefined, active: THREE.Group | null = null
function select() { if (loader) return props.bytes ? loader.selectBytes(props.bytes) : loader.select(props.asset ?? null) }
function fit() {
  if (!active || !controls) return
  const box = new THREE.Box3().setFromObject(active)
  if (box.isEmpty() || !Number.isFinite(box.max.lengthSq() + box.min.lengthSq())) throw new Error('模型几何为空或坐标无效')
  const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3()), span = Math.max(size.x, size.y, size.z, .1)
  const direction = new THREE.Vector3(...(props.previewDirection || [1.4, .8, 1.4] as const)).normalize(), right = new THREE.Vector3().crossVectors(camera.up, direction).normalize(), up = new THREE.Vector3().crossVectors(direction, right)
  const vertical = Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2), horizontal = vertical * camera.aspect
  let distance = .1
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    const corner = new THREE.Vector3(x, y, z).sub(center), depth = corner.dot(direction)
    distance = Math.max(distance, depth + Math.abs(corner.dot(right)) / horizontal, depth + Math.abs(corner.dot(up)) / vertical)
  }
  controls.target.copy(center); camera.position.copy(center).addScaledVector(direction, distance * 1.12)
  camera.near = span / 1000; camera.far = span * 100; camera.updateProjectionMatrix(); controls.update()
}
onMounted(() => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x13212a)
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(window.devicePixelRatio); renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    const studio = new RoomEnvironment(renderer), pmrem = new THREE.PMREMGenerator(renderer)
    environment = pmrem.fromScene(studio, .04); scene.environment = environment.texture
    studio.dispose(); pmrem.dispose()
    host.value!.appendChild(renderer.domElement); camera = new THREE.PerspectiveCamera(42, 1, .01, 1000)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xd8ecff, 0x40504f, 2.2))
    const key = new THREE.DirectionalLight(0xffffff, 2.5); key.position.set(4, 8, 5); scene.add(key)
    observer = new ResizeObserver(() => { const r = host.value!.getBoundingClientRect(); renderer!.setSize(r.width, r.height); camera.aspect = r.width / Math.max(r.height, 1); camera.updateProjectionMatrix() }); observer.observe(host.value!)
    loader = createAssetPreviewLoader({ parse: parseAssetModel, release: disposeAssetModel,
      onModel: model => {
        active = model
        if (model) {
          scene.add(model)
          try { fit() } catch { active = null; throw new Error('模型几何无效') }
        }
      }, onStatus: (message, failure = '') => { status.value = message; error.value = failure },
    })
    const draw = () => { raf = requestAnimationFrame(draw); controls!.update(); renderer!.render(scene, camera) }; draw(); void select()
  } catch { status.value = '三维预览不可用'; error.value = '浏览器未提供图形加速，未伪造资产画面' }
})
watch([() => props.asset, () => props.bytes], () => { void select() })
onBeforeUnmount(() => { loader?.close(); cancelAnimationFrame(raf); observer?.disconnect(); controls?.dispose(); environment?.dispose(); renderer?.dispose(); renderer?.domElement.remove() })
</script>
<template>
  <div class="preview-frame">
    <div ref="host" class="preview" aria-label="真实资产只读预览" />
    <div class="preview-state"><span>{{ status }}</span><button v-if="active" @click="fit">适配模型</button></div>
    <p v-if="error" class="preview-error" role="alert">{{ error }}</p>
  </div>
</template>
<style scoped>
.preview-frame{position:relative;min-height:360px;overflow:hidden;border-radius:12px;background:#13212a}.preview{position:absolute;inset:0}.preview :deep(canvas){display:block;width:100%;height:100%;touch-action:none}.preview-state{position:absolute;left:16px;bottom:14px;right:16px;color:#b8cad5;font-size:12px;display:flex;align-items:center;justify-content:space-between;gap:12px}.preview-state button{border:0;border-radius:6px;padding:6px 10px;background:#274452;color:#cbe4ee;cursor:pointer}.preview-error{position:absolute;left:16px;right:16px;top:18px;margin:0;padding:9px 11px;border-radius:7px;background:#512927dd;color:#ffd0c6;font-size:12px}
</style>
