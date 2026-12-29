import * as T from 'three'
import { editorJsonRequest } from './editorHttp'

export interface NativeMapReference { sourceSha256: string; mapName: string; opendriveSha256: string; worldId?: string }
type Point = [number, number, number]
export interface NativeMapPreview extends NativeMapReference {
  contractVersion: 'aw-hil.native-map-preview/1'; worldId: string; coordinateSystem: 'ENU'; sampleDistanceM: number
  lanes: { roadId: string; sectionId: number; laneId: number; laneType: string
    marking: { left: string[]; right: string[] }; centerline: Point[]; leftEdge: Point[]; rightEdge: Point[] }[]
  engineVerified: false; productionAccepted: false
}
const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
function need(value: unknown): asserts value { if (!value) throw new Error('原生路网回执与精确来源或几何边界不符，未采用此预览') }

export function checkedNativeMapPreview(value: unknown, expected: NativeMapReference): NativeMapPreview {
  need(record(value) && value.contractVersion === 'aw-hil.native-map-preview/1' && value.coordinateSystem === 'ENU'
    && value.engineVerified === false && value.productionAccepted === false && value.sampleDistanceM === 2)
  for (const key of ['sourceSha256', 'mapName', 'opendriveSha256'] as const) need(value[key] === expected[key])
  need(typeof value.worldId === 'string' && /^\d+$/.test(value.worldId) && (!expected.worldId || value.worldId === expected.worldId))
  need(/^[a-f0-9]{64}$/.test(expected.sourceSha256) && /^[a-f0-9]{64}$/.test(expected.opendriveSha256))
  need(Array.isArray(value.lanes) && value.lanes.length > 0 && value.lanes.length <= 10000)
  const ids = new Set<string>(); let points = 0
  for (const lane of value.lanes) {
    need(record(lane) && typeof lane.roadId === 'string' && lane.roadId.length > 0 && lane.roadId.length <= 128
      && Number.isSafeInteger(lane.sectionId) && Number(lane.sectionId) >= 0 && Number.isSafeInteger(lane.laneId)
      && Number(lane.laneId) !== 0 && typeof lane.laneType === 'string' && lane.laneType.length > 0)
    const key = JSON.stringify([lane.roadId, lane.sectionId, lane.laneId]); need(!ids.has(key)); ids.add(key)
    need(Array.isArray(lane.centerline) && lane.centerline.length >= 1)
    const length = lane.centerline.length; points += length; need(points <= 100000)
    for (const edge of [lane.centerline, lane.leftEdge, lane.rightEdge]) {
      need(Array.isArray(edge) && edge.length === length && edge.every(point => Array.isArray(point) && point.length === 3
        && point.every(n => typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= 1000000)))
    }
    need(record(lane.marking) && [lane.marking.left, lane.marking.right].every(edge => Array.isArray(edge)
      && edge.length === length && edge.every(mark => typeof mark === 'string' && mark.length <= 64)))
  }
  return value as unknown as NativeMapPreview
}

export async function loadNativeMapPreview(expected: NativeMapReference, signal?: AbortSignal): Promise<NativeMapPreview> {
  const { response, envelope } = await editorJsonRequest('/api/v1/scene-editor/roads/native-map-geometry', {
    maxBytes: 16 * 1024 * 1024, timeoutMs: 30000, signal,
  })
  if (!record(envelope) || !response.ok || envelope.code !== 0) {
    throw new Error(record(envelope) && typeof envelope.message === 'string' ? envelope.message : '当前 CARLA 真实路网无法读取')
  }
  return checkedNativeMapPreview(envelope.data, expected)
}

/** Native measured lane edges, including elevation; this projection never creates actors or changes the map. */
export function nativeRoadLayer(preview: NativeMapPreview): T.Group {
  const root = new T.Group(), materials = new Map<string, T.MeshStandardMaterial>()
  for (const lane of preview.lanes) {
    if (lane.centerline.length < 2) continue
    const vertices: number[] = []
    for (let index = 0; index < lane.leftEdge.length - 1; index++) {
      for (const [x, y, z] of [lane.leftEdge[index]!, lane.rightEdge[index]!, lane.leftEdge[index + 1]!,
        lane.rightEdge[index]!, lane.rightEdge[index + 1]!, lane.leftEdge[index + 1]!]) vertices.push(x, z, -y)
    }
    const geometry = new T.BufferGeometry()
    geometry.setAttribute('position', new T.Float32BufferAttribute(vertices, 3)); geometry.computeVertexNormals()
    const kind = lane.laneType.toLowerCase()
    let material = materials.get(kind)
    if (!material) {
      material = new T.MeshStandardMaterial({ color: kind === 'sidewalk' ? 0xaab2b8 : 0x48565e, roughness: .96, side: T.DoubleSide })
      materials.set(kind, material)
    }
    const mesh = new T.Mesh(geometry, material)
    mesh.userData = { roadId: lane.roadId, laneId: lane.laneId, sectionId: lane.sectionId, source: preview.contractVersion }
    root.add(mesh)
  }
  if (!root.children.length) throw new Error('原生路网没有相邻采样点，无法构造连续路面；未补造几何')
  return root
}
