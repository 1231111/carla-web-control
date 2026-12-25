import type { CanonicalDynamicsBinding, DynamicsBinding } from '../../resource-library/nativeMass'
import type { CapabilityRegistry } from '../../requirements/models/capabilityRegistry'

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

export interface TestTaskUpdateInput extends TestTaskCreateInput {
  expectedUpdatedAt?: string;
}
