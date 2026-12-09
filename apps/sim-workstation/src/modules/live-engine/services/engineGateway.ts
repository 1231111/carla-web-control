import { ref, shallowRef } from 'vue'
import type { LiveObject } from '../models/merge'

export const GATEWAY_CAPABILITIES = ['observe', 'runLifecycle', 'synchronousStep', 'pause', 'rawRecording', 'algorithmExecution'] as const
export type GatewayCapability = typeof GATEWAY_CAPABILITIES[number]
export interface GatewaySource { worldId: string | null; egoId: number | null; cameraId: number | null }
export interface EngineGatewaySession {
  schemaVersion: '1.0'; gatewayId: string; engine: 'carla'; connected: boolean; observedAt: number
  source: GatewaySource
  clock: { frame: number | null; simulationTime: number | null; ageMs: number | null }
  sensors: { kind: string; sensorId: number | null; parentId: number | null; generation: number | null; frame: number | null; ageMs: number | null; status: string }[]
  detector: { model: string | null; modelId: string | null; inputWidth: number | null; inputHeight: number | null; confidenceThreshold: number | null; inferenceMs: number | null; measuredHz: number | null }
  capabilities: Record<GatewayCapability, boolean>; limitations: string[]
}
export interface EngineGatewayObservation {
  status: 'available'; session: EngineGatewaySession; checkedAt: number; roundTripMs: number; executionReady: false
}
const object = (value: unknown): value is LiveObject => value !== null && typeof value === 'object' && !Array.isArray(value)
const number = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= Number.MAX_SAFE_INTEGER
const integer = (value: unknown): value is number => number(value) && Number.isSafeInteger(value)
const nullableNumber = (value: unknown) => value === null || number(value)
const nullableId = (value: unknown) => value === null || integer(value)
const text = (value: unknown, limit = 1024): value is string => typeof value === 'string' && value.trim().length > 0 && value.length <= limit
const nullableText = (value: unknown) => value === null || text(value)
const worldId = (value: unknown): value is string => typeof value === 'string' && /^(?:0|[1-9][0-9]{0,19})$/.test(value)
  && (value.length < 20 || value <= '18446744073709551615')
const uuid = (value: unknown) => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)
const invalid = () => new Error('引擎会话契约无效或版本不兼容，未确认真实运行能力')

/** A legacy engine-status response is deliberately not a gateway contract. */
export function parseEngineGateway(value: unknown): EngineGatewayObservation {
  if (!object(value) || value.code !== 0 || !object(value.data)) throw invalid()
  const result = value.data, session = result.session
  if (result.status !== 'available' || result.executionReady !== false || !number(result.checkedAt) || !number(result.roundTripMs)
      || !object(session) || session.schemaVersion !== '1.0' || session.engine !== 'carla'
      || !uuid(session.gatewayId) || typeof session.connected !== 'boolean'
      || !number(session.observedAt) || !object(session.source) || !object(session.clock) || !object(session.detector)
      || !object(session.capabilities) || !Array.isArray(session.sensors) || session.sensors.length > 32
      || !Array.isArray(session.limitations) || session.limitations.length > 64
      || !session.limitations.every((item: unknown) => text(item))) throw invalid()
  const source = session.source, clock = session.clock, detector = session.detector
  if (!(source.worldId === null || worldId(source.worldId)) || !nullableId(source.egoId) || !nullableId(source.cameraId)
      || !nullableId(clock.frame) || !nullableNumber(clock.simulationTime) || !nullableNumber(clock.ageMs)
      || !GATEWAY_CAPABILITIES.every(key => typeof session.capabilities[key] === 'boolean')
      || !nullableText(detector.model) || !nullableText(detector.modelId)
      || !nullableId(detector.inputWidth) || !nullableId(detector.inputHeight)
      || (detector.inputWidth !== null && detector.inputWidth < 1) || (detector.inputHeight !== null && detector.inputHeight < 1)
      || !nullableNumber(detector.confidenceThreshold) || (detector.confidenceThreshold !== null && detector.confidenceThreshold > 1)
      || !nullableNumber(detector.inferenceMs) || !nullableNumber(detector.measuredHz)) throw invalid()
  if (session.connected && (!worldId(source.worldId) || !integer(source.egoId))) throw invalid()
  if (!session.sensors.every((sensor: unknown) => object(sensor) && text(sensor.kind, 64)
      && text(sensor.status, 64) && nullableId(sensor.sensorId) && nullableId(sensor.parentId)
      && nullableId(sensor.generation) && nullableId(sensor.frame) && nullableNumber(sensor.ageMs))) throw invalid()
  if (new Set(session.sensors.map((sensor: { kind: string }) => sensor.kind)).size !== session.sensors.length) throw invalid()
  return result as EngineGatewayObservation
}

export async function fetchEngineGateway(signal?: AbortSignal): Promise<EngineGatewayObservation> {
  const controller = new AbortController(), abort = () => controller.abort()
  if (signal?.aborted) controller.abort()
  else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, 4000)
  try {
    const response = await fetch('/api/v1/engine/gateway', { method: 'GET', signal: controller.signal, cache: 'no-store' })
    let value: unknown
    try { value = await response.json() } catch { throw new Error(`引擎网关返回非JSON（HTTP ${response.status}），可能尚未加载新接口`) }
    if (!response.ok) throw new Error(object(value) && typeof value.message === 'string' ? value.message : `引擎网关不可用（HTTP ${response.status}）`)
    if (controller.signal.aborted) throw new DOMException('Aborted', 'AbortError')
    return parseEngineGateway(value)
  } catch (cause) {
    if (controller.signal.aborted && !signal?.aborted) throw new Error('引擎网关读取超时；未确认会话，不会回退演示数据')
    throw cause
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}

/** One manual observation at a time; cancellation can never republish old data. */
export function createGatewayObserver(load = fetchEngineGateway, clock = () => performance.now()) {
  const observation = shallowRef<EngineGatewayObservation | null>(null), receivedAt = ref<number | null>(null)
  const loading = ref(false), error = ref('')
  let disposed = false, generation = 0, controller: AbortController | null = null, pending: Promise<void> | null = null
  function refresh(): Promise<void> {
    if (disposed) return Promise.resolve()
    if (pending) return pending
    const version = ++generation, owned = new AbortController()
    controller = owned; loading.value = true; error.value = ''; observation.value = null; receivedAt.value = null
    const operation = Promise.resolve().then(async () => {
      try {
        const value = await load(owned.signal)
        if (!disposed && generation === version && !owned.signal.aborted) { observation.value = value; receivedAt.value = clock() }
      } catch (cause) {
        if (!disposed && generation === version && !owned.signal.aborted) error.value = cause instanceof Error ? cause.message : String(cause)
      } finally {
        if (pending === operation) pending = null
        if (controller === owned) { controller = null; loading.value = false }
      }
    })
    pending = operation
    return operation
  }
  function invalidate() { generation++; controller?.abort(); observation.value = null; receivedAt.value = null }
  function dispose() { disposed = true; invalidate() }
  return { observation, receivedAt, loading, error, refresh, invalidate, dispose }
}

/** Compare reported identity separately from permission to use the observation. */
export function gatewaySourceIdentity(status: LiveObject | null, feed: LiveObject | null): GatewaySource | null {
  const session = feed?.session
  const world = session ? session.world_id : status?.sensor_session?.world_id ?? status?.world_id ?? status?.connection_health?.world_id
  const ego = session ? session.ego_id : status?.ego?.id
  const camera = session ? session.camera_id : status?.camera_geometry?.camera_id
  return worldId(world) && integer(ego) && integer(camera) ? { worldId: world, egoId: ego, cameraId: camera } : null
}

/** Prefer the independent sensor source. A stale world status cannot confirm it. */
export function currentGatewaySource(status: LiveObject | null, feed: LiveObject | null, statusAt: number, now: number): GatewaySource | null {
  const session = feed?.session
  if (session) {
    const health = feed?.engineHealth, at = feed?.engineHealthReceivedAtMs
    if (session.active !== true || health?.connected !== true || health.world_id !== session.world_id
      || !number(at) || now - at > 3000 || now < at) return null
    return gatewaySourceIdentity(status, feed)
  }
  const age = status?.status_freshness?.age_ms, elapsed = now - statusAt
  if (status?.connected !== true || !number(age) || elapsed < 0 || age + elapsed >= 1500) return null
  return gatewaySourceIdentity(status, feed)
}
export function sameGatewaySource(before: GatewaySource, after: GatewaySource): boolean {
  return before.worldId === after.worldId && before.egoId === after.egoId && before.cameraId === after.cameraId
}
