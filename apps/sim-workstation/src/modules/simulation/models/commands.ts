/**
 * src/modules/simulation/models/commands.ts — P07 命令/历史机制。
 *
 * 纯 TypeScript，不依赖 Vue/Pinia/Three.js，便于单元测试。
 * 命令是“操作 + 逆操作”的闭包对：execute() 做，undo() 撤销，redo = 再次 execute()。
 * 命令栈只记操作本身，不记业务状态快照——撤销靠逆操作恢复，栈上限 100 条。
 *
 * 编辑态归属：命令作用于工作站 store 的前端工作草稿（P05 SceneSnapshot
 * 工作草稿 + P06 草稿覆盖层），不碰实时运行状态与后端；保存落盘是 P12。
 */
export type EditorTool = 'select' | 'move' | 'rotate' | 'measure'

/** 草稿位姿（快照空间：x 东、y 北、偏航角单位度，从 +X 逆时针为正，见 A47）。 */
export interface DraftPose {
  x: number
  y: number
  /** 偏航角（度）。未给时表示只改位置、不改朝向。 */
  yawDeg?: number
}

/** 场景编辑边界（我方提议，见 A55）：已建城市 240×240 m，编辑区取 ±100 m。 */
export const SCENE_BOUND_M = 100
/** 旋转吸附步长（度）；按住 Alt 取消吸附。 */
export const ROTATE_SNAP_DEG = 15
/** 命令栈上限（条）；超限丢弃最旧命令（不可恢复，见 A59）。 */
export const COMMAND_STACK_LIMIT = 100

let commandSeq = 0
function nextCommandId(): string {
  commandSeq += 1
  return `cmd-${Date.now()}-${commandSeq}`
}

export interface Command {
  id: string
  label: string
  /** 命令种类：move / rotate / rename / delete / reorder / remount / batch。 */
  kind: string
  timestamp: string
  execute(): void
  undo(): void
}

export interface HistoryEntry {
  id: string
  label: string
  kind: string
  timestamp: string
  /** done = 已执行（可撤销）；undone = 已撤销（可重做）。 */
  state: 'done' | 'undone'
}

/**
 * 命令栈：Undo 栈（past）+ Redo 栈（future）。
 * - 执行新命令：清空 Redo 栈；
 * - 撤销：past 顶弹出 → undo() → 压入 future；
 * - 重做：future 顶弹出 → execute() → 压回 past；
 * - jumpTo(n)：回退/重做到“前 n 条已执行”的状态（历史面板点击用）。
 * execute() 抛错时命令不入栈（调用方负责回滚/提示）。
 */
export class CommandStack {
  private past: Command[] = []
  private future: Command[] = []
  /** 因超限丢弃的最旧命令条数（历史面板提示用，不可恢复）。 */
  droppedCount = 0
  private listeners = new Set<() => void>()

  constructor(
    private readonly limit: number = COMMAND_STACK_LIMIT,
  ) {}

  /** 栈变化订阅（store 用它刷 canUndo/canRedo 与历史列表）；返回取消函数。 */
  onChange(fn: () => void): () => void {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  private emit(): void {
    for (const fn of this.listeners) fn()
  }

  get canUndo(): boolean {
    return this.past.length > 0
  }

  get canRedo(): boolean {
    return this.future.length > 0
  }

  get undoCount(): number {
    return this.past.length
  }

  get redoCount(): number {
    return this.future.length
  }

  /** 历史列表（按执行顺序）：已执行在前，已撤销在后（灰显）。 */
  get history(): HistoryEntry[] {
    const done: HistoryEntry[] = this.past.map((c) => ({
      id: c.id,
      label: c.label,
      kind: c.kind,
      timestamp: c.timestamp,
      state: 'done' as const,
    }))
    const undone: HistoryEntry[] = [...this.future]
      .reverse()
      .map((c) => ({
        id: c.id,
        label: c.label,
        kind: c.kind,
        timestamp: c.timestamp,
        state: 'undone' as const,
      }))
    return [...done, ...undone]
  }

  execute(cmd: Command): void {
    cmd.execute()
    this.past.push(cmd)
    if (this.past.length > this.limit) {
      const overflow = this.past.length - this.limit
      this.past.splice(0, overflow)
      this.droppedCount += overflow
    }
    this.future = []
    this.emit()
  }

  undo(): boolean {
    const cmd = this.past.pop()
    if (!cmd) return false
    cmd.undo()
    this.future.push(cmd)
    this.emit()
    return true
  }

  redo(): boolean {
    const cmd = this.future.pop()
    if (!cmd) return false
    cmd.execute()
    this.past.push(cmd)
    this.emit()
    return true
  }

  /**
   * 回退/重做到“前 index 条已执行”的状态（0 = 全部撤销，history.length = 全部重做）。
   * index 越界时夹取到合法范围；返回实际达到的已执行条数。
   */
  jumpTo(index: number): number {
    const total = this.past.length + this.future.length
    const target = Math.min(total, Math.max(0, Math.floor(index)))
    while (this.past.length > target) {
      if (!this.undo()) break
    }
    while (this.past.length < target) {
      if (!this.redo()) break
    }
    return this.past.length
  }

  /**
   * P12：清空全部历史（打开/加载另一场景时用——旧场景的撤销历史
   * 对新场景无意义）。不执行任何 undo：调用方须先把草稿状态清干净。
   */
  clear(): void {
    this.past = []
    this.future = []
    this.droppedCount = 0
    this.emit()
  }
}

/** 新建命令（id/timestamp 自动生成；调用方只给 label/kind 与 do/undo）。 */
export function createCommand(
  label: string,
  kind: string,
  execute: () => void,
  undo: () => void,
): Command {
  return {
    id: nextCommandId(),
    label,
    kind,
    timestamp: new Date().toISOString(),
    execute,
    undo,
  }
}

/** 批量命令（多命令合并为一条，如多选移动；undo 按逆序执行）。 */
export function createCompositeCommand(
  label: string,
  commands: Command[],
): Command {
  return {
    id: nextCommandId(),
    label,
    kind: 'batch',
    timestamp: new Date().toISOString(),
    execute(): void {
      for (const c of commands) c.execute()
    },
    undo(): void {
      for (let i = commands.length - 1; i >= 0; i--) commands[i].undo()
    },
  }
}

/** 角度吸附：free 时原样返回，否则按 snap（默认 15°）取整（-0 归一化为 0）。 */
export function snapAngleDeg(angleDeg: number, snap: number = ROTATE_SNAP_DEG, free = false): number {
  if (free) return angleDeg
  const snapped = Math.round(angleDeg / snap) * snap
  return snapped === 0 ? 0 : snapped
}

/** 两点平面距离（米）。 */
export function measureDistanceM(
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  return Math.hypot(b.x - a.x, b.y - a.y)
}

/** 位姿是否在场景编辑边界内（±bound 米，边界本身允许）。 */
export function isWithinBounds(
  x: number,
  y: number,
  bound: number = SCENE_BOUND_M,
): boolean {
  return Number.isFinite(x) && Number.isFinite(y) && Math.abs(x) <= bound && Math.abs(y) <= bound
}

/** 把位姿夹取到场景编辑边界内（返回新对象，不改原值）。 */
export function clampToBounds(
  x: number,
  y: number,
  bound: number = SCENE_BOUND_M,
): { x: number; y: number } {
  return {
    x: Math.min(bound, Math.max(-bound, x)),
    y: Math.min(bound, Math.max(-bound, y)),
  }
}
