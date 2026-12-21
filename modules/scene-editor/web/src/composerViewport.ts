import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import type { ActorAssetRecord } from './assetTypes'
import type { SceneActor } from './sceneComposer'
import { meshStrip, type RoadPreviewData } from './roads'
import { brokenMarking } from './roadRendering'
import { roadDigest } from './toolRoadTransfer'

export function disposeObject(object: THREE.Object3D) {
  object.traverse(node => {
    const mesh = node as THREE.Mesh
    mesh.geometry?.dispose()
    const materials = mesh.material ? (Array.isArray(mesh.material) ? mesh.material : [mesh.material]) : []
    for (const material of materials) {
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) value.dispose()
      material.dispose()
    }
  })
  object.removeFromParent()
}

/** Geometry is built from the generator's validated lane edges in the shared ENU frame. */
export function makeRoadMeshes(preview: RoadPreviewData): THREE.Group {
  const group = new THREE.Group()
  for (const road of preview.roads) for (const lane of road.lanes) {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.BufferAttribute(meshStrip(lane.leftEdge, lane.rightEdge,
      lane.type === 'sidewalk' ? .12 : .01), 3))
    geometry.computeVertexNormals()
    const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
      color: lane.type === 'sidewalk' ? 0xb7c1c7 : lane.type === 'shoulder' ? 0x646e73 : 0x39434a,
      roughness: .95, side: THREE.DoubleSide,
    }))
    mesh.userData = { roadId: road.id, laneId: lane.id, roadSurface: true }
    group.add(mesh)
    if (lane.type !== 'driving' || lane.marking === 'none') continue
    for (const edge of [lane.leftEdge, lane.rightEdge]) {
      const inner = edge.map((point, i) => {
        const center = lane.centerline[i] || point, dx = center[0] - point[0], dy = center[1] - point[1]
        const distance = Math.hypot(dx, dy) || 1
        return [point[0] + dx / distance * .1, point[1] + dy / distance * .1] as [number, number]
      })
      const mark = new THREE.BufferGeometry()
      mark.setAttribute('position', new THREE.BufferAttribute(lane.marking === 'broken'
        ? brokenMarking(edge, inner) : meshStrip(edge, inner, .025), 3))
      group.add(new THREE.Mesh(mark, new THREE.MeshBasicMaterial({ color: 0xe2e3d9, side: THREE.DoubleSide })))
    }
  }
  return group
}

export function applyActorPose(object: THREE.Object3D, actor: SceneActor) {
  object.position.set(actor.pose.x, actor.pose.z, -actor.pose.y)
  object.rotation.y = -actor.pose.yawDeg * Math.PI / 180
}

type Pending = { key: string; controller: AbortController }
type Loaded = { key: string; object: THREE.Object3D }
type ActorSource = () => SceneActor[]
type AssetSource = () => ActorAssetRecord[]
type Parse = (bytes: ArrayBuffer) => Promise<THREE.Object3D>

/** Each actor owns one request and one object. Deleted or superseded results are disposed. */
export class ActorObjectLoader {
  readonly loaded = new Map<string, Loaded>()
  private pending = new Map<string, Pending>()
  private closed = false
  constructor(private root: THREE.Group, private actors: ActorSource, private assets: AssetSource,
    private onError: (message: string) => void,
    private parse: Parse = bytes => new Promise((resolve, reject) =>
      new GLTFLoader().parse(bytes, '', gltf => resolve(gltf.scene), reject))) {}

  private asset(actor: SceneActor) {
    return this.assets().find(asset => asset.assetId === actor.assetId && asset.version === actor.assetVersion)
  }
  private key(asset: ActorAssetRecord | undefined) {
    return asset?.available && asset.previewUrl ? `${asset.assetId}@${asset.version}:${asset.source.sha256}` : ''
  }
  sync() {
    if (this.closed) return
    const actors = new Map(this.actors().map(actor => [actor.id, actor]))
    for (const [id, entry] of this.pending) {
      const actor = actors.get(id)
      if (!actor || this.key(this.asset(actor)) !== entry.key) { entry.controller.abort(); this.pending.delete(id) }
    }
    for (const [id, entry] of this.loaded) {
      const actor = actors.get(id)
      if (!actor || this.key(this.asset(actor)) !== entry.key) { disposeObject(entry.object); this.loaded.delete(id) }
    }
    for (const actor of actors.values()) {
      const existing = this.loaded.get(actor.id)
      if (existing) { applyActorPose(existing.object, actor); continue }
      if (this.pending.has(actor.id)) continue
      const asset = this.asset(actor), key = this.key(asset)
      if (!asset || !key) { this.onError(`资产 ${actor.name} 的登记原件不可用`); continue }
      const entry: Pending = { key, controller: new AbortController() }
      this.pending.set(actor.id, entry)
      void this.load(actor.id, asset, entry)
    }
  }
  private async load(id: string, asset: ActorAssetRecord, entry: Pending) {
    const current = () => !this.closed && this.pending.get(id) === entry && !entry.controller.signal.aborted
    try {
      const response = await fetch(asset.previewUrl!, { credentials: 'same-origin', redirect: 'error', signal: entry.controller.signal })
      if (!response.ok) throw new Error(`原件读取失败（${response.status}）`)
      const bytes = await response.arrayBuffer()
      if (!current()) return
      if (bytes.byteLength > 32 * 1024 * 1024 || await roadDigest(new Uint8Array(bytes)) !== asset.source.sha256)
        throw new Error('资产原件摘要不一致或超过预览上限')
      if (!current()) return
      const object = await this.parse(bytes)
      const actor = this.actors().find(value => value.id === id)
      if (!current() || !actor || this.key(this.asset(actor)) !== entry.key) { disposeObject(object); return }
      object.userData.actorId = id
      applyActorPose(object, actor)
      this.loaded.set(id, { key: entry.key, object }); this.root.add(object)
    } catch (cause) {
      if (current()) this.onError(cause instanceof Error ? cause.message : '资产加载失败')
    } finally { if (this.pending.get(id) === entry) this.pending.delete(id) }
  }
  close() {
    this.closed = true
    for (const entry of this.pending.values()) entry.controller.abort()
    this.pending.clear()
    for (const entry of this.loaded.values()) disposeObject(entry.object)
    this.loaded.clear()
  }
}
