import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { type RunRecord } from '../../simulation/contracts/index'
import { type TestTask } from '../../tasks/contracts/index'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { currentGatewaySource } from '../../live-engine/services/engineGateway'
import { candidate, confirmRun, confirmTask, type Candidate, type TaskSelection } from './benchTask'

function message(e: unknown) {
  return e instanceof Error ? e.message : String(e)
}
function rejected(e: unknown) {
  return e instanceof ApiResponseError && [400, 401, 403, 404, 409, 422].includes(e.status)
}

/** A task is persisted before preflight. Creating a bound Run never initializes or starts it. */
export function useBenchTransaction() {
  const live = useLiveEngineStore()
  const task = shallowRef<TestTask>()
  const run = shallowRef<RunRecord>()
  const checked = shallowRef<Candidate>()
  const busy = ref(false)
  const error = ref('')
  const uncertain = ref<'task' | 'run'>()
  const taskId = ref('')
  const active = computed(() => !!task.value || !!uncertain.value)
  let planned: TaskSelection
  let runId = ''
  const owned = new AbortController()
  const { signal } = owned
  onBeforeUnmount(() => owned.abort())

  function reset() {
    if (busy.value || uncertain.value) return
    task.value = run.value = checked.value = undefined
    taskId.value = runId = error.value = ''
  }

  async function perform(action: () => Promise<void>) {
    if (busy.value || signal.aborted) return
    busy.value = true
    error.value = ''
    try { await action() }
    catch (e) { error.value = message(e) }
    finally { busy.value = false }
  }

  async function readTask() {
    if (!taskId.value) throw new Error('服务未返回任务编号，请通过任务列表核对')
    task.value = confirmTask(await api.getTestTask(taskId.value, signal), taskId.value, planned)
    uncertain.value = undefined
  }

  async function persist(selection: TaskSelection) {
    if (active.value || selection.input.executionConfig?.mode !== 'single-ai') return
    return perform(async () => {
      planned = selection
      uncertain.value = 'task'
      try { taskId.value = (await api.createTestTask(selection.input, signal)).id }
      catch (e) {
        if (rejected(e)) uncertain.value = undefined
        throw e
      }
      await readTask()
    })
  }

  async function restore(id: string, registryHash: string) {
    if (uncertain.value || busy.value) return
    reset()
    return perform(async () => {
      const row = await api.getTestTask(id, signal)
      if (signal.aborted) return
      if (!row.scenarioId || !row.scenarioVersionId || !row.algorithmVersionId
          || row.executionConfig?.mode !== 'single-ai' || row.executionConfig.executionTarget !== 'carla-gateway'
          || !Array.isArray(row.executionConfig.resourceVersions)
          || row.executionConfig.resourceVersions.some(ref => !ref || !ref.id || !ref.type || !Number.isSafeInteger(ref.version))
          || !row.evaluationConfig?.ruleId || !row.evaluationConfig.ruleVersion) {
        throw new Error('所选任务无法完整还原工作台绑定，请到测试任务核对配置与场景版本')
      }
      const { projectId, name, scenarioVersionId, algorithmVersionId, executionConfig, evaluationConfig } = row
      planned = { registryHash, scenarioId: row.scenarioId,
        input: { projectId, name, scenarioVersionId, algorithmVersionId, executionConfig, evaluationConfig } }
      task.value = confirmTask(row, id, planned)
      taskId.value = id
    })
  }

  async function inspect(saved: TestTask) {
    confirmTask(await api.getTestTask(saved.id, signal), saved.id, planned)
    const result = await api.getTestTaskPreflight(saved.id, signal)
    const source = currentGatewaySource(live.status, live.sensorFeed, live.statusReceivedAtMs, performance.now())
    return candidate(result, saved, planned, source)
  }

  async function preflight() {
    const saved = task.value
    if (!saved || uncertain.value || run.value) return
    return perform(async () => {
      checked.value = undefined
      checked.value = await inspect(saved)
    })
  }

  async function readRun() {
    const result = runId ? await api.getGatewayRun(runId, signal) : (await api.getGatewayEngineStatus(signal)).runRecord
    if (!result || !task.value || !checked.value || (runId && result.id !== runId)) {
      throw new Error('未读到对应的 Run，请继续只读核对')
    }
    run.value = confirmRun(result, task.value, planned, checked.value)
    uncertain.value = undefined
  }

  async function create() {
    const saved = task.value, previous = checked.value
    if (!saved || !previous || uncertain.value || run.value) return
    return perform(async () => {
      checked.value = undefined
      const latest = await inspect(saved)
      if (signal.aborted) return
      if (latest.sha256 !== previous.sha256 || latest.faultHash !== previous.faultHash
        || latest.trafficHash !== previous.trafficHash || latest.behaviorHash !== previous.behaviorHash) {
        throw new Error('预检后配置发生变化，请核对后重新预检')
      }
      checked.value = latest
      uncertain.value = 'run'
      try {
        const { gatewayId, source, sensors } = latest.gateway
        const result = await api.createGatewayRun({
          taskId: saved.id, expectedGateway: { gatewayId, source, sensors }, expectedSimulationSnapshotHash: latest.sha256,
        }, signal)
        runId = result.id
        confirmRun(result, saved, planned, latest)
      } catch (e) {
        if (rejected(e)) uncertain.value = checked.value = undefined
        throw e
      }
      await readRun()
    })
  }

  function reconcile() {
    if (uncertain.value) return perform(uncertain.value === 'task' ? readTask : readRun)
  }
  return { task, taskId, run, active, checked, error, busy, uncertain, reset, persist, restore, preflight, create, reconcile }
}
