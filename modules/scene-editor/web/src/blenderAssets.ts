import { AssetFailure, MAX_ASSET_BYTES, byteSha256, inspectGlb, loadProductionBundle, readonlyKeys, type ActorAssetDocument, type ActorAssetRecord, type ActorKind, type AssetProductionUpload } from './assetTypes'

const BASE = '/api/v1/scene-editor/blender', CONTRACT = 'aw-hil.blender-assets/1'
export const MAX_BLENDER_PACKAGE = 256 * 1024 * 1024
const JSON_LIMIT = 1024 * 1024, SHA = /^[0-9a-f]{64}$/
const names = ['candidate.glb', 'candidate.fbx', 'candidate.manifest.json', 'report.json'] as const
type MemberName = typeof names[number]
type JsonObject = Record<string, unknown>
export interface BlenderLicense extends JsonObject { name: string; reference: string; origin?: string; author?: string; changes?: string; copyright?: string; restrictions?: string[] }
export interface BlenderProfile { id: string; name: string; kind?: ActorKind; available: boolean; reason?: string | null; sourceSha256?: string; license?: BlenderLicense }
export interface BlenderCandidate {
  file: File; packageBytes: Uint8Array; packageSha256: string; memberSha256: Record<MemberName, string>
  report: JsonObject; manifest: JsonObject; document: ActorAssetDocument
  bundle: AssetProductionUpload
}
const object = (v: unknown): v is JsonObject => !!v && typeof v === 'object' && !Array.isArray(v)
function check(v: unknown, message: string): asserts v { if (!v) throw new AssetFailure(message) }
const text = (v: unknown, max = 256): v is string => typeof v === 'string' && !!v.trim() && v.length <= max
const digest = (v: unknown): v is string => typeof v === 'string' && SHA.test(v)
const own = (v: object, key: string) => Object.prototype.hasOwnProperty.call(v, key)
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => same(v, b[i]))
  return object(a) && object(b) && Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) => own(b, k) && same(v, b[k]))
}
/** Bounded UTF-8 JSON parser: duplicate keys and non-finite numbers are errors. */
function json(bytes: Uint8Array): JsonObject {
  check(bytes.length > 0 && bytes.length <= JSON_LIMIT, '制作报告或清单超过 1 MiB 上限')
  let source: string
  try { source = new TextDecoder('utf-8', { fatal: true }).decode(bytes) } catch { throw new AssetFailure('制作报告不是有效的 UTF-8 文档') }
  let at = 0, count = 0
  function space() { while (/[\x20\t\r\n]/.test(source[at] ?? '\0')) at++ }
  function string(): string {
    check(source[at] === '"', '制作文档字符串无效'); const start = at++
    while (at < source.length) { const c = source[at++]; if (c === '\\') at++; else if (c === '"') { try { return JSON.parse(source.slice(start, at)) } catch { break } } }
    throw new AssetFailure('制作文档字符串不完整')
  }
  function value(depth: number): unknown {
    check(depth <= 64 && ++count <= 100_000, '制作文档嵌套或元素超限'); space()
    if (source[at] === '"') return string()
    if (source[at] === '{') {
      at++; space(); const row: JsonObject = Object.create(null)
      if (source[at] === '}') { at++; return row }
      while (true) {
        space(); const key = string(); check(!own(row, key), '制作文档包含重复字段'); space(); check(source[at++] === ':', '制作文档字段分隔符无效'); row[key] = value(depth + 1); space()
        if (source[at] === '}') { at++; return row } check(source[at++] === ',', '制作文档对象无效')
      }
    }
    if (source[at] === '[') {
      at++; space(); const rows: unknown[] = []
      if (source[at] === ']') { at++; return rows }
      while (true) { rows.push(value(depth + 1)); space(); if (source[at] === ']') { at++; return rows } check(source[at++] === ',', '制作文档列表无效') }
    }
    const token = /^(?:true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(source.slice(at))?.[0]
    check(token, '制作文档包含非法数值或标记'); at += token.length; const result: unknown = JSON.parse(token)
    check(typeof result !== 'number' || Number.isFinite(result), '制作文档包含非有限数值'); return result
  }
  const result = value(0); space(); check(at === source.length && object(result), '制作文档须为单个完整对象'); return result
}
async function collect(stream: ReadableStream<Uint8Array>, max: number, signal: AbortSignal) {
  const reader = stream.getReader(), chunks: Uint8Array[] = []; let size = 0
  try {
    while (true) { signal.throwIfAborted(); const { done, value } = await reader.read(); if (done) break; size += value.length; check(size <= max, '制作内容超过长度上限'); chunks.push(value) }
  } catch (e) { await reader.cancel().catch(() => {}); throw e } finally { reader.releaseLock() }
  const bytes = new Uint8Array(size); let at = 0; for (const chunk of chunks) { bytes.set(chunk, at); at += chunk.length } return bytes
}
async function body(response: Response, max: number, signal: AbortSignal) {
  const length = response.headers.get('content-length')
  check(length === null || /^\d+$/.test(length) && Number(length) <= max, '制作响应超过长度上限')
  check(response.body, '制作服务未返回内容'); return collect(response.body, max, signal)
}
const crcTable = Uint32Array.from({ length: 256 }, (_, index) => { let c = index; for (let bit = 0; bit < 8; bit++) c = c & 1 ? 0xedb88320 ^ c >>> 1 : c >>> 1; return c >>> 0 })
function crc32(bytes: Uint8Array) { let c = 0xffffffff; for (const b of bytes) c = crcTable[(c ^ b) & 255] ^ c >>> 8; return (c ^ 0xffffffff) >>> 0 }
/** Fixed four-file ZIP only; no paths, extensions, descriptors, encryption or ZIP64. */
export async function unpackBlenderZip(bytes: Uint8Array, signal: AbortSignal): Promise<Record<MemberName, Uint8Array>> {
  check(bytes.length >= 22 && bytes.length <= MAX_BLENDER_PACKAGE, '制作包为空或超过 256 MiB')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), end = bytes.length - 22
  const u16 = (at: number) => view.getUint16(at, true), u32 = (at: number) => view.getUint32(at, true)
  check(u32(end) === 0x06054b50 && u16(end + 4) === 0 && u16(end + 6) === 0 && u16(end + 8) === 4 && u16(end + 10) === 4 && u16(end + 20) === 0, '制作包目录、分卷或成员数不符合契约')
  const centralStart = u32(end + 16), centralSize = u32(end + 12)
  check(centralStart + centralSize === end, '制作包目录越界或含附加数据')
  const out = Object.create(null) as Record<MemberName, Uint8Array>; let at = centralStart, localEnd = 0
  for (let index = 0; index < 4; index++) {
    signal.throwIfAborted(); check(at + 46 <= end && u32(at) === 0x02014b50, '制作包中央目录不完整')
    const flags = u16(at + 8), method = u16(at + 10), crc = u32(at + 16), packed = u32(at + 20), size = u32(at + 24), nameLength = u16(at + 28), extra = u16(at + 30), comment = u16(at + 32), local = u32(at + 42)
    const attributes = u32(at + 38), mode = attributes >>> 16
    check(u16(at + 6) <= 20 && (flags & ~0x800) === 0 && [0, 8].includes(method) && !extra && !comment && !u16(at + 34) && (mode & 0xf000) !== 0xa000 && !(attributes & 0x10) && at + 46 + nameLength <= end, '制作包含不支持的压缩、加密、链接或扩展')
    const name = new TextDecoder('utf-8', { fatal: true }).decode(bytes.slice(at + 46, at + 46 + nameLength)) as MemberName
    check(name === names[index] && !own(out, name), '制作包成员名、顺序或唯一性无效')
    const limit = name === 'candidate.glb' ? MAX_ASSET_BYTES : name === 'candidate.fbx' ? MAX_BLENDER_PACKAGE : JSON_LIMIT
    check(size > 0 && size <= limit && packed > 0 && local === localEnd && local + 30 <= centralStart && u32(local) === 0x04034b50, '制作包成员超限、重叠或本地头无效')
    const localNameLength = u16(local + 26), localExtra = u16(local + 28), dataStart = local + 30 + localNameLength
    check(u16(local + 4) === u16(at + 6) && u16(local + 6) === flags && u16(local + 8) === method && u32(local + 14) === crc && u32(local + 18) === packed && u32(local + 22) === size && !localExtra && localNameLength === nameLength && dataStart + packed <= centralStart, '制作包本地头与目录不一致')
    check(bytes.slice(local + 30, dataStart).every((b, i) => b === bytes[at + 46 + i]), '制作包本地文件名不一致')
    const compressed = bytes.slice(dataStart, dataStart + packed)
    let raw: Uint8Array
    if (method === 0) raw = compressed
    else {
      check(typeof DecompressionStream !== 'undefined', '当前浏览器不支持制作包解压，请使用新版浏览器')
      try { raw = await collect(new Blob([compressed]).stream().pipeThrough(new DecompressionStream('deflate-raw' as CompressionFormat)), size, signal) }
      catch (e) { if (e instanceof AssetFailure || signal.aborted) throw e; throw new AssetFailure('制作包压缩流无效或当前浏览器不支持解压') }
    }
    check(raw.length === size && crc32(raw) === crc, '制作包成员长度或 CRC 不一致'); out[name] = raw
    localEnd = dataStart + packed; at += 46 + nameLength
  }
  check(at === end && localEnd === centralStart, '制作包存在未登记内容'); return out
}
function license(v: unknown): BlenderLicense {
  check(object(v) && text(v.name) && text(v.reference), '制作配置缺少可查许可证')
  for (const key of ['origin', 'author', 'changes', 'copyright']) if (v[key] !== undefined) check(text(v[key], JSON_LIMIT), '制作许可署名、来源或变更说明格式无效')
  if (v.restrictions !== undefined) check(Array.isArray(v.restrictions) && v.restrictions.every(row => text(row, JSON_LIMIT)), '制作许可限制条款格式无效')
  return v as BlenderLicense
}
export async function loadBlenderProfiles(signal: AbortSignal): Promise<BlenderProfile[]> {
  const timed = AbortSignal.any([signal, AbortSignal.timeout(20_000)]), response = await exchange('/profiles', { method: 'GET' }, timed)
  check(response.headers.get('content-type')?.split(';')[0] === 'application/json', '制作配置响应类型无效')
  const envelope = json(await body(response, JSON_LIMIT, timed)), data = envelope.data
  check(envelope.code === 0 && envelope.contract === CONTRACT && object(data) && data.contract === CONTRACT && data.engineVerified === false && Array.isArray(data.profiles) && data.profiles.length <= 64, '制作配置回执契约无效')
  const ids = new Set<string>()
  return data.profiles.map(row => {
    check(object(row) && text(row.id, 64) && /^[a-z][a-z0-9-]*$/.test(row.id) && text(row.name) && typeof row.available === 'boolean' && !ids.has(row.id), '制作配置编号、名称或可用状态无效'); ids.add(row.id)
    if (!row.available) { check(text(row.reason, 1024), '不可用制作配置缺少原因'); return { id: row.id, name: row.name, available: false, reason: row.reason } }
    check(['vehicle', 'pedestrian', 'traffic-light'].includes(String(row.kind)) && digest(row.sourceSha256), '制作配置类型或原件摘要无效')
    return { id: row.id, name: row.name, kind: row.kind as ActorKind, available: true, reason: null, sourceSha256: row.sourceSha256, license: license(row.license) }
  })
}
async function exchange(path: string, init: RequestInit, signal: AbortSignal) {
  let response: Response
  try { response = await fetch(BASE + path, { ...init, signal, credentials: 'same-origin', redirect: 'error' }) }
  catch { throw new AssetFailure(signal.aborted ? '制作请求已取消或超时，未确认候选结果' : '制作服务不可达，未确认候选结果') }
  if (!response.ok) {
    let detail = ''; try { const row = json(await body(response, JSON_LIMIT, signal)); if (row.contract === CONTRACT && row.code === response.status && text(row.message, 2048)) detail = row.message } catch { /* Fall back to the explicit HTTP classification. */ }
    const labels: Record<number, string> = { 401: '未接入有效主平台身份', 403: '没有资产制作权限', 501: 'Blender 制作未接入', 503: '制作执行槽繁忙', 504: 'Blender 制作超时' }
    throw new AssetFailure(`${labels[response.status] ?? `制作请求失败（${response.status}）`}${detail ? `：${detail}` : ''}`, false, response.status)
  }
  return response
}
export async function verifyBlenderPackage(bytes: Uint8Array, packageSha256: string, profile: BlenderProfile, sourceSha256: string, signal: AbortSignal): Promise<BlenderCandidate> {
  check(profile.available && profile.kind && profile.license && digest(profile.sourceSha256) && sourceSha256 === profile.sourceSha256 && digest(packageSha256), '制作源或审核配置未确认')
  check(await byteSha256(bytes) === packageSha256, '制作包摘要不一致'); const members = await unpackBlenderZip(bytes, signal)
  const report = json(members['report.json']), manifest = json(members['candidate.manifest.json'])
  check(report.schemaVersion === 'aw-hil.blender-report/1' && manifest.schemaVersion === 'aw-hil.blender-manifest/1', '制作报告或清单版本无效')
  for (const row of [report, manifest]) check(row.status === 'passed' && row.kind === profile.kind && row.sourceSha256 === sourceSha256 && digest(row.profileSha256) && text(row.blender) && same(row.license, profile.license) && row.engineVerified === false && row.productionAccepted === false, '制作证据与源、许可或未验收边界不一致')
  check(digest(report.executableSha256) && digest(report.colliderSha256), '制作报告缺少已核验工具或碰撞体摘要')
  for (const [key, value] of Object.entries(manifest)) if (!['schemaVersion', 'artifacts', 'materialBindings', 'glTFMaterials'].includes(key)) check(same(value, report[key]), '制作清单与报告共同证据不一致')
  const memberSha256 = {} as Record<MemberName, string>
  for (const name of names) memberSha256[name] = await byteSha256(members[name])
  const actual = { preview: { fileName: 'candidate.glb', sha256: memberSha256['candidate.glb'], bytes: members['candidate.glb'].length }, fbx: { fileName: 'candidate.fbx', sha256: memberSha256['candidate.fbx'], bytes: members['candidate.fbx'].length }, manifest: { fileName: 'candidate.manifest.json', sha256: memberSha256['candidate.manifest.json'], bytes: members['candidate.manifest.json'].length } }
  check(same(report.artifacts, actual) && same(manifest.artifacts, { preview: actual.preview, fbx: actual.fbx }) && report.outputSha256 === actual.preview.sha256 && report.fbxSha256 === actual.fbx.sha256, '制作包成员摘要、字节数或报告绑定不一致')
  inspectGlb(members['candidate.glb'])
  const fbxHeader = new TextEncoder().encode('Kaydara FBX Binary  \0\x1a\0')
  check(members['candidate.fbx'].length >= 27 && fbxHeader.every((b, i) => b === members['candidate.fbx'][i]), '制作候选 FBX 不是有效的二进制格式')
  const dimensions = report.dimensions, collision = report.collision
  check(object(dimensions) && Object.keys(dimensions).length === 3 && ['lengthM', 'widthM', 'heightM'].every(k => typeof dimensions[k] === 'number' && Number.isFinite(dimensions[k]) && Number(dimensions[k]) > 0 && Number(dimensions[k]) <= 1000), '制作报告几何尺寸无效')
  check(object(collision) && Object.keys(collision).length === 3 && collision.shape === 'box' && same(collision.dimensions, dimensions) && object(collision.center) && Object.keys(collision.center).length === 3 && ['x', 'y', 'z'].every(k => typeof (collision.center as JsonObject)[k] === 'number' && Number.isFinite((collision.center as JsonObject)[k]) && Math.abs(Number((collision.center as JsonObject)[k])) <= 1_000_000), '制作报告碰撞候选无效')
  const origin = typeof profile.license.origin === 'string' ? profile.license.origin : profile.license.reference
  check(text(origin), '制作来源记录缺失或超限')
  const document: ActorAssetDocument = { schemaVersion: 'aw-hil.actor-asset/1', assetId: '', name: '', blueprintId: '', version: 1, kind: profile.kind,
    dimensions: dimensions as unknown as ActorAssetDocument['dimensions'], collision: collision as unknown as ActorAssetDocument['collision'],
    physics: profile.kind === 'vehicle' ? readonlyKeys.map(key => ({ key, value: null, unit: key === 'wheelWidthM' ? 'm' : key === 'springRate' ? 'N/m' : key === 'suspensionDampingRatio' ? '1' : 'N/rad', source: 'CARLA 运行时限制；非实车标定', effect: 'unavailable', reason: 'CARLA 运行时忽略写入，回读仍是蓝图原值' })) : [],
    license: { name: profile.license.name, reference: profile.license.reference }, source: { fileName: 'candidate.glb', sha256: actual.preview.sha256, origin, tool: 'Blender', toolVersion: report.blender as string } }
  return { file: new File([members['candidate.glb']], 'candidate.glb', { type: 'model/gltf-binary' }), packageBytes: bytes, packageSha256, memberSha256, report, manifest, document,
    bundle: { bytes, sha256: packageSha256, previewSha256: actual.preview.sha256, fbxSha256: actual.fbx.sha256, manifestSha256: actual.manifest.sha256, profileSha256: report.profileSha256 as string, sourceSha256 } }
}
export async function processBlenderAsset(profile: BlenderProfile, file: File, signal: AbortSignal) {
  check(profile.available && profile.sourceSha256 && /^[a-z][a-z0-9-]{0,63}$/.test(profile.id), '请选择可用的已部署制作配置')
  check(file.size > 0 && file.size <= MAX_ASSET_BYTES && file.name.length <= 256 && !/[\\/\0]/.test(file.name) && /\.(glb|fbx)$/i.test(file.name), '请选择不含路径、非空且不超过 128 MiB 的 GLB 或 FBX 原件')
  const bytes = new Uint8Array(await file.arrayBuffer()), sourceSha256 = await byteSha256(bytes)
  check(sourceSha256 === profile.sourceSha256, '原件摘要与已审核制作配置不一致，请选择对应原件')
  if (/\.glb$/i.test(file.name)) inspectGlb(bytes)
  const timed = AbortSignal.any([signal, AbortSignal.timeout(330_000)])
  const response = await exchange(`/process?profileId=${encodeURIComponent(profile.id)}`, { method: 'POST', headers: { 'Content-Type': /\.glb$/i.test(file.name) ? 'model/gltf-binary' : 'application/octet-stream', 'X-Asset-Filename': encodeURIComponent(file.name), 'X-Asset-Sha256': sourceSha256 }, body: bytes }, timed)
  check(response.headers.get('content-type')?.split(';')[0] === 'application/zip' && response.headers.get('x-asset-contract') === CONTRACT && response.headers.get('x-engine-verified') === 'false', '制作响应类型、契约或未验收边界无效')
  const packageSha256 = response.headers.get('x-asset-sha256'); check(digest(packageSha256), '制作响应缺少包摘要')
  return verifyBlenderPackage(await body(response, MAX_BLENDER_PACKAGE, timed), packageSha256, profile, sourceSha256, timed)
}
/** Read attribution only from the exact immutable version's verified complete bundle. */
export async function readProductionLicense(asset: ActorAssetRecord, signal: AbortSignal): Promise<BlenderLicense> {
  const metadata = asset.productionBundle
  check(metadata?.available, '该版本制作包不可用，无法读取完整许可与署名')
  const bytes = await loadProductionBundle(asset, signal), members = await unpackBlenderZip(bytes, signal), manifest = json(members['candidate.manifest.json'])
  const terms = license(manifest.license)
  const candidate = await verifyBlenderPackage(bytes, metadata.sha256, { id: asset.assetId, name: asset.name, kind: asset.kind, available: true, sourceSha256: metadata.sourceSha256, license: terms }, metadata.sourceSha256, signal)
  check(['sha256', 'previewSha256', 'fbxSha256', 'manifestSha256', 'profileSha256', 'sourceSha256'].every(key => candidate.bundle[key as keyof AssetProductionUpload] === metadata[key as keyof typeof metadata]), '许可制作包与当前版本元数据不一致')
  check(same(candidate.document.dimensions, asset.dimensions) && same({ ...candidate.document.collision, meshSha256: null }, { ...asset.collision, meshSha256: asset.collision.meshSha256 ?? null }) && same(candidate.document.license, asset.license) && candidate.document.source.sha256 === asset.source.sha256, '许可制作包与当前资产声明不一致')
  return terms
}
