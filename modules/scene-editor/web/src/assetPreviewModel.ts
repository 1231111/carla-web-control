import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { hideCollisionNodes } from './glbPreview'
import { inspectGlb, loadAssetBytes, type ActorAssetRecord } from './assetTypes'

/** Shared glTF objects may use one material, texture or geometry many times. */
export function disposeAssetModel(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>(), images = new Set<any>(), skeletons = new Set<THREE.Skeleton>()
  root.traverse(node => {
    const mesh = node as THREE.Mesh
    if (mesh.geometry) geometries.add(mesh.geometry)
    if ((node as THREE.SkinnedMesh).isSkinnedMesh) skeletons.add((node as THREE.SkinnedMesh).skeleton)
    for (const material of mesh.material ? Array.isArray(mesh.material) ? mesh.material : [mesh.material] : []) {
      materials.add(material)
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) textures.add(value)
    }
  })
  geometries.forEach(g => g.dispose()); materials.forEach(m => m.dispose())
  textures.forEach(t => { if (t.source?.data) images.add(t.source.data); t.dispose() })
  images.forEach(image => { if (typeof image.close === 'function') image.close() })
  skeletons.forEach(skeleton => { if (skeleton.boneTexture) skeleton.dispose() })
  root.removeFromParent()
}

/** Freeze the actual authored `stand` clip's first frame for static editing.
 * A rig's bind pose can be wider than the reviewed standing collision/geometry.
 * No clip is synthesized or substituted; a source without stand stays unchanged.
 */
export function applyAssetEditingPose(root: THREE.Group, clips: THREE.AnimationClip[]) {
  const stand = clips.filter(clip => clip.name === 'stand')
  if (stand.length !== 1) return
  const mixer = new THREE.AnimationMixer(root)
  let transforms: { node: THREE.Object3D; position: THREE.Vector3; quaternion: THREE.Quaternion; scale: THREE.Vector3 }[] = []
  try {
    mixer.clipAction(stand[0]).reset().play(); mixer.update(0)
    root.traverse(node => transforms.push({ node, position: node.position.clone(), quaternion: node.quaternion.clone(), scale: node.scale.clone() }))
  } finally {
    mixer.stopAllAction(); mixer.uncacheRoot(root)
  }
  for (const { node, position, quaternion, scale } of transforms) { node.position.copy(position); node.quaternion.copy(quaternion); node.scale.copy(scale) }
  root.updateMatrixWorld(true)
  root.traverse(node => { if ((node as THREE.SkinnedMesh).isSkinnedMesh) (node as THREE.SkinnedMesh).skeleton.update() })
  root.userData.editingPose = { sourceClip: 'stand', timeS: 0, previewOnly: true }
}
export async function parseAssetModel(bytes: Uint8Array): Promise<THREE.Group> {
  inspectGlb(bytes)
  const manager = new THREE.LoadingManager()
  // Embedded image bufferViews become blob URLs. Every other loading request is rejected.
  manager.setURLModifier(url => { if (!url.startsWith('blob:')) throw new Error('资产禁止引用外部资源'); return url })
  const loader = new GLTFLoader(manager)
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
  const gltf = await loader.parseAsync(buffer, '')
  applyAssetEditingPose(gltf.scene, gltf.animations)
  hideCollisionNodes(gltf.scene) // 碰撞占位体不渲染，GLB 本体与节点保留
  return gltf.scene
}

/** Changing selection aborts transport; a parse already in progress is disposed when it finishes. */
export function createAssetPreviewLoader<T>(options: {
  read?: typeof loadAssetBytes; parse: (bytes: Uint8Array) => Promise<T>; release: (model: T) => void
  onModel: (model: T | null) => void; onStatus: (message: string, error?: string) => void
}) {
  let revision = 0, controller: AbortController | undefined, active: T | undefined, closed = false
  async function show(read: ((signal: AbortSignal) => Promise<Uint8Array>) | null, ready: string, unavailable?: string) {
    const current = ++revision
    controller?.abort(); controller = new AbortController(); const signal = controller.signal
    if (active !== undefined) { options.release(active); active = undefined }
    options.onModel(null)
    if (!read) { options.onStatus(unavailable ? '资产预览不可用' : '请选择已登记资产', unavailable); return }
    options.onStatus('正在核验当前版本原件…')
    try {
      const bytes = await read(signal)
      if (signal.aborted || closed || current !== revision) return
      const model = await options.parse(bytes)
      if (signal.aborted || closed || current !== revision) { options.release(model); return }
      try { options.onModel(model) } catch (cause) { options.release(model); options.onModel(null); throw cause }
      active = model; options.onStatus(ready)
    } catch (cause) {
      if (!signal.aborted && !closed && current === revision) options.onStatus('资产预览不可用', cause instanceof Error && cause.name === 'AssetFailure' ? cause.message : '原件读取、校验或模型解析失败，请核对平台资产')
    }
  }
  function select(asset: ActorAssetRecord | null) {
    return show(asset?.available && asset.status === 'active' ? signal => (options.read || loadAssetBytes)(asset, signal) : null,
      '当前版本原件已核验 · 只读制作预览', asset && (!asset.available || asset.status !== 'active') ? '原件未通过核验或资产已退役' : undefined)
  }
  function selectBytes(bytes: Uint8Array | null) {
    return show(bytes ? async () => { inspectGlb(bytes); return bytes } : null, '制作候选原件已核验 · 待 CARLA 导入验证')
  }
  function close() {
    closed = true; revision++; controller?.abort()
    if (active !== undefined) { options.release(active); active = undefined }
    options.onModel(null)
  }
  return { select, selectBytes, close }
}
