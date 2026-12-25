import { Box3, BufferAttribute, BufferGeometry, Matrix4, Mesh, Skeleton, SkinnedMesh, Vector3, Vector4, type Group, type Material } from 'three'
import { assetFilePath, loadAssetBytes, type ActorAssetRecord } from './assetTypes'
import { disposeAssetModel, parseAssetModel } from './assetPreviewModel'

/** The key is also the only permitted versioned same-origin download path. */
export function assetKey(asset: ActorAssetRecord): string {
  if (asset.available !== true || asset.status !== 'active') throw new Error('资产已退役或原件不可用')
  return assetFilePath(asset)
}

export interface AssetLease<T> {
  readonly ready: Promise<T>
  release(): void
}
interface Entry<T> {
  controller: AbortController
  references: number
  ready: Promise<T>
  value?: T
}
interface CacheBackend<T> {
  load(asset: ActorAssetRecord, signal: AbortSignal): Promise<Uint8Array>
  parse(bytes: Uint8Array): Promise<T>
  dispose(value: T): void
}

/** One active entry per immutable id / version / GLB digest. No data URL fallback. */
export class SceneAssetCache<T extends object> {
  private entries = new Map<string, Entry<T>>()
  private closed = false
  constructor(private backend: CacheBackend<T>) {}
  get size() { return this.entries.size }
  get pending() { return [...this.entries.values()].filter(item => !item.value).length }

  acquire(asset: ActorAssetRecord): AssetLease<T> {
    if (this.closed) throw new Error('场景资产缓存已释放')
    const key = assetKey(asset)
    const entry = this.entries.get(key) ?? this.open(key, asset)
    ++entry.references
    let released = false
    return {
      ready: entry.ready,
      release: () => {
        if (released) return
        released = true
        if (--entry.references === 0) this.drop(key, entry)
      },
    }
  }

  private open(key: string, asset: ActorAssetRecord) {
    const controller = new AbortController()
    const { signal } = controller
    const ready = Promise.resolve().then(async () => {
      signal.throwIfAborted()
      const bytes = await this.backend.load(asset, signal)
      signal.throwIfAborted()
      const value = await this.backend.parse(bytes)
      if (signal.aborted || this.entries.get(key) !== entry) {
        this.backend.dispose(value)
        throw new DOMException('资产请求已过期', 'AbortError')
      }
      entry.value = value
      return value
    }).catch((cause: unknown) => {
      if (this.entries.get(key) === entry) this.entries.delete(key)
      throw cause
    })
    const entry: Entry<T> = { controller, references: 0, ready }
    this.entries.set(key, entry)
    return entry
  }

  private drop(key: string, entry: Entry<T>) {
    if (this.entries.get(key) === entry) this.entries.delete(key)
    entry.controller.abort()
    if (entry.value) {
      const value = entry.value
      entry.value = undefined
      this.backend.dispose(value)
    }
  }

  dispose() {
    this.closed = true
    for (const [key, entry] of this.entries) this.drop(key, entry)
  }
}

export interface ScenePart {
  geometry: BufferGeometry
  material: Material | Material[]
  local: Matrix4
}
export interface ScenePrototype {
  parts: ScenePart[]
  bounds: Box3
  skinnedParts: number
  dispose(): void
}

/** Use the same bind / weighted joint / inverse-bind chain as Three's skinning shader.
 * Evaluate once per source, including normal and tangent directions. The instance
 * matrices then transform this fixed editing pose, never a live skeleton.
 */
export function bakeEditingPose(mesh: SkinnedMesh): BufferGeometry {
  const { geometry, skeleton } = mesh
  const { position, skinWeight, skinIndex, normal, tangent } = geometry.attributes
  if (!position || !skinWeight || !skinIndex || !skeleton?.bones.length ||
      skinWeight.itemSize !== 4 || skinIndex.itemSize !== 4 ||
      position.count !== skinWeight.count || position.count !== skinIndex.count)
    throw new Error('骨骼顶点、关节索引或蒙皮权重不完整')
  const joints = skeleton.bones.map((bone, i) => {
    if (!bone || !skeleton.boneInverses[i]) throw new Error('骨架缺少关节或逆绑定矩阵')
    return new Matrix4().multiplyMatrices(bone.matrixWorld, skeleton.boneInverses[i])
  })
  const xyz = new Float32Array(position.count * 3)
  const normals = normal && new Float32Array(position.count * 3)
  const tangents = tangent && new Float32Array(position.count * 4)
  const blended = new Matrix4(), point = new Vector3(), test = new Vector3(), direction = new Vector3()
  const weights = new Vector4(), indices = new Vector4()
  for (let i = 0; i < position.count; ++i) {
    blended.elements.fill(0)
    weights.set(skinWeight.getX(i), skinWeight.getY(i), skinWeight.getZ(i), skinWeight.getW(i))
    indices.set(skinIndex.getX(i), skinIndex.getY(i), skinIndex.getZ(i), skinIndex.getW(i))
    let sum = 0
    for (let j = 0; j < 4; ++j) {
      const weight = weights.getComponent(j), index = indices.getComponent(j)
      if (weight === 0) continue
      if (!Number.isFinite(weight) || weight < 0 || !Number.isInteger(index) || !joints[index])
        throw new Error('资产存在无效骨骼权重或关节引用')
      for (let k = 0; k < 16; ++k) blended.elements[k] += weight * joints[index].elements[k]
      sum += weight
    }
    if (Math.abs(sum - 1) > 1e-5) throw new Error('资产骨骼权重未归一')
    blended.premultiply(mesh.bindMatrixInverse).multiply(mesh.bindMatrix)
    point.fromBufferAttribute(position, i).applyMatrix4(blended)
    mesh.getVertexPosition(i, test)
    if (!Number.isFinite(point.lengthSq() + test.lengthSq()) || point.distanceToSquared(test) > 1e-8)
      throw new Error('静态编辑姿态与原始蒙皮结果不一致')
    test.toArray(xyz, i * 3)
    if (normals) direction.fromBufferAttribute(normal, i).transformDirection(blended).toArray(normals, i * 3)
    if (tangents) {
      direction.fromBufferAttribute(tangent, i).transformDirection(blended).toArray(tangents, i * 4)
      tangents[i * 4 + 3] = tangent.getW(i)
    }
  }
  const out = geometry.clone()
  out.deleteAttribute('skinWeight')
  out.deleteAttribute('skinIndex')
  out.setAttribute('position', new BufferAttribute(xyz, 3))
  if (normals) out.setAttribute('normal', new BufferAttribute(normals, 3))
  if (tangents) out.setAttribute('tangent', new BufferAttribute(tangents, 4))
  out.computeBoundingBox()
  out.computeBoundingSphere()
  return out
}

export function preparePrototype(root: Group): ScenePrototype {
  const baked: BufferGeometry[] = []
  const skeletons = new Set<Skeleton>()
  const parts: ScenePart[] = []
  const bounds = new Box3()
  let disposed = false, skinnedParts = 0
  function dispose() {
    if (disposed) return
    disposed = true
    baked.forEach(g => g.dispose())
    skeletons.forEach(s => s.dispose())
    disposeAssetModel(root)
  }
  try {
    root.updateMatrixWorld(true)
    root.traverse(node => { if (node instanceof SkinnedMesh && node.skeleton) skeletons.add(node.skeleton) })
    root.traverseVisible(node => {
      if (!(node instanceof Mesh)) return
      if (node.morphTargetInfluences?.some(w => w !== 0))
        throw new Error('存在未烘焙的活动形态键，无法核对静态编辑姿态')
      if (!(node.matrixWorld.determinant() > 0)) throw new Error('资产含镜像或奇异实例变换')
      const local = node.matrixWorld.clone()
      let geometry = node.geometry as BufferGeometry
      if (node instanceof SkinnedMesh) {
        geometry = bakeEditingPose(node)
        ++skinnedParts
        baked.push(geometry)
      }
      if (!geometry.attributes.normal) {
        if (!(node instanceof SkinnedMesh)) {
          geometry = geometry.clone()
          baked.push(geometry)
        }
        geometry.computeVertexNormals()
      }
      geometry.computeBoundingBox()
      if (!geometry.boundingBox || geometry.boundingBox.isEmpty()) throw new Error('网格缺少有效几何范围')
      bounds.union(geometry.boundingBox.clone().applyMatrix4(local))
      parts.push({ geometry, material: node.material, local })
    })
    if (!parts.length || !Number.isFinite(bounds.min.lengthSq() + bounds.max.lengthSq()))
      throw new Error('资产没有可见的有限三角网格')
    return { parts, bounds, skinnedParts, dispose }
  } catch (cause) {
    dispose()
    throw cause
  }
}

export function createSceneAssetCache() {
  return new SceneAssetCache<ScenePrototype>({
    load: loadAssetBytes,
    parse: async bytes => preparePrototype(await parseAssetModel(bytes)),
    dispose: prototype => prototype.dispose(),
  })
}
