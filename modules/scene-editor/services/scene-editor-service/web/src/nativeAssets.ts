import { editorJsonRequest } from './editorHttp'
import type { ActorKind } from './assetTypes'
import type { SceneActor, SceneDraft, ScenePose } from './sceneDocument'

export const NATIVE_EDITOR_SOURCE = 'carla-official-editor/1'
export interface NativeAssetRef {
  assetId: string; assetVersion: 1; assetDigest: string; blueprintId: string; kind: ActorKind; name: string
  sourceKind: 'blueprint' | 'map-actor'; nativeBinding?: NonNullable<SceneActor['nativeBinding']>
}
export interface NativeAssetCatalog {
  contractVersion: 'aw-hil.native-asset-catalog/1'; sourceSha256: string; assets: NativeAssetRef[]; productionAccepted: false
  source: { schemaVersion: 'aw-hil.official-native-source/1'; serverVersion: string; worldId: string; mapName: string
    opendriveSha256: string; blueprints: Array<{ id: string }>; weather: Record<string, number>
    spawnPoints: Array<{ index: number; poseENU: ScenePose }>
    mapActors: Array<{ nativeActorId: number; blueprintId: string; poseENU: ScenePose }>; [key: string]: unknown }
}
const SHA = /^[a-f0-9]{64}$/
export function nativeCarlaFamily(version: unknown): '1.0' | '0.9.16' {
  if (typeof version === 'string' && version.startsWith('0.9.16')) return '0.9.16'
  if (typeof version === 'string' && version.startsWith('1.0')) return '1.0'
  throw new Error('原生目录拒绝：当前CARLA版本未声明支持')
}
const record = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
function need(value: unknown, message: string): asserts value { if (!value) throw new Error('原生目录拒绝：' + message) }
function pose(value: unknown): value is ScenePose { return record(value) && ['x', 'y', 'z', 'yawDeg'].every(key => typeof value[key] === 'number' && Number.isFinite(value[key])) }
export function nativeReference(actor: Pick<SceneActor, 'assetId' | 'assetVersion' | 'assetDigest'>) {
  return actor.assetVersion === 1 && typeof actor.assetDigest === 'string' && SHA.test(actor.assetDigest) && actor.assetId === 'carla-native-' + actor.assetDigest
}
export function nativeDocument(draft: Pick<SceneDraft, 'provenance'>) { return draft.provenance.source === NATIVE_EDITOR_SOURCE && SHA.test(draft.provenance.sourceSha256 ?? '') }
export function matchesNativeActor(catalog: NativeAssetCatalog, actor: SceneActor) {
  const ref = catalog.assets.find(row => row.assetId === actor.assetId)
  if (!ref || !nativeReference(actor) || ref.assetDigest !== actor.assetDigest || ref.kind !== actor.kind || ref.blueprintId !== actor.blueprintId) return false
  if (!ref.nativeBinding) return actor.nativeBinding === undefined
  return !!actor.nativeBinding && (['schemaVersion', 'nativeActorId', 'worldId', 'nativeMapName', 'opendriveSha256'] as const).every(key => ref.nativeBinding![key] === actor.nativeBinding![key])
}
export function checkedNativeCatalog(value: unknown): NativeAssetCatalog {
  need(record(value) && value.contractVersion === 'aw-hil.native-asset-catalog/1' && value.productionAccepted === false && typeof value.sourceSha256 === 'string' && SHA.test(value.sourceSha256), '合同或来源摘要无效')
  const source = value.source
  need(record(source) && source.schemaVersion === 'aw-hil.official-native-source/1' && !!nativeCarlaFamily(source.serverVersion)
    && typeof source.worldId === 'string' && /^\d+$/.test(source.worldId) && typeof source.mapName === 'string' && source.mapName.length > 0
    && typeof source.opendriveSha256 === 'string' && SHA.test(source.opendriveSha256), '缺少当前原生世界/地图')
  need(Array.isArray(source.blueprints) && source.blueprints.every(item => record(item) && typeof item.id === 'string')
    && Array.isArray(source.spawnPoints) && source.spawnPoints.every(item => record(item) && Number.isSafeInteger(item.index) && Number(item.index) >= 0 && pose(item.poseENU))
    && Array.isArray(source.mapActors) && source.mapActors.every(item => record(item) && Number.isSafeInteger(item.nativeActorId) && Number(item.nativeActorId) > 0 && typeof item.blueprintId === 'string' && pose(item.poseENU)), '蓝图库、原生出生点或地图对象无效')
  need(record(source.weather) && Object.keys(source.weather).length > 0 && Object.values(source.weather).every(item => typeof item === 'number' && Number.isFinite(item)), '原生天气未提供有限参数')
  need(Array.isArray(value.assets) && value.assets.length > 0 && value.assets.length <= 20000, '原生资产目录为空或超限')
  const ids = new Set<string>()
  for (const item of value.assets) {
    need(record(item) && typeof item.assetId === 'string' && typeof item.assetDigest === 'string' && item.assetVersion === 1
      && SHA.test(item.assetDigest) && item.assetId === 'carla-native-' + item.assetDigest && !ids.has(item.assetId)
      && typeof item.blueprintId === 'string' && typeof item.name === 'string' && ['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle'].includes(String(item.kind)), '资产内容寻址、精确版本或种类无效')
    ids.add(item.assetId)
    need(item.sourceKind === 'blueprint' || item.sourceKind === 'map-actor', '资产来源类型无效')
    if (item.sourceKind === 'blueprint') need((source.blueprints as Array<{ id: string }>).some(bp => bp.id === item.blueprintId) && item.nativeBinding === undefined, '蓝图不在当前原生目录')
    else {
      const binding = item.nativeBinding
      need(record(binding) && binding.schemaVersion === 'aw-hil.native-actor-binding/1' && item.kind === 'traffic-light'
        && binding.worldId === source.worldId && binding.nativeMapName === source.mapName && binding.opendriveSha256 === source.opendriveSha256
        && (source.mapActors as Array<{ nativeActorId: number; blueprintId: string }>).some(actor => actor.nativeActorId === binding.nativeActorId && actor.blueprintId === item.blueprintId), '地图对象未绑定同一原生世界')
    }
  }
  return value as unknown as NativeAssetCatalog
}
export async function loadNativeAssets(signal?: AbortSignal): Promise<NativeAssetCatalog> {
  const { response, envelope: value } = await editorJsonRequest('/api/v1/scene-editor/assets/native-source', { maxBytes: 8 * 1024 * 1024, timeoutMs: 15000, signal })
  need(record(value), '响应信封无效')
  if (!response.ok || value.code !== 0) throw new Error(typeof value.message === 'string' ? value.message : '当前 CARLA 原生来源不可读')
  return checkedNativeCatalog(value.data)
}
export function nativeActorPose(catalog: NativeAssetCatalog, asset: NativeAssetRef, spawnIndex: number): ScenePose {
  const value = asset.sourceKind === 'map-actor' ? catalog.source.mapActors.find(actor => actor.nativeActorId === asset.nativeBinding?.nativeActorId)?.poseENU
    : catalog.source.spawnPoints.find(point => point.index === spawnIndex)?.poseENU
  need(value, '请选择当前地图实际出生点，不能猜测原生位置')
  return { ...value }
}
