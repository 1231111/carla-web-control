/** Read-only scene and asset centre contract. References never grant execution authority. */
export type AssetSource = 'scenario' | 'official-scene' | 'resource' | 'actor-asset'
export type AssetVersion = string | number
export interface AssetReference { source: AssetSource; id: string; version: AssetVersion }
export interface AssetReadiness { ready: false; reason: 'catalog-only-not-execution-preflight' }
export interface AssetCatalogItem extends AssetReference {
  name: string; versions: AssetVersion[]; kind: string; status: string; updatedAt?: string
  readiness: AssetReadiness; engineVerified: false; productionAccepted: false
}
export interface AssetCatalog {
  contractVersion: 'aw-hil.scene-assets-catalog/1'; items: AssetCatalogItem[]
  offset: number; limit: number; total: number; hasMore: boolean; productionAccepted: false
}
export interface AssetResolution extends AssetReference {
  contractVersion: 'aw-hil.scene-assets-reference/1'; record: Record<string, unknown>
  readiness: AssetReadiness; engineVerified: false; productionAccepted: false
}
export interface AssetCatalogQuery { source?: AssetSource; kind?: string; id?: string; offset?: number; limit?: number }
