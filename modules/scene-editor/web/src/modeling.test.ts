import { describe, expect, it, vi } from 'vitest'
import { AI_PROVIDERS, BLENDER_START_COPY, STATUS_LABELS, aiPlanStepView, aiProviderConfigured, aiProviderNotice,
  blenderSessionPayload, createDraftPayload, defaultParams, dynamicsFromReferenceProfile, dynamicsStatusLabel,
  fetchModelGlb, isGlbMagic, modelGlbPath, parseDynamicsCurve, parseDynamicsList, routeLabel, sourceInfoRows,
  updateDraftPayload, type TypeSpec } from './modeling'

describe('modeling workbench contract', () => {
  it('labels every state machine status in Chinese', () => {
    for (const status of ['draft', 'editing', 'validation_failed', 'ready_for_review',
      'approved', 'rejected', 'published', 'engine_verified', 'import_failed']) {
      expect(STATUS_LABELS[status]).toBeTruthy()
    }
  })
  it('defaults Blender to pure blank from scratch, guide only on explicit choice', () => {
    expect(blenderSessionPayload()).toEqual({ referenceGuide: false })
    expect(blenderSessionPayload(true)).toEqual({ referenceGuide: true })
    expect(BLENDER_START_COPY.route).toContain('纯空白从0建模')
    expect(BLENDER_START_COPY.route).toContain('无模板')
    expect(BLENDER_START_COPY.reference).toContain('可选')
    expect(BLENDER_START_COPY.reference).toContain('非从0')
  })
  it('builds parametric defaults from specs', () => {
    const spec: TypeSpec = {
      label: '行人', color: true, animation: true,
      params: { height: { label: '身高', unit: 'm', min: 1.2, max: 2.1, default: 1.75, step: 0.01 } },
    }
    expect(defaultParams(spec, 'person')).toEqual({ height: 1.75, color: '#2563eb', animation: 'walk' })
  })
})

describe('vehicle dynamics modeling helpers', () => {
  it('labels capability without claiming effectiveness', () => {
    expect(dynamicsStatusLabel('supported')).toContain('冻结未生效')
    expect(dynamicsStatusLabel('needs-carla-source')).toContain('CARLA')
  })
  it('parses gear ratios and curves', () => {
    expect(parseDynamicsList('3.5, 2.1,1')).toEqual([3.5, 2.1, 1])
    expect(parseDynamicsCurve('0,100; 1000,200')).toEqual([[0, 100], [1000, 200]])
  })
  it('copies a reference profile as provenance only', () => {
    const config = dynamicsFromReferenceProfile({
      resourceId: 'dyn-1', resourceVersion: 3, resourceType: 'vehicle', name: '参考',
      blueprintId: 'vehicle.tesla.model3', sha256: 'a'.repeat(64),
      config: { model: 'tesla-model3', nativePhysics: {
        schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: 'vehicle.tesla.model3',
        targetCarlaVersion: '1.0', source: '参考资料', params: { massKg: 1800 } } },
    })
    expect(config.params).toEqual({ massKg: 1800 })
    expect(config.referenceProfile?.resourceVersion).toBe(3)
  })
})

describe('AI modeling route contract', () => {
  it('labels the ai route and every provider honestly', () => {
    expect(routeLabel('ai')).toBe('AI 建模')
    expect(AI_PROVIDERS.map(p => p.value)).toEqual(['local-agent', 'meshy', 'tripo'])
    expect(aiProviderNotice('local-agent')).toContain('本地智能体')
    expect(aiProviderNotice('local-agent')).toContain('不调用云端')
    expect(aiProviderNotice('meshy')).toContain('Meshy 未配置')
    expect(aiProviderNotice('tripo')).toContain('Tripo 未配置')
    expect(aiProviderConfigured('local-agent')).toBe(true)
    expect(aiProviderConfigured('meshy')).toBe(false)
    const specs = { aiProviders: { meshy: { available: true, detail: 'MESHY_API_KEY 已配置' },
      tripo: { available: false, detail: '未配置 TRIPO_API_KEY，提交将明确返回 501' } } } as never
    expect(aiProviderConfigured('meshy', specs)).toBe(true)
    expect(aiProviderNotice('meshy', specs)).toContain('MESHY_API_KEY 已配置')
    expect(aiProviderConfigured('tripo', specs)).toBe(false)
    expect(aiProviderNotice('tripo', specs)).toContain('未配置 TRIPO_API_KEY')
  })
  it('sends aiSpec only on the ai route, alongside structured params and dynamics', () => {
    const aiSpec = { prompt: '红色轿车', provider: 'local-agent' as const }
    const params = { length: 4.7, wheelbase: 2.8, track: 1.6 }
    expect(createDraftPayload('车', 'vehicle', 'ai', params, null, aiSpec))
      .toEqual({ name: '车', type: 'vehicle', route: 'ai', params, dynamics: null, aiSpec })
    expect(createDraftPayload('车', 'vehicle', 'parametric', params, null, aiSpec))
      .not.toHaveProperty('aiSpec')
    expect(updateDraftPayload('车', params, 3, null, aiSpec)).toMatchObject({ expectedRevision: 3, aiSpec })
    expect(updateDraftPayload('车', params, 3, null)).not.toHaveProperty('aiSpec')
  })
  it('shows every aiPlan step and source field without dropping or truncating', () => {
    expect(aiPlanStepView({ title: '解析规格', detail: '尺寸锁定', status: 'done' }, 0))
      .toEqual({ title: '解析规格', detail: '尺寸锁定', status: '已完成', failed: false })
    expect(aiPlanStepView({ name: '生成网格', status: 'failed' }, 1).failed).toBe(true)
    expect(aiPlanStepView({}, 2).title).toBe('步骤 3')
    const backendStep = aiPlanStepView(
      { index: 1, op: 'fetch_external', args: { provider: 'meshy' }, status: 'failed', detail: '未配置' }, 0)
    expect(backendStep.title).toBe('fetch_external')
    expect(backendStep.detail).toContain('未配置')
    expect(backendStep.detail).toContain('meshy')
    expect(backendStep.failed).toBe(true)
    const hash = 'a'.repeat(64)
    expect(sourceInfoRows({ provider: 'meshy', modelSha256: hash, extra: 'kept' })).toEqual([
      { label: '生成来源', value: 'Meshy（云端）' },
      { label: '模型 GLB SHA-256', value: hash },
      { label: 'extra', value: 'kept' },
    ])
    expect(sourceInfoRows(null)).toEqual([])
  })
})

describe('backend-returned GLB fetch', () => {
  const glbBytes = () => new Uint8Array([0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0, 12, 0, 0, 0]).buffer
  it('builds the model.glb path and checks the glTF magic', () => {
    expect(modelGlbPath('draft-1')).toBe('/api/v1/scene-editor/modeling/drafts/draft-1/model.glb')
    expect(isGlbMagic(glbBytes())).toBe(true)
    expect(isGlbMagic(new TextEncoder().encode('{"code":404}').buffer)).toBe(false)
  })
  it('returns bytes with the X-Model-Sha256 header after local recompute matches', async () => {
    const bytes = glbBytes()
    const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))]
      .map(b => b.toString(16).padStart(2, '0')).join('')
    vi.stubGlobal('fetch', vi.fn(async () => new Response(bytes.slice(0),
      { status: 200, headers: { 'X-Model-Sha256': digest } })))
    const glb = await fetchModelGlb('draft-1')
    expect(glb.sha256).toBe(digest)
    expect(glb.computedSha256).toBe(digest)
    expect(glb.byteLength).toBe(12)
  })
  it('fails explicitly on HTTP error, non-GLB body, and hash mismatch', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(
      JSON.stringify({ code: 404, message: '尚未生成 GLB' }), { status: 404 })))
    await expect(fetchModelGlb('draft-1')).rejects.toThrow('HTTP 404：尚未生成 GLB')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('not a glb', { status: 200 })))
    await expect(fetchModelGlb('draft-1')).rejects.toThrow('不是 GLB')
    vi.stubGlobal('fetch', vi.fn(async () => new Response(glbBytes(),
      { status: 200, headers: { 'X-Model-Sha256': 'b'.repeat(64) } })))
    await expect(fetchModelGlb('draft-1')).rejects.toThrow('哈希不一致')
  })
})
