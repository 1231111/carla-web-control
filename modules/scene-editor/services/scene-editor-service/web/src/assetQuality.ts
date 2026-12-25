/** Human quality review is separate from Blender checks and native engine admission. */
export const qualityLabels = { parts: '几何与分件', rig: '骨骼与蒙皮', collision: '碰撞体', pbr: '材质与纹理', frame: '坐标与单位', license: '来源与许可证' } as const
export type QualityKey = keyof typeof qualityLabels
export type QualityChecks = Record<QualityKey, 'passed' | 'failed' | 'not-applicable'>
export interface QualitySubmission {
  expectedLatestVersion: number; expectedContextSha256: string
  decision: 'approved' | 'rejected'; checks: QualityChecks; reference: string
}
export interface AssetQualityReview {
  schemaVersion: 'aw-hil.actor-quality-review/1'; assetId: string; version: number
  contextSha256: string; sourceSha256: string; bundleSha256: string | null
  decision: 'approved' | 'rejected'; checks: QualityChecks; reference: string
  reviewer: string; reviewedAt: string; sha256: string; engineVerified: false; productionAccepted: false
}
const digest = (v: unknown): v is string => typeof v === 'string' && /^[0-9a-f]{64}$/.test(v)
const object = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v)
function need(value: unknown, message: string): asserts value { if (!value) throw new Error(message) }
export function validateQualityChecks(value: unknown, kind: string, decision: string): QualityChecks {
  need(object(value) && Object.keys(value).length === 6, '人工审核须逐项填写六项检查')
  for (const key of Object.keys(qualityLabels) as QualityKey[]) need(['passed', 'failed'].includes(value[key]) || key === 'rig' && kind !== 'pedestrian' && value[key] === 'not-applicable', `${qualityLabels[key]}审核结果无效`)
  need(decision === 'approved' ? !Object.values(value).includes('failed') : decision === 'rejected' && Object.values(value).includes('failed'), '批准须全部检查通过；拒绝须有明确失败项')
  return { ...value } as QualityChecks
}
export function normalizeQualityReview(value: unknown, asset: { assetId: string; version: number; kind: string; source: { sha256: string }; productionBundle?: { sha256: string } }, context: string): AssetQualityReview {
  need(object(value), '人工审核回执缺失')
  const fields = ['schemaVersion','assetId','version','contextSha256','sourceSha256','bundleSha256','decision','checks','reference','reviewer','reviewedAt','sha256','engineVerified','productionAccepted']
  need(Object.keys(value).length === fields.length && fields.every(k => Object.prototype.hasOwnProperty.call(value, k)), '人工审核回执字段不完整')
  need(value.schemaVersion === 'aw-hil.actor-quality-review/1' && value.assetId === asset.assetId && value.version === asset.version, '人工审核不属于当前资产精确版本')
  need(digest(context) && value.contextSha256 === context && value.sourceSha256 === asset.source.sha256 && value.bundleSha256 === (asset.productionBundle?.sha256 ?? null), '人工审核与原件、制作包或版本上下文不符')
  validateQualityChecks(value.checks, asset.kind, value.decision)
  need(typeof value.reference === 'string' && value.reference.trim().length > 0 && value.reference.length <= 2000, '人工审核缺少依据')
  need(typeof value.reviewer === 'string' && /^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$/.test(value.reviewer) && typeof value.reviewedAt === 'string' && value.reviewedAt.length <= 64 && /(?:Z|[+-]\d{2}:\d{2})$/.test(value.reviewedAt) && Number.isFinite(Date.parse(value.reviewedAt)), '人工审核缺少服务端审核人或时间')
  need(digest(value.sha256) && value.engineVerified === false && value.productionAccepted === false, '人工质量审核不能冒充原生或生产验收')
  return structuredClone(value) as AssetQualityReview
}
export function matchesQualitySubmission(review: AssetQualityReview, target: QualitySubmission) {
  return review.contextSha256 === target.expectedContextSha256 && review.decision === target.decision && review.reference === target.reference && (Object.keys(qualityLabels) as QualityKey[]).every(key => review.checks[key] === target.checks[key])
}
export async function verifyQualityDigest(review: AssetQualityReview) {
  const { sha256, ...unsigned } = review
  function ordered(value: any): any { return Array.isArray(value) ? value.map(ordered) : object(value) ? Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])])) : value }
  const bytes = new TextEncoder().encode(JSON.stringify(ordered(unsigned)))
  const actual = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(n => n.toString(16).padStart(2, '0')).join('')
  need(actual === sha256, '人工审核回执摘要不一致，禁止确认')
}
