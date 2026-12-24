<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, toRaw, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router'
import SceneLeaveDialog from './SceneLeaveDialog.vue'
import { createSceneLeaveGuard, type SceneLeavePrompt } from './sceneLeaveGuard'
import SceneViewport from './SceneViewport.vue'
import ActorEditorDialog, { type ActorEditFields } from './ActorEditorDialog.vue'
import SceneSettingsDialog, { type SceneSettingsApply } from './SceneSettingsDialog.vue'
import SceneRoadPicker from './SceneRoadPicker.vue'
import AssetSelectionDialog from './AssetSelectionDialog.vue'
import OpenSceneDialog from './OpenSceneDialog.vue'
import RoadTransferDialog from './RoadTransferDialog.vue'
import SceneExportDialog from './SceneExportDialog.vue'
import SourceModelLibrary from './SourceModelLibrary.vue'
import ScriptTemplatePicker from './ScriptTemplatePicker.vue'
import ScriptProperties from './ScriptProperties.vue'
import { describeScriptTrigger, scriptTemplates, type SceneScript, type ScriptTemplate } from './sceneScript'
import type { buildScriptTemplate } from './sceneScriptTemplates'
import type { AuthoringOperation } from './authoringWriteState'
import { assetKindLabels, getAssetVersion, useActorAssets, type ActorAssetRecord } from './assetTypes'
import { addActor, alignActors, bindActorAsset, copyActors, createComposerState, editScene, forkComposer, moveActors, normalizeActor,
  removeActors, selectActors, setActorRoute, setRoad, undo, redo, updateActor, validateComposer, beginLegacyMigration, finishMigration,
  resolveMigrationActor, setMigrationActor, setMigrationFields, resetComposer, installScript, updateScript, type ComposerState, type SceneActor, type ScenePose, type MigrationActorDraft } from './sceneComposer'
import { isSceneRecord } from './sceneDocument'
import { loadComposerDocument, saveComposerDocument, saveComposerAsNew, publishComposerDocument } from './sceneDocumentApi'
import { deriveRoadFriction, loadSavedRoad } from './sceneRoadBinding'
import type { RoadPreviewData } from './roads'
import { sceneEntryTarget } from './sceneEntry'
import { applyComposerRoadTransfer, prepareComposerRoadTransfer, type ComposerRoadTransfer } from './sceneRoadTransfer'

// Treat the root as an object to avoid Vue recursively expanding arbitrary archived JSON in its TypeScript unwrap type.
const state = reactive<object>(createComposerState()) as ComposerState, catalog = useActorAssets(), exactAssets = shallowRef<ActorAssetRecord[]>([]), roadPreview = shallowRef<RoadPreviewData | null>(null)
const router = useRouter()
const standardTarget = computed(() => '/compose-standard' + (state.session.scenarioId ? '?scenarioId=' + encodeURIComponent(state.session.scenarioId) + (state.session.versionId ? '&versionId=' + encodeURIComponent(state.session.versionId) : '') : ''))
function navigate(path: string) { void router.push(path) }
const viewport = ref<InstanceType<typeof SceneViewport>>(), status = ref('先选择真实道路，再从剧本模板建立参与者、事件和判定规则。'), error = ref(''), viewError = ref(''), busy = ref(false), resourceBusy = ref(false)
const visibleError = computed(() => [error.value, viewError.value].filter(Boolean).join('；'))
const settings = ref(false), roadPicker = ref(false), assetPicker = ref(false), openPicker = ref(false), actorDialog = shallowRef<SceneActor | MigrationActorDraft | null>(null), actorError = ref(''), settingsError = ref(''), assetError = ref(''), bindingTarget = ref(''), query = ref(''), objectsCollapsed = ref(false)
const pendingOpen = shallowRef<{ id: string; versionId?: string } | null>(null), confirmNew = ref(false), confirmRemove = ref(false), saveAsDialog = ref(false), saveAsName = ref(''), showOriginal = ref(false)
const exportDialog = ref(false), publishConfirm = ref(false), publishedVersion = ref('')
const sourceDialog = ref(false)
const templatePicker = ref<ScriptTemplate | null>(null), eventSelection = ref(''), auxiliaries = ref(false)
const inspectorPending = ref(false)
const inspectorRevision = ref(0)
const scriptLocked = computed(() => readOnly.value || busy.value || unresolvedWrite.value || migration.value)
const runBlocker = computed(() => !state.script ? '先选择模板并完成剧本、保存发布。' : state.session.dirty || !state.session.versionId && !publishedVersion.value ? '先保存并发布不可变版本。' : '资产原生资格与剧本运行时尚未完成真机验证；到建模工作台补内容包与原生验证后继续。')
function applyTemplate(result: ReturnType<typeof buildScriptTemplate>) {
  perform(() => installScript(state, result.actors, result.assets, result.script), '剧本已基于真实道路和精确资产建立，可整体撤销；参数是设计值，尚未执行 CARLA。')
  if (!error.value) { result.assets.forEach(a => assetMetadata.set(`${a.assetId}@${a.version}`, a)); templatePicker.value = null; eventSelection.value = ''; viewport.value?.fit() }
}
function applyScript(script: SceneScript) { perform(() => updateScript(state, script), '剧本修改已应用；画布、事件顺序和判定规则已同步，可撤销。', true) }
function applyInlineActor(actor: SceneActor) { perform(() => updateActor(state, actor.id, actor), '参与者参数已应用并同步到画布，可撤销。', true) }
function chooseEvent(id: string) { if (pendingProperties()) return; const event = state.script?.events.find(e => e.id === id); if (event) choose([event.actorId]); eventSelection.value = id }
function pendingProperties() { if (!inspectorPending.value) return false; error.value = '右侧属性有未应用修改；请先应用或放弃本次属性修改后继续。'; return true }
const exportOperation = ref<AuthoringOperation>({ pending: false, unknown: false })
const publishHost = ref<HTMLElement>(); let publishPrevious: HTMLElement | null = null
watch(publishConfirm, async value => {
  if (value) {
    publishPrevious = typeof document !== 'undefined' && typeof HTMLElement !== 'undefined' && document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick(); publishHost.value?.focus()
  } else if (publishPrevious?.isConnected) publishPrevious.focus()
})
function publishKeys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); if (!busy.value) publishConfirm.value = false; return }
  if (event.key !== 'Tab' || !publishHost.value) return
  const nodes = [...publishHost.value.querySelectorAll<HTMLButtonElement>('button')].filter(node => !node.disabled)
  const first = nodes[0], last = nodes.at(-1)
  if (!first) { event.preventDefault(); return }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === publishHost.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === publishHost.value)) { event.preventDefault(); first.focus() }
}
const pendingRoadTransfer = shallowRef<ComposerRoadTransfer | null>(null), transferBusy = ref(false), transferError = ref('')
const controller = new AbortController(); let resourceController: AbortController | undefined, resourceRevision = 0, closed = false
let transferController: AbortController | undefined, transferRevision = 0
const assetMetadata = new Map<string, ActorAssetRecord>(); let previewSha = ''
const migration = computed(() => state.session.mode === 'migration'), readOnly = computed(() => state.session.readOnly)
const unresolvedWrite = computed(() => state.session.status === 'unknown')
const exportSourceLocked = computed(() => exportDialog.value && (exportOperation.value.pending || exportOperation.value.unknown))
const canSave = computed(() => !readOnly.value && !migration.value && !unresolvedWrite.value && !inspectorPending.value)
const leavePrompt = shallowRef<SceneLeavePrompt | null>(null)
const leaveGuard = createSceneLeaveGuard(() => ({ dirty: state.session.dirty || inspectorPending.value, busy: busy.value || exportOperation.value.pending,
  unknown: unresolvedWrite.value || exportDialog.value && exportOperation.value.unknown, canSave: canSave.value }), () => save(), prompt => { leavePrompt.value = prompt })
onBeforeRouteLeave(to => leaveGuard.request(to.fullPath))
onBeforeRouteUpdate(async (to, from) => {
  try {
    const target = sceneEntryTarget(new URL(to.fullPath, 'http://scene-editor.invalid').search)
    const previous = sceneEntryTarget(new URL(from.fullPath, 'http://scene-editor.invalid').search)
    if (JSON.stringify(target) === JSON.stringify(previous)) return true
    if (!await leaveGuard.request(to.fullPath)) return false
    if (target) return open(target, true)
    newScene(true); return true
  } catch (cause) { error.value = failure(cause); return false }
})
const sceneTitle = computed(() => {
  if (state.session.mode === 'legacy' || migration.value) return state.session.migrationDraft?.name?.trim() ? state.session.migrationDraft.name : '旧档案待补名称'
  if (state.session.mode === 'native') {
    const original = state.session.originalSnapshot, metadata = isSceneRecord(original) && isSceneRecord(original.metadata) ? original.metadata : null
    return typeof metadata?.name === 'string' && metadata.name.trim() ? metadata.name : '原生场景档案'
  }
  return state.name
})
const rows = computed(() => migration.value ? state.session.migrationDraft?.actors ?? [] : state.actors)
const selected = computed(() => rows.value.find(actor => state.selectedIds.includes(actor.id)))
const filtered = computed(() => rows.value.filter(actor => (actor.name ?? '').toLowerCase().includes(query.value.toLowerCase())))
function ready(asset: ActorAssetRecord) { return asset.available && asset.frameDeclaration && asset.placementReady !== false && (!asset.productionBundle || asset.productionBundle.available) }
// Business selections include resolved actors whose render assets are missing; ActorLayer owns render admission.
const renderActors = computed(() => state.actors)
const saveLabel = computed(() => ({ idle: '未保存', loading: '读取中', validating: '核验中', saving: '保存中', saved: '已独立读回', unknown: '结果未知', conflict: '版本冲突', error: '操作未完成' }[state.session.status]))
const roles = { ego: '主车', traffic: '参与者', static: '静态对象' }
function failure(e: unknown) { return e instanceof Error ? e.message : '操作失败，当前编排内容保留' }
function perform(action: () => void, message?: string, fromInspector = false) { if (!fromInspector && pendingProperties()) return; error.value = ''; try { action(); if (fromInspector) { inspectorPending.value = false; inspectorRevision.value++ }; if (message) status.value = message } catch (e) { error.value = failure(e) } }
function choose(ids: string[]) { if (pendingProperties()) return; eventSelection.value = ''; selectActors(state, ids) }
function chooseRow(id: string, event: MouseEvent) { choose(event.ctrlKey || event.metaKey || event.shiftKey ? state.selectedIds.includes(id) ? state.selectedIds.filter(value => value !== id) : [...state.selectedIds, id] : [id]) }
function editSelected() { if (selected.value) { actorDialog.value = structuredClone(toRaw(selected.value)); actorError.value = '' } }
function applyActor(actor: ActorEditFields) {
  try { if (migration.value) setMigrationActor(state, actor.id, { name: actor.name, pose: actor.pose, speedMps: actor.speedMps, route: actor.route, behaviors: actor.behaviors }); else updateActor(state, actor.id, normalizeActor({ ...state.actors.find(row=>row.id===actor.id), ...actor })); actorDialog.value = null; status.value = '对象修改已应用，可撤销。' }
  catch (e) { actorError.value = failure(e) }
}
function beginAdd() { bindingTarget.value = ''; assetError.value = ''; assetPicker.value = true }
function beginBinding() { if (selected.value) { bindingTarget.value = selected.value.id; assetError.value = ''; assetPicker.value = true } }
function useAsset(value: { asset: ActorAssetRecord; role: SceneActor['role'] }) {
  try { if (bindingTarget.value) { if (migration.value) resolveMigrationActor(state, bindingTarget.value, value.asset); else bindActorAsset(state, bindingTarget.value, value.asset) } else addActor(state, value.asset, value.role); assetMetadata.set(`${value.asset.assetId}@${value.asset.version}`, value.asset); assetPicker.value = false; status.value = '已明确绑定登记资产版本；蓝图和引擎效果仍待验证。' }
  catch (e) { assetError.value = failure(e) }
}
function onPoses(poses: { id: string; pose: ScenePose }[]) { perform(() => moveActors(state, poses), '位姿已作为一次事务应用，可撤销。') }
function onRoute(value: { id: string; route: SceneActor['route'] }) { perform(() => setActorRoute(state, value.id, value.route), '路线修改已应用，可撤销。') }
async function resources(force = false) {
  resourceController?.abort(); resourceController = new AbortController(); const signal = AbortSignal.any([controller.signal, resourceController.signal]), current = ++resourceRevision
  resourceBusy.value = true
  const references = [...new Map(state.actors.map(actor => [`${actor.assetId}@${actor.assetVersion}`, actor])).values()]
  const referenceTarget = references.map(actor => `${actor.assetId}@${actor.assetVersion}`).sort().join(','), roadTarget = JSON.stringify(state.road)
  if (force) { assetMetadata.clear(); roadPreview.value = null; previewSha = '' }
  exactAssets.value = references.flatMap(actor => assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`) ? [assetMetadata.get(`${actor.assetId}@${actor.assetVersion}`)!] : [])
  const assetResults = Promise.allSettled(references.filter(actor => force || !assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`)).map(actor => getAssetVersion(actor.assetId, actor.assetVersion, signal)))
  const road = state.road, nextSha = road?.source === 'opendrive' ? road.fileSha256 : ''
  if (previewSha !== nextSha) { roadPreview.value = null; previewSha = '' }
  const roadResult = road?.source === 'opendrive' && (force || previewSha !== nextSha) ? Promise.allSettled([loadSavedRoad(road.fileSha256, signal)]) : Promise.resolve([])
  const [assets, roads] = await Promise.all([assetResults, roadResult])
  if (closed || signal.aborted || current !== resourceRevision) return
  if (roadTarget !== JSON.stringify(state.road) || referenceTarget !== [...new Set(state.actors.map(actor => `${actor.assetId}@${actor.assetVersion}`))].sort().join(',')) { resourceBusy.value = false; return }
  const issues: string[] = []
  for (const result of assets) if (result.status === 'fulfilled') { const asset = result.value; assetMetadata.set(`${asset.assetId}@${asset.version}`, asset); if (!ready(asset)) issues.push(`${asset.name}第${asset.version}版原件、坐标或制作包不可用，未加载替代模型`) } else issues.push(failure(result.reason))
  exactAssets.value = references.flatMap(actor => assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`) ? [assetMetadata.get(`${actor.assetId}@${actor.assetVersion}`)!] : [])
  for (const result of roads) if (result.status === 'fulfilled') { roadPreview.value = result.value.preview; previewSha = nextSha } else issues.push(failure(result.reason))
  if (!nextSha) previewSha = ''
  resourceBusy.value = false
  if (road?.source === 'carla-map') issues.push('内置 CARLA 地图几何未接入编辑器，本页不生成替代道路。')
  if (issues.length) error.value = [...new Set(issues)].join('；')
}
watch(() => `${state.road?.source === 'opendrive' ? state.road.fileSha256 : state.road?.source ?? ''}|${[...new Set(state.actors.map(actor => `${actor.assetId}@${actor.assetVersion}`))].sort().join(',')}`, () => void resources())
function bindRoad(binding: Awaited<ReturnType<typeof loadSavedRoad>>) { perform(() => migration.value ? setMigrationFields(state, { road: binding.road }) : setRoad(state, binding.road), '道路原件已核验并绑定，可撤销。'); if (!error.value) { roadPreview.value = binding.preview; roadPicker.value = false; viewport.value?.fit() } }
async function receiveRoadTransfer(incomingScene = false) {
  try {
    const offer = await prepareComposerRoadTransfer(state, { incomingScene, signal: controller.signal })
    if (!closed && offer) { pendingRoadTransfer.value = offer; transferError.value = ''; status.value = '道路制作结果已独立核验，请确认是否绑定到当前场景。' }
  } catch (e) { if (!closed && !controller.signal.aborted) error.value = failure(e) }
}
function cancelRoadTransfer() {
  transferRevision++; transferController?.abort(); pendingRoadTransfer.value = null; transferError.value = ''
  if (transferBusy.value) { transferBusy.value = false; busy.value = false }
}
async function confirmRoadTransfer() {
  const offer = pendingRoadTransfer.value
  if (!offer || busy.value) return
  const request = transferController = new AbortController(), signal = AbortSignal.any([controller.signal, request.signal]), revision = ++transferRevision
  transferBusy.value = busy.value = true; transferError.value = ''
  try {
    const binding = await applyComposerRoadTransfer(state, offer, signal)
    if (closed || signal.aborted || revision !== transferRevision) return
    roadPreview.value = binding.preview; previewSha = offer.sha256; pendingRoadTransfer.value = null
    status.value = '道路制作结果已再次独立读回并绑定到当前场景，可撤销；对象和其他编辑已保留。'; viewport.value?.fit()
  } catch (e) { if (!closed && !signal.aborted && revision === transferRevision) transferError.value = failure(e) }
  finally { if (!closed && revision === transferRevision) transferBusy.value = busy.value = false }
}
async function applySettings(value: SceneSettingsApply) {
  if (readOnly.value || unresolvedWrite.value) { settingsError.value = '当前场景只读或写入结果未知，请先核对主平台，未执行材料派生或应用编辑'; return }
  if (busy.value) return
  const revision = state.revision, sourceRoad = migration.value ? state.session.migrationDraft?.road : state.road; settingsError.value = ''; busy.value = true
  try {
    const derived = value.friction ? await deriveRoadFriction(sourceRoad!, value.friction.roadMu, value.friction.segments, controller.signal) : undefined
    if (closed) return
    if (state.revision !== revision) throw new Error('处理期间编排已变化，已保留新原件，请重新打开设置核对后再应用')
    if (migration.value) setMigrationFields(state, { ...value.fields, ...(derived ? { road: derived.road } : {}) }); else editScene(state, { fields: value.fields, ...(derived ? { road: derived.road } : {}) })
    if (derived) roadPreview.value = derived.preview; settings.value = false; status.value = derived ? '新材料道路原件已保存并读回，场景设置整体作为一次事务应用。' : '场景设置已作为一次事务应用，可撤销。'
  } catch (e) { settingsError.value = failure(e) } finally { busy.value = false }
}
async function save(asNew = false) {
  if (pendingProperties()) return false
  if (busy.value || unresolvedWrite.value) { error.value = '当前写入未确认，请先核对主平台，禁止重复提交。'; return false }
  error.value = ''; busy.value = true
  try { const result = asNew ? await saveComposerAsNew(state, { signal: controller.signal }) : await saveComposerDocument(state, { signal: controller.signal }); status.value = `场景已保存并从主平台独立读回。${result?.sha256 ? `摘要 ${result.sha256}` : ''}`; saveAsDialog.value = false; return true }
  catch (e) { error.value = failure(e); status.value = '保存未确认，当前内容保留；结果未知时禁止自动重发。'; return false } finally { busy.value = false }
}
function beginPublish() {
  if (pendingProperties()) return
  if (closed) return
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value || readOnly.value || migration.value || state.session.mode !== 'draft'
      || !state.session.scenarioId || state.session.dirty) { error.value = '请先保存当前草稿并完成独立读回，再发布不可变版本。'; return }
  publishConfirm.value = true
}
async function publish() {
  if (pendingProperties()) return
  if (closed) return
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value || readOnly.value || migration.value || state.session.mode !== 'draft'
      || !state.session.scenarioId || state.session.dirty) { error.value = '当前草稿未保存或写入未确认，未发布版本。'; return }
  busy.value = true; error.value = ''
  try {
    const result = await publishComposerDocument(state, { signal: controller.signal })
    if (closed) return
    if (!result.versionId) throw new Error('发布回执缺少不可变版本编号，请核对主平台')
    publishedVersion.value = result.versionId; publishConfirm.value = false
    status.value = `不可变版本 ${result.version} 已发布并独立读回。下一步创建测试任务并完成原生运行预检。`
  } catch (cause) { if (!closed) error.value = failure(cause) }
  finally { if (!closed) busy.value = false }
}
function beginExport() {
  if (closed) return
  if (busy.value || unresolvedWrite.value || migration.value || !state.session.scenarioId
      || !['draft','history'].includes(state.session.mode)) { error.value = '请先打开或保存完整制作场景；未知写入与迁移副本不能导出。'; return }
  exportDialog.value = true
}
function closeExport() { if (!exportOperation.value.pending) { exportDialog.value = false; exportOperation.value = { pending: false, unknown: false } } }
function beginOpenPicker() { if (!busy.value && !unresolvedWrite.value && !exportSourceLocked.value) openPicker.value = true }
async function open(value: { id: string; versionId?: string }, discard = false) {
  if (pendingProperties()) return false
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value) { error.value = '当前写入或导出作业未确认，不能切换场景；请先核对原目标。'; return false }
  if (state.session.dirty && !discard) { pendingOpen.value = value; return false }
  error.value = ''; busy.value = true
  try { await loadComposerDocument(state, value.id, { versionId: value.versionId, signal: controller.signal }); openPicker.value = false; pendingOpen.value = null; actorDialog.value = null; await resources(true); viewport.value?.fit(); status.value = state.session.readOnly ? '已打开只读版本或档案，原始内容保留。' : '已从主平台重开完整制作文档。'; return true }
  catch (e) { error.value = failure(e); return false } finally { busy.value = false }
}
function newScene(discard = false) { if (pendingProperties()) return; if (busy.value || unresolvedWrite.value || exportSourceLocked.value) { error.value = '当前写入或导出作业未确认，不能重置草稿；请先核对原目标。'; return } if (state.session.dirty && !discard) { confirmNew.value = true; return } resetComposer(state); publishedVersion.value = ''; confirmNew.value = false; error.value = ''; status.value = '已新建空白制作场景；未伪造道路或参与者。'; viewport.value?.cancel() }
function startSaveAs() { if (busy.value || unresolvedWrite.value || exportSourceLocked.value) return; saveAsName.value = state.name; saveAsDialog.value = true }
async function confirmSaveAs() { if (exportSourceLocked.value) return; try { if (state.session.readOnly) forkComposer(state); editScene(state, { fields: { name: saveAsName.value } }); await save(true) } catch (e) { error.value = failure(e) } }
function check() { const issues = validateComposer(state); error.value = issues.join('；'); status.value = issues.length ? '制作文档尚有待处理项。' : '本地结构核验通过；保存时仍会执行服务端规范化与完整读回。' }
function keys(event: KeyboardEvent) {
  if (exportDialog.value || publishConfirm.value) return
  if ((event.target as HTMLElement)?.closest('input,select,textarea,[role="dialog"]')) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); if (!readOnly.value && !busy.value && !migration.value) void save(); return }
  if (readOnly.value || busy.value || unresolvedWrite.value) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); perform(() => event.shiftKey ? redo(state) : undo(state)) }
  else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'y') { event.preventDefault(); perform(() => redo(state)) }
  else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'd' && !migration.value) { event.preventDefault(); perform(() => copyActors(state, state.selectedIds)) }
  else if (event.key === 'Delete' && state.selectedIds.length && !migration.value) { event.preventDefault(); confirmRemove.value = true }
}
function beforeUnload(event: BeforeUnloadEvent) { if (state.session.dirty || inspectorPending.value || busy.value || unresolvedWrite.value || exportOperation.value.pending || exportDialog.value && exportOperation.value.unknown) { event.preventDefault(); event.returnValue = '' } }
onMounted(() => {
  void catalog.load(); window.addEventListener('keydown', keys); window.addEventListener('beforeunload', beforeUnload)
  try { const target = sceneEntryTarget(window.location.search); if (target) { void receiveRoadTransfer(true); void open(target) } else void receiveRoadTransfer() }
  catch (e) { void receiveRoadTransfer(true); error.value = failure(e); status.value = '场景链接未打开，未选择替代场景。' }
})
onBeforeUnmount(() => { closed = true; leaveGuard.dispose(); resourceRevision++; transferRevision++; controller.abort(); transferController?.abort(); resourceController?.abort(); window.removeEventListener('keydown', keys); window.removeEventListener('beforeunload', beforeUnload) })
</script>
<template>
  <main class="composer" data-testid="scene-composer">
    <SceneViewport ref="viewport" :actors="renderActors" :assets="exactAssets" :road="roadPreview" :script="state.script" :selected-ids="state.selectedIds" :readonly="readOnly||busy||unresolvedWrite" @select="choose" @poses="onPoses" @route="onRoute" @error="viewError=$event"/>
    <header class="bar floating">
      <a href="/" @click.prevent="navigate('/')">〈 场景编辑</a>
      <div class="scene-name">
        <h1 v-if="readOnly">{{ sceneTitle }}</h1>
        <input v-else :value="sceneTitle" aria-label="场景名称" :disabled="scriptLocked" maxlength="256" @change="perform(()=>editScene(state,{name:($event.target as HTMLInputElement).value}))"/>
        <span>{{ readOnly?'只读':migration?'待解析副本':state.session.dirty?'有未保存修改':saveLabel }} · {{ state.session.versionId||publishedVersion||'草稿' }} · {{ state.script?scriptTemplates[state.script.template]:'待建立剧本' }} · {{ rows.length }} 个对象</span>
      </div>
      <nav>
        <button @click="check">校验</button>
        <div class="run-readiness"><button disabled aria-describedby="run-blocker">预览运行</button><span id="run-blocker">{{ runBlocker }}</span></div>
        <button @click="newScene()" :disabled="busy||unresolvedWrite||exportSourceLocked">新建</button>
        <button @click="beginOpenPicker" :disabled="busy||unresolvedWrite||exportSourceLocked">打开</button>
        <button @click="startSaveAs" :disabled="busy||migration||unresolvedWrite||exportSourceLocked">另存为</button>
        <button @click="settings=true" :disabled="busy||unresolvedWrite">场景与环境</button>
        <button @click="sourceDialog=true">模型来源</button>
        <a :href="standardTarget" @click.prevent="navigate(standardTarget)" title="读取已保存的精确场景；当前修改请先保存">兼容标准包</a>
        <a href="/tools" @click.prevent="navigate('/tools')">开源工具</a>
        <a href="/assets?create=vehicle" @click.prevent="navigate('/assets?create=vehicle')">创建车辆</a>
        <a href="/assets" @click.prevent="navigate('/assets')">资产库</a>
        <button @click="beginPublish" :disabled="readOnly||busy||migration||unresolvedWrite||exportSourceLocked||state.session.mode!=='draft'||!state.session.scenarioId||state.session.dirty">发布不可变版本</button>
        <button @click="beginExport" :disabled="busy||migration||unresolvedWrite||!state.session.scenarioId||!['draft','history'].includes(state.session.mode)">导出与验证</button>
        <button class="primary" @click="save()" :disabled="readOnly||busy||migration||unresolvedWrite">{{ busy?'处理中…':'保存并读回' }}</button>
        <button @click="auxiliaries=!auxiliaries" :aria-expanded="auxiliaries">文件与工具</button>
      </nav>
    </header>
    <section v-if="auxiliaries" class="auxiliary floating" aria-label="辅助工具">
      <a href="/tools" @click.prevent="navigate('/tools')">道路制作 ↗</a>
      <a href="/assets?create=vehicle" @click.prevent="navigate('/assets?create=vehicle')">创建车辆 ↗</a>
      <a href="/assets" @click.prevent="navigate('/assets')">资产库 ↗</a>
      <a href="/modeling" @click.prevent="navigate('/modeling')">建模工作台 ↗</a>
      <a :href="standardTarget" @click.prevent="navigate(standardTarget)">兼容标准包 ↗</a>
    </section>    <section class="operations floating" aria-label="编排操作"><button @click="roadPicker=true" :disabled="readOnly||busy||unresolvedWrite">{{ state.road?'更换道路':'选择道路' }}</button><button @click="beginAdd" :disabled="readOnly||busy||unresolvedWrite||migration">添加对象</button><span class="separator"/><button @click="perform(()=>undo(state))" :disabled="readOnly||busy||unresolvedWrite||!state.undo.length" title="Ctrl+Z">撤销</button><button @click="perform(()=>redo(state))" :disabled="readOnly||busy||unresolvedWrite||!state.redo.length" title="Ctrl+Y">重做</button><span class="separator"/><button @click="perform(()=>copyActors(state,state.selectedIds))" :disabled="readOnly||busy||unresolvedWrite||migration||!state.selectedIds.length">复制</button><button @click="confirmRemove=true" :disabled="readOnly||busy||unresolvedWrite||migration||!state.selectedIds.length">删除</button><button @click="perform(()=>alignActors(state,'x'))" :disabled="readOnly||busy||unresolvedWrite||migration||state.selectedIds.length<2">东向对齐</button><button @click="perform(()=>alignActors(state,'y'))" :disabled="readOnly||busy||unresolvedWrite||migration||state.selectedIds.length<2">北向对齐</button><button @click="check">校验</button></section>
    <aside class="objects floating" :class="{collapsed:objectsCollapsed}"><div class="objects-head"><button @click="objectsCollapsed=!objectsCollapsed" :aria-expanded="!objectsCollapsed">{{ objectsCollapsed?'展开对象':'场景对象' }}<span>{{ rows.length }}</span></button><span v-if="!objectsCollapsed">已选 {{ state.selectedIds.length }}</span></div><template v-if="!objectsCollapsed"><section class="template-list"><h3>剧本模板</h3><button v-for="(label,key) in scriptTemplates" :key="key" :class="{active:state.script?.template===key}" :disabled="scriptLocked" @click="templatePicker=key">{{ label }}</button><h3>道路</h3><p>{{ state.road?.source==='opendrive'?'已绑定真实 OpenDRIVE':state.road?'地图几何待接入':'尚未选择道路' }}</p><button @click="roadPicker=true" :disabled="scriptLocked">{{ state.road?'更换道路':'选择真实道路' }}</button><a href="/tools" @click.prevent="navigate('/tools')">制作道路 ↗</a><h3>参与者</h3><button @click="beginAdd" :disabled="scriptLocked">添加真实资产</button><button @click="settings=true" :disabled="scriptLocked">场景与环境</button></section><input v-model="query" aria-label="搜索场景对象" placeholder="搜索对象名称"/><div class="object-list"><p v-if="!filtered.length" class="empty">{{ rows.length?'没有匹配对象':'选择已登记资产添加对象，未生成占位模型。' }}</p><button v-for="actor in filtered" :key="actor.id" class="object-row" :class="{selected:state.selectedIds.includes(actor.id)}" @click="chooseRow(actor.id,$event)" @dblclick="choose([actor.id]);editSelected()"><strong>{{ actor.name||'名称待补充' }}</strong><small>{{ roles[actor.role] }} · {{ actor.kind?assetKindLabels[actor.kind]:'分类待绑定' }} · {{ actor.assetVersion?`第 ${actor.assetVersion} 版`:'版本未绑定' }}</small><span v-if="!exactAssets.some(asset=>asset.assetId===actor.assetId&&asset.version===actor.assetVersion&&ready(asset))" class="unavailable">{{ resourceBusy?'核验中':'原件或坐标待处理' }}</span><span v-if="migration&&'behaviorsResolved' in actor&&!actor.behaviorsResolved" class="unavailable">原行为待复核</span></button></div><div v-if="selected" class="selected-actions"><button @click="editSelected">{{ readOnly?'查看对象':'编辑对象' }}</button><button @click="beginBinding" :disabled="readOnly||busy||unresolvedWrite">{{ migration?'明确绑定资产':'换绑资产版本' }}</button><button @click="viewport?.focus()">聚焦</button><button v-if="migration" @click="perform(()=>setMigrationActor(state,selected!.id,{behaviorsResolved:true}),'已明确复核当前对象的动作与触发。')">确认行为已复核</button></div></template></aside>
    <section v-if="readOnly||migration" class="readonly-note floating"><b>{{ migration?'旧档案解析副本':state.session.mode==='history'?'历史版本只读':state.session.mode==='legacy'?'旧场景档案只读':'原生场景原件只读' }}</b><span>{{ migration?'逐对象明确绑定版本、复核行为；补道路、环境与时长后形成新场景。':'原始快照保持不变；编辑需另存为新场景。' }}</span><button @click="showOriginal=true">原始档案与待处理项</button><button v-if="state.session.mode==='legacy'" @click="perform(()=>beginLegacyMigration(state),'已建立待解析副本，未改写原始档案。')">建立解析副本</button><button v-if="migration" class="primary" @click="perform(()=>finishMigration(state),'解析完成，已成为新的制作场景；请保存并读回。')">完成解析为新场景</button></section>
    <div v-if="!migration" class="script-inspector"><ScriptProperties :actor="state.actors.find(a=>a.id===selected?.id)" :actors="state.actors" :script="state.script" :readonly="scriptLocked" :revision="state.revision+inspectorRevision" :event-id="eventSelection" @actor="applyInlineActor" @script="applyScript" @advanced="editSelected" @dirty="inspectorPending=$event"/></div>
    <section class="event-timeline" aria-label="事件时间轴"><header><b>事件时间轴</b><span>{{ state.durationS }} s · {{ state.script?.events.length||0 }} 个事件 · 条件触发不推定时刻</span><button @click="eventSelection='';choose([])">查看全部事件</button></header><div class="event-track"><p v-if="!state.script">从左侧模板建立剧本；每个条件、动作和判定随场景版本一起保存。</p><button v-for="(e,i) in state.script?.events" :key="e.id" :class="{active:eventSelection===e.id}" @click="chooseEvent(e.id)"><small>{{ String(i+1).padStart(2,'0') }} · {{ e.trigger.type==='time'?e.trigger.value+' s':'条件触发' }}</small><b>{{ e.name }}</b><span>{{ describeScriptTrigger(e.trigger,state.actors,state.script?.events) }}</span><small>{{ state.actors.find(a=>a.id===e.actorId)?.name }} · {{ e.action.type }} · {{ e.durationS }} s</small></button></div></section>
    <ScriptTemplatePicker v-if="templatePicker" :template="templatePicker" :road="roadPreview" :assets="catalog.assets.value" :duration="state.durationS" :has-actors="!!state.actors.length" @close="templatePicker=null" @install="applyTemplate"/>
    <footer class="status floating"><span>{{ visibleError||status }}</span><button v-if="error" @click="error=''" aria-label="关闭编排错误">×</button><small>制作编辑预览 · 未执行 CARLA · {{ state.road?(state.road.source==='opendrive'?'已绑定核验道路':'内置地图引用'):'道路未绑定' }}</small></footer>
    <ActorEditorDialog v-if="actorDialog" :actor="actorDialog" :actors="rows" :readonly="readOnly||unresolvedWrite" :error="actorError" @close="actorDialog=null" @apply="applyActor"/>
    <SceneSettingsDialog v-if="settings" :value="migration?{name:state.session.migrationDraft?.name,description:state.session.migrationDraft?.description,environment:state.session.migrationDraft?.environment,durationS:state.session.migrationDraft?.durationS}:{name:state.name,description:state.description,environment:state.environment,durationS:state.durationS}" :road="migration?state.session.migrationDraft?.road??null:state.road" :road-ids="roadPreview?.roads.map(road=>road.id)||[]" :readonly="readOnly||unresolvedWrite" :busy="busy" :error="settingsError" @close="settings=false;settingsError=''" @apply="applySettings"/>
    <SceneRoadPicker v-if="roadPicker" @close="roadPicker=false" @bind="bindRoad"/>
    <AssetSelectionDialog v-if="assetPicker" :assets="catalog.assets.value" :title="bindingTarget?'显式绑定资产版本':'添加场景对象'" :role="bindingTarget?selected?.role:undefined" :loading="catalog.loading.value" :error="assetError||catalog.error.value" @close="assetPicker=false" @refresh="catalog.load()" @choose="useAsset"/>
    <OpenSceneDialog v-if="openPicker" @close="openPicker=false" @open="open"/>
    <RoadTransferDialog v-if="pendingRoadTransfer" :offer="pendingRoadTransfer" :busy="transferBusy" :error="transferError" @close="cancelRoadTransfer" @confirm="confirmRoadTransfer"/>
    <SourceModelLibrary v-if="sourceDialog" read-only @close="sourceDialog=false"/>
    <SceneExportDialog v-if="exportDialog&&state.session.scenarioId" :scenario-id="state.session.scenarioId" :version-id="state.session.versionId||publishedVersion||undefined" :dirty="state.session.dirty" @close="closeExport" @operation-state="exportOperation=$event"/>
    <div v-if="publishConfirm" class="scrim"><section ref="publishHost" class="small-dialog floating" role="dialog" aria-modal="true" aria-labelledby="publish-title" tabindex="-1" @keydown="publishKeys"><h2 id="publish-title">发布当前已保存草稿</h2><p>将在主平台创建不可变版本，并按基线条件核对和独立读回。发布不会启动仿真，也不会代表模型或生产验收通过。</p><p v-if="error" class="warning" role="alert">{{ error }}</p><div class="dialog-actions"><button :disabled="busy" @click="publishConfirm=false">取消</button><button class="primary" :disabled="busy||unresolvedWrite||state.session.dirty" @click="publish">发布并读回版本</button></div></section></div>
    <SceneLeaveDialog v-if="leavePrompt" :prompt="leavePrompt" :busy="busy||exportOperation.pending" :unknown="unresolvedWrite||exportDialog&&exportOperation.unknown" :can-save="canSave" @choose="leaveGuard.choose"/>
    <div v-if="pendingOpen||confirmNew||confirmRemove||saveAsDialog||showOriginal" class="scrim" @keydown.esc="pendingOpen=null;confirmNew=false;confirmRemove=false;saveAsDialog=false;showOriginal=false"><section class="small-dialog floating" :class="{original:showOriginal}" role="dialog" aria-modal="true"><template v-if="pendingOpen||confirmNew"><h2>当前有未保存修改</h2><p>打开或新建会放弃当前编辑内容。当前内容尚未写回主平台。</p><div class="dialog-actions"><button @click="pendingOpen=null;confirmNew=false">继续编辑</button><button class="danger" @click="pendingOpen?open(pendingOpen,true):newScene(true)">放弃并继续</button></div></template><template v-else-if="confirmRemove"><h2>删除所选对象</h2><p>将删除 {{ state.selectedIds.length }} 个所选对象。主车和仍被其他动作引用的对象会由模型保护，失败不会局部删除。</p><div class="dialog-actions"><button @click="confirmRemove=false">取消</button><button class="danger" @click="perform(()=>removeActors(state,state.selectedIds),'所选对象已删除，可撤销。');confirmRemove=false">删除</button></div></template><template v-else-if="saveAsDialog"><h2>另存为新场景</h2><p>主平台生成新的场景身份；当前版本和历史档案保持不变。</p><label>新场景名称<input v-model="saveAsName" maxlength="256"/></label><p v-if="['legacy','native'].includes(state.session.mode)" class="warning">此档案尚未完成逐项解析，不能直接另存为完整制作场景。</p><div class="dialog-actions"><button @click="saveAsDialog=false">取消</button><button class="primary" @click="confirmSaveAs" :disabled="busy||!saveAsName.trim()||['legacy','native'].includes(state.session.mode)">另存并读回</button></div></template><template v-else><h2>原始档案与待处理项</h2><p v-for="(warning,index) in state.session.warnings" :key="index" class="warning">{{ warning }}</p><pre>{{ JSON.stringify(state.session.originalSnapshot,null,2) }}</pre><div class="dialog-actions"><button @click="showOriginal=false">关闭</button></div></template></section></div>
  </main>
</template>
<style scoped>
.composer{position:fixed;inset:0;overflow:hidden;background:#0b1520;color:#e7f1f6;font-family:"Microsoft YaHei",system-ui,sans-serif}.floating{background:#10212bdd;backdrop-filter:blur(18px);border-radius:12px;box-shadow:0 12px 42px #0003}button,input,a{font:inherit;font-size:12px;min-width:0;box-sizing:border-box}button{border:0;border-radius:6px;background:#274455;color:#ddecf5;padding:7px 10px;cursor:pointer}button:hover{background:#345b71}button:disabled{opacity:.42;cursor:default}.primary{background:#247bbb}.danger{background:#663631;color:#ffd3c8}.bar{position:absolute;top:14px;left:14px;right:14px;display:flex;align-items:center;gap:18px;padding:10px 16px;min-height:60px;box-sizing:border-box;z-index:12}.bar>a{color:#9db9c8;text-decoration:none;white-space:nowrap}.scene-name{min-width:0}.scene-name h1{font-size:16px;margin:0;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;max-width:450px}.scene-name span{font-size:10px;color:#90acbc;display:block;margin-top:5px}.bar nav{margin-left:auto;display:flex;align-items:center;gap:7px;flex-shrink:0}.bar nav a{color:#8dc3df;text-decoration:none;padding:7px 5px}.operations{position:absolute;top:87px;left:14px;display:flex;align-items:center;gap:5px;padding:7px;z-index:11}.operations button{font-size:11px;padding:7px 9px}.separator{border-left:1px solid #385565;height:18px;margin:0 4px}.objects{position:absolute;top:142px;left:14px;width:248px;max-height:calc(100vh - 245px);display:flex;flex-direction:column;padding:10px;box-sizing:border-box;z-index:10}.objects.collapsed{width:140px}.objects-head{display:flex;align-items:center;justify-content:space-between;gap:8px}.objects-head>button{background:transparent;padding:3px 0;font-size:12px}.objects-head>button>span{margin-left:8px;color:#7facc4}.objects-head>span{font-size:10px;color:#8ba8ba}.objects>input{border:0;border-radius:6px;background:#1c3545;color:#dcecf5;padding:8px 10px;margin:10px 0;width:100%;font-size:11px}.object-list{overflow:auto;min-height:0}.object-row{width:100%;display:flex;flex-direction:column;align-items:flex-start;gap:5px;text-align:left;background:transparent;border-radius:5px;border-bottom:1px dashed #2c4858;padding:10px 8px}.object-row.selected{background:#244c64}.object-row strong{font-weight:500;font-size:12px;overflow-wrap:anywhere}.object-row small{font-size:10px;color:#92adbb}.unavailable{font-size:9px;color:#d5ad83}.empty{color:#88a5b6;font-size:11px;line-height:1.8;text-align:center;padding:14px 6px}.selected-actions{display:flex;flex-wrap:wrap;gap:6px;border-top:1px dashed #365465;padding-top:10px;margin-top:8px}.selected-actions button{font-size:10px;padding:6px 8px}.readonly-note{position:absolute;top:142px;right:14px;display:flex;align-items:flex-start;flex-direction:column;gap:8px;max-width:300px;padding:13px 15px;z-index:10}.readonly-note b{font-size:12px;color:#d9bb85}.readonly-note span{font-size:10px;color:#94adbc;line-height:1.8}.readonly-note button{font-size:10px}.status{position:absolute;bottom:14px;left:14px;right:14px;z-index:12;display:flex;align-items:center;gap:12px;padding:10px 14px;font-size:11px;color:#b4ccd9;line-height:1.8;max-height:84px;box-sizing:border-box}.status>span{overflow:auto;min-width:0;overflow-wrap:anywhere}.status small{margin-left:auto;white-space:nowrap;color:#7fa1b4;font-size:10px}.status>button{padding:0 5px;background:transparent;font-size:17px}.scrim{position:fixed;inset:0;z-index:80;background:#07111d88;display:flex;align-items:center;justify-content:center}.small-dialog{width:440px;max-width:calc(100vw - 32px);padding:22px;box-sizing:border-box;max-height:calc(100vh - 48px);overflow:auto;background:#10212af5}.small-dialog h2{font-size:17px;margin:0 0 12px}.small-dialog p{font-size:12px;line-height:1.9;color:#9cb7c7}.small-dialog label{display:flex;flex-direction:column;gap:8px;font-size:11px;color:#9cb8c7;margin:14px 0}.small-dialog input{padding:8px;border:1px solid #3d596b;background:#1b3443;border-radius:6px;color:#edf6fb}.dialog-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:18px}.warning{color:#e1b17f!important}.small-dialog.original{width:850px}.original pre{font-size:10px;color:#9cb8c9;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere;background:#0c1b25;padding:12px;border-radius:8px}@media(max-width:1150px){.bar{gap:12px}.scene-name h1{max-width:220px}.bar nav{gap:3px}.bar nav button{font-size:11px;padding:7px}.operations{gap:2px}.operations button{font-size:10px;padding:7px}.objects{width:220px}}@media(max-width:760px){.bar{top:8px;left:8px;right:8px;padding:10px;flex-wrap:wrap;gap:10px}.scene-name{flex:1}.scene-name h1{max-width:280px}.bar nav{margin-left:0;flex-wrap:wrap;width:100%;gap:5px}.operations{left:8px;right:8px;top:134px;overflow:auto;white-space:nowrap}.operations .separator{flex-shrink:0}.operations button{white-space:nowrap;flex-shrink:0}.objects{left:8px;top:192px;width:190px;max-height:calc(100vh - 300px)}.status{bottom:8px;left:8px;right:8px;padding:9px 10px}.status small{display:none}.readonly-note{right:8px;top:192px;max-width:190px}.readonly-note span{max-width:170px}.readonly-note button{font-size:9px}}
</style>
<style scoped>
.composer{background:#0b1120}.composer>:deep(.scene-viewport){position:absolute;left:270px;right:330px;top:122px;bottom:224px;width:auto;height:auto;border-top:1px solid #334155}.composer>:deep(.scene-viewport .toolbar){top:10px;right:10px}.composer>:deep(.scene-viewport .status){bottom:10px;left:12px;right:12px;max-width:none;transform:none;font-size:10px}.floating{border-radius:5px;background:#111827f5;backdrop-filter:none;border:1px solid #334155;box-shadow:none}.bar{top:0;left:0;right:0;min-height:72px;border-radius:0;gap:12px;padding:9px 14px;flex-wrap:nowrap}.bar nav{width:auto;flex-wrap:nowrap;align-items:center;margin-left:auto}.scene-name{max-width:420px}.scene-name>input{font-size:16px;background:transparent;border:0;color:#f8fafc;width:100%;padding:3px 0}.run-readiness{max-width:300px;display:flex;gap:7px;align-items:center}.run-readiness>span{font-size:10px;color:#fbbf24;line-height:1.5}.bar nav>button{white-space:nowrap}.operations{top:80px;left:278px;right:338px;height:34px;padding:3px;border:0;border-radius:0;background:transparent;overflow:auto;white-space:nowrap}.operations>button{white-space:nowrap}.operations>button:nth-child(-n+2){display:none}.objects,.objects.collapsed{left:0;top:79px;bottom:224px;width:270px;max-height:none;border-radius:0;padding:12px;overflow:auto}.objects.collapsed{width:160px;bottom:auto}.objects-head{flex-shrink:0}.object-list{min-height:120px;flex:1;overflow:visible}.template-list{padding-bottom:10px;border-bottom:1px solid #334155}.template-list h3{color:#94a3b8;font-size:11px;margin:14px 0 7px}.template-list button{font-size:11px;margin:0 5px 5px 0}.template-list button.active{background:#1d4ed8}.template-list p{font-size:11px;color:#94a3b8}.template-list a{font-size:11px;color:#60a5fa;text-decoration:none}.script-inspector{position:absolute;right:0;top:79px;bottom:224px;width:330px;z-index:9}.event-timeline{position:absolute;left:0;right:0;bottom:54px;height:169px;background:#111827;border-top:1px solid #334155;z-index:10;padding:0 14px;box-sizing:border-box}.event-timeline>header{display:flex;align-items:center;gap:14px;height:38px;font-size:12px}.event-timeline header span{color:#94a3b8;font-size:10px}.event-timeline header button{margin-left:auto;font-size:10px}.event-track{display:flex;gap:8px;overflow:auto;height:123px}.event-track>p{color:#94a3b8;font-size:12px}.event-track>button{min-width:240px;max-width:310px;display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:7px;background:#1e293b;border:1px solid #334155;border-radius:4px;padding:9px;line-height:1.3}.event-track button.active{border-color:#3b82f6}.event-track small,.event-track span{font-size:10px;color:#94a3b8}.event-track b{font-size:12px;font-weight:500}.status{left:0;right:0;bottom:0;height:54px;border-radius:0;padding:7px 14px;max-height:54px}.readonly-note{top:130px;right:346px;max-width:220px}.auxiliary{position:absolute;right:12px;top:74px;z-index:35;max-width:520px;padding:12px;display:flex;flex-wrap:wrap;gap:8px}.auxiliary a{color:#60a5fa;text-decoration:none;padding:7px;font-size:12px}
@media(max-width:1300px){.bar{height:104px;flex-wrap:wrap}.bar nav{width:100%;margin-left:0}.scene-name{max-width:none}.run-readiness{max-width:390px}.objects,.script-inspector{top:111px}.operations{top:112px}.composer>:deep(.scene-viewport){top:151px}.auxiliary{top:105px}}
@media(max-width:900px){.script-inspector{width:280px}.objects{width:220px}.composer>:deep(.scene-viewport){left:220px;right:280px}.operations{left:228px;right:288px}.run-readiness{max-width:250px}.event-timeline{height:144px}.script-inspector,.objects{bottom:199px}.composer>:deep(.scene-viewport){bottom:199px}.event-track{height:98px}.status small{display:none}}
</style>
