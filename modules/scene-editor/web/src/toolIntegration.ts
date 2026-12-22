import { saveAssetDocument, validateAssetDocument, type ActorAssetRecord, type AssetDimension } from './assetTypes'
import { verifyBlenderPackage, type BlenderCandidate, type BlenderLicense } from './blenderAssets'
import { editorJsonRequest } from './editorHttp'

export interface OpenTool {
  id: 'roadgen' | 'blender' | 'scenariogeneration' | 'esmini'
  name: string
  version: string
  license: string
  status: 'ready' | 'not-configured' | 'unavailable' | 'busy'
  detail: string
}

// Compatibility type for the old preview; creation uses a complete BlenderCandidate.
export type ConversionKind = 'obstacle' | 'vehicle' | 'pedestrian' | 'traffic-light'
export interface ModelCandidate {
  kind: ConversionKind
  fileName: string
  bytes: Uint8Array
  sha256: string
  sourceSha256: string
  report: {
    kind: ConversionKind; sourceSha256: string; outputSha256: string
    dimensions: AssetDimension; collision: ActorAssetRecord['collision']
    meshCount: number; materials: string[]; blender: string
    productionAccepted: false; engineVerified: false
  }
}
export interface CandidateIdentity { assetId: string; name: string; blueprintId: string }

export async function readOpenTools(signal?: AbortSignal): Promise<OpenTool[]> {
  const { response, envelope: value } = await editorJsonRequest('/api/v1/scene-editor/tools', { timeoutMs: 15_000, maxBytes: 1024 * 1024, signal })
  const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
  const envelope = object(value) ? value : null
  if (!response.ok || envelope?.code !== 0) {
    if (response.status === 401 || response.status === 403) throw new Error('请通过已登录的主平台入口查看工具')
    throw new Error(typeof envelope?.message === 'string' ? envelope.message : `工具请求未完成（${response.status}）`)
  }
  const tools = object(envelope.data) ? envelope.data.tools : undefined
  const expected = ['roadgen', 'blender', 'scenariogeneration', 'esmini']
  if (!Array.isArray(tools) || tools.length !== expected.length
      || expected.some(id => tools.filter(tool => object(tool) && tool.id === id).length !== 1)
      || tools.some(tool => !object(tool) || !['ready', 'not-configured', 'unavailable', 'busy'].includes(String(tool.status))
        || !(tool.version === null || tool.version === undefined || typeof tool.version === 'string')
        || !['name', 'license', 'detail'].every(key => typeof tool[key] === 'string' && tool[key].trim())))
    throw new Error('工具状态不完整，未确认开源工具就绪')
  return tools as OpenTool[]
}

/** Reject the old GLB-only workflow rather than lose profile and bundle evidence. */
export async function convertModel(_file: File, _kind: ConversionKind, _signal?: AbortSignal): Promise<ModelCandidate> {
  throw new Error('通用 GLB 转换入口已停用，请通过 Blender 资产制作选择已审核配置并生成完整候选包')
}

/** Reuse package verification and the authoritative versioned asset workflow. */
export async function prepareBlenderRegistration(candidate: BlenderCandidate, identity: CandidateIdentity, signal: AbortSignal) {
  const verified = await verifyBlenderPackage(candidate.packageBytes, candidate.packageSha256, {
    id: 'verified-candidate', name: '已制作候选', kind: candidate.document.kind,
    available: true, sourceSha256: candidate.bundle.sourceSha256,
    license: candidate.manifest.license as BlenderLicense,
  }, candidate.bundle.sourceSha256, signal)
  const document = validateAssetDocument({
    ...verified.document,
    assetId: identity.assetId.trim(), name: identity.name.trim(), blueprintId: identity.blueprintId.trim(),
  })
  signal.throwIfAborted()
  return { document, file: verified.file, bundle: verified.bundle }
}
export async function registerBlenderCandidate(candidate: BlenderCandidate, identity: CandidateIdentity, signal: AbortSignal) {
  const ready = await prepareBlenderRegistration(candidate, identity, signal)
  return saveAssetDocument(ready.document, ready.file, undefined, signal, ready.bundle)
}
