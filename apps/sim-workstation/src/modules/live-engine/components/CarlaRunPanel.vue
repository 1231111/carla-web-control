<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { type Algorithm } from '../../algorithms/contracts/index'
import { type AlgorithmArchiveMode, type RunRecord } from '../../simulation/contracts/index'
import { type GatewayRunAction } from '../contracts/index'
import { type ManagedResource } from '../../resource-library/contracts/index'
import { type NativeScenarioCapture } from '../../scenarios/contracts/index'
import { AwButton, AwInput, AwPanel, AwSelect } from '../../../shared/components'
import type { LiveObject } from '../models/merge'
import { algorithmLoopTiming } from '../models/algorithmLoopTiming'
import { currentGatewaySource, fetchEngineGateway, gatewaySourceIdentity, sameGatewaySource, type EngineGatewaySession } from '../services/engineGateway'
import CarlaReplayViewer from './CarlaReplayViewer.vue'
import BodyVelocityReadout from './BodyVelocityReadout.vue'
import SensorFaultEvidence from './SensorFaultEvidence.vue'
import DynamicsEvidence from '../../resource-library/views/DynamicsEvidence.vue'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import { singleDynamicsBinding, type DynamicsBinding } from '../../resource-library/nativeMass'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'

const props = defineProps<{ status: LiveObject | null; sensorFeed: LiveObject | null; statusReceivedAtMs: number;
  configuredAlgorithm?: Algorithm | null; importedScene?: NativeScenarioCapture | null; visible?: boolean; locked?: boolean }>()
const emit = defineEmits<{ (event: 'ownership', value: boolean): void }>()
const session = shallowRef<EngineGatewaySession | null>(null), run = shallowRef<RunRecord | null>(null)
const captured = shallowRef<NativeScenarioCapture | null>(null), algorithms = shallowRef<Algorithm[]>([])
const selectedAlgorithm = ref<string | number | null>(null), sceneName = ref('当前CARLA场景快照')
const dynamicsResources = shallowRef<ManagedResource[]>([]), dynamicsLoading = ref(false)
const dynamicsBinding = ref<DynamicsBinding | null>(null)
const algorithmSteps = ref('40')
const busy = ref(false), error = ref(''), message = ref(''), uncertain = ref(false), sourceChanged = ref(false)
const replayOpen = ref(false)
const now = ref(performance.now()), checkedAt = ref<number | null>(null)
let disposed = false, generation = 0, controller: AbortController | null = null, readController: AbortController | null = null
let timer: ReturnType<typeof setInterval> | undefined, readTimer: ReturnType<typeof setTimeout> | undefined
let recoveryTimer: ReturnType<typeof setTimeout> | undefined
const source = computed(() => currentGatewaySource(props.status, props.sensorFeed, props.statusReceivedAtMs, now.value))
const observedSource = computed(() => gatewaySourceIdentity(props.status, props.sensorFeed))
const confirmedOffline = computed(() => {
  const sensor = props.sensorFeed?.session, health = props.sensorFeed?.engineHealth ?? props.status?.connection_health
  const world = sensor?.world_id ?? observedSource.value?.worldId
  if (health) {
    if (world != null && health.world_id != null && String(health.world_id) !== world) return false
    return health.connected === false && (health.transport_open === false || health.status === 'disconnected'
      || health.consecutive_failures >= (health.failure_threshold ?? 3))
  }
  return !sensor && props.status?.connected === false && props.status?.status_freshness?.state === 'live'
})
let lastIdentity = observedSource.value
const sourceConfirmed = computed(() => !!(session.value?.connected && source.value && sameGatewaySource(session.value.source, source.value) && !sourceChanged.value))
const known = computed(() => sourceConfirmed.value && checkedAt.value !== null && now.value - checkedAt.value < 10000)
const available = computed(() => known.value && session.value?.capabilities.runLifecycle === true)
const lease = computed(() => run.value?.gatewayExecution?.lease ?? null)
const runSourceMatches = computed(() => {
  const bound = run.value?.executionBinding?.gateway
  return !bound || !!(session.value && bound.gatewayId === session.value.gatewayId && sameGatewaySource(bound.source, session.value.source))
})
const algorithmLoop = computed(() => run.value?.algorithmLoop)
const loopTiming = computed(() => algorithmLoopTiming(run.value))
const archiveOptions = [
  { value: 'strict', label: '严格 · 逐步刷盘' },
  { value: 'realtime-wal', label: '实时 · 预写日志' },
]
const chosenArchive = ref<AlgorithmArchiveMode>('strict')
watch(() => run.value?.id, () => { chosenArchive.value = 'strict' })
const lockedArchive = computed(() => algorithmLoop.value?.archiveMode
  ?? (algorithmLoop.value || run.value?.lastSensorAlgorithmDecision ? 'strict' : null))
const archiveMode = computed(() => lockedArchive.value ?? chosenArchive.value)
function chooseArchive(value: string | number | null) {
  if (!lockedArchive.value && (value === 'strict' || value === 'realtime-wal')) chosenArchive.value = value
}
const activeLoopStates = ['running', 'starting', 'stopping']
const loopRunning = computed(() => activeLoopStates.includes(String(algorithmLoop.value?.state))
  || activeLoopStates.includes(String(run.value?.baselineLoop?.state ?? run.value?.baselineLoop?.status)))
const pending = computed(() => uncertain.value || run.value?.gatewayOutcomeUnknown === true
  || (!loopRunning.value && !!run.value?.gatewayExecution?.pending))
const stoppedRunId = computed(() => run.value?.state === 'STOPPED'
  && (!loopTiming.value?.realtime || loopTiming.value.wal?.published) ? run.value.runId : null)
watch(stoppedRunId, () => { replayOpen.value = false })
const ownsWorld = computed(() => !!lease.value || pending.value || loopRunning.value || ['INITIALIZING', 'READY', 'RUNNING', 'PAUSED', 'STOPPING'].includes(run.value?.state ?? ''))
// Management availability is not a lease. Confirmed ownership and unknown
// submitted writes remain locked; the engine MutationGate is the final guard.
watch(ownsWorld, value => emit('ownership', value), { immediate: true })
const brakeRuntime = 'carla-emergency-stop/v1'
const runtime = computed(() => (run.value?.executionBinding?.algorithm?.snapshot?.params as Record<string, unknown> | undefined)?.runtime)
const dedicated = computed(() => runtime.value === brakeRuntime)
const baseBlocked = computed(() => busy.value || props.locked || dedicated.value || !available.value || pending.value || sourceChanged.value || !runSourceMatches.value)
// Keeping control of an existing lease must not depend on the age of the initial
// capability read. The live source still has to be fresh; the backend checks the
// bound gateway/source and lease again before every pause, stop or release.
const ownerBlocked = computed(() => busy.value || !sourceConfirmed.value || !ownsWorld.value
  || session.value?.capabilities.runLifecycle !== true || pending.value || !runSourceMatches.value)
const options = computed(() => algorithms.value.flatMap(item => {
  const versions = [item, ...(item.history ?? []).filter(row => row.id === item.id && typeof row.version === 'number'
    && Number.isInteger(row.version) && row.version < item.version && row.params && row.contract && row.environment)]
  return versions.filter(row => (row.params as Record<string, unknown>)?.runtime !== brakeRuntime).map(row => {
    const params = row.params as Record<string, unknown>
    const transport = (params?.brakePlugin as { transport?: string } | undefined)?.transport
    const adapter = transport === 'wasm' ? 'WASM 文件制动' : transport === 'rest' ? 'REST 制动'
      : params?.runtime === 'carla-pid-baseline/v1' && !params?.brakePlugin ? '道路真值 PID'
      : params?.runtime === 'carla-sensor-rest/v1' ? '原生传感器 HTTP' : '适配待核验'
    return { value: `${item.id}@v${row.version}`, label: `${item.name} · v${row.version} · ${adapter}` }
  })
}))
const selected = computed(() => options.value.some(item => item.value === selectedAlgorithm.value))
watch(() => props.configuredAlgorithm, item => {
  if (!item || ownsWorld.value) return
  algorithms.value = [...algorithms.value.filter(old => old.id !== item.id), item]
  selectedAlgorithm.value = `${item.id}@v${item.version}`
})
const importMatches = computed(() => {
  const identity = props.importedScene?.snapshot.identity as typeof session.value | undefined
  const current = session.value
  if (!current || !identity?.source || identity.gatewayId !== current.gatewayId || !sameGatewaySource(identity.source, current.source)
    || !Array.isArray(identity.sensors) || identity.sensors.length !== current.sensors.length) return false
  return current.sensors.every(row => identity.sensors.some(other => other.kind === row.kind && other.sensorId === row.sensorId
    && other.parentId === row.parentId && other.generation === row.generation))
})
function selectImport() {
  if (!baseBlocked.value && !ownsWorld.value && importMatches.value && props.importedScene?.currentVersionId) captured.value = props.importedScene
}
const pidSelected = computed(() => runtime.value === 'carla-pid-baseline/v1')
const sensorSelected = computed(() => runtime.value === 'carla-sensor-rest/v1')
const algorithmStepCount = computed(() => Number(algorithmSteps.value))
const algorithmLoopLimit = computed(() => {
  const limit = run.value?.algorithmLoopMaxSteps
  return typeof limit === 'number' && Number.isInteger(limit) && limit >= 1 && limit <= 240 ? limit : 60
})
const validAlgorithmStepCount = computed(() => Number.isInteger(algorithmStepCount.value)
  && algorithmStepCount.value >= 1 && algorithmStepCount.value <= algorithmLoopLimit.value)
const algorithmLoopLabels = { running: '运行中', starting: '正在启动', stopping: '正在停止', paused: '已暂停',
  stopped: '已停止', failed: '失败', unknown: '待对账', cancelled: '已取消', 'reconciled-stop-required': '已对账，待停止' }
const sensorDecision = computed(() => run.value?.lastSensorAlgorithmDecision)
const sensorDecisionLabels = { priming: '制动采集首帧', applied: '控制指令已确认', 'safe-stop': '故障制动已确认', 'invalid-evidence': '证据校验失败' }
const sensorBlocked = computed(() => algorithmLoop.value?.wal?.failed
  || sensorDecision.value?.state === 'safe-stop' || sensorDecision.value?.state === 'invalid-evidence'
  || ['failed', 'unknown', 'cancelled', 'reconciled-stop-required'].includes(String(algorithmLoop.value?.state)))
const collisionBlocked = computed(() => run.value?.collisionStopRequired === true)
const stepLimit = computed(() => {
  const steps = (run.value?.executionBinding?.algorithm?.snapshot?.params as Record<string, unknown> | undefined)?.maxSteps
  return typeof steps === 'number' && Number.isInteger(steps) && steps >= 1 && steps <= 60 ? steps : 40
})
const canCreate = computed(() => !baseBlocked.value && !ownsWorld.value && !!captured.value?.currentVersionId && !!selected.value
  && !!dynamicsBinding.value
  && (!run.value || ['CREATED', 'FAILED', 'STOPPED', 'COMPLETED'].includes(run.value.state)))
const canInitialize = computed(() => !baseBlocked.value && !!run.value && run.value.state === 'CREATED')
const canRelease = computed(() => !ownerBlocked.value && !loopRunning.value && !!run.value && !!lease.value
  && (run.value.state === 'STOPPED' || lease.value.phase === 'LEASED'))
type RunAction = GatewayRunAction | 'advance' | 'baseline' | 'algorithm-loop'
const can = (action: RunAction) => {
  if ((dedicated.value || props.locked) && action !== 'stop') return false
  if ((['pause', 'stop'].includes(action) ? ownerBlocked.value : baseBlocked.value) || !run.value) return false
  if (loopRunning.value && !['pause', 'stop'].includes(action)) return false
  if (sensorBlocked.value && ['resume', 'step', 'advance', 'algorithm-loop'].includes(action)) return false
  if (collisionBlocked.value && ['resume', 'step', 'advance', 'baseline', 'algorithm-loop'].includes(action)) return false
  const state = run.value.state
  if (action === 'start') return state === 'READY'
  if (action === 'pause') return state === 'RUNNING' && session.value?.capabilities.pause === true
  if (action === 'resume') return state === 'PAUSED' && session.value?.capabilities.pause === true
  if (action === 'step') return state === 'PAUSED' && session.value?.capabilities.synchronousStep === true
  if (action === 'advance') return state === 'RUNNING' && session.value?.capabilities.synchronousStep === true
  if (action === 'baseline') return state === 'RUNNING' && pidSelected.value
  if (action === 'algorithm-loop') return state === 'RUNNING' && sensorSelected.value && validAlgorithmStepCount.value
  return ['READY', 'RUNNING', 'PAUSED'].includes(state)
}
function acceptRun(value: RunRecord) {
  if (!value || value.executionTarget !== 'carla-gateway' || !value.id) throw new Error('响应不是当前CARLA Run，未接受状态')
  run.value = value
}
const gateMessages: [RegExp, string][] = [
  [/Safety stop requires an explicit reset/i, '安全停车锁未解除：先在「车辆运行控制 → 引擎自动驾驶」里解除安全停车，再操作Run'],
  [/Safety stop blocks further execution writes/i, '安全停车锁未解除：Run 写入被拒绝，请先解除安全停车'],
  [/Safety stop requires explicit reconciliation before execution/i, '安全停车锁未解除：需先解除安全停车再对账执行'],
]
const humanize = (value: string) => gateMessages.reduce((text, [pattern, next]) => text.replace(pattern, next),
  String(value).replace(/carla/gi, '仿真引擎'))
async function perform(operation: (signal: AbortSignal) => Promise<void>, writing = false) {
  if (disposed || busy.value) return
  readController?.abort(); readController = null
  const version = generation, owned = new AbortController()
  controller = owned; busy.value = true; error.value = ''; message.value = ''
  try { await operation(owned.signal) }
  catch (cause) {
    if (!disposed && generation === version && !owned.signal.aborted) {
      error.value = humanize(cause instanceof Error ? cause.message : String(cause))
      if (writing) uncertain.value = true
    }
  } finally { if (controller === owned) controller = null; if (!disposed) busy.value = false }
}
function current(signal: AbortSignal, version: number) { return !disposed && !signal.aborted && generation === version }
async function refresh() {
  const version = generation
  await perform(async signal => {
    const observed = await fetchEngineGateway(signal)
    if (!current(signal, version)) return
    if (session.value && JSON.stringify({ id: session.value.gatewayId, source: session.value.source,
      sensors: session.value.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) })
      !== JSON.stringify({ id: observed.session.gatewayId, source: observed.session.source,
        sensors: observed.session.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) })) {
      captured.value = null
      if (ownsWorld.value) uncertain.value = true
    }
    session.value = observed.session; checkedAt.value = performance.now()
    if (source.value && observed.session.connected && sameGatewaySource(observed.session.source, source.value)) sourceChanged.value = false
    const list = await api.listRunAlgorithms(signal)
    if (!current(signal, version)) return
    algorithms.value = list.algorithms
    dynamicsLoading.value = true
    try {
      const resources = await api.listResources('vehicle', signal)
      if (current(signal, version)) dynamicsResources.value = resources.resources
    } catch { if (current(signal, version)) dynamicsResources.value = [] }
    finally { if (current(signal, version)) dynamicsLoading.value = false }
    const state = await api.getGatewayEngineStatus(signal)
    if (!current(signal, version)) return
    if (state.runRecord?.executionTarget === 'carla-gateway') acceptRun(state.runRecord)
    else if (!lease.value) { run.value = null; uncertain.value = false }
  })
}
async function capture() {
  if (baseBlocked.value || ownsWorld.value || !session.value) return
  const version = generation, expectedGateway = { gatewayId: session.value.gatewayId, source: session.value.source,
    sensors: session.value.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) }
  await perform(async signal => {
    const value = await api.nativeCapture({ name: sceneName.value.trim() || '当前CARLA场景快照', expectedGateway }, signal)
    if (!current(signal, version)) return
    if (value.snapshot.schemaVersion !== 'carla-native-bind-existing/1.0' || !value.currentVersionId) throw new Error('捕获响应缺少原生快照或已保存版本')
    captured.value = value; message.value = '已保存当前世界的原生场景版本；未改变地图或参与者。'
  })
}
async function registerBaseline() {
  if (props.locked || dedicated.value || ownsWorld.value) return
  const version = generation
  await perform(async signal => {
    const value = await api.registerCarlaPidBaseline(signal)
    if (!current(signal, version)) return
    algorithms.value = [...algorithms.value.filter(item => item.id !== value.id), value]
    selectedAlgorithm.value = `${value.id}@v${value.version}`
    message.value = '已登记CARLA官方PID基准。它使用道路真值，不代表被测AI感知或规划能力。'
  })
}
async function create() {
  if (!canCreate.value || !captured.value || typeof selectedAlgorithm.value !== 'string') return
  const version = generation, input = { scenarioId: captured.value.id, versionId: captured.value.currentVersionId!,
    algorithmVersionId: selectedAlgorithm.value,
    mode: 'single-ai', resourceVersions: [dynamicsBinding.value!],
    dynamicsBinding: singleDynamicsBinding(dynamicsBinding.value!),
    expectedGateway: { gatewayId: session.value!.gatewayId,
      source: session.value!.source, sensors: session.value!.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) } }
  await perform(async signal => { const value = await api.createGatewayRun(input, signal); if (current(signal, version)) acceptRun(value) }, true)
}
async function act(action: RunAction | 'initialize' | 'release' | 'reconcile') {
  if (!run.value || busy.value || action === 'initialize' && !canInitialize.value || action === 'release' && !canRelease.value
      || !['initialize', 'release', 'reconcile'].includes(action) && !can(action as RunAction)) return
  const version = generation, id = run.value.id
  await perform(async signal => {
    try {
      const value = action === 'initialize' ? await api.initializeGatewayRun(id, signal)
        : action === 'advance' ? await api.advanceGatewayRun(id, undefined, signal)
        : action === 'release' ? await api.releaseGatewayRun(id, signal)
        : action === 'baseline' ? await api.runBaselineLoop(id, stepLimit.value, signal)
        : action === 'algorithm-loop' ? archiveMode.value === 'realtime-wal'
          ? await api.runSensorAlgorithmLoop(id, algorithmStepCount.value, signal, archiveMode.value)
          : await api.runSensorAlgorithmLoop(id, algorithmStepCount.value, signal)
        : action === 'reconcile' ? await api.reconcileGatewayRun(id, signal)
        : await api.gatewayRunAction(action, signal)
      if (!current(signal, version)) return
      acceptRun(value); uncertain.value = false
    } catch (cause) {
      if (!(cause instanceof Error) || !cause.message.includes('native_collision_stop_required') || !current(signal, version)) throw cause
      const confirmed = await api.getGatewayRun(id, signal)
      if (!current(signal, version)) return
      if (confirmed.id !== id || confirmed.collisionStopRequired !== true || confirmed.gatewayOutcomeUnknown) throw cause
      acceptRun(confirmed); uncertain.value = false
    }
  }, action !== 'reconcile')
}
function scheduleRead() {
  if (disposed) return
  readTimer = setTimeout(async () => {
    if (run.value && loopRunning.value && !busy.value) {
      const version = generation, id = run.value.id, owned = new AbortController()
      readController = owned
      try {
        const value = await api.getGatewayRun(id, owned.signal)
        if (current(owned.signal, version) && readController === owned && !busy.value) acceptRun(value)
      } catch (cause) {
        if (current(owned.signal, version) && readController === owned && !busy.value) error.value = cause instanceof Error ? cause.message : String(cause)
      } finally { if (readController === owned) readController = null }
    }
    scheduleRead()
  }, 2000)
}
function scheduleRecovery() {
  if (recoveryTimer || disposed) return
  recoveryTimer = setTimeout(() => {
    recoveryTimer = undefined
    if (disposed || !sourceChanged.value || !source.value) return
    if (busy.value) scheduleRecovery()
    else void refresh()
  }, 400)
}
watch([observedSource, confirmedOffline], ([identity, offline], [, wasOffline]) => {
  const previous = lastIdentity
  if (identity) lastIdentity = identity
  if (!previous && identity && !session.value?.connected) {
    sourceChanged.value = true
    scheduleRecovery()
    return
  }
  // Current-source freshness still blocks every write. A temporary missing or
  // late packet with the same identity does not discard the Run observation.
  if (!previous || (!(identity && !sameGatewaySource(identity, previous)) && (!offline || wasOffline))) return
  generation++; controller?.abort(); readController?.abort(); checkedAt.value = null; captured.value = null; session.value = null
  sourceChanged.value = true
  if (ownsWorld.value) uncertain.value = true
  scheduleRecovery()
}, { flush: 'sync' })
watch(source, value => { if (value && sourceChanged.value) scheduleRecovery() })
watch(() => props.visible, visible => { if (visible && !busy.value) void refresh() })
watch(() => props.locked, locked => { if (!locked && props.visible && !busy.value) void refresh() })
onMounted(() => { void refresh(); scheduleRead(); timer = setInterval(() => { now.value = performance.now() }, 500) })
onBeforeUnmount(() => { disposed = true; generation++; controller?.abort(); readController?.abort(); if (timer) clearInterval(timer); if (readTimer) clearTimeout(readTimer); if (recoveryTimer) clearTimeout(recoveryTimer) })
</script>

<template>
  <AwPanel title="CARLA 统一运行" subtitle="捕获现有场景并绑定管理Run；所有状态以网关真实回执为准">
    <div class="run-panel" data-testid="carla-run-panel">
      <div class="actions"><strong class="run-source-status" :class="{ error: sourceChanged }" role="status">{{ sourceChanged ? '真实来源已变化或断线；已禁止继续写入，请刷新会话并对账原Run。' : available ? '当前来源已核对 · 运行能力已声明' : '等待当前来源与运行能力确认' }}</strong><AwButton :disabled="busy" data-testid="run-refresh" @click="refresh">刷新会话与算法</AwButton></div>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
      <p v-if="pending" class="warning">存在未确认的执行结果；只允许读取对账，不会自动重发命令或释放所有权。</p>
      <p v-if="!runSourceMatches" class="warning">原Run绑定的网关或世界来源与当前会话不符，执行已禁用；请只读对账。</p>
      <p v-if="collisionBlocked && run?.state !== 'STOPPED'" class="warning" role="alert">CARLA 已检测到碰撞，推进已锁定。请停止当前 Run 并归档。</p>
      <p v-if="dedicated" data-testid="run-dedicated-brake" class="hint">紧急制动工况请返回工作站的<a href="/#brake-trial">单车制动测试</a>执行。此处保留状态查看、停止、释放租约及只读对账。</p>
      <fieldset v-else class="generic-run" :disabled="locked" :inert="locked">
      <div class="setup"><AwInput v-model="sceneName" aria-label="捕获场景名称" :disabled="busy || ownsWorld" /><AwButton :disabled="baseBlocked || ownsWorld" data-testid="run-capture" @click="capture">捕获并保存当前场景</AwButton><span data-testid="captured-scene">{{ captured ? `${captured.name} · ${captured.currentVersionId}` : '尚未捕获原生场景版本' }}</span></div>
      <div v-if="importedScene" class="setup"><AwButton :disabled="baseBlocked || ownsWorld || !importMatches" @click="selectImport">使用导入的原生版本</AwButton><span>{{ importedScene.name }} · {{ importMatches ? '来源一致' : '网关、世界或传感器身份尚未匹配' }}</span></div>
      <div class="setup"><AwSelect v-model="selectedAlgorithm" :options="options" :disabled="busy || ownsWorld" placeholder="明确选择算法版本" aria-label="真实Run算法版本" data-testid="run-algorithm" /><AwButton :disabled="busy || ownsWorld" data-testid="run-register-baseline" @click="registerBaseline">登记CARLA PID基准（非被测AI）</AwButton><AwButton :disabled="!canCreate" data-testid="run-create" @click="create">创建CARLA Run</AwButton></div>
      <div class="setup"><DynamicsProfileSelect :resources="dynamicsResources" :model-value="dynamicsBinding"
        label="动力学档案（直创 Run 必须绑定）" :loading="dynamicsLoading" :disabled="busy || ownsWorld"
        @update:model-value="dynamicsBinding = $event" /></div>
      <p class="hint">在「制动算法」上传 WASM 文件或配置 REST、内置制动，再选择已保存的版本创建 Run。PID 的道路与参与者输入来自 CARLA 真值。</p>
      </fieldset>
      <dl v-if="run?.simulationSnapshot" data-testid="carla-run-snapshot">
        <template v-if="run.taskId"><dt>测试任务</dt><dd>{{ run.taskId }}</dd></template>
        <dt>配置快照</dt><dd>{{ run.simulationSnapshot.mode }} · 版本绑定，执行结果以回执为准</dd>
        <dt>SHA-256</dt><dd style="overflow-wrap:anywhere">{{ run.simulationSnapshot.sha256 }}</dd>
      </dl>
      <dl v-if="run?.lastBrakeDecision"><dt>制动输入帧</dt><dd>{{ run.lastBrakeDecision.frame }}</dd>
        <dt>插件返回 / 实际施加</dt><dd>{{ run.lastBrakeDecision.requested?.brake ?? '无外部输出' }} / {{ run.lastBrakeDecision.applied.brake }}</dd>
        <dt>控制策略</dt><dd>{{ run.lastBrakeDecision.policy.state }} · {{ run.lastBrakeDecision.policy.reason }}</dd></dl>
      <p v-if="Array.isArray(run?.simulationSnapshot?.components?.resources?.value) && run.simulationSnapshot.components.resources.value.length">
        动力学档案会在初始化与停止时全制动，各使用 2–4 个独占物理帧进行写入和恢复核对。
      </p>
      <DynamicsEvidence v-if="run?.dynamicsReport || run?.gatewayExecution?.dynamicsReport || run?.dynamicsEvidence || run?.gatewayExecution?.dynamicsEvidence || run?.gatewayExecution?.dynamicsReceipts || run?.dynamicsReceipts"
        :evidence="run.dynamicsReport ?? run.gatewayExecution?.dynamicsReport ?? run.dynamicsEvidence ?? run.gatewayExecution?.dynamicsEvidence"
        :legacy="run.gatewayExecution?.dynamicsReceipts ?? run.dynamicsReceipts" />
      <TrafficEvidence :plan="run?.simulationSnapshot?.components?.traffic?.value"
        :plan-hash="run?.simulationSnapshot?.components?.traffic?.sha256"
        :preparation="run?.gatewayExecution?.trafficPreparation" :measurement="run?.gatewayExecution?.trafficFrame"
        :clock-frame="run?.gatewayExecution?.clock?.frame" :cleanup="run?.gatewayExecution?.trafficCleanup"
        :coverage="run?.trafficCoverage" :pending="pending || !runSourceMatches"
        :stopped="run?.state === 'STOPPED' || run?.state === 'FAILED'" />
      <SensorFaultEvidence :plan="run?.simulationSnapshot?.components?.faults?.value"
        :plan-hash="run?.simulationSnapshot?.components?.faults?.sha256" :input-frame="sensorDecision?.inputFrame"
        :stopped="run?.state === 'STOPPED' || run?.state === 'FAILED'"
        :coverage="run?.sensorFaultCoverage" :receipt="sensorDecision?.fault" />
      <dl v-if="run?.bodyVelocityAngle">
        <BodyVelocityReadout :sample="run.bodyVelocityAngle"
          :clock="pending || !runSourceMatches ? null : run.gatewayExecution?.clock" />
      </dl>
      <dl v-if="sensorDecision" data-testid="carla-sensor-algorithm-decision">
        <dt>外部传感器算法</dt><dd>{{ sensorDecisionLabels[sensorDecision.state] }}<template v-if="sensorDecision.reason"> · {{ sensorDecision.reason }}</template></dd>
        <dt>输入帧 → 确认帧</dt><dd>{{ sensorDecision.inputFrame ?? '—' }} → {{ sensorDecision.outputFrame }}</dd>
      </dl>
      <dl v-if="run" data-testid="carla-run-state"><dt>Run记录</dt><dd>{{ run.id }} · {{ run.state }}</dd><dt>已确认执行</dt><dd>{{ run.runId ?? '尚未开始' }}</dd><dt>状态原因</dt><dd>{{ run.stateReason }}</dd><dt>真实帧 / 仿真时间</dt><dd>{{ run.gatewayExecution?.clock?.frame ?? '—' }} / {{ run.gatewayExecution?.clock?.simulationTime ?? '—' }} s</dd><dt>租约</dt><dd>{{ lease ? `${lease.phase} · ${lease.leaseId}` : '未持有世界租约' }}</dd><dt v-if="run.baselineLoop">基准循环</dt><dd v-if="run.baselineLoop">{{ run.baselineLoop.state ?? run.baselineLoop.status }} · {{ run.baselineLoop.completedSteps ?? run.baselineLoop.steps ?? '—' }} 步<template v-if="run.baselineLoop.lastError"> · {{ run.baselineLoop.lastError }}</template></dd></dl>
      <div v-if="sensorSelected && run?.state === 'RUNNING'" class="actions">
        <AwSelect :model-value="archiveMode" :options="archiveOptions" :clearable="false"
          :disabled="!!lockedArchive || loopRunning || baseBlocked" aria-label="连续运行归档模式"
          data-testid="algorithm-loop-archive" @update:model-value="chooseArchive" />
        <span v-if="lockedArchive" class="hint">本 Run 归档模式已锁定</span>
        <label for="algorithm-loop-step-count">连续运行步数（1–{{ algorithmLoopLimit }}）</label>
        <AwInput id="algorithm-loop-step-count" v-model="algorithmSteps" type="number" inputmode="numeric" min="1" :max="algorithmLoopLimit"
          :aria-label="`连续运行步数（1–${algorithmLoopLimit}）`" :disabled="loopRunning || busy" />
        <AwButton :disabled="!can('algorithm-loop')" data-testid="run-sensor-algorithm-loop" @click="act('algorithm-loop')">连续运行后停车</AwButton>
      </div>
      <p v-if="loopTiming?.realtime || (sensorSelected && run?.state === 'RUNNING' && archiveMode === 'realtime-wal')" class="hint warning">
        实时模式按预写日志确认，后台批量刷盘。进程崩溃后仅可恢复完整写入的管理端记录，断电或系统故障可能丢失未同步数据。
      </p>
      <dl v-if="algorithmLoop && loopTiming" data-testid="carla-sensor-algorithm-loop">
        <dt>连续运行</dt><dd>{{ algorithmLoopLabels[algorithmLoop.state] }} · {{ algorithmLoop.completedSteps }} / {{ algorithmLoop.maxSteps }} 步</dd>
        <dt>归档模式</dt><dd>{{ loopTiming.realtime ? '实时 · 预写日志' : '严格 · 逐步刷盘' }}</dd>
        <template v-if="loopTiming.realtime && loopTiming.wal">
          <dt>Run 写入 / 已同步</dt><dd>{{ loopTiming.wal.accepted }} / {{ loopTiming.wal.synced }} 条 · 已刷盘 {{ loopTiming.wal.syncBatches }} 批</dd>
          <dt>待同步 / 容量</dt><dd :class="{ warning: loopTiming.wal.pending >= loopTiming.wal.capacity }">{{ loopTiming.wal.pending }} / {{ loopTiming.wal.capacity }} 条 · 峰值 {{ loopTiming.wal.peakPending }} 条</dd>
          <dt>日志与回放</dt><dd :class="{ warning: loopTiming.wal.failed || (run?.state === 'STOPPED' && !loopTiming.wal.published) }">
            {{ loopTiming.wal.failed ? '日志故障' : loopTiming.wal.pending ? '等待同步' : '已同步' }} · {{ loopTiming.wal.published ? '回放已发布' : '回放未发布' }}
          </dd>
        </template>
        <template v-else-if="loopTiming.realtime">
          <dt>日志与回放</dt><dd class="warning">缺少有效日志状态</dd>
        </template>
        <template v-if="loopTiming.realtime && loopTiming.mean !== null">
          <dt>预写确认平均 / P99</dt><dd>{{ loopTiming.mean }} ms / {{ loopTiming.p99 }} ms</dd>
        </template>
        <template v-if="loopTiming.p95 !== null">
          <dt>管理端推进 P95</dt><dd>{{ loopTiming.p95 }} ms</dd>
        </template>
        <template v-if="loopTiming.maximum !== null">
          <dt>管理端最长单步</dt><dd>{{ loopTiming.maximum }} ms</dd>
          <dt>超出 50 ms</dt><dd :class="{ warning: loopTiming.misses }">{{ loopTiming.misses }} / {{ algorithmLoop.completedSteps }} 步</dd>
        </template>
        <template v-if="loopTiming.rate !== null">
          <dt>含收尾吞吐</dt><dd>{{ loopTiming.rate }} Hz</dd>
        </template>
        <dt>{{ loopTiming.realtime ? '实时模式观测' : '本批 20 Hz 观测' }}</dt><dd>{{ loopTiming.summary }}</dd>
        <template v-if="algorithmLoop.lastError">
          <dt>运行原因</dt><dd class="warning">{{ algorithmLoop.lastError }}</dd>
        </template>
      </dl>
      <div class="actions">
        <template v-if="!dedicated">
          <AwButton :disabled="!canInitialize" data-testid="run-initialize" @click="act('initialize')">初始化</AwButton>
          <AwButton :disabled="!can('start')" data-testid="run-start" @click="act('start')">开始</AwButton>
          <AwButton :disabled="!can('pause')" data-testid="run-pause" @click="act('pause')">暂停</AwButton>
          <AwButton :disabled="!can('resume')" data-testid="run-resume" @click="act('resume')">恢复</AwButton>
          <AwButton :disabled="!can('step')" data-testid="run-step" @click="act('step')">暂停单步</AwButton>
          <AwButton :disabled="!can('advance')" data-testid="run-advance" @click="act('advance')">运行推进一步</AwButton>
          <AwButton :disabled="!can('baseline')" data-testid="run-baseline-loop" @click="act('baseline')">运行{{ stepLimit }}步并停车</AwButton>
        </template>
        <AwButton variant="danger" :disabled="!can('stop')" data-testid="run-stop" @click="act('stop')">停止并恢复设置</AwButton>
        <AwButton :disabled="!canRelease" data-testid="run-release" @click="act('release')">释放世界租约</AwButton>
        <AwButton :disabled="busy || !run" data-testid="run-reconcile" @click="act('reconcile')">只读对账</AwButton>
      </div>
      <CarlaReplayViewer v-if="stoppedRunId && replayOpen" :run-id="stoppedRunId" @close="replayOpen = false" />
      <div v-else-if="stoppedRunId" class="actions">
        <AwButton size="small" data-testid="run-telemetry-replay" @click="replayOpen = true">查看本次 Run 遥测</AwButton>
        <a :href="'/reports?runId=' + encodeURIComponent(stoppedRunId)">查看本次 Run 报告</a>
      </div>
      <p class="hint">页面不运行仿真计时或tick循环。离开页面不会停止真实执行或释放租约；响应未知时先对账。</p>
    </div>
  </AwPanel>
</template>

<style scoped>
.generic-run { display: contents; }
.run-panel a { color: var(--aw-color-primary); font-size: 13px; }
.actions :deep(.aw-select) { width: 178px; max-width: 100%; }
.run-panel { display: flex; flex-direction: column; gap: 12px; }.actions,.setup { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }.run-source-status { flex: 1 1 150px; min-width: 0; }.setup :deep(.aw-input),.setup :deep(.aw-select) { max-width: 380px; }.hint { font-size: 12px; color: var(--aw-color-text-secondary); line-height: 1.7; }.error { color: var(--aw-color-danger); }.warning { color: var(--aw-color-warning); }dl { display: grid; grid-template-columns: 140px minmax(0,1fr); gap: 8px; font-size: 13px; }dd { margin: 0; overflow-wrap: anywhere; }dt { color: var(--aw-color-text-secondary); }
</style>
