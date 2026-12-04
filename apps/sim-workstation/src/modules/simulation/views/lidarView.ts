// LiDAR BEV viewport. Demo geometry stays independent of the full-resolution
// external XYZI stream; external coordinates and colours are transformed on GPU.
import * as THREE from 'three'
import type { RunState } from '../../../api'
import { EntityMap, tagEntity } from '../models/entityMap'
import { disposeObject3D } from './dispose'

export type LidarColorMode = 'distance' | 'height'

const POINT_COUNT = 4000
const EXTERNAL_INITIAL_CAPACITY = 200000

export interface LidarSensorPose {
  x: number; y: number; z: number
  /** CARLA sensor world rotation, in degrees. */
  pitch: number; yaw: number; roll: number
}

export interface LidarBinaryFrameMetadata {
  sequence: number
  /** Capture time in seconds in the simulation clock (not performance.now). */
  capturedAt: number
  pose?: LidarSensorPose
  /** Equivalent to pose; ordered x,y,z,pitch,yaw,roll as in binary header v1. */
  transform?: readonly [number, number, number, number, number, number]
}

type PendingExternalFrame = {
  points: Float32Array
  metadata: LidarBinaryFrameMetadata
  coordinates: 'sensor' | 'platform'
}

export class LidarView {
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private camera: THREE.OrthographicCamera
  private container: HTMLElement
  private raf = 0
  private disposed = false
  private points: THREE.Points
  private positions = new Float32Array(POINT_COUNT * 3)
  private colors = new Float32Array(POINT_COUNT * 3)
  private baseHeights = new Float32Array(POINT_COUNT) // static height per point (buildings/road)
  private pointSize = 2.5
  private colorMode: LidarColorMode = 'distance'
  // External (CARLA) point cloud mode: points come from the real CARLA
  // LiDAR sensor via /ws/v1/engine/carla/lidar instead of the demo
  // static distribution + vehicle clusters.
  private externalMode = false
  private externalCloud: THREE.Points<THREE.BufferGeometry, THREE.ShaderMaterial>
  private externalData: THREE.InterleavedBuffer
  private externalCapacity = EXTERNAL_INITIAL_CAPACITY
  private pendingExternal: PendingExternalFrame | null = null
  private frameConsumedHandler: ((sequence: number) => void) | null = null
  private externalCount = 0
  private externalFrame = -1
  private externalStats = { received: 0, uploaded: 0, droppedPending: 0, skippedEngineFrames: 0,
    cpuSubmitMs: 0, lastUploadMs: 0, lastReceiveAt: 0, capturedAt: 0 }
  private fps = 0
  private fpsSamples = 0
  private fpsWindowAt = performance.now()
  private externalFallbackSequence = 0
  private view = { x: 0, z: 0, zoom: 1, rot: 0 }
  private dragging = false
  private lastX = 0; private lastY = 0
  private egoMarker: THREE.Mesh
  private npcMarkers = new Map<string, THREE.Mesh>()
  // P09：行人/自行车标记（圆形；行人琥珀色，自行车橙色）。
  private participantMarkers = new Map<string, THREE.Mesh>()
  private trajLine: THREE.Line
  private lastState: RunState | null = null
  // P03 对象树同步：选中高亮 + NPC 显隐（标记）+ 定位。
  private selectedId: string | null = null
  private hiddenNpcIds = new Set<string>()
  // P04：实体 ID 映射、Raycaster 选取。
  private entityMap = new EntityMap()
  private raycaster = new THREE.Raycaster()
  private pickHandler: ((entityId: string | null) => void) | null = null
  // P04：单击 vs 拖动判别（移动 < 6px 且 < 600ms 才算单击选取）。
  private downX = 0; private downY = 0; private downT = 0; private moved = false

  constructor(container: HTMLElement) {
    this.container = container
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    container.appendChild(this.renderer.domElement)
    this.scene.background = new THREE.Color(0x05070a)
    const half = 60
    this.camera = new THREE.OrthographicCamera(-half, half, half, -half, 0.1, 200)
    this.camera.position.set(0, 80, 0); this.camera.up.set(0, 0, -1); this.camera.lookAt(0, 0, 0)
    this.generateStaticPoints()
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', new THREE.BufferAttribute(this.positions, 3))
    geo.setAttribute('color', new THREE.BufferAttribute(this.colors, 3))
    const mat = new THREE.PointsMaterial({ size: this.pointSize, vertexColors: true, sizeAttenuation: false })
    this.points = new THREE.Points(geo, mat)
    this.scene.add(this.points)
    this.externalData = new THREE.InterleavedBuffer(new Float32Array(this.externalCapacity * 4), 4)
    this.externalData.setUsage(THREE.DynamicDrawUsage)
    const externalGeo = this.makeExternalGeometry()
    const externalMaterial = new THREE.ShaderMaterial({
      uniforms: {
        sensorToThree: { value: new THREE.Matrix4() },
        egoThree: { value: new THREE.Vector3() },
        colorMode: { value: 0 },
        pointSize: { value: this.pointSize },
        pixelRatio: { value: Math.min(devicePixelRatio, 2) },
      },
      vertexShader: `
        attribute float intensity;
        uniform mat4 sensorToThree;
        uniform vec3 egoThree;
        uniform float colorMode;
        uniform float pointSize;
        uniform float pixelRatio;
        varying vec3 vColor;
        void main() {
          vec3 world = (sensorToThree * vec4(position, 1.0)).xyz;
          float t;
          if (colorMode < 0.5) {
            t = clamp(length(world.xz - egoThree.xz) / 60.0, 0.0, 1.0);
            vColor = vec3(0.2 + t * 0.8, 0.9 - t * 0.6, 1.0 - t * 0.7);
          } else {
            t = clamp(max(0.0, world.y) / 15.0, 0.0, 1.0);
            vColor = vec3(0.3 + t * 0.7, 0.3 + t * 0.4, 1.0 - t * 0.5);
          }
          vColor *= 0.55 + 0.45 * clamp(intensity, 0.0, 1.0);
          gl_PointSize = pointSize * pixelRatio;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(world, 1.0);
        }`,
      fragmentShader: `
        varying vec3 vColor;
        void main() {
          gl_FragColor = vec4(vColor, 1.0);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }`,
    })
    this.externalCloud = new THREE.Points(externalGeo, externalMaterial)
    this.externalCloud.frustumCulled = false
    this.externalCloud.visible = false
    this.scene.add(this.externalCloud)
    // green planning trajectory (ego route ahead)
    const trajGeo = new THREE.BufferGeometry()
    trajGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(41 * 3), 3))
    this.trajLine = new THREE.Line(trajGeo, new THREE.LineBasicMaterial({ color: 0x00ff66 }))
    this.trajLine.position.y = 0.5; this.scene.add(this.trajLine)
    // ego marker: blue rectangle + heading
    this.egoMarker = new THREE.Mesh(new THREE.PlaneGeometry(4.4, 1.9),
      new THREE.MeshBasicMaterial({ color: 0x2f8cff, side: THREE.DoubleSide }))
    this.egoMarker.rotation.x = -Math.PI / 2; this.egoMarker.position.y = 0.6
    // P04：自车标记挂实体标签，注册进映射表。
    tagEntity(this.egoMarker, 'ego')
    this.entityMap.register('ego', this.egoMarker)
    this.scene.add(this.egoMarker)
    this.bindInput(); this.resize()
    const loop = () => { if (this.disposed) return; this.render(); this.raf = requestAnimationFrame(loop) }
    this.raf = requestAnimationFrame(loop)
    window.addEventListener('resize', this.resize)
  }

  private resize = () => {
    const w = this.container.clientWidth || 500, h = this.container.clientHeight || 500
    if (w <= 0 || h <= 0) return // 面板折叠时容器为 0，不更新成退化宽高比
    this.renderer.setSize(w, h, false)
    const half = 60 / this.view.zoom
    const aspect = w / h
    this.camera.left = -half * aspect; this.camera.right = half * aspect
    this.camera.top = half; this.camera.bottom = -half
    this.camera.updateProjectionMatrix()
  }

  /** P03：面板拖动改变容器尺寸时由外层 ResizeObserver 调用（原只监听 window resize）。 */
  refreshSize() { this.resize() }

  /** Static point distribution: building outlines, road edges, ground scatter. */
  private generateStaticPoints() {
    let i = 0
    const put = (x: number, y: number, z: number, h: number) => {
      if (i >= POINT_COUNT) return
      this.positions[i * 3] = x; this.positions[i * 3 + 1] = y; this.positions[i * 3 + 2] = z
      this.baseHeights[i] = h; i++
    }
    // building perimeters (tall points) — same blocks as driver view, roughly
    const blocks: Array<[number, number, number, number, number]> = [
      [22, 22, 16, 22, 14], [-24, 20, 14, 18, 12], [24, -22, 18, 26, 16], [-22, -24, 15, 20, 13],
      [45, 18, 14, 16, 11], [-45, -18, 16, 20, 12], [18, 45, 14, 14, 10], [-20, -46, 15, 18, 12]
    ]
    for (const [cx, cz, w, h, d] of blocks) {
      for (let k = 0; k < 160; k++) {
        const t = Math.random()
        const edge = Math.floor(Math.random() * 4)
        let x = cx, z = cz
        if (edge === 0) { x = cx - w / 2 + t * w; z = cz - d / 2 } else if (edge === 1) { x = cx - w / 2 + t * w; z = cz + d / 2 }
        else if (edge === 2) { x = cx - w / 2; z = cz - d / 2 + t * d } else { x = cx + w / 2; z = cz - d / 2 + t * d }
        put(x, Math.random() * h, z, h)
      }
    }
    // road edges + lane points
    while (i < POINT_COUNT - 400) {
      const along = (Math.random() - 0.5) * 120
      const lateral = (Math.random() < 0.5 ? -1 : 1) * (6.5 + Math.random() * 0.6)
      if (Math.random() < 0.5) put(along, 0.05, lateral, 0.1); else put(lateral, 0.05, along, 0.1)
    }
    // ground scatter
    while (i < POINT_COUNT) put((Math.random() - 0.5) * 120, 0.02, (Math.random() - 0.5) * 120, 0.05)
  }

  // P04：输入监听须存为字段，dispose 时才能解绑。
  private onPointerDown = (e: PointerEvent) => {
    this.dragging = true
    this.lastX = e.clientX; this.lastY = e.clientY
    this.downX = e.clientX; this.downY = e.clientY; this.downT = performance.now()
    this.moved = false
    try { this.renderer.domElement.setPointerCapture(e.pointerId) } catch { /* headless 环境无 setPointerCapture */ }
  }
  private onPointerMove = (e: PointerEvent) => {
    if (!this.dragging) return
    const dx = e.clientX - this.lastX, dy = e.clientY - this.lastY; this.lastX = e.clientX; this.lastY = e.clientY
    if (Math.abs(e.clientX - this.downX) > 6 || Math.abs(e.clientY - this.downY) > 6) this.moved = true
    if (e.shiftKey) { this.view.rot += dx * 0.005 } // shift-drag rotates
    else { this.view.x -= dx * 0.12 / this.view.zoom; this.view.z -= dy * 0.12 / this.view.zoom } // drag pans
  }
  private onPointerUp = (e: PointerEvent) => {
    this.dragging = false
    // 单击（未拖动、短按）→ Raycaster 选取标记；拖动是平移/旋转，不选取。
    if (!this.moved && performance.now() - this.downT < 600) {
      this.pickHandler?.(this.pick(e.clientX, e.clientY))
    }
  }
  private onWheel = (e: WheelEvent) => {
    e.preventDefault()
    this.view.zoom = THREE.MathUtils.clamp(this.view.zoom * (e.deltaY < 0 ? 1.1 : 0.9), 0.4, 6)
    this.resize()
  }

  private bindInput() {
    const el = this.renderer.domElement
    el.addEventListener('pointerdown', this.onPointerDown)
    el.addEventListener('pointermove', this.onPointerMove)
    el.addEventListener('pointerup', this.onPointerUp)
    el.addEventListener('wheel', this.onWheel, { passive: false })
  }

  /** P04：注册视口点选回调（命中实体 id，未命中 null）。 */
  setPickHandler(fn: ((entityId: string | null) => void) | null) { this.pickHandler = fn }

  /** P04：按实体 id 查渲染对象（业务→渲染方向）。 */
  getEntityObject(entityId: string): THREE.Object3D | undefined {
    return this.entityMap.getObject(entityId)
  }

  /** P04：映射表内实体数（自车 + NPC 标记）。 */
  get entityCount(): number { return this.entityMap.size }

  /**
   * P04：客户端坐标 → Raycaster 求交 → 实体 id。
   * 只对自车与 NPC 标记求交，点云本身不可选；求交异常返回 null，不崩溃。
   */
  pick(clientX: number, clientY: number): string | null {
    try {
      const rect = this.renderer.domElement.getBoundingClientRect()
      const w = rect.width || this.container.clientWidth || 500
      const h = rect.height || this.container.clientHeight || 500
      const ndcX = ((clientX - rect.left) / w) * 2 - 1
      const ndcY = -((clientY - rect.top) / h) * 2 + 1
      return this.pickAt(ndcX, ndcY)
    } catch {
      return null
    }
  }

  /** P04：NDC 坐标（-1..1）→ 实体 id；未命中或异常返回 null。 */
  pickAt(ndcX: number, ndcY: number): string | null {
    try {
      if (!Number.isFinite(ndcX) || !Number.isFinite(ndcY)) return null
      // 选取可能发生在两帧之间：先刷新相机与场景世界矩阵，保证射线用最新位姿。
      this.camera.updateMatrixWorld()
      this.scene.updateMatrixWorld(true)
      this.raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), this.camera)
      const roots: THREE.Object3D[] = [this.egoMarker, ...this.npcMarkers.values(), ...this.participantMarkers.values()]
      const hits = this.raycaster.intersectObjects(roots, true)
      for (const hit of hits) {
        const id = this.entityMap.resolve(hit.object)
        if (id) return id
      }
      return null
    } catch {
      return null
    }
  }

  resetView() { this.view = { x: 0, z: 0, zoom: 1, rot: 0 }; this.resize() }
  setPointSize(s: number) {
    this.pointSize = s
    ;(this.points.material as THREE.PointsMaterial).size = s
    this.externalCloud.material.uniforms.pointSize.value = s
  }
  setColorMode(m: LidarColorMode) {
    this.colorMode = m
    this.externalCloud.material.uniforms.colorMode.value = m === 'distance' ? 0 : 1
  }

  /** P03：对象树选中实体（'ego' | NPC id | null）；选中标记变白放大。 */
  setSelectedEntity(id: string | null) {
    this.selectedId = id
    ;(this.egoMarker.material as THREE.MeshBasicMaterial).color.setHex(id === 'ego' ? 0xffffff : 0x2f8cff)
    this.egoMarker.scale.setScalar(id === 'ego' ? 1.15 : 1)
    for (const [npcId, m] of this.npcMarkers) {
      ;(m.material as THREE.MeshBasicMaterial).color.setHex(npcId === id ? 0xffffff : 0xffaa33)
      m.scale.setScalar(npcId === id ? 1.15 : 1)
    }
    // P09：参与者标记（选中变白放大，否则恢复各自底色）。
    for (const [pid, m] of this.participantMarkers) {
      const base = (m.userData.baseColor as number | undefined) ?? 0xf59e0b
      ;(m.material as THREE.MeshBasicMaterial).color.setHex(pid === id ? 0xffffff : base)
      m.scale.setScalar(pid === id ? 1.15 : 1)
    }
  }

  /** P03：对象树显隐开关（只隐藏标记；Demo 点云的车辆点簇不按车隐藏，见报告）。 */
  setNpcVisible(id: string, visible: boolean) {
    if (visible) this.hiddenNpcIds.delete(id)
    else this.hiddenNpcIds.add(id)
    const m = this.npcMarkers.get(id) ?? this.participantMarkers.get(id)
    if (m) m.visible = visible
  }

  /** P03：定位——把 BEV 视图平移到指定仿真坐标（相对自车偏移）。 */
  focusOn(x: number, y: number) {
    const e = this.lastState?.ego
    if (!e) return
    this.view.x = x - e.x
    this.view.z = -y + e.y
  }

  get isExternalMode() { return this.externalMode }

  /** External-mode switch. Turning it off restores the demo point cloud. */
  setExternalMode(on: boolean) {
    if (on === this.externalMode) return
    this.externalMode = on
    this.points.visible = !on
    this.externalCloud.visible = on
    if (!on) {
      this.pendingExternal = null
      this.externalCount = 0
      this.externalCloud.geometry.setDrawRange(0, 0)
      this.points.geometry.setDrawRange(0, POINT_COUNT)
      if (this.lastState) this.update(this.lastState)
      else this.restoreDemoPositions()
    }
  }
  exitExternalMode() { this.setExternalMode(false) }

  /** Source reset / CARLA waiting: show an empty external viewport, never Demo. */
  clearExternalFrame() {
    if (this.disposed) return
    this.pendingExternal = null
    this.externalCount = 0
    this.externalFrame = -1
    this.externalStats.lastReceiveAt = 0
    this.externalCloud.geometry.setDrawRange(0, 0)
    this.setExternalMode(true)
  }

  /** Legacy JSON fallback: platform world [east, north, up, intensity].
   * This path alone packs nested arrays; the binary path never loops over points.
   */
  setExternalPoints(points: Array<[number, number, number, number]>, frame = -1) {
    if (this.disposed || !points || points.length === 0) return
    const packed = new Float32Array(points.length * 4)
    for (let i = 0; i < points.length; i++) {
      const p = points[i]
      packed[i * 4] = p[0]; packed[i * 4 + 1] = p[1]
      packed[i * 4 + 2] = p[2]; packed[i * 4 + 3] = p[3] || 0
    }
    this.queueExternal({ points: packed, metadata: { sequence: frame < 0 ? ++this.externalFallbackSequence : frame,
      capturedAt: 0 }, coordinates: 'platform' })
  }

  /** Keep the Float32Array view alive until the next animation frame. No copy,
   * decoding, recolouring or GPU submission occurs in the WebSocket callback.
   * Ownership: caller must not reuse/mutate this view before it is consumed.
   */
  setExternalBinaryFrame(points: Float32Array, metadata: LidarBinaryFrameMetadata) {
    if (this.disposed) return
    if (!(points instanceof Float32Array) || points.length % 4 !== 0) {
      throw new TypeError('LiDAR binary frame must contain complete float32 XYZI records')
    }
    const transform = metadata?.transform
    const pose = metadata?.pose ?? (transform ? { x: transform[0], y: transform[1], z: transform[2],
      pitch: transform[3], yaw: transform[4], roll: transform[5] } : undefined)
    if (!metadata || !Number.isFinite(metadata.sequence) || !Number.isFinite(metadata.capturedAt) ||
        !pose || ![pose.x, pose.y, pose.z, pose.pitch, pose.yaw, pose.roll].every(Number.isFinite)) {
      throw new TypeError('LiDAR binary frame requires finite sequence, capturedAt and CARLA sensor world pose')
    }
    // Copy six metadata numbers, not the potentially multi-megabyte point view.
    this.queueExternal({ points, metadata: { sequence: metadata.sequence, capturedAt: metadata.capturedAt,
      pose: { ...pose } }, coordinates: 'sensor' })
  }

  /** Called after renderer.render submits this sequence on the CPU. The callback
   * may ACK transport consumption; it does not assert GPU completion.
   */
  setFrameConsumedHandler(handler: ((sequence: number) => void) | null) { this.frameConsumedHandler = handler }

  private queueExternal(frame: PendingExternalFrame) {
    if (this.pendingExternal) this.externalStats.droppedPending++
    this.pendingExternal = frame
    this.externalStats.received++
    this.externalStats.lastReceiveAt = performance.now()
    this.setExternalMode(true)
  }

  private makeExternalGeometry() {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.InterleavedBufferAttribute(this.externalData, 3, 0))
    geometry.setAttribute('intensity', new THREE.InterleavedBufferAttribute(this.externalData, 1, 3))
    geometry.setDrawRange(0, 0)
    return geometry
  }

  private setSensorTransform(frame: PendingExternalFrame) {
    const matrix = this.externalCloud.material.uniforms.sensorToThree.value as THREE.Matrix4
    if (frame.coordinates === 'platform') {
      matrix.set(1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1)
      return
    }
    const pose = frame.metadata.pose!
    const pitch = THREE.MathUtils.degToRad(pose.pitch), yaw = THREE.MathUtils.degToRad(pose.yaw), roll = THREE.MathUtils.degToRad(pose.roll)
    const cp = Math.cos(pitch), sp = Math.sin(pitch), cy = Math.cos(yaw), sy = Math.sin(yaw), cr = Math.cos(roll), sr = Math.sin(roll)
    // CARLA sensor -> CARLA world -> platform (x,-y,z) -> Three (x,z,y).
    matrix.set(cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr, pose.x,
      sp, -cp * sr, cp * cr, pose.z,
      cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr, pose.y,
      0, 0, 0, 1)
  }

  private consumeExternalFrame(): PendingExternalFrame | null {
    const frame = this.pendingExternal
    if (!frame) return null
    this.pendingExternal = null
    const count = frame.points.length / 4
    if (count > this.externalCapacity) {
      this.externalCapacity = Math.max(count, this.externalCapacity * 2)
      this.externalData = new THREE.InterleavedBuffer(new Float32Array(this.externalCapacity * 4), 4)
      this.externalData.setUsage(THREE.DynamicDrawUsage)
      const previousGeometry = this.externalCloud.geometry
      this.externalCloud.geometry = this.makeExternalGeometry()
      previousGeometry.dispose()
    }
    // One native typed-array copy. XYZ and intensity share one GPU allocation.
    this.externalData.array.set(frame.points)
    this.externalData.clearUpdateRanges()
    if (frame.points.length > 0) {
      this.externalData.addUpdateRange(0, frame.points.length)
      this.externalData.needsUpdate = true
    }
    this.externalCount = count
    this.externalCloud.geometry.setDrawRange(0, count)
    this.setSensorTransform(frame)
    this.externalStats.capturedAt = frame.metadata.capturedAt
    return frame
  }

  /** CPU submission telemetry; cpuSubmitMs includes typed-array copy and
   * renderer.render enqueue, never a GPU fence/timer or completion estimate.
   */
  getExternalStats() {
    return { ...this.externalStats, pointCount: this.externalCount, frame: this.externalFrame,
      sequence: this.externalFrame, fps: this.fps, capacity: this.externalCapacity,
      cpuSubmitMetric: 'CPU copy + renderer.render enqueue; not GPU completion',
      ageMs: this.externalStats.lastReceiveAt > 0 ? Math.max(0, performance.now() - this.externalStats.lastReceiveAt) : 0 }
  }

  /** Restore the static demo point positions (colours are rebuilt by the next update()). */
  private restoreDemoPositions() {
    const pos = this.points.geometry.getAttribute('position') as THREE.BufferAttribute
    const col = this.points.geometry.getAttribute('color') as THREE.BufferAttribute
    for (let i = 0; i < POINT_COUNT; i++) {
      pos.setXYZ(i, this.positions[i * 3], this.positions[i * 3 + 1], this.positions[i * 3 + 2])
      col.setXYZ(i, 0.9, 0.9, 0.9)
    }
    pos.needsUpdate = true; col.needsUpdate = true
  }

  update(state: RunState) {
    this.lastState = state
    const e = state.ego
    // ego marker (Three z = -y)
    this.egoMarker.position.set(e.x, 0.6, -e.y)
    this.egoMarker.rotation.z = e.yaw // plane rotated -90deg about x; z-rotation is heading in top view
    ;(this.egoMarker.material as THREE.MeshBasicMaterial).color.setHex(this.selectedId === 'ego' ? 0xffffff : 0x2f8cff)
    this.egoMarker.scale.setScalar(this.selectedId === 'ego' ? 1.15 : 1)
    // trajectory: 40 m ahead along yaw
    const traj = this.trajLine.geometry.getAttribute('position') as THREE.BufferAttribute
    for (let k = 0; k < 41; k++) {
      const d = k * 1.0
      traj.setXYZ(k, e.x + Math.cos(e.yaw) * d, 0, -e.y - Math.sin(e.yaw) * d)
    }
    traj.needsUpdate = true
    // NPC rectangles
    const seen = new Set<string>()
    for (const npc of state.npcs) {
      seen.add(npc.id)
      let m = this.npcMarkers.get(npc.id)
      if (!m) {
        m = new THREE.Mesh(new THREE.PlaneGeometry(Math.max(2, npc.length), Math.max(1.5, npc.width)),
          new THREE.MeshBasicMaterial({ color: 0xffaa33, side: THREE.DoubleSide }))
        m.rotation.x = -Math.PI / 2; m.position.y = 0.55
        tagEntity(m, npc.id)
        this.entityMap.register(npc.id, m)
        this.scene.add(m); this.npcMarkers.set(npc.id, m)
        m.visible = !this.hiddenNpcIds.has(npc.id)
      }
      m.position.set(npc.x, 0.55, -npc.y); m.rotation.z = npc.yaw
      ;(m.material as THREE.MeshBasicMaterial).color.setHex(this.selectedId === npc.id ? 0xffffff : 0xffaa33)
      m.scale.setScalar(this.selectedId === npc.id ? 1.15 : 1)
    }
    for (const [id, m] of [...this.npcMarkers]) if (!seen.has(id)) {
      this.scene.remove(m)
      this.npcMarkers.delete(id)
      this.entityMap.unregister(id)
      disposeObject3D(m) // 标记自有几何体/材质，逐项释放
    }
    // P09：行人/自行车圆形标记（行人琥珀色，自行车橙色；yaw 是度，见 A69）。
    const seenP = new Set<string>()
    for (const p of state.participants ?? []) {
      seenP.add(p.id)
      let m = this.participantMarkers.get(p.id)
      if (!m) {
        const baseColor = p.kind === 'cyclist' ? 0xf97316 : 0xf59e0b
        m = new THREE.Mesh(new THREE.CircleGeometry(p.kind === 'cyclist' ? 0.9 : 0.5, 20),
          new THREE.MeshBasicMaterial({ color: baseColor, side: THREE.DoubleSide }))
        m.rotation.x = -Math.PI / 2; m.position.y = 0.55
        m.userData.baseColor = baseColor
        tagEntity(m, p.id)
        this.entityMap.register(p.id, m)
        this.scene.add(m); this.participantMarkers.set(p.id, m)
        m.visible = !this.hiddenNpcIds.has(p.id)
      }
      m.position.set(p.x, 0.55, -p.y); m.rotation.z = (p.yaw * Math.PI) / 180
      ;(m.material as THREE.MeshBasicMaterial).color.setHex(this.selectedId === p.id ? 0xffffff : (m.userData.baseColor as number))
      m.scale.setScalar(this.selectedId === p.id ? 1.15 : 1)
    }
    for (const [id, m] of [...this.participantMarkers]) if (!seenP.has(id)) {
      this.scene.remove(m)
      this.participantMarkers.delete(id)
      this.entityMap.unregister(id)
      disposeObject3D(m)
    }
    // External (CARLA) mode: the real point cloud is fed via
    // setExternalPoints(); never overwrite it with demo vehicle clusters.
    // Markers/trajectory above still follow the live state.
    ;(this.externalCloud.material.uniforms.egoThree.value as THREE.Vector3).set(e.x, 0, -e.y)
    if (this.externalMode) return
    // Reuse the same BufferGeometry: refresh positions/colours in place.
    // Static points stay; a band of points (last 400) is re-placed as vehicle clusters.
    const pos = this.points.geometry.getAttribute('position') as THREE.BufferAttribute
    const col = this.points.geometry.getAttribute('color') as THREE.BufferAttribute
    const vehicles: Array<{ x: number; z: number; len: number; wid: number }> = [
      { x: e.x, z: -e.y, len: 4.4, wid: 1.9 },
      ...state.npcs.map((n) => ({ x: n.x, z: -n.y, len: n.length, wid: n.width }))
    ]
    for (let i = 0; i < POINT_COUNT; i++) {
      let x = this.positions[i * 3], y = this.positions[i * 3 + 1], z = this.positions[i * 3 + 2]
      if (i >= POINT_COUNT - 400) {
        const v = vehicles[i % Math.max(1, vehicles.length)]
        x = v.x + (Math.random() - 0.5) * v.len; y = 0.4 + Math.random() * 1.2; z = v.z + (Math.random() - 0.5) * v.wid
      }
      pos.setXYZ(i, x, y, z)
      const dist = Math.hypot(x - e.x, z + e.y)
      let r = 0.9, g = 0.9, b = 0.9
      if (this.colorMode === 'distance') {
        const t = Math.min(1, dist / 60)
        r = 0.2 + t * 0.8; g = 0.9 - t * 0.6; b = 1 - t * 0.7 // near = cyan/blue, far = white/red-ish
      } else {
        const t = Math.min(1, y / 15)
        r = 0.3 + t * 0.7; g = 0.3 + t * 0.4; b = 1 - t * 0.5 // low = blue, high = orange/white
      }
      col.setXYZ(i, r, g, b)
    }
    pos.needsUpdate = true; col.needsUpdate = true
  }

  private render() {
    const submitStart = performance.now()
    const consumed = this.consumeExternalFrame()
    const e = this.lastState?.ego
    const cx = e ? e.x : this.view.x, cz = e ? -e.y : this.view.z
    // follow ego unless user has panned away; pan offsets are applied relative to ego
    this.camera.position.set(cx + this.view.x, 80, cz + this.view.z)
    this.camera.rotation.z = this.view.rot
    this.camera.lookAt(cx + this.view.x, 0, cz + this.view.z)
    this.camera.up.set(Math.sin(this.view.rot), 0, -Math.cos(this.view.rot))
    this.renderer.render(this.scene, this.camera)
    const now = performance.now()
    this.fpsSamples++
    if (now - this.fpsWindowAt >= 500) {
      this.fps = this.fpsSamples * 1000 / (now - this.fpsWindowAt)
      this.fpsSamples = 0
      this.fpsWindowAt = now
    }
    if (consumed) {
      const sequence = consumed.metadata.sequence
      if (this.externalStats.uploaded > 0 && sequence > this.externalFrame + 1) {
        this.externalStats.skippedEngineFrames += sequence - this.externalFrame - 1
      }
      this.externalFrame = sequence
      this.externalStats.uploaded++
      this.externalStats.cpuSubmitMs = now - submitStart
      this.externalStats.lastUploadMs = this.externalStats.cpuSubmitMs
      try { this.frameConsumedHandler?.(sequence) } catch (cause) {
        // A transport ACK error must not stop the independent viewport RAF.
        console.warn('LiDAR frame-consumed callback failed', cause)
      }
    }
  }

  dispose() {
    if (this.disposed) return // 幂等：重复调用安全
    this.disposed = true
    cancelAnimationFrame(this.raf)
    window.removeEventListener('resize', this.resize)
    const el = this.renderer.domElement
    el.removeEventListener('pointerdown', this.onPointerDown)
    el.removeEventListener('pointermove', this.onPointerMove)
    el.removeEventListener('pointerup', this.onPointerUp)
    el.removeEventListener('wheel', this.onWheel)
    this.pickHandler = null
    this.frameConsumedHandler = null
    this.pendingExternal = null
    disposeObject3D(this.scene)
    this.npcMarkers.clear()
    this.participantMarkers.clear()
    this.entityMap.clear()
    try { this.renderer.dispose() } catch { /* 忽略已销毁上下文的异常 */ }
    try { (this.renderer as unknown as { forceContextLoss?: () => void }).forceContextLoss?.() } catch { /* 忽略 */ }
    el.remove()
  }
}
