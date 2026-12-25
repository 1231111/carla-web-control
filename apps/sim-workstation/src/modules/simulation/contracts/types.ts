import type { ExecutionTarget, RunSimulationSnapshot, ExecutionPreflight } from '../../tasks/contracts/types'
import type { ParticipantEntity } from '../models/scene'
import type { BodyVelocityAngle } from '../models/bodyVelocity'
import type { TrafficCleanup, TrafficCoverage, TrafficFrame, TrafficPreparation } from '../models/trafficPlan'
import type { SensorFaultCoverage, SensorFaultReceipt } from '../models/sensorFaultEvidence'
import type { CanonicalDynamicsBinding, DynamicsBinding, DynamicsEvidenceInput, DynamicsReport, MassReceipts } from '../../resource-library/nativeMass'

export interface EngineRunInfo { state?: string | null; [k: string]: unknown }

export type RunStateName =
  | 'CREATED' | 'VALIDATING' | 'INITIALIZING' | 'READY' | 'RUNNING'
  | 'PAUSED' | 'COMPLETED' | 'STOPPING' | 'STOPPED' | 'FAILED'

export interface RunStateTransition { state: RunStateName; reason: string; at: string }

export interface RunTimelinePage {
  runId: string; mode: 'single-ai' | 'multi-vut'; total: number; offset: number
  frames: { frame: number; step: number; simulationTime: number; events: string[]; alerts: string[]; objectSha256: string }[]
}

export type AlgorithmArchiveMode = 'strict' | 'realtime-wal'

export interface AlgorithmWalStatus {
  accepted: number; synced: number; pending: number; peakPending: number; capacity: number;
  syncBatches: number; failed: boolean; published: boolean;
}

export interface RunRecord {
  gatewayError?: { code: string; reason: string; requestId: string | null; fence: number | null; nextAction: string }
  emergencyStopPreparation?: Record<string, unknown>
  brakeLoop?: { state: string; completedSteps: number; maxSteps: number; finishedAt: number | null; lastError?: string | null }
  brakeProgress?: { phase: string; reason?: string | null; speedMps?: number; distanceM?: number }
  repositoryError?: string
  trafficCoverage?: TrafficCoverage
  bodyVelocityAngle?: BodyVelocityAngle
  sensorFaultCoverage?: SensorFaultCoverage
  id: string; runId: string | null; state: RunStateName; stateReason: string;
  executionTarget?: ExecutionTarget | null; targetOrigin?: 'explicit' | 'legacy';
  algorithmVersionId?: string | null; executionBinding?: ExecutionPreflight['binding'];
  taskId?: string | null; simulationSnapshot?: RunSimulationSnapshot;
  executionReady?: false;
  pendingRunId?: string; gatewayOutcomeUnknown?: boolean;
  lastBrakeDecision?: { frame: number; policy: { state: string; reason: string; consecutiveTimeouts: number };
    requested: { brake: number; reason: string } | null; local: { brake: number } | null; applied: { brake: number } };
  lastSensorAlgorithmDecision?: { state: 'priming' | 'applied' | 'safe-stop' | 'invalid-evidence';
    inputFrame: number | null; outputFrame: number; reason?: string; requestId?: string; fault?: SensorFaultReceipt };
  collisionStopRequired?: boolean;
  dynamicsEvidence?: DynamicsEvidenceInput;
  dynamicsReport?: DynamicsReport;
  dynamicsReceipts?: MassReceipts;
  gatewayExecution?: {
    recoveryOnly?: boolean
    trafficPreparation?: TrafficPreparation
    trafficFrame?: TrafficFrame
    trafficCleanup?: TrafficCleanup
    dynamicsReceipts?: MassReceipts
    dynamicsEvidence?: DynamicsEvidenceInput
    dynamicsReport?: DynamicsReport
    lease: { leaseId: string; phase: string; remainingMs?: number; [key: string]: unknown } | null;
    pending: Record<string, unknown> | null; confirmedPhase: string | null;
    lastReceipt: { status: string; code?: string | null; result?: Record<string, unknown> | null } | null;
    clock: { frame: number; simulationTime: number } | null;
    confirmedAt?: number; executionMode?: string; algorithmRuntimeConnected?: boolean;
    [key: string]: unknown;
  };
  baselineLoop?: { state?: string; status?: string; steps?: number; completedSteps?: number; lastError?: string | null; [key: string]: unknown };
  algorithmLoopMaxSteps?: number;
  algorithmLoop?: {
    state: 'running' | 'starting' | 'stopping' | 'paused' | 'stopped' | 'failed' | 'unknown' | 'cancelled' | 'reconciled-stop-required';
    completedSteps: number; maxSteps: number; stepP95Ms?: number | null; simulationDurationSec?: number;
    stepWallMs?: number[]; totalWallMs?: number; checkpointFailures?: number;
    archiveMode?: AlgorithmArchiveMode; walStepWallMs?: number[]; wal?: AlgorithmWalStatus;
    lastError?: string | null;
  };
  scenarioId: string | null; scenarioName: string | null;
  versionId: string | null; version: string | null;
  snapshotId: string | null; snapshotHash: string | null;
  engine: string; npcCount: number; seed: number; timeScale: number;
  /** P14：计划时长（仿真秒），null = 不自动完成（A94）。 */
  durationSec?: number | null;
  dynamicsModel: string; participants?: ParticipantEntity[] | null;
  sensorNote?: string | null; environmentNote?: string | null;
  precheck?: { passed: boolean; checks: { name: string; passed: boolean; detail: string }[] } | null;
  lastSnapshot?: Record<string, unknown> | null;
  history: RunStateTransition[];
  createdAt: string; updatedAt: string;
}

export interface RunCreateInput {
  taskId?: string; expectedSimulationSnapshotHash?: string;
  /** 直创 Run 正式入口：mode + 统一动力学绑定（aw-hil.dynamics-binding/1）。 */
  mode?: string;
  resourceVersions?: DynamicsBinding[];
  dynamicsBinding?: CanonicalDynamicsBinding;
  executionTarget?: ExecutionTarget; algorithmVersionId?: string;
  expectedGateway?: Record<string, unknown>;
  scenarioId?: string; versionId?: string; npcCount?: number; seed?: number;
  timeScale?: number; dynamicsModel?: string; participants?: ParticipantEntity[] | null;
  /** P14：计划时长（仿真秒），None = 不自动完成（A94）。 */
  durationSec?: number | null;
}

export interface EngineStatus {
  connected: boolean; adapter: string; engine: string; status: string;
  capabilities: string[] | Record<string, unknown>; run: EngineRunInfo | null;
  /** P13：当前 Run 记录（无 Run 时为 null）。 */
  runRecord?: RunRecord | null;
}

export interface EgoState {
  x: number; y: number; yaw: number; speed: number; steer: number;
  throttle: number; brake: number; gear: string | number; accel: number;
}

export interface NpcState {
  id: string; type: string; x: number; y: number; yaw: number; speed: number;
  length: number; width: number; color: string;
}

export interface ParticipantState {
  id: string;
  kind: 'pedestrian' | 'cyclist';
  model: string;
  x: number;
  y: number;
  /** 偏航角（度，ENU 逆时针自 +X）。 */
  yaw: number;
  speed: number;
  behavior: string;
  /** 触发条件是否已满足（开始运动）。 */
  active: boolean;
  /** 是否已到达轨迹终点（loop=false 时停止）。 */
  finished: boolean;
  waypointIndex: number;
  triggerType: string;
}

export interface SimEvent { id?: string; seq?: number; time: number; frame?: number; type: string; message: string }

export interface RunState {
  runId: string; status: string; frameId: number; simulationTime: number; timeScale: number;
  ego: EgoState;
  npcs: NpcState[];
  /** P09：实时交通参与者（行人/自行车）；旧后端/旧快照无此字段时为 undefined。 */
  participants?: ParticipantState[];
  trafficLight: { phase: string; timeInPhase: number };
  ttc: number | null; nearestNpcDistance: number | null;
  collisions: number; nearMisses: number; events: SimEvent[];
  environment: {
    weather: string; friction: number; timeOfDay: string; rain: number; fog: number;
    // P10：雪/道路状态/时刻/光照（CARLA 模式下后端不回传这些键，前端以既有值兜底，见 A77）。
    snow?: number; roadState?: string; clockTime?: string | null; lighting?: string | null;
  };
  controlMode: string; velocityLimit: number; emergency: boolean;
  algorithm: { name: string; status: string };
  sensors: { camera: string; lidar: string; radar: string };
}
