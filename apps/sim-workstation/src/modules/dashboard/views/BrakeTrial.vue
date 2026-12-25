<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api/index'
import { type Evaluation } from '../../evaluation/contracts/index'
import { type ManagedResource } from '../../resource-library/contracts/index'
import { type Project } from '../../projects/contracts/index'
import { type RunRecord } from '../../simulation/contracts/index'
import BrakePad from './BrakePad.vue'
import BrakeReport from './BrakeReport.vue'
import { prepareTrial } from '../models/brakeTrial'
import type { BrakeReportData } from '../models/brakeReport'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import DynamicsEvidence from '../../resource-library/views/DynamicsEvidence.vue'
import { dynamicsProfileVersions, type DynamicsBinding } from '../../resource-library/nativeMass'

const props = defineProps<{ locked?: boolean }>()
const emit = defineEmits<{ busy: [value: boolean] }>()
const route = useRoute()
const projects = ref<Project[]>([]), resources = ref<ManagedResource[]>([])
const selectedProject = ref(''), dynamicsBinding = ref<DynamicsBinding | null>(null), ruleId = ref(''), ruleVersion = ref('')
const baseline = computed(() => typeof route.query.baselineRunId === 'string' ? route.query.baselineRunId : null)
const run = ref<RunRecord | null>(null), report = ref<BrakeReportData | null>(null)
const phase = ref('准备专用试验场'), error = ref(''), busy = ref(false), loaded = ref(false)
const polling = ref(false)
let operation = 0
const uncertain = computed(() => !!(run.value?.gatewayOutcomeUnknown || run.value?.gatewayExecution?.pending))
const lease = computed(() => run.value?.gatewayExecution?.lease)
const releasable = computed(() => !uncertain.value && ['LEASED', 'STOPPED'].includes(lease.value?.phase ?? ''))
const canStop = computed(() => !uncertain.value && !releasable.value && !!lease.value &&
  ['READY', 'RUNNING', 'PAUSED', 'FAILED', 'STOPPING'].includes(run.value?.state ?? ''))
const canStart = computed(() => loaded.value && !!selectedProject.value && !!ruleId.value && !!dynamicsBinding.value &&
  !busy.value && !props.locked && !lease.value && !uncertain.value)
function setBusy(value: boolean) { busy.value = value; emit('busy', value) }
async function refreshFailure(cause: unknown) {
  error.value = cause instanceof Error ? cause.message : String(cause)
  if (!run.value) return
  try { run.value = await api.getGatewayRun(run.value.id) }
  catch (e) {
    run.value.gatewayOutcomeUnknown = true
    error.value += '。运行记录暂不可读，禁止重发。' + String(e)
  }
}
async function previousTrial() {
  try {
    const { runRecord } = await api.getGatewayEngineStatus()
    const task = runRecord?.simulationSnapshot?.components.task?.value as
      { executionConfig?: { brakeTest?: { schemaVersion?: string } } } | undefined
    const planned = task?.executionConfig?.brakeTest?.schemaVersion === 'aw-hil.stop-test/1'
    if (!run.value && runRecord && (planned || runRecord.brakeLoop || runRecord.emergencyStopPreparation) &&
        (runRecord.gatewayOutcomeUnknown || runRecord.gatewayExecution?.lease)) {
      run.value = runRecord
      phase.value = '已找到未释放的制动试验，请核对原运行记录'
    }
  } catch (e) { error.value = '无法核对原运行记录。' + String(e) }
}
async function loadCatalog() {
  try {
    const [p, r, rules] = await Promise.all([api.listProjects(), api.listResources('vehicle'), api.listEvaluationRules()])
    projects.value = p.projects; resources.value = r.resources.filter(item => dynamicsProfileVersions(item).length)
    selectedProject.value ||= projects.value[0]?.id || ''
    const rule = rules.evaluationRules[0]
    ruleId.value = rule?.id || ''; ruleVersion.value = rule?.version || ''
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) }
}
async function createRun() {
  if (!canStart.value) return
  setBusy(true); error.value = ''; run.value = null; report.value = null
  const controller = new AbortController()
  try {
    phase.value = '创建并冻结单车任务'
    run.value = await prepareTrial({ name: baseline.value ? '纯电轿车 60 km/h 制动复测' : '纯电轿车 60 km/h 紧急制动', projectId: selectedProject.value,
      baseline: baseline.value, dynamicsBinding: dynamicsBinding.value, ruleId: ruleId.value, ruleVersion: ruleVersion.value }, (text) => { phase.value = text }, controller.signal)
    phase.value = '初始化并核对动力学回读'
    run.value = await api.initializeGatewayRun(run.value.id)
    phase.value = '等待操作员明确启动'
  } catch (e) { await refreshFailure(e) } finally { setBusy(false) }
}
async function start() {
  if (!run.value || run.value.state !== 'READY' || props.locked || uncertain.value || run.value.gatewayExecution?.recoveryOnly) return
  const current = ++operation
  setBusy(true); error.value = ''; phase.value = '制动工况运行中'
  try {
    run.value = await api.brakeTrialAction(run.value.id, 'emergency-stop')
    polling.value = true
    for (let i = 0; i < 180; i++) {
      await new Promise(resolve => setTimeout(resolve, 500))
      if (current !== operation) return
      const observed = await api.getGatewayRun(run.value.id)
      if (current !== operation) return
      run.value = observed
      if (run.value.brakeLoop ? run.value.brakeLoop.finishedAt : ['STOPPED', 'COMPLETED', 'FAILED'].includes(run.value.state)) break
    }
    polling.value = false
    if (uncertain.value || !releasable.value) throw new Error(run.value.brakeLoop?.lastError || '制动结束未确认，请核对回执')
    const evaluations = (await api.listEvaluations({ runId: run.value.runId || undefined })).evaluations
    report.value = evaluations.find(item => item.runId === run.value?.runId)?.emergencyStop || null
    if (!report.value) throw new Error('运行结束但未找到制动报告')
    phase.value = report.value.status === 'completed' ? '工况完成，报告已生成' : '工况未完成，请查看报告中的原因'
    run.value = await api.releaseGatewayRun(run.value.id)
  } catch (e) {
    if (current === operation) {
      polling.value = false
      await refreshFailure(e)
    }
  } finally {
    if (current === operation) setBusy(false)
  }
}
async function recover(action: 'reconcile' | 'stop' | 'release') {
  if (!run.value || props.locked || (busy.value && !(polling.value && action === 'stop' && canStop.value))) return
  // A stop supersedes observation. A late GET must not overwrite its receipt.
  operation++
  polling.value = false
  const id = run.value.id
  setBusy(true)
  error.value = ''
  try {
    if (action === 'reconcile' && uncertain.value) run.value = await api.reconcileGatewayRun(id)
    else if (action === 'stop' && canStop.value) run.value = await api.brakeTrialAction(id, 'abort-stop-test')
    else if (action === 'release' && releasable.value) run.value = await api.releaseGatewayRun(id)
    phase.value = lease.value ? '请核对当前控制权状态' : '本次控制权已释放'
  } catch (e) { await refreshFailure(e) } finally { setBusy(false) }
}
onMounted(loadCatalog)
onMounted(previousTrial)
</script>
<template>
  <section class="trial" data-testid="brake-trial" :data-locked="props.locked || undefined">
    <p class="phase">{{ phase }}</p>
    <BrakePad :locked="props.locked || busy" @busy="setBusy" @loaded="loaded = true" />
    <div class="fields">
      <label>项目 <select v-model="selectedProject" :disabled="busy"><option v-for="p in projects" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
      <DynamicsProfileSelect :resources="resources" :model-value="dynamicsBinding"
        label="动力学档案（纯电轿车）" blueprint-id="vehicle.tesla.model3" :disabled="busy"
        @update:model-value="dynamicsBinding = $event" />
    </div>
    <p v-if="baseline" class="hint">将以 Run {{ baseline }} 作为复测基准。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="run?.gatewayError" class="error" role="alert">{{ run.gatewayError.reason }} · 请求 {{ run.gatewayError.requestId }} · 代次 {{ run.gatewayError.fence }} · {{ run.gatewayError.nextAction }}</p>
    <div class="actions">
      <button type="button" :disabled="!canStart" @click="createRun">{{ run ? '重新创建任务' : '创建并初始化' }}</button>
      <button type="button" :disabled="!run || run.state !== 'READY' || busy || locked || uncertain || run.gatewayExecution?.recoveryOnly" @click="start">明确启动制动测试</button>
      <button v-if="uncertain" type="button" data-testid="trial-reconcile" :disabled="busy || locked" @click="recover('reconcile')">只读对账</button>
      <button type="button" data-testid="trial-stop" :disabled="!canStop || (busy && !polling) || locked" @click="recover('stop')">安全停止</button>
      <button v-if="releasable" type="button" data-testid="trial-release" :disabled="busy || locked" @click="recover('release')">释放控制权</button>
    </div>
    <DynamicsEvidence v-if="run?.dynamicsReport || run?.gatewayExecution?.dynamicsReport || run?.dynamicsEvidence || run?.gatewayExecution?.dynamicsEvidence || run?.gatewayExecution?.dynamicsReceipts"
      :evidence="run.dynamicsReport ?? run.gatewayExecution?.dynamicsReport ?? run.dynamicsEvidence ?? run.gatewayExecution?.dynamicsEvidence"
      :legacy="run.gatewayExecution?.dynamicsReceipts" />
    <BrakeReport v-if="report" :report="report" />
  </section>
</template>
<style scoped>
.trial { color: var(--aw-color-text-primary); }
.phase { margin: 0 0 4px; font-size: 12.5px; color: var(--aw-color-primary); font-weight: 600; }
.fields, .actions { display: flex; gap: 10px; flex-wrap: wrap; margin: 10px 0; align-items: center; }
label { display: grid; gap: 3px; font-size: 12px; color: var(--aw-color-text-secondary); }
select, button { font: inherit; padding: 6px 10px; border: 0; border-radius: 8px; background: rgb(255 255 255 / 7%); color: inherit; }
button:not(:disabled) { cursor: pointer; } button:not(:disabled):hover { background: rgb(53 208 127 / 16%); } button:disabled { opacity: .45; }
.error { color: var(--aw-color-danger); } .hint { color: var(--aw-color-warning); }
</style>
