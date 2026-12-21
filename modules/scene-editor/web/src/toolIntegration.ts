import { saveAssetDocument, type ActorAssetRecord, type AssetDimension } from './assetTypes'
import { verifyBlenderPackage, type BlenderCandidate, type BlenderLicense } from './blenderAssets'

export interface OpenTool {
  id: 'roadgen' | 'blender' | 'scenariogeneration' | 'esmini'
  name: string
  version: string
  license: string
  status: 'ready' | 'not-configured' | 'unavailable'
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
  const response = await fetch('/api/v1/scene-editor/tools', {
    credentials: 'same-origin', redirect: 'error', signal,
  })
  const envelope = await response.json().catch(() => null)
  if (!response.ok || envelope?.code !== 0) {
    if (response.status === 401 || response.status === 403) throw new Error('请通过已登录的主平台入口查看工具')
    throw new Error(envelope?.message || `工具请求未完成（${response.status}）`)
  }
  const tools = envelope.data?.tools
  const expected = ['roadgen', 'blender', 'scenariogeneration', 'esmini']
  if (!Array.isArray(tools) || tools.length !== expected.length
      || expected.some(id => tools.filter(tool => tool?.id === id).length !== 1)
      || tools.some(tool => !tool || !['ready', 'not-configured', 'unavailable'].includes(tool.status)
        || !['name', 'license', 'detail'].every(key => typeof tool[key] === 'string' && tool[key].trim())))
    throw new Error('工具状态不完整，未确认开源工具就绪')
  return tools
}

/** Reject the old GLB-only workflow rather than lose profile and bundle evidence. */
export async function convertModel(_file: File, _kind: ConversionKind, _signal?: AbortSignal): Promise<ModelCandidate> {
  throw new Error('通用 GLB 转换入口已停用，请通过 Blender 资产制作选择已审核配置并生成完整候选包')
}

/** Reuse package verification and the authoritative versioned asset workflow. */
export async function registerBlenderCandidate(candidate: BlenderCandidate, identity: CandidateIdentity, signal: AbortSignal) {
  const verified = await verifyBlenderPackage(candidate.packageBytes, candidate.packageSha256, {
    id: 'verified-candidate', name: '已制作候选', kind: candidate.document.kind,
    available: true, sourceSha256: candidate.bundle.sourceSha256,
    license: candidate.manifest.license as BlenderLicense,
  }, candidate.bundle.sourceSha256, signal)
  const document = {
    ...verified.document,
    assetId: identity.assetId.trim(), name: identity.name.trim(), blueprintId: identity.blueprintId.trim(),
  }
  return saveAssetDocument(document, verified.file, undefined, signal, verified.bundle)
}