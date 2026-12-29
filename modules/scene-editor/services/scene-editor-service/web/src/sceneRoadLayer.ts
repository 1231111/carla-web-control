import * as T from 'three'
import { meshStrip, type RoadPreviewData, type XY } from './roads'
import { brokenMarking } from './roadRendering'

export interface RoadTextures { concrete: T.Texture; asphalt: T.Texture; normal: T.Texture }
export function freeLayer(group: T.Group) {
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

