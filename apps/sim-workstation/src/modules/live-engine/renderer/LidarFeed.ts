import { appendFrame, buildCloud, normalizeFrame, poseOf, sourceMismatch, STALE_AFTER_MS } from './pointCloud.mjs'
import { samplePose } from './worldPose.mjs'
import type { CloudData, NormalizedFrame } from './pointCloud.mjs'

export interface LidarContext { connected: boolean; actors: any[]; ego: any; actorEgo?: any; currentMap: string; worldId?: string | null; cameraGeometry: any }
export interface LidarMeta { count: number; frame: number | null; intensity: boolean; scans: number }
export interface LidarFeedStatus { state: 'waiting' | 'live' | 'stale'; message: string; received: number }
export interface OverlayCounts { surfaces: number; crosswalks: number; actors: number; directionArrows?: number; markings?: number; trafficLights?: number }
export interface LiveLidarRenderer {
  setCloud(data: CloudData): void
  setEgoVisible(on: boolean): void
  setActors(actors: any[], ego: any): void
  setAnchorPose(ego: any, t: number): void
  setPoseSamples(samples: { t: number; ego: any }[], lag: number): void
  setCameraGeometry(profile: any): void
  setRoad(data: any): void
  renderer: { domElement: HTMLElement }
  overlay: { counts: OverlayCounts; setEgo(ego: any): void }
}
interface Callbacks {
  meta(value: LidarMeta): void
  feed(value: LidarFeedStatus): void
  road(state: 'loading' | 'ready' | 'error' | 'missing' | 'offline', message: string): void
  overlay(value: OverlayCounts): void
}
const mapName = (value: unknown) => String(value || '').replace(/\\/g, '/').split('/').pop()
const UNCHANGED_SCAN = Symbol('unchanged lidar scan')

/** Native Vue observer for the existing live engine. It never controls a world.
 * Each endpoint has one completion-driven request, with source generations and
 * AbortController cleanup. Rendering receives only existing measured returns.
 */
export class LidarFeed {
  private context: LidarContext = { connected: false, actors: [], ego: null, currentMap: '', cameraGeometry: null }
  private history: NormalizedFrame[] = []
  private sourceKey = ''
  // The scan and the overlay are placed in this pose's frame; the scene slides
  // that frame to the interpolated present every animation frame.
  private anchor: any = null
  private poseSamples: { t: number; ego: any; signature?: string }[] = []
  private epoch = 0
  private disposed = false
  private cloudTimer: ReturnType<typeof setTimeout> | null = null
  private roadTimer: ReturnType<typeof setTimeout> | null = null
  private freshnessTimer: ReturnType<typeof setInterval>
  private controllers = new Map<AbortController, ReturnType<typeof setTimeout>>()
  private lastFrame: number | null = null
  private lastUpdatedAt: number | null = null
  private scanCursor: string | null = null
  private lastNewAt = 0
  private settings = { color: 'height', range: 80 }
  constructor(private scene: LiveLidarRenderer, private callbacks: Callbacks, private request: typeof fetch = globalThis.fetch.bind(globalThis)) {
    this.freshnessTimer = setInterval(() => {
      if (!this.disposed && this.lastNewAt && Date.now() - this.lastNewAt > STALE_AFTER_MS) {
        this.callbacks.feed({ state: 'stale', message: '点云未更新 · 保留最后一帧', received: this.lastNewAt })
      }
    }, 500)
  }
  setContext(value: LidarContext) {
    if (this.disposed) return
    const key = JSON.stringify([value.connected, value.worldId, value.currentMap, value.ego?.id])
    this.context = value
    if (key !== this.sourceKey) {
      // A new world or a new vehicle invalidates the scan frame and the timeline
      // before anything new is recorded; otherwise the fresh pose would be wiped.
      this.sourceKey = key
      this.stopRequests()
      const epoch = ++this.epoch
      this.scene.setRoad(null)
      this.clearCloud()
      this.callbacks.feed({ state: 'waiting', message: value.connected ? '等待仿真引擎 LiDAR 数据' : '未连接仿真引擎', received: 0 })
      this.callbacks.road(value.connected ? 'loading' : 'offline', '')
      this.callbacks.overlay({ ...this.scene.overlay.counts })
      if (value.connected) { void this.pollCloud(epoch); void this.pollRoad(epoch) }
    }
    // One clock for everything measured: the Actor lane's pose feeds both the
    // reprojection anchor and the per-frame scroll, so the cloud, the road and
    // the Actor boxes can never disagree about where the car is.
    this.pushPose(this.renderEgo())
    if (!this.anchor) this.adoptAnchor()
    else this.scene.setActors(value.connected ? value.actors : [], this.anchor)
    this.scene.setCameraGeometry(value.cameraGeometry)
    this.callbacks.overlay({ ...this.scene.overlay.counts })
  }
  setColor(color: string) { this.settings.color = color; this.refreshCloud() }
  setRange(range: number) { this.settings.range = range; this.refreshCloud() }
  private active(epoch: number) { return !this.disposed && epoch === this.epoch }
  /** Fast Actor-lane ego when it belongs to the same vehicle; otherwise telemetry. */
  private renderEgo() {
    const fast = this.context.actorEgo, slow = this.context.ego
    if (!fast) return slow
    if (fast.id !== undefined && slow?.id !== undefined && String(fast.id) !== String(slow.id)) return slow
    return fast
  }
  /** Freeze the measured world in this pose's frame and move the overlay with it.
   * Called when a new scan arrives, so the cloud is rebuilt in exactly the frame
   * the scene is about to slide forward from. The pose is the interpolated one
   * at render time, not the raw props object: that object was sampled up to a
   * channel period ago, and anchoring on it would jump the world by a metre as
   * soon as the scan lands. */
  private adoptAnchor(ego?: any, age = 0) {
    const shell = ego ?? this.renderEgo()
    // A scan describes the world when it was captured, not when it landed, so
    // its frame is that much earlier than the arrival stamp. Anchoring on the
    // arrival pose leaves the whole cloud ahead of its real position and makes
    // every new scan jump forward by the pipeline latency.
    const t = this.renderTime() - Math.min(.5, Math.max(0, age))
    const pose = samplePose(this.poseSamples, t) ?? shell
    if (!pose || !poseOf(pose)) { this.setAnchor(null, t); return }
    const anchor = shell && shell !== pose ? { ...shell, location: pose.location, rotation: pose.rotation } : pose
    this.setAnchor(anchor, t)
  }
  private setAnchor(anchor: any, t: number) {
    const changed = anchor !== this.anchor
    this.anchor = anchor
    this.scene.setAnchorPose(anchor, t)
    if (changed && anchor) this.scene.setActors(this.context.connected ? this.context.actors : [], anchor)
  }
  /** Feed the scroll timeline. The pose that was already current only renews its
   * timestamp: a parked car must not stretch the interpolation window. */
  private pushPose(ego: any) {
    if (!ego || !poseOf(ego)) return
    // Observability: which lane actually drives the scroll (Actor vs telemetry).
    this.scene.renderer.domElement.dataset.poseLane = ego === this.context.actorEgo ? 'actor' : 'telemetry'
    const t = performance.now() / 1000, tail = this.poseSamples[this.poseSamples.length - 1]
    if (tail && String(tail.ego?.id) !== String(ego?.id)) this.poseSamples = []
    const signature = JSON.stringify([ego.location, ego.rotation])
    const last = this.poseSamples[this.poseSamples.length - 1]
    if (last && last.signature === signature) last.t = t
    else {
      this.poseSamples.push({ t, ego, signature })
      if (this.poseSamples.length > 4) this.poseSamples.shift()
    }
    this.scene.setPoseSamples(this.poseSamples, this.renderLag())
  }
  /** Render this far behind real time so the newest interpolation window always
   * contains the render instant: samples are stamped on arrival, so "now" is
   * already past the last one. One median channel period plus a margin. */
  private renderLag() {
    const samples = this.poseSamples, gaps: number[] = []
    for (let i = 1; i < samples.length; i += 1) gaps.push(samples[i].t - samples[i - 1].t)
    if (!gaps.length) return 0
    gaps.sort((a, b) => a - b)
    return Math.min(.25, Math.max(.1, gaps[Math.floor(gaps.length / 2)] * 1.2))
  }
  private renderTime() { return performance.now() / 1000 - this.renderLag() }
  private poseAtRender() { return samplePose(this.poseSamples, this.renderTime()) }
  private clearCloud() {
    this.history = []; this.lastFrame = null; this.lastUpdatedAt = null; this.lastNewAt = 0
    this.scanCursor = null
    this.anchor = null; this.poseSamples = []
    this.scene.setAnchorPose(null, 0); this.scene.setPoseSamples([], 0)
    this.refreshCloud()
  }
  private refreshCloud() {
    if (this.disposed) return
    const cloud = buildCloud(this.history, this.settings.color, this.settings.range, this.anchor ?? this.renderEgo())
    this.scene.setCloud(cloud)
    this.scene.setEgoVisible(this.history.length > 0)
    const latest = this.history[this.history.length - 1]
    this.scene.renderer.domElement.dataset.scanCount = String(this.history.length)
    this.scene.renderer.domElement.dataset.scanFrame = String(latest?.frame ?? '')
    this.callbacks.meta({ count: cloud.count, frame: latest?.frame ?? null, intensity: cloud.hasIntensity, scans: this.history.length })
  }
  private async read(path: string, timeoutMs: number, allowUnchanged = false) {
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), timeoutMs)
    this.controllers.set(controller, timeout)
    try {
      const response = await this.request(path, { signal: controller.signal, cache: 'no-store' })
      if (allowUnchanged && response.status === 204) return UNCHANGED_SCAN
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      return await response.json()
    } finally { clearTimeout(timeout); this.controllers.delete(controller) }
  }
  private async pollCloud(epoch: number) {
    try {
      const cursor = this.scanCursor
      const path = '/engine-api/lidar' + (cursor ? `?after_scan=${encodeURIComponent(cursor)}` : '')
      const data = await this.read(path, 6000, !!cursor)
      if (!this.active(epoch) || data === UNCHANGED_SCAN) return
      if (sourceMismatch(data)) {
        this.clearCloud()
        this.callbacks.feed({ state: 'waiting', message: '雷达来源与自车不一致 · 等待正确来源', received: 0 })
        return
      }
      if (this.context.currentMap && data.map && mapName(data.map) !== mapName(this.context.currentMap)) {
        this.clearCloud()
        this.callbacks.feed({ state: 'waiting', message: '点云地图来源已改变 · 等待当前地图', received: 0 })
        return
      }
      if (this.context.currentMap && (!data.ego || !this.context.ego || String(data.ego.id) !== String(this.context.ego.id))) {
        this.clearCloud()
        const message = !this.context.ego ? '当前地图尚无自车 · 可在「车辆运行控制」中创建自车'
          : !data.ego ? '自车已就绪 · 等待车载激光雷达数据'
          : '点云车辆与当前自车不一致 · 等待正确来源'
        this.callbacks.feed({ state: 'waiting', message, received: 0 })
        return
      }
      const nextCursor = typeof data?.metadata?.scan_cursor === 'string' ? data.metadata.scan_cursor : null
      // Older gateways can send the same JSON again. Check identity and source
      // first, then skip re-normalizing (and allocating) every point in it.
      if (data?.ok && Array.isArray(data.points) && data.points.length > 0 &&
        data.frame === this.lastFrame && data.updated_at === this.lastUpdatedAt && nextCursor === cursor) return
      const frame = normalizeFrame(data)
      if (!frame || frame.points.length === 0) {
        this.clearCloud()
        this.callbacks.feed({ state: 'waiting', message: data.error || '传感器暂无有效回波', received: 0 })
        return
      }
      if (frame.frame !== this.lastFrame || frame.updatedAt !== this.lastUpdatedAt || nextCursor !== cursor) {
        this.lastNewAt = Date.now(); this.lastFrame = frame.frame; this.lastUpdatedAt = frame.updatedAt
        this.scanCursor = nextCursor
        this.history = appendFrame(this.history, frame)
        // Restart the scroll from where the car is when this scan lands: the
        // cloud is rebuilt in that frame, so the group transform goes back to
        // identity and the previous slide is accounted for by the new scan.
        this.adoptAnchor(this.renderEgo(), frame.age ?? 0)
        this.refreshCloud()
        this.callbacks.feed({ state: 'live', message: '仿真引擎 LiDAR · 实时', received: this.lastNewAt })
      }
    } catch (cause) {
      if (this.active(epoch)) this.callbacks.feed({ state: 'stale', message: cause instanceof Error && cause.name === 'AbortError'
        ? '点云请求超时' : `点云读取失败：${cause instanceof Error ? cause.message : String(cause)}`, received: this.lastNewAt })
    } finally {
      if (this.active(epoch)) this.cloudTimer = setTimeout(() => { this.cloudTimer = null; void this.pollCloud(epoch) }, 100)
    }
  }
  private async pollRoad(epoch: number) {
    try {
      const data = await this.read('/engine-api/lidar/road', 15000)
      if (!this.active(epoch)) return
      const world = this.context.worldId
      if (data.ok && world && typeof data.world_id === 'string' && data.world_id !== world) {
        this.scene.setRoad(null); this.callbacks.road('missing', '地图世界来源已改变 · 等待当前世界')
      } else if (data.ok && this.context.currentMap && data.map && mapName(data.map) !== mapName(this.context.currentMap)) {
        this.scene.setRoad(null); this.callbacks.road('missing', '地图来源已改变 · 等待当前地图')
      } else if (data.ok && this.context.ego && data.ego && String(data.ego.id) !== String(this.context.ego.id)) {
        this.scene.setRoad(null); this.callbacks.road('missing', '地图自车锚点已改变 · 等待当前自车')
      } else if (data.ok) {
        const confirmedArrows = world && data.world_id === world
        this.scene.setRoad(confirmedArrows || !data.direction_arrows ? data : { ...data, direction_arrows: [] })
        this.scene.overlay.setEgo(this.context.ego || data.ego)
        this.callbacks.road('ready', '')
      } else { this.scene.setRoad(null); this.callbacks.road('missing', data.error || '地图无数据') }
      this.callbacks.overlay({ ...this.scene.overlay.counts })
    } catch (cause) {
      if (this.active(epoch)) this.callbacks.road('error', cause instanceof Error && cause.name === 'AbortError'
        ? '地图请求超时' : `地图读取失败：${cause instanceof Error ? cause.message : String(cause)}`)
    } finally {
      if (this.active(epoch)) this.roadTimer = setTimeout(() => { this.roadTimer = null; void this.pollRoad(epoch) }, 1500)
    }
  }
  private stopRequests() {
    if (this.cloudTimer) clearTimeout(this.cloudTimer)
    if (this.roadTimer) clearTimeout(this.roadTimer)
    this.cloudTimer = null; this.roadTimer = null
    this.controllers.forEach((timeout, controller) => { clearTimeout(timeout); controller.abort() }); this.controllers.clear()
  }
  dispose() {
    if (this.disposed) return
    this.disposed = true; this.epoch++; this.stopRequests(); clearInterval(this.freshnessTimer)
    this.history = []
  }
}
