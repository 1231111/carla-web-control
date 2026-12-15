const models = new Map([['tesla-model3', 'vehicle.tesla.model3'], ['nissan-patrol', 'vehicle.nissan.patrol']])
export const nativeBlueprint = (model: string) => models.get(model)
export function nativeMassSettings(model: string, kg: unknown, source: unknown) {
  const massKg = typeof kg === 'string' ? Number(kg) : kg
  const blueprintId = nativeBlueprint(model)
  if (!blueprintId || typeof massKg !== 'number' || !Number.isFinite(massKg) || massKg <= 0 || massKg > 10000
      || typeof source !== 'string' || !source.trim() || source.length > 160 || /[\x00-\x1f\x7f]/.test(source)) return null
  return { model, nativePhysics: { schemaVersion: 'aw-hil.native-mass/1', blueprintId, massKg, source } }
}
export function readMass(config: unknown) {
  if (!config || typeof config !== 'object' || !('model' in config) || typeof config.model !== 'string'
      || !('nativePhysics' in config) || Object.keys(config).length !== 2) return null
  const row = config.nativePhysics
  if (!row || typeof row !== 'object' || !('blueprintId' in row) || !('massKg' in row) || typeof row.massKg !== 'number'
      || !('schemaVersion' in row) || row.schemaVersion !== 'aw-hil.native-mass/1' || !('source' in row)
      || row.blueprintId !== nativeBlueprint(config.model) || Object.keys(row).length !== 4) return null
  return nativeMassSettings(config.model, row.massKg, row.source)?.nativePhysics ?? null
}
export interface MassReceipt {
  resourceId: string; resourceVersion: number; resourceSha256: string; blueprintId: string
  beforeMassKg: number; targetMassKg: number; readbackMassKg: number; driftDetected: boolean
  state: 'applied' | 'restored' | 'rolled-back'
  preparationFrames: { frame: number; simulationTime: number; readbackMassKg: number }[]
}
export interface MassReceipts { initialize: MassReceipt; stop?: MassReceipt }
