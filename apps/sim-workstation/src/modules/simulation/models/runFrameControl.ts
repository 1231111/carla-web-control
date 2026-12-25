import type { RunTimelinePage } from '../contracts/index'
import { commands, vehicles, type FleetFrame, type Vut } from '../../cloud-control/models/fleet'
import type { CarlaRecordedFrame } from './replay'

export type TimelineEntry = RunTimelinePage['frames'][number]
type Vehicle = FleetFrame['vehicles'][number]
type Control = Vehicle['control']
interface VehicleControl extends Pick<Vehicle, 'vutId' | 'actorId' | 'speedMps' | 'control' | 'bsm' | 'acknowledged'> {
  command: Omit<Vehicle['command'], 'reason'>
  requestedControl: Control
  ack: { commandId: string; vutId: Vut; applied: boolean; speedMps: number; frame: number }
}
type PublicFrame = {
  frame: number; simulationTime: number; frameId?: number; step?: number
  commandId?: string; recordedFrame?: CarlaRecordedFrame
  vehicles?: VehicleControl[]; inputFrame?: number; status?: string; alerts?: string[]
  runId?: string; mode?: string; objectSha256?: string
}

const range = (n: number, low: number, high: number) => Number.isFinite(n) && n >= low && n <= high
const validControl = (c: Control) => c && range(c.throttle, 0, 1) && range(c.brake, 0, 1) && range(c.steer, -1, 1)
const positive = (n: number) => Number.isSafeInteger(n) && n > 0

/** The public frame is a projection of the indexed object. The archive service checks the full object's digest. */
export function frameControl(raw: unknown, runId: string, mode: RunTimelinePage['mode'], row: TimelineEntry) {
  const data = raw as PublicFrame
  if (data?.frame !== row.frame || !Number.isFinite(data.simulationTime) || data.simulationTime !== row.simulationTime
      || data.simulationTime < 0 || 'step' in data && data.step !== row.step || 'frameId' in data && data.frameId !== row.frame
      || 'runId' in data && data.runId !== runId || 'mode' in data && data.mode !== mode
      || 'objectSha256' in data && data.objectSha256 !== row.objectSha256) {
    throw new Error('帧详情与所选 Run、模式或时间线不一致')
  }
  if (mode === 'single-ai') {
    const f = data.recordedFrame
    // simTime in a replay row is relative to the recording start. Only compare native clocks here.
    if ('vehicles' in data || f?.schemaVersion !== 'aw-hil.carla-run-frame/1' || f.frame !== row.frame
      || f.simulationTime !== row.simulationTime || !Number.isFinite(f.wallStepMs) || f.wallStepMs < 0
      || typeof data.commandId !== 'string' || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(data.commandId)
      || f.ego !== null && !positive(f.ego?.actorId)
      || f.control !== null && (!validControl(f.control) || !['algorithm', 'external'].includes(f.control.source))) {
      throw new Error('单车执行帧、指令来源或控制量无效')
    }
    return { mode, commandId: data.commandId, actorId: f.ego?.actorId, issued: f.control } as const
  }
  if ('recordedFrame' in data || data.step !== row.step || data.inputFrame !== row.frame - 1 || data.inputFrame < 0
    || data.status !== (row.alerts.length ? 'degraded' : 'normal') || !Array.isArray(data.alerts)
    || row.alerts.length !== data.alerts.length || data.alerts.some((a, i) => a !== row.alerts[i])
    || !Array.isArray(data.vehicles) || data.vehicles.length !== vehicles.length) {
    throw new Error('四车执行步、输入帧、告警或车辆数量不符')
  }
  const actors = new Set<number>(), ids = new Set<Vut>()
  for (const v of data.vehicles) {
    const cmd = v?.command, ack = v?.ack, bsm = v?.bsm, actual = v?.control, requested = v?.requestedControl
    const id = [runId, data.inputFrame, v?.vutId].join('.')
    if (!vehicles.includes(v?.vutId) || ids.has(v.vutId) || !positive(v.actorId) || actors.has(v.actorId)
      || bsm?.frame !== data.inputFrame || bsm.vutId !== v.vutId || bsm.seq !== row.step
      || cmd?.frame !== data.inputFrame || cmd.vutId !== v.vutId || cmd.id !== id || cmd.commandId !== id
      || !Object.prototype.hasOwnProperty.call(commands, cmd.action) || !range(cmd.targetSpeedMps, 0, 6)
      || ack?.frame !== data.inputFrame || ack.vutId !== v.vutId || ack.commandId !== id || ack.applied !== true
      || v.acknowledged !== true || ack.speedMps !== v.speedMps || !Number.isFinite(v.speedMps) || v.speedMps < 0
      || !validControl(requested) || !validControl(actual) || actual.throttle && actual.brake
      || (['throttle', 'brake', 'steer'] as const).some(k => Math.abs(requested[k] - actual[k]) > 1e-4)
      || row.alerts.length && (cmd.action !== 'stop' || cmd.targetSpeedMps !== 0 || actual.brake !== 1 || actual.steer !== 0)) {
      throw new Error('四车身份、调度指令、控制量与原生回执不一致')
    }
    actors.add(v.actorId)
    ids.add(v.vutId)
  }
  return { mode, inputFrame: data.inputFrame, vehicles: data.vehicles } as const
}
