/**
 * src/modules/tasks/stores/tasks.ts — P16 管理业务：测试计划与测试任务 store。
 * 任务状态为后端派生（按其 Runs 聚合）；按钮门禁见 canSubmit/canCancel/canRetry，
 * 与后端 409 规则一致（提交仅 draft/终态，取消仅 submitted/running/paused，
 * 重试仅终态）。任务结果只展示已完成 Run 的真实数据，缺失标“未完成/无法判定”。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../../../api'
import type {
  TestPlan, TestPlanCreateInput, TestPlanUpdateInput,
  TestTask, TestTaskCreateInput, TestTaskRunEntry, TestTaskStatus,
} from '../../../api'

export const TASK_TERMINAL_STATUSES: readonly TestTaskStatus[] = ['completed', 'failed', 'cancelled', 'incomplete']

export function taskStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    draft: '草稿', submitted: '已提交', running: '运行中', paused: '已暂停',
    completed: '已完成', failed: '失败', cancelled: '已取消', incomplete: '数据不完整',
  }
  return labels[status] ?? (status || '未知')
}

export function planStatusLabel(status: string): string {
  if (status === 'draft') return '草稿'
  if (status === 'active') return '进行中'
  if (status === 'archived') return '已归档'
  return status || '未知'
}

/** 提交仅 draft/终态（completed/failed/cancelled/incomplete）。 */
export function canSubmitTask(status: string): boolean {
  return status === 'draft' || (TASK_TERMINAL_STATUSES as readonly string[]).includes(status)
}
/** 取消仅 submitted/running/paused。 */
export function canCancelTask(status: string): boolean {
  return status === 'submitted' || status === 'running' || status === 'paused'
}
/** 重试仅终态。 */
export function canRetryTask(status: string): boolean {
  return (TASK_TERMINAL_STATUSES as readonly string[]).includes(status)
}

/** 单条 Run 的结果展示：只有 dataStatus=complete 的 Run 才有真实结果；缺失标“未完成/无法判定”。 */
export function runResultLabel(run: TestTaskRunEntry): string {
  if (run.dataStatus !== 'complete') return '未完成/无法判定'
  const frames = run.frames ?? '—'
  const simTime = run.simulationTime ?? '—'
  const collisions = run.collisions ?? '—'
  const nearMisses = run.nearMisses ?? '—'
  return `帧 ${frames} · 仿真 ${simTime}s · 碰撞 ${collisions} · 近碰 ${nearMisses}`
}

export const useTasksStore = defineStore('tasks', () => {
  const plans = ref<TestPlan[]>([])
  const tasks = ref<TestTask[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedPlanId = ref<string | null>(null)
  const selectedTaskId = ref<string | null>(null)
  const actingTaskId = ref<string | null>(null)

  const selectedPlan = computed(() => plans.value.find((p) => p.id === selectedPlanId.value) ?? null)
  const selectedTask = computed(() => tasks.value.find((t) => t.id === selectedTaskId.value) ?? null)

  async function loadPlans(projectId?: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listTestPlans(projectId ? { projectId } : {})
      plans.value = res.testPlans ?? []
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function loadTasks(projectId?: string): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listTestTasks(projectId ? { projectId } : {})
      tasks.value = res.testTasks ?? []
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function loadAll(projectId?: string): Promise<void> {
    await Promise.all([loadPlans(projectId), loadTasks(projectId)])
  }

  function selectPlan(id: string | null): void { selectedPlanId.value = id }
  function selectTask(id: string | null): void { selectedTaskId.value = id }

  async function createPlan(input: TestPlanCreateInput): Promise<TestPlan> {
    const created = await api.createTestPlan(input)
    plans.value = [...plans.value, created]
    return created
  }

  async function updatePlan(id: string, input: TestPlanUpdateInput): Promise<TestPlan> {
    const updated = await api.updateTestPlan(id, input)
    plans.value = plans.value.map((p) => (p.id === id ? updated : p))
    return updated
  }

  async function deletePlan(id: string): Promise<void> {
    await api.deleteTestPlan(id)
    plans.value = plans.value.filter((p) => p.id !== id)
    if (selectedPlanId.value === id) selectedPlanId.value = null
  }

  async function createTask(input: TestTaskCreateInput): Promise<TestTask> {
    const created = await api.createTestTask(input)
    tasks.value = [...tasks.value, created]
    return created
  }

  async function refreshTask(id: string): Promise<TestTask> {
    const fresh = await api.getTestTask(id)
    tasks.value = tasks.value.map((t) => (t.id === id ? fresh : t))
    return fresh
  }

  /** 提交：后端创建并启动 Run（P13 流程复用）；成功后任务派生状态变为 running。 */
  async function submitTask(id: string): Promise<TestTask> {
    actingTaskId.value = id
    try {
      const updated = await api.submitTestTask(id)
      tasks.value = tasks.value.map((t) => (t.id === id ? updated : t))
      return updated
    } finally {
      actingTaskId.value = null
    }
  }

  async function cancelTask(id: string): Promise<TestTask> {
    actingTaskId.value = id
    try {
      const updated = await api.cancelTestTask(id)
      tasks.value = tasks.value.map((t) => (t.id === id ? updated : t))
      return updated
    } finally {
      actingTaskId.value = null
    }
  }

  async function retryTask(id: string): Promise<TestTask> {
    actingTaskId.value = id
    try {
      const updated = await api.retryTestTask(id)
      tasks.value = tasks.value.map((t) => (t.id === id ? updated : t))
      return updated
    } finally {
      actingTaskId.value = null
    }
  }

  return {
    plans, tasks, loading, error, selectedPlanId, selectedTaskId, actingTaskId,
    selectedPlan, selectedTask,
    loadPlans, loadTasks, loadAll, selectPlan, selectTask,
    createPlan, updatePlan, deletePlan, createTask, refreshTask,
    submitTask, cancelTask, retryTask,
  }
})
