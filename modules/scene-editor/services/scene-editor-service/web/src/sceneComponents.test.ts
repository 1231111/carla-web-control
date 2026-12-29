import { createRenderer, h, nextTick, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ActorEditorDialog from './ActorEditorDialog.vue'
import SceneSettingsDialog from './SceneSettingsDialog.vue'
import SceneRoadPicker from './SceneRoadPicker.vue'
import AssetSelectionDialog from './AssetSelectionDialog.vue'
import OpenSceneDialog from './OpenSceneDialog.vue'
import SceneComposer from './SceneComposer.vue'
import { acknowledgeComposerSave, addNativeActor, bindNativeRoad, composerDraft, snapshot, editScene, installReadOnlySource, setRoad, type ComposerState, type SceneActor } from './sceneComposer'
import { nativeCatalogFixture } from './nativeAssets.fixture'
import { ROAD_DRAG_MIME } from './roadDragTransfer'
import { ACTOR_DRAG_MIME } from './actorDragTransfer'
import { asset as renderAsset } from './sceneViewport.fixture'
const routeHooks = vi.hoisted(() => ({ push: vi.fn(), leave: [] as Array<(to: { fullPath: string }) => Promise<boolean>>, update: [] as Array<(to: { fullPath: string }, from: { fullPath: string }) => Promise<boolean>> }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(),
  useRouter: () => ({ push: routeHooks.push }),
  onBeforeRouteLeave: (callback: typeof routeHooks.leave[number]) => routeHooks.leave.push(callback),
  onBeforeRouteUpdate: (callback: typeof routeHooks.update[number]) => routeHooks.update.push(callback) }))
const calls = vi.hoisted(() => ({ roads: vi.fn(), road: vi.fn(), derive: vi.fn(), asset: vi.fn(), bytes: vi.fn(), dropPoint: vi.fn(), scenes: vi.fn(), versions: vi.fn(), loadDocument: vi.fn(), saveDocument: vi.fn(), publishDocument: vi.fn(), loadCatalog: vi.fn(), prepareTransfer: vi.fn(), applyTransfer: vi.fn(), viewportProps: vi.fn() }))
vi.mock('./SceneViewport.vue', () => ({ default: { props: ['actors', 'assets', 'road', 'selectedIds', 'readonly', 'nativeActorIds'],
  emits: ['error', 'select', 'poses', 'route'],
  render(this: any) { calls.viewportProps({ actors: this.actors, road: this.road, selectedIds: this.selectedIds, readonly: this.readonly, nativeActorIds: this.nativeActorIds, error: (message: string) => this.$emit('error', message) }); return null },
  methods: { fit() {}, focus() {}, cancel() {}, dropPoint: calls.dropPoint } } }))
vi.mock('./sceneRoadBinding', () => ({ listSavedRoads: calls.roads, loadSavedRoad: calls.road, deriveRoadFriction: calls.derive }))
vi.mock('./sceneDocumentApi', () => ({ listComposerScenes: calls.scenes, listComposerVersions: calls.versions,
  loadComposerDocument: calls.loadDocument, saveComposerDocument: calls.saveDocument, publishComposerDocument: calls.publishDocument, saveComposerAsNew: vi.fn() }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), getAssetVersion: calls.asset, loadAssetBytes: calls.bytes,
  useActorAssets: () => ({ assets: { value: [] }, loading: { value: false }, error: { value: '' }, load: calls.loadCatalog }) }))
vi.mock('./sceneRoadTransfer', () => ({ prepareComposerRoadTransfer: calls.prepareTransfer, applyComposerRoadTransfer: calls.applyTransfer }))

// Vue's custom renderer exercises component handlers/reactivity without introducing a DOM dependency.
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, value); return [value, value] },
  createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp: (n, key, _old, value) => { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
})
const mounted: ReturnType<typeof renderer.createApp>[] = []
function mount(component: Component, props: Record<string, unknown>) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); mounted.push(app); return root }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
function button(root: Node, label: string) { const found = all(root, 'button').find(row => text(row).trim() === label); expect(found, label).toBeTruthy(); return found! }
async function click(root: Node, label: string) { button(root, label).props.onClick(); await nextTick() }
async function settle() { await Promise.resolve(); await Promise.resolve(); await nextTick(); await Promise.resolve(); await nextTick() }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }
const actor: SceneActor = { id: 'actor-one', name: '测试车', kind: 'vehicle', role: 'ego', assetId: 'asset-one', assetVersion: 1, blueprintId: 'vehicle.fixture', pose: { x: 1, y: 2, z: 0, yawDeg: 10 }, speedMps: 2, route: [], behaviors: [] }
beforeEach(() => {
  routeHooks.leave.length = 0; routeHooks.update.length = 0
  routeHooks.push.mockReset()
  calls.prepareTransfer.mockReset().mockResolvedValue(null); calls.applyTransfer.mockReset()
  calls.saveDocument.mockReset()
  calls.publishDocument.mockReset()
  calls.viewportProps.mockReset()
  calls.derive.mockReset()
  calls.bytes.mockReset().mockResolvedValue(new Uint8Array([1,2,3]))
  calls.dropPoint.mockReset().mockReturnValue({x:12.5,y:-7.25,z:0})
  vi.stubGlobal('document', { activeElement: null })
  vi.stubGlobal('window', { location: { search: '' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
})

it('实际道路/资产选择流程建立同一原生制作文档，保存发布仍走原API且不加载GLB或考试重发布', async () => {
  const catalog = nativeCatalogFixture()
  const fetcher = vi.fn(async (_path: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: 0, data: catalog }), { headers: { 'Content-Type': 'application/json' } }))
  vi.stubGlobal('fetch', fetcher)
  calls.roads.mockReset().mockResolvedValue([]); calls.asset.mockReset(); calls.bytes.mockReset()
  let state!: ComposerState
  calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
  const root = mount(SceneComposer, {}); await settle()
  await click(root, '选择真实道路')
  all(root, 'select').find(row => row.props['aria-label'] === '道路来源')!.props.onChange({ target: { value: 'native' } })
  await vi.waitFor(() => expect(all(root, 'input').some(row => row.props['aria-label'] === '原生地图路面设计μ')).toBe(true))
  all(root, 'input').find(row => row.props['aria-label'] === '原生地图路面设计μ')!.props['onUpdate:modelValue'](.8)
  await click(root, '绑定此原生地图'); await settle()
  expect(state.road).toMatchObject({ source: 'carla-map', mapName: catalog.source.mapName, roadMu: .8 })
  expect(state.provenance.sourceSha256).toBe(catalog.sourceSha256)
  await click(root, '添加真实资产')
  all(root, 'select').find(row => row.props['aria-label'] === '参与者资产来源')!.props['onUpdate:modelValue']('native')
  await vi.waitFor(() => expect(all(root, 'select').some(row => row.props['aria-label'] === '选择原生资产')).toBe(true))
  all(root, 'select').find(row => row.props['aria-label'] === '选择原生资产')!.props['onUpdate:modelValue'](catalog.assets[0]!.assetId); await settle()
  all(root, 'select').find(row => row.props['aria-label'] === '原生对象角色')!.props['onUpdate:modelValue']('ego')
  all(root, 'select').find(row => row.props['aria-label'] === '原生地图出生点')!.props['onUpdate:modelValue'](7); await settle()
  await click(root, '使用原生精确引用'); await settle()
  expect(state.actors).toHaveLength(1)
  expect(state.actors[0]).toMatchObject({ assetId: catalog.assets[0]!.assetId, assetVersion: 1, assetDigest: catalog.assets[0]!.assetDigest, pose: catalog.source.spawnPoints[0]!.poseENU })
  expect(calls.viewportProps.mock.lastCall?.[0].nativeActorIds).toEqual([state.actors[0]!.id])
  expect(calls.viewportProps.mock.lastCall?.[0].road).toBeNull()
  expect(calls.asset).not.toHaveBeenCalled(); expect(calls.bytes).not.toHaveBeenCalled()
  all(root, 'select').find(row => row.props['aria-label'] === '选择剧本模板')!.props.onChange({ target: { value: 'custom' } }); await settle()
  expect(state.script?.events).toEqual([])
  expect(state.script?.evaluations[0]).toMatchObject({ id: 'collision-zero', threshold: 0, required: true })
  expect(text(root)).toContain('native_vut_double_control')
  expect(text(root)).toContain('task.route')
  const expected = snapshot(state), digest = 'f'.repeat(64)
  calls.saveDocument.mockImplementationOnce(async (draft: ComposerState) => { acknowledgeComposerSave(draft, expected, 'native-editor-scene', digest); return { sha256: digest } })
  await click(root, '保存并读回'); await settle()
  calls.publishDocument.mockImplementationOnce(async (draft: ComposerState) => ({ scenarioId: draft.session.scenarioId, versionId: 'native-editor-v2', version: 'v2', document: snapshot(draft), sha256: digest }))
  await click(root, '发布不可变版本'); await click(root, '发布并读回版本'); await settle()
  expect(calls.saveDocument).toHaveBeenCalledOnce(); expect(calls.publishDocument).toHaveBeenCalledOnce()
  expect(calls.publishDocument.mock.calls[0]![0].session.scenarioId).toBe('native-editor-scene')
  expect(snapshot(state)).toEqual(expected)
  expect(text(root)).toContain('native-editor-v2')
  expect(all(root).find(row => row.props['aria-label'] === '场景保存发布读回')).toBeTruthy()
  expect(text(root)).toContain('已保存草稿摘要：' + digest)
  expect(text(root)).toContain('NATIVE_DEFAULTS')
  expect(fetcher.mock.calls.every(call => !String(call[0]).includes('/exam/'))).toBe(true)
  await click(root, '文件'); await click(root, '新建'); await settle()
  expect(text(root)).not.toContain('native-editor-v2')
  expect(all(root).some(row => row.props['aria-label'] === '场景保存发布读回')).toBe(false)
})

it.each(['属性面板', '详细对象编辑'])('%s从空路线创建两点、应用并由真实文档API标准化保存读回，不把航向混入Point', async mode => {
  const catalog = nativeCatalogFixture(), base = '/api/v1/scene-editor/documents', digest = 'd'.repeat(64)
  const api = await vi.importActual<typeof import('./sceneDocumentApi')>('./sceneDocumentApi')
  let state!: ComposerState, saved: ReturnType<typeof snapshot> | undefined
  const requests: Array<{ path: string; method: string }> = []
  const reply = (data: unknown) => new Response(JSON.stringify({ code: 0, data }), { headers: { 'Content-Type': 'application/json' } })
  const receipt = () => ({ contract: 'aw-hil.scene-document/1', document: saved, sha256: digest, scenarioId: 'route-ui-scene', versionId: 'route-ui-v1', version: 'v1', readOnly: true, engineVerified: false, warnings: [], storageVerified: true })
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input), method = init.method || 'GET'; requests.push({ path, method })
    if (path === '/api/v1/scene-editor/assets/native-source') return reply(catalog)
    if (path === base + '/validate') return reply({ contract: 'aw-hil.scene-document/1', document: JSON.parse(String(init.body)), sha256: digest })
    if (path === base && method === 'POST') { saved = JSON.parse(String(init.body)).document; return reply(receipt()) }
    if (path === base + '/route-ui-scene/versions/route-ui-v1' && method === 'GET') return reply(receipt())
    throw new Error('Unexpected software transport request ' + method + ' ' + path)
  }))
  calls.roads.mockReset().mockResolvedValue([]); calls.asset.mockReset(); calls.bytes.mockReset()
  calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
  const root = mount(SceneComposer, {}); await settle()
  await click(root, '选择真实道路')
  all(root, 'select').find(row => row.props['aria-label'] === '道路来源')!.props.onChange({ target: { value: 'native' } })
  await vi.waitFor(() => expect(all(root, 'input').some(row => row.props['aria-label'] === '原生地图路面设计μ')).toBe(true))
  all(root, 'input').find(row => row.props['aria-label'] === '原生地图路面设计μ')!.props['onUpdate:modelValue'](.8)
  await click(root, '绑定此原生地图'); await settle()
  for (const [role, spawn] of [['ego', 7], ['traffic', 9]] as const) {
    await click(root, '添加真实资产')
    all(root, 'select').find(row => row.props['aria-label'] === '参与者资产来源')!.props['onUpdate:modelValue']('native')
    await vi.waitFor(() => expect(all(root, 'select').some(row => row.props['aria-label'] === '选择原生资产')).toBe(true))
    all(root, 'select').find(row => row.props['aria-label'] === '选择原生资产')!.props['onUpdate:modelValue'](catalog.assets[0]!.assetId); await settle()
    all(root, 'select').find(row => row.props['aria-label'] === '原生对象角色')!.props['onUpdate:modelValue'](role)
    all(root, 'select').find(row => row.props['aria-label'] === '原生地图出生点')!.props['onUpdate:modelValue'](spawn); await settle()
    await click(root, '使用原生精确引用'); await settle()
  }
  const npcId = state.actors.find(row => row.role === 'traffic')!.id
  expect(state.actors.find(row => row.id === npcId)!.route).toEqual([])
  const inspector = () => all(root, 'aside').find(row => row.props['aria-label'] === '剧本属性')!
  const points = [{ x: 30, y: 40, z: .5 }, { x: 50, y: 42, z: .5 }]
  if (mode === '属性面板') {
    await click(inspector(), '添加路线点'); await click(inspector(), '添加路线点')
    expect(button(inspector(), '应用参与者修改').props.disabled).toBe(false)
    for (const [i, point] of points.entries()) for (const key of ['x', 'y', 'z'] as const)
      all(inspector(), 'input').find(row => row.props['aria-label'] === `路线点${i + 1}${key}`)!.props['onUpdate:modelValue'](point[key])
    all(all(inspector(), 'label').find(row => text(row).startsWith('初始速度'))!, 'input')[0]!.props['onUpdate:modelValue'](2)
    all(inspector(), 'div').find(row => row.props.onInput)!.props.onInput({}); await settle()
    await click(inspector(), '应用参与者修改')
  } else {
    await click(inspector(), '详细对象编辑')
    const dialog = () => all(root, 'section').find(row => row.props['aria-labelledby'] === 'actor-title')!
    all(all(dialog(), 'label').find(row => text(row).startsWith('初始速度'))!, 'input')[0]!.props['onUpdate:modelValue'](2)
    all(dialog(), 'button').find(row => text(row).startsWith('路线点'))!.props.onClick(); await settle()
    await click(dialog(), '添加当前位置'); await click(dialog(), '添加当前位置')
    const rows = all(dialog(), 'div').filter(row => row.props.class === 'point-row')
    for (const [i, point] of points.entries()) for (const [j, key] of (['x', 'y', 'z'] as const).entries())
      all(rows[i]!, 'input')[j]!.props['onUpdate:modelValue'](point[key])
    await click(dialog(), '应用修改')
  }
  await settle()
  expect(state.actors.find(row => row.id === npcId)!.route).toEqual(points)
  expect(state.actors.find(row => row.id === npcId)!.pose.yawDeg).toBe(-20)
  if (mode === '属性面板') {
    expect(button(inspector(), '应用参与者修改').props.disabled).toBe(true)
    await click(inspector(), '删'); await click(inspector(), '删')
    expect(button(inspector(), '应用参与者修改').props.disabled).toBe(false)
    await click(inspector(), '应用参与者修改'); await settle()
    expect(state.actors.find(row => row.id === npcId)!.route).toEqual([])
    await click(root, '撤销'); await settle()
    expect(state.actors.find(row => row.id === npcId)!.route).toEqual(points)
  }
  all(root, 'select').find(row => row.props['aria-label'] === '选择剧本模板')!.props.onChange({ target: { value: 'custom' } }); await settle()
  await click(inspector(), '事件'); await click(inspector(), '添加事件')
  all(all(inspector(), 'label').find(row => text(row).startsWith('动作'))!, 'select')[0]!.props.onChange({ target: { value: 'set-speed' } }); await settle()
  await click(inspector(), '应用剧本修改'); await settle()
  const expected = snapshot(state)
  expect(expected.actors.find(row => row.id === npcId)!.route).toEqual(points)
  expect(expected.script?.events[0]).toMatchObject({ actorId: npcId, trigger: { type: 'time', value: 0 }, action: { type: 'set-speed', speedMps: 0 } })
  calls.saveDocument.mockImplementationOnce(api.saveComposerDocument)
  await click(root, '保存并读回'); await settle()
  await vi.waitFor(() => expect(state.session.status).toBe('saved'))
  expect(saved).toEqual(expected)
  expect(requests.filter(row => row.path.startsWith(base))).toEqual([
    { path: base + '/validate', method: 'POST' }, { path: base, method: 'POST' },
    { path: base + '/route-ui-scene/versions/route-ui-v1', method: 'GET' },
  ])
  expect(state.session.savedDocument).toEqual(expected)
  expect(state.actors.find(row => row.id === npcId)!.route.every(point => Object.keys(point).sort().join(',') === 'x,y,z')).toBe(true)
  expect(calls.asset).not.toHaveBeenCalled(); expect(calls.bytes).not.toHaveBeenCalled()
})

describe('Actor资源真实原件拖入编排', () => {
  function drag(record = renderAsset(), role = 'static', mime = ACTOR_DRAG_MIME) {
    return { dataTransfer: { types: [mime], getData: vi.fn(() => JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', assetId: record.assetId, version: record.version, role, sourceSha256: record.source.sha256 })), dropEffect: 'none' }, clientX: 531, clientY: 217, preventDefault: vi.fn(), stopPropagation: vi.fn(), target: { closest: () => null } }
  }
  function zone(root: Node) { return all(root, 'div').find(row => row.props['aria-label'] === '道路拖入画布')! }
  async function composer() {
    let state!: ComposerState
    calls.asset.mockReset(); calls.road.mockReset()
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle(); return { root, state }
  }
  it.each(['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle', 'road-marking'] as const)('%s精确版本和原件读回后在射线ENU落点单次创建，可撤销重做', async kind => {
    const { root, state } = await composer(), record = { ...renderAsset(), kind }
    const role = ['traffic-light', 'obstacle', 'road-marking'].includes(kind) ? 'static' : 'traffic'
    calls.asset.mockResolvedValueOnce(record)
    const event = drag(record, role); zone(root).props.onDragover(event); await settle()
    expect(event.dataTransfer.getData).not.toHaveBeenCalled(); expect(event.dataTransfer.dropEffect).toBe('copy')
    await zone(root).props.onDrop(event); await settle()
    expect(calls.dropPoint).toHaveBeenCalledWith(531,217)
    expect(calls.asset).toHaveBeenCalledOnce(); expect(calls.asset).toHaveBeenCalledWith(record.assetId,record.version,expect.any(AbortSignal))
    expect(calls.bytes).toHaveBeenCalledWith(record,expect.any(AbortSignal))
    expect(state.actors).toHaveLength(1); expect(state.actors[0]!.kind).toBe(kind); expect(state.actors[0]!.pose).toEqual({x:12.5,y:-7.25,z:0,yawDeg:0})
    expect(state.undo).toHaveLength(1); await click(root,'撤销'); expect(state.actors).toHaveLength(0)
    await click(root,'重做'); expect(state.actors[0]!.pose).toEqual({x:12.5,y:-7.25,z:0,yawDeg:0})
  })
  it.each(['point','readonly','unknown','migration','properties'] as const)('%s不满足放置条件时不读取资产、不猜默认坐标',async blocked=>{
    const {root,state}=await composer()
    if(blocked==='point')calls.dropPoint.mockReturnValue(null)
    if(blocked==='readonly')state.session.readOnly=true
    if(blocked==='unknown')state.session.status='unknown'
    if(blocked==='migration')state.session.mode='migration'
    if(blocked==='properties'){const inspector=all(root,'aside').find(row=>row.props['aria-label']==='剧本属性')!;all(inspector,'div').find(row=>row.props.onInput)!.props.onInput()}
    await settle();await zone(root).props.onDrop(drag());await settle()
    expect(calls.asset).not.toHaveBeenCalled();expect(calls.bytes).not.toHaveBeenCalled();expect(state.actors).toHaveLength(0)
  })
  it.each(['identity','sha','unavailable','frame','bytes','role'] as const)('%s核验失败保留草稿，不创建替身Actor',async failed=>{
    const {root,state}=await composer(),record=renderAsset(),returned=structuredClone(record)
    if(failed==='identity')returned.version++
    if(failed==='sha')returned.source.sha256='e'.repeat(64)
    if(failed==='unavailable')returned.available=false
    if(failed==='frame')returned.frameDeclaration=undefined
    if(failed==='bytes')calls.bytes.mockRejectedValueOnce(new Error('测试注入：GLB原件摘要错误'))
    calls.asset.mockResolvedValueOnce(returned)
    await zone(root).props.onDrop(drag(record,failed==='role'?'traffic':'static'));await settle()
    expect(state.actors).toHaveLength(0);expect(state.undo).toHaveLength(0)
  })
  it('Actor坏引用/混合MIME和控件落点不请求，落点不在GLB读取前被像素值替代',async()=>{
    const {root,state}=await composer()
    const invalid=drag();invalid.dataTransfer.getData=vi.fn(()=>'{"schemaVersion":"aw-hil.actor-drag/1"}')
    await zone(root).props.onDrop(invalid)
    const mixed=drag();mixed.dataTransfer.types.push(ROAD_DRAG_MIME);await zone(root).props.onDrop(mixed)
    const control=drag();control.target.closest=()=>({}) as any;await zone(root).props.onDrop(control)
    expect(calls.asset).not.toHaveBeenCalled();expect(calls.bytes).not.toHaveBeenCalled();expect(calls.dropPoint).not.toHaveBeenCalled();expect(state.actors).toHaveLength(0)
  })
  it.each(['revision','session','unknown','readonly'] as const)('Actor读取期间%s变化丢弃晚回执',async changed=>{
    const {root,state}=await composer(),record=renderAsset(),response=deferred<typeof record>()
    calls.asset.mockReturnValueOnce(response.promise)
    const pending=zone(root).props.onDrop(drag(record));await settle()
    const leaving=routeHooks.leave[0]!({fullPath:'/assets'});await settle();expect(text(root)).toContain('当前操作尚未确认')
    await click(root,'继续编辑');expect(await leaving).toBe(false)
    if(changed==='revision')editScene(state,{fields:{name:'读取中的新修改'}})
    if(changed==='session')state.session={...state.session,scenarioId:'changed-scene'}
    if(changed==='unknown')state.session.status='unknown'
    if(changed==='readonly')state.session.readOnly=true
    response.resolve(record);await pending;await settle()
    expect(state.actors).toHaveLength(0);expect(text(root)).toContain('未采用过期 Actor 回执')
  })
  it('Actor/道路读取互斥，取消Actor请求后迟到原件不影响下一道路操作',async()=>{
    const {root,state}=await composer(),record=renderAsset(),response=deferred<typeof record>()
    calls.asset.mockReturnValueOnce(response.promise)
    const pending=zone(root).props.onDrop(drag(record));await settle()
    const roadEvent={...drag(),dataTransfer:{types:[ROAD_DRAG_MIME],getData:()=>JSON.stringify({schemaVersion:'aw-hil.road-drag/1',sha256:'d'.repeat(64)})}}
    await zone(root).props.onDrop(roadEvent);expect(calls.road).not.toHaveBeenCalled()
    await zone(root).props.onDrop(drag(record));expect(calls.asset).toHaveBeenCalledOnce()
    button(root,'取消读取').props.onClick({stopPropagation(){}});await settle();await pending
    expect((calls.asset.mock.calls[0][2] as AbortSignal).aborted).toBe(true)
    response.resolve(record);await settle();expect(calls.bytes).not.toHaveBeenCalled();expect(state.actors).toHaveLength(0)
  })
  it('GLB读取期间状态改变也不采用回执，保留原有Actor而非只校验元数据阶段',async()=>{
    const {root,state}=await composer(),record=renderAsset(),bytes=deferred<Uint8Array>()
    calls.asset.mockResolvedValueOnce(record);calls.bytes.mockReturnValueOnce(bytes.promise)
    const pending=zone(root).props.onDrop(drag(record));await settle();expect(calls.bytes).toHaveBeenCalledOnce()
    state.name='原件下载时的新草稿';bytes.resolve(new Uint8Array([1,2]));await pending;await settle()
    expect(state.name).toBe('原件下载时的新草稿');expect(state.actors).toHaveLength(0);expect(text(root)).toContain('未采用过期 Actor 回执')
  })
  it('Actor读取有界超时和卸载都中止请求，不产生对象',async()=>{
    vi.useFakeTimers()
    try{
      const {root,state}=await composer(),record=renderAsset(),response=deferred<typeof record>()
      calls.asset.mockReturnValueOnce(response.promise);const pending=zone(root).props.onDrop(drag(record));await settle()
      await vi.advanceTimersByTimeAsync(15000);await pending;await settle()
      expect(text(root)).toContain('Actor 原件读取超过15秒');response.resolve(record);await settle();expect(state.actors).toHaveLength(0)
      const next=deferred<typeof record>();calls.asset.mockReturnValueOnce(next.promise)
      const second=zone(root).props.onDrop(drag(record));await settle();mounted.pop()!.unmount();await second
      next.resolve(record);await settle();expect(state.actors).toHaveLength(0)
    }finally{vi.useRealTimers()}
  })
})

describe('真实道路拖入编排画布', () => {
  const sha = 'd'.repeat(64)
  const binding = { road: { schemaVersion: 'aw-hil.road-reference/1' as const, source: 'opendrive' as const, fileSha256: sha, sourceFileId: sha, roadMu: .65, segments: [] }, preview: { roads: [{ id: 'road-from-platform' }], signals: [] } }
  function drag(mime = ROAD_DRAG_MIME, value = JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: sha })) {
    return { dataTransfer: { types: [mime], getData: vi.fn(() => value), dropEffect: 'none' }, preventDefault: vi.fn(), stopPropagation: vi.fn(), target: { closest: () => null } }
  }
  function zone(root: Node) { return all(root, 'div').find(row => row.props['aria-label'] === '道路拖入画布')! }
  async function composer() {
    let state!: ComposerState
    calls.road.mockReset()
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    return { root, state }
  }
  it('拖入仅传摘要，独立读回后绑定原引用/预览且只产生一次可撤销命令，保留参与者', async () => {
    const { root, state } = await composer()
    calls.asset.mockResolvedValueOnce({ assetId: actor.assetId, version: actor.assetVersion, name: '精确模型', available: false })
    state.actors = [structuredClone(actor)]; await settle()
    calls.road.mockResolvedValueOnce(binding)
    const event = drag(); zone(root).props.onDragover(event); await settle()
    expect(event.preventDefault).toHaveBeenCalledOnce(); expect(event.dataTransfer.getData).not.toHaveBeenCalled()
    expect(event.dataTransfer.dropEffect).toBe('copy'); expect(text(root)).toContain('保持原 ENU 坐标')
    await zone(root).props.onDrop(event); await settle()
    expect(calls.road).toHaveBeenCalledOnce(); expect(calls.road).toHaveBeenCalledWith(sha, expect.any(AbortSignal))
    expect(state.road).toEqual(binding.road); expect(state.actors).toEqual([actor]); expect(state.undo).toHaveLength(1)
    expect(calls.viewportProps.mock.calls.at(-1)![0].road).toEqual(binding.preview)
    await click(root, '撤销'); await settle(); expect(state.road).toBeNull(); expect(state.actors).toEqual([actor])
  })
  it('坏MIME/摘要、画布工具按钮落点和只读/未知状态不读取原件', async () => {
    const { root, state } = await composer()
    for (const event of [drag('text/plain'), drag('text/uri-list'), drag('Files'), drag(ROAD_DRAG_MIME, '{"sha256":"bad"}')]) {
      zone(root).props.onDragover(event); await zone(root).props.onDrop(event)
      expect(event.preventDefault).toHaveBeenCalledTimes(2); expect(event.stopPropagation).toHaveBeenCalledTimes(2)
      if (event.dataTransfer.types[0] !== ROAD_DRAG_MIME) expect(event.dataTransfer.dropEffect).toBe('none')
    }
    const control = drag(); control.target.closest = () => ({}) as any; await zone(root).props.onDrop(control)
    state.session.readOnly = true; await settle(); await zone(root).props.onDrop(drag())
    state.session.readOnly = false; state.session.status = 'unknown'; await settle(); await zone(root).props.onDrop(drag())
    expect(calls.road).not.toHaveBeenCalled(); expect(state.road).toBeNull(); expect(state.undo).toHaveLength(0)
  })
  it('属性修改未应用时拒绝拖入，避免道路绑定丢失右侧输入', async () => {
    const { root, state } = await composer()
    const inspector = all(root, 'aside').find(row => row.props['aria-label'] === '剧本属性')!
    all(inspector, 'div').find(row => row.props.onInput)!.props.onInput(); await settle()
    await zone(root).props.onDrop(drag()); await settle()
    expect(calls.road).not.toHaveBeenCalled(); expect(state.road).toBeNull()
    expect(text(root)).toContain('右侧属性有未应用修改')
  })
  it.each(['revision', 'session', 'unknown', 'readonly', 'draft'] as const)('读取期间%s变化时过期回执不覆盖当前道路', async change => {
    const { root, state } = await composer(), response = deferred<typeof binding>()
    calls.road.mockReturnValueOnce(response.promise)
    const pending = zone(root).props.onDrop(drag()); await settle()
    expect(button(root, '处理中…').props.disabled).toBe(true)
    if (change === 'revision') editScene(state, { fields: { name: '读取期间的新编辑' } })
    if (change === 'session') state.session = { ...state.session, scenarioId: 'another-scene' }
    if (change === 'unknown') state.session.status = 'unknown'
    if (change === 'readonly') state.session.readOnly = true
    if (change === 'draft') state.name = '直接恢复的另一份草稿'
    response.resolve(binding); await pending; await settle()
    expect(state.road).toBeNull(); expect(text(root)).toContain('未绑定过期道路回执')
  })
  it('读取中拒绝第二次drop，取消会中止请求并使后到结果失效', async () => {
    const { root, state } = await composer(), response = deferred<typeof binding>()
    calls.road.mockReturnValueOnce(response.promise)
    const pending = zone(root).props.onDrop(drag()); await settle()
    await zone(root).props.onDrop(drag()); expect(calls.road).toHaveBeenCalledOnce()
    const leaving = routeHooks.leave[0]!({ fullPath: '/roads' }); await settle()
    expect(text(root)).toContain('当前操作尚未确认'); await click(root, '继续编辑'); expect(await leaving).toBe(false)
    const signal = calls.road.mock.calls[0][1] as AbortSignal
    button(root, '取消读取').props.onClick({ stopPropagation() {} }); await settle(); await pending; expect(signal.aborted).toBe(true)
    response.resolve(binding); await settle(); expect(state.road).toBeNull(); expect(state.undo).toHaveLength(0)
    expect(button(root, '保存并读回').props.disabled).toBe(false)
  })
  it('读取超过15秒自动取消，晚到原件不绑定', async () => {
    vi.useFakeTimers()
    try {
      const { root, state } = await composer(), response = deferred<typeof binding>()
      calls.road.mockReturnValueOnce(response.promise)
      const pending = zone(root).props.onDrop(drag()); await settle()
      await vi.advanceTimersByTimeAsync(15000); await pending; await settle()
      expect((calls.road.mock.calls[0][1] as AbortSignal).aborted).toBe(true)
      expect(text(root)).toContain('道路读取超过15秒'); response.resolve(binding); await settle()
      expect(state.road).toBeNull(); expect(state.undo).toHaveLength(0)
    } finally { vi.useRealTimers() }
  })
  it('平台读回身份不匹配时保留原草稿，不绑定被替换的引用', async () => {
    const { root, state } = await composer()
    calls.road.mockResolvedValueOnce({ ...binding, road: { ...binding.road, fileSha256: 'f'.repeat(64) } })
    await zone(root).props.onDrop(drag()); await settle()
    expect(state.road).toBeNull(); expect(state.undo).toHaveLength(0); expect(text(root)).toContain('回读身份与拖拽引用不一致')
  })
  it('原件读取失败保留旧道路和草稿，不产生替代几何', async () => {
    const { root, state } = await composer()
    const previous = { ...binding.road, fileSha256: 'e'.repeat(64), sourceFileId: 'e'.repeat(64) }
    calls.road.mockResolvedValueOnce({ ...binding, road: previous }); setRoad(state, previous); await settle()
    calls.road.mockReset().mockRejectedValueOnce(new Error('测试注入：原件SHA核验失败'))
    await zone(root).props.onDrop(drag()); await settle()
    expect(state.road).toEqual(previous); expect(state.undo).toHaveLength(1); expect(text(root)).toContain('原件SHA核验失败')
  })
  it('读取中卸载会中止请求，晚到结果不写入业务状态', async () => {
    const { root, state } = await composer(), response = deferred<typeof binding>()
    calls.road.mockReturnValueOnce(response.promise)
    const pending = zone(root).props.onDrop(drag()); await settle()
    const app = mounted.pop()!; app.unmount(); await pending
    expect((calls.road.mock.calls[0][1] as AbortSignal).aborted).toBe(true)
    response.resolve(binding); await settle(); expect(state.road).toBeNull(); expect(state.undo).toHaveLength(0)
  })
})

describe('编排页操作收纳与视口空间', () => {
  it('顶栏只保留文件、工具和保存发布，校验唯一且没有伪装可用的预览入口', async () => {
    const root = mount(SceneComposer, {}); await settle()
    const header = all(root, 'header').find(row => String(row.props.class).includes('bar'))!
    const nav = all(header, 'nav')[0]
    const actions = nav.children.flatMap(child => child.type === 'button' ? [child] : child.children.filter(row => row.type === 'button'))
    expect(actions.map(text)).toEqual(['文件', '工具', '发布不可变版本', '保存并读回'])
    expect(all(root, 'button').filter(row => text(row) === '校验')).toHaveLength(1)
    expect(all(root, 'button').some(row => text(row) === '预览运行')).toBe(false)
    expect(text(root)).toContain('制作视图 · 不执行仿真')
    expect(all(root, 'div').find(row => row.props.id === 'scene-file-menu')!.props.hidden).toBe(true)
    expect(all(root, 'div').find(row => row.props.id === 'scene-tools-menu')!.props.hidden).toBe(true)
    expect(all(root, 'select').find(row => row.props['aria-label'] === '选择剧本模板')!.children.filter(row => row.type === 'option')).toHaveLength(6)
  })
  it('文件/工具菜单互斥，Escape收起并归还焦点，外点收起而菜单内点击保留', async () => {
    const root = mount(SceneComposer, {}); await settle()
    const file = all(root, 'div').find(row => row.props.id === 'scene-file-menu')!
    const tools = all(root, 'div').find(row => row.props.id === 'scene-tools-menu')!
    await click(root, '文件'); expect(file.props.hidden).toBe(false); expect(button(root, '文件').props['aria-expanded']).toBe(true)
    await click(root, '工具'); expect(file.props.hidden).toBe(true); expect(tools.props.hidden).toBe(false)
    const focus = vi.spyOn(button(root, '工具'), 'focus')
    const key = vi.mocked(window.addEventListener).mock.calls.find(row => row[0] === 'keydown')![1] as (event: unknown) => void
    const preventDefault = vi.fn(); key({ key: 'Escape', preventDefault }); await settle()
    expect(preventDefault).toHaveBeenCalledOnce(); expect(tools.props.hidden).toBe(true); expect(focus).toHaveBeenCalledOnce()
    await click(root, '文件')
    const pointer = vi.mocked(window.addEventListener).mock.calls.find(row => row[0] === 'pointerdown')![1] as (event: unknown) => void
    pointer({ target: { closest: () => ({}) } }); await settle(); expect(file.props.hidden).toBe(false)
    pointer({ target: { closest: () => null } }); await settle(); expect(file.props.hidden).toBe(true)
    await click(root, '文件'); await click(root, '另存为'); expect(file.props.hidden).toBe(true); expect(text(root)).toContain('另存为新场景')
  })
  it('收纳后的文件菜单仍执行未知写保护，不能用新建解除未决结果', async () => {
    let state!: ComposerState
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    state.session.status = 'unknown'; await settle(); await click(root, '文件')
    for (const label of ['新建', '打开', '另存为', '导出与验证', '保存并读回', '发布不可变版本']) expect(button(root, label).props.disabled, label).toBe(true)
    await click(root, '新建'); await settle(); expect(state.session.status).toBe('unknown')
    expect(button(root, '工具').props.disabled).not.toBe(true)
  })
  it('空时间轴默认折叠，显式展开或事件到达才占用时间轴空间，收起不删剧本', async () => {
    let state!: ComposerState
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    const track = all(root, 'div').find(row => row.props.id === 'scene-event-track')!
    expect(track.props.hidden).toBe(true); expect(button(root, '展开时间轴').props['aria-expanded']).toBe(false)
    await click(root, '展开时间轴'); expect(track.props.hidden).toBe(false)
    await click(root, '收起时间轴'); expect(track.props.hidden).toBe(true)
    state.script = { schemaVersion: 'aw-hil.scene-script/1', template: 'custom', stopLines: [], evaluations: [], events: [
      { id: 'event-one', name: '显式事件', actorId: actor.id, trigger: { type: 'time', value: 1, comparison: 'at-least' }, action: { type: 'hold' }, durationS: 1 },
    ] }
    await settle(); expect(track.props.hidden).toBe(false); expect(text(track)).toContain('显式事件')
    await click(root, '收起时间轴'); expect(track.props.hidden).toBe(true); expect(state.script.events).toHaveLength(1)
    await click(root, '展开时间轴'); state.script.events = []; await settle()
    expect(track.props.hidden).toBe(true)
    await click(root, '展开时间轴'); await click(root, '文件'); await click(root, '新建'); await settle()
    expect(track.props.hidden).toBe(true); expect(state.script).toBeUndefined()
  })
  it('旧档案建立解析副本后仍能绑定道路和编辑环境，未知结果继续锁定两入口', async () => {
    let state!: ComposerState
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    const original = { metadata: { name: '旧档案' } }
    installReadOnlySource(state, { mode: 'legacy', readOnly: true, status: 'idle', dirty: false, warnings: [], originalSnapshot: original,
      migrationDraft: { name: '旧档案', actors: [], sourceRoad: null, provenance: { source: 'legacy' } } })
    await settle(); await click(root, '建立解析副本'); await settle()
    expect(state.session.mode).toBe('migration'); expect(state.session.readOnly).toBe(false)
    expect(button(root, '选择真实道路').props.disabled).toBe(false)
    expect(button(root, '场景与环境').props.disabled).toBe(false)
    expect(all(root, 'select').find(row => row.props['aria-label'] === '选择剧本模板')!.props.disabled).toBe(true)
    calls.roads.mockResolvedValueOnce([]); await click(root, '选择真实道路'); await settle()
    expect(text(root)).toContain('选择已保存道路'); await click(root, '取消')
    await click(root, '场景与环境'); await settle(); expect(text(root)).toContain('应用设置'); await click(root, '取消')
    state.session.status = 'unknown'; await settle()
    expect(button(root, '选择真实道路').props.disabled).toBe(true)
    expect(button(root, '场景与环境').props.disabled).toBe(true)
    expect(state.session.originalSnapshot).toEqual(original)
  })
})

describe('完整业务选择与未知结果画布门禁', () => {
  it('视口错误恢复仅清自己的来源，真实资产错误和服务错误互不覆盖', async () => {
    calls.prepareTransfer.mockRejectedValueOnce(new Error('测试注入：服务端道路读取失败'))
    const root = mount(SceneComposer, {}); await settle()
    const viewportError = calls.viewportProps.mock.calls.at(-1)![0].error
    viewportError('测试注入：模型原件缺失'); await nextTick()
    expect(text(root)).toContain('服务端道路读取失败'); expect(text(root)).toContain('模型原件缺失')
    viewportError(''); await nextTick()
    expect(text(root)).toContain('服务端道路读取失败'); expect(text(root)).not.toContain('模型原件缺失')
    viewportError('测试注入：另一真实资产缺失'); await nextTick()
    all(root, 'button').find(row => row.props['aria-label'] === '关闭编排错误')!.props.onClick(); await nextTick()
    expect(text(root)).not.toContain('服务端道路读取失败'); expect(text(root)).toContain('另一真实资产缺失')
    viewportError(''); await nextTick(); expect(text(root)).not.toContain('另一真实资产缺失')
  })
  it('设置窗的陈旧提交在unknown后不能先产生材料派生写入', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    const road = { schemaVersion: 'aw-hil.road-reference/1' as const, source: 'opendrive' as const, fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .4, segments: [] }
    calls.road.mockResolvedValueOnce({ road, preview: { roads: [], signals: [] } })
    state!.road = road; await settle(); await click(root, '场景与环境'); await click(root, '路面材料')
    const globalMu = all(root, 'label').find(row => text(row).startsWith('全局路面 μ'))!
    all(globalMu, 'input')[0].props['onUpdate:modelValue'](.6); await nextTick()
    const staleApply = button(root, '应用设置').props.onClick
    state!.session.status = 'unknown'; await settle(); staleApply(); await settle()
    expect(calls.derive).not.toHaveBeenCalled()
    expect(state!.road.roadMu).toBe(.4); expect(state!.session.status).toBe('unknown')
    expect(text(root)).toMatch(/未知|核对/)
  })
  it('原件不可用的已解析Actor仍投影到视口业务选择，不冒造可渲染资产', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    calls.asset.mockResolvedValueOnce({ assetId: actor.assetId, version: actor.assetVersion, name: '原件缺失测试', available: false })
    mount(SceneComposer, {}); await settle()
    state!.actors = [structuredClone(actor), { ...structuredClone(actor), id: 'missing-original', role: 'traffic' }]
    state!.selectedIds = state!.actors.map(row => row.id); await settle()
    const props = calls.viewportProps.mock.calls.at(-1)![0]
    expect(props.actors.map((row: SceneActor) => row.id)).toEqual(['actor-one', 'missing-original'])
    expect(props.selectedIds).toEqual(['actor-one', 'missing-original'])
  })
  it('unknown禁用手势和持久工具；陈旧点击也不能写命令，仍可打开对象只读详情', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    calls.asset.mockResolvedValueOnce({ assetId: actor.assetId, version: actor.assetVersion, name: '原件缺失测试', available: false })
    const root = mount(SceneComposer, {}); await settle()
    state!.actors = [structuredClone(actor)]; state!.selectedIds = [actor.id]
    state!.session.status = 'unknown'; await settle()
    expect(calls.viewportProps.mock.calls.at(-1)![0].readonly).toBe(true)
    for (const label of ['撤销', '重做', '复制', '删除', '东向对齐', '北向对齐', '保存并读回', '场景与环境'])
      expect(button(root, label).props.disabled, label).toBe(true)
    await click(root, '复制'); expect(state!.actors).toHaveLength(1); expect(state!.undo).toHaveLength(0)
    await click(root, '编辑对象'); await settle()
    expect(all(root, 'fieldset')[0].props.disabled).toBe(true)
    expect(all(root, 'button').some(row => text(row) === '应用修改')).toBe(false)
    expect(state!.session.status).toBe('unknown')
  })
})

describe('场景路由离开保护', () => {
  it('所有内部制作入口在当前标签走SPA路由，保留精确版本与离开守卫', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle()
    state!.session.scenarioId = 'scene-1'; state!.session.versionId = 'version-2'; await settle()
    const paths = ['/', '/compose-standard?scenarioId=scene-1&versionId=version-2', '/tools', '/assets?create=vehicle', '/assets']
    for (const path of paths) {
      const link = all(root, 'a').find(row => row.props.href === path)!
      expect(link, path).toBeTruthy(); expect(link.props.target).toBeUndefined()
      const preventDefault = vi.fn(); link.props.onClick({ preventDefault })
      expect(preventDefault).toHaveBeenCalledOnce(); expect(routeHooks.push).toHaveBeenLastCalledWith(path)
    }
    expect(routeHooks.leave).toHaveLength(1)
    calls.roads.mockResolvedValueOnce([])
    const picker = mount(SceneRoadPicker, {}); await settle()
    const road = all(picker, 'a').find(row => row.props.href === '/roads')!
    expect(road.props.target).toBeUndefined()
    const preventDefault = vi.fn(); road.props.onClick({ preventDefault })
    expect(preventDefault).toHaveBeenCalledOnce(); expect(routeHooks.push).toHaveBeenLastCalledWith('/roads')
  })
  it('浏览器SPA返回时等待明确确认，取消保留草稿；放弃才放行', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle(); editScene(state!, { fields: { name: '未保存的实际编辑' } }); await settle()
    expect(routeHooks.leave).toHaveLength(1)
    const cancelled = routeHooks.leave[0]!({ fullPath: '/roads' }); await settle(); expect(text(root)).toContain('离开场景编辑')
    await click(root, '继续编辑'); expect(await cancelled).toBe(false); expect(state!.name).toBe('未保存的实际编辑')
    const allowed = routeHooks.leave[0]!({ fullPath: '/roads' }); await settle(); await click(root, '放弃编辑并离开'); expect(await allowed).toBe(true)
  })
  it('保存失败保留当前页，结果未知禁止新建或打开旁路解除', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle(); editScene(state!, { fields: { name: '保留失败草稿' } })
    calls.saveDocument.mockRejectedValueOnce(new Error('测试注入：写入未确认'))
    const navigation = routeHooks.leave[0]!({ fullPath: '/assets' }); await settle(); await click(root, '保存并离开'); await settle()
    expect(text(root)).toContain('保存未确认'); expect(text(root)).toContain('离开场景编辑'); expect(state!.name).toBe('保留失败草稿')
    await click(root, '继续编辑'); expect(await navigation).toBe(false)
    state!.session.status = 'unknown'; await click(root, '文件'); await click(root, '新建'); await click(root, '打开'); expect(state!.session.status).toBe('unknown'); expect(state!.name).toBe('保留失败草稿')
  })
  it('同路由身份更新经过确认后读取目标；只改锚点不会重置，非法身份不切换', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const root = mount(SceneComposer, {}); await settle(); editScene(state!, { fields: { name: '查询参数前的编辑' } })
    const navigation = routeHooks.update[0]!({ fullPath: '/compose?scenarioId=new-scene' }, { fullPath: '/compose' }); await settle()
    expect(calls.loadDocument).not.toHaveBeenCalled(); await click(root, '放弃编辑并离开'); await settle(); expect(await navigation).toBe(true); expect(calls.loadDocument).toHaveBeenCalledWith(state, 'new-scene', expect.any(Object))
    const count = calls.loadDocument.mock.calls.length
    expect(await routeHooks.update[0]!({ fullPath: '/compose?scenarioId=new-scene#panel' }, { fullPath: '/compose?scenarioId=new-scene' })).toBe(true)
    expect(calls.loadDocument).toHaveBeenCalledTimes(count)
    expect(await routeHooks.update[0]!({ fullPath: '/compose?scenarioId=a&scenarioId=b' }, { fullPath: '/compose' })).toBe(false)
    expect(text(root)).toContain('参数重复')
  })
})

describe('道路制作结果进入新版画布', () => {
  const binding = { road: { schemaVersion: 'aw-hil.road-reference/1' as const, source: 'opendrive' as const, sourceFileId: 'a'.repeat(64), fileSha256: 'a'.repeat(64), roadMu: .62, segments: [] }, preview: { roads: [{ id: '0' }], signals: [] } }
  const offer = { sha256: 'a'.repeat(64), binding, context: '', hadRoad: false, actorCount: 0, hadUnsavedChanges: false }
  it('挂载只展示核验后的确认意图，取消不修改场景，入口可发现手动车辆创建', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return offer })
    const root = mount(SceneComposer, {}); await settle()
    expect(text(root)).toContain('使用道路制作结果'); expect(text(root)).toContain('实际路面 μ 0.62')
    expect(state?.road).toBeNull(); expect(calls.applyTransfer).not.toHaveBeenCalled()
    await click(root, '工具'); expect(all(root,'a').some(row => row.props.href === '/assets?create=vehicle' && row.props.target === undefined)).toBe(true)
    await click(root, '取消'); expect(state?.road).toBeNull(); expect(text(root)).not.toContain('使用道路制作结果'); expect(calls.applyTransfer).not.toHaveBeenCalled()
  })
  it('用户确认才执行纯命令绑定，保存/历史原有链不替换', async () => {
    let state: ComposerState | undefined
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; return offer })
    calls.road.mockResolvedValueOnce({ ...binding, preview: { roads: [], signals: [] } })
    calls.applyTransfer.mockImplementationOnce(async (value: ComposerState) => { setRoad(value, binding.road); return { ...binding, preview: { roads: [], signals: [] } } })
    const root = mount(SceneComposer, {}); await settle(); await click(root, '确认绑定道路'); await settle()
    expect(calls.applyTransfer).toHaveBeenCalledOnce(); expect(state?.road?.roadMu).toBe(.62); expect(state?.undo).toHaveLength(1)
    expect(text(root)).toContain('再次独立读回并绑定'); expect(text(root)).not.toContain('使用道路制作结果')
  })
  it('合法及非法深链接都优先处理身份并清除交接，不弹出替换道路', async () => {
    window.location.search = '?scenarioId=target-scene'
    calls.loadDocument.mockResolvedValueOnce(undefined)
    const root = mount(SceneComposer, {}); await settle()
    expect(calls.prepareTransfer).toHaveBeenLastCalledWith(expect.any(Object), expect.objectContaining({ incomingScene: true }))
    expect(text(root)).not.toContain('使用道路制作结果')
    window.location.search = '?scenarioId=one&scenarioId=two'
    const invalid = mount(SceneComposer, {}); await settle()
    expect(calls.prepareTransfer).toHaveBeenLastCalledWith(expect.any(Object), expect.objectContaining({ incomingScene: true }))
    expect(text(invalid)).toContain('参数重复'); expect(calls.loadDocument).toHaveBeenCalledOnce()
  })
})
afterEach(() => { mounted.splice(0).forEach(app => app.unmount()); vi.clearAllMocks(); vi.unstubAllGlobals() })
describe('原生车辆在场景中显式设计动力学', () => {
  const profile = { resourceId: 'ui-native-dynamics', resourceVersion: 2, resourceType: 'vehicle' as const, name: '软件UI动力学夹具', blueprintId: 'vehicle.tesla.model3', sha256: '8'.repeat(64),
    config: { model: 'tesla-model3', nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: 'vehicle.tesla.model3', targetCarlaVersion: '1.0', source: '软件UI测试，不是真机参数', params: { massKg: 1810 } } } }
  const response = (data: unknown) => new Response(JSON.stringify({ code: 0, contract: 'aw-hil.vehicle-dynamics/1', data }), { headers: { 'content-type': 'application/json' } })
  async function nativeEditor(exact?: () => Promise<Response>) {
    let state!: ComposerState
    const catalog = nativeCatalogFixture(); catalog.assets[0]!.blueprintId = profile.blueprintId; catalog.source.blueprints[0]!.id = profile.blueprintId
    calls.prepareTransfer.mockImplementationOnce(async (value: ComposerState) => { state = value; bindNativeRoad(state, catalog, .4); addNativeActor(state, catalog, catalog.assets[0]!, 'ego', 7); return null })
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input)
      if (path.endsWith('/vehicle-dynamics')) return response({ profiles: [profile] })
      if (path.endsWith('/ui-native-dynamics/versions/2')) return exact ? exact() : response(profile)
      throw new Error('Unexpected software UI request ' + path)
    })
    vi.stubGlobal('fetch', fetcher)
    const root = mount(SceneComposer, {}); await settle()
    await click(root, '编辑对象'); all(root, 'button').find(row => text(row).startsWith('资产详情'))!.props.onClick(); await nextTick(); await settle()
    return { root, state, fetcher }
  }
  async function chooseProfile(root: Node) {
    await vi.waitFor(() => expect(all(root, 'select').find(row => row.props['aria-label'] === '动力学档案版本')?.props.disabled).toBe(false))
    all(root, 'select').find(row => row.props['aria-label'] === '动力学档案版本')!.props.onChange({ target: { value: 'ui-native-dynamics@2' } }); await settle()
  }
  it('实际选择仅编辑副本，取消不改场景，应用前独立读回后才进入同一命令历史', async () => {
    const { root, state, fetcher } = await nativeEditor(), before = composerDraft(state), history = state.undo.length
    await chooseProfile(root)
    expect(composerDraft(state)).toEqual(before)
    await click(root, '取消'); expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
    await click(root, '编辑对象'); all(root, 'button').find(row => text(row).startsWith('资产详情'))!.props.onClick(); await nextTick(); await chooseProfile(root)
    const reads = fetcher.mock.calls.length
    await click(root, '应用修改'); await vi.waitFor(() => expect(state.actors[0]!.dynamicsProfile?.resourceVersion).toBe(2))
    expect(fetcher.mock.calls.length).toBeGreaterThan(reads)
    expect(fetcher.mock.lastCall![0]).toBe('/api/v1/scene-editor/vehicle-dynamics/ui-native-dynamics/versions/2')
    expect(state.undo).toHaveLength(history + 1)
    expect(state.undo.at(-1)?.label).toBe('actor.native-dynamics')
    expect(state.actors[0]!.dynamicsProfile).toEqual({ resourceId: 'ui-native-dynamics', resourceVersion: 2, resourceType: 'vehicle' })
    expect(state.session.dirty).toBe(true)
    expect(all(root).some(row => row.props['aria-labelledby'] === 'actor-title')).toBe(false)
  })
  it('应用时可取消精确版读取，迟到回执不绑定也不新增历史', async () => {
    let block = false; const pending = deferred<Response>()
    const { root, state } = await nativeEditor(async () => block ? pending.promise : response(profile))
    await chooseProfile(root); await settle()
    const before = composerDraft(state), history = state.undo.length
    block = true; button(root, '应用修改').props.onClick(); await settle()
    expect(button(root, '核对精确版本中…').props.disabled).toBe(true)
    await click(root, '取消'); pending.resolve(response(profile)); await settle()
    expect(composerDraft(state)).toEqual(before); expect(state.undo).toHaveLength(history)
    expect(all(root).some(row => row.props['aria-labelledby'] === 'actor-title')).toBe(false)
  })
  it('自制车辆资产详情沿用精确资产版本动力学，不提供原生覆盖入口', async () => {
    const input = { ...structuredClone(actor), dynamicsProfile: { resourceId: profile.resourceId, resourceVersion: 2, resourceType: 'vehicle' as const } }, apply = vi.fn()
    vi.stubGlobal('fetch', vi.fn(async () => response(profile)))
    const root = mount(ActorEditorDialog, { actor: input, actors: [input], nativeDynamics: true, onApply: apply })
    all(root, 'button').find(row => text(row).startsWith('资产详情'))!.props.onClick(); await nextTick(); await settle()
    expect(all(root, 'select').some(row => row.props['aria-label'] === '动力学档案版本')).toBe(false)
    await click(root, '应用修改'); expect(apply.mock.calls[0]![0]).not.toHaveProperty('dynamicsProfile')
    expect(input.dynamicsProfile.resourceVersion).toBe(2)
  })
})

describe('场景组件副本与明确提交', () => {
  it('对象改字段后取消不改变业务对象，应用只发编辑字段副本', async () => {
    const input = structuredClone(actor), apply = vi.fn(), close = vi.fn(), root = mount(ActorEditorDialog, { actor: input, actors: [input], onApply: apply, onClose: close })
    const name = all(root, 'input').find(row => row.props['onUpdate:modelValue'])!; name.props['onUpdate:modelValue']('修改名称'); await nextTick()
    expect(input.name).toBe('测试车'); await click(root, '取消'); expect(close).toHaveBeenCalledOnce(); expect(apply).not.toHaveBeenCalled()
    await click(root, '应用修改'); expect(apply).toHaveBeenCalledWith(expect.objectContaining({ id: input.id, name: '修改名称' }))
    expect(apply.mock.calls[0][0]).not.toHaveProperty('assetId'); expect(apply.mock.calls[0][0]).not.toHaveProperty('blueprintId')
  })
  it('触发改为时间移除距离目标，停车移除非零速度，原actor不变', async () => {
    const input = { ...structuredClone(actor), behaviors: [{ action: 'set-speed' as const, speedMps: 3, trigger: { type: 'distance' as const, value: 2, targetId: 'other', comparison: 'at-least' as const } }] }, apply = vi.fn()
    const root = mount(ActorEditorDialog, { actor: input, actors: [input], onApply: apply }); all(root, 'button').find(row => text(row).startsWith('触发与动作'))!.props.onClick(); await nextTick()
    const selects = all(root, 'select'); selects[0].props['onUpdate:modelValue']('stop'); selects[0].props.onChange(); await nextTick(); selects[1].props['onUpdate:modelValue']('time'); selects[1].props.onChange(); await nextTick(); await click(root, '应用修改')
    const behavior = apply.mock.calls[0][0].behaviors[0]; expect(behavior.speedMps).toBeUndefined(); expect(behavior.trigger.targetId).toBeUndefined(); expect(input.behaviors[0].speedMps).toBe(3)
  })
  it('环境表单完整保留可选项，缺失的旧档案天气与时长不自动填默认', async () => {
    const value = { name: '完整环境', description: '原说明', durationS: 75, environment: { weather: 'rain', rain: .3, snow: .1, fog: .2, clockTime: '12:34', timeOfDay: 'afternoon', lighting: 'day', roadState: 'wet' } }, apply = vi.fn()
    const root = mount(SceneSettingsDialog, { value, road: null, roadIds: [], onApply: apply }); await click(root, '应用设置'); expect(apply.mock.calls[0][0].fields).toEqual(value)
    const missing = vi.fn(), empty = mount(SceneSettingsDialog, { value: {}, road: null, roadIds: [], onApply: missing }); await click(empty, '应用设置'); expect(missing.mock.calls[0][0].fields.environment).toEqual({}); expect(missing.mock.calls[0][0].fields.durationS).toBeUndefined()
  })
})
describe('异步选择与未接入状态', () => {
  it('道路选择旧请求迟到不能覆盖新选择，失败不保留旧可绑定值', async () => {
    const a = 'a'.repeat(64), b = 'b'.repeat(64), first = deferred<unknown>(), second = deferred<unknown>(), binding = (sha: string) => ({ road: { source: 'opendrive', fileSha256: sha, roadMu: .62, segments: [] }, preview: { roads: [], signals: [] } })
    calls.roads.mockResolvedValue([{ sha256: a, name: '道路甲', bytes: 100 }, { sha256: b, name: '道路乙', bytes: 100 }]); calls.road.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const bind = vi.fn(), root = mount(SceneRoadPicker, { onBind: bind }); await settle(); const rows = all(root, 'button').filter(row => row.props.class?.includes('road-row'))
    rows[0].props.onClick(); rows[1].props.onClick(); second.resolve(binding(b)); await settle(); first.resolve(binding(a)); await settle(); await click(root, '绑定此道路'); expect(bind.mock.calls[0][0].road.fileSha256).toBe(b)
    calls.road.mockRejectedValueOnce(new Error('原件已缺失')); rows[0].props.onClick(); await settle(); expect(button(root, '绑定此道路').props.disabled).toBe(true); expect(text(root)).toContain('原件已缺失')
  })
  it('无坐标或缺原件的资产禁止确认，不以蓝图名猜测可用', async () => {
    const asset = { assetId: 'a', version: 1, name: '未审核车', kind: 'vehicle', license: { name: '测试', reference: 'fixture' }, available: true, status: 'active', versionNumbers: [1], source: { sha256: 'a'.repeat(64) } }
    calls.asset.mockResolvedValue(asset); const root = mount(AssetSelectionDialog, { assets: [asset], role: 'ego' }); all(root, 'button').find(row => row.props.class?.includes('asset-row'))!.props.onClick(); await settle()
    expect(text(root)).toContain('坐标待审核'); expect(button(root, '使用所选版本').props.disabled).toBe(true)
  })
  it('场景列表错误显示原因，版本请求失败不冒充可选历史', async () => {
    calls.scenes.mockResolvedValue({ scenarios: [{ id: 's', name: '真实档案', sourceKind: 'authored', version: 1, updatedAt: '2026-12-22', currentVersionId: null }], total: 1, offset: 0, limit: 30 }); calls.versions.mockRejectedValue(new Error('历史版本读取失败'))
    const root = mount(OpenSceneDialog, {}); await settle(); all(root, 'button').find(row => row.props.class?.includes('scene-row'))!.props.onClick(); await settle(); expect(text(root)).toContain('历史版本读取失败')
    expect(all(root, 'option')).toHaveLength(1)
  })
  it('资产版本请求中改变筛选即取消旧选择并清busy，迟到回执不能复活', async () => {
    const wait = deferred<unknown>(), asset = { assetId: 'a', version: 1, name: '原件测试车', kind: 'vehicle', license: { name: '测试' }, available: true }
    calls.asset.mockReturnValue(wait.promise); const choose = vi.fn(), root = mount(AssetSelectionDialog, { assets: [asset], role: 'ego', onChoose: choose })
    all(root,'button').find(row=>row.props.class?.includes('asset-row'))!.props.onClick(); await nextTick(); expect(text(root)).toContain('正在读取精确资产版本')
    all(root,'input')[0].props['onUpdate:modelValue']('不存在'); await nextTick(); wait.resolve({...asset,frameDeclaration:{},versionNumbers:[1]}); await settle()
    expect(text(root)).not.toContain('正在读取精确资产版本'); expect(button(root,'使用所选版本').props.disabled).toBe(true); expect(choose).not.toHaveBeenCalled()
  })
  it('只读对象没有应用入口，取消关闭不会提交字段', async () => {
    const apply=vi.fn(),close=vi.fn(),root=mount(ActorEditorDialog,{actor:structuredClone(actor),actors:[actor],readonly:true,onApply:apply,onClose:close})
    expect(all(root,'fieldset')[0].props.disabled).toBe(true); expect(all(root,'button').some(row=>text(row)==='应用修改')).toBe(false)
    await click(root,'关闭'); expect(close).toHaveBeenCalledOnce(); expect(apply).not.toHaveBeenCalled()
  })
  it('制作包不可用或placement拒绝时即使有frame也禁止资产确认', async () => {
    const asset={assetId:'a',version:1,name:'不可摆放资产',kind:'vehicle',license:{name:'测试',reference:'fixture'},source:{sha256:'a'.repeat(64)},available:true,frameDeclaration:{},placementReady:false,versionNumbers:[1],productionBundle:{available:false}}
    calls.asset.mockResolvedValue(asset); const root=mount(AssetSelectionDialog,{assets:[asset],role:'ego'});all(root,'button').find(row=>row.props.class?.includes('asset-row'))!.props.onClick();await settle();expect(button(root,'使用所选版本').props.disabled).toBe(true)
  })
})

describe('场景库链接进入新编排页', () => {
  it('挂载时通过原有加载链读取指定场景与精确版本', async () => {
    window.location.search = '?scenarioId=sc-1&versionId=version-2'
    calls.loadDocument.mockResolvedValue(undefined)
    mount(SceneComposer, {}); await settle()
    expect(calls.loadDocument).toHaveBeenCalledOnce()
    expect(calls.loadDocument).toHaveBeenCalledWith(expect.any(Object), 'sc-1', expect.objectContaining({ versionId: 'version-2', signal: expect.any(AbortSignal) }))
  })

  it('无编号不误开场景，重复编号显示错误而不调用读取', async () => {
    mount(SceneComposer, {}); await settle(); expect(calls.loadDocument).not.toHaveBeenCalled()
    window.location.search = '?scenarioId=sc-1&scenarioId=sc-2'
    const root = mount(SceneComposer, {}); await settle()
    expect(calls.loadDocument).not.toHaveBeenCalled(); expect(text(root)).toContain('参数重复，未打开场景')
  })

  it('指定场景读取失败显示原因，不回落到旧页或任意其他场景', async () => {
    window.location.search = '?scenarioId=sc-missing'
    calls.loadDocument.mockRejectedValueOnce(new Error('指定场景不存在'))
    const root = mount(SceneComposer, {}); await settle()
    expect(calls.loadDocument).toHaveBeenCalledOnce(); expect(text(root)).toContain('指定场景不存在')
  })

  it('只读旧档案标题使用读回名称，未用新建默认名替代或写回业务文档', async () => {
    window.location.search = '?scenarioId=sc-old'
    let loadedState: ComposerState | undefined
    calls.loadDocument.mockImplementationOnce(async (state: ComposerState) => {
      loadedState = state
      installReadOnlySource(state, { mode: 'legacy', readOnly: true, status: 'idle', dirty: false, warnings: [],
        scenarioId: 'sc-old', originalSnapshot: { metadata: { name: 'City Intersection Cruise' } },
        migrationDraft: { name: 'City Intersection Cruise', actors: [], sourceRoad: null, provenance: { source: 'legacy' } } })
    })
    const root = mount(SceneComposer, {}); await settle()
    expect(text(all(root, 'h1')[0])).toBe('City Intersection Cruise')
    expect(loadedState?.name).toBe('未命名真实场景'); expect(loadedState?.session.readOnly).toBe(true)
  })

  it('无名旧档案及原生档案使用各自明确标题，合法原生名称来自原始快照', async () => {
    window.location.search = '?scenarioId=sc-archive'
    for (const [mode, originalSnapshot, expected] of [
      ['legacy', { metadata: {} }, '旧档案待补名称'],
      ['native', { metadata: { name: '原生采集路口' } }, '原生采集路口'],
      ['native', { metadata: { name: ['不合法名称'] } }, '原生场景档案'],
    ] as const) {
      calls.loadDocument.mockImplementationOnce(async (state: ComposerState) => installReadOnlySource(state,
        { mode, readOnly: true, status: 'idle', dirty: false, warnings: [], originalSnapshot: JSON.parse(JSON.stringify(originalSnapshot)) }))
      const root = mount(SceneComposer, {}); await settle()
      expect(text(all(root, 'h1')[0])).toBe(expected)
    }
  })
})
