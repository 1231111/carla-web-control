import { afterEach, describe, expect, it, vi } from 'vitest'
import { EditorHttpFailure } from './editorHttp'
import { activeContentJob, contentExpectedAsset, modelingCarlaApi, normalizeCarlaContent, normalizeContentJob, type ContentJob, type ModelingCarlaContent } from './modelingCarla'
import type { ModelingAssetRef } from './modeling'

export const reference = (): ModelingAssetRef => ({ assetId: 'published-model', version: 1, assetVersion: 1, resourceId: 'actor-asset-exact',
  sourceSha256: 'd'.repeat(64), packageSha256: 'e'.repeat(64), assetSha256: 'f'.repeat(64), platformStored: true,
  blueprintId: null, engineVerified: false, productionAccepted: false, formalReady: false })
export const job = (): ContentJob => ({ jobId: 'content-job-exact', draftId: 'draft-exact', assetRef: reference(), status: 'QUEUED', phase: 'preflight', checks: [] })
export const content = (): ModelingCarlaContent => ({ contract: 'aw-hil.carla-content/1', assetRef: reference(), target: {carlaVersion:'1.0',platform:'Win64'},
  state: 'blocked', checks: [{code:'ue-project',passed:false,detail:'未配置完整 UE 开发工程'}], buildJob: null, verificationJob: null,
  nativeBinding: null, nativeVerifyAvailable:false, writePreconditions:false, engineVerified: false, productionAccepted: false })
const response = (data: unknown, status = 200, extra = {}) => new Response(JSON.stringify({code:status === 202 ? 202 : status<300?0:status,data,...extra}), {status,headers:{'Content-Type':'application/json'}})
afterEach(() => vi.unstubAllGlobals())

describe('CARLA content exact-version contract', () => {
  it('shows concrete blocked checks without claiming engine success', () => {
    const result = normalizeCarlaContent(content(), reference(), 'draft-exact')
    expect(result.checks[0].detail).toContain('UE 开发工程'); expect(result.state).toBe('blocked'); expect(result.engineVerified).toBe(false)
    expect(result.nativeVerifyAvailable).toBe(false); expect(result.writePreconditions).toBe(false)
    expect(activeContentJob(result)).toBeNull()
  })
  it('rejects a different immutable asset or draft even if its name and job status match', () => {
    expect(() => normalizeContentJob({...job(),assetRef:{...reference(),version:2,assetVersion:2}},reference(),'draft-exact')).toThrow('精确版本')
    expect(() => normalizeContentJob({...job(),draftId:'other'},reference(),'draft-exact')).toThrow('作业回执')
    expect(() => normalizeCarlaContent({...content(),assetRef:{...reference(),sourceSha256:'a'.repeat(64)}},reference(),'draft-exact')).toThrow('精确版本')
  })
  it('requires actual nonempty native receipt and passed checks to display verified', () => {
    expect(() => normalizeCarlaContent({...content(),state:'verified',engineVerified:true,nativeBinding:{}},reference())).toThrow('原生回执')
    expect(() => normalizeCarlaContent({...content(),state:'verified',engineVerified:true,nativeBinding:{receipt:'actual'}},reference())).toThrow('未通过')
    const verified={...content(),state:'verified',engineVerified:true,nativeVerifyAvailable:true,nativeBinding:{receipt:'actual'},checks:[{code:'spawn-control',passed:true,detail:'服务端真实回读'}]}
    expect(normalizeCarlaContent(verified,reference()).engineVerified).toBe(true)
    expect(() => normalizeCarlaContent({...verified,state:'built'},reference())).toThrow('标识不一致')
    expect(() => normalizeCarlaContent({...verified,productionAccepted:true},reference())).toThrow('回执无效')
  })
  it('uses one stable idempotency key and exact precondition body for each write', async () => {
    const fetch=vi.fn(async(_url:string,_init?:RequestInit)=>response(job(),202));vi.stubGlobal('fetch',fetch)
    await modelingCarlaApi.start('build','model:exact',1,8,reference(),'draft-exact','stable-operation')
    expect(fetch).toHaveBeenCalledTimes(1)
    const [path,init]=fetch.mock.calls[0]
    expect(path).toBe('/api/v1/scene-editor/modeling/published/model%3Aexact/v1/import-carla')
    expect((init!.headers as Record<string,string>)['Idempotency-Key']).toBe('stable-operation')
    expect(JSON.parse(String(init!.body))).toEqual({expectedRevision:8,expectedAsset:contentExpectedAsset(reference())})
  })
  it('keeps an accepted write unknown when its job receipt is malformed or belongs to another version', async () => {
    vi.stubGlobal('fetch',vi.fn(async()=>response({...job(),draftId:'wrong-draft'},202)))
    let caught:unknown
    try{await modelingCarlaApi.start('verify','model',1,8,reference(),'draft-exact','stable-operation')}catch(cause){caught=cause}
    expect(caught).toBeInstanceOf(EditorHttpFailure);expect((caught as EditorHttpFailure).outcomeUnknown).toBe(true)
  })
  it('does not retry an explicitly blocked build or unknown transport', async () => {
    const fetch=vi.fn(async()=>response({...job(),status:'BLOCKED',checks:content().checks},202));vi.stubGlobal('fetch',fetch)
    expect((await modelingCarlaApi.start('build','model',1,8,reference(),'draft-exact','stable-operation')).status).toBe('BLOCKED')
    expect(fetch).toHaveBeenCalledTimes(1)
    fetch.mockRejectedValueOnce(new Error('connection lost'))
    await expect(modelingCarlaApi.start('build','model',1,8,reference(),'draft-exact','new-operation')).rejects.toMatchObject({outcomeUnknown:true})
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
