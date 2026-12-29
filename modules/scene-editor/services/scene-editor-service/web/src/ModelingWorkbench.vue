<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { hideCollisionNodes } from './glbPreview'
import { disposeAssetModel } from './assetPreviewModel'
import { getAssetVersion, inspectGlb } from './assetTypes'
import { editorIdentityRequest } from './editorIdentity'
import { sameAuthoringValue } from './authoringWriteState'
import { createSceneLeaveGuard, type SceneLeavePrompt } from './sceneLeaveGuard'
import SceneLeaveDialog from './SceneLeaveDialog.vue'
import { modelingDraftFromOperation, modelingGeneratedKey, modelingWriteJournal } from './modelingWorkflow'
import {
  AI_PROVIDERS, AI_ROUTE_LABEL, BLENDER_START_COPY, STATUS_LABELS, aiPlanStepView, aiProviderConfigured,
  aiProviderLabel, aiProviderNotice, defaultParams, defaultVehicleDynamics, modelingApi, routeLabel, sourceInfoRows,
  type AiProvider, type AiSpec, type ModelDraft, type ModelRoute, type ModelType, type ModelingSpecs,
  type VehicleDynamicsConfig, type ModelingSourceDeclaration,
} from './modeling'
import ModelingDynamicsPanel from './ModelingDynamicsPanel.vue'
import { creationEntry } from './modelCreation'
import ModelingCarlaPanel from './ModelingCarlaPanel.vue'
import { assertModelingAssetReadback, modelingAssetIdentity } from './modelingAssetIdentity'
import { CONTENT_STATE_LABELS, activeContentJob, contentJobActive, modelingCarlaApi, normalizeContentJob, type ModelingCarlaContent } from './modelingCarla'

const route = useRoute(), router = useRouter()
const specs = ref<ModelingSpecs | null>(null), drafts = ref<ModelDraft[]>([]), current = ref<ModelDraft | null>(null)
const error = ref(''), message = ref('正在连接建模服务…'), busy = ref(false)
const form = reactive({ name: '新建行人', type: 'person' as ModelType, route: 'parametric' as ModelRoute,
  aiPrompt: '', aiProvider: 'local-agent' as AiProvider })
const glbState = reactive({ status: 'none' as 'none' | 'loading' | 'loaded' | 'failed',
  sha256: '', computedSha256: '', byteLength: 0, error: '', draftId: '', identity: '' })
const previewSource = ref<'glb' | 'procedural'>('procedural')
const params = reactive<Record<string, number | string>>({}), dynamics = ref<VehicleDynamicsConfig>(defaultVehicleDynamics())
const sourceDeclaration = ref<ModelingSourceDeclaration>({ mode: 'self-authored' })
const externalSource = reactive({ author: '', origin: '', licenseName: '', licenseReference: '', changes: '', licenseConfirmed: false })
function declaredSource(): ModelingSourceDeclaration {
  return sourceDeclaration.value.mode === 'external' ? { mode: 'external', ...externalSource } : { mode: 'self-authored' }
}
function applySource(value?: ModelingSourceDeclaration) {
  sourceDeclaration.value = { mode: value?.mode ?? 'self-authored' }
  Object.assign(externalSource, { author: '', origin: '', licenseName: '', licenseReference: '', changes: '', licenseConfirmed: false }, value?.mode === 'external' ? value : {})
}
const reviewNote = ref(''), history = ref<string[]>([]), future = ref<string[]>([]), baseline = ref('')
const viewport = ref<HTMLDivElement | null>(null), leavePrompt = ref<SceneLeavePrompt | null>(null), identityReady = ref(false)
const viewer = ref(true)
const carlaContent = ref<ModelingCarlaContent | null>(null), contentLoading = ref(false), contentError = ref('')
const contentReadback = ref('')
let journal: ReturnType<typeof modelingWriteJournal> | undefined, selectionEpoch = 0, closed = false, applying = false
const journalWatchStops: (() => void)[] = []
let readController: AbortController | undefined, pollTimer: ReturnType<typeof setTimeout> | undefined
let downloadController: AbortController | undefined
let contentController: AbortController | undefined, contentTimer: ReturnType<typeof setTimeout> | undefined, contentReadEpoch = 0
const copy = <T,>(value: T): T => value == null ? value : JSON.parse(JSON.stringify(value)) as T
const typeSpec = computed(() => specs.value?.types[form.type])
const measuredGeometry = computed(() => current.value?.validation?.report?.measuredGeometry)
const dynamicsGeometry = computed(() => form.route === 'blender' && measuredGeometry.value ? measuredGeometry.value : params)
const statusLabel = computed(() => current.value ? STATUS_LABELS[current.value.status] ?? current.value.status : '未选择')
const editable = computed(() => !!current.value && ['draft', 'editing', 'validation_failed', 'rejected'].includes(current.value.status))
const writePhase = ref('idle'), operationDetail = ref('')
const unknown = computed(() => ['unknown', 'checking', 'blocked'].includes(writePhase.value))
const writeLocked = computed(() => !identityReady.value || viewer.value || ['pending', 'unknown', 'checking', 'blocked'].includes(writePhase.value))
const jobActive = computed(() => ['QUEUED', 'RUNNING'].includes(current.value?.job?.status ?? ''))
const formLocked = computed(() => busy.value || writeLocked.value || jobActive.value || !!current.value && !editable.value)
const aiNotice = computed(() => aiProviderNotice(form.aiProvider, specs.value))
const aiConfigured = computed(() => aiProviderConfigured(form.aiProvider, specs.value))
const currentSourceRows = computed(() => sourceInfoRows(current.value?.sourceInfo))
function formValue() { return { ...form, params: copy(params), dynamics: copy(dynamics.value), sourceDeclaration: declaredSource() } }
const fingerprint = () => JSON.stringify(formValue())
const dirty = computed(() => !!baseline.value && fingerprint() !== baseline.value)
const generatedIdentity = computed(() => dirty.value ? '' : modelingGeneratedKey(current.value))
const exactPreview = computed(() => !!generatedIdentity.value && glbState.status === 'loaded' && glbState.identity === generatedIdentity.value)
const publishedIdentity = computed(() => modelingAssetIdentity(current.value?.assetRef))
const contentReference = computed(() => publishedIdentity.value ? current.value!.assetRef! : null)
const contentMutationBlocked = computed(() => busy.value || writeLocked.value || dirty.value || !contentReference.value
  || contentReadback.value !== publishedIdentity.value || carlaContent.value?.writePreconditions !== true)
const nativeStatus = computed(() => carlaContent.value && contentReadback.value === publishedIdentity.value
  ? `CARLA 1.0 · ${CONTENT_STATE_LABELS[carlaContent.value.state]}` : 'CARLA 原生接入状态待核对')
const leaveGuard = createSceneLeaveGuard(() => ({ dirty: dirty.value, busy: busy.value,
  unknown: unknown.value, canSave: editable.value && !writeLocked.value }), () => save(), value => { leavePrompt.value = value })
onBeforeRouteLeave(to => leaveGuard.request(to.fullPath))
onBeforeRouteUpdate(async (to, from) => internalRoute || to.fullPath === from.fullPath || await leaveGuard.request(to.fullPath))
function currentAiSpec(): AiSpec | null { return form.route === 'ai' ? { prompt: form.aiPrompt.trim(), provider: form.aiProvider } : null }
function pendingAiSpec(): AiSpec | undefined {
  if (current.value?.route !== 'ai') return undefined
  const next = currentAiSpec()
  return next && (next.prompt !== (current.value.aiSpec?.prompt ?? '') || next.provider !== current.value.aiSpec?.provider) ? next : undefined
}
function requireAiPrompt() { if (form.route === 'ai' && !form.aiPrompt.trim()) throw new Error('AI 建模须先填写文字规格（描述要生成的模型）') }
function restore(serialized: string) {
  applying = true
  const value = JSON.parse(serialized)
  Object.assign(form, { name: value.name, type: value.type, route: value.route, aiPrompt: value.aiPrompt, aiProvider: value.aiProvider })
  Object.keys(params).forEach(key => delete params[key]); Object.assign(params, value.params); dynamics.value = value.dynamics
  applySource(value.sourceDeclaration)
  applying = false; clearGlb(); rebuild()
}
function undo() { if (formLocked.value) return; const prev = history.value.pop(); if (prev) { future.value.push(fingerprint()); restore(prev) } }
function redo() { if (formLocked.value) return; const next = future.value.pop(); if (next) { history.value.push(fingerprint()); restore(next) } }
function stopRead() { clearTimeout(pollTimer); readController?.abort(); readController = undefined; stopContentRead() }
function stopContentRead() { contentReadEpoch++; clearTimeout(contentTimer); contentController?.abort(); contentController = undefined; contentLoading.value = false }
function applyDraft(draft: ModelDraft, preserveHistory = false) {
  applying = true; current.value = copy(draft)
  Object.assign(form, { name: draft.name, type: draft.type, route: draft.route,
    aiPrompt: draft.aiSpec?.prompt ?? '', aiProvider: draft.aiSpec?.provider ?? 'local-agent' })
  Object.keys(params).forEach(key => delete params[key]); Object.assign(params, draft.params)
  dynamics.value = copy(draft.dynamics ?? defaultVehicleDynamics())
  applySource(draft.sourceDeclaration)
  baseline.value = fingerprint(); applying = false
  if (!preserveHistory) { history.value = []; future.value = [] }
  if (glbState.identity !== modelingGeneratedKey(draft)) clearGlb()
  rebuild(); schedulePoll()
  if (modelingGeneratedKey(draft) && glbState.status !== 'loaded') void loadBackendGlb(draft.id)
  const identity = modelingAssetIdentity(draft.assetRef)
  if (identity && identity !== contentReadback.value) void readCarlaContent()
}
async function listDrafts() { const data = await modelingApi.drafts(); if (!closed) drafts.value = data.drafts }
function entryDraftId(): string | null {
  const id = route.query.draftId
  if (id === undefined) return null
  if (typeof id !== 'string' || !/^[\w-][\w.-]{0,127}$/.test(id)) throw new Error('草稿链接编号无效，未自动选择其他草稿')
  return id
}
async function openEntry() {
  const epoch = ++selectionEpoch; stopRead(); clearGlb(); current.value = null; baseline.value = ''; error.value = ''
  carlaContent.value = null; contentReadback.value = ''; contentError.value = ''
  try {
    const id = entryDraftId()
    if (!id) {
      if (!specs.value) throw new Error('建模规格尚未加载，未准备新建模型')
      const entry = creationEntry(route.query.type, specs.value)
      applying = true; form.name = entry.name; form.type = entry.type; form.route = 'parametric'; form.aiPrompt = ''; form.aiProvider = 'local-agent'
      Object.keys(params).forEach(key => delete params[key]); Object.assign(params, defaultParams(specs.value.types[entry.type], entry.type))
      dynamics.value = defaultVehicleDynamics(); applySource(); history.value = []; future.value = []; baseline.value = fingerprint(); applying = false; rebuild(); return
    }
    readController = new AbortController()
    const draft = await modelingApi.draft(id, readController.signal)
    if (!closed && epoch === selectionEpoch) { if (draft.id !== id) throw new Error('草稿身份不一致'); applyDraft(draft) }
  } catch (cause) { if (!closed && epoch === selectionEpoch) error.value = cause instanceof Error ? cause.message : '草稿读取失败' }
}
function select(draft: ModelDraft) { if (!busy.value && !unknown.value) void router.push({ path: '/modeling', query: { draftId: draft.id } }) }
function newDraft() { if (!busy.value && !unknown.value) void router.push({ path: '/modeling' }) }
async function run(action: () => Promise<void>): Promise<boolean> {
  if (busy.value || writeLocked.value) return false
  busy.value = true; error.value = ''
  try { await action(); return true } catch (cause) { error.value = cause instanceof Error ? cause.message : '操作失败'; return false }
  finally { busy.value = false }
}
async function mutate<T>(action: string, draft: ModelDraft | null, invoke: (key: string) => Promise<T>, contentTarget?: Parameters<ReturnType<typeof modelingWriteJournal>['mutate']>[3]) {
  if (!journal) throw new Error('身份尚未确认')
  return journal.mutate(action, draft, invoke, contentTarget)
}
async function savedDraft(target: ModelDraft): Promise<ModelDraft> {
  if (!dirty.value) return target
  if (!editable.value || target.id !== current.value?.id) throw new Error('当前草稿不可编辑')
  requireAiPrompt()
  const frozen = formValue(), aiSpec = pendingAiSpec()
  return mutate('update', target, async key => {
    const written = await modelingApi.update(target.id, frozen.name, frozen.params, target.revision,
      target.type === 'vehicle' ? frozen.dynamics : null, aiSpec, key, frozen.sourceDeclaration)
    const readback = await modelingApi.draft(target.id)
    if (readback.id !== target.id || readback.revision !== written.revision || readback.name !== frozen.name
      || !sameAuthoringValue(readback.params, frozen.params)
      || !sameAuthoringValue(readback.sourceDeclaration ?? { mode: 'self-authored' }, frozen.sourceDeclaration)
      || target.type === 'vehicle' && !sameAuthoringValue(readback.dynamics, frozen.dynamics)
      || aiSpec && !sameAuthoringValue(readback.aiSpec, aiSpec)) throw new Error('保存后独立读回不一致，请只读核对操作记录')
    return readback
  })
}
async function acceptResult(draft: ModelDraft, epoch: number, preserveHistory = true) {
  if (closed || epoch !== selectionEpoch) return
  applyDraft(draft, preserveHistory); await listDrafts()
}
let internalRoute = false
async function installDraftUrl(draft: ModelDraft) {
  internalRoute = true
  try { await router.replace({ path: '/modeling', query: { draftId: draft.id } }) }
  finally { internalRoute = false }
}
const create = () => run(async () => {
  if (!typeSpec.value) return
  requireAiPrompt()
  const frozen = formValue(), aiSpec = currentAiSpec(), epoch = selectionEpoch
  const draft = await mutate('create', null, key => modelingApi.create(frozen.name, frozen.type, frozen.route,
    frozen.params, frozen.type === 'vehicle' ? frozen.dynamics : null, aiSpec, key, frozen.sourceDeclaration))
  if (closed || epoch !== selectionEpoch) return
  applyDraft(draft); await installDraftUrl(draft); await listDrafts()
  message.value = `已创建${draft.typeLabel}草稿，提交后生成并核验真实产物`
})
async function save(): Promise<boolean> { return run(async () => {
  if (!current.value) throw new Error('请先创建草稿')
  const target = copy(current.value), epoch = selectionEpoch
  const result = await savedDraft(target); await acceptResult(result, epoch); message.value = '草稿已保存并独立读回'
}) }
const duplicate = () => run(async () => {
  if (!current.value || dirty.value) throw new Error('复制前请先保存当前修改')
  const target = copy(current.value), epoch = selectionEpoch
  const draft = await mutate('duplicate', target, key => modelingApi.duplicate(target.id, target.revision, key))
  if (closed || epoch !== selectionEpoch) return
  applyDraft(draft); await installDraftUrl(draft); await listDrafts(); message.value = '已复制为新变体草稿'
})
const openBlender = (referenceGuide = false) => run(async () => {
  if (!current.value || !editable.value) throw new Error('请选择可编辑草稿')
  const epoch = selectionEpoch, original = copy(current.value)
  const target = await savedDraft(original)
  if (closed || epoch !== selectionEpoch) return
  applyDraft(target, true)
  const session = await mutate('blender-session', target, key => modelingApi.blenderSession(target.id, referenceGuide, target.revision, key))
  const updated = await modelingApi.draft(target.id); await acceptResult(updated, epoch)
  message.value = `${session.detail}（PID ${session.pid}，${session.blenderVersion}）`
})
const submit = () => run(async () => {
  if (!current.value || !editable.value || jobActive.value) throw new Error('请选择可提交草稿')
  requireAiPrompt()
  const epoch = selectionEpoch, original = copy(current.value)
  const target = await savedDraft(original)
  if (closed || epoch !== selectionEpoch) return
  applyDraft(target, true); clearGlb()
  const draft = await mutate('submit', target, key => modelingApi.submit(target.id, target.revision, key,
    target.route === 'blender' ? target.sourceSha256 : undefined))
  await acceptResult(draft, epoch); message.value = '生成作业已受理，可跟踪状态或取消；重新打开会恢复跟踪'
})
const cancelJob = () => run(async () => {
  const target = copy(current.value), epoch = selectionEpoch
  if (!target?.job || !jobActive.value) throw new Error('没有可取消作业')
  await modelingApi.cancelJob(target.job.jobId, crypto.randomUUID())
  await acceptResult(await modelingApi.draft(target.id), epoch); message.value = '已请求取消生成作业'
})
const review = (decision: 'approved' | 'rejected') => run(async () => {
  if (!current.value || dirty.value || !exactPreview.value || !current.value.validation?.passed) throw new Error('签核需要当前版本校验通过且真实 GLB 已核验')
  const target = copy(current.value), epoch = selectionEpoch, note = reviewNote.value
  const draft = await mutate('review', target, key => modelingApi.review(target.id, decision, note, target.revision, key, target.generated!.deliverySha256))
  await acceptResult(draft, epoch); message.value = decision === 'approved' ? '已签核，可发布' : '已驳回'
})
const publish = () => run(async () => {
  if (!current.value || dirty.value || !exactPreview.value) throw new Error('发布需要当前签核版本真实 GLB 已核验')
  const target = copy(current.value), epoch = selectionEpoch
  const draft = await mutate('publish', target, key => modelingApi.publish(target.id, target.revision, key))
  await acceptResult(draft, epoch); message.value = `已发布不可变版本 v${draft.publishedVersion}${draft.assetRef ? '，已登记平台资产' : '，平台登记状态以服务端回执为准'}`
})
async function reconcile() {
  if (!journal || busy.value || journal.state.phase !== 'unknown') return
  busy.value = true; error.value = ''
  try {
    const receipt = await journal.reconcile(modelingApi.operation)
    if (!unknown.value && receipt.status.toUpperCase() === 'SUCCEEDED') {
      const frozen = journal.state.target
      if (frozen?.contentTarget) {
        const target = frozen.contentTarget
        if (receipt.status.toUpperCase() === 'SUCCEEDED') normalizeContentJob(receipt.result, target.assetRef, frozen.draftId ?? undefined)
        if (frozen.draftId === current.value?.id && modelingAssetIdentity(target.assetRef) === publishedIdentity.value) await readCarlaContent()
        message.value = receipt.status.toUpperCase() === 'SUCCEEDED' ? '原接入作业已完成，状态从权威服务端刷新' :
          `原接入操作已核对：${receipt.status}；请按当前服务端条件继续`
        return
      }
      const draft = modelingDraftFromOperation(receipt)
      if (draft && (!current.value || current.value.id === draft.id || receipt.action === 'create' || receipt.action === 'duplicate')) {
        applyDraft(await modelingApi.draft(draft.id)); await installDraftUrl(draft)
      } else if (current.value && receipt.draftId === current.value.id) applyDraft(await modelingApi.draft(current.value.id))
      await listDrafts()
    }
    message.value = `操作核对：${receipt.status}${receipt.detail ? ` · ${receipt.detail}` : ''}`
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '操作仍未确认' }
  finally { busy.value = false }
}
const downloadPackage = () => run(async () => {
  const target = copy(current.value), epoch = selectionEpoch
  if (!target?.generated || !generatedIdentity.value) throw new Error('当前草稿没有已确认产物')
  downloadController?.abort(); downloadController = new AbortController()
  const file = await modelingApi.package(target.id, target.generated, downloadController.signal)
  if (closed || epoch !== selectionEpoch) return
  const url = URL.createObjectURL(new Blob([file.bytes], { type: 'application/zip' })), anchor = document.createElement('a')
  anchor.href = url; anchor.download = `${target.modelId}-v${target.publishedVersion ?? target.revision}.zip`; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 0); message.value = '资产包身份、长度与 SHA-256 已核验'
})
async function readCarlaContent() {
  const selected = current.value, reference = copy(contentReference.value), selection = selectionEpoch
  if (!selected || !reference || !selected.publishedVersion) return
  stopContentRead(); const readEpoch = contentReadEpoch
  contentController = new AbortController(); const signal = contentController.signal
  const identity = modelingAssetIdentity(reference), modelId = selected.modelId, draftId = selected.id
  contentLoading.value = true; contentError.value = ''; contentReadback.value = ''; carlaContent.value = null
  try {
    const [asset, content] = await Promise.all([
      getAssetVersion(reference.assetId, reference.version, signal),
      modelingCarlaApi.read(modelId, reference.version, reference, draftId, signal),
    ])
    if (closed || signal.aborted || readEpoch !== contentReadEpoch || selection !== selectionEpoch || publishedIdentity.value !== identity) return
    assertModelingAssetReadback(reference, asset)
    carlaContent.value = content; contentReadback.value = identity
    scheduleContentPoll()
  } catch (cause) {
    if (!closed && !signal.aborted && readEpoch === contentReadEpoch && selection === selectionEpoch) {
      contentError.value = cause instanceof Error ? cause.message : 'CARLA 接入条件读取失败，未确认可用'
    }
  } finally { if (readEpoch === contentReadEpoch) contentLoading.value = false }
}
function scheduleContentPoll() {
  clearTimeout(contentTimer)
  const job = activeContentJob(carlaContent.value)
  if (!closed && contentJobActive(job)) contentTimer = setTimeout(() => { void readCarlaContent() }, 1500)
}
const startContent = (action: 'build' | 'verify') => run(async () => {
  const original = copy(current.value), reference = copy(contentReference.value), epoch = selectionEpoch, content = carlaContent.value
  if (!original || !reference || dirty.value || contentReadback.value !== modelingAssetIdentity(reference)
    || !content?.writePreconditions
    || !content || content.state !== (action === 'build' ? 'ready_to_build' : 'built') || !content.checks.length || content.checks.some(check => !check.passed)) {
    throw new Error('请先只读核对当前发布版本，并处理全部接入阻断条件')
  }
  const job = await mutate(action === 'build' ? 'content-build' : 'content-verify', original,
    key => modelingCarlaApi.start(action, original.modelId, reference.version, original.revision, reference, original.id, key),
    { modelId: original.modelId, version: reference.version, assetRef: reference })
  if (closed || epoch !== selectionEpoch || original.id !== current.value?.id) return
  if (carlaContent.value) carlaContent.value = { ...carlaContent.value,
    ...(action === 'build' ? { buildJob: job } : { verificationJob: job }) }
  await readCarlaContent()
  message.value = job.status === 'BLOCKED' ? '接入作业已记录阻断条件，请逐项处理后重新核对' : '接入作业已受理，状态以服务端真实阶段与回读为准'
})
const cancelContent = () => run(async () => {
  const original = copy(current.value), reference = copy(contentReference.value), job = copy(activeContentJob(carlaContent.value)), epoch = selectionEpoch
  if (!original || !reference || !job || !contentJobActive(job)) throw new Error('没有可取消的当前版本接入作业')
  await mutate('content-cancel', original, key => modelingCarlaApi.cancel(job.jobId, reference, original.id, key),
    { modelId: original.modelId, version: reference.version, assetRef: reference })
  if (!closed && epoch === selectionEpoch) { await readCarlaContent(); message.value = '取消请求已确认，最终清理状态以作业回读为准' }
})
function schedulePoll() {
  clearTimeout(pollTimer)
  const target = current.value, epoch = selectionEpoch
  if (closed || !target?.job || !['QUEUED', 'RUNNING'].includes(target.job.status)) return
  const id = target.id, jobId = target.job.jobId
  pollTimer = setTimeout(async () => {
    readController = new AbortController()
    try {
      const draft = await modelingApi.draft(id, readController.signal)
      if (closed || epoch !== selectionEpoch || current.value?.id !== id) return
      if (draft.job?.jobId !== jobId) throw new Error('作业身份已变更，请重新打开准确草稿')
      if (!dirty.value && !busy.value) applyDraft(draft, true)
      else schedulePoll()
    } catch (cause) { if (!closed && epoch === selectionEpoch) error.value = `生成状态读取失败：${cause instanceof Error ? cause.message : '服务不可达'}；可重新打开草稿恢复跟踪` }
  }, 1500)
}
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value || busy.value || unknown.value) { journal?.interrupt(); event.preventDefault(); event.returnValue = '' } }
watch(() => route.fullPath, () => { if (identityReady.value && !internalRoute) void openEntry() })
watch(fingerprint, (_next, previous) => {
  if (applying || formLocked.value) return
  history.value.push(previous); if (history.value.length > 50) history.value.shift(); future.value = []
  if (dirty.value) clearGlb()
}, { flush: 'sync' })
watch(() => form.route, () => { if (form.route !== 'blender') applySource(); rebuild() })
watch(() => form.type, () => {
  if (applying || current.value?.type === form.type) return
  if (typeSpec.value) { Object.keys(params).forEach(k => delete params[k]); Object.assign(params, defaultParams(typeSpec.value, form.type)) }
  rebuild()
}, { flush: 'sync' })

// ---- Three.js parametric preview (preview only; final asset is Blender-generated) ----
let renderer: THREE.WebGLRenderer | undefined, scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined, group: THREE.Group | undefined
let glbGroup: THREE.Group | undefined, glbMixer: THREE.AnimationMixer | undefined
let glbClips: THREE.AnimationClip[] = []
const glbAnimationNames = ref<string[]>([]), selectedGlbAnimation = ref(''), glbAnimationPlaying = ref(true)
let frame = 0, angle = 0.7, dragging: boolean = false, lastX = 0, glbGeneration = 0
let glbController: AbortController | undefined, resizeObserver: ResizeObserver | undefined
const clock = new THREE.Clock()
function disposeObject(root: THREE.Object3D | undefined) {
  if (!root) return
  disposeAssetModel(root)
}
function clearGlb() {
  glbGeneration++
  glbController?.abort(); glbController = undefined
  disposeGlbMixer()
  disposeObject(glbGroup); glbGroup = undefined
  Object.assign(glbState, { status: 'none', sha256: '', computedSha256: '', byteLength: 0, error: '', draftId: '', identity: '' })
  if (previewSource.value === 'glb') previewSource.value = 'procedural'
  if (group) group.visible = true
}
function disposeGlbMixer() {
  if (glbMixer) { glbMixer.stopAllAction(); glbMixer.uncacheRoot(glbMixer.getRoot()); glbMixer = undefined }
  glbClips = []; glbAnimationNames.value = []; selectedGlbAnimation.value = ''; glbAnimationPlaying.value = true
}
function selectGlbAnimation(name: string) {
  const clip = glbClips.find(value => value.name === name)
  if (!clip || !glbMixer) { error.value = '当前真实 GLB 不含此动画，无法播放'; return }
  glbMixer.stopAllAction(); glbMixer.clipAction(clip).reset().play(); selectedGlbAnimation.value = name
}
function showPreview(source: 'glb' | 'procedural') {
  previewSource.value = source
  if (group) group.visible = source === 'procedural'
  if (glbGroup) glbGroup.visible = source === 'glb'
  if (source === 'procedural') rebuild()
}
/** Load the real backend-returned GLB (GET .../drafts/{id}/model.glb) via GLTFLoader. */
async function loadBackendGlb(draftId: string) {
  const identity = generatedIdentity.value, generated = copy(current.value?.generated)
  if (!identity || !generated || current.value?.id !== draftId) { error.value = '当前草稿没有已确认的精确生成产物'; return }
  glbController?.abort(); glbController = new AbortController()
  const generation = ++glbGeneration
  Object.assign(glbState, { status: 'loading', error: '', draftId, identity })
  try {
    const glb = await modelingApi.modelGlb(draftId, generated, glbController.signal)
    if (generation !== glbGeneration || identity !== generatedIdentity.value) return
    inspectGlb(new Uint8Array(glb.bytes))
    const manager = new THREE.LoadingManager()
    manager.setURLModifier(url => {
      if (!url.startsWith('blob:')) throw new Error('回传 GLB 引用了外部文件，拒绝加载')
      return url
    })
    const loaded = await new GLTFLoader(manager).parseAsync(glb.bytes, '')
    hideCollisionNodes(loaded.scene) // 碰撞占位体不渲染，GLB 本体与节点保留
    if (generation !== glbGeneration || identity !== generatedIdentity.value || !scene) { disposeObject(loaded.scene); return }
    const box = new THREE.Box3().setFromObject(loaded.scene)
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
    if (box.isEmpty() || ![size.x, size.y, size.z].every(Number.isFinite)) {
      disposeObject(loaded.scene); throw new Error('回传 GLB 没有有效网格范围，拒绝预览')
    }
    disposeGlbMixer(); disposeObject(glbGroup)
    glbGroup = new THREE.Group(); glbGroup.add(loaded.scene); scene.add(glbGroup)
    if (loaded.animations.length) {
      glbMixer = new THREE.AnimationMixer(loaded.scene)
      glbClips = loaded.animations; glbAnimationNames.value = loaded.animations.map(clip => clip.name)
      selectGlbAnimation(glbAnimationNames.value.includes('stand') ? 'stand' : glbAnimationNames.value[0])
    } else glbMixer = undefined
    const dist = Math.max(size.x, size.y, size.z) * 1.9 + 2
    if (camera) { camera.position.set(center.x + dist * 0.7, center.y + dist * 0.5, center.z + dist * 0.7); camera.lookAt(center) }
    Object.assign(glbState, { status: 'loaded', sha256: glb.sha256 ?? '', computedSha256: glb.computedSha256 ?? '',
      byteLength: glb.byteLength, error: '', draftId, identity })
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
    resizeObserver = new ResizeObserver(resize); resizeObserver.observe(viewport.value); resize()
    const loop = () => {
      frame = requestAnimationFrame(loop)
      const delta = clock.getDelta()
      if (previewSource.value === 'glb' && glbAnimationPlaying.value) glbMixer?.update(delta)
      renderer?.render(scene!, camera!)
    }
    loop()
  }
  window.addEventListener('beforeunload', beforeUnload)
  try {
    const identity = await editorIdentityRequest('GET')
    if (!identity.authenticated || !identity.userId) throw new Error('请先登录场景编辑器')
    if (closed) return
    journal = modelingWriteJournal(identity.userId)
    viewer.value = identity.role === 'viewer'
    journalWatchStops.push(watch(() => journal!.state.phase, value => { writePhase.value = value; operationDetail.value = journal!.state.detail }, { immediate: true, flush: 'sync' }))
    journalWatchStops.push(watch(() => journal!.state.detail, value => { operationDetail.value = value }, { immediate: true }))
    const [specData] = await Promise.all([modelingApi.specs(), listDrafts()])
    if (closed) return
    specs.value = specData; identityReady.value = true
    await openEntry()
    message.value = specData.blender.available ? `Blender 已接入：${specData.blender.version}。${specData.carlaImport.detail}` : `Blender 未接入：${specData.blender.detail ?? ''}`
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '建模服务未连接' }
})
function onPointerDown(event: PointerEvent) { dragging = true; lastX = event.clientX }
function onPointerMove(event: PointerEvent) {
  if (!dragging) return
  angle += (event.clientX - lastX) * 0.01; lastX = event.clientX
  if (previewSource.value === 'glb' && glbGroup) glbGroup.rotation.y = angle
  else rebuild()
}
onBeforeUnmount(() => {
  closed = true; selectionEpoch++; stopRead(); leaveGuard.dispose(); journal?.interrupt()
  downloadController?.abort()
  journalWatchStops.forEach(stop => stop())
  window.removeEventListener('beforeunload', beforeUnload); cancelAnimationFrame(frame); resizeObserver?.disconnect()
  clearGlb(); disposeObject(group); if (scene) disposeObject(scene); renderer?.dispose(); renderer?.domElement.remove()
})
</script>

<template>
  <main class="workbench">
    <header>
      <a href="/compose" @click.prevent="router.push('/compose')">〈 场景编辑</a>
      <h1>建模工作台</h1>
      <span class="status">{{ current ? `${current.name} · ${statusLabel}` : '未选择草稿' }}{{ dirty ? ' · 未保存' : '' }}</span>
      <span class="spacer" />
      <span class="engine">{{ nativeStatus }}</span>
    </header>
    <aside class="left">
      <h2>新建模型</h2>
      <p class="muted">自主制作无需外部许可证。新建草稿后可直接用参数制作，或打开 Blender 手工建模；不需要先上传 GLB。</p>
      <label>名称<input v-model="form.name" maxlength="80" :disabled="formLocked" /></label>
      <label>类型
        <select v-model="form.type" :disabled="formLocked || !!current">
          <option v-for="(spec, key) in specs?.types" :key="key" :value="key">{{ spec.label }}</option>
        </select>
      </label>
      <label>路线
        <select v-model="form.route" :disabled="formLocked || !!current">
          <option value="parametric">Web 参数化建模</option>
          <option value="blender">{{ BLENDER_START_COPY.route }}</option>
          <option value="ai">{{ AI_ROUTE_LABEL }}</option>
        </select>
      </label>
      <template v-if="form.route === 'ai'">
        <label>生成方式（provider）
          <select v-model="form.aiProvider" :disabled="formLocked">
            <option v-for="provider in AI_PROVIDERS" :key="provider.value" :value="provider.value">
              {{ provider.label }}{{ aiProviderConfigured(provider.value, specs) ? '' : ' · 未配置' }}
            </option>
          </select>
        </label>
        <p class="muted" :class="{ warn: !aiConfigured }">{{ aiNotice }}</p>
        <label>文字规格（描述要生成的模型）
          <textarea v-model="form.aiPrompt" rows="5" maxlength="1000" :disabled="formLocked"
            placeholder="例：一辆红色四门轿车，流线型车身，深色玻璃，银色轮毂，前后灯齐全" />
        </label>
        <p class="muted">结构化参数沿用右侧现有配置并一并提交：类型与尺寸{{ form.type === 'vehicle' ? '、轴距/轮距、动力学' : '' }}{{ form.type === 'person' ? '、骨骼动画（站立/行走/跑步）' : '' }}{{ form.type === 'traffic-light' ? '、灯头数量与灯面半径' : '' }}。文字规格与结构化参数冲突时以结构化参数和后端校验报告为准。</p>
      </template>
      <button v-if="current" :disabled="busy || writeLocked" @click="newDraft">准备新建模型</button>
      <button class="primary" :disabled="busy || writeLocked || !!current" @click="create">新建草稿</button>
      <h2>草稿与版本</h2>
      <button v-for="draft in drafts" :key="draft.id" class="draft"
        :class="{ active: current?.id === draft.id }" :disabled="busy || unknown" @click="select(draft)">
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
        <button :class="{ active: previewSource === 'glb' }" :disabled="!generatedIdentity || glbState.status === 'loading'"
          @click="glbState.status === 'loaded' ? showPreview('glb') : loadBackendGlb(current.id)">
          {{ glbState.status === 'loading' ? '正在加载回传 GLB…' : '后端回传 GLB' }}
        </button>
        <button :class="{ active: previewSource === 'procedural' }" @click="showPreview('procedural')">程序化预览</button>
        <template v-if="previewSource === 'glb' && glbAnimationNames.length">
          <label>原件动画<select aria-label="原件动画" :value="selectedGlbAnimation" @change="selectGlbAnimation(($event.target as HTMLSelectElement).value)">
            <option v-for="name in glbAnimationNames" :key="name" :value="name">{{ name }}</option>
          </select></label>
          <button @click="glbAnimationPlaying = !glbAnimationPlaying">{{ glbAnimationPlaying ? '暂停原件动画' : '播放原件动画' }}</button>
          <span>制作预览 · 非 CARLA 运行</span>
        </template>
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
      <template v-if="typeSpec && form.route !== 'blender'">
        <label v-for="(spec, key) in typeSpec.params" :key="key" class="param">
          <span>{{ spec.label }} <em>{{ params[key] }}{{ spec.unit }}</em></span>
          <input type="range" :min="spec.min" :max="spec.max" :step="spec.step"
            :value="params[key]" :disabled="formLocked"
            @input="params[key] = Number(($event.target as HTMLInputElement).value); rebuild()" />
          <input type="number" :min="spec.min" :max="spec.max" :step="spec.step"
            :value="params[key]" :disabled="formLocked"
            @change="params[key] = Number(($event.target as HTMLInputElement).value); rebuild()" />
        </label>
        <label v-if="typeSpec.color" class="param"><span>颜色</span>
          <input type="color" :value="params.color" :disabled="formLocked" @input="params.color = ($event.target as HTMLInputElement).value; rebuild()" />
        </label>
        <label v-if="typeSpec.animation" class="param"><span>动画</span>
          <select v-model="params.animation" :disabled="formLocked">
            <option value="stand">站立</option><option value="walk">行走</option><option value="run">跑步</option>
          </select>
        </label>
      </template>
      <section v-if="form.route === 'blender'" aria-label="原件实测几何">
        <p class="muted">几何在 Blender 原件中编辑，保存并提交校验后回读。此处显示实际交付物测量值。</p>
        <dl v-if="measuredGeometry && typeSpec">
          <template v-for="(value,key) in measuredGeometry" :key="key"><dt>{{ typeSpec.params[key]?.label ?? key }}</dt><dd>{{ value.toFixed(4) }} m</dd></template>
        </dl>
        <p v-else-if="current?.validation?.report?.dimensions" class="muted">外形尺寸：{{ current.validation.report.dimensions.map(v => v.toFixed(4)).join(' × ') }} m</p>
        <p v-else class="muted">尚无当前原件的有效测量结果；请在 Blender 完成制作并提交校验。</p>
      </section>
      <ModelingDynamicsPanel v-if="form.type === 'vehicle' && specs"
        :key="current?.id ?? 'new-model'"
        v-model="dynamics" :specs="specs.dynamics" :geometry="dynamicsGeometry"
        :editable="!formLocked" />
      <div class="row">
        <button :disabled="formLocked || !history.length" @click="undo">撤销</button>
        <button :disabled="formLocked || !future.length" @click="redo">重做</button>
        <button :disabled="formLocked || !editable || !dirty" @click="save">保存草稿</button>
        <button :disabled="busy || writeLocked || !current || dirty" @click="duplicate">复制变体</button>
      </div>
      <h2>建模与闭环</h2>
      <template v-if="form.route === 'blender'">
        <label class="param"><span>制作起点</span><select v-model="sourceDeclaration.mode" :disabled="formLocked">
          <option value="self-authored">从零自主制作</option><option value="external">导入已有模型继续制作</option>
        </select></label>
        <p v-if="sourceDeclaration.mode === 'self-authored'" class="muted">无需外部许可证。创建和保存表示确认模型由你自主制作，发布记录会绑定原件和制作声明。</p>
        <template v-else>
          <p class="muted">先记录已有模型来源，再在 Blender 导入原件、保留纹理和骨骼并完成工程化。发布时来源声明与实际 .blend 摘要一起冻结。</p>
          <label v-for="field in ([['author','原作者'],['origin','模型来源'],['licenseName','使用授权名称'],['licenseReference','使用授权依据'],['changes','制作变更说明']] as const)" :key="field[0]" class="param">
            <span>{{ field[1] }}</span><input v-model="externalSource[field[0]]" :aria-label="field[1]" :disabled="formLocked" maxlength="2048" />
          </label>
          <label class="muted"><input v-model="externalSource.licenseConfirmed" type="checkbox" :disabled="formLocked" />已核对该模型的使用授权</label>
        </template>
      </template>
      <button class="primary" :disabled="formLocked || !current" @click="openBlender(false)">{{ BLENDER_START_COPY.open }}</button>
      <p class="muted">无源文件时打开纯空白 .blend：没有车身、骨骼、轮位、灯位、碰撞占位或集合模板，只有平台插件和项目元数据，全部由你从 0 建。已有源文件时打开原文件，不覆盖。在 Blender 左侧 AWHIL建模 面板保存、提交校验。</p>
      <button :disabled="formLocked || !current" @click="openBlender(true)">{{ BLENDER_START_COPY.reference }}</button>
      <p class="muted">只有你主动点此按钮（或 Blender 面板按钮）才添加原引导骨架。辅助参考不是模型，也不是从0模板，提交校验和导出都会排除。</p>
      <button class="primary" :disabled="formLocked || !current" @click="submit">提交生成与校验</button>
      <template v-if="current?.job">
        <p class="muted">作业 {{ current.job.jobId }} · {{ current.job.status }} · 输入修订 {{ current.job.inputRevision }}</p>
        <p v-if="current.job.detail || current.job.error" class="muted">{{ current.job.detail || current.job.error }}</p>
        <button v-if="jobActive" :disabled="busy || writeLocked" @click="cancelJob">取消生成作业</button>
        <button v-if="jobActive" :disabled="busy || writeLocked" @click="openEntry">只读刷新作业状态</button>
      </template>
      <template v-if="unknown">
        <p class="muted warn">{{ operationDetail || '上次写入结果尚未确认，请只读核对；不会重新提交。' }}</p>
        <button :disabled="busy || writePhase !== 'unknown'" @click="reconcile">只读核对上次操作</button>
      </template>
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
      <p v-if="dirty" class="muted warn">本地修改尚未保存，旧生成产物和校验结果已失效；保存后重新提交生成。</p>
      <div v-if="current?.validation && !dirty" class="checks">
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
        <p v-if="current.generated && !dirty" class="source-row"><span>当前交付 SHA-256（签核绑定）</span><code>{{ current.generated.deliverySha256 }}</code></p>
        <p v-if="current.generated && !dirty" class="source-row"><span>资产包 SHA-256</span><code>{{ current.generated.packageSha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.sha256" class="source-row">
          <span>X-Model-Sha256（响应头）</span><code>{{ glbState.sha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.computedSha256" class="source-row">
          <span>GLB 本地复算 SHA-256</span><code>{{ glbState.computedSha256 }}</code></p>
        <p v-if="glbState.draftId === current.id && glbState.status === 'loaded' && !glbState.computedSha256" class="muted">
          当前浏览器环境不支持本地复算哈希，仅显示响应头 X-Model-Sha256。</p>
        <p v-if="glbState.draftId === current.id && glbState.status === 'failed'" class="muted warn">
          回传 GLB 加载失败：{{ glbState.error }}</p>
      </template>
      <label>签核备注<input v-model="reviewNote" maxlength="500" :disabled="busy || writeLocked" /></label>
      <div class="row">
        <button :disabled="busy || writeLocked || !exactPreview || current?.status !== 'ready_for_review'" @click="review('approved')">人工签核通过</button>
        <button :disabled="busy || writeLocked || !exactPreview || current?.status !== 'ready_for_review'" @click="review('rejected')">驳回</button>
      </div>
      <button :disabled="busy || writeLocked || !exactPreview || current?.status !== 'approved'" @click="publish">发布不可变版本</button>
      <button v-if="generatedIdentity" :disabled="busy || writeLocked" @click="downloadPackage">下载已核验资产包（.blend/GLB/FBX/清单/校验）</button>
      <a v-if="current?.assetRef" :href="`/assets?assetId=${encodeURIComponent(current.assetRef.assetId)}&version=${current.assetRef.version}`"
        @click.prevent="router.push({path:'/assets',query:{assetId:current!.assetRef!.assetId,version:current!.assetRef!.version}})">查看已登记资产 {{ current.assetRef.assetId }} v{{ current.assetRef.version }}</a>
      <a v-if="current?.assetRef" href="/compose" @click.prevent="router.push('/compose')">前往场景编辑，从参与者资产库选择模型并点放</a>
      <ModelingCarlaPanel v-if="contentReference" :reference="contentReference" :content="carlaContent"
        :loading="contentLoading" :error="contentError" :readonly="viewer" :blocked="contentMutationBlocked"
        :pending="busy" :unknown="unknown" @refresh="readCarlaContent" @build="startContent('build')"
        @verify="startContent('verify')" @cancel="cancelContent" />
      <p v-else class="muted">发布并独立登记到平台精确资产版本后，可核对 CARLA 内容包构建与原生验收条件。</p>
    </aside>
    <footer>
      <span v-if="error" class="error">{{ error }}</span><span v-else>{{ message }}</span>
    </footer>
  </main>
  <SceneLeaveDialog v-if="leavePrompt" :prompt="leavePrompt" :busy="busy" :unknown="unknown"
    :can-save="editable && !writeLocked" @choose="leaveGuard.choose" />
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
.preview-switch { position: absolute; top: 12px; left: 12px; right: 12px; display: flex; flex-wrap: wrap; justify-content: center; align-items: center; gap: 6px; z-index: 2; }
.preview-switch button, .preview-switch label { flex: 0 0 auto; white-space: nowrap; margin: 0; }
.preview-switch label { display: flex; align-items: center; gap: 6px; font-size: 12px; }
.preview-switch select { width: auto; margin: 0; padding: 6px; }
.preview-switch span { flex-basis: 100%; text-align: center; font-size: 11px; color: #94a3b8; pointer-events: none; }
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
