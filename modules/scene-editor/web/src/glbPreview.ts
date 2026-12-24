import type * as THREE from 'three'

/**
 * Hide collision placeholder nodes (`collision*`, e.g. Blender's
 * `collision_body`) in a GLTFLoader-parsed scene before previewing it.
 * The opaque collision box otherwise covers the whole model.
 * Nodes are only made invisible: the GLB bytes and the parsed scene graph
 * (nodes, geometry, materials) are retained unchanged, so validation,
 * hashing and CARLA import still see the original asset.
 * Returns the names of the nodes that were hidden.
 */
export function hideCollisionNodes(root: THREE.Object3D): string[] {
  const hidden: string[] = []
  root.traverse(node => {
    if (node.name.startsWith('collision')) {
      node.visible = false
      hidden.push(node.name)
    }
  })
  return hidden
}
