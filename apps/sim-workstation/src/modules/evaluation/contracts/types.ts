import type { BodyVelocitySummary } from '../../simulation/models/bodyVelocity'
import type { TrafficCoverage } from '../../simulation/models/trafficPlan'
import type { SensorFaultCoverage } from '../../simulation/models/sensorFaultEvidence'
import type { DynamicsEvidenceInput, DynamicsReport, MassReceipts } from '../../resource-library/nativeMass'
import type { CapabilityRegistry } from '../../requirements/models/capabilityRegistry'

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

export interface EvaluationRule {
  id: string; version: string; metrics: string[]; required: string[];
  note: string; createdAt: string; updatedAt: string;
}

export interface RuleCreateInput { metrics: string[]; required?: string[]; note?: string }

export interface EvaluationMetricResult {
  metricId: string; metricVersion: number; name: string; category: string;
  value: number | null; unit: string; threshold: number; rule: MetricRule;
  result: MetricResult; dataStatus: MetricDataStatus; detail: string; dataSource: string;
}

export interface Evaluation {
  emergencyStop?: import('../../dashboard/models/brakeReport').BrakeReportData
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
    brakeStatus?: import('../../dashboard/models/brakeReport').BrakeReportData['status'];
    counts: { passed: number; failed: number; inconclusive: number } | null;
    ruleVersion: string | null; createdAt: string | null }[];
  evaluatedRuns: number; totalRuns: number;
}
