import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { matchesQualitySubmission, normalizeQualityReview, validateQualityChecks, verifyQualityDigest, type AssetQualityReview, type QualitySubmission } from './assetQuality'
import { AssetFailure, getAssetVersion, normalizeAsset, submitAssetQualityReview } from './assetTypes'
import { asset } from './sceneViewport.fixture'

const checks = { parts: 'passed', rig: 'not-applicable', collision: 'passed', pbr: 'passed', frame: 'passed', license: 'passed' } as const
const context = 'a'.repeat(64), contract = 'aw-hil.actor-assets/1'
function row() { return { ...asset(), versionNumbers: [1, 2, 3], placementReady: true, frameError: null, qualityContextSha256: context, qualityReview: null as AssetQualityReview | null } }
function ordered(value: any): any { return value && typeof value === 'object' && !Array.isArray(value) ? Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])])) : value }
function sign(value: Omit<AssetQualityReview, 'sha256'>): AssetQualityReview { return { ...value, sha256: createHash('sha256').update(JSON.stringify(ordered(value))).digest('hex') } }
function receipt(): AssetQualityReview { return sign({ schemaVersion: 'aw-hil.actor-quality-review/1', assetId: row().assetId, version: 3, contextSha256: context, sourceSha256: row().source.sha256, bundleSha256: null, decision: 'approved', checks, reference: '隔离协议夹具；不代表真实人工审批或原生接入', reviewer: 'test-reviewer', reviewedAt: '2026-12-22T00:00:00+00:00', engineVerified: false, productionAccepted: false }) }
function target(): QualitySubmission { return { expectedLatestVersion: 3, expectedContextSha256: context, decision: 'approved', checks, reference: receipt().reference } }
function json(data: unknown, status = 200, extra = {}) { return new Response(JSON.stringify({ contract, code: status === 200 ? 0 : status, data, ...extra }), { status, headers: { 'content-type': 'application/json' } }) }
afterEach(() => vi.unstubAllGlobals())

describe('人工质量审核是精确版本独立证据', () => {
  it('接受签名完整回执，质量审核仍不宣称原生或生产通过', async () => {
    const review = normalizeQualityReview(receipt(), row(), context)
    await verifyQualityDigest(review)
    expect(matchesQualitySubmission(review, target())).toBe(true)
    expect(normalizeAsset({ ...row(), qualityReview: review, formalReviewReady: false }).qualityReview).toEqual(review)
  })
  it.each(['assetId', 'version', 'contextSha256', 'sourceSha256', 'bundleSha256'] as const)('拒绝审核串用不同 %s', key => {
    expect(() => normalizeQualityReview({ ...receipt(), [key]: key === 'version' ? 4 : 'b'.repeat(64) }, row(), context)).toThrow(/版本|上下文|原件|制作包/)
  })
  it('行人骨架不允许不适用，未核对、失败项不得批准', () => {
    expect(() => validateQualityChecks(checks, 'pedestrian', 'approved')).toThrow('骨骼')
    expect(() => validateQualityChecks({ ...checks, collision: 'failed' }, 'obstacle', 'approved')).toThrow('批准')
    expect(() => validateQualityChecks(checks, 'obstacle', 'rejected')).toThrow('拒绝')
    expect(() => validateQualityChecks({ ...checks, pbr: undefined }, 'obstacle', 'approved')).toThrow('材质')
    expect(validateQualityChecks({ ...checks, pbr: 'failed' }, 'obstacle', 'rejected').pbr).toBe('failed')
  })
  it('拒绝伪造生产状态、审核人/时间或额外字段', () => {
    for (const altered of [{ engineVerified: true }, { productionAccepted: true }, { reviewer: '' }, { reviewedAt: 'bad' }, { injected: 'x' }]) expect(() => normalizeQualityReview({ ...receipt(), ...altered }, row(), context)).toThrow()
  })
  it('回执篡改及缺少服务端上下文不能通过读取', async () => {
    await expect(verifyQualityDigest({ ...receipt(), reference: 'tampered' })).rejects.toThrow('摘要')
    expect(() => normalizeAsset({ ...row(), qualityContextSha256: undefined, qualityReview: receipt() })).toThrow('上下文')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ ...row(), qualityReview: { ...receipt(), sha256: 'b'.repeat(64) } })))
    await expect(getAssetVersion(row().assetId, 3, new AbortController().signal)).rejects.toThrow('摘要')
  })
  it('一次POST后独立GET精确版本，不重发写入', async () => {
    const fetch = vi.fn().mockImplementation(async () => json({ ...row(), qualityReview: receipt() })); vi.stubGlobal('fetch', fetch)
    const result = await submitAssetQualityReview(row(), target(), new AbortController().signal)
    expect(result.qualityReview?.sha256).toBe(receipt().sha256)
    expect(fetch.mock.calls).toHaveLength(2)
    expect(fetch.mock.calls[0]![1].method).toBe('POST')
    expect(fetch.mock.calls[1]![0]).toContain('?version=3')
  })
  it('POST成功后GET失败仍为未知，不能作为明确拒绝重试', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ ...row(), qualityReview: receipt() })).mockResolvedValueOnce(json(null, 404, { outcomeUnknown: false })); vi.stubGlobal('fetch', fetch)
    await expect(submitAssetQualityReview(row(), target(), new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(fetch).toHaveBeenCalledTimes(2)
  })
  it.each(['forged-contract', 'duplicate-json', 'lost-post', 'mismatched-review'])('异常 %s 保持未知且不重发', async mode => {
    const fetch = vi.fn().mockImplementation(async () => {
      if (mode === 'lost-post') throw new TypeError('response lost')
      if (mode === 'duplicate-json') return new Response('{"code":0,"code":0}', { headers: { 'content-type': 'application/json' } })
      if (mode === 'forged-contract') return json(null, 403, { contract: 'fake/1', outcomeUnknown: false })
      return json({ ...row(), qualityReview: sign({ ...receipt(), reference: 'other target' }) })
    }); vi.stubGlobal('fetch', fetch)
    await expect(submitAssetQualityReview(row(), target(), new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(fetch.mock.calls.filter(([, init]) => init.method === 'POST')).toHaveLength(1)
  })
  it('平台明确CAS冲突才可以确认为拒绝', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(null, 412, { outcomeUnknown: false })))
    const rejected = submitAssetQualityReview(row(), target(), new AbortController().signal)
    await expect(rejected).rejects.toBeInstanceOf(AssetFailure)
    await expect(rejected).rejects.toMatchObject({ outcomeUnknown: false })
  })
})
