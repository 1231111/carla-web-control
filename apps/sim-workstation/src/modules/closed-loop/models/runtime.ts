import { ref } from 'vue'
import { api } from '../api/index'
import { type EngineStatus, type RunRecord, type RunState } from '../../simulation/contracts/index'
import { type ScenarioSummary } from '../../scenarios/contracts/index'
import { getPrecisionReport, type PrecisionReport } from '../services/precision'
import { singleDynamicsBinding, type DynamicsBinding } from '../../resource-library/nativeMass'

export type RunAction = 'start' | 'pause' | 'resume' | 'stop' | 'retry'
const actionStates: Record<RunAction, string[]> = {
  start: ['READY'], pause: ['RUNNING'], resume: ['PAUSED'],
  stop: ['INITIALIZING', 'READY', 'RUNNING', 'PAUSED'], retry: ['FAILED'],
}
export const runStateLabels: Record<string, string> = {
  CREATED: '待校验', VALIDATING: '校验中', INITIALIZING: '初始化中', READY: '就绪',
  RUNNING: '运行中', PAUSED: '已暂停', STOPPING: '停止中', STOPPED: '已停止', COMPLETED: '已完成', FAILED: '失败',
}
export const numberText = (value: unknown, digits = 2): string =>
  typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
export const recordIdentity = (record: RunRecord | null | undefined) => record?.id ?? null
export function actionBlockedReason(action: RunAction, engine: EngineStatus | null, selected: RunRecord | null, busy = false): string {
  if (!Object.prototype.hasOwnProperty.call(actionStates, action)) return '当前版本不支持该运行操作'
  if (busy) return '操作处理中，请等待后端确认'
  if (!engine?.connected) return '请先在工作站显式连接引擎'
  if (!selected || selected.id !== engine.runRecord?.id) return '只能控制当前引擎的活动 Run，历史记录只读'
  if (selected.engine !== engine.adapter) return 'Run与当前引擎来源不一致'
  const currentState = engine.runRecord!.state
  if (!actionStates[action].includes(currentState)) return `当前状态 ${runStateLabels[currentState] ?? currentState} 不允许此操作`
  return ''
}

export function createClosedLoopMonitor(deps = { api, getPrecisionReport }) {
  const engine = ref<EngineStatus | null>(null), selected = ref<RunRecord | null>(null)
  const state = ref<RunState | null>(null), scenarios = ref<ScenarioSummary[]>([])
  const error = ref(''), loading = ref(false), busy = ref(false), stateError = ref('')
  const observedAt = ref<string | null>(null), readRttMs = ref<number | null>(null)
  const report = ref<PrecisionReport | null>(null), reportError = ref(''), reportLoading = ref(false)
  let disposed = false, pinned = false, refreshing = false, actionFailure = '', timer: ReturnType<typeof setTimeout> | null = null
  const reportController = new AbortController()

  async function refresh() {
    if (disposed || refreshing || busy.value) return
    refreshing = true; loading.value = true
    try {
      const status = await deps.api.getEngineStatus()
      if (disposed) return
      const changed = engine.value?.adapter !== status.adapter || recordIdentity(engine.value?.runRecord) !== recordIdentity(status.runRecord)
      engine.value = status
      if (changed) { state.value = null; report.value = null; readRttMs.value = null }
      if (!pinned || selected.value?.id === status.runRecord?.id) selected.value = status.runRecord ?? null
      error.value = actionFailure; observedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
      if (!status.connected || !status.runRecord?.runId) { state.value = null; return }
      const started = performance.now()
      try {
        const snapshot = await deps.api.getRunState()
        if (disposed) return
        if (snapshot.runId !== status.runRecord.runId) {
          state.value = null; stateError.value = '运行来源已变化，等待下一次状态确认'; return
        }
        state.value = snapshot; stateError.value = ''; readRttMs.value = performance.now() - started
      } catch (cause) {
        if (!disposed) { stateError.value = String(cause instanceof Error ? cause.message : cause); state.value = null }
      }
    } catch (cause) {
      if (!disposed) { error.value = String(cause instanceof Error ? cause.message : cause); state.value = null; engine.value = null }
    } finally {
      refreshing = false
      if (!disposed) loading.value = false
    }
  }
  function schedule() {
    if (disposed) return
    timer = setTimeout(async () => { await refresh(); schedule() }, 2000)
  }
  async function mount() {
    await Promise.all([refresh(), deps.api.listScenarios().then(result => {
      if (!disposed) scenarios.value = result.scenarios ?? []
    }).catch(cause => { if (!disposed) error.value = `场景列表：${String(cause instanceof Error ? cause.message : cause)}` })])
    schedule()
  }
  async function inspect(id: string) {
    if (!/^[\w-]+$/.test(id.trim())) { error.value = 'Run ID 仅允许字母、数字、下划线和连字符'; return }
    try { const value = await deps.api.getRun(id.trim()); if (!disposed) { selected.value = value; pinned = true; error.value = '' } }
    catch (cause) { if (!disposed) error.value = String(cause instanceof Error ? cause.message : cause) }
  }
  function selectCurrent() { pinned = false; selected.value = engine.value?.runRecord ?? null }
  async function perform(action: RunAction) {
    if (disposed) return
    const reason = actionBlockedReason(action, engine.value, selected.value, busy.value)
    if (reason) { actionFailure = reason; error.value = reason; return }
    busy.value = true
    actionFailure = ''; error.value = ''
    let failure = ''
    try {
      // Refresh authority just before sending a mutation; never control a
      // replacement Run after another client changes the active session.
      const latest = await deps.api.getEngineStatus()
      if (disposed) return
      const currentReason = actionBlockedReason(action, latest, selected.value)
      engine.value = latest
      if (currentReason) throw new Error(currentReason)
      if (action === 'start') await deps.api.startRun({})
      else if (action === 'pause') await deps.api.pauseRun()
      else if (action === 'resume') await deps.api.resumeRun()
      else if (action === 'stop') await deps.api.stopRun()
      else if (action === 'retry') await deps.api.retryRun(selected.value!.id)
      pinned = false; report.value = null; error.value = ''
    } catch (cause) { failure = String(cause instanceof Error ? cause.message : cause) }
    finally { busy.value = false; if (failure) actionFailure = failure; await refresh(); if (!disposed && failure) error.value = failure }
  }
  async function createRun(scenarioId: string, npcCount: number, seed: number, dynamicsBinding: DynamicsBinding | null) {
    if (disposed || busy.value) return
    if (!scenarioId || !scenarios.value.some(s => s.id === scenarioId)) { actionFailure = '请选择已保存场景'; error.value = actionFailure; return }
    if (!dynamicsBinding) { actionFailure = '未绑定动力学档案：直创 Run 必须冻结绑定动力学档案后才能创建'; error.value = actionFailure; return }
    if (!Number.isInteger(npcCount) || npcCount < 0 || npcCount > 16 || !Number.isSafeInteger(seed)) { actionFailure = '交通车辆数量需为0–16整数，种子需为安全整数'; error.value = actionFailure; return }
    busy.value = true
    actionFailure = ''; error.value = ''
    let failure = ''
    try {
      const latest = await deps.api.getEngineStatus()
      if (disposed) return
      engine.value = latest
      if (!latest.connected) throw new Error('引擎未连接，请先在工作站连接')
      if (latest.runRecord && !['COMPLETED', 'STOPPED', 'FAILED', 'CREATED'].includes(latest.runRecord.state)) throw new Error('请先停止当前 Run，再创建新 Run')
      const value = await deps.api.createRun({ scenarioId, npcCount, seed, timeScale: 1, mode: 'single-ai', resourceVersions: [dynamicsBinding], dynamicsBinding: singleDynamicsBinding(dynamicsBinding) })
      if (!disposed) { selected.value = value; pinned = false; error.value = '' }
    } catch (cause) { failure = String(cause instanceof Error ? cause.message : cause) }
    finally { busy.value = false; if (failure) actionFailure = failure; await refresh(); if (!disposed && failure) error.value = failure }
  }
  async function loadReport() {
    if (reportLoading.value || disposed) return
    reportLoading.value = true; reportError.value = ''
    try {
      const value = await deps.getPrecisionReport(reportController.signal)
      if (disposed) return
      if (!engine.value?.runRecord?.runId || value.runId !== engine.value.runRecord.runId || value.source !== engine.value.adapter) {
        report.value = null; throw new Error('统计来源与当前引擎 / Run 不一致，不能用作当前闭环测量')
      }
      report.value = value
    } catch (cause) { if (!disposed) reportError.value = String(cause instanceof Error ? cause.message : cause) }
    finally { if (!disposed) reportLoading.value = false }
  }
  function dispose() { disposed = true; if (timer) clearTimeout(timer); reportController.abort() }
  function dismissError() { actionFailure = ''; error.value = '' }
  return { engine, selected, state, scenarios, error, stateError, loading, busy, observedAt, readRttMs, report, reportError, reportLoading,
    refresh, mount, inspect, selectCurrent, perform, createRun, loadReport, dispose, dismissError }
}
