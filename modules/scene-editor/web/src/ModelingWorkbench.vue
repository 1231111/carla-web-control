<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { hideCollisionNodes } from './glbPreview'
import {
  AI_PROVIDERS, AI_ROUTE_LABEL, BLENDER_START_COPY, STATUS_LABELS, aiPlanStepView, aiProviderConfigured,
  aiProviderLabel, aiProviderNotice, defaultParams, defaultVehicleDynamics, modelingApi, routeLabel, sourceInfoRows,
  type AiProvider, type AiSpec, type ModelDraft, type ModelRoute, type ModelType, type ModelingSpecs,
  type VehicleDynamicsConfig,
} from './modeling'
import ModelingDynamicsPanel from './ModelingDynamicsPanel.vue'

const specs = ref<ModelingSpecs | null>(null)
const drafts = ref<ModelDraft[]>([])
const current = ref<ModelDraft | null>(null)
const error = ref(''), message = ref('正在连接建模服务…'), busy = ref(false)
const form = reactive({ name: '新建行人', type: 'person' as ModelType, route: 'parametric' as ModelRoute,
  aiPrompt: '', aiProvider: 'local-agent' as AiProvider })
// Backend-returned GLB preview state; never conflated with the procedural preview.
const glbState = reactive({ status: 'none' as 'none' | 'loading' | 'loaded' | 'failed',
  sha256: '', computedSha256: '', byteLength: 0, error: '', draftId: '' })
const previewSource = ref<'glb' | 'procedural'>('procedural')
const params = reactive<Record<string, number | string>>({})
const dynamics = ref<VehicleDynamicsConfig>(defaultVehicleDynamics())
const reviewNote = ref('')
const history = ref<string[]>([]), future = ref<string[]>([])
const viewport = ref<HTMLDivElement | null>(null)

const typeSpec = computed(() => specs.value?.types[form.type])
const statusLabel = computed(() => current.value ? STATUS_LABELS[current.value.status] ?? current.value.status : '未选择')
const editable = computed(() => !!current.value && ['draft', 'editing', 'validation_failed', 'rejected'].includes(current.value.status))
const aiNotice = computed(() => aiProviderNotice(form.aiProvider, specs.value))
const aiConfigured = computed(() => aiProviderConfigured(form.aiProvider, specs.value))
const currentSourceRows = computed(() => sourceInfoRows(current.value?.sourceInfo))
function currentAiSpec(): AiSpec | null {
  return form.route === 'ai' ? { prompt: form.aiPrompt.trim(), provider: form.aiProvider } : null
}
/** aiSpec only when changed: resending it makes the backend clear aiPlan/sourceInfo. */
function pendingAiSpec(): AiSpec | undefined {
  if (current.value?.route !== 'ai') return undefined
  const next = currentAiSpec()
  return next && (next.prompt !== (current.value.aiSpec?.prompt ?? '')
    || next.provider !== current.value.aiSpec?.provider) ? next : undefined
}
function requireAiPrompt(route: ModelRoute = form.route) {
  if (route === 'ai' && !form.aiPrompt.trim()) throw new Error('AI 建模须先填写文字规格（描述要生成的模型）')
}

function snapshot() { history.value.push(JSON.stringify(params)); if (history.value.length > 50) history.value.shift(); future.value = [] }
function undo() {
  const prev = history.value.pop(); if (!prev) return
  future.value.push(JSON.stringify(params)); Object.assign(params, JSON.parse(prev)); rebuild()
}
function redo() {
  const next = future.value.pop(); if (!next) return
  history.value.push(JSON.stringify(params)); Object.assign(params, JSON.parse(next)); rebuild()
}

async function refresh(selectId?: string) {
  const [specData, draftData] = await Promise.all([modelingApi.specs(), modelingApi.drafts()])
  specs.value = specData; drafts.value = draftData.drafts
  const target = draftData.drafts.find(d => d.id === (selectId ?? current.value?.id)) ?? draftData.drafts[0]
  if (target) select(target)
  message.value = specData.blender.available
    ? `Blender 已接入：${specData.blender.version}。CARLA 导入：${specData.carlaImport.detail}`
    : `Blender 未接入：${specData.blender.detail ?? ''}`
}
function select(draft: ModelDraft) {
  current.value = draft; form.name = draft.name; form.type = draft.type; form.route = draft.route
  form.aiPrompt = draft.aiSpec?.prompt ?? ''
  form.aiProvider = draft.aiSpec?.provider ?? 'local-agent'
  Object.keys(params).forEach(k => delete params[k]); Object.assign(params, draft.params)
  dynamics.value = JSON.parse(JSON.stringify(draft.dynamics ?? defaultVehicleDynamics()))
  history.value = []; future.value = []
  if (glbState.draftId !== draft.id) clearGlb()
  rebuild()
  // A generated draft's real asset is the backend GLB: load it over the procedural preview.
  if (draft.validation || ['ready_for_review', 'approved', 'published', 'validation_failed'].includes(draft.status)) {
    void loadBackendGlb(draft.id)
  }
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try { await action() } catch (cause) { error.value = cause instanceof Error ? cause.message : '操作失败' }
  finally { busy.value = false }
}
const create = () => run(async () => {
  if (!typeSpec.value) return
  requireAiPrompt()
  const draft = await modelingApi.create(form.name, form.type, form.route,
    Object.keys(params).length ? { ...params } : defaultParams(typeSpec.value, form.type),
    form.type === 'vehicle' ? JSON.parse(JSON.stringify(dynamics.value)) : null,
    currentAiSpec())
  await refresh(draft.id)
  message.value = draft.route === 'ai'
    ? `已创建${draft.typeLabel} AI 建模草稿（${aiProviderLabel(draft.aiSpec?.provider ?? form.aiProvider)}），点“提交生成与校验”开始生成`
    : `已创建${draft.typeLabel}草稿（${draft.route === 'blender' ? 'Blender 纯空白从0建模，无模板' : 'Web 参数化'}）`
})
const save = () => run(async () => {
  if (!current.value) return
  requireAiPrompt(current.value.route)
  const draft = await modelingApi.update(current.value.id, form.name, { ...params }, current.value.revision,
    current.value.type === 'vehicle' ? JSON.parse(JSON.stringify(dynamics.value)) : null,
    pendingAiSpec())
  await refresh(draft.id); message.value = '草稿已保存并读回'
})
const duplicate = () => run(async () => {
  if (!current.value) return
  const draft = await modelingApi.duplicate(current.value.id)
  await refresh(draft.id); message.value = '已复制为新变体草稿'
})
const openBlender = (referenceGuide = false) => run(async () => {
  if (!current.value) return
  const session = await modelingApi.blenderSession(current.value.id, referenceGuide)
  message.value = `${session.detail}（PID ${session.pid}，${session.blenderVersion}）`
  await refresh(current.value.id)
})
const submit = () => run(async () => {
  if (!current.value) return
  requireAiPrompt(current.value.route)
  if (editable.value) await modelingApi.update(current.value.id, form.name, { ...params }, current.value.revision,
    current.value.type === 'vehicle' ? JSON.parse(JSON.stringify(dynamics.value)) : null,
    pendingAiSpec())
  let draft: ModelDraft
  try {
    draft = await modelingApi.submit(current.value.id)
  } catch (cause) {
    // Failed generation still records aiPlan/sourceInfo server-side: show them.
    clearGlb()
    await refresh(current.value.id).catch(() => undefined)
    throw cause
  }
  clearGlb()
  await refresh(draft.id)
  message.value = draft.validation?.passed ? '校验通过，等待人工签核' : '校验失败，逐项原因见右侧报告'
})
const review = (decision: 'approved' | 'rejected') => run(async () => {
  if (!current.value) return
  const draft = await modelingApi.review(current.value.id, decision, reviewNote.value)
  await refresh(draft.id); message.value = decision === 'approved' ? '已签核，可发布' : '已驳回'
})
const publish = () => run(async () => {
  if (!current.value) return
  const draft = await modelingApi.publish(current.value.id)
  await refresh(draft.id); message.value = `已发布不可变版本 v${draft.publishedVersion}`
})
const importCarla = () => run(async () => {
  if (!current.value?.publishedVersion) return
  await modelingApi.importCarla(current.value.modelId, current.value.publishedVersion)
})
watch(() => form.route, () => rebuild())
watch(() => form.type, () => {
  if (current.value?.type === form.type) return
  if (typeSpec.value) { Object.keys(params).forEach(k => delete params[k]); Object.assign(params, defaultParams(typeSpec.value, form.type)) }
  rebuild()
})

// ---- Three.js parametric preview (preview only; final asset is Blender-generated) ----
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined, group: THREE.Group | undefined
let glbGroup: THREE.Group | undefined, glbMixer: THREE.AnimationMixer | undefined
let frame = 0, angle = 0.7, dragging: boolean = false, lastX = 0, glbGeneration = 0
const clock = new THREE.Clock()
function disposeObject(root: THREE.Object3D | undefined) {
  if (!root) return
  root.traverse(node => {
    const mesh = node as THREE.Mesh
    mesh.geometry?.dispose()
    for (const material of mesh.material ? (Array.isArray(mesh.material) ? mesh.material : [mesh.material]) : []) {
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) value.dispose()
      material.dispose()
    }
  })
  root.removeFromParent()
}
function clearGlb() {
  glbGeneration++
  glbMixer?.stopAllAction(); glbMixer = undefined
  disposeObject(glbGroup); glbGroup = undefined
  Object.assign(glbState, { status: 'none', sha256: '', computedSha256: '', byteLength: 0, error: '', draftId: '' })
  if (previewSource.value === 'glb') previewSource.value = 'procedural'
  if (group) group.visible = true
}
function showPreview(source: 'glb' | 'procedural') {
  previewSource.value = source
  if (group) group.visible = source === 'procedural'
  if (glbGroup) glbGroup.visible = source === 'glb'
  if (source === 'procedural') rebuild()
}
/** Load the real backend-returned GLB (GET .../drafts/{id}/model.glb) via GLTFLoader. */
async function loadBackendGlb(draftId: string) {
  const generation = ++glbGeneration
  Object.assign(glbState, { status: 'loading', error: '', draftId })
  try {
    const glb = await modelingApi.modelGlb(draftId)
    if (generation !== glbGeneration) return
    const manager = new THREE.LoadingManager()
    manager.setURLModifier(url => {
      if (!url.startsWith('blob:') && !url.startsWith('data:')) throw new Error('回传 GLB 引用了外部文件，拒绝加载')
      return url
    })
    const loaded = await new GLTFLoader(manager).parseAsync(glb.bytes, '')
    hideCollisionNodes(loaded.scene) // 碰撞占位体不渲染，GLB 本体与节点保留
    if (generation !== glbGeneration || !scene) { disposeObject(loaded.scene); return }
    const box = new THREE.Box3().setFromObject(loaded.scene)
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
    if (box.isEmpty() || ![size.x, size.y, size.z].every(Number.isFinite)) {
      disposeObject(loaded.scene); throw new Error('回传 GLB 没有有效网格范围，拒绝预览')
    }
    glbMixer?.stopAllAction(); disposeObject(glbGroup)
    glbGroup = new THREE.Group(); glbGroup.add(loaded.scene); scene.add(glbGroup)
    if (loaded.animations.length) {
      glbMixer = new THREE.AnimationMixer(loaded.scene)
      loaded.animations.forEach(clip => glbMixer!.clipAction(clip).play())
    } else glbMixer = undefined
    const dist = Math.max(size.x, size.y, size.z) * 1.9 + 2
    if (camera) { camera.position.set(center.x + dist * 0.7, center.y + dist * 0.5, center.z + dist * 0.7); camera.lookAt(center) }
    Object.assign(glbState, { status: 'loaded', sha256: glb.sha256 ?? '', computedSha256: glb.computedSha256 ?? '',
      byteLength: glb.byteLength, error: '', draftId })
    showPreview('glb')
  } catch (cause) {
    if (generation !== glbGeneration) return
    Object.assign(glbState, { status: 'failed', draftId,
      error: cause instanceof Error ? cause.message : '回传 GLB 加载失败' })
    showPreview('procedural')
  }
}
function mat(color: string | number, rough = 0.6, metal = 0) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal })
}
function box(parent: THREE.Group, size: number[], pos: number[], material: THREE.Material) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(size[0], size[2], size[1]), material)
  mesh.position.set(pos[0], pos[2], -pos[1]); mesh.castShadow = true; parent.add(mesh); return mesh
}
function cyl(parent: THREE.Group, radius: number, depth: number, pos: number[], material: THREE.Material, axis: 'y' | 'z' = 'y') {
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, depth, 28), material)
  if (axis === 'z') mesh.rotation.x = Math.PI / 2
  mesh.position.set(pos[0], pos[2], -pos[1]); mesh.castShadow = true; parent.add(mesh); return mesh
}
function rebuild() {
  if (!scene) return
  disposeObject(group)
  const root = new THREE.Group(); group = root; scene.add(root)
  root.visible = previewSource.value === 'procedural'
  if (form.route === 'blender') {
    if (camera && previewSource.value === 'procedural') { camera.position.set(6, 4, 6); camera.lookAt(0, 0, 0) }
    return
  }
  const p = params as Record<string, number>, color = String(params.color ?? '#2563eb')
  if (form.type === 'person') {
    const h = p.height ?? 1.75, b = p.build ?? 1
    box(root, [0.2 * b, 0.34 * b, h * 0.34], [0, 0, h * 0.68], mat(color, 0.85))
    const head = new THREE.Mesh(new THREE.SphereGeometry(h * 0.075, 24, 16), mat('#d9a07a', 0.7))
    head.position.set(0, h * 0.93, 0); root.add(head)
    for (const side of [1, -1]) {
      cyl(root, 0.055 * b, h * 0.24, [0, side * 0.34 * b, h * 0.71], mat(color, 0.85))
      cyl(root, 0.075 * b, h * 0.26, [0, side * 0.12 * b, h * 0.4], mat('#232936', 0.9))
      cyl(root, 0.055 * b, h * 0.26, [0, side * 0.13 * b, h * 0.16], mat('#232936', 0.9))
    }
  } else if (form.type === 'vehicle') {
    const l = p.length ?? 4.7, w = p.width ?? 1.86, h = p.height ?? 1.48, r = p.wheelRadius ?? 0.33
    const profile = new THREE.Shape()
    profile.moveTo(-l / 2, h * 0.18); profile.lineTo(-l / 2, h * 0.62)
    profile.quadraticCurveTo(-l * 0.42, h * 0.66, -l * 0.30, h * 0.68)
    profile.lineTo(-l * 0.16, h * 0.98); profile.quadraticCurveTo(0, h * 1.02, l * 0.14, h * 0.96)
    profile.lineTo(l * 0.30, h * 0.66); profile.quadraticCurveTo(l * 0.46, h * 0.62, l / 2, h * 0.52)
    profile.lineTo(l / 2, h * 0.20); profile.quadraticCurveTo(0, h * 0.10, -l / 2, h * 0.18)
    const bodyGeo = new THREE.ExtrudeGeometry(profile, { depth: w * 0.92, bevelEnabled: true, bevelThickness: 0.05, bevelSize: 0.05, bevelSegments: 3 })
    const bodyMesh = new THREE.Mesh(bodyGeo, mat(color, 0.32, 0.65))
    bodyMesh.position.z = -w * 0.46; bodyMesh.castShadow = true; root.add(bodyMesh)
    const glassProfile = new THREE.Shape()
    glassProfile.moveTo(-l * 0.27, h * 0.68); glassProfile.lineTo(-l * 0.14, h * 0.95)
    glassProfile.quadraticCurveTo(0, h * 0.99, l * 0.12, h * 0.94)
    glassProfile.lineTo(l * 0.26, h * 0.68); glassProfile.closePath()
    const glassGeo = new THREE.ExtrudeGeometry(glassProfile, { depth: w * 1.0, bevelEnabled: true, bevelThickness: 0.03, bevelSize: 0.03, bevelSegments: 2 })
    const glassMesh = new THREE.Mesh(glassGeo, mat('#101a26', 0.12, 0.5))
    glassMesh.position.z = -w * 0.5; root.add(glassMesh)
    for (const side of [1, -1]) {
      box(root, [0.07, w * 0.22, 0.11], [l / 2 - 0.01, side * w * 0.31, h * 0.44], mat('#fff2cc', 0.25))
      box(root, [0.07, w * 0.22, 0.09], [-l / 2 + 0.01, side * w * 0.31, h * 0.5], mat('#991b1b', 0.3))
    }
    for (const x of [(p.wheelbase ?? 2.8) / 2, -(p.wheelbase ?? 2.8) / 2])
      for (const y of [(p.track ?? 1.6) / 2, -(p.track ?? 1.6) / 2]) {
        cyl(root, r, p.wheelWidth ?? 0.23, [x, y, r], mat('#0a0a0a', 0.95), 'z')
        cyl(root, r * 0.55, (p.wheelWidth ?? 0.23) + 0.02, [x, y, r], mat('#a8b0ba', 0.3, 0.9), 'z')
      }
  } else if (form.type === 'traffic-light') {
    const pole = p.poleHeight ?? 4.2, arm = p.armLength ?? 2.5, lr = p.lampRadius ?? 0.14
    cyl(root, 0.09, pole, [0, 0, pole / 2], mat('#404854', 0.4, 0.8))
    const armMesh = cyl(root, 0.06, arm, [arm / 2, 0, pole], mat('#404854', 0.4, 0.8))
    armMesh.rotation.z = Math.PI / 2
    box(root, [lr * 2.6, lr * 2.4, lr * 6.4], [arm, 0, pole - 0.25 - lr * 2.6], mat('#0d0d0f', 0.7))
    ;['#d91515', '#f2bf1a', '#1acc40'].forEach((c, i) => {
      const lamp = cyl(root, lr, 0.05, [arm + lr * 1.35, 0, pole - 0.25 - lr - i * lr * 2.2], mat(c, 0.3), 'z')
      lamp.rotation.set(0, 0, Math.PI / 2)
    })
  } else if (form.type === 'building') {
    const l = p.length ?? 18, w = p.width ?? 12, h = p.height ?? 15, floors = p.floors ?? 4
    box(root, [l, w, h], [0, 0, h / 2], mat(color, 0.9))
    for (let f = 0; f < floors; f++)
      for (let c = 0; c < Math.max(2, Math.floor(l / 2.2)); c++)
        box(root, [1.1, 0.06, h / floors * 0.5],
          [-l / 2 + l * (c + 0.5) / Math.max(2, Math.floor(l / 2.2)), w / 2 + 0.03, h * (f + 0.55) / floors],
          mat('#598cb3', 0.2, 0.3))
  } else {
    const l = p.length ?? 2, w = p.width ?? 0.5, h = p.height ?? 0.8
    box(root, [l, w, h], [0, 0, h / 2], mat(color, 0.8))
    for (let i = 0; i < Math.max(2, Math.floor(l / 0.5)); i++)
      box(root, [l / Math.max(2, Math.floor(l / 0.5)) * 0.45, 0.04, h * 0.8],
        [-l / 2 + l * (i + 0.5) / Math.max(2, Math.floor(l / 0.5)), w / 2 + 0.02, h / 2], mat('#d9261a', 0.7))
  }
  const size = new THREE.Box3().setFromObject(root).getSize(new THREE.Vector3())
  const dist = Math.max(size.x, size.y, size.z) * 1.9 + 2
  if (camera && previewSource.value === 'procedural') {
    camera.position.set(Math.cos(angle) * dist, dist * 0.55, Math.sin(angle) * dist); camera.lookAt(0, size.y / 2, 0)
  }
}
onMounted(async () => {
  if (viewport.value) {
    renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    renderer.shadowMap.enabled = true
    viewport.value.appendChild(renderer.domElement)
    scene = new THREE.Scene(); scene.background = new THREE.Color('#0b1120')
    camera = new THREE.PerspectiveCamera(45, 1, 0.1, 500)
    scene.add(new THREE.HemisphereLight(0xdbeafe, 0x1e293b, 1.1))
    const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(8, 14, 6); sun.castShadow = true; scene.add(sun)
    const ground = new THREE.Mesh(new THREE.CircleGeometry(16, 48), mat('#131c2a', 1))
    ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground)
    scene.add(new THREE.GridHelper(40, 40, 0x334155, 0x1e293b))
    const resize = () => {
      const el = viewport.value; if (!el || !renderer || !camera) return
      renderer.setSize(el.clientWidth, el.clientHeight)
      camera.aspect = el.clientWidth / Math.max(el.clientHeight, 1); camera.updateProjectionMatrix()
    }
    new ResizeObserver(resize).observe(viewport.value); resize()
    const loop = () => {
      frame = requestAnimationFrame(loop)
      glbMixer?.update(clock.getDelta())
      renderer?.render(scene!, camera!)
    }
    loop()
  }
  try { await refresh() } catch (cause) { error.value = cause instanceof Error ? cause.message : '建模服务未连接' }
})
function onPointerDown(event: PointerEvent) { dragging = true; lastX = event.clientX }
function onPointerMove(event: PointerEvent) {
  if (!dragging) return
  angle += (event.clientX - lastX) * 0.01; lastX = event.clientX
  if (previewSource.value === 'glb' && glbGroup) glbGroup.rotation.y = angle
  else rebuild()
}
onBeforeUnmount(() => { cancelAnimationFrame(frame); clearGlb(); disposeObject(group); renderer?.dispose() })
</script>

<template>
  <main class="workbench">
    <header>
      <a href="/compose">〈 场景编辑</a>
      <h1>建模工作台</h1>
      <span class="status">{{ current ? `${current.name} · ${statusLabel}` : '未选择草稿' }}</span>
      <span class="spacer" />
      <span class="engine">CARLA 导入 blocked · engineVerified=false</span>
    </header>
    <aside class="left">
      <h2>新建模型</h2>
      <label>名称<input v-model="form.name" maxlength="80" /></label>
      <label>类型
        <select v-model="form.type">
          <option v-for="(spec, key) in specs?.types" :key="key" :value="key">{{ spec.label }}</option>
        </select>
      </label>
      <label>路线
        <select v-model="form.route">
          <option value="parametric">Web 参数化建模</option>
          <option value="blender">{{ BLENDER_START_COPY.route }}</option>
          <option value="ai">{{ AI_ROUTE_LABEL }}</option>
        </select>
      </label>
      <template v-if="form.route === 'ai'">
        <label>生成方式（provider）
          <select v-model="form.aiProvider">
            <option v-for="provider in AI_PROVIDERS" :key="provider.value" :value="provider.value">
              {{ provider.label }}{{ aiProviderConfigured(provider.value, specs) ? '' : ' · 未配置' }}
            </option>
          </select>
        </label>
        <p class="muted" :class="{ warn: !aiConfigured }">{{ aiNotice }}</p>
        <label>文字规格（描述要生成的模型）
          <textarea v-model="form.aiPrompt" rows="5" maxlength="1000"
            placeholder="例：一辆红色四门轿车，流线型车身，深色玻璃，银色轮毂，前后灯齐全" />
        </label>
        <p class="muted">结构化参数沿用右侧现有配置并一并提交：类型与尺寸{{ form.type === 'vehicle' ? '、轴距/轮距、动力学' : '' }}{{ form.type === 'person' ? '、骨骼动画（站立/行走/跑步）' : '' }}{{ form.type === 'traffic-light' ? '、灯头数量与灯面半径' : '' }}。文字规格与结构化参数冲突时以结构化参数和后端校验报告为准。</p>
      </template>
      <button class="primary" :disabled="busy" @click="create">新建草稿</button>
      <h2>草稿与版本</h2>
      <button v-for="draft in drafts" :key="draft.id" class="draft"
        :class="{ active: current?.id === draft.id }" @click="select(draft)">
        <b>{{ draft.name }}</b>
        <span>{{ draft.typeLabel }} · {{ routeLabel(draft.route) }} ·
          {{ STATUS_LABELS[draft.status] ?? draft.status }}{{ draft.publishedVersion ? ` · v${draft.publishedVersion}` : '' }}</span>
      </button>
      <p v-if="!drafts.length" class="muted">暂无草稿，先新建一个模型。</p>
    </aside>
    <section class="viewport-wrap">
      <div ref="viewport" class="viewport"
        @pointerdown="onPointerDown" @pointerup="dragging = false"
        @pointerleave="dragging = false" @pointermove="onPointerMove" />
      <div class="preview-switch" v-if="current">
        <button :class="{ active: previewSource === 'glb' }" :disabled="glbState.status === 'loading'"
          @click="glbState.status === 'loaded' ? showPreview('glb') : loadBackendGlb(current.id)">
          {{ glbState.status === 'loading' ? '正在加载回传 GLB…' : '后端回传 GLB' }}
        </button>
        <button :class="{ active: previewSource === 'procedural' }" @click="showPreview('procedural')">程序化预览</button>
      </div>
      <div class="hint" :class="{ fail: glbState.status === 'failed' && previewSource === 'procedural' }">{{
        previewSource === 'glb'
          ? `后端回传 GLB 真实预览（${glbState.byteLength} 字节）· 拖动旋转 · 非程序化预览`
          : glbState.status === 'failed'
            ? `回传 GLB 加载失败：${glbState.error}（当前为程序化预览，不是生成结果）`
            : glbState.status === 'loading' ? '正在下载并解析后端回传 GLB…'
            : form.route === 'blender'
              ? '纯空白从0建模 · 无模板 · 打开 Blender 后全部由你搭建'
              : form.route === 'ai'
                ? '程序化预览仅供参数确认 · 提交生成后自动加载后端回传 GLB 真实预览'
                : '拖动旋转预览 · 预览仅供参数确认，最终资产由 Blender 生成并回读校验' }}</div>
    </section>
    <aside class="right">
      <h2>参数</h2>
      <template v-if="typeSpec">
        <label v-for="(spec, key) in typeSpec.params" :key="key" class="param">
          <span>{{ spec.label }} <em>{{ params[key] }}{{ spec.unit }}</em></span>
          <input type="range" :min="spec.min" :max="spec.max" :step="spec.step"
            :value="params[key]" :disabled="!editable && !!current"
            @input="snapshot(); params[key] = Number(($event.target as HTMLInputElement).value); rebuild()" />
          <input type="number" :min="spec.min" :max="spec.max" :step="spec.step"
            :value="params[key]" :disabled="!editable && !!current"
            @change="snapshot(); params[key] = Number(($event.target as HTMLInputElement).value); rebuild()" />
        </label>
        <label v-if="typeSpec.color" class="param"><span>颜色</span>
          <input type="color" :value="params.color" @input="params.color = ($event.target as HTMLInputElement).value; rebuild()" />
        </label>
        <label v-if="typeSpec.animation" class="param"><span>动画</span>
          <select v-model="params.animation">
            <option value="stand">站立</option><option value="walk">行走</option><option value="run">跑步</option>
          </select>
        </label>
      </template>
      <ModelingDynamicsPanel v-if="form.type === 'vehicle' && specs"
        v-model="dynamics" :specs="specs.dynamics" :geometry="params"
        :editable="editable || !current" />
      <div class="row">
        <button :disabled="!history.length" @click="undo">撤销</button>
        <button :disabled="!future.length" @click="redo">重做</button>
        <button :disabled="busy || !editable" @click="save">保存草稿</button>
        <button :disabled="busy || !current" @click="duplicate">复制变体</button>
      </div>
      <h2>建模与闭环</h2>
      <button class="primary" :disabled="busy || !current" @click="openBlender(false)">{{ BLENDER_START_COPY.open }}</button>
      <p class="muted">无源文件时打开纯空白 .blend：没有车身、骨骼、轮位、灯位、碰撞占位或集合模板，只有平台插件和项目元数据，全部由你从 0 建。已有源文件时打开原文件，不覆盖。在 Blender 左侧 AWHIL建模 面板保存、提交校验。</p>
      <button :disabled="busy || !current" @click="openBlender(true)">{{ BLENDER_START_COPY.reference }}</button>
      <p class="muted">只有你主动点此按钮（或 Blender 面板按钮）才添加原引导骨架。辅助参考不是模型，也不是从0模板，提交校验和导出都会排除。</p>
      <button class="primary" :disabled="busy || !current" @click="submit">提交生成与校验</button>
      <template v-if="current?.route === 'ai'">
        <h2>AI 生成规格</h2>
        <p class="muted">生成方式：{{ aiProviderLabel(current.aiSpec?.provider) }}</p>
        <p class="muted">文字规格：{{ current.aiSpec?.prompt || '（后端未回传）' }}</p>
        <h2>AI 生成计划（aiPlan）</h2>
        <ol v-if="current.aiPlan?.length" class="plan">
          <li v-for="(step, index) in current.aiPlan" :key="index"
            :class="{ fail: aiPlanStepView(step, index).failed }">
            <b>{{ index + 1 }}. {{ aiPlanStepView(step, index).title }}</b>
            <span v-if="aiPlanStepView(step, index).status"> · {{ aiPlanStepView(step, index).status }}</span>
            <span v-if="aiPlanStepView(step, index).detail" class="plan-detail">{{ aiPlanStepView(step, index).detail }}</span>
          </li>
        </ol>
        <p v-else class="muted">后端尚未回传 aiPlan（提交生成后逐项显示每一步）。</p>
      </template>
      <div v-if="current?.validation" class="checks">
        <p v-for="check in current.validation.checks" :key="check.name" :class="{ fail: !check.passed }">
          {{ check.passed ? '✓' : '✗' }} {{ check.name }}：{{ check.detail }}
        </p>
      </div>
      <template v-if="current && (currentSourceRows.length || current.modelSha256 || current.sourceSha256 || glbState.draftId === current.id)">
        <h2>来源与哈希</h2>
        <p v-for="row in currentSourceRows" :key="row.label" class="source-row">
          <span>{{ row.label }}</span><code>{{ row.value }}</code>
        </p>
        <p v-if="current.modelSha256" class="source-row"><span>模型 SHA-256（草稿）</span><code>{{ current.modelSha256 }}</code></p>
        <p v-if="current.sourceSha256" class="source-row"><span>源文件 SHA-256（草稿）</span><code>{{ current.sourceSha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.sha256" class="source-row">
          <span>X-Model-Sha256（响应头）</span><code>{{ glbState.sha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.computedSha256" class="source-row">
          <span>GLB 本地复算 SHA-256</span><code>{{ glbState.computedSha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.status === 'loaded' && !glbState.computedSha256" class="muted">
          当前浏览器环境不支持本地复算哈希，仅显示响应头 X-Model-Sha256。</p>
        <p v-if="glbState.draftId === current.id && glbState.status === 'failed'" class="muted warn">
          回传 GLB 加载失败：{{ glbState.error }}</p>
      </template>
      <label>签核备注<input v-model="reviewNote" maxlength="500" /></label>
      <div class="row">
        <button :disabled="busy || current?.status !== 'ready_for_review'" @click="review('approved')">人工签核通过</button>
        <button :disabled="busy || current?.status !== 'ready_for_review'" @click="review('rejected')">驳回</button>
      </div>
      <button :disabled="busy || current?.status !== 'approved'" @click="publish">发布不可变版本</button>
      <a v-if="current && ['ready_for_review', 'approved', 'published'].includes(current.status)"
        :href="`/api/v1/scene-editor/modeling/drafts/${current.id}/package`">下载资产包（.blend/GLB/FBX/清单/校验）</a>
      <button :disabled="busy || !current?.publishedVersion" @click="importCarla">导入 CARLA</button>
    </aside>
    <footer>
      <span v-if="error" class="error">{{ error }}</span><span v-else>{{ message }}</span>
    </footer>
  </main>
</template>

<style scoped>
.workbench { display: grid; height: 100vh; color: #f8fafc; background: #0b1120;
  grid-template: "head head head" 52px "left view right" 1fr "foot foot foot" 36px / 280px 1fr 340px;
  font-family: system-ui, "Microsoft YaHei", sans-serif; }
header { grid-area: head; display: flex; align-items: center; gap: 16px; padding: 0 16px; background: #111827; }
header h1 { font-size: 18px; margin: 0; } header a { color: #38bdf8; text-decoration: none; }
.spacer { flex: 1; } .status { color: #94a3b8; } .engine { color: #f59e0b; font-size: 13px; }
aside { overflow-y: auto; padding: 14px; background: #111827; display: flex; flex-direction: column; gap: 10px; }
.left { grid-area: left; } .right { grid-area: right; }
aside h2 { font-size: 14px; color: #94a3b8; margin: 8px 0 0; }
label { display: flex; flex-direction: column; gap: 5px; font-size: 13px; color: #cbd5e1; }
input, select, textarea { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 7px 9px; font: inherit; }
textarea { resize: vertical; line-height: 1.5; }
button { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 8px 12px; cursor: pointer; }
button:disabled { opacity: .45; cursor: not-allowed; }
button.primary { background: #2563eb; border-color: #2563eb; }
.draft { text-align: left; display: flex; flex-direction: column; gap: 3px; }
.draft span { color: #94a3b8; font-size: 12px; } .draft.active { border-color: #38bdf8; }
.viewport-wrap { grid-area: view; position: relative; min-width: 0; }
.viewport { position: absolute; inset: 0; cursor: grab; } .viewport :deep(canvas) { display: block; }
.hint { position: absolute; left: 50%; bottom: 14px; transform: translateX(-50%); background: rgba(17,24,39,.85);
  padding: 6px 14px; border-radius: 999px; color: #cbd5e1; font-size: 13px; max-width: 92%; text-align: center; }
.hint.fail { color: #f87171; }
.preview-switch { position: absolute; top: 12px; left: 50%; transform: translateX(-50%); display: flex; gap: 6px; z-index: 2; }
.preview-switch button.active { background: #2563eb; border-color: #38bdf8; }
.muted.warn { color: #f59e0b; }
.plan { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: #cbd5e1; }
.plan li.fail { color: #f87171; } .plan-detail { display: block; color: #94a3b8; word-break: break-all; }
.source-row { margin: 0; font-size: 12px; color: #94a3b8; display: flex; flex-direction: column; gap: 2px; }
.source-row code { color: #cbd5e1; word-break: break-all; font-size: 11px; }
.param span { display: flex; justify-content: space-between; } .param em { color: #38bdf8; font-style: normal; }
.row { display: flex; gap: 8px; flex-wrap: wrap; } .row button { flex: 1; }
.muted { color: #94a3b8; font-size: 12px; line-height: 1.6; margin: 0; }
.checks p { margin: 4px 0; font-size: 12px; color: #4ade80; word-break: break-all; }
.checks p.fail { color: #f87171; }
.right a { color: #38bdf8; font-size: 13px; }
footer { grid-area: foot; display: flex; align-items: center; padding: 0 16px; background: #111827;
  color: #cbd5e1; font-size: 13px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
footer .error { color: #f87171; }
</style>
