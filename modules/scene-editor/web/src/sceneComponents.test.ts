import { createRenderer, h, nextTick, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ActorEditorDialog from './ActorEditorDialog.vue'
import SceneSettingsDialog from './SceneSettingsDialog.vue'
import SceneRoadPicker from './SceneRoadPicker.vue'
import AssetSelectionDialog from './AssetSelectionDialog.vue'
import OpenSceneDialog from './OpenSceneDialog.vue'
import SceneComposer from './SceneComposer.vue'
import { editScene, installReadOnlySource, setRoad, type ComposerState, type SceneActor } from './sceneComposer'
const routeHooks = vi.hoisted(() => ({ push: vi.fn(), leave: [] as Array<(to: { fullPath: string }) => Promise<boolean>>, update: [] as Array<(to: { fullPath: string }, from: { fullPath: string }) => Promise<boolean>> }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(),
  useRouter: () => ({ push: routeHooks.push }),
  onBeforeRouteLeave: (callback: typeof routeHooks.leave[number]) => routeHooks.leave.push(callback),
  onBeforeRouteUpdate: (callback: typeof routeHooks.update[number]) => routeHooks.update.push(callback) }))
const calls = vi.hoisted(() => ({ roads: vi.fn(), road: vi.fn(), derive: vi.fn(), asset: vi.fn(), scenes: vi.fn(), versions: vi.fn(), loadDocument: vi.fn(), saveDocument: vi.fn(), loadCatalog: vi.fn(), prepareTransfer: vi.fn(), applyTransfer: vi.fn(), viewportProps: vi.fn() }))
vi.mock('./SceneViewport.vue', () => ({ default: { props: ['actors', 'assets', 'selectedIds', 'readonly'],
  emits: ['error', 'select', 'poses', 'route'],
  render(this: any) { calls.viewportProps({ actors: this.actors, selectedIds: this.selectedIds, readonly: this.readonly, error: (message: string) => this.$emit('error', message) }); return null },
  methods: { fit() {}, focus() {}, cancel() {} } } }))
vi.mock('./sceneRoadBinding', () => ({ listSavedRoads: calls.roads, loadSavedRoad: calls.road, deriveRoadFriction: calls.derive }))
vi.mock('./sceneDocumentApi', () => ({ listComposerScenes: calls.scenes, listComposerVersions: calls.versions,
  loadComposerDocument: calls.loadDocument, saveComposerDocument: calls.saveDocument, saveComposerAsNew: vi.fn() }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), getAssetVersion: calls.asset,
  useActorAssets: () => ({ assets: { value: [] }, loading: { value: false }, error: { value: '' }, load: calls.loadCatalog }) }))
vi.mock('./sceneRoadTransfer', () => ({ prepareComposerRoadTransfer: calls.prepareTransfer, applyComposerRoadTransfer: calls.applyTransfer }))

// Vue's custom renderer exercises component handlers/reactivity without introducing a DOM dependency.
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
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
  calls.viewportProps.mockReset()
  calls.derive.mockReset()
  vi.stubGlobal('document', { activeElement: null })
  vi.stubGlobal('window', { location: { search: '' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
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
    state!.session.status = 'unknown'; await click(root, '文件与工具'); await click(root, '新建'); await click(root, '打开'); expect(state!.session.status).toBe('unknown'); expect(state!.name).toBe('保留失败草稿')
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
    await click(root, '文件与工具'); expect(all(root,'a').some(row => row.props.href === '/assets?create=vehicle' && row.props.target === undefined)).toBe(true)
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
