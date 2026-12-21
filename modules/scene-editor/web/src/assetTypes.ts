import { onScopeDispose, ref, shallowRef } from 'vue'

export type ActorKind = 'vehicle' | 'pedestrian' | 'cyclist' | 'traffic-light' | 'obstacle'
export interface AssetDimension { lengthM: number; widthM: number; heightM: number }
export type PhysicsEffect = 'runtime' | 'read-only' | 'asset-reload' | 'unavailable'
export interface AssetPhysics { key: string; value?: number | null; unit: string; source: string; effect: PhysicsEffect; reason?: string | null }
export interface ActorAssetDocument {
  schemaVersion: 'aw-hil.actor-asset/1'; assetId: string; version: number; kind: ActorKind
  blueprintId: string; name: string; dimensions: AssetDimension
  collision: { shape: string; dimensions: AssetDimension; center: { x: number; y: number; z: number }; meshSha256?: string | null }
  physics: AssetPhysics[]; license: { name: string; reference: string }
  source: { fileName: string; sha256: string; origin: string; tool?: string | null; toolVersion?: string | null }
}
export interface ActorAssetRecord extends ActorAssetDocument {
  available: boolean; availabilityError?: string | null; status?: 'active' | 'retired'
  versionNumbers?: number[]; previewUrl?: string; originalUrl?: string
}
export interface AssetList { assets: ActorAssetRecord[]; total: number }
export const assetKindLabels: Record<ActorKind, string> = { vehicle: '车辆', pedestrian: '行人', cyclist: '自行车', 'traffic-light': '交通灯', obstacle: '障碍物' }
export const physicsLabels: Record<string, string> = { wheelWidthM: '轮胎宽度', corneringStiffness: '侧偏刚度', springRate: '弹簧刚度', suspensionDampingRatio: '悬架阻尼比', massKg: '质量', tireFrictionMultiplier: '轮胎摩擦倍率', maxBrakeTorqueNm: '最大制动扭矩', wheelbaseM: '轴距' }
export const effectLabels: Record<PhysicsEffect, string> = { runtime: '运行时可写', 'read-only': '只读', 'asset-reload': '更换资产生效', unavailable: '未接入' }
export const readonlyKeys = ['wheelWidthM', 'corneringStiffness', 'springRate', 'suspensionDampingRatio']
export const MAX_ASSET_BYTES = 16 * 1024 * 1024
const BASE = '/api/v1/scene-editor/assets', CONTRACT = 'aw-hil.actor-assets/1'
const shaPattern = /^[0-9a-f]{64}$/, idPattern = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/
const fields = ['schemaVersion', 'assetId', 'version', 'kind', 'blueprintId', 'name', 'dimensions', 'collision', 'physics', 'license', 'source']
export class AssetFailure extends Error { constructor(message: string, public outcomeUnknown = false, public status = 0) { super(message); this.name = 'AssetFailure' } }
const own = (v: object, key: PropertyKey) => Object.prototype.hasOwnProperty.call(v, key)
const object = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v)
const numeric = (v: unknown, min: number, max: number) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max
const text = (v: unknown, max = 256) => typeof v === 'string' && !!v.trim() && v.length <= max
function requireValue(valid: unknown, message: string): asserts valid { if (!valid) throw new AssetFailure(message) }
function exact(row: Record<string, any>, allowed: string[], where: string) { requireValue(Object.keys(row).every(k => allowed.includes(k)), `${where}含不支持的字段`) }
function dimension(v: unknown, where: string): AssetDimension {
  requireValue(object(v), `${where}缺失`); exact(v, ['lengthM', 'widthM', 'heightM'], where)
  for (const key of ['lengthM', 'widthM', 'heightM']) requireValue(numeric(v[key], Number.MIN_VALUE, 1000), `${where}的长宽高须大于零且不超过 1000 米`)
  return { lengthM: v.lengthM, widthM: v.widthM, heightM: v.heightM }
}
/** Validates metadata only. Geometry, values and licenses are never guessed. */
export function validateAssetDocument(v: unknown): ActorAssetDocument {
  requireValue(object(v), '资产文档必须是对象'); exact(v, fields, '资产文档')
  requireValue(v.schemaVersion === 'aw-hil.actor-asset/1', '资产文档版本不受支持')
  requireValue(typeof v.assetId === 'string' && idPattern.test(v.assetId), '资产编号格式无效')
  requireValue(Number.isInteger(v.version) && numeric(v.version, 1, 2 ** 31 - 1), '资产版本必须是正整数')
  requireValue(own(assetKindLabels, v.kind), '请选择资产分类')
  requireValue(text(v.name, 128) && /\p{Script=Han}/u.test(v.name), '资产名称须包含中文且不超过 128 字')
  requireValue(typeof v.blueprintId === 'string' && idPattern.test(v.blueprintId), '请填写实际蓝图标识')
  const dimensions = dimension(v.dimensions, '几何尺寸'), c = v.collision
  requireValue(object(c), '请填写碰撞体'); exact(c, ['shape', 'dimensions', 'center', 'meshSha256'], '碰撞体')
  requireValue(['box', 'capsule', 'convex-hull', 'mesh'].includes(c.shape), '请选择已核验的碰撞体形状')
  const collisionDimensions = dimension(c.dimensions, '碰撞体尺寸')
  requireValue(object(c.center), '请填写碰撞中心'); exact(c.center, ['x', 'y', 'z'], '碰撞中心')
  const center = { x: c.center.x, y: c.center.y, z: c.center.z ?? 0 }, meshHash = c.meshSha256 ?? null
  requireValue(Object.values(center).every(n => numeric(n, -1_000_000, 1_000_000)), '碰撞中心须为有限米制坐标')
  requireValue(['mesh', 'convex-hull'].includes(c.shape) ? typeof meshHash === 'string' && shaPattern.test(meshHash) : meshHash === null, '网格或凸包须绑定网格摘要，其他形状不能填网格摘要')
  requireValue(Array.isArray(v.physics) && v.physics.length <= 64, '物理参数须为不超过 64 项的列表')
  const used = new Set<string>()
  const physics: AssetPhysics[] = v.physics.map((p: unknown) => {
    requireValue(object(p), '物理参数格式无效'); exact(p, ['key', 'value', 'unit', 'source', 'effect', 'reason'], '物理参数')
    requireValue(own(physicsLabels, p.key) && !used.has(p.key), '物理参数名称无效或重复'); used.add(p.key)
    requireValue(text(p.unit) && text(p.source), `${physicsLabels[p.key]}必须填写单位和来源`)
    requireValue(own(effectLabels, p.effect), '物理参数缺少生效方式')
    const value = p.value ?? null, reason = p.reason ?? null
    requireValue(p.effect === 'unavailable' ? value === null : numeric(value, 0, 1_000_000_000), `${physicsLabels[p.key]}数值与生效方式不一致`)
    requireValue(!readonlyKeys.includes(p.key) || ['read-only', 'unavailable'].includes(p.effect), `${physicsLabels[p.key]}在 CARLA 运行时只读`)
    requireValue(p.key !== 'wheelbaseM' || p.effect !== 'runtime', '轴距不能在运行时调整')
    requireValue(!['read-only', 'unavailable'].includes(p.effect) || text(reason), `${physicsLabels[p.key]}须填写只读或未接入原因`)
    if (p.key === 'massKg' && value !== null) requireValue(numeric(value, Number.MIN_VALUE, 10000), '质量须大于零且不超过 10000 千克')
    return { key: p.key, value, unit: p.unit, source: p.source, effect: p.effect, reason }
  })
  requireValue(v.kind !== 'vehicle' || readonlyKeys.every(key => used.has(key)), '车辆必须列出四项轮胎与悬架参数的只读或未接入状态')
  requireValue(object(v.license), '许可证必填'); exact(v.license, ['name', 'reference'], '许可证')
  requireValue(text(v.license.name) && text(v.license.reference), '许可证名称与可查来源必填')
  requireValue(object(v.source), '来源必填'); exact(v.source, ['fileName', 'sha256', 'origin', 'tool', 'toolVersion'], '来源')
  requireValue(text(v.source.fileName) && text(v.source.origin), '源文件名与来源必填')
  requireValue(typeof v.source.sha256 === 'string' && shaPattern.test(v.source.sha256), '源文件摘要须为 64 位小写十六进制')
  for (const key of ['tool', 'toolVersion']) requireValue(v.source[key] === undefined || v.source[key] === null || text(v.source[key]), '制作工具和版本不能填空文字')
  return { schemaVersion: v.schemaVersion, assetId: v.assetId, version: v.version, kind: v.kind, blueprintId: v.blueprintId, name: v.name, dimensions,
    collision: { shape: c.shape, dimensions: collisionDimensions, center, meshSha256: meshHash }, physics, license: { name: v.license.name, reference: v.license.reference },
    source: { fileName: v.source.fileName, sha256: v.source.sha256, origin: v.source.origin, tool: v.source.tool ?? null, toolVersion: v.source.toolVersion ?? null } }
}
export function assetDocument(row: ActorAssetDocument): ActorAssetDocument { return validateAssetDocument(Object.fromEntries(fields.map(key => [key, (row as any)[key]]))) }
export function assetFilePath(v: Pick<ActorAssetDocument, 'assetId' | 'version' | 'source'>) {
  requireValue(idPattern.test(v.assetId) && Number.isInteger(v.version) && v.version > 0 && shaPattern.test(v.source.sha256), '资产版本或摘要无效')
  return `/${encodeURIComponent(v.assetId)}/versions/${v.version}/files/${v.source.sha256}`
}
export function normalizeAsset(row: unknown): ActorAssetRecord {
  requireValue(object(row), '平台资产回执无效')
  const doc = validateAssetDocument(row.config ?? Object.fromEntries(Object.entries(row).filter(([k]) => fields.includes(k))))
  const versions = row.versionNumbers
  requireValue(Array.isArray(versions) && versions.length > 0 && versions.every((n, i) => Number.isInteger(n) && n === i + 1) && versions.includes(doc.version), '平台未提供完整连续的资产版本清单')
  requireValue(row.status === 'active' || row.status === 'retired', '平台未提供资产状态')
  const path = BASE + assetFilePath(doc)
  return { ...doc, status: row.status, versionNumbers: [...versions].sort((a, b) => b - a), available: row.available === true && row.status === 'active', availabilityError: row.availabilityError, previewUrl: path, originalUrl: path }
}
const combined = (signal: AbortSignal) => AbortSignal.any([signal, AbortSignal.timeout(20_000)])
async function bounded(response: Response, max: number, signal: AbortSignal) {
  const declared = response.headers.get('content-length')
  requireValue(declared === null || /^\d+$/.test(declared) && Number(declared) <= max, '平台返回内容超过长度上限')
  requireValue(response.body, '平台未返回内容'); const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0
  try { while (true) { signal.throwIfAborted(); const { done, value } = await reader.read(); if (done) break; size += value.length; requireValue(size <= max, '平台返回内容超过长度上限'); chunks.push(value) } }
  catch (e) { await reader.cancel().catch(() => {}); throw e } finally { reader.releaseLock() }
  const out = new Uint8Array(size); let at = 0; for (const c of chunks) { out.set(c, at); at += c.length } return out
}
export async function byteSha256(bytes: Uint8Array) {
  requireValue(globalThis.crypto?.subtle, '当前连接无法核对资产摘要，请使用安全连接或本机地址')
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('')
}
export function inspectGlb(bytes: Uint8Array) {
  requireValue(bytes.length >= 20 && bytes.length <= MAX_ASSET_BYTES, '资产原件须为 20 字节至 16 MiB')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  requireValue(view.getUint32(0, true) === 0x46546c67 && view.getUint32(4, true) === 2 && view.getUint32(8, true) === bytes.length, 'GLB 文件头、版本或长度无效')
  let offset = 12, json: any, binLength = 0, chunks = 0
  while (offset < bytes.length) {
    requireValue(offset + 8 <= bytes.length, 'GLB 分块头不完整'); const length = view.getUint32(offset, true), kind = view.getUint32(offset + 4, true); offset += 8
    requireValue(length % 4 === 0 && offset + length <= bytes.length, 'GLB 分块长度或对齐错误')
    if (chunks === 0) {
      requireValue(kind === 0x4e4f534a, 'GLB 首块必须是结构文档')
      try { json = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.slice(offset, offset + length))) } catch { throw new AssetFailure('GLB 结构文档无法读取') }
    } else { requireValue(chunks === 1 && kind === 0x004e4942, 'GLB 含重复或不支持的分块'); binLength = length }
    chunks++; offset += length
  }
  requireValue(object(json) && object(json.asset) && json.asset.version === '2.0', 'GLB 缺少 2.0 资产声明')
  const pending = [json]; let count = 0
  while (pending.length) {
    const row = pending.pop(); requireValue(++count <= 500_000, 'GLB 结构超过处理上限')
    if (row && typeof row === 'object') { requireValue(!own(row, 'uri'), '资产包含外部文件或纹理引用，须导出自包含 GLB'); for (const v of Object.values(row)) pending.push(v) }
  }
  if (json.buffers !== undefined) requireValue(Array.isArray(json.buffers) && json.buffers.length <= 1 && json.buffers.every((b: any) => object(b) && Number.isInteger(b.byteLength) && b.byteLength >= 0 && b.byteLength <= binLength && binLength - b.byteLength < 4), 'GLB 缓冲与结构长度不一致')
  if (json.bufferViews !== undefined) requireValue(Array.isArray(json.bufferViews) && json.bufferViews.every((b: any) => object(b) && b.buffer === 0 && Number.isInteger(b.byteLength) && b.byteLength >= 0 && Number.isInteger(b.byteOffset ?? 0) && (b.byteOffset ?? 0) >= 0 && (b.byteOffset ?? 0) + b.byteLength <= (json.buffers?.[0]?.byteLength ?? 0)), 'GLB 缓冲引用越界')
  return json
}
export async function readAssetFile(file: File) {
  requireValue(file.name.toLowerCase().endsWith('.glb') && file.size >= 20 && file.size <= MAX_ASSET_BYTES, '请选择非空且不超过 16 MiB 的 GLB 原件')
  const bytes = new Uint8Array(await file.arrayBuffer()); inspectGlb(bytes); return { bytes, sha256: await byteSha256(bytes) }
}
export const readAssetFileForTest = readAssetFile
async function request(path: string, signal: AbortSignal, init: RequestInit = {}, writing = false) {
  let response: Response
  try { response = await fetch(BASE + path, { ...init, credentials: 'same-origin', redirect: 'error', signal: combined(signal) }) }
  catch { throw new AssetFailure(writing ? '写入结果未知，请按编号与摘要查询主平台，禁止自动重发' : '资产服务不可达或请求超时', writing) }
  let body: any
  try { body = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(await bounded(response, 4 * 1024 * 1024, signal))) }
  catch { throw new AssetFailure(writing ? '写入回执不完整，结果未知，禁止自动重发' : '平台资产回执无法读取', writing) }
  if (!response.ok || body?.code !== 0) {
    const unknown = writing && body?.outcomeUnknown !== false
    const message = response.status === 401 ? '未接入有效的主平台身份，无法操作资产' : response.status === 410 ? '资产原件已缺失，不能使用' : typeof body?.message === 'string' ? body.message : `资产服务拒绝请求（${response.status}）`
    throw new AssetFailure(unknown ? `${message}。写入结果未知，禁止自动重发` : message, unknown, response.status)
  }
  if (body.contract !== CONTRACT || !object(body.data)) throw new AssetFailure(writing ? '资产回执版本或数据无效，写入结果未知，禁止自动重发' : '平台资产回执契约版本或数据无效', writing)
  return body.data
}
export async function assetRequest<T>(path: string, signal: AbortSignal): Promise<T> { return request(path, signal) as Promise<T> }
export async function getAssetVersion(id: string, version: number | undefined, signal: AbortSignal) {
  requireValue(idPattern.test(id), '资产编号无效')
  const row = normalizeAsset(await request(`/${encodeURIComponent(id)}${version === undefined ? '' : `?version=${version}`}`, signal))
  requireValue(row.assetId === id && (version === undefined || row.version === version), '平台返回了错误的资产或版本'); return row
}
async function fileBytes(path: string, digest: string, signal: AbortSignal) {
  let response: Response
  try { response = await fetch(BASE + path, { credentials: 'same-origin', redirect: 'error', signal: combined(signal) }) } catch { throw new AssetFailure('资产原件读取超时或中断') }
  if (!response.ok) throw new AssetFailure(response.status === 410 ? '资产原件已缺失，不能使用' : response.status === 409 ? '资产原件摘要不一致，已锁定' : `资产原件读取失败（${response.status}）`)
  requireValue(response.headers.get('content-type')?.split(';')[0].trim() === 'model/gltf-binary', '资产原件类型不符合 GLB 契约')
  requireValue(response.headers.get('etag') === `"${digest}"`, '资产原件回执未绑定当前摘要')
  const bytes = await bounded(response, MAX_ASSET_BYTES, signal)
  requireValue(await byteSha256(bytes) === digest, '资产原件摘要不一致，已锁定预览'); inspectGlb(bytes); return bytes
}
export async function loadAssetBytes(asset: ActorAssetRecord, signal: AbortSignal) {
  requireValue(asset.available === true && asset.status === 'active', '资产原件未经核验或已退役，不能预览')
  return fileBytes(assetFilePath(asset), asset.source.sha256, signal)
}
function same(a: any, b: any): boolean {
  if (a === b) return true
  if (!object(a) || !object(b)) return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((v, i) => same(v, b[i]))
  return Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) => own(b, k) && same(v, b[k]))
}
export async function saveAssetDocument(value: unknown, file: File | null, expectedVersion: number | undefined, signal: AbortSignal) {
  const document = validateAssetDocument(value)
  requireValue(expectedVersion === undefined ? document.version === 1 : document.version === expectedVersion + 1, '新资产从第一版开始，新版本须递增一版')
  let committed = false
  try {
    if (file) {
      const inspected = await readAssetFile(file)
      requireValue(inspected.sha256 === document.source.sha256 && file.name === document.source.fileName, '所选原件与文档的文件名或摘要不一致')
      const uploaded = await request('/files', signal, { method: 'POST', headers: { 'content-type': 'model/gltf-binary', 'X-Asset-Sha256': inspected.sha256 }, body: inspected.bytes }, true)
      committed = true; requireValue(uploaded.storageVerified === true && uploaded.sha256 === inspected.sha256 && uploaded.bytes === inspected.bytes.length, '平台原件写入回执不一致')
      const original = await fileBytes(`/files/${inspected.sha256}`, inspected.sha256, signal)
      requireValue(original.length === inspected.bytes.length && original.every((b, i) => b === inspected.bytes[i]), '主平台原件读回字节不一致')
    } else {
      requireValue(expectedVersion !== undefined, '请先选择实际 GLB 原件，禁止仅凭摘要登记新资产')
      const previous = await getAssetVersion(document.assetId, expectedVersion, signal)
      requireValue(previous.source.sha256 === document.source.sha256 && previous.source.fileName === document.source.fileName, '更换来源原件必须重新上传并核验'); await loadAssetBytes(previous, signal)
    }
    const result = await request(expectedVersion === undefined ? '' : `/${encodeURIComponent(document.assetId)}`, signal, { method: expectedVersion === undefined ? 'POST' : 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ asset: document, ...(expectedVersion === undefined ? {} : { expectedVersion }) }) }, true)
    committed = true; requireValue(result.storageVerified === true, '平台未确认资产登记持久化')
    const back = await getAssetVersion(document.assetId, document.version, signal)
    requireValue(same(document, assetDocument(back)), '登记文档与主平台独立读回不一致'); await loadAssetBytes(back, signal); return back
  } catch (e) {
    if (e instanceof AssetFailure && e.status >= 400 && !e.outcomeUnknown) throw e
    if (committed) throw new AssetFailure('写入后核对未完成，结果未知。请按资产编号、版本与摘要查询主平台，禁止自动重发', true)
    throw e
  }
}
export async function retireAsset(asset: ActorAssetRecord, signal: AbortSignal) {
  const result = await request(`/${encodeURIComponent(asset.assetId)}?expectedVersion=${asset.version}`, signal, { method: 'DELETE' }, true)
  try {
    requireValue(result.retired === asset.assetId && result.version === asset.version, '退役回执与目标版本不一致')
    const back = await getAssetVersion(asset.assetId, undefined, signal)
    requireValue(back.status === 'retired' && back.version === asset.version && same(assetDocument(asset), assetDocument(back)), '退役后读回状态或文档不一致'); return back
  } catch { throw new AssetFailure('退役结果尚未核实，请查询主平台，禁止自动重发', true) }
}
export function useActorAssets() {
  const assets = shallowRef<ActorAssetRecord[]>([]), loading = ref(false), error = ref(''), status = ref('未读取资产库')
  let controller: AbortController | undefined, revision = 0, disposed = false
  async function load(kind?: ActorKind | '') {
    controller?.abort(); controller = new AbortController(); const signal = controller.signal, current = ++revision
    loading.value = true; assets.value = []; error.value = ''; status.value = '正在读取主平台资产库…'
    try {
      const result = await assetRequest<AssetList>(kind ? `?kind=${encodeURIComponent(kind)}` : '', signal)
      if (signal.aborted || disposed || current !== revision) return
      requireValue(Array.isArray(result.assets) && Number.isInteger(result.total) && result.total >= result.assets.length, '平台资产列表回执无效')
      const rows = result.assets.map(normalizeAsset); requireValue(new Set(rows.map(r => r.assetId)).size === rows.length, '平台资产列表包含重复编号')
      assets.value = rows; status.value = rows.length ? `已读取 ${rows.length} 个资产` : '主平台资产库为空，未创建演示资产'
    } catch (e) { if (!signal.aborted && !disposed && current === revision) { error.value = e instanceof Error ? e.message : '资产库读取失败'; status.value = '资产库未就绪' } }
    finally { if (current === revision && !disposed) loading.value = false }
  }
  onScopeDispose(() => { disposed = true; controller?.abort() }); return { assets, loading, error, status, load }
}
