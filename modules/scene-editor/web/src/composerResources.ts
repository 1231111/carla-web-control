import { getAssetVersion, loadAssetBytes, type ActorAssetRecord } from './assetTypes'
import type { RoadArtifact, RoadReference } from './roads'
import type { SceneActor, SceneDocument } from './sceneComposer'
import { roadDigest, verifyRoadArtifact } from './toolRoadTransfer'

export interface ComposerResources {
  roadArtifact: RoadArtifact | null
  assets: ActorAssetRecord[]
  warnings: string[]
}

const ROAD_LIMIT = 2 * 1024 * 1024, RECEIPT_LIMIT = 16 * 1024 * 1024
const HASH = /^[a-f0-9]{64}$/
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
function requireValue(valid: unknown, message: string): asserts valid { if (!valid) throw new Error(message) }
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false
  const entries = Object.entries(a)
  return entries.length === Object.keys(b).length && entries.every(([key, value]) =>
    Object.prototype.hasOwnProperty.call(b, key) && same(value, (b as Record<string, unknown>)[key]))
}

async function bounded(response: Response, max: number, signal: AbortSignal) {
  const declared = response.headers.get('content-length')
  requireValue(declared === null || /^\d+$/.test(declared) && Number(declared) <= max, '场景资源返回内容超过长度上限')
  requireValue(response.body, '场景资源响应没有原件内容')
  const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0
  const cancel = () => { void reader.cancel(signal.reason).catch(() => {}) }
  signal.addEventListener('abort', cancel, { once: true })
  try {
    while (true) {
      signal.throwIfAborted()
      const { value, done } = await reader.read()
      signal.throwIfAborted()
      if (done) break
      size += value.length; requireValue(size <= max, '场景资源返回内容超过长度上限'); chunks.push(value)
    }
  } catch (cause) { await reader.cancel().catch(() => {}); throw cause }
  finally { signal.removeEventListener('abort', cancel); reader.releaseLock() }
  const bytes = new Uint8Array(size); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  return bytes
}

async function readRoad(reference: RoadReference, signal: AbortSignal): Promise<RoadArtifact> {
  requireValue(reference.schemaVersion === 'aw-hil.road-reference/1'
    && HASH.test(reference.sourceFileId) && reference.sourceFileId === reference.fileSha256,
  '场景道路没有绑定一致的原件编号及摘要')
  const readSignal = AbortSignal.any([signal, AbortSignal.timeout(20_000)])
  const response = await fetch('/api/v1/scenarios/source-files/' + reference.sourceFileId + '/original', {
    credentials: 'same-origin', redirect: 'error', signal: readSignal,
  })
  readSignal.throwIfAborted()
  requireValue(response.ok, `场景道路原件无法读回（${response.status}），未恢复路网`)
  const raw = await bounded(response, ROAD_LIMIT, readSignal)
  requireValue(raw.length > 0 && await roadDigest(raw) === reference.fileSha256, '场景道路原件摘要不一致，未恢复路网')
  signal.throwIfAborted()
  let xodr: string
  try { xodr = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw) }
  catch { throw new Error('场景道路原件不是有效 UTF-8，未恢复路网') }
  const checkedSignal = AbortSignal.any([signal, AbortSignal.timeout(35_000)])
  const checked = await fetch('/api/v1/scene-editor/roads/import', {
    method: 'POST', credentials: 'same-origin', redirect: 'error', signal: checkedSignal,
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ xodr, sha256: reference.fileSha256, roadMu: reference.roadMu, segments: reference.segments }),
  })
  const body = await bounded(checked, RECEIPT_LIMIT, checkedSignal)
  let envelope: { code?: unknown; message?: string; data?: RoadArtifact & { contract?: string } }
  try { envelope = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(body)) }
  catch { throw new Error('场景道路校验回执不是有效 JSON') }
  requireValue(checked.ok && envelope?.code === 0, envelope?.message || `场景道路校验失败（${checked.status}）`)
  requireValue(envelope.data?.contract === 'aw-hil.road-authoring/1', '场景道路校验契约版本不符')
  const artifact = await verifyRoadArtifact(envelope.data)
  signal.throwIfAborted()
  requireValue(artifact.xodr === xodr && artifact.sha256 === reference.fileSha256, '道路校验产物与场景原件不一致')
  const { parameters: savedParameters, ...savedReference } = reference
  const { parameters: importedParameters, ...importedReference } = artifact.road
  requireValue(same(savedReference, importedReference)
    && (importedParameters == null || same(importedParameters, savedParameters)), '道路校验引用与场景保存的道路参数不一致')
  // Import intentionally has no generation parameters. Keep the document's
  // immutable authoring reference rather than replacing it with that omission.
  return { ...artifact, road: copy(reference), storageVerified: true }
}

function verifyActor(actor: SceneActor, asset: ActorAssetRecord) {
  requireValue(asset.assetId === actor.assetId && asset.version === actor.assetVersion
    && asset.kind === actor.kind && (asset.blueprintId ?? null) === (actor.blueprintId ?? null)
    && same(asset.dynamicsProfile, actor.dynamicsProfile),
  `对象 ${actor.name} 的资产精确版本、种类、蓝图或动力学绑定与场景不一致`)
  requireValue(asset.status === 'active' && asset.available === true,
    `对象 ${actor.name} 的资产 ${actor.assetId}@${actor.assetVersion} 已退役或原件不可用，未恢复画面`)
}

/** Restore only the exact immutable versions named by this document. No authority is cached here. */
export async function loadComposerResources(document: SceneDocument, signal: AbortSignal): Promise<ComposerResources> {
  signal.throwIfAborted()
  const saved = copy(document), result: ComposerResources = { roadArtifact: null, assets: [], warnings: [] }
  const groups = new Map<string, SceneActor[]>()
  for (const actor of saved.actors) {
    requireValue(Number.isSafeInteger(actor.assetVersion) && actor.assetVersion > 0, `对象 ${actor.name} 缺少精确资产版本`)
    const key = JSON.stringify([actor.assetId, actor.assetVersion]), rows = groups.get(key) || []
    rows.push(actor); groups.set(key, rows)
  }
  const controller = new AbortController(), taskSignal = AbortSignal.any([signal, controller.signal])
  const tasks: (() => Promise<void>)[] = []
  if (saved.road.source === 'opendrive') {
    tasks.push(async () => { result.roadArtifact = await readRoad(saved.road as RoadReference, taskSignal) })
  } else if ((saved.road as { source: string }).source === 'carla-map') {
    result.warnings.push('此场景引用 CARLA 内置地图；当前未接入该地图的真实路网预览，不能显示或编辑虚构道路。')
  } else { throw new Error('场景道路来源不受支持，未恢复路网') }
  const records: ActorAssetRecord[] = []
  for (const [index, actors] of [...groups.values()].entries()) tasks.push(async () => {
    taskSignal.throwIfAborted()
    const target = actors[0]!, asset = await getAssetVersion(target.assetId, target.assetVersion, taskSignal)
    taskSignal.throwIfAborted()
    for (const actor of actors) verifyActor(actor, asset)
    await loadAssetBytes(asset, taskSignal)
    taskSignal.throwIfAborted()
    records[index] = asset
  })
  let next = 0, failed = false, failure: unknown
  const worker = async () => {
    while (!failed && next < tasks.length) {
      const task = tasks[next++]!
      try { taskSignal.throwIfAborted(); await task() }
      catch (cause) { if (!failed) { failed = true; failure = cause; controller.abort(cause) }; return }
    }
  }
  await Promise.all(Array.from({ length: Math.min(4, tasks.length) }, worker))
  signal.throwIfAborted()
  if (failed) throw failure
  result.assets = records
  return result
}
