import { onScopeDispose, ref, shallowRef } from 'vue'
import { validateDynamicsProfileRef, type DynamicsProfileRef } from './vehicleDynamics'
import { parseEditorJson } from './editorHttp'
import { normalizeQualityReview, matchesQualitySubmission, verifyQualityDigest, type AssetQualityReview, type QualitySubmission } from './assetQuality'

export type ActorKind = 'vehicle' | 'pedestrian' | 'cyclist' | 'traffic-light' | 'obstacle' | 'road-marking'
export interface AssetDimension { lengthM: number; widthM: number; heightM: number }
export type PhysicsEffect = 'runtime' | 'read-only' | 'asset-reload' | 'unavailable'
export interface AssetPhysics { key: string; value?: number | null; unit: string; source: string; effect: PhysicsEffect; reason?: string | null }
export interface OpenScenarioAxle {
  /** OpenSCENARIO angle in radians; geometry is in metres. */
  maxSteering: number; wheelDiameter: number; trackWidth: number; positionX: number; positionZ: number
}
export interface OpenScenarioVehicle {
  source: string
  performance: { maxSpeedMps: number; maxAccelerationMps2: number; maxDecelerationMps2: number }
  frontAxle: OpenScenarioAxle; rearAxle: OpenScenarioAxle
}
export type StandardVehicleSourceKind = 'design' | 'measured' | 'manufacturer' | 'native-readback' | 'blender-report'
export interface StandardVehicleSource { kind: StandardVehicleSourceKind; reference: string; sourceSha256?: string | null }
export interface StandardVehicleDefinition {
  schemaVersion: 'aw-hil.standard-vehicle-definition/1'; modelSha256: string
  vehicleCategory: 'car' | 'van' | 'truck' | 'trailer' | 'semitrailer' | 'bus' | 'motorbike' | 'bicycle' | 'train' | 'tram'
  referenceFrame: { unit: 'm'; handedness: 'right'; forward: '+X'; left: '+Y'; up: '+Z'; origin: string }
  modelToVehicle: { translationM: { x: number; y: number; z: number }; rotationDeg: { x: number; y: number; z: number }; rotationOrder: 'XYZ' }
  boundingBox: { center: { x: number; y: number; z: number }; dimensions: AssetDimension }
  axles: { front: StandardVehicleAxle; rear: StandardVehicleAxle }
  performance: { maxSpeedMps: number; maxAccelerationMps2: number; maxDecelerationMps2: number }
  sources: { coordinates: StandardVehicleSource; boundingBox: StandardVehicleSource; axles: StandardVehicleSource; performance: StandardVehicleSource }
}
export interface StandardVehicleAxle { positionX: number; positionZ: number; trackWidth: number; wheelDiameter: number; maxSteeringRad: number }
export interface ActorAssetDocument {
  schemaVersion: 'aw-hil.actor-asset/1'; assetId: string; version: number; kind: ActorKind
  blueprintId: string | null; name: string; dimensions: AssetDimension
  collision: { shape: string; dimensions: AssetDimension; center: { x: number; y: number; z: number }; meshSha256?: string | null }
  physics: AssetPhysics[]; license: { name: string; reference: string }
  source: { fileName: string; sha256: string; origin: string; tool?: string | null; toolVersion?: string | null }
  dynamicsProfile?: DynamicsProfileRef
  openScenario?: OpenScenarioVehicle
  standardDefinition?: StandardVehicleDefinition
}
export type FrameVector = [number, number, number]
export interface AssetFrameBasis { forward: FrameVector; left: FrameVector; up: FrameVector; origin: FrameVector }
export interface AssetFrameDeclaration {
  schemaVersion: 'aw-hil.actor-frame/1'; glbSha256: string; unit: 'm'; handedness: 'right'
  glb: AssetFrameBasis; collision: AssetFrameBasis
  source: { method: 'blender-profile' | 'manual-review'; reference: string; evidenceSha256?: string | null }
  engineVerified: false; recordedBy?: string; recordedAt?: string
}
export interface ActorAssetRecord extends ActorAssetDocument {
  available: boolean; availabilityError?: string | null; status?: 'active' | 'retired'
  versionNumbers?: number[]; previewUrl?: string; originalUrl?: string
  productionBundle?: AssetProductionBundle
  frameDeclaration?: AssetFrameDeclaration
  placementReady?:boolean
  frameError?:string|null
  qualityContextSha256?: string
  qualityReview?: AssetQualityReview | null
  formalReviewReady?: boolean
}
export interface AssetProductionUpload {
  bytes: Uint8Array; sha256: string; previewSha256: string; fbxSha256: string; manifestSha256: string; profileSha256: string; sourceSha256: string
}
export interface AssetProductionBundle extends Omit<AssetProductionUpload, 'bytes'> {
  bytes: number; url: string; available: boolean; availabilityError: string | null
  contract?: 'aw-hil.modeling/1'
}
export interface AssetList { assets: ActorAssetRecord[]; total: number }
export const assetKindLabels: Record<ActorKind, string> = { vehicle: '车辆', pedestrian: '行人', cyclist: '自行车', 'traffic-light': '交通灯', obstacle: '障碍物', 'road-marking': '路面标线（含斑马线）' }
export const physicsLabels: Record<string, string> = { wheelWidthM: '轮胎宽度', corneringStiffness: '侧偏刚度', springRate: '弹簧刚度', suspensionDampingRatio: '悬架阻尼比', massKg: '质量', tireFrictionMultiplier: '轮胎摩擦倍率', maxBrakeTorqueNm: '最大制动扭矩', wheelbaseM: '轴距' }
export const effectLabels: Record<PhysicsEffect, string> = { runtime: '运行时可写', 'read-only': '只读', 'asset-reload': '更换资产生效', unavailable: '未接入' }
export const readonlyKeys = ['wheelWidthM', 'corneringStiffness', 'springRate', 'suspensionDampingRatio']
export const MAX_ASSET_BYTES = 128 * 1024 * 1024
const BASE = '/api/v1/scene-editor/assets', CONTRACT = 'aw-hil.actor-assets/1'
const shaPattern = /^[0-9a-f]{64}$/, idPattern = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/
const fields = ['schemaVersion', 'assetId', 'version', 'kind', 'blueprintId', 'name', 'dimensions', 'collision', 'physics', 'license', 'source', 'dynamicsProfile', 'openScenario', 'standardDefinition']
export class AssetFailure extends Error { constructor(message: string, public outcomeUnknown = false, public status = 0) { super(message); this.name = 'AssetFailure' } }
export function validateFrameDeclaration(value: unknown, glbSha256: string): AssetFrameDeclaration {
  function fail(condition: unknown, message: string): asserts condition { if (!condition) throw new AssetFailure(message) }
  const record = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === 'object' && !Array.isArray(v)
  fail(record(value), '资产缺少可复现的模型坐标声明')
  fail(Object.keys(value).every(k => ['schemaVersion','glbSha256','unit','handedness','glb','collision','source','engineVerified','recordedBy','recordedAt'].includes(k)), '坐标声明包含未知字段')
  fail(value.schemaVersion === 'aw-hil.actor-frame/1' && value.glbSha256 === glbSha256 && /^[0-9a-f]{64}$/.test(glbSha256), '模型坐标版本或原件摘要不符')
  fail(value.unit === 'm' && value.handedness === 'right' && value.engineVerified === false, '坐标必须为米制右手，不能宣称引擎验证通过')
  const vector = (v: unknown): FrameVector => {
    fail(Array.isArray(v) && v.length === 3 && v.every(n => typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= 1_000_000), '坐标向量必须为有限三元数值')
    return [v[0],v[1],v[2]] as FrameVector
  }
  const basis = (v: unknown): AssetFrameBasis => {
    fail(record(v) && Object.keys(v).length === 4 && ['forward','left','up','origin'].every(k => Object.prototype.hasOwnProperty.call(v,k)), '坐标基字段不完整')
    const forward=vector(v.forward),left=vector(v.left),up=vector(v.up),origin=vector(v.origin)
    const dot=(a:FrameVector,b:FrameVector)=>a.reduce((s,n,i)=>s+n*b[i],0)
    const cross:FrameVector=[up[1]*forward[2]-up[2]*forward[1],up[2]*forward[0]-up[0]*forward[2],up[0]*forward[1]-up[1]*forward[0]]
    fail([forward,left,up].every(axis=>Math.abs(dot(axis,axis)-1)<=1e-6) && Math.abs(dot(forward,up))<=1e-6 && cross.every((n,i)=>Math.abs(n-left[i])<=1e-6), '模型坐标轴不是正交右手单位基')
    return {forward,left,up,origin}
  }
  fail(record(value.source) && Object.keys(value.source).every(k=>['method','reference','evidenceSha256'].includes(k)) && ['blender-profile','manual-review'].includes(String(value.source.method)), '坐标声明缺少审核来源')
  fail(typeof value.source.reference === 'string' && value.source.reference.trim().length>0 && value.source.reference.length<=4096, '坐标审核依据为空或过长')
  const evidence=value.source.evidenceSha256
  fail(evidence===undefined || evidence===null || typeof evidence==='string' && /^[0-9a-f]{64}$/.test(evidence), '坐标证据摘要无效')
  fail(value.recordedBy===undefined || typeof value.recordedBy==='string' && value.recordedBy.trim().length>0 && value.recordedBy.length<=256, '坐标登记人无效')
  fail(value.recordedAt===undefined || typeof value.recordedAt==='string' && Number.isFinite(Date.parse(value.recordedAt)), '坐标登记时刻无效')
  return {schemaVersion:'aw-hil.actor-frame/1',glbSha256,unit:'m',handedness:'right',glb:basis(value.glb),collision:basis(value.collision),
    source:{method:value.source.method as 'blender-profile'|'manual-review',reference:value.source.reference,...(evidence!==undefined?{evidenceSha256:evidence as string|null}:{})},
    engineVerified:false,...(value.recordedBy!==undefined?{recordedBy:value.recordedBy as string}:{}),...(value.recordedAt!==undefined?{recordedAt:value.recordedAt as string}:{})}
}
const own = (v: object, key: PropertyKey) => Object.prototype.hasOwnProperty.call(v, key)
const object = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v)
const numeric = (v: unknown, min: number, max: number) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max
const text = (v: unknown, max = 256) => typeof v === 'string' && !!v.trim() && v.length <= max
function requireValue(valid: unknown, message: string): asserts valid { if (!valid) throw new AssetFailure(message) }
function exact(row: Record<string, any>, allowed: string[], where: string) { requireValue(Object.keys(row).every(k => allowed.includes(k)), `${where}含不支持的字段`) }
function dimension(v: unknown, where: string): AssetDimension {
  requireValue(object(v), `${where}缺失`); exact(v, ['lengthM', 'widthM', 'heightM'], where)
  for (const key of ['lengthM', 'widthM', 'heightM']) requireValue(numeric(v[key], Number.MIN_VALUE, 1000), `${where}的长宽高须大于零且不超过 1000 米`)
  return { lengthM: v.lengthM, widthM: v.widthM, heightM: v.heightM }
}
export function validateStandardVehicleDefinition(v: unknown, sourceSha256: string, where = '标准车辆定义'): StandardVehicleDefinition {
  requireValue(object(v), `${where}缺失`)
  exact(v, ['schemaVersion', 'modelSha256', 'vehicleCategory', 'referenceFrame', 'modelToVehicle', 'boundingBox', 'axles', 'performance', 'sources'], where)
  requireValue(v.schemaVersion === 'aw-hil.standard-vehicle-definition/1', `${where}版本不受支持`)
  requireValue(typeof v.modelSha256 === 'string' && shaPattern.test(v.modelSha256) && v.modelSha256 === sourceSha256, `${where}必须绑定当前车辆原件摘要`)
  const categories = ['car', 'van', 'truck', 'trailer', 'semitrailer', 'bus', 'motorbike', 'bicycle', 'train', 'tram']
  requireValue(categories.includes(v.vehicleCategory), `${where}车辆类别无效`)
  const frame = v.referenceFrame
  requireValue(object(frame), `${where}参考系缺失`); exact(frame, ['unit', 'handedness', 'forward', 'left', 'up', 'origin'], `${where}参考系`)
  requireValue(frame.unit === 'm' && frame.handedness === 'right' && frame.forward === '+X' && frame.left === '+Y' && frame.up === '+Z' && text(frame.origin), `${where}参考系必须明确米制右手 +X前 +Y左 +Z上及原点`)
  const transform = v.modelToVehicle
  requireValue(object(transform), `${where}模型变换缺失`); exact(transform, ['translationM', 'rotationDeg', 'rotationOrder'], `${where}模型变换`)
  requireValue(transform.rotationOrder === 'XYZ', `${where}模型变换顺序必须为 XYZ`)
  const point = (value: unknown, label: string) => { requireValue(object(value), `${label}缺失`); exact(value, ['x', 'y', 'z'], label); requireValue(['x', 'y', 'z'].every(key => numeric(value[key], -1_000_000, 1_000_000)), `${label}必须是有限米制数值`); return { x: value.x, y: value.y, z: value.z } }
  const translationM = point(transform.translationM, `${where}平移`), rotationDeg = point(transform.rotationDeg, `${where}旋转`)
  requireValue(Object.values(rotationDeg).every(v => Math.abs(v) <= 180), `${where}旋转角须在 -180 至 180 度内`)
  const bbox = v.boundingBox
  requireValue(object(bbox), `${where}包围盒缺失`); exact(bbox, ['center', 'dimensions'], `${where}包围盒`)
  const center = point(bbox.center, `${where}包围盒中心`), dimensions = dimension(bbox.dimensions, `${where}包围盒尺寸`)
  const axles = v.axles; requireValue(object(axles), `${where}轴定义缺失`); exact(axles, ['front', 'rear'], `${where}轴定义`)
  const axle = (value: unknown, label: string): StandardVehicleAxle => { requireValue(object(value), `${label}缺失`); exact(value, ['positionX', 'positionZ', 'trackWidth', 'wheelDiameter', 'maxSteeringRad'], label); for (const key of ['positionX', 'positionZ']) requireValue(numeric(value[key], -1000, 1000), `${label}.${key}须在 -1000 至 1000 米内`); requireValue(numeric(value.trackWidth, Number.MIN_VALUE, 20), `${label}.trackWidth须大于零且不超过 20 米`); requireValue(numeric(value.wheelDiameter, Number.MIN_VALUE, 10), `${label}.wheelDiameter须大于零且不超过 10 米`); requireValue(numeric(value.maxSteeringRad, 0, Math.PI), `${label}.maxSteeringRad须在 0 至 π 弧度内`); return { positionX: value.positionX, positionZ: value.positionZ, trackWidth: value.trackWidth, wheelDiameter: value.wheelDiameter, maxSteeringRad: value.maxSteeringRad } }
  const front = axle(axles.front, `${where}前轴`), rear = axle(axles.rear, `${where}后轴`); requireValue(front.positionX > rear.positionX, `${where}前轴必须位于后轴前方`)
  const performance = v.performance; requireValue(object(performance), `${where}性能上限缺失`); exact(performance, ['maxSpeedMps', 'maxAccelerationMps2', 'maxDecelerationMps2'], `${where}性能上限`)
  requireValue(numeric(performance.maxSpeedMps, Number.MIN_VALUE, 1000), `${where}.maxSpeedMps须大于零且不超过 1000 米/秒`)
  for (const key of ['maxAccelerationMps2', 'maxDecelerationMps2']) requireValue(numeric(performance[key], Number.MIN_VALUE, 100), `${where}.${key}须大于零且不超过 100 米/秒²`)
  const source = (value: unknown, label: string): StandardVehicleSource => { requireValue(object(value), `${label}来源缺失`); exact(value, ['kind', 'reference', 'sourceSha256'], label); requireValue(['design', 'measured', 'manufacturer', 'native-readback', 'blender-report'].includes(value.kind) && text(value.reference), `${label}来源无效`); if (value.sourceSha256 !== undefined && value.sourceSha256 !== null) requireValue(typeof value.sourceSha256 === 'string' && shaPattern.test(value.sourceSha256), `${label}来源摘要无效`); return { kind: value.kind, reference: value.reference, sourceSha256: value.sourceSha256 ?? null } }
  const sources = v.sources; requireValue(object(sources), `${where}来源集合缺失`); exact(sources, ['coordinates', 'boundingBox', 'axles', 'performance'], `${where}来源集合`)
  return { schemaVersion: v.schemaVersion, modelSha256: v.modelSha256, vehicleCategory: v.vehicleCategory, referenceFrame: { unit: 'm', handedness: 'right', forward: '+X', left: '+Y', up: '+Z', origin: frame.origin }, modelToVehicle: { translationM, rotationDeg, rotationOrder: 'XYZ' }, boundingBox: { center, dimensions }, axles: { front, rear }, performance: { maxSpeedMps: performance.maxSpeedMps, maxAccelerationMps2: performance.maxAccelerationMps2, maxDecelerationMps2: performance.maxDecelerationMps2 }, sources: { coordinates: source(sources.coordinates, `${where}坐标`), boundingBox: source(sources.boundingBox, `${where}包围盒`), axles: source(sources.axles, `${where}轴定义`), performance: source(sources.performance, `${where}性能`) } }
}
function openScenarioVehicle(v: unknown): OpenScenarioVehicle {
  requireValue(object(v), 'OpenSCENARIO 车辆目录必须是对象')
  exact(v, ['source', 'performance', 'frontAxle', 'rearAxle'], 'OpenSCENARIO 车辆目录')
  requireValue(text(v.source), 'OpenSCENARIO 车辆目录须填写可查来源')
  const p = v.performance
  requireValue(object(p), 'OpenSCENARIO 性能目录缺失')
  exact(p, ['maxSpeedMps', 'maxAccelerationMps2', 'maxDecelerationMps2'], 'OpenSCENARIO 性能目录')
  for (const key of ['maxSpeedMps', 'maxAccelerationMps2', 'maxDecelerationMps2']) {
    requireValue(numeric(p[key], Number.MIN_VALUE, Number.MAX_VALUE), `OpenSCENARIO performance.${key} 须为有限正数`)
  }
  function axle(value: unknown, where: string): OpenScenarioAxle {
    requireValue(object(value), `OpenSCENARIO ${where} 目录缺失`)
    exact(value, ['maxSteering', 'wheelDiameter', 'trackWidth', 'positionX', 'positionZ'], `OpenSCENARIO ${where}`)
    requireValue(numeric(value.maxSteering, 0, Math.PI / 2), `OpenSCENARIO ${where}.maxSteering 须在 0 至 π/2 弧度之间`)
    for (const key of ['wheelDiameter', 'trackWidth']) requireValue(numeric(value[key], Number.MIN_VALUE, Number.MAX_VALUE), `OpenSCENARIO ${where}.${key} 须为有限正数`)
    for (const key of ['positionX', 'positionZ']) requireValue(numeric(value[key], -Number.MAX_VALUE, Number.MAX_VALUE), `OpenSCENARIO ${where}.${key} 须为有限坐标`)
    return { maxSteering: value.maxSteering, wheelDiameter: value.wheelDiameter, trackWidth: value.trackWidth, positionX: value.positionX, positionZ: value.positionZ }
  }
  return { source: v.source, performance: { maxSpeedMps: p.maxSpeedMps, maxAccelerationMps2: p.maxAccelerationMps2, maxDecelerationMps2: p.maxDecelerationMps2 },
    frontAxle: axle(v.frontAxle, 'frontAxle'), rearAxle: axle(v.rearAxle, 'rearAxle') }
}
/** Validates metadata only. Geometry, values and licenses are never guessed. */
export function validateAssetDocument(v: unknown): ActorAssetDocument {
  requireValue(object(v), '资产文档必须是对象'); exact(v, fields, '资产文档')
  requireValue(v.schemaVersion === 'aw-hil.actor-asset/1', '资产文档版本不受支持')
  requireValue(typeof v.assetId === 'string' && idPattern.test(v.assetId), '资产编号格式无效')
  requireValue(Number.isInteger(v.version) && numeric(v.version, 1, 2 ** 31 - 1), '资产版本必须是正整数')
  requireValue(own(assetKindLabels, v.kind), '请选择资产分类')
  requireValue(text(v.name, 128) && /\p{Script=Han}/u.test(v.name), '资产名称须包含中文且不超过 128 字')
  requireValue(v.blueprintId == null || typeof v.blueprintId === 'string' && idPattern.test(v.blueprintId), '蓝图标识须为实际编号；未映射设计候选请留空')
  const dimensions = dimension(v.dimensions, '几何尺寸'), c = v.collision
  requireValue(object(c), '请填写碰撞体'); exact(c, ['shape', 'dimensions', 'center', 'meshSha256'], '碰撞体')
  requireValue(['box', 'capsule', 'convex-hull', 'mesh', 'none'].includes(c.shape), '请选择已核验的碰撞体形状')
  requireValue(c.shape !== 'none' || v.kind === 'road-marking', '仅路面标线资产可声明无碰撞体')
  requireValue(v.kind !== 'road-marking' || c.shape === 'none', '路面标线须明确声明无碰撞体，不能冒充障碍物')
  const collisionDimensions = dimension(c.dimensions, '碰撞体尺寸')
  requireValue(object(c.center), '请填写碰撞中心'); exact(c.center, ['x', 'y', 'z'], '碰撞中心')
  const center = { x: c.center.x, y: c.center.y, z: c.center.z ?? 0 }, meshHash = c.meshSha256 ?? null
  requireValue(Object.values(center).every(n => numeric(n, -1_000_000, 1_000_000)), '碰撞中心须为有限米制坐标')
  requireValue(['mesh', 'convex-hull'].includes(c.shape) ? typeof meshHash === 'string' && shaPattern.test(meshHash) : meshHash === null, '网格或凸包须绑定网格摘要，其他形状不能填网格摘要')
  requireValue(Array.isArray(v.physics) && v.physics.length <= 64, '物理参数须为不超过 64 项的列表')
  const used = new Set<string>()
  const physics: AssetPhysics[] = v.physics.map((p: unknown) => {
    requireValue(object(p), '物理参数格式无效'); exact(p, ['key', 'value', 'unit', 'source', 'effect', 'reason'], '物理参数')
    requireValue(own(physicsLabels, p.key) && !used.has(p.key), '物理参数名称无效或重复'); used.add(p.key)
    requireValue(text(p.unit) && text(p.source), `${physicsLabels[p.key]}必须填写单位和来源`)
    requireValue(own(effectLabels, p.effect), '物理参数缺少生效方式')
    const value = p.value ?? null, reason = p.reason ?? null
    requireValue(p.effect === 'unavailable' ? value === null : numeric(value, 0, 1_000_000_000), `${physicsLabels[p.key]}数值与生效方式不一致`)
    requireValue(!readonlyKeys.includes(p.key) || ['read-only', 'unavailable'].includes(p.effect), `${physicsLabels[p.key]}在 CARLA 运行时只读`)
    requireValue(p.key !== 'wheelbaseM' || p.effect !== 'runtime', '轴距不能在运行时调整')
    requireValue(!['read-only', 'unavailable'].includes(p.effect) || text(reason), `${physicsLabels[p.key]}须填写只读或未接入原因`)
    if (p.key === 'massKg' && value !== null) requireValue(numeric(value, Number.MIN_VALUE, 10000), '质量须大于零且不超过 10000 千克')
    return { key: p.key, value, unit: p.unit, source: p.source, effect: p.effect, reason }
  })
  requireValue(v.kind !== 'vehicle' || readonlyKeys.every(key => used.has(key)), '车辆必须列出四项轮胎与悬架参数的只读或未接入状态')
  requireValue(object(v.license), '许可证必填'); exact(v.license, ['name', 'reference'], '许可证')
  requireValue(text(v.license.name) && text(v.license.reference), '许可证名称与可查来源必填')
  requireValue(object(v.source), '来源必填'); exact(v.source, ['fileName', 'sha256', 'origin', 'tool', 'toolVersion'], '来源')
  requireValue(text(v.source.fileName) && text(v.source.origin), '源文件名与来源必填')
  requireValue(typeof v.source.sha256 === 'string' && shaPattern.test(v.source.sha256), '源文件摘要须为 64 位小写十六进制')
  for (const key of ['tool', 'toolVersion']) requireValue(v.source[key] === undefined || v.source[key] === null || text(v.source[key]), '制作工具和版本不能填空文字')
  const dynamicsProfile = v.dynamicsProfile === undefined ? undefined : validateDynamicsProfileRef(v.dynamicsProfile)
  requireValue(!dynamicsProfile || v.kind === 'vehicle', '只有车辆资产可以绑定动力学档案')
  const openScenario = v.openScenario === undefined || v.openScenario === null ? undefined : openScenarioVehicle(v.openScenario)
  const standardDefinition = v.standardDefinition === undefined ? undefined : validateStandardVehicleDefinition(v.standardDefinition, v.source.sha256)
  requireValue(!standardDefinition || v.kind === 'vehicle', '只有车辆资产可以绑定标准车辆定义')
  requireValue(!openScenario || v.kind === 'vehicle', '只有车辆资产可以填写 OpenSCENARIO 车辆目录')
  return { schemaVersion: v.schemaVersion, assetId: v.assetId, version: v.version, kind: v.kind, blueprintId: v.blueprintId ?? null, name: v.name, dimensions,
    collision: { shape: c.shape, dimensions: collisionDimensions, center, meshSha256: meshHash }, physics, license: { name: v.license.name, reference: v.license.reference },
    source: { fileName: v.source.fileName, sha256: v.source.sha256, origin: v.source.origin, tool: v.source.tool ?? null, toolVersion: v.source.toolVersion ?? null },
    ...(dynamicsProfile ? { dynamicsProfile } : {}), ...(openScenario ? { openScenario } : {}), ...(standardDefinition ? { standardDefinition } : {}) }
}
export function assetDocument(row: ActorAssetDocument): ActorAssetDocument { return validateAssetDocument(Object.fromEntries(fields.map(key => [key, (row as any)[key]]))) }
export function assetFilePath(v: Pick<ActorAssetDocument, 'assetId' | 'version' | 'source'>) {
  requireValue(idPattern.test(v.assetId) && Number.isInteger(v.version) && v.version > 0 && shaPattern.test(v.source.sha256), '资产版本或摘要无效')
  return `/${encodeURIComponent(v.assetId)}/versions/${v.version}/files/${v.source.sha256}`
}
export function normalizeAsset(row: unknown): ActorAssetRecord {
  requireValue(object(row), '平台资产回执无效')
  const doc = validateAssetDocument(row.config ?? Object.fromEntries(Object.entries(row).filter(([k]) => fields.includes(k))))
  const versions = row.versionNumbers
  requireValue(Array.isArray(versions) && versions.length > 0 && versions.every((n, i) => Number.isInteger(n) && n === i + 1) && versions.includes(doc.version), '平台未提供完整连续的资产版本清单')
  requireValue(row.status === 'active' || row.status === 'retired', '平台未提供资产状态')
  const path = BASE + assetFilePath(doc)
  let productionBundle: AssetProductionBundle | undefined
  if (row.productionBundle !== undefined) {
    const p = row.productionBundle
    requireValue(object(p) && ['sha256', 'previewSha256', 'fbxSha256', 'manifestSha256', 'profileSha256', 'sourceSha256'].every(k => typeof p[k] === 'string' && shaPattern.test(p[k])) && p.previewSha256 === doc.source.sha256 && Number.isInteger(p.bytes) && p.bytes > 0 && p.bytes <= 256 * 1024 * 1024 && typeof p.available === 'boolean' && (p.available ? p.availabilityError === null : text(p.availabilityError, 2048)), '平台候选包版本元数据无效')
    const url = `${BASE}/${encodeURIComponent(doc.assetId)}/versions/${doc.version}/bundles/${p.sha256}`
    requireValue(p.url === url || p.url === `${BASE}/${doc.assetId}/versions/${doc.version}/bundles/${p.sha256}`, '平台候选包地址未绑定当前资产版本')
    requireValue(p.contract === undefined || p.contract === 'aw-hil.modeling/1', '平台制作包子契约不受支持')
    productionBundle = { sha256: p.sha256, bytes: p.bytes, previewSha256: p.previewSha256, fbxSha256: p.fbxSha256, manifestSha256: p.manifestSha256, profileSha256: p.profileSha256, sourceSha256: p.sourceSha256, url, available: p.available, availabilityError: p.availabilityError,
      ...(p.contract ? { contract: p.contract } : {}) }
  }
  const frameDeclaration=row.frameDeclaration===undefined || row.frameDeclaration===null ? undefined : validateFrameDeclaration(row.frameDeclaration,doc.source.sha256)
  if(row.placementReady!==undefined)requireValue(typeof row.placementReady==='boolean'&&(!row.placementReady||frameDeclaration!==undefined&&row.available===true&&(!productionBundle||productionBundle.available)&&(row.frameError===null||row.frameError===undefined)),'平台摆放准入状态与坐标或原件不符')
  if(row.frameError!==undefined)requireValue(row.frameError===null||text(row.frameError,4096),'平台坐标错误回执无效')
  const quality: Pick<ActorAssetRecord, 'qualityReview' | 'qualityContextSha256' | 'formalReviewReady'> = {}
  if (row.qualityContextSha256 !== undefined) {
    requireValue(typeof row.qualityContextSha256 === 'string' && shaPattern.test(row.qualityContextSha256), '平台审核上下文摘要无效')
    quality.qualityContextSha256 = row.qualityContextSha256
    try { quality.qualityReview = row.qualityReview === null || row.qualityReview === undefined ? null : normalizeQualityReview(row.qualityReview, { ...doc, productionBundle }, row.qualityContextSha256) }
    catch (error) { throw new AssetFailure(error instanceof Error ? error.message : '平台审核回执无效') }
  } else requireValue(row.qualityReview === undefined || row.qualityReview === null, '审核回执缺少精确版本上下文')
  if (row.formalReviewReady !== undefined) {
    requireValue(typeof row.formalReviewReady === 'boolean' && (!row.formalReviewReady || quality.qualityReview?.decision === 'approved' && row.placementReady === true), '平台审核就绪状态不一致')
    quality.formalReviewReady = row.formalReviewReady
  }
  return { ...doc, ...quality, status: row.status, versionNumbers: [...versions].sort((a, b) => b - a), available: row.available === true && row.status === 'active', availabilityError: row.availabilityError, previewUrl: path, originalUrl: path, ...(productionBundle ? { productionBundle } : {}), ...(frameDeclaration?{frameDeclaration}:{}),...(row.placementReady!==undefined?{placementReady:row.placementReady}:{}),...(row.frameError!==undefined?{frameError:row.frameError}:{}) }
}
const combined = (signal: AbortSignal) => AbortSignal.any([signal, AbortSignal.timeout(20_000)])
async function bounded(response: Response, max: number, signal: AbortSignal) {
  const declared = response.headers.get('content-length')
  if (!(declared === null || /^\d+$/.test(declared) && Number(declared) <= max)) {
    await response.body?.cancel().catch(() => {})
    throw new AssetFailure('平台返回内容超过长度上限')
  }
  requireValue(response.body, '平台未返回内容'); const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0
  try { while (true) { signal.throwIfAborted(); const { done, value } = await reader.read(); if (done) break; size += value.length; requireValue(size <= max, '平台返回内容超过长度上限'); chunks.push(value) } }
  catch (e) { await reader.cancel().catch(() => {}); throw e } finally { reader.releaseLock() }
  if (!response.headers.get('content-encoding') || response.headers.get('content-encoding') === 'identity') {
    requireValue(declared === null || Number(declared) === size, '平台回传长度与实际字节不一致')
  }
  const out = new Uint8Array(size); let at = 0; for (const c of chunks) { out.set(c, at); at += c.length } return out
}
export async function byteSha256(bytes: Uint8Array) {
  requireValue(globalThis.crypto?.subtle, '当前连接无法核对资产摘要，请使用安全连接或本机地址')
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2, '0')).join('')
}
export function inspectGlb(bytes: Uint8Array) {
  requireValue(bytes.length >= 20 && bytes.length <= MAX_ASSET_BYTES, '资产原件须为 20 字节至 128 MiB')
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  requireValue(view.getUint32(0, true) === 0x46546c67 && view.getUint32(4, true) === 2 && view.getUint32(8, true) === bytes.length, 'GLB 文件头、版本或长度无效')
  let offset = 12, json: any, binLength = 0, binStart = 0, chunks = 0
  while (offset < bytes.length) {
    requireValue(offset + 8 <= bytes.length, 'GLB 分块头不完整'); const length = view.getUint32(offset, true), kind = view.getUint32(offset + 4, true); offset += 8
    requireValue(length % 4 === 0 && offset + length <= bytes.length, 'GLB 分块长度或对齐错误')
    if (chunks === 0) {
      requireValue(kind === 0x4e4f534a, 'GLB 首块必须是结构文档')
      try { json = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.slice(offset, offset + length))) } catch { throw new AssetFailure('GLB 结构文档无法读取') }
    } else { requireValue(chunks === 1 && kind === 0x004e4942, 'GLB 含重复或不支持的分块'); binLength = length; binStart = offset }
    chunks++; offset += length
  }
  requireValue(object(json) && object(json.asset) && json.asset.version === '2.0', 'GLB 缺少 2.0 资产声明')
  const pending = [json]; let count = 0
  while (pending.length) {
    const row = pending.pop(); requireValue(++count <= 500_000, 'GLB 结构超过处理上限')
    if (row && typeof row === 'object') { requireValue(!own(row, 'uri'), '资产包含外部文件或纹理引用，须导出自包含 GLB'); for (const v of Object.values(row)) pending.push(v) }
  }
  if (json.buffers !== undefined) requireValue(Array.isArray(json.buffers) && json.buffers.length <= 1 && json.buffers.every((b: any) => object(b) && Number.isInteger(b.byteLength) && b.byteLength >= 0 && b.byteLength <= binLength && binLength - b.byteLength < 4), 'GLB 缓冲与结构长度不一致')
  if (json.bufferViews !== undefined) requireValue(Array.isArray(json.bufferViews) && json.bufferViews.every((b: any) => object(b) && b.buffer === 0 && Number.isInteger(b.byteLength) && b.byteLength >= 0 && Number.isInteger(b.byteOffset ?? 0) && (b.byteOffset ?? 0) >= 0 && (b.byteOffset ?? 0) + b.byteLength <= (json.buffers?.[0]?.byteLength ?? 0)), 'GLB 缓冲引用越界')
  inspectTextureCoordinates(json, bytes, binStart)
  return json
}
/** The pinned GLTFLoader supports the official texture transform, using each primitive's actual UV channel. */
function inspectTextureCoordinates(doc: Record<string, any>, bytes: Uint8Array, binStart: number) {
  const integer = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0
  const list = (v: unknown) => Array.isArray(v) && v.every(k => text(k)) && new Set(v).size === v.length
  const used = doc.extensionsUsed ?? [], required = doc.extensionsRequired ?? []
  requireValue(list(used) && list(required) && required.every((key: string) => key === 'KHR_texture_transform' && used.includes(key)), 'GLB 含未支持、重复或未声明的必需扩展')
  const materials = doc.materials ?? [], textures = doc.textures ?? [], transforms = new Set<object>()
  requireValue(Array.isArray(materials) && materials.length <= 65536 && materials.every(object) && Array.isArray(textures), 'GLB 材质或纹理列表无效')
  function texture(info: unknown): number {
    requireValue(object(info) && integer(info.index) && info.index < textures.length, 'GLB 材质纹理引用无效')
    let channel = info.texCoord ?? 0
    requireValue(integer(channel), 'GLB 纹理坐标通道须为非负整数')
    if (info.extensions !== undefined) requireValue(object(info.extensions), 'GLB 纹理扩展格式无效')
    const transform = info.extensions?.KHR_texture_transform
    if (transform !== undefined) {
      requireValue(object(transform) && Object.keys(transform).every(k => ['offset', 'scale', 'rotation', 'texCoord'].includes(k)), 'GLB 纹理变换字段无效')
      for (const key of ['offset', 'scale']) if (own(transform, key)) requireValue(Array.isArray(transform[key]) && transform[key].length === 2 && transform[key].every((v: unknown) => typeof v === 'number' && Number.isFinite(v)), 'GLB 纹理偏移与缩放须为二维有限数值')
      if (own(transform, 'rotation')) requireValue(typeof transform.rotation === 'number' && Number.isFinite(transform.rotation), 'GLB 纹理旋转须为有限数值')
      if (own(transform, 'texCoord')) { requireValue(integer(transform.texCoord), 'GLB 纹理变换坐标通道无效'); channel = transform.texCoord }
      transforms.add(info.extensions)
    }
    return channel
  }
  function channels(row: unknown, result: Set<number>) {
    const pending: unknown[] = [row]
    while (pending.length) {
      const current = pending.pop(); if (!current || typeof current !== 'object') continue
      for (const [key, value] of Object.entries(current)) { if (key.endsWith('Texture')) result.add(texture(value)); pending.push(value) }
    }
  }
  const materialChannels = materials.map((row: unknown) => { const result = new Set<number>(); channels(row, result); return result })
  const pending: unknown[] = [doc]
  while (pending.length) {
    const row = pending.pop(); if (!row || typeof row !== 'object') continue
    if (own(row, 'KHR_texture_transform')) requireValue(transforms.has(row), 'GLB 纹理变换只能位于材质纹理信息的扩展内')
    for (const value of Object.values(row)) pending.push(value)
  }
  const validated = new Set<number>(); let components = 0
  const meshes = doc.meshes ?? []
  requireValue(Array.isArray(meshes) && meshes.every((mesh: unknown) => object(mesh) && Array.isArray(mesh.primitives) && mesh.primitives.every(object)), 'GLB 网格列表无效')
  for (const mesh of meshes) for (const primitive of mesh.primitives) {
    const materialIds = new Set<number>()
    if (primitive.material !== undefined) materialIds.add(primitive.material)
    const variants = primitive.extensions?.KHR_materials_variants
    if (variants !== undefined) {
      requireValue(object(variants) && Array.isArray(variants.mappings), 'GLB 材质变体映射无效')
      for (const mapping of variants.mappings) { requireValue(object(mapping), 'GLB 材质变体映射无效'); materialIds.add(mapping.material) }
    }
    for (const materialId of materialIds) {
      requireValue(integer(materialId) && materialId < materialChannels.length, 'GLB 网格材质引用无效')
      for (const channel of materialChannels[materialId]) {
        const index = primitive.attributes?.[`TEXCOORD_${channel}`], uv = doc.accessors?.[index], position = doc.accessors?.[primitive.attributes?.POSITION]
        requireValue(integer(index) && object(uv) && object(position) && integer(uv.count) && uv.count > 0 && uv.count === position.count && uv.type === 'VEC2' && (uv.componentType === 5126 ? uv.normalized === undefined || uv.normalized === false : [5121, 5123].includes(uv.componentType) && uv.normalized === true) && uv.sparse === undefined, 'GLB 实际生效纹理坐标缺失或 UV 类型、归一化、顶点数无效')
        if (validated.has(index)) continue
        validated.add(index); components += uv.count * 2; requireValue(components <= 4_194_304, 'GLB 纹理坐标解析量超过上限')
        const buffer = doc.bufferViews?.[uv.bufferView], width = uv.componentType === 5126 ? 4 : uv.componentType === 5123 ? 2 : 1, start = uv.byteOffset ?? 0, stride = buffer?.byteStride ?? width * 2
        requireValue(integer(uv.bufferView) && object(buffer) && integer(start) && start % width === 0 && ((buffer.byteOffset ?? 0) + start) % width === 0 && integer(stride) && stride >= width * 2 && stride % width === 0 && (buffer.byteStride === undefined || stride >= 4 && stride <= 252 && stride % 4 === 0) && start + (uv.count - 1) * stride + width * 2 <= buffer.byteLength, 'GLB 纹理坐标缓冲边界或步长无效')
        if (uv.componentType === 5126) {
          const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), absolute = binStart + (buffer.byteOffset ?? 0) + start
          for (let vertex = 0; vertex < uv.count; vertex++) requireValue(Number.isFinite(view.getFloat32(absolute + vertex * stride, true)) && Number.isFinite(view.getFloat32(absolute + vertex * stride + 4, true)), 'GLB 纹理坐标包含非有限数值')
        }
      }
    }
  }
}
export async function readAssetFile(file: File) {
  requireValue(file.name.toLowerCase().endsWith('.glb') && file.size >= 20 && file.size <= MAX_ASSET_BYTES, '请选择非空且不超过 128 MiB 的 GLB 原件')
  const bytes = new Uint8Array(await file.arrayBuffer()); inspectGlb(bytes); return { bytes, sha256: await byteSha256(bytes) }
}
export const readAssetFileForTest = readAssetFile
async function request(path: string, signal: AbortSignal, init: RequestInit = {}, writing = false) {
  let response: Response
  try { response = await fetch(BASE + path, { ...init, credentials: 'same-origin', redirect: 'error', signal: combined(signal) }) }
  catch { throw new AssetFailure(writing ? '写入结果未知，请按编号与摘要查询主平台，禁止自动重发' : '资产服务不可达或请求超时', writing) }
  let body: any
  try { body = parseEditorJson(new TextDecoder('utf-8', { fatal: true }).decode(await bounded(response, 4 * 1024 * 1024, signal))) }
  catch { throw new AssetFailure(writing ? '写入回执不完整，结果未知，禁止自动重发' : '平台资产回执无法读取', writing) }
  if (!response.ok || body?.code !== 0) {
    const unknown = writing && !(response.status >= 400 && response.status < 500 && body?.contract === CONTRACT && body?.code === response.status && body?.outcomeUnknown === false)
    const message = response.status === 401 ? '未接入有效的主平台身份，无法操作资产' : response.status === 410 ? '资产原件已缺失，不能使用' : typeof body?.message === 'string' ? body.message : `资产服务拒绝请求（${response.status}）`
    throw new AssetFailure(unknown ? `${message}。写入结果未知，禁止自动重发` : message, unknown, response.status)
  }
  if (body.contract !== CONTRACT || !object(body.data)) throw new AssetFailure(writing ? '资产回执版本或数据无效，写入结果未知，禁止自动重发' : '平台资产回执契约版本或数据无效', writing)
  return body.data
}
export async function assetRequest<T>(path: string, signal: AbortSignal): Promise<T> { return request(path, signal) as Promise<T> }
export async function getAssetVersion(id: string, version: number | undefined, signal: AbortSignal) {
  requireValue(idPattern.test(id), '资产编号无效')
  const row = normalizeAsset(await request(`/${encodeURIComponent(id)}${version === undefined ? '' : `?version=${version}`}`, signal))
  if (row.qualityReview) await verifyQualityDigest(row.qualityReview)
  requireValue(row.assetId === id && (version === undefined || row.version === version), '平台返回了错误的资产或版本'); return row
}
export async function submitAssetQualityReview(asset: ActorAssetRecord, target: QualitySubmission, signal: AbortSignal) {
  requireValue(asset.qualityContextSha256 === target.expectedContextSha256, '审核目标上下文已变化，请重新读取')
  const path = `/${encodeURIComponent(asset.assetId)}/versions/${asset.version}/quality-review`
  let accepted = false
  try {
    const response = await request(path, signal, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(target) }, true)
    accepted = true
    const written = normalizeAsset(response)
    const back = await getAssetVersion(asset.assetId, asset.version, signal)
    requireValue(written.assetId === asset.assetId && written.version === asset.version && back.qualityReview && written.qualityReview && matchesQualitySubmission(back.qualityReview, target) && back.qualityReview.sha256 === written.qualityReview.sha256, '人工审核写后精确版本读回不符')
    await verifyQualityDigest(back.qualityReview)
    return back
  } catch (error) {
    if (error instanceof AssetFailure && !accepted) throw error
    throw new AssetFailure(error instanceof Error ? error.message : '审核写入尚未确认', true)
  }
}
async function fileBytes(path: string, digest: string, signal: AbortSignal) {
  let response: Response
  try { response = await fetch(BASE + path, { credentials: 'same-origin', redirect: 'error', signal: combined(signal) }) } catch { throw new AssetFailure('资产原件读取超时或中断') }
  if (!response.ok) throw new AssetFailure(response.status === 410 ? '资产原件已缺失，不能使用' : response.status === 409 ? '资产原件摘要不一致，已锁定' : `资产原件读取失败（${response.status}）`)
  requireValue(response.headers.get('content-type')?.split(';')[0].trim() === 'model/gltf-binary', '资产原件类型不符合 GLB 契约')
  requireValue(response.headers.get('etag') === `"${digest}"`, '资产原件回执未绑定当前摘要')
  const bytes = await bounded(response, MAX_ASSET_BYTES, signal)
  requireValue(await byteSha256(bytes) === digest, '资产原件摘要不一致，已锁定预览'); inspectGlb(bytes); return bytes
}
export async function loadAssetBytes(asset: ActorAssetRecord, signal: AbortSignal) {
  requireValue(asset.available === true && asset.status === 'active', '资产原件未经核验或已退役，不能预览')
  return fileBytes(assetFilePath(asset), asset.source.sha256, signal)
}
async function bundleBytes(path: string, digest: string, signal: AbortSignal) {
  let response: Response
  try { response = await fetch(path.startsWith(BASE) ? path : BASE + path, { credentials: 'same-origin', redirect: 'error', signal: combined(signal) }) } catch { throw new AssetFailure('候选包读取超时或中断') }
  requireValue(response.ok, response.status === 410 ? '该版本制作包已缺失，不能下载' : response.status === 409 ? '制作包摘要或版本绑定不一致，已阻止下载' : `制作包读取失败（${response.status}）`)
  requireValue(response.headers.get('content-type')?.split(';')[0].trim() === 'application/zip' && response.headers.get('etag') === `"${digest}"` && response.headers.get('x-asset-sha256') === digest, '候选包类型或摘要回执无效')
  const bytes = await bounded(response, 256 * 1024 * 1024, signal)
  requireValue(await byteSha256(bytes) === digest, '候选包独立读回摘要不一致'); return bytes
}
export async function loadProductionBundle(asset: ActorAssetRecord, signal: AbortSignal) {
  requireValue(asset.productionBundle?.available === true, '候选包缺失或未经核验')
  requireValue(idPattern.test(asset.assetId) && Number.isInteger(asset.version) && asset.version > 0 && shaPattern.test(asset.productionBundle.sha256), '制作包资产编号、版本或摘要无效')
  const path = `${BASE}/${encodeURIComponent(asset.assetId)}/versions/${asset.version}/bundles/${asset.productionBundle.sha256}`
  const bytes = await bundleBytes(path, asset.productionBundle.sha256, signal)
  requireValue(bytes.length === asset.productionBundle.bytes, '候选包独立读回长度不一致'); return bytes
}
function same(a: any, b: any): boolean {
  if (a === b) return true
  if (!object(a) || !object(b)) return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((v, i) => same(v, b[i]))
  return Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) => own(b, k) && same(v, b[k]))
}
export async function saveAssetDocument(value: unknown, file: File | null, expectedVersion: number | undefined, signal: AbortSignal, bundle?: AssetProductionUpload, frame?: AssetFrameDeclaration) {
  const document = validateAssetDocument(value)
  const submittedFrame=frame===undefined?undefined:validateFrameDeclaration(frame,document.source.sha256)
  if(submittedFrame&&(submittedFrame.recordedBy!==undefined||submittedFrame.recordedAt!==undefined))throw new AssetFailure('坐标审核人和时刻由主平台记录，不能客户端伪报')
  requireValue(expectedVersion === undefined ? document.version === 1 : document.version === expectedVersion + 1, '新资产从第一版开始，新版本须递增一版')
  let committed = false
  try {
    let expectedBundle: AssetProductionBundle | AssetProductionUpload | undefined = bundle
    if (file) {
      const inspected = await readAssetFile(file)
      requireValue(inspected.sha256 === document.source.sha256 && file.name === document.source.fileName, '所选原件与文档的文件名或摘要不一致')
      const uploaded = await request('/files', signal, { method: 'POST', headers: { 'content-type': 'model/gltf-binary', 'X-Asset-Sha256': inspected.sha256 }, body: inspected.bytes }, true)
      committed = true; requireValue(uploaded.storageVerified === true && uploaded.sha256 === inspected.sha256 && uploaded.bytes === inspected.bytes.length, '平台原件写入回执不一致')
      const original = await fileBytes(`/files/${inspected.sha256}`, inspected.sha256, signal)
      requireValue(original.length === inspected.bytes.length && original.every((b, i) => b === inspected.bytes[i]), '主平台原件读回字节不一致')
    } else {
      requireValue(expectedVersion !== undefined, '请先选择实际 GLB 原件，禁止仅凭摘要登记新资产')
      const previous = await getAssetVersion(document.assetId, expectedVersion, signal)
      requireValue(previous.source.sha256 === document.source.sha256 && previous.source.fileName === document.source.fileName, '更换来源原件必须重新上传并核验'); await loadAssetBytes(previous, signal)
      if (!bundle && previous.productionBundle) { await loadProductionBundle(previous, signal); expectedBundle = previous.productionBundle }
    }
    if (bundle) {
      requireValue(bundle.bytes.length > 0 && bundle.bytes.length <= 256 * 1024 * 1024 && ['sha256', 'previewSha256', 'fbxSha256', 'manifestSha256', 'profileSha256', 'sourceSha256'].every(k => shaPattern.test(bundle[k as keyof AssetProductionUpload] as string)) && bundle.previewSha256 === document.source.sha256 && await byteSha256(bundle.bytes) === bundle.sha256, '制作候选包与登记原件不一致')
      const uploaded = await request('/bundles', signal, { method: 'POST', headers: { 'content-type': 'application/zip', 'X-Asset-Sha256': bundle.sha256 }, body: bundle.bytes }, true)
      committed = true; requireValue(uploaded.storageVerified === true && uploaded.sha256 === bundle.sha256 && uploaded.bytes === bundle.bytes.length, '候选包写入回执不一致')
      const original = await bundleBytes(`/bundles/${bundle.sha256}`, bundle.sha256, signal)
      requireValue(original.length === bundle.bytes.length && original.every((b, i) => b === bundle.bytes[i]), '候选包独立读回字节不一致')
    }
    const result = await request(expectedVersion === undefined ? '' : `/${encodeURIComponent(document.assetId)}`, signal, { method: expectedVersion === undefined ? 'POST' : 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ asset: document, ...(expectedVersion === undefined ? {} : { expectedVersion }), ...(bundle ? { bundleSha256: bundle.sha256 } : {}),...(submittedFrame?{frameDeclaration:submittedFrame}:{}) }) }, true)
    committed = true; requireValue(result.storageVerified === true, '平台未确认资产登记持久化')
    const back = await getAssetVersion(document.assetId, document.version, signal)
    requireValue(same(document, assetDocument(back)), '登记文档与主平台独立读回不一致'); await loadAssetBytes(back, signal)
    if(submittedFrame){
      const returned=back.frameDeclaration?Object.fromEntries(Object.entries(back.frameDeclaration).filter(([key])=>key!=='recordedBy'&&key!=='recordedAt')):undefined
      requireValue(same(returned,submittedFrame),'坐标声明与主平台精确版本独立读回不一致')
    }
    if (expectedBundle) {
      const p = back.productionBundle
      requireValue(p && p.available && ['sha256', 'previewSha256', 'fbxSha256', 'manifestSha256', 'profileSha256', 'sourceSha256'].every(k => p[k as keyof AssetProductionBundle] === expectedBundle[k as keyof typeof expectedBundle]) && p.bytes === (expectedBundle.bytes instanceof Uint8Array ? expectedBundle.bytes.length : expectedBundle.bytes), '登记版本未绑定完整制作候选包')
      const original = await loadProductionBundle(back, signal)
      if (bundle) requireValue(original.length === bundle.bytes.length && original.every((b, i) => b === bundle.bytes[i]), '版本候选包独立读回字节不一致')
    } else if (back.productionBundle) { requireValue(expectedVersion !== undefined, '新登记版本返回了未提交的候选包'); await loadProductionBundle(back, signal) }
    return back
  } catch (e) {
    if (e instanceof AssetFailure && e.status >= 400 && !e.outcomeUnknown) throw e
    if (committed) throw new AssetFailure('写入后核对未完成，结果未知。请按资产编号、版本与摘要查询主平台，禁止自动重发', true)
    throw e
  }
}
export async function retireAsset(asset: ActorAssetRecord, signal: AbortSignal) {
  const result = await request(`/${encodeURIComponent(asset.assetId)}?expectedVersion=${asset.version}`, signal, { method: 'DELETE' }, true)
  try {
    requireValue(result.retired === asset.assetId && result.version === asset.version, '退役回执与目标版本不一致')
    const back = await getAssetVersion(asset.assetId, undefined, signal)
    requireValue(back.status === 'retired' && back.version === asset.version && same(assetDocument(asset), assetDocument(back)), '退役后读回状态或文档不一致'); return back
  } catch { throw new AssetFailure('退役结果尚未核实，请查询主平台，禁止自动重发', true) }
}
export function useActorAssets() {
  const assets = shallowRef<ActorAssetRecord[]>([]), loading = ref(false), error = ref(''), status = ref('未读取资产库')
  let controller: AbortController | undefined, revision = 0, disposed = false
  async function load(kind?: ActorKind | '') {
    controller?.abort(); controller = new AbortController(); const signal = controller.signal, current = ++revision
    loading.value = true; assets.value = []; error.value = ''; status.value = '正在读取主平台资产库…'
    try {
      const result = await assetRequest<AssetList>(kind ? `?kind=${encodeURIComponent(kind)}` : '', signal)
      if (signal.aborted || disposed || current !== revision) return
      requireValue(Array.isArray(result.assets) && Number.isInteger(result.total) && result.total >= result.assets.length, '平台资产列表回执无效')
      const rows = result.assets.map(normalizeAsset); requireValue(new Set(rows.map(r => r.assetId)).size === rows.length, '平台资产列表包含重复编号')
      assets.value = rows; status.value = rows.length ? `已读取 ${rows.length} 个资产` : '主平台资产库为空，未创建演示资产'
    } catch (e) { if (!signal.aborted && !disposed && current === revision) { error.value = e instanceof Error ? e.message : '资产库读取失败'; status.value = '资产库未就绪' } }
    finally { if (current === revision && !disposed) loading.value = false }
  }
  onScopeDispose(() => { disposed = true; controller?.abort() }); return { assets, loading, error, status, load }
}
