import type { ExecutionPreflight, RunSimulationSnapshot, TestTask, TestTaskCreateInput } from '../../tasks/contracts/index'
import type { RunRecord } from '../../simulation/contracts/index'
import { sameGatewaySource, type GatewaySource } from '../../live-engine/services/engineGateway'
import { validatePreflight } from '../../tasks/stores/tasks'
import { dynamicsBindingForVehicle, readDynamics, readMass } from '../../resource-library/nativeMass'
import { faultChannel, readFault } from './sensorFault'
import { checkTrafficDraws, readTrafficPlan, type TrafficDraw } from '../../simulation/models/trafficPlan'

export const testModes = {
  'single-ai': '单车 AI 在环', 'multi-vut': '多车云控在环', hil: '硬件在环',
} as const

export interface TaskSelection {
  input: TestTaskCreateInput
  scenarioId: string
  registryHash: string
}

const hash = (value: unknown) => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)
export function matchedResources(rows: unknown, refs: unknown, vehicle: unknown) {
  // 正式任务必须冻结绑定恰一份动力学档案；空绑定/多份都拒绝。
  if (!Array.isArray(rows) || !Array.isArray(refs) || rows.length !== 1 || refs.length !== 1) return false
  const row = rows[0]
  const profile = readMass(row?.value)
  if (!readDynamics(row?.value)) return false
  return !!profile && typeof vehicle === 'object' && vehicle !== null && 'typeId' in vehicle
    && profile.blueprintId === vehicle.typeId && row.kind === 'vehicle' && typeof row.id === 'string'
    && !!row.id && Number.isSafeInteger(row.version) && row.version > 0 && hash(row.sha256)
    && equal(refs, [{ type: 'vehicle', id: row.id, version: row.version }])
}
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
  if ('faults' in row.executionConfig) readFault(row.executionConfig.faults)
  if (!dynamicsBindingForVehicle(row.executionConfig as Record<string, unknown>)) {
    throw new Error('未绑定动力学档案：正式任务必须冻结绑定动力学档案版本')
  }
  if ('trafficPlan' in row.executionConfig) {
    const cfg = row.executionConfig
    readTrafficPlan(cfg.trafficPlan)
    if (cfg.mode !== 'single-ai' || cfg.executionTarget !== 'carla-gateway' || 'faults' in cfg
      || ('resourceIds' in cfg && !equal(cfg.resourceIds, []))
      || (cfg.resourceVersions as unknown[]).length !== 1) {
      throw new Error('同场交通不可与其他模式、传感器/环境附加资源或传感器故障混用（动力学档案为必填绑定）')
    }
  }
  return row
}

export interface Candidate {
  sha256: string
  gateway: NonNullable<NonNullable<ExecutionPreflight['binding']>['gateway']>
  faultHash?: string
  trafficHash?: string
  behaviorHash?: string
  trafficDecisions?: TrafficDraw[]
}

function trafficBinding(task: TestTask, snapshot: RunSimulationSnapshot) {
  const parts = snapshot.components
  const expected = task.executionConfig.trafficPlan
  const recorded = parts.traffic?.value
  const saved = parts.task?.value as { executionConfig?: TestTask['executionConfig'] } | undefined
  if (expected === undefined && saved?.executionConfig?.trafficPlan === undefined
      && (recorded == null || Array.isArray(recorded))) return {}
  const plan = readTrafficPlan(expected)
  if (snapshot.mode !== 'single-ai' || !hash(parts.traffic?.sha256) || !hash(parts.behaviors?.sha256)
    || parts.traffic.version !== parts.scene?.version || parts.behaviors.version !== parts.scene?.version
    || !equal(recorded, plan) || !equal(saved?.executionConfig?.trafficPlan, plan)
    || parts.faults?.value != null
    || !matchedResources(parts.resources?.value, expected && task.executionConfig.resourceVersions, parts.vehicle?.value)) {
    throw new Error('同场交通快照与任务计划或动力学绑定不一致')
  }
  return { trafficHash: parts.traffic.sha256, behaviorHash: parts.behaviors.sha256,
    trafficDecisions: checkTrafficDraws(plan, parts.behaviors.value) }
}

function verifyFault(task: TestTask, snapshot: RunSimulationSnapshot, binding: NonNullable<ExecutionPreflight['binding']>) {
  const parts = snapshot.components
  const expected = task.executionConfig.faults
  const recorded = parts.faults?.value
  const saved = parts.task?.value as { executionConfig?: TestTask['executionConfig'] } | undefined
  if (expected === undefined && recorded == null && saved?.executionConfig?.faults === undefined) return
  const plan = readFault(expected)
  const params = binding.algorithm?.snapshot?.params as Record<string, unknown> | undefined
  const kinds = params?.sensors
  const channels = parts.sensors?.value as { nativeSensors?: unknown } | undefined
  const execution = parts.execution?.value as { sensorAlgorithmKinds?: unknown } | undefined
  const parent = binding.gateway?.source.egoId
  const identity = faultChannel(binding.gateway?.sensors, plan.kind, parent)
  if (!hash(parts.faults?.sha256) || !equal(recorded, plan) || !equal(saved?.executionConfig?.faults, plan)
      || snapshot.mode !== 'single-ai' || params?.runtime !== 'carla-sensor-rest/v1'
      || !Array.isArray(kinds) || !kinds.includes(plan.kind) || !equal(kinds, execution?.sensorAlgorithmKinds)
      || !identity || !equal(identity, faultChannel(channels?.nativeSensors, plan.kind, parent))) {
    throw new Error('传感器故障计划、算法输入与原生传感器身份不一致')
  }
  return parts.faults.sha256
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
    if (checks.filter(row => row.name === key).length !== 1) throw new Error('预检缺项或重复，请重新预检。')
  }
  const blocked = checks.filter(row => !row.passed && row.name !== 'algorithm_runtime')
  if (blocked.length) {
    const labels: Record<string, string> = {
      execution_target: '执行目标', simulation_snapshot: '运行快照', scene_binding: '场景绑定',
      algorithm_binding: '算法绑定', algorithm_contract: '算法契约', gateway_available: '网关接口',
      gateway_connected: '引擎连接', gateway_identity: '世界与传感器来源', gateway_clock: '真实时钟新鲜度',
      gateway_run_lifecycle: '运行控制能力', platform_execution_transport: '平台执行链路',
      gateway_algorithm_sensors: '算法传感器输入', algorithm_runtime: '算法运行环境',
    }
    const detail = blocked.map(row => row.detail).find(text => /[\u4e00-\u9fff]/.test(text || '') && !/CARLA|OpenDRIVE|_/.test(text || ''))
    throw new Error('预检未通过：' + blocked.map(row => labels[row.name] || '预检项目').join('、')
      + (detail ? '。' + detail : '。请确认仿真引擎与网关已连接后重试。'))
  }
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
      || !matchedResources(parts.resources?.value, input.executionConfig?.resourceVersions, parts.vehicle?.value)) {
    throw new Error('预检快照与所选任务、场景、算法、资源、测评版本或能力注册表不一致')
  }
  const map = parts.map?.value as Record<string, unknown> | undefined
  if (!hash(map?.openDriveSha256)) throw new Error('原生场景缺少 OpenDRIVE 摘要，请更新网关并重新采集')
  const gateway = binding.gateway
  if (!gateway || !Array.isArray(gateway.sensors) || !source || !sameGatewaySource(source, gateway.source)) {
    throw new Error('当前驾驶视口的网关来源已变化或遥测过期，请核对会话后重新预检')
  }
  return { sha256: snapshot.sha256, gateway, faultHash: verifyFault(task, snapshot, binding), ...trafficBinding(task, snapshot) }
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
  if (verifyFault(task, row.simulationSnapshot, row.executionBinding) !== checked.faultHash
      || (checked.faultHash && !equal(identity.sensors, checked.gateway.sensors))) {
    throw new Error('Run 传感器故障计划或设备与预检结果不一致')
  }
  const binding = trafficBinding(task, row.simulationSnapshot)
  if (binding.trafficHash !== checked.trafficHash || binding.behaviorHash !== checked.behaviorHash
    || !equal(binding.trafficDecisions, checked.trafficDecisions)) throw new Error('Run 同场交通与预检结果不一致')
  return row
}
