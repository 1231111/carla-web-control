import { checkedNativeCatalog, type NativeAssetCatalog, type NativeAssetRef } from './nativeAssets'
import { sameSceneValue } from './sceneDocument'

export interface NativeAssetEntry { sourceSha256: string; assetId: string; assetVersion: 1 }
const KEYS = ['nativeSourceSha256', 'nativeAssetId', 'nativeAssetVersion'] as const
const SHA = /^[a-f0-9]{64}$/

export function nativeAssetEntryTarget(search: string): NativeAssetEntry | null {
  const query = new URLSearchParams(search)
  if (!KEYS.some(key => query.has(key))) return null
  if (KEYS.some(key => query.getAll(key).length !== 1) || query.has('scenarioId') || query.has('versionId'))
    throw new Error('原生资产交接须提供唯一完整来源和精确版本，不能混入其他场景身份')
  const sourceSha256 = query.get(KEYS[0])!, assetId = query.get(KEYS[1])!
  if (!SHA.test(sourceSha256) || !/^carla-native-[a-f0-9]{64}$/.test(assetId) || query.get(KEYS[2]) !== '1')
    throw new Error('原生资产交接的来源、资产身份或精确版本无效')
  return { sourceSha256, assetId, assetVersion: 1 }
}

export function resolveNativeAssetEntry(target: NativeAssetEntry, value: NativeAssetCatalog): NativeAssetRef {
  const catalog = checkedNativeCatalog(value)
  if (catalog.sourceSha256 !== target.sourceSha256) throw new Error('当前 CARLA 原生来源已变化；保留原交接身份，请返回资产库重新核对，未替换地图或资产')
  const asset = catalog.assets.find(row => row.assetId === target.assetId && row.assetVersion === target.assetVersion)
  if (!asset) throw new Error('所选精确原生资产不在当前目录，未使用其他模型代替')
  return asset
}

export function nativeAssetEntryPath(catalog: NativeAssetCatalog, asset: NativeAssetRef): string {
  const target = { sourceSha256: catalog.sourceSha256, assetId: asset.assetId, assetVersion: asset.assetVersion }
  const exact = resolveNativeAssetEntry(target, catalog)
  if (!sameSceneValue(exact, asset)) throw new Error('原生交接资产与目录精确记录不一致')
  return '/compose?' + new URLSearchParams({ nativeSourceSha256: target.sourceSha256, nativeAssetId: target.assetId, nativeAssetVersion: '1' })
}

export function nativeAssetLabel(asset: NativeAssetRef): string {
  if (asset.sourceKind === 'map-actor') return '地图原生交通灯'
  return asset.blueprintId.replace(/^(?:vehicle|walker\.pedestrian|static\.prop)\./, '').replace(/[_.]/g, ' ')
}
