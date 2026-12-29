import { describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installPlatformAuthGuard, router, sceneEditorExternalUrl } from '../router'
describe('场景编辑独立部署跳转', () => {
  it('未配置不定位旧工作站，显示独立部署提示', () => {
    expect(sceneEditorExternalUrl(undefined, {}, '')).toBeNull()
    const current = router.getRoutes().find(route => route.name === 'scenario-editor')
    const legacy = router.getRoutes().find(route => route.name === 'scenario-editor-legacy')
    expect(current?.components?.default).toBeDefined()
    expect(legacy).toBeUndefined()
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

  it('中心制作动作仅允许固定页面，SSO仍从原入口处理，技术引用完整保留', () => {
    expect(sceneEditorExternalUrl('https://editor.example', { editorPage: 'roads', scenarioId: 's-1' }, '#original'))
      .toBe('https://editor.example/roads?scenarioId=s-1#original')
    expect(sceneEditorExternalUrl('https://editor.example', { editorPage: 'assets', assetId: 'a-1', version: '3' }, ''))
      .toBe('https://editor.example/assets?assetId=a-1&version=3')
    expect(sceneEditorExternalUrl('https://editor.example', { editorPage: 'modeling' }, ''))
      .toBe('https://editor.example/modeling')
    for (const value of ['https://elsewhere', '../workstation', 'canvas-legacy', ['roads', 'assets']]) {
      expect(sceneEditorExternalUrl('https://editor.example', { editorPage: value }, '')).toBeNull()
    }
  })

})

describe('场景编辑废弃页面删除', () => {
  it('旧版页面没有注册，也不重定向到当前制作页', () => {
    expect(router.getRoutes().find(route => route.name === 'scenario-editor-legacy')).toBeUndefined()
    const resolved = router.resolve('/scenario-editor/legacy?scenarioId=sc-1&panel=replay#frame-4')
    expect(resolved.name).toBe('not-found')
    expect(resolved.redirectedFrom).toBeUndefined()
    expect(resolved.query).toEqual({ scenarioId: 'sc-1', panel: 'replay' })
    expect(resolved.hash).toBe('#frame-4')
  })
})

it('中心道路制作跳转使用同一SSO授权链，票据只在实际道路页面fragment传递', async () => {
  const history = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: { template: '<div />' } },
    { path: '/login', name: 'login', component: { template: '<div />' } },
    { path: '/scenario-editor', name: 'scenario-editor', component: { template: '<div />' } },
  ] })
  let target = ''
  installPlatformAuthGuard(history, {
    session: async () => ({ authenticated: true, user: { id: 'software-operator', name: '软件操作员', role: 'operator' } }),
    grant: async () => 'A'.repeat(43), setActor: () => {},
    externalUrl: (query, hash) => sceneEditorExternalUrl('https://editor.example', query, hash),
    navigateExternal: value => { target = value }, origin: 'https://platform.example',
  })
  await history.push('/scenario-editor?editorPage=roads#original')
  const destination = new URL(target)
  expect(destination.pathname).toBe('/roads')
  expect(destination.searchParams.has('editorPage')).toBe(false)
  expect(destination.searchParams.has('sso_code')).toBe(false)
  expect(destination.hash).toContain('sso_code=')
  expect(destination.hash).toContain('return_hash=%23original')
})
