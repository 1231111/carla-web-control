import type { LiveObject } from '../models/merge'
import { liveRequest, liveSourceKey } from './liveEngine'

export interface CarlaRenderProfile {
  profile: string
  quality_level: string
  width: number
  height: number
  fps: number
}
export interface CarlaRuntimeStatus extends LiveObject {
  running: boolean
  rpc_port_open: boolean
  // 引擎渲染档位（只读）。改它要重启引擎，不属于页面可写状态。
  render?: CarlaRenderProfile
}
export class CarlaRuntimeNotSubmitted extends Error {}
const assertActive = (signal?: AbortSignal) => {
  if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
}
export function parseCarlaRuntime(value: LiveObject): CarlaRuntimeStatus {
  if (typeof value.running !== 'boolean' || typeof value.rpc_port_open !== 'boolean') throw new Error('CARLA运行状态缺少真实进程或RPC观测')
  return value as CarlaRuntimeStatus
}
let writing = false
async function action(kind: 'start' | 'connect', expected: LiveObject | null, signal?: AbortSignal) {
  if (writing) throw new CarlaRuntimeNotSubmitted('上一项运行操作仍在处理，未将新操作排队')
  writing = true
  let submitted = false
  try {
    assertActive(signal)
    const latest = await liveRequest('/status', { signal })
    assertActive(signal)
    if (latest.connected === true) throw new Error('当前已有真实会话，已拒绝重新启动或连接；请使用当前车辆控制')
    if (latest.connected !== false) throw new Error('当前会话状态尚未确认为断开，请刷新后重试')
    if (['queued', 'running'].includes(latest.operation?.status)) throw new Error('后台已有操作排队或执行，请先等待真实结果')
    if (expected && liveSourceKey(expected) !== liveSourceKey(latest)) throw new Error('真实来源已变化，请刷新后重试')
    const runtime = await liveRequest('/runtime/status', { signal })
    assertActive(signal)
    const observed = parseCarlaRuntime(runtime)
    if (kind === 'start' && observed.running) throw new Error('CARLA后台已运行，请核对RPC后显式连接')
    if (kind === 'connect' && !observed.rpc_port_open) throw new Error('CARLA RPC尚不可用，请先启动并刷新运行状态')
    assertActive(signal)
    submitted = true
    const result = await liveRequest(kind === 'start' ? '/runtime/start' : '/connect', { method: 'POST', body: '{}', signal })
    assertActive(signal)
    if (result.ok !== true || kind === 'connect' && (result.accepted !== true || typeof result.operation?.id !== 'string')) throw new Error('运行操作回执缺失，结果尚未确认，请只读刷新')
    if (kind === 'start') parseCarlaRuntime(result.runtime ?? {})
    return result
  } catch (cause) {
    if (!submitted && !(cause instanceof DOMException && cause.name === 'AbortError')) throw new CarlaRuntimeNotSubmitted(cause instanceof Error ? cause.message : String(cause))
    throw cause
  } finally { writing = false }
}
export const carlaRuntimeApi = {
  getStatus: async (signal?: AbortSignal) => {
    const value = await liveRequest('/runtime/status', { signal })
    assertActive(signal)
    return parseCarlaRuntime(value)
  },
  start: (expected: LiveObject | null, signal?: AbortSignal) => action('start', expected, signal),
  connect: (expected: LiveObject | null, signal?: AbortSignal) => action('connect', expected, signal),
}
