import { createRenderer, h, nextTick, reactive, type Component } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import NativeAssetLibrary from './NativeAssetLibrary.vue'
import NativeSceneEntry from './NativeSceneEntry.vue'
import AssetLibrary from './AssetLibrary.vue'
import { nativeCatalogFixture, nativeCatalogResponse } from './nativeAssets.fixture'
import { nativeAssetEntryTarget, nativeAssetEntryPath } from './nativeAssetEntry'

const calls = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(), useRouter: () => ({ push: calls.push }), onBeforeRouteLeave: vi.fn() }))
vi.mock('./AssetPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('./assetTypes', async original => { const { ref } = await import('vue'); return { ...await original<typeof import('./assetTypes')>(), useActorAssets: () => ({ assets: ref([]), loading: ref(false), error: ref(''), status: ref(''), load: vi.fn().mockResolvedValue(undefined) }) } })

type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; value?: unknown; options: Node[]; addEventListener(): void; removeEventListener(): void; focus(): void }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, addEventListener() {}, removeEventListener() {}, focus() {} })
const renderer = createRenderer<Node, Node>({
  createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp(n, key, _old, value) { n.props[key] = value; if (key === 'value') n.value = value },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
const all = (n: Node): Node[] => [n, ...n.children.flatMap(all)]
const text = (n: Node): string => n.text + n.children.map(text).join('')
const byLabel = (root: Node, label: string) => all(root).find(n => n.props['aria-label'] === label)!
const button = (root: Node, label: string) => all(root).find(n => n.type === 'button' && text(n).trim() === label)!
async function settle() { for (let i = 0; i < 8; i++) { await Promise.resolve(); await nextTick() } }
function mount(component: Component, initial: Record<string, unknown> = {}) {
  vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('window', { location: { search: '' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
  const root = node('root'), props = reactive(initial), bind = vi.fn(), choose = vi.fn()
  const app = renderer.createApp({ render: () => h(component, { ...props, onBind: bind, onChoose: choose }) }); app.mount(root); apps.push(app)
  return { root, props, bind, choose }
}
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals(); vi.clearAllMocks() })

it('资产库默认打开真实原生清单，来源筛选仍保留制作原件与候选素材', async () => {
  const catalog = nativeCatalogFixture(), fetcher = vi.fn().mockResolvedValue(nativeCatalogResponse(catalog)); vi.stubGlobal('fetch', fetcher)
  const value = mount(AssetLibrary); await settle()
  const source = byLabel(value.root, '资产库来源')
  expect(source).toBeTruthy()
  expect(source.options.map(n => n.props.value)).toEqual(['registered', 'native', 'source-model'])
  await vi.waitFor(() => expect(all(value.root).filter(n => n.props['data-testid'] === 'native-library-row')).toHaveLength(catalog.assets.length))
  expect(fetcher.mock.calls.every(call => String(call[0]).endsWith('/assets/native-source'))).toBe(true)
  expect(text(value.root)).toContain('原生引用不需要登记为 GLB')
  expect(text(value.root)).toContain('固定位置（4, 5, 6）')
  expect(text(value.root)).not.toContain('平台尚无已登记资产')
  source.props['onUpdate:modelValue']('registered'); await settle()
  expect(text(value.root)).toContain('平台尚无已登记资产')
  expect(all(value.root).filter(n => n.props['data-testid'] === 'native-library-row')).toEqual([])
})

it('原生列表搜索和分类后只交接所选精确来源，不发写请求', async () => {
  const catalog = nativeCatalogFixture(), fetcher = vi.fn().mockImplementation(async () => nativeCatalogResponse(catalog)); vi.stubGlobal('fetch', fetcher)
  const value = mount(NativeAssetLibrary, { kind: '', query: '', disabled: false }); await settle()
  await vi.waitFor(() => expect(all(value.root).filter(n => n.props['data-testid'] === 'native-library-row')).toHaveLength(catalog.assets.length))
  value.props.kind = 'vehicle'; await nextTick()
  const row = all(value.root).find(n => n.props['data-testid'] === 'native-library-row')!
  expect(all(value.root).filter(n => n.props['data-testid'] === 'native-library-row')).toHaveLength(1)
  row.props.onClick(); await nextTick(); button(value.root, '用此精确原生资产编排').props.onClick()
  expect(calls.push).toHaveBeenCalledWith(nativeAssetEntryPath(catalog, catalog.assets[0]!))
  expect(fetcher.mock.calls.every(call => !call[1]?.method || call[1].method === 'GET')).toBe(true)
  value.props.query = '不存在的原生对象'; await nextTick()
  expect(text(value.root)).toContain('没有匹配的原生资源')
})

it('编排交接重新核验来源，显式绑定地图后仍须选角色和实际出生点', async () => {
  const catalog = nativeCatalogFixture(), target = nativeAssetEntryTarget(new URL(nativeAssetEntryPath(catalog, catalog.assets[0]!), 'http://editor.invalid').search)!
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => nativeCatalogResponse(catalog)))
  const value = mount(NativeSceneEntry, { target, boundSourceSha256: '', boundMapName: '' }); await settle()
  expect(value.bind).not.toHaveBeenCalled(); expect(value.choose).not.toHaveBeenCalled()
  button(value.root, '绑定所选资产的同源地图').props.onClick(); expect(value.bind).not.toHaveBeenCalled()
  byLabel(value.root, '交接地图设计μ').props['onUpdate:modelValue'](.75); await nextTick()
  button(value.root, '绑定所选资产的同源地图').props.onClick()
  expect(value.bind).toHaveBeenCalledWith({ catalog, roadMu: .75 })
  expect(button(value.root, '添加所选精确原生资产').props.disabled).toBe(true)
  value.props.boundSourceSha256 = catalog.sourceSha256; value.props.boundMapName = catalog.source.mapName; await nextTick()
  byLabel(value.root, '交接对象角色').props['onUpdate:modelValue']('ego'); await nextTick()
  expect(button(value.root, '添加所选精确原生资产').props.disabled).toBe(true)
  byLabel(value.root, '交接实际出生点').props['onUpdate:modelValue'](7); await nextTick()
  button(value.root, '添加所选精确原生资产').props.onClick()
  expect(value.choose).toHaveBeenCalledWith({ catalog, asset: catalog.assets[0], role: 'ego', spawnIndex: 7 })
})

it('交接来源漂移阻断，无地图或Actor变更', async () => {
  const catalog = nativeCatalogFixture(), target = nativeAssetEntryTarget(new URL(nativeAssetEntryPath(catalog, catalog.assets[0]!), 'http://editor.invalid').search)!
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => nativeCatalogResponse({ ...catalog, sourceSha256: 'f'.repeat(64) })))
  const value = mount(NativeSceneEntry, { target }); await settle()
  await vi.waitFor(() => expect(text(value.root)).toContain('来源已变化'))
  expect(value.bind).not.toHaveBeenCalled(); expect(value.choose).not.toHaveBeenCalled()
  expect(button(value.root, '添加所选精确原生资产')).toBeUndefined()
})

it('目录服务失败明确显示原因，不显示空库或可编排入口', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 503, message: '当前原生来源不可用' }), { status: 503, headers: { 'Content-Type': 'application/json' } })))
  const value = mount(NativeAssetLibrary); await settle()
  await vi.waitFor(() => expect(text(value.root)).toContain('当前原生来源不可用'))
  expect(all(value.root).filter(n => n.props['data-testid'] === 'native-library-row')).toEqual([])
  expect(button(value.root, '用此精确原生资产编排')).toBeUndefined()
  expect(calls.push).not.toHaveBeenCalled()
})

it('地图原生灯要求显式静态角色，保留固定位置绑定；disabled时陈旧事件不提交', async () => {
  const catalog = nativeCatalogFixture(), target = nativeAssetEntryTarget(new URL(nativeAssetEntryPath(catalog, catalog.assets[2]!), 'http://editor.invalid').search)!
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => nativeCatalogResponse(catalog)))
  const value = mount(NativeSceneEntry, { target, boundSourceSha256: catalog.sourceSha256, boundMapName: catalog.source.mapName, disabled: false }); await settle()
  expect(byLabel(value.root, '交接实际出生点')).toBeUndefined()
  expect(button(value.root, '添加所选精确原生资产').props.disabled).toBe(true)
  byLabel(value.root, '交接对象角色').props['onUpdate:modelValue']('static'); await nextTick()
  value.props.disabled = true; await nextTick(); button(value.root, '添加所选精确原生资产').props.onClick()
  expect(value.choose).not.toHaveBeenCalled()
  value.props.disabled = false; await nextTick(); button(value.root, '添加所选精确原生资产').props.onClick()
  expect(value.choose).toHaveBeenCalledWith({ catalog, asset: catalog.assets[2], role: 'static', spawnIndex: -1 })
})
