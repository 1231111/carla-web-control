import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { type TestTask } from '../../tasks/contracts/index'
import {
  checkConfig, checkPreflight, checkReadiness, checkRun, checkTask,
  type FleetConfig, type FleetRun, type FleetSnapshot, type Readiness,
} from './fleet'

type Selection = { name: string; projectId: string; scenarioVersionId: string; executionConfig: FleetConfig }

export function useFleetTask(registryHash: () => string | undefined) {
  const task = shallowRef<TestTask>()
  const snapshot = shallowRef<FleetSnapshot>()
  const run = shallowRef<FleetRun>()
  const world = shallowRef<Readiness>()
  const uncertain = ref<'task' | 'run'>()
  const busy = ref(false), error = ref(''), taskId = ref('')
  const active = computed(() => !!uncertain.value || !!task.value)
  let submitted: Selection | undefined
  let runId = ''
  const owner = new AbortController()
  const { signal } = owner
  onBeforeUnmount(() => owner.abort())

  function reset() {
    if (busy.value || uncertain.value) return
    submitted = task.value = snapshot.value = run.value = world.value = undefined
    runId = taskId.value = error.value = ''
  }
  async function perform(operation: () => Promise<void>) {
    if (busy.value || signal.aborted) return
    busy.value = true
    error.value = ''
    try { await operation() }
    catch (cause) { error.value = cause instanceof Error ? cause.message : String(cause) }
    finally { busy.value = false }
  }
  async function observe() {
    const ready = checkReadiness(await api.fleetReadiness(signal))
    if (!ready.ready) throw new Error(ready.reason || '隔离云控或空世界未就绪')
    return ready
  }
  async function matchWorld() {
    const w = world.value, latest = await observe()
    if (!w?.ready || w.scenarioVersionId !== latest.scenarioVersionId || w.gatewayId !== latest.gatewayId
      || w.worldId !== latest.worldId || w.map.opendriveSha256 !== latest.map.opendriveSha256
      || w.map.nativeName !== latest.map.nativeName) throw new Error('隔离会话已变化，请重新读取')
    return latest
  }
  async function readTask() {
    if (!taskId.value) throw new Error('保存结果未知，请到测试任务核对')
    const row = checkTask(await api.getTestTask(taskId.value, signal), taskId.value, submitted)
    submitted = { name: row.name, projectId: row.projectId, scenarioVersionId: row.scenarioVersionId,
      executionConfig: checkConfig(row.executionConfig) }
    task.value = row
    uncertain.value = undefined
  }
  function load(existing?: string) {
    return perform(async () => {
      if (existing && !active.value) {
        taskId.value = existing
        await readTask()
      }
      world.value = undefined
      snapshot.value = undefined
      world.value = await observe()
      if (task.value && task.value.scenarioVersionId !== world.value.scenarioVersionId) {
        throw new Error('当前地图或会话与保存的四车场景不一致')
      }
    })
  }
  async function write(kind: 'task' | 'run', operation: () => Promise<void>) {
    uncertain.value = kind
    try { await operation() }
    catch (e) {
      if (e instanceof ApiResponseError && [400, 401, 403, 404, 409, 422].includes(e.status)) {
        uncertain.value = undefined
        snapshot.value = undefined
      }
      throw e
    }
  }
  function save(value: Selection) {
    if (active.value) return
    return perform(async () => {
      const w = await matchWorld()
      checkConfig(value.executionConfig)
      if (w.scenarioVersionId !== value.scenarioVersionId || !registryHash()) throw new Error('场景或能力版本缺失')
      submitted = value
      await write('task', async () => { taskId.value = (await api.createTestTask(value, signal)).id })
      await readTask()
    })
  }
  async function inspect() {
    const w = await matchWorld()
    const row = checkTask(await api.getTestTask(taskId.value, signal), taskId.value, submitted)
    if (!registryHash()) throw new Error('能力版本缺失')
    return checkPreflight(await api.fleetPreflight(row.id, signal), row, w, registryHash())
  }
  function preflight() {
    return perform(async () => {
      snapshot.value = undefined
      snapshot.value = await inspect()
    })
  }
  async function readRun() {
    if (!snapshot.value) throw new Error('缺少四车预检快照')
    if (!runId) {
      const rows = (await api.fleetRuns(signal)).runs.filter(row => row.taskId === taskId.value)
      if (rows.length !== 1) throw new Error('未找到唯一的四车 Run，请继续只读核对')
      runId = checkRun(rows[0], undefined, snapshot.value).id
    }
    run.value = checkRun(await api.fleetRun(runId, signal), runId, snapshot.value)
    uncertain.value = undefined
  }
  function create() {
    const previous = snapshot.value
    if (uncertain.value || !previous || run.value) return
    return perform(async () => {
      snapshot.value = undefined
      const latest = await inspect()
      if (latest.sha256 !== previous.sha256) throw new Error('四车预检快照已变化，请重新预检')
      snapshot.value = latest
      await write('run', async () => {
        const result = await api.createFleetRun(taskId.value, latest.sha256, signal)
        runId = checkRun(result, undefined, latest).id
      })
      await readRun()
    })
  }
  function reconcile() {
    if (uncertain.value) return perform(uncertain.value === 'task' ? readTask : readRun)
  }
  return { task, taskId, snapshot, run, world, uncertain, active, busy, error, reset, load, save, preflight, create, reconcile }
}
