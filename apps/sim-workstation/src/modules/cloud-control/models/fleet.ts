import type { CapabilityRegistry } from '../../requirements/models/capabilityRegistry'
import type { TestTask } from '../../tasks/contracts/index'
import {
  dynamicsBindingForVehicle, perVehicleDynamicsBinding, readCanonicalDynamicsBinding,
  readDynamicsBinding, type CanonicalDynamicsBinding, type DynamicsBinding,
  type DynamicsEvidenceInput, type DynamicsReport,
} from '../../resource-library/nativeMass'
import { readTrafficPlan, sameTraffic, type TrafficPlan, type TrafficFrame, type TrafficCoverage,
  type TrafficPreparation, type TrafficCleanup } from '../../simulation/models/trafficPlan'

export const cloudVersion = 'aw-hil.cloud-control/1'
export const policyVersion = 'aw-hil.cooperative/1'
export const evaluationId = 'aw-hil.fleet-evaluation/1'
export const vehicles = ['V1', 'V2', 'V3', 'V4'] as const
export const models = { 'vehicle.tesla.model3': '纯电轿车', 'vehicle.nissan.patrol': '越野型多用途车' }
export const conditions = {
  position: '伪造 X 坐标', positionY: '伪造 Y 坐标', speed: '伪造速度', timestamp: '时间戳跳变',
  duplicate: '重复报文', delay: '延迟', drop: '丢包', reorder: '乱序', disconnect: '断连恢复', conflict: '多车位置冲突',
}
export type Blueprint = keyof typeof models
export type Vut = typeof vehicles[number]
export type Condition = keyof typeof conditions
export const bounds: Partial<Record<Condition, { unit: string; min: number; max: number; integer?: boolean }>> = {
  position: { unit: 'm', min: -1e6, max: 1e6 }, positionY: { unit: 'm', min: -1e6, max: 1e6 },
  speed: { unit: 'm/s', min: -1000, max: 1000 },
  timestamp: { unit: 'ms', min: 0, max: Number.MAX_SAFE_INTEGER, integer: true },
  delay: { unit: 'ms', min: 1, max: 60000, integer: true },
}
export interface Injection { kind: Condition; vutId: Vut; step: number; value: number }
export interface FleetDynamicsBinding { vutId: Vut; resourceVersion: DynamicsBinding }
export type FleetConfig = {
  mode: 'multi-vut'
  executionTarget: 'carla-gateway'
  cloudControl: { cloudVersion: typeof cloudVersion; policyVersion: typeof policyVersion; steps: number; blueprints: Blueprint[] }
  bsm: Injection | null
  /** 后端统一绑定（per-vehicle V1–V4 逐车冻结；统一档案展开后保存）。 */
  dynamicsBinding: CanonicalDynamicsBinding
  trafficPlan?: TrafficPlan
}
/** 统一档案展开为四车绑定（语义：四车共用同一冻结版本）。 */
export const expandUnifiedDynamicsBinding = (binding: DynamicsBinding): FleetDynamicsBinding[] =>
  vehicles.map(vutId => ({ vutId, resourceVersion: { ...binding } }))
export const fleetBindingRows = (config: FleetConfig): FleetDynamicsBinding[] =>
  vehicles.map(vutId => ({
    vutId, resourceVersion: dynamicsBindingForVehicle(
      config as unknown as Record<string, unknown>, vutId)!,
  }))
export function checkDynamicsBindings(value: unknown): FleetDynamicsBinding[] {
  if (!Array.isArray(value) || value.length !== vehicles.length) {
    throw new Error('未绑定动力学档案：云控四车每辆都必须冻结绑定动力学档案（统一档案或每车档案）')
  }
  const seen = new Set<string>()
  for (const item of value) {
    const row = item as FleetDynamicsBinding
    if (!row || Object.keys(row).length !== 2 || !vehicles.includes(row.vutId) || seen.has(row.vutId)
      || !readDynamicsBinding(row.resourceVersion)) {
      throw new Error('云控动力学绑定须为 V1–V4 各一份车辆档案冻结版本')
    }
    seen.add(row.vutId)
  }
  return value as FleetDynamicsBinding[]
}
interface World {
  worldId: string; gatewayId: string; scenarioVersionId: string; map: { nativeName: string; opendriveSha256: string }
}
export type Readiness = { ready: false; reason: string } | (World & {
  ready: true; reason: string; mode: 'isolated'; cloudVersion: typeof cloudVersion; policyVersion: typeof policyVersion
})
export interface FleetSnapshot extends World {
  schemaVersion: 'aw-hil.fleet-snapshot/1'
  mode: 'multi-vut'
  taskId: string
  projectId: string
  sha256: string
  executionConfig: FleetConfig
  evaluation: { id: typeof evaluationId }
  capabilityRegistry: CapabilityRegistry
  productionAccepted: false
}
export interface FleetPreflight {
  ready: boolean
  reason: string
  binding?: { simulationSnapshot: FleetSnapshot } | null
}
export interface FleetReport {
  steps: number; commands: number; acknowledged: number; alerts: number
  restored: boolean; complete: boolean; productionAccepted: false
  dynamicsEvidence?: DynamicsEvidenceInput
  dynamicsReport?: DynamicsReport
  dynamicsApplication?: { status: string }
  injectionChanged: boolean | null; anomalyDetected: boolean | null; recovered: boolean | null
  framesSha256: string
  vehicles: { vutId: Vut; actorId: number | null; distanceM: number; speedRmseMps: number | null }[]
}
export const states = { CREATED: '待启动', RUNNING: '运行中', UNKNOWN: '待对账', STOPPED: '已停止', FAILED: '失败' }
export interface FleetRun {
  id: string; runId: string; taskId: string; state: keyof typeof states; reason: string
  simulationSnapshot: FleetSnapshot; completedSteps: number; report: FleetReport | null; stopRequested?: boolean
  dynamicsEvidence?: DynamicsEvidenceInput
  dynamicsReport?: DynamicsReport
}
export interface Bsm {
  vutId: Vut; seq: number; frame: number; timestampMs: number; x: number; y: number; speedMps: number; yawDeg: number
}
export const commands = { proceed: '通行', yield: '让行', stop: '停车', follow: '跟车' }
export interface FleetFrame {
  trafficFrame?: TrafficFrame
  step: number; frame: number; inputFrame: number; simulationTime: number; status: 'normal' | 'degraded'
  vehicles: {
    vutId: Vut; actorId: number; x: number; y: number; speedMps: number; speedErrorMps: number
    bsm: Bsm; acknowledged: boolean; control: { throttle: number; brake: number; steer: number }
    command: { id: string; commandId: string; vutId: Vut; frame: number; action: keyof typeof commands; reason: string
      targetSpeedMps: number; followingDistanceM: number; routeOffsetM: number; priority: number }
  }[]
  alerts: string[]
  injection: (Injection & { before: Bsm; after: Bsm | null }) | null
}
export interface FleetReplay {
  trafficCoverage?: TrafficCoverage
  preparation?: { trafficPreparation?: TrafficPreparation }
  cleanup?: { trafficCleanup?: TrafficCleanup }
  frames: FleetFrame[]; total: number; report: FleetReport | null; simulationSnapshot: FleetSnapshot
}

const id = (v: unknown) => typeof v === 'string' && v.trim().length > 0
const hash = (v: unknown) => typeof v === 'string' && /^[0-9a-f]{64}$/.test(v)
const integer = (v: number, low = 0, high = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(v) && v >= low && v <= high
const owns = (o: object, k: string) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(o, k)
function validWorld(w: World) {
  return typeof w.worldId === 'string' && /^\d{1,20}$/.test(w.worldId)
    && (w.worldId.length < 20 || w.worldId <= '18446744073709551615')
    && /^[0-9a-f-]{36}$/.test(w.gatewayId) && /^fleet-map-[0-9a-f]{64}$/.test(w.scenarioVersionId)
    && id(w.map?.nativeName) && hash(w.map?.opendriveSha256)
}
export function checkReadiness(value: Readiness) {
  if (typeof value?.ready !== 'boolean' || typeof value.reason !== 'string' || (value.ready &&
    (value.mode !== 'isolated' || value.cloudVersion !== cloudVersion || value.policyVersion !== policyVersion || !validWorld(value)))) {
    throw new Error('无法确认隔离环境、服务版本或地图身份')
  }
  return value
}
export function checkConfig(value: unknown): FleetConfig {
  const raw = value as FleetConfig & { dynamicsBindings?: FleetDynamicsBinding[] }
  const canonical = readCanonicalDynamicsBinding(raw?.dynamicsBinding)
  const legacy = !canonical && raw?.dynamicsBindings
    ? perVehicleDynamicsBinding(checkDynamicsBindings(raw.dynamicsBindings)) : null
  const binding = canonical ?? legacy
  if (!binding || binding.mode !== 'per-vehicle') {
    throw new Error('未绑定动力学档案：云控四车每辆都必须冻结绑定动力学档案（统一档案或每车档案）')
  }
  const { dynamicsBindings: _legacy, ...rest } = raw ?? {}
  const row = { ...rest, dynamicsBinding: binding } as FleetConfig
  const c = row?.cloudControl
  if (row?.mode !== 'multi-vut' || row.executionTarget !== 'carla-gateway' || !c || c.cloudVersion !== cloudVersion
    || c.policyVersion !== policyVersion || Object.keys(row).length !== (owns(row, 'trafficPlan') ? 6 : 5) || Object.keys(c).length !== 4
    || !Array.isArray(c.blueprints) || c.blueprints.length !== vehicles.length || !c.blueprints.every(b => owns(models, b))) {
    throw new Error('需要绑定隔离云控、协同策略和四辆支持的车型')
  }
  if (!integer(c.steps, 12, 240)) throw new Error('闭环步数须为 12–240 的整数')
  if (owns(row, 'trafficPlan')) readTrafficPlan(row.trafficPlan)
  const b = row.bsm
  if (b !== null) {
    if (!b || Object.keys(b).length !== 4 || !owns(conditions, b.kind) || !vehicles.includes(b.vutId)
        || !integer(b.step, 3, c.steps - 3)) throw new Error('请选择目标 VUT，注入步须为 3–' + (c.steps - 3) + ' 的整数')
    const limit = bounds[b.kind]
    if (!Number.isFinite(b.value) || (limit ? b.value < limit.min || b.value > limit.max
      || (limit.integer && !Number.isSafeInteger(b.value)) : b.value !== 0)) throw new Error('注入值或精度超出范围')
  }
  return row
}
export function injectionLabel(b: Injection | null) {
  if (!b) return '正常运行，无注入'
  const limit = bounds[b.kind]
  return [b.vutId, '第 ' + b.step + ' 步', conditions[b.kind], ...(limit ? [b.value + ' ' + limit.unit] : [])].join(' · ')
}
export function checkTask(task: TestTask, taskId: string, expected?: {
  name: string; projectId: string; scenarioVersionId: string; executionConfig: FleetConfig
}) {
  if (!id(taskId) || task?.id !== taskId || !id(task.projectId) || !id(task.name) || !id(task.scenarioVersionId)
    || task.algorithmVersionId != null || task.evaluationConfig?.id !== evaluationId || task.testPlanId != null
    || task.status !== 'draft' || (expected && (task.name !== expected.name
      || task.projectId !== expected.projectId || task.scenarioVersionId !== expected.scenarioVersionId
      || !sameConfig(checkConfig(task.executionConfig), expected.executionConfig)))) {
    throw new Error('四车任务内容或状态不匹配，请核对任务记录')
  }
  checkConfig(task.executionConfig)
  return task
}
function sameConfig(a: FleetConfig, b: FleetConfig) {
  return a.cloudControl.steps === b.cloudControl.steps && a.cloudControl.blueprints.every((v, i) => v === b.cloudControl.blueprints[i])
    && vehicles.every(vutId => {
      const left = dynamicsBindingForVehicle(a as unknown as Record<string, unknown>, vutId)
      const right = dynamicsBindingForVehicle(b as unknown as Record<string, unknown>, vutId)
      return !!left && !!right && left.type === right.type && left.id === right.id && left.version === right.version
    })
    && sameTraffic(a.trafficPlan, b.trafficPlan)
    && a.bsm?.kind === b.bsm?.kind && a.bsm?.step === b.bsm?.step && a.bsm?.vutId === b.bsm?.vutId && a.bsm?.value === b.bsm?.value
}
function checkSnapshot(s: FleetSnapshot) {
  if (s?.schemaVersion !== 'aw-hil.fleet-snapshot/1' || s.mode !== 'multi-vut' || !validWorld(s)
    || !id(s.taskId) || !id(s.projectId) || !hash(s.sha256) || !hash(s.capabilityRegistry?.sha256)
    || s.evaluation?.id !== evaluationId || s.productionAccepted !== false) throw new Error('四车快照身份或版本异常')
  checkConfig(s.executionConfig)
}
function sameWorld(a: World, b: World) {
  return a.worldId === b.worldId && a.gatewayId === b.gatewayId && a.scenarioVersionId === b.scenarioVersionId
    && a.map.nativeName === b.map.nativeName && a.map.opendriveSha256 === b.map.opendriveSha256
}
export function checkPreflight(response: FleetPreflight, task: TestTask, world?: Readiness, registryHash?: string) {
  if (response?.ready !== true || !response.binding) throw new Error(response?.reason || '云控预检未就绪')
  const s = response.binding.simulationSnapshot
  checkSnapshot(s)
  if (s.taskId !== task.id || s.projectId !== task.projectId || s.scenarioVersionId !== task.scenarioVersionId
    || !sameConfig(s.executionConfig, checkConfig(task.executionConfig))
    || (world && (!world.ready || !sameWorld(s, world))) || (registryHash && s.capabilityRegistry.sha256 !== registryHash)) {
    throw new Error('预检快照与任务、隔离会话或能力版本不一致')
  }
  return s
}
function requireSnapshot(snapshot: FleetSnapshot, expected: FleetSnapshot) {
  if (snapshot.sha256 !== expected.sha256 || !sameWorld(snapshot, expected) || snapshot.taskId !== expected.taskId
    || snapshot.projectId !== expected.projectId || snapshot.capabilityRegistry.sha256 !== expected.capabilityRegistry.sha256
    || !sameConfig(snapshot.executionConfig, expected.executionConfig)) throw new Error('四车 Run 快照与绑定不一致')
}
export function checkRun(row: FleetRun, runId?: string, expected?: FleetSnapshot) {
  if (!id(row?.id) || row.id !== row.runId || (runId !== undefined && runId !== row.id)
    || !owns(states, row.state) || row.taskId !== row.simulationSnapshot?.taskId) throw new Error('四车 Run 身份或状态不一致')
  const s = row.simulationSnapshot
  checkSnapshot(s)
  if (expected) requireSnapshot(s, expected)
  const steps = s.executionConfig.cloudControl.steps
  if (!integer(row.completedSteps, 0, steps)) throw new Error('四车已执行步数无效')
  const r = row.report
  if (r !== null && (!r || !integer(r.steps, 0, steps) || !integer(r.commands, 0, steps * 4)
    || !integer(r.acknowledged, 0, r.commands) || !integer(r.alerts) || typeof r.restored !== 'boolean'
    || typeof r.complete !== 'boolean' || r.productionAccepted !== false || !hash(r.framesSha256)
    || r.steps !== row.completedSteps || !Array.isArray(r.vehicles) || r.vehicles.length !== vehicles.length
    || !vehicles.every(v => r.vehicles.filter(it => it?.vutId === v).length === 1)
    || r.vehicles.some(v => !Number.isFinite(v.distanceM) || v.distanceM < 0 || (r.steps > 0
      && (!Number.isFinite(v.speedRmseMps) || v.speedRmseMps! < 0 || !integer(v.actorId!, 1))))
    || r.steps > 0 && new Set(r.vehicles.map(v => v.actorId)).size !== vehicles.length
    || [r.injectionChanged, r.anomalyDetected, r.recovered].some(v => s.executionConfig.bsm ? typeof v !== 'boolean' : v !== null)
    || (r.complete && (row.state !== 'STOPPED' || r.steps !== steps || row.completedSteps !== steps || !r.restored
      || r.injectionChanged === false || r.commands !== steps * 4 || r.acknowledged !== r.commands)))) throw new Error('四车归档步数、指令、回执或恢复状态不一致')
  return row
}

/** Validate the displayed native frame and its four distinct BSM → command → actor associations. */
export function checkPage(page: FleetReplay, run: FleetRun, offset: number, limit: number) {
  checkSnapshot(page?.simulationSnapshot)
  requireSnapshot(page.simulationSnapshot, run.simulationSnapshot)
  if (!integer(page.total) || page.total !== run.completedSteps || !Array.isArray(page.frames)
    || page.frames.length !== Math.min(limit, page.total - offset)
    || (!!page.report !== !!run.report) || (run.report && Object.entries(run.report).some(([key, value]) =>
      key === 'vehicles' ? !Array.isArray(page.report?.vehicles) || page.report.vehicles.length !== 4
        || run.report!.vehicles.some(v => !page.report!.vehicles.some(other => v.vutId === other.vutId
          && v.actorId === other.actorId && v.distanceM === other.distanceM && v.speedRmseMps === other.speedRmseMps))
        : page.report?.[key as keyof FleetReport] !== value))) throw new Error('回放范围或已归档报告不匹配')
  let previous: FleetFrame | undefined
  const planned = run.simulationSnapshot.executionConfig.bsm
  const traffic = run.simulationSnapshot.executionConfig.trafficPlan
  if (page.trafficCoverage && !sameTraffic(traffic, readTrafficPlan(page.trafficCoverage.plan))
    || !traffic && (page.preparation?.trafficPreparation || page.cleanup?.trafficCleanup)) {
    throw new Error('同场交通归档计划与四车任务不一致')
  }
  const actors = new Map<Vut, number>()
  page.frames.forEach((row, i) => {
    if (row?.step !== offset + i + 1 || !integer(row.inputFrame) || row.frame !== row.inputFrame + 1
      || !Number.isFinite(row.simulationTime) || previous && (row.inputFrame !== previous.frame
        || row.simulationTime <= previous.simulationTime) || !['normal', 'degraded'].includes(row.status)
      || !Array.isArray(row.alerts) || row.alerts.some(a => !id(a)) || !Array.isArray(row.vehicles) || row.vehicles.length !== 4
      || row.status !== (row.alerts.length ? 'degraded' : 'normal')) {
      throw new Error('四车回放时序、状态或车辆数量异常')
    }
    const ids = new Set<string>(), seen = new Set<string>()
    for (const v of row.vehicles) {
      const b = v?.bsm, c = v?.command, u = v?.control
      if (!vehicles.includes(v?.vutId) || seen.has(v.vutId) || !integer(v.actorId, 1)
        || actors.has(v.vutId) && actors.get(v.vutId) !== v.actorId || b?.vutId !== v.vutId || b.frame !== row.inputFrame
        || c?.vutId !== v.vutId || c.frame !== row.inputFrame || !id(c.commandId) || ids.has(c.commandId)
        || !owns(commands, c.action) || !integer(c.priority, 1, 4) || v.acknowledged !== true
        || c.commandId !== [run.id, row.inputFrame, v.vutId].join('.') || c.id !== c.commandId
        || run.report?.vehicles.find(item => item.vutId === v.vutId)?.actorId !== v.actorId
        || row.status === 'degraded' && (c.action !== 'stop' || u?.brake !== 1 || u?.throttle !== 0 || c.targetSpeedMps !== 0)
        || b.seq !== row.step || !integer(b.timestampMs) || Math.abs(v.speedMps - c.targetSpeedMps - v.speedErrorMps) > 1e-6
        || ![b.x, b.y, b.speedMps, b.yawDeg, v.x, v.y, v.speedMps, v.speedErrorMps, c.targetSpeedMps,
          c.followingDistanceM, c.routeOffsetM, u?.throttle, u?.brake, u?.steer].every(Number.isFinite)) {
        throw new Error('车辆身份、输入时钟、调度指令或控制回执异常')
      }
      ids.add(c.commandId)
      seen.add(v.vutId)
      actors.set(v.vutId, v.actorId)
    }
    if (new Set(actors.values()).size !== 4) throw new Error('四车原生 Actor 身份重复')
    const obs = row.trafficFrame
    if (obs && (!traffic || obs.frame !== row.frame || obs.step !== row.step || !Array.isArray(obs.actors)
      || obs.actors.length !== traffic.actors.length || obs.actors.some((a, j) => a?.id !== traffic.actors[j].id
        || a.blueprint !== traffic.actors[j].blueprint || [...actors.values()].includes(a.actorId)
        || page.trafficCoverage && page.trafficCoverage.actors[j]?.actorId !== a.actorId))
      || !obs && page.trafficCoverage?.status === 'verified') throw new Error('同场交通原生帧或参与者身份异常')
    const e = row.injection
    if (planned && planned.step === row.step) {
      const original = row.vehicles.find(v => v.vutId === planned.vutId)!.bsm
      if (!e || e.step !== row.step || e.kind !== planned.kind || e.vutId !== planned.vutId || e.value !== planned.value
        || Object.entries(original).some(([key, value]) => e.before?.[key as keyof Bsm] !== value)
        || (e.after !== null && e.after?.vutId !== e.vutId)) throw new Error('BSM 注入回执与计划或原始报文不一致')
    } else if (e !== null) throw new Error('出现未绑定的 BSM 注入回执')
    previous = row
  })
  return page
}

/** Why a CREATED four-VUT run cannot start yet, in plain words with the next
 * step; null means it can start. Single source for the start gate so the
 * disabled button and its explanation never drift apart. */
export function fleetStartBlocker(input: {
  busy: boolean; uncertain: boolean; error: string
  run?: FleetRun; world?: Readiness; unavailable?: string
}): string | null {
  const { busy, uncertain, error, run, world } = input
  if (uncertain) return '执行结果未知，禁止重复下发。下一步：点「只读对账」核对当前状态。'
  if (error) return '记录读取异常，状态未核实。下一步：点「重读记录」后再启动。'
  if (busy) return '正在核对服务与运行记录，核对完成后再启动。'
  if (!run) return '尚无选中的四车 Run。下一步：先配置四车任务并预检，生成待启动 Run。'
  if (run.state !== 'CREATED') return `该 Run 已是「${states[run.state]}」，不能再次启动。下一步：查看绑定任务或测评报告，或配置新的四车任务。`
  if (run.completedSteps) return '该 Run 已执行过步数，不能从头启动。下一步：配置新的四车任务重新预检。'
  if (!world?.ready) {
    return `隔离云控服务未就绪${input.unavailable || world?.reason ? `：${input.unavailable || world?.reason}` : ''}。下一步：启动隔离云控服务与空世界后，点「刷新服务与记录」重新核对。`
  }
  const s = run.simulationSnapshot
  if (world.worldId !== s.worldId || world.gatewayId !== s.gatewayId
    || world.map.opendriveSha256 !== s.map.opendriveSha256
    || world.scenarioVersionId !== s.scenarioVersionId) {
    return '当前世界/地图与该 Run 预检时绑定的不一致，旧 Run 不能启动。下一步：回工作站重新配置四车任务并预检，生成新的 Run。'
  }
  return null
}
