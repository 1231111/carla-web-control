import type { ExecutionPreflight, RunRecord, TestTask, TestTaskCreateInput } from '../../../api'
import { sameGatewaySource, type GatewaySource } from '../../live-engine/services/engineGateway'
import { validatePreflight } from '../../tasks/stores/tasks'

export const testModes = {
  'single-ai': '单车 AI 在环', 'multi-vut': '多车云控在环', hil: '硬件在环',
} as const

export interface TaskSelection {
  input: TestTaskCreateInput
  scenarioId: string
  registryHash: string
}

const hash = (value: unknown) => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)
function equal(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false
  return Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) =>
    Object.prototype.hasOwnProperty.call(b, k) && equal(v, (b as Record<string, unknown>)[k]))
}

export function confirmTask(row: TestTask, id: string, selection: TaskSelection) {
  const { input } = selection
  if (!id || row?.id !== id || row.name !== input.name || row.projectId !== input.projectId
      || row.status !== 'draft' || row.scenarioVersionId !== input.scenarioVersionId
      || ('scenarioId' in row && row.scenarioId !== selection.scenarioId)
      || row.algorithmVersionId !== input.algorithmVersionId || row.testPlanId != null
      || !equal(row.executionConfig, input.executionConfig) || !equal(row.evaluationConfig, input.evaluationConfig)) {
    throw new Error('任务版本、内容或状态与草稿不一致，请核对任务记录')
  }
  return row
}

export interface Candidate {
  sha256: string
  gateway: NonNullable<NonNullable<ExecutionPreflight['binding']>['gateway']>
}

// Preflight is read-only. It intentionally has executionReady=false and cannot prove runtime execution.
export function candidate(report: ExecutionPreflight, task: TestTask, selection: TaskSelection,
                          source: GatewaySource | null): Candidate {
  const { checks, binding } = validatePreflight(report, task)
  const runtime = (binding?.algorithm?.snapshot.params as Record<string, unknown> | undefined)?.runtime
  const required = ['execution_target', 'simulation_snapshot', 'scene_binding', 'algorithm_binding', 'algorithm_contract',
    'gateway_available', 'gateway_connected', 'gateway_identity', 'gateway_clock', 'gateway_run_lifecycle',
    'platform_execution_transport']
  if (runtime === 'carla-sensor-rest/v1') required.push('gateway_algorithm_sensors')
  for (const key of required) {
    if (checks.filter(row => row.name === key).length !== 1) throw new Error('预检缺项或重复 · ' + key)
  }
  const blocked = checks.filter(row => !row.passed && row.name !== 'algorithm_runtime')
  if (blocked.length) throw new Error(blocked.map(row => row.name + ' · ' + row.detail).join(' / '))
  const snapshot = binding?.simulationSnapshot
  const parts = snapshot?.components
  const { input } = selection
  if (!snapshot || snapshot.schemaVersion !== 'aw-hil.run-simulation-snapshot/1' || !hash(snapshot.sha256)
      || snapshot.mode !== 'single-ai' || snapshot.productionAccepted !== false
      || snapshot.capabilityRegistry?.sha256 !== selection.registryHash
      || !binding.scene || !binding.algorithm || binding.scene.scenarioId !== selection.scenarioId
      || binding.scene.versionId !== input.scenarioVersionId || binding.algorithm.reference !== input.algorithmVersionId
      || parts?.scene?.id !== input.scenarioVersionId || parts.scene.sha256 !== binding.scene.snapshotHash
      || parts.task?.id !== task.id || !equal(parts.task.value, {
        id: task.id, projectId: task.projectId, testPlanId: null, scenarioVersionId: task.scenarioVersionId,
        algorithmVersionId: task.algorithmVersionId, executionConfig: task.executionConfig, evaluationConfig: task.evaluationConfig,
      }) || parts.evaluation?.id !== input.evaluationConfig?.ruleId
      || parts.evaluation?.version !== input.evaluationConfig?.ruleVersion
      || !equal(parts.algorithm?.value, { reference: input.algorithmVersionId, snapshotHash: binding.algorithm.snapshotHash })
      || !equal(parts.resources?.value, []) || !equal(input.executionConfig?.resourceVersions, [])) {
    throw new Error('预检快照与所选任务、场景、算法、资源、测评版本或能力注册表不一致')
  }
  const map = parts.map?.value as Record<string, unknown> | undefined
  if (!hash(map?.openDriveSha256)) throw new Error('原生场景缺少 OpenDRIVE 摘要，请更新网关并重新采集')
  const gateway = binding.gateway
  if (!gateway || !Array.isArray(gateway.sensors) || !source || !sameGatewaySource(source, gateway.source)) {
    throw new Error('当前驾驶视口的网关来源已变化或遥测过期，请核对会话后重新预检')
  }
  return { sha256: snapshot.sha256, gateway }
}

export function confirmRun(row: RunRecord, task: TestTask, selection: TaskSelection, checked: Candidate) {
  const identity = row?.executionBinding?.gateway
  if (!row?.id || row.taskId !== task.id || row.state !== 'CREATED' || row.executionTarget !== 'carla-gateway'
      || row.scenarioId !== selection.scenarioId || row.versionId !== task.scenarioVersionId
      || row.algorithmVersionId !== task.algorithmVersionId || row.simulationSnapshot?.sha256 !== checked.sha256
      || row.executionBinding?.simulationSnapshotHash !== checked.sha256 || !identity
      || row.gatewayOutcomeUnknown || row.gatewayExecution?.lease || row.gatewayExecution?.pending
      || identity.gatewayId !== checked.gateway.gatewayId || !sameGatewaySource(identity.source, checked.gateway.source)) {
    throw new Error('Run 状态或绑定与预检不一致')
  }
  return row
}
