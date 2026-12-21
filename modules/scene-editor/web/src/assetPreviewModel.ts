import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { inspectGlb, loadAssetBytes, type ActorAssetRecord } from './assetTypes'

/** Shared glTF objects may use one material, texture or geometry many times. */
export function disposeAssetModel(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>(), materials = new Set<THREE.Material>(), textures = new Set<THREE.Texture>(), images = new Set<any>()
  root.traverse(node => {
    const mesh = node as THREE.Mesh
    if (mesh.geometry) geometries.add(mesh.geometry)
    for (const material of mesh.material ? Array.isArray(mesh.material) ? mesh.material : [mesh.material] : []) {
      materials.add(material)
      for (const value of Object.values(material)) if (value instanceof THREE.Texture) textures.add(value)
    }
  })
  geometries.forEach(g => g.dispose()); materials.forEach(m => m.dispose())
  textures.forEach(t => { if (t.source?.data) images.add(t.source.data); t.dispose() })
  images.forEach(image => { if (typeof image.close === 'function') image.close() })
  root.removeFromParent()
}
export async function parseAssetModel(bytes: Uint8Array): Promise<THREE.Group> {
  inspectGlb(bytes)
  const manager = new THREE.LoadingManager()
  // Embedded image bufferViews become blob URLs. Every other loading request is rejected.
  manager.setURLModifier(url => { if (!url.startsWith('blob:')) throw new Error('资产禁止引用外部资源'); return url })
  const loader = new GLTFLoader(manager)
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
  const gltf = await loader.parseAsync(buffer, '')
  return gltf.scene
}

/** Changing selection aborts transport; a parse already in progress is disposed when it finishes. */
export function createAssetPreviewLoader<T>(options: {
  read?: typeof loadAssetBytes; parse: (bytes: Uint8Array) => Promise<T>; release: (model: T) => void
  onModel: (model: T | null) => void; onStatus: (message: string, error?: string) => void
}) {
  let revision = 0, controller: AbortController | undefined, active: T | undefined, closed = false
  async function select(asset: ActorAssetRecord | null) {
    const current = ++revision
    controller?.abort(); controller = new AbortController(); const signal = controller.signal
    if (active !== undefined) { options.release(active); active = undefined }
    options.onModel(null)
    if (!asset) { options.onStatus('请选择已登记资产'); return }
    if (!asset.available || asset.status !== 'active') { options.onStatus('资产预览不可用', '原件未通过核验或资产已退役'); return }
    options.onStatus('正在核验当前版本原件…')
    try {
      const bytes = await (options.read || loadAssetBytes)(asset, signal)
      if (signal.aborted || closed || current !== revision) return
      const model = await options.parse(bytes)
      if (signal.aborted || closed || current !== revision) { options.release(model); return }
      try { options.onModel(model) } catch (cause) { options.release(model); options.onModel(null); throw cause }
      active = model; options.onStatus('当前版本原件已核验 · 只读制作预览')
    } catch (cause) {
      if (!signal.aborted && !closed && current === revision) options.onStatus('资产预览不可用', cause instanceof Error && cause.name === 'AssetFailure' ? cause.message : '原件读取、校验或模型解析失败，请核对平台资产')
    }
  }
  function close() {
    closed = true; revision++; controller?.abort()
    if (active !== undefined) { options.release(active); active = undefined }
    options.onModel(null)
  }
  return { select, close }
}
