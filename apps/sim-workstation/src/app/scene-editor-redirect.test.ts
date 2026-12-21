import { describe, expect, it } from 'vitest'
import { router, sceneEditorExternalUrl } from '../router'
describe('场景编辑独立部署跳转', () => {
  it('未配置用内置页', () => expect(sceneEditorExternalUrl(undefined, {}, '')).toBeNull())
  it('配置后保留 query/hash', () => {
    expect(sceneEditorExternalUrl('http://host:5174', { scenarioId: 'sc-1' }, '#x'))
      .toBe('http://host:5174/?scenarioId=sc-1#x')
  })

  it('旧版兼容入口不再次跳转独立编辑器，使用同一编辑页', () => {
    const current = router.getRoutes().find(route => route.name === 'scenario-editor')
    const legacy = router.getRoutes().find(route => route.name === 'scenario-editor-legacy')
    expect(legacy?.components?.default).toBe(current?.components?.default)
    expect(legacy?.beforeEnter).toBeUndefined()
    expect(legacy?.meta.standalone).toBe(true)
    const resolved = router.resolve('/scenario-editor/legacy?scenarioId=sc-1&panel=replay#frame-4')
    expect(resolved.name).toBe('scenario-editor-legacy')
    expect(resolved.query).toEqual({ scenarioId: 'sc-1', panel: 'replay' })
    expect(resolved.hash).toBe('#frame-4')
  })
})
