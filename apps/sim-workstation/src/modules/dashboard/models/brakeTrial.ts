import { api } from '../api/index'
import { type TestTask, type ExecutionPreflight } from '../../tasks/contracts/index'
import { type RunRecord } from '../../simulation/contracts/index'
import { type ManagedResource } from '../../resource-library/contracts/index'
import { fetchEngineGateway } from '../../live-engine/services/engineGateway'
import { dynamicsBindingForVehicle, singleDynamicsBinding, type DynamicsBinding } from '../../resource-library/nativeMass'

const pad = '956790bf351dd7c6266436371579c42dc8ae6cdba158f6ae86c351de21808914'
const model = 'vehicle.tesla.model3'
const params = { runtime: 'carla-emergency-stop/v1', targetSpeedKmh: 60, maxSteps: 240 }
export const phaseLabel: Record<string, string> = {
  accelerate: '加速', stabilize: '稳速', brake: '制动', stopped: '停车确认', 'safe-stop': '保护停止',
}
export function vehicleProfile(r: ManagedResource) {
  const p = r.config.nativePhysics as Record<string, unknown> | undefined
  return r.type === 'vehicle' && p?.blueprintId === model &&
    ['aw-hil.native-mass/1', 'aw-hil.native-dynamics/2'].includes(String(p.schemaVersion))
}
export function trialConfig(r?: RunRecord | null) {
  const task = r?.simulationSnapshot?.components?.task?.value as TestTask | undefined
  return task?.executionConfig?.brakeTest?.schemaVersion === 'aw-hil.stop-test/1' ? task : null
}
export function checkTrial(report: ExecutionPreflight, taskId: string, baseline: string | null) {
  const blocked = report.checks.find(c => !c.passed && c.name !== 'algorithm_runtime')
  if (blocked) throw new Error('预检未通过 · ' + blocked.name + ' · ' + blocked.detail)
  const required = ['simulation_snapshot', 'scene_binding', 'algorithm_binding', 'algorithm_contract',
    'gateway_available', 'gateway_connected', 'gateway_identity', 'gateway_clock',
    'gateway_run_lifecycle', 'platform_execution_transport']
  if (required.some(key => !report.checks.some(c => c.name === key && c.passed === true)))
    throw new Error('预检信息不完整，未创建运行记录')
  const s = report.binding?.simulationSnapshot
  const cfg = (s?.components.task?.value as TestTask)?.executionConfig
  if (!s || !/^[0-9a-f]{64}$/.test(s.sha256) || s.components.task.id !== taskId
      || (s.components.map.value as { openDriveSha256?: string })?.openDriveSha256 !== pad
      || (s.components.vehicle.value as { typeId?: string })?.typeId !== model
      || cfg?.brakeTest?.schemaVersion !== 'aw-hil.stop-test/1' || cfg.brakeTest.baselineRunId !== baseline)
    throw new Error('工况、基准或车辆与任务快照不一致')
  return s.sha256
}

export async function prepareTrial(input: {
  name: string; projectId: string; baseline: string | null
  /** 正式制动任务必须冻结绑定动力学档案（含历史版复现）。 */
  dynamicsBinding: DynamicsBinding | null
  ruleId: string; ruleVersion: string
}, progress: (text: string, taskId?: string) => void, signal: AbortSignal) {
  if (!input.dynamicsBinding) throw new Error('未绑定动力学档案：正式制动任务必须绑定动力学档案（冻结版本）后才能创建')
  const { session } = await fetchEngineGateway(signal)
  if (!session.connected || !session.source.egoId) throw new Error('请先在驾驶画面创建 Model 3 并确认传感器')
  const expectedGateway = { gatewayId: session.gatewayId, source: session.source,
    sensors: session.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) }
  progress('正在核对原生场地和车辆')
  const scene = await api.nativeCapture({ name: input.name, expectedGateway }, signal)
  if (!scene.currentVersionId || (scene.snapshot.map as { opendriveSha256: string })?.opendriveSha256 !== pad ||
      (scene.snapshot.ego as { typeId: string })?.typeId !== model)
    throw new Error('当前场地或车辆不匹配。请先加载专用直道并在驾驶画面创建 Model 3')
  const algorithms = (await api.listRunAlgorithms(signal)).algorithms
  const algorithm = algorithms.find(a => a.type === 'control' && a.protocol === 'none' && a.params &&
    Object.keys(a.params).length === 3 && Object.entries(params).every(([k, v]) => a.params[k] === v))
    ?? await api.createAlgorithm({ name: 'Model 3 · 60 km/h 制动诊断', type: 'control', protocol: 'none', params,
      contract: { input: { vehicleState: { type: 'object' } }, output: { control: { type: 'object' } } } }, signal)
  const binding = input.dynamicsBinding
  const task = await api.createTestTask({ projectId: input.projectId, name: input.name,
    scenarioVersionId: scene.currentVersionId, algorithmVersionId: algorithm.id + '@v' + algorithm.version,
    evaluationConfig: { ruleId: input.ruleId, ruleVersion: input.ruleVersion },
    executionConfig: { executionTarget: 'carla-gateway', mode: 'single-ai',
      dynamicsBinding: singleDynamicsBinding(binding), resourceVersions: [binding],
      brakeTest: { schemaVersion: 'aw-hil.stop-test/1', baselineRunId: input.baseline } } }, signal)
  progress('正在核对任务与网关预检', task.id)
  const stored = await api.getTestTask(task.id, signal)
  if (stored.id !== task.id || stored.projectId !== input.projectId || stored.scenarioVersionId !== scene.currentVersionId ||
      stored.executionConfig.brakeTest?.baselineRunId !== input.baseline || stored.algorithmVersionId !== task.algorithmVersionId ||
      JSON.stringify(dynamicsBindingForVehicle(stored.executionConfig as Record<string, unknown>)) !== JSON.stringify(binding))
    throw new Error('已保存的任务绑定不一致')
  const hash = checkTrial(await api.getTestTaskPreflight(task.id, signal), task.id, input.baseline)
  progress('预检完成，正在绑定 Run', task.id)
  const record = await api.createGatewayRun({ taskId: task.id, expectedGateway, expectedSimulationSnapshotHash: hash }, signal)
  if (record.taskId !== task.id || record.simulationSnapshot?.sha256 !== hash || !trialConfig(record))
    throw new Error('运行记录与已确认的快照不匹配，请核对当前 Run')
  return record
}
