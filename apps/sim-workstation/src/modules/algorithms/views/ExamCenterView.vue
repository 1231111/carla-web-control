<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { examSceneReference, checkExamSceneSource, type ExamSceneReference } from '../models/examSceneReference'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { examApi, type ExamArchiveManifest, type ExamArchivePage, type SceneExecutionReadiness } from '../api/exam'
import ExamArchiveReplay from '../../simulation/components/ExamArchiveReplay.vue'
import { checkedSelection, cloudConstraints, cloudPolicyVersions, cloudVehicleRoutes, fourVehicleIds, officialFourDocument, evidenceGaps, examVerdictSummary, taskSafetySummary, makeObservationFault, checkedEventGraceFrames, examLabels, examTypes, makeRegistration, makePerceptionRegion, perceptionCategories, officialDocument, officialSceneFileLimit, parseOfficialDocument, checkedNativeExamCatalog, type OfficialDocumentImport, type NativeExamAssetCatalog, type ExamAlgorithm, type ExamRun, type ExamTask, type ExamType, type InputDefinition, type SelectedInput } from '../models/exam'
const props = withDefaults(defineProps<{ objectCenter?: boolean }>(), { objectCenter: false })
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())
const busy = ref(false), error = ref(''), notice = ref('')
const pageRoute = useRoute(), sceneEntryError = ref(''), sceneEntryNotice = ref(''), sceneCatalogReady = ref(false)
const authoredSceneIds = ref<string[]>([]), incomingScene = shallowRef<ExamSceneReference | null>(null)
const metricCatalog = ref<Record<string, Record<string, { unit: string; operator: string }>>>({})
const catalog = ref<InputDefinition[]>([]), algorithms = ref<ExamAlgorithm[]>([]), tasks = ref<ExamTask[]>([])
const scenarios = ref<Array<{ id: string; name: string }>>([]), versions = ref<Array<{ id: string; version: string }>>([])
const registerOpen = ref(false), selected = reactive<Record<string, { enabled: boolean; frequencyHz: number; required: boolean }>>({})
const form = reactive({ name: '', type: 'perception' as ExamType, implementationVersion: '', policyVersion: '', transport: 'process', command: '[]', target: '', image: '', caFile: '', certFile: '', keyFile: '', tokenFile: '', deviceId: '', deviceConfigurationHash: '', mappingVersion: '', timeoutMs: 50, cpuCores: 1, memoryMb: 512, outputMode: 'objects' })
const visibleInputs = computed(() => catalog.value.filter(row => row.applicableTypes.includes(form.type) || row.isGroundTruth))
const picks = computed<SelectedInput[]>(() => Object.entries(selected).filter(([, value]) => value.enabled).map(([inputId, value]) => ({ inputId, frequencyHz: value.frequencyHz, required: value.required })))
watch(() => form.type, kind => {
  form.policyVersion = ''
  Object.keys(selected).forEach(key => { selected[key]!.enabled = false })
  form.outputMode = ({ perception: 'objects', localization: 'pose', planning: 'trajectory', control: 'control', end_to_end: 'control', cloud_control: 'commands' })[kind]
})
async function action(work: () => Promise<void>, isCurrent: () => boolean = () => true) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await work() } catch (cause) { if (isCurrent()) error.value = cause instanceof Error ? cause.message : String(cause) } finally { busy.value = false }
}
let directoryMode = props.objectCenter
async function refresh() {
  const objectMode = props.objectCenter
  await action(async () => {
    directoryMode = objectMode
    const result = await Promise.allSettled(objectMode
      ? [examApi.catalog(controller.signal), examApi.algorithms(controller.signal)]
      : [examApi.catalog(controller.signal), examApi.algorithms(controller.signal), examApi.tasks(controller.signal), examApi.scenarios(controller.signal), examApi.metrics(controller.signal), examApi.officialScenes(controller.signal)])
    if (!objectMode) Object.keys(officialVersions).forEach(key => delete officialVersions[key])
    const failures: string[] = []
    for (const [i, item] of result.entries()) {
      if (item.status === 'rejected') { failures.push(item.reason instanceof Error ? item.reason.message : String(item.reason)); continue }
      if (i === 0) {
        catalog.value = (item.value as { inputs: InputDefinition[] }).inputs
        for (const row of catalog.value) selected[row.inputId] ??= { enabled: false, frequencyHz: Math.min(20, row.frequencyHz), required: true }
      } else if (i === 1) { const value = item.value as ExamAlgorithm[] | { algorithms: ExamAlgorithm[] }; algorithms.value = Array.isArray(value) ? value : value.algorithms }
      else if (i === 2) { const value = item.value as ExamTask[] | { tasks: ExamTask[] }; tasks.value = Array.isArray(value) ? value : value.tasks }
      else if (i === 3) { scenarios.value = (item.value as { scenarios: Array<{ id: string; name: string }> }).scenarios; authoredSceneIds.value = scenarios.value.map(row => row.id) }
      else if (i === 4) metricCatalog.value = (item.value as { metrics: Record<string, Record<string, { unit: string; operator: string }>> }).metrics
      else { for (const row of (item.value as { scenarios: Array<{ id: string; name: string; versionId: string }> }).scenarios) { officialVersions[row.id] = { id: row.versionId, version: '官方不可变版本' }; if (!scenarios.value.some(item => item.id === row.id)) scenarios.value.push(row) } }
    }
    if (failures.length) error.value = [...new Set(failures)].join('；')
    if (!objectMode) {
      sceneCatalogReady.value = result[3]?.status === 'fulfilled' && result[5]?.status === 'fulfilled'
      applySceneEntry()
    }
  })
}
watch([() => props.objectCenter, busy], ([objectMode, inProgress]) => {
  if (!inProgress && objectMode !== directoryMode) void refresh()
})
async function register() { await action(async () => {
  const value = await examApi.register(makeRegistration(form, picks.value, catalog.value), controller.signal)
  algorithms.value.push(value); registerOpen.value = false; notice.value = '对象版本已注册。请执行固定帧体检；注册不代表真实 Run 验收。'
}) }
async function check(item: ExamAlgorithm) { await action(async () => {
  const next = await examApi.check(item.id, controller.signal)
  algorithms.value = algorithms.value.map(row => row.id === next.id ? next : row)
  notice.value = next.state === 'ready' ? '固定帧体检通过，可绑定任务。实际 CARLA 与硬件证据待正式运行。' : '体检未通过：' + (next.check?.reason || next.check?.code || next.state)
}) }
const nativeCatalog = ref<NativeExamAssetCatalog | null>(null), nativeSource = computed(() => nativeCatalog.value?.source ?? null)
const officialName = ref(''), officialBlueprint = ref(''), officialSpawn = ref(-1)
const officialVehicles = computed(() => nativeCatalog.value?.assets.filter(row => row.kind === 'vehicle' && row.sourceKind === 'blueprint') ?? [])
const officialSelectedAsset = computed(() => officialVehicles.value.find(row => row.blueprintId === officialBlueprint.value))
const officialFileInput = ref<HTMLInputElement | null>(null), officialFileName = ref(''), officialFileReading = ref(false), officialFileError = ref('')
const importedOfficial = ref<OfficialDocumentImport | null>(null)
const importedTestedVehicleIds = ref(['', '', '', ''])
const importedVehicleChoices = computed(() => {
  const actors = importedOfficial.value?.document.actors
  return Array.isArray(actors) ? actors.filter((row): row is Record<string, unknown> => !!row && typeof row === 'object' && !Array.isArray(row))
    .filter(row => row.kind === 'vehicle' && typeof row.id === 'string').map(row => ({ id: row.id as string, role: row.role })) : []
})
let officialReadGeneration = 0, officialReader: FileReader | null = null
function invalidateOfficialRead() {
  officialReadGeneration += 1
  const reader = officialReader; officialReader = null
  if (reader?.readyState === FileReader.LOADING) reader.abort()
  officialFileReading.value = false; importedOfficial.value = null; importedTestedVehicleIds.value = ['', '', '', '']
}
onBeforeUnmount(invalidateOfficialRead)
function clearOfficialImport() {
  if (busy.value) return
  invalidateOfficialRead(); officialFileName.value = ''; officialFileError.value = ''
  if (officialFileInput.value) officialFileInput.value.value = ''
}
function rejectBusyOfficialSelection() {
  if (!busy.value) return false
  if (officialFileInput.value) officialFileInput.value.value = ''
  officialFileError.value = '操作进行中，本次文件选择或取消已过期，文件选择框已清空；原导入快照保持，请完成后重新选择或显式清空导入。'
  return true
}
function cancelOfficialImport() {
  if (rejectBusyOfficialSelection()) return
  invalidateOfficialRead(); officialFileError.value = '文件选择已取消，请重新选择或清空导入；未使用简化配置替代。'
}
function importOfficialFile(event: Event) {
  if (rejectBusyOfficialSelection()) return
  invalidateOfficialRead(); officialFileError.value = ''
  const file = (event.target as HTMLInputElement).files?.[0]
  officialFileName.value = file?.name || ''
  if (!file) { cancelOfficialImport(); return }
  if (!/\.json$/i.test(file.name)) { officialFileError.value = '请选择 .json 场景文档'; return }
  if (file.size > officialSceneFileLimit) { officialFileError.value = '场景 JSON 文件不能超过 4 MiB'; return }
  const generation = officialReadGeneration, reader = new FileReader()
  officialReader = reader; officialFileReading.value = true
  const current = () => generation === officialReadGeneration && !controller.signal.aborted
  reader.onload = () => {
    if (!current()) return
    officialReader = null; officialFileReading.value = false
    try {
      if (typeof reader.result !== 'string') throw new Error('场景文件读取结果无效')
      importedOfficial.value = parseOfficialDocument(reader.result)
    } catch (cause) { officialFileError.value = cause instanceof Error ? cause.message : String(cause) }
  }
  reader.onerror = reader.onabort = () => {
    if (!current()) return
    officialReader = null; officialFileReading.value = false; importedOfficial.value = null
    officialFileError.value = '场景文件读取失败或已取消，请重新选择或清空导入。'
  }
  try { reader.readAsText(file) } catch {
    officialReader = null; officialFileReading.value = false; officialFileError.value = '场景文件无法读取，请重新选择。'
  }
}
const officialImportProblem = computed(() => {
  if (officialFileError.value) return officialFileError.value
  if (!importedOfficial.value) return ''
  if (nativeSource.value && importedOfficial.value.mapName !== nativeSource.value.mapName) return `导入地图 ${importedOfficial.value.mapName} 与当前原生地图 ${nativeSource.value.mapName} 不符；请核对原件并重新选择，不会替换地图或模型。`
  if (mode.value === 'cloud-four') {
    const ids = importedTestedVehicleIds.value
    if (ids.some(id => !id) || new Set(ids).size !== 4 || ids.some(id => !importedVehicleChoices.value.some(row => row.id === id))) return '请从导入文档中显式选择四辆互不重复的被测车辆；保留原车辆编号，不自动猜测或改名。'
    if (importedVehicleChoices.value.some(row => row.role === 'ego' && !ids.includes(row.id))) return '四车被测清单必须包含场景主车。'
  }
  return ''
})
const officialPublishReady = computed(() => {
  if (busy.value || !nativeCatalog.value || !nativeSource.value || officialFileReading.value || officialImportProblem.value) return false
  if (importedOfficial.value) return true
  if (officialFileName.value) return false
  return !!officialName.value.trim() && !!officialSelectedAsset.value && (mode.value === 'cloud-four' ? fourSpawns.value.every(index => index >= 0) : officialSpawn.value >= 0)
})
const fourSpawns = ref([-1, -1, -1, -1]), cloudPriority = ref([...fourVehicleIds])
const zones = ref<Array<{ id: string; polygon: Array<{ x: number; y: number; z: number }> }>>([])
const activeFourVehicleIds = ref([...fourVehicleIds])
const perVehicleRoutes = ref(fourVehicleIds.map(vehicleId => ({ vehicleId, waypoints: [{ x: '' as number | string, y: '' as number | string, z: '' as number | string }, { x: '' as number | string, y: '' as number | string, z: '' as number | string }] })))
const officialVersions = reactive<Record<string, { id: string; version: string }>>({})
const officialPlans = reactive<Record<string, { scenarioId: string; versionId: string; testedVehicleIds?: string[] }>>({})
const officialPlanLoading = ref(false), officialPlanError = ref('')
let officialPlanGeneration = 0

function fourRouteRows(ids: string[], existing = perVehicleRoutes.value) {
  const prior = new Map(existing.map(row => [row.vehicleId, row]))
  return ids.map(vehicleId => {
    const row = prior.get(vehicleId)
    return row ? { vehicleId, waypoints: row.waypoints.map(point => ({ ...point })) } :
      { vehicleId, waypoints: [{ x: '' as number | string, y: '' as number | string, z: '' as number | string }, { x: '' as number | string, y: '' as number | string, z: '' as number | string }] }
  })
}

function setActiveFourVehicleIds(ids: string[]) {
  if (ids.length !== 4 || new Set(ids).size !== 4 || ids.some(id => !id.trim())) throw new Error('官方四车计划缺少四个唯一的被测车辆编号')
  activeFourVehicleIds.value = [...ids]
  const prior = new Set(cloudPriority.value)
  cloudPriority.value = [...cloudPriority.value.filter(id => ids.includes(id)), ...ids.filter(id => !prior.has(id))]
  perVehicleRoutes.value = fourRouteRows(ids)
}

function resetActiveFourVehicleIds() {
  setActiveFourVehicleIds([...fourVehicleIds])
}

function officialPlanKey(scenarioId: string, versionId: string) { return scenarioId + ':' + versionId }

function readOfficialTestedVehicleIds(value: unknown): string[] | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const plan = (value as { plan?: unknown }).plan
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) return undefined
  const schema = (plan as { schemaVersion?: unknown }).schemaVersion
  if (schema !== 'aw-hil.official-four-vut-plan/1' && schema !== 'aw-hil.official-four-vut-plan/2') return undefined
  const ids = (plan as { testedVehicleIds?: unknown }).testedVehicleIds
  if (!Array.isArray(ids) || ids.length !== 4 || ids.some(id => typeof id !== 'string' || !id.trim()) || new Set(ids).size !== 4) throw new Error('官方四车计划的被测车辆清单无效，拒绝猜测或替换车辆编号')
  const document = (plan as { document?: { actors?: Array<{ id?: string; kind?: string; role?: string }> } }).document
  if (!Array.isArray(document?.actors) || ids.some(id => !document.actors!.some(actor => actor.id === id && actor.kind === 'vehicle')) || document.actors.some(actor => actor.role === 'ego' && !ids.includes(actor.id))) throw new Error('官方四车清单与精确文档车辆身份不符')
  return [...ids]
}

async function loadOfficialPlan(sceneId: string, sceneVersionId: string) {
  const generation = ++officialPlanGeneration
  officialPlanLoading.value = true; officialPlanError.value = ''
  const current = () => generation === officialPlanGeneration && sceneId === scenarioId.value && sceneVersionId === versionId.value && !controller.signal.aborted
  try {
    const record = await examApi.officialScene(sceneId, sceneVersionId, controller.signal)
    if (!current()) return
    if (record.id !== sceneId || record.scenarioId !== sceneId || record.versionId !== sceneVersionId) throw new Error('官方场景历史回执身份不符')
    const testedVehicleIds = readOfficialTestedVehicleIds(record)
    officialPlans[officialPlanKey(sceneId, sceneVersionId)] = { scenarioId: sceneId, versionId: sceneVersionId, ...(testedVehicleIds ? { testedVehicleIds } : {}) }
    if (testedVehicleIds) setActiveFourVehicleIds(testedVehicleIds)
    else resetActiveFourVehicleIds()
  } catch (cause) {
    if (current()) { officialPlanError.value = cause instanceof Error ? cause.message : String(cause); error.value = officialPlanError.value }
  } finally { if (current()) officialPlanLoading.value = false }
}
async function loadNativeSource() { await action(async () => {
  nativeCatalog.value = null; officialBlueprint.value = ''; officialSpawn.value = -1; fourSpawns.value = [-1, -1, -1, -1]
  officialPlanGeneration += 1; officialPlanLoading.value = false; officialPlanError.value = ''
  Object.keys(officialPlans).forEach(key => delete officialPlans[key]); resetActiveFourVehicleIds()
  nativeCatalog.value = checkedNativeExamCatalog(await examApi.nativeAssets(controller.signal))
  const rows = await examApi.officialScenes(controller.signal)
  for (const row of rows.scenarios) { officialVersions[row.id] = { id: row.versionId, version: '官方不可变版本' }; if (!scenarios.value.some(item => item.id === row.id)) scenarios.value.push(row) }
}) }
async function publishOfficial() { await action(async () => {
  if (officialFileReading.value) throw new Error('场景文件仍在读取，不能发布')
  if (officialImportProblem.value) throw new Error(officialImportProblem.value)
  const catalog = nativeCatalog.value, source = nativeSource.value, spawn = source?.spawnPoints?.find(row => row.index === officialSpawn.value)?.poseENU
  if (!source || !catalog) throw new Error('请读取当前服务端原生资产目录，服务端发布时仍将重新核验')
  if (officialFileName.value && !importedOfficial.value) throw new Error('导入文档尚未有效读取，请重新选择或清空导入')
  if (!importedOfficial.value && mode.value !== 'cloud-four' && !spawn) throw new Error('请选择当前原生地图出生点')
  const four = !importedOfficial.value && mode.value === 'cloud-four' ? officialFourDocument(source, officialName.value, officialBlueprint.value, fourSpawns.value, routePoints.value, frameCount.value / 20, catalog) : null
  const document = importedOfficial.value?.document || four?.document || officialDocument(source, officialName.value, officialBlueprint.value, spawn!, routePoints.value, frameCount.value / 20, catalog)
  const testedVehicleIds = four?.testedVehicleIds || (importedOfficial.value && mode.value === 'cloud-four' ? [...importedTestedVehicleIds.value] : undefined)
  const row = await examApi.publishOfficial(document, controller.signal, testedVehicleIds)
  officialPlans[officialPlanKey(row.id, row.versionId)] = { scenarioId: row.id, versionId: row.versionId, ...(testedVehicleIds ? { testedVehicleIds: [...testedVehicleIds] } : {}) }
  officialVersions[row.id] = { id: row.versionId, version: '官方不可变版本' }; scenarios.value.push(row); scenarioId.value = row.id
  await Promise.resolve(); versionId.value = row.versionId; notice.value = '官方资产场景已发布并绑定原生来源摘要，尚未完成正式 Run。'
}) }
const scenarioId = ref(''), versionId = ref(''), mode = ref('single'), algorithmIds = ref<string[]>([]), frameCount = ref(100), targetSpeed = ref(5), seed = ref(1)
const supportAlgorithmIds = ref<string[]>([])
watch(mode, () => {
  supportAlgorithmIds.value = []
  const plan = officialPlans[officialPlanKey(scenarioId.value, versionId.value)]
  if (mode.value === 'cloud-four') {
    if (plan?.testedVehicleIds) setActiveFourVehicleIds(plan.testedVehicleIds)
    else resetActiveFourVehicleIds()
  }
})
const routePoints = ref([{ x: 0, y: 0, z: 0 }, { x: 10, y: 0, z: 0 }])
const sensorEdits = reactive<Record<string, { enabled: boolean; x: number; y: number; z: number; yawRad: number; frequencyHz: number; width: number; height: number; rangeM: number; channels: number }>>({})
const metricEdits = reactive<Record<string, { enabled: boolean; value: number }>>({})
const matchingDistance = ref(2), stoppedSpeed = ref(0.1), recoveryError = ref(1), recoveryFrames = ref(5)
const perceptionRegion = reactive<{ min: Record<'x' | 'y' | 'z', number | string>; max: Record<'x' | 'y' | 'z', number | string>; categories: string[] }>({ min: { x: '', y: '', z: '' }, max: { x: '', y: '', z: '' }, categories: [] })
const advanced = ref(false), routeJson = ref('[]'), sensorJson = ref('{}'), evaluationJson = ref('{}')
const observationFaultKind = ref(''), observationFaultParticipant = ref('')
const observationOccurrence = ref('first')
const eventGraceFrames = ref(2), observationDelayFrames = ref(1), observationConflictingDuplicate = ref(false)
const boundAlgorithms = computed(() => algorithmIds.value.map(id => algorithms.value.find(row => row.id === id)).filter((row): row is ExamAlgorithm => !!row))
const allBoundAlgorithms = computed(() => [...supportAlgorithmIds.value, ...algorithmIds.value].map(id => algorithms.value.find(row => row.id === id)).filter((row): row is ExamAlgorithm => !!row))
const sensorChoices = computed(() => catalog.value.filter(row => ['camera_image', 'lidar_points', 'radar_detections', 'gnss', 'imu'].includes(row.inputId) && allBoundAlgorithms.value.some(a => a.selectedInputs.some(input => input.inputId === row.inputId))))
const testedTypes = computed(() => [...new Set(boundAlgorithms.value.map(row => row.type))])
watch(sensorChoices, rows => { for (const row of rows) sensorEdits[row.inputId] ??= { enabled: true, x: 0, y: 0, z: 1.8, yawRad: 0, frequencyHz: 20, width: 640, height: 360, rangeM: 80, channels: 32 } })
watch([testedTypes, metricCatalog], () => { for (const kind of testedTypes.value) for (const [key, meta] of Object.entries(metricCatalog.value[kind] || {})) metricEdits[kind + ':' + key] ??= { enabled: false, value: meta.unit === 'ratio' ? 1 : 0 } })
function preparedInputs() {
  const route = advanced.value ? JSON.parse(routeJson.value) : routePoints.value.map(point => ({ ...point }))
  const sensorConfig: Record<string, unknown> = {}
  for (const row of sensorChoices.value) {
    const value = sensorEdits[row.inputId]
    if (!value?.enabled) continue
    const attributes: Record<string, string> = { sensor_tick: String(1 / value.frequencyHz) }
    if (row.inputId === 'camera_image') Object.assign(attributes, { image_size_x: String(value.width), image_size_y: String(value.height) })
    if (row.inputId === 'lidar_points') Object.assign(attributes, { range: String(value.rangeM), channels: String(value.channels), rotation_frequency: String(value.frequencyHz) })
    if (row.inputId === 'radar_detections') attributes.range = String(value.rangeM)
    sensorConfig[row.inputId] = { attributes, mount: { x: value.x, y: value.y, z: value.z, yawRad: value.yawRad } }
  }
  const thresholds: Record<string, Record<string, unknown>> = {}
  for (const kind of testedTypes.value) {
    const rows: Record<string, unknown> = {}
    for (const [key, spec] of Object.entries(metricCatalog.value[kind] || {})) {
      const edit = metricEdits[kind + ':' + key]
      if (edit?.enabled) rows[key] = { ...spec, value: edit.value }
    }
    if (!Object.keys(rows).length) throw new Error('请为 ' + examLabels[kind] + ' 选择至少一个评价指标并填写阈值')
    thresholds[kind] = rows
  }
  const parameters: Record<string, unknown> = {}
  if (testedTypes.value.includes('perception') && !advanced.value) Object.assign(parameters, { perceptionMaxDistanceM: matchingDistance.value, perceptionRegion: makePerceptionRegion(perceptionRegion.min, perceptionRegion.max, perceptionRegion.categories) })
  if (Object.values(thresholds).some(rows => 'stop_distance_m' in rows)) parameters.stoppingSpeedMps = stoppedSpeed.value
  if (thresholds.localization && 'recovery_time_s' in thresholds.localization) Object.assign(parameters, { localizationRecoveryErrorM: recoveryError.value, localizationRecoveryStableFrames: recoveryFrames.value })
  return { route, sensorConfig: advanced.value ? JSON.parse(sensorJson.value) : sensorConfig, evaluation: advanced.value ? JSON.parse(evaluationJson.value) : { contractVersion: 'aw-hil.exam-criteria/1', thresholds, parameters } }
}
const ready = computed(() => algorithms.value.filter(row => row.state === 'ready' || row.state === 'released'))
const freezeReady = computed(() => !!scenarioId.value && !!versionId.value && algorithmIds.value.length > 0 && !busy.value && !officialPlanLoading.value && !officialPlanError.value && !sceneEntryError.value)
const scenePreflight = ref<SceneExecutionReadiness | null>(null)
watch([scenarioId, versionId], () => { scenePreflight.value = null })
async function inspectScenario() {
  const id = scenarioId.value, version = versionId.value
  if (!id || !version) throw new Error('请选择已发布的场景精确版本')
  scenePreflight.value = null
  const result = await examApi.scenarioPreflight(id, version, controller.signal)
  if (id !== scenarioId.value || version !== versionId.value) throw new Error('场景选择已变化，请重新检查当前版本')
  if (result.contractVersion !== 'aw-hil.scene-execution-readiness/1' || result.scenarioId !== id || result.scenarioVersionId !== version) throw new Error('场景预检回执身份不符')
  scenePreflight.value = result
  return result
}
async function checkScenario() { await action(async () => { await inspectScenario() }) }
async function loadSceneVersions(id: string) {
  const generation = ++officialPlanGeneration
  versionId.value = ''; versions.value = []; resetActiveFourVehicleIds(); officialPlanLoading.value = false; officialPlanError.value = ''
  if (!id) return
  const requested = incomingScene.value?.id === id ? incomingScene.value : null
  if (officialVersions[id]) {
    const version = officialVersions[id]!
    if (requested && (requested.source !== 'official-scene' || requested.version !== version.id)) { sceneEntryError.value = '指定来源或精确版本不匹配，未打开其他考题。'; return }
    versions.value = [version]; versionId.value = version.id
    const cached = officialPlans[officialPlanKey(id, version.id)]
    if (cached) { if (cached.testedVehicleIds) setActiveFourVehicleIds(cached.testedVehicleIds) }
    else await loadOfficialPlan(id, version.id)
    if (requested && !officialPlanError.value && id === scenarioId.value && versionId.value === requested.version) confirmSceneEntry()
    return
  }
  try {
    const loaded = (await examApi.versions(id, controller.signal)).versions
    if (generation !== officialPlanGeneration || id !== scenarioId.value) return
    versions.value = loaded
    if (requested) {
      if (!loaded.some(row => row.id === requested.version)) { sceneEntryError.value = '准备页指定的精确版本不存在；未使用当前版本替代。'; return }
      versionId.value = requested.version
      confirmSceneEntry()
    }
  } catch (cause) { if (generation === officialPlanGeneration && id === scenarioId.value) error.value = cause instanceof Error ? cause.message : String(cause) }
}
watch(scenarioId, id => { void loadSceneVersions(id) })
function confirmSceneEntry() { sceneEntryNotice.value = '已带入准备页的精确场景版本；请核对对象和条件，再显式检查与冻结。尚未创建任务或启动 Run。' }
function applySceneEntry() {
  sceneEntryError.value = ''; sceneEntryNotice.value = ''; incomingScene.value = null
  try {
    const reference = examSceneReference(pageRoute.query)
    if (!reference) return
    if (!sceneCatalogReady.value) throw new Error('场景来源目录尚未完整读回，未采用准备页引用。')
    checkExamSceneSource(reference, authoredSceneIds.value, officialVersions)
    incomingScene.value = reference
    if (scenarioId.value === reference.id) void loadSceneVersions(reference.id)
    else scenarioId.value = reference.id
  } catch (cause) {
    scenarioId.value = ''; versionId.value = ''; versions.value = []; officialPlanGeneration++
    sceneEntryError.value = cause instanceof Error ? cause.message : '准备页引用无效'
  }
}
watch([() => pageRoute.query.sceneSource, () => pageRoute.query.scenarioId, () => pageRoute.query.versionId], () => { if (sceneCatalogReady.value) applySceneEntry() })
async function freeze() { await action(async () => {
  if (sceneEntryError.value) throw new Error(sceneEntryError.value)
  if (!scenarioId.value || !versionId.value || !algorithmIds.value.length) throw new Error('请选择已发布的场景版本和体检通过对象')
  if (officialPlanLoading.value || officialPlanError.value) throw new Error(officialPlanError.value || '正在读取官方精确历史版本，请稍后冻结')
  if (mode.value === 'cloud-four' && officialVersions[scenarioId.value] && !officialPlans[officialPlanKey(scenarioId.value, versionId.value)]?.testedVehicleIds) throw new Error('所选官方版本没有四车被测清单，请选择四车场景版本')
  const readiness = await inspectScenario()
  if (!readiness.readyToFreeze) throw new Error('场景正式资格未通过，请按预检原因和下一步处理；任务未冻结')
  if (supportAlgorithmIds.value.some(id => algorithmIds.value.includes(id))) throw new Error('输入上游与被测对象不能重复选择')
  const { route, sensorConfig, evaluation } = preparedInputs()
  if (!Array.isArray(route) || route.length < 2) throw new Error('路线须包含至少两个 ENU 米制坐标点')
  if (!Number.isInteger(seed.value) || seed.value < 0 || seed.value > 0xffffffff) throw new Error('随机种子须为0到4294967295的整数')
  const graceFrames = checkedEventGraceFrames(eventGraceFrames.value)
  const observationFault = makeObservationFault(observationFaultKind.value, observationFaultParticipant.value, observationDelayFrames.value, observationConflictingDuplicate.value, observationOccurrence.value)
  const task = await examApi.freeze({ scenarioId: scenarioId.value, scenarioVersionId: versionId.value, algorithmIds: [...algorithmIds.value], ...(supportAlgorithmIds.value.length ? { supportAlgorithmIds: [...supportAlgorithmIds.value] } : {}), mode: mode.value, frameCount: frameCount.value, seed: seed.value, eventGraceFrames: graceFrames, ...(observationFault ? { observationFault } : {}), sensorConfig, evaluation, route, targetSpeedMps: targetSpeed.value, ...(mode.value === 'cloud-four' ? { cloudConstraints: cloudConstraints(targetSpeed.value, cloudPriority.value, zones.value, activeFourVehicleIds.value), vehicleRoutes: cloudVehicleRoutes(perVehicleRoutes.value) } : {}) }, controller.signal)
  tasks.value.unshift(task); notice.value = `任务已冻结：seed=${seed.value}；安全来源、参与者清单与原生几何策略已写入不可变快照。`
}) }
const run = ref<ExamRun | null>(null), runId = ref(''), evidence = ref<Record<string, unknown> | null>(null), evidenceKind = ref('')
const archivePaging = ref<{ runId: string; seal: string; frameCount: number; offset: number; nextOffset: number; done: boolean; previous: number[] } | null>(null)
interface ReplayBinding { runId: string; manifest: ExamArchiveManifest; initialPage: ExamArchivePage }
const replaySource = shallowRef<ReplayBinding | null>(null)
const replayBinding = computed<ReplayBinding | null>(() => {
  const source = replaySource.value, paging = archivePaging.value
  if (evidenceKind.value !== 'replay' || !source || source.runId !== runId.value || !paging || paging.runId !== source.runId || evidence.value?.source !== 'sealed-same-run-archive') return null
  const manifest = evidence.value.manifest as Partial<ExamArchiveManifest> | undefined
  const page = evidence.value.page as Partial<ExamArchivePage> | undefined
  if (manifest?.contractVersion !== 'aw-hil.exam-archive-manifest/1' || page?.contractVersion !== 'aw-hil.exam-archive-page/1'
    || manifest.runId !== source.runId || page.runId !== source.runId || manifest.sealSha256 !== source.manifest.sealSha256
    || page.sealSha256 !== manifest.sealSha256 || paging.seal !== manifest.sealSha256
    || manifest.frameCount !== source.manifest.frameCount || page.frameCount !== manifest.frameCount) return null
  return source
})
const comparisonRunId = ref('')
const emptyShadow = () => ({ candidateId: '', vehicleId: '', stableFrames: 3, throttle: 0.1, brake: 0.1, steer: 0.1, id: '', state: '', runId: '' })
const shadow = reactive(emptyShadow())
let runGeneration = 0
watch(runId, () => {
  runGeneration++
  Object.assign(shadow, emptyShadow())
  run.value = null; evidence.value = null; evidenceKind.value = ''; archivePaging.value = null; replaySource.value = null; notice.value = ''; error.value = ''
}, { flush: 'sync' })
function currentRun(id: string, generation: number) { return runId.value === id && runGeneration === generation }
const shadowCandidates = computed(() => ready.value.filter(row => ['control', 'end_to_end'].includes(row.type) && row.outputMode === 'control'))
async function prepareShadow() {
  const id = runId.value, generation = runGeneration, isCurrent = () => currentRun(id, generation)
  await action(async () => {
    if (!id || !shadow.candidateId || !shadow.vehicleId) throw new Error('请选择候选版本并填写当前 Run 的车辆 ID')
    const receipt = await examApi.shadow(id, { algorithmId: shadow.candidateId, vehicleId: shadow.vehicleId, stableFrames: shadow.stableFrames, maxControlDelta: { throttle: shadow.throttle, brake: shadow.brake, steer: shadow.steer } }, controller.signal)
    if (!isCurrent()) return
    shadow.id = receipt.shadowId; shadow.state = receipt.state; shadow.runId = id
    notice.value = '候选已冻结并接入影子比较，当前控制器继续写回。'
  }, isCurrent)
}
async function shadowAction(operation: 'activate' | 'cancel') {
  const id = runId.value, generation = runGeneration, shadowId = shadow.id, shadowRunId = shadow.runId
  const isCurrent = () => currentRun(id, generation)
  await action(async () => {
    if (!id || !shadowId || shadowRunId !== id) throw new Error('请先为当前 Run 接入影子候选')
    await examApi.shadowAction(id, shadowId, operation, controller.signal)
    if (!isCurrent() || shadow.id !== shadowId || shadow.runId !== id) return
    shadow.state = operation === 'activate' ? '已申请稳定后切换' : 'cancelled'
    notice.value = operation === 'activate' ? '切换已申请。运行时须验证连续稳定和下一精确帧，实际生效以同 Run 切换事件为准。' : '影子候选已取消。'
  }, isCurrent)
}
async function start(task: ExamTask) { await action(async () => {
  const result = await examApi.start(task.id, controller.signal)
  runId.value = String(result.runId || result.id || task.runId || ''); run.value = result; notice.value = '启动请求已返回，请读取本次 Run 的真实状态和证据。'
}) }
async function readRunObjects(id: string, generation: number) {
  try {
    const result = await examApi.algorithms(controller.signal)
    if (!currentRun(id, generation)) return
    algorithms.value = Array.isArray(result) ? result : result.algorithms
    notice.value = '对象状态已重新读取；仍为 bound/running 的对象未确认释放，请按服务状态处理。'
  } catch (cause) {
    if (currentRun(id, generation)) throw new Error('Run 状态已读回，但对象释放状态未知：' + (cause instanceof Error ? cause.message : String(cause)))
  }
}
async function readRun() {
  const id = runId.value, generation = runGeneration, isCurrent = () => currentRun(id, generation)
  await action(async () => {
    if (!id) throw new Error('请输入 Run ID')
    const result = await examApi.run(id, controller.signal)
    if (!isCurrent()) return
    run.value = result
    if (['completed', 'failed', 'stopped', 'blocked', 'recovery-required'].includes(result.status)) await readRunObjects(id, generation)
  }, isCurrent)
}
async function stop() {
  const id = runId.value, generation = runGeneration, isCurrent = () => currentRun(id, generation)
  await action(async () => {
    if (!id) throw new Error('请输入 Run ID')
    const result = await examApi.stop(id, controller.signal)
    if (!isCurrent()) return
    run.value = result
    await readRunObjects(id, generation)
  }, isCurrent)
}
async function readEvidence(kind: 'archive' | 'evaluation' | 'replay') { await action(async () => {
  const id = runId.value
  evidence.value = null; evidenceKind.value = ''; archivePaging.value = null; replaySource.value = null
  if (kind === 'evaluation') {
    const result = await examApi.evidence(id, kind, controller.signal)
    if (runId.value === id) { evidence.value = result; evidenceKind.value = kind }
    return
  }
  const manifest = await examApi.archiveManifest(id, controller.signal)
  if (runId.value !== id) return
  const page = await examApi.archivePage(id, manifest.sealSha256, 0, controller.signal)
  if (runId.value !== id) return
  if (page.runId !== id || manifest.runId !== id || page.sealSha256 !== manifest.sealSha256 || page.offset !== 0 || page.frameCount !== manifest.frameCount || page.nextOffset !== page.timeline.length || page.done !== (page.nextOffset === manifest.frameCount)) throw new Error('归档分页与同 Run 封存不一致')
  evidence.value = { manifest, page, source: 'sealed-same-run-archive', partialTimeline: !page.done }
  archivePaging.value = { runId: id, seal: manifest.sealSha256, frameCount: manifest.frameCount, offset: page.offset, nextOffset: page.nextOffset, done: page.done, previous: [] }
  if (kind === 'replay') replaySource.value = { runId: id, manifest, initialPage: page }
  evidenceKind.value = kind
}) }
async function turnEvidencePage(direction: 'previous' | 'next') { await action(async () => {
  const current = archivePaging.value
  if (!current || current.runId !== runId.value) throw new Error('请先读取当前 Run 的归档或回放')
  const previous = [...current.previous]
  const offset = direction === 'next' ? current.nextOffset : previous.pop()
  if (offset === undefined || direction === 'next' && current.done) return
  const page = await examApi.archivePage(current.runId, current.seal, offset, controller.signal)
  if (runId.value !== current.runId) return
  if (page.runId !== current.runId || page.sealSha256 !== current.seal || page.offset !== offset || page.frameCount !== current.frameCount || page.nextOffset !== offset + page.timeline.length || page.done !== (page.nextOffset === current.frameCount)) throw new Error('归档分页游标、封存或帧覆盖不一致')
  if (direction === 'next') previous.push(current.offset)
  evidence.value = { ...evidence.value, page, partialTimeline: page.offset > 0 || !page.done }
  archivePaging.value = { ...current, offset: page.offset, nextOffset: page.nextOffset, done: page.done, previous }
}) }
async function compareRuns() { await action(async () => {
  evidence.value = null
  archivePaging.value = null
  replaySource.value = null
  evidenceKind.value = '版本对比'
  evidence.value = await examApi.compare(runId.value.trim(), comparisonRunId.value.trim(), controller.signal)
}) }
const gaps = computed(() => evidenceGaps(evidence.value))
const verdictSummary = computed(() => evidenceKind.value === 'evaluation' ? examVerdictSummary(evidence.value, runId.value) : null)
const evidenceText = computed(() => evidence.value ? JSON.stringify(evidence.value, null, 2) : '')
onMounted(refresh)
</script>

<template>
  <AdminPageContainer :title="objectCenter ? '被测对象中心' : 'AI 考试'" :subtitle="objectCenter ? '登记六类对象版本，核对输入合同并完成固定帧体检' : '登记对象 → 固定帧体检 → 冻结考题 → 逐帧运行与证据核验'">
    <div class="exam-actions"><RouterLink v-if="objectCenter" to="/ai-exam">配置测试任务</RouterLink><RouterLink v-else to="/algorithms">返回被测对象中心</RouterLink><button :disabled="busy" @click="refresh">刷新</button><button :disabled="busy || !catalog.length" @click="registerOpen = !registerOpen">注册对象版本</button></div>
    <p class="scope-note">管理员登记可执行进程、容器或远程地址；测试人员可体检、选用和运行。无权限会显示服务原因。真值仅交评价器，体检与影子结果不作正式通过。</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <section v-if="registerOpen" class="exam-panel" aria-label="注册被测对象">
      <h2>1. 登记被测对象</h2>
      <form @submit.prevent="register">
        <div class="fields"><label>名称<input v-model="form.name" required aria-label="对象名称" /></label><label>对象类型<select v-model="form.type" aria-label="对象类型"><option v-for="kind in examTypes" :key="kind" :value="kind">{{ examLabels[kind] }} · {{ kind }}/1</option></select></label><label>实现版本<input v-model="form.implementationVersion" required aria-label="实现版本" /></label><label>接入方式<select v-model="form.transport"><option value="process">本机进程</option><option value="grpc">远程 gRPC</option><option value="container">容器</option><option value="hil">台架网关</option></select></label><label>输出<select v-model="form.outputMode"><option v-if="form.type === 'end_to_end'" value="trajectory">轨迹</option><option :value="form.type === 'end_to_end' ? 'control' : form.outputMode">{{ form.type === 'end_to_end' ? '控制量' : form.outputMode }}</option></select></label></div>
        <label v-if="form.type === 'cloud_control'">云控政策<select v-model="form.policyVersion" aria-label="云控政策"><option value="">候选自定义政策（不认定共享预约）</option><option v-for="policy in cloudPolicyVersions" :key="policy" :value="policy">{{ policy }}</option></select><small>实现版本与政策合同分别冻结；名称或实现版本不赋予政策资格。</small></label>
        <label v-if="form.transport === 'process'">可执行文件与参数（JSON 数组，绝对路径）<textarea v-model="form.command" rows="3" aria-label="进程命令" /></label>
        <label v-else-if="form.transport === 'container'">已安装镜像摘要<input v-model="form.image" placeholder="registry/image@sha256:…" /></label>
        <div v-else class="fields"><label>主机与端口<input v-model="form.target" /></label><label>CA 文件<input v-model="form.caFile" /></label><label>客户端证书<input v-model="form.certFile" /></label><label>私钥文件<input v-model="form.keyFile" /></label><label>服务凭据文件<input v-model="form.tokenFile" /></label><template v-if="form.transport === 'hil'"><label>已体检设备 ID<input v-model="form.deviceId" /></label><label>设备配置摘要<input v-model="form.deviceConfigurationHash" /></label><label>信号映射版本<input v-model="form.mappingVersion" /></label></template></div>
        <div class="fields"><label>超时 ms<input v-model.number="form.timeoutMs" type="number" min="1" max="30000" /></label><label>CPU 核<input v-model.number="form.cpuCores" type="number" min="0.1" step="0.1" /></label><label>内存 MiB<input v-model.number="form.memoryMb" type="number" min="32" /></label></div>
        <h3>勾选本对象运行输入</h3>
        <table><thead><tr><th>选择</th><th>输入</th><th>单位 / 坐标 / 格式</th><th>Hz</th><th>必需</th></tr></thead><tbody><tr v-for="row in visibleInputs" :key="row.inputId"><td><input v-model="selected[row.inputId]!.enabled" type="checkbox" :disabled="row.isGroundTruth" :aria-label="'选择 ' + row.inputId" /></td><td>{{ row.name }}<small>{{ row.inputId }}{{ row.isGroundTruth ? ' · 真值不可选' : '' }}</small></td><td>{{ row.unit }} / {{ row.coordinate }}<small>{{ row.format }}</small></td><td><input v-model.number="selected[row.inputId]!.frequencyHz" type="number" min="0.1" step="0.1" :max="row.frequencyHz" :disabled="row.isGroundTruth || !selected[row.inputId]!.enabled" /></td><td><input v-model="selected[row.inputId]!.required" type="checkbox" :disabled="row.isGroundTruth || !selected[row.inputId]!.enabled" /></td></tr></tbody></table>
        <button type="submit" :disabled="busy">登记并等待体检</button>
      </form>
    </section>
    <section class="exam-panel"><h2>2. 固定帧体检</h2><p v-if="!algorithms.length">尚无登记对象。请管理员先登记实现版本。</p><table v-else><thead><tr><th>对象</th><th>类型 / 版本</th><th>状态</th><th>检查</th></tr></thead><tbody><tr v-for="item in algorithms" :key="item.id"><td>{{ item.configuration.name }}<small>{{ item.id }}</small></td><td>{{ examLabels[item.type] }} / {{ item.implementationVersion }}</td><td>{{ item.state }}<small>{{ item.check?.reason || item.check?.code }}</small></td><td><button :disabled="busy || item.state === 'running' || item.state === 'bound'" @click="check(item)">固定帧体检</button></td></tr></tbody></table></section>
    <section v-if="objectCenter" class="exam-panel" aria-label="被测对象下一步"><h2>下一步</h2><p>体检通过后，进入任务配置，选择精确场景版本和对象版本，再显式冻结与运行。新登记版本仅供新任务选择，历史任务与证据保持原版本。</p><p>运行中控制版本替换须在对应 Run 内接入影子候选并显式申请；物理台架是否可用以真实设备体检与运行回执为准。</p><RouterLink to="/ai-exam">进入任务配置</RouterLink></section>
    <template v-else>
    <section class="exam-panel"><h2>3. 冻结考题与运行</h2><p v-if="sceneEntryError" data-testid="scene-entry-error" role="alert">{{ sceneEntryError }}</p><p v-else-if="sceneEntryNotice" role="status">{{ sceneEntryNotice }}</p>
      <details><summary>使用官方 CARLA 资产建立考题</summary>
        <p>读取当前引擎实际蓝图库与地图出生点，或导入已编辑的官方蓝图场景文档。此入口不代表自制 GLB、UE 内容包或正式 Run 已验收。道路μ仅为兼容设计字段，原生地图材料未读回/未应用，运行保持NATIVE_DEFAULTS。</p>
        <button :disabled="busy" @click="loadNativeSource">读取当前原生来源</button>
        <label>已编辑的官方场景文件<input ref="officialFileInput" type="file" accept=".json,application/json" aria-label="导入官方场景文档" :disabled="busy" @change="importOfficialFile" @cancel="cancelOfficialImport" /><small>SceneDocument/1 · .json · 最大 4 MiB；仅作基础检查，原生资格由服务端重新核验。</small></label>
        <p v-if="officialFileName">文件：{{ officialFileName }}</p>
        <p v-if="officialFileReading" role="status" aria-label="场景文件读取状态">正在读取场景文件，发布暂不可用。</p>
        <p v-if="officialImportProblem" role="alert" class="error">{{ officialImportProblem }}</p>
        <a v-if="officialFileName || officialFileError" href="#" :aria-disabled="busy" @click.prevent="clearOfficialImport">清空导入，使用原生简化配置</a>
        <section v-if="importedOfficial" aria-label="导入场景摘要">
          <p>场景：{{ importedOfficial.name }} · 地图：{{ importedOfficial.mapName }}</p>
          <p>已编辑的官方蓝图文档；不作为自制资产内容包接入证明。位姿、路线、触发、行为和判定按文件原件发布，下方任务导航路线另行冻结。</p>
          <table><thead><tr><th>Actor ID / 蓝图</th><th>精确资产引用</th><th>ENU 位姿</th><th>场景路线</th></tr></thead><tbody><tr v-for="actor in importedOfficial.actors" :key="actor.id"><td>{{ actor.id }}<small>{{ actor.blueprintId }}</small></td><td>{{ actor.asset }}</td><td>{{ actor.pose }}</td><td>{{ actor.routeCount }} 点<small v-if="actor.routeCount > 4">仅显示首尾各两点，完整路线仍保留</small><code>{{ actor.routePreview }}</code></td></tr></tbody></table>
          <p>场景判定：{{ importedOfficial.evaluationCount }} 项</p><pre>{{ importedOfficial.evaluations }}</pre>
          <fieldset v-if="mode === 'cloud-four'"><legend>导入场景四车被测清单</legend><p>从原件中明确选择四辆车，保留原 Actor ID；不自动将交通车辆改为被测对象。</p><div class="fields"><label v-for="(_,index) in importedTestedVehicleIds" :key="index">被测车辆 {{ index + 1 }}<select v-model="importedTestedVehicleIds[index]" :disabled="busy" :aria-label="'导入被测车辆 ' + (index + 1)"><option value="">请选择</option><option v-for="vehicle in importedVehicleChoices" :key="vehicle.id" :value="vehicle.id">{{ vehicle.id }}{{ vehicle.role === 'ego' ? ' · 场景主车' : '' }}</option></select></label></div></fieldset>
        </section>
        <template v-if="nativeSource">
          <p>{{ nativeSource.serverVersion }} · {{ nativeSource.mapName }} · 世界 {{ nativeSource.worldId }}</p><p v-if="nativeCatalog">服务端规范目录：{{ nativeCatalog.sourceSha256 }}<small v-if="officialSelectedAsset">精确资产 {{ officialSelectedAsset.assetId }} @ {{ officialSelectedAsset.assetVersion }} · {{ officialSelectedAsset.assetDigest }}</small></p>
          <template v-if="!officialFileName && !officialFileError && !officialFileReading">
            <div class="fields"><label>考题名称<input v-model="officialName" /></label><label>原生车辆蓝图<select v-model="officialBlueprint" aria-label="原生车辆蓝图"><option value="">请选择</option><option v-for="asset in officialVehicles" :key="asset.assetId" :value="asset.blueprintId">{{ asset.blueprintId }} · {{ asset.assetDigest.slice(0,12) }}…</option></select></label><label v-if="mode !== 'cloud-four'">地图出生点<select v-model.number="officialSpawn" aria-label="地图出生点"><option :value="-1">请选择</option><option v-for="(spawn,index) in nativeSource.spawnPoints || []" :key="index" :value="spawn.index">{{ spawn.index }} · ({{ spawn.poseENU.x.toFixed(1) }}, {{ spawn.poseENU.y.toFixed(1) }}, {{ spawn.poseENU.z.toFixed(1) }}) · {{ spawn.poseENU.yawDeg.toFixed(1) }}°</option></select></label></div>
            <div v-if="mode === 'cloud-four'" class="fields"><label v-for="(vehicle,index) in fourVehicleIds" :key="vehicle">{{ vehicle }} 出生点<select v-model.number="fourSpawns[index]" :aria-label="vehicle + ' 出生点'"><option :value="-1">请选择</option><option v-for="point in nativeSource.spawnPoints || []" :key="point.index" :value="point.index">{{ point.index }} · ({{ point.poseENU.x }}, {{ point.poseENU.y }}, {{ point.poseENU.z }})</option></select></label></div>
            <p v-if="!nativeSource.spawnPoints?.length" class="error">当前引擎尚未提供可核验出生点，不能自动猜测生成。</p>
          </template>
        </template>
        <p v-else>请先读取当前原生来源；本地文件不代表资产已获原生资格。</p>
        <button :disabled="!officialPublishReady" @click="publishOfficial">按下方路线发布不可变考题</button>
      </details><p>仅绑定已发布的制作场景版本。组合对象依执行顺序选择；输入清单和版本摘要由服务冻结。</p><div class="fields"><label>场景<select v-model="scenarioId" aria-label="考试场景"><option value="">请选择</option><option v-for="item in scenarios" :key="item.id" :value="item.id">{{ item.name }}</option></select></label><label>发布版本<select v-model="versionId" aria-label="考试场景精确版本"><option value="">请选择</option><option v-for="item in versions" :key="item.id" :value="item.id">{{ item.version }} · {{ item.id }}</option></select></label><label>考试模式<select v-model="mode"><option value="single">单类对象</option><option value="full-stack">感知 → 定位 → 规划 → 控制</option><option value="end-to-end">端到端</option><option value="cloud-four">云控 + 四车</option></select></label><label>帧数<input v-model.number="frameCount" type="number" min="1" max="12000" /></label><label>随机种子<input v-model.number="seed" type="number" min="0" max="4294967295" step="1" required aria-label="随机种子" /><small>每次正式 Run 必须冻结同一整数；实际应用版本/回执由运行时归档。</small></label><label>目标速度 m/s<input v-model.number="targetSpeed" type="number" min="0" max="60" /></label></div>
      <div class="binding-list"><label v-for="item in ready" :key="item.id"><input v-model="algorithmIds" type="checkbox" :value="item.id" />{{ item.configuration.name }} · {{ examLabels[item.type] }}<small>执行顺序 {{ algorithmIds.indexOf(item.id) < 0 ? '未选' : algorithmIds.indexOf(item.id) + 1 }}</small></label></div><p v-if="!ready.length">没有体检通过的对象。</p>
      <section aria-label="场景正式资格" class="scene-preflight"><div class="exam-actions"><button :disabled="busy || !scenarioId || !versionId" @click="checkScenario">检查场景正式资格</button><span v-if="scenePreflight">{{ scenePreflight.readyToFreeze ? '精确发布版本与原生资产闭包检查通过；冻结时仍重新核验' : '正式资格阻断 · 任务未冻结' }}</span></div><p v-if="!scenePreflight">选取场景编辑器已发布的同一版本，检查精确资产原件与原生资格。前端预览和官方相似模型不替代自制资产。</p><p v-if="scenePreflight?.assetReferences?.length">精确资产：{{ scenePreflight.assetReferences.map(row => row.assetId + '@' + row.assetVersion + '（' + row.id + '）').join('，') }}</p><ul v-if="scenePreflight?.checks.length"><li v-for="issue in scenePreflight.checks" :key="issue.code + issue.field"><b>{{ issue.code }}</b> · {{ issue.field }}<p>{{ issue.message }}</p><p>下一步：{{ issue.nextStep }}</p></li></ul></section>
      <h3 v-if="mode === 'single'">输入上游（仅提供数据）</h3><p v-if="mode === 'single'">按实际执行顺序选择已体检上游。上游输入与输出同样冻结归档，本次评价只针对上方被测对象。</p><div v-if="mode === 'single'" class="binding-list"><label v-for="item in ready.filter(row => ['perception','localization','planning'].includes(row.type))" :key="item.id"><input v-model="supportAlgorithmIds" type="checkbox" :value="item.id" :disabled="algorithmIds.includes(item.id)" :aria-label="'输入上游 ' + item.id" />{{ item.configuration.name }} · {{ examLabels[item.type] }}<small>提供顺序 {{ supportAlgorithmIds.indexOf(item.id) < 0 ? '未选' : supportAlgorithmIds.indexOf(item.id) + 1 }}</small></label></div>
      <fieldset v-if="mode === 'cloud-four'"><legend>四车云控约束</legend><p>最大车速使用上方目标速度；未核验车道不开放任意换道标识。按真实考场填写冲突区域，无区域时不能评价区域冲突。</p><p v-if="officialPlanLoading" role="status">正在读取所选官方精确版本的四车清单。</p><div class="fields"><label v-for="(_,index) in cloudPriority" :key="index">通行优先 {{ index + 1 }}<select v-model="cloudPriority[index]" :aria-label="'通行优先 ' + (index + 1)"><option v-for="vehicle in activeFourVehicleIds" :key="vehicle" :value="vehicle">{{ vehicle }}</option></select></label></div><p v-if="!zones.length">未配置冲突区域，冲突类评价将缺少区域证据。</p><section v-for="(zone,index) in zones" :key="index"><label>区域编号<input v-model="zone.id" /></label><div v-for="(point,vertex) in zone.polygon" :key="vertex" class="fields"><label>X m<input v-model.number="point.x" type="number" /></label><label>Y m<input v-model.number="point.y" type="number" /></label><label>Z m<input v-model.number="point.z" type="number" /></label><button :disabled="zone.polygon.length <= 3" @click="zone.polygon.splice(vertex,1)">删除区域点</button></div><button @click="zone.polygon.push({x:0,y:0,z:0})">添加区域点</button><button @click="zones.splice(index,1)">删除区域</button></section><button @click="zones.push({id:'zone-' + (zones.length + 1),polygon:[{x:0,y:0,z:0},{x:0,y:0,z:0},{x:0,y:0,z:0}]})">添加冲突区域</button></fieldset>
      <fieldset v-if="mode === 'cloud-four'"><legend>四车独立导航路线 · 世界 ENU（米）</legend><p>分别填写当前地图上穿越同一共享区域的路线。每辆车仅收到自己的冻结路线；不以全局主车路线代替，也不由剧本控制车辆。</p><section v-for="row in perVehicleRoutes" :key="row.vehicleId"><h4>{{ row.vehicleId }}</h4><div v-for="(point,index) in row.waypoints" :key="index" class="fields"><label>X m<input v-model.number="point.x" type="number" step="0.1" :aria-label="row.vehicleId + ' 路线点 ' + (index+1) + ' X'" /></label><label>Y m<input v-model.number="point.y" type="number" step="0.1" :aria-label="row.vehicleId + ' 路线点 ' + (index+1) + ' Y'" /></label><label>Z m<input v-model.number="point.z" type="number" step="0.1" :aria-label="row.vehicleId + ' 路线点 ' + (index+1) + ' Z'" /></label><button :disabled="row.waypoints.length <= 2" @click="row.waypoints.splice(index,1)">删除点</button></div><button @click="row.waypoints.push({x:'',y:'',z:''})">添加 {{ row.vehicleId }} 路线点</button></section></fieldset>
      <h3>导航路线 · 世界 ENU（米）</h3><p>填入当前道路上的真实路线点，至少两个；发布场景与地图不符会被预检拒绝。</p><div v-for="(point,index) in routePoints" :key="index" class="fields route-row"><label>点 {{ index + 1 }} X<input v-model.number="point.x" type="number" step="0.1" /></label><label>Y<input v-model.number="point.y" type="number" step="0.1" /></label><label>Z<input v-model.number="point.z" type="number" step="0.1" /></label><button :disabled="routePoints.length <= 2" @click="routePoints.splice(index,1)">删除点</button></div><button @click="routePoints.push({ ...routePoints[routePoints.length - 1]! })">添加路线点</button>
      <h3>所选传感器与安装位姿</h3><section v-for="row in sensorChoices" :key="row.inputId"><label><input v-model="sensorEdits[row.inputId]!.enabled" type="checkbox" />{{ row.name }}</label><div v-if="sensorEdits[row.inputId]!.enabled" class="fields"><label>X m<input v-model.number="sensorEdits[row.inputId]!.x" type="number" step="0.1" /></label><label>Y m<input v-model.number="sensorEdits[row.inputId]!.y" type="number" step="0.1" /></label><label>Z m<input v-model.number="sensorEdits[row.inputId]!.z" type="number" step="0.1" /></label><label>偏航 rad<input v-model.number="sensorEdits[row.inputId]!.yawRad" type="number" step="0.1" /></label><label>Hz<input v-model.number="sensorEdits[row.inputId]!.frequencyHz" type="number" min="0.1" step="0.1" max="20" /></label><template v-if="row.inputId === 'camera_image'"><label>图像宽<input v-model.number="sensorEdits[row.inputId]!.width" type="number" min="1" /></label><label>图像高<input v-model.number="sensorEdits[row.inputId]!.height" type="number" min="1" /></label></template><label v-if="['lidar_points','radar_detections'].includes(row.inputId)">量程 m<input v-model.number="sensorEdits[row.inputId]!.rangeM" type="number" min="0.1" /></label><label v-if="row.inputId === 'lidar_points'">线数<input v-model.number="sensorEdits[row.inputId]!.channels" type="number" min="1" /></label></div></section><p v-if="!sensorChoices.length">所选对象没有原生传感器输入；仍须按目录提供必需的状态和上游输出。</p>
      <h3>评价标准 · 指标、方向和单位来自服务目录</h3><p>勾选并填写本次考试阈值，平台不代填合格标准；缺少观测覆盖会显示证据不足。</p><fieldset v-for="kind in testedTypes" :key="kind"><legend>{{ examLabels[kind] }}</legend><div v-for="(spec,key) in metricCatalog[kind] || {}" :key="key" class="metric-row"><label><input v-model="metricEdits[kind + ':' + key]!.enabled" type="checkbox" />{{ key }}</label><span>{{ spec.operator }}</span><input v-model.number="metricEdits[kind + ':' + key]!.value" type="number" min="0" :max="spec.unit === 'ratio' ? 1 : undefined" :step="['count','frame'].includes(spec.unit) ? 1 : 0.1" :disabled="!metricEdits[kind + ':' + key]!.enabled" :aria-label="kind + ' ' + key + ' 阈值'" /><span>{{ spec.unit }}</span></div></fieldset><div class="fields"><label v-if="testedTypes.includes('perception')">感知真值匹配距离 m<input v-model.number="matchingDistance" type="number" min="0.01" step="0.1" /></label><label>停车判定速度 m/s<input v-model.number="stoppedSpeed" type="number" min="0" step="0.01" /></label><label v-if="testedTypes.includes('localization')">恢复误差范围 m<input v-model.number="recoveryError" type="number" min="0.01" /></label><label v-if="testedTypes.includes('localization')">恢复稳定帧数<input v-model.number="recoveryFrames" type="number" min="1" /></label></div>
      <fieldset v-if="testedTypes.includes('perception')"><legend>感知评价区域 · 世界 ENU（米）</legend><p>按本次真实考场填写范围并选择目标类别。区域外目标不参与本次匹配，空白范围不能冻结。</p><div class="fields"><template v-for="axis in (['x','y','z'] as const)" :key="axis"><label>{{ axis.toUpperCase() }} 下界<input v-model.number="perceptionRegion.min[axis]" type="number" step="0.1" :aria-label="'感知区域 ' + axis + ' 下界'" /></label><label>{{ axis.toUpperCase() }} 上界<input v-model.number="perceptionRegion.max[axis]" type="number" step="0.1" :aria-label="'感知区域 ' + axis + ' 上界'" /></label></template></div><div class="binding-list"><label v-for="category in perceptionCategories" :key="category"><input v-model="perceptionRegion.categories" type="checkbox" :value="category" />{{ category }}</label></div></fieldset>
      <details><summary>事件交付与观测故障</summary><p>事件在宽限帧内收集；超宽限判失败且证据不足，相同重复去重，冲突重复或丢失判证据不足。故障验证只改变真实回调交付，正常 Run 不注入。</p><div class="fields"><label>事件交付宽限（帧）<input v-model.number="eventGraceFrames" type="number" min="1" max="60" step="1" aria-label="事件交付宽限" /></label><label>观测故障<select v-model="observationFaultKind" aria-label="观测故障"><option value="">正常（不注入）</option><option value="late">迟到</option><option value="drop">丢失</option><option value="duplicate">重复</option></select></label><label v-if="observationFaultKind">碰撞参与者逻辑编号<input v-model="observationFaultParticipant" aria-label="观测故障参与者" placeholder="已发布场景中的 Actor ID" /></label><label v-if="observationFaultKind">故障作用次数<select v-model="observationOccurrence" aria-label="故障作用次数"><option value="first">首个真实回调（默认）</option><option value="all">全部真实回调</option></select></label><label v-if="observationFaultKind === 'late'">延迟交付（帧）<input v-model.number="observationDelayFrames" type="number" min="1" max="60" step="1" aria-label="迟到延迟帧" /></label><label v-if="observationFaultKind === 'duplicate'"><input v-model="observationConflictingDuplicate" type="checkbox" aria-label="冲突重复" />冲突重复（内容冲突，证据不足）</label></div></details><details><summary>高级配置</summary><label><input v-model="advanced" type="checkbox" />使用完整 JSON 覆盖上述输入</label><template v-if="advanced"><label>路线<textarea v-model="routeJson" rows="3" /></label><label>传感器<textarea v-model="sensorJson" rows="3" /></label><label>评价<textarea v-model="evaluationJson" rows="3" /></label></template></details><p class="scope-note">安全冻结摘要：每个参与者的碰撞/灯态/剧本来源由发布文档生成；几何使用原生 actor.bounding_box 与 snapshot.find，膨胀 1.0、重叠容差 1e-7 m。正式运行前还需运行时回执证明种子实际应用。</p><button :disabled="!freezeReady" @click="freeze">冻结任务</button>
      <table v-if="tasks.length"><thead><tr><th>任务</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="item in tasks" :key="item.id"><td>{{ item.name || item.id }}<small aria-label="冻结安全摘要">{{ taskSafetySummary(item) }}</small></td><td>{{ item.status || '已冻结' }}</td><td><button :disabled="busy" @click="start(item)">预检并启动</button></td></tr></tbody></table>
    </section>
    <section class="exam-panel"><h2>4. Run 成绩、证据与版本对比</h2><div class="exam-actions"><input v-model="runId" placeholder="本次 Run ID" aria-label="Run ID" /><button :disabled="busy || !runId" @click="readRun">读取状态</button><button :disabled="busy || !runId" @click="stop">安全停止</button><button :disabled="busy || !runId" @click="readEvidence('evaluation')">评价</button><button :disabled="busy || !runId" @click="readEvidence('archive')">归档</button><button :disabled="busy || !runId" @click="readEvidence('replay')">回放</button></div><p>换版本复测：保留同一已发布场景版本和考试条件，选择新的已体检对象再冻结并运行。完成两个 Run 后读取版本对比，条件不一致时会列出原因。</p><div class="exam-actions"><label>对比 Run ID<input v-model="comparisonRunId" aria-label="对比 Run ID" /></label><button :disabled="busy || !runId.trim() || !comparisonRunId.trim()" @click="compareRuns">读取版本对比</button></div><p v-if="run">状态：{{ run.status }} · {{ run.reason }} · {{ run.productionAccepted === true ? '服务声明已验收，仍须核对签核证据' : '尚未生产验收' }}</p><p v-for="gap in gaps" :key="gap" class="error">证据不足：{{ gap }}</p><section v-if="verdictSummary" aria-label="判卷摘要" class="verdict-summary"><h3>判卷摘要</h3><p>Run ID：{{ verdictSummary.runId }}</p><p v-if="!verdictSummary.matchesRun" class="error">证据 Run 与当前 Run ID 不符，不能据此验收。</p><template v-else><p>整体判卷：<strong>{{ verdictSummary.verdict }}</strong> · 场景判卷：<strong>{{ verdictSummary.sceneVerdict }}</strong> · 算法判卷：{{ verdictSummary.algorithmVerdict }}</p><table v-if="verdictSummary.metrics.length"><thead><tr><th>剧本指标</th><th>状态 / 判定</th><th>结果 / 原因</th><th>关键帧</th></tr></thead><tbody><tr v-for="metric in verdictSummary.metrics" :key="metric.id"><td>{{ metric.id }} · {{ metric.metric }}</td><td>{{ metric.status }} / {{ metric.verdict }}</td><td>实际值：{{ metric.actual }} · {{ metric.outcome }}<small>{{ metric.reason }}</small></td><td>{{ metric.keyFrames }}<small v-if="metric.frameCount > 6">{{ metric.frameCount }} 个引用帧，完整记录见原始结果</small></td></tr></tbody></table><p v-else>剧本指标：未取得</p></template></section><ExamArchiveReplay v-if="replayBinding" :key="replayBinding.runId + ':' + replayBinding.manifest.sealSha256" :run-id="replayBinding.runId" :manifest="replayBinding.manifest" :initial-page="replayBinding.initialPage" />
      <details v-if="evidence" aria-label="证据原件与分页"><summary>{{ evidenceKind === 'replay' ? '封存原件分页与 frameRefs（独立于播放器进度）' : evidenceKind + ' 原始结果与 frameRefs' }}</summary>
        <div v-if="archivePaging" class="exam-actions" aria-label="归档分页"><span>原件分页 · 封存帧 {{ archivePaging.frameCount ? archivePaging.offset + 1 : 0 }}–{{ archivePaging.nextOffset }} / {{ archivePaging.frameCount }} · 当前仅显示本页<span v-if="evidenceKind === 'replay'">，翻页不改变播放器进度</span></span><button :disabled="busy || !archivePaging.previous.length" @click="turnEvidencePage('previous')">上一页证据</button><button :disabled="busy || archivePaging.done" @click="turnEvidencePage('next')">下一页证据</button></div>
        <pre>{{ evidenceText }}</pre>
      </details></section>
    <section class="exam-panel"><h2>运行中控制版本替换</h2><p>先以同帧输入比较候选，连续稳定后申请帧边界切换；切换事件会保留两个版本及摘要。物理台架影子通道未获资格时禁止替换。</p><div class="fields"><label>候选控制版本<select v-model="shadow.candidateId" aria-label="影子候选"><option value="">请选择</option><option v-for="candidate in shadowCandidates" :key="candidate.id" :value="candidate.id">{{ candidate.configuration.name }} · {{ candidate.implementationVersion }}</option></select></label><label>本次 Run 车辆 ID<input v-model="shadow.vehicleId" aria-label="影子车辆 ID" /></label><label>连续稳定帧<input v-model.number="shadow.stableFrames" type="number" min="2" max="1000" /></label><label>油门最大差<input v-model.number="shadow.throttle" type="number" min="0" max="1" step="0.01" /></label><label>制动最大差<input v-model.number="shadow.brake" type="number" min="0" max="1" step="0.01" /></label><label>转向最大差<input v-model.number="shadow.steer" type="number" min="0" max="2" step="0.01" /></label></div><div class="exam-actions"><button :disabled="busy || !runId || !shadow.candidateId || !shadow.vehicleId" @click="prepareShadow">接入影子候选</button><button :disabled="busy || !shadow.id || !runId" @click="shadowAction('activate')">申请稳定后切换</button><button :disabled="busy || !shadow.id || !runId" @click="shadowAction('cancel')">取消影子候选</button><span>{{ shadow.state }} {{ shadow.id }}</span></div></section>
    </template>
  </AdminPageContainer>
</template>
<style scoped>
.exam-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:8px 0 16px}.exam-panel{border-top:1px solid var(--aw-border,#dce2ea);padding:20px 0}.exam-panel h2{font-size:18px;margin:0 0 12px}.scope-note,small{color:var(--aw-text-secondary,#64748b)}small{display:block;font-size:12px;overflow-wrap:anywhere}label{display:flex;flex-direction:column;gap:6px;margin-bottom:12px;font-size:14px}.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}input,select,textarea,button{font:inherit;color:inherit;border:1px solid var(--aw-border,#cbd5e1);border-radius:5px;background:var(--aw-panel,#fff);padding:8px}input[type=checkbox]{width:17px;height:17px}button{cursor:pointer}button:disabled{opacity:.5;cursor:not-allowed}textarea{width:100%;box-sizing:border-box;font-family:monospace}.error{color:#c24136}table{border-collapse:collapse;width:100%;margin:12px 0 16px}th,td{text-align:left;border-bottom:1px solid var(--aw-border,#e2e8f0);padding:10px 8px;vertical-align:top}td input[type=number]{max-width:90px}.metric-row{display:flex;gap:12px;align-items:center;margin:8px 0}.metric-row label{min-width:260px;flex-direction:row;align-items:center;margin:0}.metric-row input[type=number]{width:110px}fieldset{border:1px solid var(--aw-border,#cbd5e1);margin:12px 0}.binding-list{display:flex;gap:14px;flex-wrap:wrap}.binding-list label{min-width:180px}pre{font:12px/1.6 monospace;white-space:pre-wrap;overflow-wrap:anywhere;max-height:450px;overflow:auto;padding:12px;background:var(--aw-panel-secondary,#f1f5f9)}details{margin:12px 0}summary{cursor:pointer;margin-bottom:12px}
</style>
