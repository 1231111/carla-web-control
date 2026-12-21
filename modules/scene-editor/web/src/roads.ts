/** Road geometry comes from validated OpenDRIVE, never from decorative streets. */
export type TemplateId = 'straight' | 'curve' | 'cross' | 't-junction' | 'roundabout' | 'merge'
export interface RoadParameters {
  template: TemplateId; lengthM?: number; radiusM?: number; approachLengthM?: number
  lanesPerDirection: number; laneWidthM: number; shoulderWidthM?: number
  sidewalkWidthM?: number; marking?: 'solid' | 'broken' | 'none'
  signals: { x: number; y: number; z: number; yawDeg: number }[]
}
export interface FrictionSegment { roadId: string; startM: number; endM: number; roadMu: number }
export interface RoadRequest { parameters: RoadParameters; roadMu: number; segments: FrictionSegment[] }
export interface RoadReference {
  schemaVersion: 'aw-hil.road-reference/1'; source: 'opendrive'; fileSha256: string
  sourceFileId: string; roadMu: number; segments: FrictionSegment[]; parameters?: RoadParameters
}
export type XY = [number, number]
export interface LanePreview {
  id: number; type: string; widthM: number; marking: string
  centerline: XY[]; leftEdge: XY[]; rightEdge: XY[]
}
export interface RoadPreviewData {
  roads: { id: string; name: string; junctionId: string; lengthM: number
    centerline: XY[]; lanes: LanePreview[] }[]
  signals: { x: number; y: number; z: number; yawDeg: number }[]
}
export interface RoadArtifact {
  road: RoadReference; xodr: string; sha256: string; preview: RoadPreviewData
  sourceXodr?: string; sourceXodrSha256?: string; sourceTool?: string; sourceToolVersion?: string
  validation: { passed: boolean; checks: { name: string; passed: boolean; detail?: string }[]
    roads: number; lengthM: number; junctions: number; connections: number }
  storageVerified: boolean; engineVerified: false
}
export interface RoadTemplate { id: TemplateId; name: string; defaults: RoadRequest }

export function meshStrip(left: XY[], right: XY[], elevation = 0): Float32Array {
  if (left.length !== right.length || left.length < 2) throw new Error('车道边缘采样不一致')
  const out: number[] = []
  for (let i = 0; i < left.length - 1; i++) {
    for (const p of [left[i]!, right[i]!, left[i + 1]!, right[i]!, right[i + 1]!, left[i + 1]!]) {
      if (!p.every(Number.isFinite)) throw new Error('道路预览含非法坐标')
      out.push(p[0], elevation, -p[1])
    }
  }
  return new Float32Array(out)
}

export function geometryBounds(preview: RoadPreviewData) {
  const points = preview.roads.flatMap(r => r.lanes.flatMap(l => [...l.leftEdge, ...l.rightEdge]))
  if (!points.length) return null
  const xs = points.map(p => p[0]), ys = points.map(p => p[1])
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys)
  return { x: (minX + maxX) / 2, y: (minY + maxY) / 2, span: Math.max(maxX - minX, maxY - minY, 20) }
}

/** Handles adjust the template's actual dimensions, never an unrelated drawn curve. */
export function resizeFromHandle(request: RoadRequest, handle: 'length' | 'radius' | 'approach', value: number) {
  if (!Number.isFinite(value)) throw new Error('道路尺寸必须是有限数值')
  const next = structuredClone(request)
  const field = { length: 'lengthM', radius: 'radiusM', approach: 'approachLengthM' } as const
  next.parameters[field[handle]] = Math.round(value * 100) / 100
  return next
}

export async function roadCall<T>(path: string, payload?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/v1/scene-editor/roads' + path, {
    method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', signal,
    headers: payload === undefined ? {} : { 'content-type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  })
  const result = await response.json()
  if (!response.ok || result.code !== 0) {
    const issues = (result.issues || []).map((i: { field: string; message: string }) => `${i.field}：${i.message}`).join('；')
    throw new Error((result.message || `道路服务拒绝请求（${response.status}）`) + (issues ? `。${issues}` : ''))
  }
  return result.data as T
}
