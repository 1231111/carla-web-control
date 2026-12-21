import type { ActorAssetRecord, AssetDimension, AssetPhysics } from './assetTypes'

export type ConversionKind = 'obstacle' | 'vehicle' | 'pedestrian' | 'traffic-light'
export interface OpenTool {
  id: 'roadgen' | 'blender' | 'scenariogeneration' | 'esmini'
  name: string
  version: string
  license: string
  status: 'ready' | 'not-configured' | 'unavailable'
  detail: string
}
export interface BlenderReport {
  kind: ConversionKind
  sourceSha256: string
  outputSha256: string
  dimensions: AssetDimension
  collision: ActorAssetRecord['collision']
  meshCount: number
  materials: string[]
  blender: string
  productionAccepted: false
  engineVerified: false
}
export interface ModelCandidate {
  kind: ConversionKind
  fileName: string
  bytes: Uint8Array
  sha256: string
  sourceSha256: string
  report: BlenderReport
}
export interface CandidateDetails {
  assetId: string
  name: string
  blueprintId: string
  licenseName: string
  licenseReference: string
  origin: string
}

const TOOLS = '/api/v1/scene-editor/tools'
const ASSETS = '/api/v1/scene-editor/assets'
const MAX_INPUT = 16 * 1024 * 1024
const MAX_OUTPUT = 32 * 1024 * 1024
const HASH = /^[0-9a-f]{64}$/
const KINDS: ConversionKind[] = ['obstacle', 'vehicle', 'pedestrian', 'traffic-light']
const ID = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/

export class UnconfirmedRegistration extends Error {}

async function sha256(bytes: Uint8Array) {
  const digest = await crypto.subtle.digest('SHA-256', bytes.slice().buffer as ArrayBuffer)
  return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('')
}

function glb(bytes: Uint8Array) {
  if (bytes.byteLength < 20 || bytes[0] !== 0x67 || bytes[1] !== 0x6c || bytes[2] !== 0x54 || bytes[3] !== 0x46)
    throw new Error('模型必须是完整的 GLB 原件')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (view.getUint32(4, true) !== 2 || view.getUint32(8, true) !== bytes.byteLength)
    throw new Error('GLB 版本或文件长度不一致')
}

function dimensions(value: AssetDimension | undefined): value is AssetDimension {
  return !!value && ['lengthM', 'widthM', 'heightM'].every(key => {
    const number = value[key as keyof AssetDimension]
    return typeof number === 'number' && Number.isFinite(number) && number > 0 && number <= 1000
  })
}

async function data<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => null)
  if (!response.ok || body?.code !== 0) {
    if (response.status === 401 || response.status === 403) throw new Error('未接入有权登记资产的主平台身份，请通过已登录入口访问')
    throw new Error(body?.message || body?.detail || `工具请求未完成（${response.status}）`)
  }
  if (!body.data || typeof body.data !== 'object') throw new Error('工具返回的结果不完整')
  return body.data as T
}

export async function readOpenTools(signal?: AbortSignal): Promise<OpenTool[]> {
  const result = await data<{ tools: OpenTool[] }>(await fetch(TOOLS, {
    credentials: 'same-origin', redirect: 'error', signal,
  }))
  const expected = ['roadgen', 'blender', 'scenariogeneration', 'esmini']
  if (!Array.isArray(result.tools) || expected.some(id => result.tools.filter(tool => tool.id === id).length !== 1)
      || result.tools.some(tool => !['ready', 'not-configured', 'unavailable'].includes(tool.status)))
    throw new Error('工具状态不完整，未确认开源工具就绪')
  return result.tools
}

export async function convertModel(file: File, kind: ConversionKind, signal?: AbortSignal): Promise<ModelCandidate> {
  if (!KINDS.includes(kind)) throw new Error('不支持的模型种类')
  if (!file.name.toLowerCase().endsWith('.glb') || file.size > MAX_INPUT || file.size < 20)
    throw new Error('请选择不超过 16 MiB 的完整 GLB 原件')
  const source = new Uint8Array(await file.arrayBuffer())
  glb(source)
  const sourceSha256 = await sha256(source)
  const result = await data<{ glbBase64: string; sha256: string; sourceSha256: string; bytes: number; report: BlenderReport }>(
    await fetch(`${TOOLS}/blender/convert?kind=${kind}`, {
      method: 'POST', credentials: 'same-origin', redirect: 'error', signal,
      headers: { 'Content-Type': 'model/gltf-binary' }, body: source.slice().buffer as ArrayBuffer,
    }),
  )
  if (result.sourceSha256 !== sourceSha256 || !HASH.test(result.sha256) || !Number.isInteger(result.bytes)
      || result.bytes < 20 || result.bytes > MAX_OUTPUT || typeof result.glbBase64 !== 'string'
      || result.glbBase64.length > 4 * Math.ceil(MAX_OUTPUT / 3)
      || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(result.glbBase64))
    throw new Error('Blender 回执与上传原件不一致')
  const binary = atob(result.glbBase64)
  const bytes = Uint8Array.from(binary, character => character.charCodeAt(0))
  if (bytes.byteLength !== result.bytes || await sha256(bytes) !== result.sha256)
    throw new Error('Blender 产物字节或摘要不一致，已拒绝预览')
  glb(bytes)
  const report = result.report
  if (!report || report.kind !== kind || report.sourceSha256 !== sourceSha256 || report.outputSha256 !== result.sha256
      || !dimensions(report.dimensions) || !dimensions(report.collision?.dimensions)
      || report.collision.shape !== 'box' || !['x', 'y', 'z'].every(axis => Number.isFinite(report.collision.center?.[axis as 'x' | 'y' | 'z']))
      || !Number.isInteger(report.meshCount) || report.meshCount < 1 || !Array.isArray(report.materials)
      || typeof report.blender !== 'string' || report.productionAccepted !== false || report.engineVerified !== false)
    throw new Error('Blender 报告缺少真实几何、来源或运行能力标识')
  return { kind, fileName: file.name, bytes, sha256: result.sha256, sourceSha256, report }
}

function text(value: string, label: string) {
  const clean = value.trim()
  if (!clean || clean.length > 256) throw new Error(`请填写${label}，长度不超过 256`)
  return clean
}

export function candidateAsset(candidate: ModelCandidate, details: CandidateDetails): ActorAssetRecord {
  if (candidate.bytes.byteLength > MAX_INPUT) throw new Error('主平台资产原件当前上限 16 MiB，请先下载产物并减面或压缩后再登记')
  const assetId = text(details.assetId, '资产编号'), blueprintId = text(details.blueprintId, '蓝图标识')
  if (!ID.test(assetId) || !ID.test(blueprintId)) throw new Error('资产编号和蓝图标识须以字母、数字或下划线开头，只支持字母、数字、点、冒号、横线及下划线，长度不超过 128')
  const name = text(details.name, '中文资产名')
  if (name.length > 128 || !/\p{Script=Han}/u.test(name)) throw new Error('资产名须包含中文，长度不超过 128')
  const physics: AssetPhysics[] = candidate.kind === 'vehicle'
    ? [['wheelWidthM', 'm'], ['corneringStiffness', 'N/rad'], ['springRate', 'N/m'], ['suspensionDampingRatio', '1']].map(([key, unit]) => ({
      key, unit, value: null, source: 'Blender 几何候选', effect: 'unavailable' as const,
      reason: '仅完成模型处理，尚未取得 CARLA 原生轮胎和悬架参数回读',
    })) : []
  return {
    schemaVersion: 'aw-hil.actor-asset/1', assetId, version: 1, kind: candidate.kind, blueprintId, name,
    dimensions: structuredClone(candidate.report.dimensions),
    collision: { shape: 'box', dimensions: structuredClone(candidate.report.collision.dimensions), center: structuredClone(candidate.report.collision.center) },
    physics, license: { name: text(details.licenseName, '许可证名称'), reference: text(details.licenseReference, '许可证来源') },
    source: { fileName: `${assetId.replace(/:/g, '-')}.glb`, sha256: candidate.sha256, origin: text(details.origin, '原件来源'), tool: 'Blender', toolVersion: candidate.report.blender },
  }
}

function same(expected: unknown, actual: unknown): boolean {
  if (expected === null || typeof expected !== 'object') return expected === actual
  if (!actual || typeof actual !== 'object') return false
  if (Array.isArray(expected)) return Array.isArray(actual) && expected.length === actual.length && expected.every((value, index) => same(value, actual[index]))
  return Object.entries(expected).every(([key, value]) => same(value, (actual as Record<string, unknown>)[key]))
}

export async function registerModel(candidate: ModelCandidate, details: CandidateDetails, signal?: AbortSignal): Promise<ActorAssetRecord> {
  const asset = candidateAsset(candidate, details)
  const request = async (path: string, init: RequestInit = {}, writing = false) => {
    let response: Response
    try { response = await fetch(ASSETS + path, { ...init, credentials: 'same-origin', redirect: 'error', signal }) }
    catch (cause) { if (writing) throw new UnconfirmedRegistration('登记写入结果未确认，请到资产库核对后再操作'); throw cause }
    if (writing && (response.status >= 500 || response.status === 408)) throw new UnconfirmedRegistration('主平台写入返回异常，结果未确认，请到资产库核对')
    try { return await data<any>(response) }
    catch (cause) {
      if (writing && response.ok) throw new UnconfirmedRegistration('主平台写入回执不完整，结果未确认，请到资产库核对')
      throw cause
    }
  }
  const upload = await request('/files', {
    method: 'POST', headers: { 'Content-Type': 'model/gltf-binary', 'X-Asset-Sha256': candidate.sha256 },
    body: candidate.bytes.slice().buffer as ArrayBuffer,
  }, true)
  if (upload.storageVerified !== true || upload.sha256 !== candidate.sha256 || upload.bytes !== candidate.bytes.byteLength)
    throw new UnconfirmedRegistration('主平台原件上传回执不一致，请到资产库核对')
  const created = await request('', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ asset }),
  }, true)
  if (!same(asset, created.config || created)) throw new UnconfirmedRegistration('资产登记回执与提交内容不一致，请到资产库核对')
  try {
    const readback = await request('/' + encodeURIComponent(asset.assetId))
    if (!same(asset, readback.config || readback) || readback.available !== true) throw new Error('主平台资产独立读回不一致或原件不可用')
    const original = await fetch(`${ASSETS}/${encodeURIComponent(asset.assetId)}/files/${candidate.sha256}`, {
      credentials: 'same-origin', redirect: 'error', signal,
    })
    if (!original.ok) throw new Error('登记后的原件无法独立读回')
    const reader = original.body?.getReader()
    if (!reader) throw new Error('原件独立读回缺少响应内容')
    const parts: Uint8Array[] = []
    let size = 0
    try {
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        size += value.byteLength
        if (size > candidate.bytes.byteLength || size > MAX_OUTPUT) throw new Error('原件独立读回超过登记字节数')
        parts.push(value)
      }
    } finally { await reader.cancel().catch(() => undefined); reader.releaseLock() }
    const raw = new Uint8Array(size)
    let offset = 0
    for (const part of parts) { raw.set(part, offset); offset += part.byteLength }
    if (raw.byteLength !== candidate.bytes.byteLength || raw.byteLength > MAX_OUTPUT || await sha256(raw) !== candidate.sha256)
      throw new Error('登记后的原件摘要与 Blender 产物不一致')
    return readback.config || readback
  } catch (cause) {
    throw new UnconfirmedRegistration(cause instanceof Error ? cause.message + '；请到资产库核对，勿重复登记' : '登记后的独立读回未确认，请到资产库核对')
  }
}
