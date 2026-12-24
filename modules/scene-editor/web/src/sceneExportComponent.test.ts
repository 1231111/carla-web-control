import { createRenderer, markRaw, nextTick, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SceneExportDialog from './SceneExportDialog.vue'
import SceneComposer from './SceneComposer.vue'
import { EXPORT_CONTRACT, exportJobSession as jobs } from './exportClient'
import type { ComposerState } from './sceneComposer'

const calls = vi.hoisted(() => ({ versions: vi.fn(), publish: vi.fn(), prepare: vi.fn(), save: vi.fn(), load: vi.fn(),
  leave: [] as Array<(to: { fullPath: string }) => Promise<boolean>>, update: [] as Array<(to: { fullPath: string }, from: { fullPath: string }) => Promise<boolean>> }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }), onBeforeRouteLeave: (hook: typeof calls.leave[number]) => calls.leave.push(hook), onBeforeRouteUpdate: (hook: typeof calls.update[number]) => calls.update.push(hook) }))
vi.mock('./SceneViewport.vue', () => ({ default: { render: () => null, methods: { fit() {}, cancel() {}, focus() {} } } }))
vi.mock('./sceneDocumentApi', async original => ({ ...await original<typeof import('./sceneDocumentApi')>(),
  listComposerVersions: calls.versions, publishComposerDocument: calls.publish, saveComposerDocument: calls.save, loadComposerDocument: calls.load }))
vi.mock('./sceneRoadTransfer', () => ({ prepareComposerRoadTransfer: calls.prepare }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(),
  useActorAssets: () => ({ assets: { value: [] }, loading: { value: false }, error: { value: '' }, load: vi.fn() }) }))

class Node {
  type: string; tagName: string; text = ''; props: Record<string, any> = {}; children: Node[] = []; parent?: Node
  value?: unknown; selected?: boolean; multiple?: boolean; isConnected = true
  constructor(type: string) { this.type = type; this.tagName = type.toUpperCase() }
  get options() { return this.children.filter(row => row.type === 'option') }
  focus() { (document as unknown as { activeElement: Node | null }).activeElement = this }
  addEventListener() {} removeEventListener() {}
  getAttribute(key: string) { return this.props[key] }
  getAttributeNames() { return Object.keys(this.props) }
  matches(selector: string) { return selector === ':disabled' ? !!this.props.disabled : false }
  getClientRects() { let parent = this.parent; while (parent) { if (parent.type === 'details' && !parent.props.open && this.type !== 'summary') return []; parent = parent.parent } return [1] }
  querySelectorAll<T>(selector: string): T[] { const types = selector.split(','); return this.children.flatMap(row => all(row)).filter(row => types.includes(row.type) || types.includes('[tabindex="0"]') && row.props.tabindex === '0') as T[] }
  closest(selector: string): Node | null { if (selector === '[role="dialog"]' && this.props.role === 'dialog') return this; return this.parent?.closest(selector) ?? null }
}
const node = (type: string) => markRaw(new Node(type))
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, value); return [value, value] },
  createElement: node, createText: text => Object.assign(node('#text'), { text }), createComment: text => Object.assign(node('#comment'), { text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { n.isConnected = false; if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) },
  patchProp(n, key, _old, value) { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
})
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
function button(root: Node, label: string) { const result = all(root, 'button').find(row => text(row).trim() === label); expect(result, label).toBeTruthy(); return result! }
const apps: ReturnType<typeof renderer.createApp>[] = []
function mount(component: Component, props: Record<string, unknown> = {}) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); apps.push(app); return { root, app } }
async function settle() { for (let i = 0; i < 12; i++) { await Promise.resolve(); await nextTick() } }
async function click(root: Node, label: string) { button(root, label).props.onClick(); await settle() }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }
const sha = 'a'.repeat(64), id = '834f0229-1d75-44ed-82bd-e6fddf214f9c', now = '2026-12-22T12:00:00+00:00'
const versions = [{ id: 'version-one', scenarioId: 'scene-one', version: 'v1', createdAt: now }, { id: 'version-two', scenarioId: 'scene-one', version: 'v2', createdAt: now }]
function result() { return { contract: EXPORT_CONTRACT, engineVerified: false, export: { sha256: sha }, validation: {
  contract: EXPORT_CONTRACT, structuralPassed: true, xsdPassed: true, passed: false, engineVerified: false, checks: [],
  structure: { status: 'passed', passed: true }, xsd: { status: 'passed', passed: true }, esmini: { status: 'not-run', passed: null }, scenarioRunner: { status: 'not-run', passed: null } } } }
function job() { return { jobId: id, status: 'QUEUED', inputSha256: sha, cleanupConfirmed: false, cancelRequested: false,
  createdAt: now, startedAt: null, finishedAt: null, result: null, toolEvidence: {} } }
function response(value: unknown, status = 200) { return new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } }) }
function choose(root: Node, version = 'version-one') { all(root, 'select').find(row => row.props['aria-label'] === '导出不可变版本')!.props.onChange({ target: { value: version } }) }
function saved(state: ComposerState) { state.session = { mode: 'draft', readOnly: false, status: 'saved', scenarioId: 'scene-one', baseSha256: sha, warnings: [], dirty: false } }
function keyboard(root: Node, key: string, shiftKey = false) {
  const event = { key, shiftKey, preventDefault: vi.fn(), stopPropagation: vi.fn() }
  all(root).find(row => row.props['aria-labelledby'] === 'export-title')!.props.onKeydown(event)
  return event
}
beforeEach(() => {
  calls.leave.length = 0; calls.update.length = 0; calls.prepare.mockReset().mockResolvedValue(null)
  calls.publish.mockReset(); calls.save.mockReset(); calls.load.mockReset(); calls.versions.mockReset().mockResolvedValue(versions)
  // Isolated fixture journal reset. Product code deliberately exposes no reset operation.
  jobs.state.generation++; jobs.state.phase = 'idle'; jobs.state.target = null; jobs.state.detail = ''; jobs.snapshot.value = null
  vi.stubGlobal('HTMLElement', Node)
  vi.stubGlobal('document', { activeElement: null, createElement: vi.fn(() => ({ click: vi.fn() })) })
  vi.stubGlobal('window', { location: { search: '' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
  vi.stubGlobal('fetch', vi.fn(async () => response(result())))
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('精确版本导出弹窗实际交互', () => {
  it('没有默认选最新版；选择后仅身份校验，未保存编辑提示与分级状态独立', async () => {
    const fetch = vi.mocked(globalThis.fetch), view = mount(SceneExportDialog, { scenarioId: 'scene-one', dirty: true }); await settle()
    expect(button(view.root, '校验结构与XSD').props.disabled).toBe(true)
    expect(text(view.root)).toContain('不包含这些编辑'); expect(fetch).not.toHaveBeenCalled()
    choose(view.root); await nextTick(); await click(view.root, '校验结构与XSD')
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual({ scenarioId: 'scene-one', scenarioVersionId: 'version-one', options: {} })
    const levels = all(view.root).find(row => row.props['aria-label'] === '验证层级')!
    expect(text(levels)).toContain('结构通过'); expect(text(levels)).toContain('完整XSD通过')
    expect(text(levels)).toContain('离线播放器未执行'); expect(text(levels)).toContain('未验证原生效果')
    choose(view.root, 'version-two'); await nextTick()
    expect(button(view.root, '下载并复核场景包').props.disabled).toBe(true); expect(text(levels)).not.toContain('完整XSD通过')
  })
  it('历史精确版本可预选，目录不存在的ID不会悄然换成其他版', async () => {
    const first = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-two' }); await settle()
    expect(button(first.root, '校验结构与XSD').props.disabled).toBe(false)
    const missing = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'missing' }); await settle()
    expect(button(missing.root, '校验结构与XSD').props.disabled).toBe(true)
  })
  it('空版本目录不发导出，说明保存与发布步骤', async () => {
    calls.versions.mockResolvedValueOnce([]); const view = mount(SceneExportDialog, { scenarioId: 'scene-one' }); await settle()
    expect(text(view.root)).toContain('没有可用的不可变版本'); expect(globalThis.fetch).not.toHaveBeenCalled()
    await click(view.root, '校验结构与XSD'); expect(globalThis.fetch).not.toHaveBeenCalled()
  })
  it('初始焦点、含summary的Tab围栏和卸载返回焦点', async () => {
    const previous = node('button'); previous.focus()
    const closed = vi.fn(), view = mount(SceneExportDialog, { scenarioId: 'scene-one', onClose: closed }); await settle()
    const dialog = all(view.root).find(row => row.props['aria-labelledby'] === 'export-title')!
    expect(document.activeElement).toBe(dialog)
    const candidates = dialog.querySelectorAll<Node>('button,input,select,textarea,summary,[tabindex="0"]').filter(row => !row.props.disabled && row.getClientRects().length)
    const summary = candidates.find(row => row.type === 'summary')!; expect(summary).toBeTruthy()
    candidates[0].focus(); const reverse = keyboard(view.root, 'Tab', true)
    expect(reverse.preventDefault).toHaveBeenCalledOnce(); expect(document.activeElement).toBe(candidates.at(-1))
    const forward = keyboard(view.root, 'Tab'); expect(forward.preventDefault).toHaveBeenCalledOnce(); expect(document.activeElement).toBe(candidates[0])
    const escape = keyboard(view.root, 'Escape'); expect(closed).toHaveBeenCalledOnce(); expect(escape.stopPropagation).toHaveBeenCalledOnce()
    view.app.unmount(); expect(document.activeElement).toBe(previous)
  })
  it('提交pending禁止关闭和父换源，未知关闭须明确保留且重开只能原ID查询', async () => {
    const submit = deferred<Response>(), close = vi.fn(), operations = vi.fn()
    const fetch = vi.fn(async (path: string) => path.endsWith('/validate') ? response(result()) : path.endsWith('/esmini') ? submit.promise : response(job()))
    vi.stubGlobal('fetch', fetch)
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one', onClose: close, 'onOperation-state': operations }); await settle()
    await click(view.root, '校验结构与XSD'); await click(view.root, '提交离线播放器验证')
    expect(button(view.root, '关闭').props.disabled).toBe(true); await click(view.root, '关闭'); expect(close).not.toHaveBeenCalled()
    expect(operations.mock.calls.at(-1)![0].pending).toBe(true)
    submit.resolve(response(job(), 202)); await settle()
    expect(button(view.root, '关闭').props.disabled).toBe(false); await click(view.root, '关闭'); expect(close).not.toHaveBeenCalled()
    await click(view.root, '退出并保留未决记录'); expect(close).toHaveBeenCalledOnce(); view.app.unmount()
    const reopened = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-two' }); await settle()
    expect(button(reopened.root, '提交离线播放器验证').props.disabled).toBe(true)
    await click(reopened.root, '只读查询原作业')
    expect(fetch.mock.calls.filter(([path]) => path.endsWith('/esmini'))).toHaveLength(1)
    expect(fetch.mock.calls.at(-1)![0]).toBe('/api/v1/scene-editor/tool-jobs/' + id)
  })
  it('无jobId未知仍保留锁，不会通过换版或重开重新提交', async () => {
    const fetch = vi.fn(async (path: string) => { if (path.endsWith('/validate')) return response(result()); throw new TypeError('lost POST') }); vi.stubGlobal('fetch', fetch)
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    await click(view.root, '校验结构与XSD'); await click(view.root, '提交离线播放器验证')
    expect(text(view.root)).toContain('受理编号未收到'); choose(view.root, 'version-two'); await nextTick()
    await click(view.root, '提交离线播放器验证'); expect(fetch).toHaveBeenCalledTimes(2)
    view.app.unmount(); const reopened = mount(SceneExportDialog, { scenarioId: 'scene-one' }); await settle()
    expect(text(reopened.root)).toContain('禁止重新提交'); expect(button(reopened.root, '校验结构与XSD').props.disabled).toBe(true)
  })
  it('父场景身份变更不会把旧版本目录套到新sceneId', async () => {
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    await click(view.root, '校验结构与XSD')
    const props = (view.app as any)._instance.props; props.scenarioId = 'scene-two'; calls.versions.mockResolvedValueOnce([]); await settle()
    expect(text(view.root)).toContain('没有可用的不可变版本')
    await click(view.root, '提交离线播放器验证'); expect(globalThis.fetch).toHaveBeenCalledOnce()
  })
  it('父身份在POST pending变化时仍保存原目标且不允许再发', async () => {
    const submit = deferred<Response>(), fetch = vi.fn(async (path: string) => path.endsWith('/validate') ? response(result()) : submit.promise)
    vi.stubGlobal('fetch', fetch)
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    await click(view.root, '校验结构与XSD'); await click(view.root, '提交离线播放器验证')
    ;(view.app as any)._instance.props.scenarioId = 'scene-two'; await nextTick()
    expect(text(view.root)).toContain('原导出目标和未决作业保持冻结')
    submit.resolve(response(job(), 202)); await settle()
    expect(jobs.state.target?.reference).toEqual({ scenarioId: 'scene-one', scenarioVersionId: 'version-one' })
    await click(view.root, '提交离线播放器验证'); expect(fetch).toHaveBeenCalledTimes(2)
  })
  it('自动轮询仅查询原ID，到终止且清理确认后停止；取消请求不当成取消成功', async () => {
    vi.useFakeTimers(); let reads = 0
    const fetch = vi.fn(async (path: string) => {
      if (path.endsWith('/validate')) return response(result())
      if (path.endsWith('/esmini')) return response(job(), 202)
      reads++
      return response(reads === 1 ? { ...job(), status: 'RUNNING', startedAt: now, cancelRequested: true } : {
        ...job(), status: 'CANCELLED', startedAt: now, finishedAt: now, cleanupConfirmed: true, cancelRequested: true,
        result: { contract: EXPORT_CONTRACT, status: 'cancelled', passed: false, cleanupConfirmed: true, engineVerified: false, productionAccepted: false } })
    }); vi.stubGlobal('fetch', fetch)
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    await click(view.root, '校验结构与XSD'); await click(view.root, '提交离线播放器验证')
    await vi.advanceTimersByTimeAsync(1000); await settle(); expect(text(view.root)).toContain('已请求取消'); expect(text(view.root)).toContain('清理未确认')
    await vi.advanceTimersByTimeAsync(1000); await settle(); expect(text(view.root)).toContain('离线作业已取消'); expect(jobs.blocked()).toBe(false)
    await vi.advanceTimersByTimeAsync(5000); expect(reads).toBe(2)
    expect(fetch.mock.calls.slice(2).every(([path]) => path === '/api/v1/scene-editor/tool-jobs/' + id)).toBe(true)
  })
  it('标准核验期间离开组件不允许迟到结果发起离线POST', async () => {
    const gate = deferred<Response>(), fetch = vi.fn(async () => gate.promise); vi.stubGlobal('fetch', fetch)
    const view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    const stale = button(view.root, '提交离线播放器验证').props.onClick
    await click(view.root, '校验结构与XSD'); view.app.unmount(); gate.resolve(response(result())); await settle()
    stale(); await settle(); expect(fetch).toHaveBeenCalledOnce(); expect(jobs.state.target).toBeNull()
  })
  it('已核验完成后卸载的陈旧提交点击也不能发出新作业', async () => {
    const fetch = vi.mocked(globalThis.fetch), view = mount(SceneExportDialog, { scenarioId: 'scene-one', versionId: 'version-one' }); await settle()
    await click(view.root, '校验结构与XSD'); const stale = button(view.root, '提交离线播放器验证').props.onClick
    view.app.unmount(); stale(); await settle(); expect(fetch).toHaveBeenCalledOnce(); expect(jobs.state.target).toBeNull()
  })
})

describe('编排页发布与导出事务', () => {
  async function composer() {
    let state!: ComposerState
    calls.prepare.mockImplementationOnce(async (value: ComposerState) => { state = value; return null })
    const view = mount(SceneComposer); await settle(); saved(state); await settle(); await click(view.root, '文件与工具')
    return { ...view, state }
  }
  it('已保存草稿显式确认后发布，经原发布client并可手动选择返回版本导出', async () => {
    const view = await composer()
    calls.publish.mockImplementationOnce(async (state: ComposerState) => { state.session.status = 'saved'; return { versionId: 'version-two', version: 'v2' } })
    await click(view.root, '发布不可变版本'); expect(calls.publish).not.toHaveBeenCalled()
    await click(view.root, '发布并读回版本'); expect(calls.publish).toHaveBeenCalledOnce()
    expect(calls.publish.mock.calls[0][0]).toBe(view.state); expect(text(view.root)).toContain('已发布并独立读回')
    expect(text(view.root)).not.toContain('导出与离线验证'); await click(view.root, '导出与验证')
    expect(all(view.root, 'select').find(row => row.props['aria-label'] === '导出不可变版本')!.value).toBe('version-two')
  })
  it('dirty/unknown/历史不可发布，陈旧确认点击也拦截且unknown不显示发布成功', async () => {
    const view = await composer(); view.state.session.dirty = true; await settle()
    expect(button(view.root, '发布不可变版本').props.disabled).toBe(true); await click(view.root, '发布不可变版本'); expect(calls.publish).not.toHaveBeenCalled()
    view.state.session.dirty = false; await click(view.root, '发布不可变版本')
    const stale = button(view.root, '发布并读回版本').props.onClick; view.state.session.status = 'unknown'; await settle(); stale(); await settle()
    expect(calls.publish).not.toHaveBeenCalled(); expect(text(view.root)).toContain('未发布版本')
  })
  it('发布确认初始聚焦、Tab围栏和取消返回焦点；只读历史仍可导出但不能发布', async () => {
    const view = await composer(), publishButton = button(view.root, '发布不可变版本'); publishButton.focus()
    await click(view.root, '发布不可变版本')
    const dialog = all(view.root).find(row => row.props['aria-labelledby'] === 'publish-title')!
    expect(document.activeElement).toBe(dialog)
    const key = { key: 'Tab', shiftKey: true, preventDefault: vi.fn(), stopPropagation: vi.fn() }
    dialog.props.onKeydown(key); expect(key.preventDefault).toHaveBeenCalledOnce()
    await click(view.root, '取消'); expect(document.activeElement).toBe(publishButton)
    view.state.session.mode = 'history'; view.state.session.readOnly = true; view.state.session.versionId = 'version-one'; await settle()
    expect(button(view.root, '发布不可变版本').props.disabled).toBe(true); expect(button(view.root, '导出与验证').props.disabled).toBe(false)
  })
  it('发布回执未知保留旧会话锁，不导出或重复发布', async () => {
    const view = await composer(); calls.publish.mockImplementationOnce(async (state: ComposerState) => { state.session.status = 'unknown'; throw new Error('发布回执丢失，结果未知') })
    await click(view.root, '发布不可变版本'); await click(view.root, '发布并读回版本')
    expect(view.state.session.status).toBe('unknown'); expect(text(view.root)).toContain('发布回执丢失')
    expect(text(view.root)).not.toContain('导出与离线验证'); await click(view.root, '发布并读回版本'); expect(calls.publish).toHaveBeenCalledOnce()
  })
  it('导出POST pending不能新建/打开/另存或从路由离开，unknown须明确保留后才可离开', async () => {
    const view = await composer(), submit = deferred<Response>()
    vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/validate') ? response(result()) : submit.promise))
    await click(view.root, '导出与验证'); choose(view.root); await nextTick(); await click(view.root, '校验结构与XSD'); await click(view.root, '提交离线播放器验证')
    for (const label of ['新建', '打开', '另存为', '发布不可变版本']) expect(button(view.root, label).props.disabled, label).toBe(true)
    await click(view.root, '新建'); expect(view.state.session.scenarioId).toBe('scene-one')
    const pending = calls.leave[0]({ fullPath: '/roads' }); await settle(); expect(text(view.root)).toContain('当前操作尚未确认')
    await click(view.root, '放弃编辑并离开'); await settle(); await click(view.root, '继续编辑'); expect(await pending).toBe(false)
    submit.resolve(response(job(), 202)); await settle()
    const unknown = calls.leave[0]({ fullPath: '/roads' }); await settle(); expect(text(view.root)).toContain('结果未知')
    await click(view.root, '继续编辑'); expect(await unknown).toBe(false)
    await click(view.root, '关闭'); await click(view.root, '退出并保留未决记录')
    expect(jobs.state.target?.jobId).toBe(id); expect(await calls.leave[0]({ fullPath: '/roads' })).toBe(true)
  })
})
