/**
 * src/modules/simulation/models/replay.ts — P15 回放：纯函数与线上传输类型。
 *
 * 不含任何 Pinia/Vue 状态，可单测；播放器状态在 simulation store 中。
 * 回放帧是引擎 snapshot 的修剪版（见后端 _frame_from_snapshot），
 * 这里把它还原为 RunState 交给 driverView/lidarView 渲染——回放不驱动
 * 实时引擎、不改引擎状态。
 */
import type { EgoState, NpcState, ParticipantState, RunState } from '../contracts/index'
import type { CurvePoint } from './types'
import type { BodyVelocityAngle } from './bodyVelocity'
import type { TrafficCleanup, TrafficCoverage, TrafficFrame, TrafficPreparation } from './trafficPlan'
import type { SensorFaultCoverage, SensorFaultReceipt } from './sensorFaultEvidence'

/** 回放缺失帧段：时间轴上标灰、“该段无记录”，绝不插值编造。 */
export interface ReplayGap {
  fromFrameId: number
  toFrameId: number
  fromSimTime: number | null
  toSimTime: number | null
}

/** 回放事件（沿用 P14 事件表；CARLA 事件无 id/frame，只有 seq/time）。 */
export interface ReplayEvent {
  id?: string
  seq?: number
  time: number
  frame?: number
  type: string
  message: string
  source?: 'carla-collision-sensor'
  simulationTime?: number
  sensorId?: number
  otherActorId?: number
  otherActorType?: string
  normalImpulse?: { x: number; y: number; z: number }
}

/** 一帧回放记录：引擎 snapshot 的修剪版。 */
export interface ReplayFrame {
  frameId: number
  simTime: number
  ego: EgoState
  npcs: NpcState[]
  participants: ParticipantState[]
  trafficLight: { phase: string; timeInPhase: number }
  collisions: number
  nearMisses: number
  environment: RunState['environment']
}

/** 回放列表摘要（GET /api/v1/replays 的条目，不含 frames/events）。 */
export interface ReplaySummary {
  runId: string
  recordId: string | null
  scenarioId: string | null
  scenarioName: string | null
  version: string | null
  engine: string
  terminalState: string
  terminalReason: string | null
  sampleRateHz: number
  frameCount: number
  durationSec: number | null
  truncated: boolean
  gapCount: number
  createdAt: string
  recording?: CarlaRunRecording | null
}

/** 完整回放记录（GET /api/v1/replays/{runId} 的一页）。 */
export interface ReplayRecord extends ReplaySummary {
  gaps: ReplayGap[]
  events: ReplayEvent[]
  frames: ReplayFrame[]
  fromFrame: number
  toFrame: number
  totalFrames: number
}

export interface CarlaRunRecording {
  trafficCoverage?: TrafficCoverage
  trafficPreparation?: TrafficPreparation
  trafficCleanup?: TrafficCleanup
  trafficPlanHash?: string
  schemaVersion: 'aw-hil.carla-run-frame/1'
  source: 'carla-gateway'
  scenarioVersionId: string | null
  algorithmVersionId: string | null
  observedFrames: number
  expectedFrames: number
  missingEgoFrames: number
  rawSensors: boolean
  rawSensorArchive?: {
    schemaVersion: 'aw-hil.carla-raw-sensors/1'
    status: 'complete' | 'partial' | 'failed'
    sensors: { kind: 'camera' | 'lidar' | 'radar'; sampleCount: number
      droppedCount: number; missingCount: number | null }[]
  } | null
  rawSensorArchiveError?: string | null
  rawSensorCoverage?: 'complete' | 'partial' | 'failed' | null
  sensorAlgorithmCoverage?: {
    primingFrames: number; appliedFrames: number; safeStopFrames: number; missingFrames: number
  }
  sensorFaultCoverage?: SensorFaultCoverage
  collisionEvents: boolean
  collisionEvidence?: {
    schemaVersion: 'aw-hil.carla-collision-evidence/1'
    sensorId: number
    sampleCount: number
    droppedCount: number
    unverifiedCount: number
    coverage: 'sparse'
  }
  collisionEvidenceError?: 'invalid_summary' | 'missing_summary'
  participants: boolean
}

export interface CarlaRecordedFrame {
  schemaVersion: 'aw-hil.carla-run-frame/1'
  frame: number
  simulationTime: number
  wallStepMs: number
  ego: {
    actorId: number
    x: number; y: number; z: number
    pitch: number; yaw: number; roll: number
    vx: number; vy: number; vz: number
    ax: number; ay: number; az: number
    wx: number; wy: number; wz: number
  } | null
  control: { source: 'algorithm' | 'external'; throttle: number; steer: number; brake: number } | null
}

interface CarlaSensorAlgorithmStep {
  observation: {
    frame: number
    simulationTime: number
    sensorAlgorithm?: {
      fault?: SensorFaultReceipt
      state: 'priming' | 'applied' | 'safe-stop'
      reason?: string
      requestId?: string
      inputSensors?: { kind: 'lidar' | 'radar'; frame: number; sha256: string }[]
      plan?: { x: number; y: number; relativeTimeSec: number }[]
    }
  }
}

export interface CarlaRunReplayPage extends Omit<ReplayRecord, 'frames' | 'recording'> {
  recording: CarlaRunRecording
  bodyVelocityAngles?: BodyVelocityAngle[]
  frames: { frameId: number; simTime: number; recordedFrame: CarlaRecordedFrame; algorithmStep?: CarlaSensorAlgorithmStep; trafficFrame?: TrafficFrame }[]
}

export type ReplayPage = ReplayRecord | CarlaRunReplayPage

export function isCarlaRunReplay(page: ReplayPage): page is CarlaRunReplayPage {
  return page.recording?.schemaVersion === 'aw-hil.carla-run-frame/1'
    && page.recording.source === 'carla-gateway'
}

/** 回放倍速档位（任务书规定）。 */
export const REPLAY_SPEEDS = [0.25, 0.5, 1, 2, 4] as const
export type ReplaySpeed = (typeof REPLAY_SPEEDS)[number]

/** 回放每页帧数（与后端 REPLAY_PAGE_SIZE 一致）。 */
export const REPLAY_PAGE_SIZE = 500

/**
 * 把一帧回放记录还原为 RunState（与 P14 实时快照同一形状），
 * 供 driverView/lidarView 直接渲染。控制模式/限速/紧急态是实时
 * 运行才有的概念，回放固定为默认值，且不写入 store 的控制字段。
 */
export function replayFrameToRunState(frame: ReplayFrame, runId: string): RunState {
  return {
    runId,
    status: 'replay',
    frameId: frame.frameId,
    simulationTime: frame.simTime,
    timeScale: 1,
    ego: frame.ego,
    npcs: frame.npcs,
    participants: frame.participants,
    trafficLight: frame.trafficLight,
    ttc: null,
    nearestNpcDistance: null,
    collisions: frame.collisions,
    nearMisses: frame.nearMisses,
    events: [],
    environment: frame.environment,
    controlMode: 'Autonomous',
    velocityLimit: 50,
    emergency: false,
    algorithm: { name: 'Replay', status: 'stopped' },
    sensors: { camera: '未记录', lidar: '未记录', radar: '未记录' },
  }
}

/** 回放曲线采样：frames[0..endIndex] 的遥测（与 P14 实时曲线同一形状）。 */
export function replayCurvePoints(frames: ReplayFrame[], endIndex: number): CurvePoint[] {
  if (frames.length === 0 || endIndex < 0) return []
  const end = Math.min(endIndex, frames.length - 1)
  const points: CurvePoint[] = []
  for (let i = 0; i <= end; i++) {
    const f = frames[i]
    points.push({ t: f.simTime, speed: f.ego.speed, steer: f.ego.steer, accel: f.ego.accel })
  }
  return points
}

/** 按仿真时间二分查找最近帧下标（事件定位用；空数组返回 -1）。 */
export function findFrameIndexForTime(frames: ReplayFrame[], time: number): number {
  if (frames.length === 0) return -1
  let lo = 0
  let hi = frames.length - 1
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (frames[mid].simTime <= time) lo = mid
    else hi = mid - 1
  }
  // lo 是 simTime <= time 的最后一帧；与下一帧比较取更近者。
  if (lo + 1 < frames.length) {
    const a = Math.abs(frames[lo].simTime - time)
    const b = Math.abs(frames[lo + 1].simTime - time)
    if (b < a) return lo + 1
  }
  return lo
}

/** 按 frameId 查找帧下标（Demo 事件带 frame；找不到返回 -1）。 */
export function findFrameIndexForFrameId(frames: ReplayFrame[], frameId: number): number {
  return frames.findIndex((f) => f.frameId === frameId)
}

/** 回放总时长（最后一帧 simTime；无帧为 0）。 */
export function replayDurationSec(frames: ReplayFrame[]): number {
  return frames.length > 0 ? frames[frames.length - 1].simTime : 0
}
