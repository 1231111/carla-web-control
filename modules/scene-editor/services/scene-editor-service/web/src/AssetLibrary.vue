<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import AssetPreview from './AssetPreview.vue'
import AssetFrameReview from './AssetFrameReview.vue'
import AssetQualityReview from './AssetQualityReview.vue'
import SourceModelLibrary from './SourceModelLibrary.vue'
import { sourceModels, type SourceModelCandidate } from './sourceModels'
import NativeAssetLibrary from './NativeAssetLibrary.vue'
import OpenScenarioVehicleFields, { type OpenScenarioVehicleDraft } from './OpenScenarioVehicleFields.vue'
import BlenderAssetDialog from './BlenderAssetDialog.vue'
import VehicleActorDialog from './VehicleActorDialog.vue'
import { modelCreationPath } from './modelCreation'
import VehicleDynamicsSelect from './VehicleDynamicsSelect.vue'
import VehicleDynamicsEditor from './VehicleDynamicsEditor.vue'
import { authoringWriteState, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite, operationState, sameAuthoringValue, writeBlocked, type AuthoringOperation } from './authoringWriteState'
import { readProductionLicense, type BlenderCandidate, type BlenderLicense } from './blenderAssets'
import { AssetFailure, assetDocument, assetKindLabels, effectLabels, getAssetVersion, loadAssetBytes, loadProductionBundle, physicsLabels,
  readAssetFile, readonlyKeys, retireAsset, saveAssetDocument, useActorAssets, validateAssetDocument,
  type ActorAssetDocument, type ActorAssetRecord, type ActorKind, type AssetPhysics, type AssetProductionBundle, type AssetProductionUpload } from './assetTypes'

type DraftDimensions = { lengthM: number | null; widthM: number | null; heightM: number | null }
type AssetDraft = Omit<ActorAssetDocument, 'dimensions' | 'collision' | 'openScenario'> & {
  dimensions: DraftDimensions
  openScenario?: OpenScenarioVehicleDraft
  collision: { shape: string; dimensions: DraftDimensions; center: { x: number | null; y: number | null; z: number | null }; meshSha256?: string | null }
}

const { assets, loading, error, status, load } = useActorAssets()
type BundleTarget = Pick<AssetProductionBundle,'sha256'|'previewSha256'|'fbxSha256'|'manifestSha256'|'profileSha256'|'sourceSha256'|'bytes'>
interface LibraryTarget { mode:'save'|'retire';document:ActorAssetDocument;bundle?:BundleTarget;frame?:ActorAssetRecord['frameDeclaration'] }
const assetWrite=authoringWriteState<LibraryTarget>('asset-library-write')
const assetWriteLocked=computed(()=>writeBlocked(assetWrite)),assetUnknown=computed(()=>operationState(assetWrite).unknown)
function bundleTarget(value:AssetProductionBundle|AssetProductionUpload):BundleTarget { return Object.fromEntries(['sha256','previewSha256','fbxSha256','manifestSha256','profileSha256','sourceSha256','bytes'].map(key=>[key,key==='bytes'&&value.bytes instanceof Uint8Array?value.bytes.length:value[key as keyof typeof value]])) as unknown as BundleTarget }
const selected = shallowRef<ActorAssetRecord | null>(null), kind = ref<ActorKind | ''>(''), search = ref(''), detailBusy = ref(false)
const origin = ref('native')
const filteredSources = computed(() => sourceModels.filter(source => (!kind.value || source.kind === kind.value)
  && `${source.name} ${source.author}`.toLowerCase().includes(search.value.toLowerCase())))
const frameReview=ref(false), qualityReview=ref(false)
const qualityBlocked=computed(()=>qualityReview.value&&(modalOperation.value.pending||modalOperation.value.unknown))
async function qualitySaved(row:ActorAssetRecord){qualityReview.value=false;modalOperation.value={pending:false,unknown:false};actionStatus.value='精确版本人工质量审核已保存并独立读回；原生蓝图及物理接入仍须正式验证';await load(kind.value);await choose(row.assetId,row.version)}
function closeQuality(){if(modalOperation.value.pending)return;qualityReview.value=false;modalOperation.value={pending:false,unknown:false}}
async function frameSaved(row:ActorAssetRecord){frameReview.value=false;actionStatus.value='坐标审核新版本已保存并独立读回，仍待引擎验证';await load(kind.value);await choose(row.assetId,row.version)}
const actionError = ref(''), actionStatus = ref(''), writing = ref(false), dialog = ref(false), confirmRetire = ref(false)
const draft = ref<AssetDraft | null>(null), expectedVersion = ref<number | undefined>(), rawFile = shallowRef<File | null>(null), fileBusy = ref(false)
const blenderDialog = ref(false), productionBundle = shallowRef<AssetProductionUpload | undefined>()
const sourceDialog = ref(false), sourceCandidateNote = ref('')
type ModelKind = 'vehicle' | 'pedestrian' | 'traffic-light'
const modelKinds: ModelKind[] = ['vehicle', 'pedestrian', 'traffic-light'], blenderKind = ref<ModelKind>()
function makeModel(kind: ModelKind) { if(assetWriteLocked.value||qualityBlocked.value || writing.value || modalOperation.value.pending || modalOperation.value.unknown || genericOperation.value.pending || genericOperation.value.unknown)return;void router.push(modelCreationPath(kind)) }
function processExistingModel() { if(assetWriteLocked.value||qualityBlocked.value || writing.value || modalOperation.value.pending || modalOperation.value.unknown || genericOperation.value.pending || genericOperation.value.unknown)return;blenderKind.value=undefined;blenderDialog.value=true }
const vehicleDialog = ref(false), vehicleVersion = shallowRef<ActorAssetRecord | undefined>()
const modalOperation=ref<AuthoringOperation>({pending:false,unknown:false}),genericOperation=ref<AuthoringOperation>({pending:false,unknown:false}),genericExitWarning=ref(false)
const routeExitTarget=ref<string|null>(null),router=useRouter();let allowRouteExit=false
function beforeUnload(event:BeforeUnloadEvent){if(writing.value||modalOperation.value.pending||modalOperation.value.unknown||genericOperation.value.pending||genericOperation.value.unknown||assetUnknown.value){event.preventDefault();event.returnValue=''}}
onBeforeRouteLeave(to=>{
  if(allowRouteExit){allowRouteExit=false;return true}
  if(writing.value||modalOperation.value.pending||genericOperation.value.pending){actionError.value='写入正在确认中，请等待原操作完成后再离开';return false}
  if(modalOperation.value.unknown||genericOperation.value.unknown||assetUnknown.value){routeExitTarget.value=to.fullPath;return false}
  return true
})
async function confirmRouteExit(){const target=routeExitTarget.value;if(!target)return;allowRouteExit=true;routeExitTarget.value=null;await router.push(target)}
function closeVehicle(){if(modalOperation.value.pending)return;vehicleDialog.value=false;vehicleVersion.value=undefined;modalOperation.value={pending:false,unknown:false}}
function closeFrame(){if(modalOperation.value.pending)return;frameReview.value=false;modalOperation.value={pending:false,unknown:false}}
const bundleDownloading = ref(false)
const licenseBusy = ref(false), licenseView = shallowRef<{ name: string; version: number; sha256: string; terms: BlenderLicense } | null>(null)
const licenseHost = ref<HTMLElement>(); let licensePreviousFocus: HTMLElement | null = null
const jsonInput = ref<HTMLInputElement>(), fileInput = ref<HTMLInputElement>(), jsonError = ref(''), newKey = ref('massKg')
const selectionId = ref(''), choiceVersion = ref<number>(), controller = new AbortController()
let detailController: AbortController | undefined, bundleController: AbortController | undefined, downloadUrl: string | undefined, selectionRevision = 0, editRevision = 0
const filtered = computed(() => assets.value.filter(a => (!kind.value || a.kind === kind.value) && `${a.name} ${a.assetId}`.toLowerCase().includes(search.value.toLowerCase())))
const latest = computed(() => assets.value.find(a => a.assetId === selected.value?.assetId))
const editable = computed(() => !!selected.value && latest.value?.status === 'active' && !writing.value && !assetWriteLocked.value && !detailBusy.value)
const productionLocked = computed(() => !!productionBundle.value || expectedVersion.value !== undefined && selected.value?.source.sha256 === draft.value?.source.sha256 && !!selected.value?.productionBundle)
const shapeLabels: Record<string, string> = { box: '长方体', capsule: '胶囊体', 'convex-hull': '凸包网格', mesh: '网格', none: '无碰撞体（仅路面标线）' }
const draftShapeLabels = computed(() => Object.fromEntries(Object.entries(shapeLabels).filter(([shape]) =>
  draft.value?.kind === 'road-marking' ? shape === 'none' : shape !== 'none')))
const draftParameters = computed(() => Object.keys(physicsLabels).filter(key => !draft.value?.physics.some(p => p.key === key)))
function failure(e: unknown) { return e instanceof AssetFailure ? e.message : '请求处理失败，请核对主平台状态后再操作' }
function resetSelection() { if(qualityBlocked.value)return;frameReview.value=false; qualityReview.value=false; detailController?.abort(); bundleController?.abort(); bundleDownloading.value = false; licenseBusy.value = false; licenseView.value = null; selectionRevision++; selected.value = null; selectionId.value = ''; choiceVersion.value = undefined; detailBusy.value = false }
async function refresh() { if(qualityBlocked.value)return;resetSelection(); await load(kind.value) }
watch(kind, () => { void refresh() })
watch(filtered, rows => { if (selectionId.value && !rows.some(a => a.assetId === selectionId.value)) resetSelection() })
watch(licenseView, async value => { if (value) { licensePreviousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null; await nextTick(); if (licenseView.value === value) licenseHost.value?.focus() } else if (licensePreviousFocus?.isConnected) licensePreviousFocus.focus() })
function licenseKeys(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const buttons = [...licenseHost.value!.querySelectorAll<HTMLButtonElement>('button')], first = buttons[0], last = buttons[buttons.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === licenseHost.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === licenseHost.value)) { event.preventDefault(); first?.focus() }
}
async function choose(id: string, version?: number) {
  if(qualityBlocked.value)return
  bundleController?.abort(); bundleDownloading.value = false; licenseBusy.value = false; licenseView.value = null
  detailController?.abort(); detailController = new AbortController(); const signal = AbortSignal.any([controller.signal, detailController.signal]), revision = ++selectionRevision
  selected.value = null; selectionId.value = id; detailBusy.value = true; actionError.value = ''
  try {
    const record = await getAssetVersion(id, version, signal)
    if (signal.aborted || revision !== selectionRevision) return
    selected.value = record; choiceVersion.value = record.version
  } catch (e) { if (!signal.aborted && revision === selectionRevision) actionError.value = failure(e) }
  finally { if (revision === selectionRevision) detailBusy.value = false }
}
async function downloadBundle() {
  const target = selected.value, revision = selectionRevision
  if (!target?.productionBundle?.available || bundleDownloading.value || licenseBusy.value) return
  bundleController?.abort(); bundleController = new AbortController(); const signal = AbortSignal.any([controller.signal, bundleController.signal])
  bundleDownloading.value = true; actionError.value = ''
  try {
    const bytes = await loadProductionBundle(target, signal)
    if (signal.aborted || revision !== selectionRevision || selected.value !== target) return
    if (downloadUrl) URL.revokeObjectURL(downloadUrl)
    downloadUrl = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }))
    const link = document.createElement('a'); link.href = downloadUrl; link.download = `${target.assetId}-v${target.version}-candidate.zip`; link.click()
    actionStatus.value = `第 ${target.version} 版制作包完整性已核验，已提交浏览器下载；不代表 CARLA 导入通过`
  } catch (e) { if (!signal.aborted && revision === selectionRevision && selected.value === target) actionError.value = failure(e) }
  finally { if (revision === selectionRevision) bundleDownloading.value = false }
}
async function showLicense() {
  const target = selected.value, revision = selectionRevision
  if (!target?.productionBundle?.available || bundleDownloading.value || licenseBusy.value) return
  bundleController?.abort(); bundleController = new AbortController(); const signal = AbortSignal.any([controller.signal, bundleController.signal])
  licenseBusy.value = true; actionError.value = ''; licenseView.value = null
  try {
    const terms = await readProductionLicense(target, signal)
    if (signal.aborted || revision !== selectionRevision || selected.value !== target) return
    licenseView.value = { name: target.name, version: target.version, sha256: target.productionBundle.sha256, terms }
  } catch (e) { if (!signal.aborted && revision === selectionRevision && selected.value === target) actionError.value = failure(e) }
  finally { if (revision === selectionRevision) licenseBusy.value = false }
}
function blank(): AssetDraft {
  const dimensions = () => ({ lengthM: null, widthM: null, heightM: null })
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: '', version: 1, kind: 'vehicle', name: '', blueprintId: '', dimensions: dimensions(),
    collision: { shape: '', dimensions: dimensions(), center: { x: null, y: null, z: null }, meshSha256: null },
    physics: readonlyKeys.map(key => ({ key, value: null, unit: '', source: '', effect: 'unavailable', reason: 'CARLA 运行时忽略写入，回读仍是蓝图原值' })),
    license: { name: '', reference: '' }, source: { fileName: '', sha256: '', origin: '', tool: null, toolVersion: null } }
}
function create() { if(qualityBlocked.value||assetWriteLocked.value)return;editRevision++; draft.value = blank(); expectedVersion.value = undefined; rawFile.value = null; productionBundle.value = undefined; jsonError.value = ''; sourceCandidateNote.value = ''; dialog.value = true }
function registerSource(candidate: SourceModelCandidate) {
  if (qualityBlocked.value || assetWriteLocked.value || writing.value || modalOperation.value.pending || modalOperation.value.unknown || genericOperation.value.pending || genericOperation.value.unknown) return
  origin.value = 'registered'; create(); draft.value = structuredClone(candidate.document) as AssetDraft; rawFile.value = candidate.file; sourceDialog.value = false; changeKind()
  sourceCandidateNote.value = `来源 GLB 与摘要已核对。源坐标包围盒投影至编辑器 X/Y/Z 为 ${candidate.report.editorAxisSize.x.toFixed(4)} × ${candidate.report.editorAxisSize.y.toFixed(4)} × ${candidate.report.editorAxisSize.z.toFixed(4)} 源单位；单位、正向及物理尺度尚待审核，未自动填入米制尺寸或碰撞。请确认尺寸、碰撞与真实目标蓝图；车辆还须完成精确动力学绑定及审核。`
}
function createVehicle(asset?: ActorAssetRecord) { if(qualityBlocked.value||assetWriteLocked.value)return; vehicleVersion.value = asset; vehicleDialog.value = true }
async function vehicleSaved(asset: ActorAssetRecord) {
  vehicleDialog.value = false; vehicleVersion.value = undefined
  actionStatus.value = asset.dynamicsProfile ? `车辆「${asset.name}」第 ${asset.version} 版及动力学引用已保存并独立读回。请在资产详情完成坐标审核；审核通过的精确版本才能添加到场景。`
    : `车辆「${asset.name}」第 ${asset.version} 版已登记为待接入资产并独立读回。尚无动力学档案；完成精确原生资产与动力学绑定及审核前不能正式运行。`
  await load(kind.value); await choose(asset.assetId, asset.version)
}
function registerCandidate(candidate: BlenderCandidate) { if(assetWriteLocked.value)return;origin.value = 'registered'; create(); draft.value = structuredClone(candidate.document); rawFile.value = candidate.file; productionBundle.value = candidate.bundle; blenderDialog.value = false }
async function newVersion() {
  if(qualityBlocked.value||assetWriteLocked.value)return
  const target = selected.value, selection = selectionRevision
  if (!target) return
  if (target.kind === 'vehicle') { createVehicle(target); return }
  writing.value = true; actionError.value = ''
  try {
    const current = await getAssetVersion(target.assetId, undefined, controller.signal)
    if (controller.signal.aborted || selectionRevision !== selection || selected.value !== target) return
    if (current.status !== 'active') throw new AssetFailure('资产已退役，不能再登记新版本')
    editRevision++; draft.value = structuredClone(assetDocument(target)); draft.value.version = current.version + 1
    expectedVersion.value = current.version; rawFile.value = null; productionBundle.value = undefined; jsonError.value = ''; dialog.value = true
  } catch (e) { if (!controller.signal.aborted && selectionRevision === selection && selected.value === target) actionError.value = failure(e) } finally { writing.value = false }
}
function changeKind() {
  if (draft.value?.kind !== 'vehicle' && draft.value) delete draft.value.dynamicsProfile
  if (draft.value?.kind === 'road-marking' && draft.value) { draft.value.blueprintId = ''; draft.value.collision.shape = 'none'; draft.value.collision.meshSha256 = null }
  if (draft.value?.kind !== 'road-marking' && draft.value?.collision.shape === 'none' && draft.value) draft.value.collision.shape = 'box'
  if (draft.value?.kind === 'vehicle') for (const key of readonlyKeys) if (!draft.value.physics.some(p => p.key === key)) draft.value.physics.push({ key, value: null, unit: '', source: '', effect: 'unavailable', reason: 'CARLA 运行时忽略写入，回读仍是蓝图原值' })
}
function addPhysics() {
  if (!draft.value || !draftParameters.value.includes(newKey.value)) return
  draft.value.physics.push({ key: newKey.value, value: null, unit: '', source: '', effect: 'unavailable', reason: '' })
}
function changeEffect(p: AssetPhysics) { if (p.effect === 'unavailable') p.value = null }
async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''
  if (!file || !draft.value) return
  const revision = ++editRevision; rawFile.value = null; productionBundle.value = undefined; fileBusy.value = true; jsonError.value = ''
  try {
    const inspected = await readAssetFile(file)
    if (!dialog.value || revision !== editRevision) return
    rawFile.value = file; draft.value.source.fileName = file.name; draft.value.source.sha256 = inspected.sha256
  } catch (e) { if (revision === editRevision) jsonError.value = failure(e) }
  finally { if (revision === editRevision) fileBusy.value = false }
}
async function importJson(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''
  if (!file || !draft.value) return
  const revision = ++editRevision; jsonError.value = ''; fileBusy.value = true
  try {
    if (file.size > 1024 * 1024) throw new AssetFailure('资产登记文档不能超过 1 MiB')
    let value: unknown
    try { value = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())) }
    catch { throw new AssetFailure('登记文档不是有效的 UTF-8 JSON') }
    const document = validateAssetDocument(value)
    if (!dialog.value || revision !== editRevision) return
    if (expectedVersion.value !== undefined && document.assetId !== draft.value.assetId) throw new AssetFailure('新版本不能更换资产编号')
    if (document.version !== (expectedVersion.value ?? 0) + 1) throw new AssetFailure('登记文档版本与本次新建或更新操作不一致')
    draft.value = document; rawFile.value = null; productionBundle.value = undefined
  } catch (e) { if (revision === editRevision) jsonError.value = failure(e) }
  finally { if (revision === editRevision) fileBusy.value = false }
}
function closeDialog(confirmed=false) { if (writing.value||genericOperation.value.pending) return;if((genericOperation.value.unknown||assetUnknown.value)&&!confirmed){genericExitWarning.value=true;return} editRevision++; dialog.value = false; rawFile.value = null; productionBundle.value = undefined; fileBusy.value = false;genericExitWarning.value=false;genericOperation.value={pending:false,unknown:false} }
async function save() {
  if (writing.value || assetWriteLocked.value || genericOperation.value.pending || genericOperation.value.unknown || fileBusy.value || !draft.value) return
  jsonError.value = ''; writing.value = true
  let generation:number|undefined
  try {
    const document = validateAssetDocument(draft.value)
    if (document.kind === 'vehicle' && ['vehicle.tesla.model3','vehicle.nissan.patrol'].includes(document.blueprintId ?? '') && !document.dynamicsProfile) throw new AssetFailure('请先为车辆选择或设计动力学档案，再保存车辆资产')
    let bundle:AssetProductionUpload|AssetProductionBundle|undefined=productionBundle.value,frame:ActorAssetRecord['frameDeclaration']
    if(expectedVersion.value!==undefined){
      const previous=await getAssetVersion(document.assetId,expectedVersion.value,controller.signal)
      if(controller.signal.aborted)return
      if(!rawFile.value&&(previous.source.sha256!==document.source.sha256||previous.source.fileName!==document.source.fileName))throw new AssetFailure('更换来源原件必须重新上传并核验')
      if(previous.source.sha256===document.source.sha256){bundle??=previous.productionBundle;frame=previous.frameDeclaration}
    }
    if(controller.signal.aborted)return
    generation=beginAuthoringWrite(assetWrite,{mode:'save',document,...(bundle?{bundle:bundleTarget(bundle)}:{}),...(frame?{frame}:{})})
    const back = await saveAssetDocument(document, rawFile.value, expectedVersion.value, controller.signal, productionBundle.value)
    if(!finishAuthoringWrite(assetWrite,generation,'confirmed')||controller.signal.aborted)return
    dialog.value = false; editRevision++; rawFile.value = null; productionBundle.value = undefined
    actionStatus.value = `资产「${back.name}」第 ${back.version} 版已保存并独立读回，未声称引擎导入成功`
    await load(kind.value); await choose(back.assetId, back.version)
  } catch (e) { if(generation!==undefined)finishAuthoringWrite(assetWrite,generation,e instanceof AssetFailure&&!e.outcomeUnknown?'rejected':'unknown',failure(e));jsonError.value = failure(e) } finally { writing.value = false }
}
async function retire() {
  if(qualityBlocked.value||assetWriteLocked.value)return
  const target = selected.value
  if (!target || writing.value) return
  writing.value = true; actionError.value = ''
  let generation:number|undefined
  try {
    generation=beginAuthoringWrite(assetWrite,{mode:'retire',document:assetDocument(target),...(target.productionBundle?{bundle:bundleTarget(target.productionBundle)}:{}),...(target.frameDeclaration?{frame:target.frameDeclaration}:{})})
    const back = await retireAsset(target, controller.signal)
    if(!finishAuthoringWrite(assetWrite,generation,'confirmed')||controller.signal.aborted)return
    confirmRetire.value = false; actionStatus.value = '资产已退役并读回确认，历史版本和原件保留'
    await load(kind.value); await choose(back.assetId, back.version)
  } catch (e) { if(generation!==undefined)finishAuthoringWrite(assetWrite,generation,e instanceof AssetFailure&&!e.outcomeUnknown?'rejected':'unknown',failure(e));actionError.value = failure(e) } finally { writing.value = false }
}
async function reconcileAssetWrite(){
  if(assetWrite.phase!=='unknown'||writing.value)return
  const target=assetWrite.target!,generation=beginAuthoringCheck(assetWrite);writing.value=true
  try{
    const row=await getAssetVersion(target.document.assetId,target.document.version,controller.signal)
    if(!sameAuthoringValue(assetDocument(row),target.document))throw new AssetFailure('精确资产文档与原目标不一致')
    if(target.bundle? !row.productionBundle||!sameAuthoringValue(bundleTarget(row.productionBundle),target.bundle):!!row.productionBundle)throw new AssetFailure('精确资产制作包与原目标不一致')
    if(target.mode==='save'&&target.frame&&!sameAuthoringValue(row.frameDeclaration,target.frame))throw new AssetFailure('精确版本坐标声明与原目标不一致')
    if(target.mode==='retire'){
      const latest=await getAssetVersion(target.document.assetId,undefined,controller.signal)
      if(row.status!=='retired'||latest.status!=='retired'||latest.version!==target.document.version||!sameAuthoringValue(assetDocument(latest),target.document)||!sameAuthoringValue(row.frameDeclaration,target.frame))throw new AssetFailure('退役状态、最新版本或坐标声明与原目标不符')
    }else{await loadAssetBytes(row,controller.signal);if(target.bundle)await loadProductionBundle(row,controller.signal)}
    if(controller.signal.aborted)return
    if(finishAuthoringCheck(assetWrite,generation,true,'精确版本与原目标已独立核对')){dialog.value=false;confirmRetire.value=false;actionStatus.value=target.mode==='retire'?'原退役精确版本已只读确认':'原登记文档、GLB及完整制作包已只读确认';await load(kind.value);await choose(row.assetId,row.version)}
  }catch(e){finishAuthoringCheck(assetWrite,generation,false,failure(e)+'；未找到不表示未执行，未知锁保留')}
  finally{writing.value=false}
}
function safeLicenseLink(value: string) { try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null } catch { return null } }
onMounted(async () => {
  window.addEventListener('beforeunload',beforeUnload)
  const query = new URLSearchParams(window.location.search), filter = query.get('kind'), entry = query.get('create'), make = query.get('make')
  if (['registered', 'native', 'source-model'].includes(query.get('source') ?? '')) origin.value = query.get('source')!
  if (query.has('assetId') || query.has('version')) {
    origin.value = 'registered'
    const id = query.get('assetId'), version = query.get('version')
    if (query.getAll('assetId').length !== 1 || query.getAll('version').length !== 1 || !id || !/^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(id)
      || !version || !/^[1-9]\d*$/.test(version) || !Number.isSafeInteger(Number(version)) || entry || make) {
      actionError.value = '资产链接必须提供唯一有效的资产编号与精确版本；未自动打开其他资产'
      await load(); return
    }
    await load()
    if (!controller.signal.aborted) await choose(id, Number(version))
    return
  }
  void load()
  if (filter && Object.prototype.hasOwnProperty.call(assetKindLabels, filter)) kind.value = filter as ActorKind
  if (make && modelKinds.includes(make as ModelKind)) makeModel(make as ModelKind)
  else if (entry === 'vehicle') makeModel('vehicle')
  else if (entry && Object.prototype.hasOwnProperty.call(assetKindLabels, entry)) { create(); draft.value!.kind = entry as ActorKind; changeKind() }
})
onBeforeUnmount(() => { interruptAuthoringWrite(assetWrite);window.removeEventListener('beforeunload',beforeUnload);controller.abort(); detailController?.abort(); bundleController?.abort(); if (downloadUrl) URL.revokeObjectURL(downloadUrl); editRevision++ })
</script>

<template>
  <main class="library">
    <section v-if="assetUnknown || assetWrite.phase==='blocked'" class="library-write floating" role="status"><b>{{ assetUnknown?'资产操作结果未知':'资产操作暂不可用' }}</b><p>{{ assetWrite.detail }}</p><template v-if="assetWrite.target"><p>{{ assetWrite.target.mode==='retire'?'退役':'登记' }}原目标：{{ assetWrite.target.document.assetId }} · 第 {{ assetWrite.target.document.version }} 版。只能只读核对，禁止重发。</p><details><summary>查看原提交目标</summary><pre>{{ JSON.stringify(assetWrite.target,null,2) }}</pre></details><button @click="reconcileAssetWrite" :disabled="writing">只读核对原资产操作</button></template></section>
    <div v-if="routeExitTarget" class="scrim transaction-exit"><section class="confirm floating" role="dialog" aria-modal="true" aria-label="未决写入离开确认"><h2>仍有写入结果未知</h2><p>离开不会确认成功或失败。本次提交目标保留在当前页面会话，重新打开同一目标后只读核对；禁止重发原操作。</p><p>硬刷新或关闭标签会结束本页面内存登记，新建操作若没有可靠编号仍需人工核对平台。</p><footer><button @click="routeExitTarget=null">继续核对</button><button @click="confirmRouteExit">确认离开并保留未决记录</button></footer></section></div>
    <header class="top floating"><a href="/">〈 场景编辑</a><span class="divider"/><h1>参与者资产库</h1><span class="sub">制作原件 · 原生引用 · 来源素材</span><nav><a href="/tools">开源工具</a><a href="/compose">场景编排</a><button @click="refresh" :disabled="loading || writing || qualityBlocked">重新读取</button><button @click="sourceDialog = true" :disabled="writing || assetWriteLocked || qualityBlocked">模型来源</button><span class="model-actions" aria-label="三类模型制作"><button v-for="modelKind in modelKinds" :key="modelKind" @click="makeModel(modelKind)" :disabled="writing || assetWriteLocked || modalOperation.pending || modalOperation.unknown || genericOperation.pending || genericOperation.unknown">{{ assetKindLabels[modelKind] }}模型制作</button></span><button @click="create()" :disabled="writing || assetWriteLocked || qualityBlocked">登记已有模型资料</button><button @click="processExistingModel" :disabled="writing || assetWriteLocked || qualityBlocked">处理已审核的已有模型</button><button @click="createVehicle()" :disabled="writing || assetWriteLocked || qualityBlocked">导入已有车辆模型</button></nav></header>
    <section class="filters floating"><label>分类<select v-model="kind"><option value="">全部分类</option><option v-for="(label,id) in assetKindLabels" :key="id" :value="id">{{ label }}</option></select></label><label>来源<select v-model="origin" aria-label="资产库来源" :disabled="writing||assetWriteLocked||qualityBlocked"><option value="registered">已登记制作原件</option><option value="native">当前 CARLA 原生资源</option><option value="source-model">模型来源素材</option></select></label><label>检索<input v-model="search" placeholder="名称或资源标识"/></label><span>{{ origin==='registered'?status:origin==='native'?'按当前引擎读取原生精确引用':'候选素材，须明确登记和审核' }}</span></section>
    <section v-if="origin==='native'" class="origin-content floating"><NativeAssetLibrary :kind="kind" :query="search" :disabled="writing||assetWriteLocked||qualityBlocked||modalOperation.pending||modalOperation.unknown||genericOperation.pending||genericOperation.unknown"/></section>
    <section v-else-if="origin==='source-model'" class="origin-content source-origin floating" aria-label="模型来源素材列表"><h2>模型来源素材</h2><p>这里提供真实原件和许可资料；用于登记后仍须审核坐标、质量与引擎资格。</p><table><thead><tr><th>素材名称</th><th>分类</th><th>作者 / 许可</th></tr></thead><tbody><tr v-for="source in filteredSources" :key="source.id"><td>{{ source.name }}</td><td>{{ assetKindLabels[source.kind] }}</td><td>{{ source.author }} · {{ source.license }}</td></tr></tbody></table><p v-if="!filteredSources.length">没有匹配的来源素材。</p><button @click="sourceDialog=true" :disabled="writing||assetWriteLocked||qualityBlocked">查看素材原件与登记步骤</button></section>
    <section v-else class="content">
      <aside class="asset-list floating" aria-label="资产列表"><p v-if="error" class="error" role="alert">{{ error }}</p><div v-else-if="!loading && !filtered.length" class="empty"><p>{{ assets.length ? '没有符合条件的资产' : '平台尚无已登记资产。先查看真实模型来源，再确认资料并登记。' }}</p><button v-if="!assets.length" @click="sourceDialog = true" :disabled="writing || assetWriteLocked || qualityBlocked">查看车 / 人 / 灯模型</button></div><button v-for="asset in filtered" :key="asset.assetId" class="asset-row" :class="{active:selectionId===asset.assetId}" @click="choose(asset.assetId)" :disabled="writing || assetWriteLocked"><span>{{ assetKindLabels[asset.kind] }}</span><strong>{{ asset.name }}</strong><small>第 {{ asset.version }} 版 · {{ asset.license.name }}</small><em>{{ asset.status === 'retired' ? '已退役' : asset.available ? '原件已核验' : '原件不可用' }}</em></button></aside>
      <section class="details floating"><p v-if="detailBusy" class="empty" role="status">正在读取所选版本，旧预览已清空…</p><div v-else-if="selected" class="detail-body">
        <header class="detail-head"><div><h2>{{ selected.name }}</h2><p>{{ assetKindLabels[selected.kind] }} · {{ selected.status === 'retired' ? '已退役' : '登记资料，待引擎验证' }}</p></div><label>版本<select v-model.number="choiceVersion" @change="choose(selected.assetId, choiceVersion)" :disabled="writing || assetWriteLocked"><option v-for="n in selected.versionNumbers" :key="n" :value="n">第 {{ n }} 版</option></select></label><button @click="newVersion" :disabled="!editable">登记新版本</button><button @click="frameReview=true" :disabled="!editable||selected.version!==latest?.version">坐标审核</button><button @click="qualityReview=true" :disabled="!editable || !selected.placementReady || !selected.qualityContextSha256">人工质量审核</button><button class="danger" @click="confirmRetire = true" :disabled="!editable || selected.version !== latest?.version">退役资产</button></header>
        <div class="detail-main"><AssetPreview :asset="selected"/><section class="metadata"><dl><dt>资产编号</dt><dd>{{ selected.assetId }}</dd><dt>蓝图标识（待引擎核验）</dt><dd>{{ selected.blueprintId ?? '未映射设计候选（不能正式运行）' }}</dd><dt>几何尺寸</dt><dd>{{ selected.dimensions.lengthM }} × {{ selected.dimensions.widthM }} × {{ selected.dimensions.heightM }} 米</dd><dt>碰撞体制作声明</dt><dd>{{ shapeLabels[selected.collision.shape] }} · {{ selected.collision.dimensions.lengthM }} × {{ selected.collision.dimensions.widthM }} × {{ selected.collision.dimensions.heightM }} 米</dd><dt>许可证</dt><dd><a v-if="safeLicenseLink(selected.license.reference)" :href="safeLicenseLink(selected.license.reference)!" target="_blank" rel="noreferrer">{{ selected.license.name }}</a><span v-else>{{ selected.license.name }}</span><small>{{ selected.license.reference }}</small></dd><dt>源文件与来源</dt><dd>{{ selected.source.fileName }}<small>{{ selected.source.origin }}</small></dd><dt>文件摘要</dt><dd class="hash">{{ selected.source.sha256 }}</dd></dl><p class="warning">原件可读仅表示制作文件完整，不代表蓝图存在、碰撞体或物理参数已在 CARLA 生效。</p><p class="warning" v-if="!selected.available">当前原件未通过核验或已退役，不能作为可用资产添加到场景。</p></section></div>
        <section class="bundle-details"><h3>审核与接入状态</h3><p class="note">人工质量：{{ selected.qualityReview ? selected.qualityReview.decision==='approved'?'本版本已批准':'本版本已拒绝':'本版本待人工审核' }}。原生模型、碰撞与物理：未完成正式接入验证。未审核或无原生精确绑定的资产不能正式运行。</p><p v-if="selected.qualityReview" class="hash">审核回执 {{ selected.qualityReview.sha256 }}</p></section><section v-if="selected.productionBundle" class="bundle-details"><div><h3>制作包与完整许可记录</h3><span :class="selected.productionBundle.available ? 'bundle-ready' : 'warning'">{{ selected.productionBundle.available ? '当前版本制作包可读取，下载时重新核验' : '制作包不可用' }}</span><button @click="showLicense" :disabled="writing || bundleDownloading || licenseBusy || !selected.productionBundle.available">{{ licenseBusy ? '许可核验中…' : '许可与署名' }}</button><button @click="downloadBundle" :disabled="writing || bundleDownloading || licenseBusy || !selected.productionBundle.available">{{ bundleDownloading ? '整包核验中…' : '下载制作包' }}</button></div><p class="hash">{{ selected.productionBundle.sha256 }}</p><p v-if="!selected.productionBundle.available" class="error">{{ selected.productionBundle.availabilityError || '制作包缺失或尚未核验，不能下载' }}</p><p class="note">包含 FBX、GLB、清单与报告；完整版权、署名及变更说明见制作包。仅为制作候选，仍待 CARLA 导入核验。</p></section>
        <section v-if="selected.kind === 'vehicle'" class="physics"><h3>车辆动力学档案</h3><VehicleDynamicsSelect :blueprint-id="selected.blueprintId ?? ''" :model-value="selected.dynamicsProfile" disabled/><p class="note">场景实例继承此资产精确版本的动力学。修改设计请创建车辆新版本，已保存历史不变。</p></section>
        <section class="physics"><h3>物理参数与生效边界</h3><div v-for="p in selected.physics" :key="p.key" class="parameter"><b>{{ physicsLabels[p.key] }}</b><span>{{ p.value === null || p.value === undefined ? '未接入' : `${p.value} ${p.unit}` }}</span><span>{{ effectLabels[p.effect] }}</span><small>来源：{{ p.source }}<template v-if="p.reason">；{{ p.reason }}</template></small></div><p v-if="!selected.physics.length" class="note">此资产未登记物理参数。</p></section>
      </div><p v-else class="empty">选择资产，核对版本、来源和真实原件预览。</p></section>
    </section>
    <footer class="foot" role="status">{{ actionStatus || '资产登记与模型预览不代表已导入 CARLA。四项轮胎与悬架参数保持只读或未接入。' }}</footer>
    <p v-if="actionError" class="toast error" role="alert">{{ actionError }}<button @click="actionError = ''" aria-label="关闭提示">×</button></p>
    <div v-if="licenseView" class="scrim" @keydown.esc="licenseView = null"><section ref="licenseHost" class="dialog floating license-dialog" tabindex="-1" @keydown="licenseKeys" role="dialog" aria-modal="true" aria-labelledby="license-title"><header><div><h2 id="license-title">许可与署名 · 第 {{ licenseView.version }} 版</h2><p>{{ licenseView.name }} · 来自当前版本完整制作包，已核验包与各成员摘要。</p></div><button @click="licenseView = null" aria-label="关闭许可与署名">×</button></header><div class="form"><dl class="license-terms"><dt>许可证</dt><dd>{{ licenseView.terms.name }}</dd><dt>许可原文</dt><dd>{{ licenseView.terms.reference }}</dd><dt>作者与署名</dt><dd>{{ licenseView.terms.author || '未在制作许可中提供' }}</dd><dt>原始来源</dt><dd>{{ licenseView.terms.origin || '未在制作许可中提供' }}</dd><dt>变更说明</dt><dd>{{ licenseView.terms.changes || '未在制作许可中提供' }}</dd><dt>版权声明（原文）</dt><dd>{{ licenseView.terms.copyright || '未在制作许可中提供' }}</dd><dt>使用限制（原文）</dt><dd><p v-for="(item,index) in licenseView.terms.restrictions" :key="index">{{ item }}</p><span v-if="!licenseView.terms.restrictions?.length">未在制作许可中提供</span></dd><dt>版本制作包摘要</dt><dd class="hash">{{ licenseView.sha256 }}</dd></dl></div><footer><span>完整保留原文，不翻译、截断或改写许可条款；CARLA 导入仍待核验。</span><button @click="licenseView = null">关闭</button></footer></section></div>
    <SourceModelLibrary v-if="sourceDialog" @close="sourceDialog = false" @register="registerSource"/>
    <BlenderAssetDialog v-if="blenderDialog" :initial-kind="blenderKind" @close="blenderDialog = false" @register="registerCandidate" @create-model="makeModel"/>
    <AssetQualityReview v-if="qualityReview && selected" :asset="selected" @close="closeQuality" @saved="qualitySaved" @operation-state="modalOperation=$event"/>
    <AssetFrameReview v-if="frameReview && selected" :asset="selected" @close="closeFrame" @saved="frameSaved" @operation-state="modalOperation=$event"/>
    <div v-if="dialog" class="scrim" @keydown.esc="closeDialog()"><section class="dialog floating" role="dialog" aria-modal="true" aria-labelledby="asset-dialog-title"><header><div><h2 id="asset-dialog-title">{{ expectedVersion === undefined ? '登记资产' : '登记新版本' }}</h2><p>{{ productionBundle ? '真实制作候选已核验。请补中文名称、资产编号和蓝图标识；候选包随版本保存并独立读回。' : '填写已核验资料。先保存原件，再登记文档并独立读回。' }}</p></div><button @click="closeDialog()" :disabled="writing" aria-label="关闭登记弹窗">×</button></header>
      <div class="form" v-if="draft"><p v-if="sourceCandidateNote" class="warning" role="status">{{ sourceCandidateNote }}</p><div class="section-title"><b>资产与实际原件</b><button @click="jsonInput?.click()" :disabled="writing || assetWriteLocked || fileBusy">导入登记文档</button><input ref="jsonInput" type="file" accept=".json,application/json" hidden @change="importJson"/></div><div class="two"><label>中文名称<input v-model="draft.name" :disabled="writing || assetWriteLocked" maxlength="128"/></label><label>分类<select v-model="draft.kind" @change="changeKind" :disabled="writing || assetWriteLocked || productionLocked"><option v-for="(label,id) in assetKindLabels" :key="id" :value="id">{{ label }}</option></select></label><label>资产编号<input v-model="draft.assetId" :readonly="expectedVersion !== undefined" :disabled="writing || assetWriteLocked"/></label><label>版本<input :value="draft.version" readonly/></label><label class="full">蓝图标识<input v-model="draft.blueprintId" :disabled="writing || assetWriteLocked" placeholder="来自实际 CARLA 蓝图库，不能凭空填写"/></label></div>
        <div class="file-row"><button @click="fileInput?.click()" :disabled="writing || assetWriteLocked || fileBusy">{{ fileBusy ? '原件校验中…' : '选择 GLB 原件' }}</button><span>{{ rawFile?.name || (expectedVersion !== undefined ? '不更换文件时复用已核验的上一版原件' : '必须选择实际原件') }}</span><input ref="fileInput" type="file" accept=".glb,model/gltf-binary" hidden @change="selectFile"/></div><p class="hash note">{{ draft.source.sha256 || '选中文件后计算摘要，不手填伪造值' }}</p>
        <p v-if="productionLocked" class="note">制作证据绑定的类型、几何、碰撞与许可为只读。来源保留原始链接；完整作者、变更、版权与限制见版本制作包及“许可与署名”。蓝图仍待引擎核验。</p>
        <fieldset class="candidate-data" :disabled="productionLocked">
        <div class="section-title"><b>来源与许可</b></div><div class="two"><label class="full">源文件来源<input v-model="draft.source.origin" :disabled="writing || assetWriteLocked" placeholder="可核验的项目地址或来源记录"/></label><label>许可证名称<input v-model="draft.license.name" :disabled="writing || assetWriteLocked"/></label><label>许可证原文或出处<input v-model="draft.license.reference" :disabled="writing || assetWriteLocked"/></label><label>制作工具（可选）<input v-model="draft.source.tool" :disabled="writing || assetWriteLocked" @change="draft.source.tool ||= null"/></label><label>工具版本（可选）<input v-model="draft.source.toolVersion" :disabled="writing || assetWriteLocked" @change="draft.source.toolVersion ||= null"/></label></div>
        <div class="section-title"><b>已核验几何尺寸（米）</b></div><div class="triple"><label>长<input v-model.number="draft.dimensions.lengthM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>宽<input v-model.number="draft.dimensions.widthM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>高<input v-model.number="draft.dimensions.heightM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label></div><div class="section-title"><b>碰撞体制作声明</b><select v-model="draft.collision.shape" @change="!['convex-hull','mesh'].includes(draft.collision.shape) && (draft.collision.meshSha256 = null)" :disabled="writing || assetWriteLocked"><option disabled value="">选择已核验形状</option><option v-for="(label,key) in draftShapeLabels" :key="key" :value="key">{{ label }}</option></select></div><div class="triple"><label>长<input v-model.number="draft.collision.dimensions.lengthM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>宽<input v-model.number="draft.collision.dimensions.widthM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>高<input v-model.number="draft.collision.dimensions.heightM" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>局部中心 X<input v-model.number="draft.collision.center.x" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>局部中心 Y<input v-model.number="draft.collision.center.y" type="number" step="any" :disabled="writing || assetWriteLocked"/></label><label>局部中心 Z<input v-model.number="draft.collision.center.z" type="number" step="any" :disabled="writing || assetWriteLocked"/></label></div><label v-if="['convex-hull','mesh'].includes(draft.collision.shape)" class="stack">碰撞网格摘要<input v-model="draft.collision.meshSha256" :disabled="writing || assetWriteLocked"/></label>
        </fieldset>
        <section v-if="draft.kind === 'vehicle'"><div class="section-title"><b>车辆动力学设计</b></div><VehicleDynamicsEditor :blueprint-id="draft.blueprintId ?? ''" v-model="draft.dynamicsProfile" :disabled="writing || assetWriteLocked" @operation-state="genericOperation=$event"/></section>
        <div class="section-title"><b>物理参数</b><div><select v-model="newKey" :disabled="writing || assetWriteLocked"><option v-for="key in draftParameters" :key="key" :value="key">{{ physicsLabels[key] }}</option></select><button @click="addPhysics" :disabled="writing || assetWriteLocked || !draftParameters.length">添加参数</button></div></div><p class="note">四项轮胎与悬架参数仅能登记只读或未接入信息。字段登记不会向引擎写值。</p><fieldset v-for="(p,i) in draft.physics" :key="p.key"><legend>{{ physicsLabels[p.key] }}</legend><div class="two"><label>生效方式<select v-model="p.effect" @change="changeEffect(p)" :disabled="writing || assetWriteLocked"><option v-for="(label,id) in effectLabels" :key="id" :value="id" :disabled="readonlyKeys.includes(p.key) && !['read-only','unavailable'].includes(id) || p.key==='wheelbaseM' && id==='runtime'">{{ label }}</option></select></label><label>数值<input v-model.number="p.value" type="number" step="any" :disabled="writing || assetWriteLocked || p.effect==='unavailable'" :placeholder="p.effect==='unavailable' ? '未接入不填数值' : '填写有来源的数值'"/></label><label>单位<input v-model="p.unit" :disabled="writing || assetWriteLocked"/></label><label>来源<input v-model="p.source" :disabled="writing || assetWriteLocked"/></label><label class="full">原因说明<input v-model="p.reason" :disabled="writing || assetWriteLocked"/></label></div><button v-if="!readonlyKeys.includes(p.key) || draft.kind !== 'vehicle'" @click="draft.physics.splice(i,1)" :disabled="writing || assetWriteLocked">移除此参数</button></fieldset><OpenScenarioVehicleFields v-if="draft.kind==='vehicle'" v-model="draft.openScenario" :disabled="writing || assetWriteLocked || fileBusy"/><p v-if="jsonError" class="error" role="alert">{{ jsonError }}</p></div>
      <section v-if="genericExitWarning" role="alert" class="note"><p>仍有资产或动力学写入结果未知。退出保留本会话未决目标，重新打开不会解除锁。</p><button @click="genericExitWarning=false">继续核对</button><button @click="closeDialog(true)">确认退出并保留未决记录</button></section><footer><span>历史版本不会覆盖。失败或结果未知时禁止自动重发。</span><button @click="closeDialog()" :disabled="writing">取消</button><button class="primary" @click="save" :disabled="writing || assetWriteLocked || genericOperation.pending || genericOperation.unknown || fileBusy">{{ writing ? '保存与读回中…' : '保存并读回核验' }}</button></footer></section></div>
    <VehicleActorDialog v-if="vehicleDialog" :asset="vehicleVersion" @create-model="makeModel('vehicle')" @close="closeVehicle" @saved="vehicleSaved" @operation-state="modalOperation=$event"/>
    <div v-if="confirmRetire && selected" class="scrim"><section class="confirm floating" role="dialog" aria-modal="true" aria-labelledby="retire-title"><h2 id="retire-title">退役「{{ selected.name }}」</h2><p>平台会重新检查当前场景和全部历史版本引用。存在引用时拒绝退役；成功后保留历史资料与原件。</p><p v-if="actionError" class="error">{{ actionError }}</p><footer><button @click="confirmRetire = false" :disabled="writing">取消</button><button class="danger" @click="retire" :disabled="writing || assetWriteLocked">{{ writing ? '核对中…' : '确认退役' }}</button></footer></section></div>
  </main>
</template>

<style scoped>
.transaction-exit{z-index:100!important}
.library{position:fixed;inset:0;overflow:hidden;background:#0b1520;color:#edf5f7;font-family:"Microsoft YaHei",system-ui,sans-serif}.floating{background:#111f2bef;backdrop-filter:blur(18px);border-radius:12px;box-shadow:0 14px 45px #0004}button{font:inherit;font-size:12px;color:#d7e8ee;background:#28404f;border:0;border-radius:6px;padding:8px 12px;cursor:pointer}button:hover{background:#35566a}button:disabled{opacity:.45;cursor:not-allowed}.primary{background:#2677b7;color:white}.danger{color:#ffc5b7;background:#552e2c}input,select{font:inherit;font-size:12px;min-width:0;border:1px solid #3d5666;border-radius:6px;background:#1e3342;color:#e9f2f5;padding:7px 9px;box-sizing:border-box}input[readonly]{color:#92a9b6;background:#182a36}.top{position:absolute;top:18px;left:20px;right:20px;min-height:56px;display:flex;align-items:center;gap:14px;padding:0 18px;box-sizing:border-box}.top a{color:#a9c0ce;text-decoration:none;font-size:13px}.divider{border-left:1px solid #46606f;height:20px}h1{font-size:18px;margin:0}.sub{font-size:12px;color:#8da8b6}nav{margin-left:auto;display:flex;gap:8px}.filters{position:absolute;left:20px;right:20px;top:88px;display:flex;align-items:center;gap:20px;padding:12px 16px;font-size:12px;color:#b9cbd5;box-sizing:border-box}.filters label{display:flex;align-items:center;gap:8px}.filters select{min-width:110px}.filters input{width:230px}.filters>span{margin-left:auto;color:#86a5b5}.content{position:absolute;top:158px;bottom:62px;left:20px;right:20px;display:grid;grid-template-columns:280px minmax(0,1fr);gap:14px}.asset-list{overflow:auto;padding:9px}.asset-row{width:100%;display:grid;grid-template-columns:50px minmax(0,1fr);text-align:left;gap:4px 9px;padding:12px;border-bottom:1px dashed #2c414e;background:transparent;border-radius:6px}.asset-row:hover,.asset-row.active{background:#20394a}.asset-row>span{grid-row:1/4;color:#77b9df;font-size:11px}.asset-row strong{font-size:13px;overflow-wrap:anywhere}.asset-row small{font-size:11px;color:#9bb0ba}.asset-row em{font-style:normal;font-size:10px;color:#7fc89f}.empty{padding:45px 20px;color:#8da5b2;text-align:center;font-size:13px}.error{color:#ffc6bb;font-size:12px;line-height:1.8;overflow-wrap:anywhere}.details{overflow:auto}.detail-body{padding:18px}.detail-head{display:flex;align-items:center;gap:12px;margin-bottom:16px;flex-wrap:wrap}.detail-head>div{margin-right:auto}.detail-head h2{margin:0;font-size:18px}.detail-head p{margin:6px 0 0;color:#91a8b5;font-size:12px}.detail-head label{font-size:12px;display:flex;align-items:center;gap:8px}.detail-main{display:grid;grid-template-columns:minmax(280px,1fr) 290px;gap:18px}.metadata dl{margin:0;font-size:12px;line-height:1.65}.metadata dt{color:#839eac;margin-top:10px}.metadata dt:first-child{margin-top:0}.metadata dd{margin:0;color:#e1ebee;overflow-wrap:anywhere}.metadata dd small{display:block;color:#8fa7b5;font-size:11px}.metadata a{color:#89c4e4}.hash{font-family:ui-monospace;font-size:10px;overflow-wrap:anywhere}.warning{font-size:11px;color:#e4b789;line-height:1.7}.bundle-details{border-top:1px dashed #35515e;margin-top:16px;padding-top:14px}.bundle-details>div{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.bundle-details h3{font-size:13px;margin:0}.bundle-details span{font-size:11px}.bundle-details button:first-of-type{margin-left:auto}.license-terms{font-size:12px;line-height:1.8;margin:0}.license-terms dt{color:#86a6b6;border-top:1px dashed #35515e;padding-top:12px;margin-top:12px}.license-terms dt:first-child{border:0;margin:0;padding:0}.license-terms dd{margin:5px 0 0;overflow-wrap:anywhere;white-space:pre-wrap}.license-terms dd p{margin:0 0 10px}.license-dialog{width:760px}.bundle-ready{color:#7fc89f}.physics{border-top:1px dashed #35515e;margin-top:20px;padding-top:16px}.physics h3{font-size:13px;margin:0 0 12px}.parameter{display:grid;grid-template-columns:150px 1fr 100px;gap:8px;border-bottom:1px dashed #29404d;padding:9px 0;font-size:12px}.parameter b{font-weight:500}.parameter small{grid-column:1/-1;color:#8fa7b5;line-height:1.7}.foot{position:absolute;bottom:18px;left:20px;right:20px;color:#91aab8;font-size:11px}.toast{position:absolute;top:145px;left:35%;right:24px;background:#502925f5;border-radius:8px;padding:10px 15px;z-index:30}.toast button{float:right;background:transparent}.scrim{position:absolute;inset:0;background:#07111d99;display:flex;align-items:center;justify-content:center;z-index:40}.dialog{width:780px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column}.dialog>header{padding:20px 24px 14px;display:flex;justify-content:space-between;gap:16px}.dialog h2,.confirm h2{font-size:18px;margin:0}.dialog header p{color:#8fa7b5;font-size:12px;margin:8px 0 0}.dialog>header>button{font-size:20px;background:transparent;padding:0 4px;align-self:flex-start}.form{overflow:auto;padding:0 24px 18px}.section-title{display:flex;align-items:center;justify-content:space-between;margin:16px 0 12px;padding-top:16px;border-top:1px dashed #385360;font-size:13px;gap:12px}.section-title:first-child{border-top:0;margin-top:0}.section-title>div{display:flex;gap:7px}.section-title button{background:transparent;color:#87bada;padding:4px 0}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px 24px}.two label,.triple label{display:flex;flex-direction:column;gap:6px;color:#a8becb;font-size:11px}.two input,.two select{width:100%}.full{grid-column:1/-1}.triple{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px}.triple input{width:100%}.file-row{display:flex;align-items:center;gap:12px;margin-top:14px}.file-row span{font-size:11px;color:#8fa7b5;overflow-wrap:anywhere}.note{font-size:11px;color:#8fa7b5;line-height:1.8}.candidate-data{display:contents}.stack{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#a8becb;margin-top:12px}fieldset{border:1px dashed #385360;border-radius:7px;margin:12px 0;padding:12px}legend{font-size:12px;color:#b6cbd6;padding:0 7px}fieldset>button{font-size:10px;background:transparent;color:#bf9c8e;padding:9px 0 0}.dialog>footer{display:flex;align-items:center;gap:10px;padding:14px 24px 20px;border-top:1px dashed #385360}.dialog footer span{margin-right:auto;font-size:10px;color:#8fa7b5;max-width:50%;line-height:1.7}.confirm{width:400px;max-width:calc(100vw - 48px);padding:24px}.confirm p{font-size:12px;line-height:1.9;color:#a5bbc8}.confirm footer{display:flex;justify-content:flex-end;gap:10px;margin-top:20px}
@media(max-width:1100px){.detail-main{grid-template-columns:1fr}.metadata dl{display:grid;grid-template-columns:95px minmax(0,1fr);gap:8px}.metadata dt{margin:0}.content{grid-template-columns:240px minmax(0,1fr)}}@media(max-width:720px){.library{overflow:auto}.top{position:relative;left:auto;right:auto;top:auto;margin:12px;padding:12px;flex-wrap:wrap}.top .sub{display:none}.top nav{margin-left:auto}.filters{position:relative;left:auto;right:auto;top:auto;margin:0 12px 12px;flex-wrap:wrap;gap:10px}.filters input{width:180px}.filters>span{width:100%;margin:0}.content{position:relative;inset:auto;display:flex;flex-direction:column;margin:0 12px;gap:12px}.asset-list{max-height:230px}.details{min-height:160px;overflow:visible}.detail-main{display:flex;flex-direction:column}.detail-main :deep(.preview-frame){height:340px;min-height:340px}.detail-head{gap:8px}.detail-head>div{width:100%}.detail-head button{padding:7px 9px}.foot{position:relative;inset:auto;margin:16px 12px;line-height:1.8}.parameter{grid-template-columns:1fr 1fr}.parameter>span:last-of-type{grid-column:1/-1}.toast{position:fixed;top:auto;bottom:12px;left:12px;right:12px}.scrim{position:fixed}.dialog{max-height:calc(100vh - 32px)}.dialog>header,.form{padding-left:16px;padding-right:16px}.two{grid-template-columns:1fr;gap:12px}.two .full{grid-column:auto}.triple{gap:8px}.section-title{align-items:flex-start;flex-wrap:wrap}.dialog>footer{padding:12px 16px;flex-wrap:wrap}.dialog footer span{max-width:none;width:100%}}
</style>
<style scoped>.origin-content{position:absolute;left:24px;right:24px;top:174px;bottom:45px;overflow:auto;min-height:0;border-radius:12px}.source-origin{padding:20px;color:#dbeafe;font-size:12px;line-height:1.8}.source-origin h2{font-size:16px;margin:0}.source-origin table{width:100%;border-collapse:collapse;text-align:left;margin:16px 0}.source-origin th,.source-origin td{padding:10px;border-bottom:1px solid #294253}.source-origin p{color:#9eb6c9}@media(max-width:1450px) and (min-width:721px){.origin-content{top:194px}}@media(min-width:721px) and (max-width:1100px){.filters{gap:10px}.filters input{width:180px}.filters>span{display:none}}@media(max-width:720px){.origin-content{position:relative;inset:auto;margin:0 12px;overflow:visible}}</style>
<style scoped>
.library-write{position:absolute;z-index:60;bottom:18px;left:310px;right:22px;max-height:34vh;overflow:auto;padding:14px 18px;border:1px solid #846b3d;font-size:12px;line-height:1.7}.library-write p{margin:6px 0;overflow-wrap:anywhere}.library-write pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:10px}.library-write button{margin-top:8px}@media(max-width:720px){.library-write{position:fixed;left:12px;right:12px;bottom:12px;max-height:35vh}}
</style>
<style scoped>
.top{gap:12px}.top h1,.detail-head h2{overflow-wrap:anywhere}.top nav{align-items:center;gap:7px;flex-wrap:wrap}.top nav a{white-space:nowrap}.model-actions{display:flex;gap:4px;padding:3px;border:1px solid #365364;border-radius:8px}.model-actions button{padding:7px 9px;font-size:11px}.asset-list,.details,.detail-body,.metadata{min-width:0}.foot{overflow-wrap:anywhere}@media(min-width:721px) and (max-width:1450px){.top{flex-wrap:wrap;min-height:92px;padding-top:10px;padding-bottom:10px}.top nav{width:100%;margin-left:0}.filters{top:124px}.content{top:194px}.sub{margin-left:auto}}@media(max-width:720px){.top nav{margin-left:0;width:100%;gap:8px}.top nav a{padding:6px 0}.model-actions{flex:1 1 100%;justify-content:stretch}.model-actions button{flex:1}.filters{box-sizing:border-box}.filters label{max-width:100%;min-width:0}.filters input{width:min(230px,50vw)}.detail-head label{flex:1}.detail-head h2{font-size:17px}.foot{line-height:1.8}.bundle-details>div{gap:8px}}@media(max-width:640px){.top{gap:10px}.top h1{font-size:17px}.top .divider{display:none}.model-actions{flex-wrap:wrap}.model-actions button{flex:1 1 110px}.metadata dl{grid-template-columns:75px minmax(0,1fr)}.detail-head>button{flex:1 1 110px}.detail-main :deep(.preview-frame){height:280px;min-height:280px}.dialog footer span{max-width:100%}}
</style>
