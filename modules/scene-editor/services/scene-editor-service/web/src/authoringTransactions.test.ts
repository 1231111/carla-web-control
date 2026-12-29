import { createRenderer, h, nextTick, ref, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import VehicleDynamicsEditor from './VehicleDynamicsEditor.vue'
import VehicleActorDialog from './VehicleActorDialog.vue'
import ActorEditorDialog from './ActorEditorDialog.vue'
import DynamicsValueInput from './DynamicsValueInput.vue'
import AssetFrameReview from './AssetFrameReview.vue'
import { VehicleDynamicsFailure } from './vehicleDynamics'
import { AssetFailure } from './assetTypes'
import { authoringWriteState, beginAuthoringWrite, finishAuthoringWrite } from './authoringWriteState'

const calls = vi.hoisted(() => ({ saveDynamics: vi.fn(), readDynamics: vi.fn(), listDynamics: vi.fn(), matrix: vi.fn(), saveAsset: vi.fn(), asset: vi.fn(), bytes: vi.fn() }))
vi.mock('./AssetPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('./VehicleDynamicsSelect.vue', () => ({ default: { render: () => null } }))
vi.mock('./vehicleDynamics', async original => ({ ...await original<typeof import('./vehicleDynamics')>(), saveVehicleDynamics: calls.saveDynamics,
  readVehicleDynamics: calls.readDynamics, loadVehicleDynamics: calls.listDynamics, loadVehicleDynamicsCapabilities: calls.matrix }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), saveAssetDocument: calls.saveAsset, getAssetVersion: calls.asset, loadAssetBytes: calls.bytes }))

type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const value = node('#static'); value.text = html; value.parent = parent; const index = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(index < 0 ? parent.children.length : index, 0, value); return [value, value] }, createElement: type => node(type), createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, p, before) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = p; const at = before ? p.children.indexOf(before) : -1; p.children.splice(at < 0 ? p.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) }, patchProp: (n, key, _old, value) => { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
function mount(component: Component, props: Record<string, unknown> = {}) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); apps.push(app); return { root, app } }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
function button(root: Node, label: string) { const result = all(root, 'button').find(row => text(row).trim() === label); expect(result, label).toBeTruthy(); return result! }
async function click(root: Node, label: string) { button(root, label).props.onClick(); await settle() }
async function settle() { for (let i = 0; i < 5; i++) { await Promise.resolve(); await nextTick() } }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }
const config = { model: 'tesla-model3', nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2' as const, blueprintId: 'vehicle.tesla.model3', targetCarlaVersion: '1.0', source: '隔离事务验证', params: { massKg: 1850 } } }
const profile = { resourceId: 'dyn-fixture', resourceVersion: 1, resourceType: 'vehicle' as const, name: '已有档案', blueprintId: config.nativePhysics.blueprintId, config, sha256: 'a'.repeat(64) }
const asset = { schemaVersion: 'aw-hil.actor-asset/1', assetId: 'transaction-car', version: 1, kind: 'vehicle', blueprintId: config.nativePhysics.blueprintId, name: '事务测试车', dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 }, collision: { shape: 'box', dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 }, center: { x: 0, y: 0, z: 0 } }, physics: ['wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio'].map(key => ({key,value:null,unit:'1',source:'fixture',effect:'unavailable',reason:'fixture unavailable'})), source: { fileName: 'fixture.glb', sha256: 'b'.repeat(64), origin: 'test fixture' }, license: { name: 'fixture', reference: 'test fixture' }, dynamicsProfile: { resourceId: profile.resourceId, resourceVersion: 1, resourceType: 'vehicle' }, available: true, status: 'active', versionNumbers: [1] }
async function design(root: Node) { await click(root, '从此档案设计新版本'); const field = all(root, 'input').find(row => row.props.placeholder === '填写车辆及参数工况名称')!; field.props['onUpdate:modelValue']('修改档案'); const number = all(root, 'input').find(row => row.props.type === 'number')!; number.props.onInput({ target: { value: '1900' } }); await settle() }
beforeEach(() => { calls.saveDynamics.mockReset(); calls.readDynamics.mockReset().mockResolvedValue(structuredClone(profile)); calls.listDynamics.mockReset().mockResolvedValue([]); calls.asset.mockReset().mockResolvedValue(structuredClone(asset)); calls.bytes.mockReset().mockResolvedValue(new Uint8Array([1,2,3])); calls.saveAsset.mockReset(); calls.matrix.mockReset().mockResolvedValue({ schemaVersion: 'aw-hil.dynamics-capability-matrix/1', targetCarlaVersions: ['1.0'], productionAccepted: false, parameters: [{ key: 'massKg', labelZh: '整车质量', unit: 'kg', versions: { '1.0': { status: 'supported', evidence: 'fixture' } } }] }); vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('HTMLElement', class HTMLElement {}); vi.stubGlobal('window', { addEventListener() {}, removeEventListener() {} }) })
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('制作写事务生产边界', () => {
  it('差速器下拉展示原生四种中文枚举并发送数值，零不会变成空值', () => {
    const update = vi.fn(), value = mount(DynamicsValueInput, { field: 'differentialType', modelValue: 0, 'onUpdate:modelValue': update })
    const select = all(value.root, 'select')[0]!, options = all(value.root, 'option').filter(row => typeof row.props.value === 'number')
    expect(select.props['aria-label']).toBe('差速器驱动类型'); expect(select.props.value).toBe(0)
    expect(options.map(row => [row.props.value, text(row)])).toEqual([[0, '0 · 未定义（原生值）'], [1, '1 · 四轮驱动'], [2, '2 · 前轮驱动'], [3, '3 · 后轮驱动']])
    for (const number of [0, 1, 2, 3]) {
      select.props.onChange({ target: { value: String(number) } })
      expect(update).toHaveBeenLastCalledWith(number)
    }
    expect(update.mock.calls.every(([number]) => typeof number === 'number')).toBe(true)
    select.props.onChange({ target: { value: '4' } }); expect(update).toHaveBeenCalledTimes(4)
  })
  it('禁用差速器下拉时陈旧change事件不发送数值', () => {
    const update = vi.fn(), value = mount(DynamicsValueInput, { field: 'differentialType', modelValue: 2, disabled: true, 'onUpdate:modelValue': update })
    const select = all(value.root, 'select')[0]!
    expect(select.props.disabled).toBe(true); expect(select.props.value).toBe(2)
    select.props.onChange({ target: { value: '3' } }); expect(update).not.toHaveBeenCalled()
  })
  it.each([
    ['massKg', 1800], ['useAutomaticGears', true],
    ['torqueCurve', [[0, 100], [1000, 200]]], ['forwardGearRatios', [3, 2]],
  ])('禁用%s时忽略迟到的输入和曲线按钮事件', (field, modelValue) => {
    const update = vi.fn(), value = mount(DynamicsValueInput, { field, modelValue, disabled: true, 'onUpdate:modelValue': update })
    for (const control of [...all(value.root, 'input'), ...all(value.root, 'select')]) {
      control.props.onInput?.({ target: { value: '2' } })
      control.props.onChange?.({ target: { value: 'false' } })
    }
    for (const control of all(value.root, 'button')) control.props.onClick?.()
    expect(update).not.toHaveBeenCalled()
  })
  it('原生对象动力学子写未知时不可应用，明确退出保留未决，重开仍锁定且核对后才能绑定', async () => {
    const actor = { id: 'native-ui-car', name: '软件原生车', kind: 'vehicle', role: 'ego', assetId: 'carla-native-' + 'c'.repeat(64), assetVersion: 1, assetDigest: 'c'.repeat(64), blueprintId: config.nativePhysics.blueprintId,
      pose: { x: 1, y: 2, z: 0, yawDeg: 0 }, speedMps: 0, route: [], behaviors: [], dynamicsProfile: { resourceId: profile.resourceId, resourceVersion: 1, resourceType: 'vehicle' } }
    calls.saveDynamics.mockRejectedValueOnce(new VehicleDynamicsFailure('软件夹具未知', true))
    const close = vi.fn(), apply = vi.fn(), first = mount(ActorEditorDialog, { actor, actors: [actor], nativeDynamics: true, onClose: close, onApply: apply })
    all(first.root, 'button').find(row => text(row).startsWith('资产详情'))!.props.onClick(); await settle(); await design(first.root); await click(first.root, '保存动力学档案并绑定')
    expect(button(first.root, '应用修改').props.disabled).toBe(true)
    button(first.root, '应用修改').props.onClick(); expect(apply).not.toHaveBeenCalled()
    await click(first.root, '取消'); expect(close).not.toHaveBeenCalled()
    await click(first.root, '确认退出并保留未决记录'); expect(close).toHaveBeenCalledWith(true)
    first.app.unmount()
    const second = mount(ActorEditorDialog, { actor, actors: [actor], nativeDynamics: true, onApply: apply }); all(second.root, 'button').find(row => text(row).startsWith('资产详情'))!.props.onClick(); await settle()
    expect(button(second.root, '应用修改').props.disabled).toBe(true); expect(calls.saveDynamics).toHaveBeenCalledOnce()
    calls.readDynamics.mockResolvedValueOnce({ ...profile, resourceVersion: 2, name: '修改档案', config: { ...config, nativePhysics: { ...config.nativePhysics, params: { massKg: 1900 } } } })
    await click(second.root, '只读核对原提交目标'); await click(second.root, '应用修改')
    expect(apply).toHaveBeenCalledWith(expect.objectContaining({ dynamicsProfile: { resourceId: profile.resourceId, resourceVersion: 2, resourceType: 'vehicle' } }))
    expect(actor.dynamicsProfile.resourceVersion).toBe(1); expect(calls.saveDynamics).toHaveBeenCalledOnce()
  })
  it('动力学写结果未知后重新开始设计不能解除锁，关闭再开仍保持未决', async () => {
    calls.saveDynamics.mockRejectedValue(new VehicleDynamicsFailure('测试：结果未知', true))
    const first = mount(VehicleDynamicsEditor, { blueprintId: config.nativePhysics.blueprintId, modelValue: profile }); await design(first.root); await click(first.root, '保存动力学档案并绑定')
    expect(calls.saveDynamics).toHaveBeenCalledOnce(); expect(button(first.root, '新建动力学设计').props.disabled).toBe(true)
    first.app.unmount(); const reopened = mount(VehicleDynamicsEditor, { blueprintId: config.nativePhysics.blueprintId, modelValue: profile }); await settle()
    expect(text(reopened.root)).toContain('结果未知'); expect(button(reopened.root, '新建动力学设计').props.disabled).toBe(true)
    calls.readDynamics.mockRejectedValueOnce(new Error('404 未找到'));await click(reopened.root,'只读核对原提交目标');expect(button(reopened.root,'新建动力学设计').props.disabled).toBe(true)
    calls.readDynamics.mockResolvedValueOnce({...profile,resourceVersion:2,name:'修改档案',config:{...config,nativePhysics:{...config.nativePhysics,params:{massKg:1900}}}})
    await click(reopened.root,'只读核对原提交目标');expect(button(reopened.root,'新建动力学设计').props.disabled).toBe(false);expect(calls.saveDynamics).toHaveBeenCalledOnce()
  })
  it('动力学子写入在途时父向导取消与换步不销毁事务', async () => {
    const wait = deferred<typeof profile>(); calls.saveDynamics.mockReturnValue(wait.promise)
    const close = vi.fn(), parent = mount(VehicleActorDialog, { asset, onClose: close }); await settle(); await click(parent.root, '下一步'); await click(parent.root, '下一步'); await design(parent.root)
    button(parent.root, '保存动力学档案并绑定').props.onClick(); await settle()
    expect(button(parent.root, '取消').props.disabled).toBe(true); expect(button(parent.root, '上一步').props.disabled).toBe(true)
    button(parent.root, '取消').props.onClick(); await settle(); expect(close).not.toHaveBeenCalled(); wait.resolve({ ...profile, resourceVersion: 2 }); await settle()
  })
  it('坐标审核写结果未知不允许重发，重开锁保留且只有完整精确读回可确认', async () => {
    calls.saveAsset.mockRejectedValue(new AssetFailure('测试坐标回执丢失',true));const saved=vi.fn(),first=mount(AssetFrameReview,{asset,onSaved:saved})
    const selects=all(first.root,'select');selects[0].props['onUpdate:modelValue']('+X');selects[1].props['onUpdate:modelValue']('+Z');selects[2].props['onUpdate:modelValue']('+X');selects[3].props['onUpdate:modelValue']('+Z')
    all(first.root,'input').filter(row=>row.props.type==='number').forEach(input=>input.props['onUpdate:modelValue']('0'))
    all(first.root,'textarea')[0].props['onUpdate:modelValue']('隔离测试明确的建模轴向审核记录');all(first.root,'input').find(row=>row.props.type==='checkbox')!.props['onUpdate:modelValue'](true)
    await click(first.root,'登记坐标新版本并读回');expect(calls.saveAsset).toHaveBeenCalledOnce();expect(button(first.root,'登记坐标新版本并读回').props.disabled).toBe(true)
    button(first.root,'登记坐标新版本并读回').props.onClick();await settle();expect(calls.saveAsset).toHaveBeenCalledOnce();first.app.unmount()
    const reopened=mount(AssetFrameReview,{asset,onSaved:saved});await settle();expect(text(reopened.root)).toContain('结果未知');expect(button(reopened.root,'登记坐标新版本并读回').props.disabled).toBe(true)
    calls.asset.mockRejectedValueOnce(new Error('404 未找到'));await click(reopened.root,'只读核对坐标精确版本');expect(saved).not.toHaveBeenCalled();expect(text(reopened.root)).toContain('未知锁继续保留')
    const document=calls.saveAsset.mock.calls[0][0],declaration=calls.saveAsset.mock.calls[0][5]
    calls.asset.mockResolvedValueOnce({...asset,...document,frameDeclaration:{...declaration,recordedBy:'test-admin',recordedAt:'2026-12-22T00:00:00Z'}})
    await click(reopened.root,'只读核对坐标精确版本');expect(saved).toHaveBeenCalledOnce();expect(calls.asset).toHaveBeenLastCalledWith(asset.assetId,2,expect.any(AbortSignal));expect(calls.bytes).toHaveBeenCalledOnce();expect(calls.saveAsset).toHaveBeenCalledOnce()
  })
  it('车辆资产未知可以明确退出，但重开原目标仍锁定且只读精确核对后才确认', async () => {
    calls.saveAsset.mockRejectedValueOnce(new AssetFailure('测试资产写后回执丢失',true));const saved=vi.fn(),close=vi.fn(),first=mount(VehicleActorDialog,{asset,onSaved:saved,onClose:close});await settle();await click(first.root,'下一步');await click(first.root,'下一步');await click(first.root,'创建车辆并独立读回')
    expect(calls.saveAsset).toHaveBeenCalledOnce();expect(button(first.root,'创建车辆并独立读回').props.disabled).toBe(true);await click(first.root,'取消');expect(close).not.toHaveBeenCalled();await click(first.root,'确认退出并保留未决记录');expect(close).toHaveBeenCalledOnce();first.app.unmount()
    const second=mount(VehicleActorDialog,{asset,onSaved:saved});await settle();expect(text(second.root)).toContain('车辆写入结果未知');const document=calls.saveAsset.mock.calls[0][0]
    calls.asset.mockResolvedValueOnce({...asset,...document});await click(second.root,'只读核对车辆精确版本');expect(saved).toHaveBeenCalledOnce();expect(calls.saveAsset).toHaveBeenCalledOnce();expect(calls.asset).toHaveBeenLastCalledWith(asset.assetId,2,expect.any(AbortSignal))
  })
  it('组件代次改变后迟到的动力学成功不会绑定到新蓝图', async () => {
    const wait=deferred<typeof profile>(),blueprint=ref(config.nativePhysics.blueprintId),updated=vi.fn();calls.saveDynamics.mockReturnValueOnce(wait.promise)
    const wrapper={setup:()=>()=>h(VehicleDynamicsEditor,{blueprintId:blueprint.value,modelValue:profile,'onUpdate:modelValue':updated})},view=mount(wrapper)
    await design(view.root);button(view.root,'保存动力学档案并绑定').props.onClick();await settle();blueprint.value='vehicle.nissan.patrol';await settle();wait.resolve({...profile,resourceVersion:2});await settle();expect(updated).not.toHaveBeenCalled()
  })
  it('新建动力学没有可靠资源编号时，目录相似项不能解除未知锁', async () => {
    calls.saveDynamics.mockRejectedValueOnce(new VehicleDynamicsFailure('新建回执完全丢失',true));calls.listDynamics.mockResolvedValue([{...profile,blueprintId:'vehicle.nissan.patrol'}])
    const view=mount(VehicleDynamicsEditor,{blueprintId:'vehicle.nissan.patrol'});await click(view.root,'新建动力学设计')
    all(view.root,'input').find(row=>row.props.placeholder==='填写车辆及参数工况名称')!.props['onUpdate:modelValue']('新建未知档案')
    all(view.root,'input').find(row=>row.props.placeholder==='实测档案、厂家资料或明确标识的工程设计记录')!.props['onUpdate:modelValue']('隔离界面测试非实测')
    all(view.root,'select').find(row=>row.props['aria-label']==='目标 CARLA 版本')!.props['onUpdate:modelValue']('1.0')
    all(view.root,'input').find(row=>row.props.type==='checkbox')!.props.onChange({target:{checked:true}});await settle();all(view.root,'input').find(row=>row.props.type==='number')!.props.onInput({target:{value:'1900'}})
    await click(view.root,'保存动力学档案并绑定');expect(calls.saveDynamics).toHaveBeenCalledOnce();await click(view.root,'只读核对原提交目标');expect(text(view.root)).toContain('不能据相似记录');expect(button(view.root,'新建动力学设计').props.disabled).toBe(true);expect(calls.saveDynamics).toHaveBeenCalledOnce()
  })
  it('会话容量满拒绝呈现为只读提示，过期组件句柄不能在登记外发写',async()=>{
    const view=mount(VehicleDynamicsEditor,{blueprintId:'vehicle.fixture-capacity'});await settle()
    for(let i=0;i<64;i++){const state=authoringWriteState('capacity-'+i);if(state.phase!=='blocked')finishAuthoringWrite(state,beginAuthoringWrite(state,{operation:i}),'unknown')}
    await settle();expect(button(view.root,'新建动力学设计').props.disabled).toBe(true);expect(text(view.root)).toContain('原编辑句柄已回收')
    const blocked=mount(VehicleDynamicsEditor,{blueprintId:'vehicle.fixture-overflow'});await settle();expect(text(blocked.root)).toContain('当前操作未受理');expect(button(blocked.root,'新建动力学设计').props.disabled).toBe(true)
    button(blocked.root,'新建动力学设计').props.onClick();await settle();expect(calls.saveDynamics).not.toHaveBeenCalled()
  })
})
