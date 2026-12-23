import { EditorHttpFailure } from './editorHttp'
import { modelingRequest, type ModelingAssetRef } from './modeling'
import { modelingAssetIdentity } from './modelingAssetIdentity'

export interface ContentCheck { code: string; passed: boolean; detail: string }
export type ContentJobStatus = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'BLOCKED' | 'CANCELLED' | 'UNKNOWN'
export interface ContentJob {
  jobId: string; draftId: string; assetRef: ModelingAssetRef; status: ContentJobStatus; phase: string
  checks: ContentCheck[]; error?: string | null; result?: unknown; cancelSupported?: boolean
}
export interface ModelingCarlaContent {
  contract: 'aw-hil.carla-content/1'; assetRef: ModelingAssetRef
  target: { carlaVersion: '1.0'; platform: 'Win64' }
  state: 'blocked' | 'ready_to_build' | 'building' | 'built' | 'verifying' | 'verified' | 'failed' | 'unknown'
  checks: ContentCheck[]; buildJob: ContentJob | null; verificationJob: ContentJob | null
  nativeBinding: Record<string, unknown> | null; nativeVerifyAvailable: boolean; writePreconditions: boolean
  engineVerified: boolean; productionAccepted: false
}
export interface ContentExpectedAsset { assetId: string; version: number; sourceSha256: string; packageSha256: string }
const jobStates = ['QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'BLOCKED', 'CANCELLED', 'UNKNOWN']
const states = ['blocked', 'ready_to_build', 'building', 'built', 'verifying', 'verified', 'failed', 'unknown']
const object = (value: unknown): value is Record<string, any> => !!value && typeof value === 'object' && !Array.isArray(value)
function requireValue(value: unknown, message: string): asserts value { if (!value) throw new EditorHttpFailure(message) }
function checkIdentity(reference: unknown, expected: ModelingAssetRef): asserts reference is ModelingAssetRef {
  requireValue(object(reference) && !!modelingAssetIdentity(reference as ModelingAssetRef)
    && modelingAssetIdentity(reference as ModelingAssetRef) === modelingAssetIdentity(expected), 'CARLA 接入回执未绑定当前发布资产精确版本')
}
function validateChecks(value: unknown): ContentCheck[] {
  requireValue(Array.isArray(value) && value.length <= 256, 'CARLA 接入检查列表无效')
  const seen = new Set<string>()
  return value.map(item => {
    requireValue(object(item) && typeof item.code === 'string' && item.code.length > 0 && item.code.length <= 128
      && !seen.has(item.code) && typeof item.passed === 'boolean' && typeof item.detail === 'string' && item.detail.length <= 8192, 'CARLA 接入检查项无效或重复')
    seen.add(item.code); return { code: item.code, passed: item.passed, detail: item.detail }
  })
}
export function normalizeContentJob(value: unknown, expected: ModelingAssetRef, draftId?: string): ContentJob {
  requireValue(object(value) && typeof value.jobId === 'string' && /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(value.jobId)
    && typeof value.draftId === 'string' && value.draftId.length > 0 && (!draftId || value.draftId === draftId)
    && jobStates.includes(value.status) && typeof value.phase === 'string' && value.phase.length <= 256
    && (value.error === undefined || value.error === null || typeof value.error === 'string' && value.error.length <= 8192), 'CARLA 内容作业回执无效')
  checkIdentity(value.assetRef, expected)
  return { jobId: value.jobId, draftId: value.draftId, assetRef: value.assetRef, status: value.status, phase: value.phase,
    checks: validateChecks(value.checks), ...(value.error === undefined ? {} : { error: value.error }), ...(value.result === undefined ? {} : { result: value.result }) }
}
export function normalizeCarlaContent(value: unknown, expected: ModelingAssetRef, draftId?: string): ModelingCarlaContent {
  requireValue(object(value) && value.contract === 'aw-hil.carla-content/1' && states.includes(value.state)
    && object(value.target) && value.target.carlaVersion === '1.0' && value.target.platform === 'Win64'
    && (value.nativeVerifyAvailable === undefined || typeof value.nativeVerifyAvailable === 'boolean')
    && (value.writePreconditions === undefined || typeof value.writePreconditions === 'boolean')
    && typeof value.engineVerified === 'boolean' && value.productionAccepted === false
    && (value.nativeBinding === null || object(value.nativeBinding)), 'CARLA 接入状态回执无效或目标版本不符')
  checkIdentity(value.assetRef, expected)
  requireValue(value.state !== 'verified' || value.engineVerified === true && value.nativeBinding !== null
    && Object.keys(value.nativeBinding).length > 0, 'CARLA 验收缺少当前精确版本的原生回执')
  requireValue(value.state === 'verified' || value.engineVerified === false, 'CARLA 接入状态与原生验证标识不一致')
  const checks = validateChecks(value.checks)
  requireValue(value.state !== 'verified' || checks.length > 0 && checks.every(item => item.passed), 'CARLA 原生验收仍存在未通过检查')
  const buildJob = value.buildJob === null ? null : normalizeContentJob(value.buildJob, expected, draftId)
  const verificationJob = value.verificationJob === null ? null : normalizeContentJob(value.verificationJob, expected, draftId)
  return { contract: value.contract, assetRef: value.assetRef, target: { carlaVersion: '1.0', platform: 'Win64' }, state: value.state,
    checks, buildJob, verificationJob, nativeBinding: value.nativeBinding, nativeVerifyAvailable: value.nativeVerifyAvailable === true,
    writePreconditions: value.writePreconditions === true,
    engineVerified: value.engineVerified, productionAccepted: false }
}
export function contentPath(modelId: string, version: number): string {
  if (!/^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/.test(modelId) || !Number.isSafeInteger(version) || version < 1) throw new Error('CARLA 接入需要已发布精确版本')
  return `/published/${encodeURIComponent(modelId)}/v${version}/carla-content`
}
export function contentExpectedAsset(reference: ModelingAssetRef): ContentExpectedAsset {
  if (!modelingAssetIdentity(reference)) throw new Error('CARLA 接入缺少完整的平台发布回执')
  return { assetId: reference.assetId, version: reference.version, sourceSha256: reference.sourceSha256, packageSha256: reference.packageSha256 }
}
export function contentJobActive(job: ContentJob | null | undefined) { return !!job && ['QUEUED', 'RUNNING'].includes(job.status) }
export function activeContentJob(content: ModelingCarlaContent | null | undefined): ContentJob | null {
  return content?.state === 'verifying' ? content.verificationJob : content?.state === 'building' ? content.buildJob : null
}
export const CONTENT_STATE_LABELS: Record<ModelingCarlaContent['state'], string> = {
  blocked: '接入条件未满足', ready_to_build: '可构建内容包', building: '内容包构建中', built: '内容包已构建，待原生验收',
  verifying: 'CARLA 受控验收中', verified: '当前版本原生验收已通过', failed: '接入失败', unknown: '接入结果待核对',
}
export const CONTENT_JOB_LABELS: Record<ContentJobStatus, string> = {
  QUEUED: '排队中', RUNNING: '执行中', SUCCEEDED: '已完成', FAILED: '失败', BLOCKED: '被条件阻断', CANCELLED: '已取消', UNKNOWN: '结果待核对',
}
export const modelingCarlaApi = {
  read: async (modelId: string, version: number, expected: ModelingAssetRef, draftId: string, signal?: AbortSignal) =>
    normalizeCarlaContent(await modelingRequest(`/published/${encodeURIComponent(modelId)}/v${version}/content-pipeline`, { signal }), expected, draftId),
  start: async (action: 'build' | 'verify', modelId: string, version: number, expectedRevision: number,
    expected: ModelingAssetRef, draftId: string, key: string) => {
    const path = action === 'build' ? `${contentPath(modelId, version).replace('/carla-content', '')}/import-carla`
      : `${contentPath(modelId, version).replace('/carla-content', '')}/native-qualify`
    const result = await modelingRequest(path, { method: 'POST', headers: { 'Idempotency-Key': key },
      body: JSON.stringify({ expectedRevision, expectedAsset: contentExpectedAsset(expected) }) }, true)
    try { return normalizeContentJob(result, expected, draftId) }
    catch (cause) { throw new EditorHttpFailure(cause instanceof Error ? cause.message : '内容作业回执不完整', true) }
  },
  job: async (jobId: string, expected: ModelingAssetRef, draftId: string, signal?: AbortSignal) =>
    normalizeContentJob(await modelingRequest(`/content-jobs/${encodeURIComponent(jobId)}`, { signal }), expected, draftId),
  cancel: async (jobId: string, expected: ModelingAssetRef, draftId: string, key: string) => {
    const result = await modelingRequest(`/content-jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST', headers: { 'Idempotency-Key': key }, body: '{}' }, true)
    try { return normalizeContentJob(result, expected, draftId) }
    catch (cause) { throw new EditorHttpFailure(cause instanceof Error ? cause.message : '取消回执不完整', true) }
  },
}
