import { describe, expect, it } from 'vitest'
import { assertModelingAssetReadback, modelingAssetIdentity } from './modelingAssetIdentity'
import type { ModelingAssetRef } from './modeling'
import { asset } from './sceneViewport.fixture'

const reference = (): ModelingAssetRef => ({ assetId: 'published-model', version: 1, assetVersion: 1, resourceId: 'actor-asset-exact',
  sourceSha256: 'd'.repeat(64), packageSha256: 'e'.repeat(64), assetSha256: 'f'.repeat(64), platformStored: true,
  blueprintId: null, engineVerified: false, productionAccepted: false, formalReady: false })
function readback() { const value = asset(); return { ...value, assetId: 'published-model', version: 1, productionBundle: {
  sha256: 'e'.repeat(64), previewSha256: value.source.sha256, manifestSha256: 'a'.repeat(64), fbxSha256: 'b'.repeat(64),
  profileSha256: 'c'.repeat(64), sourceSha256: 'f'.repeat(64), available: true, bytes: 100, url: '/test', availabilityError: null } } }
describe('published modeling asset identity', () => {
  it('pins version and both source and package hashes', () => {
    expect(modelingAssetIdentity(reference())).toContain('published-model:1:')
    expect(() => assertModelingAssetReadback(reference(), readback())).not.toThrow()
    expect(() => assertModelingAssetReadback(reference(), { ...readback(), version: 2 })).toThrow('精确版本')
    expect(modelingAssetIdentity({ ...reference(), assetVersion: 2 })).toBe('')
  })
  it('rejects missing receipts, changed originals, inaccessible bundles and retired versions', () => {
    expect(modelingAssetIdentity(null)).toBe('')
    expect(modelingAssetIdentity({ ...reference(), packageSha256: '' })).toBe('')
    const changed = readback(); changed.source.sha256 = 'a'.repeat(64)
    expect(() => assertModelingAssetReadback(reference(), changed)).toThrow('精确版本')
    const missing = readback(); missing.productionBundle.available = false
    expect(() => assertModelingAssetReadback(reference(), missing)).toThrow('精确版本')
    expect(() => assertModelingAssetReadback(reference(), { ...readback(), status: 'retired' })).toThrow('精确版本')
  })
})
