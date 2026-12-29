import { editorJsonRequest, EditorHttpFailure, parseEditorJson } from './editorHttp'
import type { VehicleDynamicsProfile } from './vehicleDynamics'

const BASE = '/api/v1/scene-editor/modeling'
export type ModelType = 'person' | 'vehicle' | 'traffic-light' | 'building' | 'obstacle'
export type ModelRoute = 'blender' | 'parametric' | 'ai'
export type AiProvider = 'local-agent' | 'meshy' | 'tripo'
export interface AiSpec { prompt: string; provider: AiProvider }
/** Backend plan step; field spellings tolerated so every step is shown, none dropped. */
export interface AiPlanStep {
  step?: number | string; index?: number; id?: string
  title?: string; name?: string; action?: string; op?: string; args?: unknown
  detail?: string; description?: string; status?: string
  [key: string]: unknown
}
/** Provenance of a generated model as returned by the backend; shown verbatim. */
export interface SourceInfo {
  provider?: string; prompt?: string; route?: string
  modelSha256?: string; sha256?: string; sourceSha256?: string
  generatedAt?: string; detail?: string
  [key: string]: unknown
}
export interface AiProviderState { configured?: boolean; available?: boolean; label?: string; envVar?: string; detail?: string }
export interface ParamSpec { label: string; unit: string; min: number; max: number; default: number; step: number }
export interface TypeSpec { label: string; params: Record<string, ParamSpec>; color: boolean; animation: boolean }
export type DynamicsStatus = 'supported' | 'unsupported' | 'needs-verification'
export interface DynamicsFieldSpec {
  key: string; labelZh: string; unit: string; group: string
  kind: 'number' | 'switch' | 'curve' | 'ratios' | 'vector' | 'enum'; max: number | null
  options?: { value: number; labelZh: string }[]; detail?: string
  perWheel?: boolean; versions: Record<string, DynamicsStatus>
}
export interface DynamicsReadonlyField { key: string; labelZh: string; unit: string; group: string; status: string; detail: string }
export interface DynamicsReferenceProfile {
  resourceId: string; resourceVersion: number; resourceType: 'vehicle'; blueprintId: string; sha256: string
}
export interface VehicleDynamicsConfig {
  targetCarlaVersion: string; source: string; params: Record<string, any>
  referenceProfile: DynamicsReferenceProfile | null
}
export interface ModelingDynamicsSpecs {
  schemaVersion: string; paramsSchemaVersion: string; targetCarlaVersions: string[]
  fields: DynamicsFieldSpec[]; wheelPositions: { key: string; labelZh: string }[]
  readonlyFields: DynamicsReadonlyField[]; effectiveness: string; note: string; productionAccepted: false
}
export interface ModelingSpecs {
  types: Record<ModelType, TypeSpec>; dynamics: ModelingDynamicsSpecs
  blender: { available: boolean; version: string | null; detail?: string }
  carlaImport: { status: string; detail: string }
  aiProviders?: Partial<Record<AiProvider, AiProviderState>>
  ai?: { providers?: Partial<Record<AiProvider, AiProviderState>> }
}
export interface ValidationCheck { name: string; passed: boolean; detail: string }
export interface ModelingJob {
  jobId: string; draftId: string; inputRevision: number; inputSourceSha256?: string | null; inputSha256: string
  status: 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED'; detail?: string; error?: string
}
export interface ModelingGenerated {
  jobId: string; inputRevision: number; modelSha256: string; modelBytes: number
  packageSha256: string; packageBytes?: number; deliverySha256: string; sourceSha256: string
}
export interface ModelingOperation {
  status: string; action: string; draftId?: string | null; result?: unknown; detail?: string
}
/** Platform publication receipt. It identifies an immutable asset version, never the latest version. */
export interface ModelingAssetRef {
  assetId: string; version: number; assetVersion: number; resourceId: string
  sourceSha256: string; packageSha256: string; assetSha256: string; platformStored: true
  blueprintId: string | null; engineVerified: boolean; productionAccepted: false; formalReady: boolean
}
export interface ModelDraft {
  id: string; modelId: string; name: string; type: ModelType; typeLabel: string
  route: ModelRoute; status: string; revision: number
  params: Record<string, number | string>; dynamics: VehicleDynamicsConfig | null; author: string
  createdAt: string; updatedAt: string
  validation: { passed: boolean; checks: ValidationCheck[]; report?: { dimensions?: number[]; measuredGeometry?: Record<string, number> } } | null
  review: { decision: string; reviewer: string; note: string } | null
  publishedVersion: number | null; importStatus: string
  engineVerified: boolean; productionAccepted: boolean
  hasSourceBlend: boolean; sourceBlendBytes: number
  blenderStartMode?: string; referenceGuideUsed?: boolean
  aiSpec?: AiSpec | null; aiPlan?: AiPlanStep[] | null; sourceInfo?: SourceInfo | null
  modelSha256?: string | null; sourceSha256?: string | null
  job?: ModelingJob | null; generated?: ModelingGenerated | null
  assetRef?: ModelingAssetRef | null
  sourceDeclaration?: ModelingSourceDeclaration
}
export interface ModelingSourceDeclaration {
  mode: 'self-authored' | 'external'
  author?: string; origin?: string; licenseName?: string; licenseReference?: string; changes?: string; licenseConfirmed?: boolean
}

export const STATUS_LABELS: Record<string, string> = {
  draft: '草稿', editing: '编辑中', submitted: '已提交', validating: '校验中',
  validation_failed: '校验失败', ready_for_review: '待签核', approved: '已签核',
  rejected: '已驳回', published: '已发布', importing: '导入中',
  engine_verified: '引擎已验证', import_failed: '导入失败',
}

export async function modelingRequest<T>(path: string, init?: RequestInit, writing = false): Promise<T> {
  const { response, envelope } = await editorJsonRequest(BASE + path, {
    timeoutMs: writing ? 320_000 : 30_000, maxBytes: 4 * 1024 * 1024, writing,
    signal: init?.signal ?? undefined,
    init: { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } },
  })
  const body = envelope as { code?: number; message?: string; data?: T; outcomeUnknown?: boolean }
  const accepted = response.status === 202 && body.code === 202
  if (!response.ok || body.code !== 0 && !accepted) throw new EditorHttpFailure(body.message || `请求失败 ${response.status}`, writing && body.outcomeUnknown !== false)
  if (body.data === undefined || body.data === null) throw new EditorHttpFailure('建模服务回执缺少 data', writing)
  return body.data as T
}
const call = modelingRequest

export function createDraftPayload(name: string, type: ModelType, route: ModelRoute,
    params: Record<string, unknown>, dynamics?: VehicleDynamicsConfig | null, aiSpec?: AiSpec | null, sourceDeclaration?: ModelingSourceDeclaration) {
  return { name, type, route, params, dynamics, ...(route === 'ai' ? { aiSpec: aiSpec ?? null } : {}), ...(sourceDeclaration ? { sourceDeclaration } : {}) }
}
export function updateDraftPayload(name: string, params: Record<string, unknown>, expectedRevision: number,
    dynamics?: VehicleDynamicsConfig | null, aiSpec?: AiSpec | null, sourceDeclaration?: ModelingSourceDeclaration) {
  return { name, params, expectedRevision, dynamics, ...(aiSpec !== undefined ? { aiSpec } : {}), ...(sourceDeclaration ? { sourceDeclaration } : {}) }
}

export interface ModelGlb { bytes: ArrayBuffer; sha256: string | null; computedSha256: string | null; byteLength: number }
export function modelGlbPath(id: string, jobId?: string): string {
  return `${BASE}/drafts/${encodeURIComponent(id)}/model.glb${jobId ? `?jobId=${encodeURIComponent(jobId)}` : ''}`
}
export function isGlbMagic(bytes: ArrayBuffer | Uint8Array): boolean {
  const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
  return view.length >= 12 && view[0] === 0x67 && view[1] === 0x6c && view[2] === 0x54 && view[3] === 0x46
}
async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error('当前环境无法核验 SHA-256，请通过 HTTPS 或本机安全入口访问')
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('')
}
/** Fetch the backend-returned GLB. Any failure throws; callers must not fake a preview. */
export async function fetchModelBinary(path: string, expected: { sha256?: string; bytes?: number }, signal?: AbortSignal, maxBytes = 256 * 1024 * 1024) {
  const controller = new AbortController()
  const abort = () => controller.abort(signal?.reason)
  if (signal?.aborted) abort(); else signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(() => controller.abort(new DOMException('产物下载超过总时限', 'TimeoutError')), 120_000)
  try {
    const response = await fetch(path,
      { credentials: 'same-origin', redirect: 'error', signal: controller.signal })
    const declared = response.headers.get('content-length')
    if (declared !== null && (!/^\d+$/.test(declared) || Number(declared) > maxBytes)) { void response.body?.cancel(); throw new Error('回传产物长度无效或超过上限') }
    const reader = response.body?.getReader()
    if (!reader) throw new Error('回传产物没有正文')
    const chunks: Uint8Array[] = []; let length = 0, complete = false
    const cancel = () => { void reader.cancel().catch(() => undefined) }
    controller.signal.addEventListener('abort', cancel, { once: true })
    try {
      while (true) {
        controller.signal.throwIfAborted()
        const part = await reader.read(); controller.signal.throwIfAborted()
        if (part.done) { complete = true; break }
        length += part.value.byteLength
        if (length > (response.ok ? maxBytes : 8192)) throw new Error('回传产物超过长度上限')
        chunks.push(part.value)
      }
    } finally { if (!complete) cancel(); controller.signal.removeEventListener('abort', cancel); reader.releaseLock() }
    const data = new Uint8Array(length); let offset = 0
    for (const chunk of chunks) { data.set(chunk, offset); offset += chunk.byteLength }
    const bytes = data.buffer
    if (!response.ok) {
      let detail = ''
      try { detail = (parseEditorJson(new TextDecoder().decode(data)) as {message?: string}).message ?? '' } catch { /* bounded error */ }
      throw new Error(`后端回传 GLB 下载失败 HTTP ${response.status}${detail ? `：${detail}` : ''}`)
    }
    if (declared !== null && Number(declared) !== length || expected.bytes !== undefined && expected.bytes !== length) throw new Error('回传产物字节数与冻结版本不一致')
    const computedSha256 = await sha256Hex(bytes)
    if (expected.sha256 && computedSha256 !== expected.sha256) throw new Error('回传产物哈希不一致，拒绝使用')
    return { bytes, response, computedSha256 }
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort) }
}
/** Strict generated identity is mandatory in the workbench; optional for legacy read-only callers. */
export async function fetchModelGlb(id: string, generated?: ModelingGenerated, signal?: AbortSignal): Promise<ModelGlb> {
    const { bytes, response, computedSha256 } = await fetchModelBinary(modelGlbPath(id, generated?.jobId),
      { sha256: generated?.modelSha256, bytes: generated?.modelBytes }, signal)
    if (!isGlbMagic(bytes)) throw new Error('后端回传内容不是 GLB（缺少 glTF 文件头），拒绝预览')
    const sha256 = response.headers.get('x-model-sha256')?.trim().toLowerCase() || null
    if (generated && !['model/gltf-binary', 'application/octet-stream'].includes(response.headers.get('content-type')?.split(';')[0] ?? '')) throw new Error('GLB 回执类型无效')
    if (generated && (response.headers.get('x-model-job') !== generated.jobId || sha256 !== generated.modelSha256)) throw new Error('GLB 响应身份与冻结作业不一致')
    if (sha256 && sha256 !== computedSha256) {
      throw new Error(`回传 GLB 哈希不一致：响应头 X-Model-Sha256=${sha256}，本地复算=${computedSha256}，拒绝预览`)
    }
    return { bytes, sha256, computedSha256, byteLength: bytes.byteLength }
}

const writeInit = (method: string, body: unknown, key: string): RequestInit => ({ method, body: JSON.stringify(body), headers: { 'Idempotency-Key': key } })

export const modelingApi = {
  specs: () => call<ModelingSpecs>('/specs'),
  drafts: () => call<{ drafts: ModelDraft[] }>('/drafts'),
  draft: (id: string, signal?: AbortSignal) => call<ModelDraft>(`/drafts/${encodeURIComponent(id)}`, { signal }),
  operation: (key: string) => call<ModelingOperation>(`/operations/${encodeURIComponent(key)}`),
  job: (jobId: string, signal?: AbortSignal) => call<ModelingJob>(`/jobs/${encodeURIComponent(jobId)}`, { signal }),
  create: (name: string, type: ModelType, route: ModelRoute, params: Record<string, unknown>,
      dynamics?: VehicleDynamicsConfig | null, aiSpec?: AiSpec | null, key: string = crypto.randomUUID(), sourceDeclaration?: ModelingSourceDeclaration) =>
    call<ModelDraft>('/drafts', writeInit('POST', createDraftPayload(name, type, route, params, dynamics, aiSpec, sourceDeclaration), key), true),
  update: (id: string, name: string, params: Record<string, unknown>, expectedRevision: number,
      dynamics?: VehicleDynamicsConfig | null, aiSpec?: AiSpec | null, key: string = crypto.randomUUID(), sourceDeclaration?: ModelingSourceDeclaration) =>
    call<ModelDraft>(`/drafts/${encodeURIComponent(id)}`, writeInit('PUT', updateDraftPayload(name, params, expectedRevision, dynamics, aiSpec, sourceDeclaration), key), true),
  modelGlb: fetchModelGlb,
  duplicate: (id: string, expectedRevision: number, key: string) => call<ModelDraft>(`/drafts/${encodeURIComponent(id)}/duplicate`, writeInit('POST', { expectedRevision }, key), true),
  blenderSession: (id: string, referenceGuide = false, expectedRevision?: number, key: string = crypto.randomUUID()) =>
    call<{ pid: number; blendPath: string; blenderVersion: string; detail: string;
           createdBlank: boolean; startMode: string; referenceGuideAdded: boolean }>(
      `/drafts/${id}/blender-session`,
      writeInit('POST', { ...blenderSessionPayload(referenceGuide), expectedRevision }, key), true),
  submit: (id: string, expectedRevision: number, key: string, sourceSha256?: string | null) => call<ModelDraft>(`/drafts/${encodeURIComponent(id)}/submit`,
    writeInit('POST', { expectedRevision, ...(sourceSha256 ? { sourceSha256 } : {}) }, key), true),
  cancelJob: (jobId: string, key: string) => call<ModelingJob>(`/jobs/${encodeURIComponent(jobId)}/cancel`, writeInit('POST', {}, key), true),
  review: (id: string, decision: 'approved' | 'rejected', note: string, expectedRevision: number, key: string, deliverySha256: string) =>
    call<ModelDraft>(`/drafts/${encodeURIComponent(id)}/review`, writeInit('POST', { decision, note, expectedRevision, deliverySha256 }, key), true),
  publish: (id: string, expectedRevision: number, key: string) => call<ModelDraft>(`/drafts/${encodeURIComponent(id)}/publish`, writeInit('POST', { expectedRevision }, key), true),
  package: (id: string, generated: ModelingGenerated, signal?: AbortSignal) => fetchModelBinary(
    `${BASE}/drafts/${encodeURIComponent(id)}/package?jobId=${encodeURIComponent(generated.jobId)}`, { sha256: generated.packageSha256, bytes: generated.packageBytes }, signal, 512 * 1024 * 1024),
  importCarla: (modelId: string, version: number) =>
    call<unknown>(`/published/${modelId}/v${version}/import-carla`, { method: 'POST', body: '{}' }, true),
}

export function blenderSessionPayload(referenceGuide = false): { referenceGuide: boolean } {
  return { referenceGuide }
}
export const BLENDER_START_COPY = {
  route: 'Blender 纯空白从0建模（无模板）',
  open: '打开 Blender 纯空白建模',
  reference: '添加辅助参考（可选，非从0）',
} as const
export const AI_ROUTE_LABEL = 'AI 建模（文字规格 + 结构化参数）'
export function routeLabel(route: ModelRoute | string): string {
  return route === 'blender' ? 'Blender' : route === 'ai' ? 'AI 建模' : '参数化'
}
export const AI_PROVIDERS: { value: AiProvider; label: string }[] = [
  { value: 'local-agent', label: '本地智能体（本机生成）' },
  { value: 'meshy', label: 'Meshy（云端）' },
  { value: 'tripo', label: 'Tripo（云端）' },
]
export function aiProviderLabel(provider: string | undefined): string {
  return AI_PROVIDERS.find(item => item.value === provider)?.label ?? provider ?? '未标注'
}
/** Honest provider state: local agent is local generation; cloud providers need backend config. */
function aiProviderState(provider: AiProvider, specs?: ModelingSpecs | null): AiProviderState | undefined {
  return specs?.aiProviders?.[provider] ?? specs?.ai?.providers?.[provider]
}
export function aiProviderNotice(provider: AiProvider, specs?: ModelingSpecs | null): string {
  const state = aiProviderState(provider, specs)
  if (provider === 'local-agent') {
    return state?.detail
      ?? '本地智能体：在本机按文字规格与结构化参数生成模型，不调用云端生成服务；生成结果以提交后后端回传的 GLB 与校验报告为准。'
  }
  const name = provider === 'meshy' ? 'Meshy' : 'Tripo'
  if (state?.available ?? state?.configured) return state.detail ?? `${name} 已在后端配置，提交后由后端调用云端生成。`
  return state?.detail ?? `${name} 未配置：后端尚未配置 ${name} 的访问凭据，现在提交会明确失败、不会生成模型；可先保存草稿，配置后再提交。`
}
export function aiProviderConfigured(provider: AiProvider, specs?: ModelingSpecs | null): boolean {
  const state = aiProviderState(provider, specs)
  if (provider === 'local-agent') return state?.available ?? state?.configured ?? true
  return state?.available ?? state?.configured ?? false
}
const AI_STEP_STATUS: Record<string, string> = {
  pending: '待执行', queued: '排队中', running: '执行中', done: '已完成', completed: '已完成',
  succeeded: '已完成', success: '已完成', failed: '失败', error: '失败', skipped: '已跳过',
}
export function aiPlanStepView(step: AiPlanStep, position: number): { title: string; detail: string; status: string; failed: boolean } {
  const title = String(step.title ?? step.name ?? step.action ?? step.op ?? `步骤 ${step.step ?? step.index ?? position + 1}`)
  const args = step.args && typeof step.args === 'object' && Object.keys(step.args).length
    ? `参数 ${JSON.stringify(step.args)}` : ''
  const detail = [String(step.detail ?? step.description ?? ''), args].filter(Boolean).join(' · ')
  const rawStatus = String(step.status ?? '')
  return { title, detail, status: AI_STEP_STATUS[rawStatus] ?? rawStatus, failed: ['failed', 'error'].includes(rawStatus) }
}
const SOURCE_LABELS: Record<string, string> = {
  provider: '生成来源', providerLabel: '生成方式', prompt: '文字规格', route: '路线',
  modelSha256: '模型 GLB SHA-256', sha256: 'SHA-256', sourceSha256: '源文件 SHA-256',
  generatedAt: '生成时间', detail: '说明', planningNotes: '规划说明', configured: '是否已配置',
  downloadedBytes: '下载字节数', taskId: '云端任务编号',
}
/** Every sourceInfo field, labeled where known, values verbatim (hashes never truncated). */
export function sourceInfoRows(info: SourceInfo | null | undefined): { label: string; value: string }[] {
  if (!info) return []
  return Object.entries(info)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => ({
      label: SOURCE_LABELS[key] ?? key,
      value: key === 'provider' ? aiProviderLabel(String(value))
        : typeof value === 'boolean' ? (value ? '是' : '否')
        : Array.isArray(value) ? value.map(item => String(item)).join('；')
        : typeof value === 'object' ? JSON.stringify(value) : String(value),
    }))
}
export function defaultParams(spec: TypeSpec, type: ModelType): Record<string, number | string> {
  const params: Record<string, number | string> = {}
  for (const [key, param] of Object.entries(spec.params)) params[key] = param.default
  if (spec.color) params.color = type === 'vehicle' ? '#b91c1c' : type === 'person' ? '#2563eb' : '#8a8f98'
  if (spec.animation) params.animation = 'walk'
  return params
}

export function defaultVehicleDynamics(): VehicleDynamicsConfig {
  return { targetCarlaVersion: '1.0', source: '', params: {}, referenceProfile: null }
}
export function dynamicsFromReferenceProfile(profile: VehicleDynamicsProfile): VehicleDynamicsConfig {
  const native = profile.config.nativePhysics
  const params = native.schemaVersion === 'aw-hil.native-mass/1'
    ? { massKg: native.massKg } : JSON.parse(JSON.stringify(native.params ?? {}))
  return {
    targetCarlaVersion: native.targetCarlaVersion ?? '1.0', source: native.source, params,
    referenceProfile: { resourceId: profile.resourceId, resourceVersion: profile.resourceVersion,
      resourceType: 'vehicle', blueprintId: profile.blueprintId, sha256: profile.sha256 },
  }
}
export function dynamicsStatusLabel(status: DynamicsStatus | string): string {
  return status === 'supported' ? '可配置 · 冻结未生效'
    : status === 'needs-verification' ? '待真机核验 · 禁止写入'
    : status === 'unsupported' ? '未接入 · 禁止写入'
    : status === 'readonly' ? '只读 · 几何决定'
    : status === 'needs-carla-source' ? '需改 CARLA 源码'
    : '未接入'
}
export function parseDynamicsList(text: string): number[] {
  return text.split(/[,，\s]+/).filter(Boolean).map(Number)
}
export function parseDynamicsCurve(text: string): number[][] {
  return text.split(/[;；\n]+/).map(row => row.trim()).filter(Boolean)
    .map(row => row.split(/[,，\s]+/).filter(Boolean).map(Number))
}
export function formatDynamicsList(value: unknown): string {
  return Array.isArray(value) ? value.join(', ') : ''
}
export function formatDynamicsCurve(value: unknown): string {
  return Array.isArray(value) ? value.map(point => Array.isArray(point) ? point.join(',') : '').join('; ') : ''
}
