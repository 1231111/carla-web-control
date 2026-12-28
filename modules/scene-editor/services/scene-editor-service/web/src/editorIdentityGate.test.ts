import { createRenderer, h, nextTick, type Component } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EditorIdentityGate from './EditorIdentityGate.vue'
import { clearEditorIdentity, getEditorToken, SCENE_SESSION_EXPIRED_EVENT, SESSION_CONTRACT, SSO_PATH } from './editorIdentity'

vi.mock('./SourceModelLibrary.vue', () => ({ default: { render: () => null } }))

type TestNode = { type: string; text: string; props: Record<string, any>; children: TestNode[]; parent?: TestNode; tagName: string; addEventListener(): void; removeEventListener(): void }
const node = (type: string): TestNode => ({ type, text: '', props: {}, children: [], tagName: type.toUpperCase(), addEventListener() {}, removeEventListener() {} })
const renderer = createRenderer<TestNode, TestNode>({
  createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (value, text) => { value.text = text }, setElementText: (value, text) => { value.text = text; value.children = [] },
  parentNode: value => value.parent ?? null, nextSibling: value => value.parent?.children[value.parent.children.indexOf(value) + 1] ?? null,
  insert(value, parent, before) { if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1); value.parent = parent; const index = before ? parent.children.indexOf(before) : -1; parent.children.splice(index < 0 ? parent.children.length : index, 0, value) },
  remove(value) { if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1) }, patchProp: (value, key, _previous, next) => { value.props[key] = next },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
const text = (value: TestNode): string => value.text + value.children.map(text).join('')
function all(value: TestNode): TestNode[] { return [value, ...value.children.flatMap(all)] }
async function settle() { for (let index = 0; index < 12; index++) { await Promise.resolve(); await nextTick() } }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(accept => { resolve = accept }); return { promise, resolve } }
const fixtureCode = 'c'.repeat(43), fixtureToken = 't'.repeat(43)
function loginResponse() { return new Response(JSON.stringify({ code: 0, contract: SESSION_CONTRACT, data: { authenticated: true, mode: 'sso', token: fixtureToken, userId: 'fixture-operator', name: '软件测试操作员', role: 'operator', expiresInSeconds: 600 } }), { headers: { 'Content-Type': 'application/json' } }) }

// A real Vue Router drives its initial lazy navigation and subsequent replace.
// The small history adapter models browser URL writes without adding a DOM dependency.
function setup() {
  let url = new URL('http://editor.test/compose?scenarioId=scene-fixture&versionId=version-fixture#sso_code=' + fixtureCode + '&return_hash=%23actor-fixture')
  const storage = new Map<string, string>(), events = new EventTarget()
  const browserHistory = { state: null as unknown, replaceState(state: unknown, _title: string, target: string) { this.state = state; url = new URL(target, url) } }
  vi.stubGlobal('window', {
    location: { get href() { return url.href }, get origin() { return url.origin }, get pathname() { return url.pathname }, get search() { return url.search }, get hash() { return url.hash } },
    history: browserHistory,
    sessionStorage: { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => { storage.set(key, value) }, removeItem: (key: string) => { storage.delete(key) } },
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events), dispatchEvent: events.dispatchEvent.bind(events),
  })
  const history = createMemoryHistory(), originalReplace = history.replace, originalPush = history.push
  history.replace = (target, state) => { originalReplace(target, state); url = new URL(target, url) }
  history.push = (target, state) => { originalPush(target, state); url = new URL(target, url) }
  history.replace(url.pathname + url.search + url.hash)
  const route = deferred<Component>(), response = deferred<Response>(), fetcher = vi.fn().mockReturnValue(response.promise)
  vi.stubGlobal('fetch', fetcher)
  const router = createRouter({ history, routes: [{ path: '/compose', component: () => route.promise }] })
  const initialNavigation = router.push(history.location)
  const root = node('root'), app = renderer.createApp({ render: () => h(EditorIdentityGate, null, { default: () => h(RouterView) }) })
  app.use(router); app.mount(root); apps.push(app)
  const finishRoute = async () => { route.resolve({ render: () => h('p', { 'data-testid': 'editor-fixture' }, '已打开测试场景') }); await initialNavigation; await settle() }
  return { root, app, router, history, response, fetcher, events, finishRoute, url: () => url }
}
async function cleaned(fixture: ReturnType<typeof setup>) {
  await vi.waitFor(() => {
    expect(fixture.router.currentRoute.value.hash).toBe('#actor-fixture')
    expect(fixture.url().hash).toBe('#actor-fixture')
  })
}

beforeEach(() => clearEditorIdentity())
afterEach(() => { for (const app of apps.splice(0)) app.unmount(); clearEditorIdentity(); vi.unstubAllGlobals() })

it('快速SSO回执等待真实初始异步导航，再清Router与浏览器片段，保留精确场景/版本及return_hash', async () => {
  const fixture = setup(); await settle()
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
  expect(fixture.fetcher.mock.calls[0]![0]).toBe(SSO_PATH)
  fixture.response.resolve(loginResponse()); await settle()
  expect(getEditorToken()).toBeNull()
  expect(all(fixture.root).some(value => value.props['aria-label'] === '场景编辑身份')).toBe(false)
  await fixture.finishRoute()
  await cleaned(fixture)
  expect(fixture.router.currentRoute.value.fullPath).toBe('/compose?scenarioId=scene-fixture&versionId=version-fixture#actor-fixture')
  expect(fixture.history.location).toBe('/compose?scenarioId=scene-fixture&versionId=version-fixture#actor-fixture')
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(getEditorToken()).toBe(fixtureToken)
  expect(text(fixture.root)).toContain('软件测试操作员')
  expect(text(fixture.root)).toContain('已打开测试场景')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
})

it('初始Router先完成并回写片段时，慢SSO成功后仍清理且只交换一次', async () => {
  const fixture = setup(); await fixture.finishRoute()
  expect(new URLSearchParams(fixture.router.currentRoute.value.hash.slice(1)).has('sso_code')).toBe(true)
  expect(new URLSearchParams(fixture.url().hash.slice(1)).has('sso_code')).toBe(true)
  fixture.response.resolve(loginResponse()); await settle()
  await cleaned(fixture)
  expect(fixture.router.currentRoute.value.query).toEqual({ scenarioId: 'scene-fixture', versionId: 'version-fixture' })
  expect(fixture.router.currentRoute.value.hash).toBe('#actor-fixture')
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(getEditorToken()).toBe(fixtureToken)
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
})

it('SSO失败也清理真实初始导航残留，不重发交换或进入场景', async () => {
  const fixture = setup()
  fixture.response.resolve(new Response(JSON.stringify({ code: 401, reason: 'identity-invalid' }), { status: 401, headers: { 'Content-Type': 'application/json' } })); await settle()
  await fixture.finishRoute()
  await cleaned(fixture)
  expect(fixture.router.currentRoute.value.hash).toBe('#actor-fixture')
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
  expect(getEditorToken()).toBeNull()
  expect(text(fixture.root)).toContain('登录态无效')
  expect(text(fixture.root)).not.toContain('已打开测试场景')
})

it('Router拒绝清理导航时不接纳身份、不重试，浏览器仍清除已消费片段', async () => {
  const fixture = setup(); await fixture.finishRoute()
  fixture.router.beforeEach(to => to.hash === '#actor-fixture' ? false : true)
  fixture.response.resolve(loginResponse())
  await vi.waitFor(() => expect(text(fixture.root)).toContain('场景入口导航未完成'))
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(getEditorToken()).toBeNull()
  expect(text(fixture.root)).not.toContain('已打开测试场景')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
})

it('卸载取消SSO信号，晚到成功不能重新保存令牌或挂载场景', async () => {
  const fixture = setup(); await fixture.finishRoute()
  const signal = fixture.fetcher.mock.calls[0]![1].signal as AbortSignal
  fixture.app.unmount(); apps.splice(apps.indexOf(fixture.app), 1)
  expect(signal.aborted).toBe(true)
  fixture.response.resolve(loginResponse()); await settle()
  expect(getEditorToken()).toBeNull()
  expect(text(fixture.root)).not.toContain('已打开测试场景')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
})

it('会话失效使在途SSO回执过期，仍去除初始路由残留但不复活身份', async () => {
  const fixture = setup(); await settle()
  fixture.events.dispatchEvent(new Event(SCENE_SESSION_EXPIRED_EVENT)); await settle()
  expect(text(fixture.root)).toContain('登录会话已失效')
  fixture.response.resolve(loginResponse()); await fixture.finishRoute()
  await cleaned(fixture)
  expect(fixture.router.currentRoute.value.hash).toBe('#actor-fixture')
  expect(fixture.url().hash).toBe('#actor-fixture')
  expect(getEditorToken()).toBeNull()
  expect(text(fixture.root)).toContain('登录会话已失效')
  expect(text(fixture.root)).not.toContain('已打开测试场景')
  expect(fixture.fetcher).toHaveBeenCalledTimes(1)
})
