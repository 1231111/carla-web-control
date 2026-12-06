import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { LiveMessageReducer, actorsSnapshotFresh, type LiveObject } from '../models/merge'
import { liveEngineApi, liveSourceKey } from '../services/liveEngine'

export type LiveWsState = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'error'
export const useLiveEngineStore = defineStore('live-engine', () => {
  const status = shallowRef<LiveObject | null>(null), telemetry = shallowRef<LiveObject | null>(null)
  const sensorFeed = shallowRef<LiveObject | null>(null), wsState = ref<LiveWsState>('idle'), lastError = ref('')
  const statusReceivedAtMs = ref(0), telemetryReceivedAtMs = ref(0), subscriberCount = ref(0)
  // Actor boxes arrive on their own 10 Hz lane; keeping them out of `status`
  // stops a two-second world snapshot from rewinding them.
  const actorsFeed = shallowRef<LiveObject | null>(null), actorsReceivedAtMs = ref(0)
  const sourceGeneration = ref(0), rejectedMessages = ref(0), lastMessageAtMs = ref(0)
  const connected = computed(() => status.value?.connected === true)
  const sourceKey = computed(() => liveSourceKey(status.value))
  const vehicleStatus = computed(() => sensorFeed.value?.vehicle ?? status.value)
  const vehicleReceivedAtMs = computed(() => sensorFeed.value?.vehicle ? sensorFeed.value.vehicleReceivedAtMs : statusReceivedAtMs.value)
  // Fall back to the world snapshot only until the Actor lane delivers (and
  // while a session switch has cleared it). A lane that stops refreshing for
  // three seconds must not freeze boxes in place: the two-second snapshot is
  // slower but honest, so it takes over again.
  const actors = computed(() => {
    const feed = actorsFeed.value
    return actorsSnapshotFresh(feed, actorsReceivedAtMs.value, performance.now())
      ? feed!.actors : status.value?.actors ?? []
  })
  const actorEgo = computed(() => actorsFeed.value?.ego ?? null)
  const actorsFrame = computed(() => actorsFeed.value?.frame_id ?? null)
  let reducer = new LiveMessageReducer(), socket: WebSocket | null = null, generation = 0, retry = 0
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null, pollTimer: ReturnType<typeof setTimeout> | null = null
  let refreshPromise: Promise<void> | null = null, controller: AbortController | null = null

  function accept(value: LiveObject, fromHttp: boolean, sessionGeneration: number) {
    if (sessionGeneration !== generation || subscriberCount.value === 0) return
    try {
      const at = performance.now()
      if (!reducer.accept(value, at, fromHttp)) { rejectedMessages.value++; return }
      status.value = reducer.status; telemetry.value = reducer.telemetry; sensorFeed.value = reducer.sensorFeed
      statusReceivedAtMs.value = reducer.statusReceivedAtMs; telemetryReceivedAtMs.value = reducer.telemetryReceivedAtMs
      actorsFeed.value = reducer.actorsFeed; actorsReceivedAtMs.value = reducer.actorsReceivedAtMs
      sourceGeneration.value = reducer.sourceGeneration; lastMessageAtMs.value = at; lastError.value = ''
    } catch (cause) { rejectedMessages.value++; lastError.value = cause instanceof Error ? cause.message : String(cause) }
  }
  function refresh(): Promise<void> {
    if (refreshPromise) return refreshPromise
    if (subscriberCount.value === 0) return Promise.resolve()
    const sessionGeneration = generation
    controller = new AbortController()
    const owned = controller
    const pending = (async () => {
      try { const value = await liveEngineApi.getStatus(owned.signal); accept(value, true, sessionGeneration) }
      catch (cause) {
        if (generation === sessionGeneration && subscriberCount.value > 0 && !owned.signal.aborted) lastError.value = cause instanceof Error ? cause.message : String(cause)
      } finally { if (sessionGeneration === generation) refreshPromise = null; if (controller === owned) controller = null }
    })()
    refreshPromise = pending
    return pending
  }
  function schedulePoll(sessionGeneration = generation) {
    if (!subscriberCount.value || sessionGeneration !== generation) return
    pollTimer = setTimeout(async () => {
      if (!subscriberCount.value || sessionGeneration !== generation) return
      pollTimer = null
      // WS is primary. The single shared GET only checks after silence or
      // while reconnecting; subscribers never create independent polls.
      if (wsState.value !== 'open' || performance.now() - lastMessageAtMs.value > 5000) await refresh()
      if (subscriberCount.value && sessionGeneration === generation) schedulePoll(sessionGeneration)
    }, 3000)
  }
  function connectSocket() {
    if (!subscriberCount.value || socket) return
    const sessionGeneration = generation
    wsState.value = retry ? 'reconnecting' : 'connecting'
    try {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const current = new WebSocket(`${protocol}//${window.location.host}/engine-ws`)
      socket = current
      current.onopen = () => { if (generation === sessionGeneration && socket === current) { wsState.value = 'open'; retry = 0 } }
      current.onmessage = event => {
        if (generation !== sessionGeneration || socket !== current) return
        try {
          const value = JSON.parse(String(event.data))
          if (value?.type === 'state' || value?.type === 'hello' || value?.type === 'sensor_telemetry' || value?.type === 'actors') accept(value, false, sessionGeneration)
          else if (value?.type === 'error') lastError.value = String(value.error || '真实引擎通道错误')
        } catch (cause) { rejectedMessages.value++; lastError.value = cause instanceof Error ? cause.message : String(cause) }
      }
      current.onerror = () => { if (generation === sessionGeneration && socket === current) { wsState.value = 'error'; lastError.value = '真实引擎实时通道连接异常' } }
      current.onclose = () => {
        if (generation !== sessionGeneration || socket !== current) return
        socket = null; wsState.value = 'reconnecting'
        const wait = Math.min(10000, 750 * 2 ** Math.min(retry++, 4))
        reconnectTimer = setTimeout(() => { reconnectTimer = null; connectSocket() }, wait)
      }
    } catch (cause) {
      wsState.value = 'error'; lastError.value = cause instanceof Error ? cause.message : String(cause)
      reconnectTimer = setTimeout(() => { reconnectTimer = null; connectSocket() }, 2000)
    }
  }
  function acquire(): () => void {
    subscriberCount.value++
    if (subscriberCount.value === 1) { generation++; void refresh(); connectSocket(); schedulePoll() }
    let released = false
    return () => { if (!released) { released = true; release() } }
  }
  function release() {
    if (subscriberCount.value === 0) return
    subscriberCount.value--
    if (subscriberCount.value) return
    generation++; controller?.abort(); controller = null; refreshPromise = null
    if (reconnectTimer) clearTimeout(reconnectTimer)
    if (pollTimer) clearTimeout(pollTimer)
    reconnectTimer = pollTimer = null
    const current = socket; socket = null
    if (current) { current.onopen = current.onclose = current.onmessage = current.onerror = null; current.close() }
    wsState.value = 'idle'; retry = 0
    // A later consumer must re-observe source and clocks, never inherit a
    // previously subscribed session as if it had just arrived.
    reducer = new LiveMessageReducer(); status.value = telemetry.value = sensorFeed.value = null
    actorsFeed.value = null; actorsReceivedAtMs.value = 0
    statusReceivedAtMs.value = telemetryReceivedAtMs.value = lastMessageAtMs.value = 0
  }
  onScopeDispose(() => { while (subscriberCount.value) release() })
  return { status, telemetry, sensorFeed, connected, wsState, lastError, statusReceivedAtMs, telemetryReceivedAtMs,
    vehicleStatus, vehicleReceivedAtMs, actors, actorEgo, actorsFeed, actorsFrame, actorsReceivedAtMs,
    sourceKey, sourceGeneration, subscriberCount, rejectedMessages, lastMessageAtMs, acquire, release, refresh }
})
