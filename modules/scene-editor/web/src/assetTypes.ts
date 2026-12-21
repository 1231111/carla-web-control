import { onScopeDispose, ref, shallowRef } from 'vue'

export type ActorKind = 'vehicle' | 'pedestrian' | 'cyclist' | 'traffic-light' | 'obstacle'
export interface AssetDimension { lengthM: number; widthM: number; heightM: number }
export interface AssetPhysics { key: string; value?: number | null; unit: string; source: string; effect: 'runtime' | 'read-only' | 'asset-reload' | 'unavailable'; reason?: string }
export interface ActorAssetRecord {
  schemaVersion: 'aw-hil.actor-asset/1'; assetId: string; version: number; kind: ActorKind
  blueprintId: string; name: string; dimensions: AssetDimension
  collision: { shape: string; dimensions: AssetDimension; center: { x: number; y: number; z: number }; meshSha256?: string }
  physics: AssetPhysics[]; license: { name: string; reference: string }
  source: { fileName: string; sha256: string; origin: string; tool?: string; toolVersion?: string }
  previewUrl?: string; originalUrl?: string; available?: boolean
}
export interface AssetList { assets: ActorAssetRecord[]; total: number; nextCursor?: string | null }

const BASE = '/api/v1/scene-editor/assets'

export async function readAssetFileForTest(file: File) {
  if (!file.name.toLowerCase().endsWith('.glb') || file.size < 12) throw new Error('资产原件必须是非空 GLB')
  const bytes = new Uint8Array(await file.arrayBuffer())
  if (bytes[0] !== 0x67 || bytes[1] !== 0x6c || bytes[2] !== 0x54 || bytes[3] !== 0x46) throw new Error('资产原件不是 GLB')
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return { bytes, sha256: Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('') }
}

export async function assetRequest<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(BASE + path, { credentials: 'same-origin', redirect: 'error', signal })
  const body = await response.json().catch(() => null)
  if (!response.ok || body?.code !== 0) {
    if (response.status === 401) throw new Error('未接入有效的主平台身份，无法读取资产')
    if (response.status === 410) throw new Error('资产原件已缺失，不能预览')
    if (response.status === 409) throw new Error('资产原件摘要不一致，已锁定预览')
    throw new Error(body?.message || `资产服务拒绝请求（${response.status}）`)
  }
  return body.data as T
}

function normalizeAsset(row: any): ActorAssetRecord {
  const config = row?.config && typeof row.config === 'object' ? row.config : row
  const digest = config?.source?.sha256
  return {
    ...config,
    available: row?.status === 'retired' ? false : row?.available !== false,
    previewUrl: row?.previewUrl || (row?.assetId && digest ? `${BASE}/${encodeURIComponent(row.assetId)}/files/${digest}` : undefined),
    originalUrl: row?.originalUrl,
  } as ActorAssetRecord
}

export function useActorAssets() {
  const assets = shallowRef<ActorAssetRecord[]>([])
  const loading = ref(false), error = ref(''), status = ref('未读取资产库')
  const controller = new AbortController()
  async function load(kind?: ActorKind | '') {
    loading.value = true; error.value = ''; status.value = '正在读取主平台资产库…'
    try {
      const query = kind ? `?kind=${encodeURIComponent(kind)}` : ''
      const result = await assetRequest<AssetList>(query, controller.signal)
      assets.value = (result.assets || []).map(normalizeAsset)
      status.value = assets.value.length ? `已读取 ${assets.value.length} 个已登记资产` : '主平台资产库为空，未创建演示资产'
    } catch (cause) {
      if (!controller.signal.aborted) { error.value = cause instanceof Error ? cause.message : '资产库读取失败'; status.value = '资产库未接入' }
    } finally { loading.value = false }
  }
  onScopeDispose(() => controller.abort())
  return { assets, loading, error, status, load }
}
