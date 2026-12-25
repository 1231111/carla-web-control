/**
 * src/modules/tasks/stores/tasks.ts — P16 管理业务：测试计划与测试任务 store。
 * 任务状态为后端派生（按其 Runs 聚合）；按钮门禁见 canSubmit/canCancel/canRetry，
 * 与后端 409 规则一致（提交仅 draft/终态，取消仅 submitted/running/paused，
 * 重试仅终态）。任务结果只展示已完成 Run 的真实数据，缺失标“未完成/无法判定”。
 */
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import { checkPreflight, type FleetSnapshot } from '../../cloud-control/models/fleet'
import type { TestPlan, TestPlanCreateInput, TestPlanUpdateInput, TestTask, TestTaskCreateInput, TestTaskRunEntry, TestTaskStatus, TestTaskUpdateInput, ExecutionPreflight } from '../contracts/index'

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

export function executionTargetLabel(target: unknown): string {
  if (target === 'carla-gateway') return 'CARLA 真实引擎网关'
  if (target === null || target === undefined) return '未声明（兼容旧管理引擎）'
  return '未知目标（不可确认）'
}

export function validatePreflight(value: ExecutionPreflight, task: TestTask): ExecutionPreflight {
  const object = (input: unknown): input is Record<string, any> => input !== null && typeof input === 'object' && !Array.isArray(input)
  const nullableString = (input: unknown) => input === null || typeof input === 'string'
  const nullableId = (input: unknown) => input === null || (typeof input === 'number' && Number.isSafeInteger(input) && input >= 0)
  const hash = (input: unknown) => typeof input === 'string' && /^[0-9a-f]{64}$/i.test(input)
  const uuid = (input: unknown) => typeof input === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(input)
  const world = (input: unknown) => typeof input === 'string' && /^(?:0|[1-9][0-9]{0,19})$/.test(input)
    && (input.length < 20 || input <= '18446744073709551615')
  const target = task.executionConfig.executionTarget ?? null
  if (!value || ![null, 'carla-gateway'].includes(value.executionTarget) || value.executionTarget !== target
      || value.executionReady !== false || typeof value.checkedAt !== 'number' || !Number.isFinite(value.checkedAt) || value.checkedAt < 0
      || !Array.isArray(value.checks) || value.checks.length > 100 || !value.checks.every(check => check && typeof check.name === 'string'
        && typeof check.passed === 'boolean' && typeof check.detail === 'string')
      || (value.binding !== null && (typeof value.binding !== 'object' || Array.isArray(value.binding)))) {
    throw new Error('任务预检响应无效或执行目标不匹配，未确认执行能力')
  }
  const binding = value.binding
  if (binding) {
    const { scene, algorithm, gateway } = binding
    if (!(scene === null || (object(scene) && nullableString(scene.scenarioId) && scene.versionId === task.scenarioVersionId && hash(scene.snapshotHash)))
        || !(algorithm === null || (object(algorithm) && typeof algorithm.reference === 'string' && hash(algorithm.snapshotHash) && object(algorithm.snapshot)
          && !!task.algorithmVersionId && (task.algorithmVersionId.includes('@v') ? algorithm.reference === task.algorithmVersionId
            : algorithm.reference.startsWith(`${task.algorithmVersionId}@v`) && /^[1-9][0-9]*$/.test(algorithm.reference.slice(task.algorithmVersionId.length + 2)))))
        || !(gateway === null || (object(gateway) && uuid(gateway.gatewayId) && object(gateway.source)
          && (gateway.source.worldId === null || world(gateway.source.worldId)) && nullableId(gateway.source.egoId) && nullableId(gateway.source.cameraId)))) {
      throw new Error('任务预检候选绑定格式无效，未确认场景、算法或真实会话')
    }
  }
  return value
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
  const preflight = shallowRef<ExecutionPreflight | null>(null)
  const fleetSnapshot = shallowRef<FleetSnapshot>()
  const preflightTaskId = ref<string | null>(null), preflightLoading = ref(false), preflightError = ref<string | null>(null)
  let preflightGeneration = 0, preflightController: AbortController | null = null, preflightPending: Promise<void> | null = null

  function clearPreflight(): void {
    fleetSnapshot.value = undefined
    preflightGeneration++; preflightController?.abort()
    preflight.value = null; preflightTaskId.value = null; preflightError.value = null
  }
  watch(selectedTaskId, clearPreflight, { flush: 'sync' })
  onScopeDispose(clearPreflight)

  const selectedPlan = computed(() => plans.value.find((p) => p.id === selectedPlanId.value) ?? null)
  const selectedTask = computed(() => tasks.value.find((t) => t.id === selectedTaskId.value) ?? null)

  let planRequest = 0, taskRequest = 0
  async function loadPlans(projectId?: string): Promise<void> {
    const request = ++planRequest
    loading.value = true
    error.value = null
    try {
      const res = await api.listTestPlans(projectId ? { projectId } : {})
      if (request !== planRequest) return
      plans.value = res.testPlans ?? []
    } catch (e) {
      if (request !== planRequest) return
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      if (request === planRequest) loading.value = false
    }
  }

  async function loadTasks(projectId?: string): Promise<void> {
    const request = ++taskRequest
    clearPreflight()
    loading.value = true
    error.value = null
    try {
      const res = await api.listTestTasks(projectId ? { projectId } : {})
      if (request !== taskRequest) return
      tasks.value = res.testTasks ?? []
    } catch (e) {
      if (request !== taskRequest) return
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      if (request === taskRequest) loading.value = false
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

  async function generateTasksFromPlan(id: string, input: Parameters<typeof api.generateTasksFromPlan>[1]) {
    const result = await api.generateTasksFromPlan(id, input)
    tasks.value = [...tasks.value, ...result.tasks]
    return result
  }

  async function updateTask(id: string, input: TestTaskUpdateInput): Promise<TestTask> {
    const updated = await api.updateTestTask(id, input)
    tasks.value = tasks.value.map((t) => (t.id === id ? updated : t))
    return updated
  }

  async function refreshTask(id: string): Promise<TestTask> {
    if (selectedTaskId.value === id) clearPreflight()
    const fresh = await api.getTestTask(id)
    tasks.value = tasks.value.map((t) => (t.id === id ? fresh : t))
    return fresh
  }

  /** Read-only inspection; an HTTP success is never interpreted as a Run. */
  function preflightSelectedTask(): Promise<void> {
    if (preflightPending) return preflightPending
    const task = selectedTask.value
    if (!task) return Promise.resolve()
    clearPreflight()
    const generation = preflightGeneration, owned = new AbortController()
    preflightController = owned; preflightLoading.value = true
    let timedOut = false
    const timer = setTimeout(() => { timedOut = true; owned.abort() }, 4000)
    const pending = Promise.resolve().then(async () => {
      try {
        if (task.executionConfig.mode === 'multi-vut') {
          const result = await api.fleetPreflight(task.id, owned.signal)
          if (generation !== preflightGeneration || selectedTaskId.value !== task.id) return
          if (timedOut) throw new Error('四车预检超时')
          if (!owned.signal.aborted) {
            fleetSnapshot.value = checkPreflight(result, task)
            preflightTaskId.value = task.id
          }
          return
        }
        const result = await api.getTestTaskPreflight(task.id, owned.signal)
        if (generation !== preflightGeneration || selectedTaskId.value !== task.id) return
        if (timedOut) throw new Error('任务预检超时')
        if (owned.signal.aborted) return
        preflight.value = validatePreflight(result, task); preflightTaskId.value = task.id
      } catch (cause) {
        if (generation === preflightGeneration && selectedTaskId.value === task.id && (!owned.signal.aborted || timedOut)) {
          preflight.value = null; preflightTaskId.value = null
          preflightError.value = timedOut ? '任务预检超时，尚未确认执行能力；未自动提交任务' : cause instanceof Error ? cause.message : String(cause)
        }
      } finally {
        clearTimeout(timer)
        if (preflightPending === pending) preflightPending = null
        if (preflightController === owned) { preflightController = null; preflightLoading.value = false }
      }
    })
    preflightPending = pending
    return pending
  }

  /** 提交：后端创建并启动 Run（P13 流程复用）；成功后任务派生状态变为 running。 */
  async function submitTask(id: string): Promise<TestTask> {
    if (selectedTaskId.value === id) clearPreflight()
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
    if (selectedTaskId.value === id) clearPreflight()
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
    if (selectedTaskId.value === id) clearPreflight()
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
    preflight, fleetSnapshot, preflightTaskId, preflightLoading, preflightError, preflightSelectedTask, clearPreflight,
    selectedPlan, selectedTask,
    loadPlans, loadTasks, loadAll, selectPlan, selectTask,
    createPlan, updatePlan, deletePlan, createTask, generateTasksFromPlan, updateTask, refreshTask,
    submitTask, cancelTask, retryTask,
  }
})
