<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, toRaw, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router'
import SceneLeaveDialog from './SceneLeaveDialog.vue'
import { createSceneLeaveGuard, type SceneLeavePrompt } from './sceneLeaveGuard'
import SceneViewport from './SceneViewport.vue'
import ActorEditorDialog, { type ActorEditFields } from './ActorEditorDialog.vue'
import { applyNativeActorDynamics } from './nativeActorDynamics'
import SceneSettingsDialog, { type SceneSettingsApply } from './SceneSettingsDialog.vue'
import SceneRoadPicker from './SceneRoadPicker.vue'
import AssetSelectionDialog from './AssetSelectionDialog.vue'
import OpenSceneDialog from './OpenSceneDialog.vue'
import RoadTransferDialog from './RoadTransferDialog.vue'
import SceneExportDialog from './SceneExportDialog.vue'
import SourceModelLibrary from './SourceModelLibrary.vue'
import NativeSceneEntry from './NativeSceneEntry.vue'
import { nativeAssetEntryTarget, type NativeAssetEntry } from './nativeAssetEntry'
import ScriptTemplatePicker from './ScriptTemplatePicker.vue'
import ScriptProperties from './ScriptProperties.vue'
import { describeScriptTrigger, scriptTemplates, type SceneScript, type ScriptTemplate } from './sceneScript'
import type { buildScriptTemplate } from './sceneScriptTemplates'
import type { AuthoringOperation } from './authoringWriteState'
import { assetKindLabels, getAssetVersion, loadAssetBytes, useActorAssets, validateFrameDeclaration, type ActorAssetRecord } from './assetTypes'
import { addActor, alignActors, bindActorAsset, composerDraft, copyActors, createComposerState, editScene, forkComposer, moveActors, normalizeActor,
  removeActors, selectActors, setActorRoute, setRoad, undo, redo, updateActor, validateComposer, beginLegacyMigration, finishMigration,
  resolveMigrationActor, setMigrationActor, setMigrationFields, resetComposer, installScript, updateScript, type ComposerState, type SceneActor, type ScenePose, type MigrationActorDraft } from './sceneComposer'
import { bindNativeRoad, addNativeActor, initializeNativeScript } from './sceneComposer'
import { loadNativeAssets, nativeDocument, nativeReference, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
import { loadNativeMapPreview, type NativeMapPreview } from './nativeMapPreview'
import { isSceneRecord } from './sceneDocument'
import { loadComposerDocument, saveComposerDocument, saveComposerAsNew, publishComposerDocument } from './sceneDocumentApi'
import { deriveRoadFriction, loadSavedRoad } from './sceneRoadBinding'
import type { RoadPreviewData } from './roads'
import { sceneEntryTarget } from './sceneEntry'
import { applyComposerRoadTransfer, prepareComposerRoadTransfer, type ComposerRoadTransfer } from './sceneRoadTransfer'
import { hasRoadDrag, readRoadDrag } from './roadDragTransfer'
import { hasActorDrag, readActorDrag } from './actorDragTransfer'

// Treat the root as an object to avoid Vue recursively expanding arbitrary archived JSON in its TypeScript unwrap type.
const state = reactive<object>(createComposerState()) as ComposerState, catalog = useActorAssets(), exactAssets = shallowRef<ActorAssetRecord[]>([]), roadPreview = shallowRef<RoadPreviewData | null>(null)
// A marker projects the versioned document, not a current-world qualification or model.
// Historical readback stays independent of the live CARLA catalog.
const nativeActorIds = computed(() => nativeDocument(state) ? state.actors.filter(nativeReference).map(actor => actor.id) : [])
const nativeRoadPreview = shallowRef<NativeMapPreview | null>(null), nativePreviewError = ref('')
const nativeRoadStatus = computed(() => nativeRoadPreview.value ? '原生行驶车道采样（含高程）已读回，仅代表几何预览。' : resourceBusy.value ? '正在核验并读取同源原生路网…' : nativePreviewError.value || '尚未读回原生路网，请核对当前来源。')
const nativeMaterialNote = computed(() => nativeDocument(state) ? ' μ仅为设计字段，原生地图材料未读回/未应用，运行保持NATIVE_DEFAULTS。' : '')
const router = useRouter()
const standardTarget = computed(() => '/compose-standard' + (state.session.scenarioId ? '?scenarioId=' + encodeURIComponent(state.session.scenarioId) + (state.session.versionId ? '&versionId=' + encodeURIComponent(state.session.versionId) : '') : ''))
function navigate(path: string) { closeMenu(); void router.push(path) }
const viewport = ref<InstanceType<typeof SceneViewport>>(), status = ref('先选择真实道路，再从剧本模板建立参与者、事件和判定规则。'), error = ref(''), viewError = ref(''), busy = ref(false), resourceBusy = ref(false)
const visibleError = computed(() => [error.value, viewError.value].filter(Boolean).join('；'))
const settings = ref(false), roadPicker = ref(false), assetPicker = ref(false), openPicker = ref(false), actorDialog = shallowRef<SceneActor | MigrationActorDraft | null>(null), actorError = ref(''), settingsError = ref(''), assetError = ref(''), bindingTarget = ref(''), query = ref(''), objectsCollapsed = ref(false)
const actorApplying = ref(false), actorOperation = ref<AuthoringOperation>({ pending: false, unknown: false })
const actorOperationLocked = computed(() => actorApplying.value || actorOperation.value.pending || actorOperation.value.unknown)
let actorApplyController: AbortController | undefined, actorEditRevision = 0
const pendingOpen = shallowRef<{ id: string; versionId?: string } | null>(null), confirmNew = ref(false), confirmRemove = ref(false), saveAsDialog = ref(false), saveAsName = ref(''), showOriginal = ref(false)
const exportDialog = ref(false), publishConfirm = ref(false), publishedVersion = ref('')
watch(() => state.session.scenarioId, () => { publishedVersion.value = '' }, { flush: 'sync' })
const versionLabel = computed(() => state.session.versionId ? '只读版本 ' + state.session.versionId : publishedVersion.value ? '草稿 · 最近发布 ' + publishedVersion.value : '草稿')
const sourceDialog = ref(false)
const nativeEntry = shallowRef<NativeAssetEntry | null>(null)
const roadLibraryOpen = ref(false), actorLibraryOpen = ref(false), roadDragActive = ref(false), actorDragActive = ref(false), roadDropBusy = ref(false), actorDropBusy = ref(false)
let roadDropController: AbortController | undefined
let actorDropController: AbortController | undefined
const templatePicker = ref<ScriptTemplate | null>(null), eventSelection = ref(''), timelineExpanded = ref(false)
type CommandMenu = 'file' | 'tools' | 'align'
const activeMenu = ref<CommandMenu | null>(null)
const fileMenuButton = ref<HTMLButtonElement>(), toolsMenuButton = ref<HTMLButtonElement>(), alignMenuButton = ref<HTMLButtonElement>()
function toggleMenu(menu: CommandMenu) { activeMenu.value = activeMenu.value === menu ? null : menu }
function closeMenu(restoreFocus = false) {
  const previous = activeMenu.value
  activeMenu.value = null
  if (restoreFocus && previous) void nextTick(() => ({ file: fileMenuButton, tools: toolsMenuButton, align: alignMenuButton })[previous].value?.focus())
}
function dismissMenu(event: PointerEvent) { if (activeMenu.value && !(event.target as Element | null)?.closest?.('[data-command-menu]')) closeMenu() }
function chooseTemplate(event: Event) {
  const target = event.target as HTMLSelectElement, template = target.value
  target.value = ''
  if (!scriptLocked.value && Object.prototype.hasOwnProperty.call(scriptTemplates, template)) {
    if (template === 'custom' && nativeDocument(state) && state.road?.source === 'carla-map') {
      perform(() => initializeNativeScript(state), '已建立无事件/自动路线的自定义剧本，初始零碰撞判定collision-zero≤0已列入“判定”页，请核对；未生成道路或主车控制答案。'); return
    }
    templatePicker.value = template as ScriptTemplate
  }
}
watch(() => state.script?.events.length, count => { timelineExpanded.value = !!count })
const inspectorPending = ref(false)
const inspectorRevision = ref(0)
const scriptLocked = computed(() => readOnly.value || busy.value || unresolvedWrite.value || migration.value || actorOperationLocked.value)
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
let nativePreviewKey = ''
const migration = computed(() => state.session.mode === 'migration'), readOnly = computed(() => state.session.readOnly)
const unresolvedWrite = computed(() => state.session.status === 'unknown')
const exportSourceLocked = computed(() => exportDialog.value && (exportOperation.value.pending || exportOperation.value.unknown))
const roadBindingLocked = computed(() => readOnly.value || busy.value || unresolvedWrite.value || exportSourceLocked.value || inspectorPending.value || actorOperationLocked.value)
const actorBindingLocked = computed(() => roadBindingLocked.value || migration.value)
const roadLibraryKey = computed(() => `${state.revision}|${state.session.mode}|${state.session.scenarioId || ''}|${state.session.versionId || ''}`)
const canSave = computed(() => !readOnly.value && !migration.value && !unresolvedWrite.value && !inspectorPending.value && !actorOperationLocked.value)
const leavePrompt = shallowRef<SceneLeavePrompt | null>(null)
const leaveGuard = createSceneLeaveGuard(() => ({ dirty: state.session.dirty || inspectorPending.value, busy: busy.value || exportOperation.value.pending || actorApplying.value || actorOperation.value.pending,
  unknown: unresolvedWrite.value || actorOperation.value.unknown || exportDialog.value && exportOperation.value.unknown, canSave: canSave.value }), () => save(), prompt => { leavePrompt.value = prompt })
onBeforeRouteLeave(to => leaveGuard.request(to.fullPath))
onBeforeRouteUpdate(async (to, from) => {
  try {
    const target = sceneEntryTarget(new URL(to.fullPath, 'http://scene-editor.invalid').search)
    const previous = sceneEntryTarget(new URL(from.fullPath, 'http://scene-editor.invalid').search)
    const incomingNative = nativeAssetEntryTarget(new URL(to.fullPath, 'http://scene-editor.invalid').search)
    const previousNative = nativeAssetEntryTarget(new URL(from.fullPath, 'http://scene-editor.invalid').search)
    if (JSON.stringify(target) === JSON.stringify(previous) && JSON.stringify(incomingNative) === JSON.stringify(previousNative)) return true
    if (!await leaveGuard.request(to.fullPath)) return false
    nativeEntry.value = incomingNative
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
function perform(action: () => void, message?: string, fromInspector = false) { if (actorOperationLocked.value) return; if (!fromInspector && pendingProperties()) return; error.value = ''; try { action(); if (fromInspector) { inspectorPending.value = false; inspectorRevision.value++ }; if (message) status.value = message } catch (e) { error.value = failure(e) } }
function choose(ids: string[]) { if (pendingProperties()) return; eventSelection.value = ''; selectActors(state, ids) }
function chooseRow(id: string, event: MouseEvent) { choose(event.ctrlKey || event.metaKey || event.shiftKey ? state.selectedIds.includes(id) ? state.selectedIds.filter(value => value !== id) : [...state.selectedIds, id] : [id]) }
function editSelected() { if (selected.value && !actorOperationLocked.value) { actorEditRevision = state.revision; actorDialog.value = structuredClone(toRaw(selected.value)); actorError.value = '' } }
function closeActor(preserveUnknown = false) {
  if (actorOperation.value.pending || actorOperation.value.unknown && !preserveUnknown) return
  actorApplyController?.abort(); actorApplying.value = false; actorDialog.value = null
  actorOperation.value = { pending: false, unknown: false }
}
async function applyActor(actor: ActorEditFields) {
  if (readOnly.value || unresolvedWrite.value || busy.value || exportSourceLocked.value || actorOperationLocked.value) return
  const dialog = actorDialog.value
  if (!dialog || dialog.id !== actor.id) return
  actorError.value = ''
  try {
    if (state.revision !== actorEditRevision) throw new Error('场景已变化，编辑副本未应用；请重新打开对象')
    const { id, dynamicsProfile, ...patch } = actor
    if (migration.value) setMigrationActor(state, id, patch)
    else if (Object.prototype.hasOwnProperty.call(actor, 'dynamicsProfile')) {
      actorApplyController?.abort(); const request = new AbortController(); actorApplyController = request; actorApplying.value = true
      await applyNativeActorDynamics(state, id, dynamicsProfile, patch, AbortSignal.any([controller.signal, request.signal]),
        () => !closed && actorDialog.value === dialog && !readOnly.value && !unresolvedWrite.value && !busy.value && !exportSourceLocked.value)
    } else updateActor(state, id, normalizeActor({ ...state.actors.find(row=>row.id===id), ...patch }))
    if (actorDialog.value === dialog) { actorDialog.value = null; actorOperation.value = { pending: false, unknown: false }; status.value = '对象修改已应用，可撤销；动力学随场景保存并在运行前核验。' }
  } catch (e) { if (actorDialog.value === dialog) actorError.value = failure(e) }
  finally { if (actorDialog.value === dialog || !actorDialog.value) actorApplying.value = false }
}
function beginAdd() { bindingTarget.value = ''; assetError.value = ''; assetPicker.value = true }
function beginBinding() { if (selected.value) { bindingTarget.value = selected.value.id; assetError.value = ''; assetPicker.value = true } }
function useAsset(value: { asset: ActorAssetRecord; role: SceneActor['role'] }) {
  try { if (bindingTarget.value) { if (migration.value) resolveMigrationActor(state, bindingTarget.value, value.asset); else bindActorAsset(state, bindingTarget.value, value.asset) } else addActor(state, value.asset, value.role); assetMetadata.set(`${value.asset.assetId}@${value.asset.version}`, value.asset); assetPicker.value = false; status.value = '已明确绑定登记资产版本；蓝图和引擎效果仍待验证。' }
  catch (e) { assetError.value = failure(e) }
}
function useNativeAsset(value: { catalog: NativeAssetCatalog; asset: NativeAssetRef; role: SceneActor['role']; spawnIndex: number }) {
  if (scriptLocked.value || inspectorPending.value) { pendingProperties(); error.value ||= '当前编排不可写，未添加原生参与者'; return }
  perform(() => addNativeActor(state, value.catalog, value.asset, value.role, value.spawnIndex, bindingTarget.value || undefined), '已绑定服务端原生精确引用；仅显示位姿标记，无GLB模型预览。')
  if (!error.value) { assetPicker.value = false; viewport.value?.focus() }
}
function useEntryNativeAsset(value: Parameters<typeof useNativeAsset>[0]) {
  bindingTarget.value = ''; useNativeAsset(value)
  if (!error.value) nativeEntry.value = null
}
function useInlineAsset(value: { asset: ActorAssetRecord; role: SceneActor['role'] }) {
  if (actorBindingLocked.value) { if (inspectorPending.value) pendingProperties(); return }
  bindingTarget.value = ''
  useAsset(value)
}
function onPoses(poses: { id: string; pose: ScenePose }[]) { perform(() => moveActors(state, poses), '位姿已作为一次事务应用，可撤销。') }
function onRoute(value: { id: string; route: SceneActor['route'] }) { perform(() => setActorRoute(state, value.id, value.route), '路线修改已应用，可撤销。') }
async function resources(force = false) {
  resourceController?.abort(); resourceController = new AbortController(); const signal = AbortSignal.any([controller.signal, resourceController.signal]), current = ++resourceRevision
  resourceBusy.value = true
  const allReferences = [...new Map(state.actors.map(actor => [`${actor.assetId}@${actor.assetVersion}`, actor])).values()]
  const references = allReferences.filter(actor => !(nativeDocument(state) && nativeReference(actor)))
  const referenceTarget = allReferences.map(actor => `${actor.assetId}@${actor.assetVersion}`).sort().join(','), roadTarget = JSON.stringify(state.road), sourceTarget = state.provenance.sourceSha256
  if (force) { assetMetadata.clear(); roadPreview.value = null; previewSha = ''; nativeRoadPreview.value = null; nativePreviewKey = ''; nativePreviewError.value = '' }
  exactAssets.value = references.flatMap(actor => assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`) ? [assetMetadata.get(`${actor.assetId}@${actor.assetVersion}`)!] : [])
  const assetResults = Promise.allSettled(references.filter(actor => force || !assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`)).map(actor => getAssetVersion(actor.assetId, actor.assetVersion, signal)))
  const road = state.road, nextSha = road?.source === 'opendrive' ? road.fileSha256 : ''
  if (previewSha !== nextSha) { roadPreview.value = null; previewSha = '' }
  const nativeTarget = nativeDocument(state) && road?.source === 'carla-map' ? `${sourceTarget}|${road.mapName}` : ''
  if (nativeTarget !== nativePreviewKey) { nativeRoadPreview.value = null; nativePreviewKey = ''; nativePreviewError.value = '' }
  const roadResult = road?.source === 'opendrive' && (force || previewSha !== nextSha) ? Promise.allSettled([loadSavedRoad(road.fileSha256, signal)]) : Promise.resolve([])
  const nativeResult = nativeTarget && (force || nativePreviewKey !== nativeTarget) ? Promise.allSettled([(async () => {
    const catalog = await loadNativeAssets(signal)
    if (catalog.sourceSha256 !== sourceTarget || road?.source !== 'carla-map' || catalog.source.mapName !== road.mapName) throw new Error('原生地图来源已漂移，未安装其他世界的道路预览')
    return loadNativeMapPreview({ sourceSha256: catalog.sourceSha256, mapName: catalog.source.mapName,
      worldId: catalog.source.worldId, opendriveSha256: catalog.source.opendriveSha256 }, signal)
  })()]) : Promise.resolve([])
  const [assets, roads, nativeRoads] = await Promise.all([assetResults, roadResult, nativeResult])
  if (closed || signal.aborted || current !== resourceRevision) return
  if (roadTarget !== JSON.stringify(state.road) || sourceTarget !== state.provenance.sourceSha256 || referenceTarget !== [...new Set(state.actors.map(actor => `${actor.assetId}@${actor.assetVersion}`))].sort().join(',')) { resourceBusy.value = false; return }
  const issues: string[] = []
  for (const result of assets) if (result.status === 'fulfilled') { const asset = result.value; assetMetadata.set(`${asset.assetId}@${asset.version}`, asset); if (!ready(asset)) issues.push(`${asset.name}第${asset.version}版原件、坐标或制作包不可用，未加载替代模型`) } else issues.push(failure(result.reason))
  exactAssets.value = references.flatMap(actor => assetMetadata.has(`${actor.assetId}@${actor.assetVersion}`) ? [assetMetadata.get(`${actor.assetId}@${actor.assetVersion}`)!] : [])
  for (const result of roads) if (result.status === 'fulfilled') { roadPreview.value = result.value.preview; previewSha = nextSha } else issues.push(failure(result.reason))
  for (const result of nativeRoads) if (result.status === 'fulfilled') { nativeRoadPreview.value = result.value; nativePreviewKey = nativeTarget }
  else { nativePreviewError.value = failure(result.reason); issues.push(nativePreviewError.value) }
  if (!nextSha) previewSha = ''
  resourceBusy.value = false
  if (road?.source === 'carla-map' && !nativeDocument(state)) issues.push('内置 CARLA 地图几何未接入编辑器，本页不生成替代道路。')
  if (issues.length) error.value = [...new Set(issues)].join('；')
}
watch(() => `${state.road?.source === 'opendrive' ? state.road.fileSha256 : state.road?.source === 'carla-map' ? 'carla-map:' + state.road.mapName : ''}|${state.provenance.sourceSha256 ?? ''}|${[...new Set(state.actors.map(actor => `${actor.assetId}@${actor.assetVersion}`))].sort().join(',')}`, () => void resources())
function useNativeRoad(value: { catalog: NativeAssetCatalog; roadMu: number }) {
  if (roadBindingLocked.value) { if (inspectorPending.value) pendingProperties(); else error.value = '当前编排不可写，未绑定原生地图'; return }
  perform(() => bindNativeRoad(state, value.catalog, value.roadMu), '已绑定当前原生地图及来源、天气，正在核验真实路网预览。 μ仅为设计字段，原生材料未读回/未应用，运行保持NATIVE_DEFAULTS。')
  if (!error.value) { roadPreview.value = null; previewSha = ''; nativeRoadPreview.value = null; nativePreviewKey = ''; roadPicker.value = false; void resources(); viewport.value?.fit() }
}
function bindRoad(binding: Awaited<ReturnType<typeof loadSavedRoad>>) {
  if (roadBindingLocked.value) { if (inspectorPending.value) pendingProperties(); else error.value = '当前场景只读或有未确认操作，未绑定道路。'; return }
  perform(() => migration.value ? setMigrationFields(state, { road: binding.road }) : setRoad(state, binding.road), '道路原件已核验并绑定，可撤销；保持原 ENU 坐标及现有参与者，未拼接地图。')
  if (!error.value) { roadPreview.value = binding.preview; previewSha = binding.road.source === 'opendrive' ? binding.road.fileSha256 : ''; roadPicker.value = false; viewport.value?.fit() }
}
function roadDropTarget(event: DragEvent) { return !(event.target as Element | null)?.closest?.('button,a,input,select,textarea,[role="dialog"]') }
function dragRoadOver(event: DragEvent) {
  // This canvas is a controlled drop surface: reject unknown files/URLs
  // without letting the browser navigate away from an unsaved draft.
  event.preventDefault(); event.stopPropagation()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'none'
  actorDragActive.value = false
  if (event.dataTransfer && hasActorDrag(event.dataTransfer) && !hasRoadDrag(event.dataTransfer) && roadDropTarget(event)) {
    actorDragActive.value = !actorBindingLocked.value; roadDragActive.value = false
    event.dataTransfer.dropEffect = actorDragActive.value ? 'copy' : 'none'; return
  }
  if (!event.dataTransfer || !hasRoadDrag(event.dataTransfer) || hasActorDrag(event.dataTransfer) || !roadDropTarget(event)) { roadDragActive.value = false; return }
  if (event.dataTransfer) event.dataTransfer.dropEffect = roadBindingLocked.value ? 'none' : 'copy'
  roadDragActive.value = !roadBindingLocked.value
}
function dragRoadLeave(event: DragEvent) {
  if (event.relatedTarget && (event.currentTarget as Element | null)?.contains?.(event.relatedTarget as Node)) return
  roadDragActive.value = false
  actorDragActive.value = false
}
function cancelRoadDrop() {
  const pending = roadDropController
  roadDropController = undefined; pending?.abort()
  if (roadDropBusy.value) { roadDropBusy.value = false; busy.value = false; status.value = '已取消道路读取，当前道路和编排保留。' }
  roadDragActive.value = false
}
async function dropRoad(event: DragEvent) {
  roadDragActive.value = false
  actorDragActive.value = false
  event.preventDefault(); event.stopPropagation()
  const transfer = event.dataTransfer
  if (transfer && hasActorDrag(transfer) && !hasRoadDrag(transfer)) { await dropActor(event); return }
  if (closed || !transfer || !hasRoadDrag(transfer) || hasActorDrag(transfer)) return
  if (!roadDropTarget(event) || roadBindingLocked.value) { if (inspectorPending.value) pendingProperties(); return }
  const sha = readRoadDrag(transfer)
  if (!sha) { error.value = '道路拖拽引用无效，未读取或更改场景。'; return }
  const revision = state.revision, session = state.session, mode = session.mode, scenario = session.scenarioId, version = session.versionId
  const original = JSON.stringify(composerDraft(state))
  const request = roadDropController = new AbortController(), signal = AbortSignal.any([controller.signal, request.signal])
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; request.abort() }, 15000)
  let abortRead = () => {}
  const aborted = new Promise<never>((_resolve, reject) => { abortRead = () => reject(new Error('道路原件读取已取消')); signal.addEventListener('abort', abortRead, { once: true }) })
  roadDropBusy.value = busy.value = true; error.value = ''; status.value = '正在从主平台独立读取并核验拖入的道路，尚未改变场景。'
  try {
    const binding = await Promise.race([loadSavedRoad(sha, signal), aborted])
    if (closed || signal.aborted || roadDropController !== request) return
    if (state.revision !== revision || state.session !== session || session.mode !== mode || session.scenarioId !== scenario || session.versionId !== version
        || JSON.stringify(composerDraft(state)) !== original || readOnly.value || unresolvedWrite.value || exportSourceLocked.value || inspectorPending.value) {
      error.value = '读取期间场景或操作状态已变化，已保留当前编排，未绑定过期道路回执。'; return
    }
    if (binding.road.source !== 'opendrive' || binding.road.fileSha256 !== sha) throw new Error('道路原件回读身份与拖拽引用不一致，未绑定道路。')
    // Release this read-only preparation before the existing single undoable
    // road command. Pointer coordinates never translate the whole road network.
    roadDropBusy.value = busy.value = false
    bindRoad(binding)
  } catch (cause) {
    if (!closed && roadDropController === request && (!signal.aborted || timedOut)) error.value = timedOut ? '道路读取超过15秒，已取消；当前道路和编排保留。' : failure(cause)
  } finally {
    clearTimeout(timer); signal.removeEventListener('abort', abortRead)
    if (roadDropController === request) { roadDropController = undefined; roadDropBusy.value = busy.value = false }
  }
}
function cancelActorDrop() {
  const pending = actorDropController
  actorDropController = undefined; pending?.abort()
  if (actorDropBusy.value) { actorDropBusy.value = false; busy.value = false; status.value = '已取消 Actor 原件读取，当前道路和编排保留。' }
  actorDragActive.value = false
}
async function dropActor(event: DragEvent) {
  const transfer = event.dataTransfer
  if (closed || !transfer || !roadDropTarget(event) || actorBindingLocked.value) { if (inspectorPending.value) pendingProperties(); return }
  const reference = readActorDrag(transfer)
  if (!reference) { error.value = 'Actor 拖拽引用无效，未读取或更改场景。'; return }
  const point = viewport.value?.dropPoint(event.clientX, event.clientY)
  if (!point) { error.value = '落点未与画布 ENU 地平面相交，未创建 Actor；请将资源拖入画布范围。'; return }
  const revision = state.revision, session = state.session, mode = session.mode, scenario = session.scenarioId, version = session.versionId
  const original = JSON.stringify(composerDraft(state))
  const request = actorDropController = new AbortController(), signal = AbortSignal.any([controller.signal, request.signal])
  let timedOut = false
  const timer = setTimeout(() => { timedOut = true; request.abort() }, 15000)
  let abortRead = () => {}
  const aborted = new Promise<never>((_resolve, reject) => { abortRead = () => reject(new Error('Actor 原件读取已取消')); signal.addEventListener('abort', abortRead, { once: true }) })
  actorDropBusy.value = busy.value = true; error.value = ''; status.value = '正在独立读取 Actor 精确版本和原件，尚未创建对象。'
  try {
    const asset = await Promise.race([(async () => {
      const record = await getAssetVersion(reference.assetId, reference.version, signal)
      if (signal.aborted) throw new Error('Actor 原件读取已取消')
      if (record.assetId !== reference.assetId || record.version !== reference.version || record.source.sha256 !== reference.sourceSha256) throw new Error('Actor 版本或原件摘要与拖拽引用不一致，未创建对象。')
      if (!ready(record) || record.status !== 'active') throw new Error(record.frameError || 'Actor 原件、坐标或摆放证据不可用，未创建对象。')
      validateFrameDeclaration(record.frameDeclaration, record.source.sha256)
      if (reference.role === 'ego' && record.kind !== 'vehicle' || ['traffic-light', 'obstacle', 'road-marking'].includes(record.kind) && reference.role !== 'static') throw new Error('Actor 种类与角色不匹配，未创建对象。')
      await loadAssetBytes(record, signal)
      return record
    })(), aborted])
    if (closed || signal.aborted || actorDropController !== request) return
    if (state.revision !== revision || state.session !== session || session.mode !== mode || session.scenarioId !== scenario || session.versionId !== version
        || JSON.stringify(composerDraft(state)) !== original || readOnly.value || unresolvedWrite.value || exportSourceLocked.value || inspectorPending.value || migration.value) {
      error.value = '读取期间场景或操作状态已变化，已保留当前编排，未采用过期 Actor 回执。'; return
    }
    assetMetadata.set(`${asset.assetId}@${asset.version}`, asset)
    perform(() => addActor(state, asset, reference.role, point), `已在 ENU (${point.x.toFixed(2)}, ${point.y.toFixed(2)}, ${point.z.toFixed(2)}) 放置${assetKindLabels[asset.kind]}，可撤销；尚未执行 CARLA。`)
  } catch (cause) {
    if (!closed && actorDropController === request && (!signal.aborted || timedOut)) error.value = timedOut ? 'Actor 原件读取超过15秒，已取消；当前编排保留。' : failure(cause)
  } finally {
    clearTimeout(timer); signal.removeEventListener('abort', abortRead)
    if (actorDropController === request) { actorDropController = undefined; actorDropBusy.value = busy.value = false }
  }
}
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
  if (busy.value || unresolvedWrite.value || actorOperationLocked.value) { error.value = '当前写入未确认，请先核对主平台，禁止重复提交。'; return false }
  error.value = ''; busy.value = true
  try { const result = asNew ? await saveComposerAsNew(state, { signal: controller.signal }) : await saveComposerDocument(state, { signal: controller.signal }); if (result?.versionId) publishedVersion.value = result.versionId; status.value = `场景已保存并从主平台独立读回。${result?.sha256 ? `摘要 ${result.sha256}` : ''}${nativeMaterialNote.value}`; saveAsDialog.value = false; return true }
  catch (e) { error.value = failure(e); status.value = '保存未确认，当前内容保留；结果未知时禁止自动重发。'; return false } finally { busy.value = false }
}
function beginPublish() {
  if (pendingProperties()) return
  if (closed) return
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value || actorOperationLocked.value || readOnly.value || migration.value || state.session.mode !== 'draft'
      || !state.session.scenarioId || state.session.dirty) { error.value = '请先保存当前草稿并完成独立读回，再发布不可变版本。'; return }
  publishConfirm.value = true
}
async function publish() {
  if (pendingProperties()) return
  if (closed) return
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value || actorOperationLocked.value || readOnly.value || migration.value || state.session.mode !== 'draft'
      || !state.session.scenarioId || state.session.dirty) { error.value = '当前草稿未保存或写入未确认，未发布版本。'; return }
  busy.value = true; error.value = ''
  try {
    const result = await publishComposerDocument(state, { signal: controller.signal })
    if (closed) return
    if (!result.versionId) throw new Error('发布回执缺少不可变版本编号，请核对主平台')
    publishedVersion.value = result.versionId; publishConfirm.value = false
    status.value = `不可变版本 ${result.version} 已发布并独立读回。下一步创建测试任务并完成原生运行预检。${nativeMaterialNote.value}`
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
function beginOpenPicker() { if (!busy.value && !unresolvedWrite.value && !exportSourceLocked.value && !actorOperationLocked.value) openPicker.value = true }
async function open(value: { id: string; versionId?: string }, discard = false) {
  if (pendingProperties()) return false
  if (busy.value || unresolvedWrite.value || exportSourceLocked.value || actorOperationLocked.value) { error.value = '当前写入或导出作业未确认，不能切换场景；请先核对原目标。'; return false }
  if (state.session.dirty && !discard) { pendingOpen.value = value; return false }
  error.value = ''; busy.value = true
  try { await loadComposerDocument(state, value.id, { versionId: value.versionId, signal: controller.signal }); openPicker.value = false; pendingOpen.value = null; actorDialog.value = null; await resources(true); viewport.value?.fit(); status.value = state.session.readOnly ? '已打开只读版本或档案，原始内容保留。' : '已从主平台重开完整制作文档。'; return true }
  catch (e) { error.value = failure(e); return false } finally { busy.value = false }
}
function newScene(discard = false) { if (pendingProperties()) return; if (busy.value || unresolvedWrite.value || exportSourceLocked.value || actorOperationLocked.value) { error.value = '当前写入或导出作业未确认，不能重置草稿；请先核对原目标。'; return } if (state.session.dirty && !discard) { confirmNew.value = true; return } resetComposer(state); publishedVersion.value = ''; confirmNew.value = false; error.value = ''; status.value = '已新建空白制作场景；未伪造道路或参与者。'; viewport.value?.cancel() }
function startSaveAs() { if (busy.value || unresolvedWrite.value || exportSourceLocked.value || actorOperationLocked.value) return; saveAsName.value = state.name; saveAsDialog.value = true }
async function confirmSaveAs() { if (exportSourceLocked.value || actorOperationLocked.value) return; try { if (state.session.readOnly) forkComposer(state); editScene(state, { fields: { name: saveAsName.value } }); await save(true) } catch (e) { error.value = failure(e) } }
function check() { const issues = validateComposer(state); error.value = issues.join('；'); status.value = issues.length ? '制作文档尚有待处理项。' : '本地结构核验通过；保存时仍会执行服务端规范化与完整读回。' }
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape' && activeMenu.value) { event.preventDefault(); closeMenu(true); return }
  if (exportDialog.value || publishConfirm.value) return
  if ((event.target as HTMLElement)?.closest('input,select,textarea,[role="dialog"]')) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); if (!readOnly.value && !busy.value && !migration.value) void save(); return }
  if (readOnly.value || busy.value || unresolvedWrite.value) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); perform(() => event.shiftKey ? redo(state) : undo(state)) }
  else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'y') { event.preventDefault(); perform(() => redo(state)) }
  else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'd' && !migration.value) { event.preventDefault(); perform(() => copyActors(state, state.selectedIds)) }
  else if (event.key === 'Delete' && state.selectedIds.length && !migration.value) { event.preventDefault(); confirmRemove.value = true }
}
function beforeUnload(event: BeforeUnloadEvent) { if (actorOperationLocked.value || state.session.dirty || inspectorPending.value || busy.value || unresolvedWrite.value || exportOperation.value.pending || exportDialog.value && exportOperation.value.unknown) { event.preventDefault(); event.returnValue = '' } }
onMounted(() => {
  void catalog.load(); window.addEventListener('keydown', keys); window.addEventListener('pointerdown', dismissMenu); window.addEventListener('beforeunload', beforeUnload)
  try { nativeEntry.value = nativeAssetEntryTarget(window.location.search); const target = sceneEntryTarget(window.location.search); if (target) { void receiveRoadTransfer(true); void open(target) } else void receiveRoadTransfer() }
  catch (e) { void receiveRoadTransfer(true); error.value = failure(e); status.value = '场景链接未打开，未选择替代场景。' }
})
onBeforeUnmount(() => { closed = true; nativeRoadPreview.value = null; actorApplyController?.abort(); cancelRoadDrop(); cancelActorDrop(); leaveGuard.dispose(); resourceRevision++; transferRevision++; controller.abort(); transferController?.abort(); resourceController?.abort(); window.removeEventListener('keydown', keys); window.removeEventListener('pointerdown', dismissMenu); window.removeEventListener('beforeunload', beforeUnload) })
</script>
<template>
  <main class="composer" :class="{ 'objects-collapsed': objectsCollapsed, 'timeline-expanded': timelineExpanded }" data-testid="scene-composer">
    <NativeSceneEntry v-if="nativeEntry" :target="nativeEntry" :bound-source-sha256="nativeDocument(state)?state.provenance.sourceSha256:''" :bound-map-name="state.road?.source==='carla-map'?state.road.mapName:''" :disabled="scriptLocked||inspectorPending||exportSourceLocked" @bind="useNativeRoad" @choose="useEntryNativeAsset" @close="nativeEntry=null"/>
    <div class="viewport-drop-zone" :class="{ 'road-drag-active': roadDragActive||actorDragActive }" aria-label="道路拖入画布" @dragover="dragRoadOver" @dragleave="dragRoadLeave" @drop="dropRoad">
      <SceneViewport ref="viewport" :actors="renderActors" :assets="exactAssets" :native-actor-ids="nativeActorIds" :road="roadPreview" :native-road="nativeRoadPreview" :script="state.script" :selected-ids="state.selectedIds" :readonly="readOnly||busy||unresolvedWrite" @select="choose" @poses="onPoses" @route="onRoute" @error="viewError=$event"/>
      <div v-if="roadDragActive||actorDragActive||roadDropBusy||actorDropBusy" class="road-drop-status" role="status"><span>{{ actorDropBusy ? '正在独立读取 Actor 精确版本及原件…' : roadDropBusy ? '正在独立读取并核验道路…' : actorDragActive ? '松开以在画布 ENU 地平面放置 Actor' : '松开以绑定此道路 · 保持原 ENU 坐标' }}</span><button v-if="roadDropBusy" @click.stop="cancelRoadDrop">取消读取</button><button v-if="actorDropBusy" @click.stop="cancelActorDrop">取消读取</button></div>
    </div>
    <header class="bar floating">
      <a href="/" @click.prevent="navigate('/')">〈 场景编辑</a>
      <div class="scene-name">
        <h1 v-if="readOnly">{{ sceneTitle }}</h1>
        <input v-else :value="sceneTitle" aria-label="场景名称" :disabled="scriptLocked" maxlength="256" @change="perform(()=>editScene(state,{name:($event.target as HTMLInputElement).value}))"/>
        <span>{{ readOnly?'只读':migration?'待解析副本':state.session.dirty?'有未保存修改':saveLabel }} · {{ versionLabel }} · {{ state.script?scriptTemplates[state.script.template]:'待建立剧本' }} · {{ rows.length }} 个对象</span>
      </div>
      <nav aria-label="场景文件与发布">
        <div class="command-dropdown" data-command-menu>
          <button ref="fileMenuButton" aria-controls="scene-file-menu" :aria-expanded="activeMenu==='file'" @click="toggleMenu('file')">文件</button>
          <div id="scene-file-menu" class="command-menu" :hidden="activeMenu!=='file'" aria-label="场景文件">
            <button @click="closeMenu();newScene()" :disabled="busy||unresolvedWrite||exportSourceLocked">新建</button>
            <button @click="closeMenu();beginOpenPicker()" :disabled="busy||unresolvedWrite||exportSourceLocked">打开</button>
            <button @click="closeMenu();startSaveAs()" :disabled="busy||migration||unresolvedWrite||exportSourceLocked">另存为</button>
            <button @click="closeMenu();beginExport()" :disabled="busy||migration||unresolvedWrite||!state.session.scenarioId||!['draft','history'].includes(state.session.mode)">导出与验证</button>
          </div>
        </div>
        <div class="command-dropdown" data-command-menu>
          <button ref="toolsMenuButton" aria-controls="scene-tools-menu" :aria-expanded="activeMenu==='tools'" @click="toggleMenu('tools')">工具</button>
          <div id="scene-tools-menu" class="command-menu tools-menu" :hidden="activeMenu!=='tools'" aria-label="场景制作工具">
            <a href="/roads" @click.prevent="navigate('/roads')">道路制作</a>
            <a href="/assets?create=vehicle" @click.prevent="navigate('/assets?create=vehicle')">创建车辆</a>
            <a href="/assets" @click.prevent="navigate('/assets')">资产库</a>
            <a href="/modeling" @click.prevent="navigate('/modeling')">建模工作台</a>
            <button @click="closeMenu();sourceDialog=true">模型来源</button>
            <a href="/tools" @click.prevent="navigate('/tools')">开源工具</a>
            <a :href="standardTarget" @click.prevent="navigate(standardTarget)" title="读取已保存的精确场景；当前修改请先保存">兼容标准包</a>
            <p>本页制作道路、参与者和剧本，不执行仿真。正式运行须在 AI 考试中完成检查和任务冻结。</p>
          </div>
        </div>
        <button @click="beginPublish" :disabled="readOnly||busy||migration||unresolvedWrite||exportSourceLocked||state.session.mode!=='draft'||!state.session.scenarioId||state.session.dirty">发布不可变版本</button>
        <button class="primary" @click="save()" :disabled="readOnly||busy||migration||unresolvedWrite">{{ busy?'处理中…':'保存并读回' }}</button>
      </nav>
    </header>
    <section class="operations" aria-label="编排操作">
      <button @click="perform(()=>undo(state))" :disabled="readOnly||busy||unresolvedWrite||!state.undo.length" title="Ctrl+Z">撤销</button>
      <button @click="perform(()=>redo(state))" :disabled="readOnly||busy||unresolvedWrite||!state.redo.length" title="Ctrl+Y">重做</button>
      <span class="separator"/>
      <button @click="perform(()=>copyActors(state,state.selectedIds))" :disabled="readOnly||busy||unresolvedWrite||migration||!state.selectedIds.length">复制</button>
      <button @click="confirmRemove=true" :disabled="readOnly||busy||unresolvedWrite||migration||!state.selectedIds.length">删除</button>
      <div class="command-dropdown" data-command-menu>
        <button ref="alignMenuButton" aria-controls="scene-align-menu" :aria-expanded="activeMenu==='align'" :disabled="readOnly||busy||unresolvedWrite||migration||state.selectedIds.length<2" @click="toggleMenu('align')">对齐</button>
        <div id="scene-align-menu" class="command-menu" :hidden="activeMenu!=='align'" aria-label="对象对齐">
          <button @click="closeMenu();perform(()=>alignActors(state,'x'))" :disabled="readOnly||busy||unresolvedWrite||migration||state.selectedIds.length<2">东向对齐</button>
          <button @click="closeMenu();perform(()=>alignActors(state,'y'))" :disabled="readOnly||busy||unresolvedWrite||migration||state.selectedIds.length<2">北向对齐</button>
        </div>
      </div>
      <button @click="check">校验</button>
      <span class="capability-note">制作视图 · 不执行仿真</span>
    </section>
    <aside class="objects floating" :class="{collapsed:objectsCollapsed}"><div class="objects-head"><button @click="objectsCollapsed=!objectsCollapsed" :aria-expanded="!objectsCollapsed">{{ objectsCollapsed?'展开对象':'场景对象' }}<span>{{ rows.length }}</span></button><span v-if="!objectsCollapsed">{{ state.selectedIds.length>1?`已选 ${state.selectedIds.length} 个`: `已选 ${state.selectedIds.length}` }}</span></div><template v-if="!objectsCollapsed"><section class="template-list"><label class="template-picker"><span>剧本模板</span><select aria-label="选择剧本模板" :disabled="scriptLocked" @change="chooseTemplate"><option value="">{{ state.script ? scriptTemplates[state.script.template] + " · 更换模板" : "选择模板建立剧本" }}</option><option v-for="(label,key) in scriptTemplates" :key="key" :value="key">{{ label }}</option></select></label><h3>道路</h3><p>{{ state.road?.source==='opendrive'?'已绑定真实 OpenDRIVE':state.road?.source==='carla-map'?(nativeRoadPreview?'原生行驶车道采样已读回':'原生地图已绑定，预览待核验'):'尚未选择道路' }}</p><button @click="roadPicker=true" :disabled="readOnly||busy||unresolvedWrite">{{ state.road?'更换道路':'选择真实道路' }}</button><button class="library-toggle" aria-controls="scene-road-library" :aria-expanded="roadLibraryOpen" @click="roadLibraryOpen=!roadLibraryOpen"><span>已保存道路</span><small>拖入画布 <span aria-hidden="true">{{ roadLibraryOpen?'⌃':'⌄' }}</span></small></button><section v-if="roadLibraryOpen" id="scene-road-library" class="resource-library"><SceneRoadPicker :key="roadLibraryKey" inline :disabled="roadBindingLocked" @bind="bindRoad" @native="useNativeRoad" @close="roadLibraryOpen=false"/></section><a href="/tools" @click.prevent="navigate('/tools')">制作道路 ↗</a><p v-if="nativeDocument(state)" aria-label="原生来源绑定摘要">{{ state.road?.source==='carla-map'?state.road.mapName:'' }}<small>{{ state.provenance.source }} · {{ state.provenance.sourceSha256 }}</small><small>{{ nativeRoadStatus }}{{ nativeMaterialNote }}</small></p><h3>参与者</h3><button @click="beginAdd" :disabled="scriptLocked">添加真实资产</button><button class="library-toggle" aria-controls="scene-actor-library" :aria-expanded="actorLibraryOpen" @click="actorLibraryOpen=!actorLibraryOpen"><span>Actor资源库</span><small>拖入画布 <span aria-hidden="true">{{ actorLibraryOpen?'⌃':'⌄' }}</span></small></button><section v-if="actorLibraryOpen" id="scene-actor-library" class="resource-library"><AssetSelectionDialog :key="roadLibraryKey" inline :assets="catalog.assets.value" :loading="catalog.loading.value" :error="catalog.error.value" :disabled="actorBindingLocked" @refresh="catalog.load()" :native-disabled="migration" @choose="useInlineAsset" @native="useNativeAsset" @close="actorLibraryOpen=false"/></section><button @click="settings=true" :disabled="readOnly||busy||unresolvedWrite">场景与环境</button></section><input v-model="query" aria-label="搜索场景对象" placeholder="搜索对象名称"/><div class="object-list"><p v-if="!filtered.length" class="empty">{{ rows.length?'没有匹配对象':'选择已登记资产添加对象，未生成占位模型。' }}</p><button v-for="actor in filtered" :key="actor.id" class="object-row" :class="{selected:state.selectedIds.includes(actor.id)}" @click="chooseRow(actor.id,$event)" @dblclick="choose([actor.id]);editSelected()"><strong>{{ actor.name||'名称待补充' }}</strong><small>{{ roles[actor.role] }} · {{ actor.kind?assetKindLabels[actor.kind]:'分类待绑定' }} · {{ actor.assetVersion?`第 ${actor.assetVersion} 版`:'版本未绑定' }}</small><span v-if="!nativeActorIds.includes(actor.id)&&!exactAssets.some(asset=>asset.assetId===actor.assetId&&asset.version===actor.assetVersion&&ready(asset))" class="unavailable">{{ resourceBusy?'核验中':'原件或坐标待处理' }}</span><span v-if="nativeActorIds.includes(actor.id)" class="native-ref">原生位姿标记，无GLB模型预览</span><span v-if="migration&&'behaviorsResolved' in actor&&!actor.behaviorsResolved" class="unavailable">原行为待复核</span></button></div><div v-if="selected" class="selected-actions"><button @click="editSelected">{{ readOnly?'查看对象':'编辑对象' }}</button><button @click="beginBinding" :disabled="readOnly||busy||unresolvedWrite">{{ migration?'明确绑定资产':'换绑资产版本' }}</button><button @click="viewport?.focus()">聚焦</button><button v-if="migration" @click="perform(()=>setMigrationActor(state,selected!.id,{behaviorsResolved:true}),'已明确复核当前对象的动作与触发。')">确认行为已复核</button></div></template></aside>
    <section v-if="readOnly||migration" class="readonly-note floating"><b>{{ migration?'旧档案解析副本':state.session.mode==='history'?'历史版本只读':state.session.mode==='legacy'?'旧场景档案只读':'原生场景原件只读' }}</b><span>{{ migration?'逐对象明确绑定版本、复核行为；补道路、环境与时长后形成新场景。':'原始快照保持不变；编辑需另存为新场景。' }}</span><button @click="showOriginal=true">原始档案与待处理项</button><button v-if="state.session.mode==='legacy'" @click="perform(()=>beginLegacyMigration(state),'已建立待解析副本，未改写原始档案。')">建立解析副本</button><button v-if="migration" class="primary" @click="perform(()=>finishMigration(state),'解析完成，已成为新的制作场景；请保存并读回。')">完成解析为新场景</button></section>
    <div v-if="!migration" class="script-inspector"><ScriptProperties :actor="state.actors.find(a=>a.id===selected?.id)" :actors="state.actors" :script="state.script" :readonly="scriptLocked" :revision="state.revision+inspectorRevision" :event-id="eventSelection" @actor="applyInlineActor" @script="applyScript" @advanced="editSelected" @dirty="inspectorPending=$event"/></div>
    <section class="event-timeline" aria-label="事件时间轴">
      <header><b>事件时间轴</b><span>{{ state.durationS }} s · {{ state.script?.events.length||0 }} 个事件</span><small>条件触发不推定时刻</small><button v-if="timelineExpanded&&state.script" @click="eventSelection='';choose([])">查看全部事件</button><button class="timeline-toggle" aria-controls="scene-event-track" :aria-expanded="timelineExpanded" @click="timelineExpanded=!timelineExpanded">{{ timelineExpanded ? '收起时间轴' : '展开时间轴' }}</button></header>
      <div id="scene-event-track" class="event-track" :hidden="!timelineExpanded"><p v-if="!state.script">从左侧模板建立剧本；每个条件、动作和判定随场景版本一起保存。</p><button v-for="(e,i) in state.script?.events" :key="e.id" :class="{active:eventSelection===e.id}" @click="chooseEvent(e.id)"><small>{{ String(i+1).padStart(2,'0') }} · {{ e.trigger.type==='time'?e.trigger.value+' s':'条件触发' }}</small><b>{{ e.name }}</b><span>{{ describeScriptTrigger(e.trigger,state.actors,state.script?.events) }}</span><small>{{ state.actors.find(a=>a.id===e.actorId)?.name }} · {{ e.action.type }} · {{ e.durationS }} s</small></button></div>
    </section>
    <ScriptTemplatePicker v-if="templatePicker" :template="templatePicker" :road="roadPreview" :assets="catalog.assets.value" :duration="state.durationS" :has-actors="!!state.actors.length" @close="templatePicker=null" @install="applyTemplate"/>
    <footer class="status floating"><span>{{ visibleError||status }}</span><button v-if="error" @click="error=''" aria-label="关闭编排错误">×</button><details v-if="state.session.scenarioId" class="storage-proof" aria-label="场景保存发布读回"><summary>保存与发布身份</summary><div><p>场景 ID：{{ state.session.scenarioId }}</p><p>已保存草稿摘要：{{ state.session.baseSha256 }}</p><p>{{ state.session.versionId?'只读打开的发布版本：':'最近确认发布读回：' }}{{ state.session.versionId||publishedVersion||'本页尚无已确认发布编号' }}</p><p v-if="state.session.dirty">当前有未保存修改，不能据最近发布版本声称本草稿已发布。</p><p>{{ nativeMaterialNote }}</p></div></details><small>制作编辑预览 · 未执行 CARLA · {{ state.road?(state.road.source==='opendrive'?'已绑定核验道路':'内置地图引用'):'道路未绑定' }}</small></footer>
    <ActorEditorDialog v-if="actorDialog" :actor="actorDialog" :actors="rows" :native-dynamics="!migration && nativeDocument(state) && 'assetDigest' in actorDialog && nativeReference(actorDialog as SceneActor)" :readonly="readOnly||unresolvedWrite||busy||exportSourceLocked" :applying="actorApplying" :error="actorError" @operation-state="actorOperation=$event" @close="closeActor" @apply="applyActor"/>
    <SceneSettingsDialog v-if="settings" :value="migration?{name:state.session.migrationDraft?.name,description:state.session.migrationDraft?.description,environment:state.session.migrationDraft?.environment,durationS:state.session.migrationDraft?.durationS}:{name:state.name,description:state.description,environment:state.environment,durationS:state.durationS}" :road="migration?state.session.migrationDraft?.road??null:state.road" :road-ids="roadPreview?.roads.map(road=>road.id)||[]" :readonly="readOnly||unresolvedWrite" :busy="busy" :error="settingsError" @close="settings=false;settingsError=''" @apply="applySettings"/>
    <SceneRoadPicker v-if="roadPicker" @close="roadPicker=false" @bind="bindRoad" @native="useNativeRoad"/>
    <AssetSelectionDialog v-if="assetPicker" :assets="catalog.assets.value" :title="bindingTarget?'显式绑定资产版本':'添加场景对象'" :role="bindingTarget?selected?.role:undefined" :loading="catalog.loading.value" :error="assetError||catalog.error.value" @close="assetPicker=false" @refresh="catalog.load()" :native-disabled="migration" @choose="useAsset" @native="useNativeAsset"/>
    <OpenSceneDialog v-if="openPicker" @close="openPicker=false" @open="open"/>
    <RoadTransferDialog v-if="pendingRoadTransfer" :offer="pendingRoadTransfer" :busy="transferBusy" :error="transferError" @close="cancelRoadTransfer" @confirm="confirmRoadTransfer"/>
    <SourceModelLibrary v-if="sourceDialog" read-only @close="sourceDialog=false"/>
    <SceneExportDialog v-if="exportDialog&&state.session.scenarioId" :scenario-id="state.session.scenarioId" :version-id="state.session.versionId||publishedVersion||undefined" :dirty="state.session.dirty" @close="closeExport" @operation-state="exportOperation=$event"/>
    <div v-if="publishConfirm" class="scrim"><section ref="publishHost" class="small-dialog floating" role="dialog" aria-modal="true" aria-labelledby="publish-title" tabindex="-1" @keydown="publishKeys"><h2 id="publish-title">发布当前已保存草稿</h2><p>将在主平台创建不可变版本，并按基线条件核对和独立读回。发布不会启动仿真，也不会代表模型或生产验收通过。</p><p v-if="error" class="warning" role="alert">{{ error }}</p><div class="dialog-actions"><button :disabled="busy" @click="publishConfirm=false">取消</button><button class="primary" :disabled="busy||unresolvedWrite||state.session.dirty" @click="publish">发布并读回版本</button></div></section></div>
    <SceneLeaveDialog v-if="leavePrompt" :prompt="leavePrompt" :busy="busy||exportOperation.pending||actorApplying||actorOperation.pending" :unknown="unresolvedWrite||actorOperation.unknown||exportDialog&&exportOperation.unknown" :can-save="canSave" @choose="leaveGuard.choose"/>
    <div v-if="pendingOpen||confirmNew||confirmRemove||saveAsDialog||showOriginal" class="scrim" @keydown.esc="pendingOpen=null;confirmNew=false;confirmRemove=false;saveAsDialog=false;showOriginal=false"><section class="small-dialog floating" :class="{original:showOriginal}" role="dialog" aria-modal="true"><template v-if="pendingOpen||confirmNew"><h2>当前有未保存修改</h2><p>打开或新建会放弃当前编辑内容。当前内容尚未写回主平台。</p><div class="dialog-actions"><button @click="pendingOpen=null;confirmNew=false">继续编辑</button><button class="danger" @click="pendingOpen?open(pendingOpen,true):newScene(true)">放弃并继续</button></div></template><template v-else-if="confirmRemove"><h2>删除所选对象</h2><p>将删除 {{ state.selectedIds.length }} 个所选对象。主车和仍被其他动作引用的对象会由模型保护，失败不会局部删除。</p><div class="dialog-actions"><button @click="confirmRemove=false">取消</button><button class="danger" @click="perform(()=>removeActors(state,state.selectedIds),'所选对象已删除，可撤销。');confirmRemove=false">删除</button></div></template><template v-else-if="saveAsDialog"><h2>另存为新场景</h2><p>主平台生成新的场景身份；当前版本和历史档案保持不变。</p><label>新场景名称<input v-model="saveAsName" maxlength="256"/></label><p v-if="['legacy','native'].includes(state.session.mode)" class="warning">此档案尚未完成逐项解析，不能直接另存为完整制作场景。</p><div class="dialog-actions"><button @click="saveAsDialog=false">取消</button><button class="primary" @click="confirmSaveAs" :disabled="busy||!saveAsName.trim()||['legacy','native'].includes(state.session.mode)">另存并读回</button></div></template><template v-else><h2>原始档案与待处理项</h2><p v-for="(warning,index) in state.session.warnings" :key="index" class="warning">{{ warning }}</p><pre>{{ JSON.stringify(state.session.originalSnapshot,null,2) }}</pre><div class="dialog-actions"><button @click="showOriginal=false">关闭</button></div></template></section></div>
  </main>
</template>
<style scoped>
.composer{--objects-width:250px;--inspector-width:310px;--header-height:76px;--operations-height:42px;--timeline-height:44px;--footer-height:40px;position:fixed;inset:0;overflow:hidden;background:#0b1120;color:#f8fafc;color-scheme:dark;font:12px/1.5 "Microsoft YaHei",system-ui,sans-serif}
.composer.objects-collapsed{--objects-width:160px}.composer.timeline-expanded{--timeline-height:174px}
button,input,select,a{font:inherit;min-width:0;box-sizing:border-box}button{border:0;border-radius:5px;background:#274455;color:#ddecf5;padding:7px 10px;cursor:pointer}button:hover{background:#345b71}button:disabled{opacity:.42;cursor:default}button:focus-visible,a:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #60a5fa;outline-offset:2px}.primary{background:#247bbb}.danger{background:#663631;color:#ffd3c8}a{color:#8dc3df;text-decoration:none}
.floating{background:#111827;border:1px solid #334155;border-radius:5px;box-shadow:none}
.bar{position:absolute;inset:0 0 auto;z-index:30;display:flex;align-items:center;gap:16px;height:var(--header-height);padding:10px 16px;border-radius:0;box-sizing:border-box}.bar>a{flex-shrink:0;white-space:nowrap}.scene-name{flex:1;min-width:180px}.scene-name h1,.scene-name>input{width:100%;font-size:16px;color:#f8fafc;margin:0;padding:3px 0;background:transparent;border:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.scene-name span{display:block;font-size:10px;color:#94a3b8;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bar nav{display:flex;align-items:center;gap:8px;flex-shrink:0}.bar nav>button{white-space:nowrap}
.command-dropdown{position:relative}.command-menu{position:absolute;top:calc(100% + 8px);right:0;z-index:45;width:208px;max-width:calc(100vw - 24px);max-height:calc(100vh - 160px);overflow:auto;box-sizing:border-box;padding:6px;background:#111827;border:1px solid #475569;border-radius:6px;box-shadow:0 8px 24px #0008}.command-menu:not([hidden]){display:flex;flex-direction:column;gap:2px}.command-menu[hidden],.event-track[hidden]{display:none}.command-menu button,.command-menu a{display:block;width:100%;padding:9px 10px;background:transparent;text-align:left;border-radius:3px;font-size:12px}.command-menu button:hover,.command-menu a:hover{background:#1e293b}.command-menu p{font-size:11px;color:#94a3b8;padding:8px 10px;margin:4px 0 0;border-top:1px solid #334155;line-height:1.7}.tools-menu{width:252px}
.viewport-drop-zone{position:absolute;left:var(--objects-width);right:var(--inspector-width);top:calc(var(--header-height) + var(--operations-height));bottom:calc(var(--timeline-height) + var(--footer-height));width:auto;height:auto;border-top:1px solid #334155}.viewport-drop-zone>:deep(.scene-viewport){width:100%;height:100%}.viewport-drop-zone.road-drag-active{outline:3px solid #60a5fa;outline-offset:-3px}.road-drop-status{position:absolute;left:16px;right:16px;bottom:54px;z-index:4;display:flex;align-items:center;justify-content:center;gap:14px;padding:14px;background:#142f47ed;border:1px solid #60a5fa;border-radius:5px;color:#dbeafe;pointer-events:none}.road-drop-status button{pointer-events:auto}.library-toggle{width:100%;display:flex;align-items:center;justify-content:space-between;gap:8px;margin:7px 0 0;padding:7px 8px;background:transparent;border:1px solid #263447;border-radius:5px;color:#c6d3e0;text-align:left}.library-toggle:hover{background:#162334;border-color:#3b4f66}.library-toggle>span{font-size:11px}.library-toggle small{display:flex;align-items:center;gap:7px;color:#8295aa;font-size:9px}.library-toggle small span{color:#60a5fa;font-size:13px}.resource-library{margin:4px 0 8px;padding:7px;border:1px solid #263447;border-radius:5px;background:#0d1420aa;overflow:hidden}.viewport-drop-zone :deep(.scene-viewport .toolbar){top:10px;right:10px}.viewport-drop-zone :deep(.scene-viewport .status){bottom:10px;left:12px;right:12px;max-width:none;transform:none;font-size:10px}
.operations{position:absolute;top:var(--header-height);left:var(--objects-width);right:var(--inspector-width);z-index:20;box-sizing:border-box;height:var(--operations-height);padding:5px 10px;display:flex;align-items:center;gap:5px;background:#0b1120}.operations button{white-space:nowrap;font-size:11px;padding:6px 8px}.operations .command-menu{left:0;right:auto}.operations .command-menu button{padding:9px 10px;text-align:left}.separator{border-left:1px solid #334155;height:18px;margin:0 4px}.capability-note{margin-left:auto;font-size:10px;color:#94a3b8;white-space:nowrap}
.objects{position:absolute;top:var(--header-height);left:0;bottom:calc(var(--timeline-height) + var(--footer-height));width:var(--objects-width);z-index:10;display:flex;flex-direction:column;padding:12px;box-sizing:border-box;border-radius:0;overflow:auto;scrollbar-width:thin;scrollbar-color:#475569 #111827}.objects.collapsed{bottom:calc(var(--timeline-height) + var(--footer-height))}.objects-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-shrink:0}.objects-head>button{background:transparent;padding:3px 0;font-size:12px}.objects-head>button>span{margin-left:8px;color:#7facc4}.objects-head>span{font-size:10px;color:#94a3b8}.template-list{padding-bottom:12px;border-bottom:1px solid #334155}.template-list h3,.template-picker>span{display:block;color:#94a3b8;font-size:11px;margin:14px 0 7px}.template-picker select{width:100%;padding:8px;border:1px solid #334155;border-radius:4px;background:#1e293b;color:#e2e8f0;font-size:11px}.template-list button{font-size:11px;margin:0 5px 5px 0}.template-list p{font-size:11px;color:#94a3b8}.template-list a{font-size:11px;color:#60a5fa}.objects>input{width:100%;border:0;border-radius:5px;background:#1c3545;color:#dcecf5;padding:8px 10px;margin:10px 0;font-size:11px}.object-list{min-height:120px;flex:1}.object-row{width:100%;display:flex;flex-direction:column;align-items:flex-start;gap:5px;text-align:left;background:transparent;border-radius:4px;border-bottom:1px dashed #334155;padding:10px 8px}.object-row.selected{background:#244c64}.object-row strong{font-weight:500;font-size:12px;overflow-wrap:anywhere}.object-row small{font-size:10px;color:#94a3b8}.unavailable{font-size:10px;color:#d5ad83}.empty{color:#94a3b8;font-size:11px;line-height:1.8;text-align:center;padding:14px 6px}.selected-actions{display:flex;flex-wrap:wrap;gap:6px;border-top:1px solid #334155;padding-top:10px;margin-top:8px}.selected-actions button{font-size:10px;padding:6px 8px}
.script-inspector{position:absolute;right:0;top:var(--header-height);bottom:calc(var(--timeline-height) + var(--footer-height));width:var(--inspector-width);z-index:9}.readonly-note{position:absolute;top:calc(var(--header-height) + var(--operations-height) + 12px);right:calc(var(--inspector-width) + 14px);max-width:240px;z-index:10;display:flex;flex-direction:column;gap:8px;padding:12px}.readonly-note b{font-size:12px;color:#d9bb85}.readonly-note span{font-size:10px;color:#94a3b8;line-height:1.8}.readonly-note button{font-size:10px}
.event-timeline{position:absolute;left:0;right:0;bottom:var(--footer-height);height:var(--timeline-height);background:#111827;border-top:1px solid #334155;z-index:15;padding:0 14px;box-sizing:border-box}.event-timeline>header{display:flex;align-items:center;gap:14px;height:43px;font-size:12px}.event-timeline header span,.event-timeline header small{color:#94a3b8;font-size:10px}.event-timeline header button{font-size:10px;padding:6px 8px}.timeline-toggle{margin-left:auto}.event-track{display:flex;gap:8px;overflow:auto;height:123px}.event-track>p{color:#94a3b8;font-size:12px}.event-track>button{min-width:240px;max-width:310px;display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:7px;background:#1e293b;border:1px solid #334155;border-radius:4px;padding:9px;line-height:1.3}.event-track button.active{border-color:#3b82f6}.event-track small,.event-track span{font-size:10px;color:#94a3b8}.event-track b{font-size:12px;font-weight:500}
.status{position:absolute;left:0;right:0;bottom:0;z-index:16;display:flex;align-items:center;gap:12px;height:var(--footer-height);padding:6px 14px;box-sizing:border-box;border-radius:0;font-size:11px;line-height:1.6;color:#b4ccd9}.status>span{overflow:auto;min-width:0;max-height:100%;overflow-wrap:anywhere}.status small{margin-left:auto;white-space:nowrap;color:#94a3b8;font-size:10px}.status>button{padding:0 5px;background:transparent;font-size:17px}
.scrim{position:fixed;inset:0;z-index:80;background:#07111d88;display:flex;align-items:center;justify-content:center}.small-dialog{width:440px;max-width:calc(100vw - 32px);padding:22px;box-sizing:border-box;max-height:calc(100vh - 48px);overflow:auto}.small-dialog h2{font-size:17px;margin:0 0 12px}.small-dialog p{font-size:12px;line-height:1.9;color:#94a3b8}.small-dialog label{display:flex;flex-direction:column;gap:8px;font-size:11px;color:#94a3b8;margin:14px 0}.small-dialog input{padding:8px;border:1px solid #475569;background:#1b3443;border-radius:5px;color:#edf6fb}.dialog-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:18px}.warning{color:#e1b17f!important}.small-dialog.original{width:850px}.original pre{font-size:10px;color:#94a3b8;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere;background:#0c1b25;padding:12px;border-radius:5px}
@media(max-width:1100px){.capability-note{display:none}.composer{--objects-width:220px;--inspector-width:280px}}
@media(max-width:900px){.composer{--header-height:108px;--operations-height:70px;--objects-width:200px;--inspector-width:250px}.bar{flex-wrap:wrap;gap:5px 12px;padding:8px 12px}.scene-name{min-width:0}.scene-name>input{font-size:14px}.bar nav{width:100%;justify-content:flex-end;gap:6px}.bar nav>button{font-size:11px}.operations{flex-wrap:wrap;align-content:center;gap:4px;padding:5px 8px}.operations button{font-size:10px;padding:6px}.separator{margin:0 2px}.status small,.event-timeline header small{display:none}.readonly-note{max-width:180px}}
@media(max-width:650px){.composer{--objects-width:175px;--inspector-width:225px}.objects{padding:9px}.objects-head>span{display:none}.event-timeline{padding:0 9px}.event-timeline>header{gap:8px}.event-timeline header span{font-size:9px}.bar nav>button{padding:7px 8px}.tools-menu{right:-35px}.readonly-note{max-width:150px}}
</style>

<style scoped>.storage-proof{position:relative;flex-shrink:0;font-size:11px}.storage-proof summary{cursor:pointer;color:#7dd3fc}.storage-proof>div{position:absolute;bottom:24px;right:0;box-sizing:border-box;width:min(600px,85vw);max-height:30vh;overflow:auto;padding:12px;background:#111827;border:1px solid #334155;border-radius:5px;box-shadow:0 4px 20px #0005;overflow-wrap:anywhere}.storage-proof p{margin:5px 0}</style>
