import { expect, it } from 'vitest'
import { nativeCatalogFixture } from './nativeAssets.fixture'
import { nativeAssetEntryPath, nativeAssetEntryTarget, resolveNativeAssetEntry } from './nativeAssetEntry'

it('资产库交接固定目录摘要与精确内容寻址资产，读回后才可使用', () => {
  const catalog = nativeCatalogFixture(), asset = catalog.assets[0]!
  const path = nativeAssetEntryPath(catalog, asset)
  const target = nativeAssetEntryTarget(new URL(path, 'http://editor.invalid').search)!
  expect(target).toEqual({ sourceSha256: catalog.sourceSha256, assetId: asset.assetId, assetVersion: 1 })
  expect(resolveNativeAssetEntry(target, catalog)).toEqual(asset)
  expect(nativeAssetEntryTarget('?unrelated=keep')).toBeNull()
})

it('重复、部分、无效精确版本或混合场景身份的交接链接均阻断', () => {
  const catalog = nativeCatalogFixture(), path = nativeAssetEntryPath(catalog, catalog.assets[0]!), search = new URL(path, 'http://editor.invalid').search
  for (const invalid of [search + '&nativeAssetVersion=1', search + '&scenarioId=existing',
    search.replace('nativeAssetVersion=1', 'nativeAssetVersion=2'), search.replace(/nativeSourceSha256=[^&]+&?/, ''),
    search.replace(catalog.sourceSha256, 'unknown'), '?nativeAssetId=unknown']) {
    expect(() => nativeAssetEntryTarget(invalid), invalid).toThrow()
  }
})

it('目录漂移、资产缺失或不一致不借其他模型或当前版本补齐', () => {
  const catalog = nativeCatalogFixture(), target = nativeAssetEntryTarget(new URL(nativeAssetEntryPath(catalog, catalog.assets[0]!), 'http://editor.invalid').search)!
  expect(() => resolveNativeAssetEntry(target, { ...catalog, sourceSha256: 'e'.repeat(64) })).toThrow('来源已变化')
  expect(() => resolveNativeAssetEntry(target, { ...catalog, assets: catalog.assets.slice(1) })).toThrow('不在当前')
  expect(() => nativeAssetEntryPath(catalog, { ...catalog.assets[0]!, assetDigest: 'f'.repeat(64) })).toThrow()
})
