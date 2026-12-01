/**
 * src/modules/simulation/models/monitor.ts — P14 实时监控模型（纯函数，可单元测试）。
 *
 * 事件时间轴的数据源：仿真事件（碰撞/近碰/红绿灯/手动触发，来自 WS 与快照）
 * 与 Run 状态转换（P13 history）合并成一条按观测顺序排列的 feed。
 * 关键诚实性规则：
 * - 事件按 id 去重（WS 单条事件与快照里的最后 20 条会重复出现）；
 * - CARLA 事件没有 id/frame（只有 seq/type/message/time），id 由 seq 派生、
 *   frame 为 null，绝不编造；
 * - 缺失的 WS 帧只计数、不补造（见 api.ts RunWsClient）。
 */
import type { CurvePoint } from './types'
import type { RunStateTransition, SimEvent } from '../../../api'

/** 事件时间轴的一条记录：仿真事件或 Run 状态转换。 */
export interface MonitorEvent {
  /** 去重键：仿真事件用后端 id（CARLA 用 seq 派生），Run 转换用 state@at。 */
  id: string
  kind: 'sim' | 'run'
  /** 仿真时间（秒）；Run 转换没有仿真时间，为 null。 */
  time: number | null
  /** 墙钟时间（ISO）；仿真事件为 null（后端只给仿真时间）。 */
  wallAt: string | null
  /** 帧号；CARLA 事件与 Run 转换为 null。 */
  frame: number | null
  /** 事件类型：collision / near_miss / traffic_light / manual_trigger / run:<STATE> 等。 */
  type: string
  message: string
  /** 后端事件 seq（有则用于 resync 补漏与去重辅助）。 */
  seq?: number
}

/** 事件过滤分类（底部“事件”页签）。 */
export type MonitorEventFilter =
  | 'all'
  | 'collision'
  | 'near_miss'
  | 'traffic_light'
  | 'manual_trigger'
  | 'run'
  | 'other'

export const MONITOR_EVENT_FILTERS: { key: MonitorEventFilter; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'collision', label: '碰撞' },
  { key: 'near_miss', label: '近碰' },
  { key: 'traffic_light', label: '红绿灯' },
  { key: 'manual_trigger', label: '手动触发' },
  { key: 'run', label: 'Run 状态' },
  { key: 'other', label: '其他' },
]

/** 事件所属过滤分类（Run 转换归 'run'，其余按类型精确匹配，未知类型归 'other'）。 */
export function eventFilterOf(e: MonitorEvent): MonitorEventFilter {
  if (e.kind === 'run') return 'run'
  switch (e.type) {
    case 'collision': return 'collision'
    case 'near_miss': return 'near_miss'
    case 'traffic_light': return 'traffic_light'
    case 'manual_trigger': return 'manual_trigger'
    default: return 'other'
  }
}

/** 仿真事件归一化：缺 id 时用 seq 派生（CARLA），再缺则用调用方给的 fallback。 */
export function normalizeSimEvent(e: SimEvent, fallbackId: string): MonitorEvent {
  return {
    id: e.id ?? (typeof e.seq === 'number' ? `seq-${e.seq}` : fallbackId),
    kind: 'sim',
    time: typeof e.time === 'number' ? e.time : null,
    wallAt: null,
    frame: typeof e.frame === 'number' ? e.frame : null,
    type: e.type,
    message: e.message,
    seq: e.seq,
  }
}

/** Run 状态转换归一化：没有仿真时间/帧号，只有墙钟时间与原因。 */
export function normalizeRunTransition(t: RunStateTransition): MonitorEvent {
  return {
    id: `run:${t.state}@${t.at}`,
    kind: 'run',
    time: null,
    wallAt: t.at,
    frame: null,
    type: `run:${t.state}`,
    message: t.reason,
  }
}

/**
 * 合并事件 feed：按 id 去重、按观测顺序追加、超 cap 时丢最旧的。
 * 返回新数组（不改原数组）。
 */
export function mergeMonitorEvents(
  existing: MonitorEvent[],
  incoming: MonitorEvent[],
  cap = 200,
): MonitorEvent[] {
  if (incoming.length === 0) return existing
  const seen = new Set(existing.map((e) => e.id))
  const merged = [...existing]
  for (const e of incoming) {
    if (seen.has(e.id)) continue
    seen.add(e.id)
    merged.push(e)
  }
  return merged.length > cap ? merged.slice(merged.length - cap) : merged
}

/** LiDAR 量程直方图（与 P11 预览同款分桶）。 */
export function lidarHistogram(points: Array<{ range: number }>): { label: string; count: number }[] {
  const buckets = [
    { label: '0–10 m', min: 0, max: 10, count: 0 },
    { label: '10–20 m', min: 10, max: 20, count: 0 },
    { label: '20–40 m', min: 20, max: 40, count: 0 },
    { label: '40–80 m', min: 40, max: 80, count: 0 },
    { label: '80 m 以上', min: 80, max: Infinity, count: 0 },
  ]
  for (const p of points) {
    const b = buckets.find((x) => p.range >= x.min && p.range < x.max)
    if (b) b.count += 1
  }
  return buckets
}

/**
 * 找离指定仿真时间最近的曲线采样点（点击事件定位到对应帧的数据用）。
 * 返回 null 表示曲线缓存为空；delta 超过 1 s 时调用方应提示“已超出曲线缓存窗口”。
 */
export function nearestCurveSample(
  points: CurvePoint[],
  time: number,
): { point: CurvePoint; delta: number } | null {
  if (points.length === 0) return null
  let best = points[0]
  let bestDelta = Math.abs(points[0].t - time)
  for (const p of points) {
    const d = Math.abs(p.t - time)
    if (d < bestDelta) {
      best = p
      bestDelta = d
    }
  }
  return { point: best, delta: bestDelta }
}
