/** Authoring client for the platform's existing versioned vehicle resources. */
import { editorJsonRequest, EditorHttpFailure } from './editorHttp'
export interface DynamicsProfileRef { resourceId: string; resourceVersion: number; resourceType: 'vehicle' }
export interface NativeDynamicsConfig {
  model: string
  nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2' | 'aw-hil.native-mass/1'; blueprintId: string; targetCarlaVersion?: string; source: string; params?: Record<string, any>; massKg?: number }
}
export interface VehicleDynamicsProfile extends DynamicsProfileRef {
  name: string; config: NativeDynamicsConfig; blueprintId: string; sha256: string
}
export interface DynamicsCapability {
  key: string; labelZh: string; unit: string
  versions: Record<string, { status: 'supported' | 'unsupported' | 'needs-verification'; evidence: string }>
}
export interface VehicleDynamicsCapabilities {
  schemaVersion: 'aw-hil.dynamics-capability-matrix/1'; targetCarlaVersions: string[]
  parameters: DynamicsCapability[]; productionAccepted: false; note: string
}
export interface DynamicsDraft {
  name: string; model: string; blueprintId: string; targetCarlaVersion: string; source: string
  values: Record<string, any>; enabled: Record<string, boolean>
}
export class VehicleDynamicsFailure extends Error {
  constructor(message: string, public outcomeUnknown = false) { super(message); this.name = 'VehicleDynamicsFailure' }
}
export const wheelPositions = { FL: '左前轮', FR: '右前轮', RL: '左后轮', RR: '右后轮' } as const
export const dynamicsVectorFields = ['centerOfMassM', 'inertiaTensorScale'] as const
const base = '/api/v1/scene-editor/vehicle-dynamics', contract = 'aw-hil.vehicle-dynamics/1'
const models: Record<string, string> = { 'vehicle.tesla.model3': 'tesla-model3', 'vehicle.nissan.patrol': 'nissan-patrol' }
const id = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/, hash = /^[a-f0-9]{64}$/
const object = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v)
function requireValue(value: unknown, message: string): asserts value { if (!value) throw new VehicleDynamicsFailure(message) }
// Vue wraps form arrays/objects in proxies. Copy JSON-compatible parameter data
// recursively so both reactive drafts and plain API profiles produce plain data.
function copyParameterValue<T>(value: T): T {
  if (Array.isArray(value)) return value.map(item => copyParameterValue(item)) as T
  if (object(value)) return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, copyParameterValue(item)])) as T
  return value
}
export function validateDynamicsProfileRef(value: unknown): DynamicsProfileRef {
  requireValue(object(value) && Object.keys(value).length === 3 && value.resourceType === 'vehicle'
    && typeof value.resourceId === 'string' && id.test(value.resourceId)
    && Number.isSafeInteger(value.resourceVersion) && value.resourceVersion > 0, '动力学档案须绑定精确的车辆资源编号及版本')
  return { resourceId: value.resourceId, resourceVersion: value.resourceVersion, resourceType: 'vehicle' }
}
export function dynamicsModel(blueprintId: string) { return models[blueprintId] ?? null }
export function emptyDynamicsDraft(blueprintId: string): DynamicsDraft {
  return { name: '', model: dynamicsModel(blueprintId) ?? '', blueprintId, targetCarlaVersion: '', source: '', values: {}, enabled: {} }
}
export function dynamicsDraftFromProfile(profile: VehicleDynamicsProfile): DynamicsDraft {
  const native = profile.config.nativePhysics, result = emptyDynamicsDraft(profile.blueprintId)
  Object.assign(result, { name: profile.name, model: profile.config.model, targetCarlaVersion: native.targetCarlaVersion ?? '', source: native.source })
  const params = native.schemaVersion === 'aw-hil.native-mass/1' ? { massKg: native.massKg } : native.params!
  for (const [key, value] of Object.entries(params)) {
    if (dynamicsVectorFields.some(field => field === key)) {
      for (const [axis, number] of Object.entries(value as Record<string, unknown>)) { result.values[`${key}.${axis}`] = number; result.enabled[`${key}.${axis}`] = true }
    } else if (key === 'wheels') {
      for (const wheel of value as Record<string, unknown>[]) for (const [field, number] of Object.entries(wheel)) if (field !== 'position') {
        const path = `wheels.${wheel.position}.${field}`; result.values[path] = copyParameterValue(number); result.enabled[path] = true
      }
    } else { result.values[key] = copyParameterValue(value); result.enabled[key] = true }
  }
  return result
}
export function fieldCapability(matrix: VehicleDynamicsCapabilities | null, path: string, target: string) {
  const key = dynamicsVectorFields.find(field => path.startsWith(field + '.')) ?? path.replace(/^wheels\.(FL|FR|RL|RR)\./, 'wheels.')
  return matrix?.parameters.find(row => row.key === key)?.versions[target]
}
export function buildDynamicsConfig(draft: DynamicsDraft, matrix: VehicleDynamicsCapabilities | null): NativeDynamicsConfig {
  requireValue(matrix && matrix.schemaVersion === 'aw-hil.dynamics-capability-matrix/1', '请先读取主平台动力学能力矩阵')
  requireValue(dynamicsModel(draft.blueprintId) === draft.model && !!draft.model, '当前蓝图尚未接入原生动力学设计，请使用已支持车型')
  requireValue(matrix.targetCarlaVersions.includes(draft.targetCarlaVersion), '请选择目标 CARLA 版本')
  requireValue(!!draft.source.trim() && draft.source.length <= 160 && !/[\x00-\x1f\x7f]/.test(draft.source), '请填写可追溯的动力学参数来源，最多 160 字')
  const params: Record<string, any> = {}, wheels = new Map<string, Record<string, any>>()
  for (const [path, enabled] of Object.entries(draft.enabled)) {
    if (!enabled) continue
    const support = fieldCapability(matrix, path, draft.targetCarlaVersion)
    requireValue(support?.status === 'supported', `${path} 在目标版本中${support?.status === 'needs-verification' ? '待真机核验' : '未支持'}，请取消写入选择`)
    const value = draft.values[path]
    if (/Enabled$/.test(path) || path === 'useAutomaticGears') requireValue(typeof value === 'boolean', `${path} 请选择明确的开关值`)
    else if (path === 'torqueCurve' || path === 'steeringCurve') {
      requireValue(Array.isArray(value) && value.length >= (path === 'torqueCurve' ? 2 : 1)
        && value.every((point, index) => Array.isArray(point) && point.length === 2 && point.every(n => typeof n === 'number' && Number.isFinite(n))
          && (index === 0 || point[0] > value[index - 1][0])), `${path} 须填写有效且横坐标递增的曲线点`)
    } else if (path === 'forwardGearRatios' || path === 'reverseGearRatios') {
      requireValue(Array.isArray(value) && value.length > 0 && value.every(n => typeof n === 'number' && Number.isFinite(n)
        && (path === 'forwardGearRatios' ? n > 0 : n < 0)), `${path} 须填写有效的挡位齿比，倒挡使用负值`)
    } else requireValue(typeof value === 'number' && Number.isFinite(value), `${path} 须填写有限数值，不能留空`)
    const vector = dynamicsVectorFields.find(field => path.startsWith(field + '.'))
    if (vector) {
      const axis = path.slice(vector.length + 1); requireValue(['x', 'y', 'z'].includes(axis), '向量轴无效')
      if (vector === 'inertiaTensorScale') requireValue(typeof value === 'number' && value > 0, '惯量缩放轴须为正无量纲比例')
      ;(params[vector] ??= {})[axis] = value
    } else if (path.startsWith('wheels.')) {
      const [, position, field] = path.split('.')
      requireValue(Object.prototype.hasOwnProperty.call(wheelPositions, position!) && !!field, '车轮位置无效')
      if (!wheels.has(position!)) wheels.set(position!, { position })
      wheels.get(position!)![field!] = copyParameterValue(value)
    } else params[path] = copyParameterValue(value)
  }
  if (params.inertiaTensorScale) requireValue(['x', 'y', 'z'].every(axis => Object.prototype.hasOwnProperty.call(params.inertiaTensorScale, axis)), '惯量缩放须明确填写完整的 X、Y、Z 轴')
  if (wheels.size) params.wheels = [...wheels.values()]
  return { model: draft.model, nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: draft.blueprintId,
    targetCarlaVersion: draft.targetCarlaVersion, source: draft.source, params } }
}
function same(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a)) return Array.isArray(b) && a.length === b.length && a.every((v, i) => same(v, b[i]))
  return object(a) && object(b) && Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([key, value]) => Object.prototype.hasOwnProperty.call(b, key) && same(value, b[key]))
}
async function request(path: string, signal?: AbortSignal, init: RequestInit = {}, writing = false) {
  try {
    const { response, envelope } = await editorJsonRequest(base + path, { timeoutMs: 20_000, maxBytes: 1024 * 1024, signal, init, writing })
    const body = object(envelope) ? envelope : null
    if (!response.ok || body?.code !== 0) {
      const unknown = writing && (body?.outcomeUnknown !== false && (response.status >= 500 || response.status === 408 || response.ok))
      throw new VehicleDynamicsFailure(typeof body?.message === 'string' && body.message ? body.message : (response.status === 401 || response.status === 403 ? '请通过有权编辑车辆资源的已登录入口访问' : '动力学请求未确认'), unknown)
    }
    if (body?.contract !== contract || !object(body.data)) throw new VehicleDynamicsFailure('动力学接口契约或回执不完整', writing)
    return body.data
  } catch (error) {
    if (error instanceof VehicleDynamicsFailure) throw error
    const unknown = error instanceof EditorHttpFailure ? error.outcomeUnknown : writing
    throw new VehicleDynamicsFailure(unknown ? '动力学写入结果未知，请查询主平台后再操作，禁止自动重发' : '动力学服务未连接、已取消、超时或回执超限', unknown)
  }
}
export function validateVehicleDynamicsProfile(value: unknown): VehicleDynamicsProfile {
  requireValue(object(value), '动力学资源回执不是对象')
  const ref = validateDynamicsProfileRef({ resourceId: value.resourceId, resourceVersion: value.resourceVersion, resourceType: value.resourceType })
  requireValue(typeof value.name === 'string' && !!value.name.trim() && typeof value.blueprintId === 'string' && object(value.config)
    && object(value.config.nativePhysics) && ['aw-hil.native-dynamics/2','aw-hil.native-mass/1'].includes(value.config.nativePhysics.schemaVersion)
    && value.config.nativePhysics.blueprintId === value.blueprintId
    && (value.config.nativePhysics.schemaVersion === 'aw-hil.native-dynamics/2' ? object(value.config.nativePhysics.params)
      : typeof value.config.nativePhysics.massKg === 'number' && Number.isFinite(value.config.nativePhysics.massKg) && value.config.nativePhysics.massKg > 0)
    && typeof value.sha256 === 'string' && hash.test(value.sha256), '动力学资源身份、版本或原生档案不一致')
  return { ...ref, name: value.name, config: value.config as NativeDynamicsConfig, blueprintId: value.blueprintId, sha256: value.sha256 }
}
export async function loadVehicleDynamics(signal?: AbortSignal): Promise<VehicleDynamicsProfile[]> {
  const data = await request('', signal)
  requireValue(Array.isArray(data.profiles), '动力学列表回执不完整')
  return data.profiles.map(validateVehicleDynamicsProfile)
}
export async function readVehicleDynamics(ref: DynamicsProfileRef, signal?: AbortSignal): Promise<VehicleDynamicsProfile> {
  const valid = validateDynamicsProfileRef({ resourceId: ref.resourceId, resourceVersion: ref.resourceVersion, resourceType: ref.resourceType }), value = validateVehicleDynamicsProfile(await request(`/${encodeURIComponent(valid.resourceId)}/versions/${valid.resourceVersion}`, signal))
  requireValue(value.resourceId === valid.resourceId && value.resourceVersion === valid.resourceVersion, '动力学读回返回了其他资源或版本')
  return value
}
export async function loadVehicleDynamicsCapabilities(signal?: AbortSignal): Promise<VehicleDynamicsCapabilities> {
  const data = await request('/capabilities', signal)
  requireValue(data.schemaVersion === 'aw-hil.dynamics-capability-matrix/1' && Array.isArray(data.targetCarlaVersions)
    && data.targetCarlaVersions.length > 0 && data.targetCarlaVersions.every((v: unknown) => typeof v === 'string')
    && Array.isArray(data.parameters) && data.parameters.every((row: any) => typeof row.key === 'string' && typeof row.labelZh === 'string'
      && typeof row.unit === 'string' && object(row.versions) && data.targetCarlaVersions.every((v: string) => ['supported', 'unsupported', 'needs-verification'].includes(row.versions[v]?.status)))
    && data.productionAccepted === false, '主平台动力学能力矩阵不完整')
  return data as VehicleDynamicsCapabilities
}
export async function saveVehicleDynamics(name: string, config: NativeDynamicsConfig, previous?: VehicleDynamicsProfile, signal?: AbortSignal): Promise<VehicleDynamicsProfile> {
  requireValue(!!name.trim() && name.length <= 256, '请填写动力学档案名称，最多 256 字')
  name = name.trim()
  requireValue(config.nativePhysics.schemaVersion === 'aw-hil.native-dynamics/2' && config.nativePhysics.params && Object.keys(config.nativePhysics.params).length > 0, '请至少勾选并填写一个有来源的动力学参数')
  requireValue(!previous || !same(previous.config, config), '动力学设计未变化，无需创建新版本')
  const payload = { name, config, ...(previous ? { expectedVersion: previous.resourceVersion } : {}) }
  const saved = await request(previous ? `/${encodeURIComponent(previous.resourceId)}` : '', signal,
    { method: previous ? 'PUT' : 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload) }, true)
  try {
    requireValue(saved.storageVerified === true, '动力学写入未确认持久化')
    const target = validateVehicleDynamicsProfile(saved), readback = await readVehicleDynamics(target, signal)
    requireValue((!previous || target.resourceId === previous.resourceId && target.resourceVersion === previous.resourceVersion + 1)
      && readback.blueprintId === config.nativePhysics.blueprintId && same(readback.config, config) && readback.name === name
      && target.sha256 === readback.sha256, '动力学独立读回与提交内容不一致')
    return readback
  } catch { throw new VehicleDynamicsFailure('动力学写入后核对未完成，请查询资源及版本，禁止重复提交', true) }
}
