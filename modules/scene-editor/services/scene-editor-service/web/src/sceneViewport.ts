import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { assetFrame, actorWorld, fromThree, signedYaw, toThree } from './assetFrame'
import { assetKey, createSceneAssetCache, type AssetLease, type SceneAssetCache, type ScenePrototype } from './sceneAssetCache'
import type { ActorAssetRecord } from './assetTypes'
import type { SceneActor, ScenePoint, ScenePose } from './sceneDocument'
import { meshStrip, type RoadPreviewData, type XY } from './roads'
import { brokenMarking } from './roadRendering'
import { loadEditorTexture } from './editorTexture'
import type { SceneScript } from './sceneScript'

export type ViewActor = Pick<SceneActor, 'id' | 'assetId' | 'assetVersion' | 'kind' | 'blueprintId' | 'role' | 'pose' | 'assetDigest' | 'nativeBinding'> & { route: readonly ScenePoint[] }
export interface PoseUpdate { id: string; pose: ScenePose }
export interface RouteUpdate { id: string; route: ScenePoint[] }
export type ViewMode = 'move' | 'rotate' | 'route' | 'box'
export interface SelectionBox { x: number; y: number; width: number; height: number }
export interface ViewStats {
  fps: number; drawCalls: number; triangles: number; frame: number
  instanceCount: number; visibleCount: number; meshInstances: number
  assetCount: number; pendingCount: number; width: number; height: number; pixelRatio: number
}
interface Events {
  select(ids: string[]): void
  poses(updates: PoseUpdate[]): void
  route(update: RouteUpdate): void
  error(message: string): void
  box(rect?: SelectionBox): void
  stats(data: ViewStats): void
}

type Placement = { id: string; world: T.Matrix4; bounds: T.Box3 }
interface Batch {
  frame: ReturnType<typeof assetFrame>
  leases: AssetLease<ScenePrototype>[]
  placements: Placement[]
  model?: ScenePrototype
  draws: T.InstancedMesh[]
  reason?: string
  ownedModel?: boolean
}
/** A symbolic heading marker, deliberately not a vehicle mesh or physical bounding box. */
function poseMarker(): ScenePrototype {
  const geometry = new T.BufferGeometry().setAttribute('position', new T.Float32BufferAttribute([
    .9,0,0, -.4,.35,0, -.15,0,0, .9,0,0, -.15,0,0, -.4,-.35,0,
  ], 3))
  geometry.computeBoundingBox()
  const material = new T.MeshBasicMaterial({ color: 0x38bdf8, side: T.DoubleSide })
  const bounds = geometry.boundingBox!.clone().expandByScalar(.08)
  return { parts: [{ geometry, material, local: new T.Matrix4() }], bounds, skinnedParts: 0, dispose() { geometry.dispose(); material.dispose() } }
}

function message(error: unknown) { return error instanceof Error ? error.message : '资产载入失败' }
function dropDraws(batch: Batch) {
  for (const mesh of batch.draws) {
    mesh.removeFromParent()
    mesh.dispose()
  }
  batch.draws = []
}

/** Render-only placement data. Removing the last holder invalidates a pending batch. */
export class ActorLayer {
  readonly root = new T.Group()
  private readonly batches = new Map<string, Batch>()
  private readonly placements = new Map<string, { batch: Batch; instance: Placement }>()
  private readonly frustum = new T.Frustum()
  private errors: string[] = []
  private lastError = ''
  private disposed = false
  visibleCount = 0
  meshInstances = 0

  constructor(private invalidate: () => void, private notify: (message: string) => void,
              private pool: SceneAssetCache<ScenePrototype> = createSceneAssetCache()) {}

  get size() { return this.placements.size }
  get assetCount() { return this.pool.size }
  get pendingCount() { return this.pool.pending }

  private report() {
    const problems = [...this.errors]
    for (const entry of this.batches.values()) if (entry.reason) problems.push(entry.reason)
    const next = [...new Set(problems)].join(' · ')
    if (next !== this.lastError) { this.lastError = next; this.notify(next) }
  }

  private clearBatch(key: string, batch: Batch) {
    this.batches.delete(key)
    dropDraws(batch)
    for (const lease of batch.leases) lease.release()
    if (batch.ownedModel) batch.model?.dispose()
  }

  replace(actors: readonly ViewActor[], assets: readonly ActorAssetRecord[], nativeIds: readonly string[] = []) {
    if (this.disposed) return
    this.errors = []
    this.placements.clear()
    const byVersion = new Map<string, ActorAssetRecord>()
    const invalid = new Set<string>()
    for (const asset of assets) {
      const address = asset.assetId + '@' + asset.version
      if (byVersion.has(address)) invalid.add(address)
      byVersion.set(address, asset)
    }
    const groups = new Map<string, { record: ActorAssetRecord; actors: ViewActor[] }>()
    const native = new Set(nativeIds), markerRows: ViewActor[] = []
    for (const actor of actors) {
      if (native.has(actor.id)) { markerRows.push(actor); continue }
      const address = actor.assetId + '@' + actor.assetVersion
      const record = byVersion.get(address)
      try {
        if (!record || invalid.has(address) || record.kind !== actor.kind || (record.blueprintId ?? null) !== (actor.blueprintId ?? null))
          throw new Error('缺少唯一匹配的资产版本、种类或蓝图')
        if (actor.assetDigest !== undefined && actor.assetDigest !== record.source.sha256) throw new Error('参与者原件摘要与已读回的资产版本不一致')
        const key = assetKey(record)
        const group = groups.get(key) ?? { record, actors: [] }
        group.actors.push(actor)
        groups.set(key, group)
      } catch (error) { this.errors.push(address + ' ' + message(error)) }
    }
    for (const [key, batch] of this.batches) {
      if ((!groups.has(key) && !(key === 'native-pose-marker' && markerRows.length)) || batch.reason) this.clearBatch(key, batch)
    }
    for (const [key, { record, actors: rows }] of groups) {
      try {
        const frame = assetFrame(record)
        const existing = this.batches.get(key)
        const batch: Batch = existing ?? { frame, leases: [], placements: [], draws: [] }
        batch.frame = frame
        batch.placements = rows.map(row => ({
          id: row.id, world: actorWorld(row.pose).multiply(frame.glb), bounds: new T.Box3(),
        }))
        this.batches.set(key, batch)
        while (batch.leases.length > rows.length) batch.leases.pop()!.release()
        while (batch.leases.length < rows.length) batch.leases.push(this.pool.acquire(record))
        if (batch.model) this.install(batch, batch.model)
        else if (!existing) {
          batch.leases[0].ready.then(model => {
            if (this.batches.get(key) !== batch) return
            this.install(batch, model)
            this.invalidate()
          }).catch((error: unknown) => {
            if (this.batches.get(key) !== batch) return
            this.clearBatch(key, batch)
            batch.leases = []
            batch.model = undefined
            this.batches.set(key, batch)
            batch.reason = record.assetId + ' ' + message(error)
            this.report()
            this.invalidate()
          })
        }
      } catch (error) {
        const batch = this.batches.get(key)
        if (batch) this.clearBatch(key, batch)
        this.errors.push(record.assetId + ' ' + message(error))
      }
    }
    if (markerRows.length) {
      const key = 'native-pose-marker', previous = this.batches.get(key)
      const batch: Batch = previous ?? { frame: { glb: new T.Matrix4(), collision: new T.Matrix4(), collisionCenter: new T.Vector3() }, leases: [], placements: [], draws: [], ownedModel: true }
      batch.placements = markerRows.map(actor => ({ id: actor.id, world: actorWorld(actor.pose), bounds: new T.Box3() }))
      this.batches.set(key, batch); this.install(batch, batch.model ?? poseMarker())
    }
    this.report()
    this.invalidate()
  }

  private install(batch: Batch, model: ScenePrototype) {
    batch.model = model
    if (!batch.draws.length || batch.draws[0].instanceMatrix.count < batch.placements.length) {
      dropDraws(batch)
      const capacity = T.MathUtils.ceilPowerOfTwo(batch.placements.length)
      for (const part of model.parts) {
        const mesh = new T.InstancedMesh(part.geometry, part.material, capacity)
        mesh.instanceMatrix.setUsage(T.DynamicDrawUsage)
        mesh.count = 0
        mesh.boundingSphere = new T.Sphere()
        this.root.add(mesh)
        batch.draws.push(mesh)
      }
    }
    for (const instance of batch.placements) {
      instance.bounds.copy(model.bounds).applyMatrix4(instance.world)
      this.placements.set(instance.id, { batch, instance })
    }
  }

  /** Frustum test per actor, prior to writing the compact GPU instance list. */
  cull(camera: T.Camera) {
    camera.updateMatrixWorld()
    const projection = new T.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
    this.frustum.setFromProjectionMatrix(projection)
    this.visibleCount = this.meshInstances = 0
    const product = new T.Matrix4()
    for (const batch of this.batches.values()) {
      if (!batch.model) continue
      const rows = batch.placements.filter(i => this.frustum.intersectsBox(i.bounds))
      rows.sort((a, b) => b.bounds.distanceToPoint(camera.position) - a.bounds.distanceToPoint(camera.position))
      this.visibleCount += rows.length
      this.meshInstances += rows.length * batch.draws.length
      const bound = new T.Box3()
      for (const row of rows) bound.union(row.bounds)
      for (let i = 0; i < batch.draws.length; ++i) {
        const mesh = batch.draws[i]
        mesh.count = rows.length
        mesh.visible = rows.length > 0
        if (!rows.length) continue
        bound.getBoundingSphere(mesh.boundingSphere!)
        for (let slot = 0; slot < rows.length; ++slot)
          mesh.setMatrixAt(slot, product.multiplyMatrices(rows[slot].world, batch.model.parts[i].local))
        mesh.instanceMatrix.needsUpdate = true
      }
    }
  }

  preview(updates: readonly PoseUpdate[]) {
    for (const { id, pose } of updates) {
      const row = this.placements.get(id)
      if (!row?.batch.model) continue
      actorWorld(pose, row.instance.world).multiply(row.batch.frame.glb)
      row.instance.bounds.copy(row.batch.model.bounds).applyMatrix4(row.instance.world)
    }
    this.invalidate()
  }

  bounds(ids?: readonly string[]) {
    const result = new T.Box3()
    if (ids) {
      for (const id of ids) {
        const row = this.placements.get(id)
        if (row) result.union(row.instance.bounds)
      }
    } else for (const row of this.placements.values()) result.union(row.instance.bounds)
    return result
  }

  /** Broad phase by transformed bounds, then the actual posed triangles. */
  pick(ray: T.Raycaster): string | undefined {
    const point = new T.Vector3()
    let id: string | undefined, distance = Infinity
    for (const { instance, batch } of this.placements.values()) {
      if (!ray.ray.intersectBox(instance.bounds, point)) continue
      for (const part of batch.model!.parts) {
        const rayMesh = new T.Mesh(part.geometry, part.material)
        rayMesh.matrixWorld.multiplyMatrices(instance.world, part.local)
        const intersections: T.Intersection[] = []
        rayMesh.raycast(ray, intersections)
        for (const hit of intersections) if (hit.distance < distance) {
          distance = hit.distance
          id = instance.id
        }
      }
    }
    return id
  }

  inBox(camera: T.Camera, min: T.Vector2, max: T.Vector2) {
    const ids: string[] = []
    for (const { instance } of this.placements.values()) {
      const center = instance.bounds.getCenter(new T.Vector3()).project(camera)
      if (Math.abs(center.z) <= 1 && center.x >= min.x && center.x <= max.x &&
          center.y >= min.y && center.y <= max.y) ids.push(instance.id)
    }
    return ids
  }

  dispose() {
    if (this.disposed) return
    this.disposed = true
    this.placements.clear()
    for (const [key, batch] of this.batches) this.clearBatch(key, batch)
    this.pool.dispose()
  }
}

interface RoadTextures { concrete: T.Texture; asphalt: T.Texture; normal: T.Texture }
function freeLayer(group: T.Group) {
  const materials = new Set<T.Material>()
  for (const node of group.children) {
    if (node instanceof T.Mesh || node instanceof T.Line || node instanceof T.Points) {
      node.geometry.dispose()
      if (Array.isArray(node.material)) node.material.forEach(m => materials.add(m))
      else materials.add(node.material)
    }
  }
  group.clear()
  materials.forEach(material => material.dispose())
}

/** Only the inspected road's edge samples can define pavement and markings. */
export function roadLayer(preview: RoadPreviewData, textures: RoadTextures): T.Group {
  const root = new T.Group()
  const materials = new Map<string, T.Material>()
  function add(type: string, xyz: Float32Array) {
    if (!xyz.length) return
    const geometry = new T.BufferGeometry()
    const position = new T.BufferAttribute(xyz, 3)
    geometry.setAttribute('position', position)
    if (type !== 'mark') {
      const uv = new Float32Array(position.count * 2)
      for (let i = 0; i < position.count; ++i) {
        uv[i * 2] = position.getX(i) / 6
        uv[i * 2 + 1] = position.getZ(i) / 6
      }
      geometry.setAttribute('uv', new T.BufferAttribute(uv, 2))
      geometry.computeVertexNormals()
    }
    let material = materials.get(type)
    if (!material) {
      material = type === 'mark'
        ? new T.MeshBasicMaterial({ color: 0xe8e8de, side: T.DoubleSide })
        : new T.MeshStandardMaterial({
          color: type === 'sidewalk' ? 0xe0e2df : type === 'shoulder' ? 0x969c98 : 0x899392,
          map: type === 'sidewalk' ? textures.concrete : textures.asphalt,
          normalMap: type === 'driving' ? textures.normal : null, roughness: .95, side: T.DoubleSide,
        })
      materials.set(type, material)
    }
    root.add(new T.Mesh(geometry, material))
  }
  try {
    for (const road of preview.roads) for (const lane of road.lanes) {
      add(lane.type, meshStrip(lane.leftEdge, lane.rightEdge, lane.type === 'sidewalk' ? .12 : .01))
      if (lane.type !== 'driving' || lane.marking === 'none') continue
      for (const edge of [lane.leftEdge, lane.rightEdge]) {
        if (edge.length !== lane.centerline.length) throw new Error('标线与道路中线采样不一致')
        const inner = edge.map(([x, y], index): XY => {
          const [cx, cy] = lane.centerline[index], length = Math.hypot(cx - x, cy - y)
          if (!Number.isFinite(length) || !length) throw new Error('标线宽度参考无效')
          return [x + .1 * (cx - x) / length, y + .1 * (cy - y) / length]
        })
        add('mark', lane.marking === 'broken' ? brokenMarking(edge, inner) : meshStrip(edge, inner, .025))
      }
    }
    if (!root.children.length) throw new Error('道路没有可渲染的车道网格')
    return root
  } catch (error) {
    freeLayer(root)
    throw error
  }
}

type DragData =
  | { kind: 'box'; additive: boolean }
  | { kind: 'pose'; mode: 'move' | 'rotate'; poses: PoseUpdate[]; anchor: ScenePoint }
  | { kind: 'route'; actor: ViewActor; index: number; remove: boolean; z: number }
type Drag = DragData & { pointer: number; start: T.Vector2 }

/** Preview always starts from the frozen pointer-down values, never the last preview. */
export function transformPoses(rows: readonly PoseUpdate[], dx: number, dy: number, yawDelta: number): PoseUpdate[] {
  return rows.map(({ id, pose }) => ({
    id, pose: { ...pose, x: pose.x + dx, y: pose.y + dy, yawDeg: yawDelta ? signedYaw(pose.yawDeg + yawDelta) : pose.yawDeg },
  }))
}

export function changeRoute(actor: ViewActor, index: number, point?: ScenePoint): RouteUpdate {
  const route = actor.route.map(row => ({ ...row }))
  if (index < -1 || index >= route.length || (index < 0 && !point)) throw new Error('路线点不存在')
  if (!point) route.splice(index, 1)
  else if (index < 0) route.push({ ...point })
  else route[index] = { ...point }
  return { id: actor.id, route }
}

function routeActor(actors: ReadonlyMap<string, ViewActor>, selection: readonly string[]) {
  const actor = selection.length === 1 && actors.get(selection[0])
  return actor && actor.role !== 'static' ? actor : undefined
}

function makeOverlay(overlay: T.Group, layer: ActorLayer, actors: ReadonlyMap<string, ViewActor>,
                     selectedIds: readonly string[], routePreview?: RouteUpdate, poses?: PoseUpdate[]) {
  freeLayer(overlay)
  if (!selectedIds.length) return
  const segments: T.Vector3[] = []
  const preview = new Map(poses?.map(p => [p.id, p.pose]))
  for (const id of selectedIds) {
    const box = layer.bounds([id])
    const pose = preview.get(id) ?? actors.get(id)?.pose
    if (box.isEmpty() || !pose) continue
    const { min, max } = box.expandByScalar(.06)
    const corners = Array.from({ length: 8 }, (_, i) =>
      new T.Vector3(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z))
    for (let i = 0; i < 8; ++i) for (const bit of [1, 2, 4]) {
      if (!(i & bit)) segments.push(corners[i], corners[i | bit])
    }
    const frame = actorWorld(pose)
    const scale = Math.hypot(max.x - min.x, max.z - min.z) * .65
    const tip = new T.Vector3(scale, 0, .06).applyMatrix4(frame)
    segments.push(new T.Vector3(0, 0, .06).applyMatrix4(frame), tip)
    for (const side of [-1, 1]) segments.push(tip, new T.Vector3(scale * .78, scale * .1 * side, .06).applyMatrix4(frame))
  }
  if (segments.length) overlay.add(new T.LineSegments(new T.BufferGeometry().setFromPoints(segments),
    new T.LineBasicMaterial({ color: 0x60c6ff, depthTest: false, depthWrite: false, transparent: true, opacity: .9 })))
  const actor = routeActor(actors, selectedIds)
  if (!actor) return
  const points = (routePreview?.route ?? actor.route).map(toThree)
  if (!points.length) return
  const origin = toThree(preview.get(actor.id) ?? actor.pose)
  overlay.add(new T.Line(new T.BufferGeometry().setFromPoints([origin, ...points]),
    new T.LineBasicMaterial({ color: 0x4ade80, depthTest: false, depthWrite: false, transparent: true })))
  const markers = new T.Points(new T.BufferGeometry().setFromPoints(points),
    new T.PointsMaterial({ color: 0xffcd48, size: 10, sizeAttenuation: false, depthTest: false, depthWrite: false, transparent: true }))
  markers.renderOrder = 1
  overlay.add(markers)
}

export class SceneViewportController {
  private renderer = new T.WebGLRenderer({ antialias: true })
  private canvas = this.renderer.domElement
  private scene = new T.Scene()
  private camera = new T.PerspectiveCamera(45, 1, .05, 10000)
  private controls = new OrbitControls(this.camera, this.canvas)
  private textures: RoadTextures
  private road = new T.Group()
  private roadBounds = new T.Box3()
  private grid = new T.GridHelper(2000, 200, 0x405063, 0x243346)
  private overlay = new T.Group()
  private scriptOverlay = new T.Group()
  private currentScript?: SceneScript
  private layer = new ActorLayer(() => { this.dirty = this.redraw = true }, reason => this.problem('asset', reason))
  private actors = new Map<string, ViewActor>()
  private selection: string[] = []
  private mode: ViewMode = 'move'
  private readonlyView = false
  private drag?: Drag
  private orbitStart?: { pointer: number; point: T.Vector2 }
  private posePreview?: PoseUpdate[]
  private routePreview?: RouteUpdate
  private issues = new Map<string, string>()
  private disposed = false
  private observer: ResizeObserver
  private listeners = new AbortController()
  private dirty = true
  private redraw = true
  private needsFit = false
  private animation = 0
  private frame = 0
  private sampleFrame = 0
  private sampleTime = performance.now()
  private fps = 0

  constructor(private host: HTMLElement, private events: Events) {
    this.scene.background = new T.Color(0x101926)
    this.camera.position.set(18, 32, 25)
    this.controls.maxPolarAngle = Math.PI / 2 - .02
    this.controls.addEventListener('change', this.cameraChanged)
    this.controls.update()
    this.renderer.outputColorSpace = T.SRGBColorSpace
    this.canvas.tabIndex = 0
    this.canvas.setAttribute('aria-label', '场景编排三维视口')
    host.appendChild(this.canvas)
    const texture = (file: string, srgb: boolean) => {
      const map = loadEditorTexture('/textures/' + file, this.listeners.signal,
        () => { this.redraw = true }, () => this.problem(file, '道路纹理加载失败 ' + file))
      if (srgb) map.colorSpace = T.SRGBColorSpace
      map.wrapS = map.wrapT = T.RepeatWrapping
      map.anisotropy = this.renderer.capabilities.getMaxAnisotropy()
      return map
    }
    this.textures = {
      asphalt: texture('clean_asphalt_diff_1k.jpg', true),
      normal: texture('clean_asphalt_nor_gl_1k.jpg', false),
      concrete: texture('concrete_pavement_diff_1k.jpg', true),
    }
    const sun = new T.DirectionalLight(0xffffff, 2.8)
    sun.position.set(80, 160, 70)
    this.overlay.renderOrder = 1
    this.scene.add(this.grid, new T.HemisphereLight(0xe0efff, 0x797765, 2.4), sun, this.layer.root, this.overlay, this.scriptOverlay)
    const { signal } = this.listeners
    this.canvas.addEventListener('pointerdown', this.down, { capture: true, signal })
    this.canvas.addEventListener('pointermove', this.move, { capture: true, signal })
    this.canvas.addEventListener('pointerup', this.up, { capture: true, signal })
    this.canvas.addEventListener('pointercancel', this.abortPointer, { signal })
    this.canvas.addEventListener('lostpointercapture', this.abortPointer, { signal })
    this.canvas.addEventListener('webglcontextlost', event => {
      event.preventDefault()
      this.cancel()
      cancelAnimationFrame(this.animation)
      this.problem('context', '图形上下文丢失，等待浏览器恢复')
    }, { signal })
    this.canvas.addEventListener('webglcontextrestored', () => {
      this.dirty = true
      this.problem('context', '')
      this.animation = requestAnimationFrame(this.render)
    }, { signal })
    window.addEventListener('keydown', event => { if (event.key === 'Escape') this.cancel() }, { signal })
    window.addEventListener('blur', () => this.cancel(), { signal })
    this.observer = new ResizeObserver(this.resize)
    this.observer.observe(host)
    this.resize()
    this.animation = requestAnimationFrame(this.render)
  }

  private problem(key: string, reason: string) {
    if (this.disposed) return
    if (reason) this.issues.set(key, reason)
    else if (!this.issues.delete(key)) return
    this.events.error([...this.issues.values()].join(' · '))
  }

  private cameraChanged = () => { this.dirty = true }
  private resize = () => {
    if (this.disposed) return
    const { width, height } = this.host.getBoundingClientRect()
    if (!(width && height)) return
    this.renderer.setPixelRatio(window.devicePixelRatio)
    this.renderer.setSize(width, height)
    this.camera.aspect = width / height
    this.camera.updateProjectionMatrix()
    this.dirty = true
  }

  private render = (now: number) => {
    if (this.disposed) return
    try {
      if (window.devicePixelRatio !== this.renderer.getPixelRatio()) this.resize()
      if (this.needsFit && !this.layer.pendingCount) this.fit()
      this.controls.update()
      if (this.dirty) {
        this.layer.cull(this.camera)
        this.dirty = false
      }
      if (this.redraw) {
        makeOverlay(this.overlay, this.layer, this.actors, this.selection, this.routePreview, this.posePreview)
        this.redraw = false
      }
      this.renderer.render(this.scene, this.camera)
      ++this.frame
      if (now - this.sampleTime >= 500) {
        this.fps = (this.frame - this.sampleFrame) * 1000 / (now - this.sampleTime)
        this.sampleFrame = this.frame
        this.sampleTime = now
        this.events.stats(this.diagnostics())
      }
      this.animation = requestAnimationFrame(this.render)
    } catch (error) {
      this.cancel()
      this.problem('render', '三维视口渲染已中止 ' + message(error))
    }
  }

  diagnostics(): ViewStats {
    const { x: width, y: height } = this.renderer.getDrawingBufferSize(new T.Vector2())
    const { calls, triangles } = this.renderer.info.render
    return {
      width, height, pixelRatio: this.renderer.getPixelRatio(), fps: this.fps, frame: this.frame,
      drawCalls: calls, triangles, instanceCount: this.layer.size, visibleCount: this.layer.visibleCount,
      meshInstances: this.layer.meshInstances, assetCount: this.layer.assetCount, pendingCount: this.layer.pendingCount,
    }
  }

  setMode(mode: ViewMode, readonlyView: boolean) {
    this.cancel()
    this.mode = mode
    this.readonlyView = readonlyView
    this.canvas.style.cursor = mode === 'box' || mode === 'route' ? 'crosshair' : 'default'
  }

  setRoad(preview: RoadPreviewData | null) {
    this.cancel()
    freeLayer(this.road)
    this.road.removeFromParent()
    this.roadBounds.makeEmpty()
    this.problem('road', '')
    if (!preview) return
    try {
      this.road = roadLayer(preview, this.textures)
      this.roadBounds.setFromObject(this.road)
      this.scene.add(this.road)
      this.needsFit = true
    } catch (error) { this.problem('road', message(error)) }
  }

  setScript(script?: SceneScript) {
    this.currentScript = script
    freeLayer(this.scriptOverlay); this.scriptOverlay.clear()
    if (!script) return
    const line = (points: ScenePoint[], color: number) => {
      const geometry = new T.BufferGeometry().setFromPoints(points.map(p => toThree({ ...p, z: p.z + .08 })))
      this.scriptOverlay.add(new T.Line(geometry, new T.LineBasicMaterial({ color, depthTest: false })))
    }
    for (const s of script.stopLines) line([s.start, s.end], 0xf8fafc)
    for (const e of script.events) {
      if (e.trigger.type !== 'distance-to-line') continue
      const s = script.stopLines.find(l => l.id === e.trigger.stopLineId)
      if (!s) continue
      const yaw = s.approachYawDeg * Math.PI / 180, p = { x: (s.start.x + s.end.x) / 2 - Math.cos(yaw) * e.trigger.value, y: (s.start.y + s.end.y) / 2 - Math.sin(yaw) * e.trigger.value, z: (s.start.z + s.end.z) / 2 }
      line([{ x: p.x - Math.sin(yaw), y: p.y + Math.cos(yaw), z: p.z }, { x: p.x + Math.sin(yaw), y: p.y - Math.cos(yaw), z: p.z }], 0xf59e0b)
      line([p, { x: (s.start.x + s.end.x) / 2, y: (s.start.y + s.end.y) / 2, z: p.z }], 0xf59e0b)
    }
    for (const rule of script.evaluations) {
      if (!rule.overtaking || !rule.targetId) continue
      const target = this.actors.get(rule.targetId)
      if (!target) continue
      const radius = rule.overtaking.triggerDistanceM
      line(Array.from({ length: 65 }, (_, i) => ({ x: target.pose.x + Math.cos(i * Math.PI / 32) * radius, y: target.pose.y + Math.sin(i * Math.PI / 32) * radius, z: target.pose.z })), 0xf59e0b)
    }
    this.dirty = true
  }

  setActors(actors: readonly ViewActor[], assets: readonly ActorAssetRecord[], nativeIds: readonly string[] = []) {
    this.cancel()
    if (!this.actors.size && actors.length && this.roadBounds.isEmpty()) this.needsFit = true
    this.actors = new Map(actors.map(actor => [actor.id, actor]))
    this.layer.replace(actors, assets, nativeIds)
    this.setScript(this.currentScript)
  }

  select(ids: readonly string[]) {
    if (this.selection.length === ids.length && ids.every((id, i) => this.selection[i] === id)) return
    this.cancel()
    this.selection = [...ids]
    this.redraw = true
  }

  private sendSelection(ids: string[]) {
    this.select(ids)
    this.events.select(ids)
  }

  private frameBounds(bounds: T.Box3) {
    if (bounds.isEmpty()) return
    const target = bounds.getCenter(this.controls.target)
    const back = new T.Vector3(.25, .9, .7).normalize()
    const right = new T.Vector3().crossVectors(this.camera.up, back).normalize()
    const up = new T.Vector3().crossVectors(back, right)
    const halfVertical = Math.tan(T.MathUtils.degToRad(this.camera.fov / 2))
    let distance = 2
    // Solve the perspective inequalities at each corner. Reserve CSS margins for editing tools.
    for (let i = 0; i < 8; ++i) {
      const { min, max } = bounds
      const corner = new T.Vector3(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z).sub(target)
      const span = Math.max(Math.abs(corner.dot(right)) / this.camera.aspect, Math.abs(corner.dot(up)))
      distance = Math.max(distance, corner.dot(back) + span / (halfVertical * .7))
    }
    this.camera.position.copy(back).multiplyScalar(distance).add(target)
    this.camera.near = Math.min(.05, distance / 100)
    this.camera.far = Math.max(10000, distance * 4)
    this.camera.updateProjectionMatrix()
    this.controls.update()
    this.dirty = true
  }

  fit() {
    this.cancel()
    this.needsFit = false
    const bounds = this.layer.bounds().union(this.roadBounds)
    for (const row of this.actors.values()) for (const point of row.route) bounds.expandByPoint(toThree(point))
    this.frameBounds(bounds)
  }

  focus(ids: readonly string[]) {
    this.cancel()
    this.needsFit = false
    this.frameBounds(this.layer.bounds(ids))
  }


  private point(event: PointerEvent) {
    const rect = this.canvas.getBoundingClientRect()
    return new T.Vector2(event.clientX - rect.left, event.clientY - rect.top)
  }

  private ndc(point: T.Vector2) {
    const { width, height } = this.canvas.getBoundingClientRect()
    return new T.Vector2(2 * point.x / width - 1, 1 - 2 * point.y / height)
  }

  private ray(point: T.Vector2) {
    const ray = new T.Raycaster()
    this.camera.updateMatrixWorld()
    ray.setFromCamera(this.ndc(point), this.camera)
    return ray
  }

  private ground(point: T.Vector2, z: number) {
    const plane = new T.Plane(new T.Vector3(0, 1, 0), -z)
    const result = this.ray(point).ray.intersectPlane(plane, new T.Vector3())
    return result ? { ...fromThree(result), z } : undefined
  }

  /** Convert an actual canvas drop into ENU metres on the z=0 work plane.
   * Missing intersections and off-canvas pointers never acquire a guessed pose.
   */
  dropPoint(clientX: number, clientY: number): ScenePoint | null {
    if (this.disposed || this.readonlyView || !Number.isFinite(clientX) || !Number.isFinite(clientY)) return null
    const rect = this.canvas.getBoundingClientRect()
    if (!(rect.width > 0 && rect.height > 0) || clientX < rect.left || clientY < rect.top
        || clientX > rect.left + rect.width || clientY > rect.top + rect.height) return null
    const point = this.ground(new T.Vector2(clientX - rect.left, clientY - rect.top), 0)
    return point && [point.x, point.y, point.z].every(value => Number.isFinite(value) && Math.abs(value) <= 1_000_000) ? point : null
  }

  private routeHit(actor: ViewActor, point: T.Vector2) {
    const { width, height } = this.canvas.getBoundingClientRect()
    let result = -1, min = 10
    actor.route.forEach((row, index) => {
      const p = toThree(row).project(this.camera)
      if (Math.abs(p.z) > 1) return
      const distance = point.distanceTo(new T.Vector2((p.x + 1) * width / 2, (1 - p.y) * height / 2))
      if (distance <= min) { result = index; min = distance }
    })
    return result
  }

  private down = (event: PointerEvent) => {
    if (this.drag) { event.stopImmediatePropagation(); return }
    if (event.button !== 0 || !event.isPrimary) return
    this.problem('gesture', '')
    this.canvas.focus({ preventScroll: true })
    const start = this.point(event), pointer = event.pointerId
    const additive = event.shiftKey || event.ctrlKey || event.metaKey
    const begin = (data: DragData) => {
      event.stopImmediatePropagation()
      this.canvas.setPointerCapture(pointer)
      this.controls.enabled = false
      this.drag = { ...data, pointer, start }
    }
    if (this.mode === 'box') return begin({ kind: 'box', additive })
    if (this.mode === 'route' && !this.readonlyView) {
      const actor = routeActor(this.actors, this.selection)
      if (actor) {
        const index = this.routeHit(actor, start)
        if (index < 0 && event.shiftKey) { event.stopImmediatePropagation(); return }
        return begin({ kind: 'route', actor, index, remove: event.shiftKey, z: actor.route[index]?.z ?? actor.pose.z })
      }
    }
    const hit = this.layer.pick(this.ray(start))
    if (!hit) {
      if (!additive) this.orbitStart = { pointer, point: start }
      return
    }
    event.stopImmediatePropagation()
    const seen = this.selection.includes(hit)
    if (additive) return this.sendSelection(seen ? this.selection.filter(id => id !== hit) : [...this.selection, hit])
    if (!seen) this.sendSelection([hit])
    if (this.readonlyView || this.mode === 'route') return
    if (this.selection.some(id => this.actors.get(id)?.nativeBinding)) { this.problem('gesture', '地图原生灯位姿固定，不支持移动/旋转；整组未修改'); return }
    const anchor = this.ground(start, this.actors.get(hit)!.pose.z)
    if (!anchor) return
    if (this.selection.some(id => {
      const actor = this.actors.get(id)
      return !actor || ![actor.pose.x, actor.pose.y, actor.pose.z, actor.pose.yawDeg].every(Number.isFinite)
    })) {
      this.problem('gesture', '所选对象包含未解析或缺失的业务位姿，整次手势未应用，请先核对全部目标')
      return
    }
    const poses = this.selection.map(id => ({ id, pose: { ...this.actors.get(id)!.pose } }))
    begin({ kind: 'pose', mode: this.mode, anchor, poses })
  }

  private updateDrag(drag: Drag, end: T.Vector2) {
    const { start } = drag
    const moved = end.distanceTo(start) >= 3
    if (drag.kind === 'box') {
      this.events.box({
        x: Math.min(start.x, end.x), y: Math.min(start.y, end.y),
        width: Math.abs(end.x - start.x), height: Math.abs(end.y - start.y),
      })
    } else if (drag.kind === 'pose') {
      const current = this.ground(end, drag.anchor.z)
      this.posePreview = undefined
      if (moved && drag.mode === 'rotate' && end.x !== start.x) {
        this.posePreview = transformPoses(drag.poses, 0, 0, (end.x - start.x) * .5)
      } else if (moved && current && drag.mode === 'move') {
        this.posePreview = transformPoses(drag.poses, current.x - drag.anchor.x, current.y - drag.anchor.y, 0)
      }
      this.layer.preview(this.posePreview ?? drag.poses)
    } else {
      this.routePreview = undefined
      const hit = this.ground(end, drag.z)
      if (drag.remove && !moved) this.routePreview = changeRoute(drag.actor, drag.index)
      else if (!drag.remove && hit && (drag.index < 0 || moved)) this.routePreview = changeRoute(drag.actor, drag.index, hit)
      this.redraw = true
    }
  }

  private move = (event: PointerEvent) => {
    if (!this.drag || this.drag.pointer !== event.pointerId) return
    event.stopImmediatePropagation()
    this.updateDrag(this.drag, this.point(event))
  }

  private up = (event: PointerEvent) => {
    const end = this.point(event)
    if (this.orbitStart?.pointer === event.pointerId) {
      const click = this.orbitStart.point.distanceTo(end) < 3
      this.orbitStart = undefined
      if (click) this.sendSelection([])
    }
    const drag = this.drag
    if (!drag || drag.pointer !== event.pointerId) return
    event.stopImmediatePropagation()
    this.updateDrag(drag, end)
    const poses = this.posePreview, route = this.routePreview
    this.cancel()
    if (drag.kind === 'box') {
      const a = this.ndc(drag.start), b = this.ndc(end)
      const hits = this.layer.inBox(this.camera, a.clone().min(b), a.max(b))
      this.sendSelection(drag.additive ? [...new Set([...this.selection, ...hits])] : hits)
    } else if (!this.readonlyView) {
      if (poses) this.events.poses(poses)
      else if (route) this.events.route(route)
    }
  }

  private abortPointer = (event: PointerEvent) => {
    if (event.pointerId === this.drag?.pointer || event.pointerId === this.orbitStart?.pointer) this.cancel()
  }

  cancel() {
    this.orbitStart = undefined
    const drag = this.drag
    if (!drag) return
    this.drag = undefined
    this.controls.enabled = true
    if (this.canvas.hasPointerCapture(drag.pointer)) this.canvas.releasePointerCapture(drag.pointer)
    if (drag.kind === 'pose') this.layer.preview(drag.poses)
    if (drag.kind === 'box') this.events.box()
    this.posePreview = undefined
    this.routePreview = undefined
    this.redraw = true
  }

  dispose() {
    if (this.disposed) return
    this.disposed = true
    this.cancel()
    this.listeners.abort()
    cancelAnimationFrame(this.animation)
    this.observer.disconnect()
    this.controls.removeEventListener('change', this.cameraChanged)
    this.controls.dispose()
    this.layer.dispose()
    freeLayer(this.road)
    freeLayer(this.overlay)
    freeLayer(this.scriptOverlay)
    this.grid.dispose()
    Object.values(this.textures).forEach(texture => texture.dispose())
    this.scene.clear()
    this.renderer.dispose()
    this.renderer.forceContextLoss()
    this.canvas.remove()
  }
}
