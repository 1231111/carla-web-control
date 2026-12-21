// AW-HIL management REST client. Native CARLA streams live in modules/live-engine.
// Base: http://localhost:8000 (proxied as /api by Vite in dev/preview).
// Envelope: { code: 0, message: "success", data: {...}, traceId: "..." }

import { ref } from 'vue'
import type {
  ParticipantEntity, SceneSnapshot, ScenarioVersion,
} from './modules/simulation/models/scene'
import type { ReplayPage, ReplayRecord, ReplaySummary } from './modules/simulation/models/replay'
import type { BodyVelocityAngle, BodyVelocitySummary } from './modules/simulation/models/bodyVelocity'
import type { TrafficCleanup, TrafficCoverage, TrafficFrame, TrafficPreparation } from './modules/simulation/models/trafficPlan'
import type { SensorFaultCoverage, SensorFaultReceipt } from './modules/simulation/models/sensorFaultEvidence'
import type { FleetPreflight, FleetReplay, FleetRun, Readiness } from './modules/cloud-control/models/fleet'
import { REPLAY_PAGE_SIZE } from './modules/simulation/models/replay'
import type {
  CanonicalDynamicsBinding, DynamicsBinding, DynamicsCapabilityMatrix,
  DynamicsEvidenceInput, DynamicsReport, MassReceipts,
} from './modules/resource-library/nativeMass'
export type {
  CanonicalDynamicsBinding, DynamicsBinding, DynamicsCapabilityMatrix, DynamicsReport,
}
import { parseRegistry, type CapabilityRegistry } from './modules/requirements/models/capabilityRegistry'

export type { ReplayRecord, ReplaySummary }

export interface Envelope<T> { code: number; message: string; data: T; traceId?: string }

export interface EngineRunInfo { state?: string | null; [k: string]: unknown }

export type CarlaVersionFamily = '0.9' | '1.0'
export interface CarlaVersionStatus {
  versions: { version: CarlaVersionFamily; installed: boolean }[]
  selectedVersion: CarlaVersionFamily
  runningVersion: string | null
  operation: {
    state: 'idle' | 'switching' | 'succeeded' | 'failed'
    targetVersion: CarlaVersionFamily | null
    message: string
  } | null
}

/** P13：Run 状态机状态（后端为唯一事实源）。 */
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

/** P13：Run 记录（绑定不可变快照；供 P14/P15 复用状态历史）。 */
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

/** P09：Demo 引擎回推的交通参与者实时状态（行人/自行车）。 */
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
/** 仿真事件（Demo 事件含 id/seq/frame；CARLA 事件只有 seq/type/message/time，id/frame 缺失见 P14）。 */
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

/** 场景（后端 /api/v1/scenarios，内存存储；完整 SceneSnapshot 模型是 P05）。 */
export interface ScenarioSummary {
  id: string; name: string; category: string; tags: string[];
  version: number; engine: string;
  map: { mapId: string };
  environment: { weather: string; roadFriction: number };
  createdAt: string; updatedAt: string;
  /** P16：§11 扩展——所属项目（null = 未分配）、项目内唯一编码、状态、引用资源。 */
  projectId?: string | null;
  code?: string;
  status?: string;
  resourceIds?: string[];
  snapshotSchemaVersion?: string;
}
export interface ScenarioCreateInput {
  name: string; category?: string; tags?: string[];
  engine?: string; map?: { mapId: string };
  environment?: { weather: string; roadFriction: number };
  snapshot?: SceneSnapshot;
  /** P16：归属项目 / 编码 / 状态 / 引用资源（创建时可选）。 */
  projectId?: string | null; code?: string; status?: string; resourceIds?: string[];
}
export type ScenarioUpdateInput = Partial<Omit<ScenarioCreateInput, 'name'>> & { name?: string }

/** P16：管理业务类型（后端 services/platform-api/app/main.py，文件 JSON 存储）。 */
export interface Project {
  id: string; code: string; name: string; description?: string;
  status: string; createdAt: string; updatedAt: string;
}
/** 项目详情：列表字段 + 关联计数（GET /api/v1/projects/{id}）。 */
export interface ProjectDetail extends Project {
  scenarioCount: number; testPlanCount: number; testTaskCount: number;
}
export interface ProjectCreateInput { code?: string; name?: string; description?: string }
export interface ProjectUpdateInput { name?: string; description?: string }


/** 业务闭环：需求 -> 用例 -> 任务 -> 缺陷 -> 整改复测 -> 验收。 */
export type RequirementStatus = 'draft' | 'approved' | 'verified' | 'rejected'
export interface RequirementRecord {
  id: string; projectId: string; code: string | null; title: string
  description: string; status: RequirementStatus; version: number
  createdAt: string; updatedAt: string
}
export type DefectSeverity = 'critical' | 'major' | 'minor'
export type DefectStatus = 'open' | 'fixing' | 'fixed' | 'retesting' | 'closed' | 'wontfix'
export interface DefectRecord {
  id: string; projectId: string; title: string; description: string
  severity: DefectSeverity; status: DefectStatus; requirementIds: string[]
  taskId: string | null; runId: string | null; owner: string | null
  remediation: string | null; retestTaskId: string | null
  retestVerdict: 'passed' | 'failed' | null; reason: string | null
  history: { status: string; at: string }[]; createdAt: string; updatedAt: string
}
export interface AcceptanceRecord {
  id: string; projectId: string; name: string; signer: string; note: string
  status: string; requirementIds: string[]; defectIds: string[]
  signedAt: string; createdAt: string; updatedAt: string
}
export interface RequirementTraceability {
  requirement: RequirementRecord
  cases: { testPlanId: string; planVersion: number; caseId: string; caseName?: string
    expected: Record<string, unknown>; checkpoints: unknown[] }[]
  tasks: { id: string; name?: string; status?: string; caseId?: string; runIds: string[] }[]
  defects: { id: string; title: string; severity: string; status: string
    retestVerdict?: string | null }[]
}

export type ResourceType = 'vehicle' | 'sensor' | 'environment'
export interface ManagedResource {
  id: string; type: ResourceType; name: string; version: number;
  config: Record<string, unknown>;
  /** 能力由后端从真实配置派生，前端只展示（vehicle 模型/尺寸/真实模型；sensor Demo/CARLA 支持；environment 天气/摩擦）。 */
  capabilities: Record<string, unknown>;
  status: string; history: Array<Record<string, unknown>>;
  createdAt: string; updatedAt: string;
}
/** 资源详情：列表字段 + 引用计数与引用方（GET /api/v1/resources/{id}）。 */
export interface ResourceDetail extends ManagedResource {
  referenceCount: number;
  referencedBy: Array<{ type: string; id: string; name?: string; case?: number }>;
}
export interface ResourceCreateInput { type: ResourceType; name?: string; config: Record<string, unknown> }
export interface ResourceUpdateInput { name?: string; config?: Record<string, unknown>; expectedVersion?: number }

export interface Monitoring {
  node: { cpuCount: number | null; memTotalMB: number | null; memAvailableMB: number | null };
  engine: { adapter: string; status: string; connected: boolean; runState: string | null };
  queue: { submittedTestTasks: number; runningTestTasks: number; totalTestTasks: number; legacyTasks: number };
  gpu: { available: boolean; name?: string; memoryTotalMB?: number; memoryUsedMB?: number; utilizationPct?: number; reason?: string };
}

export type AlgorithmType = 'perception' | 'planning' | 'control' | 'end_to_end' | 'other'
export type AlgorithmProtocol = 'process' | 'http' | 'grpc' | 'ros2' | 'mcp' | 'none'
/** 健康只用四种诚实文案（见 algorithmHealthLabel）：未验证 / 未接入 / 契约已验证，未接入 / 校验失败。 */
export type AlgorithmHealth = 'unverified' | 'not_connected' | 'contract_valid' | 'failed'
export interface Algorithm {
  id: string; name: string; type: AlgorithmType; protocol: AlgorithmProtocol;
  version: number; contract: Record<string, Record<string, unknown>>;
  params: Record<string, unknown>; environment: Record<string, unknown>;
  status: string; health: AlgorithmHealth;
  healthDetail: { checks: Array<{ name: string; passed: boolean; detail: string }>; checkedAt: string } | null;
  history: Array<Record<string, unknown>>;
  createdAt: string; updatedAt: string;
}
export interface AlgorithmCreateInput {
  name?: string; type?: AlgorithmType; protocol?: AlgorithmProtocol;
  contract: Record<string, Record<string, unknown>>;
  params?: Record<string, unknown>; environment?: Record<string, unknown>;
}
export interface AlgorithmUpdateInput {
  expectedVersion?: number;
  name?: string; type?: AlgorithmType; protocol?: AlgorithmProtocol;
  contract?: Record<string, Record<string, unknown>>;
  params?: Record<string, unknown>; environment?: Record<string, unknown>;
}

export interface TestPlanCase {
  scenarioVersionId: string; expected?: unknown; checkpoints?: unknown; resourceIds?: string[];
  /** 用例冻结的统一动力学绑定；计划生成任务时继承到 executionConfig。 */
  dynamicsBinding?: CanonicalDynamicsBinding;
  executionConfig?: TaskExecutionConfig;
  resourceVersions?: DynamicsBinding[];
}
export interface TestPlan {
  id: string; projectId: string; name: string; cases: TestPlanCase[];
  status: string; createdAt: string; updatedAt: string;
}
export interface TestPlanCreateInput { projectId: string; name?: string; cases?: TestPlanCase[] }
export interface TestPlanUpdateInput { name?: string; cases?: TestPlanCase[]; status?: string }

/** 任务派生状态（后端按其 Runs 聚合；incomplete = 缺失数据无法判定，绝不默认通过）。 */
export type TestTaskStatus =
  | 'draft' | 'submitted' | 'running' | 'paused' | 'completed'
  | 'failed' | 'cancelled' | 'incomplete'
export type ExecutionTarget = 'carla-gateway'
export interface TaskExecutionConfig extends Record<string, unknown> {
  executionTarget?: ExecutionTarget
  mode?: string
  /** 单车正式任务冻结的动力学档案（恰一份 vehicle 绑定）。 */
  resourceVersions?: { type: string; id: string; version: number }[]
  /** 后端统一绑定：single=ego 一份；per-vehicle=V1–V4 逐车；uniform 冻结时展开。 */
  dynamicsBinding?: CanonicalDynamicsBinding
  /** 兼容任务约定形态（读取用；写入请用 dynamicsBinding）。 */
  dynamicsBindings?: { vutId: 'V1' | 'V2' | 'V3' | 'V4'; resourceVersion: DynamicsBinding }[]
  brakeTest?: { schemaVersion: 'aw-hil.stop-test/1'; baselineRunId: string | null }
}
export interface RunSimulationSnapshot {
  schemaVersion: 'aw-hil.run-simulation-snapshot/1'
  mode: string
  sha256: string
  productionAccepted: boolean
  capabilityRegistry: CapabilityRegistry
  components: Record<string, {
    kind: string; id: string | number | null; version: string | number | null; sha256: string; value: unknown
  }>
}
export interface ExecutionPreflight {
  executionTarget: ExecutionTarget | null
  targetOrigin?: 'explicit' | 'legacy'
  executionReady: false
  checks: { name: string; passed: boolean; detail: string }[]
  binding: {
    scene: { scenarioId: string | null; versionId: string | null; snapshotHash: string | null; [key: string]: unknown } | null
    algorithm: { reference: string; snapshotHash: string; snapshot: Record<string, unknown> } | null
    simulationSnapshot?: RunSimulationSnapshot
    simulationSnapshotHash?: string
    gateway: { gatewayId: string; source: { worldId: string | null; egoId: number | null; cameraId: number | null }; [key: string]: unknown } | null
  } | null
  checkedAt: number
}
export interface TestTaskRunEntry {
  runId: string; state: string; dataStatus: string;
  scenarioId?: string | null; frames?: number | null; simulationTime?: number | null;
  collisions?: number | null; nearMisses?: number | null;
}
export interface TestTask {
  id: string; projectId: string; name: string;
  scenarioId?: string | null;
  scenarioVersionId: string; algorithmVersionId?: string | null; testPlanId?: string | null;
  executionConfig: TaskExecutionConfig; evaluationConfig: Record<string, unknown>;
  dynamicsBinding?: CanonicalDynamicsBinding | null;
  dynamicsBindingStatus?: 'bound' | 'formal-unbound-blocked' | 'legacy-unbound';
  dynamicsBindingError?: string;
  /** 派生状态（见 TestTaskStatus）；storedStatus 为后端存的最后显式动作状态。 */
  status: TestTaskStatus; storedStatus: string; runIds: string[];
  aggregation: {
    runs: TestTaskRunEntry[];
    outcome: string;
    summary: { total: number; completed: number; failed: number; running: number; unknown: number };
  };
  createdAt: string; updatedAt: string;
}
export interface TestTaskCreateInput {
  projectId: string; name?: string; scenarioVersionId: string;
  algorithmVersionId?: string | null; testPlanId?: string | null;
  executionConfig?: TaskExecutionConfig; evaluationConfig?: Record<string, unknown>;
}
/** 编辑草稿任务：与创建同形全量替换；expectedUpdatedAt 为乐观并发守卫，
 * 任务已被其他操作更新时后端 409，不静默覆盖。 */
export interface TestTaskUpdateInput extends TestTaskCreateInput {
  expectedUpdatedAt?: string;
}

export type UserRole = 'admin' | 'operator' | 'viewer'
export interface AppUser {
  id: string; name: string; role: UserRole; createdAt: string; updatedAt: string;
}
export interface UserCreateInput { name?: string; role: UserRole }
export interface UserUpdateInput { name?: string; role?: UserRole }
export interface AuditLogEntry {
  id: string; actorId: string; actorName: string; action: string;
  entityType: string; entityId: string; detail: string; createdAt: string;
}

/** P17 测评：指标定义（version 为定义版本；改阈值/公式即新版本，旧版保留）。 */
export type MetricRule = 'eq' | 'le' | 'ge' | 'abs_dev_le'
export type MetricResult = 'passed' | 'failed' | 'inconclusive'
export type MetricDataStatus = 'complete' | 'incomplete' | 'missing'
export type EvaluationVerdict = 'passed' | 'failed' | 'incomplete' | 'not_evaluated'
export interface MetricDefinition {
  id: string; category: string; name: string; type: string;
  description: string; dataSource: string; formula: string; unit: string;
  threshold: number; rule: MetricRule; validity: string; version: number;
  createdAt: string; updatedAt: string;
}
export interface MetricCreateInput {
  id: string; category: string; name: string; type: string;
  description?: string; dataSource?: string; formula?: string; unit?: string;
  threshold: number; rule: MetricRule; validity?: string;
}
export interface MetricUpdateInput {
  category?: string; name?: string; type?: string; description?: string;
  dataSource?: string; formula?: string; unit?: string; threshold?: number;
  rule?: MetricRule; validity?: string;
}
/** P17 测评：规则版本（immutable；metrics 为指标 id 列表，required 为必填子集）。 */
export interface EvaluationRule {
  id: string; version: string; metrics: string[]; required: string[];
  note: string; createdAt: string; updatedAt: string;
}
export interface RuleCreateInput { metrics: string[]; required?: string[]; note?: string }
/** P17 测评：单项判定结果。 */
export interface EvaluationMetricResult {
  metricId: string; metricVersion: number; name: string; category: string;
  value: number | null; unit: string; threshold: number; rule: MetricRule;
  result: MetricResult; dataStatus: MetricDataStatus; detail: string; dataSource: string;
}
/** P17 测评：测评记录（append-only；重评新建记录，不覆盖旧记录）。 */
export interface Evaluation {
  emergencyStop?: import('./modules/dashboard/models/brakeReport').BrakeReportData
  dynamicsReceipts?: MassReceipts
  dynamicsEvidence?: DynamicsEvidenceInput
  dynamicsReport?: DynamicsReport
  bodyVelocityAngle?: BodyVelocitySummary
  trafficCoverage?: TrafficCoverage
  sensorFaultCoverage?: SensorFaultCoverage
  capabilityEvidence?: {
    simulationSnapshotHash: string
    registry: CapabilityRegistry
    ruleSource: 'frozen' | 'explicit'
  } | null
  id: string; runId: string; recordId?: string | null; taskId?: string | null;
  ruleId: string; ruleVersion: string; status: string; verdict: Exclude<EvaluationVerdict, 'not_evaluated'>;
  metrics: EvaluationMetricResult[];
  completeness: Record<string, { status: MetricDataStatus; detail: string; frameCount?: number; eventCount?: number; vutCount?: number }>;
  events: unknown[]; counts: { passed: number; failed: number; inconclusive: number };
  configNotes: string[]; createdAt: string; createdBy: string;
}
export interface EvaluateInput { ruleVersion?: string; required?: string[]; evaluationConfig?: Record<string, unknown> }
export interface TaskEvaluationSummary {
  taskId: string; verdict: EvaluationVerdict;
  runs: { runId: string; evaluationId: string | null; verdict: EvaluationVerdict;
    brakeStatus?: import('./modules/dashboard/models/brakeReport').BrakeReportData['status'];
    counts: { passed: number; failed: number; inconclusive: number } | null;
    ruleVersion: string | null; createdAt: string | null }[];
  evaluatedRuns: number; totalRuns: number;
}
/** 场景详情：列表摘要 + 完整快照 + 当前版本（P05）。 */
export interface ScenarioDetail extends ScenarioSummary {
  snapshot: SceneSnapshot;
  currentVersionId: string | null;
}
/** Captured native constraints are read-only execution artifacts, never editor drafts. */
export interface NativeScenarioCapture extends Omit<ScenarioDetail, 'snapshot'> {
  snapshot: { schemaVersion: 'carla-native-bind-existing/1.0'; [key: string]: unknown };
}
export interface StandardSceneFile {
  id: string; fileName: string; format: 'OpenDRIVE' | 'OpenSCENARIO'; revision: string; bytes: number;
  mapReference: string | null; roads: number; junctions: number; entities: number; stories: number;
}
export interface OpenDriveLoadReceipt {
  requestId: string; operationId: string | number | null; sha256: string;
  status: 'pending' | 'running' | 'succeeded' | 'rejected' | 'unknown';
  code: string | null;
  world: { worldId: string; mapName: string; opendriveSha256: string } | null;
}
export type GatewayRunAction = 'start' | 'pause' | 'resume' | 'step' | 'stop'

/** P18 数据中心：九类编目条目（索引只存指针与摘要，不复制原始数据）。 */
export type DataCatalogCategory =
  'Scene' | 'Vehicle' | 'Control' | 'Trajectory' | 'Sensor' | 'Event' | 'Log' | 'Metric' | 'Report'
export interface DataCatalogEntry {
  id: string; category: DataCatalogCategory;
  projectId: string | null; taskId: string | null; runId: string | null;
  source: string; createdAt: string | null;
  size: number | null; count: number | null;
  completeness: 'complete' | 'partial' | 'missing';
}
export interface DataCenterOverview {
  counts: Record<DataCatalogCategory, number>;
  total: number; totalSize: number;
  liveRun: { runId: string; state: string } | null;
}
export interface LineageLink {
  key: string; label: string; status: 'present' | 'missing';
  id: string | null; detail: string;
}
export interface Lineage {
  runId: string; links: LineageLink[]; missingCount: number;
}
export interface ArchivePolicy {
  id: string; scope: { type: 'all' | 'project'; projectId?: string };
  retentionDays: number; enabled: boolean; createdAt: string; createdBy: string;
}
export interface ArchivePolicyCreateInput {
  scope?: { type: 'all' | 'project'; projectId?: string };
  retentionDays?: number; enabled?: boolean;
}
export interface ArchiveItem {
  category: string; source: string; size: number | null; sha256: string | null;
  [k: string]: unknown;
}
export interface ArchiveRecord {
  id: string; runId: string; policyId: string | null; taskId: string | null;
  scenarioId: string | null; archivedAt: string; retainUntil: string;
  retentionDays: number; items: ArchiveItem[]; status: string;
}
export type ExportFormat = 'json' | 'csv' | 'scenario' | 'trajectory' | 'metrics' | 'logs' | 'pdf'
export interface ExportScope { runId?: string; taskId?: string; from?: string; to?: string }
export interface ExportJob {
  id: string; scope: ExportScope; format: ExportFormat;
  status: 'ready' | 'failed'; fileName: string | null; mediaType: string | null;
  fileSize: number; recordCount: number; missing: string[];
  reason: string | null; traceId: string; createdAt: string; createdBy: string;
}
export interface ExportCreateInput { scope?: ExportScope; format: ExportFormat }
export interface CleanupImpact {
  archives: { count: number; bytes: number; ids: string[] };
  exportJobs: { count: number; bytes: number; ids: string[] };
  totalCount: number; totalBytes: number;
}
export interface CleanupResult extends CleanupImpact {
  dryRun: boolean; executed: boolean;
  deletedArchives?: number; deletedExportJobs?: number; freedBytes?: number;
}
export interface CatalogQuery {
  category?: string; projectId?: string; taskId?: string; runId?: string;
  from?: string; to?: string; limit?: number; offset?: number;
}

const BASE = '' // same-origin via Vite proxy (/api -> localhost:8000)

// 身份选择只设置请求头。运行凭据不进 store、浏览器存储或网关客户端。
let apiActor: string | null = null
let runCredential: { token: string } | null = null
const credentialLoaded = ref(false)
function clearRunCredential(): void {
  runCredential = null
  credentialLoaded.value = false
}
export function setApiActor(userId: string | null): void {
  if (apiActor !== userId) clearRunCredential()
  apiActor = userId
}
function setRunCredential(token: string): void {
  clearRunCredential()
  if (!apiActor || !/^[A-Za-z0-9_.@-]{1,128}$/.test(apiActor)) throw new Error('请先选择有效的用户身份。')
  if (!/^[A-Za-z0-9_-]{43,128}$/.test(token)) throw new Error('运行凭据格式无效，请使用管理员签发的凭据。')
  runCredential = { token }
  credentialLoaded.value = true
}
function credentialFor(path: string, method = 'GET') {
  if (!runCredential) return null
  const url = new URL(BASE + path, document.baseURI)
  if (url.origin !== window.location.origin) throw new Error('仅允许访问同源管理服务。')
  const route = url.pathname
  if (/^\/api\/v1\/engine\/run(?:\/|$)/.test(route)
    || route === '/api/v1/engine/status'
    || /^\/api\/v1\/dynamics\/report\/[^/]+$/.test(route)
    || (!/^(GET|HEAD)$/i.test(method) && /^\/api\/v1\/test-tasks(?:\/|$)/.test(route))) return runCredential
  return null
}
export function getApiActor(): string | null { return apiActor }
export class ApiResponseError extends Error {
  constructor(message: string, public readonly status: number, public readonly code?: number) { super(message); this.name = 'ApiResponseError' }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const bound = credentialFor(path, init?.method)
  const redact = (message: string) => bound ? message.split(bound.token).join('[已隐藏]') : message
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(apiActor ? { 'X-AW-User': apiActor } : {}),
    ...(init?.headers as Record<string, string> | undefined ?? {}),
    ...(bound ? { Authorization: 'Bearer ' + bound.token } : {}),
  }
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init, headers, ...(bound ? { redirect: 'error', mode: 'same-origin' } as const : {}),
    })
  } catch (cause) {
    if (init?.signal?.aborted || (cause instanceof Error && cause.name === 'AbortError')) throw cause
    throw new Error('管理业务服务不可达，请恢复服务连接后点击刷新。')
  }
  if (!res.ok) {
    // A delayed 401 for a previous request must not revoke a replacement credential.
    if (res.status === 401 && bound && runCredential === bound) clearRunCredential()
    // P13：透传后端信封里的字段级原因（如 409 状态机拒绝），而不是只
    // 剩 "HTTP 409 /path"，这样 toast 才能说明原因与所属状态。
    let message = `HTTP ${res.status} ${path}`
    let body: Record<string, unknown> | null = null
    try {
      const value: unknown = JSON.parse(await res.text())
      if (value !== null && typeof value === 'object' && !Array.isArray(value)) body = value as Record<string, unknown>
    } catch { /* 非 JSON 错误体时保留默认消息 */ }
    // Only the proxy's explicit transport-failure envelope identifies an
    // unavailable management service. A genuine upstream 500 stays a 500.
    if (res.status === 503 && body?.reason === 'management_service_unavailable') {
      message = '管理业务服务暂不可用，请恢复服务后点击刷新。'
    } else if (typeof body?.message === 'string' && body.message.trim()) message = body.message
    throw new ApiResponseError(redact(message), res.status)
  }
  const json = (await res.json()) as Envelope<T>
  if (json.code !== 0) throw new ApiResponseError(redact(json.message || `API error ${json.code}`), res.status, json.code)
  return json.data
}

async function boundedRequest<T>(path: string, init: RequestInit = {}, signal?: AbortSignal, timeoutMs = 12000): Promise<T> {
  const controller = new AbortController(), abort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, timeoutMs)
  try { return await request<T>(path, { ...init, signal: controller.signal }) }
  finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}

export const api = {
  get hasRunCredential() { return credentialLoaded.value },
  setRunCredential,
  clearRunCredential,
  fleetReadiness: (signal?: AbortSignal) =>
    boundedRequest<Readiness>('/api/v1/cloud-control/readiness', { cache: 'no-store' }, signal),
  fleetPreflight: (taskId: string, signal?: AbortSignal) =>
    boundedRequest<FleetPreflight>(`/api/v1/test-tasks/${encodeURIComponent(taskId)}/preflight`, { cache: 'no-store' }, signal),
  createFleetRun: (taskId: string, expectedSimulationSnapshotHash: string, signal?: AbortSignal) =>
    boundedRequest<FleetRun>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify({ taskId, expectedSimulationSnapshotHash }) }, signal),
  fleetRuns: (signal?: AbortSignal) =>
    boundedRequest<{ runs: FleetRun[] }>('/api/v1/cloud-control/runs', { cache: 'no-store' }, signal),
  fleetRun: (runId: string, signal?: AbortSignal) =>
    boundedRequest<FleetRun>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}`, { cache: 'no-store' }, signal),
  fleetAction: (runId: string, action: 'start' | 'stop', signal?: AbortSignal) =>
    boundedRequest<FleetRun>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}/${action}`,
      { method: 'POST', body: '{}' }, signal),
  fleetReplay: (runId: string, offset: number, limit: number, signal?: AbortSignal) =>
    boundedRequest<FleetReplay>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}/replay?offset=${offset}&limit=${limit}`,
      { cache: 'no-store' }, signal),
  capabilityRegistry: async (signal?: AbortSignal) =>
    parseRegistry(await boundedRequest<unknown>('/api/v1/capability-registry', { cache: 'no-store' }, signal)),
  getCarlaVersions: (signal?: AbortSignal) =>
    boundedRequest<CarlaVersionStatus>('/api/v1/engine/carla-versions', { cache: 'no-store' }, signal),
  selectCarlaVersion: (version: CarlaVersionFamily, signal?: AbortSignal) =>
    boundedRequest<CarlaVersionStatus>('/api/v1/engine/carla-versions/select', { method: 'POST', body: JSON.stringify({ version }) }, signal),
  nativeCapture: (input: { name: string; expectedGateway: Record<string, unknown> }, signal?: AbortSignal) =>
    boundedRequest<NativeScenarioCapture>('/api/v1/scenarios/capture-existing', { method: 'POST', body: JSON.stringify(input) }, signal),
  createGatewayRun: (input: RunCreateInput, signal?: AbortSignal) =>
    boundedRequest<RunRecord>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify({ ...input, executionTarget: 'carla-gateway' }) }, signal),
  initializeGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/initialize`, { method: 'POST', body: '{}' }, signal),
  brakeTrialAction: (id: string, action: 'emergency-stop' | 'abort-stop-test', signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: '{}' }, signal, 30000),
  reconcileGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/reconcile`, { cache: 'no-store' }, signal),
  advanceGatewayRun: (id: string, control?: { throttle: number; steer: number; brake: number }, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/advance`, { method: 'POST', body: JSON.stringify(control ? { control } : {}) }, signal),
  releaseGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/release`, { method: 'POST', body: '{}' }, signal),
  gatewayRunAction: (action: GatewayRunAction, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${action}`, { method: 'POST', body: '{}' }, signal),
  runBaselineLoop: (id: string, maxSteps = 40, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/baseline-loop`, { method: 'POST', body: JSON.stringify({ maxSteps }) }, signal),
  runSensorAlgorithmLoop: (id: string, maxSteps: number, signal?: AbortSignal, archiveMode?: AlgorithmArchiveMode) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/algorithm-loop`, {
      method: 'POST', body: JSON.stringify({ maxSteps, archiveMode }),
    }, signal),
  getGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  getGatewayEngineStatus: (signal?: AbortSignal) => boundedRequest<EngineStatus>('/api/v1/engine/status', { cache: 'no-store' }, signal),
  listRunAlgorithms: (signal?: AbortSignal) => boundedRequest<{ algorithms: Algorithm[] }>('/api/v1/algorithms', {}, signal),
  registerCarlaPidBaseline: (signal?: AbortSignal) => boundedRequest<Algorithm>('/api/v1/algorithms', {
    method: 'POST', body: JSON.stringify({ name: 'CARLA PID基准（非被测AI）', type: 'control', protocol: 'none',
      params: { runtime: 'carla-pid-baseline/v1', targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40 },
      environment: { runtime: 'carla-python-api', controlSource: 'map-ground-truth-baseline' },
      contract: { input: { vehicleState: { type: 'object' }, mapWaypoint: { type: 'object' } }, output: { control: { type: 'object' } } } }),
  }, signal),
  getEngineStatus: (signal?: AbortSignal) => boundedRequest<EngineStatus>('/api/v1/engine/status', {}, signal),
  startRun: (opts: RunCreateInput = {}) =>
    request<RunRecord>('/api/v1/engine/run/start', { method: 'POST', body: JSON.stringify(opts) }),
  /** P13：创建 Run（绑定快照，VALIDATING → INITIALIZING → READY）。 */
  createRun: (opts: RunCreateInput = {}) =>
    request<RunRecord>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify(opts) }),
  /** P13：Run 详情（含绑定版本与状态历史）。 */
  runTimeline: (runId: string, offset: number, limit: number, signal?: AbortSignal) =>
    boundedRequest<RunTimelinePage>(`/api/v1/runs/${encodeURIComponent(runId)}/timeline?offset=${offset}&limit=${limit}`,
      { cache: 'no-store' }, signal),
  runFrame: (runId: string, frame: number, signal?: AbortSignal) =>
    boundedRequest<unknown>(`/api/v1/runs/${encodeURIComponent(runId)}/frames/${frame}`, { cache: 'no-store' }, signal),
  getRun: (runId: string) => request<RunRecord>(`/api/v1/engine/run/${runId}`),
  /** P13：重试 FAILED 的 Run（FAILED → VALIDATING → … → READY）。 */
  retryRun: (runId: string) =>
    request<RunRecord>(`/api/v1/engine/run/${runId}/retry`, { method: 'POST', body: '{}' }),
  pauseRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; run: RunRecord }>('/api/v1/engine/run/pause', { method: 'POST', body: '{}' }),
  resumeRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; run: RunRecord }>('/api/v1/engine/run/resume', { method: 'POST', body: '{}' }),
  stopRun: () => request<RunRecord>('/api/v1/engine/run/stop', { method: 'POST', body: '{}' }),
  stepRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; state: RunState; run: RunRecord }>('/api/v1/engine/run/step', { method: 'POST', body: '{}' }),
  getRunState: (signal?: AbortSignal) => boundedRequest<RunState>('/api/v1/engine/run/state', { cache: 'no-store' }, signal),
  // P15 回放：归档 Run 的列表/分页取帧/删除（只删记录文件）。
  listReplays: () => request<{ replays: ReplaySummary[] }>('/api/v1/replays'),
  getReplay: (runId: string, fromFrame = 0, toFrame = REPLAY_PAGE_SIZE - 1, signal?: AbortSignal) => {
    const path = `/api/v1/replays/${encodeURIComponent(runId)}?fromFrame=${fromFrame}&toFrame=${toFrame}`
    return signal ? boundedRequest<ReplayPage>(path, { cache: 'no-store' }, signal) : request<ReplayPage>(path)
  },
  deleteReplay: (runId: string) =>
    request<{ deleted: string }>(`/api/v1/replays/${encodeURIComponent(runId)}`, { method: 'DELETE' }),
  // 场景（P03 保存流程用；P05 补齐详情/版本/导入导出方法；P12 接保存 UI）。
  listScenarios: (params: { projectId?: string; status?: string } = {}, signal?: AbortSignal) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return boundedRequest<{ scenarios: ScenarioSummary[] }>(`/api/v1/scenarios${suffix}`, {}, signal)
  },
  getScenario: (id: string) =>
    request<ScenarioDetail>(`/api/v1/scenarios/${encodeURIComponent(id)}`),
  createScenario: (input: ScenarioCreateInput) =>
    request<ScenarioDetail>('/api/v1/scenarios', { method: 'POST', body: JSON.stringify(input) }),
  updateScenario: (id: string, input: ScenarioUpdateInput) =>
    request<ScenarioDetail>(`/api/v1/scenarios/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  importScenario: (body: Record<string, unknown>, signal?: AbortSignal) =>
    boundedRequest<ScenarioDetail>('/api/v1/scenarios/import', { method: 'POST', body: JSON.stringify(body) }, signal),
  importStandardSceneFile: (file: File, signal?: AbortSignal) =>
    boundedRequest<StandardSceneFile>(`/api/v1/scenarios/source-files?name=${encodeURIComponent(file.name)}`, {
      method: 'POST', body: file, headers: { 'Content-Type': 'application/xml' },
    }, signal, 30000),
  listStandardSceneFiles: (signal?: AbortSignal) =>
    boundedRequest<{ files: StandardSceneFile[] }>('/api/v1/scenarios/source-files', {}, signal),
  loadOpenDrive: (sha256: string, input: { requestId: string; expectedGateway: Record<string, unknown> }, signal?: AbortSignal) =>
    boundedRequest<OpenDriveLoadReceipt>(`/api/v1/scenarios/source-files/${encodeURIComponent(sha256)}/load-opendrive`,
      { method: 'POST', body: JSON.stringify(input) }, signal),
  getOpenDriveLoad: (sha256: string, requestId: string, signal?: AbortSignal) =>
    boundedRequest<OpenDriveLoadReceipt>(`/api/v1/scenarios/source-files/${encodeURIComponent(sha256)}/load-opendrive/${encodeURIComponent(requestId)}`,
      { cache: 'no-store' }, signal),
  listScenarioVersions: (id: string, signal?: AbortSignal) =>
    boundedRequest<{ versions: ScenarioVersion[] }>(`/api/v1/scenarios/${encodeURIComponent(id)}/versions`, { cache: 'no-store' }, signal),
  getScenarioVersion: (id: string, versionId: string) =>
    request<ScenarioVersion>(`/api/v1/scenarios/${encodeURIComponent(id)}/versions/${encodeURIComponent(versionId)}`),
  // P12：导出场景 JSON 文件下载（下载接口不走标准信封；失败时后端
  // 返回信封 JSON，request 抛错，调用方按错误处理）。
  exportScenario: async (id: string): Promise<void> => {
    const res = await fetch(`/api/v1/scenarios/${encodeURIComponent(id)}/export`)
    if (!res.ok) {
      let message = `导出失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch {
        // 非 JSON 响应：保留默认提示。
      }
      throw new Error(message)
    }
    const blob = await res.blob()
    const disposition = res.headers.get('content-disposition') ?? ''
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const fileName = nameMatch?.[1] ?? `${id}.json`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  // ---- P16 管理业务：项目 ----
  listProjects: (status?: string, signal?: AbortSignal) =>
    boundedRequest<{ projects: Project[] }>(`/api/v1/projects${status ? `?status=${encodeURIComponent(status)}` : ''}`, {}, signal),
  getProject: (id: string) =>
    request<ProjectDetail>(`/api/v1/projects/${encodeURIComponent(id)}`),
  createProject: (input: ProjectCreateInput) =>
    request<Project>('/api/v1/projects', { method: 'POST', body: JSON.stringify(input) }),
  updateProject: (id: string, input: ProjectUpdateInput) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  archiveProject: (id: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/archive`, { method: 'POST', body: '{}' }),
  deleteProject: (id: string) =>
    request<{ deleted: string }>(`/api/v1/projects/${encodeURIComponent(id)}`, { method: 'DELETE' }),


  // ---- 业务闭环：需求 / 缺陷 / 验收 ----
  listRequirements: (projectId?: string) =>
    request<{ requirements: RequirementRecord[] }>(`/api/v1/requirements${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createRequirement: (input: { projectId: string; code?: string; title: string; description?: string; status?: RequirementStatus }) =>
    request<RequirementRecord>('/api/v1/requirements', { method: 'POST', body: JSON.stringify(input) }),
  updateRequirement: (id: string, input: Partial<{ code: string; title: string; description: string; status: RequirementStatus }>) =>
    request<RequirementRecord>(`/api/v1/requirements/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteRequirement: (id: string) =>
    request<{ deleted: string }>(`/api/v1/requirements/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  requirementTraceability: (id: string) =>
    request<RequirementTraceability>(`/api/v1/requirements/${encodeURIComponent(id)}/traceability`),
  listDefects: (projectId?: string) =>
    request<{ defects: DefectRecord[] }>(`/api/v1/defects${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createDefect: (input: { projectId: string; title: string; description?: string; severity?: DefectSeverity; requirementIds?: string[]; owner?: string }) =>
    request<DefectRecord>('/api/v1/defects', { method: 'POST', body: JSON.stringify(input) }),
  updateDefect: (id: string, input: Partial<{ title: string; description: string; severity: DefectSeverity; status: DefectStatus; owner: string; remediation: string; retestVerdict: 'passed' | 'failed'; reason: string }>) =>
    request<DefectRecord>(`/api/v1/defects/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  listAcceptances: (projectId?: string) =>
    request<{ acceptances: AcceptanceRecord[] }>(`/api/v1/acceptances${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createAcceptance: (input: { projectId: string; name?: string; signer: string; note?: string }) =>
    request<AcceptanceRecord>('/api/v1/acceptances', { method: 'POST', body: JSON.stringify(input) }),

  // ---- P16 管理业务：资源库 ----
  listResources: (type?: string, signal?: AbortSignal) =>
    boundedRequest<{ resources: ManagedResource[] }>(`/api/v1/resources${type ? `?type=${encodeURIComponent(type)}` : ''}`, {}, signal),
  getResource: (id: string) =>
    request<ResourceDetail>(`/api/v1/resources/${encodeURIComponent(id)}`),
  createResource: (input: ResourceCreateInput) =>
    request<ManagedResource>('/api/v1/resources', { method: 'POST', body: JSON.stringify(input) }),
  updateResource: (id: string, input: ResourceUpdateInput) =>
    request<ManagedResource>(`/api/v1/resources/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteResource: (id: string) =>
    request<{ deleted: string }>(`/api/v1/resources/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** P16：资源导出（下载 JSON，不走标准信封；失败时后端返回信封 JSON，抛错透传）。 */
  exportResource: async (id: string): Promise<void> => {
    const res = await fetch(`/api/v1/resources/${encodeURIComponent(id)}/export`, {
      headers: apiActor ? { 'X-AW-User': apiActor } : {},
    })
    if (!res.ok) {
      let message = `导出失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch { /* 非 JSON 响应：保留默认提示。 */ }
      throw new Error(message)
    }
    const blob = await res.blob()
    const disposition = res.headers.get('content-disposition') ?? ''
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const fileName = nameMatch?.[1] ?? `${id}.json`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  importResource: (body: Record<string, unknown>) =>
    request<ManagedResource>('/api/v1/resources/import', { method: 'POST', body: JSON.stringify(body) }),

  // ---- P16 管理业务：资源监控 ----
  getMonitoring: () => request<Monitoring>('/api/v1/resources/monitoring'),

  // ---- P16 管理业务：算法 ----
  listAlgorithms: (signal?: AbortSignal) => boundedRequest<{ algorithms: Algorithm[] }>('/api/v1/algorithms', {}, signal),
  getAlgorithm: (id: string, signal?: AbortSignal) =>
    boundedRequest<Algorithm>(`/api/v1/algorithms/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  createAlgorithm: (input: AlgorithmCreateInput, signal?: AbortSignal) =>
    boundedRequest<Algorithm>('/api/v1/algorithms', { method: 'POST', body: JSON.stringify(input) }, signal),
  updateAlgorithm: (id: string, input: AlgorithmUpdateInput, signal?: AbortSignal) =>
    boundedRequest<Algorithm>(`/api/v1/algorithms/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }, signal),
  healthCheckAlgorithm: (id: string) =>
    request<{ algorithm: Algorithm; checks: Array<{ name: string; passed: boolean; detail: string }> }>(
      `/api/v1/algorithms/${encodeURIComponent(id)}/health-check`, { method: 'POST', body: '{}' }),

  // ---- P16 管理业务：测试计划 ----
  listTestPlans: (params: { projectId?: string; status?: string } = {}) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ testPlans: TestPlan[] }>(`/api/v1/test-plans${suffix}`)
  },
  createTestPlan: (input: TestPlanCreateInput) =>
    request<TestPlan>('/api/v1/test-plans', { method: 'POST', body: JSON.stringify(input) }),
  updateTestPlan: (id: string, input: TestPlanUpdateInput) =>
    request<TestPlan>(`/api/v1/test-plans/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteTestPlan: (id: string) =>
    request<{ deleted: string }>(`/api/v1/test-plans/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** 计划生成任务（后端全有或全无；继承顺序 模板 < 用例 executionConfig < 用例绑定）。 */
  generateTasksFromPlan: (id: string, input: {
    algorithmVersionId?: string; executionConfig?: TaskExecutionConfig;
    evaluationConfig?: Record<string, unknown>; namePrefix?: string;
  } = {}) =>
    request<{ testPlanId: string; count: number; tasks: TestTask[] }>(
      `/api/v1/test-plans/${encodeURIComponent(id)}/generate-tasks`,
      { method: 'POST', body: JSON.stringify(input) }),
  /** Run 全参数动力学报告（原始/目标/回读/恢复，逐车）。 */
  getDynamicsReport: (runId: string) =>
    request<{ runId: string; dynamicsReport: DynamicsReport }>(
      `/api/v1/dynamics/report/${encodeURIComponent(runId)}`),
  getDynamicsCapabilityMatrix: () =>
    request<DynamicsCapabilityMatrix>('/api/v1/dynamics/capability-matrix'),

  // ---- P16 管理业务：测试任务 ----
  listTestTasks: (params: { projectId?: string; status?: string } = {}, signal?: AbortSignal) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return boundedRequest<{ testTasks: TestTask[] }>(`/api/v1/test-tasks${suffix}`, {}, signal)
  },
  getTestTask: (id: string, signal?: AbortSignal) =>
    boundedRequest<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  getTestTaskPreflight: (id: string, signal?: AbortSignal) =>
    boundedRequest<ExecutionPreflight>(`/api/v1/test-tasks/${encodeURIComponent(id)}/preflight`, { method: 'GET', cache: 'no-store' }, signal),
  createTestTask: (input: TestTaskCreateInput, signal?: AbortSignal) =>
    boundedRequest<TestTask>('/api/v1/test-tasks', { method: 'POST', body: JSON.stringify(input) }, signal),
  /** 编辑草稿任务（PUT /test-tasks/{id}，仅草稿未运行；失败透传错误）。 */
  updateTestTask: (id: string, input: TestTaskUpdateInput, signal?: AbortSignal) =>
    boundedRequest<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}`,
      { method: 'PUT', body: JSON.stringify(input) }, signal),
  submitTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/submit`, { method: 'POST', body: '{}' }),
  cancelTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/cancel`, { method: 'POST', body: '{}' }),
  retryTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/retry`, { method: 'POST', body: '{}' }),
  getTaskEvaluation: (id: string) =>
    request<TaskEvaluationSummary>(`/api/v1/test-tasks/${encodeURIComponent(id)}/evaluation`),

  // ---- P17 测评：指标 / 规则 / 测评记录 ----
  listMetrics: () => request<{ metrics: MetricDefinition[] }>('/api/v1/metrics'),
  createMetric: (input: MetricCreateInput) =>
    request<MetricDefinition>('/api/v1/metrics', { method: 'POST', body: JSON.stringify(input) }),
  updateMetric: (id: string, input: MetricUpdateInput) =>
    request<MetricDefinition>(`/api/v1/metrics/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  listEvaluationRules: (signal?: AbortSignal) =>
    boundedRequest<{ evaluationRules: EvaluationRule[] }>('/api/v1/evaluation-rules', { cache: 'no-store' }, signal),
  createEvaluationRule: (input: RuleCreateInput) =>
    request<EvaluationRule>('/api/v1/evaluation-rules', { method: 'POST', body: JSON.stringify(input) }),
  evaluateRun: (runId: string, input: EvaluateInput = {}) =>
    request<Evaluation>(`/api/v1/runs/${encodeURIComponent(runId)}/evaluate`, { method: 'POST', body: JSON.stringify(input) }),
  listEvaluations: (params: { runId?: string; taskId?: string } = {}) => {
    const q = new URLSearchParams()
    if (params.runId) q.set('runId', params.runId)
    if (params.taskId) q.set('taskId', params.taskId)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ evaluations: Evaluation[] }>(`/api/v1/evaluations${suffix}`)
  },

  // ---- P16 管理业务：系统（用户 / 审计） ----
  listUsers: () => request<{ users: AppUser[] }>('/api/v1/users'),
  createUser: (input: UserCreateInput) =>
    request<AppUser>('/api/v1/users', { method: 'POST', body: JSON.stringify(input) }),
  updateUser: (id: string, input: UserUpdateInput) =>
    request<AppUser>(`/api/v1/users/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteUser: (id: string) =>
    request<{ deleted: string }>(`/api/v1/users/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listAuditLogs: (params: { actor?: string; entityType?: string; limit?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.actor) q.set('actor', params.actor)
    if (params.entityType) q.set('entityType', params.entityType)
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ auditLogs: AuditLogEntry[]; total: number }>(`/api/v1/audit-logs${suffix}`)
  },

  // ---- P18 数据中心：编目 / 关联链 / 归档 / 导出 / 清理 ----
  getDataCenterOverview: () => request<DataCenterOverview>('/api/v1/data-center/overview'),
  listCatalog: (params: CatalogQuery = {}) => {
    const q = new URLSearchParams()
    if (params.category) q.set('category', params.category)
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.taskId) q.set('taskId', params.taskId)
    if (params.runId) q.set('runId', params.runId)
    if (params.from) q.set('from', params.from)
    if (params.to) q.set('to', params.to)
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ entries: DataCatalogEntry[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/catalog${suffix}`)
  },
  getLineage: (runId: string) =>
    request<Lineage>(`/api/v1/data-center/lineage/${encodeURIComponent(runId)}`),
  listArchivePolicies: () =>
    request<{ archivePolicies: ArchivePolicy[]; total: number }>('/api/v1/data-center/archive-policies'),
  createArchivePolicy: (input: ArchivePolicyCreateInput) =>
    request<ArchivePolicy>('/api/v1/data-center/archive-policies', { method: 'POST', body: JSON.stringify(input) }),
  deleteArchivePolicy: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/archive-policies/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listArchives: (params: { limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ archives: ArchiveRecord[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/archives${suffix}`)
  },
  archiveRun: (runId: string, policyId?: string) =>
    request<ArchiveRecord>('/api/v1/data-center/archive', {
      method: 'POST', body: JSON.stringify(policyId ? { runId, policyId } : { runId }),
    }),
  deleteArchive: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/archives/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listExports: (params: { limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ exports: ExportJob[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/exports${suffix}`)
  },
  createExport: (input: ExportCreateInput) =>
    request<ExportJob>('/api/v1/data-center/exports', { method: 'POST', body: JSON.stringify(input) }),
  deleteExport: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/exports/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** P18：导出文件下载（ready 时后端返回文件流；failed 时返回信封 JSON，抛错透传）。 */
  downloadExport: async (job: ExportJob): Promise<void> => {
    const res = await fetch(`/api/v1/data-center/exports/${encodeURIComponent(job.id)}`, {
      headers: apiActor ? { 'X-AW-User': apiActor } : {},
    })
    if (!res.ok) {
      let message = `导出下载失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch { /* 非 JSON 响应：保留默认提示。 */ }
      throw new Error(message)
    }
    // JSON is also an export format. Only the attachment header distinguishes it from a job envelope.
    const disposition = res.headers.get('content-disposition') ?? ''
    const isAttachment = disposition.split(';', 1)[0].trim().toLowerCase() === 'attachment'
    const ctype = res.headers.get('content-type') ?? ''
    if (!isAttachment && ctype.toLowerCase().includes('application/json')) {
      const body = (await res.json()) as Envelope<ExportJob>
      const failed = body.data
      throw new Error(failed?.reason ? `导出失败：${failed.reason}` : '导出未就绪')
    }
    const blob = await res.blob()
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const fileName = nameMatch?.[1] ?? job.fileName ?? `${job.id}.bin`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  cleanupDataCenter: (body: { dryRun?: boolean; confirm?: boolean } = {}) =>
    request<CleanupResult>('/api/v1/data-center/cleanup', { method: 'POST', body: JSON.stringify(body) }),
}
