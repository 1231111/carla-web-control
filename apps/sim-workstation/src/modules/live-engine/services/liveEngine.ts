import type { LiveObject } from '../models/merge'
import { engineHeaders } from './engineHeaders'

export interface ManualControl { throttle: number; steer: number; brake: number; reverse?: boolean; hand_brake?: boolean }
export interface KeyboardSource { world_id: string; ego_id: number; connected_at: number }
export interface KeyboardCommand extends KeyboardSource, ManualControl { session_id: string; seq: number; release: boolean }
export type ExpectedSource = LiveObject | string | null
export type EgoBlueprint = 'vehicle.tesla.model3' | 'vehicle.nissan.patrol'
interface SpawnClaim {
  operationId: string
  worldId: string
  connectedAt: number
  blueprint: EgoBlueprint
  sensors: Record<string, string>
}
const spawnKey = (world: string) => 'aw-hil:ego-spawn:' + world
class RejectedSpawn extends Error {}
export function hasPendingSpawn(world: string | null) {
  try { return !!world && sessionStorage.getItem(spawnKey(world)) !== null }
  catch { return true }
}
function validSensors(value: unknown): value is Record<string, string> {
  const entries = value as Record<string, unknown> | null
  return entries?.camera === 'sensor.camera.rgb' && entries.collision === 'sensor.other.collision'
    && Object.values(entries).every(type => typeof type === 'string' && type.startsWith('sensor.'))
}

function verifyCreation(reply: LiveObject, claim: SpawnClaim) {
  if (reply.operationId !== claim.operationId || reply.worldId !== claim.worldId
      || reply.connectedAt !== claim.connectedAt || reply.blueprint !== claim.blueprint) {
    throw new Error('创建回执来源不一致，仅允许只读对账')
  }
  if (reply.state === 'rolledBack' && reply.ok === false) {
    sessionStorage.removeItem(spawnKey(claim.worldId))
    throw new RejectedSpawn('创建失败，已回滚。' + String(reply.error || '请核对设备状态'))
  }
  if (reply.state === 'unknown') throw new Error('创建或回滚未确认，仅允许只读对账。' + String(reply.error || ''))
  const id = reply.ego?.id
  const expected = Object.entries(claim.sensors)
  if (reply.ok !== true || reply.state !== 'committed' || !Number.isSafeInteger(id) || id <= 0
      || reply.ego.type !== claim.blueprint || reply.actorId !== id
      || !reply.sensors || Object.keys(reply.sensors).length !== expected.length
      || new Set(Object.values(reply.sensors).map((actor: any) => actor?.id)).size !== expected.length
      || expected.some(([key, type]) => {
        const sensor = reply.sensors[key]
        return !Number.isSafeInteger(sensor?.id) || sensor.id <= 0 || sensor.id === id
          || sensor.type !== type || sensor.parentId !== id
      })) {
    throw new Error('未确认自车型号或传感器挂载，仅允许只读对账')
  }
  sessionStorage.removeItem(spawnKey(claim.worldId))
  return id as number
}

export async function reconcileEgoSpawn(world: string, signal?: AbortSignal) {
  let claim: SpawnClaim | null
  try { claim = JSON.parse(sessionStorage.getItem(spawnKey(world)) || 'null') }
  catch { throw new Error('无法读取浏览器创建记录，请保留现场并只读核查原生状态') }
  if (!claim || claim.worldId !== world || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(claim.operationId)
      || !Number.isFinite(claim.connectedAt) || claim.connectedAt <= 0 || !validSensors(claim.sensors)
      || !['vehicle.tesla.model3', 'vehicle.nissan.patrol'].includes(claim.blueprint)) {
    throw new Error('缺少原始操作号，无法对账')
  }
  const reply = await liveRequest('/spawn/if-empty/operations/' + claim.operationId, { signal, cache: 'no-store' }, 8000, true)
  if (reply.state === 'pending') throw new Error('创建仍在处理，请稍后只读对账')
  if (reply.state !== 'committed') return verifyCreation(reply, claim)
  const latest = await liveRequest('/engine/session', { signal, cache: 'no-store' })
  if (latest.engine !== 'carla' || latest.connected !== true
      || latest.source?.worldId !== world || latest.source.egoId !== reply.actorId
      || latest.source.cameraId !== reply.sensors?.camera?.id) throw new Error('当前引擎会话与创建回执不符')
  const status = await liveRequest('/status', { signal, cache: 'no-store' })
  if (status.connected !== true || status.connected_at !== claim.connectedAt
      || status.ego?.id !== reply.actorId || status.ego?.type !== claim.blueprint
      || (source(status).world != null && String(source(status).world) !== world)) {
    throw new Error('当前连接或自车型号与创建记录不符，请只读核对')
  }
  return verifyCreation(reply, claim)
}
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

export async function liveRequest(path: string, init: RequestInit = {}, timeoutMs = 8000, spawnReceipt = false): Promise<LiveObject> {
  const controller = new AbortController(), outside = init.signal
  const abort = () => controller.abort()
  if (outside?.aborted) controller.abort()
  else outside?.addEventListener('abort', abort, { once: true })
  const timeout = setTimeout(abort, timeoutMs)
  try {
    const response = await fetch(`/engine-api${path}`, { ...init, signal: controller.signal,
      headers: engineHeaders(init) })
    let value: any
    try { value = await response.json() } catch { throw new Error(`真实引擎接口返回非JSON（HTTP ${response.status}）`) }
    if (!response.ok) {
      const message = value?.error || value?.detail || value?.message || `HTTP ${response.status}`
      if (spawnReceipt && [409, 422].includes(response.status)) throw new RejectedSpawn(message)
      throw new Error(message)
    }
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('真实引擎接口返回结构无效')
    if (value.ok === false && !spawnReceipt) throw new Error(value.error || value.message || '真实引擎拒绝操作')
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
  async createEgoIfEmpty(expected: LiveObject, displayedWorld: string | null, signal?: AbortSignal,
                        blueprint: EgoBlueprint = 'vehicle.tesla.model3') {
    if (controlBusy) throw new Error('上一条车辆指令仍在处理，请等待结果')
    if (!['vehicle.tesla.model3', 'vehicle.nissan.patrol'].includes(blueprint)) throw new Error('不支持该自车型号')
    if (hasPendingSpawn(displayedWorld)) throw new Error('上次创建结果尚未确认，请先只读对账')
    controlBusy = true
    try {
      const latest = await liveRequest('/status', { signal, cache: 'no-store' })
      if (latest.connected !== true || latest.ego !== null || liveSourceKey(expected) !== liveSourceKey(latest)) {
        throw new Error('当前地图或车辆状态已变化，请刷新后重试')
      }
      const session = await liveRequest('/engine/session', { signal, cache: 'no-store' })
      const world = session.source?.worldId
      if (session.engine !== 'carla' || typeof world !== 'string' || !/^(0|[1-9][0-9]{0,19})$/.test(world)
        || session.source.egoId !== null || !Number.isFinite(latest.connected_at) || latest.connected_at <= 0
        || displayedWorld !== world || (source(latest).world != null && String(source(latest).world) !== world)) {
        throw new Error('无法确认当前空车世界，请刷新后重试')
      }
      const details = { expected_world_id: world, expected_connected_at: latest.connected_at, blueprint_filter: blueprint }
      const query = new URLSearchParams({ ...details, expected_connected_at: String(latest.connected_at) })
      const check = await liveRequest('/spawn/if-empty/check?' + query, { signal, cache: 'no-store' })
      if (check.ok !== true || check.worldId !== world || check.connectedAt !== details.expected_connected_at
          || check.blueprint !== blueprint || !Number.isSafeInteger(check.spawnPoints) || check.spawnPoints < 1
          || !validSensors(check.sensors)) {
        throw new Error('蓝图、空车世界或传感器预检不一致，未创建车辆')
      }
      const claim: SpawnClaim = { operationId: crypto.randomUUID(), worldId: world, connectedAt: latest.connected_at,
        blueprint, sensors: check.sensors }
      if (signal?.aborted) throw new Error('已取消创建')
      try { sessionStorage.setItem(spawnKey(world), JSON.stringify(claim)) }
      catch { throw new Error('浏览器无法保存创建记录，未发送创建请求') }
      try {
        const reply = await liveRequest('/spawn/if-empty/verified', {
          method: 'POST', body: JSON.stringify({ ...details, operation_id: claim.operationId }), signal,
        }, 30000, true)
        return verifyCreation(reply, claim)
      } catch (error) {
        if (error instanceof RejectedSpawn) sessionStorage.removeItem(spawnKey(world))
        throw error
      }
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
