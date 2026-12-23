import * as THREE from 'three'
import { clone as cloneSkeleton } from 'three/addons/utils/SkeletonUtils.js'
import { loadAssetBytes, type ActorAssetRecord } from './assetTypes'
import { disposeAssetModel, parseAssetModel } from './assetPreviewModel'
import type { SceneActor } from './sceneComposer'
import { meshStrip, type RoadPreviewData } from './roads'
import { brokenMarking } from './roadRendering'
import { actorWorld, assetFrame } from './assetFrame'

export function disposeObject(object: THREE.Object3D) {
  disposeAssetModel(object)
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
  actorWorld(actor.pose).decompose(object.position, object.quaternion, object.scale)
}

type Pending = { key: string; templateKey: string }
type Loaded = { key: string; templateKey: string; object: THREE.Object3D }
type Failed = { key: string; templateKey?: string; message: string }
type Template = {
  key: string; asset: ActorAssetRecord; controller: AbortController; consumers: Set<string>
  state: 'queued' | 'loading' | 'ready' | 'failed'; model?: THREE.Object3D; error?: string
}
type ActorSource = () => SceneActor[]
type AssetSource = () => ActorAssetRecord[]
type Parse = (bytes: ArrayBuffer) => Promise<THREE.Object3D>
export interface ActorLoadStatus { ready: number; pending: number; failed: number; total: number }
type Waiter = { resolve: () => void; reject: (error: unknown) => void; signal?: AbortSignal; abort: () => void }

function disposeSkeletons(root: THREE.Object3D) {
  const skeletons = new Set<THREE.Skeleton>()
  root.traverse(node => { if ((node as THREE.SkinnedMesh).isSkinnedMesh) skeletons.add((node as THREE.SkinnedMesh).skeleton) })
  skeletons.forEach(skeleton => skeleton.dispose())
}
function disposeTemplate(model: THREE.Object3D) { disposeSkeletons(model); disposeObject(model) }
function disposeInstance(object: THREE.Object3D) {
  // SkeletonUtils clones bones and the skeleton; GPU bone textures are per
  // instance. Geometry, materials, textures and images belong to the template.
  disposeSkeletons(object); object.removeFromParent()
}

/** One verified parse per immutable asset; instances share visuals and own independent skeletons. */
export class ActorObjectLoader {
  readonly loaded = new Map<string, Loaded>()
  private pending = new Map<string, Pending>()
  private failures = new Map<string, Failed>()
  private templates = new Map<string, Template>()
  private jobs = new Set<Template>()
  private waiters = new Set<Waiter>()
  private closed = false
  constructor(private root: THREE.Group, private actors: ActorSource, private assets: AssetSource,
    private onError: (message: string) => void,
    private parse: Parse = bytes => parseAssetModel(new Uint8Array(bytes))) {}

  get status(): ActorLoadStatus {
    const orphanJobs = [...this.jobs].filter(entry => this.templates.get(entry.key) !== entry).length
    return { ready: this.loaded.size, pending: this.pending.size + orphanJobs,
      failed: this.failures.size, total: this.closed ? 0 : this.actors().length }
  }

  /** Settles on actual reads, parses and instance creation, never on a fixed delay. */
  whenSettled(signal?: AbortSignal): Promise<void> {
    signal?.throwIfAborted(); this.sync()
    return new Promise((resolve, reject) => {
      const waiter: Waiter = { resolve, reject, signal, abort: () => {
        this.waiters.delete(waiter); reject(signal?.reason)
      } }
      this.waiters.add(waiter); signal?.addEventListener('abort', waiter.abort, { once: true }); this.notify()
    })
  }
  private notify() {
    if (!this.closed && (this.pending.size || this.jobs.size)) return
    for (const waiter of this.waiters) {
      waiter.signal?.removeEventListener('abort', waiter.abort)
      if (this.closed) waiter.reject(new Error('对象加载器已关闭'))
      else if (this.failures.size) waiter.reject(new Error([...this.failures.values()].map(row => row.message).join('；')))
      else waiter.resolve()
    }
    this.waiters.clear()
  }
  retryFailed() {
    for (const [key, entry] of this.templates) if (entry.state === 'failed') this.templates.delete(key)
    this.failures.clear(); this.sync()
  }
  private asset(actor: SceneActor) {
    return this.assets().find(asset => asset.assetId === actor.assetId && asset.version === actor.assetVersion)
  }
  private key(actor: SceneActor, asset: ActorAssetRecord | undefined) {
    const ref = (value: SceneActor['dynamicsProfile']) => value ? [value.resourceId, value.resourceVersion, value.resourceType] : null
    return JSON.stringify([actor.assetId, actor.assetVersion, actor.kind, actor.blueprintId, ref(actor.dynamicsProfile),
      asset?.source.sha256, asset?.status, asset?.available, asset?.kind, asset?.blueprintId, ref(asset?.dynamicsProfile), asset?.frameDeclaration, asset?.placementReady])
  }
  private usable(actor: SceneActor, asset: ActorAssetRecord | undefined): asset is ActorAssetRecord {
    const a = actor.dynamicsProfile, b = asset?.dynamicsProfile
    return !!asset && asset.available === true && asset.status === 'active' && asset.kind === actor.kind
      && (asset.blueprintId ?? null) === (actor.blueprintId ?? null) && (!a && !b || !!a && !!b && a.resourceId === b.resourceId
        && a.resourceVersion === b.resourceVersion && a.resourceType === b.resourceType)
  }
  private fail(id: string, failure: Failed, notify = true) {
    this.failures.set(id, failure); if (notify) this.onError(failure.message)
  }
  private release(id: string, templateKey: string | undefined) {
    if (!templateKey) return
    const template = this.templates.get(templateKey)
    if (!template) return
    template.consumers.delete(id)
    if (template.consumers.size) return
    template.controller.abort(); this.templates.delete(templateKey)
    if (template.model) { disposeTemplate(template.model); template.model = undefined }
  }
  sync() {
    if (this.closed) return
    const actors = new Map(this.actors().map(actor => [actor.id, actor]))
    for (const [id, entry] of this.pending) {
      const actor = actors.get(id)
      if (!actor || this.key(actor, this.asset(actor)) !== entry.key) {
        this.pending.delete(id); this.release(id, entry.templateKey)
      }
    }
    for (const [id, entry] of this.loaded) {
      const actor = actors.get(id)
      if (!actor || this.key(actor, this.asset(actor)) !== entry.key) {
        disposeInstance(entry.object); this.loaded.delete(id); this.release(id, entry.templateKey)
      }
    }
    for (const [id, entry] of this.failures) {
      const actor = actors.get(id)
      if (!actor || this.key(actor, this.asset(actor)) !== entry.key) {
        this.failures.delete(id); this.release(id, entry.templateKey)
      }
    }
    for (const actor of actors.values()) {
      const loaded = this.loaded.get(actor.id)
      if (loaded) { applyActorPose(loaded.object, actor); continue }
      if (this.pending.has(actor.id) || this.failures.has(actor.id)) continue
      const asset = this.asset(actor), key = this.key(actor, asset)
      if (!this.usable(actor, asset)) {
        this.fail(actor.id, { key, message: `资产 ${actor.name} 的精确版本 ${actor.assetId}@${actor.assetVersion} 不可用、已退役或绑定不一致` }); continue
      }
      try { assetFrame(asset) } catch (cause) {
        this.fail(actor.id, { key, message: cause instanceof Error ? cause.message : '资产坐标审核尚未通过' }); continue
      }
      const templateKey = JSON.stringify([asset.assetId, asset.version, asset.source.sha256])
      let template = this.templates.get(templateKey)
      if (!template) {
        template = { key: templateKey, asset, controller: new AbortController(), consumers: new Set(), state: 'queued' }
        this.templates.set(templateKey, template)
      }
      template.consumers.add(actor.id)
      if (template.state === 'failed') {
        this.fail(actor.id, { key, templateKey, message: template.error! }); continue
      }
      const pending: Pending = { key, templateKey }; this.pending.set(actor.id, pending)
      if (template.state === 'ready') this.publish(actor.id, pending, template)
    }
    this.drain(); this.notify()
  }
  private publish(id: string, pending: Pending, template: Template) {
    const actor = this.actors().find(value => value.id === id)
    if (!actor || this.pending.get(id) !== pending || this.key(actor, this.asset(actor)) !== pending.key) {
      if (this.pending.get(id) === pending) this.pending.delete(id)
      this.release(id, template.key); return
    }
    let instance: THREE.Group | undefined
    try {
      // The wrapper carries ENU pose; the authored model's transforms are untouched.
      instance = new THREE.Group(); instance.userData.actorId = id
      const frame = new THREE.Group(); frame.matrix.copy(assetFrame(template.asset).glb); frame.matrixAutoUpdate = false
      frame.add(cloneSkeleton(template.model!)); instance.add(frame)
      applyActorPose(instance, actor); this.root.add(instance)
      this.loaded.set(id, { key: pending.key, templateKey: template.key, object: instance })
    } catch (cause) {
      if (instance) disposeInstance(instance)
      this.fail(id, { key: pending.key, templateKey: template.key, message: cause instanceof Error ? cause.message : '资产实例创建失败' })
    } finally { if (this.pending.get(id) === pending) this.pending.delete(id) }
  }
  private drain() {
    if (this.closed) return
    for (const template of this.templates.values()) {
      if (this.jobs.size >= 4) break
      if (template.state !== 'queued') continue
      template.state = 'loading'; this.jobs.add(template); void this.load(template)
    }
  }
  private async load(template: Template) {
    const current = () => !this.closed && this.templates.get(template.key) === template && !template.controller.signal.aborted
    try {
      const bytes = await loadAssetBytes(template.asset, template.controller.signal)
      if (!current()) return
      const model = await this.parse(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer)
      if (!current()) { disposeTemplate(model); return }
      template.model = model; template.state = 'ready'
      for (const id of [...template.consumers]) {
        const pending = this.pending.get(id)
        if (pending?.templateKey === template.key) this.publish(id, pending, template)
      }
    } catch (cause) {
      if (current()) {
        template.state = 'failed'; template.error = cause instanceof Error ? cause.message : '资产加载失败'
        let notified = false
        for (const id of template.consumers) {
          const pending = this.pending.get(id)
          if (pending?.templateKey !== template.key) continue
          this.pending.delete(id); this.fail(id, { ...pending, message: template.error }, !notified); notified = true
        }
      }
    } finally { this.jobs.delete(template); this.drain(); this.notify() }
  }
  close() {
    if (this.closed) return
    this.closed = true
    for (const template of this.templates.values()) template.controller.abort()
    for (const entry of this.loaded.values()) disposeInstance(entry.object)
    for (const template of this.templates.values()) if (template.model) { disposeTemplate(template.model); template.model = undefined }
    this.pending.clear(); this.loaded.clear(); this.failures.clear(); this.templates.clear(); this.notify()
  }
}
