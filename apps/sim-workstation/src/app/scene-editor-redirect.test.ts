import { describe, expect, it } from 'vitest'
import { router, sceneEditorExternalUrl } from '../router'
describe('场景编辑独立部署跳转', () => {
  it('未配置不定位旧工作站，显示独立部署提示', () => {
    expect(sceneEditorExternalUrl(undefined, {}, '')).toBeNull()
    const current = router.getRoutes().find(route => route.name === 'scenario-editor')
    const legacy = router.getRoutes().find(route => route.name === 'scenario-editor-legacy')
    expect(current?.components?.default).not.toBe(legacy?.components?.default)
  })
  it('配置后保留 query/hash', () => {
    expect(sceneEditorExternalUrl('http://host:5174', { scenarioId: 'sc-1' }, '#x'))
      .toBe('http://host:5174/compose?scenarioId=sc-1#x')
  })

  it('无效协议、凭据和旧页面路径被拒绝，不能形成旧工作站回退或循环', () => {
    for (const value of ['bad url', 'javascript:alert(1)', 'ftp://host', 'http://user:secret@host',
      'http://host/scenario-editor', 'http://host/workstation', 'http://host/compose#old']) {
      expect(sceneEditorExternalUrl(value, {}, ''), value).toBeNull()
    }
  })

  it('显式compose地址保持版本与多值参数，不合并成逗号字符串', () => {
    expect(sceneEditorExternalUrl('https://editor.example/compose?existing=1',
      { scenarioId: 's-1', versionId: 'v-2', tag: ['a', 'b'] }, '#details'))
      .toBe('https://editor.example/compose?existing=1&scenarioId=s-1&versionId=v-2&tag=a&tag=b#details')
  })

  it('旧版兼容入口单独保留，不再次跳转独立编辑器', () => {
    const current = router.getRoutes().find(route => route.name === 'scenario-editor')
    const legacy = router.getRoutes().find(route => route.name === 'scenario-editor-legacy')
    expect(legacy?.components?.default).not.toBe(current?.components?.default)
    expect(legacy?.beforeEnter).toBeUndefined()
    expect(legacy?.meta.standalone).toBe(true)
    const resolved = router.resolve('/scenario-editor/legacy?scenarioId=sc-1&panel=replay#frame-4')
    expect(resolved.name).toBe('scenario-editor-legacy')
    expect(resolved.query).toEqual({ scenarioId: 'sc-1', panel: 'replay' })
    expect(resolved.hash).toBe('#frame-4')
  })
})
