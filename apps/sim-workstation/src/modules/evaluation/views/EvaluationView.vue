<!-- src/modules/evaluation/views/EvaluationView.vue — P17 测评：指标定义、规则版本、
  测评结果与报告、任务级汇总。判定结果只展示后端算出的真实值；缺失数据
  一律标“无法判定”，绝不默认通过。 -->
<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { RouterLink, routeLocationKey, routerKey } from 'vue-router'
import CapabilityEvidence from '../../requirements/views/CapabilityEvidence.vue'
import DynamicsEvidence from '../../resource-library/views/DynamicsEvidence.vue'
import SensorFaultEvidence from '../../live-engine/components/SensorFaultEvidence.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import RunTimeline from '../../simulation/components/RunTimeline.vue'
import FleetControl from '../../cloud-control/views/FleetControl.vue'
import BrakeReport from '../../dashboard/views/BrakeReport.vue'
import { brakeStatusLabel, type BrakeReportData } from '../../dashboard/models/brakeReport'
import { angleText, centerOfMassNote } from '../../simulation/models/bodyVelocity'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, AwTabs,
  confirmDialog, toast,
} from '../../../shared/components'
import {
  useEvaluationStore, categoryLabel, dataStatusLabel, metricValueText,
  resultLabel, ruleText, verdictLabel, verdictStatus,
} from '../stores/evaluation'
import { useDataCenterStore } from '../../data-center/stores/dataCenter'
import type { ExportFormat } from '../../data-center/contracts/index'
import type { TabItem, TableColumnItem } from '../../../shared/components'

const props = defineProps<{ section?: 'results' | 'metrics' | 'rules'; reportMode?: boolean }>()
const route = inject(routeLocationKey, null)
const router = inject(routerKey, null)
const reportRunId = computed(() => props.reportMode && typeof route?.query.runId === 'string'
  ? route.query.runId.trim() : '')
const fleetReport = computed(() => !!reportRunId.value && route?.query.mode === 'multi-vut')
const store = useEvaluationStore()
const velocity = computed(() => store.selectedEvaluation?.bodyVelocityAngle)
const dataStore = useDataCenterStore()
const activeTab = ref(['metrics','rules'].includes(String(route?.query.tab)) ? String(route?.query.tab) : 'results')
const currentSection = computed(() => props.section || activeTab.value)
const pageTitle = computed(() => props.reportMode ? '测评报告' : props.section === 'metrics'
  ? '测评指标' : props.section === 'rules' ? '测评规则' : props.section === 'results' ? '测评结果' : '测评')
const tabs: TabItem[] = [
  { name: 'results', label: '测评结果' },
  { name: 'metrics', label: '指标定义' },
  { name: 'rules', label: '规则版本' },
]

const evaluateRunId = ref('')
const taskQueryId = ref('')

// 列表内搜索/结论筛选只过滤已加载记录，不发请求、不改变判定结果。
const keyword = ref('')
const verdictFilter = ref<string | null>(null)
const verdictOptions = [
  { label: '全部结论', value: '' },
  ...['passed', 'failed', 'incomplete', 'not_evaluated']
    .map((verdict) => ({ label: verdictLabel(verdict), value: verdict })),
]
const filtering = computed(() => !!keyword.value.trim() || !!verdictFilter.value)
function clearFilters(): void {
  keyword.value = ''
  verdictFilter.value = null
}

const exporting = ref(false)
const exportNotice = ref('')
watch(() => store.selectedEvaluationId, () => { exportNotice.value = '' })
async function exportReport(format: ExportFormat): Promise<void> {
  const evaluation = store.selectedEvaluation
  if (!evaluation) return
  exporting.value = true
  exportNotice.value = ''
  try {
    const job = await dataStore.createExport({ runId: evaluation.runId }, format)
    if (job.status !== 'ready') throw new Error(job.reason || '报告导出未就绪')
    if (store.selectedEvaluationId === evaluation.id && job.missing.length) {
      exportNotice.value = `导出包含缺失项：${job.missing.join('；')}`
    }
    await dataStore.downloadExport(job)
    toast.success('报告数据已导出')
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e)
    if (store.selectedEvaluationId === evaluation.id) exportNotice.value = message
    toast.error(message)
  } finally {
    exporting.value = false
  }
}

async function refreshEvaluations(): Promise<void> {
  try { await readResults() }
  catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
}
async function readResults() {
  const runId = reportRunId.value
  await store.loadEvaluations(runId ? { runId } : {})
  if (runId && runId === reportRunId.value && !store.selectedEvaluation) {
    store.selectEvaluation(store.evaluations.find(item => item.runId === runId)?.id ?? null)
  }
}

// ---- 测评结果 ----
const assessmentLabel = (verdict: string, trial?: BrakeReportData['status']) => trial
  ? `${brakeStatusLabel[trial]} · 通用参考${verdictLabel(verdict)}` : verdictLabel(verdict)
const evaluationColumns: TableColumnItem[] = [
  { prop: 'runId', label: 'Run' },
  { prop: 'ruleVersion', label: '规则版本', width: 90 },
  { prop: 'verdictLabel', label: '总体结论', width: 240 },
  { prop: 'counts', label: '通过 / 不通过 / 无法判定', width: 190 },
  { prop: 'createdAt', label: '测评时间', width: 180 },
]
const evaluationRows = computed(() =>
  store.evaluations.filter(e => (!reportRunId.value || reportRunId.value === e.runId)
    && (!verdictFilter.value || e.verdict === verdictFilter.value)
    && (!keyword.value.trim() || [e.runId, e.taskId, e.ruleVersion, e.id]
      .some((f) => f?.toLowerCase().includes(keyword.value.trim().toLowerCase())))).map((e) => ({
    id: e.id,
    runId: e.runId,
    ruleVersion: e.ruleVersion,
    verdictLabel: assessmentLabel(e.verdict, e.emergencyStop?.runId === e.runId ? e.emergencyStop.status : undefined),
    counts: `${e.counts.passed} / ${e.counts.failed} / ${e.counts.inconclusive}`,
    createdAt: e.createdAt,
  })),
)
const resultMetricColumns: TableColumnItem[] = [
  { prop: 'name', label: '指标', width: 180 },
  { prop: 'category', label: '分类', width: 80 },
  { prop: 'value', label: '实测值', width: 110 },
  { prop: 'threshold', label: '阈值', width: 150 },
  { prop: 'result', label: '判定', width: 90 },
  { prop: 'dataStatus', label: '数据', width: 80 },
  { prop: 'detail', label: '说明' },
]
const metricRows = computed(() =>
  (store.selectedEvaluation?.metrics ?? []).map((m) => ({
    id: m.metricId,
    name: m.name,
    category: categoryLabel(m.category),
    value: `${metricValueText(m.value)} ${m.unit}`,
    threshold: ruleText(m.rule, m.threshold, m.unit),
    result: resultLabel(m.result),
    dataStatus: dataStatusLabel(m.dataStatus),
    detail: m.detail || m.dataSource,
  })),
)
const completenessRows = computed(() => {
  const c = store.selectedEvaluation?.completeness ?? {}
  return Object.entries(c).map(([key, entry]) => ({
    key,
    label: ({ runRecord: 'Run 记录', frames: '回放帧', telemetry: '遥测',
      sensorFault: '输入故障注入', sensorAlgorithm: '传感器算法', traffic: '同场交通',
      events: '事件', bsm: 'BSM', liveScan: '终态扫描' })[key] ?? key,
    status: dataStatusLabel(entry.status),
    detail: entry.detail || '—',
  }))
})

async function doEvaluate(): Promise<void> {
  const runId = evaluateRunId.value.trim()
  if (!runId) { toast.error('Run ID：不能为空'); return }
  const ok = await confirmDialog({
    title: '测评确认',
    message: `对 Run ${runId} 测评？优先采用冻结的规则和指标版本，重复测评会新建记录。`,
  })
  if (!ok) return
  try {
    await store.evaluateRun(runId)
    toast.success('测评完成')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function doReevaluate(): Promise<void> {
  const ev = store.selectedEvaluation
  if (!ev) return
  const ok = await confirmDialog({
    title: '重评确认',
    message: `对 Run ${ev.runId} 重新测评？将新建一条测评记录，不覆盖当前记录。`,
  })
  if (!ok) return
  try {
    await store.evaluateRun(ev.runId)
    toast.success('重评完成')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

async function querySelectedTask(): Promise<void> {
  const taskId = store.selectedEvaluation?.taskId
  if (!taskId) return
  taskQueryId.value = taskId
  await doTaskQuery()
}

async function doTaskQuery(): Promise<void> {
  const taskId = taskQueryId.value.trim()
  if (!taskId) { toast.error('任务 ID：不能为空'); return }
  try {
    await store.loadTaskEvaluation(taskId)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

// ---- 指标定义 ----
const metricColumns: TableColumnItem[] = [
  { prop: 'name', label: '指标' },
  { prop: 'category', label: '分类', width: 90 },
  { prop: 'threshold', label: '阈值', width: 170 },
  { prop: 'version', label: '版本', width: 70 },
  { prop: 'dataSource', label: '数据源' },
]
const metricDefRows = computed(() =>
  store.metrics.map((m) => ({
    id: m.id,
    name: m.name,
    category: categoryLabel(m.category),
    threshold: ruleText(m.rule, m.threshold, m.unit),
    version: `v${m.version}`,
    dataSource: m.dataSource,
  })),
)

const metricDialogOpen = ref(false)
const metricEditingId = ref<string | null>(null)
const metricFormId = ref('')
const metricFormCategory = ref('safety')
const metricFormName = ref('')
const metricFormType = ref('number')
const metricFormDescription = ref('')
const metricFormDataSource = ref('')
const metricFormFormula = ref('')
const metricFormUnit = ref('')
const metricFormThreshold = ref<number | ''>('')
const metricFormRule = ref('le')
const metricSaving = ref(false)
const categoryOptions = [
  { label: '安全', value: 'safety' }, { label: '轨迹', value: 'trajectory' },
  { label: '控制', value: 'control' }, { label: '动力学', value: 'dynamics' },
  { label: '感知', value: 'perception' }, { label: '定位', value: 'localization' },
  { label: '规划', value: 'planning' }, { label: '执行', value: 'execution' },
  { label: '传感器', value: 'sensor' }, { label: '系统资源', value: 'system' },
]
const ruleOptions = [
  { label: '等于（=）', value: 'eq' }, { label: '小于等于（≤）', value: 'le' },
  { label: '大于等于（≥）', value: 'ge' }, { label: '与 1 的偏差 ≤', value: 'abs_dev_le' },
]

function openMetricCreate(): void {
  metricEditingId.value = null
  metricFormId.value = ''
  metricFormCategory.value = 'safety'
  metricFormName.value = ''
  metricFormType.value = 'number'
  metricFormDescription.value = ''
  metricFormDataSource.value = ''
  metricFormFormula.value = ''
  metricFormUnit.value = ''
  metricFormThreshold.value = ''
  metricFormRule.value = 'le'
  metricDialogOpen.value = true
}

function openMetricEditThreshold(): void {
  const m = store.selectedMetric
  if (!m) return
  metricEditingId.value = m.id
  metricFormId.value = m.id
  metricFormCategory.value = m.category
  metricFormName.value = m.name
  metricFormType.value = m.type
  metricFormDescription.value = m.description
  metricFormDataSource.value = m.dataSource
  metricFormFormula.value = m.formula
  metricFormUnit.value = m.unit
  metricFormThreshold.value = m.threshold
  metricFormRule.value = m.rule
  metricDialogOpen.value = true
}

async function saveMetric(): Promise<void> {
  if (metricFormThreshold.value === '') { toast.error('阈值：不能为空'); return }
  metricSaving.value = true
  try {
    if (metricEditingId.value) {
      await store.updateMetric(metricEditingId.value, {
        threshold: Number(metricFormThreshold.value),
        rule: metricFormRule.value as 'eq' | 'le' | 'ge' | 'abs_dev_le',
      })
      toast.success('已保存为新版本，旧版保留')
    } else {
      if (!metricFormId.value.trim()) { toast.error('指标 ID：不能为空'); return }
      if (!metricFormName.value.trim()) { toast.error('名称：不能为空'); return }
      await store.createMetric({
        id: metricFormId.value.trim(),
        category: metricFormCategory.value,
        name: metricFormName.value.trim(),
        type: metricFormType.value,
        description: metricFormDescription.value,
        dataSource: metricFormDataSource.value,
        formula: metricFormFormula.value,
        unit: metricFormUnit.value,
        threshold: Number(metricFormThreshold.value),
        rule: metricFormRule.value as 'eq' | 'le' | 'ge' | 'abs_dev_le',
      })
      toast.success('指标已创建（v1）')
    }
    metricDialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    metricSaving.value = false
  }
}

// ---- 规则版本 ----
const ruleColumns: TableColumnItem[] = [
  { prop: 'version', label: '版本', width: 80 },
  { prop: 'metrics', label: '指标数', width: 80 },
  { prop: 'required', label: '必填数', width: 80 },
  { prop: 'note', label: '说明' },
  { prop: 'createdAt', label: '创建时间', width: 180 },
]
const ruleRows = computed(() =>
  store.rules.map((r) => ({
    id: r.id,
    version: r.version,
    metrics: String(r.metrics.length),
    required: String(r.required.length),
    note: r.note || '—',
    createdAt: r.createdAt,
  })),
)
const ruleDialogOpen = ref(false)
const ruleFormMetrics = ref('')
const ruleFormRequired = ref('')
const ruleFormNote = ref('')
const ruleSaving = ref(false)

function openRuleCreate(): void {
  ruleFormMetrics.value = store.latestRule?.metrics.join(', ') ?? ''
  ruleFormRequired.value = store.latestRule?.required.join(', ') ?? ''
  ruleFormNote.value = ''
  ruleDialogOpen.value = true
}

function parseIdList(text: string): string[] {
  return text.split(',').map((s) => s.trim()).filter(Boolean)
}

async function saveRule(): Promise<void> {
  const metrics = parseIdList(ruleFormMetrics.value)
  const required = parseIdList(ruleFormRequired.value)
  if (metrics.length === 0) { toast.error('指标列表：不能为空'); return }
  ruleSaving.value = true
  try {
    await store.createRule({ metrics, required, note: ruleFormNote.value })
    toast.success('规则已创建（新版本）')
    ruleDialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    ruleSaving.value = false
  }
}

watch([() => props.section, () => props.reportMode, currentSection, reportRunId, fleetReport], async ([, , section]) => {
  store.selectMetric(null)
  store.selectRule(null)
  store.selectEvaluation(null)
  metricDialogOpen.value = false
  ruleDialogOpen.value = false
  metricEditingId.value = null
  // 从任务带 runId 进入时预填测评入口：无记录时可直接对该 Run 测评，不必重抄 ID。
  evaluateRunId.value = reportRunId.value
  taskQueryId.value = ''
  clearFilters()
  exportNotice.value = ''
  if (fleetReport.value) return
  try {
    if (section === 'results') await readResults()
    else if (section === 'metrics') await store.loadMetrics()
    else await Promise.all([store.loadRules(), store.loadMetrics()])
  } catch {
    // The shared store retains the last successful records and exposes errors.
  }
}, { immediate: true })
</script>

<template>
  <AdminPageContainer :title="pageTitle" :subtitle="props.reportMode ? '测评结果、指标定义与规则版本；选中记录核对完整性并按 Run 导出报告' : undefined" data-testid="evaluation-page">
    <AwTabs v-if="!props.section && !fleetReport" v-model="activeTab" :tabs="tabs" />
    <div class="p17-tab-body" :class="{ 'report-body': props.reportMode }">
      <FleetControl v-if="fleetReport" :run-id="reportRunId" report-only />
      <template v-else-if="currentSection === 'results'">
        <div class="p17-toolbar">
          <AwInput v-model="evaluateRunId" placeholder="输入终态 Run ID" data-testid="evaluation-run-id" />
          <AwButton variant="primary" data-testid="evaluation-evaluate" @click="doEvaluate">测评</AwButton>
          <AwButton data-testid="evaluation-refresh" :loading="store.loading" @click="refreshEvaluations">刷新</AwButton>
        </div>
        <AwPanel title="测评记录" data-testid="evaluation-list-panel">
          <p v-if="reportRunId">
            筛选 Run {{ reportRunId }} ·
            <RouterLink v-if="router" to="/reports" data-testid="reports-show-all">显示全部报告</RouterLink>
            <a v-else href="/reports">显示全部报告</a>
          </p>
          <div class="p17-toolbar">
            <AwInput v-model="keyword" placeholder="搜索 Run / 任务 ID" aria-label="搜索测评记录" data-testid="evaluation-keyword" />
            <AwSelect
              v-model="verdictFilter"
              :options="verdictOptions"
              placeholder="全部结论"
              aria-label="按总体结论过滤"
              data-testid="evaluation-verdict-filter"
            />
            <AwButton v-if="filtering" data-testid="evaluation-clear-filters" @click="clearFilters">清除筛选</AwButton>
            <span v-if="!store.loading && store.evaluations.length" class="p17-hint" data-testid="evaluation-count">
              显示 {{ evaluationRows.length }} / 共 {{ store.evaluations.length }} 条，点击一行查看报告
            </span>
          </div>
          <p v-if="store.error" class="p17-error" role="alert">{{ store.error }}</p>
          <AwTable
            v-if="store.loading || evaluationRows.length"
            :columns="evaluationColumns"
            :data="evaluationRows"
            :loading="store.loading"
            row-key="id"
            :empty-text="store.error ? '测评记录加载失败' : '尚未测评'"
            :border="!props.reportMode"
            :max-height="props.reportMode ? '42vh' : undefined"
            highlight-current-row
            :current-row-key="store.selectedEvaluationId ?? undefined"
            aria-label="选择测评记录查看报告"
            @row-click="(row) => store.selectEvaluation(String(row.id))"
          />
          <AwEmpty
            v-else
            :description="store.error ? '测评记录加载失败' : filtering ? '没有匹配的测评记录'
              : reportRunId ? `Run ${reportRunId} 尚未测评` : '尚未测评'"
            data-testid="evaluation-empty"
           />
          <div class="empty-actions">
              <AwButton v-if="store.error" data-testid="evaluation-empty-retry" @click="refreshEvaluations">重新加载</AwButton>
              <AwButton v-else-if="filtering" data-testid="evaluation-empty-clear" @click="clearFilters">清除筛选</AwButton>
              <AwButton v-else-if="reportRunId" variant="primary" data-testid="evaluation-empty-evaluate" @click="doEvaluate">对该 Run 测评</AwButton>
              <RouterLink v-else-if="router" to="/tasks" data-testid="evaluation-empty-tasks">去测试任务查看可测评的 Run →</RouterLink>
            </div>
        </AwPanel>

        <AwPanel v-if="store.selectedEvaluation" title="测评报告" data-testid="evaluation-detail">
          <template v-if="props.reportMode" #header-actions>
            <AwButton data-testid="report-export-json" :disabled="exporting" @click="exportReport('json')">导出 JSON</AwButton>
            <AwButton variant="primary" data-testid="report-export-pdf" :loading="exporting" @click="exportReport('pdf')">导出 PDF</AwButton>
          </template>
          <p v-if="props.reportMode" class="p17-hint">导出按 Run 范围读取归档数据与测评记录；不是单条测评版本的导出。</p>
          <p v-if="exportNotice" role="status" class="p17-warn" data-testid="report-export-notice">{{ exportNotice }}</p>
          <p>
            {{ store.selectedEvaluation.emergencyStop?.runId === store.selectedEvaluation.runId ? '通用评测仅供参考' : '总体结论' }}
            <AwStatusTag :status="verdictStatus(store.selectedEvaluation.verdict)" :label="verdictLabel(store.selectedEvaluation.verdict)" />
            <span class="p17-hint">（规则版本 {{ store.selectedEvaluation.ruleVersion }}；通过 {{ store.selectedEvaluation.counts.passed }} · 不通过 {{ store.selectedEvaluation.counts.failed }} · 无法判定 {{ store.selectedEvaluation.counts.inconclusive }}）</span>
          </p>
          <p>Run：{{ store.selectedEvaluation.runId }} · 任务：{{ store.selectedEvaluation.taskId ?? '未关联' }} · 测评时间：{{ store.selectedEvaluation.createdAt }}</p>
          <div class="p17-toolbar" data-testid="evaluation-detail-actions">
            <RouterLink
              v-if="router"
              class="next-step"
              data-testid="report-next-data"
              :to="{ path: '/data-center', query: { runId: store.selectedEvaluation.runId } }"
            >查看原始数据 · {{ store.selectedEvaluation.runId }} →</RouterLink>
            <RouterLink
              v-if="router && store.selectedEvaluation.taskId"
              data-testid="report-back-task"
              :to="{ path: '/tasks', query: { select: store.selectedEvaluation.taskId } }"
            >回到测试任务 →</RouterLink>
            <AwButton data-testid="evaluation-reevaluate" @click="doReevaluate">重新测评（新建记录）</AwButton>
          </div>
          <template v-if="store.selectedEvaluation.emergencyStop">
            <BrakeReport v-if="store.selectedEvaluation.emergencyStop.runId === store.selectedEvaluation.runId"
              :report="store.selectedEvaluation.emergencyStop" />
            <p v-else role="alert" class="p17-warn">制动报告缺少与当前 Run 一致的证据，无法展示曲线或复测。</p>
          </template>
          <DynamicsEvidence v-if="store.selectedEvaluation.dynamicsReport || store.selectedEvaluation.dynamicsEvidence || store.selectedEvaluation.dynamicsReceipts"
            :evidence="store.selectedEvaluation.dynamicsReport ?? store.selectedEvaluation.dynamicsEvidence"
            :legacy="store.selectedEvaluation.dynamicsReceipts" />
          <SensorFaultEvidence :coverage="store.selectedEvaluation.sensorFaultCoverage" />
          <TrafficEvidence :coverage="store.selectedEvaluation.trafficCoverage" stopped />
          <RunTimeline :run-id="store.selectedEvaluation.runId" mode="single-ai" />
          <details v-if="store.selectedEvaluation.capabilityEvidence" style="overflow-wrap:anywhere">
            <summary>Run 快照与能力证据 · {{ store.selectedEvaluation.capabilityEvidence.ruleSource === 'frozen' ? '冻结规则' : '指定重评配置' }}</summary>
            <p>快照 SHA-256 {{ store.selectedEvaluation.capabilityEvidence.simulationSnapshotHash }}</p>
            <CapabilityEvidence frozen :registry="store.selectedEvaluation.capabilityEvidence.registry" />
          </details>
          <p v-else class="p17-hint">本记录缺少运行时能力快照，无法追溯当时的能力版本。</p>
          <section v-if="velocity?.referencePoint === 'carla-actor-origin-estimate'" data-testid="body-velocity-summary">
            <h4>车体原点速度夹角估计</h4>
            <p v-if="velocity.status === 'unavailable' || !velocity.forwardFrames">缺少有效前进帧，无法统计。</p>
            <p v-else>
              <span v-if="velocity.status === 'partial'" class="p17-warn">记录不完整，仅统计已核验帧。</span>
              绝对峰值 {{ angleText(velocity.peakAbsDeg) }}（原生帧 {{ velocity.peakFrame ?? '—' }}） ·
              均方根 {{ angleText(velocity.rmsDeg) }}
            </p>
            <p>前进 {{ velocity.forwardFrames }} 帧 · 逆向 {{ velocity.reverseFrames }} 帧 ·
              静止 {{ velocity.stationaryFrames }} 帧 · 低纵向速度 {{ velocity.lowLongitudinalFrames }} 帧 ·
              缺测 {{ velocity.missingFrames ?? '—' }} 帧 · 无效 {{ velocity.invalidFrames }} 帧</p>
            <p class="p17-hint">仅统计纵向速度 ≥ {{ velocity.minimumAbsLongitudinalMps }} m/s 的前进帧，不参与通过判定。{{ centerOfMassNote }}</p>
          </section>
          <p v-if="store.selectedEvaluation.configNotes.length > 0" class="p17-warn">
            配置说明：{{ store.selectedEvaluation.configNotes.join('；') }}
          </p>
          <h4>数据完整性</h4>
          <AwTable :columns="[{ prop: 'label', label: '检查项', width: 120 }, { prop: 'status', label: '状态', width: 80 }, { prop: 'detail', label: '说明' }]" :data="completenessRows" row-key="key" />
          <h4>指标明细</h4>
          <AwTable :columns="resultMetricColumns" :data="metricRows" row-key="id" />
        </AwPanel>

        <AwPanel title="任务级汇总" data-testid="evaluation-task-panel">
          <div class="p17-toolbar">
            <AwInput v-model="taskQueryId" placeholder="输入任务 ID" data-testid="evaluation-task-id" />
            <AwButton data-testid="evaluation-task-query" @click="doTaskQuery">查询汇总</AwButton>
            <AwButton
              v-if="store.selectedEvaluation?.taskId"
              data-testid="evaluation-task-query-selected"
              @click="querySelectedTask"
            >查当前报告所属任务 {{ store.selectedEvaluation.taskId }}</AwButton>
          </div>
          <p v-if="store.taskSummary">
            {{ store.taskSummary.runs.some(r => r.brakeStatus) ? '通用评测仅供参考' : '总体结论' }}
            <AwStatusTag :status="verdictStatus(store.taskSummary.verdict)" :label="verdictLabel(store.taskSummary.verdict)" />
            <span class="p17-hint">（已测评 {{ store.taskSummary.evaluatedRuns }} / 共 {{ store.taskSummary.totalRuns }} 个 Run）</span>
          </p>
          <AwTable
            v-if="store.taskSummary"
            :columns="[{ prop: 'runId', label: 'Run' }, { prop: 'verdict', label: '结论', width: 240 }, { prop: 'ruleVersion', label: '规则版本', width: 100 }, { prop: 'createdAt', label: '测评时间', width: 180 }]"
            :data="store.taskSummary.runs.map((r) => ({ id: r.runId, runId: r.runId, verdict: assessmentLabel(r.verdict, r.brakeStatus), ruleVersion: r.ruleVersion ?? '—', createdAt: r.createdAt ?? '—' }))"
            row-key="id"
          />
          <ul v-if="router && store.taskSummary?.runs.length" class="p17-run-links">
            <li v-for="run in store.taskSummary.runs" :key="run.runId">
              {{ run.runId }}
              <RouterLink :to="{ path: '/reports', query: { runId: run.runId } }">测评报告</RouterLink>
              <RouterLink :to="{ path: '/data-center', query: { runId: run.runId } }">原始数据</RouterLink>
            </li>
          </ul>
          <AwEmpty v-else-if="!store.taskSummary" description="输入任务 ID 查询其测评汇总" />
         <div v-if="store.selectedEvaluation?.taskId" class="empty-actions">
              <AwButton data-testid="evaluation-task-empty-query" @click="querySelectedTask">
                查当前报告所属任务 {{ store.selectedEvaluation.taskId }}
              </AwButton>
            </div>
        </AwPanel>
      </template>

      <template v-if="currentSection === 'metrics'">
        <div class="p17-toolbar">
          <AwButton variant="primary" data-testid="metrics-new" @click="openMetricCreate">新建指标</AwButton>
        </div>
        <AwPanel title="指标定义列表" data-testid="metrics-panel">
          <AwTable
            v-if="store.loading || metricDefRows.length"
            :columns="metricColumns"
            :data="metricDefRows"
            :loading="store.loading"
            row-key="id"
            highlight-current-row
            :current-row-key="store.selectedMetricId ?? undefined"
            aria-label="选择指标定义查看详情"
            empty-text="暂无指标定义"
            @row-click="(row) => store.selectMetric(String(row.id))"
          />
          <AwEmpty v-else :description="store.error ? '指标定义加载失败' : '暂无指标定义'" data-testid="metrics-empty" />
         <div class="empty-actions">
              <AwButton v-if="store.error" @click="store.loadMetrics().catch(() => {})">重新加载</AwButton>
              <AwButton v-else variant="primary" data-testid="metrics-empty-new" @click="openMetricCreate">新建指标</AwButton>
            </div>
        </AwPanel>

        <AwPanel v-if="store.selectedMetric" title="指标详情" data-testid="metrics-detail">
          <p>名称：{{ store.selectedMetric.name }} · 分类：{{ categoryLabel(store.selectedMetric.category) }} · 版本：v{{ store.selectedMetric.version }}</p>
          <p>阈值：{{ ruleText(store.selectedMetric.rule, store.selectedMetric.threshold, store.selectedMetric.unit) }}</p>
          <p>数据源：{{ store.selectedMetric.dataSource }}</p>
          <p>公式：{{ store.selectedMetric.formula }}</p>
          <p>描述：{{ store.selectedMetric.description || '—' }}</p>
          <p class="p17-hint">阈值未在规格书/技术要求书中给出的一律为我方提议，不得引用为规格要求；BSM 至少 4 辆为需求书 §2.4 原文。</p>
          <div class="p17-toolbar">
            <AwButton data-testid="metrics-edit-threshold" @click="openMetricEditThreshold">修改阈值（新版本）</AwButton>
          </div>
        </AwPanel>
      </template>

      <template v-if="currentSection === 'rules'">
        <div class="p17-toolbar">
          <AwButton variant="primary" data-testid="rules-new" @click="openRuleCreate">新建规则版本</AwButton>
        </div>
        <AwPanel title="规则版本列表" data-testid="rules-panel">
          <AwTable
            v-if="store.loading || ruleRows.length"
            :columns="ruleColumns"
            :data="ruleRows"
            :loading="store.loading"
            row-key="id"
            highlight-current-row
            :current-row-key="store.selectedRuleId ?? undefined"
            aria-label="选择规则版本查看详情"
            empty-text="暂无规则版本"
            @row-click="(row) => store.selectRule(String(row.id))"
          />
          <AwEmpty v-else :description="store.error ? '规则版本加载失败' : '暂无规则版本'" data-testid="rules-empty" />
         <div class="empty-actions">
              <AwButton v-if="store.error" @click="store.loadRules().catch(() => {})">重新加载</AwButton>
              <AwButton v-else variant="primary" data-testid="rules-empty-new" @click="openRuleCreate">新建规则版本</AwButton>
            </div>
        </AwPanel>

        <AwPanel v-if="store.selectedRule" title="规则详情" data-testid="rules-detail">
          <p>版本：{{ store.selectedRule.version }} · 指标 {{ store.selectedRule.metrics.length }} 项 · 必填 {{ store.selectedRule.required.length }} 项</p>
          <p>说明：{{ store.selectedRule.note || '—' }}</p>
          <p>指标：{{ store.selectedRule.metrics.join('、') }}</p>
          <p>必填：{{ store.selectedRule.required.join('、') || '无' }}</p>
          <p class="p17-hint">规则不可原地修改；改阈值请到指标定义页（产生新版本），改指标集请新建规则版本。旧测评记录保留当时所用规则版本。</p>
        </AwPanel>
      </template>

    </div>

    <AwDialog
      v-model="metricDialogOpen"
      :title="metricEditingId ? '修改阈值（将产生新版本）' : '新建指标'"
      :confirm-loading="metricSaving"
      @confirm="saveMetric"
    >
      <div class="p17-form">
        <template v-if="!metricEditingId">
          <label>指标 ID</label>
          <AwInput v-model="metricFormId" placeholder="如 safety.collisions" />
          <label>分类</label>
          <AwSelect v-model="metricFormCategory" :options="categoryOptions" />
          <label>名称</label>
          <AwInput v-model="metricFormName" placeholder="指标名称" />
          <label>类型</label>
          <AwSelect v-model="metricFormType" :options="[{ label: '数值', value: 'number' }, { label: '计数', value: 'count' }]" />
          <label>描述</label>
          <AwInput v-model="metricFormDescription" placeholder="指标含义" />
          <label>数据源</label>
          <AwInput v-model="metricFormDataSource" placeholder="数据来源" />
          <label>公式</label>
          <AwInput v-model="metricFormFormula" placeholder="计算公式" />
          <label>单位</label>
          <AwInput v-model="metricFormUnit" placeholder="如 m、s、m/s" />
        </template>
        <template v-else>
          <p>指标：{{ metricFormId }}（当前 v{{ store.selectedMetric?.version }}；保存后产生新版本，旧版保留）</p>
        </template>
        <label>阈值</label>
        <AwInput v-model="metricFormThreshold" placeholder="数值阈值" />
        <label>判定规则</label>
        <AwSelect v-model="metricFormRule" :options="ruleOptions" />
      </div>
    </AwDialog>

    <AwDialog
      v-model="ruleDialogOpen"
      title="新建规则版本"
      :confirm-loading="ruleSaving"
      @confirm="saveRule"
    >
      <div class="p17-form">
        <label>指标列表（逗号分隔的指标 ID）</label>
        <AwInput v-model="ruleFormMetrics" placeholder="如 safety.collisions, safety.min_ttc" />
        <label>必填指标（逗号分隔，须在指标列表内）</label>
        <AwInput v-model="ruleFormRequired" placeholder="如 safety.collisions" />
        <label>说明</label>
        <AwInput v-model="ruleFormNote" placeholder="版本说明（可选）" />
        <p class="p17-hint">可用指标：{{ store.metrics.map((m) => m.id).join('、') }}</p>
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.p17-tab-body { padding: var(--aw-space-md); }
.report-body { padding: 0; overflow-wrap: anywhere; }
.report-body [data-testid="evaluation-list-panel"] :deep(.el-table__row) { cursor: pointer; }
.report-body h4 { margin: var(--aw-space-lg) 0 var(--aw-space-sm); }
.p17-error { color: var(--aw-color-danger); }
.p17-toolbar { display: flex; gap: var(--aw-space-md); margin-bottom: var(--aw-space-md); align-items: center; flex-wrap: wrap; }
.p17-toolbar a, .p17-run-links a { color: var(--aw-color-info); margin-inline: 5px; }
.p17-toolbar a.next-step { font-weight: 600; }
.p17-run-links { margin: var(--aw-space-sm) 0 0; padding-left: 18px; }
.p17-hint { color: var(--aw-color-text-secondary); font-size: 12px; }
.p17-warn { color: var(--aw-color-warning); }
.p17-form { display: flex; flex-direction: column; gap: var(--aw-space-sm); }
.p17-form label { font-size: 12px; color: var(--aw-color-text-secondary); }
.empty-actions { display: flex; justify-content: center; gap: var(--aw-space-sm); padding-bottom: var(--aw-space-md); flex-wrap: wrap; }
</style>
