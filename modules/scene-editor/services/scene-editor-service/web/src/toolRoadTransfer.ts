import type { RoadArtifact, RoadPreviewData, XY } from './roads'

const KEY = 'aw-hil.road-to-composer/1'
export const MAX_ROAD_TRANSFER_BYTES = 4 * 1024 * 1024
export const MAX_ROAD_TRANSFER_AGE_MS = 30 * 60 * 1000
export type SessionStore = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
const encoder = new TextEncoder()

function requireRoad(condition: unknown, detail: string): asserts condition {
  if (!condition) throw new Error(detail)
}

export async function roadDigest(bytes: Uint8Array): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error('请通过安全连接或本机地址打开编辑器，以核对道路摘要')
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('')
}

function checkPreview(preview: RoadPreviewData) {
  requireRoad(preview && Array.isArray(preview.roads) && preview.roads.length > 0 && preview.roads.length <= 4096,
    '道路预览缺少真实路段')
  let samples = 0
  function points(values: XY[]) {
    requireRoad(Array.isArray(values) && values.length >= 2, '道路预览采样不足')
    samples += values.length
    requireRoad(samples <= 150_000 && values.every(p => Array.isArray(p) && p.length === 2
      && p.every(v => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 1_000_000)), '道路预览坐标无效或超限')
  }
  for (const road of preview.roads) {
    requireRoad(typeof road.id === 'string' && Number.isFinite(road.lengthM) && road.lengthM > 0
      && Array.isArray(road.lanes) && road.lanes.length > 0, '道路预览的路段信息无效')
    points(road.centerline)
    for (const lane of road.lanes) {
      points(lane.leftEdge); points(lane.rightEdge); points(lane.centerline)
      requireRoad(lane.leftEdge.length === lane.rightEdge.length && typeof lane.type === 'string', '车道边缘采样不一致')
    }
  }
  requireRoad(Array.isArray(preview.signals) && preview.signals.every(p =>
    [p.x, p.y, p.z, p.yawDeg].every(Number.isFinite)), '道路信号位置无效')
}

/** Session data is only a bounded, one-shot preview handoff. The platform owns stored originals. */
export async function verifyRoadArtifact(value: unknown): Promise<RoadArtifact> {
  requireRoad(value && typeof value === 'object', '道路制作结果为空')
  const artifact = value as RoadArtifact
  requireRoad(typeof artifact.xodr === 'string' && artifact.xodr.length > 0
    && encoder.encode(artifact.xodr).length <= 2 * 1024 * 1024, '道路原件为空或超过 2 MiB')
  requireRoad(typeof artifact.sha256 === 'string' && /^[a-f0-9]{64}$/.test(artifact.sha256)
    && artifact.sha256 === await roadDigest(encoder.encode(artifact.xodr)), '道路原件摘要不一致')
  const road = artifact.road
  requireRoad(road?.schemaVersion === 'aw-hil.road-reference/1' && road.source === 'opendrive'
    && road.fileSha256 === artifact.sha256 && road.sourceFileId === artifact.sha256
    && typeof road.roadMu === 'number' && Number.isFinite(road.roadMu) && road.roadMu >= .1 && road.roadMu <= .9
    && Array.isArray(road.segments), '道路引用与原件不一致')
  requireRoad(artifact.engineVerified === false && typeof artifact.storageVerified === 'boolean'
    && artifact.validation?.passed === true && artifact.validation.sha256 === artifact.sha256
    && Array.isArray(artifact.validation.checks) && artifact.validation.checks.length > 0
    && artifact.validation.checks.every(check => check.passed === true), '道路尚未通过离线校验')
  checkPreview(artifact.preview)
  requireRoad(artifact.validation.roads === artifact.preview.roads.length, '道路预览与校验数量不一致')
  return artifact
}

export async function storeRoadForComposer(artifact: RoadArtifact, storage: SessionStore = sessionStorage, now = Date.now()) {
  requireRoad(Number.isSafeInteger(now) && now >= 0, '道路交接时间无效')
  const value = { format: KEY, createdAt: now, artifact }
  const raw = JSON.stringify(value)
  requireRoad(encoder.encode(raw).length <= MAX_ROAD_TRANSFER_BYTES, '道路预览超过临时交接上限，请缩小路网')
  await verifyRoadArtifact(artifact)
  try { storage.setItem(KEY, raw) }
  catch { throw new Error('浏览器临时空间不足，未打开新的编排画布') }
}

export function discardRoadForComposer(storage: SessionStore = sessionStorage): boolean {
  const exists = storage.getItem(KEY) !== null
  storage.removeItem(KEY)
  return exists
}

export async function consumeRoadForComposer(storage: SessionStore = sessionStorage, now = Date.now()): Promise<RoadArtifact | null> {
  const raw = storage.getItem(KEY)
  if (raw === null) return null
  storage.removeItem(KEY)
  requireRoad(encoder.encode(raw).length <= MAX_ROAD_TRANSFER_BYTES, '临时道路交接超过上限')
  let value: { format?: unknown; createdAt?: unknown; artifact?: unknown }
  try { value = JSON.parse(raw) } catch { throw new Error('临时道路交接数据已损坏') }
  requireRoad(value?.format === KEY, '不支持的道路交接版本')
  requireRoad(typeof value.createdAt === 'number' && Number.isSafeInteger(value.createdAt)
    && Number.isSafeInteger(now) && value.createdAt >= 0 && value.createdAt <= now
    && now - value.createdAt <= MAX_ROAD_TRANSFER_AGE_MS, '道路交接已过期或时间无效，请从道路制作页重新交接')
  return verifyRoadArtifact(value.artifact)
}

export function roadPlacement(preview: RoadPreviewData | null): { x: number; y: number; z: number; yawDeg: number } | null {
  for (const road of preview?.roads || []) {
    const lane = road.lanes.find(candidate => candidate.type === 'driving' && candidate.centerline.length >= 2)
    if (!lane) continue
    const a = lane.centerline[0], b = lane.centerline[1]
    return { x: a[0], y: a[1], z: 0, yawDeg: Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI }
  }
  return null
}
