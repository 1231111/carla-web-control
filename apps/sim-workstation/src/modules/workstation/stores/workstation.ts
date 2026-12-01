/**
 * src/modules/workstation/stores/workstation.ts — P03 工作站外壳：UI 状态。
 *
 * 面板尺寸/折叠、底部页签、工具、对象树选择/显隐/锁定、场景名与保存状态
 * （saved/dirty）、退出确认。运行状态在仿真 store（simulation.ts），
 * 本 store 只在需要操作视图实例时读它（单向依赖，不循环）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { saveScene as saveSceneService } from '../models/scene'
import { CommandStack, createCommand, isWithinBounds, measureDistanceM, SCENE_BOUND_M } from '../../simulation/models/commands'
import type { DraftPose, EditorTool } from '../../simulation/models/commands'
import {
  captureSnapshot,
  collectAssociatedIds,
  createDraftParticipant,
  createDraftSensor,
  createDraftVehicle,
  deriveTimeOfDay,
  DYNAMICS_DEFAULTS,
  mergeSaveDrafts,
  SENSOR_TYPE_COLORS,
  SENSOR_TYPE_LABELS,
  validateDynamicsParams,
  validateEnvironmentPatch,
  validateParticipantModel,
  validateParticipantSpeed,
  validateParticipantTrigger,
  validateSensorPatch,
  validateSnapshot,
  validateTrajectory,
  validateVehicleBehavior,
  validateVehicleModel,
} from '../../simulation/models/scene'
import type {
  DraftOverlays,
  DynamicsModelRef,
  DynamicsParams,
  EnvironmentDraft,
  ParticipantEntity,
  ScenarioVersion,
  SceneSnapshot,
  SensorDraftEdit,
  SensorEntity,
  ValidationIssue,
  Vec3,
} from '../../simulation/models/scene'
import type { SceneEditState } from '../../simulation/models/types'
import { confirmDialog } from '../../../shared/components/confirm'
import type { ConfirmOptions } from '../../../shared/components/types'
import { baseLabelOf, buildObjectTree, canDeleteNode, entityIdOfNode, findTreeNode, snapshotEntityIdOfNode } from '../models/objectTree'
import type { ObjectTreeDraft, ObjectTreeNode } from '../models/objectTree'
import { api } from '../../../api'

export type BottomTab = 'timeline' | 'replay' | 'run' | 'curves' | 'events' | 'logs' | 'sensors' | 'history'
/** 编辑工具（与 simulation/models/commands.ts 的 EditorTool 同一集合）。 */
export type WorkstationTool = EditorTool

/** P08：车辆编辑草稿（按实体 id；自车 'ego'、NPC id、草稿车辆 id）。 */
export interface VehicleDraftEdit {
  model?: string
  behavior?: string
  routeId?: string | null
  dynamics?: DynamicsParams
}

/** P09：参与者编辑草稿（按实体 id；实时行人/自行车 id、草稿参与者 id）。 */
export interface ParticipantDraftEdit {
  model?: string
  behavior?: string
  speedMps?: number
  trigger?: Record<string, unknown> | null
  trajectory?: Vec3[]
  loop?: boolean
}

export const BOTTOM_TABS: Array<{ name: BottomTab; label: string }> = [
  { name: 'timeline', label: '时间轴' },
  // P15：回放页签（归档回放专用；“时间轴”页签仍显示实时事件标记）。
  { name: 'replay', label: '回放' },
  { name: 'run', label: '运行控制' },
  { name: 'curves', label: '实时曲线' },
  { name: 'events', label: '事件' },
  { name: 'logs', label: '日志' },
  { name: 'sensors', label: '传感器数据' },
  { name: 'history', label: '编辑历史' },
]

export const useWorkstationStore = defineStore('workstation', () => {
  // ---- 面板布局（主行：对象树 | 视口区 | 属性；视口区内：驾驶 | LiDAR） ----
  const treeWidth = ref(18) // 对象树占主行宽度 %
  const propsWidth = ref(24) // 属性面板占主行宽度 %
  const treeCollapsed = ref(false)
  const propsCollapsed = ref(false)
  const driverWidth = ref(62) // 驾驶视口占视口区宽度 %
  const lidarCollapsed = ref(false)
  const bottomHeight = ref(220) // px
  const bottomCollapsed = ref(false)
  const bottomTab = ref<BottomTab>('run')
  const tool = ref<WorkstationTool>('select')

  // ---- P07：命令/历史机制（Undo/Redo；编辑只改前端工作草稿） ----
  /** 命令栈实例（非响应式对象；变化通过 historyVersion 触发 UI 刷新）。 */
  const commandStack = new CommandStack()
  const historyVersion = ref(0)
  commandStack.onChange(() => {
    historyVersion.value += 1
  })
  const canUndo = computed(() => {
    void historyVersion.value
    return commandStack.canUndo
  })
  const canRedo = computed(() => {
    void historyVersion.value
    return commandStack.canRedo
  })
  const historyEntries = computed(() => {
    void historyVersion.value
    return commandStack.history
  })
  const droppedHistoryCount = computed(() => {
    void historyVersion.value
    return commandStack.droppedCount
  })

  /** 执行一条编辑命令：入栈 + 同步草稿位姿到视口 + 标脏。 */
  function runEditCommand(cmd: Parameters<CommandStack['execute']>[0]): void {
    commandStack.execute(cmd)
    syncDraftPosesToView()
    markDirty()
  }

  function undo(): boolean {
    const before = commandStack.undoCount
    const ok = commandStack.undo()
    if (ok) {
      syncDraftPosesToView()
      markDirty()
    }
    return ok && commandStack.undoCount !== before
  }

  function redo(): boolean {
    const before = commandStack.undoCount
    const ok = commandStack.redo()
    if (ok) {
      syncDraftPosesToView()
      markDirty()
    }
    return ok && commandStack.undoCount !== before
  }

  /** 历史面板点击回退/重做到“前 index 条已执行”的状态。 */
  function jumpToHistory(index: number): number {
    const before = commandStack.undoCount
    const reached = commandStack.jumpTo(index)
    if (reached !== before) {
      syncDraftPosesToView()
      markDirty()
    }
    return reached
  }

  // ---- P07：草稿位姿覆盖层（移动/旋转编辑；见 A56） ----
  /** 实体 id → 草稿位姿（快照空间；实时运行不受影响，保存落盘是 P12）。 */
  const draftPoses = ref<Map<string, DraftPose>>(new Map())

  /** 实体当前有效位姿（草稿优先，否则实时位姿；无状态时 null）。 */
  function getDraftPose(entityId: string): DraftPose | null {
    const draft = draftPoses.value.get(entityId)
    if (draft) return { ...draft }
    const sim = useSimulationStore()
    const st = sim.state
    if (!st) return null
    if (entityId === 'ego') {
      return { x: st.ego.x, y: st.ego.y, yawDeg: (st.ego.yaw * 180) / Math.PI }
    }
    const npc = st.npcs.find((n) => n.id === entityId)
    if (npc) return { x: npc.x, y: npc.y, yawDeg: (npc.yaw * 180) / Math.PI }
    // P09：草稿参与者（pose 即草稿实体 pose）；实时参与者（yaw 已是度，
    // 后端 Participant.to_dict 的 yaw 为度，与 NPC 的弧度不同，见 A69）。
    const draftP = draftAddedParticipants.value.get(entityId)
    if (draftP) {
      return { x: draftP.pose.x, y: draftP.pose.y, yawDeg: draftP.pose.yaw ?? 0 }
    }
    const part = st.participants?.find((p) => p.id === entityId)
    if (!part) return null
    return { x: part.x, y: part.y, yawDeg: part.yaw }
  }

  /** 把草稿位姿覆盖层同步到驾驶视口（编辑预览；A56）。 */
  function syncDraftPosesToView(): void {
    const sim = useSimulationStore()
    const view = sim.driverView
    if (!view) return
    view.clearDraftPoses()
    for (const [id, pose] of draftPoses.value) view.setDraftPose(id, pose)
  }

  /**
   * 移动实体到指定位姿（一条 MoveCommand；拖拽结束或程序调用时用）。
   * 超出场景边界（±100 m，见 A55）拒绝并返回 false；位姿未变不入栈。
   */
  function executeMove(entityId: string, to: DraftPose): boolean {
    if (!isWithinBounds(to.x, to.y)) return false
    const from = getDraftPose(entityId)
    if (!from) return false
    const changed =
      Math.abs(to.x - from.x) > 1e-6 ||
      Math.abs(to.y - from.y) > 1e-6 ||
      Math.abs((to.yawDeg ?? from.yawDeg ?? 0) - (from.yawDeg ?? 0)) > 1e-6
    if (!changed) return true
    const hadDraft = draftPoses.value.has(entityId)
    const before = draftPoses.value
    const after = new Map(draftPoses.value)
    after.set(entityId, { ...to })
    const label = `移动 ${entityId === 'ego' ? '自车' : entityId} 到 (${to.x.toFixed(1)}, ${to.y.toFixed(1)})`
    runEditCommand(
      createCommand(
        label,
        'move',
        () => {
          draftPoses.value = new Map(after)
        },
        () => {
          if (hadDraft) {
            const restored = new Map(before)
            restored.set(entityId, from)
            draftPoses.value = restored
          } else {
            const restored = new Map(before)
            restored.delete(entityId)
            draftPoses.value = restored
          }
        },
      ),
    )
    return true
  }

  /**
   * 旋转实体到指定偏航角（一条 RotateCommand；偏航角单位度）。
   * 只改朝向、不改位置；角度未变不入栈。
   */
  function executeRotate(entityId: string, toYawDeg: number): boolean {
    const from = getDraftPose(entityId)
    if (!from) return false
    if (Math.abs(toYawDeg - (from.yawDeg ?? 0)) < 1e-6) return true
    const hadDraft = draftPoses.value.has(entityId)
    const before = draftPoses.value
    const after = new Map(draftPoses.value)
    after.set(entityId, { ...from, yawDeg: toYawDeg })
    runEditCommand(
      createCommand(
        `旋转 ${entityId === 'ego' ? '自车' : entityId} 到 ${toYawDeg.toFixed(0)}°`,
        'rotate',
        () => {
          draftPoses.value = new Map(after)
        },
        () => {
          if (hadDraft) {
            const restored = new Map(before)
            restored.set(entityId, from)
            draftPoses.value = restored
          } else {
            const restored = new Map(before)
            restored.delete(entityId)
            draftPoses.value = restored
          }
        },
      ),
    )
    return true
  }

  /**
   * Gizmo 拖拽结束提交（DriverView 回调）。
   * to 为 null 表示取消：out-of-bounds = 超出边界（已回滚预览），其余 = 未移动。
   */
  function commitGizmoDrag(
    entityId: string,
    from: DraftPose,
    to: DraftPose | null,
    reason?: 'out-of-bounds',
  ): { ok: boolean; reason?: 'out-of-bounds' | 'unchanged' | 'no-pose' } {
    if (to === null) {
      return { ok: false, reason: reason === 'out-of-bounds' ? 'out-of-bounds' : 'unchanged' }
    }
    const positionChanged =
      Math.abs(to.x - from.x) > 1e-6 || Math.abs(to.y - from.y) > 1e-6
    const yawChanged = Math.abs((to.yawDeg ?? 0) - (from.yawDeg ?? 0)) > 1e-6
    if (!positionChanged && !yawChanged) return { ok: false, reason: 'unchanged' }
    if (positionChanged) {
      const ok = executeMove(entityId, to)
      return ok ? { ok: true } : { ok: false, reason: 'out-of-bounds' }
    }
    const ok = executeRotate(entityId, to.yawDeg ?? from.yawDeg ?? 0)
    return ok ? { ok: true } : { ok: false, reason: 'no-pose' }
  }

  // ---- P07：测量工具（纯查看，不进 Undo 栈、不标脏，见 A58） ----
  const measurePoints = ref<Array<{ x: number; y: number }>>([])
  const measureDistance = computed<number | null>(() => {
    const pts = measurePoints.value
    if (pts.length < 2) return null
    return measureDistanceM(pts[0], pts[1])
  })
  const measureText = computed(() => {
    const pts = measurePoints.value
    if (pts.length === 0) return '测量：点击地面选择起点'
    if (pts.length === 1) return '测量：已选起点，点击地面选择终点'
    return `测量：${(measureDistance.value ?? 0).toFixed(2)} m（点击重新测量，Esc 退出）`
  })

  /** 加测量点（已有两点时重新开始）；同步到视口画标记。 */
  function addMeasurePoint(pt: { x: number; y: number }): void {
    const pts = measurePoints.value.length >= 2 ? [pt] : [...measurePoints.value, pt]
    measurePoints.value = pts
    const sim = useSimulationStore()
    sim.driverView?.setMeasurePoints(pts)
  }

  function clearMeasure(): void {
    measurePoints.value = []
    const sim = useSimulationStore()
    sim.driverView?.setMeasurePoints([])
  }

  /** 切换编辑工具；离开测量时清除测量点（Esc 也走这里）。 */
  function setTool(next: WorkstationTool): void {
    if (tool.value === next) return
    if (tool.value === 'measure') clearMeasure()
    tool.value = next
    const sim = useSimulationStore()
    sim.driverView?.setTool(next)
  }

  // ---- 场景与保存 ----
  const sceneName = ref('Urban Intersection')
  const sceneVersion = ref('v1')
  const mapId = ref('Town03')
  const dirty = ref(false)
  const savedScenarioId = ref<string | null>(null)
  // P13：最近一次加载/保存的快照环境（归一化为引擎键名，roadFriction → friction；
  // clockTime/lighting 不进引擎，见 A74）。加载不改运行中引擎环境（A86），
  // 与引擎环境不同时属性面板显示“快照环境待生效”提示。
  type SnapshotEnv = {
    weather: string; friction: number; timeOfDay: string; rain: number;
    fog: number; snow: number; roadState: string;
  }
  const loadedSnapshotEnv = ref<SnapshotEnv | null>(null)
  function normalizeSnapshotEnv(env: {
    weather?: string; roadFriction?: number; timeOfDay?: string;
    rain?: number; fog?: number; snow?: number; roadState?: string;
  } | null | undefined): SnapshotEnv | null {
    if (!env) return null
    return {
      weather: env.weather ?? 'clear',
      friction: env.roadFriction ?? 0.8,
      timeOfDay: env.timeOfDay ?? 'day',
      rain: env.rain ?? 0,
      fog: env.fog ?? 0,
      snow: env.snow ?? 0,
      roadState: env.roadState ?? 'dry',
    }
  }
  /** 快照环境与运行中引擎环境不同 → 待下次 Run 启动时应用（A86）。 */
  const snapshotEnvPending = computed(() => {
    const snap = loadedSnapshotEnv.value
    if (!snap) return false
    const sim = useSimulationStore()
    const env = sim.env
    // CARLA 只认天气（A77），其余键不参与比较。
    const keys: (keyof SnapshotEnv)[] = sim.isCarla
      ? ['weather']
      : ['weather', 'friction', 'timeOfDay', 'rain', 'fog', 'snow', 'roadState']
    return keys.some((k) => env[k] !== snap[k])
  })
  const saving = ref(false)
  const saveError = ref('')
  /** P12：最近一次保存/导入校验的字段级问题列表（顶栏对话框展示用）。 */
  const validationIssues = ref<ValidationIssue[]>([])
  const showExitDialog = ref(false)

  // ---- 对象树选择/显隐/锁定 ----
  const selectedNodeId = ref<string | null>('ego')
  /** P06：多选集合（节点 id）；selectedNodeId 始终是主选（最后点击/锚点），属性面板与视口高亮跟随主选。 */
  const selectedNodeIds = ref<Set<string>>(new Set(['ego']))
  /** P06：Shift 范围选择的锚点（最后一次单击的节点 id）。 */
  const multiAnchorId = ref<string | null>('ego')
  /**
   * P06 工作草稿覆盖层（只改前端草稿，不碰实时运行状态与后端；保存落盘是 P12）。
   * - draftNames：节点 id → 显示名（重命名；实体模型无 name 字段，见 A50）。
   * - draftDeletedIds：已删除的节点 id（草稿操作，运行中的仿真不受影响）。
   * - draftOrder：父节点 id → 排好序的子节点 id 列表（拖拽排序/换父）。
   * - draftSensorMounts：传感器节点 id → 挂载目标实体 id（'ego' | NPC id）。
   */
  const draftNames = ref<Map<string, string>>(new Map())
  const draftDeletedIds = ref<Set<string>>(new Set())
  const draftOrder = ref<Map<string, string[]>>(new Map())
  const draftSensorMounts = ref<Map<string, string>>(new Map())
  /** 传给 buildObjectTree 的草稿覆盖层（每次重建都重新应用）。 */
  const treeDraft = computed<ObjectTreeDraft>(() => ({
    names: draftNames.value,
    deletedIds: draftDeletedIds.value,
    order: draftOrder.value,
    sensorMounts: draftSensorMounts.value,
  }))
  const selectedEntityId = computed(() => {
    if (selectedNodeId.value === 'ego') return 'ego'
    if (selectedNodeId.value?.startsWith('npc-')) return selectedNodeId.value.slice(4)
    // P09：行人/自行车节点 id 为 ped-<id> / bike-<id>；草稿参与者 id
    // 即节点 id（draft-ped-N / draft-bike-N，与草稿车辆同模式）。
    if (selectedNodeId.value?.startsWith('ped-')) return selectedNodeId.value.slice(4)
    if (selectedNodeId.value?.startsWith('bike-')) return selectedNodeId.value.slice(5)
    if (selectedNodeId.value?.startsWith('draft-ped-')) return selectedNodeId.value
    if (selectedNodeId.value?.startsWith('draft-bike-')) return selectedNodeId.value
    return null
  })
  const hiddenNpcIds = ref<Set<string>>(new Set())
  const lockedIds = ref<Set<string>>(new Set())

  function markDirty() {
    dirty.value = true
  }
  function setSceneName(name: string) {
    sceneName.value = name
    markDirty()
  }

  /** 设置主选（属性面板与视口高亮跟随主选；不改动多选集合）。 */
  function setPrimarySelection(id: string | null) {
    selectedNodeId.value = id
    applySelectionToViews()
  }

  /** 单选：集合只剩该节点，锚点同步。 */
  function selectNodeById(id: string | null) {
    selectedNodeIds.value = id ? new Set([id]) : new Set()
    multiAnchorId.value = id
    setPrimarySelection(id)
  }

  /** 选中树节点，并把选中实体同步到两个视口（高亮环/标记）。 */
  function selectNode(node: ObjectTreeNode | null) {
    selectNodeById(node ? String(node.id) : null)
  }

  /**
   * P06：Ctrl/Shift 多选（树内为主；视口高亮跟随主选——P04 的
   * setSelectedEntity 只接受单个实体，多选高亮以树内为准，见 A52）。
   * - Ctrl/Cmd：切换该节点是否在集合中；
   * - Shift：以锚点为起点框选 flatIds 中的连续范围；
   * - 无修饰键：单选。
   */
  function toggleNodeSelection(
    nodeId: string,
    modifiers: { ctrl: boolean; shift: boolean },
    flatIds: readonly string[],
  ) {
    const current = new Set(selectedNodeIds.value)
    if (modifiers.shift && multiAnchorId.value && flatIds.includes(multiAnchorId.value) && flatIds.includes(nodeId)) {
      const a = flatIds.indexOf(multiAnchorId.value)
      const b = flatIds.indexOf(nodeId)
      const [lo, hi] = a <= b ? [a, b] : [b, a]
      for (const id of flatIds.slice(lo, hi + 1)) current.add(id)
      selectedNodeIds.value = current
      setPrimarySelection(nodeId)
      return
    }
    if (modifiers.ctrl) {
      if (current.has(nodeId)) current.delete(nodeId)
      else current.add(nodeId)
      selectedNodeIds.value = current
      multiAnchorId.value = nodeId
      setPrimarySelection(current.size > 0 ? nodeId : null)
      return
    }
    selectNodeById(nodeId)
  }

  /**
   * P04：按实体 id 选中（'ego' | NPC id | null），供视口 Raycaster 点选调用。
   * 与 selectNode 共用同一选择状态，不另建一套。
   * P09：行人/自行车 id（'ped-*' / 'bike-*'）映射到 ped- / bike- 节点。
   */
  function selectEntity(entityId: string | null) {
    if (entityId === 'ego') {
      selectNode({ id: 'ego', label: '', kind: 'ego' })
    } else if (entityId?.startsWith('ped-')) {
      selectNode({ id: `ped-${entityId}`, label: '', kind: 'pedestrian', entityId })
    } else if (entityId?.startsWith('bike-')) {
      selectNode({ id: `bike-${entityId}`, label: '', kind: 'bicycle', entityId })
    } else if (entityId) {
      selectNode({ id: `npc-${entityId}`, label: '', kind: 'npc', entityId })
    } else {
      selectNode(null)
    }
  }
  function applySelectionToViews() {
    const sim = useSimulationStore()
    const node = selectedNodeId.value === 'ego'
      ? { id: 'ego', label: '', kind: 'ego' as const }
      : selectedNodeId.value?.startsWith('npc-')
        ? { id: selectedNodeId.value, label: '', kind: 'npc' as const, entityId: selectedNodeId.value.slice(4) }
        : selectedNodeId.value?.startsWith('ped-')
          ? { id: selectedNodeId.value, label: '', kind: 'pedestrian' as const, entityId: selectedNodeId.value.slice(4) }
          : selectedNodeId.value?.startsWith('bike-')
            ? { id: selectedNodeId.value, label: '', kind: 'bicycle' as const, entityId: selectedNodeId.value.slice(5) }
            : null // 草稿参与者不在实时视口中渲染，高亮为空，只同步轨迹预览
    const entityId = entityIdOfNode(node)
    sim.driverView?.setSelectedEntity(entityId)
    sim.lidarView?.setSelectedEntity(entityId)
    // P09：选中参与者时把它的有效轨迹画成预览折线；非参与者清除预览。
    syncParticipantPreview()
    // P11：选中变化时刷新挂载标记的高亮。
    refreshSensorMountMarkers()
  }
  /** 视图注册完成后调用一次，把当前选择与显隐状态同步到新实例。 */
  function syncViews() {
    applySelectionToViews()
    const sim = useSimulationStore()
    for (const id of hiddenNpcIds.value) {
      sim.driverView?.setNpcVisible(id, false)
      sim.lidarView?.setNpcVisible(id, false)
    }
    // P09：注册 Run 参与者提供方（草稿参与者随下次 Run 启动生效）。
    // syncViews 在 Workstation.vue 挂载时先于 sim.startRuntime() 调用，
    // 所以首个 boot() 就能带上草稿参与者。
    sim.setRunParticipantsProvider(() => draftParticipantsForRun())
    // P13：注册 Run 场景绑定提供方（已保存场景 id；未保存走默认场景）。
    sim.setRunScenarioProvider(() =>
      savedScenarioId.value ? { scenarioId: savedScenarioId.value } : {},
    )
  }

  /** 显隐开关（已锁定的节点不可隐藏）；返回是否生效。 */
  function toggleNpcVisibility(npcId: string): boolean {
    if (lockedIds.value.has(npcId)) return false
    const next = new Set(hiddenNpcIds.value)
    const visible = next.has(npcId)
    if (visible) next.delete(npcId)
    else next.add(npcId)
    hiddenNpcIds.value = next
    const sim = useSimulationStore()
    sim.driverView?.setNpcVisible(npcId, visible)
    sim.lidarView?.setNpcVisible(npcId, visible)
    return true
  }
  function toggleLock(id: string) {
    const next = new Set(lockedIds.value)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    lockedIds.value = next
  }

  // ---- P06 草稿操作（重命名/删除/排序/换挂/批量；只改前端草稿） ----

  /** 当前场景编辑态（快照捕获用，与 saveScene 的构造一致）。 */
  function getSceneEditState(): SceneEditState {
    const sim = useSimulationStore()
    return {
      name: sceneName.value,
      mapId: mapId.value,
      environment: { ...sim.env },
      traffic: { npcCount: sim.npcCount, seed: sim.seed, timeScale: sim.timeScale },
    }
  }

  /**
   * 重命名（调用方须先用 validateEntityName + siblingNames 校验）。
   * 名字只写进草稿覆盖层（实体模型无 name 字段，见 A50）；失败返回 false。
   */
  function applyRename(nodeId: string, name: string): boolean {
    const trimmed = name.trim()
    if (trimmed.length === 0) return false
    // P07：重命名进命令栈（可撤销）；名字仍只写草稿覆盖层（A50）。
    const before = draftNames.value
    const after = new Map(draftNames.value)
    after.set(nodeId, trimmed)
    runEditCommand(
      createCommand(
        `重命名为“${trimmed}”`,
        'rename',
        () => {
          draftNames.value = new Map(after)
        },
        () => {
          draftNames.value = before
        },
      ),
    )
    return true
  }

  /**
   * 删除节点（确认→删关联→更新选中→标脏）。targets 中不可删的会被排除；
   * 关联对象从实时快照捕获中计算（挂载在该实体上的传感器、仅被它引用
   * 的路线、引用它的事件）。删除只改草稿覆盖层：运行中的仿真不受影响，
   * 保存落盘是 P12。confirmFn 可注入（测试用），默认走统一 Confirm 服务。
   */
  async function deleteNodes(
    targets: ObjectTreeNode[],
    nextSelectedId: string | null,
    confirmFn: (opts: ConfirmOptions) => Promise<boolean> = confirmDialog,
  ): Promise<boolean> {
    const deletable = targets.filter((t) => canDeleteNode(t, lockedIds.value).ok)
    if (deletable.length === 0) return false
    const sim = useSimulationStore()
    const snapshot = captureSnapshot(getSceneEditState(), sim.state)
    const associated = new Set<string>()
    for (const t of deletable) {
      const sid = snapshotEntityIdOfNode(t)
      if (sid) {
        for (const a of collectAssociatedIds(snapshot, sid)) associated.add(a)
      }
    }
    const names = deletable.map((t) => baseLabelOf(t)).join('、')
    const message =
      `将删除以下 ${deletable.length} 个对象（仅修改工作草稿，保存后生效；运行中的仿真不受影响）：${names}` +
      (associated.size > 0
        ? `。将一并删除关联对象：${[...associated].join('、')}。`
        : '。无关联对象。')
    const ok = await confirmFn({
      title: '确认删除？',
      message,
      confirmText: '确认删除',
      type: 'warning',
    })
    if (!ok) return false
    // P07：删除进命令栈（可撤销）：删除集 + 换挂清理 + 选中迁移都可还原。
    const beforeDeleted = draftDeletedIds.value
    const beforeMounts = draftSensorMounts.value
    const beforeSelected = selectedNodeId.value
    const beforeSelectedIds = selectedNodeIds.value
    const afterDeleted = new Set(beforeDeleted)
    for (const t of deletable) afterDeleted.add(String(t.id))
    // 删掉的实体上挂着的传感器换挂失效：清掉指向已删实体的换挂记录（回落到原挂载）。
    const deletedEntityIdSet = new Set(deletable.map((t) => t.entityId ?? String(t.id)))
    const afterMounts = new Map(beforeMounts)
    for (const [k, v] of afterMounts) {
      if (deletedEntityIdSet.has(v)) afterMounts.delete(k)
    }
    const selectedWasDeleted =
      selectedNodeId.value !== null && afterDeleted.has(selectedNodeId.value)
    runEditCommand(
      createCommand(
        `删除 ${deletable.length} 个对象`,
        'delete',
        () => {
          draftDeletedIds.value = new Set(afterDeleted)
          draftSensorMounts.value = new Map(afterMounts)
          if (selectedWasDeleted) selectNodeById(nextSelectedId)
        },
        () => {
          draftDeletedIds.value = beforeDeleted
          draftSensorMounts.value = beforeMounts
          selectedNodeIds.value = new Set(beforeSelectedIds)
          setPrimarySelection(beforeSelected)
        },
      ),
    )
    return true
  }

  /** 同级排序结果写入草稿（orderedChildIds 为排好序的子节点 id 列表；P07 进命令栈）。 */
  function reorderSiblings(parentId: string, orderedChildIds: string[]) {
    const before = draftOrder.value
    const after = new Map(draftOrder.value)
    after.set(parentId, [...orderedChildIds])
    runEditCommand(
      createCommand(
        '调整同级顺序',
        'reorder',
        () => {
          draftOrder.value = new Map(after)
        },
        () => {
          draftOrder.value = before
        },
      ),
    )
  }

  /** 传感器换挂：sensorNodeId（如 'sensor-lidar'）挂到 mountEntityId（'ego' | NPC id；P07 进命令栈）。 */
  function remountSensor(sensorNodeId: string, mountEntityId: string) {
    const before = draftSensorMounts.value
    const after = new Map(draftSensorMounts.value)
    after.set(sensorNodeId, mountEntityId)
    runEditCommand(
      createCommand(
        `传感器换挂到 ${mountEntityId === 'ego' ? '自车' : mountEntityId}`,
        'remount',
        () => {
          draftSensorMounts.value = new Map(after)
        },
        () => {
          draftSensorMounts.value = before
        },
      ),
    )
    // P11：换挂改挂载位置，视口标记同步。
    refreshSensorMountMarkers()
  }

  // ---- P11：传感器编辑草稿（挂载/参数/标定；只改前端草稿） ----

  /** 传感器参数/标定编辑草稿（按快照传感器 id）。 */
  const draftSensorEdits = ref<Map<string, SensorDraftEdit>>(new Map())
  /** 草稿新增的传感器（未进默认套件；对象树暂不显示，P12 保存时进快照）。 */
  const draftAddedSensors = ref<Map<string, SensorEntity>>(new Map())
  let sensorSeq = 0

  /**
   * 有效传感器套件：默认套件 + 换挂/参数草稿 − 已删 + 草稿新增（见 A81）。
   * 换挂（draftSensorMounts）按树节点 id 'sensor-<type>' 对应默认套件；
   * 草稿新增传感器的挂载直接存在实体上。
   */
  function sensorSuite(): SensorEntity[] {
    const sim = useSimulationStore()
    const base = captureSnapshot(getSceneEditState(), sim.state).sensors ?? []
    const deletedTypes = new Set(
      [...draftDeletedIds.value]
        .filter((id) => id.startsWith('sensor-'))
        .map((id) => id.slice(7)),
    )
    const out: SensorEntity[] = []
    for (const s of base) {
      if (deletedTypes.has(s.type)) continue
      const mount = draftSensorMounts.value.get(`sensor-${s.type}`)
      const edit = draftSensorEdits.value.get(s.id)
      out.push({
        ...s,
        ...(mount !== undefined ? { mountEntityId: mount } : {}),
        ...(edit ?? {}),
        position: { ...(s.position ?? { x: 0, y: 0, z: 0 }), ...(edit?.position ?? {}) },
        rotation: { ...(s.rotation ?? {}), ...(edit?.rotation ?? {}) },
        calibration: { ...(s.calibration ?? {}), ...(edit?.calibration ?? {}) },
      })
    }
    for (const s of draftAddedSensors.value.values()) out.push(s)
    return out
  }

  /** 传感器的有效编辑视图（草稿叠加在默认套件上；找不到返回 null）。 */
  function sensorEditFor(sensorId: string): SensorEntity | null {
    return sensorSuite().find((s) => s.id === sensorId) ?? null
  }

  /** 按树节点 id 找传感器实体（'sensor-<type>' → 默认套件；草稿节点 id 即实体 id）。 */
  function sensorEntityForNode(nodeId: string): SensorEntity | null {
    if (nodeId.startsWith('draft-sensor-')) return sensorEditFor(nodeId)
    if (nodeId.startsWith('sensor-')) {
      const type = nodeId.slice(7)
      return sensorSuite().find((s) => s.type === type) ?? null
    }
    return null
  }

  /**
   * 应用传感器编辑（一条命令，可撤销；校验失败返回 { ok: false, error }，
   * 不入栈、不改草稿）。校验对“合并后”的完整实体做（见 A81）。
   */
  function applySensorEdit(
    sensorId: string,
    patch: SensorDraftEdit,
    label: string,
  ): { ok: boolean; error?: string } {
    const sim = useSimulationStore()
    const current = sensorEditFor(sensorId)
    if (!current) return { ok: false, error: '找不到该传感器' }
    const known = new Set<string>(['ego', 'scene'])
    for (const n of sim.state?.npcs ?? []) known.add(n.id)
    for (const p of sim.state?.participants ?? []) known.add(p.id)
    const issues = validateSensorPatch(current, patch, known)
    if (issues.length > 0) return { ok: false, error: issues[0].message }
    if (draftAddedSensors.value.has(sensorId)) {
      const before = draftAddedSensors.value
      const merged: SensorEntity = {
        ...current,
        ...patch,
        position: { ...(current.position ?? { x: 0, y: 0, z: 0 }), ...(patch.position ?? {}) },
        rotation: { ...(current.rotation ?? {}), ...(patch.rotation ?? {}) },
        calibration: { ...(current.calibration ?? {}), ...(patch.calibration ?? {}) },
      }
      const after = new Map(before)
      after.set(sensorId, merged)
      runEditCommand(
        createCommand(
          label,
          'sensor-edit',
          () => { draftAddedSensors.value = new Map(after) },
          () => { draftAddedSensors.value = before },
        ),
      )
    } else {
      const before = draftSensorEdits.value
      const merged: SensorDraftEdit = {
        ...(before.get(sensorId) ?? {}),
        ...patch,
        position: { ...((before.get(sensorId)?.position) ?? {}), ...(patch.position ?? {}) },
        rotation: { ...((before.get(sensorId)?.rotation) ?? {}), ...(patch.rotation ?? {}) },
        calibration: { ...((before.get(sensorId)?.calibration) ?? {}), ...(patch.calibration ?? {}) },
      }
      const after = new Map(before)
      after.set(sensorId, merged)
      runEditCommand(
        createCommand(
          label,
          'sensor-edit',
          () => { draftSensorEdits.value = new Map(after) },
          () => { draftSensorEdits.value = before },
        ),
      )
    }
    markDirty()
    refreshSensorMountMarkers()
    return { ok: true }
  }

  /** 添加草稿传感器（一条命令，可撤销；返回新建实体）。 */
  function addDraftSensor(type: SensorEntity['type']): SensorEntity {
    sensorSeq += 1
    const sensor = createDraftSensor(type, sensorSeq)
    const before = draftAddedSensors.value
    const after = new Map(before)
    after.set(sensor.id, sensor)
    runEditCommand(
      createCommand(
        `添加${SENSOR_TYPE_LABELS[type]}传感器`,
        'sensor-add',
        () => { draftAddedSensors.value = new Map(after) },
        () => { draftAddedSensors.value = before },
      ),
    )
    markDirty()
    refreshSensorMountMarkers()
    return sensor
  }

  /** 删除草稿传感器（仅草稿新增的可删；一条命令，可撤销）。 */
  function removeDraftSensor(sensorId: string): boolean {
    if (!draftAddedSensors.value.has(sensorId)) return false
    const before = draftAddedSensors.value
    const after = new Map(before)
    after.delete(sensorId)
    runEditCommand(
      createCommand(
        '删除草稿传感器',
        'sensor-delete',
        () => { draftAddedSensors.value = new Map(after) },
        () => { draftAddedSensors.value = before },
      ),
    )
    markDirty()
    refreshSensorMountMarkers()
    return true
  }

  /**
   * P11：把有效套件的挂载位置推给驾驶视口画标记（视口只画，store 是数据源）。
   * 视口未注册（driverView 为 null）时静默跳过；注册后由面板 watch 补推一次。
   */
  function refreshSensorMountMarkers(): void {
    const sim = useSimulationStore()
    const view = sim.driverView
    if (!view) return
    view.setSensorMountMarkers(
      sensorSuite().map((s) => ({
        mountEntityId: s.mountEntityId,
        position: { x: s.position?.x ?? 0, y: s.position?.y ?? 0, z: s.position?.z ?? 0 },
        color: SENSOR_TYPE_COLORS[s.type] ?? 0x94a3b8,
        selected: selectedNodeId.value
          === (draftAddedSensors.value.has(s.id) ? s.id : `sensor-${s.type}`),
      })),
    )
  }

  // ---- P08：车辆编辑草稿（模型/行为/路线/动力学；只改前端草稿） ----

  /** 车辆编辑草稿（按实体 id；自车 'ego'、NPC id、草稿车辆 id）。 */
  const draftVehicleEdits = ref<Map<string, VehicleDraftEdit>>(new Map())
  /** 草稿添加的交通车辆（未进实时运行；对象树暂不显示，见 A64）。 */
  const draftAddedVehicles = ref<Map<string, ParticipantEntity>>(new Map())
  let draftVehicleSeq = 0

  /** 草稿车辆（按 id；找不到返回 null）。 */
  function getDraftVehicle(id: string): ParticipantEntity | null {
    return draftAddedVehicles.value.get(id) ?? null
  }

  /** 实时运行上报的动力学模型（后端快照带 dynamicsModel；未上报时默认 kinematic，见 A63）。 */
  function liveDynamicsModel(): DynamicsModelRef {
    const sim = useSimulationStore()
    const raw = sim.state as unknown as { dynamicsModel?: unknown } | null
    return raw?.dynamicsModel === 'bicycle' ? 'bicycle' : 'kinematic'
  }

  /**
   * 车辆的有效编辑视图（草稿叠加在实时/默认值上，供属性面板显示）。
   * - 模型：草稿 > 自车按引擎（Demo Ferrari 488 / CARLA Tesla Model 3）> NPC 的 type；
   * - 行为：草稿 > 'cruise'（实时运行不跟踪单车行为）；
   * - 路线：草稿 > null；
   * - 动力学：仅自车（默认值 + 草稿合并）；NPC 返回 null（NPC 用运动学跟驰，见 A65）。
   * 找不到实体时返回 null。
   */
  function vehicleEditFor(entityId: string): {
    model: string
    behavior: string
    routeId: string | null
    dynamics: DynamicsParams | null
    dynamicsModel: DynamicsModelRef
    isDraft: boolean
  } | null {
    const sim = useSimulationStore()
    const edit = draftVehicleEdits.value.get(entityId)
    const isDraft = draftAddedVehicles.value.has(entityId)
    if (entityId === 'ego') {
      if (!sim.state) return null
      const dynamics: DynamicsParams = {
        ...DYNAMICS_DEFAULTS,
        dynamicsModel: liveDynamicsModel(),
        ...(edit?.dynamics ?? {}),
      }
      return {
        model: edit?.model ?? (sim.isCarla ? 'tesla-model3' : 'ferrari-488'),
        behavior: edit?.behavior ?? 'cruise',
        routeId: edit?.routeId ?? null,
        dynamics,
        dynamicsModel: edit?.dynamics?.dynamicsModel ?? liveDynamicsModel(),
        isDraft: false,
      }
    }
    const draft = draftAddedVehicles.value.get(entityId)
    const npc = sim.state?.npcs.find((n) => n.id === entityId)
    if (!draft && !npc) return null
    return {
      model: edit?.model ?? draft?.model ?? npc?.type ?? '',
      behavior: edit?.behavior ?? draft?.behavior ?? 'cruise',
      routeId: edit?.routeId ?? draft?.routeId ?? null,
      dynamics: null,
      dynamicsModel: liveDynamicsModel(),
      isDraft,
    }
  }

  /**
   * 应用车辆编辑（一条命令，可撤销；校验失败返回 { ok: false, error }，
   * 不入栈、不改草稿）。动力学只对自车有效（NPC 传 dynamics 直接拒绝）。
   */
  function applyVehicleEdit(
    entityId: string,
    patch: VehicleDraftEdit,
    label: string,
  ): { ok: boolean; error?: string } {
    const sim = useSimulationStore()
    const isEgo = entityId === 'ego'
    const isDraft = draftAddedVehicles.value.has(entityId)
    const npc = sim.state?.npcs.find((n) => n.id === entityId)
    if (!isEgo && !isDraft && !npc) return { ok: false, error: '找不到该车辆' }
    const role = isEgo ? 'ego' : 'traffic'
    if (patch.model !== undefined) {
      const err = validateVehicleModel(patch.model, role, sim.isCarla)
      if (err) return { ok: false, error: err }
    }
    if (patch.behavior !== undefined) {
      const err = validateVehicleBehavior(patch.behavior)
      if (err) return { ok: false, error: err }
    }
    if (patch.routeId !== undefined && patch.routeId !== null && patch.routeId !== 'route-demo') {
      return { ok: false, error: `未知路线 ${patch.routeId}` }
    }
    // 先算出合并后的动力学草稿（undefined 表示“取消覆盖、恢复默认值”，须删键，
    // 不能让 undefined 覆盖 DYNAMICS_DEFAULTS）；校验与入栈都用它。
    const before = draftVehicleEdits.value
    let mergedDynamics: DynamicsParams | undefined
    if (patch.dynamics !== undefined) {
      mergedDynamics = { ...(before.get(entityId)?.dynamics ?? {}) }
      for (const [k, val] of Object.entries(patch.dynamics)) {
        if (val === undefined) delete (mergedDynamics as Record<string, unknown>)[k]
        else (mergedDynamics as Record<string, unknown>)[k] = val
      }
    } else {
      mergedDynamics = before.get(entityId)?.dynamics
    }
    if (patch.dynamics !== undefined) {
      if (!isEgo) return { ok: false, error: 'NPC 使用运动学跟驰模型，动力学参数不适用' }
      // 校验须对“合并后”的完整参数做（默认值 + 合并草稿），否则只改 lf/lr
      // 时看不到轴距，交叉规则（lf+lr = 轴距）会漏网。
      const candidate: DynamicsParams = { ...DYNAMICS_DEFAULTS, ...mergedDynamics }
      const issues = validateDynamicsParams(candidate, 'dynamics')
      if (issues.length > 0) return { ok: false, error: issues[0].message }
    }
    const merged: VehicleDraftEdit = {
      ...(before.get(entityId) ?? {}),
      ...patch,
      dynamics: mergedDynamics,
    }
    const after = new Map(before)
    after.set(entityId, merged)
    runEditCommand(
      createCommand(
        label,
        'vehicle-edit',
        () => {
          draftVehicleEdits.value = new Map(after)
        },
        () => {
          draftVehicleEdits.value = before
        },
      ),
    )
    return { ok: true }
  }

  /**
   * P10：应用环境编辑（一条命令，可撤销；校验失败返回 { ok: false, error }，
   * 不入栈、不改环境）。与车辆编辑不同：环境编辑实时下发到引擎——
   * execute/undo 经 dispatch 下发（dispatch 即 sim.setEnv 的包装，
   * 由面板传入；store 不直接持有下发逻辑）。乐观更新：本地环境先改，
   * 下发失败由 dispatch 方 toast 提示，命令仍留在历史里（见 A78）。
   * 派生规则（A74）：补丁含 clockTime 时 timeOfDay 由时刻派生；含
   * lighting 时由光照派生；补丁自带 timeOfDay 时以它为准（最后一次
   * 编辑获胜）。
   */
  function applyEnvironmentEdit(
    patch: Partial<EnvironmentDraft>,
    dispatch: (patch: Partial<EnvironmentDraft>) => Promise<void>,
    label: string,
  ): { ok: boolean; error?: string } {
    const issues = validateEnvironmentPatch(patch)
    if (issues.length > 0) return { ok: false, error: issues[0].message }
    const sim = useSimulationStore()
    const before: EnvironmentDraft = { ...sim.env }
    // 派生 timeOfDay（补丁未自带时，且本次确实改了 lighting/clockTime）。
    const effective: Partial<EnvironmentDraft> = { ...patch }
    if (effective.timeOfDay === undefined
      && (effective.lighting !== undefined || effective.clockTime !== undefined)) {
      // 注意：clockTime: null 是“清空”，不得用 ?? 回退到旧值（否则清空无效）。
      const clockForDerive = effective.clockTime !== undefined ? effective.clockTime : before.clockTime
      const lightingForDerive = effective.lighting !== undefined ? effective.lighting : before.lighting
      const derived = deriveTimeOfDay({ lighting: lightingForDerive, clockTime: clockForDerive })
      if (derived !== null) effective.timeOfDay = derived
    }
    runEditCommand(
      createCommand(
        label,
        'environment-edit',
        () => {
          void dispatch(effective)
        },
        () => {
          void dispatch({ ...before })
        },
      ),
    )
    return { ok: true }
  }

  /**
   * 添加草稿交通车辆（一条命令，可撤销；只改前端草稿，不碰实时运行）。
   * 自车只能有一个——已有自车时 role 不可为 'ego'（本面板只提供 traffic，
   * 此处再守一道）。成功返回新 id 并选中它。
   */
  function addDraftVehicle(
    model: string,
  ): { ok: boolean; id?: string; error?: string } {
    const sim = useSimulationStore()
    const err = validateVehicleModel(model, 'traffic', sim.isCarla)
    if (err) return { ok: false, error: err }
    draftVehicleSeq += 1
    const id = `draft-npc-${draftVehicleSeq}`
    const vehicle = createDraftVehicle(id, model)
    const before = draftAddedVehicles.value
    const after = new Map(before)
    after.set(id, vehicle)
    const beforeSelected = selectedNodeId.value
    runEditCommand(
      createCommand(
        `添加车辆 ${model}`,
        'vehicle-add',
        () => {
          draftAddedVehicles.value = new Map(after)
          selectNodeById(id)
        },
        () => {
          draftAddedVehicles.value = before
          setPrimarySelection(beforeSelected)
        },
      ),
    )
    return { ok: true, id }
  }

  /** 删除草稿车辆（一条命令，可撤销；面板先走确认）。 */
  function removeDraftVehicle(id: string): boolean {
    if (!draftAddedVehicles.value.has(id)) return false
    const before = draftAddedVehicles.value
    const after = new Map(before)
    after.delete(id)
    const beforeSelected = selectedNodeId.value
    runEditCommand(
      createCommand(
        '删除草稿车辆',
        'vehicle-delete',
        () => {
          draftAddedVehicles.value = new Map(after)
          if (selectedNodeId.value === id) selectNodeById('cat-npc')
        },
        () => {
          draftAddedVehicles.value = before
          setPrimarySelection(beforeSelected)
        },
      ),
    )
    return true
  }

  /**
   * 改草稿车辆位姿（一条命令，可撤销；X/Y 须在场景边界内，见 A55）。
   * 实时车辆的位姿改动走 P07 executeMove，不走这里。
   */
  function updateDraftVehiclePose(
    id: string,
    pose: { x: number; y: number; yawDeg?: number },
  ): { ok: boolean; error?: string } {
    const current = draftAddedVehicles.value.get(id)
    if (!current) return { ok: false, error: '找不到该车辆' }
    if (!isWithinBounds(pose.x, pose.y)) {
      return { ok: false, error: `位置超出场景边界 ±${SCENE_BOUND_M} m` }
    }
    if (pose.yawDeg !== undefined && (pose.yawDeg < -180 || pose.yawDeg > 180)) {
      return { ok: false, error: '偏航角须在 -180° 到 180° 之间' }
    }
    const before = draftAddedVehicles.value
    const after = new Map(before)
    after.set(id, {
      ...current,
      pose: { x: pose.x, y: pose.y, z: 0, yaw: pose.yawDeg ?? current.pose.yaw ?? 0 },
    })
    runEditCommand(
      createCommand(
        `移动草稿车辆到 (${pose.x.toFixed(1)}, ${pose.y.toFixed(1)})`,
        'move',
        () => {
          draftAddedVehicles.value = new Map(after)
        },
        () => {
          draftAddedVehicles.value = before
        },
      ),
    )
    return { ok: true }
  }

  // ---- P09：交通参与者编辑草稿（行人/自行车；只改前端草稿） ----

  /** 参与者编辑草稿（按实体 id；实时行人/自行车 id、草稿参与者 id）。 */
  const draftParticipantEdits = ref<Map<string, ParticipantDraftEdit>>(new Map())
  /** 草稿添加的行人/自行车（未进实时运行；对象树暂不显示，见 A64）。 */
  const draftAddedParticipants = ref<Map<string, ParticipantEntity>>(new Map())
  let draftParticipantSeq = 0
  /**
   * P09：上次随 Run 启动发送的参与者配置（按 id）。
   * 实时快照不带轨迹/触发条件（RunState.participants 只有实时状态），
   * 编辑实时参与者后重建 Run 配置时，以上次发送的配置为基底；未在本
   * 会话发送过的参与者（他处启动的 Run）基底为空轨迹 + 立即启动，
   * 见 A70——避免重建出不完整触发条件导致后端 400。
   */
  const lastRunParticipantConfigs = ref<Map<string, ParticipantEntity>>(new Map())

  /** 草稿参与者（按 id；找不到返回 null）。 */
  function getDraftParticipant(id: string): ParticipantEntity | null {
    return draftAddedParticipants.value.get(id) ?? null
  }

  /**
   * 参与者的有效编辑视图（草稿叠加在实时/默认值上，供属性面板显示）。
   * - 模型/行为/速度/触发/轨迹/循环：草稿 > 实时状态 > 默认配置；
   * - 找不到实体时返回 null；车辆 kind 不是参与者，返回 null。
   */
  function participantEditFor(entityId: string): {
    kind: 'pedestrian' | 'cyclist'
    model: string
    behavior: string
    speedMps: number
    trigger: Record<string, unknown>
    trajectory: Vec3[]
    loop: boolean
    isDraft: boolean
  } | null {
    const sim = useSimulationStore()
    const edit = draftParticipantEdits.value.get(entityId)
    const isDraft = draftAddedParticipants.value.has(entityId)
    const draft = draftAddedParticipants.value.get(entityId)
    const live = sim.state?.participants?.find((p) => p.id === entityId)
    if (!draft && !live) return null
    const kind = (draft?.kind ?? live?.kind) as 'pedestrian' | 'cyclist' | undefined
    if (kind !== 'pedestrian' && kind !== 'cyclist') return null
    // 实时参与者的轨迹/触发/循环取自上次发送的配置（见上）；无记录时
    // 轨迹为空（静止）、触发为立即启动——不编造未知的轨迹细节。
    const remembered = lastRunParticipantConfigs.value.get(entityId)
    const defaults = draft
      ? { speedMps: draft.speedMps ?? 0, behavior: draft.behavior ?? 'cruise', trajectory: draft.trajectory ?? [], trigger: draft.trigger ?? { type: 'none' }, loop: draft.loop ?? false }
      : remembered
        ? { speedMps: remembered.speedMps ?? live?.speed ?? 0, behavior: remembered.behavior ?? live?.behavior ?? 'cruise', trajectory: remembered.trajectory ?? [], trigger: remembered.trigger ?? { type: 'none' }, loop: remembered.loop ?? false }
        : { speedMps: live?.speed ?? 0, behavior: live?.behavior ?? 'cruise', trajectory: [], trigger: { type: 'none' } as Record<string, unknown>, loop: false }
    return {
      kind,
      model: edit?.model ?? draft?.model ?? live?.model ?? '',
      behavior: edit?.behavior ?? defaults.behavior,
      speedMps: edit?.speedMps ?? defaults.speedMps,
      trigger: (edit?.trigger ?? defaults.trigger) as Record<string, unknown>,
      trajectory: edit?.trajectory ?? defaults.trajectory,
      loop: edit?.loop ?? defaults.loop,
      isDraft,
    }
  }

  /**
   * 应用参与者编辑（一条命令，可撤销；校验失败返回 { ok: false, error }，
   * 不入栈、不改草稿）。速度按种类限速（A68），触发与轨迹与后端同规则。
   */
  function applyParticipantEdit(
    entityId: string,
    patch: ParticipantDraftEdit,
    label: string,
  ): { ok: boolean; error?: string } {
    const sim = useSimulationStore()
    const view = participantEditFor(entityId)
    if (!view) return { ok: false, error: '找不到该参与者' }
    if (patch.model !== undefined) {
      const err = validateParticipantModel(patch.model, view.kind)
      if (err) return { ok: false, error: err }
    }
    if (patch.behavior !== undefined) {
      const err = validateVehicleBehavior(patch.behavior)
      if (err) return { ok: false, error: err }
    }
    if (patch.speedMps !== undefined) {
      const err = validateParticipantSpeed(view.kind, patch.speedMps)
      if (err) return { ok: false, error: err }
    }
    if (patch.trigger !== undefined) {
      const err = validateParticipantTrigger(patch.trigger)
      if (err) return { ok: false, error: err }
    }
    if (patch.trajectory !== undefined) {
      const issues = validateTrajectory(patch.trajectory, 'trajectory')
      if (issues.length > 0) return { ok: false, error: issues[0].message }
    }
    const before = draftParticipantEdits.value
    const merged: ParticipantDraftEdit = {
      ...(before.get(entityId) ?? {}),
      ...patch,
    }
    const after = new Map(before)
    after.set(entityId, merged)
    runEditCommand(
      createCommand(
        label,
        'participant-edit',
        () => {
          draftParticipantEdits.value = new Map(after)
          syncParticipantPreview()
        },
        () => {
          draftParticipantEdits.value = before
          syncParticipantPreview()
        },
      ),
    )
    return { ok: true }
  }

  /**
   * 添加草稿参与者（一条命令，可撤销；只改前端草稿，不碰实时运行）。
   * 成功返回新 id 并选中它（对象树暂不显示草稿，见 A64；属性面板显示
   * 草稿分支，轨迹预览在视口中显示）。
   */
  function addDraftParticipant(
    kind: 'pedestrian' | 'cyclist',
    model: string,
  ): { ok: boolean; id?: string; error?: string } {
    const err = validateParticipantModel(model, kind)
    if (err) return { ok: false, error: err }
    draftParticipantSeq += 1
    const prefix = kind === 'pedestrian' ? 'ped' : 'bike'
    const id = `draft-${prefix}-${draftParticipantSeq}`
    const participant = createDraftParticipant(id, kind, model)
    const before = draftAddedParticipants.value
    const after = new Map(before)
    after.set(id, participant)
    const beforeSelected = selectedNodeId.value
    runEditCommand(
      createCommand(
        `添加${kind === 'pedestrian' ? '行人' : '自行车'} ${model}`,
        'participant-add',
        () => {
          draftAddedParticipants.value = new Map(after)
          selectNodeById(id)
        },
        () => {
          draftAddedParticipants.value = before
          setPrimarySelection(beforeSelected)
        },
      ),
    )
    return { ok: true, id }
  }

  /** 删除草稿参与者（一条命令，可撤销；面板先走确认）。 */
  function removeDraftParticipant(id: string): boolean {
    if (!draftAddedParticipants.value.has(id)) return false
    const before = draftAddedParticipants.value
    const after = new Map(before)
    after.delete(id)
    const beforeSelected = selectedNodeId.value
    const catId = id.startsWith('draft-bike-') ? 'cat-bicycle' : 'cat-pedestrian'
    runEditCommand(
      createCommand(
        '删除草稿参与者',
        'participant-delete',
        () => {
          draftAddedParticipants.value = new Map(after)
          if (selectedNodeId.value === id) selectNodeById(catId)
        },
        () => {
          draftAddedParticipants.value = before
          setPrimarySelection(beforeSelected)
        },
      ),
    )
    return true
  }

  /**
   * 改草稿参与者位姿（一条命令，可撤销；X/Y 须在场景边界内，见 A55）。
   * 实时参与者的位姿改动走 P07 executeMove，不走这里。
   */
  function updateDraftParticipantPose(
    id: string,
    pose: { x: number; y: number; yawDeg?: number },
  ): { ok: boolean; error?: string } {
    const current = draftAddedParticipants.value.get(id)
    if (!current) return { ok: false, error: '找不到该参与者' }
    if (!isWithinBounds(pose.x, pose.y)) {
      return { ok: false, error: `位置超出场景边界 ±${SCENE_BOUND_M} m` }
    }
    if (pose.yawDeg !== undefined && (pose.yawDeg < -180 || pose.yawDeg > 180)) {
      return { ok: false, error: '偏航角须在 -180° 到 180° 之间' }
    }
    const before = draftAddedParticipants.value
    const after = new Map(before)
    after.set(id, {
      ...current,
      pose: { x: pose.x, y: pose.y, z: 0, yaw: pose.yawDeg ?? current.pose.yaw ?? 0 },
    })
    runEditCommand(
      createCommand(
        `移动草稿参与者到 (${pose.x.toFixed(1)}, ${pose.y.toFixed(1)})`,
        'move',
        () => {
          draftAddedParticipants.value = new Map(after)
        },
        () => {
          draftAddedParticipants.value = before
        },
      ),
    )
    return { ok: true }
  }

  /** 在参与者轨迹末尾追加一个航点（一条命令，可撤销）。 */
  function addParticipantWaypoint(
    entityId: string,
    point?: { x: number; y: number },
  ): { ok: boolean; error?: string } {
    const view = participantEditFor(entityId)
    if (!view) return { ok: false, error: '找不到该参与者' }
    const last = view.trajectory[view.trajectory.length - 1]
    const next = point ?? { x: (last?.x ?? 0) + 5, y: last?.y ?? 0 }
    const trajectory = [...view.trajectory, { x: next.x, y: next.y, z: 0 }]
    return applyParticipantEdit(entityId, { trajectory }, `添加航点 (${next.x.toFixed(1)}, ${next.y.toFixed(1)})`)
  }

  /** 删除指定航点（一条命令，可撤销；至少保留 0 个航点——空轨迹表示静止）。 */
  function removeParticipantWaypoint(
    entityId: string,
    index: number,
  ): { ok: boolean; error?: string } {
    const view = participantEditFor(entityId)
    if (!view) return { ok: false, error: '找不到该参与者' }
    if (index < 0 || index >= view.trajectory.length) return { ok: false, error: '航点不存在' }
    const trajectory = view.trajectory.filter((_, i) => i !== index)
    return applyParticipantEdit(entityId, { trajectory }, `删除航点 ${index + 1}`)
  }

  /** 上移/下移指定航点（一条命令，可撤销）。 */
  function moveParticipantWaypoint(
    entityId: string,
    index: number,
    direction: -1 | 1,
  ): { ok: boolean; error?: string } {
    const view = participantEditFor(entityId)
    if (!view) return { ok: false, error: '找不到该参与者' }
    const target = index + direction
    if (index < 0 || index >= view.trajectory.length || target < 0 || target >= view.trajectory.length) {
      return { ok: false, error: '航点无法移动' }
    }
    const trajectory = [...view.trajectory]
    const [moved] = trajectory.splice(index, 1)
    trajectory.splice(target, 0, moved)
    return applyParticipantEdit(entityId, { trajectory }, `移动航点 ${index + 1}`)
  }

  /**
   * 当前 Run 应带的参与者配置（下次 Run 启动时生效，A63 模式）：
   * 草稿新增的参与者 + 实时参与者上的草稿编辑（位姿草稿不带入——
   * draftPoses 是编辑预览，Run 配置用实体 pose/轨迹/触发）。
   * 返回全新数组；后端校验失败时 Run 启动返回 400（不静默丢弃）。
   */
  /**
   * P12：收集草稿参与者（新增 + 实时参与者的有效编辑视图；P09 的
   * draftParticipantsForRun 与保存共用。实时参与者的轨迹/触发不在
   * 快照里：用当前有效编辑视图重建配置（基底是上次发送的配置，
   * 见 participantEditFor / A70）；无基底时为空轨迹 + 立即开始，
   * 从不伪造轨迹，面板诚实显示“无轨迹”。
   */
  function collectDraftParticipants(): ParticipantEntity[] {
    const sim = useSimulationStore()
    const out: ParticipantEntity[] = []
    for (const p of draftAddedParticipants.value.values()) {
      const edit = draftParticipantEdits.value.get(p.id)
      out.push({
        ...p,
        ...(edit?.model !== undefined ? { model: edit.model } : {}),
        ...(edit?.behavior !== undefined ? { behavior: edit.behavior } : {}),
        ...(edit?.speedMps !== undefined ? { speedMps: edit.speedMps } : {}),
        ...(edit?.trigger !== undefined ? { trigger: edit.trigger } : {}),
        ...(edit?.trajectory !== undefined ? { trajectory: edit.trajectory } : {}),
        ...(edit?.loop !== undefined ? { loop: edit.loop } : {}),
      })
    }
    for (const live of sim.state?.participants ?? []) {
      // 已有草稿的参与者由上面的草稿循环覆盖（避免同一 id 出现两次）。
      if (draftAddedParticipants.value.has(live.id)) continue
      const edit = draftParticipantEdits.value.get(live.id)
      if (!edit) continue
      const view = participantEditFor(live.id)
      if (!view) continue
      const pose = getDraftPose(live.id)
      out.push({
        id: live.id,
        kind: live.kind,
        model: view.model,
        pose: { x: pose?.x ?? live.x, y: pose?.y ?? live.y, z: 0, yaw: pose?.yawDeg ?? live.yaw },
        speedMps: view.speedMps,
        behavior: view.behavior,
        trajectory: view.trajectory,
        trigger: view.trigger,
        loop: view.loop,
      })
    }
    // P12：返回 JSON 深拷贝的纯数据——草稿参与者住在 Pinia ref 里，
    // 其嵌套对象是响应式代理；captureSnapshot 的 freezeSnapshot 用
    // structuredClone，克隆不了响应式代理（DataCloneError），保存前
    // 必须先脱敏（Run 下发 JSON.stringify 本来就能处理代理，改后无影响）。
    return JSON.parse(JSON.stringify(out)) as ParticipantEntity[]
  }

  function draftParticipantsForRun(): ParticipantEntity[] {
    const out = collectDraftParticipants()
    // 记录本次发送的配置，供下次编辑实时参与者时作重建基底。
    lastRunParticipantConfigs.value = new Map(out.map((p) => [p.id, { ...p }]))
    return out
  }

  /** P12：保存用的草稿参与者（与 ForRun 同一合并规则；不记录发送配置）。 */
  function draftParticipantsForSave(): ParticipantEntity[] {
    return collectDraftParticipants()
  }

  /** 把当前选中参与者的有效轨迹同步到驾驶视口预览折线；非参与者清除预览。 */
  function syncParticipantPreview(): void {
    const sim = useSimulationStore()
    const view = sim.driverView
    if (!view) return
    const entityId = selectedEntityId.value
    const edit = entityId ? participantEditFor(entityId) : null
    if (!edit) {
      view.setTrajectoryPreview([])
      return
    }
    view.setTrajectoryPreview(edit.trajectory)
  }

  /** 批量显隐 NPC（已锁定的跳过，返回生效/跳过清单）。 */
  function batchSetNpcVisibility(
    ids: readonly string[],
    visible: boolean,
  ): { applied: string[]; skippedLocked: string[] } {
    const applied: string[] = []
    const skippedLocked: string[] = []
    const next = new Set(hiddenNpcIds.value)
    for (const id of ids) {
      if (lockedIds.value.has(id)) {
        skippedLocked.push(id)
        continue
      }
      if (visible) next.delete(id)
      else next.add(id)
      applied.push(id)
    }
    hiddenNpcIds.value = next
    const sim = useSimulationStore()
    for (const id of applied) {
      sim.driverView?.setNpcVisible(id, visible)
      sim.lidarView?.setNpcVisible(id, visible)
    }
    return { applied, skippedLocked }
  }

  /** 批量锁定/解锁。 */
  function batchSetLock(ids: readonly string[], locked: boolean) {
    const next = new Set(lockedIds.value)
    for (const id of ids) {
      if (locked) next.add(id)
      else next.delete(id)
    }
    lockedIds.value = next
  }

  /**
   * 把树节点空间的草稿覆盖层翻译成快照空间（供 P12 保存时把草稿应用到
   * 快照上，见 scene.ts applyDraftOverlays）。P06 只提供并测试，未接入保存。
   * 删除会展开到关联对象：对每个已删实体，用实时快照捕获计算其关联
   * 对象（挂载的传感器、仅被它引用的路线、引用它的事件）一并删除——
   * 树上没有对应节点的路线/事件也在此展开（见 A53）。
   */
  function toSnapshotOverlays(tree: ObjectTreeNode[]): DraftOverlays {
    const deletedEntityIds: string[] = []
    for (const id of draftDeletedIds.value) {
      const node = findTreeNode(tree, id)
      const sid = node ? snapshotEntityIdOfNode(node) : null
      if (sid) deletedEntityIds.push(sid)
    }
    const sim = useSimulationStore()
    const snapshot = captureSnapshot(getSceneEditState(), sim.state)
    const extra = new Set<string>()
    for (const sid of deletedEntityIds) {
      for (const a of collectAssociatedIds(snapshot, sid)) extra.add(a)
    }
    const allDeleted = [...new Set([...deletedEntityIds, ...extra])]
    const npcOrder = draftOrder.value.get('cat-npc') ?? []
    const trafficOrder: string[] = []
    for (const nodeId of npcOrder) {
      const node = findTreeNode(tree, nodeId)
      if (node?.entityId) trafficOrder.push(node.entityId)
    }
    const sensorMounts = new Map<string, string>()
    for (const [nodeId, mount] of draftSensorMounts.value) {
      const node = findTreeNode(tree, nodeId)
      const sid = node ? snapshotEntityIdOfNode(node) : null
      if (sid) sensorMounts.set(sid, mount)
    }
    // P12：重命名（节点 id → 快照实体 id → 显示名；无对应树节点
    // 的实体（如 IMU/GNSS/超声波传感器、障碍物）进快照后无法还原进
    // draftNames，见 P12 报告未完成项）。
    const names = new Map<string, string>()
    for (const [nodeId, name] of draftNames.value) {
      const node = findTreeNode(tree, nodeId)
      const sid = node ? snapshotEntityIdOfNode(node) : null
      if (sid) names.set(sid, name)
    }
    // P11：传感器参数/标定编辑 + 草稿新增传感器（P12 保存时进快照）。
    return {
      deletedEntityIds: allDeleted,
      trafficOrder,
      sensorMounts,
      sensorEdits: new Map(draftSensorEdits.value),
      addedSensors: [...draftAddedSensors.value.values()],
      names,
    }
  }

  /** 定位：把 LiDAR 视图平移到选中实体；找不到实体时返回 false。 */
  function locateSelected(): boolean {
    const sim = useSimulationStore()
    const st = sim.state
    if (!st) return false
    const entityId = selectedEntityId.value
    if (entityId === 'ego') {
      sim.lidarView?.focusOn(st.ego.x, st.ego.y)
      return true
    }
    const npc = st.npcs.find((n) => n.id === entityId)
    if (npc) {
      sim.lidarView?.focusOn(npc.x, npc.y)
      return true
    }
    // P09：行人/自行车（实时位姿或草稿位姿）。
    const pose = entityId ? getDraftPose(entityId) : null
    if (pose) {
      sim.lidarView?.focusOn(pose.x, pose.y)
      return true
    }
    return false
  }

  // -------------------------------------------------------------------------
  // P12 场景保存：保存/另存为/打开/版本/导入导出（总规格 §12、§15 P12）。
  // 全部失败路径都保留编辑内容与脏标记（saveError/validationIssues 说明原因）。
  // -------------------------------------------------------------------------

  /**
   * 清空全部工作草稿（打开/加载另一场景时用）。命令历史一并清空——
   * 旧场景的撤销历史对新场景无意义（CommandStack.clear 不执行 undo，
   * 须先把草稿清干净再调用）。
   */
  function clearDrafts(): void {
    draftPoses.value = new Map()
    draftNames.value = new Map()
    draftDeletedIds.value = new Set()
    draftOrder.value = new Map()
    draftSensorMounts.value = new Map()
    draftSensorEdits.value = new Map()
    draftAddedSensors.value = new Map()
    draftVehicleEdits.value = new Map()
    draftAddedVehicles.value = new Map()
    draftParticipantEdits.value = new Map()
    draftAddedParticipants.value = new Map()
    lastRunParticipantConfigs.value = new Map()
    commandStack.clear()
    selectedNodeId.value = 'ego'
    selectedNodeIds.value = new Set(['ego'])
    multiAnchorId.value = 'ego'
    validationIssues.value = []
    saveError.value = ''
  }

  /**
   * 合成待保存的快照（P12 唯一合成点）：实时捕获 + 草稿参与者 →
   * 合并全部草稿（位姿/树覆盖层/车辆编辑，见 mergeSaveDrafts）。
   * 已保存过的场景复用其 id 作 sceneId；新场景由后端在创建时定 id
   * （captureSnapshot 生成的临时 id 会被后端覆盖）。
   */
  function buildSaveSnapshot(): SceneSnapshot {
    const sim = useSimulationStore()
    const tree = buildObjectTree(
      sim.state,
      { hiddenNpcIds: hiddenNpcIds.value, lockedIds: lockedIds.value },
      { isCarla: sim.isCarla, routeSet: sim.routeSet },
      treeDraft.value,
    )
    const base = captureSnapshot(getSceneEditState(), sim.state, {
      sceneId: savedScenarioId.value ?? undefined,
      draftTraffic: draftParticipantsForSave(),
    })
    return mergeSaveDrafts(base, {
      poses: draftPoses.value,
      overlays: toSnapshotOverlays(tree),
      vehicleEdits: draftVehicleEdits.value,
      addedVehicles: [...draftAddedVehicles.value.values()],
    })
  }

  /** 快照实体 id → 树节点 id（还原重命名用；规则与 buildObjectTree 一致）。 */
  function nodeIdForSnapshotEntity(
    entity: { id: string; kind?: string },
  ): string | null {
    if (entity.id === 'ego') return 'ego'
    const sensorMatch = /^sensor-(camera|lidar|radar|gnss|imu|ultrasonic)-ego$/.exec(entity.id)
    if (sensorMatch) return `sensor-${sensorMatch[1]}`
    if (entity.kind === 'vehicle') return `npc-${entity.id}`
    if (entity.kind === 'pedestrian') return `ped-${entity.id}`
    if (entity.kind === 'cyclist') return `bike-${entity.id}`
    return null
  }

  /**
   * 把已加载的快照应用到工作站（打开/版本恢复/导入后共用）。
   * - 先做前端校验：非法快照拒绝应用，当前编辑内容不动；
   * - 再清全部草稿、同步场景名/地图/id/版本、还原重命名；
   * - 不改运行中的引擎环境（快照环境在下次 Run 启动时生效，见 A86）。
   */
  function applyLoadedSnapshot(
    snapshot: SceneSnapshot,
    detail: { id: string; name: string; version: number; map: { mapId: string } },
  ): boolean {
    const issues = validateSnapshot(snapshot)
    if (issues.length > 0) {
      validationIssues.value = issues
      saveError.value = `场景快照校验失败（共 ${issues.length} 项），当前编辑内容未动`
      return false
    }
    clearDrafts()
    sceneName.value = detail.name
    mapId.value = detail.map.mapId
    savedScenarioId.value = detail.id
    sceneVersion.value = `v${detail.version}`
    dirty.value = false
    // P13：记下快照环境（不改运行中引擎环境，A86）；与引擎环境不同时
    // 属性面板显示“快照环境待生效”提示。
    loadedSnapshotEnv.value = normalizeSnapshotEnv(snapshot.environment)
    // 还原重命名（有对应树节点的实体；IMU/GNSS/超声波传感器与障碍物
    // 无树节点，进快照后无法还原进 draftNames，见 P12 报告未完成项）。
    const names = new Map<string, string>()
    const collect = (entity: { id: string; kind?: string; name?: string | null }) => {
      if (!entity.name) return
      const nodeId = nodeIdForSnapshotEntity(entity)
      if (nodeId) names.set(nodeId, entity.name)
    }
    collect(snapshot.egoVehicle)
    for (const p of snapshot.traffic ?? []) collect(p)
    for (const s of snapshot.sensors ?? []) collect(s)
    for (const o of snapshot.obstacles ?? []) collect(o)
    draftNames.value = names
    return true
  }

  /** 保存当前场景到后端（新场景创建 / 已保存场景覆盖工作草稿）；失败返回 false 并保留编辑内容与脏位。 */
  async function saveScene(): Promise<boolean> {
    const sim = useSimulationStore()
    saving.value = true
    saveError.value = ''
    validationIssues.value = []
    try {
      const snapshot = buildSaveSnapshot()
      const issues = validateSnapshot(snapshot)
      if (issues.length > 0) {
        validationIssues.value = issues
        saveError.value = `校验失败（共 ${issues.length} 项），未保存，编辑内容已保留`
        return false
      }
      const saved = await saveSceneService(
        getSceneEditState(),
        sim.isCarla ? 'CARLA' : 'DEMO',
        savedScenarioId.value,
        snapshot,
      )
      savedScenarioId.value = saved.id
      sceneVersion.value = `v${saved.version}`
      dirty.value = false
      // P13：保存的快照环境即当前环境，待生效提示随之消失。
      loadedSnapshotEnv.value = normalizeSnapshotEnv(snapshot.environment)
      return true
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  /** 另存为新场景（新 id、新名称、版本 v1）；原场景不受影响。 */
  async function saveSceneAs(name: string): Promise<boolean> {
    const trimmed = name.trim()
    if (trimmed.length === 0) {
      saveError.value = '场景名称不能为空'
      return false
    }
    const sim = useSimulationStore()
    saving.value = true
    saveError.value = ''
    validationIssues.value = []
    try {
      const snapshot = buildSaveSnapshot()
      const issues = validateSnapshot(snapshot)
      if (issues.length > 0) {
        validationIssues.value = issues
        saveError.value = `校验失败（共 ${issues.length} 项），未保存，编辑内容已保留`
        return false
      }
      const saved = await saveSceneService(
        { ...getSceneEditState(), name: trimmed },
        sim.isCarla ? 'CARLA' : 'DEMO',
        null,
        snapshot,
      )
      savedScenarioId.value = saved.id
      sceneName.value = trimmed
      sceneVersion.value = `v${saved.version}`
      dirty.value = false
      // P13：保存的快照环境即当前环境，待生效提示随之消失。
      loadedSnapshotEnv.value = normalizeSnapshotEnv(snapshot.environment)
      return true
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  /** 打开/加载指定场景（失败保留当前编辑内容并报错）。 */
  async function loadScenario(id: string): Promise<boolean> {
    saving.value = true
    saveError.value = ''
    validationIssues.value = []
    try {
      const detail = await api.getScenario(id)
      return applyLoadedSnapshot(detail.snapshot, detail)
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  /** 从版本恢复为工作草稿（调用方须先确认；版本本身不可变，只读快照写回草稿）。 */
  async function restoreVersion(versionId: string): Promise<boolean> {
    if (!savedScenarioId.value) {
      saveError.value = '当前未打开已保存的场景，无法恢复版本'
      return false
    }
    saving.value = true
    saveError.value = ''
    validationIssues.value = []
    try {
      const version = await api.getScenarioVersion(savedScenarioId.value, versionId)
      const detail = await api.getScenario(savedScenarioId.value)
      const restored = applyLoadedSnapshot(version.snapshot, detail)
      // 恢复即改动：工作草稿现在等于该版本快照、与已保存的工作草稿
      // 不同，须标脏（否则用户直接退出会丢掉这次恢复）。
      if (restored) dirty.value = true
      return restored
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  /** 导出当前场景为 JSON 文件（下载；无已保存场景时先保存一次）。 */
  async function exportCurrentScenario(): Promise<boolean> {
    if (!savedScenarioId.value) {
      const ok = await saveScene()
      if (!ok) return false
    }
    saving.value = true
    saveError.value = ''
    try {
      await api.exportScenario(savedScenarioId.value as string)
      return true
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  /**
   * 导入 JSON 文件（校验后创建新场景并打开）。导入的是外部文件，
   * 不信任：先解析、再前端校验、再由后端校验；任一步失败都拒绝，
   * 不破坏当前场景。
   */
  async function importScenarioFile(file: File): Promise<boolean> {
    saving.value = true
    saveError.value = ''
    validationIssues.value = []
    try {
      const text = await file.text()
      let parsed: unknown
      try {
        parsed = JSON.parse(text)
      } catch {
        saveError.value = '导入文件不是合法 JSON'
        return false
      }
      // 导出文件形态 {"scenario": {...}, "versions": [...]} 或裸场景形态。
      const body = (parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)
        && 'scenario' in (parsed as Record<string, unknown>)
        && typeof (parsed as Record<string, unknown>).scenario === 'object')
        ? (parsed as Record<string, unknown>).scenario as Record<string, unknown>
        : parsed
      if (body === null || typeof body !== 'object' || Array.isArray(body)) {
        saveError.value = '导入文件不是场景对象'
        return false
      }
      const snapshot = (body as Record<string, unknown>).snapshot
      if (snapshot !== undefined) {
        const issues = validateSnapshot(snapshot)
        if (issues.length > 0) {
          validationIssues.value = issues
          saveError.value = `导入文件校验失败（共 ${issues.length} 项），未导入`
          return false
        }
      }
      const imported = await api.importScenario(body as Record<string, unknown>)
      return applyLoadedSnapshot(imported.snapshot, imported)
    } catch (e) {
      saveError.value = e instanceof Error ? e.message : String(e)
      return false
    } finally {
      saving.value = false
    }
  }

  return {
    treeWidth,
    propsWidth,
    treeCollapsed,
    propsCollapsed,
    driverWidth,
    lidarCollapsed,
    bottomHeight,
    bottomCollapsed,
    bottomTab,
    tool,
    // P07 编辑器
    setTool,
    canUndo,
    canRedo,
    historyEntries,
    droppedHistoryCount,
    undo,
    redo,
    jumpToHistory,
    draftPoses,
    getDraftPose,
    executeMove,
    executeRotate,
    commitGizmoDrag,
    syncDraftPosesToView,
    measurePoints,
    measureDistance,
    measureText,
    addMeasurePoint,
    clearMeasure,
    sceneName,
    sceneVersion,
    mapId,
    dirty,
    savedScenarioId,
    // P13：快照环境待生效（加载/保存时更新）。
    loadedSnapshotEnv,
    snapshotEnvPending,
    saving,
    saveError,
    validationIssues,
    showExitDialog,
    selectedNodeId,
    selectedEntityId,
    selectedNodeIds,
    multiAnchorId,
    draftNames,
    draftDeletedIds,
    draftOrder,
    draftSensorMounts,
    treeDraft,
    hiddenNpcIds,
    lockedIds,
    markDirty,
    setSceneName,
    selectNode,
    selectNodeById,
    setPrimarySelection,
    toggleNodeSelection,
    selectEntity,
    applyRename,
    deleteNodes,
    reorderSiblings,
    remountSensor,
    // P11 传感器编辑
    draftSensorEdits,
    draftAddedSensors,
    sensorSuite,
    sensorEditFor,
    sensorEntityForNode,
    applySensorEdit,
    addDraftSensor,
    removeDraftSensor,
    refreshSensorMountMarkers,
    // P08 车辆编辑
    draftVehicleEdits,
    draftAddedVehicles,
    getDraftVehicle,
    vehicleEditFor,
    applyVehicleEdit,
    applyEnvironmentEdit,
    addDraftVehicle,
    removeDraftVehicle,
    updateDraftVehiclePose,
    // P09 交通参与者编辑
    draftParticipantEdits,
    draftAddedParticipants,
    getDraftParticipant,
    participantEditFor,
    applyParticipantEdit,
    addDraftParticipant,
    removeDraftParticipant,
    updateDraftParticipantPose,
    addParticipantWaypoint,
    removeParticipantWaypoint,
    moveParticipantWaypoint,
    draftParticipantsForRun,
    syncParticipantPreview,
    batchSetNpcVisibility,
    batchSetLock,
    toSnapshotOverlays,
    getSceneEditState,
    applySelectionToViews,
    syncViews,
    toggleNpcVisibility,
    toggleLock,
    locateSelected,
    saveScene,
    // P12 场景保存
    clearDrafts,
    buildSaveSnapshot,
    draftParticipantsForSave,
    saveSceneAs,
    loadScenario,
    restoreVersion,
    exportCurrentScenario,
    importScenarioFile,
  }
})
