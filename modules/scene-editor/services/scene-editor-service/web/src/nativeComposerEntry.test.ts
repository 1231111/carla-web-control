import { createRenderer, nextTick } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SceneComposer from './SceneComposer.vue'
import { bindNativeRoad, setRoad, type ComposerState } from './sceneComposer'
import { nativeCatalogFixture } from './nativeAssets.fixture'
import { nativeAssetEntryPath } from './nativeAssetEntry'
const calls = vi.hoisted(() => ({ prepare: vi.fn(), viewport: vi.fn(), nativeRoad: vi.fn(), save: vi.fn(), publish: vi.fn() }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(), useRouter: () => ({ push: vi.fn() }), onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn() }))
vi.mock('./nativeMapPreview', () => ({ loadNativeMapPreview: calls.nativeRoad }))
vi.mock('./SceneViewport.vue', () => ({ default: { props: ['actors', 'assets', 'road', 'nativeRoad', 'selectedIds', 'readonly', 'nativeActorIds'],
  render(this: any) { calls.viewport({ actors: this.actors, road: this.road, nativeRoad: this.nativeRoad }); return null }, methods: { fit() {}, focus() {}, cancel() {} } } }))
vi.mock('./sceneRoadBinding', () => ({ listSavedRoads: vi.fn().mockResolvedValue([]), loadSavedRoad: vi.fn(), deriveRoadFriction: vi.fn() }))
vi.mock('./sceneDocumentApi', () => ({ listComposerScenes: vi.fn(), listComposerVersions: vi.fn(), loadComposerDocument: vi.fn(), saveComposerDocument: calls.save, publishComposerDocument: calls.publish, saveComposerAsNew: vi.fn() }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), getAssetVersion: vi.fn(), loadAssetBytes: vi.fn(), useActorAssets: () => ({ assets: { value: [] }, loading: { value: false }, error: { value: '' }, load: vi.fn() }) }))
vi.mock('./sceneRoadTransfer', () => ({ prepareComposerRoadTransfer: calls.prepare, applyComposerRoadTransfer: vi.fn() }))
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; value?: unknown; options: Node[]; addEventListener(): void; removeEventListener(): void; focus(): void }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, addEventListener() {}, removeEventListener() {}, focus() {} })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, value); return [value, value] },
  createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp(n, key, _old, value) { n.props[key] = value; if (key === 'value') n.value = value },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
const all = (n: Node, type?: string): Node[] => [n, ...n.children.flatMap(child => all(child))].filter(row => !type || row.type === type)
const text = (n: Node): string => n.text + n.children.map(text).join('')
const button = (root: Node, label: string) => all(root).find(n => n.type === 'button' && text(n).trim() === label)!
async function settle() { for (let i = 0; i < 8; i++) { await Promise.resolve(); await nextTick() } }
async function click(root: Node, label: string) { button(root, label).props.onClick(); await settle() }
function mount(_component: unknown, _props: object) { const root = node('root'), app = renderer.createApp(SceneComposer); app.mount(root); apps.push(app); return root }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }
beforeEach(() => { calls.prepare.mockReset().mockResolvedValue(null); calls.viewport.mockReset(); calls.nativeRoad.mockReset().mockRejectedValue(new Error('软件夹具未配置原生道路预览')); calls.save.mockReset(); calls.publish.mockReset(); vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('window', { location: { search: '' }, addEventListener: vi.fn(), removeEventListener: vi.fn() }) })
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

it('资产库pin交接在真实编排中不自动改文档，明确地图、角色与出生点后才新增对象', async () => {
  const catalog = nativeCatalogFixture()
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: catalog }), { headers: { 'Content-Type': 'application/json' } })))
  window.location.search = new URL(nativeAssetEntryPath(catalog, catalog.assets[0]!), 'http://editor.invalid').search
  let state!: ComposerState
  calls.prepare.mockImplementationOnce(async value => { state = value; return null })
  const root = mount(SceneComposer, {}); await settle()
  await vi.waitFor(() => expect(all(root).some(row => row.props['aria-label'] === '交接地图设计μ')).toBe(true))
  expect(state.road).toBeNull(); expect(state.actors).toEqual([])
  all(root).find(row => row.props['aria-label'] === '交接地图设计μ')!.props['onUpdate:modelValue'](.8)
  await click(root, '绑定所选资产的同源地图'); await settle()
  expect(state.provenance.sourceSha256).toBe(catalog.sourceSha256)
  expect(state.road).toMatchObject({ source: 'carla-map', mapName: catalog.source.mapName })
  expect(state.actors).toEqual([])
  all(root).find(row => row.props['aria-label'] === '交接对象角色')!.props['onUpdate:modelValue']('ego')
  all(root).find(row => row.props['aria-label'] === '交接实际出生点')!.props['onUpdate:modelValue'](7); await settle()
  await click(root, '添加所选精确原生资产'); await settle()
  expect(state.actors).toHaveLength(1)
  expect(state.actors[0]).toMatchObject({ assetId: catalog.assets[0]!.assetId, assetDigest: catalog.assets[0]!.assetDigest, role: 'ego', pose: catalog.source.spawnPoints[0]!.poseENU })
  expect(all(root).some(row => row.props['aria-label'] === '资产库精确原生交接')).toBe(false)
  expect(calls.save).not.toHaveBeenCalled(); expect(calls.publish).not.toHaveBeenCalled()
})

it('原生预览先核目录来源再加载精确世界路网，切换后迟到回执不恢复旧道路', async () => {
  const catalog = nativeCatalogFixture(), waiting = deferred<any>()
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: catalog }), { headers: { 'Content-Type': 'application/json' } })))
  let state!: ComposerState
  calls.prepare.mockImplementationOnce(async value => { state = value; return null })
  calls.nativeRoad.mockReturnValue(waiting.promise)
  mount(SceneComposer, {}); await settle()
  bindNativeRoad(state, catalog, .8); await settle()
  await vi.waitFor(() => expect(calls.nativeRoad).toHaveBeenCalledWith({ sourceSha256: catalog.sourceSha256, mapName: catalog.source.mapName,
    worldId: catalog.source.worldId, opendriveSha256: catalog.source.opendriveSha256 }, expect.any(AbortSignal)))
  const previousSignal = calls.nativeRoad.mock.calls[0]![1] as AbortSignal
  setRoad(state, { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'AnotherTown', roadMu: .7, segments: [] }); await settle()
  waiting.resolve({ contractVersion: 'aw-hil.native-map-preview/1', sourceSha256: catalog.sourceSha256, mapName: catalog.source.mapName })
  await settle()
  expect(previousSignal.aborted).toBe(true)
  expect(calls.viewport.mock.lastCall?.[0].nativeRoad).toBeNull()
})

it('真实预览读回仅安装同源路网并显示ready，目录漂移后清除旧预览且不请求替代世界', async () => {
  const catalog = nativeCatalogFixture(), preview = { contractVersion: 'aw-hil.native-map-preview/1', sourceSha256: catalog.sourceSha256,
    mapName: catalog.source.mapName, worldId: catalog.source.worldId, opendriveSha256: catalog.source.opendriveSha256, preview: { roads: [] } }
  let live = catalog, state!: ComposerState
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: live }), { headers: { 'Content-Type': 'application/json' } })))
  calls.prepare.mockImplementationOnce(async value => { state = value; return null })
  calls.nativeRoad.mockResolvedValue(preview)
  const root = mount(SceneComposer, {}); await settle(); bindNativeRoad(state, catalog, .8); await settle()
  await vi.waitFor(() => expect(calls.viewport.mock.lastCall?.[0].nativeRoad).toEqual(preview))
  expect(text(root)).toContain('原生行驶车道采样（含高程）已读回')
  expect(calls.viewport.mock.lastCall?.[0].road).toBeNull()
  calls.nativeRoad.mockClear(); live = { ...catalog, sourceSha256: 'f'.repeat(64) }
  setRoad(state, { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'OtherTown', roadMu: .7, segments: [] }); await settle()
  await vi.waitFor(() => expect(text(root)).toContain('原生地图来源已漂移'))
  expect(calls.viewport.mock.lastCall?.[0].nativeRoad).toBeNull()
  expect(calls.nativeRoad).not.toHaveBeenCalled()
})

