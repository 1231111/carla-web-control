<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { getAssetVersion, useActorAssets, type ActorAssetRecord } from './assetTypes'
import { addActor, alignActors, copyActors, createComposerState, draftSnapshot, editActor, editScene, replaceActorAssetVersion, restoreDocument, selectActors, removeActors, snapshot, undo, redo, updateActor, type ComposerState, type SceneActor, type SceneDocument } from './sceneComposer'
import { geometryBounds, type RoadArtifact } from './roads'
import { consumeRoadForComposer, roadDigest, verifyRoadArtifact } from './toolRoadTransfer'
import { ActorObjectLoader, disposeObject, makeRoadMeshes } from './composerViewport'
import VehicleDynamicsSummary from './VehicleDynamicsSummary.vue'
import { createComposerSession } from './composerSession'
import { loadComposerResources } from './composerResources'
import { checkExportReadiness, downloadAuthoringPackage, type ExportReadiness } from './exportReadiness'
import StandardEnvironmentEditor from './StandardEnvironmentEditor.vue'
import SceneLeaveDialog from './SceneLeaveDialog.vue'
import { createSceneLeaveGuard, type SceneLeavePrompt } from './sceneLeaveGuard'

const state = reactive<object>(createComposerState()) as ComposerState, assets = useActorAssets()
const route = useRoute(), router = useRouter()
const restoredAssets = shallowRef<ActorAssetRecord[]>([])
const allAssets = computed(() => [...new Map([...assets.assets.value, ...restoredAssets.value].map(row => [`${row.assetId}@${row.version}`, row])).values()])
const resourceBusy = ref(false), resourceError = ref(''), modelError = ref(''), editEpoch = ref(0), library = ref(false), libraryBusy = ref(false)
const sceneChoice = ref(''), versionChoice = ref(''), lookupId = ref(''), lookupVersion = ref('')
const renderStats = reactive({ ready: 0, pending: 0, failed: 0, fps: 0, geometries: 0, textures: 0, calls: 0, triangles: 0, frames: 0 })
const exportDialog = ref(false), exportBusy = ref(false), packageBusy = ref(false), exportResult = shallowRef<ExportReadiness | null>(null)
let exportController: AbortController | undefined, exportGeneration = 0, packageUrl: string | undefined
let resourceController: AbortController | undefined, resourceGeneration = 0, resourcesKey = ''
const session = createComposerSession({ capture: () => snapshot(state), captureDraft: () => draftSnapshot(state),
  restore: async (document, _record, signal) => {
    cancelRoadBinding()
    const history = meta.writing ? { undo: clone(state.undo), redo: clone(state.redo), selectedIds: [...state.selectedIds] } : null
    restoreDocument(state, document)
    if (history) Object.assign(state, history)
    await restoreResources(document, signal)
  } })
const meta = session.state
const leavePrompt = shallowRef<SceneLeavePrompt | null>(null)
const leaveGuard = createSceneLeaveGuard(() => ({ dirty: meta.dirty, busy: meta.busy || resourceBusy.value,
  unknown: meta.writeBlocked, canSave: !meta.readOnly && !meta.writeBlocked }), async () => { await save(); return !meta.dirty && !meta.writeBlocked }, prompt => { leavePrompt.value = prompt })
const locked = computed(() => meta.busy || resourceBusy.value || meta.readOnly || meta.writeBlocked)
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
function resourceKey() { return JSON.stringify([state.road, [...new Set(state.actors.map(actor => `${actor.assetId}@${actor.assetVersion}`))].sort()]) }
async function restoreResources(document: SceneDocument, parent = lifecycle.signal) {
  resourceController?.abort(); const controller = resourceController = new AbortController()
  const signal = AbortSignal.any([parent, controller.signal]), generation = ++resourceGeneration
  resourcesKey = resourceKey(); resourceBusy.value = true; resourceError.value = ''; modelError.value = ''; restoredAssets.value = []
  Object.assign(renderStats, { ready: 0, pending: document.actors.length, failed: 0 })
  activeRoad.value = null; clear(roadRoot); models?.sync()
  try {
    const result = await loadComposerResources(document, signal)
    if (signal.aborted || generation !== resourceGeneration || closed) return
    restoredAssets.value = result.assets; activeRoad.value = result.roadArtifact
    if (result.roadArtifact) { roadRoot.add(makeRoadMeshes(result.roadArtifact.preview)); roadSha.value = result.roadArtifact.sha256; fitRoad() }
    status.value = result.warnings.join('；') || '文档、道路原件与精确资产版本已恢复；模型加载中'
  } catch (cause) {
    if (!signal.aborted && generation === resourceGeneration) resourceError.value = (cause instanceof Error ? cause.message : '资源恢复失败') + '；文档已保留，画面未恢复成功。'
  } finally { if (generation === resourceGeneration) { resourceBusy.value = false; render() } }
}
function discardAllowed() { return !(meta.dirty || meta.writeBlocked || meta.writing) || window.confirm(meta.writeBlocked ? '上次写入结果仍未确认。离开前请保留场景编号并核对主平台，确定离开？' : '有未保存的场景修改，是否放弃本地修改？') }
async function syncAddress() {
  const query = { ...route.query }; delete query.scenarioId; delete query.versionId
  if (meta.scenarioId) query.scenarioId = meta.scenarioId
  if (meta.versionId) query.versionId = meta.versionId
  await router.replace({ path: '/compose-standard', query })
}
async function openScene(id: string, version: string | null = null, confirm = true) {
  if (meta.busy || !id || confirm && !discardAllowed()) return
  cancelRoadBinding()
  error.value = ''
  try { const record = await session.open(id, version); if (record) { library.value = false; await syncAddress(); await session.listVersions() } }
  catch (cause) { setError(cause, '打开场景失败') }
}
async function showLibrary() {
  library.value = true; libraryBusy.value = true; error.value = ''
  try { await session.listScenes(); if (meta.scenarioId) await session.listVersions() }
  catch (cause) { setError(cause, '读取场景库失败') }
  finally { libraryBusy.value = false }
}
async function save(asNew = false) {
  if (meta.busy || resourceBusy.value) return
  error.value = ''
  try { const result = await (asNew ? session.saveAs() : session.save()); if (result) { status.value = meta.message; await syncAddress(); await session.listVersions() } }
  catch (cause) { setError(cause, '保存未确认') }
}
async function publish() {
  if (meta.busy || resourceBusy.value) return
  error.value = ''
  try { const result = await session.publish(); if (result) { status.value = meta.message; await session.listVersions() } }
  catch (cause) { setError(cause, '发布未确认') }
}
async function reconcile() {
  error.value = ''
  try { const result = await session.reconcile(lookupId.value || undefined, lookupVersion.value || undefined); if (result) { await syncAddress(); status.value = meta.message } }
  catch (cause) { setError(cause, '查证未完成') }
}
async function checkExport() {
  if (meta.busy || resourceBusy.value) return
  exportController?.abort(); const controller = exportController = new AbortController(), generation = ++exportGeneration
  exportDialog.value = true; exportResult.value = null; exportBusy.value = true; error.value = ''
  try {
    const document = snapshot(state), fingerprint = JSON.stringify(document)
    const result = await checkExportReadiness(document, controller.signal)
    if (controller.signal.aborted || closed || generation !== exportGeneration || fingerprint !== JSON.stringify(snapshot(state))) return
    exportResult.value = result
  } catch (cause) { if (!controller.signal.aborted && generation === exportGeneration) setError(cause, '导出检查未完成') }
  finally { if (generation === exportGeneration) exportBusy.value = false }
}
async function downloadPackage() {
  if (meta.busy || resourceBusy.value || packageBusy.value) return
  exportController?.abort(); const controller = exportController = new AbortController(), generation = ++exportGeneration
  packageBusy.value = true; error.value = ''
  try {
    const draftDocument = snapshot(state), fingerprint = JSON.stringify(draftDocument)
    const result = await downloadAuthoringPackage(draftDocument, controller.signal)
    if (controller.signal.aborted || closed || generation !== exportGeneration || fingerprint !== JSON.stringify(snapshot(state))) return
    if (packageUrl) URL.revokeObjectURL(packageUrl)
    packageUrl = URL.createObjectURL(new Blob([result.bytes], { type: 'application/zip' }))
    const link = document.createElement('a'); link.href = packageUrl; link.download = `${state.name || 'authoring-export'}.zip`; link.click()
    status.value = `标准制作包已生成并核对摘要 ${result.sha256}；未声明 CARLA 或生产验证`
  } catch (cause) { if (!controller.signal.aborted && generation === exportGeneration) setError(cause, '标准包生成未完成') }
  finally { if (generation === exportGeneration) packageBusy.value = false }
}
watch(() => JSON.stringify(draftSnapshot(state)), () => {
  exportGeneration++; exportController?.abort(); exportResult.value = null; exportBusy.value = packageBusy.value = false
})
watch(exportDialog, visible => {
  if (!visible) { exportGeneration++; exportController?.abort(); exportResult.value = null; exportBusy.value = packageBusy.value = false }
})
async function newScene() {
  if (meta.busy || meta.writeBlocked || !discardAllowed()) return
  cancelRoadBinding(); resourceGeneration++; resourceController?.abort(); restoredAssets.value = []; resourceBusy.value = false; resourceError.value = ''
  Object.assign(state, createComposerState()); session.reset(); activeRoad.value = null; clear(roadRoot); roadSha.value = ''; resourcesKey = resourceKey()
  placing.value = null; error.value = ''; status.value = '新场景未保存，请先绑定道路并点放主车'; render(); await syncAddress()
}
function beforeUnload(event: BeforeUnloadEvent) { if (meta.dirty || meta.writeBlocked || meta.writing) { event.preventDefault(); event.returnValue = '' } }
onBeforeRouteLeave(to => leaveGuard.request(to.fullPath))
onBeforeRouteUpdate(async to => {
  const same = (to.query.scenarioId || null) === meta.scenarioId && (to.query.versionId || null) === meta.versionId
  if (same) return true
  if (meta.busy || resourceBusy.value) { error.value = '请等待当前场景恢复或写入结束，再切换场景'; return false }
  return leaveGuard.request(to.fullPath)
})

const selected = computed(() => state.actors.find(actor => state.selectedIds.includes(actor.id)))
const replacementVersion = ref(''), replacingVersion = ref(false)
const replacementVersions = computed(() => selected.value ? [...new Set([
  ...allAssets.value.filter(row => row.assetId === selected.value!.assetId).flatMap(row => row.versionNumbers || [row.version]),
])].filter(version => version !== selected.value!.assetVersion).sort((a, b) => b - a) : [])
watch(() => selected.value?.id + ':' + selected.value?.assetVersion, () => { replacementVersion.value = '' })
async function changeAssetVersion() {
  const actor = selected.value
  if (!actor || locked.value || replacingVersion.value || !replacementVersion.value) return
  const id = actor.id, previousVersion = actor.assetVersion, version = Number(replacementVersion.value)
  const scenarioId = meta.scenarioId, versionId = meta.versionId
  replacingVersion.value = true; error.value = ''
  try {
    const asset = await getAssetVersion(actor.assetId, version, lifecycle.signal)
    if (closed || locked.value || selected.value !== actor || meta.scenarioId !== scenarioId || meta.versionId !== versionId || selected.value.assetVersion !== previousVersion) return
    if (!window.confirm(`将“${actor.name}”从 v${previousVersion} 改为 v${version}？位置、路线、行为和对象编号保留；模型原点、坐标、蓝图和动力学随新版本变化，请核对。可撤销。`)) return
    replaceActorAssetVersion(state, id, asset)
    restoredAssets.value = [...restoredAssets.value.filter(row => row.assetId !== asset.assetId || row.version !== asset.version), asset]
    status.value = `已显式采用 ${asset.assetId}@v${asset.version}，正在恢复精确模型；请核对位置与参数`
    render()
  } catch (cause) { if (!closed && !lifecycle.signal.aborted) setError(cause, '资产版本读取失败') }
  finally { replacingVersion.value = false }
}
function focusModels(selectedOnly = true) {
  if (!camera || !controls || !models) return
  const box = new THREE.Box3()
  for (const [id, entry] of models.loaded) if (!selectedOnly || state.selectedIds.includes(id)) box.expandByObject(entry.object)
  if (box.isEmpty()) { error.value = '请先选择已显示的模型，再聚焦；可检查模型加载状态'; return }
  const center = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3()), distance = Math.max(size.length() * 1.5, 4)
  controls.target.copy(center); camera.position.copy(center).add(new THREE.Vector3(distance, distance * .65, distance))
  camera.far = Math.max(2000, distance * 20); camera.updateProjectionMatrix(); controls.update()
}
const status = ref('从道路制作页选择“用于场景编排”，载入 roadgen 的真实路网')
const error = ref(''), settings = ref(false), host = ref<HTMLDivElement>()
const roadSha = ref(''), chosenAsset = ref(''), placing = ref<SceneActor['role'] | null>(null)
const activeRoad = shallowRef<RoadArtifact | null>(null)
const lifecycle = new AbortController()
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene, camera: THREE.PerspectiveCamera
let controls: OrbitControls | undefined, observer: ResizeObserver | undefined, raf = 0, closed = false
let models: ActorObjectLoader | undefined, roadGeneration = 0
let bindingRequest: AbortController | undefined
function cancelRoadBinding() { roadGeneration++; bindingRequest?.abort(); bindingRequest = undefined; placing.value = null }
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
function render() { if (!closed) { if (!resourceBusy.value) models?.sync(); if (scene) renderRoutes() } }
function fitRoad() {
  const bounds = activeRoad.value && geometryBounds(activeRoad.value.preview)
  if (!bounds || !controls) return
  controls.target.set(bounds.x, 0, -bounds.y)
  camera.position.set(bounds.x + bounds.span * .25, bounds.span * .8, -bounds.y + bounds.span * .55)
  camera.far = Math.max(2000, bounds.span * 10); camera.updateProjectionMatrix(); controls.update()
}
async function useRoad(artifact: RoadArtifact, parent = lifecycle.signal) {
  if (locked.value) return
  const generation = ++roadGeneration
  const current = () => !closed && !parent.aborted && generation === roadGeneration && !locked.value
  activeRoad.value = artifact; roadSha.value = artifact.sha256
  clear(roadRoot); roadRoot.add(makeRoadMeshes(artifact.preview)); fitRoad()
  status.value = artifact.storageVerified
    ? '真实路网已载入，正在复核主平台道路原件…'
    : '真实路网已载入，可放置资产。道路尚未登记，请先在道路制作页保存原件再交接'
  if (!artifact.storageVerified) return
  const response = await fetch('/api/v1/scenarios/source-files/' + artifact.sha256 + '/original',
    { credentials: 'same-origin', redirect: 'error', signal: AbortSignal.any([parent, AbortSignal.timeout(20_000)]) })
  if (!response.ok) throw new Error('主平台道路原件无法读回，当前只保留预览')
  const bytes = new Uint8Array(await response.arrayBuffer())
  if (await roadDigest(bytes) !== artifact.sha256) throw new Error('主平台道路原件与当前路网不一致，当前只保留预览')
  if (!current()) return
  editScene(state, { road: clone(artifact.road) })
  status.value = 'roadgen 路网与主平台原件一致。点击路面放置资产，拖动模型调整位置；CARLA 加载未验'
}
async function bindRoad() {
  if (locked.value) return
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
    await useRoad({ ...artifact, storageVerified: true }, signal)
    if (!signal.aborted) settings.value = false
  } catch (cause) { if (!closed && !signal.aborted) setError(cause, '道路绑定失败') }
}
function chooseActor(id: string, append = false) { selectActors(state, append ? (state.selectedIds.includes(id) ? state.selectedIds.filter(value => value !== id) : [...state.selectedIds, id]) : [id]) }
function beginPlacement(role: SceneActor['role']) {
  error.value = ''
  if (locked.value) return
  if (!activeRoad.value) { error.value = '请先从道路制作页载入真实路网'; return }
  const asset = allAssets.value.find(value => `${value.assetId}@${value.version}` === chosenAsset.value && value.available)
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
  if (!renderer || event.button !== 0 || locked.value) return
  setRay(event)
  if (placing.value) {
    const hit = ray.intersectObjects(roadRoot.children, true).find(result => result.object.userData.roadSurface)
    if (!hit) { status.value = '请点击实际道路或人行道表面'; return }
    const asset = allAssets.value.find(value => `${value.assetId}@${value.version}` === chosenAsset.value && value.available)
    if (!asset) { error.value = '所选资产原件已不可用'; placing.value = null; return }
    try {
      const actor = addActor(state, asset, placing.value, { x: hit.point.x, y: -hit.point.z, z: 0, yawDeg: roadHeading(hit.point.x, -hit.point.z) })
      void actor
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
  const object = models?.loaded.get(actor.id)?.object
  if (object) object.position.set(Math.round(point.x * 100) / 100, actor.pose.z, Math.round(point.z * 100) / 100)
}
function finishDrag(event: PointerEvent) {
  if (!dragging || event.pointerId !== dragging.pointerId) return
  const operation = dragging; dragging = null
  const actor = state.actors.find(value => value.id === operation.actorId)
  if (actor) {
    const object = models?.loaded.get(actor.id)?.object
    const finalPose = object ? { ...actor.pose, x: object.position.x, y: -object.position.z } : operation.original
    if (event.type !== 'pointercancel') updateActor(state, actor.id, { pose: finalPose })
  }
  if (controls) controls.enabled = true
  if (renderer?.domElement.hasPointerCapture(event.pointerId)) renderer.domElement.releasePointerCapture(event.pointerId)
  render()
}
function keyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') { placing.value = null; return }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault(); (event.target as HTMLElement)?.blur(); void save(); return
  }
  if ((event.ctrlKey || event.metaKey) && !((event.target as HTMLElement)?.matches('input,textarea,select'))) {
    if (event.key.toLowerCase() === 'z') { event.preventDefault(); operation(() => event.shiftKey ? redo(state) : undo(state)) }
    if (event.key.toLowerCase() === 'y') { event.preventDefault(); operation(() => redo(state)) }
  }
}
let dialogFocus: HTMLElement | null = null
watch([library, settings, exportDialog], async ([isLibrary, isSettings, isExport]) => {
  if (isLibrary || isSettings || isExport) {
    dialogFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick(); document.querySelector<HTMLElement>('.scrim [role="dialog"]')?.focus()
  } else if (dialogFocus?.isConnected) dialogFocus.focus()
})
function dialogKeys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.stopPropagation(); library.value = settings.value = exportDialog.value = false; return }
  if (event.key !== 'Tab') return
  const host = event.currentTarget as HTMLElement
  const nodes = [...host.querySelectorAll<HTMLElement>('button,input,select,a[href],[tabindex="0"]')]
    .filter(node => !node.matches(':disabled') && node.getClientRects().length)
  const first = nodes[0], last = nodes[nodes.length - 1]
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host)) { event.preventDefault(); first.focus() }
}
function operation(action: () => void) { if (locked.value) return; error.value = ''; try { action(); render() } catch (cause) { editEpoch.value++; setError(cause) } }
function value(event: Event, numeric = false) {
  const target = event.target as HTMLInputElement | HTMLSelectElement
  if (!numeric) return target.value
  if (!target.value.trim() || !Number.isFinite(Number(target.value))) throw new Error('请填写有限数值')
  return Number(target.value)
}
function changeActor(field: 'name' | 'speedMps', event: Event) { operation(() => { if (selected.value) editActor(state, selected.value.id, { [field]: value(event, field !== 'name') }) }) }
function changePose(field: keyof SceneActor['pose'], event: Event) { operation(() => { if (selected.value) editActor(state, selected.value.id, { pose: { [field]: value(event, true) } }) }) }
function changeRoute(index: number, field: 'x' | 'y' | 'z', event: Event) { operation(() => {
  if (!selected.value) return
  const route = clone(selected.value.route); route[index]![field] = value(event, true) as number
  editActor(state, selected.value.id, { route })
}) }
function addRoute() { operation(() => { if (selected.value) editActor(state, selected.value.id, { route: [...clone(selected.value.route), { x: selected.value.pose.x, y: selected.value.pose.y, z: selected.value.pose.z }] }) }) }
function removeRoute(index: number) { operation(() => { if (selected.value) editActor(state, selected.value.id, { route: selected.value.route.filter((_, i) => i !== index) }) }) }
function addBehavior() { operation(() => { if (selected.value) editActor(state, selected.value.id, { behaviors: [...clone(selected.value.behaviors), { action: 'set-speed', speedMps: 0, trigger: { type: 'time', value: 0, comparison: 'at-least' } }] }) }) }
function changeBehavior(index: number, field: string, event: Event) { operation(() => {
  if (!selected.value) return
  const behaviors = clone(selected.value.behaviors), behavior = behaviors[index]!
  const v = value(event, ['speedMps', 'trigger.value'].includes(field))
  if (field.startsWith('trigger.')) (behavior.trigger as unknown as Record<string, unknown>)[field.slice(8)] = v
  else (behavior as unknown as Record<string, unknown>)[field] = v
  if (field === 'action') {
    if (v !== 'follow') delete behavior.targetId
    if (v === 'set-speed') behavior.speedMps ??= 0
    else delete behavior.speedMps
  }
  if (field === 'trigger.type' && v !== 'distance') delete behavior.trigger.targetId
  editActor(state, selected.value.id, { behaviors })
}) }
function removeBehavior(index: number) { operation(() => { if (selected.value) editActor(state, selected.value.id, { behaviors: selected.value.behaviors.filter((_, i) => i !== index) }) }) }
function changeScene(field: 'name' | 'description' | 'durationS', event: Event) { operation(() => editScene(state, { [field]: value(event, field === 'durationS') })) }
function changeEnvironment(field: string, event: Event) { operation(() => editScene(state, { environment: { [field]: value(event) } })) }
function changeFriction(event: Event) { operation(() => { if (state.road) editScene(state, { road: { ...clone(state.road), roadMu: value(event, true) as number } }) }) }
function deleteSelected() {
  operation(() => {
    try { removeActors(state, state.selectedIds) }
    catch (cause) { throw cause }
  })
}
watch(() => state.actors, render, { deep: true })
watch(assets.assets, render)
watch(() => resourceKey(), () => {
  if (resourceKey() === resourcesKey || meta.loading || meta.writing) return
  if (!state.road) { resourcesKey = resourceKey(); activeRoad.value = null; clear(roadRoot); render(); return }
  void restoreResources(draftSnapshot(state) as SceneDocument)
})
watch(() => route.fullPath, () => {
  const id = typeof route.query.scenarioId === 'string' ? route.query.scenarioId : ''
  const version = typeof route.query.versionId === 'string' ? route.query.versionId : null
  if (id && (id !== meta.scenarioId || version !== meta.versionId)) void openScene(id, version, false)
  else if (!id && meta.scenarioId && !meta.busy) void newScene()
})
onMounted(async () => {
  try {
    scene = new THREE.Scene(); scene.background = new THREE.Color(0x101c26)
    renderer = new THREE.WebGLRenderer({ antialias: true }); renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    host.value!.appendChild(renderer.domElement); camera = new THREE.PerspectiveCamera(45, 1, .1, 10000); camera.position.set(20, 30, 30)
    controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true
    scene.add(new THREE.HemisphereLight(0xd8eeff, 0x354840, 2)); scene.add(roadRoot, actorRoot, routeRoot)
    models = new ActorObjectLoader(actorRoot, () => resourceBusy.value || resourceError.value ? [] : state.actors,
      () => allAssets.value, message => { modelError.value = message })
    const resize = () => { const rect = host.value!.getBoundingClientRect(); renderer!.setSize(rect.width, rect.height); camera.aspect = rect.width / Math.max(rect.height, 1); camera.updateProjectionMatrix() }
    resize(); observer = new ResizeObserver(resize); observer.observe(host.value!)
    renderer.domElement.addEventListener('pointerdown', pointerDown)
    renderer.domElement.addEventListener('pointermove', pointerMove)
    renderer.domElement.addEventListener('pointerup', finishDrag)
    renderer.domElement.addEventListener('pointercancel', finishDrag)
    window.addEventListener('keydown', keyDown); window.addEventListener('beforeunload', beforeUnload)
    let frames = 0, previous = performance.now()
    const loop = () => {
      raf = requestAnimationFrame(loop); controls!.update(); renderer!.render(scene, camera); frames++
      const now = performance.now()
      if (now - previous >= 1000) {
        Object.assign(renderStats, models?.status || {}, { geometries: renderer!.info.memory.geometries,
          textures: renderer!.info.memory.textures, calls: renderer!.info.render.calls,
          triangles: renderer!.info.render.triangles, frames: renderer!.info.render.frame })
        renderStats.fps = Math.round(frames * 1000 / (now - previous)); previous = now; frames = 0
      }
    }; loop()
    void assets.load()
    const id = typeof route.query.scenarioId === 'string' ? route.query.scenarioId : ''
    if (id) await openScene(id, typeof route.query.versionId === 'string' ? route.query.versionId : null, false)
    else { const transferred = await consumeRoadForComposer(); if (transferred && !closed) await useRoad(transferred) }
  } catch (cause) { if (!closed) setError(cause, '三维编排初始化失败，请检查浏览器图形加速') }
})
onBeforeUnmount(() => {
  if (packageUrl) URL.revokeObjectURL(packageUrl)
  closed = true; leaveGuard.dispose(); session.dispose(); exportGeneration++; exportController?.abort(); resourceGeneration++; resourceController?.abort(); roadGeneration++; bindingRequest?.abort(); lifecycle.abort(); cancelAnimationFrame(raf)
  window.removeEventListener('keydown', keyDown); window.removeEventListener('beforeunload', beforeUnload)
  renderer?.domElement.removeEventListener('pointerdown', pointerDown)
  renderer?.domElement.removeEventListener('pointermove', pointerMove)
  renderer?.domElement.removeEventListener('pointerup', finishDrag)
  renderer?.domElement.removeEventListener('pointercancel', finishDrag)
  observer?.disconnect(); controls?.dispose(); models?.close(); clear(roadRoot); clear(routeRoot)
  renderer?.dispose(); renderer?.domElement.remove()
})
</script>
<template>
  <main class="composer" :data-loading="meta.loading" :data-writing="meta.writing" :data-resources="resourceBusy" :data-readonly="meta.readOnly" :data-dirty="meta.dirty" :data-scenario-id="meta.scenarioId || ''">
    <div ref="host" class="viewport" :class="{ placing: !!placing }" aria-label="基于真实路网的场景编排视口" />
    <header class="bar"><h1>场景编辑</h1><span class="save-state">{{ meta.readOnly ? '历史只读 · ' + meta.version : meta.dirty ? '有未保存修改' : meta.scenarioId ? '草稿已保存' : '新场景' }}</span>
      <nav><button :disabled="meta.busy || meta.writeBlocked" @click="newScene">新建</button><button :disabled="meta.busy" @click="showLibrary">打开场景</button><button :disabled="locked || meta.writeBlocked" class="primary" @click="save()">{{ meta.writing ? '写入核验中…' : '保存草稿' }}</button><button :disabled="meta.busy || resourceBusy || meta.writeBlocked" @click="save(true)">另存</button><button :disabled="locked || meta.dirty || !meta.scenarioId || meta.writeBlocked" @click="publish">发布版本</button>
        <button :disabled="meta.busy || resourceBusy || exportBusy || packageBusy" @click="checkExport">导出检查</button><button :disabled="meta.busy || resourceBusy || exportBusy || packageBusy || !exportResult?.ready" @click="downloadPackage">下载标准包</button><RouterLink :to="{ path: '/compose', query: meta.scenarioId ? { scenarioId: meta.scenarioId, ...(meta.versionId ? { versionId: meta.versionId } : {}) } : {} }">完整编排 / 旧档案迁移</RouterLink><RouterLink to="/roads">道路</RouterLink><RouterLink to="/assets">车辆与资产</RouterLink><RouterLink to="/tools">工具</RouterLink><button @click="settings = true">场景参数</button></nav>
    </header>
    <aside class="left"><h2>登记资产</h2><button :disabled="assets.loading.value || resourceBusy" @click="assets.load()">{{ assets.loading.value ? '读取中…' : '刷新资产' }}</button><RouterLink class="vehicle-entry" to="/assets?create=vehicle">创建车辆 Actor →</RouterLink>
      <fieldset :disabled="locked"><select v-model="chosenAsset" aria-label="选择登记资产"><option value="">选择主平台资产</option><option v-for="asset in allAssets" :key="asset.assetId + '@' + asset.version" :value="asset.assetId + '@' + asset.version" :disabled="!asset.available">{{ asset.name }} · v{{ asset.version }}</option></select><div class="actions"><button @click="beginPlacement('ego')">点放主车</button><button @click="beginPlacement('traffic')">点放参与者</button><button @click="beginPlacement('static')">点放静态对象</button></div></fieldset>
      <p class="hint" v-if="!assets.loading.value && !assets.error.value">车辆 {{ assets.assets.value.filter(a=>a.kind==='vehicle' && a.available).length }} · 行人 {{ assets.assets.value.filter(a=>a.kind==='pedestrian' && a.available).length }} · 交通灯 {{ assets.assets.value.filter(a=>a.kind==='traffic-light' && a.available).length }}<br v-if="!assets.assets.value.length"/><span v-if="!assets.assets.value.length">资产库尚无已登记模型，请进入“车辆与资产”制作或登记真实原件。</span></p>
      <div class="actions"><button :disabled="!renderStats.ready" @click="focusModels(false)">查看全部模型</button><button :disabled="!state.selectedIds.length" @click="focusModels()">聚焦选中</button><button :disabled="!activeRoad" @click="fitRoad">查看路网</button></div>
      <p class="hint">{{ placing ? '点击实际路面放置，Esc 取消' : '选择资产点放，拖动模型改位置；Shift 点击多选。' }}</p>
      <div v-for="actor in state.actors" :key="actor.id" class="row" :class="{ sel: state.selectedIds.includes(actor.id) }" @click="chooseActor(actor.id, $event.shiftKey)"><b>{{ actor.name }}</b><small>{{ actor.role }} · {{ actor.assetId }}@v{{ actor.assetVersion }}</small></div>
      <div class="actions"><button :disabled="locked || !state.undo.length" @click="operation(() => undo(state))">撤销</button><button :disabled="locked || !state.redo.length" @click="operation(() => redo(state))">重做</button><button :disabled="locked" @click="operation(() => copyActors(state, state.selectedIds))">复制</button><button :disabled="locked" @click="deleteSelected">删除</button><button :disabled="locked" @click="operation(() => alignActors(state, 'x'))">X对齐</button></div>
      <p class="hint render-stats" :data-ready="renderStats.ready" :data-pending="renderStats.pending" :data-failed="renderStats.failed" :data-fps="renderStats.fps" :data-frames="renderStats.frames" :data-geometries="renderStats.geometries" :data-textures="renderStats.textures" :data-calls="renderStats.calls" :data-triangles="renderStats.triangles">{{ state.actors.length }} 个对象 · {{ renderStats.ready }} 已显示 · {{ renderStats.pending }} 加载中 · {{ renderStats.failed }} 失败 · {{ renderStats.fps }} 帧/秒</p>
      <button v-if="resourceError" :disabled="meta.busy || resourceBusy" @click="restoreResources(draftSnapshot(state) as SceneDocument)">重读场景资源</button><button v-if="modelError" @click="modelError = ''; models?.retryFailed()">重试模型加载</button><p v-if="resourceError || modelError || assets.error.value" class="warning">{{ resourceError || modelError || assets.error.value }}</p>
    </aside>
    <aside v-if="selected" class="right"><h2>{{ selected.name }}</h2><fieldset :key="selected.id + ':' + editEpoch" :disabled="locked">
      <p class="hint">{{ selected.assetId }} · v{{ selected.assetVersion }}</p><label>资产版本<select v-model="replacementVersion" aria-label="替换资产版本"><option value="">请选择精确版本</option><option v-for="version in replacementVersions" :key="version" :value="String(version)">v{{ version }}</option></select></label><button :disabled="!replacementVersion || replacingVersion" @click="changeAssetVersion">{{ replacingVersion ? '读取版本中…' : '采用所选版本' }}</button><button @click="focusModels()">聚焦模型</button>
      <label>名称<input :value="selected.name" @change="changeActor('name', $event)" /></label>
      <label v-for="(label,axis) in {x:'东 X（米）',y:'北 Y（米）',z:'高 Z（米）',yawDeg:'航向（度）'}" :key="axis">{{ label }}<input :value="selected.pose[axis]" type="number" step="any" @change="changePose(axis, $event)" /></label>
      <label>速度（米/秒）<input :value="selected.speedMps" type="number" step="any" @change="changeActor('speedMps', $event)" /></label>
      <VehicleDynamicsSummary v-if="selected.kind === 'vehicle'" :key="selected.id" :profile="selected.dynamicsProfile" :blueprint-id="selected.blueprintId ?? ''" />
      <button @click="addRoute">添加当前位置为路线点</button><div v-for="(point,i) in selected.route" :key="i" class="route-point"><label v-for="axis in (['x','y','z'] as const)" :key="axis">路线 {{ i+1 }} {{ axis.toUpperCase() }}<input :value="point[axis]" type="number" step="any" @change="changeRoute(i,axis,$event)" /></label><button @click="removeRoute(i)">删除点</button></div>
      <button @click="addBehavior">添加行为</button><div v-for="(behavior,i) in selected.behaviors" :key="i" class="behavior">
        <label>动作<select :value="behavior.action" aria-label="行为动作" @change="changeBehavior(i,'action',$event)"><option value="follow">跟车</option><option value="cut-in">切入</option><option value="cross">横穿</option><option value="wrong-way">逆行</option><option value="run-red-light">闯红灯</option><option value="set-speed">变速</option><option value="stop">停车</option></select></label>
        <label>触发<select :value="behavior.trigger.type" aria-label="行为触发" @change="changeBehavior(i,'trigger.type',$event)"><option value="time">时间</option><option value="distance">距离</option><option value="speed">速度</option></select></label>
        <label>阈值<input :value="behavior.trigger.value" type="number" step="any" @change="changeBehavior(i,'trigger.value',$event)" /></label><label>比较<select :value="behavior.trigger.comparison" aria-label="触发比较" @change="changeBehavior(i,'trigger.comparison',$event)"><option value="at-least">不小于</option><option value="at-most">不大于</option></select></label>
        <label v-if="behavior.trigger.type === 'distance'">参照对象<select :value="behavior.trigger.targetId || ''" @change="changeBehavior(i,'trigger.targetId',$event)"><option value="" disabled>请选择</option><option v-for="actor in state.actors.filter(a=>a.id!==selected?.id)" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label>
        <label v-if="behavior.action === 'follow'">跟随对象<select :value="behavior.targetId || ''" @change="changeBehavior(i,'targetId',$event)"><option value="" disabled>请选择</option><option v-for="actor in state.actors.filter(a=>a.id!==selected?.id && a.kind==='vehicle')" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label>
        <label v-if="behavior.action === 'set-speed'">目标速度<input :value="behavior.speedMps" type="number" step="any" @change="changeBehavior(i,'speedMps',$event)" /></label><button @click="removeBehavior(i)">删除行为</button>
      </div></fieldset><p class="hint">资产、道路与动力学使用保存的精确版本；制作意图尚未通过 CARLA 执行验证。</p>
    </aside>
    <footer :class="{ warning: !!(error || meta.error || resourceError || modelError) }" role="status">{{ error || meta.error || resourceError || modelError || (meta.loading ? '正在读取场景及精确资源…' : meta.writing ? '正在保存并核对主平台…' : status || meta.message) }}<small v-if="meta.scenarioId"> · {{ meta.scenarioId }}</small></footer>
    <SceneLeaveDialog v-if="leavePrompt" :prompt="leavePrompt" :busy="meta.busy" :unknown="meta.writeBlocked" :can-save="!meta.readOnly && !meta.writeBlocked" @choose="leaveGuard.choose"/>
    <div v-if="meta.writeBlocked" class="write-lock"><strong>写入结果待查证，已阻止重复提交</strong><p>{{ meta.error }}</p><label>场景编号<input v-model="lookupId" :placeholder="meta.scenarioId || '从场景库核对编号'" /></label><label>版本编号（发布查证）<input v-model="lookupVersion" /></label><button :disabled="meta.busy" @click="reconcile">只读查证</button><button @click="showLibrary">查看场景库</button></div>
    <div v-if="library" class="scrim" @click.self="library = false"><section class="dialog library-dialog" role="dialog" aria-modal="true" aria-label="打开场景" tabindex="-1" @keydown="dialogKeys"><h2>打开场景与历史版本</h2><button class="close" @click="library = false" aria-label="关闭场景库">×</button><label>场景<select v-model="sceneChoice" aria-label="选择场景"><option value="">请选择</option><option v-for="item in meta.scenes" :key="item.id" :value="item.id">{{ item.name }} · {{ item.id }}</option></select></label><button :disabled="meta.busy || !sceneChoice" @click="openScene(sceneChoice)">打开当前草稿</button><button :disabled="libraryBusy" @click="showLibrary">刷新列表</button><p v-if="!libraryBusy && !meta.scenes.length" class="hint">没有已保存的制作场景；旧原生场景沿用原入口查看。</p>
      <template v-if="meta.scenarioId"><h3>当前场景历史</h3><label>发布版本<select v-model="versionChoice" aria-label="选择发布版本"><option value="">请选择只读版本</option><option v-for="item in meta.versions" :key="item.id" :value="item.id">{{ item.version }} · {{ item.id }}</option></select></label><button :disabled="meta.busy || !versionChoice" @click="openScene(meta.scenarioId!,versionChoice)">只读打开版本</button><button :disabled="meta.busy" @click="openScene(meta.scenarioId!)">回到当前草稿</button></template><p v-if="meta.readOnly" class="hint">历史不可修改。需要继续编辑请回到当前草稿，或另存为新场景。</p><p v-if="error || meta.error" class="warning">{{ error || meta.error }}</p>
    </section></div>
    <div v-if="exportDialog" class="scrim" @click.self="exportDialog = false"><section class="dialog export-dialog" role="dialog" aria-modal="true" aria-label="标准导出检查" tabindex="-1" @keydown="dialogKeys"><h2>标准导出检查</h2><button class="close" @click="exportDialog = false" aria-label="关闭导出检查">×</button><p class="hint">检查当前完整文档、道路原件和精确资产。缺少车辆结构或性能来源时不填通用值，不生成未验证文件。</p><p v-if="exportBusy" role="status">正在核对主平台原件、版本和工具…</p><template v-else-if="exportResult"><p :class="exportResult.ready ? 'hint' : 'warning'">{{ exportResult.ready ? '当前文档已通过标准包及 esmini 验证，CARLA 尚未验证' : '当前尚未具备完整标准导出条件' }}</p><h3>已核对</h3><ul class="passed-checks"><li v-for="check in exportResult.checks.filter(item => item.passed)" :key="check.name" :data-check="check.name">{{ check.detail || check.name }}</li></ul><h3>待补齐</h3><ul class="export-issues"><li v-for="(issue,index) in exportResult.issues" :key="index + ':' + issue.field + issue.code" :data-code="issue.code"><strong>{{ issue.field }}</strong><p>{{ issue.message }}</p></li></ul></template><p v-else class="hint">{{ error || '文档已变更，请重新检查当前版本。' }}</p><button v-if="exportResult?.ready" :disabled="packageBusy" @click="downloadPackage">下载已验证标准包</button><button :disabled="meta.busy || exportBusy || packageBusy" @click="checkExport">重新检查</button><button @click="exportDialog = false">返回编辑</button></section></div>
    <div v-if="settings" class="scrim" @click.self="settings = false"><section class="dialog" role="dialog" aria-modal="true" aria-label="场景参数" tabindex="-1" @keydown="dialogKeys"><h2>场景参数</h2><fieldset :key="editEpoch" :disabled="locked"><label>道路摘要<input v-model="roadSha" /></label><button @click="bindRoad">读取并绘制平台道路</button><label>场景名<input :value="state.name" @change="changeScene('name',$event)" /></label><label>说明<input :value="state.description" @change="changeScene('description',$event)" /></label><label>天气<select :value="state.environment.weather" aria-label="天气" :disabled="!!state.environment.standardDefinition" @change="changeEnvironment('weather',$event)"><option v-for="(label,key) in {clear:'晴',cloudy:'阴',rain:'雨',snow:'雪',fog:'雾',dust:'沙尘',night:'夜晚',dawn:'黎明',dusk:'黄昏'}" :key="key" :value="key">{{ label }}</option></select></label><label v-if="state.road">路面 μ<input :value="state.road.roadMu" type="number" min="0.1" max="0.9" step="0.05" @change="changeFriction" /></label><label>时长（秒）<input :value="state.durationS" type="number" @change="changeScene('durationS',$event)" /></label></fieldset><StandardEnvironmentEditor :environment="state.environment" :disabled="locked" @apply="next => operation(() => editScene(state,{environment:next}))"/><p class="hint">天气、摩擦与行为为场景设计。真实引擎生效仍需独立验证。</p><button @click="settings = false">完成</button></section></div>
  </main>
</template>
<style scoped>
.composer{position:fixed;inset:0;background:#08131d;color:#e7f1f5;overflow:hidden;font-family:"Microsoft YaHei",system-ui}.viewport{position:absolute;inset:0;background:radial-gradient(circle at 50% 45%,#193446 0,#0b1823 48%,#07111a 100%)}.viewport.placing{cursor:crosshair}.bar,.left,.right,.dialog{background:rgba(12,29,41,.94);border:1px solid #29495b;border-radius:10px;box-shadow:0 14px 45px #0005}.bar{position:absolute;top:14px;left:14px;right:14px;min-height:56px;display:flex;align-items:center;gap:14px;padding:8px 16px}.bar a{color:#9db9c7;text-decoration:none;font-size:12px}.save-state{min-width:94px}.bar h1{font-size:18px;margin:0;white-space:nowrap}.bar span{color:#92adba;font-size:12px}.bar nav{margin-left:auto;display:flex;align-items:center;gap:6px;flex-wrap:wrap}.bar nav a{color:#a9c8d7;text-decoration:none;padding:7px 8px;font-size:11px}.bar nav a:hover{color:#fff}.left{position:absolute;top:88px;bottom:62px;left:14px;width:274px;padding:15px;overflow:auto}.right{position:absolute;top:88px;bottom:62px;right:14px;width:274px;padding:15px;overflow:auto}.left h2,.right h2{font-size:15px;margin:0 0 12px}.left select{width:100%}.vehicle-entry{display:block;margin:0 0 12px;color:#7dd3fc;font-size:12px;text-decoration:none}.row{padding:10px 8px;border-bottom:1px solid #263f4d;cursor:pointer}.row.sel{background:#1a4055;border-radius:6px}.row small{display:block;color:#86a4b3;font-size:10px;margin-top:4px}.actions{display:flex;flex-wrap:wrap;margin-top:8px}.composer button{background:#1a3749;color:#e3f0f4;border:1px solid #2d566d;border-radius:6px;padding:7px 10px;margin:3px;cursor:pointer;font:inherit;font-size:12px}.composer button:disabled{opacity:.4;cursor:default}.composer fieldset{border:0;padding:0;margin:0;min-width:0}.composer button:hover:not(:disabled){background:#24566e}.composer button.primary{background:#1877a8;border-color:#3f9dca}.right label,.dialog label{display:flex;justify-content:space-between;gap:8px;align-items:center;margin:10px 0;font-size:12px}.right input,.right select,.dialog input,.dialog select,.left select{background:#163243;color:#eef6f8;border:1px solid #3a6173;border-radius:5px;padding:7px;max-width:140px}.left select{max-width:none}.right input{width:104px}.composer footer{position:absolute;bottom:14px;left:14px;right:14px;padding:10px 13px;color:#a8c1cc;font-size:12px;background:rgba(12,29,41,.94);border:1px solid #29495b;border-radius:8px}.warning{color:#ffc3aa!important}.hint{font-size:11px;line-height:1.7;color:#89a7b6}.route-point,.behavior{border-top:1px solid #2a4859;padding:7px 0}.scrim{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:#06111acc;z-index:10}.dialog{position:relative;width:460px;max-width:calc(100vw - 64px);max-height:calc(100vh - 90px);overflow:auto;padding:22px}.dialog select{width:260px;max-width:260px}.library-dialog{width:620px}.export-dialog{width:680px}.export-dialog ul{padding-left:20px;font-size:12px;line-height:1.7}.export-dialog li{margin:14px 0;overflow-wrap:anywhere}.export-dialog li strong{font-size:11px;color:#aac5d7}.export-dialog li p{margin:4px 0;color:#d4c4ad}.library-dialog label{align-items:flex-start;flex-direction:column}.library-dialog select{width:100%;max-width:none}.dialog .close{position:absolute;right:12px;top:12px}.write-lock{position:absolute;z-index:15;top:95px;left:calc(50% - 260px);width:490px;padding:18px;border:1px solid #924c40;background:#382824;color:#ffd5c0;border-radius:8px;font-size:12px}.write-lock label{display:block;margin:10px 0}.write-lock input{display:block;box-sizing:border-box;width:100%;padding:6px;background:#1b2835;border:1px solid #77584c;color:#fff}.render-stats{font-variant-numeric:tabular-nums}.dialog input{width:230px;max-width:230px}.dialog h2{font-size:18px;margin:0 0 16px}
@media(max-width:1150px){.bar{flex-wrap:wrap}.bar nav{margin-left:0}.left,.right{top:128px;width:230px}}@media(max-width:760px){.left{width:190px}.right{width:205px}.bar{gap:8px}.bar nav{gap:3px}.bar span{display:none}}
</style>
