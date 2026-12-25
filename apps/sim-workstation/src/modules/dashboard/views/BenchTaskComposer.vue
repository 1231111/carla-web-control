<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { ElDialog } from 'element-plus'
import { api } from '../api/index'
import { type EvaluationRule } from '../../evaluation/contracts/index'
import { type ManagedResource, type ResourceType } from '../../resource-library/contracts/index'
import { useCatalogue } from '../../../app/stores/catalogue'
import { type CapabilityRegistry, type ExecutionMode } from '../../requirements/models/capabilityRegistry'
import { resourceCapabilitySummary } from '../../resource-library/stores/resourceLibrary'
import {
  dynamicsBindingOf, singleDynamicsBinding, dynamicsProfileSummary, dynamicsProfileVersions, nativeDynamicsSettings,
  readDynamics, type DynamicsBinding, type DynamicsReadback, type NativeDynamicsParams,
  type TargetCarlaVersion,
} from '../../resource-library/nativeMass'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import type { ScenarioVersion } from '../../simulation/models/scene'
import { testModes, type TaskSelection } from '../models/benchTask'
import { parameters, sceneInfo } from '../models/benchParameters'
import { blankFault, draftFault, describeFault, faultChannel, faultLabels, sensorLabels } from '../models/sensorFault'
import { useBenchTransaction } from '../models/useBenchTransaction'
import { readTrafficPlan, type TrafficPlan } from '../../simulation/models/trafficPlan'
import TrafficPlanEditor from './TrafficPlanEditor.vue'
import DynamicsConfig from './DynamicsConfig.vue'
import VehiclePreview3D, { type PreviewHighlight, type PreviewValues } from './VehiclePreview3D.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'

const props = defineProps<{
  mode: ExecutionMode
  registry?: CapabilityRegistry
  cards: { title: string; message: string; value: string; to: string; slot?: string }[]
}>()
const catalogue = useCatalogue()
const live = useLiveEngineStore()
const { task, taskId, run, active, checked, error, busy, uncertain, reset, persist, restore, preflight, create, reconcile } = useBenchTransaction()
const visible = ref(false)
const restoring = ref(false)
const tab = ref(0)
/** 单功能入口：卡片/同场交通入口只展示对应功能（无页签、无任务名项目）；
 *  「配置测试任务」入口才是全页签任务配置。草稿跨入口保留。 */
const single = ref(false)
const traffic = ref<TrafficPlan | null>(null)
const trafficTab = computed(() => props.mode === 'single-ai' && tab.value === props.cards.length)
/** 左右分屏：左侧三维车辆常驻，页签切换只换右侧面板。
 *  动力学页签的联动状态由 DynamicsConfig 上抛，驱动左侧同一模型高亮形变。 */
const dynamicsPreview = ref<{ model: string; highlight: PreviewHighlight; label: string; values: PreviewValues } | null>(null)
const onDynamicsTab = computed(() => !trafficTab.value && props.cards[tab.value]?.slot === 'dynamics')
const preview = ref(false)
const current = computed(() => props.cards[tab.value] ?? props.cards[0])
const status = computed(() => props.registry?.modes.find(item => item.id === props.mode))
const allowed = computed(() => props.mode === 'single-ai' && ['partial', 'supported'].includes(status.value?.status ?? ''))
const blank = () => ({ name: '', project: '', scene: '', version: '', algorithm: '', rule: '', vehicle: '', vehicleVersion: 0, sensor: '', environment: '' })
const draft = reactive(blank())
const fault = reactive(blankFault())
const firstFaultStep = computed(() => fault.effect === 'freeze' ? 2 : 1)
const stopFault = computed(() => fault.effect === 'failure' || fault.effect === 'drop')
watch(stopFault, stop => { if (stop) fault.length = 1 }, { flush: 'sync' })
watch(firstFaultStep, first => { if (fault.startStep === 1 && first === 2) fault.startStep = 2 }, { flush: 'sync' })
const versions = shallowRef<ScenarioVersion[]>([])
const rules = shallowRef<EvaluationRule[]>([])
const resources = shallowRef<ManagedResource[]>([])
const loading = ref(false), reading = ref(false), loadError = ref(''), versionError = ref('')
let lists: AbortController | undefined, scenes: AbortController | undefined
function release() { lists?.abort(); scenes?.abort() }
onBeforeUnmount(release)

async function refresh() {
  release()
  const owned = lists = new AbortController()
  loading.value = true
  resources.value = []
  rules.value = []
  loadError.value = ''
  try {
    const [assets, evaluations] = await Promise.all([api.listResources(undefined, owned.signal), api.listEvaluationRules(owned.signal)])
    if (owned.signal.aborted) return
    if (!Array.isArray(assets.resources) || !Array.isArray(evaluations.evaluationRules)) throw new Error('资源或评价规则目录格式异常')
    resources.value = assets.resources
    rules.value = evaluations.evaluationRules
  } catch (e) {
    if (!owned.signal.aborted) loadError.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owned.signal.aborted) loading.value = false }
}
watch(() => draft.scene, async id => {
  scenes?.abort()
  versions.value = []
  draft.version = versionError.value = ''
  reading.value = !!id
  if (!id) return
  const owned = scenes = new AbortController()
  try {
    const result = await api.listScenarioVersions(id, owned.signal)
    if (!owned.signal.aborted) versions.value = result.versions.filter(row => row.scenarioId === id && row.validationStatus === 'valid')
  } catch (e) {
    if (!owned.signal.aborted) versionError.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owned.signal.aborted) reading.value = false }
}, { flush: 'sync' })

const autoFilled = ref(false)
function fillDefaults() {
  // 省略操作：真实目录有数据时自动填常用默认，用户可逐项修改；无数据保持待选择，不造假。
  let filled = false
  if (!draft.name.trim()) {
    const now = new Date()
    const pad = (n: number) => String(n).padStart(2, '0')
    draft.name = `${testModes[props.mode]} · ${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`
    filled = true
  }
  if (!draft.project && catalogue.projects.items?.length) { draft.project = catalogue.projects.items[0].id; filled = true }
  if (!draft.scene && catalogue.scenarios.items?.length) { draft.scene = catalogue.scenarios.items[0].id; filled = true }
  if (!draft.version && versions.value.length) { draft.version = versions.value[0].id; filled = true }
  if (!draft.algorithm && catalogue.algorithms.items?.length) {
    const first = catalogue.algorithms.items[0]
    draft.algorithm = first.id + '@' + first.detail; filled = true
  }
  if (!draft.rule && rules.value.length) { draft.rule = rules.value[0].id; filled = true }
  if (filled) autoFilled.value = true
}
watch([() => catalogue.projects.items, () => catalogue.scenarios.items, () => catalogue.algorithms.items, versions, rules],
  () => { if (visible.value && !active.value && !preview.value) fillDefaults() })
function open(index?: number) {
  single.value = index !== undefined
  tab.value = index ?? 1
  visible.value = true
  if (!active.value) {
    // 保留上次草稿：关掉弹层再打开不用重填；只有「另建任务」才清空。
    restoring.value = false
    preview.value = false
    void refresh().then(fillDefaults)
    fillDefaults()
  }
}
function clearDraft() {
  Object.assign(draft, blank())
  Object.assign(fault, blankFault())
  traffic.value = null
  autoFilled.value = false
}
async function restoreTask(id: string, hash: string) {
  if (busy.value || active.value || visible.value) return
  single.value = false
  restoring.value = visible.value = true
  preview.value = true
  await restore(id, hash)
}
function close() {
  if (busy.value) return
  release()
  // 草稿保留免重填；故障注入出于安全不静默携带，关闭即清空。
  Object.assign(fault, blankFault())
  visible.value = false
}
const summary = computed(() => uncertain.value ? '待核对写入结果' : run.value ? '查看 Run' : task.value ? '任务预检' : '')
defineExpose({ open, restoreTask, summary, locked: computed(() => active.value || busy.value) })

const slots: Record<string, ResourceType | undefined> = { vehicles: 'vehicle', sensors: 'sensor', environments: 'environment' }
const kind = computed(() => slots[current.value.to])
const assetFor = (type: ResourceType) => resources.value.find(row => row.type === type && row.id === draft[type])
const asset = computed(() => kind.value ? assetFor(kind.value) : undefined)
const project = computed(() => catalogue.projects.items?.find(row => row.id === draft.project))
const scenario = computed(() => catalogue.scenarios.items?.find(row => row.id === draft.scene))
const version = computed(() => versions.value.find(row => row.id === draft.version))
const info = computed(() => sceneInfo(version.value))
const stagePreview = computed(() => {
  if (onDynamicsTab.value && dynamicsPreview.value) return dynamicsPreview.value
  const patrol = info.value.ego.typeId === 'vehicle.nissan.patrol'
  return {
    model: patrol ? 'nissan-patrol' : 'tesla-model3',
    highlight: 'geometry' as PreviewHighlight,
    label: '车型几何 ' + (patrol ? '越野型多用途车' : '纯电轿车') + ' · 换资产生效',
    values: {
      lengthM: patrol ? 5.17 : 4.69, widthM: patrol ? 1.99 : 1.85,
      heightM: patrol ? 1.84 : 1.44, wheelbaseM: patrol ? 3.08 : 2.88,
    } as PreviewValues,
  }
})
const plannedFault = computed(() => {
  try {
    const plan = draftFault(fault)
    if (plan) {
      if (props.mode !== 'single-ai' || !info.value.native || draft.sensor) {
        throw new Error('传感器故障仅允许单车 AI 使用原生场景快照的传感器。')
      }
      if (!faultChannel(info.value.scene.nativeSensors, plan.kind, info.value.ego.actorId)) {
        throw new Error('当前原生场景未绑定所选传感器，请核对自车和传感器后重新采集。')
      }
    }
    return { plan, error: '' }
  } catch (e) { return { error: e instanceof Error ? e.message : String(e) } }
})
const algorithm = computed(() => catalogue.algorithms.items?.find(row => row.id + '@' + row.detail === draft.algorithm))
const rule = computed(() => rules.value.find(row => row.id === draft.rule))
const params = computed(() => parameters(version.value, current.value.to, asset.value))
/** 传感器参数编辑：改帧率/视场/量程/噪声，保存任务时先应用到引擎并回读核对，再冻结进任务。 */
const sensorEdits = reactive<Record<string, number>>({})
const sensorApplyError = ref('')
const sensorApplyNotice = ref('')
function editKey(row: { sensorKind?: string; sensorKey?: string }) { return row.sensorKind + ':' + row.sensorKey }
const sensorOverrides = computed(() => {
  const byKind = new Map<string, Record<string, number | string>>()
  for (const row of parameters(version.value, 'sensors', assetFor('sensor'))) {
    if (!row.sensorKind || !row.sensorKey || row.numeric === undefined) continue
    const edited = sensorEdits[editKey(row)]
    if (edited === undefined || edited === row.numeric) continue
    const entry = byKind.get(row.sensorKind) ?? { kind: row.sensorKind }
    entry[row.sensorKey] = edited
    byKind.set(row.sensorKind, entry)
  }
  return [...byKind.values()]
})
async function applySensorOverridesToEngine() {
  for (const override of sensorOverrides.value) {
    const body = { sensor_type: override.kind, enabled: true, fault: 'none', dropout: 0,
      ...(override.frequencyHz !== undefined ? { fps: override.frequencyHz } : {}),
      ...(override.fovDeg !== undefined ? { fov: override.fovDeg } : {}),
      ...(override.rangeM !== undefined ? { range: override.rangeM } : {}),
      noise: typeof override.noiseSigma === 'number' ? override.noiseSigma : 0 }
    const response = await fetch('/engine-api/sensor', { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    if (!response.ok) throw new Error('传感器应用请求失败（' + response.status + '），引擎可能未连接')
    const accepted = await response.json() as { operation?: { id?: string } }
    const opId = accepted.operation?.id
    if (!opId) throw new Error('传感器应用未返回操作编号')
    const deadline = Date.now() + 30000
    for (;;) {
      const poll = await fetch('/engine-api/operations')
      type Op = { id: string; status: string;
        result?: { ok?: boolean; readback?: Record<string, string>; error?: string } }
      const queue = (await poll.json() as { queue?: { history?: Op[]; current?: Op | null; waiting?: Op[] } }).queue ?? {}
      const op = [...(queue.history ?? []), ...(queue.current ? [queue.current] : []), ...(queue.waiting ?? [])]
        .find(item => item.id === opId)
      if (op && (op.status === 'finished' || op.status === 'failed' || op.status === 'done')) {
        if (op.status === 'failed' || op.result?.ok === false) {
          throw new Error('传感器应用失败：' + (op.result?.error ?? op.status))
        }
        const readback = op.result?.readback ?? {}
        const checks: [string, number][] = []
        if (typeof override.frequencyHz === 'number') {
          checks.push(override.kind === 'lidar'
            ? ['rotation_frequency', override.frequencyHz]
            : ['sensor_tick', 1 / override.frequencyHz])
        }
        if (typeof override.fovDeg === 'number') {
          checks.push([override.kind === 'camera' ? 'fov' : 'horizontal_fov', override.fovDeg])
        }
        if (typeof override.rangeM === 'number' && (override.kind === 'lidar' || override.kind === 'radar')) {
          checks.push(['range', override.rangeM])
        }
        for (const [attr, target] of checks) {
          const actual = Number(readback[attr])
          if (!Number.isFinite(actual) || Math.abs(actual - target) > Math.max(1e-6, Math.abs(target) * 0.01)) {
            throw new Error(override.kind + ' ' + attr + ' 回读 ' + readback[attr] + ' 与目标 ' + target + ' 不一致，未应用')
          }
        }
        break
      }
      if (Date.now() > deadline) throw new Error('传感器应用超时，未确认回读')
      await new Promise(resolve => setTimeout(resolve, 300))
    }
  }
}
const extra = computed(() => resources.value.filter(row => row.type !== 'vehicle' && draft[row.type] === row.id))
const dynamicsBinding = computed<DynamicsBinding | null>(() => draft.vehicle && draft.vehicleVersion > 0
  ? dynamicsBindingOf(draft.vehicle, draft.vehicleVersion) : null)
const dynamicsVersioned = computed(() => {
  const asset = assetFor('vehicle')
  return asset && draft.vehicleVersion > 0
    ? dynamicsProfileVersions(asset).find(row => row.version === draft.vehicleVersion) : undefined
})
const dynamicsProfile = computed(() => dynamicsVersioned.value?.profile ?? null)
const dynamicsSummary = computed(() => dynamicsProfile.value
  ? dynamicsProfileSummary(dynamicsProfile.value) : '')
const dynamicsNotice = ref('')
function bindDynamics(binding: DynamicsBinding | null) {
  draft.vehicle = binding?.id ?? ''
  draft.vehicleVersion = binding?.version ?? 0
  dynamicsNotice.value = binding
    ? `已冻结绑定动力学档案 v${binding.version}，档案后续升版不影响本次任务。` : ''
}
/** 引擎回读动力学真数（status.ego.geometry.dynamics），缺失时 DynamicsConfig 退回档案值/工程默认值。 */
const dynamicsReadback = computed<DynamicsReadback | undefined>(() => {
  const geometry = live.status?.connected ? live.status.ego?.geometry : undefined
  const value = geometry?.dynamics
  if (!value || typeof value !== 'object') return undefined
  // 质心绝对值换算需要几何回读 cg 高度，与 dynamics 一并下发。
  const cgHeight = geometry?.cg_height_m
  return { ...(value as DynamicsReadback),
    ...(typeof cgHeight === 'number' ? { cg_height_m: cgHeight } : {}) }
})
const weatherNames: Record<string, string> = {
  clear: '晴天', cloudy: '多云', rain: '降雨', fog: '大雾', snow: '降雪', dust: '扬尘',
}
const envWeather = ref('clear')
const envFriction = ref(0.8)
const envBusy = ref(false)
watch(() => assetFor('environment'), asset => {
  if (!asset) return
  if (typeof asset.config.weather === 'string') envWeather.value = asset.config.weather
  if (typeof asset.config.friction === 'number') envFriction.value = asset.config.friction
})
async function applyEnvironment() {
  if (envBusy.value) return
  envBusy.value = true
  dynamicsError.value = ''
  try {
    const config = { weather: envWeather.value, friction: envFriction.value }
    const existing = assetFor('environment')
    const saved = existing
      ? await api.updateResource(existing.id, { name: existing.name, config, expectedVersion: existing.version })
      : await api.createResource({ type: 'environment', name: `环境档案 · ${weatherNames[envWeather.value] ?? envWeather.value} · 路面摩擦 ${envFriction.value}`, config })
    resources.value = [...resources.value.filter(row => row.id !== saved.id), saved]
    draft.environment = saved.id
  } catch (e) {
    dynamicsError.value = e instanceof Error ? e.message : String(e)
  } finally { envBusy.value = false }
}
const dynamicsBusy = ref(false)
const dynamicsError = ref('')
const sceneMassKg = computed(() => {
  const physics = info.value.ego.physics as Record<string, unknown> | undefined
  const value = physics?.massKg
  return typeof value === 'number' ? value : undefined
})
const sceneFriction = computed(() => {
  const asset = assetFor('environment')
  const value = asset ? asset.config.friction : info.value.environment.roadFriction
  return typeof value === 'number' ? value : undefined
})
async function applyDynamics(payload: { profileId: string; profileVersion: number; model: string;
  massKg: number; params: NativeDynamicsParams; source: string; targetCarlaVersion: TargetCarlaVersion }) {
  const config = nativeDynamicsSettings(payload.model, payload.params, payload.source, payload.targetCarlaVersion)
  if (!config || dynamicsBusy.value) return
  dynamicsBusy.value = true
  dynamicsError.value = ''
  try {
    const existing = resources.value.find(row => row.id === payload.profileId)
    const saved = existing
      ? await api.updateResource(existing.id, { name: existing.name, config, expectedVersion: existing.version })
      : await api.createResource({ type: 'vehicle', name: `动力学档案 · ${payload.model.includes('patrol') ? '越野型多用途车' : '纯电轿车'} · ${Object.keys(payload.params).length}项参数`, config })
    resources.value = [...resources.value.filter(row => row.id !== saved.id), saved]
    draft.vehicle = saved.id
    draft.vehicleVersion = saved.version
    dynamicsNotice.value = existing
      ? saved.version > existing.version
        ? `动力学档案已保存并升版：v${existing.version} → v${saved.version}，本次任务冻结绑定 v${saved.version}。`
        : `动力学档案已保存为 v${saved.version}（版本未递增，请核对后端回执），本次任务冻结绑定 v${saved.version}。`
      : `动力学档案已新建为 v${saved.version}，本次任务冻结绑定 v${saved.version}。`
  } catch (e) {
    dynamicsError.value = e instanceof Error ? e.message : String(e)
  } finally { dynamicsBusy.value = false }
}
const trafficSceneBound = computed(() => info.value.native && typeof info.value.digest === 'string'
  && /^[0-9a-f]{64}$/.test(info.value.digest))
const trafficBlocked = computed(() => {
  if (!allowed.value || props.mode !== 'single-ai') return '当前模式或能力不可执行同场交通。'
  if (!trafficSceneBound.value) return '绑定带道路数据摘要的原生场景版本后可编辑。'
  if (extra.value.length || fault.effect) return '同场交通暂不支持传感器/环境附加资源或传感器故障，请取消冲突配置；动力学档案为正式任务必填绑定。'
  return ''
})
const trafficError = computed(() => {
  if (!traffic.value) return ''
  if (trafficBlocked.value) return trafficBlocked.value
  try { readTrafficPlan(traffic.value); return '' } catch (cause) { return cause instanceof Error ? cause.message : String(cause) }
})
const source = computed(() => asset.value ? '资源库 · ' + displayName(asset.value.name, '已选资源档案') + ' · 第 ' + asset.value.version + ' 版'
  : version.value ? (info.value.native ? '仿真引擎原生采集' : '场景编辑器') + ' · ' + version.value.version : '尚未选择场景版本')
const warning = computed(() => {
  if (!version.value) return ''
  if (!info.value.native) return '当前仅可执行已采集的仿真引擎原生场景版本，编辑场景仅可保存为测试计划。'
  if (!info.value.digest) return '当前原生场景缺少道路数据摘要，请更新网关并重新采集。'
  if (!dynamicsProfile.value) return '未绑定动力学档案：正式任务必须绑定动力学档案（冻结版本）后才能保存/创建 Run，请在「动力学」页签选择或新建。'
  if (dynamicsProfile.value.blueprintId !== info.value.ego.typeId) return '动力学档案与原生场景的车辆蓝图不一致，禁止创建 Run。'
  if (extra.value.length) return '传感器/环境外加资源版本仅可保存，当前网关无法应用和回读，禁止创建 Run。'
  return ''
})

/** 单功能入口只提示本功能相关警告，不把其他功能的未绑定状态堆进来。 */
const shownWarning = computed(() => {
  if (!warning.value || !single.value || preview.value || active.value) return warning.value
  const to = trafficTab.value ? 'traffic' : current.value.slot === 'dynamics' ? 'dynamics' : current.value.to
  if (to === 'scenarios') return /仅可执行|缺少道路/.test(warning.value) ? warning.value : ''
  if (to === 'vehicles' || to === 'dynamics') return /动力学|蓝图/.test(warning.value) ? warning.value : ''
  if (to === 'sensors' || to === 'environments') return /外加资源/.test(warning.value) ? warning.value : ''
  return ''
})
/** 主展示中文化：英文场景/算法/资源名译为中文描述，原始标识只进详情折叠。 */
function displayName(name: string | undefined, fallback: string): string {
  if (!name) return fallback
  const known: Record<string, string> = {
    'City Intersection Cruise': '城市路口巡航场景',
    'CARLA PID基准（非被测AI）': '仿真引擎比例积分微分基准（非被测智能算法）',
    'CARLA PID基准': '仿真引擎比例积分微分基准',
    'CARLA 提前制动PID基准（非被测AI）': '仿真引擎提前制动基准（非被测智能算法）',
  }
  if (known[name]) return known[name]
  if (/[\u4e00-\u9fff]/.test(name)) return name.replace(/CARLA/g, '仿真引擎')
  if (/intersection/i.test(name)) return '城市路口场景'
  if (/cruise|highway/i.test(name)) return '道路巡航场景'
  if (/pid/i.test(name)) return '比例积分微分基准算法'
  return fallback
}
const rows = computed(() => props.cards.map(card => {
  const type = slots[card.to]
  const chosen = type && assetFor(type)
  const label = type === 'vehicle' ? dynamicsProfile.value && chosen
      ? displayName(chosen.name, '动力学档案') + ' · 冻结 v' + draft.vehicleVersion + ' · ' + dynamicsSummary.value
      : '未绑定动力学档案（正式任务必须绑定）'
    : type ? chosen ? displayName(chosen.name, '已选资源档案') + ' · 第 ' + chosen.version + ' 版' : '沿用场景版本'
    : card.to === 'scenarios' ? scenario.value && version.value && displayName(scenario.value.name, '已选测试场景') + ' · 第 ' + version.value.version + ' 版'
    : card.to === 'algorithms' ? algorithm.value && displayName(algorithm.value.name, '已选算法') + ' · ' + String(algorithm.value.detail).replace(/^v/, '第 ') + ' 版'
    : card.to === 'evaluation-rules' ? rule.value && '第 ' + rule.value.version + ' 版 · ' + rule.value.metrics.length + ' 项指标'
    : '服务和策略版本未绑定'
  return { title: card.title, label: label || '待选择' }
}))
const restoredRows = computed(() => {
  const row = task.value
  if (!row) return []
  const refs = (row.executionConfig.resourceVersions ?? []) as { id: string; version: number; type: string }[]
  const typeLabel: Record<string, string> = { vehicle: '车辆档案', sensor: '传感器档案', environment: '环境档案' }
  return [
    ['项目', '已绑定所属项目'], ['场景版本', '已绑定所选场景版本'], ['算法版本', '已绑定所选算法版本'],
    ['评价目标', '已绑定评价规则 · 第 ' + row.evaluationConfig.ruleVersion + ' 版'],
    ['动力学档案', refs.filter(item => item.type === 'vehicle')
      .map(item => '冻结绑定 v' + item.version).join('、') || '未绑定（旧任务，正式任务必须绑定）'],
    ['附加资源', refs.filter(item => item.type !== 'vehicle')
      .map(item => (typeLabel[item.type] || '资源档案') + ' · 第 ' + item.version + ' 版').join('、') || '无'],
    ['传感器故障', describeFault(row.executionConfig.faults)],
  ]
})
/** 每页签独立内容：用途说明与左侧舞台摘要随页签切换，不再所有页签共用车辆画面。 */
const tabPurpose: Record<string, string> = {
  vehicles: '选车型档案并核对几何；质量/扭矩等参数在「动力学」页签改。',
  scenarios: '选测试场景与已校验版本，决定地图、自车和传感器快照。',
  algorithms: '选被测算法注册版本，绑定后随任务冻结。',
  sensors: '改传感器帧率/视场/量程/噪声，保存时写入引擎并回读；可注入故障。',
  environments: '选天气与路面摩擦档案（暂不写入引擎，运行时沿用世界天气）。',
  dynamics: '改动力学参数并冻结绑定档案，Run 初始化写入引擎回读。',
  'evaluation-rules': '选测评规则版本，决定指标与通过判定。',
}
const vehicleStage = computed(() => trafficTab.value || current.value.to === 'vehicles' || current.value.slot === 'dynamics')
const stageRows = computed<[string, string][]>(() => {
  const to = current.value.to
  if (trafficTab.value) return [['同场交通', traffic.value ? traffic.value.actors.length + ' 个参与者' : '未启用'],
    ['场景', scenario.value ? displayName(scenario.value.name, '已选场景') : '待选择']]
  if (to === 'scenarios') return [
    ['场景', scenario.value ? displayName(scenario.value.name, '已选场景') : '待选择'],
    ['版本', version.value ? version.value.version + ' · ' + version.value.mapId : '待选择'],
    ['来源', version.value ? (info.value.native ? '引擎原生采集' : '场景编辑器') : '—'],
    ['自车', info.value.ego.typeId === 'vehicle.nissan.patrol' ? '越野型多用途车' : version.value ? '纯电轿车' : '—'],
    ['传感器', Array.isArray(info.value.scene.nativeSensors) ? info.value.scene.nativeSensors.length + ' 路' : '沿用快照']]
  if (to === 'algorithms') return [
    ['算法', algorithm.value ? displayName(algorithm.value.name, '已选算法') : '待选择'],
    ['版本', algorithm.value ? String(algorithm.value.detail).replace(/^v/, '第 ') + ' 版' : '—'],
    ['绑定', algorithm.value ? '随任务冻结' : '未绑定']]
  if (to === 'sensors') return [
    ['传感器', params.value.length ? '已绑定参数 ' + params.value.length + ' 项' : '无参数'],
    ['已修改', sensorOverrides.value.length + ' 路'],
    ['故障注入', fault.effect ? '已启用' : '未启用']]
  if (to === 'environments') return [
    ['天气档案', weatherNames[envWeather.value] ?? envWeather.value],
    ['路面摩擦', String(envFriction.value)],
    ['生效', '暂不写入引擎']]
  if (to === 'evaluation-rules') return [
    ['规则', rule.value ? '第 ' + rule.value.version + ' 版' : '待选择'],
    ['指标', rule.value ? rule.value.metrics.length + ' 项' : '—'],
    ['必需指标', rule.value ? (rule.value.required.join('、') || '无') : '—']]
  return []
})
const ready = computed(() => allowed.value && !trafficError.value && !plannedFault.value.error && draft.name.trim() && project.value && scenario.value && version.value
  && algorithm.value && rule.value && !loading.value && !reading.value && !loadError.value && !versionError.value
  && !!dynamicsProfile.value
  && (['sensor', 'environment'] as const).every(type => !draft[type] || !!assetFor(type)))
async function apply() {
  if (busy.value || !ready.value || !rule.value || !props.registry) return
  sensorApplyError.value = ''
  if (sensorOverrides.value.length) {
    try {
      await applySensorOverridesToEngine()
      sensorApplyNotice.value = '传感器参数已应用到引擎并回读核对，随任务冻结；Run 初始化时再次核对。'
    } catch (e) {
      sensorApplyError.value = e instanceof Error ? e.message : String(e)
      return
    }
  }
  const selection: TaskSelection = {
    scenarioId: draft.scene, registryHash: props.registry.sha256,
    input: { name: draft.name.trim(), projectId: draft.project, scenarioVersionId: draft.version, algorithmVersionId: draft.algorithm,
      executionConfig: { executionTarget: 'carla-gateway', mode: props.mode,
        ...(plannedFault.value.plan ? { faults: plannedFault.value.plan } : {}),
        ...(traffic.value ? { trafficPlan: readTrafficPlan(traffic.value) } : {}),
        ...(dynamicsBinding.value ? { dynamicsBinding: singleDynamicsBinding(dynamicsBinding.value) } : {}),
        ...(sensorOverrides.value.length ? { sensorOverrides: sensorOverrides.value } : {}),
        resourceVersions: [...(dynamicsBinding.value ? [dynamicsBinding.value] : []),
          ...extra.value.map(({ id, version, type }) => ({ id, version, type }))] },
      evaluationConfig: { ruleId: rule.value.id, ruleVersion: rule.value.version } },
  }
  preview.value = true
  await persist(selection)
  if (task.value) {
    void catalogue.tasks.load()
    // 省略操作：应用成功后自动做只读预检，用户只需再点「创建绑定 Run」。
    await preflight()
  }
}
</script>

<template>
  <ElDialog :model-value="visible" :title="testModes[mode] + ' · ' + (active ? '任务核对' : preview ? '草稿预览' : trafficTab ? '同场交通' : current.title + '配置')"
    width="88vw" top="6vh" class="composer-dialog" modal-class="composer-overlay" append-to-body destroy-on-close :show-close="!busy"
    :close-on-click-modal="!busy" :close-on-press-escape="!busy" @update:model-value="!$event && close()">
    <div class="composer split" data-testid="bench-task">
      <section class="stage-col" aria-label="页签舞台">
        <VehiclePreview3D v-if="vehicleStage || preview || active" class="stage-preview" :model="stagePreview.model"
          :highlight="stagePreview.highlight" :label="stagePreview.label" :values="stagePreview.values" />
        <div v-else class="stage-panel" :data-tab="current.to">
          <div v-if="current.to === 'scenarios'" class="scene-demo" data-testid="scene-demo" aria-label="场景演示画面">
            <span class="scene-demo-chip">场景演示 · 示意画面，非引擎实时画面</span>
            <strong>{{ scenario ? displayName(scenario.name, '已选场景') : '待选择场景' }}</strong>
            <small>{{ version ? '地图 ' + version.mapId + ' · 第 ' + version.version + ' 版' : '在右侧选择场景与已校验版本' }}</small>
          </div>
          <h3>{{ current.title }}</h3>
          <p>{{ tabPurpose[current.to] }}</p>
          <dl><template v-for="[k, v] in stageRows" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></template></dl>
        </div>
        <p class="stage-hud">{{ testModes[mode] }} · {{ active ? '任务核对' : preview ? '草稿预览' : trafficTab ? '同场交通' : current.title + '配置' }}</p>
      </section>
      <aside class="panel-col">
      <p v-if="!allowed" role="alert">{{ status?.reason || '能力注册表不可用，无法保存或执行。' }}
        <template v-if="mode === 'hil'">硬件未接入，只能标记软件在环。</template></p>
      <p v-else-if="!single" class="muted head-line">{{ status?.reason }} · {{ registry?.version }}<template v-if="autoFilled && !preview && !active"> · 已按常用默认自动填入，可直接应用，也可逐项修改</template></p>
      <template v-if="!preview && !active">
        <div v-if="!single" class="task-head">
          <label><span>任务名称</span><input v-model="draft.name" aria-label="任务名称" placeholder="输入本次测试名称" /></label>
          <label><span>所属项目</span><select v-model="draft.project" aria-label="所属项目"><option value="">选择项目</option>
            <option v-for="item in catalogue.projects.items" :key="item.id" :value="item.id">{{ item.name }} · {{ item.detail }}</option>
          </select></label>
        </div>
        <nav v-if="!single"><button v-for="(card, index) in cards" :key="card.title" type="button" :aria-pressed="index === tab" @click="tab = index">{{ card.title }}</button>
          <button v-if="mode === 'single-ai'" type="button" :aria-pressed="trafficTab" @click="tab = cards.length">同场交通{{ traffic ? ' · ' + traffic.actors.length : '' }}</button>
        </nav>
        <div v-show="trafficTab" v-if="mode === 'single-ai'" class="editor">
          <TrafficPlanEditor v-model="traffic" :blocked="trafficBlocked" :scene-bound="trafficSceneBound" @scene="tab = 1" />
        </div>
        <div v-if="!trafficTab" class="editor">
          <p class="tab-purpose">{{ current.title }}：{{ tabPurpose[current.slot === 'dynamics' ? 'dynamics' : current.to] }}</p>
          <div v-if="current.to === 'scenarios'" class="pair">
            <label>场景<select v-model="draft.scene" aria-label="场景"><option value="">选择场景</option>
              <option v-for="item in catalogue.scenarios.items" :key="item.id" :value="item.id">{{ item.name }} · {{ item.detail }}</option>
            </select></label>
            <label>已校验版本<select v-model="draft.version" aria-label="已校验版本" :disabled="!versions.length">
              <option value="">{{ reading ? '读取中…' : draft.scene && !versions.length ? '无有效版本' : '选择版本' }}</option>
              <option v-for="item in versions" :key="item.id" :value="item.id">{{ item.version }} · {{ item.mapId }}</option>
            </select></label>
          </div>
          <dl v-if="current.to === 'scenarios' && version" class="tab-summary">
            <dt>地图</dt><dd>{{ version.mapId }}</dd>
            <dt>来源</dt><dd>{{ info.native ? '引擎原生采集' : '场景编辑器（仅可保存计划）' }}</dd>
            <dt>自车</dt><dd>{{ info.ego.typeId === 'vehicle.nissan.patrol' ? '越野型多用途车' : '纯电轿车' }}</dd>
            <dt>传感器</dt><dd>{{ Array.isArray(info.scene.nativeSensors) ? info.scene.nativeSensors.length + ' 路原生传感器' : '沿用场景快照' }}</dd>
          </dl>
          <button v-if="!single && mode === 'single-ai' && current.to === 'scenarios'" type="button" class="confirm" @click="tab = cards.length">
            同场交通 · 跟车制动、行人横穿、逆行与混合交通 →
          </button>
          <template v-else-if="current.to === 'algorithms'">
            <label>注册版本<select v-model="draft.algorithm" aria-label="算法版本"><option value="">选择算法模型</option>
              <option v-for="item in catalogue.algorithms.items" :key="item.id" :value="item.id + '@' + item.detail">{{ item.name }} · {{ item.detail }}</option>
            </select></label>
            <dl v-if="algorithm" class="tab-summary">
              <dt>已选算法</dt><dd>{{ displayName(algorithm.name, '已选算法') }}</dd>
              <dt>版本</dt><dd>{{ String(algorithm.detail).replace(/^v/, '第 ') }} 版 · 随任务冻结</dd>
              <dt>说明</dt><dd>注册版本不代表已接入引擎，运行前预检核对契约。</dd>
            </dl>
            <p v-else class="muted">未绑定算法：正式任务保存前必须选择注册版本。</p>
          </template>
          <template v-else-if="current.to === 'evaluation-rules'">
            <label>测评规则<select v-model="draft.rule" aria-label="测评规则"><option value="">选择规则版本</option>
              <option v-for="item in rules" :key="item.id" :value="item.id">{{ item.version }} · {{ item.note || item.id }}</option>
            </select></label>
            <p v-if="rule">{{ rule.metrics.length }} 项指标 · 必需 {{ rule.required.join('、') || '无' }}</p>
            <ul v-if="rule" class="metric-list" aria-label="指标列表">
              <li v-for="m in rule.metrics" :key="m">{{ m }}<span v-if="rule.required.includes(m)"> · 必需</span></li>
            </ul>
          </template>
          <template v-else-if="current.slot === 'dynamics'">
            <DynamicsConfig :resources="resources" :selected-id="draft.vehicle"
              :selected-version="draft.vehicleVersion || undefined" hide-preview
              :ego-type-id="typeof info.ego.typeId === 'string' ? info.ego.typeId : undefined"
              :native="info.native" :scene-mass-kg="sceneMassKg" :friction="sceneFriction"
              :readback="dynamicsReadback"
              :busy="dynamicsBusy" @apply="applyDynamics" @bind="bindDynamics"
              @clear="bindDynamics(null)"
              @preview-change="dynamicsPreview = $event" />
            <p v-if="dynamicsError" role="alert">动力学档案保存失败：{{ dynamicsError }}</p>
            <p v-else-if="dynamicsNotice" role="status">{{ dynamicsNotice }}</p>
            <p v-else-if="dynamicsProfile">已冻结绑定动力学档案 v{{ draft.vehicleVersion }} · {{ dynamicsSummary }} · {{ dynamicsProfile.source }}，随任务草稿冻结。</p>
            <p v-else role="alert">未绑定动力学档案：正式任务必须绑定后才能保存，请选择已有档案（含历史版复现）或新建保存。</p>
          </template>
          <template v-else-if="kind">
            <DynamicsProfileSelect v-if="kind === 'vehicle'" :resources="resources"
              :model-value="dynamicsBinding" label="动力学档案" :loading="loading"
              :blueprint-id="info.native && typeof info.ego.typeId === 'string' ? info.ego.typeId : undefined"
              @update:model-value="bindDynamics" />
            <label v-else>{{ current.title }}来源<select v-model="draft[kind]" :aria-label="current.title + '来源'">
              <option value="">默认沿用场景快照</option>
              <option v-for="item in resources.filter(row => row.type === kind)" :key="item.id" :value="item.id">
                {{ displayName(item.name, current.title + '档案') }} · 第 {{ item.version }} 版 · {{ readDynamics(item.config) ? '动力学档案' : '仅保存计划，不写入引擎' }}
              </option>
            </select></label>
            <p v-if="kind === 'sensor'" class="explain">帧率、视场角、量程、噪声可以直接改：点「应用到新任务」时先把改动写入引擎传感器并回读核对，
              核对通过才保存任务并冻结参数，Run 初始化时再次核对回读。安装位置去场景编辑改。
              相机量程、雷达噪声引擎无对应属性，只随任务登记、不冒充已应用。</p>
            <p v-if="kind === 'sensor' && sensorOverrides.length" role="status">已修改 {{ sensorOverrides.length }} 路传感器参数，保存时应用到引擎。</p>
            <p v-if="kind === 'sensor' && sensorApplyNotice" role="status">{{ sensorApplyNotice }}</p>
            <p v-if="kind === 'sensor' && sensorApplyError" role="alert">传感器未应用，任务未保存：{{ sensorApplyError }}</p>
            <p v-else-if="kind === 'environment'" class="explain">「未接入实测」的意思：天气和路面摩擦现在只能存成档案随任务保存，
              还不会写进仿真引擎、也没有回读核对；真正运行时用的是场景采集时的世界天气。
              所以在这里改天气/摩擦，不会改变画面，也不会改变轮胎抓地。等引擎写入和回读接通后，这里才会真正生效。</p>
            <p v-else>{{ source }} · 未写入引擎<span v-if="kind === 'vehicle'"> · 车辆和动力学共用资源版本，未标定 · 左侧为车型几何预览</span></p>
            <p v-if="asset">{{ resourceCapabilitySummary(asset) }}</p>
            <p v-else-if="kind === 'vehicle' && version" :title="String(info.ego.typeId || info.ego.model || '') || undefined">车型 {{ info.ego.typeId === 'vehicle.nissan.patrol' ? '越野型多用途车' : '纯电轿车' }}</p>
            <dl v-if="kind === 'vehicle'" class="tab-summary">
              <dt>车型</dt><dd>{{ info.ego.typeId === 'vehicle.nissan.patrol' ? '越野型多用途车' : '纯电轿车' }}（由场景快照决定，换车型需换场景）</dd>
              <dt>几何</dt><dd>长 {{ stagePreview.values.lengthM }} 米 · 宽 {{ stagePreview.values.widthM }} 米 · 高 {{ stagePreview.values.heightM }} 米 · 轴距 {{ stagePreview.values.wheelbaseM }} 米</dd>
            </dl>
            <button v-if="!single && kind === 'vehicle'" type="button" class="confirm" @click="tab = cards.findIndex(c => c.slot === 'dynamics')">去动力学页签改质量/扭矩/制动参数 →</button>
            <ul v-if="params.length" class="param-list" aria-label="参数列表">
              <li v-for="(row, index) in params" :key="index">
                <div class="param-main"><span class="param-name">{{ row.label }}</span>
                  <span class="leader" aria-hidden="true"></span>
                  <span v-if="row.sensorKind && row.numeric !== undefined" class="param-edit">
                    <input type="number" :aria-label="row.label" :min="row.min" :max="row.max" :step="row.step"
                      :value="sensorEdits[editKey(row)] ?? row.numeric"
                      @change="sensorEdits[editKey(row)] = Number(($event.target as HTMLInputElement).value)" />
                    <small>{{ row.unit }}</small></span>
                  <strong v-else>{{ row.value }}<small v-if="row.unit && row.unit !== '—'"> {{ row.unit }}</small></strong></div>
                <p class="param-sub">可调范围 {{ row.range }} · 默认 {{ row.fallback }} · 来源 {{ row.source }} · {{ row.effect }}</p>
              </li>
            </ul>
            <p v-else-if="kind === 'sensor' || kind === 'environment'" class="muted">当前场景版本没有可显示的{{ current.title }}参数，请先在场景库选择已采集的场景版本。</p>
            <template v-if="kind === 'environment'">
              <div class="pair">
                <label>天气<select v-model="envWeather" aria-label="天气">
                  <option v-for="(label, w) in weatherNames" :key="w" :value="w">{{ label }}</option>
                </select></label>
                <label>路面摩擦系数（0.1–0.9，仅存档案）
                  <input v-model.number="envFriction" type="range" aria-label="路面摩擦滑杆" min="0.1" max="0.9" step="0.05" />
                  <input v-model.number="envFriction" type="number" aria-label="路面摩擦" min="0.1" max="0.9" step="0.05" />
                </label>
              </div>
              <button type="button" class="confirm" :disabled="envBusy" @click="applyEnvironment">保存为环境档案（暂不写入引擎）</button>
              <p class="muted">保存后只是多一份环境档案随任务冻结，不会改变正在运行的世界；光照、能见度也只是随档案登记。</p>
              <p v-if="dynamicsError" role="alert">环境档案保存失败：{{ dynamicsError }}</p>
            </template>
            <fieldset v-if="kind === 'sensor' && mode === 'single-ai'">
              <legend>算法输入故障 · 隔离软件测试</legend>
              <div class="pair">
                <label>故障类型<select v-model="fault.effect" aria-label="故障类型">
                  <option value="">未启用（默认）</option>
                  <option v-for="(title, key) in faultLabels" :key="key" :value="key">{{ title }}</option>
                </select></label>
                <template v-if="fault.effect">
                  <label>目标通道<select v-model="fault.kind" aria-label="故障通道">
                    <option value="">选择原生传感器</option>
                    <option v-for="(title, key) in sensorLabels" :key="key" :value="key"
                      :disabled="fault.effect === 'soiling' && key !== 'lidar'">{{ title }}</option>
                  </select></label>
                  <label>起始步（{{ firstFaultStep }}–239，默认 {{ firstFaultStep }}）
                    <input v-model.number="fault.startStep" aria-label="起始步" type="number" :min="firstFaultStep" max="239" step="1" />
                  </label>
                  <label>持续步数（默认 1，末步 ≤239）
                    <input v-model.number="fault.length" aria-label="持续步数" type="number" min="1" step="1"
                      :max="stopFault ? 1 : 240 - Number(fault.startStep)" :disabled="stopFault" />
                  </label>
                  <label v-if="fault.effect === 'range'">量程上限 (0, 1000] m
                    <input v-model.number="fault.maxRangeM" type="number" aria-label="量程上限" min="0" max="1000" step="any" placeholder="必填，单位 m" />
                  </label>
                  <label v-if="fault.effect === 'occlusion'">前向遮挡半角 (0, 180]°
                    <input v-model.number="fault.halfAngleDeg" type="number" aria-label="遮挡半角" min="0" max="180" step="any" placeholder="必填，单位 °" />
                  </label>
                  <label v-if="fault.effect === 'delay'">交付延迟（1–40 ms，整数）
                    <input v-model.number="fault.delayMs" type="number" aria-label="交付延迟" min="1" max="40" step="1" placeholder="必填，单位 ms" />
                  </label>
                  <label v-if="fault.effect === 'distortion'">径向距离倍率 [0.5, 1.5]，不含 1
                    <input v-model.number="fault.rangeScale" type="number" aria-label="径向距离倍率" min="0.5" max="1.5" step="any" placeholder="必填，无量纲" />
                  </label>
                  <label v-if="fault.effect === 'soiling'">反射强度保留比例 [0, 1)
                    <input v-model.number="fault.transmission" type="number" aria-label="反射强度保留比例" min="0" max="1" step="any" placeholder="必填，无量纲" />
                  </label>
                </template>
              </div>
              <p v-if="stopFault" role="alert">失灵或丢帧触发全制动并锁停，持续步数固定为 1。</p>
              <p v-else-if="fault.effect === 'delay'" role="alert">整组输入延后交付，算法截止时间不变。超时可能触发制动。</p>
              <p v-else-if="fault.effect === 'freeze'">保持冻结开始前一步的测量内容，观测时钟仍为当前步。</p>
              <p v-else-if="fault.effect === 'soiling'">仅对激光雷达全视场反射强度施加统一衰减。</p>
              <p v-if="fault.effect">合成软件注入，非传感器实测故障。第 0 步用于准备。保留原始数据，修改传感器 REST 算法的输入。平台预检和网关初始化分别核验隔离开关。</p>
            </fieldset>
          </template>
          <p v-if="!single" class="muted">{{ current.value }} · {{ current.message }} · 全部配置在本仿真大屏弹层内完成，独立页面仅保留档案与版本管理。</p>
        </div>
        <p v-if="loading" role="status">正在读取资源和评价规则…</p>
        <p v-if="loadError || versionError || catalogue.projects.error || catalogue.scenarios.error || catalogue.algorithms.error" role="alert">
          {{ loadError || versionError || catalogue.projects.error || catalogue.scenarios.error || catalogue.algorithms.error }}
        </p>
      </template>
      <template v-else>
        <template v-if="restoring">
          <strong>{{ task?.name || (busy ? '正在读取已保存任务…' : '无法还原任务') }}</strong>
          <dl v-if="task"><template v-for="[title, label] in restoredRows" :key="title"><dt>{{ title }}</dt><dd>{{ label }}</dd></template></dl>
        </template>
        <template v-else>
          <strong>{{ project?.name || draft.project }} / {{ draft.name }}</strong>
          <dl><template v-for="row in rows" :key="row.title"><dt>{{ row.title }}</dt><dd>{{ row.label }}</dd></template>
            <dt>传感器故障</dt><dd>{{ describeFault(plannedFault.plan) }}</dd>
          </dl>
          <p v-if="!active">应用将新建测试任务草稿，冻结所选版本。不会启动仿真或更改当前世界。</p>
        </template>
        <TrafficEvidence :plan="task?.executionConfig.trafficPlan ?? (restoring ? null : traffic)"
          :plan-hash="checked?.trafficHash" :decisions="checked?.trafficDecisions" />
        <p v-if="task">已回读任务确认 · 尚未向引擎写入</p>
        <details v-if="task"><summary>详情</summary><p>任务编号 {{ task.id }}</p></details>
        <p v-if="checked">配置快照已核对</p>
        <details v-if="checked"><summary>详情</summary><p>快照摘要 {{ checked.sha256 }}</p></details>
        <p v-if="run">已回读 Run 记录确认 · 尚未初始化和启动</p>
        <details v-if="run"><summary>详情</summary><p>运行编号 {{ run.id }}</p></details>
        <p v-else-if="checked && !uncertain">只读预检已核对版本。算法执行尚未验证，创建 Run 后请进入运行控制。</p>
        <p v-if="uncertain && !busy" role="alert">写入结果待核对，已禁止再次提交。</p>
        <nav v-if="active && !busy">
          <RouterLink :to="{ path: '/tasks', query: { select: taskId || undefined } }" @click="close">查看测试任务 →</RouterLink>
          <RouterLink v-if="run || warning || uncertain === 'run'" to="/closed-loop" @click="close">打开运行控制 →</RouterLink>
        </nav>
      </template>
      <p v-if="shownWarning" role="alert">{{ shownWarning }}</p>
      <p v-if="!restoring && trafficError && (!trafficTab || !trafficBlocked) && (!single || trafficTab || preview || active)" role="alert">{{ trafficError }}</p>
      <p v-if="!restoring && plannedFault.error && (!single || current.to === 'sensors' || preview || active)" role="alert">{{ plannedFault.error }}</p>
      <p v-if="preview && (task?.executionConfig.faults || (!restoring && plannedFault.plan))">
        隔离软件测试 · 合成注入，非传感器实测故障。当前仅配置计划，实际触发以 Run 逐帧回执为准。
      </p>
      <p v-if="dynamicsProfile && (!single || current.slot === 'dynamics' || current.to === 'vehicles' || preview || active)">动力学档案冻结 v{{ draft.vehicleVersion }} · {{ dynamicsSummary }} · {{ dynamicsProfile.source }}。Run 初始化时写入引擎并回读核对，停止时恢复原值；未改参数沿用蓝图。</p>
      <p v-else-if="!restoring && (!single || current.slot === 'dynamics' || current.to === 'vehicles' || preview || active)" role="alert">未绑定动力学档案：正式任务必须绑定动力学档案后才能保存。</p>
      <p v-if="single && !preview && !active && !ready" class="muted">本入口只配置{{ trafficTab ? '同场交通' : current.title }}，选择已保留在任务草稿中；补齐其他配置后可预览并应用到新任务。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      </aside>
    </div>
    <template #footer>
      <div class="actions">
        <button type="button" :disabled="busy" @click="close">{{ active ? '关闭' : '取消' }}</button>
        <button v-if="uncertain" type="button" :disabled="busy || (uncertain === 'task' && !taskId)" @click="reconcile">只读核对</button>
        <template v-else-if="active">
          <button type="button" :disabled="busy" @click="reset(); clearDraft(); close()">另建任务</button>
          <button v-if="!run && !checked" type="button" class="confirm" :disabled="busy || !allowed" @click="preflight">只读预检</button>
          <button v-else-if="!run" type="button" class="confirm" :disabled="busy || !allowed || !!warning" @click="create">创建绑定 Run</button>
        </template>
        <template v-else-if="preview && !restoring">
          <button type="button" :disabled="busy" @click="preview = false">返回编辑</button>
          <button type="button" class="confirm" :disabled="busy || !ready" @click="apply">应用到新任务</button>
        </template>
        <template v-else-if="!restoring">
          <button type="button" :disabled="busy || !ready" @click="preview = true">预览草稿</button>
          <button type="button" class="confirm" :disabled="busy || !ready" @click="apply">应用到新任务</button>
        </template>
      </div>
    </template>
  </ElDialog>
</template>

<style scoped>
/* 居中弹窗左右分屏：弹窗约占屏宽/屏高 88%，四周露出背后工作站；
   左侧三维车辆大画面常驻，右侧磨砂配置面板纵向滚动。
   标题/任务名/项目/页签全部压缩进右侧面板顶部小字区，不再占整排高度。 */
:global(.composer-overlay) { background: rgb(4 8 10 / 62%);
  backdrop-filter: blur(6px) saturate(1.15); }
:global(html:has(.admin-layout) .composer-dialog) { position: relative; margin: 6vh auto; padding: 0;
  width: 88vw; max-width: 88vw;
  height: 88dvh; display: flex; flex-direction: column; border-radius: 20px; overflow: hidden;
  box-shadow: 0 28px 80px rgb(0 0 0 / 55%), inset 0 1px 0 rgb(255 255 255 / 8%);
  backdrop-filter: blur(18px) saturate(1.35);
  background: radial-gradient(120% 130% at 30% 0%, rgb(26 36 42 / 92%) 0%, rgb(13 18 22 / 94%) 60%, rgb(9 13 16 / 96%) 100%); }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__header) { position: absolute; top: 0; right: 0; z-index: 6;
  padding: 12px; }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__headerbtn) { position: static;
  width: 40px; height: 40px; border-radius: 999px; display: grid; place-items: center;
  color: #eef6f1; background: rgb(10 16 19 / 72%); box-shadow: inset 0 0 0 1px rgb(255 255 255 / 14%); }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__headerbtn:hover) { color: #fff;
  background: rgb(24 36 40 / 88%); }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__close) { font-size: 20px; }
:global(.composer-dialog .el-dialog__title) { display: none; }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__body) { flex: 1; min-height: 0; padding: 0; }
:global(html:has(.admin-layout) .composer-dialog .el-dialog__footer) { position: absolute; right: 0; bottom: 0; z-index: 6;
  width: min(38%, 760px); padding: 12px 18px 16px;
  background: linear-gradient(transparent, rgb(10 15 18 / 88%) 38%); }
.composer.split { /* 弹窗恒为深色磨砂底，锁定深色文字变量，避免浅色主题深字压深底看不见 */
  --aw-color-text-primary: #eef6f1; --aw-color-text-secondary: #c3d2c8;
  --bench-muted: #9db3a6; --bench-line: rgb(255 255 255 / 16%);
  --bench-edge: rgb(255 255 255 / 14%); --bench-inset: rgb(255 255 255 / 7%);
  display: grid; grid-template-columns: minmax(0, 62fr) minmax(0, 38fr);
  height: 100%; overflow-wrap: anywhere; font-size: 13px; line-height: 1.6;
  color: var(--aw-color-text-primary); font-variant-numeric: tabular-nums; }
.stage-col { position: relative; min-width: 0; min-height: 0; }
.stage-preview { height: 100%; border-radius: 0; }
.stage-preview :deep(.stage) { height: 100%; }
.stage-panel { height: 100%; display: flex; flex-direction: column; justify-content: center; gap: 10px;
  padding: 48px 56px; background: radial-gradient(90% 90% at 30% 20%, rgb(38 58 66 / 55%), rgb(12 18 22 / 20%)); }
.stage-panel h3 { margin: 0; font-size: 34px; letter-spacing: .04em; }
.stage-panel p { color: var(--bench-muted); font-size: 14px; max-width: 520px; }
.stage-panel dl { display: grid; grid-template-columns: 110px 1fr; gap: 8px 18px; font-size: 15px; }
.stage-panel dt { color: var(--bench-muted); }
.stage-panel dd { margin: 0; font-weight: 650; }
.scene-demo { position: relative; height: 320px; border-radius: 16px; overflow: hidden; flex: none;
  background:
    linear-gradient(180deg, rgb(10 18 22 / 0%) 52%, rgb(6 10 12 / 78%) 100%),
    repeating-linear-gradient(90deg, rgb(38 56 66) 0 54px, rgb(26 40 48) 54px 108px, rgb(18 28 34) 108px 118px) top / 100% 47% no-repeat,
    linear-gradient(180deg, #3d5a68 0%, #263c44 47%, #20261f 47.2%, #141a16 100%);
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / 10%), 0 18px 44px rgb(0 0 0 / 45%); }
.scene-demo::before { content: ''; position: absolute; inset: 0;
  background:
    repeating-linear-gradient(180deg, rgb(245 247 240 / 90%) 0 30px, transparent 30px 66px) center 100% / 8px 54% no-repeat,
    linear-gradient(90deg, transparent 49.6%, rgb(245 247 240 / 0%) 49.6%),
    linear-gradient(180deg, #31383b, #171c1e);
  clip-path: polygon(45% 47%, 55% 47%, 88% 100%, 12% 100%); }
.scene-demo::after { content: ''; position: absolute; left: 0; right: 0; top: 0; height: 47%;
  background: radial-gradient(circle, rgb(255 214 150 / 50%) 1.6px, transparent 2.2px) 0 0 / 34px 26px repeat;
  border-bottom: 2px solid rgb(255 255 255 / 16%); }
.scene-demo-chip { position: absolute; top: 12px; left: 12px; z-index: 1; padding: 3px 10px; border-radius: 999px;
  font-size: 11px; color: #d9f2e2; background: rgb(8 16 12 / 66%); box-shadow: inset 0 0 0 1px rgb(255 255 255 / 16%); }
.scene-demo strong { position: absolute; left: 16px; bottom: 34px; z-index: 1; font-size: 22px; letter-spacing: .03em;
  color: #f2f8f3; text-shadow: 0 2px 12px rgb(0 0 0 / 85%); }
.scene-demo small { position: absolute; left: 16px; bottom: 12px; z-index: 1; font-size: 12px; color: #c3d2c8;
  text-shadow: 0 1px 8px rgb(0 0 0 / 85%); }
.tab-purpose { margin: 0 0 10px; font-size: 12.5px; color: var(--bench-muted); }
.tab-summary { display: grid; grid-template-columns: 76px 1fr; gap: 5px 14px; margin: 10px 0; font-size: 12.5px; }
.tab-summary dt { color: var(--bench-muted); }
.tab-summary dd { margin: 0; }
.metric-list { margin: 8px 0; padding-left: 18px; font-size: 12.5px; }
.stage-hud { position: absolute; top: 14px; left: 18px; margin: 0; font-size: 15px; font-weight: 700;
  letter-spacing: .03em; color: #eef6f1; text-shadow: 0 1px 10px rgb(0 0 0 / 80%); pointer-events: none; }
.panel-col { min-width: 0; min-height: 0; overflow-y: auto; padding: 16px 18px 84px;
  background: rgb(16 22 26 / 72%); backdrop-filter: blur(18px) saturate(1.4);
  box-shadow: inset 1px 0 0 rgb(255 255 255 / 6%); scrollbar-width: thin; }
.head-line { margin: 0 0 8px; font-size: 11.5px; color: var(--bench-muted); }
.task-head { display: grid; grid-template-columns: 1fr; gap: 8px; }
.task-head label { display: grid; grid-template-columns: 64px 1fr; align-items: center; gap: 8px; }
.task-head label span { white-space: nowrap; }
@media (max-width: 1100px) {
  .composer.split { grid-template-columns: minmax(0, 54fr) minmax(0, 46fr); }
  :global(.composer-dialog .el-dialog__footer) { width: 46%; }
}
@media (max-width: 760px) {
  .composer.split { grid-template-columns: 1fr; grid-template-rows: minmax(220px, 42%) minmax(0, 1fr); }
  :global(.composer-dialog .el-dialog__footer) { width: 100%; }
}
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 10px; }
.editor, dl { padding: 12px 2px; }
.editor { overflow-x: auto; }
fieldset { margin: 11px 0 0; padding: 11px 12px; min-width: 0; border: 1px solid var(--bench-line); border-radius: 4px; }
label { display: grid; gap: 4px; min-width: 0; font-size: 12px; color: var(--aw-color-text-secondary); }
input, select, button { padding: 7px 10px; border: 1px solid var(--bench-edge); border-radius: 4px; font: inherit;
  color: var(--aw-color-text-primary); background: var(--bench-inset); min-width: 0; }
input[type=range] { accent-color: var(--aw-color-primary); }
button { cursor: pointer; transition: border-color .12s, color .12s, background .12s; }
button:disabled { cursor: not-allowed; opacity: .5; }
nav, .actions { display: flex; gap: 5px; flex-wrap: wrap; }
nav { margin: 10px 0 2px; padding: 0; }
nav button { border-color: transparent; background: transparent; padding: 5px 12px; font-size: 12.5px; }
.actions { justify-content: flex-end; font-size: 13px; margin-top: 12px; }
button[aria-pressed=true] { background: var(--aw-color-primary); color: #0b1710; font-weight: 700; border-color: var(--aw-color-primary); }
button:enabled:hover, .confirm { border-color: rgb(53 208 127 / 60%); color: #8fe6b6; }
nav button[aria-pressed=true]:hover { color: #0b1710; }
a { color: var(--aw-color-primary); margin-right: 10px; }
p { margin: 7px 0; }
p[role=alert] { color: var(--aw-color-warning); }
.muted, dt { color: var(--bench-muted); }
dl { display: grid; grid-template-columns: auto 1fr; gap: 5px 14px; }
.explain { margin: 8px 0; padding: 9px 11px; border-radius: 10px; font-size: 12.5px; line-height: 1.65;
  color: var(--aw-color-text-primary); background: rgb(53 208 127 / 8%);
  box-shadow: inset 0 0 0 1px rgb(53 208 127 / 22%); }
.param-list { list-style: none; margin: 6px 0; padding: 0; }
.param-list li { padding: 5px 2px 3px; }
.param-main { display: flex; align-items: baseline; gap: 8px; font-size: 13px; }
.param-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.leader { flex: 1; border-bottom: 1px dashed var(--bench-line); transform: translateY(-3px); }
.param-main strong { font-size: 14px; font-weight: 700; white-space: nowrap; }
.param-main small { font-size: 11px; font-weight: 400; color: var(--bench-muted); }
.param-sub { margin: 1px 0 0; font-size: 11px; color: var(--bench-muted); }
.param-edit { display: inline-flex; align-items: center; gap: 4px; }
.param-edit input { width: 84px; padding: 3px 7px; text-align: right; font-weight: 700; }
.param-edit small { font-size: 11px; color: var(--bench-muted); }
</style>
