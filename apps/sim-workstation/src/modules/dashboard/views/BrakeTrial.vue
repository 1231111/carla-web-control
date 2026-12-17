<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, type Evaluation, type ManagedResource, type Project, type RunRecord } from '../../../api'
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
const canStart = computed(() => loaded.value && !!selectedProject.value && !!ruleId.value && !!dynamicsBinding.value && !busy.value && !props.locked)
function setBusy(value: boolean) { busy.value = value; emit('busy', value) }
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
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { setBusy(false) }
}
async function start() {
  if (!run.value || run.value.state !== 'READY' || props.locked) return
  setBusy(true); error.value = ''; phase.value = '制动工况运行中'
  try {
    run.value = await api.brakeTrialAction(run.value.id, 'emergency-stop')
    for (let i = 0; i < 180; i++) {
      await new Promise(resolve => setTimeout(resolve, 500)); run.value = await api.getGatewayRun(run.value.id)
      if (run.value.brakeLoop?.finishedAt || ['STOPPED', 'FAILED'].includes(run.value.state)) break
    }
    const evaluations = (await api.listEvaluations({ runId: run.value.runId || undefined })).evaluations
    report.value = evaluations.find(item => item.runId === run.value?.runId)?.emergencyStop || null
    if (!report.value) throw new Error('运行结束但未找到制动报告')
    phase.value = '工况完成，报告已生成'
    await api.releaseGatewayRun(run.value.id)
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { setBusy(false) }
}
async function abort() {
  if (!run.value || !['RUNNING', 'STOPPING'].includes(run.value.state)) return
  setBusy(true); try { run.value = await api.brakeTrialAction(run.value.id, 'abort-stop-test') } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { setBusy(false) }
}
onMounted(loadCatalog)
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
    <div class="actions">
      <button type="button" :disabled="!canStart" @click="createRun">{{ run ? '重新创建任务' : '创建并初始化' }}</button>
      <button type="button" :disabled="!run || run.state !== 'READY' || busy" @click="start">明确启动制动测试</button>
      <button type="button" :disabled="!run || !['RUNNING','STOPPING'].includes(run.state) || busy" @click="abort">安全停止</button>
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
