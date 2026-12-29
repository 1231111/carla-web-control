import { createHash } from 'node:crypto'
import { createRenderer, nextTick, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AssetQualityReview from './AssetQualityReview.vue'
import AssetLibrary from './AssetLibrary.vue'
import { qualityLabels, type AssetQualityReview as Review, type QualitySubmission } from './assetQuality'
import { type ActorAssetRecord } from './assetTypes'
import { asset as baseAsset } from './sceneViewport.fixture'

const calls = vi.hoisted(() => ({ bytes: vi.fn(), bundle: vi.fn(), load: vi.fn(), push: vi.fn(), rows: [] as unknown[], leave: [] as Array<(to: { fullPath: string }) => boolean> }))
vi.mock('./AssetPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('./BlenderAssetDialog.vue', () => ({ default: { render: () => null } }))
vi.mock('./VehicleActorDialog.vue', () => ({ default: { render: () => null } }))
vi.mock('./AssetFrameReview.vue', () => ({ default: { render: () => null } }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(), onBeforeRouteLeave: (hook: typeof calls.leave[number]) => calls.leave.push(hook), useRouter: () => ({ push: calls.push }) }))
vi.mock('./assetTypes', async original => {
  const { ref } = await import('vue')
  return { ...await original<typeof import('./assetTypes')>(), loadAssetBytes: calls.bytes, loadProductionBundle: calls.bundle,
    useActorAssets: () => ({ assets: ref(calls.rows), loading: ref(false), error: ref(''), status: ref('隔离组件目录'), load: calls.load }) }
})

type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, value); return [value, value] },
  createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp: (n, key, _old, value) => { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
function mount(component: Component, props: Record<string, unknown> = {}) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); apps.push(app); return { root, app } }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
function button(root: Node, label: string) { const value = all(root, 'button').find(n => text(n).trim() === label); expect(value, label).toBeTruthy(); return value! }
async function settle() { for (let i = 0; i < 8; i++) { await Promise.resolve(); await nextTick() } }
async function click(root: Node, label: string) { button(root, label).props.onClick(); await settle() }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }
const context = 'a'.repeat(64), reference = '仅隔离组件交互夹具；人工按测试步骤核对，不是实物样本审批。'
let serial = 0
function asset(bundle = false): ActorAssetRecord {
  const row: ActorAssetRecord = { ...baseAsset(), assetId: `quality-component-${++serial}`, versionNumbers: [1, 2, 3], placementReady: true, frameError: null, qualityContextSha256: context, qualityReview: null }
  if (bundle) row.productionBundle = { sha256: 'b'.repeat(64), previewSha256: row.source.sha256, fbxSha256: 'c'.repeat(64), manifestSha256: 'd'.repeat(64), profileSha256: 'e'.repeat(64), sourceSha256: 'f'.repeat(64), bytes: 3, available: true, availabilityError: null, url: `/api/v1/scene-editor/assets/${row.assetId}/versions/${row.version}/bundles/${'b'.repeat(64)}` }
  return row
}
function ordered(value: any): any { return value && typeof value === 'object' && !Array.isArray(value) ? Object.fromEntries(Object.keys(value).sort().map(key => [key, ordered(value[key])])) : value }
function reviewed(row: ActorAssetRecord, target: QualitySubmission): ActorAssetRecord {
  const unsigned = { schemaVersion: 'aw-hil.actor-quality-review/1', assetId: row.assetId, version: row.version, contextSha256: target.expectedContextSha256,
    sourceSha256: row.source.sha256, bundleSha256: row.productionBundle?.sha256 ?? null, decision: target.decision, checks: target.checks, reference: target.reference,
    reviewer: 'platform-identity:42', reviewedAt: '2026-12-22T08:00:00+00:00', engineVerified: false, productionAccepted: false }
  return { ...row, qualityReview: { ...unsigned, sha256: createHash('sha256').update(JSON.stringify(ordered(unsigned))).digest('hex') } as Review, formalReviewReady: target.decision === 'approved' }
}
function response(data: unknown, status = 200) { return new Response(JSON.stringify({ code: status === 200 ? 0 : status, contract: 'aw-hil.actor-assets/1', data, outcomeUnknown: false }), { status, headers: { 'Content-Type': 'application/json' } }) }
function target(): QualitySubmission { return { expectedLatestVersion: 3, expectedContextSha256: context, decision: 'approved', checks: { parts: 'passed', rig: 'not-applicable', collision: 'passed', pbr: 'passed', frame: 'passed', license: 'passed' }, reference } }
async function fill(root: Node) {
  for (const [key, label] of Object.entries(qualityLabels)) all(root, 'select').find(n => n.props['aria-label'] === `${label}审核`)!.props['onUpdate:modelValue'](key === 'rig' ? 'not-applicable' : 'passed')
  all(root, 'textarea')[0].props['onUpdate:modelValue'](`  ${reference}  `)
  all(root, 'input').find(n => n.props.type === 'checkbox')!.props['onUpdate:modelValue'](true)
  await settle()
}
function transport(initial: ActorAssetRecord) {
  let current = initial
  const fetch = vi.fn(async (_url: string, init: RequestInit = {}) => { if (init.method === 'POST') current = reviewed(initial, JSON.parse(String(init.body))); return response(current) })
  vi.stubGlobal('fetch', fetch)
  return { fetch, set: (next: ActorAssetRecord) => { current = next } }
}
beforeEach(() => {
  calls.rows = []; calls.leave.length = 0; calls.load.mockReset().mockResolvedValue(undefined); calls.push.mockReset().mockResolvedValue(undefined); calls.bytes.mockReset().mockResolvedValue(new Uint8Array([1, 2, 3])); calls.bundle.mockReset().mockResolvedValue(new Uint8Array([1, 2, 3]))
  vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('HTMLElement', class HTMLElement {}); vi.stubGlobal('window', { location: { search: '?source=registered' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('人工质量审核实际组件交互', () => {
  it('已有模型登记表为路面标线提供独立无碰撞选项，普通资产保留原形状', async () => {
    const view = mount(AssetLibrary); await settle(); await click(view.root, '登记已有模型资料')
    const selects = () => all(view.root, 'select')
    const category = selects().find(row => row.props.onChange && row.children.some(child => child.type === 'option' && child.props.value === 'road-marking'))!
    expect(category).toBeTruthy()
    category.props['onUpdate:modelValue']('road-marking'); category.props.onChange(); await settle()
    const shape = selects().find(row => row.children.some(child => child.type === 'option' && child.props.value === 'none'))!
    expect(shape.options[(shape as Node & { selectedIndex: number }).selectedIndex].props.value).toBe('none')
    expect(shape.children.filter(row => row.type === 'option' && row.props.value)).toHaveLength(1)
    expect(text(view.root)).toContain('路面标线（含斑马线）')
    category.props['onUpdate:modelValue']('obstacle'); category.props.onChange(); await settle()
    expect(selects().some(row => row.children.some(child => child.type === 'option' && child.props.value === 'none'))).toBe(false)
    expect(selects().some(row => row.options[(row as Node & { selectedIndex: number }).selectedIndex]?.props.value === 'box')).toBe(true)
    expect(calls.bytes).not.toHaveBeenCalled()
  })
  it('未逐项填写或未确认人工核对时不读取原件、不POST，也不产生默认审批', async () => {
    const row = asset(), { fetch } = transport(row), view = mount(AssetQualityReview, { asset: row })
    expect(all(view.root, 'select').filter(n => n.props['aria-label']?.endsWith('审核')).every(n => n.value === undefined)).toBe(true)
    await click(view.root, '提交人工审核并读回'); expect(text(view.root)).toContain('请逐项人工核对')
    await fill(view.root); all(view.root, 'select').find(n => n.props['aria-label'] === '材质与纹理审核')!.props['onUpdate:modelValue'](undefined); await click(view.root, '提交人工审核并读回')
    expect(text(view.root)).toContain('材质与纹理审核结果无效'); expect(calls.bytes).not.toHaveBeenCalled(); expect(fetch).not.toHaveBeenCalled()
    all(view.root, 'select').find(n => n.props['aria-label'] === '材质与纹理审核')!.props['onUpdate:modelValue']('passed'); all(view.root, 'input').find(n => n.props.type === 'checkbox')!.props['onUpdate:modelValue'](false); await click(view.root, '提交人工审核并读回')
    expect(calls.bytes).not.toHaveBeenCalled(); expect(fetch).not.toHaveBeenCalled()
  })
  it('人工填写六项后先核验原件和整包，仅一次POST及精确GET，核验在途不能关闭或重复提交', async () => {
    const row = asset(true), bytes = deferred<Uint8Array>(), bundle = deferred<Uint8Array>(), saved = vi.fn(), closed = vi.fn(), operations = vi.fn(), { fetch } = transport(row)
    calls.bytes.mockReturnValueOnce(bytes.promise); calls.bundle.mockReturnValueOnce(bundle.promise)
    const view = mount(AssetQualityReview, { asset: row, onSaved: saved, onClose: closed, 'onOperation-state': operations }); await fill(view.root)
    await click(view.root, '提交人工审核并读回'); expect(fetch).not.toHaveBeenCalled(); expect(button(view.root, '关闭').props.disabled).toBe(true); await click(view.root, '关闭'); expect(closed).not.toHaveBeenCalled(); expect(operations.mock.calls.at(-1)![0].pending).toBe(true)
    bytes.resolve(new Uint8Array([1, 2, 3])); await settle(); expect(calls.bundle).toHaveBeenCalledWith(row, expect.any(AbortSignal)); expect(fetch).not.toHaveBeenCalled()
    bundle.resolve(new Uint8Array([1, 2, 3])); await vi.waitFor(() => expect(saved).toHaveBeenCalledOnce())
    expect(fetch.mock.calls.map(([, init]) => init?.method ?? 'GET')).toEqual(['POST', 'GET']); expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual(target()); expect(fetch.mock.calls[1][0]).toContain('?version=3')
    expect(saved.mock.calls[0][0].qualityReview.engineVerified).toBe(false); expect(saved.mock.calls[0][0].qualityReview.productionAccepted).toBe(false)
  })
  it('原件或候选包核验失败不会开始审核写入，错误可读且可关闭', async () => {
    const row = asset(true), { fetch } = transport(row), close = vi.fn(); calls.bundle.mockRejectedValueOnce(new Error('整包摘要不符'))
    const view = mount(AssetQualityReview, { asset: row, onClose: close }); await fill(view.root); await click(view.root, '提交人工审核并读回')
    expect(text(view.root)).toContain('整包摘要不符'); expect(fetch).not.toHaveBeenCalled(); expect(text(view.root)).not.toContain('审核写入结果未知'); await click(view.root, '关闭'); expect(close).toHaveBeenCalledOnce()
  })
  it('POST回执丢失后显式关闭及重开仍锁定，只GET精确核对；404或不同原目标不能解除', async () => {
    const row = asset(), saved = vi.fn(), close = vi.fn(); let current = reviewed(row, target()), readStatus = 200
    const fetch = vi.fn(async (_url: string, init: RequestInit = {}) => { if (init.method === 'POST') throw new TypeError('POST response lost'); return response(readStatus === 200 ? current : null, readStatus) }); vi.stubGlobal('fetch', fetch)
    const first = mount(AssetQualityReview, { asset: row, onSaved: saved, onClose: close }); await fill(first.root); await click(first.root, '提交人工审核并读回'); await vi.waitFor(() => expect(text(first.root)).toContain('审核写入结果未知'))
    await click(first.root, '关闭'); expect(close).not.toHaveBeenCalled(); await click(first.root, '确认退出并保留未决记录'); expect(close).toHaveBeenCalledOnce(); first.app.unmount()
    const second = mount(AssetQualityReview, { asset: row, onSaved: saved }); await settle(); expect(button(second.root, '提交人工审核并读回').props.disabled).toBe(true)
    await click(second.root, '提交人工审核并读回'); expect(fetch).toHaveBeenCalledOnce()
    readStatus = 404; await click(second.root, '只读核对原版本审核'); await vi.waitFor(() => expect(text(second.root)).toContain('审核写入结果未知')); expect(saved).not.toHaveBeenCalled()
    readStatus = 200; current = reviewed(row, { ...target(), reference: '其他人工审核目标' }); await click(second.root, '只读核对原版本审核'); await vi.waitFor(() => expect(text(second.root)).toContain('未知锁保留')); expect(saved).not.toHaveBeenCalled()
    current = reviewed(row, target()); await click(second.root, '只读核对原版本审核'); await vi.waitFor(() => expect(saved).toHaveBeenCalledOnce())
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1); expect(fetch.mock.calls.slice(1).every(([url, init]) => !init?.method && url.includes('?version=3'))).toBe(true); expect(calls.bytes).toHaveBeenCalledTimes(2)
  })
  it('原件核验期间组件销毁后迟到返回不能发POST或保存事件', async () => {
    const row = asset(), bytes = deferred<Uint8Array>(), saved = vi.fn(), { fetch } = transport(row); calls.bytes.mockReturnValueOnce(bytes.promise)
    const view = mount(AssetQualityReview, { asset: row, onSaved: saved }); await fill(view.root); await click(view.root, '提交人工审核并读回'); view.app.unmount(); bytes.resolve(new Uint8Array([1, 2, 3])); await settle()
    expect(fetch).not.toHaveBeenCalled(); expect(saved).not.toHaveBeenCalled()
  })
  it('审核POST真正pending时不能关闭或重发，卸载后迟到成功不能清除未知锁或发saved', async () => {
    const row = asset(), post = deferred<Response>(), saved = vi.fn(), close = vi.fn(), fetch = vi.fn(async (_url: string, init: RequestInit = {}) => init.method === 'POST' ? post.promise : response(reviewed(row, target())))
    vi.stubGlobal('fetch', fetch)
    const first = mount(AssetQualityReview, { asset: row, onSaved: saved, onClose: close }); await fill(first.root); await click(first.root, '提交人工审核并读回'); await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce())
    expect(button(first.root, '关闭').props.disabled).toBe(true); await click(first.root, '关闭'); all(first.root, 'button').find(n => n.props.class === 'primary')!.props.onClick(); await settle(); expect(fetch).toHaveBeenCalledOnce(); expect(close).not.toHaveBeenCalled()
    first.app.unmount(); post.resolve(response(reviewed(row, target()))); await settle(); expect(saved).not.toHaveBeenCalled()
    const second = mount(AssetQualityReview, { asset: row, onSaved: saved }); await settle(); expect(text(second.root)).toContain('审核写入结果未知'); expect(button(second.root, '提交人工审核并读回').props.disabled).toBe(true)
    await click(second.root, '只读核对原版本审核'); await vi.waitFor(() => expect(saved).toHaveBeenCalledOnce()); expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  })
  it('已有审核只读展示，不能覆盖或再次提交；行人不能选择骨骼不适用', async () => {
    const row = reviewed(asset(), target()), { fetch } = transport(row), view = mount(AssetQualityReview, { asset: row })
    expect(text(view.root)).toContain('本版人工审核已批准'); expect(text(view.root)).toContain('每版审核不可覆盖'); expect(all(view.root, 'button').some(n => text(n) === '提交人工审核并读回')).toBe(false); expect(fetch).not.toHaveBeenCalled()
    const pedestrian = mount(AssetQualityReview, { asset: { ...asset(), kind: 'pedestrian' } }); const rig = all(pedestrian.root, 'select').find(n => n.props['aria-label'] === '骨骼与蒙皮审核')!
    expect(rig.children.some(n => n.props.value === 'not-applicable')).toBe(false)
  })
})

describe('资产库父子审核事务离开保护', () => {
  async function openLibrary(row: ActorAssetRecord) {
    calls.rows = [row]; const view = mount(AssetLibrary); await settle(); all(view.root, 'button').find(n => n.props.class?.includes('asset-row'))!.props.onClick(); await vi.waitFor(() => expect(all(view.root, 'button').some(n => text(n).trim() === '人工质量审核')).toBe(true)); await click(view.root, '人工质量审核'); await fill(view.root); return view
  }
  function unload() { const listener = (window.addEventListener as ReturnType<typeof vi.fn>).mock.calls.find(([name]) => name === 'beforeunload')![1] as (event: unknown) => void; const event = { preventDefault: vi.fn(), returnValue: undefined as unknown }; listener(event); return event }
  it('子组件原件核验pending阻止父页面离开、刷新和换选，关闭按钮保持当前审核', async () => {
    const row = asset(), { fetch } = transport(row), bytes = deferred<Uint8Array>(); calls.bytes.mockReturnValueOnce(bytes.promise)
    const view = await openLibrary(row); const before = calls.load.mock.calls.length; await click(view.root, '提交人工审核并读回')
    expect(calls.leave[0]({ fullPath: '/compose' })).toBe(false); expect(unload().preventDefault).toHaveBeenCalledOnce(); await settle(); expect(text(view.root)).toContain('写入正在确认中')
    await click(view.root, '重新读取'); expect(calls.load).toHaveBeenCalledTimes(before); await click(view.root, '关闭'); expect(text(view.root)).toContain('人工质量审核 · 第 3 版'); expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
    bytes.resolve(new Uint8Array([1, 2, 3])); await vi.waitFor(() => expect(text(view.root)).toContain('精确版本人工质量审核已保存并独立读回'))
  })
  it('unknown在父页触发离开确认，继续核对保留锁；确认离开只导航不重发审核', async () => {
    const row = asset(); const fetch = vi.fn(async (_url: string, init: RequestInit = {}) => { if (init.method === 'POST') throw new TypeError('lost review'); return response(row) }); vi.stubGlobal('fetch', fetch)
    const view = await openLibrary(row); await click(view.root, '提交人工审核并读回'); await vi.waitFor(() => expect(text(view.root)).toContain('审核写入结果未知'))
    await click(view.root, '关闭'); expect(text(view.root)).toContain('退出保留本会话未知锁'); await click(view.root, '确认退出并保留未决记录'); expect(text(view.root)).not.toContain('人工质量审核 · 第 3 版')
    await click(view.root, '人工质量审核'); expect(text(view.root)).toContain('审核写入结果未知'); expect(button(view.root, '提交人工审核并读回').props.disabled).toBe(true)
    expect(calls.leave[0]({ fullPath: '/compose' })).toBe(false); await settle(); expect(text(view.root)).toContain('仍有写入结果未知'); expect(unload().preventDefault).toHaveBeenCalledOnce()
    await click(view.root, '继续核对'); expect(calls.push).not.toHaveBeenCalled(); expect(button(view.root, '提交人工审核并读回').props.disabled).toBe(true)
    expect(calls.leave[0]({ fullPath: '/compose' })).toBe(false); await settle(); await click(view.root, '确认离开并保留未决记录'); expect(calls.push).toHaveBeenCalledWith('/compose'); expect(calls.leave[0]({ fullPath: '/compose' })).toBe(true); expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  })
})
