/**
 * src/modules/simulation/views/dispose.ts — P04 资源释放。
 *
 * 逐项 dispose 几何体/材质/纹理（不得只调 renderer.dispose() 就算完成）。
 * GLB 克隆共享缓存源的几何体/材质（userData.sharedGlb 子树）不得在此释放，
 * 须在缓存源本身 dispose 时释放；调用方负责最后 dispose 缓存源。
 */
import * as THREE from 'three'

const TEXTURE_KEYS = [
  'map',
  'normalMap',
  'roughnessMap',
  'metalnessMap',
  'emissiveMap',
  'aoMap',
  'envMap',
  'alphaMap',
  'bumpMap',
  'displacementMap',
  'lightMap',
] as const

function disposeNode(obj: THREE.Object3D): void {
  // GLB 克隆子树：几何体/材质与缓存源共享，跳过整棵子树。
  if ((obj.userData as { sharedGlb?: unknown } | undefined)?.sharedGlb) return
  const mesh = obj as THREE.Mesh
  if (mesh.isMesh || (obj as THREE.Points).isPoints || (obj as THREE.Line).isLine) {
    const geo = (mesh as THREE.Mesh).geometry as THREE.BufferGeometry | undefined
    geo?.dispose?.()
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    for (const m of mats) {
      if (!m) continue
      for (const key of TEXTURE_KEYS) {
        const tex = (m as unknown as Record<string, unknown>)[key] as THREE.Texture | undefined
        tex?.dispose?.()
      }
      m.dispose?.()
    }
  }
  for (const child of [...obj.children]) disposeNode(child)
}

/** 递归释放 root 子树（GLB 共享子树除外）。幂等：重复调用安全。 */
export function disposeObject3D(root: THREE.Object3D): void {
  disposeNode(root)
}
