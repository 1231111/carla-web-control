/**
 * src/modules/simulation/stores/simulation.ts — P03 仿真模块：仿真运行时。
 *
 * 持有引擎连接、Run 生命周期、WebSocket、CARLA 摄像头/点云轮询、键盘驾驶、
 * FPS 统计与运行时日志。原 `src/views/Workstation.vue` 的全部运行逻辑搬到这里，
 * 页面只负责布局与接线（总规格 §2：核心逻辑不得全部放在页面组件）。
 *
 * Three.js 视图实例由 DriverViewport / LidarViewport 组件注册
 * （registerDriver / registerLidar），本 store 只调用其 update /
 * setExternalPoints 等方法，不直接碰 DOM。
 *
 * 场景编辑（环境/交通配置）会调用 onSceneEdit 回调——由工作站外壳在挂载时
 * 注册为“标记未保存”（脏位在 workstation store；此处不反向依赖它，
 * 避免两个 store 循环引用）。
 */
import { computed, ref, shallowRef, watch } from 'vue'
import { defineStore } from 'pinia'
import { api, RunWsClient } from '../../../api'
import type { RunState, EngineStatus, RunRecord, RunStateName, SensorScanResult, SimEvent, WsGapInfo, WsResyncInfo } from '../../../api'
import type { ParticipantEntity } from '../models/scene'
import { ENVIRONMENT_DRAFT_DEFAULTS } from '../models/scene'
import type { EnvironmentDraft } from '../models/scene'
import type { DriverView, CameraMode } from '../views/driverView'
import type { LidarView, LidarColorMode } from '../views/lidarView'
import type { RuntimeLogEntry } from '../models/types'
import { FpsStats } from '../models/fpsStats'
// P14：监控模型（事件 feed 合并/归一化、LiDAR 直方图、最近曲线采样）。
import type { MonitorEvent } from '../models/monitor'
import { mergeMonitorEvents, normalizeRunTransition, normalizeSimEvent } from '../models/monitor'
// P15：回放模型（纯函数）与线上传输类型。
import type { ReplayEvent, ReplayFrame, ReplayGap, ReplaySpeed, ReplaySummary } from '../models/replay'
import { REPLAY_PAGE_SIZE, findFrameIndexForFrameId, findFrameIndexForTime, isCarlaRunReplay, replayCurvePoints, replayDurationSec, replayFrameToRunState } from '../models/replay'
import type { CurvePoint } from '../models/types'
import { LidarBinaryClient } from '../runtime/lidarBinary'
import type { LidarStreamState } from '../runtime/lidarBinary'

export const useSimulationStore = defineStore('simulation', () => {
  // ---- 连接与运行状态 ----
  const connected = ref(false)
  const webglError = ref('')
  const lastError = ref('')
  const engine = ref<EngineStatus | null>(null)
  const state = ref<RunState | null>(null)
  const runId = ref<string | null>(null)
  // P13：Run 记录（后端状态机为唯一事实源）。未创建 Run 时为 null，
  // 控制区显示“未创建 Run”。
  const runRecord = ref<RunRecord | null>(null)
  /** 当前 Run 状态（无 Run 时为 null）。 */
  const runState = computed<RunStateName | null>(() => runRecord.value?.state ?? null)
  /** Run 绑定显示：场景名 + v<n>；未绑定场景时为“未绑定场景”。 */
  const runBindingLabel = computed(() => {
    const r = runRecord.value
    if (!r) return ''
    if (!r.scenarioId) return '未绑定场景'
    return `${r.scenarioName ?? r.scenarioId} ${r.version ?? ''}`.trim()
  })
  /** P13：Run 是否演示模式（Demo 引擎的 Run 明确标“演示”）。 */
  const isDemoRun = computed(() => (runRecord.value?.engine ?? engine.value?.adapter ?? 'demo') === 'demo')
  const RUN_STATE_TEXT: Record<RunStateName, string> = {
    CREATED: '已创建', VALIDATING: '校验中', INITIALIZING: '初始化中', READY: '就绪',
    RUNNING: '运行中', PAUSED: '已暂停', COMPLETED: '已完成', STOPPING: '停止中',
    STOPPED: '已停止', FAILED: '失败',
  }
  const runStateText = computed(() => (runState.value ? RUN_STATE_TEXT[runState.value] : '未创建 Run'))
  // P13：按钮按状态启用。禁用原因（tooltip 用）一律写明所属状态。
  const canStart = computed(() => runState.value === 'READY')
  const canPause = computed(() => runState.value === 'RUNNING')
  const canResume = computed(() => runState.value === 'PAUSED')
  const canStep = computed(() => runState.value === 'PAUSED')
  const canStop = computed(
    () => runState.value !== null
      && ['RUNNING', 'PAUSED', 'INITIALIZING', 'READY'].includes(runState.value),
  )
  const canRestart = computed(
    () => runState.value !== null
      && ['RUNNING', 'PAUSED', 'STOPPED', 'COMPLETED', 'FAILED'].includes(runState.value),
  )
  const canRetry = computed(() => runState.value === 'FAILED')
  const canCreateRun = computed(() => runState.value === null || ['STOPPED', 'COMPLETED', 'FAILED', 'CREATED'].includes(runState.value))
  /** 等待手动触发的参与者（triggerType manual 且未开始、未完成）。 */
  const manualWaiting = computed(() =>
    (state.value?.participants ?? []).filter(
      (p) => p.triggerType === 'manual' && !p.active && !p.finished,
    ),
  )
  const canTriggerManual = computed(
    () => (runState.value === 'RUNNING' || runState.value === 'PAUSED') && manualWaiting.value.length > 0,
  )
  /** 某动作在当前状态不可用时返回 tooltip 原因，否则返回 ''。 */
  function runDisabledReason(action: 'start' | 'pause' | 'resume' | 'step' | 'stop' | 'restart' | 'retry' | 'trigger'): string {
    const s = runState.value
    const label = s ? `${RUN_STATE_TEXT[s]}（${s}）` : '未创建 Run'
    switch (action) {
      case 'start': return canStart.value ? '' : `开始仅在 READY 状态可用，当前：${label}`
      case 'pause': return canPause.value ? '' : `暂停仅在 RUNNING 状态可用，当前：${label}`
      case 'resume': return canResume.value ? '' : `恢复仅在 PAUSED 状态可用，当前：${label}`
      case 'step': return canStep.value ? '' : `单步仅在 PAUSED 状态可用，当前：${label}`
      case 'stop': return canStop.value ? '' : `停止仅在 RUNNING / PAUSED / INITIALIZING / READY 状态可用，当前：${label}`
      case 'restart': return canRestart.value ? '' : `重启仅在 RUNNING / PAUSED / STOPPED / COMPLETED / FAILED 状态可用，当前：${label}`
      case 'retry': return canRetry.value ? '' : `重试仅在 FAILED 状态可用，当前：${label}`
      case 'trigger': return canTriggerManual.value ? '' : `手动触发仅在 RUNNING / PAUSED 且有等待中的 manual 参与者时可用，当前：${label}`
    }
  }
  // P04：FPS 滑动窗口统计（均值 + 最低）。FPS 是实测值，不写死；
  // 低于 30 只记日志提示，不自动降质（用户已明确反对降清晰度）。
  const fpsStats = new FpsStats()
  const fps = ref(0)
  const fpsMin = ref(0)
  const fpsLow = computed(() => fps.value > 0 && fps.value < 30)
  let lastFpsWarnAt = 0
  const simTime = computed(() => state.value?.simulationTime ?? 0)
  const latencyMs = ref<number | null>(null)
  const wsOpen = ref(false)
  // ---- P14 实时监控 ----
  /** 计划时长（仿真秒；null = 不自动完成，A94）。底部 Run 页签设置，随创建/启动传给后端。 */
  const durationSec = ref<number | null>(null)
  /** 事件时间轴 feed：仿真事件 + Run 状态转换，按观测顺序合并、按 id 去重、上限 200。 */
  const monitorEvents = ref<MonitorEvent[]>([])
  /** WS 断线重连中（自动重连等待中；绝不显示假的“连接成功”）。 */
  const wsReconnecting = ref(false)
  /** 本次会话确认缺失的 WS 帧数（只计数、不补造；resync 的 missedCount 只记日志）。 */
  const wsMissedFrames = ref(0)
  /** 选中的事件（点击时间轴/事件列表后，定位到对应帧的曲线数据）。 */
  const selectedMonitorEvent = ref<MonitorEvent | null>(null)
  /** 传感器扫描结果（真实扫描接口，见 refreshSensorScan；失败时为 null，不编造）。 */
  const sensorScan = ref<SensorScanResult | null>(null)
  const sensorScanStatus = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const sensorScanError = ref('')
  let sensorTimer: ReturnType<typeof setInterval> | null = null
  /** 把 Run 记录 history 的状态转换并入事件 feed（按 id 去重）。 */
  function mergeRunTransitions(r: RunRecord | null) {
    if (!r?.history?.length) return
    monitorEvents.value = mergeMonitorEvents(
      monitorEvents.value, r.history.map(normalizeRunTransition),
    )
  }
  /** 把快照/WS 事件并入 feed；无 id 且无 seq 的事件用内容派生 id（绝不编造帧号）。 */
  function mergeSimEvents(events: SimEvent[] | undefined) {
    if (!events?.length) return
    monitorEvents.value = mergeMonitorEvents(
      monitorEvents.value,
      events.map((e) => normalizeSimEvent(e, `ev-${e.time ?? 0}-${e.type}-${e.message}`)),
    )
  }

  // ---- P15 回放 ----
  /** 回放模式：双视口/曲线/事件全部显示归档记录，绝不冒充实时数据。 */
  const replayActive = ref(false)
  /** 回放列表（归档 Run 摘要）。 */
  const replayList = ref<ReplaySummary[]>([])
  const replayListStatus = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const replayListError = ref('')
  /** 当前回放记录的摘要（Run + 版本 + 终态标识用）。 */
  const replaySummary = ref<ReplaySummary | null>(null)
  /** 已加载的全部帧（分页拉满；单 Run 上限 3600 帧）。 */
  const replayFrames = ref<ReplayFrame[]>([])
  /** 记录归档的事件（不并入实时 feed，只在回放时显示）。 */
  const replayEvents = ref<ReplayEvent[]>([])
  /** 缺失帧段（时间轴标灰、“该段无记录”，不插值）。 */
  const replayGaps = ref<ReplayGap[]>([])
  /** 当前帧下标（0 = 首帧）。 */
  const replayIndex = ref(0)
  const replayPlaying = ref(false)
  const replaySpeed = ref<ReplaySpeed>(1)
  const replayError = ref('')
  let replayTimer: ReturnType<typeof setInterval> | null = null
  let replayAcc = 0
  const replayTotalFrames = computed(() => replayFrames.value.length)
  const replayCurrentFrame = computed(() => replayFrames.value[replayIndex.value] ?? null)
  const replayDuration = computed(() => replayDurationSec(replayFrames.value))
  /** 回放曲线采样：记录的遥测到当前帧（与 P14 实时曲线同一形状）。 */
  const replayCurvePointsUpTo = computed<CurvePoint[]>(
    () => replayCurvePoints(replayFrames.value, replayIndex.value))
  /** 回放事件 feed（归一化后与 P14 事件列表同形，仅回放时显示）。 */
  const replayMonitorEvents = computed<MonitorEvent[]>(() =>
    replayEvents.value.map((e, i) =>
      normalizeSimEvent(e, `replay-ev-${i}-${e.type}-${e.time}`)))
  /** 回放标识：场景名 + 版本 + 终态。 */
  const replayLabel = computed(() => {
    const s = replaySummary.value
    if (!s) return ''
    return `${s.scenarioName ?? s.scenarioId ?? '未命名场景'} ${s.version ?? ''} · ${s.terminalState}`.trim()
  })
  /** 回放互斥：实时 Run 在 RUNNING/PAUSED 时禁止进入回放（A98）。 */
  const replayBlockedReason = computed(() =>
    runState.value === 'RUNNING' || runState.value === 'PAUSED'
      ? '当前 Run 正在运行，请先停止再回放'
      : '')

  /** 刷新回放列表（归档 Run 摘要）。 */
  async function refreshReplayList() {
    replayListStatus.value = 'loading'
    replayListError.value = ''
    try {
      const res = await api.listReplays()
      replayList.value = res.replays
      replayListStatus.value = 'ready'
    } catch (e) {
      replayListStatus.value = 'error'
      replayListError.value = e instanceof Error ? e.message : String(e)
    }
  }

  /** 把当前帧渲染到双视口（回放专用：不并入实时事件 feed、不动控制字段）。 */
  function applyReplayFrame(frame: ReplayFrame | null) {
    if (!frame || !replaySummary.value) return
    const rs = replayFrameToRunState(frame, replaySummary.value.runId)
    state.value = rs
    if (rs.environment) applyEnvironment(rs.environment)
    driverView.value?.update(rs)
    lidarView.value?.update(rs)
  }

  function stopReplayTimer() {
    if (replayTimer) {
      clearInterval(replayTimer)
      replayTimer = null
    }
  }

  function playReplay() {
    if (!replayActive.value || replayFrames.value.length === 0) return
    // 已播到末帧时从头播放。
    if (replayIndex.value >= replayFrames.value.length - 1) replayIndex.value = 0
    replayPlaying.value = true
    stopReplayTimer()
    replayAcc = 0
    replayTimer = setInterval(() => {
      replayAcc += replaySpeed.value
      let advanced = false
      while (replayAcc >= 1 && replayIndex.value < replayFrames.value.length - 1) {
        replayIndex.value += 1
        replayAcc -= 1
        advanced = true
      }
      if (advanced) applyReplayFrame(replayFrames.value[replayIndex.value])
      if (replayIndex.value >= replayFrames.value.length - 1) {
        // 播到末帧：停在末帧，不循环、不新建 Run。
        pauseReplay()
      }
    }, 50)
  }

  function pauseReplay() {
    replayPlaying.value = false
    stopReplayTimer()
  }

  function toggleReplay() {
    if (replayPlaying.value) pauseReplay()
    else playReplay()
  }

  function seekReplay(index: number) {
    if (!replayActive.value || replayFrames.value.length === 0) return
    const next = Math.max(0, Math.min(Math.round(index), replayFrames.value.length - 1))
    replayIndex.value = next
    applyReplayFrame(replayFrames.value[next])
  }

  function stepReplayFrame(delta: number) {
    seekReplay(replayIndex.value + delta)
  }

  function setReplaySpeed(speed: ReplaySpeed) {
    replaySpeed.value = speed
  }

  /** 事件定位：按 frame（Demo）或仿真时间（CARLA）跳转到最近帧。 */
  function seekReplayToEvent(ev: MonitorEvent) {
    if (!replayActive.value) return
    let idx = -1
    if (typeof ev.frame === 'number') idx = findFrameIndexForFrameId(replayFrames.value, ev.frame)
    if (idx < 0 && typeof ev.time === 'number') idx = findFrameIndexForTime(replayFrames.value, ev.time)
    if (idx >= 0) {
      pauseReplay()
      seekReplay(idx)
    }
  }

  /** 加载一条回放记录（分页拉满帧数组），进入回放模式。实时 Run 在
   *  RUNNING/PAUSED 时拒绝加载（互斥：先提示、保持实时运行，A98）。
   *  加载失败保留当前界面状态（不改 replayActive 与已有帧）。 */
  async function loadReplay(runIdToLoad: string): Promise<boolean> {
    if (replayBlockedReason.value) {
      replayError.value = replayBlockedReason.value
      return false
    }
    replayError.value = ''
    stopReplayTimer()
    try {
      const first = await api.getReplay(runIdToLoad, 0, REPLAY_PAGE_SIZE - 1)
      if (isCarlaRunReplay(first)) throw new Error('请使用 CARLA 遥测回放查看此记录')
      const total = first.totalFrames
      const frames: ReplayFrame[] = [...first.frames]
      let from = first.toFrame + 1
      while (from < total) {
        const page = await api.getReplay(
          runIdToLoad, from, Math.min(from + REPLAY_PAGE_SIZE - 1, total - 1))
        if (isCarlaRunReplay(page)) throw new Error('回放数据来源变化，请重新加载')
        frames.push(...page.frames)
        from = page.toFrame + 1
      }
      replaySummary.value = first
      replayFrames.value = frames
      replayEvents.value = first.events
      replayGaps.value = first.gaps
      replayIndex.value = 0
      replayPlaying.value = false
      replayAcc = 0
      replayActive.value = true
      applyReplayFrame(frames[0] ?? null)
      log('info', `进入回放：${replayLabel.value}（${frames.length} 帧）`)
      return true
    } catch (e) {
      replayError.value = e instanceof Error ? e.message : String(e)
      log('error', `回放加载失败：${replayError.value}`)
      return false
    }
  }

  /** 退出回放：停播放器、清空回放状态、恢复实时视图（重拉实时快照）。 */
  function exitReplay() {
    if (!replayActive.value) return
    pauseReplay()
    replayActive.value = false
    replaySummary.value = null
    replayFrames.value = []
    replayEvents.value = []
    replayGaps.value = []
    replayIndex.value = 0
    replayAcc = 0
    replayError.value = ''
    void refreshRunState()
  }

  /** 删除一条回放归档（只删记录文件）；正在回放它时先退出回放。 */
  async function deleteReplayEntry(runIdToDelete: string): Promise<boolean> {
    try {
      if (replayActive.value && replaySummary.value?.runId === runIdToDelete) exitReplay()
      await api.deleteReplay(runIdToDelete)
      await refreshReplayList()
      return true
    } catch (e) {
      replayError.value = e instanceof Error ? e.message : String(e)
      return false
    }
  }
  const isPaused = computed(() => (state.value?.status || '').toLowerCase() === 'paused')
  // CARLA mode: backend /engine/status reports adapter === 'carla'.
  const isCarla = computed(() => (engine.value?.adapter ?? 'demo') === 'carla')
  const isCarlaRunning = computed(
    () =>
      isCarla.value &&
      connected.value &&
      !!state.value &&
      ['running', 'paused'].includes((state.value.status || '').toLowerCase()),
  )
  const engineLabel = computed(() => {
    if (!connected.value) return 'Disconnected'
    const a = engine.value?.adapter ?? 'demo'
    return a === 'carla' ? `CARLA (${a})` : `DEMO (${a})`
  })
  const brandTag = computed(() =>
    isCarla.value ? 'CARLA · CARLAAdapter — LIVE' : 'DEMO · DemoAdapter — NOT CARLA',
  )
  const driverBadge = computed(() =>
    !isCarla.value ? 'Demo 3D' : carlaCamOk.value ? 'CARLA camera · live' : 'CARLA camera',
  )
  const driverCaption = computed(() =>
    isCarla.value
      ? 'CARLA live camera from the CARLA server (Tesla Model 3 ego). If the camera feed drops, the demo 3D view of the live CARLA state is shown instead.'
      : 'Ego vehicle is a detailed procedural model (not a real GLB / CARLA model). Camera PiP (bottom-right) is a live second render of this scene.',
  )
  const motion = computed(() => (state.value?.ego.speed ?? 0) > 0.1 ? 'Running' : 'Stopped')

  // ---- 视图实例（组件注册） ----
  const driverView = shallowRef<DriverView | null>(null)
  const lidarView = shallowRef<LidarView | null>(null)
  function registerDriver(v: DriverView | null) {
    driverView.value = v
  }
  function registerLidar(v: LidarView | null) {
    if (lidarView.value === v) return
    // A pending frame belongs to the old viewport. Closing its connection
    // releases the ACK gate before registering a replacement viewport.
    stopCarlaLidar()
    lidarView.value = v
  }
  function setWebglError(msg: string) {
    if (!webglError.value) webglError.value = msg
  }

  // ---- 驾驶/环境配置 ----
  const cameraMode = ref<CameraMode>('follow')
  const followCam = ref(true)
  const controlMode = ref('Autonomous')
  const autowareOn = ref(true)
  const routeSet = ref(false)
  const emergency = ref(false)
  const velocityLimit = ref(50)
  const npcCount = ref(14)
  const seed = ref(42)
  const timeScale = ref(1)
  const pointSize = ref(2.5)
  const colorMode = ref<LidarColorMode>('distance')
  // P10：完整草稿环境（EnvironmentDraft，见 scene.ts）；雨/雾/雪独立量值，
  // 不再由 weather 自动派生（A75）。
  const env = ref<EnvironmentDraft>({ ...ENVIRONMENT_DRAFT_DEFAULTS })
  // P04：网格/坐标轴开关（工具栏接线，默认关闭）。
  const showGrid = ref(false)
  const showAxes = ref(false)
  function setGridVisible(v: boolean) {
    showGrid.value = v
    driverView.value?.setGridVisible(v)
  }
  function setAxesVisible(v: boolean) {
    showAxes.value = v
    driverView.value?.setAxesVisible(v)
  }

  // ---- CARLA 摄像头画面 ----
  const camSrc = ref('')
  const carlaCamOk = ref(false)

  // ---- 运行时日志（底部“日志”页签；上限 200 条） ----
  const logs = ref<RuntimeLogEntry[]>([])
  function log(level: RuntimeLogEntry['level'], message: string) {
    logs.value.push({ time: new Date().toISOString(), level, message })
    if (logs.value.length > 200) logs.value.splice(0, logs.value.length - 200)
  }

  // ---- 场景编辑回调（外壳注册为“标记未保存”） ----
  let sceneEditHandler: (() => void) | null = null
  function setSceneEditHandler(fn: (() => void) | null) {
    sceneEditHandler = fn
  }
  function notifySceneEdit() {
    sceneEditHandler?.()
  }

  // ---- Run 参与者提供方（P09，工作站 store 注册） ----
  // 工作站持有草稿参与者（新增/编辑）；仿真 store 在每次启动/重启
  // Run 时调用它，把“草稿新增 + 实时参与者上的草稿编辑”合并成
  // run-start 配置发给后端。回调模式与 setSceneEditHandler 相同，
  // 避免仿真 store import 工作站 store 造成循环依赖。
  let runParticipantsProvider: (() => ParticipantEntity[]) | null = null
  function setRunParticipantsProvider(fn: (() => ParticipantEntity[]) | null) {
    runParticipantsProvider = fn
  }
  function runParticipants(): ParticipantEntity[] {
    return runParticipantsProvider?.() ?? []
  }

  // ---- P13：Run 场景绑定提供方（工作站 store 注册） ----
  // 工作站持有已保存场景 id；仿真 store 在创建 Run 时用它绑定快照
  // （scenarioId + 可选 versionId；未保存时为空对象，走默认场景）。
  let runScenarioProvider: (() => { scenarioId?: string; versionId?: string }) | null = null
  function setRunScenarioProvider(fn: (() => { scenarioId?: string; versionId?: string }) | null) {
    runScenarioProvider = fn
  }
  function runScenario(): { scenarioId?: string; versionId?: string } {
    return runScenarioProvider?.() ?? {}
  }

  // ---- P13：Run 控制（返回记录；失败返回 null 并写 lastError） ----
  function applyRunRecord(r: RunRecord | null | undefined) {
    if (r) {
      runRecord.value = r
      if (r.runId) runId.value = r.runId
      // P14：Run 状态转换进事件时间轴（P13 history 复用，A89）。
      mergeRunTransitions(r)
    }
  }
  async function refreshRunState() {
    try {
      applyState(await api.getRunState())
    } catch { /* keep last state */ }
  }
  /** 创建 Run（绑定快照 → READY；precheck 失败时记录停在 CREATED 并带全部 issues）。 */
  async function createRunRecord(): Promise<RunRecord | null> {
    // P15：开始新的实时 Run 时自动退出回放模式。
    exitReplay()
    lastError.value = ''
    try {
      const record = await api.createRun({
        ...runScenario(),
        npcCount: npcCount.value,
        seed: seed.value,
        timeScale: timeScale.value,
        // P14：计划时长（null 时不传，后端默认不自动完成）。
        ...(durationSec.value != null ? { durationSec: durationSec.value } : {}),
        participants: runParticipants(),
      })
      applyRunRecord(record)
      if (record.state !== 'READY') {
        lastError.value = record.stateReason
        log('warn', `Run 创建未就绪（${record.state}）：${record.stateReason}`)
      } else {
        log('info', `Run 已创建并就绪：${runBindingLabel.value}`)
      }
      return record
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      log('error', `创建 Run 失败：${lastError.value}`)
      return null
    }
  }
  /** 启动 READY 的 Run；无记录时走 legacy 一键启动（创建并启动）。 */
  async function startRunRecord(): Promise<RunRecord | null> {
    // P15：开始新的实时 Run 时自动退出回放模式。
    exitReplay()
    lastError.value = ''
    try {
      const record = runRecord.value
        ? await api.startRun({
            // P14：READY 记录启动时可覆盖创建时存的计划时长（后端校验 1–3600）。
            ...(durationSec.value != null ? { durationSec: durationSec.value } : {}),
          })
        : await api.startRun({
            ...runScenario(),
            npcCount: npcCount.value,
            seed: seed.value,
            timeScale: timeScale.value,
            ...(durationSec.value != null ? { durationSec: durationSec.value } : {}),
            participants: runParticipants(),
          })
      applyRunRecord(record)
      if (record.runId) openWs(record.runId)
      await refreshRunState()
      return record
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      log('error', `启动 Run 失败：${lastError.value}`)
      return null
    }
  }
  async function pauseRun(): Promise<RunRecord | null> {
    lastError.value = ''
    try {
      const res = await api.pauseRun()
      applyRunRecord(res.run)
      await refreshRunState()
      return runRecord.value
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  async function resumeRun(): Promise<RunRecord | null> {
    lastError.value = ''
    try {
      const res = await api.resumeRun()
      applyRunRecord(res.run)
      await refreshRunState()
      return runRecord.value
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  async function stepRun(): Promise<RunRecord | null> {
    lastError.value = ''
    try {
      await api.stepRun()
      await refreshRunState()
      return runRecord.value
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  async function stopRun(): Promise<RunRecord | null> {
    lastError.value = ''
    try {
      const record = await api.stopRun()
      applyRunRecord(record)
      await refreshRunState()
      log('info', 'Run 已停止')
      return runRecord.value
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  /** 重启复用绑定快照与配置（A70），不接受新快照。 */
  async function restartRunRecord(): Promise<RunRecord | null> {
    // P15：开始新的实时 Run 时自动退出回放模式。
    exitReplay()
    lastError.value = ''
    try {
      const record = await api.restartRun()
      applyRunRecord(record)
      emergency.value = false
      if (record.runId) openWs(record.runId)
      await refreshRunState()
      return record
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  /** 重试 FAILED 的 Run（FAILED → VALIDATING → … → READY）。 */
  async function retryRunRecord(): Promise<RunRecord | null> {
    // P15：开始新的实时 Run 时自动退出回放模式。
    exitReplay()
    lastError.value = ''
    const id = runRecord.value?.id
    if (!id) {
      lastError.value = '没有可重试的 Run'
      return null
    }
    try {
      const record = await api.retryRun(id)
      applyRunRecord(record)
      return record
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return null
    }
  }
  /** 手动触发等待中的 manual 参与者（仅 RUNNING/PAUSED）。 */
  async function triggerParticipant(participantId: string): Promise<boolean> {
    lastError.value = ''
    try {
      const res = await api.triggerParticipant(participantId)
      applyRunRecord(res.run)
      await refreshRunState()
      log('info', `已手动触发参与者 ${participantId}`)
      return true
    } catch (e) {
      lastError.value = e instanceof Error ? e.message : String(e)
      return false
    }
  }

  // ---- 内部句柄 ----
  let ws: RunWsClient | null = null
  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let engineTimer: ReturnType<typeof setTimeout> | null = null
  let fpsRaf = 0
  let keyTimer: ReturnType<typeof setInterval> | null = null
  const keys = new Set<string>()
  let camTimer: ReturnType<typeof setInterval> | null = null
  let lastCamFrameAt = 0
  let lidarStream: LidarBinaryClient | null = null
  let runtimeActive = false
  let runtimeStopped = false
  let engineObservationInFlight = false
  let stateObservationInFlight = false
  let wsRunId: string | null = null
  const lidarStreamState = ref<LidarStreamState>('closed')
  const lidarStreamReason = ref('')
  function getLidarTransportStats() {
    return lidarStream ? { ...lidarStream.stats } : { received: 0, receivedHz: 0, coalesced: 0, rejected: 0, bytes: 0, lastReceiveAt: 0 }
  }

  /** 环境合并（P10）：新字段后端缺失时保留既有值（CARLA 适配器不回传
   *  这些键，见 A77），不回退默认值。实时与回放共用。 */
  function applyEnvironment(e: RunState['environment']) {
    env.value = {
      ...env.value,
      weather: e.weather,
      friction: e.friction,
      timeOfDay: e.timeOfDay,
      rain: e.rain,
      fog: e.fog,
      ...(e.snow !== undefined ? { snow: e.snow } : {}),
      ...(e.roadState !== undefined ? { roadState: e.roadState } : {}),
      ...(e.clockTime !== undefined ? { clockTime: e.clockTime } : {}),
      ...(e.lighting !== undefined ? { lighting: e.lighting } : {}),
    }
  }

  function applyState(s: RunState) {
    // P15：回放模式下实时快照不得覆盖回放帧（WS/轮询/重同步均经此口）。
    if (replayActive.value) return
    state.value = s
    // P14：快照里的事件进时间轴（WS 单条事件与快照重复出现时按 id 去重）。
    mergeSimEvents(s.events)
    if (s.environment) applyEnvironment(s.environment)
    if (s.controlMode) controlMode.value = s.controlMode
    if (typeof s.velocityLimit === 'number') velocityLimit.value = Math.round(s.velocityLimit)
    if (typeof s.emergency === 'boolean') emergency.value = s.emergency
    driverView.value?.update(s)
    lidarView.value?.update(s)
  }

  async function retryConnect() {
    await boot()
  }

  // Opening a workstation observes the existing engine/session. It must not
  // change adapters, create a Run or respawn participants as a mount side effect.
  let runtimeEpoch = 0
  function runtimeSourceKey() {
    return `${engine.value?.adapter ?? ''}:${runRecord.value?.id ?? ''}:${runId.value ?? ''}`
  }
  function closeRuntimeWs() {
    const previous = ws
    ws = null; wsRunId = null
    previous?.close()
    wsOpen.value = false; wsReconnecting.value = false
  }
  function clearObservedRun() {
    closeRuntimeWs()
    state.value = null; runRecord.value = null; runId.value = null
    sensorScan.value = null; sensorScanStatus.value = 'idle'; sensorScanError.value = ''
    latencyMs.value = null
  }
  function scheduleRuntimeState(epoch: number) {
    if (!runtimeActive || epoch !== runtimeEpoch || pollTimer) return
    pollTimer = setTimeout(async () => {
      pollTimer = null
      if (!runtimeActive || epoch !== runtimeEpoch) return
      // An initial state read may still be pending; its finally schedules the
      // next poll. Never queue another request behind a slow one.
      if (stateObservationInFlight) return
      if (!connected.value || !runId.value || wsOpen.value || replayActive.value) {
        scheduleRuntimeState(epoch); return
      }
      await observeRuntimeState(epoch)
    }, 500)
  }
  async function observeRuntimeState(epoch: number) {
    if (!runtimeActive || epoch !== runtimeEpoch || stateObservationInFlight
      || !connected.value || !runId.value || replayActive.value) return
    const source = runtimeSourceKey(), expectedRun = runId.value
    const started = performance.now()
    stateObservationInFlight = true
    try {
      const snapshot = await api.getRunState()
      if (!runtimeActive || epoch !== runtimeEpoch || source !== runtimeSourceKey()
        || snapshot.runId !== expectedRun || replayActive.value) return
      latencyMs.value = Math.round(performance.now() - started)
      applyState(snapshot)
    } catch { /* keep the last state only while its source is still current */ }
    finally {
      stateObservationInFlight = false
      scheduleRuntimeState(runtimeEpoch)
    }
  }
  function scheduleRuntimeEngine(epoch: number) {
    if (!runtimeActive || epoch !== runtimeEpoch || engineTimer) return
    engineTimer = setTimeout(() => {
      engineTimer = null
      void observeRuntime(epoch)
    }, 2000)
  }
  async function observeRuntime(epoch: number) {
    if (!runtimeActive || epoch !== runtimeEpoch || engineObservationInFlight) return
    const previousSource = runtimeSourceKey()
    engineObservationInFlight = true
    try {
      const current = await api.getEngineStatus()
      if (!runtimeActive || epoch !== runtimeEpoch || previousSource !== runtimeSourceKey()) return
      const next = current.runRecord
      const nextSource = `${current.adapter}:${next?.id ?? ''}:${next?.runId ?? ''}`
      // Run/source removal is authoritative. A replay stays isolated from all
      // real-time record and snapshot changes until the user exits it.
      if (!replayActive.value && previousSource !== nextSource) clearObservedRun()
      engine.value = current
      connected.value = current.connected
      lastError.value = ''
      if (!replayActive.value) {
        if (!next) clearObservedRun()
        else {
          applyRunRecord(next)
          if (current.connected && next.runId) {
            if (!ws || wsRunId !== next.runId) openWs(next.runId)
            if (!wsOpen.value) await observeRuntimeState(epoch)
          } else closeRuntimeWs()
        }
      }
    } catch (e) {
      if (!runtimeActive || epoch !== runtimeEpoch || previousSource !== runtimeSourceKey()) return
      connected.value = false
      lastError.value = e instanceof Error ? e.message : String(e)
      log('error', `读取现有引擎状态失败：${lastError.value}`)
    } finally {
      engineObservationInFlight = false
      scheduleRuntimeEngine(runtimeEpoch)
    }
  }

  async function boot() {
    // P15：重连/启动实时 Run 时自动退出回放模式。
    exitReplay()
    lastError.value = ''
    try {
      const st = await api.getEngineStatus()
      engine.value = st
      if (st.runRecord) applyRunRecord(st.runRecord)
      if (!st.connected) await api.connect('demo')
      connected.value = true
      log('info', `已连接引擎（${st.adapter}），启动 Run`)
      const started = await api.startRun({
        // P13：绑定已保存场景（有则传 scenarioId；未保存走默认场景）。
        ...runScenario(),
        npcCount: npcCount.value,
        seed: seed.value,
        timeScale: timeScale.value,
        // P14：计划时长（null 时不传，后端默认不自动完成）。
        ...(durationSec.value != null ? { durationSec: durationSec.value } : {}),
        // P09：草稿参与者随 Run 启动生效（下次 Run 启动时生效，A63 模式）。
        participants: runParticipants(),
      })
      applyRunRecord(started)
      if (started.runId) openWs(started.runId)
      const s = await api.getRunState()
      applyState(s)
    } catch (e) {
      connected.value = false
      lastError.value = e instanceof Error ? e.message : String(e)
      log('error', `连接失败：${lastError.value}`)
    }
  }

  function openWs(id: string) {
    closeRuntimeWs()
    const client = new RunWsClient(id), epoch = runtimeEpoch
    ws = client; wsRunId = id
    const current = () => ws === client && epoch === runtimeEpoch && runId.value === id
    client.onSnapshot = (s) => { if (current() && s.runId === id) applyState(s) }
    client.onStatus = (open) => {
      if (!current()) return
      wsOpen.value = open
    }
    // P14：单条事件消息（之前已解析但未接线，事件被丢弃）。
    // P15：回放时 WS 事件不得并入实时 feed。
    client.onEvent = (m) => {
      if (current() && m.type === 'event' && m.runId === id && !replayActive.value) mergeSimEvents([m.payload as SimEvent])
    }
    // P14：sequence 不连续 → 缺失帧计数 + 警告日志（不补造数据）。
    client.onGap = (gap: WsGapInfo) => {
      if (!current()) return
      wsMissedFrames.value += gap.count
      log('warn', `WS 遥测缺失 ${gap.count} 帧（seq ${gap.from}–${gap.to}），已标记缺失、不补造`)
    }
    // P14：重连 resync → 用当前状态 + Run 记录重同步；漏掉的事件并入
    // feed；missedCount 与本端 onGap 的计数是同一缺口的两面，只记
    // 日志，不重复累加到 wsMissedFrames。
    client.onResync = (info: WsResyncInfo) => {
      // P15：回放时重连不得覆盖回放帧（applyState 本身也有守卫）。
      if (!current() || replayActive.value || info.runId !== id || info.payload.state.runId !== id
        || (info.runRecord?.runId && info.runRecord.runId !== id)) return
      applyState(info.payload.state)
      if (info.runRecord) applyRunRecord(info.runRecord)
      mergeSimEvents(info.missedEvents)
      log('info', `WS 重连已重同步：缺失 ${info.missedCount ?? '未知'} 帧，补回 ${info.missedEvents.length} 个事件`)
    }
    client.onConnectionState = (connState) => {
      if (!current()) return
      wsReconnecting.value = connState === 'reconnecting'
      if (connState === 'reconnecting') log('warn', 'WS 连接中断——重连中')
    }
    client.connect()
  }

  /** P14：用户点的“立即重连”（忽略退避等待，马上再连一次）。 */
  function reconnectNow() {
    if (ws) ws.reconnectNow()
    else if (runId.value) openWs(runId.value)
  }

  // ---- P14 传感器数据面板：真实扫描接口（P11 同款，不编造） ----
  /** 刷新一次传感器扫描（仅 RUNNING/PAUSED；未运行时不发请求，面板显示“未运行”）。 */
  async function refreshSensorScan() {
    if (runState.value !== 'RUNNING' && runState.value !== 'PAUSED') {
      sensorScan.value = null
      sensorScanStatus.value = 'idle'
      sensorScanError.value = ''
      return
    }
    sensorScanStatus.value = 'loading'
    sensorScanError.value = ''
    try {
      const data = await api.scanSensors({})
      sensorScan.value = data ?? null
      sensorScanStatus.value = data ? 'ready' : 'error'
      if (!data) sensorScanError.value = '无数据'
    } catch (e) {
      sensorScan.value = null
      sensorScanStatus.value = 'error'
      sensorScanError.value = e instanceof Error ? e.message : '接口失败'
    }
  }
  /** 传感器页签激活且运行时每 2 s 自动刷新；否则停掉（不空转请求）。 */
  function startSensorPolling() {
    if (sensorTimer) return
    void refreshSensorScan()
    sensorTimer = setInterval(() => void refreshSensorScan(), 2000)
  }
  function stopSensorPolling() {
    if (sensorTimer) {
      clearInterval(sensorTimer)
      sensorTimer = null
    }
  }

  /** P14：选中时间轴/事件列表里的一条事件（定位到对应帧的曲线数据；不做回放跳转）。 */
  function selectMonitorEvent(e: MonitorEvent | null) {
    selectedMonitorEvent.value = e
  }

  async function toggleConnect() {
    if (connected.value) {
      try {
        await api.disconnect()
      } catch {
        /* already down */
      }
      ws?.close()
      connected.value = false
      wsOpen.value = false
      log('info', '已断开引擎')
    } else await boot()
  }

  async function onRun() {
    try {
      if (canResume.value) await resumeRun()
      else if (!runRecord.value) await boot()
      else if (canStart.value) await startRunRecord()
      else lastError.value = runDisabledReason('start')
      const s = await api.getRunState()
      applyState(s)
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function onPauseResume() {
    try {
      if (canPause.value) await pauseRun()
      else if (canResume.value) await resumeRun()
      else lastError.value = runDisabledReason(isPaused.value ? 'resume' : 'pause')
      const s = await api.getRunState()
      applyState(s)
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function onStep() {
    try {
      if (canStep.value) await stepRun()
      else lastError.value = runDisabledReason('step')
      const s = await api.getRunState()
      applyState(s)
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function onStop() {
    try {
      if (canStop.value) await stopRun()
      else lastError.value = runDisabledReason('stop')
      const s = await api.getRunState()
      applyState(s)
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function onRestart(markDirty = false) {
    try {
      if (!canRestart.value) {
        lastError.value = runDisabledReason('restart')
        return
      }
      const r = await restartRunRecord()
      if (!r) return
      if (markDirty) notifySceneEdit()
    } catch (e) {
      lastError.value = String(e)
    }
  }
  /** P13：把当前草稿配置作为新 Run 应用（停旧 Run → 创建新 Run → 启动）。 */
  async function applyDraftAsNewRun() {
    if (canStop.value) {
      const stopped = await stopRun()
      if (!stopped) return false
    }
    const record = await createRunRecord()
    if (!record || record.state !== 'READY') return false
    const started = await startRunRecord()
    return !!started
  }
  async function applyTraffic() {
    if (await applyDraftAsNewRun()) notifySceneEdit()
  }
  async function applyTimeScale() {
    // No dedicated live time-scale endpoint in the contract; apply via a new Run with the new scale.
    if (await applyDraftAsNewRun()) notifySceneEdit()
  }
  function onFollowToggle() {
    if (followCam.value) setCameraMode('follow')
    else setCameraMode('free')
  }
  function setCameraMode(m: CameraMode) {
    cameraMode.value = m
    driverView.value?.setMode(m)
  }

  async function setControlMode(m: string) {
    controlMode.value = m
    try {
      await api.setVehicleControl({ mode: m })
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function setVelocityLimit(v: number) {
    velocityLimit.value = v
    try {
      await api.setVehicleControl({ targetSpeed: v })
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function setEnv(patch: Partial<EnvironmentDraft>) {
    env.value = { ...env.value, ...patch }
    try {
      // P10：直接发送完整草稿环境（雨/雾/雪独立量值，不再由 weather 派生，A75）。
      await api.setEnvironment({ ...env.value })
      notifySceneEdit()
    } catch (e) {
      lastError.value = String(e)
      throw e
    }
  }
  function setRoute() {
    routeSet.value = true
  }
  async function confirmEmergency() {
    emergency.value = true
    try {
      await api.stopRun()
      const s = await api.getRunState()
      applyState(s)
      emergency.value = true
      log('warn', '紧急停止（MRM Active）：Run 已停止')
    } catch (e) {
      lastError.value = String(e)
    }
  }
  async function clearEmergency() {
    emergency.value = false
    try {
      await onRestart()
    } catch {
      /* stay cleared locally if backend down */
    }
  }
  function takeScreenshot() {
    const url = driverView.value?.screenshot()
    if (!url) return
    const a = document.createElement('a')
    a.href = url
    a.download = `aw-hil-driver-${Date.now()}.png`
    a.click()
  }

  // ---- 键盘驾驶（仅 Local 模式） ----
  function onKeyDown(e: KeyboardEvent) {
    const t = e.target as HTMLElement
    if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA')) return
    if (controlMode.value !== 'Local') return
    if (['KeyW', 'KeyA', 'KeyS', 'KeyD'].includes(e.code)) {
      keys.add(e.code)
      e.preventDefault()
    }
  }
  function onKeyUp(e: KeyboardEvent) {
    keys.delete(e.code)
  }
  async function sendKeyboardControl() {
    if (controlMode.value !== 'Local' || keys.size === 0 || !connected.value) return
    const steer = (keys.has('KeyD') ? 1 : 0) - (keys.has('KeyA') ? 1 : 0)
    const throttle = keys.has('KeyW') ? 0.6 : 0
    const brake = keys.has('KeyS') ? 0.8 : 0
    try {
      await api.setVehicleControl({ steer: steer * 0.5, throttle, brake })
    } catch {
      /* transient */
    }
  }

  // ---- CARLA 模式：实时摄像头 + 真实 LiDAR 点云 ----
  function pollCamera() {
    if (!isCarlaRunning.value) {
      stopCarlaCamera()
      return
    }
    if (Date.now() - lastCamFrameAt > 2000) carlaCamOk.value = false
    camSrc.value = `/api/v1/engine/carla/camera?t=${Date.now()}`
  }
  function startCarlaCamera() {
    if (runtimeStopped || camTimer) return
    lastCamFrameAt = 0
    carlaCamOk.value = false
    camTimer = setInterval(pollCamera, 125)
    pollCamera()
  }
  function stopCarlaCamera() {
    if (camTimer) {
      clearInterval(camTimer)
      camTimer = null
    }
    carlaCamOk.value = false
    camSrc.value = ''
  }
  function onCamLoad() {
    lastCamFrameAt = Date.now()
    carlaCamOk.value = true
  }

  function startCarlaLidar() {
    if (runtimeStopped || lidarStream || !lidarView.value || !connected.value || !isCarla.value || replayActive.value) return
    const stream = new LidarBinaryClient()
    lidarStream = stream
    lidarView.value.setExternalMode(true)
    lidarView.value.setFrameConsumedHandler(sequence => stream.acknowledge(sequence))
    stream.onFrame = frame => {
      if (lidarStream !== stream) return
      const view = lidarView.value
      if (view) view.setExternalBinaryFrame(frame.points, frame)
      else stream.acknowledge(frame.sequence)
    }
    stream.onReset = () => {
      if (lidarStream === stream) lidarView.value?.clearExternalFrame()
    }
    stream.onStatus = (status, reason) => {
      if (lidarStream !== stream) return
      lidarStreamState.value = status
      lidarStreamReason.value = reason || ''
    }
    stream.connect()
  }
  function stopCarlaLidar() {
    const stream = lidarStream
    lidarStream = null
    stream?.close()
    lidarStreamState.value = 'closed'; lidarStreamReason.value = ''
    lidarView.value?.setFrameConsumedHandler?.(null)
    if (isCarla.value && !replayActive.value) lidarView.value?.clearExternalFrame()
    else lidarView.value?.exitExternalMode()
  }

  watch(isCarlaRunning, (on) => {
    if (on) startCarlaCamera()
    else stopCarlaCamera()
  })
  watch([isCarla, connected, replayActive, lidarView], ([carla, online, replaying, view]) => {
    if (carla && online && !replaying && view) startCarlaLidar()
    else stopCarlaLidar()
  })

  // ---- 运行时生命周期（工作站外壳挂载/卸载时调用） ----
  function startRuntime() {
    if (runtimeActive) return
    runtimeActive = true; runtimeStopped = false
    const epoch = ++runtimeEpoch
    closeRuntimeWs()
    const raf =
      typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame
        : ((cb: (t: number) => void) => setTimeout(() => cb(performance.now()), 16) as unknown as number)
    const tick = (now: number) => {
      if (!runtimeActive || epoch !== runtimeEpoch) return
      // P04：滑动窗口 FPS 统计（均值 + 最低）；偏低只记日志，不降质。
      fpsStats.addFrame(now)
      fps.value = fpsStats.avg
      fpsMin.value = fpsStats.min
      if (fpsLow.value && now - lastFpsWarnAt > 10000) {
        lastFpsWarnAt = now
        log('warn', `渲染帧率偏低：均值 ${fps.value} FPS（最低 ${fpsMin.value}），未自动降质`)
      }
      fpsRaf = raf(tick)
    }
    fpsRaf = raf(tick)
    // Both GET loops are completion-driven and keep at most one in flight.
    scheduleRuntimeState(epoch)
    keyTimer = setInterval(() => {
      if (runtimeActive && epoch === runtimeEpoch) void sendKeyboardControl()
    }, 120)
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    // A remount may reuse unchanged CARLA/view state, so no watcher would fire.
    startCarlaLidar()
    void observeRuntime(epoch)
  }

  function stopRuntime() {
    runtimeActive = false; runtimeStopped = true; runtimeEpoch++
    if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(fpsRaf)
    else clearTimeout(fpsRaf)
    fpsStats.reset()
    fps.value = 0
    fpsMin.value = 0
    if (pollTimer) clearTimeout(pollTimer)
    if (engineTimer) clearTimeout(engineTimer)
    if (keyTimer) clearInterval(keyTimer)
    pollTimer = null; engineTimer = null; keyTimer = null
    keys.clear()
    stopCarlaCamera()
    stopCarlaLidar()
    stopSensorPolling()
    window.removeEventListener('keydown', onKeyDown)
    window.removeEventListener('keyup', onKeyUp)
    closeRuntimeWs()
  }

  return {
    // 状态
    connected,
    webglError,
    lastError,
    engine,
    state,
    runId,
    // P13：Run 记录与状态门禁
    runRecord,
    runState,
    runBindingLabel,
    isDemoRun,
    runStateText,
    canStart,
    canPause,
    canResume,
    canStep,
    canStop,
    canRestart,
    canRetry,
    canCreateRun,
    manualWaiting,
    canTriggerManual,
    runDisabledReason,
    fps,
    fpsMin,
    fpsLow,
    simTime,
    latencyMs,
    wsOpen,
    isPaused,
    // P14：实时监控（计划时长 / 事件 feed / 断线重连 / 传感器扫描）
    durationSec,
    monitorEvents,
    wsReconnecting,
    wsMissedFrames,
    selectedMonitorEvent,
    sensorScan,
    sensorScanStatus,
    sensorScanError,
    reconnectNow,
    refreshSensorScan,
    startSensorPolling,
    stopSensorPolling,
    selectMonitorEvent,
    isCarla,
    isCarlaRunning,
    engineLabel,
    brandTag,
    driverBadge,
    driverCaption,
    motion,
    cameraMode,
    followCam,
    controlMode,
    autowareOn,
    routeSet,
    emergency,
    velocityLimit,
    npcCount,
    seed,
    timeScale,
    pointSize,
    colorMode,
    env,
    showGrid,
    showAxes,
    setGridVisible,
    setAxesVisible,
    camSrc,
    carlaCamOk,
    lidarStreamState,
    lidarStreamReason,
    getLidarTransportStats,
    logs,
    // 视图实例
    driverView,
    lidarView,
    registerDriver,
    registerLidar,
    setWebglError,
    // 动作
    retryConnect,
    boot,
    toggleConnect,
    onRun,
    onPauseResume,
    onStep,
    onStop,
    onRestart,
    applyTraffic,
    applyTimeScale,
    onFollowToggle,
    setCameraMode,
    setControlMode,
    setVelocityLimit,
    setEnv,
    setRoute,
    confirmEmergency,
    clearEmergency,
    takeScreenshot,
    onCamLoad,
    setSceneEditHandler,
    setRunParticipantsProvider,
    setRunScenarioProvider,
    // P13：Run 控制
    createRunRecord,
    startRunRecord,
    pauseRun,
    resumeRun,
    stepRun,
    stopRun,
    restartRunRecord,
    retryRunRecord,
    triggerParticipant,
    // P15：回放
    replayActive,
    replayList,
    replayListStatus,
    replayListError,
    replaySummary,
    replayFrames,
    replayEvents,
    replayGaps,
    replayIndex,
    replayPlaying,
    replaySpeed,
    replayError,
    replayTotalFrames,
    replayCurrentFrame,
    replayDuration,
    replayCurvePointsUpTo,
    replayMonitorEvents,
    replayLabel,
    replayBlockedReason,
    refreshReplayList,
    loadReplay,
    exitReplay,
    playReplay,
    pauseReplay,
    toggleReplay,
    seekReplay,
    stepReplayFrame,
    setReplaySpeed,
    seekReplayToEvent,
    deleteReplayEntry,
    startRuntime,
    stopRuntime,
  }
})
