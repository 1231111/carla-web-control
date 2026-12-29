import { createRenderer, nextTick, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ToolStudio from './ToolStudio.vue'
import AssetLibrary from './AssetLibrary.vue'
import BlenderAssetDialog from './BlenderAssetDialog.vue'
import VehicleDynamicsSelect from './VehicleDynamicsSelect.vue'
import { AssetFailure, assetDocument, validateAssetDocument, type ActorAssetRecord } from './assetTypes'
import { authoringWriteState } from './authoringWriteState'
import { asset as sample } from './sceneViewport.fixture'
import type { BlenderCandidate } from './blenderAssets'

const calls = vi.hoisted(() => ({ profiles: vi.fn(), process: vi.fn(), tools: vi.fn(), prepare: vi.fn(), save: vi.fn(), retire: vi.fn(), get: vi.fn(), bytes: vi.fn(), bundle: vi.fn(), file: vi.fn(), dynamics: vi.fn(), push: vi.fn(), rows: [] as unknown[], leave: [] as Array<(to: { fullPath: string }) => boolean> }))
vi.mock('./AssetPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('vue-router', async original => ({ ...await original<typeof import('vue-router')>(), onBeforeRouteLeave: (hook: typeof calls.leave[number]) => calls.leave.push(hook), useRouter: () => ({ push: calls.push }) }))
vi.mock('./blenderAssets', async original => ({ ...await original<typeof import('./blenderAssets')>(), loadBlenderProfiles: calls.profiles, processBlenderAsset: calls.process }))
vi.mock('./toolIntegration', async original => ({ ...await original<typeof import('./toolIntegration')>(), readOpenTools: calls.tools, prepareBlenderRegistration: calls.prepare }))
vi.mock('./vehicleDynamics', async original => ({ ...await original<typeof import('./vehicleDynamics')>(), loadVehicleDynamics: calls.dynamics }))
vi.mock('./assetTypes', async original => {
  const { ref } = await import('vue')
  return { ...await original<typeof import('./assetTypes')>(), saveAssetDocument: calls.save, retireAsset: calls.retire, getAssetVersion: calls.get, loadAssetBytes: calls.bytes, loadProductionBundle: calls.bundle,readAssetFile:calls.file,
    useActorAssets: () => ({ assets: ref(calls.rows), loading: ref(false), error: ref(''), status: ref(''), load: vi.fn().mockResolvedValue(undefined) }) }
})
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; selectedIndex?: number; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, value); return [value, value] },
  createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }), setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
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
function candidate(): BlenderCandidate {
  const source = sample(), document = { ...assetDocument(source), assetId: '', name: '', version: 1 }
  return { file: new File([new Uint8Array([1, 2, 3])], 'candidate.glb'), packageBytes: new Uint8Array([4, 5, 6]), packageSha256: 'b'.repeat(64), memberSha256: {} as BlenderCandidate['memberSha256'], report: { blender: '4.5.18 LTS' }, manifest: { license: source.license }, document,
    bundle: { bytes: new Uint8Array([4, 5, 6]), sha256: 'b'.repeat(64), previewSha256: source.source.sha256, fbxSha256: 'c'.repeat(64), manifestSha256: 'd'.repeat(64), profileSha256: 'e'.repeat(64), sourceSha256: 'f'.repeat(64) } }
}
const identity = { assetId: 'tool-component-asset', name: '隔离工具登记模型', blueprintId: 'static.test' }
function returned(value = candidate()): ActorAssetRecord { const { bytes, ...bundle } = value.bundle; return { ...sample(), ...validateAssetDocument({ ...value.document, ...identity }), versionNumbers: [1], productionBundle: { ...bundle, bytes: bytes.length, url: 'ignored', available: true, availabilityError: null } } }
async function accept(root: Node) {
  await click(root, '处理已审核的已有模型'); expect(all(root, 'select')[0].props['onUpdate:modelValue']).toBeTypeOf('function')
  await all(root, 'input').find(n => n.props.type === 'file')!.props.onChange({ target: { files: [new File(['fixture'], 'original.glb')], value: '' } }); await settle(); await click(root, '开始处理已有模型'); await click(root, '进入资产登记')
  for (const [label, value] of [['中文名称', identity.name], ['资产编号', identity.assetId], ['目标蓝图标识', identity.blueprintId]]) { const container = all(root, 'label').find(n => text(n).trim() === label)!; container.children.find(n => n.type === 'input')!.props['onUpdate:modelValue'](value) }
  await settle()
}
beforeEach(() => {
  for(const key of ['tool-asset-registration','asset-library-write']){const state = authoringWriteState(key); state.phase = 'idle'; state.target = null; state.detail = ''; state.generation++}
  calls.rows=[];calls.retire.mockReset();calls.file.mockReset().mockResolvedValue({bytes:new Uint8Array([1,2,3]),sha256:sample().source.sha256})
  calls.leave.length = 0; calls.push.mockReset().mockResolvedValue(undefined); calls.dynamics.mockReset().mockResolvedValue([])
  calls.profiles.mockReset().mockResolvedValue(['vehicle', 'pedestrian', 'traffic-light'].map(kind => ({ id: `profile-${kind}`, name: kind, kind, available: true, sourceSha256: 'f'.repeat(64), license: { name: 'fixture', reference: 'fixture' } })))
  calls.process.mockReset().mockResolvedValue(candidate()); calls.tools.mockReset().mockResolvedValue(['roadgen', 'blender', 'scenariogeneration', 'esmini'].map(id => ({ id, name: id, license: 'test', version: '1', status: id === 'roadgen' ? 'busy' : 'ready', detail: '隔离工具状态' })))
  calls.prepare.mockReset().mockImplementation(async (value: BlenderCandidate, submitted: typeof identity) => ({ document: validateAssetDocument({ ...value.document, ...submitted }), file: value.file, bundle: value.bundle }))
  calls.save.mockReset().mockResolvedValue(returned()); calls.get.mockReset().mockResolvedValue(returned()); calls.bytes.mockReset().mockResolvedValue(new Uint8Array([1, 2, 3])); calls.bundle.mockReset().mockResolvedValue(new Uint8Array([4, 5, 6]))
  vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('HTMLElement', class HTMLElement {}); vi.stubGlobal('window', { location: { search: '?source=registered' }, addEventListener: vi.fn(), removeEventListener: vi.fn() })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('制作入口与真实状态', () => {
  it('缺原件显示具体禁用原因，自主建模不依赖配置上传且不会误发处理请求', async () => {
    const create = vi.fn(), view = mount(BlenderAssetDialog, { initialKind: 'vehicle', onCreateModel: create }); await settle()
    const start = button(view.root, '开始处理已有模型')
    expect(start.props.disabled).toBe(true); expect(start.props.title).toContain('尚未选择原件')
    expect(text(view.root)).toContain('要从零制作')
    await click(view.root, '开始处理已有模型'); expect(calls.process).not.toHaveBeenCalled()
    expect(button(view.root, '自主建模').props.disabled).toBe(false)
    await click(view.root, '自主建模'); expect(create).toHaveBeenCalledWith('vehicle')
  })
  it('工具页创建直接进入建模，已有模型处理单独选择文件', async () => {
    const view = mount(ToolStudio); await settle(); await click(view.root, '车辆模型制作')
    expect(calls.push).toHaveBeenLastCalledWith('/modeling?type=vehicle'); expect(calls.profiles).not.toHaveBeenCalled()
    await click(view.root, '处理已审核的已有模型'); expect(calls.profiles).toHaveBeenCalledOnce()
    expect(text(view.root)).toContain('已有模型处理 · Blender')
    expect(button(view.root, '开始处理已有模型').props.disabled).toBe(true)
  })
  it.each(['vehicle', 'pedestrian', 'traffic-light'] as const)('Blender按%s精确预选现有profile，不自动选择原件或制作', async kind => {
    const view = mount(BlenderAssetDialog, { initialKind: kind }); await settle(); const select = all(view.root, 'select')[0]; expect(select.options[select.selectedIndex!]?.value).toBe(`profile-${kind}`); expect(button(view.root, '开始处理已有模型').props.disabled).toBe(true); expect(calls.process).not.toHaveBeenCalled()
  })
  it('未部署同类配置时不猜测其他profile，未接入配置保持禁用', async () => {
    calls.profiles.mockResolvedValueOnce([{ id: 'vehicle-only', name: '车辆', kind: 'vehicle', available: true }]); const absent = mount(BlenderAssetDialog, { initialKind: 'pedestrian' }); await settle(); const select = all(absent.root, 'select')[0]; expect(select.options[select.selectedIndex!]?.value).toBe(''); expect(button(absent.root, '开始处理已有模型').props.disabled).toBe(true)
    calls.profiles.mockResolvedValueOnce([{ id: 'pending-human', name: '行人', kind: 'pedestrian', available: false, reason: '原件未接入' }]); const pending = mount(BlenderAssetDialog, { initialKind: 'pedestrian' }); await settle(); expect(text(pending.root)).toContain('原件未接入'); expect(button(pending.root, '开始处理已有模型').props.disabled).toBe(true)
  })
  it('资产库三类制作按钮进入对应配置，工具占用中文显示且保留未接入边界', async () => {
    const library = mount(AssetLibrary); await settle(); for (const [label,type] of [['车辆模型制作','vehicle'], ['行人模型制作','person'], ['交通灯模型制作','traffic-light']]) { await click(library.root, label); expect(calls.push).toHaveBeenLastCalledWith(`/modeling?type=${type}`) }; expect(calls.process).not.toHaveBeenCalled(); expect(calls.profiles).not.toHaveBeenCalled()
    const tools = mount(ToolStudio); await settle(); expect(text(tools.root)).toContain('占用中'); expect(text(tools.root)).toContain('工具已核验可用'); expect(text(tools.root)).toContain('工具可用不代表已接入 CARLA')
  })
  it('未知蓝图空动力学档案显示待接入，支持蓝图仍提示设计档案', async () => {
    const unknown = mount(VehicleDynamicsSelect, { blueprintId: 'vehicle.custom-model' }); await settle(); expect(text(unknown.root)).toContain('该蓝图尚未接入'); expect(text(unknown.root)).not.toContain('可先创建设计档案')
    const supported = mount(VehicleDynamicsSelect, { blueprintId: 'vehicle.tesla.model3' }); await settle(); expect(text(supported.root)).toContain('可先创建设计档案')
  })
})

describe('工具资产登记事务', () => {
  it('制作候选先完整核验并验证身份，一次保存成功后禁止原候选重发', async () => {
    const view = mount(ToolStudio); await settle(); await accept(view.root); await click(view.root, '保存到主平台资产库'); expect(calls.prepare).toHaveBeenCalledOnce(); expect(calls.save).toHaveBeenCalledOnce(); expect(button(view.root, '已登记并核对').props.disabled).toBe(true); await click(view.root, '已登记并核对'); expect(calls.save).toHaveBeenCalledOnce()
  })
  it('预核验期间不发写，父导航/关闭保护；组件卸载后迟到候选不能开始登记', async () => {
    const wait = deferred<Awaited<ReturnType<typeof calls.prepare>>>(); calls.prepare.mockReturnValueOnce(wait.promise); const view = mount(ToolStudio); await settle(); await accept(view.root); await click(view.root, '保存到主平台资产库')
    expect(calls.leave[0]({ fullPath: '/assets' })).toBe(false); expect(button(view.root, '行人模型制作').props.disabled).toBe(true); expect(calls.save).not.toHaveBeenCalled(); view.app.unmount(); const value = candidate(); wait.resolve({ document: validateAssetDocument({ ...value.document, ...identity }), file: value.file, bundle: value.bundle }); await settle(); expect(calls.save).not.toHaveBeenCalled()
  })
  it('unknown禁止换候选和原写重发，重开无候选仍锁且只GET文档、GLB、ZIP核对', async () => {
    calls.save.mockRejectedValueOnce(new AssetFailure('提交回执丢失', true)); const first = mount(ToolStudio); await settle(); await accept(first.root); await click(first.root, '保存到主平台资产库'); expect(text(first.root)).toContain('资产登记结果未知'); expect(button(first.root, '行人模型制作').props.disabled).toBe(true)
    await click(first.root, '行人模型制作'); expect(calls.process).toHaveBeenCalledOnce(); first.app.unmount()
    const second = mount(ToolStudio); await settle(); expect(text(second.root)).toContain('资产登记结果未知'); expect(text(second.root)).not.toContain('登记制作候选'); expect(button(second.root, '车辆模型制作').props.disabled).toBe(true)
    calls.get.mockRejectedValueOnce(new Error('404')); await click(second.root, '只读核对精确版本与原件'); expect(text(second.root)).toContain('未知锁保留'); expect(calls.save).toHaveBeenCalledOnce()
    await click(second.root, '只读核对精确版本与原件'); expect(text(second.root)).toContain('精确版本及原件、制作包已独立读回确认'); expect(calls.get).toHaveBeenLastCalledWith(identity.assetId, 1, expect.any(AbortSignal)); expect(calls.bytes).toHaveBeenCalledOnce(); expect(calls.bundle).toHaveBeenCalledOnce(); expect(calls.save).toHaveBeenCalledOnce()
  })
  it.each(['document', 'bundle', 'bytes', 'zip'])('只读核对%s不符不能解除unknown或重新登记', async mismatch => {
    calls.save.mockRejectedValueOnce(new AssetFailure('未知', true)); const view = mount(ToolStudio); await settle(); await accept(view.root); await click(view.root, '保存到主平台资产库')
    const row = returned(); if (mismatch === 'document') row.name = '不同文档'; if (mismatch === 'bundle') row.productionBundle!.sourceSha256 = '0'.repeat(64); if (mismatch === 'bytes') calls.bytes.mockRejectedValueOnce(new Error('GLB摘要错误')); if (mismatch === 'zip') calls.bundle.mockRejectedValueOnce(new Error('ZIP摘要错误')); calls.get.mockResolvedValueOnce(row)
    await click(view.root, '只读核对精确版本与原件'); expect(text(view.root)).toContain('未知锁保留'); expect(button(view.root, '车辆模型制作').props.disabled).toBe(true); expect(calls.save).toHaveBeenCalledOnce()
  })
  it('unknown导航须显式确认，硬刷新被保护；真正pending卸载后重开仍unknown', async () => {
    const write = deferred<ActorAssetRecord>(); calls.save.mockReturnValueOnce(write.promise); const first = mount(ToolStudio); await settle(); await accept(first.root); await click(first.root, '保存到主平台资产库'); expect(calls.leave[0]({ fullPath: '/assets' })).toBe(false)
    first.app.unmount(); write.resolve(returned()); await settle(); calls.leave.length = 0; const second = mount(ToolStudio); await settle(); expect(text(second.root)).toContain('资产登记结果未知'); expect(calls.leave[0]({ fullPath: '/assets' })).toBe(false); await settle()
    const unload = (window.addEventListener as ReturnType<typeof vi.fn>).mock.calls.filter(([name]) => name === 'beforeunload').at(-1)![1], event = { preventDefault: vi.fn(), returnValue: undefined }; unload(event); expect(event.preventDefault).toHaveBeenCalledOnce()
    await click(second.root, '继续核对'); expect(calls.push).not.toHaveBeenCalled(); expect(calls.leave[0]({ fullPath: '/assets' })).toBe(false); await settle(); await click(second.root, '确认离开并保留未决记录'); expect(calls.push).toHaveBeenCalledWith('/assets'); expect(calls.leave[0]({ fullPath: '/assets' })).toBe(true); expect(calls.save).toHaveBeenCalledOnce()
  })
})

describe('资产库通用登记及退役同类事务',()=>{
  async function select(root:Node){all(root,'button').find(n=>n.props.class?.includes('asset-row'))!.props.onClick();await settle()}
  async function genericCandidate(root:Node){
    await click(root,'处理已审核的已有模型');await all(root,'input').find(n=>n.props.type==='file')!.props.onChange({target:{files:[new File(['fixture'],'original.glb')],value:''}});await settle();await click(root,'开始处理已有模型');await click(root,'进入资产登记')
    for(const [label,value]of [['中文名称',identity.name],['资产编号',identity.assetId],['蓝图标识',identity.blueprintId]]){const host=all(root,'label').find(n=>text(n).trim()===label)!;host.children.find(n=>n.type==='input')!.props['onUpdate:modelValue'](value)}await settle()
  }
  it('通用候选登记unknown关闭重开保留目标，只读精确文档、GLB、ZIP后解锁',async()=>{
    calls.save.mockRejectedValueOnce(new AssetFailure('登记回执丢失',true));const first=mount(AssetLibrary);await settle();await genericCandidate(first.root);await click(first.root,'保存并读回核验');expect(text(first.root)).toContain('资产操作结果未知');expect(button(first.root,'保存并读回核验').props.disabled).toBe(true)
    await click(first.root,'保存并读回核验');expect(calls.save).toHaveBeenCalledOnce();await click(first.root,'取消');expect(text(first.root)).toContain('退出保留本会话未决目标');await click(first.root,'确认退出并保留未决记录');first.app.unmount()
    const second=mount(AssetLibrary);await settle();expect(text(second.root)).toContain('资产操作结果未知');await click(second.root,'登记已有模型资料');expect(all(second.root,'button').some(n=>text(n)==='保存并读回核验')).toBe(false)
    calls.get.mockRejectedValueOnce(new Error('404'));await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('未知锁保留');await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('原登记文档、GLB及完整制作包已只读确认');expect(calls.bytes).toHaveBeenCalledOnce();expect(calls.bundle).toHaveBeenCalledOnce();expect(calls.save).toHaveBeenCalledOnce();expect(calls.get).toHaveBeenCalledWith(identity.assetId,1,expect.any(AbortSignal))
  })
  it('通用新版本pending卸载保持unknown，精确新版文档未一致不能确认或重发',async()=>{
    const row=returned();calls.rows=[row];calls.get.mockResolvedValue(row);const wait=deferred<ActorAssetRecord>();calls.save.mockReturnValueOnce(wait.promise);const first=mount(AssetLibrary);await settle();await select(first.root);await click(first.root,'登记新版本');await click(first.root,'保存并读回核验');expect(calls.save).toHaveBeenCalledOnce();expect(calls.leave[0]({fullPath:'/compose'})).toBe(false);first.app.unmount();wait.resolve({...row,version:2,versionNumbers:[1,2]});await settle()
    const second=mount(AssetLibrary);await settle();await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('未知锁保留');calls.get.mockResolvedValue({...row,version:2,versionNumbers:[1,2]});await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('原登记文档、GLB及完整制作包已只读确认');expect(calls.save).toHaveBeenCalledOnce()
  })
  it('退役unknown只读核对精确及最新状态，不重发DELETE、不用不可用原件冒充退役证据',async()=>{
    const row=returned();calls.rows=[row];calls.get.mockResolvedValue(row);calls.retire.mockRejectedValueOnce(new AssetFailure('退役未知',true));const first=mount(AssetLibrary);await settle();await select(first.root);await click(first.root,'退役资产');await click(first.root,'确认退役');expect(text(first.root)).toContain('资产操作结果未知');await click(first.root,'确认退役');expect(calls.retire).toHaveBeenCalledOnce();first.app.unmount()
    const second=mount(AssetLibrary);await settle();await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('未知锁保留');calls.get.mockResolvedValue({...row,status:'retired',available:false});await click(second.root,'只读核对原资产操作');expect(text(second.root)).toContain('原退役精确版本已只读确认');expect(calls.retire).toHaveBeenCalledOnce();expect(calls.bytes).not.toHaveBeenCalled();expect(calls.bundle).not.toHaveBeenCalled();expect(calls.get).toHaveBeenCalledWith(identity.assetId,undefined,expect.any(AbortSignal))
  })
  it.each([false,true])('历史升版（重选同源File=%s）提交前冻结latest包/帧，缺包或错帧不确认',async withFile=>{
    const latest={...returned(),version:2,versionNumbers:[1,2]},old={...latest,version:1,productionBundle:undefined},updated={...latest,version:3,versionNumbers:[1,2,3]};latest.frameDeclaration=structuredClone(latest.frameDeclaration);latest.frameDeclaration!.source.reference='最新版本独立坐标依据';updated.frameDeclaration=latest.frameDeclaration
    calls.rows=[latest];calls.get.mockResolvedValue(latest).mockResolvedValueOnce(old);calls.save.mockRejectedValueOnce(new AssetFailure('版本写回丢失',true));const view=mount(AssetLibrary);await settle();await select(view.root);await click(view.root,'登记新版本');if(withFile){await all(view.root,'input').find(n=>n.props.type==='file'&&n.props.accept!=='.json,application/json')!.props.onChange({target:{files:[new File(['fixture'],old.source.fileName)],value:''}});await settle()}await click(view.root,'保存并读回核验')
    expect(calls.get).toHaveBeenCalledWith(identity.assetId,2,expect.any(AbortSignal));expect(calls.save).toHaveBeenCalledOnce();const frozen=authoringWriteState<{document:{version:number};bundle:{sha256:string};frame:{source:{reference:string}}}>('asset-library-write').target!;expect(frozen.document.version).toBe(3);expect(frozen.bundle.sha256).toBe(latest.productionBundle!.sha256);expect(frozen.frame.source.reference).toBe('最新版本独立坐标依据')
    calls.get.mockResolvedValueOnce({...updated,productionBundle:undefined});await click(view.root,'只读核对原资产操作');expect(text(view.root)).toContain('制作包与原目标不一致');calls.get.mockResolvedValueOnce({...updated,frameDeclaration:old.frameDeclaration});await click(view.root,'只读核对原资产操作');expect(text(view.root)).toContain('坐标声明与原目标不一致');calls.get.mockResolvedValue(updated);await click(view.root,'只读核对原资产操作');expect(text(view.root)).toContain('原登记文档、GLB及完整制作包已只读确认');expect(calls.save).toHaveBeenCalledOnce()
  })
  it('通用升版读旧精确目标时卸载，不发迟到保存；核对途中卸载不清unknown',async()=>{
    const row=returned();calls.rows=[row];calls.get.mockResolvedValue(row);const first=mount(AssetLibrary);await settle();await select(first.root);await click(first.root,'登记新版本');const previous=deferred<ActorAssetRecord>();calls.get.mockReturnValueOnce(previous.promise);await click(first.root,'保存并读回核验');first.app.unmount();previous.resolve(row);await settle();expect(calls.save).not.toHaveBeenCalled()
    calls.save.mockRejectedValueOnce(new AssetFailure('写结果未知',true));const second=mount(AssetLibrary);await settle();await select(second.root);await click(second.root,'登记新版本');await click(second.root,'保存并读回核验');const bytes=deferred<Uint8Array>();calls.bytes.mockReturnValueOnce(bytes.promise);calls.get.mockResolvedValue({...row,version:2,versionNumbers:[1,2]});await click(second.root,'只读核对原资产操作');second.app.unmount();bytes.resolve(new Uint8Array([1,2,3]));await settle()
    const reopened=mount(AssetLibrary);await settle();expect(text(reopened.root)).toContain('资产操作结果未知');expect(authoringWriteState('asset-library-write').phase).toBe('unknown');expect(calls.save).toHaveBeenCalledOnce()
  })
})
