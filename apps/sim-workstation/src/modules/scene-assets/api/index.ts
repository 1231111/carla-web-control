/** Public facade, deliberately independent of the legacy global API registry. */
import { boundedRequest } from '../../../shared/http'
import type { AssetCatalog, AssetCatalogQuery, AssetReference, AssetResolution } from '../contracts/index'
import { checkedCatalog, checkedResolution } from '../models/catalog'
export { sceneAssetManagement } from './management'

export const sceneAssetsApi = Object.freeze({
  async catalog(query: AssetCatalogQuery = {}, signal?: AbortSignal): Promise<AssetCatalog> {
    const params = new URLSearchParams({ offset: String(query.offset ?? 0), limit: String(query.limit ?? 50) })
    for (const key of ['source', 'kind', 'id'] as const) if (query[key]) params.set(key, query[key]!)
    return checkedCatalog(await boundedRequest<unknown>('/api/v1/scene-assets/catalog?' + params, { cache: 'no-store' }, signal))
  },
  async resolve(reference: AssetReference, signal?: AbortSignal): Promise<AssetResolution> {
    const params = new URLSearchParams({ source: reference.source, id: reference.id, version: String(reference.version) })
    return checkedResolution(await boundedRequest<unknown>('/api/v1/scene-assets/resolve?' + params, { cache: 'no-store' }, signal), reference)
  },
})
