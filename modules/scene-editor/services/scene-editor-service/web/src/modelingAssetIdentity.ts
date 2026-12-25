import type { ActorAssetRecord } from './assetTypes'
import type { ModelingAssetRef } from './modeling'

const id = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/, sha = /^[a-f0-9]{64}$/
/** Do not fall back to a model id, current asset version or another blueprint. */
export function modelingAssetIdentity(reference: ModelingAssetRef | null | undefined): string {
  if (!reference || !id.test(reference.assetId) || !Number.isSafeInteger(reference.version) || reference.version < 1
    || reference.assetVersion !== reference.version || !id.test(reference.resourceId)
    || ![reference.sourceSha256, reference.packageSha256, reference.assetSha256].every(value => typeof value === 'string' && sha.test(value))
    || reference.platformStored !== true) return ''
  return [reference.assetId, reference.version, reference.sourceSha256, reference.packageSha256, reference.assetSha256].join(':')
}
/** A publication hint is only usable after the platform independently reads this exact version. */
export function assertModelingAssetReadback(reference: ModelingAssetRef, asset: ActorAssetRecord): void {
  if (!modelingAssetIdentity(reference) || asset.assetId !== reference.assetId || asset.version !== reference.version
    || asset.source.sha256 !== reference.sourceSha256 || asset.productionBundle?.sha256 !== reference.packageSha256
    || asset.productionBundle?.available !== true || asset.available !== true || asset.status !== 'active') {
    throw new Error('平台资产精确版本、原件或制作包与发布回执不一致，请重新只读核对')
  }
}
