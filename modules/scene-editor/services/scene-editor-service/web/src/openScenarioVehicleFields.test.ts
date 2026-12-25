import { createRenderer, h, nextTick, ref, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OpenScenarioVehicleFields, { type OpenScenarioVehicleDraft } from './OpenScenarioVehicleFields.vue'
import VehicleActorDialog from './VehicleActorDialog.vue'
import { assetDocument, readonlyKeys, validateAssetDocument, type ActorAssetDocument, type ActorAssetRecord, type OpenScenarioVehicle } from './assetTypes'

const calls = vi.hoisted(() => ({ readDynamics: vi.fn(), asset: vi.fn(), save: vi.fn(), file: vi.fn() }))
vi.mock('./AssetPreview.vue', () => ({ default: { render: () => null } }))
vi.mock('./VehicleDynamicsEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('./vehicleDynamics', async original => ({ ...await original<typeof import('./vehicleDynamics')>(), readVehicleDynamics: calls.readDynamics }))
vi.mock('./assetTypes', async original => ({ ...await original<typeof import('./assetTypes')>(), getAssetVersion: calls.asset, saveAssetDocument: calls.save, readAssetFile: calls.file }))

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
function mount(component: Component, props: Record<string, unknown> = {}) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); apps.push(app); return root }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
async function settle() { for (let i = 0; i < 5; i++) { await Promise.resolve(); await nextTick() } }
function field(root: Node, label: string) { const value = all(root, 'input').find(n => n.props['aria-label'] === label); expect(value, label).toBeTruthy(); return value! }
async function input(root: Node, label: string, value: string) { field(root, label).props.onInput({ target: { value, valueAsNumber: Number(value) } }); await settle() }
async function click(root: Node, label: string) { const value = all(root, 'button').find(n => text(n).trim() === label); expect(value, label).toBeTruthy(); value!.props.onClick(); await settle() }
async function enable(root: Node, value = true) { field(root, '填写 OpenSCENARIO 车辆目录').props.onChange({ target: { checked: value } }); await settle() }
function catalog(): OpenScenarioVehicle { return { source: '离线界面夹具，非标定证据', performance: { maxSpeedMps: 30, maxAccelerationMps2: 2, maxDecelerationMps2: 5 }, frontAxle: { maxSteering: .4, wheelDiameter: .6, trackWidth: 1.5, positionX: 1.2, positionZ: 0 }, rearAxle: { maxSteering: 0, wheelDiameter: .6, trackWidth: 1.5, positionX: -1.2, positionZ: 0 } } }
function asset(id = 'osc-ui-vehicle'): ActorAssetRecord { return { schemaVersion: 'aw-hil.actor-asset/1', assetId: id, version: 1, kind: 'vehicle', blueprintId: 'vehicle.tesla.model3', name: '目录测试车', dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 }, collision: { shape: 'box', dimensions: { lengthM: 4, widthM: 2, heightM: 1.5 }, center: { x: 0, y: 0, z: 0 } }, physics: readonlyKeys.map(key => ({ key, value: null, unit: '1', source: '离线测试', effect: 'unavailable', reason: '无原生证据' })), source: { fileName: 'fixture.glb', sha256: 'b'.repeat(64), origin: '离线测试' }, license: { name: 'fixture', reference: 'fixture' }, dynamicsProfile: { resourceId: 'osc-ui-dynamics', resourceVersion: 1, resourceType: 'vehicle' }, available: true, status: 'active', versionNumbers: [1] } }
function harness(initial?: OpenScenarioVehicleDraft) { const value = ref(initial), updates = vi.fn(); const root = mount({ setup: () => () => h(OpenScenarioVehicleFields, { modelValue: value.value, 'onUpdate:modelValue': next => { value.value = next; updates(next) } }) }); return { value, updates, root } }
async function fill(root: Node) {
  await input(root, 'OpenSCENARIO 目录数据来源', catalog().source)
  for (const [label, value] of [['最大速度（m/s）', '30'], ['最大加速度（m/s²）', '2'], ['最大减速度（m/s²）', '5'], ['前轴最大转角（rad）', '.4'], ['前轴车轮直径（m）', '.6'], ['前轴轮距（m）', '1.5'], ['前轴纵向位置 X（m）', '1.2'], ['前轴垂向位置 Z（m）', '0'], ['后轴最大转角（rad）', '0'], ['后轴车轮直径（m）', '.6'], ['后轴轮距（m）', '1.5'], ['后轴纵向位置 X（m）', '-1.2'], ['后轴垂向位置 Z（m）', '0']]) await input(root, label, value)
}
beforeEach(() => {
  calls.asset.mockReset().mockResolvedValue(asset()); calls.readDynamics.mockReset().mockResolvedValue({ blueprintId: 'vehicle.tesla.model3' }); calls.save.mockReset().mockImplementation(async (document: ActorAssetDocument) => ({ ...asset(), ...document }))
  calls.file.mockReset().mockResolvedValue({ bytes: new Uint8Array([1, 2, 3]), sha256: 'b'.repeat(64) })
  vi.stubGlobal('document', { activeElement: null }); vi.stubGlobal('HTMLElement', class HTMLElement {})
})

describe('未接入车型的真实模型登记流程', () => {
  async function newVehicle(blueprint: string, id: string, sourceMode: 'external' | 'self-authored' = 'external') {
    const root = mount(VehicleActorDialog)
    const model = (label: string, value: unknown) => {
      const parent = all(root, 'label').find(n => text(n).trim() === label), target = parent?.children.find(n => n.type === 'input')
      expect(target, label).toBeTruthy(); target!.props['onUpdate:modelValue'](value)
    }
    all(root, 'select').find(n => n.props['aria-label'] === '模型来源')!.props['onUpdate:modelValue'](sourceMode); await settle()
    model('中文车辆名称', '手工导入的新车型'); model('车辆资产编号', id)
    if (sourceMode === 'external') { model('原件来源', '独立组件流程夹具'); model('许可证名称', 'fixture'); model('许可证依据', '仅用于隔离测试') }
    else { expect(text(root)).toContain('自主制作不需要外部许可证'); expect(all(root, 'label').some(n => text(n).trim() === '许可证名称')).toBe(false) }
    field(root, '目标 CARLA 蓝图').props['onUpdate:modelValue'](blueprint); field(root, '目标 CARLA 蓝图').props.onChange(); await settle()
    const file = new File([new Uint8Array([1, 2, 3])], 'custom-car.glb', { type: 'model/gltf-binary' })
    await all(root, 'input').find(n => n.props.type === 'file')!.props.onChange({ target: { files: [file], value: '' } }); await settle(); await click(root, '下一步')
    for (const [label, value] of [['长度', 4], ['宽度', 2], ['高度', 1.5], ['碰撞长度', 4], ['碰撞宽度', 2], ['碰撞高度', 1.5], ['中心东坐标', 0], ['中心北坐标', 0], ['中心高程', 0]] as const) model(label, value)
    all(root, 'select').find(n => n.props['aria-label'] === '碰撞体形状')!.props['onUpdate:modelValue']('box'); await settle(); await click(root, '下一步')
    return { root, file }
  }
  it('从空表单导入新车型真实原件、许可和几何后，可无动力学档案登记为待接入资产', async () => {
    const view = await newVehicle('vehicle.custom.newcar', 'pending-new-model')
    expect(text(view.root)).toContain('登记待接入车辆资产'); expect(text(view.root)).toContain('不能正式运行'); expect(text(view.root)).toContain('页面不会绑定其他车型参数')
    await click(view.root, '登记待接入车辆并独立读回')
    expect(calls.file).toHaveBeenCalledWith(view.file); expect(calls.readDynamics).not.toHaveBeenCalled(); expect(calls.save).toHaveBeenCalledOnce()
    const [document, file, expectedVersion] = calls.save.mock.calls[0]
    expect(document.blueprintId).toBe('vehicle.custom.newcar'); expect(document.version).toBe(1); expect(document).not.toHaveProperty('dynamicsProfile'); expect(document).not.toHaveProperty('nativePhysics'); expect(document).not.toHaveProperty('openScenario'); expect(file).toBe(view.file); expect(expectedVersion).toBeUndefined()
    expect(document.physics).toHaveLength(4); expect(document.physics.every((p: { effect: string; value: unknown }) => p.effect === 'unavailable' && p.value === null)).toBe(true)
  })
  it('自主制作模型不填写许可证，保存时绑定实际原件制作声明', async () => {
    const view = await newVehicle('vehicle.custom.owned', 'self-authored-car', 'self-authored')
    await click(view.root, '登记待接入车辆并独立读回')
    expect(calls.save).toHaveBeenCalledOnce()
    const document = calls.save.mock.calls[0][0]
    expect(document.license.name).toBe('user-authored')
    expect(document.license.reference).toContain(document.source.sha256)
    expect(document.source.origin).toBe('用户自主制作：custom-car.glb')
    expect(document).not.toHaveProperty('engineAssetBinding')
  })
  it('外部模型选择后仍必须填写真实来源与授权', async () => {
    const root = mount(VehicleActorDialog)
    all(root, 'select').find(n => n.props['aria-label'] === '模型来源')!.props['onUpdate:modelValue']('external'); await settle()
    expect(all(root, 'label').some(n => text(n).trim() === '许可证名称')).toBe(true)
    expect(all(root, 'label').some(n => text(n).trim() === '许可证依据')).toBe(true)
    const create = vi.fn(), standalone = mount(VehicleActorDialog, { onCreateModel: create })
    await click(standalone, '从零创建车辆模型'); expect(create).toHaveBeenCalledOnce()
    expect(calls.save).not.toHaveBeenCalled()
  })
  it.each(['vehicle.tesla.model3', 'vehicle.nissan.patrol'])('已接入车型 %s 仍须精确动力学档案，不能借待接入流程保存', async blueprint => {
    const view = await newVehicle(blueprint, blueprint.endsWith('model3') ? 'supported-model3-no-ref' : 'supported-patrol-no-ref'); await click(view.root, '创建车辆并独立读回')
    expect(text(view.root)).toContain('请先选择或创建同蓝图的动力学档案'); expect(calls.save).not.toHaveBeenCalled(); expect(calls.readDynamics).not.toHaveBeenCalled()
  })
  it('已有跨车型档案不会在待接入登记中被隐式清除或套用', async () => {
    const row = { ...asset('pending-invalid-ref'), blueprintId: 'vehicle.custom.newcar' }, root = mount(VehicleActorDialog, { asset: row }); await settle(); await click(root, '下一步'); await click(root, '下一步'); await click(root, '登记待接入车辆并独立读回')
    expect(calls.readDynamics).toHaveBeenCalledWith(row.dynamicsProfile, expect.any(AbortSignal)); expect(calls.save).not.toHaveBeenCalled(); expect(text(root)).toContain('车辆蓝图与动力学档案不一致'); expect(row.dynamicsProfile).toEqual(asset().dynamicsProfile)
  })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('手工 OpenSCENARIO 车辆目录', () => {
  it('旧资产无目录时不补值，启用目录后所有数值和来源保持空', async () => {
    const view = harness(); expect(view.value.value).toBeUndefined(); expect(all(view.root, 'input').filter(n => n.props.type === 'number')).toHaveLength(0); expect(view.updates).not.toHaveBeenCalled()
    await enable(view.root)
    expect(view.value.value?.source).toBe(''); expect(Object.values(view.value.value!.performance)).toEqual([null, null, null]); expect(Object.values(view.value.value!.frontAxle)).toEqual([null, null, null, null, null]); expect(Object.values(view.value.value!.rearAxle)).toEqual([null, null, null, null, null])
    expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('来源')
    await enable(view.root, false); expect(view.value.value).toBeUndefined()
  })
  it('手工完整输入沿用资产校验，零位置/零后轮转角保留，运行参数保持未接入', async () => {
    const view = harness(); await enable(view.root); await fill(view.root)
    const normalized = validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })
    expect(normalized.openScenario).toEqual(catalog()); expect(normalized.physics).toEqual(asset().physics); expect(normalized.dynamicsProfile).toEqual(asset().dynamicsProfile)
    await input(view.root, '前轴垂向位置 Z（m）', ''); expect(view.value.value?.frontAxle.positionZ).toBeNull(); expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('有限坐标')
  })
  it('编辑历史目录不改变原版本；目录来源、正数、转角与非有限值由同一资产校验拒绝', async () => {
    const original = catalog(), view = harness(original); expect(view.updates).not.toHaveBeenCalled(); await input(view.root, '最大速度（m/s）', '35'); expect(original).toEqual(catalog())
    await input(view.root, 'OpenSCENARIO 目录数据来源', ''); expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('来源')
    await input(view.root, 'OpenSCENARIO 目录数据来源', '离线测试'); await input(view.root, '前轴车轮直径（m）', '0'); expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('有限正数')
    await input(view.root, '前轴车轮直径（m）', '.6'); await input(view.root, '前轴最大转角（rad）', '2'); expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('弧度')
    await input(view.root, '前轴最大转角（rad）', '.4'); await input(view.root, '最大速度（m/s）', '1e400'); expect(() => validateAssetDocument({ ...assetDocument(asset()), openScenario: view.value.value })).toThrow('有限正数')
  })
  it('父事务锁定时目录字段与启用开关不能产生修改', async () => {
    const updated = vi.fn(), root = mount(OpenScenarioVehicleFields, { modelValue: catalog(), disabled: true, 'onUpdate:modelValue': updated })
    expect(field(root, '填写 OpenSCENARIO 车辆目录').props.disabled).toBe(true); expect(all(root, 'fieldset').every(n => n.props.disabled)).toBe(true)
    await enable(root, false); await input(root, '最大速度（m/s）', '35'); await input(root, 'OpenSCENARIO 目录数据来源', '修改'); expect(updated).not.toHaveBeenCalled()
  })
  it('车辆向导目录不完整时留在原步，不读取动力学或提交；完整填写后保存精确目录', async () => {
    const row = asset('osc-ui-complete'), saved = vi.fn(), root = mount(VehicleActorDialog, { asset: row, onSaved: saved }); await settle(); await click(root, '下一步'); await enable(root); await click(root, '下一步')
    expect(text(root)).toContain('OpenSCENARIO 车辆目录须填写可查来源'); expect(calls.readDynamics).not.toHaveBeenCalled(); expect(calls.save).not.toHaveBeenCalled()
    await fill(root); await click(root, '下一步'); await click(root, '创建车辆并独立读回')
    expect(calls.readDynamics).toHaveBeenCalledWith(row.dynamicsProfile, expect.any(AbortSignal)); expect(calls.save).toHaveBeenCalledOnce(); expect(calls.save.mock.calls[0][0].openScenario).toEqual(catalog()); expect(calls.save.mock.calls[0][0].physics).toEqual(row.physics); expect(saved).toHaveBeenCalledOnce(); expect(row.openScenario).toBeUndefined()
  })
  it('车辆旧版本未提供目录仍按原保存链省略，不据动力学档案补造导出参数', async () => {
    const root = mount(VehicleActorDialog, { asset: asset('osc-ui-legacy') }); await settle(); await click(root, '下一步'); await click(root, '下一步'); await click(root, '创建车辆并独立读回')
    expect(calls.save).toHaveBeenCalledOnce(); expect(calls.save.mock.calls[0][0]).not.toHaveProperty('openScenario')
  })
  it('车辆已有精确目录升版时原样保留，手工修改只进入新版本', async () => {
    const row = { ...asset('osc-ui-existing'), openScenario: catalog() }, root = mount(VehicleActorDialog, { asset: row }); await settle(); await click(root, '下一步')
    expect(field(root, '最大速度（m/s）').props.value).toBe(30); await input(root, '最大速度（m/s）', '35'); await click(root, '下一步'); await click(root, '创建车辆并独立读回')
    expect(calls.save.mock.calls[0][0].openScenario).toEqual({ ...catalog(), performance: { ...catalog().performance, maxSpeedMps: 35 } }); expect(row.openScenario).toEqual(catalog()); expect(calls.save.mock.calls[0][0].version).toBe(2)
  })
})
