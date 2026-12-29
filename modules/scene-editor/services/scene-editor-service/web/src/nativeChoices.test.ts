import { createRenderer, h, nextTick, reactive, type Component } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import NativeAssetChoice from './NativeAssetChoice.vue'
import NativeMapChoice from './NativeMapChoice.vue'
import { nativeCatalogFixture, nativeCatalogResponse } from './nativeAssets.fixture'

type Node = { type: string; tagName: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; addEventListener(): void; removeEventListener(): void }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(value => value.type === 'option') }, addEventListener() {}, removeEventListener() {} })
const renderer = createRenderer<Node, Node>({
  createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (value, text) => { value.text = text }, setElementText: (value, text) => { value.text = text; value.children = [] },
  parentNode: value => value.parent ?? null, nextSibling: value => value.parent?.children[value.parent.children.indexOf(value) + 1] ?? null,
  insert(value, parent, before) { if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1); value.parent = parent; const index = before ? parent.children.indexOf(before) : -1; parent.children.splice(index < 0 ? parent.children.length : index, 0, value) },
  remove(value) { if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1) },
  patchProp(value, key, _old, next) { value.props[key] = next; if (key === 'value') value.value = next; if (key === 'multiple') value.multiple = !!next },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
function all(value: Node): Node[] { return [value, ...value.children.flatMap(all)] }
const text = (value: Node): string => value.text + value.children.map(text).join('')
function byLabel(root: Node, label: string) { const value = all(root).find(value => value.props['aria-label'] === label); expect(!!value, label).toBe(true); return value! }
function button(root: Node, label: string) { const value = all(root).find(value => value.type === 'button' && text(value).trim() === label); expect(!!value, label).toBe(true); return value! }
async function edit(root: Node, label: string, value: unknown) { byLabel(root, label).props['onUpdate:modelValue'](value); await nextTick() }
async function settle() { await Promise.resolve(); await Promise.resolve(); await nextTick() }
function mount(component: Component, initial: Record<string, unknown> = {}) {
  vi.stubGlobal('document', { activeElement: null })
  const root = node('root'), props = reactive(initial), choose = vi.fn(), bind = vi.fn()
  const app = renderer.createApp({ render: () => h(component, { ...props, onChoose: choose, onBind: bind }) })
  app.mount(root); apps.push(app); return { root, app, props, choose, bind }
}
async function ready(root: Node, label: string) { await vi.waitFor(() => expect(all(root).some(value => value.props['aria-label'] === label)).toBe(true)) }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(accept => { resolve = accept }); return { promise, resolve } }
afterEach(() => { for (const app of apps.splice(0)) app.unmount(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('原生资产子组件真实读取目录，必须明确角色与实际出生点，再发精确内容引用', async () => {
  const catalog = nativeCatalogFixture(), fetcher = vi.fn().mockResolvedValue(nativeCatalogResponse(catalog))
  vi.stubGlobal('fetch', fetcher)
  const value = mount(NativeAssetChoice); await ready(value.root, '选择原生资产')
  expect(text(value.root)).toContain('原生位姿标记，无 GLB 模型预览')
  await edit(value.root, '选择原生资产', catalog.assets[0]!.assetId)
  const use = button(value.root, '使用原生精确引用')
  expect(use.props.disabled).toBe(true); use.props.onClick(); expect(value.choose).not.toHaveBeenCalled()
  await edit(value.root, '原生对象角色', 'ego')
  expect(button(value.root, '使用原生精确引用').props.disabled).toBe(true)
  await edit(value.root, '原生地图出生点', 999)
  button(value.root, '使用原生精确引用').props.onClick(); expect(value.choose).not.toHaveBeenCalled()
  await edit(value.root, '原生地图出生点', 7)
  button(value.root, '使用原生精确引用').props.onClick()
  expect(value.choose).toHaveBeenCalledWith({ catalog, asset: catalog.assets[0], role: 'ego', spawnIndex: 7 })
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls[0]![0]).toBe('/api/v1/scene-editor/assets/native-source')
})

it('无实际出生点的蓝图不能选用，不补零坐标；地图对象使用其真实绑定', async () => {
  const catalog = nativeCatalogFixture(); catalog.source.spawnPoints = []
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(nativeCatalogResponse(catalog)))
  const value = mount(NativeAssetChoice); await ready(value.root, '选择原生资产')
  await edit(value.root, '选择原生资产', catalog.assets[0]!.assetId); await edit(value.root, '原生对象角色', 'ego')
  expect(button(value.root, '使用原生精确引用').props.disabled).toBe(true)
  button(value.root, '使用原生精确引用').props.onClick(); expect(value.choose).not.toHaveBeenCalled()
  await edit(value.root, '选择原生资产', catalog.assets[2]!.assetId); await edit(value.root, '原生对象角色', 'static')
  expect(button(value.root, '使用原生精确引用').props.disabled).toBe(false)
  button(value.root, '使用原生精确引用').props.onClick()
  expect(value.choose).toHaveBeenCalledWith({ catalog, asset: catalog.assets[2], role: 'static', spawnIndex: -1 })
})

it('绑定角色不允许静态原生对象伪装主车，disabled期间的在途控件事件不选择', async () => {
  const catalog = nativeCatalogFixture()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(nativeCatalogResponse(catalog)))
  const value = mount(NativeAssetChoice, { role: 'ego', disabled: false }); await ready(value.root, '选择原生资产')
  await edit(value.root, '选择原生资产', catalog.assets[2]!.assetId)
  expect(button(value.root, '使用原生精确引用').props.disabled).toBe(true)
  await edit(value.root, '选择原生资产', catalog.assets[0]!.assetId); await edit(value.root, '原生地图出生点', 7)
  value.props.disabled = true; await nextTick()
  button(value.root, '使用原生精确引用').props.onClick(); expect(value.choose).not.toHaveBeenCalled()
})

it('原生地图组件要求显式设计μ，原样发同来源地图/天气，不把设计值说成材料回读', async () => {
  const catalog = nativeCatalogFixture()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(nativeCatalogResponse(catalog)))
  const value = mount(NativeMapChoice); await ready(value.root, '原生地图路面设计μ')
  expect(text(value.root)).toContain('绑定后按同一来源读取真实路网预览')
  expect(text(value.root)).toContain('非原生回读')
  for (const invalid of ['', .09, .91, NaN]) {
    await edit(value.root, '原生地图路面设计μ', invalid)
    button(value.root, '绑定此原生地图').props.onClick(); await nextTick()
    expect(value.bind).not.toHaveBeenCalled()
    expect(text(value.root)).toContain('请明确填写0.1至0.9')
  }
  await edit(value.root, '原生地图路面设计μ', .45)
  button(value.root, '绑定此原生地图').props.onClick()
  expect(value.bind).toHaveBeenCalledWith({ catalog, roadMu: .45 })
  expect(catalog.source.weather.cloudiness).toBe(10)
})

it.each([NativeAssetChoice, NativeMapChoice])('原生来源失败时子组件显示阻断，不发选择事件或替代预览', async component => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 503, message: '原生来源不可读' }), { status: 503, headers: { 'Content-Type': 'application/json' } })))
  const value = mount(component)
  await vi.waitFor(() => expect(text(value.root)).toContain('原生来源不可读'))
  expect(value.choose).not.toHaveBeenCalled(); expect(value.bind).not.toHaveBeenCalled()
  expect(all(value.root).some(value => value.props['aria-label'] === '选择原生资产')).toBe(false)
  expect(all(value.root).some(value => value.props['aria-label'] === '原生地图路面设计μ')).toBe(false)
})

it('重新读取取消旧目录，迟到旧来源不能覆盖新目录', async () => {
  const first = deferred<Response>(), second = nativeCatalogFixture()
  second.sourceSha256 = '4'.repeat(64); second.source.worldId = '102'; second.assets[2]!.nativeBinding!.worldId = '102'
  const fetcher = vi.fn().mockReturnValueOnce(first.promise).mockResolvedValueOnce(nativeCatalogResponse(second))
  vi.stubGlobal('fetch', fetcher)
  const value = mount(NativeAssetChoice); await settle()
  const oldSignal = fetcher.mock.calls[0]![1].signal as AbortSignal
  button(value.root, '重新读取原生目录').props.onClick(); await ready(value.root, '选择原生资产')
  expect(oldSignal.aborted).toBe(true)
  first.resolve(nativeCatalogResponse()); await settle()
  expect(text(value.root)).toContain(second.sourceSha256)
  expect(text(value.root)).toContain('世界 102')
  expect(value.choose).not.toHaveBeenCalled()
})

it.each([NativeAssetChoice, NativeMapChoice])('卸载取消目录请求，迟到目录不触发选择', async component => {
  const pending = deferred<Response>(), fetcher = vi.fn().mockReturnValue(pending.promise)
  vi.stubGlobal('fetch', fetcher)
  const value = mount(component); await settle()
  const signal = fetcher.mock.calls[0]![1].signal as AbortSignal
  value.app.unmount(); apps.splice(apps.indexOf(value.app), 1)
  expect(signal.aborted).toBe(true)
  pending.resolve(nativeCatalogResponse()); await settle()
  expect(value.choose).not.toHaveBeenCalled(); expect(value.bind).not.toHaveBeenCalled()
})
