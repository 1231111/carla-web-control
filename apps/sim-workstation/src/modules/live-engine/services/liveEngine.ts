import type { LiveObject } from '../models/merge'

export interface ManualControl { throttle: number; steer: number; brake: number; reverse?: boolean; hand_brake?: boolean }
export interface KeyboardSource { world_id: string; ego_id: number; connected_at: number }
export interface KeyboardCommand extends KeyboardSource, ManualControl { session_id: string; seq: number; release: boolean }
export type ExpectedSource = LiveObject | string | null
const source = (value: LiveObject) => ({
  world: value.world_id ?? value.sensor_session?.world_id ?? value.connection_health?.world_id ?? null,
  ego: value.ego_id ?? value.ego?.id ?? value.sensor_session?.ego_id ?? null,
  camera: value.camera_id ?? value.camera_geometry?.camera_id ?? value.sensor_session?.camera_id ?? null,
  connection: value.connected_at ?? null,
})
export function liveSourceKey(value: LiveObject | null): string { return value ? JSON.stringify(source(value)) : '' }
export function assertSameLiveSource(expected: ExpectedSource | undefined, actual: LiveObject) {
  if (actual.connected !== true || actual.ego?.id === null || actual.ego?.id === undefined) throw new Error('真实引擎或被测车辆尚未就绪')
  if (!expected) return
  if (typeof expected === 'string') { if (expected !== liveSourceKey(actual)) throw new Error('车辆来源已变化，请刷新后重试'); return }
  const before = source(expected), now = source(actual)
  for (const key of ['world', 'ego', 'camera', 'connection'] as const) {
    if (before[key] !== null && (now[key] === null || String(before[key]) !== String(now[key]))) throw new Error('车辆来源已变化或无法核验，请刷新后重试')
  }
  if (before.ego === null) throw new Error('操作缺少已确认的车辆来源')
}

export async function liveRequest(path: string, init: RequestInit = {}, timeoutMs = 8000): Promise<LiveObject> {
  const controller = new AbortController(), outside = init.signal
  const abort = () => controller.abort()
  if (outside?.aborted) controller.abort()
  else outside?.addEventListener('abort', abort, { once: true })
  const timeout = setTimeout(abort, timeoutMs)
  try {
    const response = await fetch(`/engine-api${path}`, { ...init, signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) } })
    let value: any
    try { value = await response.json() } catch { throw new Error(`真实引擎接口返回非JSON（HTTP ${response.status}）`) }
    if (!response.ok) throw new Error(value?.error || value?.detail || value?.message || `HTTP ${response.status}`)
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('真实引擎接口返回结构无效')
    if (value.ok === false) throw new Error(value.error || value.message || '真实引擎拒绝操作')
    if (controller.signal.aborted) throw new DOMException('Aborted', 'AbortError')
    return value
  } catch (error) {
    if (controller.signal.aborted && !outside?.aborted) throw new Error('真实引擎请求超时；操作结果未知，请刷新确认，不会自动重发')
    throw error
  } finally { clearTimeout(timeout); outside?.removeEventListener('abort', abort) }
}

let controlBusy = false
async function control(path: string, payload: LiveObject, expectedSource?: ExpectedSource, signal?: AbortSignal) {
  if (controlBusy) throw new Error('上一条车辆指令仍在处理，请等待结果；未将新指令排队')
  controlBusy = true
  try {
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    const latest = await liveRequest('/status', { signal })
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    assertSameLiveSource(expectedSource, latest)
    return await liveRequest(path, { method: 'POST', body: JSON.stringify(payload), signal })
  } finally { controlBusy = false }
}
export const liveEngineApi = {
  getStatus: (signal?: AbortSignal) => liveRequest('/status', { signal }),
  async keyboardControl(command: KeyboardCommand) {
    const receipt = await liveRequest('/keyboard-control', { method: 'POST', body: JSON.stringify(command),
      keepalive: command.release }, 850)
    if (receipt.ok !== true || receipt.seq !== command.seq || receipt.active !== !command.release)
      throw new Error('未确认键盘驾驶指令')
  },
  async createEgoIfEmpty(expected: LiveObject, displayedWorld: string | null, signal?: AbortSignal) {
    if (controlBusy) throw new Error('上一条车辆指令仍在处理，请等待结果')
    controlBusy = true
    try {
      const latest = await liveRequest('/status', { signal })
      if (latest.connected !== true || latest.ego !== null || liveSourceKey(expected) !== liveSourceKey(latest)) {
        throw new Error('当前地图或车辆状态已变化，请刷新后重试')
      }
      const session = await liveRequest('/engine/session', { signal })
      const world = session.source?.worldId
      if (session.engine !== 'carla' || typeof world !== 'string' || !world || session.source.egoId !== null
        || (displayedWorld !== null && displayedWorld !== world)) {
        throw new Error('无法确认当前空车世界，请刷新后重试')
      }
      const reply = await liveRequest('/spawn/if-empty', {
        method: 'POST', body: JSON.stringify({ expected_world_id: world }), signal,
      }, 30000)
      if (reply.ok !== true || !Number.isSafeInteger(reply.ego?.id) || reply.ego.id <= 0) {
        throw new Error('引擎尚未确认自车创建结果，请刷新后核对')
      }
      return reply.ego.id as number
    } finally { controlBusy = false }
  },
  manualControl: (payload: ManualControl, expectedSource?: ExpectedSource, signal?: AbortSignal) => {
    if (!payload || !['throttle', 'steer', 'brake'].every(key => typeof payload[key as keyof ManualControl] === 'number' && Number.isFinite(payload[key as keyof ManualControl]))
      || payload.throttle < 0 || payload.throttle > 1 || payload.brake < 0 || payload.brake > 1 || payload.steer < -1 || payload.steer > 1) return Promise.reject(new Error('油门/制动需为0–1，转向需为-1–1的有限数值'))
    return control('/control', { ...payload, reverse: payload.reverse ?? false, hand_brake: payload.hand_brake ?? false }, expectedSource, signal)
  },
  setAutopilot: (enabled: boolean, expectedSource?: ExpectedSource, signal?: AbortSignal) => typeof enabled !== 'boolean'
    ? Promise.reject(new Error('自动驾驶开关必须为布尔值')) : control(`/autopilot/${enabled}`, {}, expectedSource, signal),
  async setCameraPreset(preset: string, expectedSource: LiveObject, signal?: AbortSignal) {
    const receipt = await control('/stream', { preset }, expectedSource, signal)
    if (receipt.ok !== true || receipt.stream?.preset !== preset || receipt.accepted !== true
      || typeof receipt.operation?.id !== 'string') {
      throw new Error('未确认相机重挂请求，请刷新核对当前档位。')
    }
    return receipt.operation.id as string
  },
  /** 显式解除安全停车粘性锁：只清锁并回到中性控制，不销毁车辆或场景。 */
  resetSafety: (expectedSource?: ExpectedSource, signal?: AbortSignal) =>
    control('/safety/reset', {}, expectedSource, signal),
}
