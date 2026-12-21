<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { useActorAssets } from './assetTypes'
import { addActor, alignActors, copyActors, createComposerState, postDocument, removeActors, snapshot, undo, redo, updateActor, validateComposer, type SceneActor } from './sceneComposer'
import { geometryBounds, type RoadArtifact } from './roads'
import { consumeRoadForComposer, roadDigest, verifyRoadArtifact } from './toolRoadTransfer'
import { ActorObjectLoader, disposeObject, makeRoadMeshes } from './composerViewport'
import VehicleDynamicsSummary from './VehicleDynamicsSummary.vue'

const state = reactive(createComposerState()), assets = useActorAssets()
const selected = computed(() => state.actors.find(actor => state.selectedIds.includes(actor.id)))
const status = ref('从道路制作页选择“用于场景编排”，载入 roadgen 的真实路网')
const error = ref(''), settings = ref(false), host = ref<HTMLDivElement>()
const roadSha = ref(''), chosenAsset = ref(''), placing = ref<SceneActor['role'] | null>(null)
const activeRoad = shallowRef<RoadArtifact | null>(null)
const lifecycle = new AbortController()
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls | undefined, observer: ResizeObserver | undefined, raf = 0, closed = false
let models: ActorObjectLoader | undefined, roadGeneration = 0
let bindingRequest: AbortController | undefined
const actorRoot = new THREE.Group(), roadRoot = new THREE.Group(), routeRoot = new THREE.Group()
const ray = new THREE.Raycaster(), pointer = new THREE.Vector2()
const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), intersection = new THREE.Vector3()
let dragging: { pointerId: number; actorId: string; offset: THREE.Vector3; original: SceneActor['pose'] } | null = null

function clear(group: THREE.Group) { for (const object of [...group.children]) disposeObject(object) }
function setError(cause: unknown, fallback = '编排操作失败') { error.value = cause instanceof Error ? cause.message : fallback }
function renderRoutes() {
  clear(routeRoot)
  for (const actor of state.actors) {
    if (actor.route.length < 2) continue
    const points = actor.route.map(point => new THREE.Vector3(point.x, point.z + .08, -point.y))
    routeRoot.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),
      new THREE.LineBasicMaterial({ color: state.selectedIds.includes(actor.id) ? 0x70d7ff : 0x627d8e })))
  }
}
function render() { if (!closed) { models?.sync(); if (scene) renderRoutes() } }
function fitRoad() {
  const bounds = activeRoad.value && geometryBounds(activeRoad.value.preview)
  if (!bounds || !controls) return
  controls.target.set(bounds.x, 0, -bounds.y)
  camera.position.set(bounds.x + bounds.span * .25, bounds.span * .8, -bounds.y + bounds.span * .55)
  camera.far = Math.max(2000, bounds.span * 10); camera.updateProjectionMatrix(); controls.update()
}
async function useRoad(artifact: RoadArtifact) {
  const generation = ++roadGeneration
  activeRoad.value = artifact; state.road = null; roadSha.value = artifact.sha256
  clear(roadRoot); roadRoot.add(makeRoadMeshes(artifact.preview)); fitRoad()
  status.value = artifact.storageVerified
    ? '真实路网已载入，正在复核主平台道路原件…'
    : '真实路网已载入，可放置资产。道路尚未登记，请先在道路制作页保存原件再交接'
  if (!artifact.storageVerified) return
  const response = await fetch('/api/v1/scenarios/source-files/' + artifact.sha256 + '/original',
    { credentials: 'same-origin', redirect: 'error', signal: lifecycle.signal })
  if (!response.ok) throw new Error('主平台道路原件无法读回，当前只保留预览')
  const bytes = new Uint8Array(await response.arrayBuffer())
  if (await roadDigest(bytes) !== artifact.sha256) throw new Error('主平台道路原件与当前路网不一致，当前只保留预览')
  if (closed || generation !== roadGeneration) return
  state.road = JSON.parse(JSON.stringify(artifact.road))
  status.value = 'roadgen 路网与主平台原件一致。点击路面放置资产，拖动模型调整位置；CARLA 加载未验'
}
async function bindRoad() {
  error.value = ''
  bindingRequest?.abort()
  const request = bindingRequest = new AbortController()
  const signal = AbortSignal.any([lifecycle.signal, request.signal])
  roadGeneration++
  try {
    if (!/^[0-9a-f]{64}$/.test(roadSha.value)) throw new Error('道路摘要须为已保存的64位SHA-256')
    const digest = roadSha.value
    const response = await fetch('/api/v1/scenarios/source-files/' + digest + '/original',
      { credentials: 'same-origin', redirect: 'error', signal })
    if (!response.ok) throw new Error('主平台中未找到道路原件')
    const raw = new Uint8Array(await response.arrayBuffer())
    if (raw.byteLength > 2 * 1024 * 1024 || await roadDigest(raw) !== digest) throw new Error('道路原件摘要不一致或超过 2 MiB')
    const xodr = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw)
    const checked = await fetch('/api/v1/scene-editor/roads/import', { method: 'POST',
      credentials: 'same-origin', redirect: 'error', signal,
      headers: { 'content-type': 'application/json' }, body: JSON.stringify({ xodr, sha256: digest, roadMu: .8, segments: [] }) })
    const envelope = await checked.json()
    if (!checked.ok || envelope.code !== 0) throw new Error(envelope.message || '道路解析或几何校验失败')
    const artifact = await verifyRoadArtifact(envelope.data)
    if (signal.aborted) return
    await useRoad({ ...artifact, storageVerified: true })
    if (!signal.aborted) settings.value = false
  } catch (cause) { if (!closed && !signal.aborted) setError(cause, '道路绑定失败') }
}
function chooseActor(id: string, append = false) {
  state.selectedIds = append ? (state.selectedIds.includes(id) ? state.selectedIds.filter(value => value !== id) : [...state.selectedIds, id]) : [id]
}
function beginPlacement(role: SceneActor['role']) {
  error.value = ''
  if (!activeRoad.value) { error.value = '请先从道路制作页载入真实路网'; return }
  const asset = assets.assets.value.find(value => value.assetId === chosenAsset.value && value.available)
  if (!asset) { error.value = '请从主平台选择已登记且原件可用的资产'; return }
  if (role === 'ego' && state.actors.some(actor => actor.role === 'ego')) { error.value = '场景只能有一辆主车'; return }
  if ((role === 'static') !== ['traffic-light', 'obstacle'].includes(asset.kind)) {
    error.value = '交通灯和障碍物使用静态对象，车辆和行人使用主车或参与者'; return
  }
  placing.value = role
  status.value = '点击真实道路表面放置“' + asset.name + '”，按 Esc 取消'
}
function setRay(event: PointerEvent) {
  if (!renderer) return
  const rect = renderer.domElement.getBoundingClientRect()
  pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1)
  ray.setFromCamera(pointer, camera)
}
function roadHeading(x: number, y: number) {
  let best = Infinity, heading = 0
  for (const road of activeRoad.value?.preview.roads || []) for (const lane of road.lanes) {
    if (lane.type !== 'driving') continue
    for (let i = 0; i < lane.centerline.length - 1; i++) {
      const a = lane.centerline[i], b = lane.centerline[i + 1]
      const dx = b[0] - a[0], dy = b[1] - a[1], length = dx * dx + dy * dy
      const t = length ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / length)) : 0
      const distance = (x - a[0] - t * dx) ** 2 + (y - a[1] - t * dy) ** 2
      if (distance < best) { best = distance; heading = Math.atan2(dy, dx) * 180 / Math.PI }
    }
  }
  return heading
}
function pointerDown(event: PointerEvent) {
  if (!renderer || event.button !== 0) return
  setRay(event)
  if (placing.value) {
    const hit = ray.intersectObjects(roadRoot.children, true).find(result => result.object.userData.roadSurface)
    if (!hit) { status.value = '请点击实际道路或人行道表面'; return }
    const asset = assets.assets.value.find(value => value.assetId === chosenAsset.value && value.available)
    if (!asset) { error.value = '所选资产原件已不可用'; placing.value = null; return }
    try {
      const actor = addActor(state, asset, placing.value, { x: hit.point.x, y: -hit.point.z, z: 0 })
      actor.pose.yawDeg = roadHeading(actor.pose.x, actor.pose.y)
      placing.value = null; status.value = '已按真实路面位置添加登记资产'; render()
    } catch (cause) { setError(cause); placing.value = null }
    return
  }
  let object: THREE.Object3D | undefined = ray.intersectObjects(actorRoot.children, true)[0]?.object
  while (object && !object.userData.actorId) object = object.parent || undefined
  const id = object?.userData.actorId as string | undefined
  const actor = state.actors.find(value => value.id === id)
  if (!actor) return
  chooseActor(actor.id, event.shiftKey)
  if (event.shiftKey || !ray.ray.intersectPlane(plane, intersection)) return
  dragging = { pointerId: event.pointerId, actorId: actor.id, original: { ...actor.pose },
    offset: new THREE.Vector3(actor.pose.x, 0, -actor.pose.y).sub(intersection) }
  controls!.enabled = false; renderer.domElement.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function pointerMove(event: PointerEvent) {
  if (!dragging || event.pointerId !== dragging.pointerId) return
  setRay(event)
  if (!ray.ray.intersectPlane(plane, intersection)) return
  const actor = state.actors.find(value => value.id === dragging!.actorId)
  if (!actor) return
  const point = intersection.clone().add(dragging.offset)
  actor.pose.x = Math.round(point.x * 100) / 100; actor.pose.y = Math.round(-point.z * 100) / 100
  render()
}
function finishDrag(event: PointerEvent) {
  if (!dragging || event.pointerId !== dragging.pointerId) return
  const operation = dragging; dragging = null
  const actor = state.actors.find(value => value.id === operation.actorId)
  if (actor) {
    const finalPose = { ...actor.pose }; actor.pose = operation.original
    if (event.type !== 'pointercancel') updateActor(state, actor.id, { pose: finalPose })
  }
  if (controls) controls.enabled = true
  if (renderer?.domElement.hasPointerCapture(event.pointerId)) renderer.domElement.releasePointerCapture(event.pointerId)
  render()
}
function keyDown(event: KeyboardEvent) { if (event.key === 'Escape') { placing.value = null; status.value = '点放已取消' } }
function operation(action: () => void) { error.value = ''; try { action(); render() } catch (cause) { setError(cause) } }
function addBehavior() { if (selected.value) selected.value.behaviors.push({ action: 'set-speed', speedMps: 0, trigger: { type: 'time', value: 0, comparison: 'at-least' } }) }
async function save() {
  error.value = ''
  try {
    const issues = validateComposer(state)
    if (issues.length) throw new Error(issues.join('；'))
    const result = await postDocument(snapshot(state), lifecycle.signal)
    if (!closed) status.value = '已保存并读回主平台摘要 ' + result.sha256
  } catch (cause) { if (!closed) { setError(cause, '保存失败'); status.value = '保存未确认' } }
}
watch(() => state.actors, render, { deep: true })
watch(assets.assets, render)
onMounted(async () => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x101c26)
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    host.value!.appendChild(renderer.domElement); camera = new THREE.PerspectiveCamera(45, 1, .1, 10000); camera.position.set(20, 30, 30)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xd8eeff, 0x354840, 2)); scene.add(roadRoot, actorRoot, routeRoot)
    models = new ActorObjectLoader(actorRoot, () => state.actors, () => assets.assets.value, message => { error.value = message })
    const resize = () => { const rect = host.value!.getBoundingClientRect(); renderer!.setSize(rect.width, rect.height); camera.aspect = rect.width / Math.max(rect.height, 1); camera.updateProjectionMatrix() }
    resize(); observer = new ResizeObserver(resize); observer.observe(host.value!)
    renderer.domElement.addEventListener('pointerdown', pointerDown)
    renderer.domElement.addEventListener('pointermove', pointerMove)
    renderer.domElement.addEventListener('pointerup', finishDrag)
    renderer.domElement.addEventListener('pointercancel', finishDrag)
    window.addEventListener('keydown', keyDown)
    const loop = () => { raf = requestAnimationFrame(loop); controls!.update(); renderer!.render(scene, camera) }; loop()
    void assets.load()
    const transferred = await consumeRoadForComposer()
    if (transferred && !closed) await useRoad(transferred)
  } catch (cause) { if (!closed) setError(cause, '三维编排初始化失败，请检查浏览器图形加速') }
})
onBeforeUnmount(() => {
  closed = true; roadGeneration++; bindingRequest?.abort(); lifecycle.abort(); cancelAnimationFrame(raf)
  window.removeEventListener('keydown', keyDown)
  renderer?.domElement.removeEventListener('pointerdown', pointerDown)
  renderer?.domElement.removeEventListener('pointermove', pointerMove)
  renderer?.domElement.removeEventListener('pointerup', finishDrag)
  renderer?.domElement.removeEventListener('pointercancel', finishDrag)
  observer?.disconnect(); controls?.dispose(); models?.close(); clear(roadRoot); clear(routeRoot)
  renderer?.dispose(); renderer?.domElement.remove()
})
</script>
<template>
  <main class="composer">
    <div ref="host" class="viewport" :class="{ placing: !!placing }" aria-label="基于真实路网的场景编排视口" />
    <header class="bar"><RouterLink to="/">〈 场景编辑</RouterLink><h1>真实场景编排</h1><span>{{ state.actors.length }} 个对象</span><nav><RouterLink to="/roads">道路制作</RouterLink><RouterLink to="/assets">资产库</RouterLink><RouterLink to="/tools">开源工具</RouterLink><button @click="fitRoad">适应路网</button><button @click="settings = true">场景参数</button><button @click="save" class="primary">保存并读回</button></nav></header>
    <aside class="left"><h2>登记资产</h2><a class="vehicle-entry" href="/assets?create=vehicle">创建车辆 Actor →</a><select v-model="chosenAsset"><option value="">选择主平台资产</option><option v-for="asset in assets.assets.value" :key="asset.assetId + '@' + asset.version" :value="asset.assetId" :disabled="!asset.available">{{ asset.name }} · v{{ asset.version }}</option></select><div class="actions"><button @click="beginPlacement('ego')">点放主车</button><button @click="beginPlacement('traffic')">点放参与者</button><button @click="beginPlacement('static')">点放静态对象</button></div><p class="hint">{{ placing ? '点击实际路面放置，Esc 取消' : '选择资产后点放，拖动模型调整位置；Shift 点击多选。' }}</p><div v-for="actor in state.actors" :key="actor.id" class="row" :class="{ sel: state.selectedIds.includes(actor.id) }" @click="chooseActor(actor.id, true)"><b>{{ actor.name }}</b><small>{{ actor.role }} · {{ actor.assetId }}@v{{ actor.assetVersion }}</small></div><div class="actions"><button @click="operation(() => undo(state))">撤销</button><button @click="operation(() => redo(state))">重做</button><button @click="operation(() => copyActors(state, state.selectedIds))">复制</button><button @click="operation(() => removeActors(state, state.selectedIds))">删除</button><button @click="operation(() => alignActors(state, 'x'))">X对齐</button></div><p v-if="assets.error.value" class="warning">{{ assets.error.value }}</p></aside>
    <aside class="right" v-if="selected"><h2>{{ selected.name }}</h2><label>名称<input v-model="selected.name" /></label><label>东 X（米）<input v-model.number="selected.pose.x" type="number" @change="render" /></label><label>北 Y（米）<input v-model.number="selected.pose.y" type="number" @change="render" /></label><label>航向（度）<input v-model.number="selected.pose.yawDeg" type="number" @change="render" /></label><label>速度（米/秒）<input v-model.number="selected.speedMps" type="number" /></label><VehicleDynamicsSummary v-if="selected.kind === 'vehicle'" :key="selected.id" :profile="selected.dynamicsProfile" :blueprint-id="selected.blueprintId" /><button @click="selected.route.push({ x: selected.pose.x, y: selected.pose.y, z: 0 })">添加当前位置为路线点</button><div class="route-point" v-for="(point, i) in selected.route" :key="i"><label>路线 {{ i + 1 }} X<input v-model.number="point.x" type="number" /></label><label>Y<input v-model.number="point.y" type="number" /></label><button @click="selected.route.splice(i, 1)">删除点</button></div><button @click="addBehavior">添加行为</button><div class="behavior" v-for="(behavior, i) in selected.behaviors" :key="i"><label>动作<select v-model="behavior.action"><option value="follow">跟车</option><option value="cut-in">切入</option><option value="cross">横穿</option><option value="wrong-way">逆行</option><option value="run-red-light">闯红灯</option><option value="set-speed">变速</option><option value="stop">停车</option></select></label><label>触发<select v-model="behavior.trigger.type"><option value="time">时间</option><option value="distance">距离</option><option value="speed">速度</option></select></label><label>阈值<input v-model.number="behavior.trigger.value" type="number" /></label><label>比较<select v-model="behavior.trigger.comparison"><option value="at-least">不小于</option><option value="at-most">不大于</option></select></label><label v-if="behavior.trigger.type === 'distance'">参照对象<select v-model="behavior.trigger.targetId"><option v-for="actor in state.actors.filter(actor => actor.id !== selected?.id)" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label><label v-if="behavior.action === 'follow'">跟随对象<select v-model="behavior.targetId"><option v-for="actor in state.actors.filter(actor => actor.id !== selected?.id && actor.kind === 'vehicle')" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label><label v-if="behavior.action === 'set-speed'">目标速度<input v-model.number="behavior.speedMps" type="number" /></label><button @click="selected.behaviors.splice(i, 1)">删除行为</button></div><p class="hint">资产和蓝图使用登记版本。道路和模型预览不代表已在 CARLA 运行。</p></aside>
    <footer :class="{ warning: !!error }">{{ error || status }}</footer>
    <div v-if="settings" class="scrim" @click.self="settings = false"><section class="dialog"><h2>场景参数</h2><p v-if="activeRoad" class="hint">当前路网 {{ activeRoad.sha256.slice(0, 12) }} · {{ state.road ? '主平台已核验' : '仅本次预览，尚未登记' }}</p><label>道路摘要<input v-model="roadSha" /></label><button @click="bindRoad">读取并绘制平台道路</button><label>场景名<input v-model="state.name" /></label><label>天气<select v-model="state.environment.weather"><option value="clear">晴</option><option value="rain">雨</option><option value="fog">雾</option></select></label><label v-if="state.road">路面 μ<input v-model.number="state.road.roadMu" type="number" min="0.1" max="0.9" step="0.05" /></label><label>时长（秒）<input v-model.number="state.durationS" type="number" /></label><button @click="settings = false">完成</button></section></div>
  </main>
</template>
<style scoped>
.composer{position:fixed;inset:0;background:#08131d;color:#e7f1f5;overflow:hidden;font-family:"Microsoft YaHei",system-ui}.viewport{position:absolute;inset:0;background:radial-gradient(circle at 50% 45%,#193446 0,#0b1823 48%,#07111a 100%)}.viewport.placing{cursor:crosshair}.bar,.left,.right,.dialog{background:rgba(12,29,41,.94);border:1px solid #29495b;border-radius:10px;box-shadow:0 14px 45px #0005}.bar{position:absolute;top:14px;left:14px;right:14px;min-height:56px;display:flex;align-items:center;gap:14px;padding:8px 16px}.bar a{color:#9db9c7;text-decoration:none;font-size:12px}.bar h1{font-size:18px;margin:0;white-space:nowrap}.bar span{color:#92adba;font-size:12px}.bar nav{margin-left:auto;display:flex;align-items:center;gap:6px;flex-wrap:wrap}.bar nav a{color:#a9c8d7;text-decoration:none;padding:7px 8px;font-size:11px}.bar nav a:hover{color:#fff}.left{position:absolute;top:88px;bottom:62px;left:14px;width:274px;padding:15px;overflow:auto}.right{position:absolute;top:88px;bottom:62px;right:14px;width:274px;padding:15px;overflow:auto}.left h2,.right h2{font-size:15px;margin:0 0 12px}.left>select{width:100%}.vehicle-entry{display:block;margin:0 0 12px;color:#7dd3fc;font-size:12px;text-decoration:none}.row{padding:10px 8px;border-bottom:1px solid #263f4d;cursor:pointer}.row.sel{background:#1a4055;border-radius:6px}.row small{display:block;color:#86a4b3;font-size:10px;margin-top:4px}.actions{display:flex;flex-wrap:wrap;margin-top:8px}.composer button{background:#1a3749;color:#e3f0f4;border:1px solid #2d566d;border-radius:6px;padding:7px 10px;margin:3px;cursor:pointer;font:inherit;font-size:12px}.composer button:hover{background:#24566e}.composer button.primary{background:#1877a8;border-color:#3f9dca}.right label,.dialog label{display:flex;justify-content:space-between;gap:8px;align-items:center;margin:10px 0;font-size:12px}.right input,.right select,.dialog input,.dialog select,.left select{background:#163243;color:#eef6f8;border:1px solid #3a6173;border-radius:5px;padding:7px;max-width:140px}.left select{max-width:none}.right input{width:104px}.composer footer{position:absolute;bottom:14px;left:14px;right:14px;padding:10px 13px;color:#a8c1cc;font-size:12px;background:rgba(12,29,41,.94);border:1px solid #29495b;border-radius:8px}.warning{color:#ffc3aa!important}.hint{font-size:11px;line-height:1.7;color:#89a7b6}.route-point,.behavior{border-top:1px solid #2a4859;padding:7px 0}.scrim{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:#06111acc;z-index:10}.dialog{width:420px;padding:22px}.dialog input{width:230px;max-width:230px}.dialog h2{font-size:18px;margin:0 0 16px}
@media(max-width:1150px){.bar{flex-wrap:wrap}.bar nav{margin-left:0}.left,.right{top:128px;width:230px}}@media(max-width:760px){.left{width:190px}.right{width:205px}.bar{gap:8px}.bar nav{gap:3px}.bar span{display:none}}
</style>
