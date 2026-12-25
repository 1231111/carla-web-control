<!-- src/modules/tasks/views/TasksView.vue — P16 管理业务：测试计划与测试任务真实页。
  计划组织用例；任务绑定场景版本、算法版本、执行配置，支持提交/取消/重试，
  状态与结果聚合由后端按其 Runs 派生。 -->
<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, routeLocationKey, routerKey } from 'vue-router'
import { sectionDestination } from '../../../app/layout/nav'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import { replayLink, reportLink, retestLink } from '../../dashboard/models/brakeReport'
import { useRecordSelection } from '../../../app/layout/useRecordSelection'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, AwTabs,
  confirmDialog, toast,
} from '../../../shared/components'
import type { StatusKind } from '../../../shared/components'
import {
  useTasksStore, canCancelTask, canRetryTask, canSubmitTask, planStatusLabel,
  runResultLabel, taskStatusLabel, executionTargetLabel,
} from '../stores/tasks'
import { api } from '../api/index'
import type { Algorithm } from '../../algorithms/contracts/index'
import type { ManagedResource } from '../../resource-library/contracts/index'
import type { Project } from '../../projects/contracts/index'
import type { ScenarioSummary } from '../../scenarios/contracts/index'
import type { TestPlan, TaskExecutionConfig, ExecutionTarget } from '../contracts/index'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import {
  dynamicsBindingForVehicle, fleetDynamicsBindings, singleDynamicsBinding,
  type DynamicsBinding,
} from '../../resource-library/nativeMass'
import type { ScenarioVersion } from '../../simulation/models/scene'
import type { TabItem, TableColumnItem } from '../../../shared/components'

const props = defineProps<{ section?: 'plans' | 'tasks' }>()
const store = useTasksStore()
const fleet = computed(() => store.selectedTask?.executionConfig.mode === 'multi-vut')
const brakeTest = computed(() => store.selectedTask?.executionConfig.brakeTest)
const activeTab = ref(new URLSearchParams(location.search).get('tab') === 'plans' ? 'plans' : 'tasks')
const currentSection = computed(() => props.section || activeTab.value)
const pageTitle = computed(() => currentSection.value === 'plans' ? '测试计划' : '测试任务')
const tabs: TabItem[] = [
  { name: 'tasks', label: '测试任务' },
  { name: 'plans', label: '测试计划' },
]

const projects = ref<Project[]>([])
const scenarios = ref<ScenarioSummary[]>([])
const algorithms = ref<Algorithm[]>([])
const dynamicsResources = ref<ManagedResource[]>([])
const dynamicsLoading = ref(false)
async function loadDynamicsResources(): Promise<void> {
  dynamicsLoading.value = true
  try { dynamicsResources.value = (await api.listResources('vehicle')).resources }
  catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  finally { dynamicsLoading.value = false }
}
const selectedDynamicsBinding = computed(() => dynamicsBindingForVehicle(
  store.selectedTask?.executionConfig as Record<string, unknown> | undefined))
const selectedFleetBindings = computed(() => fleetDynamicsBindings(
  store.selectedTask?.executionConfig as Record<string, unknown> | undefined)
  .filter(row => row.resourceVersion))
const route = inject(routeLocationKey, null)
const router = inject(routerKey, null)
const routeProject = computed(() => {
  const id = route?.query.projectId
  return typeof id === 'string' && id.trim() && !route?.query.select ? id : null
})
const projectFilter = ref<string | null>(routeProject.value)
const keyword = ref('')
const statusFilter = ref<string | null>(null)
const { notice, selectRow, loaded } = useRecordSelection({
  path: '/tasks', label: '测试任务', records: () => store.tasks, select: store.selectTask,
  resetFilters() {
    const filtered = !!projectFilter.value || !!keyword.value || !!statusFilter.value
    projectFilter.value = null
    keyword.value = ''
    statusFilter.value = null
    return filtered
  },
  reload: loadFiltered,
  create: openTaskCreate,
})

const projectOptions = computed(() => [
  { label: '全部项目', value: '' },
  ...projects.value.map((p) => ({ label: p.name, value: p.id })),
])
const projectNameOf = (projectId: string): string =>
  projects.value.find((p) => p.id === projectId)?.name ?? projectId

// 列表内搜索/状态筛选只过滤已加载记录，不发请求、不改变后端状态。
const statusOptions = [
  { label: '全部状态', value: '' },
  ...['draft', 'submitted', 'running', 'paused', 'completed', 'failed', 'cancelled', 'incomplete']
    .map((status) => ({ label: taskStatusLabel(status), value: status })),
]
const filtering = computed(() =>
  !!projectFilter.value || !!keyword.value.trim() || !!statusFilter.value)
function clearFilters(): void {
  keyword.value = ''
  statusFilter.value = null
  if (projectFilter.value) {
    projectFilter.value = null
    changeProject()
  }
}
const matchesKeyword = (fields: Array<string | null | undefined>): boolean => {
  const needle = keyword.value.trim().toLowerCase()
  return !needle || fields.some((f) => f?.toLowerCase().includes(needle))
}
/** 状态色如实区分：不完整/暂停为警告，运行中为进行色，不与草稿混同。 */
function taskStatusKind(status: string): StatusKind {
  if (status === 'completed') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'incomplete' || status === 'paused') return 'warning'
  if (status === 'running' || status === 'submitted') return 'primary'
  return 'info'
}
const latestRun = computed(() => {
  const runs = store.selectedTask?.aggregation.runs ?? []
  return runs.length ? runs[runs.length - 1] : null
})

function changeProject() {
  if (route && router && (route.path === '/tasks' || route.path === '/test-plans')) {
    const { select, create, ...query } = route.query
    void router.replace({ path: route.path, query: { ...query, projectId: projectFilter.value || undefined }, hash: route.hash })
  }
  store.selectTask(null)
  store.selectPlan(null)
  void loadFiltered()
}

watch(routeProject, id => {
  if (route?.path !== '/tasks' && route?.path !== '/test-plans') return
  if (route?.query.select || (projectFilter.value || null) === id) return
  projectFilter.value = id
  store.selectTask(null)
  store.selectPlan(null)
  void loadFiltered()
})

const planColumns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'projectName', label: '项目', width: 160 },
  { prop: 'caseCount', label: '用例数', width: 80 },
  { prop: 'statusLabel', label: '状态', width: 100 },
]
const planRows = computed(() =>
  store.plans.filter(p => (!projectFilter.value || p.projectId === projectFilter.value)
    && matchesKeyword([p.name, p.id])).map((p) => ({
    id: p.id,
    name: p.name,
    projectName: projectNameOf(p.projectId),
    caseCount: String(p.cases.length),
    statusLabel: planStatusLabel(p.status),
  })),
)

const taskColumns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'projectName', label: '项目', width: 140 },
  { prop: 'executionTarget', label: '执行目标', width: 190 },
  { prop: 'statusLabel', label: '状态', width: 100 },
  { prop: 'outcome', label: '结果', width: 110 },
  { prop: 'summary', label: 'Run 汇总', width: 260 },
]
const taskRows = computed(() =>
  store.tasks.filter(t => (!projectFilter.value || t.projectId === projectFilter.value)
    && (!statusFilter.value || t.status === statusFilter.value)
    && matchesKeyword([t.name, t.id, t.scenarioVersionId, t.algorithmVersionId])).map((t) => ({
    id: t.id,
    name: t.name,
    projectName: projectNameOf(t.projectId),
    executionTarget: executionTargetLabel(t.executionConfig.executionTarget),
    statusLabel: taskStatusLabel(t.status),
    outcome: taskStatusLabel(t.aggregation.outcome),
    summary: `共 ${t.aggregation.summary.total} · 完成 ${t.aggregation.summary.completed} · 失败 ${t.aggregation.summary.failed} · 运行中 ${t.aggregation.summary.running} · 未知 ${t.aggregation.summary.unknown}`,
  })),
)

// ---- 计划表单 ----
const planDialogOpen = ref(false)
const planEditingId = ref<string | null>(null)
const planFormProject = ref<string | null>(null)
const planFormName = ref('')
const planFormCases = ref('')
const planFormStatus = ref<string | null>(null)
const planSaving = ref(false)
const planFormDynamics = ref<DynamicsBinding | null>(null)
/** 打开编辑时的统一档案；未改动时保留各用例自己的冻结绑定，不静默覆盖。 */
const planFormDynamicsInitial = ref<DynamicsBinding | null>(null)
// ---- 计划生成任务 ----
const generateOpen = ref(false)
const generateMode = ref<'per-case' | 'unified'>('per-case')
const generateDynamics = ref<DynamicsBinding | null>(null)
const generating = ref(false)

// ---- 任务表单 ----
const taskDialogOpen = ref(false)
const taskEditingId = ref<string | null>(null)
const taskEditingUpdatedAt = ref<string | null>(null)
const taskFormDynamics = ref<DynamicsBinding | null>(null)
const taskSaving = ref(false)
const taskFormProject = ref<string | null>(null)
const taskFormName = ref('')
const taskFormScenario = ref<string | null>(null)
const taskFormVersion = ref<string | null>(null)
const taskVersions = ref<ScenarioVersion[]>([])
const taskFormAlgorithm = ref<string | null>(null)
const taskFormAlgorithmVersion = ref('')
const taskFormPlan = ref<string | null>(null)
const availablePlans = computed(() => store.plans.filter(p => p.projectId === taskFormProject.value))
let openingTaskForm = false
watch(taskFormProject, () => { if (!openingTaskForm) taskFormPlan.value = null }, { flush: 'sync' })
const taskFormNpc = ref<number | ''>(8)
const taskFormSeed = ref<number | ''>(42)
const taskFormTimeScale = ref<number | ''>(1)
const taskFormDuration = ref<number | ''>('')
const taskFormEvaluation = ref('')
const taskFormTarget = ref<ExecutionTarget>('carla-gateway')
const preflightCheckNames: Record<string, string> = {
  execution_target: '执行目标', scene_binding: '场景版本与快照', algorithm_binding: '算法版本',
  algorithm_contract: '算法输入输出契约', algorithm_runtime: '算法执行接入',
  gateway_available: '网关接口', gateway_connected: '引擎连接', gateway_identity: '世界与传感器来源',
  gateway_clock: '真实时钟新鲜度', gateway_run_lifecycle: '运行控制能力',
  platform_execution_transport: '平台执行链路', gateway_observation: '网关观察',
  simulation_snapshot: '运行快照与版本', gateway_algorithm_sensors: '算法传感器输入',
}
const preflightRows = computed(() => (store.preflight?.checks ?? []).map((check, index) => ({
  id: index, name: preflightCheckNames[check.name] ?? check.name, result: check.passed ? '通过' : '未通过', detail: check.detail,
})))
const taskPreflight = computed(() => store.preflightTaskId === store.selectedTaskId ? store.preflight : null)
let disposed = false, scenarioVersionSequence = 0

function parseJsonField(text: string, label: string, required: boolean): Record<string, unknown> | unknown[] | null {
  const trimmed = text.trim()
  if (!trimmed) {
    if (required) toast.error(`${label}：不能为空`)
    return required ? null : {}
  }
  try {
    return JSON.parse(trimmed) as Record<string, unknown> | unknown[]
  } catch {
    toast.error(`${label}：JSON 解析失败`)
    return null
  }
}

function openPlanCreate(): void {
  planEditingId.value = null
  planFormProject.value = projectFilter.value || null
  planFormName.value = ''
  planFormCases.value = '[]'
  planFormStatus.value = null
  planFormDynamics.value = null
  planFormDynamicsInitial.value = null
  void loadDynamicsResources()
  planDialogOpen.value = true
}
function openPlanEdit(): void {
  const p = store.selectedPlan
  if (!p) return
  planEditingId.value = p.id
  planFormProject.value = p.projectId
  planFormName.value = p.name
  planFormCases.value = JSON.stringify(p.cases, null, 2)
  planFormStatus.value = p.status
  planFormDynamics.value = dynamicsBindingForVehicle(
    p.cases[0] as unknown as Record<string, unknown> | undefined)
  planFormDynamicsInitial.value = planFormDynamics.value
  void loadDynamicsResources()
  planDialogOpen.value = true
}
async function savePlan(): Promise<void> {
  const cases = parseJsonField(planFormCases.value, '用例', false)
  if (cases === null || !Array.isArray(cases)) {
    if (cases !== null) toast.error('用例：必须是 JSON 数组')
    return
  }
  if (cases.length && !planFormDynamics.value) {
    toast.error('未绑定动力学档案：计划用例必须统一绑定动力学档案（冻结版本）后才能保存')
    return
  }
  const dynamicsUnchanged = !!planEditingId.value
    && planFormDynamics.value?.id === planFormDynamicsInitial.value?.id
    && planFormDynamics.value?.version === planFormDynamicsInitial.value?.version
  const boundCases = (cases as TestPlan['cases']).map(item => {
    if (!planFormDynamics.value) return item
    // 编辑且未改统一档案：已绑定用例保留各自冻结版本，只补齐未绑定用例。
    if (dynamicsUnchanged
      && dynamicsBindingForVehicle(item as unknown as Record<string, unknown>)) return item
    return { ...item, dynamicsBinding: singleDynamicsBinding(planFormDynamics.value),
      resourceVersions: [planFormDynamics.value],
      resourceIds: [...new Set([...(item.resourceIds ?? []), planFormDynamics.value.id])] }
  })
  planSaving.value = true
  try {
    if (planEditingId.value) {
      await store.updatePlan(planEditingId.value, {
        name: planFormName.value,
        cases: boundCases,
        status: planFormStatus.value ?? undefined,
      })
      toast.success('测试计划已更新')
    } else {
      if (!planFormProject.value) {
        toast.error('projectId: 请选择项目')
        return
      }
      await store.createPlan({
        projectId: planFormProject.value,
        name: planFormName.value,
        cases: boundCases,
      })
      toast.success('测试计划已创建')
    }
    planDialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    planSaving.value = false
  }
}
async function deletePlan(): Promise<void> {
  const p = store.selectedPlan
  if (!p) return
  const ok = await confirmDialog({ message: `删除测试计划“${p.name}”？被任务引用时无法删除。`, title: '删除测试计划' })
  if (!ok) return
  try {
    await store.deletePlan(p.id)
    toast.success('测试计划已删除')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

function openGenerate(): void {
  const plan = store.selectedPlan
  if (!plan) return
  if (!plan.cases.length) { toast.error('该计划暂无用例，无法生成任务'); return }
  const caseBinding = (item: TestPlan['cases'][number]) =>
    dynamicsBindingForVehicle(item as unknown as Record<string, unknown>)
  const allBound = plan.cases.every(item => caseBinding(item))
  generateMode.value = allBound ? 'per-case' : 'unified'
  generateDynamics.value = plan.cases[0] ? caseBinding(plan.cases[0]) : null
  void loadDynamicsResources()
  generateOpen.value = true
}
async function generateTasks(): Promise<void> {
  const plan = store.selectedPlan
  if (!plan || generating.value) return
  const caseBindings = plan.cases.map(item =>
    dynamicsBindingForVehicle(item as unknown as Record<string, unknown>))
  if (generateMode.value === 'per-case' && caseBindings.some(binding => !binding)) {
    toast.error('未绑定动力学档案：每个生成任务都必须冻结绑定动力学档案，请选统一档案或补齐用例绑定')
    return
  }
  if (generateMode.value === 'unified' && !generateDynamics.value) {
    toast.error('未绑定动力学档案：请选择统一动力学档案（冻结版本）后再生成')
    return
  }
  generating.value = true
  try {
    // 后端生成全有或全无；继承顺序 模板 < 用例 executionConfig < 用例绑定，
    // 因此统一档案只补齐未绑定用例，已绑定的用例保留其冻结版本。
    const result = await store.generateTasksFromPlan(plan.id, {
      executionConfig: {
        executionTarget: 'carla-gateway', mode: 'single-ai',
        ...(generateMode.value === 'unified' && generateDynamics.value ? {
          dynamicsBinding: singleDynamicsBinding(generateDynamics.value),
          resourceVersions: [generateDynamics.value],
        } : {}),
      },
    })
    toast.success(`已由计划生成 ${result.count} 个测试任务（动力学档案冻结绑定）`)
    generateOpen.value = false
  } catch (e) {
    toast.error(`计划生成失败（未生成任务）：${e instanceof Error ? e.message : String(e)}`)
  } finally { generating.value = false }
}

function openTaskCreate(): void {
  openingTaskForm = true
  taskEditingId.value = null
  taskEditingUpdatedAt.value = null
  taskFormDynamics.value = null
  void loadDynamicsResources()
  taskFormProject.value = projectFilter.value || null
  taskFormName.value = ''
  taskFormScenario.value = null
  taskFormVersion.value = null
  taskVersions.value = []
  // 算法中心「绑定任务」带 algorithmId 跳转时预选该算法版本。
  taskFormAlgorithm.value = typeof route?.query.algorithmId === 'string'
    ? route.query.algorithmId : null
  taskFormAlgorithmVersion.value = typeof route?.query.algorithmVersion === 'string'
    ? route.query.algorithmVersion : ''
  taskFormPlan.value = null
  taskFormNpc.value = 8
  taskFormSeed.value = 42
  taskFormTimeScale.value = 1
  taskFormDuration.value = ''
  taskFormEvaluation.value = ''
  taskFormTarget.value = 'carla-gateway'
  scenarioVersionSequence++
  openingTaskForm = false
  taskDialogOpen.value = true
}
function openTaskEdit(): void {
  const task = store.selectedTask
  if (!task) return
  if (task.status !== 'draft' || task.runIds.length) {
    toast.error('仅草稿且未运行的任务可编辑；已提交/运行中的任务绑定已冻结，请另建任务')
    return
  }
  openingTaskForm = true
  taskEditingId.value = task.id
  taskEditingUpdatedAt.value = task.updatedAt
  taskFormProject.value = task.projectId
  taskFormName.value = task.name
  taskFormScenario.value = task.scenarioId ?? null
  taskFormVersion.value = task.scenarioVersionId
  taskVersions.value = []
  const algorithmRef = task.algorithmVersionId ?? ''
  const at = algorithmRef.lastIndexOf('@v')
  taskFormAlgorithm.value = at > 0 ? algorithmRef.slice(0, at) : algorithmRef || null
  taskFormAlgorithmVersion.value = at > 0 ? algorithmRef.slice(at + 2) : ''
  taskFormPlan.value = task.testPlanId ?? null
  const config = task.executionConfig
  taskFormNpc.value = typeof config.npcCount === 'number' ? config.npcCount : 8
  taskFormSeed.value = typeof config.seed === 'number' ? config.seed : 42
  taskFormTimeScale.value = typeof config.timeScale === 'number' ? config.timeScale : 1
  taskFormDuration.value = typeof config.durationSec === 'number' ? config.durationSec : ''
  taskFormEvaluation.value = JSON.stringify(task.evaluationConfig ?? {}, null, 2)
  taskFormTarget.value = 'carla-gateway'
  taskFormDynamics.value = dynamicsBindingForVehicle(config as Record<string, unknown>)
  void loadDynamicsResources()
  if (taskFormScenario.value) void onTaskScenarioChange().then(() => {
    taskFormVersion.value = task.scenarioVersionId
  })
  openingTaskForm = false
  taskDialogOpen.value = true
}
async function onTaskScenarioChange(): Promise<void> {
  const sequence = ++scenarioVersionSequence, scenarioId = taskFormScenario.value
  taskFormVersion.value = null
  taskVersions.value = []
  if (!scenarioId) return
  try {
    const res = await api.listScenarioVersions(scenarioId)
    if (disposed || sequence !== scenarioVersionSequence || taskFormScenario.value !== scenarioId || !taskDialogOpen.value) return
    taskVersions.value = res.versions ?? []
  } catch (e) {
    if (disposed || sequence !== scenarioVersionSequence) return
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function saveTask(): Promise<void> {
  if (!taskFormProject.value) {
    toast.error('projectId: 请选择项目')
    return
  }
  if (!taskFormVersion.value) {
    toast.error('scenarioVersionId: 请先选场景，再选已发布版本')
    return
  }
  if (!taskFormDynamics.value) {
    toast.error('未绑定动力学档案：正式任务必须绑定动力学档案（冻结版本）后才能保存')
    return
  }
  const evaluation = parseJsonField(taskFormEvaluation.value, '测评配置', false)
  if (evaluation === null || Array.isArray(evaluation)) {
    if (evaluation !== null) toast.error('测评配置：必须是 JSON 对象')
    return
  }
  const existingConfig = taskEditingId.value
    ? store.tasks.find(item => item.id === taskEditingId.value)?.executionConfig : undefined
  const executionConfig: TaskExecutionConfig = {
    ...(existingConfig ?? {}), executionTarget: taskFormTarget.value,
    mode: existingConfig?.mode ?? 'single-ai',
    dynamicsBinding: singleDynamicsBinding(taskFormDynamics.value),
    resourceVersions: [taskFormDynamics.value,
      ...((existingConfig?.resourceVersions ?? []).filter(row => row.type !== 'vehicle'))],
  }
  delete executionConfig.dynamicsBindings
  if (taskFormNpc.value !== '') executionConfig.npcCount = taskFormNpc.value
  if (taskFormSeed.value !== '') executionConfig.seed = taskFormSeed.value
  if (taskFormTimeScale.value !== '') executionConfig.timeScale = taskFormTimeScale.value
  if (taskFormDuration.value !== '') executionConfig.durationSec = taskFormDuration.value
  taskSaving.value = true
  try {
    const algorithmVersionId = taskFormAlgorithm.value
      ? taskFormAlgorithmVersion.value.trim()
        ? `${taskFormAlgorithm.value}@v${taskFormAlgorithmVersion.value.trim()}`
        : taskFormAlgorithm.value
      : undefined
    const input = {
      projectId: taskFormProject.value,
      name: taskFormName.value,
      scenarioVersionId: taskFormVersion.value,
      algorithmVersionId,
      testPlanId: taskFormPlan.value ?? undefined,
      executionConfig,
      evaluationConfig: evaluation as Record<string, unknown>,
    }
    if (taskEditingId.value) {
      await store.updateTask(taskEditingId.value,
        { ...input, expectedUpdatedAt: taskEditingUpdatedAt.value ?? undefined })
      toast.success('测试任务已更新（动力学档案冻结绑定）')
    } else {
      await store.createTask(input)
      toast.success('测试任务已创建（草稿，动力学档案冻结绑定）')
    }
    taskDialogOpen.value = false
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    taskSaving.value = false
  }
}
async function onSubmitTask(): Promise<void> {
  const t = store.selectedTask
  if (!t) return
  try {
    const updated = await store.submitTask(t.id)
    toast.success(`任务已提交，派生状态：${taskStatusLabel(updated.status)}`)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function onCancelTask(): Promise<void> {
  const t = store.selectedTask
  if (!t) return
  const ok = await confirmDialog({ message: `取消任务“${t.name}”？运行中的 Run 会被停止。`, title: '取消任务' })
  if (!ok) return
  try {
    await store.cancelTask(t.id)
    toast.success('任务已取消')
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function onRetryTask(): Promise<void> {
  const t = store.selectedTask
  if (!t) return
  const ok = await confirmDialog({ message: `重试任务“${t.name}”？将按原绑定重新创建并启动 Run。`, title: '重试任务' })
  if (!ok) return
  try {
    const updated = await store.retryTask(t.id)
    toast.success(`任务已重试，派生状态：${taskStatusLabel(updated.status)}`)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}
async function onRefreshTask(): Promise<void> {
  const t = store.selectedTask
  if (!t) return
  try {
    await store.refreshTask(t.id)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

const refreshing = ref(false)
let refreshSequence = 0
async function refresh(): Promise<void> {
  const sequence = ++refreshSequence
  const section = currentSection.value
  refreshing.value = true
  const results = await Promise.allSettled([
    api.listProjects(),
    section === 'tasks' ? api.listScenarios() : null,
    section === 'tasks' ? api.listAlgorithms() : null,
  ])
  if (sequence !== refreshSequence) return
  const [projRes, scRes, algRes] = results
  if (projRes.status === 'fulfilled') projects.value = projRes.value.projects ?? []
  if (scRes.status === 'fulfilled') scenarios.value = scRes.value?.scenarios ?? []
  if (algRes.status === 'fulfilled') algorithms.value = algRes.value?.algorithms ?? []
  for (const result of results) {
    if (result.status === 'rejected') toast.error(result.reason instanceof Error ? result.reason.message : String(result.reason))
  }
  await loadFiltered()
}
async function loadFiltered(): Promise<void> {
  const sequence = ++refreshSequence
  refreshing.value = true
  try {
    if (currentSection.value === 'plans') await store.loadPlans(projectFilter.value ?? undefined)
    else {
      await store.loadAll(projectFilter.value ?? undefined)
      if (sequence === refreshSequence) loaded()
    }
  } catch (e) {
    if (sequence === refreshSequence) toast.error(e instanceof Error ? e.message : String(e))
  } finally {
    if (sequence === refreshSequence) refreshing.value = false
  }
}

watch([() => props.section, currentSection], () => {
  keyword.value = ''
  statusFilter.value = null
  store.selectPlan(null)
  store.selectTask(null)
  planDialogOpen.value = false
  taskDialogOpen.value = false
  planEditingId.value = null
  planFormName.value = ''
  planFormCases.value = ''
  taskFormName.value = ''
  taskFormScenario.value = null
  taskFormVersion.value = null
  taskVersions.value = []
  scenarioVersionSequence++
  void refresh()
}, { immediate: true })
watch(taskDialogOpen, open => { if (!open) scenarioVersionSequence++ })
onBeforeUnmount(() => { disposed = true; refreshSequence++; scenarioVersionSequence++; store.clearPreflight() })
</script>

<template>
  <AdminPageContainer :title="pageTitle" :subtitle="props.section === 'plans' ? '按项目组织测试用例，绑定已发布的场景版本并维护计划状态' : '绑定场景与算法版本，选中任务后可预检、提交或查看运行结果'">
    <AwTabs v-if="!props.section" v-model="activeTab" :tabs="tabs" />
    <div class="p16-tab-body">
      <div class="p16-toolbar">
        <AwSelect
          v-model="projectFilter"
          :options="projectOptions"
          placeholder="全部项目"
          aria-label="按项目过滤"
          :disabled="refreshing"
          @change="changeProject"
        />
        <AwInput
          v-model="keyword"
          :placeholder="currentSection === 'tasks' ? '搜索任务名称 / ID' : '搜索计划名称 / ID'"
          :aria-label="currentSection === 'tasks' ? '搜索测试任务' : '搜索测试计划'"
          data-testid="tasks-keyword"
        />
        <AwSelect
          v-if="currentSection === 'tasks'"
          v-model="statusFilter"
          :options="statusOptions"
          placeholder="全部状态"
          aria-label="按任务状态过滤"
          data-testid="tasks-status-filter"
        />
        <AwButton v-if="filtering" data-testid="tasks-clear-filters" @click="clearFilters">清除筛选</AwButton>
        <RouterLink v-if="router" :to="{ path: '/projects', query: projectFilter ? { projectId: projectFilter } : {} }" data-testid="tasks-projects">管理项目</RouterLink>
        <AwButton data-testid="tasks-refresh" :loading="refreshing" @click="refresh">刷新</AwButton>
        <AwButton v-if="currentSection === 'tasks'" class="new-record" variant="primary" data-testid="tasks-new" @click="openTaskCreate">新建任务</AwButton>
        <AwButton v-else class="new-record" variant="primary" data-testid="plans-new" @click="openPlanCreate">新建计划</AwButton>
        <RouterLink v-if="router && currentSection === 'tasks'" to="/#brake-trial">配置单车制动试验 →</RouterLink>
        <RouterLink v-if="router && currentSection === 'tasks'" :to="{ path: '/', query: { mode: 'multi-vut' } }">配置四车任务 →</RouterLink>
      </div>
      <p v-if="store.error" class="p16-error" role="alert" data-testid="tasks-error">{{ store.error }}</p>
      <template v-if="currentSection === 'tasks'">
        <p v-if="notice && !store.error" class="p16-hint" role="status">{{ notice }}</p>
        <AwPanel title="测试任务列表" data-testid="tasks-panel">
          <p v-if="!refreshing && store.tasks.length" class="p16-hint" data-testid="tasks-count">
            显示 {{ taskRows.length }} / 共 {{ store.tasks.length }} 个任务，点击一行查看详情与下一步操作
          </p>
          <AwTable
            v-if="refreshing || taskRows.length"
            :columns="taskColumns"
            :data="taskRows"
            :loading="refreshing"
            row-key="id"
            :border="false"
            max-height="42vh"
            highlight-current-row
            :current-row-key="store.selectedTaskId ?? undefined"
            aria-label="选择测试任务查看执行状态"
            :empty-text="store.error ? '任务加载失败' : '暂无测试任务'"
            @row-click="selectRow"
          />
          <AwEmpty
            v-else
            :description="store.error ? '任务加载失败' : filtering ? '没有匹配的测试任务' : '暂无测试任务'"
            data-testid="tasks-empty"
           />
          <div class="empty-actions">
              <AwButton v-if="store.error" data-testid="tasks-empty-retry" @click="refresh">重新加载</AwButton>
              <AwButton v-else-if="filtering" data-testid="tasks-empty-clear" @click="clearFilters">清除筛选</AwButton>
              <AwButton v-else variant="primary" data-testid="tasks-empty-new" @click="openTaskCreate">新建任务</AwButton>
            </div>
        </AwPanel>

        <AwPanel v-if="store.selectedTask" :title="store.selectedTask.name" :subtitle="projectNameOf(store.selectedTask.projectId)" data-testid="tasks-detail">
          <template #header-actions>
            <AwStatusTag :status="taskStatusKind(store.selectedTask.status)" :label="taskStatusLabel(store.selectedTask.status)" />
            <AwButton data-testid="tasks-refresh-one" @click="onRefreshTask">刷新状态</AwButton>
          </template>
          <dl class="task-parameters">
            <div><dt>场景版本</dt><dd>{{ store.selectedTask.scenarioVersionId }}</dd></div>
            <div v-if="fleet"><dt>运行模式</dt><dd>多车云控在环 · 隔离软件测试</dd></div>
            <div v-else><dt>算法版本</dt><dd>{{ store.selectedTask.algorithmVersionId ?? '未绑定' }}</dd></div>
            <div data-testid="task-execution-target"><dt>执行目标</dt><dd>{{ executionTargetLabel(store.selectedTask.executionConfig.executionTarget) }}</dd></div>
            <div><dt>所属计划</dt><dd>{{ store.selectedTask.testPlanId ?? '未绑定' }}</dd></div>
            <div data-testid="task-dynamics-binding"><dt>动力学档案</dt><dd>
              <template v-if="selectedFleetBindings.length">
                {{ selectedFleetBindings.map(row => row.vutId + ' 冻结 v' + row.resourceVersion!.version).join(' · ') }}
              </template>
              <template v-else-if="selectedDynamicsBinding">冻结绑定 v{{ selectedDynamicsBinding.version }}（档案升版不影响本任务）</template>
              <template v-else>未绑定（旧任务；正式任务必须绑定动力学档案）</template>
            </dd></div>
          </dl>
          <TrafficEvidence :plan="store.selectedTask.executionConfig.trafficPlan" :fleet="fleet" />
          <p v-if="fleet" class="p16-hint">
            四车任务须在工作台核对配置和绑定 Run，再从云控页显式启动。
            <RouterLink v-if="router && store.selectedTask.status === 'draft'"
              :to="{ path: '/', query: { mode: 'multi-vut', taskId: store.selectedTask.id } }" data-testid="task-open-workbench">在工作台核对任务</RouterLink>
            <RouterLink v-if="router" :to="{ path: '/cloud-control', query: { runId: store.selectedTask.runIds?.[0] } }">查看四车运行与回放</RouterLink>
          </p>
          <p v-else-if="brakeTest" class="p16-hint">
            单车 60 km/h 紧急制动 · {{ brakeTest.baselineRunId ? '复测' : '基准试验' }}
            <RouterLink v-if="router && brakeTest.baselineRunId" :to="reportLink(brakeTest.baselineRunId)">查看基准报告</RouterLink>
            <RouterLink v-if="router" to="/#brake-trial" data-testid="task-open-workbench">打开制动试验</RouterLink>
          </p>
          <p v-else-if="store.selectedTask.executionConfig.executionTarget === 'carla-gateway'" class="p16-hint">
            预检核对配置快照、版本摘要与网关会话。启动前须显式初始化同一任务的 Run。
            <RouterLink v-if="router && store.selectedTask.executionConfig.mode === 'single-ai'"
              :to="{ path: '/', query: { taskId: store.selectedTask.id } }" data-testid="task-open-workbench">在工作台核对任务</RouterLink>
            <RouterLink v-if="router" to="/?panel=control">查看当前 Run 与初始化状态</RouterLink>
          </p>
          <p>
            聚合结果：{{ taskStatusLabel(store.selectedTask.aggregation.outcome) }} ·
            共 {{ store.selectedTask.aggregation.summary.total }} 个 Run ·
            完成 {{ store.selectedTask.aggregation.summary.completed }} ·
            失败 {{ store.selectedTask.aggregation.summary.failed }} ·
            运行中 {{ store.selectedTask.aggregation.summary.running }} ·
            未知 {{ store.selectedTask.aggregation.summary.unknown }}
          </p>
          <p v-if="store.selectedTask.aggregation.outcome === 'incomplete'" class="p16-hint">数据不完整，当前无法判定结果。</p>
          <div v-if="store.selectedTask.aggregation.runs.length">
            <p>Run 明细（只展示已完成 Run 的真实数据）：</p>
            <ul>
              <li v-for="run in store.selectedTask.aggregation.runs" :key="run.runId">
                {{ run.runId }} · {{ run.state }} · {{ run.dataStatus }} · {{ runResultLabel(run) }}
                <template v-if="router && run.runId && fleet">
                  <RouterLink :to="{ path: '/reports', query: { mode: 'multi-vut', runId: run.runId } }">四车报告</RouterLink>
                  <RouterLink :to="{ path: '/data-center', query: { runId: run.runId } }">原始数据</RouterLink>
                  <RouterLink :to="{ path: '/cloud-control', query: { runId: run.runId } }">云控回放</RouterLink>
                </template>
                <template v-else-if="router && run.runId">
                  <RouterLink :to="reportLink(run.runId)">测评报告</RouterLink>
                  <RouterLink :to="{ path: '/data-center', query: { runId: run.runId } }">原始数据</RouterLink>
                  <template v-if="brakeTest && ['STOPPED', 'COMPLETED'].includes(run.state)">
                    <RouterLink :to="replayLink(run.runId)">查看回放</RouterLink>
                    <RouterLink v-if="run.dataStatus === 'complete'" :to="retestLink(run.runId)">从本次复测</RouterLink>
                  </template>
                </template>
              </li>
            </ul>
          </div>
          <p v-else>{{ fleet || brakeTest ? '暂无关联 Run，请在工作台显式创建。' : '暂无关联 Run（提交后才会创建 Run）' }}</p>
          <div class="p16-actions">
            <AwButton v-if="store.selectedTask.status === 'draft' && !store.selectedTask.runIds.length && !fleet" data-testid="tasks-edit" @click="openTaskEdit">编辑任务</AwButton>
            <AwButton data-testid="tasks-preflight" :loading="store.preflightLoading" :disabled="store.preflightLoading" @click="store.preflightSelectedTask">只读预检</AwButton>
            <template v-if="!fleet && !brakeTest">
            <AwButton
              variant="primary"
              data-testid="tasks-submit"
              :disabled="!canSubmitTask(store.selectedTask.status) || store.actingTaskId === store.selectedTask.id"
              :loading="store.actingTaskId === store.selectedTask.id"
              @click="onSubmitTask"
            >
              提交
            </AwButton>
            <AwButton
              data-testid="tasks-cancel"
              :disabled="!canCancelTask(store.selectedTask.status) || store.actingTaskId === store.selectedTask.id"
              @click="onCancelTask"
            >
              取消
            </AwButton>
            <AwButton
              data-testid="tasks-retry"
              :disabled="!canRetryTask(store.selectedTask.status) || store.actingTaskId === store.selectedTask.id"
              @click="onRetryTask"
            >
              重试
            </AwButton>
            </template>
            <template v-if="router && latestRun?.runId">
              <RouterLink
                class="next-step"
                data-testid="task-next-report"
                :to="fleet
                  ? { path: '/reports', query: { mode: 'multi-vut', runId: latestRun.runId } }
                  : reportLink(latestRun.runId)"
              >查看测评报告 · {{ latestRun.runId }} →</RouterLink>
              <RouterLink
                class="next-step"
                data-testid="task-next-data"
                :to="{ path: '/data-center', query: { runId: latestRun.runId } }"
              >查看原始数据 →</RouterLink>
            </template>
          </div>
          <p v-if="store.preflightError" class="p16-error" role="alert" data-testid="task-preflight-error">{{ store.preflightError }}</p>
          <section v-if="store.fleetSnapshot && store.fleetSnapshot.taskId === store.selectedTask.id" class="p16-preflight">
            <h3>四车配置预检已核对 · 未启动</h3>
            <p>世界 {{ store.fleetSnapshot.worldId }} · {{ store.fleetSnapshot.map.nativeName }} · 摘要 {{ store.fleetSnapshot.sha256 }}</p>
          </section>
          <section v-if="taskPreflight" class="p16-preflight" data-testid="task-preflight-result">
            <h3>任务执行预检</h3>
            <p data-testid="task-preflight-verdict">未就绪 · 未创建或启动 Run。预检通过的单项不代表任务已运行。</p>
            <p>检查目标：{{ executionTargetLabel(taskPreflight.executionTarget) }} · 检查时间 {{ new Date(taskPreflight.checkedAt * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) }}</p>
            <AwTable :columns="[{ prop: 'name', label: '检查项', width: 170 }, { prop: 'result', label: '结果', width: 100 }, { prop: 'detail', label: '原因' }]" :data="preflightRows" row-key="id" aria-label="任务执行预检检查项" />
            <p v-if="taskPreflight.binding?.scene">候选场景版本：{{ taskPreflight.binding.scene.versionId ?? '未发布' }} · 快照哈希 {{ taskPreflight.binding.scene.snapshotHash ?? '缺失' }}</p>
            <p v-if="taskPreflight.binding?.algorithm">候选算法版本：{{ taskPreflight.binding.algorithm.reference }} · 快照哈希 {{ taskPreflight.binding.algorithm.snapshotHash }}</p>
            <p v-if="taskPreflight.binding?.gateway">候选真实会话：世界 {{ taskPreflight.binding.gateway.source.worldId ?? '未确认' }} · 车辆 {{ taskPreflight.binding.gateway.source.egoId ?? '未确认' }} · 网关 {{ taskPreflight.binding.gateway.gatewayId }}</p>
            <p v-else class="p16-hint">没有已核验的真实网关候选；场景和算法检查结果不代表真实会话已绑定。</p>
          </section>
        </AwPanel>
      </template>

      <template v-else>
        <AwPanel title="测试计划列表" data-testid="plans-panel">
          <AwTable
            v-if="store.loading || planRows.length"
            :columns="planColumns"
            :data="planRows"
            :loading="store.loading"
            row-key="id"
            highlight-current-row
            :current-row-key="store.selectedPlanId ?? undefined"
            aria-label="选择测试计划查看详情"
            empty-text="暂无测试计划"
            @row-click="(row) => store.selectPlan(String(row.id))"
          />
          <AwEmpty
            v-else
            :description="store.error ? '测试计划加载失败' : filtering ? '没有匹配的测试计划' : '暂无测试计划'"
            data-testid="plans-empty"
           />
          <div class="empty-actions">
              <AwButton v-if="store.error" data-testid="plans-empty-retry" @click="refresh">重新加载</AwButton>
              <AwButton v-else-if="filtering" data-testid="plans-empty-clear" @click="clearFilters">清除筛选</AwButton>
              <AwButton v-else variant="primary" data-testid="plans-empty-new" @click="openPlanCreate">新建计划</AwButton>
            </div>
        </AwPanel>

        <AwPanel v-if="store.selectedPlan" title="测试计划详情" data-testid="plans-detail">
          <p>名称：{{ store.selectedPlan.name }} · 项目：{{ projectNameOf(store.selectedPlan.projectId) }}</p>
          <p>
            状态：
            <AwStatusTag :status="store.selectedPlan.status === 'archived' ? 'warning' : 'success'" :label="planStatusLabel(store.selectedPlan.status)" />
          </p>
          <div v-if="store.selectedPlan.cases.length">
            <p>用例（{{ store.selectedPlan.cases.length }} 个）：</p>
            <ul>
              <li v-for="(c, i) in store.selectedPlan.cases" :key="i">
                场景版本 {{ c.scenarioVersionId }}
                <span v-if="dynamicsBindingForVehicle(c as unknown as Record<string, unknown>)">· 动力学档案冻结 v{{ dynamicsBindingForVehicle(c as unknown as Record<string, unknown>)!.version }}</span>
                <span v-else>· 未绑定动力学档案（生成任务前必须绑定）</span>
                <span v-if="c.resourceIds?.length">· 资源 {{ c.resourceIds.join(', ') }}</span>
              </li>
            </ul>
          </div>
          <p v-else>暂无用例</p>
          <div class="p16-actions">
            <AwButton data-testid="plans-edit" @click="openPlanEdit">编辑</AwButton>
            <AwButton variant="primary" data-testid="plans-generate" :disabled="!store.selectedPlan.cases.length" @click="openGenerate">由计划生成任务</AwButton>
            <AwButton variant="danger" data-testid="plans-delete" @click="deletePlan">删除</AwButton>
          </div>
        </AwPanel>
      </template>
    </div>

    <AwDialog
      v-model="planDialogOpen"
      :title="planEditingId ? '编辑测试计划' : '新建测试计划'"
      :confirm-loading="planSaving"
      @confirm="savePlan"
    >
      <div class="p16-form">
        <label>项目</label>
        <AwSelect
          v-model="planFormProject"
          :options="projects.map((p) => ({ label: p.name, value: p.id }))"
          placeholder="请选择项目"
          :disabled="!!planEditingId"
        />
        <label>名称</label>
        <AwInput v-model="planFormName" placeholder="测试计划名称" />
        <label>用例（JSON 数组；每项 scenarioVersionId 必填，须为已发布版本记录 id）</label>
        <AwInput v-model="planFormCases" type="textarea" placeholder='[{"scenarioVersionId": "..."}]' />
        <DynamicsProfileSelect :resources="dynamicsResources" :model-value="planFormDynamics"
          label="统一动力学档案（写入每个用例，冻结版本）" :loading="dynamicsLoading"
          @update:model-value="planFormDynamics = $event" />
        <template v-if="planEditingId">
          <label>状态（已归档的计划不可改，后端会报 400）</label>
          <AwSelect
            v-model="planFormStatus"
            :options="[
              { label: '草稿', value: 'draft' },
              { label: '进行中', value: 'active' },
              { label: '已归档', value: 'archived' },
            ]"
          />
        </template>
      </div>
    </AwDialog>

    <AwDialog
      v-model="taskDialogOpen"
      :title="taskEditingId ? '编辑测试任务' : '新建测试任务'"
      width="min(680px, 94vw)"
      :confirm-loading="taskSaving"
      @confirm="saveTask"
    >
      <div class="p16-form task-form">
        <label>项目</label>
        <AwSelect
          v-model="taskFormProject"
          :options="projects.map((p) => ({ label: p.name, value: p.id }))"
          placeholder="请选择项目"
        />
        <label>名称</label>
        <AwInput v-model="taskFormName" placeholder="测试任务名称" />
        <label>场景（先选场景，再选已发布版本）</label>
        <AwSelect
          v-model="taskFormScenario"
          :options="scenarios.map((s) => ({ label: `${s.name}（${s.code ?? s.id}）`, value: s.id }))"
          placeholder="请选择场景"
          @change="onTaskScenarioChange"
        />
        <label>场景版本</label>
        <AwSelect
          v-model="taskFormVersion"
          :options="taskVersions.map((v) => ({ label: `${v.version}（${v.id}）`, value: v.id }))"
          placeholder="请先选场景"
        />
        <label>算法（可选）</label>
        <AwSelect
          v-model="taskFormAlgorithm"
          :options="algorithms.map((a) => ({ label: `${a.name}（v${a.version}）`, value: a.id }))"
          placeholder="不绑定算法"
        />
        <label>算法版本号</label>
        <AwInput v-model="taskFormAlgorithmVersion" type="number" placeholder="算法版本号（可选，如 2）" />
        <label>所属测试计划（可选）</label>
        <AwSelect
          v-model="taskFormPlan"
          :options="availablePlans.map((p) => ({ label: p.name, value: p.id }))"
          placeholder="不绑定计划"
        />
        <label>动力学档案</label>
        <DynamicsProfileSelect :resources="dynamicsResources" :model-value="taskFormDynamics"
          label="动力学档案" :loading="dynamicsLoading"
          @update:model-value="taskFormDynamics = $event" />
        <label>执行目标</label>
        <AwSelect :model-value="taskFormTarget" :clearable="false" aria-label="测试任务执行目标" data-testid="task-target-select" :options="[{ label: 'CARLA 真实引擎网关', value: 'carla-gateway' }]" @update:model-value="value => { if (value === 'carla-gateway') taskFormTarget = value }" />
        <p class="p16-hint">执行目标固定为 CARLA 真实引擎网关。保存任务不会启动引擎。以下 NPC 数量、种子、时间倍率和时长不会应用到已有原生世界。</p>
        <label>NPC 数量</label>
        <AwInput v-model="taskFormNpc" type="number" placeholder="NPC 数量 0–16" />
        <label>随机种子</label>
        <AwInput v-model="taskFormSeed" type="number" placeholder="随机种子" />
        <label>时间倍率</label>
        <AwInput v-model="taskFormTimeScale" type="number" placeholder="时间倍率 0.25–4" />
        <label>计划时长（仿真秒）</label>
        <AwInput v-model="taskFormDuration" type="number" placeholder="计划时长（仿真秒，1–3600，可选）" />
        <label>测评配置（JSON，可选）</label>
        <AwInput v-model="taskFormEvaluation" type="textarea" placeholder="{}" />
      </div>
    </AwDialog>
    <AwDialog v-model="generateOpen" title="由计划生成任务" :confirm-loading="generating" @confirm="generateTasks">
      <div class="p16-form">
        <p class="p16-hint">将按计划「{{ store.selectedPlan?.name }}」的 {{ store.selectedPlan?.cases.length }} 个用例逐个创建草稿任务；
          每个任务冻结绑定动力学档案版本。后端生成全有或全无，失败时不留下半批任务。</p>
        <label><input v-model="generateMode" type="radio" value="per-case" aria-label="用例各自动力学档案" />
          用例各自绑定（任一用例未绑定则拦截）</label>
        <label><input v-model="generateMode" type="radio" value="unified" aria-label="统一动力学档案生成" />
          统一档案（补齐未绑定用例；已绑定用例保留其冻结版本）</label>
        <DynamicsProfileSelect v-if="generateMode === 'unified'" :resources="dynamicsResources"
          :model-value="generateDynamics" label="统一动力学档案" :loading="dynamicsLoading"
          @update:model-value="generateDynamics = $event" />
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar {
  display: flex;
  gap: var(--aw-space-sm);
  align-items: center;
  flex-wrap: wrap;
}
.p16-toolbar .aw-select { width: min(210px, 100%); }
.p16-toolbar .aw-input { width: min(220px, 100%); }
.p16-actions .next-step { font-weight: 600; }
.p16-tab-body a { color: var(--aw-color-info); margin-inline: 5px; }
.p16-tab-body a:hover { text-decoration: underline; }
.p16-toolbar .aw-button.new-record { margin-left: auto; }
.p16-tab-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--aw-space-md);
  overflow-wrap: anywhere;
}
.p16-tab-body .aw-panel + .aw-panel { margin-top: 0; }
.p16-tab-body [data-testid="tasks-panel"] :deep(.el-table__row) { cursor: pointer; }
.task-parameters {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
  gap: var(--aw-space-md);
  margin: 0;
}
.task-parameters dt { color: var(--aw-color-text-secondary); font-size: var(--aw-font-size-sm); }
.task-parameters dd { margin: var(--aw-space-xs) 0 0; }
.p16-actions {
  display: flex;
  gap: var(--aw-space-md);
  margin-top: var(--aw-space-md);
  flex-wrap: wrap;
}
.p16-form {
  display: flex;
  flex-direction: column;
  gap: var(--aw-space-sm);
}
.p16-form label {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
@media (min-width: 640px) {
  .task-form { display: grid; grid-template-columns: 180px minmax(0, 1fr); align-items: center; }
  .task-form .p16-hint { grid-column: 1 / -1; margin: 0; }
}
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.p16-preflight { margin-top: var(--aw-space-lg); padding-top: var(--aw-space-md); border-top: 1px solid var(--aw-color-border); font-size: var(--aw-font-size-md); overflow-wrap: anywhere; }
.p16-preflight h3 { font-size: var(--aw-font-size-lg); }
.empty-actions { display: flex; justify-content: center; gap: var(--aw-space-sm); padding-bottom: var(--aw-space-md); flex-wrap: wrap; }
</style>
