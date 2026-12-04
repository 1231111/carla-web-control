/**
 * src/test-helpers.ts — 测试共用假数据（仅测试文件 import，不进应用包）。
 */
import type { ArchivePolicy, ArchiveRecord, CleanupResult, DataCatalogEntry, DataCenterOverview, ExportJob, Lineage } from './api'
import type { EngineStatus, Evaluation, EvaluationRule, MetricDefinition, RunRecord, RunState, ScenarioDetail, ScenarioSummary } from './api'
import { captureSnapshot } from './modules/simulation/models/scene'
import type { ReplayFrame, ReplayRecord, ReplaySummary } from './modules/simulation/models/replay'

/** P15：回放假数据（归档记录 + 帧）。 */
export function fakeReplayFrame(frameId: number, simTime: number, speed = 5): ReplayFrame {
  return {
    frameId,
    simTime,
    ego: { x: frameId, y: 1, yaw: 0.1, speed, steer: 0.05, throttle: 0.4, brake: 0, gear: 'D', accel: 0.2 },
    npcs: [],
    participants: [],
    trafficLight: { phase: 'EW_GREEN', timeInPhase: 1 },
    collisions: 0,
    nearMisses: 0,
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0 },
  }
}

/** P13：Run 记录（状态机 + 不可变绑定）。 */
export function fakeReplaySummary(overrides: Partial<ReplaySummary> = {}): ReplaySummary {
  return {
    runId: 'run-replay-1',
    recordId: 'rec-1',
    scenarioId: 'sc-1',
    scenarioName: 'Urban Intersection',
    version: 'v2',
    engine: 'demo',
    terminalState: 'COMPLETED',
    terminalReason: 'planned duration 1s reached',
    sampleRateHz: 20,
    frameCount: 3,
    durationSec: 0.15,
    truncated: false,
    gapCount: 0,
    createdAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeReplayRecord(frames: ReplayFrame[]): ReplayRecord {
  return {
    ...fakeReplaySummary({ frameCount: frames.length, durationSec: frames.length ? frames[frames.length - 1].simTime : 0 }),
    gaps: [],
    events: [
      { id: 'ev-1', time: 0.15, frame: 3, type: 'near_miss', message: '近碰' },
      { seq: 5, time: 0.2, type: 'traffic_light', message: '灯' },
    ],
    frames,
    fromFrame: 0,
    toFrame: frames.length - 1,
    totalFrames: frames.length,
  }
}

export function fakeRunRecord(overrides: Partial<RunRecord> = {}): RunRecord {
  return {
    id: 'run-rec-1',
    runId: 'run-test',
    state: 'READY',
    stateReason: 'engine ready',
    scenarioId: 'sc-1',
    scenarioName: 'Urban Intersection',
    versionId: 'ver-1',
    version: 'v2',
    snapshotId: 'sc-1',
    snapshotHash: 'a'.repeat(64),
    engine: 'demo',
    npcCount: 8,
    seed: 42,
    timeScale: 1,
    dynamicsModel: 'kinematic',
    participants: null,
    sensorNote: null,
    environmentNote: null,
    precheck: { passed: true, checks: [] },
    lastSnapshot: null,
    history: [
      { state: 'CREATED', reason: 'run created', at: '2026-12-01T00:00:00Z' },
      { state: 'VALIDATING', reason: 'precheck started', at: '2026-12-01T00:00:01Z' },
      { state: 'INITIALIZING', reason: 'initializing engine', at: '2026-12-01T00:00:01Z' },
      { state: 'READY', reason: 'engine ready', at: '2026-12-01T00:00:02Z' },
    ],
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:02Z',
    ...overrides,
  }
}

export function fakeEngineStatus(overrides: Partial<EngineStatus> = {}): EngineStatus {
  return {
    connected: false,
    adapter: 'DemoAdapter',
    engine: 'DemoAdapter',
    status: 'idle',
    capabilities: [],
    run: null,
    ...overrides,
  }
}

export function fakeScenario(overrides: Partial<ScenarioSummary> = {}): ScenarioSummary {
  return {
    id: 'sc-1',
    name: 'Urban Intersection',
    category: 'urban',
    tags: ['workstation'],
    version: 1,
    engine: 'DEMO',
    map: { mapId: 'Town03' },
    environment: { weather: 'clear', roadFriction: 0.8 },
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

/** P05：带完整快照的场景详情（create/update 方法的 mock 返回值）。 */
export function fakeScenarioDetail(overrides: Partial<ScenarioDetail> = {}): ScenarioDetail {
  return {
    ...fakeScenario(),
    snapshot: captureSnapshot(
      {
        name: 'Urban Intersection',
        mapId: 'Town03',
        environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day' },
        traffic: { npcCount: 14, seed: 42, timeScale: 1 },
      },
      null,
    ),
    currentVersionId: 'ver-1',
    ...overrides,
  }
}

/** P16：管理业务假数据。 */
import type {
  Algorithm, AppUser, AuditLogEntry, ManagedResource, Monitoring,
  Project, ProjectDetail, ResourceDetail, TestPlan, TestTask,
} from './api'

export function fakeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 'proj-1', code: 'demo-project', name: '演示项目', description: '测试项目',
    status: 'active', createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeProjectDetail(overrides: Partial<ProjectDetail> = {}): ProjectDetail {
  return { ...fakeProject(), scenarioCount: 2, testPlanCount: 1, testTaskCount: 3, ...overrides }
}

export function fakeManagedResource(overrides: Partial<ManagedResource> = {}): ManagedResource {
  return {
    id: 'res-1', type: 'vehicle', name: '演示车辆资源', version: 1,
    config: { model: 'sedan', role: 'traffic' },
    capabilities: { model: 'sedan', label: '轿车', role: 'traffic', engine: 'demo', lengthM: 4.62, widthM: 1.86, realModel: true },
    status: 'active', history: [], createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeResourceDetail(overrides: Partial<ResourceDetail> = {}): ResourceDetail {
  return { ...fakeManagedResource(), referenceCount: 0, referencedBy: [], ...overrides }
}

export function fakeAlgorithm(overrides: Partial<Algorithm> = {}): Algorithm {
  return {
    id: 'alg-1', name: '演示感知算法', type: 'perception', protocol: 'http', version: 1,
    contract: { input: { image: { type: 'object' } }, output: { detections: { type: 'array' } } },
    params: {}, environment: {}, status: 'registered', health: 'unverified',
    healthDetail: null, history: [], createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeTestPlan(overrides: Partial<TestPlan> = {}): TestPlan {
  return {
    id: 'plan-1', projectId: 'proj-1', name: '演示测试计划',
    cases: [{ scenarioVersionId: 'ver-1' }],
    status: 'draft', createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeTestTask(overrides: Partial<TestTask> = {}): TestTask {
  return {
    id: 'task-1', projectId: 'proj-1', name: '演示测试任务',
    scenarioVersionId: 'ver-1', algorithmVersionId: null, testPlanId: null,
    executionConfig: { npcCount: 8, seed: 42, timeScale: 1 },
    evaluationConfig: {}, status: 'draft', storedStatus: 'draft', runIds: [],
    aggregation: {
      runs: [], outcome: 'incomplete',
      summary: { total: 0, completed: 0, failed: 0, running: 0, unknown: 0 },
    },
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeAppUser(overrides: Partial<AppUser> = {}): AppUser {
  return {
    id: 'user-1', name: '测试操作员', role: 'operator',
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeAuditLog(overrides: Partial<AuditLogEntry> = {}): AuditLogEntry {
  return {
    id: 'audit-1', actorId: 'admin', actorName: '管理员', action: 'create',
    entityType: 'project', entityId: 'proj-1', detail: '演示项目',
    createdAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeMonitoring(overrides: Partial<Monitoring> = {}): Monitoring {
  return {
    node: { cpuCount: 4, memTotalMB: 8192, memAvailableMB: 4096 },
    engine: { adapter: 'DemoAdapter', status: 'idle', connected: false, runState: null },
    queue: { submittedTestTasks: 0, runningTestTasks: 0, totalTestTasks: 0, legacyTasks: 0 },
    gpu: { available: false, reason: '本机无 GPU（nvidia-smi 不可用）' },
    ...overrides,
  }
}

export function fakeRunState(overrides: Partial<RunState> = {}): RunState {
  return {
    runId: 'run-test',
    status: 'running',
    frameId: 100,
    simulationTime: 5.0,
    timeScale: 1,
    ego: {
      x: 3.4,
      y: 1.3,
      yaw: 0.5,
      speed: 6.5,
      steer: 0.1,
      throttle: 0.4,
      brake: 0,
      gear: 'D',
      accel: 0.8,
    },
    npcs: [
      { id: 'npc-1', type: 'sedan', x: 10, y: 2, yaw: 0.1, speed: 5, length: 4.4, width: 1.9, color: '#ff0000' },
      { id: 'npc-2', type: 'van', x: -8, y: -3, yaw: 3.1, speed: 4, length: 5.1, width: 2.2, color: '#00ff00' },
    ],
    trafficLight: { phase: 'EW_GREEN', timeInPhase: 3.2 },
    ttc: 4.2,
    nearestNpcDistance: 6.6,
    collisions: 0,
    nearMisses: 1,
    events: [
      { id: 'ev-1', time: 2.0, frame: 40, type: 'near_miss', message: '近碰：npc-1' },
      { id: 'ev-2', time: 4.5, frame: 90, type: 'traffic_light', message: '红绿灯切换' },
    ],
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0 },
    controlMode: 'Autonomous',
    velocityLimit: 50,
    emergency: false,
    algorithm: { name: 'demo-algo', status: 'running' },
    sensors: { camera: 'ok', lidar: 'ok', radar: 'ok' },
    ...overrides,
  }
}

/** P17：测评假数据（指标定义 / 规则版本 / 测评记录）。 */
export function fakeMetricDefinition(overrides: Partial<MetricDefinition> = {}): MetricDefinition {
  return {
    id: 'safety.collisions', category: 'safety', name: '碰撞总数', type: 'count',
    description: 'Run 全程累计碰撞次数', dataSource: '回放帧 collisions / Run 历史',
    formula: '末帧 collisions', unit: '次', threshold: 0, rule: 'eq',
    validity: 'valid', version: 1,
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeEvaluationRule(overrides: Partial<EvaluationRule> = {}): EvaluationRule {
  return {
    id: 'rule-1', version: 'v1',
    metrics: ['safety.collisions', 'safety.min_ttc'],
    required: ['safety.collisions'],
    note: '默认规则 v1',
    createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
    ...overrides,
  }
}

export function fakeEvaluation(overrides: Partial<Evaluation> = {}): Evaluation {
  return {
    id: 'eval-1', runId: 'run-1', recordId: 'rec-1', taskId: null,
    ruleId: 'rule-1', ruleVersion: 'v1', status: 'completed', verdict: 'passed',
    metrics: [
      { metricId: 'safety.collisions', metricVersion: 1, name: '碰撞总数',
        category: 'safety', value: 0, unit: '次', threshold: 0, rule: 'eq',
        result: 'passed', dataStatus: 'complete', detail: '',
        dataSource: '回放帧 collisions / Run 历史' },
      { metricId: 'safety.min_ttc', metricVersion: 1, name: '最小碰撞时间',
        category: 'safety', value: 4.2, unit: 's', threshold: 2.0, rule: 'ge',
        result: 'passed', dataStatus: 'complete', detail: '',
        dataSource: '回放帧（自车与 NPC 位姿/速度）' },
      { metricId: 'dynamics.braking_distance', metricVersion: 1, name: '制动距离比（实测/理论）',
        category: 'dynamics', value: null, unit: '比率', threshold: 0.1, rule: 'abs_dev_le',
        result: 'inconclusive', dataStatus: 'incomplete', detail: '未观测到制动到停的制动段',
        dataSource: '回放帧（速度/制动/摩擦系数）' },
    ],
    completeness: {
      runRecord: { status: 'complete', detail: '终态 Run 记录已找到' },
      frames: { status: 'complete', detail: '', frameCount: 40 },
      telemetry: { status: 'complete', detail: '' },
      events: { status: 'complete', detail: '', eventCount: 0 },
      bsm: { status: 'complete', detail: '', vutCount: 5 },
      liveScan: { status: 'complete', detail: '' },
    },
    events: [],
    counts: { passed: 2, failed: 0, inconclusive: 1 },
    configNotes: [],
    createdAt: '2026-12-01T00:00:00Z', createdBy: 'system',
    ...overrides,
  }
}

/** P18：数据中心假数据（编目/总览/关联链/归档/导出/清理）。 */
export function fakeCatalogEntry(overrides: Partial<DataCatalogEntry> = {}): DataCatalogEntry {
  return {
    id: 'trajectory:run-1', category: 'Trajectory', projectId: 'proj-1',
    taskId: 'task-1', runId: 'run-1', source: 'replays/run-1',
    createdAt: '2026-12-01T00:00:02Z', size: 29744, count: 40,
    completeness: 'complete',
    ...overrides,
  }
}

export function fakeDataCenterOverview(overrides: Partial<DataCenterOverview> = {}): DataCenterOverview {
  return {
    counts: {
      Scene: 3, Vehicle: 1, Control: 1, Trajectory: 1, Sensor: 2,
      Event: 1, Log: 1, Metric: 29, Report: 1,
    },
    total: 40, totalSize: 123456, liveRun: null,
    ...overrides,
  }
}

export function fakeLineage(overrides: Partial<Lineage> = {}): Lineage {
  return {
    runId: 'run-1',
    links: [
      { key: 'project', label: '项目', status: 'present', id: 'proj-1', detail: 'P1' },
      { key: 'task', label: '任务', status: 'missing', id: null, detail: '无任务绑定该 Run' },
      { key: 'run', label: 'Run', status: 'present', id: 'run-1', detail: '状态：COMPLETED' },
      { key: 'scenarioSnapshot', label: '场景快照', status: 'present', id: 'sc-1', detail: 'City（版本 2）' },
      { key: 'algorithmVersion', label: '算法版本', status: 'missing', id: null, detail: 'Run 未绑定算法' },
      { key: 'engineVersion', label: '引擎版本', status: 'present', id: 'demo', detail: '引擎 demo（版本未记录）' },
      { key: 'vehicles', label: '车辆', status: 'present', id: null, detail: '自车模型：ferrari_488' },
      { key: 'sensors', label: '传感器', status: 'present', id: null, detail: '1 个传感器' },
      { key: 'events', label: '事件', status: 'present', id: null, detail: '2 条事件' },
      { key: 'metrics', label: '指标', status: 'present', id: 'eval-1', detail: '29 项指标（规则 v1）' },
      { key: 'evaluation', label: '测评', status: 'present', id: 'eval-1', detail: '结论 passed' },
      { key: 'report', label: '报告', status: 'present', id: 'eval-1', detail: '测评报告（规则 v1，结论 passed）' },
    ],
    missingCount: 2,
    ...overrides,
  }
}

export function fakeArchivePolicy(overrides: Partial<ArchivePolicy> = {}): ArchivePolicy {
  return {
    id: 'pol-1', scope: { type: 'all' }, retentionDays: 30, enabled: true,
    createdAt: '2026-12-01T00:00:00Z', createdBy: 'admin',
    ...overrides,
  }
}

export function fakeArchiveRecord(overrides: Partial<ArchiveRecord> = {}): ArchiveRecord {
  return {
    id: 'arch-1', runId: 'run-1', policyId: 'pol-1', taskId: null,
    scenarioId: 'sc-1', archivedAt: '2026-12-01T00:00:05Z',
    retainUntil: '2026-12-31T00:00:05Z', retentionDays: 30,
    items: [
      { category: 'Trajectory', source: 'replays/run-1', size: 29744, sha256: null, frameCount: 40, truncated: false },
      { category: 'Report', source: 'evaluations/eval-1', size: 1234, sha256: 'abc', evaluationId: 'eval-1', verdict: 'passed' },
    ],
    status: 'archived',
    ...overrides,
  }
}

export function fakeExportJob(overrides: Partial<ExportJob> = {}): ExportJob {
  return {
    id: 'job-1', scope: { runId: 'run-1' }, format: 'pdf', status: 'ready',
    fileName: 'evaluation-report.pdf', mediaType: 'application/pdf',
    fileSize: 2048, recordCount: 1, missing: [], reason: null,
    traceId: 'trace-1', createdAt: '2026-12-01T00:00:06Z', createdBy: 'admin',
    ...overrides,
  }
}

export function fakeCleanupResult(overrides: Partial<CleanupResult> = {}): CleanupResult {
  return {
    archives: { count: 1, bytes: 1234, ids: ['arch-old'] },
    exportJobs: { count: 1, bytes: 2048, ids: ['job-old'] },
    totalCount: 2, totalBytes: 3282,
    dryRun: true, executed: false,
    ...overrides,
  }
}
