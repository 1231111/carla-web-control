import { appendFrame, buildCloud, normalizeFrame, sourceMismatch, STALE_AFTER_MS } from './pointCloud.mjs'
import type { CloudData, NormalizedFrame } from './pointCloud.mjs'

export interface LidarContext { connected: boolean; actors: any[]; ego: any; actorEgo?: any; currentMap: string; cameraGeometry: any }
export interface LidarMeta { count: number; frame: number | null; intensity: boolean; scans: number }
export interface LidarFeedStatus { state: 'waiting' | 'live' | 'stale'; message: string; received: number }
export interface OverlayCounts { surfaces: number; crosswalks: number; actors: number; markings?: number; trafficLights?: number }
export interface LiveLidarRenderer {
  setCloud(data: CloudData): void
  setEgoVisible(on: boolean): void
  setActors(actors: any[], ego: any): void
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

/** Native Vue observer for the existing live engine. It never controls a world.
 * Each endpoint has one completion-driven request, with source generations and
 * AbortController cleanup. Rendering receives only existing measured returns.
 */
export class LidarFeed {
  private context: LidarContext = { connected: false, actors: [], ego: null, currentMap: '', cameraGeometry: null }
  private history: NormalizedFrame[] = []
  private sourceKey = ''
  private poseKey = ''
  private epoch = 0
  private disposed = false
  private cloudTimer: ReturnType<typeof setTimeout> | null = null
  private roadTimer: ReturnType<typeof setTimeout> | null = null
  private freshnessTimer: ReturnType<typeof setInterval>
  private controllers = new Map<AbortController, ReturnType<typeof setTimeout>>()
  private lastFrame: number | null = null
  private lastUpdatedAt: number | null = null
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
    const key = JSON.stringify([value.connected, value.currentMap, value.ego?.id])
    this.context = value
    // Boxes, their anchor and the cloud's reprojection all use the Actor lane's
    // ego pose, so the two layers never disagree about where the car is.
    this.scene.setActors(value.connected ? value.actors : [], value.actorEgo ?? value.ego)
    this.scene.setCameraGeometry(value.cameraGeometry)
    // Reprojection must use the freshest ego pose, not the 4 Hz telemetry one:
    // a 250 ms stale anchor at walking speed slides the whole cloud (and the
    // near-field blind zone's edge) up to a metre against the car and the road
    // overlay, which is exactly the reported "black ring stutters" look.
    const anchor = this.renderEgo()
    const pose = JSON.stringify([anchor?.id, anchor?.location, anchor?.rotation])
    if (pose !== this.poseKey && this.history.length) this.refreshCloud()
    this.poseKey = pose
    this.callbacks.overlay({ ...this.scene.overlay.counts })
    if (key === this.sourceKey) return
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
  private clearCloud() {
    this.history = []; this.lastFrame = null; this.lastUpdatedAt = null; this.lastNewAt = 0
    this.refreshCloud()
  }
  private refreshCloud() {
    if (this.disposed) return
    const cloud = buildCloud(this.history, this.settings.color, this.settings.range, this.renderEgo())
    this.scene.setCloud(cloud)
    this.scene.setEgoVisible(this.history.length > 0)
    const latest = this.history[this.history.length - 1]
    this.scene.renderer.domElement.dataset.scanCount = String(this.history.length)
    this.scene.renderer.domElement.dataset.scanFrame = String(latest?.frame ?? '')
    this.callbacks.meta({ count: cloud.count, frame: latest?.frame ?? null, intensity: cloud.hasIntensity, scans: this.history.length })
  }
  private async read(path: string, timeoutMs: number) {
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), timeoutMs)
    this.controllers.set(controller, timeout)
    try {
      const response = await this.request(path, { signal: controller.signal, cache: 'no-store' })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      return await response.json()
    } finally { clearTimeout(timeout); this.controllers.delete(controller) }
  }
  private async pollCloud(epoch: number) {
    try {
      const data = await this.read('/engine-api/lidar', 6000)
      if (!this.active(epoch)) return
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
        this.callbacks.feed({ state: 'waiting', message: '当前地图尚无自车 · 等待场景就绪', received: 0 })
        return
      }
      const frame = normalizeFrame(data)
      if (!frame || frame.points.length === 0) {
        this.clearCloud()
        this.callbacks.feed({ state: 'waiting', message: data.error || '传感器暂无有效回波', received: 0 })
        return
      }
      if (frame.frame !== this.lastFrame || frame.updatedAt !== this.lastUpdatedAt) {
        this.lastNewAt = Date.now(); this.lastFrame = frame.frame; this.lastUpdatedAt = frame.updatedAt
        this.history = appendFrame(this.history, frame)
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
      if (data.ok && this.context.currentMap && data.map && mapName(data.map) !== mapName(this.context.currentMap)) {
        this.scene.setRoad(null); this.callbacks.road('missing', '地图来源已改变 · 等待当前地图')
      } else if (data.ok && this.context.ego && data.ego && String(data.ego.id) !== String(this.context.ego.id)) {
        this.scene.setRoad(null); this.callbacks.road('missing', '地图自车锚点已改变 · 等待当前自车')
      } else if (data.ok) {
        this.scene.setRoad(data); this.scene.overlay.setEgo(this.context.ego || data.ego)
        this.callbacks.overlay({ ...this.scene.overlay.counts }); this.callbacks.road('ready', '')
      } else { this.scene.setRoad(null); this.callbacks.road('missing', data.error || '地图无数据') }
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
