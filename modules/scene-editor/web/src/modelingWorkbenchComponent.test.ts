import { createRenderer, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ModelingWorkbench from './ModelingWorkbench.vue'
import { EditorHttpFailure } from './editorHttp'
import type { ModelDraft } from './modeling'

const calls = vi.hoisted(() => ({ draft: vi.fn(), drafts: vi.fn(), specs: vi.fn(), update: vi.fn(), submit: vi.fn(), operation: vi.fn(),
  push: vi.fn(), replace: vi.fn(), identity: vi.fn(), modelGlb: vi.fn(), route: null as any,
  leave: [] as Array<(to: {fullPath: string}) => Promise<boolean>>, updateRoute: [] as Array<(to: {fullPath: string}, from: {fullPath: string}) => Promise<boolean>> }))
vi.mock('./modeling', async original => ({ ...await original<typeof import('./modeling')>(), modelingApi: {
  draft: calls.draft, drafts: calls.drafts, specs: calls.specs, update: calls.update, submit: calls.submit,
  operation: calls.operation, modelGlb: calls.modelGlb } }))
vi.mock('./editorIdentity', () => ({ editorIdentityRequest: calls.identity }))
vi.mock('./ModelingDynamicsPanel.vue', () => ({ default: { render: () => null } }))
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
