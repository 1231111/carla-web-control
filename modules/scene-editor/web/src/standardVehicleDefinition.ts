import { validateStandardVehicleDefinition, type StandardVehicleDefinition, type StandardVehicleSourceKind } from './assetTypes'

type PointDraft = { x: number | null; y: number | null; z: number | null }
type DimensionsDraft = { lengthM: number | null; widthM: number | null; heightM: number | null }
export interface StandardSourceDraft { kind: StandardVehicleSourceKind | ''; reference: string; sourceSha256: string }
export interface StandardAxleDraft { positionX: number | null; positionZ: number | null; trackWidth: number | null; wheelDiameter: number | null; maxSteeringRad: number | null }
export interface StandardVehicleDefinitionDraft {
  modelSha256: string; vehicleCategory: StandardVehicleDefinition['vehicleCategory'] | ''; origin: string
  translationM: PointDraft; rotationDeg: PointDraft
  boundingBox: { center: PointDraft; dimensions: DimensionsDraft }
  axles: { front: StandardAxleDraft; rear: StandardAxleDraft }
  performance: { maxSpeedMps: number | null; maxAccelerationMps2: number | null; maxDecelerationMps2: number | null }
  sources: Record<'coordinates' | 'boundingBox' | 'axles' | 'performance', StandardSourceDraft>
}
const point = (): PointDraft => ({ x: null, y: null, z: null })
const axle = (): StandardAxleDraft => ({ positionX: null, positionZ: null, trackWidth: null, wheelDiameter: null, maxSteeringRad: null })
const source = (): StandardSourceDraft => ({ kind: '', reference: '', sourceSha256: '' })
export function createStandardVehicleDraft(value?: StandardVehicleDefinition): StandardVehicleDefinitionDraft {
  if (!value) return { modelSha256: '', vehicleCategory: '', origin: '', translationM: point(), rotationDeg: point(),
    boundingBox: { center: point(), dimensions: { lengthM: null, widthM: null, heightM: null } },
    axles: { front: axle(), rear: axle() }, performance: { maxSpeedMps: null, maxAccelerationMps2: null, maxDecelerationMps2: null },
    sources: { coordinates: source(), boundingBox: source(), axles: source(), performance: source() } }
  return { modelSha256: value.modelSha256, vehicleCategory: value.vehicleCategory, origin: value.referenceFrame.origin,
    translationM: { ...value.modelToVehicle.translationM }, rotationDeg: { ...value.modelToVehicle.rotationDeg },
    boundingBox: { center: { ...value.boundingBox.center }, dimensions: { ...value.boundingBox.dimensions } },
    axles: { front: { ...value.axles.front }, rear: { ...value.axles.rear } }, performance: { ...value.performance },
    sources: Object.fromEntries(Object.entries(value.sources).map(([key, row]) => [key, { kind: row.kind, reference: row.reference, sourceSha256: row.sourceSha256 ?? '' }])) as StandardVehicleDefinitionDraft['sources'] }
}
/** Nullable UI values are never coerced to zero or copied into a save document. */
export function serializeStandardVehicleDraft(draft: StandardVehicleDefinitionDraft, modelSha256: string): StandardVehicleDefinition {
  const sources = Object.fromEntries(Object.entries(draft.sources).map(([key, row]) => [key, { kind: row.kind, reference: row.reference,
    ...(row.sourceSha256.trim() ? { sourceSha256: row.sourceSha256.trim() } : {}) }]))
  return validateStandardVehicleDefinition({ schemaVersion: 'aw-hil.standard-vehicle-definition/1', modelSha256: draft.modelSha256,
    vehicleCategory: draft.vehicleCategory, referenceFrame: { unit: 'm', handedness: 'right', forward: '+X', left: '+Y', up: '+Z', origin: draft.origin },
    modelToVehicle: { translationM: draft.translationM, rotationDeg: draft.rotationDeg, rotationOrder: 'XYZ' },
    boundingBox: draft.boundingBox, axles: draft.axles, performance: draft.performance, sources }, modelSha256)
}
export function parseStandardVehicleJson(text: string, modelSha256: string): StandardVehicleDefinition {
  if (new TextEncoder().encode(text).length > 64 * 1024) throw new Error('标准车辆定义 JSON 不能超过 64 KiB')
  let raw: unknown
  try { raw = JSON.parse(text) } catch { throw new Error('标准车辆定义不是有效 JSON') }
  return validateStandardVehicleDefinition(raw, modelSha256)
}
