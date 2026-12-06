// Ported from the existing React deliveryAge/sensorChannel pure modules.
// Values remain engine observations; receipt clocks only age retained data.
export type LiveObject = Record<string, any>
const object = (value: any): value is LiveObject => !!value && typeof value === 'object' && !Array.isArray(value)
const finite = (value: any): value is number => typeof value === 'number' && Number.isFinite(value)
const known = (value: any) => value !== null && value !== undefined && value !== ''
const own = (value: any, key: string) => object(value) && Object.prototype.hasOwnProperty.call(value, key)
const id = (value: any): string | null => known(value) && ['number', 'string'].includes(typeof value) ? String(value) : null
const plus = (value: any, delta: number) => finite(value) && value >= 0 ? value + delta : value
const APPLIED = Symbol('delivery-normalized')
export function normalizeDeliveredMessage(message: LiveObject): LiveObject {
  if (!object(message)) throw new Error('实时消息必须为对象')
  if (message[APPLIED as any] || !own(message, 'delivery_age_ms')) return message
  const delta = message.delivery_age_ms
  if (!finite(delta) || delta < 0 || delta > 60000) throw new Error('消息投递年龄无效，拒绝使用该消息')
  function snapshot(value: any): any {
    if (!object(value)) return value
    const out = { ...value }
    if (object(value.status_freshness)) out.status_freshness = { ...value.status_freshness, age_ms: plus(value.status_freshness.age_ms, delta) }
    for (const name of ['connection_health', 'engine_health']) if (object(value[name])) out[name] = { ...value[name], rpc_age_ms: plus(value[name].rpc_age_ms, delta), frame_age_ms: plus(value[name].frame_age_ms, delta) }
    if (object(value.sensor_telemetry?.sensors)) out.sensor_telemetry = { ...value.sensor_telemetry, sensors: Object.fromEntries(Object.entries(value.sensor_telemetry.sensors).map(([key, sensor]) => [key, object(sensor) ? { ...sensor, age_ms: plus(sensor.age_ms, delta) } : sensor])) }
    if (object(value.camera_detection)) out.camera_detection = { ...value.camera_detection, age_ms: plus(value.camera_detection.age_ms, delta) }
    return out
  }
  const result = snapshot(message)
  if (object(message.status)) result.status = snapshot(message.status)
  if (object(message.vehicle_status)) result.vehicle_status = snapshot(message.vehicle_status)
  Object.defineProperty(result, APPLIED, { value: true })
  return result
}

interface Identity { world: string | null; ego: string | null; connection: string | null }
const identityOf = (message: LiveObject): Identity => ({
  world: id(message.sensor_session?.world_id ?? message.world_id ?? message.connection_health?.world_id),
  ego: id(message.sensor_session?.ego_id ?? message.ego?.id ?? message.vehicle_status?.ego?.id),
  connection: id(message.connected_at),
})
const sourceKey = (source: Identity) => `${source.world ?? `session-${source.connection ?? 'unknown'}`}:${source.ego ?? 'no-ego'}`
const observationTime = (value: LiveObject, envelopeTime?: number) => [value.sensor_session?.observed_at, value.engine_health?.observed_at, value.status_freshness?.updated_at, envelopeTime].find(finite) ?? null
const sensorKey = (value: LiveObject) => [value.sensor_id, value.parent_id, value.generation].map(v => id(v) ?? '?').join(':')
function freshnessOrder(previous: LiveObject | null, incoming: LiveObject): number {
  const before = previous?.status_freshness, next = incoming.status_freshness
  if (finite(before?.updated_at) && finite(next?.updated_at)) {
    if (next.updated_at !== before.updated_at) return Math.sign(next.updated_at - before.updated_at)
    if (finite(before.sequence) && finite(next.sequence)) return Math.sign(next.sequence - before.sequence)
    return 0
  }
  if (finite(previous?.frame_id) && finite(incoming.frame_id)) return Math.sign(incoming.frame_id - previous!.frame_id)
  return 1
}
function retainedSnapshot(previous: LiveObject, incoming: LiveObject, elapsed: number): LiveObject {
  const old = previous.status_freshness, next = incoming.status_freshness
  return { ...previous, connected: typeof incoming.connected === 'boolean' ? incoming.connected : previous.connected,
    connection_health: incoming.connection_health ?? previous.connection_health, engine_health: incoming.engine_health ?? previous.engine_health,
    status_freshness: object(old) ? { ...old, ...(object(next) ? next : {}),
      age_ms: Math.max(plus(old.age_ms, elapsed) ?? 0, finite(next?.age_ms) ? next.age_ms : 0) } : next }
}

/** A replaceable lane that stops refreshing must not freeze rendered data.
 * Three seconds is well beyond the Actor lane's 0.5 s heartbeat, so only a
 * genuinely stalled publisher triggers the fallback, not a stationary world. */
export const ACTORS_LANE_STALE_MS = 3000
export function actorsSnapshotFresh(feed: LiveObject | null, receivedAtMs: number, now: number): boolean {
  return !!feed && now - receivedAtMs < ACTORS_LANE_STALE_MS
}

export class LiveMessageReducer {
  status: LiveObject | null = null
  telemetry: LiveObject | null = null
  sensorFeed: LiveObject | null = null
  /** Actor lane: the surrounding truth boxes at up to 10 Hz, independent of the
   * two-second world snapshot. `ego` in this frame is the same-frame vehicle
   * pose so boxes and anchor never come from different ticks. */
  actorsFeed: LiveObject | null = null
  statusReceivedAtMs = 0
  telemetryReceivedAtMs = 0
  actorsReceivedAtMs = 0
  source: Identity = { world: null, ego: null, connection: null }
  sourceGeneration = 0
  private actorsFrame: number | null = null
  private observed: number | null = null
  private retired = new Set<string>()
  private sensorRetired = new Map<string, Set<string>>()
  private sensorAt = new Map<string, number>()
  get sourceKey() { return sourceKey(this.source) }

  private acceptSource(value: LiveObject, time: number | null): boolean {
    const next = identityOf(value), previous = this.source
    const worldChanged = !!(next.world && previous.world && next.world !== previous.world)
    const connectionChanged = !next.world && !previous.world && !!(next.connection && previous.connection && next.connection !== previous.connection)
    const egoChanged = !!(next.ego && previous.ego && next.ego !== previous.ego)
    const changed = worldChanged || connectionChanged || egoChanged
    const merged = { world: next.world ?? previous.world, ego: next.ego ?? previous.ego, connection: next.connection ?? previous.connection }
    if (changed) {
      if (time !== null && this.observed !== null && time < this.observed) return false
      if (this.retired.has(sourceKey(merged))) return false
      this.retired.add(sourceKey(previous))
      if (this.retired.size > 64) this.retired.delete(this.retired.values().next().value!)
      this.status = null; this.telemetry = null; this.sensorFeed = null
      this.actorsFeed = null; this.actorsFrame = null; this.actorsReceivedAtMs = 0
      this.sensorRetired.clear(); this.sensorAt.clear(); this.statusReceivedAtMs = this.telemetryReceivedAtMs = 0
      this.sourceGeneration++
    }
    this.source = merged
    if (time !== null) this.observed = Math.max(time, this.observed ?? time)
    return true
  }

  accept(message: LiveObject, receivedAtMs: number, fromHttp = false): boolean {
    const normalized = normalizeDeliveredMessage(message)
    if (!fromHttp && normalized.type === 'actors') return this.acceptActors(normalized, receivedAtMs)
    const isStatus = fromHttp || ((normalized.type === 'hello' || normalized.type === 'state') && object(normalized.status))
    const value: LiveObject = isStatus ? (fromHttp ? normalized : normalized.status) : normalized
    if (!isStatus && normalized.type !== 'sensor_telemetry') return false
    if (!object(value) || !finite(receivedAtMs)) throw new Error('实时数据格式无效')
    if (isStatus && typeof value.connected !== 'boolean' && value.connected !== null) throw new Error('引擎状态缺少连接观测')
    const previousGeneration = this.sourceGeneration
    if (!this.acceptSource(value, observationTime(value, normalized.time))) return false
    let accepted = previousGeneration !== this.sourceGeneration
    if (isStatus) {
      const order = freshnessOrder(this.status, value)
      if (order >= 0) {
        this.status = order === 0 && this.status ? retainedSnapshot(this.status, value, Math.max(0, receivedAtMs - this.statusReceivedAtMs)) : value
        this.statusReceivedAtMs = receivedAtMs; accepted = true
      }
    }
    return this.acceptSensors(value, receivedAtMs) || accepted
  }

  private acceptActors(value: LiveObject, now: number): boolean {
    if (!Array.isArray(value.actors) || !finite(now)) throw new Error('Actor 通道格式无效')
    const previousGeneration = this.sourceGeneration
    if (!this.acceptSource(value, observationTime(value, value.time))) return false
    const changedSource = previousGeneration !== this.sourceGeneration
    const frame = finite(value.frame_id) ? value.frame_id : null
    // An older frame can still arrive from a slower consumer lane; never let
    // it pull the boxes back. The same frame repeated by the heartbeat is not a
    // new observation, but it does keep the lane demonstrably alive.
    if (frame !== null && this.actorsFrame !== null && frame < this.actorsFrame) return changedSource
    if (!changedSource && frame !== null && frame === this.actorsFrame && this.actorsFeed) {
      // Heartbeat on an unchanged frame: nothing to redraw, but the lane is
      // demonstrably alive, so receipt time must not be counted as rejected.
      this.actorsReceivedAtMs = now
      return true
    }
    this.actorsFeed = {
      actors: value.actors, frame_id: frame, simulation_time: finite(value.simulation_time) ? value.simulation_time : null,
      ego: object(value.ego) ? value.ego : null, world_id: id(value.world_id), ego_id: id(value.ego_id),
    }
    this.actorsFrame = frame
    this.actorsReceivedAtMs = now
    return true
  }

  private acceptSensors(value: LiveObject, now: number): boolean {
    const incoming = value.sensor_telemetry
    if (!object(incoming?.sensors) || !finite(incoming.received_at)) return false
    if (finite(this.telemetry?.received_at) && incoming.received_at < this.telemetry!.received_at) return false
    const sensors: LiveObject = { ...(this.telemetry?.sensors ?? {}) }
    for (const [kind, raw] of Object.entries(incoming.sensors)) {
      if (!object(raw)) continue
      if (known(raw.parent_id) && this.source.ego && id(raw.parent_id) !== this.source.ego) continue
      const previous = sensors[kind]
      const next = object(previous) ? { ...raw, sensor_id: raw.sensor_id ?? previous.sensor_id,
        parent_id: raw.parent_id ?? previous.parent_id, generation: raw.generation ?? previous.generation } : raw
      const nextKey = sensorKey(next), previousKey = object(previous) ? sensorKey(previous) : null
      const retired = this.sensorRetired.get(kind) ?? new Set<string>()
      if (retired.has(nextKey)) continue
      if (previousKey && previousKey !== nextKey) {
        if (finite(previous.generation) && finite(raw.generation) && raw.generation < previous.generation) continue
        retired.add(previousKey); if (retired.size > 16) retired.delete(retired.values().next().value!)
        this.sensorRetired.set(kind, retired)
      }
      const sameSource = previousKey === nextKey
      if (sameSource && finite(previous?.frame) && finite(raw.frame) && raw.frame < previous.frame) continue
      if (sameSource && finite(previous?.received_at) && finite(raw.received_at) && raw.received_at < previous.received_at) continue
      const elapsed = Math.max(0, now - (this.sensorAt.get(kind) ?? now))
      const sameFrame = sameSource && finite(previous?.frame) && raw.frame === previous.frame
      const missingShort = sameSource && object(previous?.values) && Object.keys(previous.values).length > 0
        && (!object(raw.values) || Object.keys(raw.values).length === 0) && raw.status !== 'disabled'
      if (sameFrame || missingShort) {
        sensors[kind] = { ...next, values: previous.values, received_at: previous.received_at, frame: previous.frame,
          measurement_time: previous.measurement_time, age_ms: Math.max(finite(raw.age_ms) ? raw.age_ms : 0, finite(previous.age_ms) ? previous.age_ms + elapsed : 0) }
      } else sensors[kind] = next
      this.sensorAt.set(kind, now)
    }
    const previousFeed = this.sensorFeed, session = value.sensor_session ?? previousFeed?.session ?? null
    const previousCamera = this.telemetry?.sensors?.camera, camera = sensors.camera
    const cameraChanged = object(previousCamera) && object(camera) && sensorKey(previousCamera) !== sensorKey(camera)
    let detection = cameraChanged ? null : previousFeed?.detection ?? null
    let detectionAt = cameraChanged ? 0 : previousFeed?.detectionReceivedAtMs ?? 0
    if (own(value, 'camera_detection')) {
      const next = value.camera_detection
      if (next === null) { detection = null; detectionAt = now }
      else if (object(next) && (!known(next.camera_id) || id(next.camera_id) === id(camera?.sensor_id))
        && (!known(next.parent_id) || !this.source.ego || id(next.parent_id) === this.source.ego)
        && (!finite(next.generation) || !finite(camera?.generation) || next.generation === camera.generation)) {
        const olderGeneration = detection?.camera_id === next.camera_id && finite(detection?.generation)
          && finite(next.generation) && next.generation < detection.generation
        const same = detection?.camera_id === next.camera_id && detection?.generation === next.generation
        const oldFrame = detection?.image_frame ?? detection?.frame, frame = next.image_frame ?? next.frame
        if (!olderGeneration && (!same || !finite(oldFrame) || !finite(frame) || frame > oldFrame)) { detection = next; detectionAt = now }
        else if (!olderGeneration && frame === oldFrame) {
          detection = { ...detection, status: next.status, age_ms: Math.max(finite(next.age_ms) ? next.age_ms : 0,
            finite(detection.age_ms) ? detection.age_ms + Math.max(0, now - detectionAt) : 0) }
          detectionAt = now
        }
      }
    }
    let vehicle = previousFeed?.vehicle ?? null, vehicleAt = previousFeed?.vehicleReceivedAtMs ?? 0
    const nextVehicle = value.vehicle_status
    if (object(nextVehicle) && (!this.source.world || id(nextVehicle.world_id) === this.source.world)
      && (!nextVehicle.ego || !this.source.ego || id(nextVehicle.ego.id) === this.source.ego)) {
      const order = freshnessOrder(vehicle, nextVehicle)
      if (order >= 0) { vehicle = order === 0 && vehicle ? retainedSnapshot(vehicle, nextVehicle, Math.max(0, now - vehicleAt)) : nextVehicle; vehicleAt = now }
    }
    const health = object(value.engine_health) && (!this.source.world || id(value.engine_health.world_id) === this.source.world)
      && (!finite(previousFeed?.engineHealth?.observed_at) || value.engine_health.observed_at > previousFeed.engineHealth.observed_at)
      ? value.engine_health : previousFeed?.engineHealth ?? null
    this.telemetry = { ...incoming, sensors }
    this.telemetryReceivedAtMs = now
    this.sensorFeed = { telemetry: this.telemetry, detection, detectionReceivedAtMs: detectionAt, session, vehicle, vehicleReceivedAtMs: vehicleAt,
      engineHealth: health, engineHealthReceivedAtMs: health === previousFeed?.engineHealth ? previousFeed?.engineHealthReceivedAtMs : now }
    return true
  }
}
