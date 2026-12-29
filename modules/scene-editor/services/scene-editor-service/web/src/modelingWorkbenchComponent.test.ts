import { createRenderer, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ModelingWorkbench from './ModelingWorkbench.vue'
import { EditorHttpFailure } from './editorHttp'
import type { ModelDraft, ModelingAssetRef } from './modeling'
import type { ContentJob, ModelingCarlaContent } from './modelingCarla'
import { asset as baseAsset } from './sceneViewport.fixture'

const calls = vi.hoisted(() => ({ draft: vi.fn(), drafts: vi.fn(), specs: vi.fn(), update: vi.fn(), submit: vi.fn(), operation: vi.fn(),
  dynamicsMounted: vi.fn(),
  contentRead: vi.fn(), contentStart: vi.fn(), contentCancel: vi.fn(), asset: vi.fn(),
  push: vi.fn(), replace: vi.fn(), identity: vi.fn(), modelGlb: vi.fn(), route: null as any,
  leave: [] as Array<(to: {fullPath: string}) => Promise<boolean>>, updateRoute: [] as Array<(to: {fullPath: string}, from: {fullPath: string}) => Promise<boolean>> }))
vi.mock('./modeling', async original => ({ ...await original<typeof import('./modeling')>(), modelingApi: {
  draft: calls.draft, drafts: calls.drafts, specs: calls.specs, update: calls.update, submit: calls.submit,
  operation: calls.operation, modelGlb: calls.modelGlb } }))
vi.mock('./editorIdentity', () => ({ editorIdentityRequest: calls.identity }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), getAssetVersion: calls.asset }))
vi.mock('./modelingCarla', async original => ({ ...await original<typeof import('./modelingCarla')>(), modelingCarlaApi: {
  read: calls.contentRead, start: calls.contentStart, cancel: calls.contentCancel } }))
vi.mock('./ModelingDynamicsPanel.vue', async () => {
  const { getCurrentInstance } = await import('vue')
  return { default: { setup() { calls.dynamicsMounted(getCurrentInstance()?.vnode.key); return () => null } } }
})
vi.mock('./SceneLeaveDialog.vue', () => ({ default: { props: ['prompt', 'busy', 'unknown', 'canSave'], emits: ['choose'], render: () => null } }))
vi.mock('vue-router', () => ({ useRoute: () => calls.route, useRouter: () => ({ push: calls.push, replace: calls.replace }),
  onBeforeRouteLeave: (hook: typeof calls.leave[number]) => calls.leave.push(hook), onBeforeRouteUpdate: (hook: typeof calls.updateRoute[number]) => calls.updateRoute.push(hook) }))
vi.mock('three', async original => ({ ...await original<typeof import('three')>(), WebGLRenderer: class {
  shadowMap = {}; domElement = { remove() {} }; setPixelRatio() {} setSize() {} render() {} dispose() {}
} }))

type Node = { type: string; tagName: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; options: Node[]; value?: unknown; multiple?: boolean; selected?: boolean; clientWidth: number; clientHeight: number; focus(): void; addEventListener(): void; removeEventListener(): void; appendChild(child: unknown): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], clientWidth: 100, clientHeight: 100,
  get options() { return this.children.filter(n => n.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, appendChild() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({ createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText(n, text) { n.text = text }, setElementText(n, text) { n.text = text; n.children = [] }, parentNode: n => n.parent ?? null,
  nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) },
  patchProp(n, key, _old, value) { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
  insertStaticContent(html, parent, anchor) { const n = node('#static'); n.text = html; n.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, n); return [n, n] },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
const all = (root: Node): Node[] => [root, ...root.children.flatMap(all)]
const text = (root: Node): string => root.text + root.children.map(text).join('')
const button = (root: Node, label: string) => all(root).find(n => n.type === 'button' && text(n).trim() === label)!
async function settle() { for (let i = 0; i < 12; i++) { await Promise.resolve(); await nextTick() } }
function deferred<T>() { let resolve!: (value: T) => void; return { promise: new Promise<T>(done => { resolve = done }), resolve: (value: T) => resolve(value) } }
function draft(id = 'draft-a', revision = 1): ModelDraft { return { id, revision, modelId: id, name: id === 'draft-a' ? '模型甲' : '模型乙', type: 'person', typeLabel: '行人', route: 'parametric', status: 'draft', params: { height: 1.75, color: '#2563eb', animation: 'walk' }, dynamics: null, validation: null, review: null, publishedVersion: null, engineVerified: false, productionAccepted: false, author: 'component-fixture', createdAt: '2026-12-23', updatedAt: '2026-12-23', importStatus: 'not_imported', hasSourceBlend: false, sourceBlendBytes: 0 } }
function reference(): ModelingAssetRef { return {assetId:'asset-exact',version:1,assetVersion:1,resourceId:'resource-exact',sourceSha256:'d'.repeat(64),packageSha256:'e'.repeat(64),assetSha256:'f'.repeat(64),platformStored:true,blueprintId:null,engineVerified:false,productionAccepted:false,formalReady:false} }
function content(state: ModelingCarlaContent['state'] = 'ready_to_build'): ModelingCarlaContent { return {contract:'aw-hil.carla-content/1',assetRef:reference(),target:{carlaVersion:'1.0',platform:'Win64'},state,
  checks:[{code:'ue-project',passed:state!=='blocked',detail:state==='blocked'?'缺少 UE 开发工程':'UE 工程实际检查通过'}],buildJob:null,verificationJob:null,nativeBinding:null,nativeVerifyAvailable:false,writePreconditions:true,engineVerified:false,productionAccepted:false} }
function published(): ModelDraft { return {...draft(),status:'published',publishedVersion:1,assetRef:reference()} }
function installPublished() {
  calls.draft.mockResolvedValue(published())
  const row=baseAsset();calls.asset.mockResolvedValue({...row,assetId:reference().assetId,version:1,productionBundle:{sha256:reference().packageSha256,available:true}})
  calls.contentRead.mockResolvedValue(content())
}
let serial = 0
beforeEach(() => {
  Object.entries(calls).forEach(([, value]) => { if (typeof value === 'function' && 'mockReset' in value) (value as any).mockReset() })
  calls.leave.length = 0; calls.updateRoute.length = 0
  calls.route = reactive({ path: '/modeling', fullPath: '/modeling?draftId=draft-a', query: { draftId: 'draft-a' } })
  calls.identity.mockResolvedValue({ authenticated: true, userId: `workbench-test-${++serial}`, role: 'operator' })
  calls.specs.mockResolvedValue({ types: { person: { label: '行人', color: true, animation: true, params: { height: {label:'身高',unit:'m',min:1,max:2,default:1.75,step:.01} } } }, blender: { available: true, version: 'test' }, carlaImport: { detail: '未接入' } })
  calls.draft.mockImplementation(async (id: string) => draft(id)); calls.drafts.mockResolvedValue({ drafts: [draft(), draft('draft-b')] })
  const rows = new Map<string, string>()
  vi.stubGlobal('sessionStorage', { getItem: (key: string) => rows.get(key) ?? null, setItem: (key: string, value: string) => rows.set(key, value), removeItem: (key: string) => rows.delete(key) })
  vi.stubGlobal('window', { addEventListener: vi.fn(), removeEventListener: vi.fn() }); vi.stubGlobal('document', { activeElement: null })
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1)); vi.stubGlobal('cancelAnimationFrame', vi.fn()); vi.stubGlobal('devicePixelRatio', 1)
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })
async function mount() { const root = node('root'), app = renderer.createApp(ModelingWorkbench); app.mount(root); apps.push(app); await settle(); return root }

describe('modeling workbench actual component transactions', () => {
  it('切换两个相同动力学配置的车辆草稿时重建面板，不沿用参考选择', async () => {
    calls.specs.mockResolvedValue({ types: { vehicle: { label: '车辆', color: true, animation: false, params: {} } },
      dynamics: {}, blender: { available: true, version: 'test' }, carlaImport: { detail: '未接入' } })
    calls.draft.mockImplementation(async (id: string) => ({ ...draft(id), type: 'vehicle', typeLabel: '车辆',
      dynamics: { targetCarlaVersion: '1.0', source: '', params: {}, referenceProfile: null } }))
    await mount()
    expect(calls.dynamicsMounted).toHaveBeenLastCalledWith('draft-a')
    const count = calls.dynamicsMounted.mock.calls.length
    calls.route.query = { draftId: 'draft-b' }; calls.route.fullPath = '/modeling?draftId=draft-b'; await settle()
    // Selection temporarily clears current while the exact next draft loads.
    expect(calls.dynamicsMounted.mock.calls.slice(count)).toContainEqual(['draft-b'])
    expect(calls.dynamicsMounted).toHaveBeenLastCalledWith('draft-b')
  })
  it('车辆新建链接预选真实建模类型，不要求原件或许可证，也不自动创建草稿', async () => {
    calls.route.query = { type: 'vehicle' }; calls.route.fullPath = '/modeling?type=vehicle'
    calls.specs.mockResolvedValue({ types: { vehicle: { label: '车辆', color: true, animation: false,
      params: Object.fromEntries(Object.entries({ length: 4.7, width: 1.86, height: 1.48, wheelbase: 2.8, track: 1.6, wheelRadius: .33, wheelWidth: .23 })
        .map(([key, value]) => [key, { label: key, unit: 'm', min: .1, max: 10, default: value, step: .01 }])) } },
      blender: { available: true, version: 'test' }, carlaImport: { detail: '未接入' } })
    const root = await mount()
    const select = all(root).find(n => n.type === 'select' && n.children.some(child => child.props.value === 'vehicle'))!
    expect(select.props['onUpdate:modelValue']).toBeTypeOf('function')
    expect(select.options[(select as Node & { selectedIndex: number }).selectedIndex]?.value).toBe('vehicle')
    expect(all(root).some(n => n.type === 'input' && n.value === '新建车辆')).toBe(true)
    expect(text(root)).toContain('自主制作无需外部许可证')
    expect(button(root, '新建草稿').props.disabled).toBe(false)
    expect(calls.draft).not.toHaveBeenCalled(); expect(calls.submit).not.toHaveBeenCalled()
  })
  it('精确草稿链接优先于新建类型，不能把已有行人草稿改为车辆', async () => {
    calls.route.query = { draftId: 'draft-a', type: 'vehicle' }
    const root = await mount()
    expect(calls.draft).toHaveBeenCalledWith('draft-a', expect.any(AbortSignal))
    expect(all(root).some(n => n.type === 'input' && n.value === '模型甲')).toBe(true)
    expect(button(root, '新建草稿').props.disabled).toBe(true)
  })
  it('shows actual blocked reasons after exact platform readback and never dispatches disabled build', async () => {
    installPublished();calls.contentRead.mockResolvedValue(content('blocked'))
    const root=await mount()
    expect(text(root)).toContain('缺少 UE 开发工程')
    expect(button(root,'构建 CARLA 内容包').props.disabled).toBe(true)
    button(root,'构建 CARLA 内容包').props.onClick();await settle()
    expect(calls.contentStart).not.toHaveBeenCalled()
    expect(calls.asset).toHaveBeenCalledWith('asset-exact',1,expect.any(AbortSignal))
    expect(text(root)).not.toContain('原生验收已通过')
  })
  it('freezes content target and stable key while building, and follows an unknown write only by GET operation', async () => {
    installPublished();const root=await mount()
    calls.contentStart.mockRejectedValue(new EditorHttpFailure('build response lost',true))
    await button(root,'构建 CARLA 内容包').props.onClick();await settle()
    expect(calls.contentStart).toHaveBeenCalledTimes(1)
    expect(calls.contentStart.mock.calls[0].slice(0,6)).toEqual(['build','draft-a',1,1,reference(),'draft-a'])
    expect(typeof calls.contentStart.mock.calls[0][6]).toBe('string')
    expect(button(root,'构建 CARLA 内容包').props.disabled).toBe(true)
    button(root,'构建 CARLA 内容包').props.onClick();await settle();expect(calls.contentStart).toHaveBeenCalledTimes(1)
    const accepted:ContentJob={jobId:'content-job-original',draftId:'draft-a',assetRef:reference(),status:'RUNNING',phase:'cook',checks:[]}
    calls.operation.mockResolvedValue({status:'SUCCEEDED',action:'content-build',draftId:'draft-a',result:accepted})
    calls.contentRead.mockResolvedValue({...content('building'),buildJob:accepted})
    await button(root,'只读核对上次操作').props.onClick();await settle()
    expect(calls.operation).toHaveBeenCalledTimes(1);expect(calls.contentStart).toHaveBeenCalledTimes(1)
    expect(text(root)).toContain('cook');expect(button(root,'取消当前接入作业')).toBeUndefined()
  })
  it('lets viewer inspect exact content conditions while every content mutation is disabled', async () => {
    installPublished();calls.identity.mockResolvedValue({authenticated:true,userId:`viewer-${++serial}`,role:'viewer'})
    const root=await mount()
    expect(text(root)).toContain('当前账号只读')
    expect(button(root,'构建 CARLA 内容包').props.disabled).toBe(true)
    expect(button(root,'执行受控 CARLA 原生验收').props.disabled).toBe(true)
    expect(button(root,'只读核对接入状态').props.disabled).toBe(false)
    await button(root,'只读核对接入状态').props.onClick();await settle();expect(calls.contentRead).toHaveBeenCalledTimes(2)
  })
  it('discards late content checks when URL selects another draft', async () => {
    installPublished();const pending=deferred<ModelingCarlaContent>();calls.contentRead.mockReturnValue(pending.promise)
    calls.draft.mockImplementation(async(id:string)=>id==='draft-a'?published():draft(id))
    const root=await mount()
    calls.route.query={draftId:'draft-b'};calls.route.fullPath='/modeling?draftId=draft-b';await settle()
    pending.resolve(content('blocked'));await settle()
    expect(text(root)).toContain('模型乙');expect(text(root)).not.toContain('缺少 UE 开发工程')
    expect(text(root)).not.toContain('CARLA 内容包与原生验收')
  })
  it('locks selection while saving and submits the frozen draft with its newly read-back revision', async () => {
    const root = await mount(), pending = deferred<ModelDraft>(), written = { ...draft('draft-a', 2), name: '修改后的甲' }
    all(root).find(n => n.type === 'input' && n.props.maxlength === '80')!.props['onUpdate:modelValue'](written.name)
    calls.update.mockReturnValue(pending.promise); calls.draft.mockResolvedValue(written)
    calls.submit.mockResolvedValue({ ...written, status: 'validating', job: { jobId: 'job-a', draftId: written.id, inputRevision: 2, inputSha256: 'a'.repeat(64), status: 'QUEUED' } })
    const task = button(root, '提交生成与校验').props.onClick(); await settle()
    const other = all(root).find(n => n.type === 'button' && text(n).includes('模型乙'))!
    expect(other.props.disabled).toBe(true); other.props.onClick(); expect(calls.push).not.toHaveBeenCalled()
    expect(calls.update).toHaveBeenCalledTimes(1); expect(calls.submit).not.toHaveBeenCalled()
    pending.resolve(written); await task; await settle()
    expect(calls.submit).toHaveBeenCalledTimes(1); expect(calls.submit.mock.calls[0].slice(0, 2)).toEqual(['draft-a', 2])
    expect(typeof calls.submit.mock.calls[0][2]).toBe('string'); expect(text(root)).toContain('job-a')
  })
  it('retains unknown updates and uses only the durable operation GET to resolve them', async () => {
    const root = await mount()
    all(root).find(n => n.type === 'input' && n.props.maxlength === '80')!.props['onUpdate:modelValue']('未确认修改')
    calls.update.mockRejectedValue(new EditorHttpFailure('lost update response', true))
    await button(root, '保存草稿').props.onClick(); await settle()
    expect(text(root)).toContain('只读核对上次操作'); expect(button(root, '保存草稿').props.disabled).toBe(true)
    await button(root, '保存草稿').props.onClick(); expect(calls.update).toHaveBeenCalledTimes(1)
    calls.operation.mockResolvedValue({ status: 'PENDING', action: 'update', draftId: 'draft-a' })
    await button(root, '只读核对上次操作').props.onClick(); await settle()
    expect(calls.operation).toHaveBeenCalledTimes(1); expect(calls.update).toHaveBeenCalledTimes(1)
    expect(button(root, '保存草稿').props.disabled).toBe(true)
    const leave = calls.leave[0]({ fullPath: '/compose' }); await settle()
    // Unknown writes cannot turn a navigation into implicit write failure or retry.
    expect(calls.update).toHaveBeenCalledTimes(1)
    apps.pop()!.unmount(); await expect(leave).resolves.toBe(false)
  })
  it('keeps unsaved full form history and prompts before a route identity change', async () => {
    const root = await mount(), name = all(root).find(n => n.type === 'input' && n.props.maxlength === '80')!
    name.props['onUpdate:modelValue']('未保存名称'); await settle()
    expect(text(root)).toContain('未保存')
    await button(root, '撤销').props.onClick(); await settle(); expect(name.props.value ?? name.value).toBe('模型甲')
    await button(root, '重做').props.onClick(); await settle(); expect(name.props.value ?? name.value).toBe('未保存名称')
    const pending = calls.updateRoute[0]({fullPath:'/modeling?draftId=draft-b'}, {fullPath:calls.route.fullPath}); await settle()
    expect(calls.draft).toHaveBeenCalledTimes(1)
    apps.pop()!.unmount(); await expect(pending).resolves.toBe(false)
  })
})
