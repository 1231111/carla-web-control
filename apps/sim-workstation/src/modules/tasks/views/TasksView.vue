<!-- src/modules/tasks/views/TasksView.vue — P16 管理业务：测试计划与测试任务真实页。
  计划组织用例；任务绑定场景版本、算法版本、执行配置，支持提交/取消/重试，
  状态与结果聚合由后端按其 Runs 派生。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import {
  AwButton, AwDialog, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, AwTabs,
  confirmDialog, toast,
} from '../../../shared/components'
import {
  useTasksStore, canCancelTask, canRetryTask, canSubmitTask, planStatusLabel,
  runResultLabel, taskStatusLabel, executionTargetLabel,
} from '../stores/tasks'
import { api } from '../../../api'
import type { Algorithm, Project, ScenarioSummary, TestPlan, TaskExecutionConfig, ExecutionTarget } from '../../../api'
import type { ScenarioVersion } from '../../simulation/models/scene'
import type { TabItem, TableColumnItem } from '../../../shared/components'

const props = defineProps<{ section?: 'plans' | 'tasks' }>()
const store = useTasksStore()
const activeTab = ref('tasks')
const currentSection = computed(() => props.section || activeTab.value)
const pageTitle = computed(() => props.section === 'plans' ? '测试计划' : props.section === 'tasks' ? '测试任务' : '测试计划/任务')
const tabs: TabItem[] = [
  { name: 'tasks', label: '测试任务' },
  { name: 'plans', label: '测试计划' },
]

const projects = ref<Project[]>([])
const scenarios = ref<ScenarioSummary[]>([])
const algorithms = ref<Algorithm[]>([])
const projectFilter = ref<string | null>(null)

const projectOptions = computed(() => [
  { label: '全部项目', value: '' },
  ...projects.value.map((p) => ({ label: p.name, value: p.id })),
])
const projectNameOf = (projectId: string): string =>
  projects.value.find((p) => p.id === projectId)?.name ?? projectId

const planColumns: TableColumnItem[] = [
  { prop: 'name', label: '名称' },
  { prop: 'projectName', label: '项目', width: 160 },
  { prop: 'caseCount', label: '用例数', width: 80 },
  { prop: 'statusLabel', label: '状态', width: 100 },
]
const planRows = computed(() =>
  store.plans.map((p) => ({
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
  { prop: 'executionTarget', label: '执行目标', width: 220 },
  { prop: 'statusLabel', label: '状态', width: 100 },
  { prop: 'outcome', label: '结果', width: 110 },
  { prop: 'summary', label: 'Run 汇总', width: 170 },
]
const taskRows = computed(() =>
  store.tasks.map((t) => ({
    id: t.id,
    name: t.name,
    projectName: projectNameOf(t.projectId),
    executionTarget: executionTargetLabel(t.executionConfig.executionTarget),
    statusLabel: taskStatusLabel(t.status),
    outcome: t.aggregation.outcome,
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

// ---- 任务表单 ----
const taskDialogOpen = ref(false)
const taskSaving = ref(false)
const taskFormProject = ref<string | null>(null)
const taskFormName = ref('')
const taskFormScenario = ref<string | null>(null)
const taskFormVersion = ref<string | null>(null)
const taskVersions = ref<ScenarioVersion[]>([])
const taskFormAlgorithm = ref<string | null>(null)
const taskFormAlgorithmVersion = ref('')
const taskFormPlan = ref<string | null>(null)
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
  planDialogOpen.value = true
}
async function savePlan(): Promise<void> {
  const cases = parseJsonField(planFormCases.value, '用例', false)
  if (cases === null || !Array.isArray(cases)) {
    if (cases !== null) toast.error('用例：必须是 JSON 数组')
    return
  }
  planSaving.value = true
  try {
    if (planEditingId.value) {
      await store.updatePlan(planEditingId.value, {
        name: planFormName.value,
        cases: cases as TestPlan['cases'],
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
        cases: cases as TestPlan['cases'],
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

function openTaskCreate(): void {
  taskFormProject.value = projectFilter.value || null
  taskFormName.value = ''
  taskFormScenario.value = null
  taskFormVersion.value = null
  taskVersions.value = []
  taskFormAlgorithm.value = null
  taskFormAlgorithmVersion.value = ''
  taskFormPlan.value = null
  taskFormNpc.value = 8
  taskFormSeed.value = 42
  taskFormTimeScale.value = 1
  taskFormDuration.value = ''
  taskFormEvaluation.value = ''
  taskFormTarget.value = 'carla-gateway'
  scenarioVersionSequence++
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
  const evaluation = parseJsonField(taskFormEvaluation.value, '测评配置', false)
  if (evaluation === null || Array.isArray(evaluation)) {
    if (evaluation !== null) toast.error('测评配置：必须是 JSON 对象')
    return
  }
  const executionConfig: TaskExecutionConfig = { executionTarget: taskFormTarget.value }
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
    await store.createTask({
      projectId: taskFormProject.value,
      name: taskFormName.value,
      scenarioVersionId: taskFormVersion.value,
      algorithmVersionId,
      testPlanId: taskFormPlan.value ?? undefined,
      executionConfig,
      evaluationConfig: evaluation as Record<string, unknown>,
    })
    toast.success('测试任务已创建（草稿）')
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

let refreshSequence = 0
async function refresh(): Promise<void> {
  const sequence = ++refreshSequence
  const section = currentSection.value
  try {
    const projRes = await api.listProjects()
    if (sequence !== refreshSequence) return
    projects.value = projRes.projects ?? []
    if (section === 'tasks') {
      const [scRes, algRes] = await Promise.all([api.listScenarios(), api.listAlgorithms()])
      if (sequence !== refreshSequence) return
      scenarios.value = scRes.scenarios ?? []
      algorithms.value = algRes.algorithms ?? []
    }
  } catch (e) {
    if (sequence !== refreshSequence) return
    toast.error(e instanceof Error ? e.message : String(e))
  }
  try {
    if (sequence !== refreshSequence) return
    if (section === 'plans') await store.loadPlans(projectFilter.value ?? undefined)
    else await store.loadAll(projectFilter.value ?? undefined)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e))
  }
}

watch([() => props.section, currentSection], () => {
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
  <AdminPageContainer :title="pageTitle" :subtitle="props.section === 'plans' ? '按项目组织测试用例，绑定已发布的场景版本并维护计划状态' : '任务绑定场景版本、算法版本与执行配置，支持提交、取消、重试与结果聚合'">
    <div class="p16-toolbar">
      <AwSelect
        v-model="projectFilter"
        :options="projectOptions"
        placeholder="全部项目"
        aria-label="按项目过滤"
        @change="refresh"
      />
      <AwButton data-testid="tasks-refresh" :loading="store.loading" @click="refresh">刷新</AwButton>
    </div>

    <AwTabs v-if="!props.section" v-model="activeTab" :tabs="tabs" />
    <div class="p16-tab-body">
      <template v-if="currentSection === 'tasks'">
        <div class="p16-toolbar">
          <AwButton variant="primary" data-testid="tasks-new" @click="openTaskCreate">新建任务</AwButton>
        </div>
        <AwPanel title="测试任务列表" data-testid="tasks-panel">
          <AwTable
            :columns="taskColumns"
            :data="taskRows"
            :loading="store.loading"
            row-key="id"
            empty-text="暂无测试任务"
            @row-click="(row) => store.selectTask(String(row.id))"
          />
          <AwEmpty v-if="!store.loading && taskRows.length === 0" description="暂无测试任务" />
        </AwPanel>

        <AwPanel v-if="store.selectedTask" title="任务详情与结果聚合" data-testid="tasks-detail">
          <p>名称：{{ store.selectedTask.name }} · 项目：{{ projectNameOf(store.selectedTask.projectId) }}</p>
          <p>
            状态：
            <AwStatusTag :status="store.selectedTask.status === 'completed' ? 'success' : store.selectedTask.status === 'failed' ? 'danger' : 'info'" :label="taskStatusLabel(store.selectedTask.status)" />
            <span class="p16-hint">（派生状态，由后端按其 Runs 聚合；incomplete 表示缺失数据无法判定）</span>
          </p>
          <p>场景版本：{{ store.selectedTask.scenarioVersionId }}</p>
          <p>算法版本：{{ store.selectedTask.algorithmVersionId ?? '未绑定' }}</p>
          <p data-testid="task-execution-target">执行目标：{{ executionTargetLabel(store.selectedTask.executionConfig.executionTarget) }}</p>
          <p v-if="store.selectedTask.executionConfig.executionTarget === 'carla-gateway'" class="p16-hint">CARLA 执行适配尚未接通。预检不会创建或启动 Run；提交未就绪任务会由后端拒绝，不会改用演示引擎。</p>
          <p>所属计划：{{ store.selectedTask.testPlanId ?? '未绑定' }}</p>
          <p>
            聚合结果：{{ store.selectedTask.aggregation.outcome }} ·
            共 {{ store.selectedTask.aggregation.summary.total }} 个 Run ·
            完成 {{ store.selectedTask.aggregation.summary.completed }} ·
            失败 {{ store.selectedTask.aggregation.summary.failed }} ·
            运行中 {{ store.selectedTask.aggregation.summary.running }} ·
            未知 {{ store.selectedTask.aggregation.summary.unknown }}
          </p>
          <div v-if="store.selectedTask.aggregation.runs.length">
            <p>Run 明细（只展示已完成 Run 的真实数据）：</p>
            <ul>
              <li v-for="run in store.selectedTask.aggregation.runs" :key="run.runId">
                {{ run.runId }} · {{ run.state }} · {{ run.dataStatus }} · {{ runResultLabel(run) }}
              </li>
            </ul>
          </div>
          <p v-else>暂无关联 Run（提交后才会创建 Run）</p>
          <div class="p16-actions">
            <AwButton data-testid="tasks-preflight" :loading="store.preflightLoading" :disabled="store.preflightLoading" @click="store.preflightSelectedTask">只读预检</AwButton>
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
            <AwButton data-testid="tasks-refresh-one" @click="onRefreshTask">刷新状态</AwButton>
          </div>
          <p v-if="store.preflightError" class="p16-error" role="alert" data-testid="task-preflight-error">{{ store.preflightError }}</p>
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
        <div class="p16-toolbar">
          <AwButton variant="primary" data-testid="plans-new" @click="openPlanCreate">新建计划</AwButton>
        </div>
        <AwPanel title="测试计划列表" data-testid="plans-panel">
          <AwTable
            :columns="planColumns"
            :data="planRows"
            :loading="store.loading"
            row-key="id"
            empty-text="暂无测试计划"
            @row-click="(row) => store.selectPlan(String(row.id))"
          />
          <AwEmpty v-if="!store.loading && planRows.length === 0" description="暂无测试计划" />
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
                <span v-if="c.resourceIds?.length">· 资源 {{ c.resourceIds.join(', ') }}</span>
              </li>
            </ul>
          </div>
          <p v-else>暂无用例</p>
          <div class="p16-actions">
            <AwButton data-testid="plans-edit" @click="openPlanEdit">编辑</AwButton>
            <AwButton variant="danger" data-testid="plans-delete" @click="deletePlan">删除</AwButton>
          </div>
        </AwPanel>
      </template>
    </div>
    <p v-if="store.error" class="p16-error" data-testid="tasks-error">{{ store.error }}</p>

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
      title="新建测试任务"
      :confirm-loading="taskSaving"
      @confirm="saveTask"
    >
      <div class="p16-form">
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
        <label>算法（可选；版本号可选，填则绑定“算法 id@vN”）</label>
        <AwSelect
          v-model="taskFormAlgorithm"
          :options="algorithms.map((a) => ({ label: `${a.name}（v${a.version}）`, value: a.id }))"
          placeholder="不绑定算法"
        />
        <AwInput v-model="taskFormAlgorithmVersion" type="number" placeholder="算法版本号（可选，如 2）" />
        <label>所属测试计划（可选）</label>
        <AwSelect
          v-model="taskFormPlan"
          :options="store.plans.map((p) => ({ label: p.name, value: p.id }))"
          placeholder="不绑定计划"
        />
        <label>执行目标</label>
        <AwSelect :model-value="taskFormTarget" :clearable="false" aria-label="测试任务执行目标" data-testid="task-target-select" :options="[{ label: 'CARLA 真实引擎网关', value: 'carla-gateway' }, { label: 'DEMO 演示引擎', value: 'demo' }]" @update:model-value="value => { if (value === 'demo' || value === 'carla-gateway') taskFormTarget = value }" />
        <p class="p16-hint">选择目标只保存任务配置，不启动引擎。真实执行须通过服务端能力门禁。</p>
        <label>执行配置</label>
        <AwInput v-model="taskFormNpc" type="number" placeholder="NPC 数量 0–16" />
        <AwInput v-model="taskFormSeed" type="number" placeholder="随机种子" />
        <AwInput v-model="taskFormTimeScale" type="number" placeholder="时间倍率 0.25–4" />
        <AwInput v-model="taskFormDuration" type="number" placeholder="计划时长（仿真秒，1–3600，可选）" />
        <label>测评配置（JSON 对象，可选；测评判定是 P17 的事）</label>
        <AwInput v-model="taskFormEvaluation" type="textarea" placeholder="{}" />
      </div>
    </AwDialog>
  </AdminPageContainer>
</template>

<style scoped>
.p16-toolbar {
  display: flex;
  gap: var(--aw-space-md);
  align-items: center;
  margin-bottom: var(--aw-space-md);
  flex-wrap: wrap;
}
.p16-tab-body {
  margin-top: var(--aw-space-md);
}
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
.p16-error {
  color: var(--aw-color-danger);
}
.p16-hint {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.p16-preflight { margin-top: var(--aw-space-lg); padding-top: var(--aw-space-md); border-top: 1px solid var(--aw-color-border); font-size: var(--aw-font-size-md); overflow-wrap: anywhere; }
.p16-preflight h3 { font-size: var(--aw-font-size-lg); }
</style>
