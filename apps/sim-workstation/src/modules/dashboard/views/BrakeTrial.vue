<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, type Evaluation, type ManagedResource, type Project, type RunRecord } from '../../../api'
import BrakePad from './BrakePad.vue'
import BrakeReport from './BrakeReport.vue'
import { prepareTrial } from '../models/brakeTrial'
import type { BrakeReportData } from '../models/brakeReport'

const props = defineProps<{ locked?: boolean }>()
const emit = defineEmits<{ busy: [value: boolean] }>()
const route = useRoute()
const projects = ref<Project[]>([]), resources = ref<ManagedResource[]>([])
const selectedProject = ref(''), selectedResource = ref(''), ruleId = ref(''), ruleVersion = ref('')
const baseline = computed(() => typeof route.query.baselineRunId === 'string' ? route.query.baselineRunId : null)
const run = ref<RunRecord | null>(null), report = ref<BrakeReportData | null>(null)
const phase = ref('准备专用试验场'), error = ref(''), busy = ref(false), loaded = ref(false)
const canStart = computed(() => loaded.value && !!selectedProject.value && !!ruleId.value && !busy.value && !props.locked)
function setBusy(value: boolean) { busy.value = value; emit('busy', value) }
async function loadCatalog() {
  try {
    const [p, r, rules] = await Promise.all([api.listProjects(), api.listResources('vehicle'), api.listEvaluationRules()])
    projects.value = p.projects; resources.value = r.resources.filter(item => item.config?.nativePhysics)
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
    run.value = await prepareTrial({ name: baseline.value ? 'Model 3 60 km/h 制动复测' : 'Model 3 60 km/h 紧急制动', projectId: selectedProject.value,
      baseline: baseline.value, resource: resources.value.find(r => r.id === selectedResource.value), ruleId: ruleId.value, ruleVersion: ruleVersion.value }, (text) => { phase.value = text }, controller.signal)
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
  <details class="trial" open data-testid="brake-trial">
    <summary>单车制动业务闭环 · {{ phase }}</summary>
    <BrakePad :locked="props.locked || busy" @busy="setBusy" @loaded="loaded = true" />
    <div class="fields">
      <label>项目 <select v-model="selectedProject" :disabled="busy"><option v-for="p in projects" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
      <label>车辆档案 <select v-model="selectedResource" :disabled="busy"><option value="">使用当前原生参数</option><option v-for="r in resources" :key="r.id" :value="r.id">{{ r.name }} v{{ r.version }}</option></select></label>
    </div>
    <p v-if="baseline" class="hint">将以 Run {{ baseline }} 作为复测基准。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="actions">
      <button type="button" :disabled="!canStart" @click="createRun">{{ run ? '重新创建任务' : '创建并初始化' }}</button>
      <button type="button" :disabled="!run || run.state !== 'READY' || busy" @click="start">明确启动制动测试</button>
      <button type="button" :disabled="!run || !['RUNNING','STOPPING'].includes(run.state) || busy" @click="abort">安全停止</button>
    </div>
    <BrakeReport v-if="report" :report="report" />
  </details>
</template>
<style scoped>
.trial { border: 1px solid var(--aw-color-border); padding: 10px; color: var(--aw-color-text-primary); }
summary { cursor: pointer; font-weight: 600; }
.fields, .actions { display: flex; gap: 10px; flex-wrap: wrap; margin: 10px 0; align-items: center; }
label { display: grid; gap: 3px; font-size: 12px; color: var(--aw-color-text-secondary); }
select, button { font: inherit; padding: 5px 8px; background: var(--aw-color-panel-secondary); border: 1px solid var(--aw-color-border); color: inherit; }
button:not(:disabled) { cursor: pointer; border-color: var(--aw-color-info); }
.error { color: var(--aw-color-danger); } .hint { color: var(--aw-color-warning); }
</style>
