import { createRenderer, h, nextTick, ref, type Component } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SceneEnvironmentFields, { type SceneEnvironmentDraft } from './SceneEnvironmentFields.vue'
import SceneSettingsDialog, { type SceneSettingsApply } from './SceneSettingsDialog.vue'
import { cloneSceneValue, normalizeEnvironment, normalizeSceneDocument, SCENE_COORDINATES, type SceneDocument, type SceneEnvironment } from './sceneDocument'
import { createComposerState, editScene, restoreDocument, snapshot, undo, redo } from './sceneComposer'

// Exercise Vue events and controlled models without adding a DOM dependency.
type Node = { type: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; tagName: string; options: Node[]; value?: unknown; multiple?: boolean; focus(): void; addEventListener(): void; removeEventListener(): void; getAttribute(key: string): unknown }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [], get options() { return this.children.filter(row => row.type === 'option') }, focus() {}, addEventListener() {}, removeEventListener() {}, getAttribute(key) { return this.props[key] } })
const renderer = createRenderer<Node, Node>({
  insertStaticContent(html, parent, anchor) { const n = node('#static'); n.text = html; n.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, n); return [n, n] },
  createElement: node, createText: text => ({ ...node('#text'), text }), createComment: text => ({ ...node('#comment'), text }),
  setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
  parentNode: n => n.parent ?? null, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
  insert(n, parent, anchor) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = parent; const at = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(at < 0 ? parent.children.length : at, 0, n) },
  remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1) },
  patchProp(n, key, _old, value) { n.props[key] = value; if (key === 'value') n.value = value; if (key === 'multiple') n.multiple = !!value },
})
const apps: ReturnType<typeof renderer.createApp>[] = []
function mount(component: Component, props: Record<string, unknown>) { const root = node('root'), app = renderer.createApp(component, props); app.mount(root); apps.push(app); return root }
function all(root: Node, type?: string): Node[] { return [root, ...root.children.flatMap(child => all(child))].filter(row => !type || row.type === type) }
const text = (root: Node): string => root.text + root.children.map(text).join('')
async function settle() { for (let i = 0; i < 4; i++) { await Promise.resolve(); await nextTick() } }
function field(root: Node, label: string) { const found = all(root).find(row => row.props['aria-label'] === label); expect(found, label).toBeTruthy(); return found! }
async function input(root: Node, label: string, value: string) { field(root, label).props.onInput({ target: { value, valueAsNumber: Number(value) } }); await settle() }
async function select(root: Node, label: string, value: string) { field(root, label).props.onChange({ target: { value } }); await settle() }
async function enable(root: Node, label: '填写标准导出环境' | '填写CARLA原生天气', checked = true) { field(root, label).props.onChange({ target: { checked } }); await settle() }
async function click(root: Node, label: string) { const found = all(root, 'button').find(row => text(row).trim() === label); expect(found, label).toBeTruthy(); found!.props.onClick(); await settle() }
function harness(initial: SceneEnvironmentDraft = {}) {
  const value = ref<SceneEnvironmentDraft>(cloneSceneValue(initial)), updates = vi.fn((next: SceneEnvironmentDraft) => { value.value = next })
  const root = mount({ render: () => h(SceneEnvironmentFields, { modelValue: value.value, 'onUpdate:modelValue': updates }) }, {})
  return { root, value, updates }
}
function complete(): SceneEnvironment {
  return { weather: 'rain', clockTime: '07:30', rain: .37, snow: 0, fog: .2, timeOfDay: 'morning', lighting: 'day', roadState: 'wet',
    openScenario: { source: '离线界面夹具，非实测气象', dateTime: '2024-02-29T07:30:05.125000', cloudState: 'overcast',
      sun: { azimuthRad: 0, elevationRad: -.25, intensity: 0 }, fogVisualRangeM: 500.125, roadFrictionScaleFactor: .7 },
    nativeWeather: { source: '独立原生参数夹具，非引擎回读', targetCarlaVersion: '1.0', parameters: {
      precipitation: 37, fog_density: 20, sun_altitude_angle: -30, sun_azimuth_angle: 0,
      wetness: 50, cloudiness: 75, wind_intensity: 0 } } }
}
const basicNative = [
  ['precipitation', '原生降水强度（%）'], ['fog_density', '原生雾密度（%）'],
  ['sun_altitude_angle', '原生太阳高度角（度）'], ['sun_azimuth_angle', '原生太阳方位角（度）'],
  ['wetness', '原生湿润程度（%）'], ['cloudiness', '原生云量（%）'], ['wind_intensity', '原生风力强度（%）'],
] as const
const optionalNative = [
  ['precipitation_deposits', '原生地面积水（%）'], ['fog_distance', '原生雾起始距离（米）'],
  ['fog_falloff', '原生雾高度衰减'], ['scattering_intensity', '原生散射强度'],
  ['mie_scattering_scale', '原生米氏散射比例'], ['rayleigh_scattering_scale', '原生瑞利散射比例'], ['dust_storm', '原生沙尘强度（%）'],
] as const
async function fill(root: Node) {
  const expected = complete()
  await enable(root, '填写标准导出环境'); await enable(root, '填写CARLA原生天气')
  await input(root, '标准环境数据来源', expected.openScenario!.source)
  await input(root, '标准环境日期时间', expected.openScenario!.dateTime)
  await select(root, '标准环境云状态', expected.openScenario!.cloudState)
  await input(root, '标准太阳方位角（弧度）', '0'); await input(root, '标准太阳高度角（弧度）', '-.25'); await input(root, '标准太阳照度（勒克斯）', '0')
  await input(root, '标准雾能见距离（米）', '500.125'); await input(root, '标准道路摩擦缩放', '.7')
  await input(root, '原生天气数据来源', expected.nativeWeather!.source)
  await select(root, '目标CARLA版本', '1.0')
  for (const [key, label] of basicNative) await input(root, label, String(expected.nativeWeather!.parameters[key]))
}
beforeEach(() => vi.stubGlobal('document', { activeElement: null }))
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('环境证据纯表单', () => {
  it('旧空档案没有天气、日期、目标版本或数字默认，启用后必填仍为空', async () => {
    const view = harness()
    expect(view.value.value).toEqual({}); expect(view.updates).not.toHaveBeenCalled()
    expect(all(view.root, 'input').filter(row => row.props.type === 'number')).toHaveLength(0)
    await enable(view.root, '填写标准导出环境')
    expect(view.value.value).not.toHaveProperty('weather')
    expect(view.value.value.openScenario).toEqual({ source: '', dateTime: '', cloudState: '', sun: { azimuthRad: null, elevationRad: null, intensity: null }, fogVisualRangeM: null, roadFrictionScaleFactor: null })
    await enable(view.root, '填写CARLA原生天气')
    expect(view.value.value.nativeWeather).toEqual({ source: '', targetCarlaVersion: '', parameters: { precipitation: null, fog_density: null, sun_altitude_angle: null, sun_azimuth_angle: null, wetness: null, cloudiness: null, wind_intensity: null } })
    expect(field(view.root, '标准环境云状态').props.value).toBe(''); expect(field(view.root, '目标CARLA版本').props.value).toBe('')
  })

  it('从空目录手填完整标准及原生环境，原始小数秒和零值不漂移，不互相推算', async () => {
    const original = complete(), basic = cloneSceneValue(original); delete basic.openScenario; delete basic.nativeWeather
    const view = harness(basic); await fill(view.root)
    expect(normalizeEnvironment(view.value.value)).toEqual(original)
    expect(basic).not.toHaveProperty('openScenario'); expect(basic).not.toHaveProperty('nativeWeather')
    await input(view.root, '原生太阳方位角（度）', '270')
    expect(view.value.value.nativeWeather!.parameters.sun_azimuth_angle).toBe(270)
    expect(view.value.value.openScenario!.sun.azimuthRad).toBe(0)
    expect(view.value.value.rain).toBe(.37)
  })

  it('已有两类环境与全部可选原生字段原样显示，单字段修改不污染原件或其他字段', async () => {
    const original = complete(); Object.assign(original.nativeWeather!.parameters, { precipitation_deposits: 0, fog_distance: 123.4567, fog_falloff: .1, scattering_intensity: .2, mie_scattering_scale: .3, rayleigh_scattering_scale: .4, dust_storm: 0 })
    const before = cloneSceneValue(original), view = harness(original)
    expect(view.updates).not.toHaveBeenCalled(); expect(field(view.root, '标准环境日期时间').props.value).toBe(before.openScenario!.dateTime)
    await input(view.root, '标准雾能见距离（米）', '600.123456789')
    const expected = cloneSceneValue(before); expected.openScenario!.fogVisualRangeM = 600.123456789
    expect(normalizeEnvironment(view.value.value)).toEqual(expected); expect(original).toEqual(before)
  })

  it('取消勾选明确清除整段，另一目录保留，重新启用不会恢复旧参数或造默认', async () => {
    const view = harness(complete())
    await enable(view.root, '填写标准导出环境', false)
    expect(view.value.value).not.toHaveProperty('openScenario'); expect(view.value.value.nativeWeather).toEqual(complete().nativeWeather)
    await enable(view.root, '填写标准导出环境')
    expect(view.value.value.openScenario!.dateTime).toBe(''); expect(view.value.value.openScenario!.sun.azimuthRad).toBeNull()
    await enable(view.root, '填写CARLA原生天气', false)
    expect(view.value.value).not.toHaveProperty('nativeWeather'); expect(view.value.value.openScenario).toBeDefined()
  })

  it.each(optionalNative)('原生可选%s显式零保留，清空后省略且仍通过同一校验', async (key, label) => {
    const view = harness(complete()); expect(view.value.value.nativeWeather!.parameters).not.toHaveProperty(key)
    await input(view.root, label, '0'); expect(normalizeEnvironment(view.value.value).nativeWeather!.parameters[key]).toBe(0)
    await input(view.root, label, ''); expect(view.value.value.nativeWeather!.parameters).not.toHaveProperty(key)
    expect(normalizeEnvironment(view.value.value)).toEqual(complete())
  })

  it.each(basicNative)('原生必填%s清空后不是零或省略，交同一模型明确拒绝', async (key, label) => {
    const view = harness(complete()); await input(view.root, label, '')
    expect(view.value.value.nativeWeather!.parameters[key]).toBeNull()
    expect(() => normalizeEnvironment(view.value.value)).toThrow(key)
  })

  it.each(['1.0', '0.9.16'] as const)('可显式选择目标CARLA%s且不改变其他原生参数', async version => {
    const view = harness(complete()); await select(view.root, '目标CARLA版本', version)
    expect(normalizeEnvironment(view.value.value).nativeWeather).toEqual({ ...complete().nativeWeather!, targetCarlaVersion: version })
  })

  it('父事务锁定时全部新控件只读，手动调用事件也不会修改', async () => {
    const update = vi.fn(), root = mount(SceneEnvironmentFields, { modelValue: complete(), disabled: true, 'onUpdate:modelValue': update })
    expect(all(root, 'input').every(row => row.props.disabled)).toBe(true); expect(all(root, 'select').every(row => row.props.disabled)).toBe(true)
    await enable(root, '填写标准导出环境', false); await enable(root, '填写CARLA原生天气', false)
    await input(root, '标准环境数据来源', '不应写入'); await input(root, '原生降水强度（%）', '99'); await select(root, '目标CARLA版本', '0.9.16')
    expect(update).not.toHaveBeenCalled()
  })
})

describe('设置弹窗校验与单次提交', () => {
  const settings = (environment: SceneEnvironment, extra: Record<string, unknown> = {}) => {
    const apply = vi.fn(), close = vi.fn(), original = { name: '环境交互夹具', durationS: 45, description: '', environment }
    const root = mount(SceneSettingsDialog, { value: original, road: null, roadIds: [], onApply: apply, onClose: close, ...extra })
    return { root, apply, close, original }
  }
  it('应用保留完整已有环境，副本不共享；取消编辑不写场景', async () => {
    const original = complete(), view = settings(original)
    await click(view.root, '应用设置')
    expect(view.apply).toHaveBeenCalledOnce(); expect(view.apply.mock.calls[0][0].fields).toEqual(view.original)
    view.apply.mock.calls[0][0].fields.environment.nativeWeather.parameters.precipitation = 99
    expect(original.nativeWeather!.parameters.precipitation).toBe(37)
    const cancelled = settings(original); await input(cancelled.root, '标准环境日期时间', '2025-01-01T01:02:03'); await click(cancelled.root, '取消')
    expect(cancelled.close).toHaveBeenCalledOnce(); expect(cancelled.apply).not.toHaveBeenCalled(); expect(original).toEqual(complete())
  })

  it('启用但未填目录时不发apply、不关闭；切到路面后提交也先回环境报错', async () => {
    const view = settings({ weather: 'clear' })
    await enable(view.root, '填写标准导出环境'); await click(view.root, '路面材料'); await click(view.root, '应用设置')
    expect(view.apply).not.toHaveBeenCalled(); expect(view.close).not.toHaveBeenCalled()
    expect(text(view.root)).toContain('标准环境数据来源'); expect(text(view.root)).toContain('须提供有效文字')
    expect(text(view.root)).not.toContain('environment.openScenario')
    expect(field(view.root, '填写标准导出环境').props.checked).toBe(true)
    await enable(view.root, '填写标准导出环境', false); await click(view.root, '应用设置')
    expect(view.apply).toHaveBeenCalledOnce(); expect(view.apply.mock.calls[0][0].fields.environment).toEqual({ weather: 'clear' })
  })

  it.each([
    ['标准环境日期时间', '2023-02-29T07:30:05', '标准环境日期时间'],
    ['标准环境日期时间', '2024-02-29T08:30:05.125000', '场景时刻'],
    ['标准太阳方位角（弧度）', '-.1', '标准太阳方位角'],
    ['标准太阳高度角（弧度）', '2', '标准太阳高度角'],
    ['标准太阳照度（勒克斯）', '-1', '标准太阳照度'],
    ['标准雾能见距离（米）', '0', '标准雾能见距离'],
    ['标准道路摩擦缩放', '0', '标准道路摩擦缩放'],
    ['原生降水强度（%）', '101', '原生降水强度'],
    ['原生太阳高度角（度）', '-91', '原生太阳高度角'],
    ['原生太阳方位角（度）', '361', '原生太阳方位角'],
    ['原生雾起始距离（米）', '-1', '原生雾起始距离'],
    ['原生散射强度', '1e400', '原生散射强度'],
    ['标准太阳方位角（弧度）', '', '标准太阳方位角'],
  ])('输入%s=%s按既有模型拒绝并保留弹窗和原档案', async (label, value, errorLabel) => {
    const original = complete(), view = settings(original)
    await input(view.root, label, value); await click(view.root, '应用设置')
    expect(view.apply).not.toHaveBeenCalled(); expect(view.close).not.toHaveBeenCalled(); expect(original).toEqual(complete())
    const errors = all(view.root).filter(row => row.props.role === 'alert').map(text).join('')
    expect(errors).toContain(errorLabel)
  })

  it('来源、目标版本与云态缺失不提交；完整手填后只发一次完整环境', async () => {
    const expected = complete(), basic = cloneSceneValue(expected); delete basic.openScenario; delete basic.nativeWeather
    const view = settings(basic); await fill(view.root)
    await input(view.root, '原生天气数据来源', '  '); await click(view.root, '应用设置'); expect(view.apply).not.toHaveBeenCalled()
    await input(view.root, '原生天气数据来源', expected.nativeWeather!.source)
    await select(view.root, '目标CARLA版本', ''); await click(view.root, '应用设置'); expect(view.apply).not.toHaveBeenCalled()
    await select(view.root, '目标CARLA版本', '1.0'); await select(view.root, '标准环境云状态', ''); await click(view.root, '应用设置'); expect(view.apply).not.toHaveBeenCalled()
    await select(view.root, '标准环境云状态', expected.openScenario!.cloudState); await click(view.root, '应用设置')
    expect(view.apply).toHaveBeenCalledOnce(); expect(view.apply.mock.calls[0][0].fields.environment).toEqual(expected)
  })

  it('旧空档案仍不补天气日期或时长，未启用目录的行为兼容', async () => {
    const apply = vi.fn(), root = mount(SceneSettingsDialog, { value: {}, road: null, roadIds: [], onApply: apply })
    await click(root, '应用设置')
    expect(apply.mock.calls[0][0].fields.environment).toEqual({}); expect(apply.mock.calls[0][0].fields.durationS).toBeUndefined()
  })

  it('空档案启用目录也不补天气，完整目录仍须用户明确选择基础天气才能提交', async () => {
    const apply = vi.fn(), root = mount(SceneSettingsDialog, { value: {}, road: null, roadIds: [], onApply: apply })
    await fill(root); await click(root, '应用设置')
    expect(apply).not.toHaveBeenCalled()
    expect(all(root).filter(row => row.props.role === 'alert').map(text).join('')).toContain('天气')
    await enable(root, '填写标准导出环境', false); await enable(root, '填写CARLA原生天气', false); await click(root, '应用设置')
    expect(apply.mock.calls[0][0].fields.environment).toEqual({})
  })

  it.each(['readonly', 'busy'])('%s门禁禁用新环境写入和apply', async mode => {
    const view = settings(complete(), { [mode]: true })
    expect(field(view.root, '填写标准导出环境').props.disabled).toBe(true)
    await input(view.root, '标准环境数据来源', '禁写'); expect(view.original.environment).toEqual(complete())
    if (mode === 'busy') await click(view.root, '处理中…')
    else expect(all(view.root, 'button').some(row => text(row) === '应用设置')).toBe(false)
    expect(view.apply).not.toHaveBeenCalled()
  })

  it('完整环境只进入一次原有命令事务，撤销/重做及保存快照重开逐字段一致', async () => {
    const state = createComposerState(), doc: SceneDocument = { schemaVersion: 'aw-hil.scene-document/1', name: '环境提交夹具', coordinateSystem: cloneSceneValue(SCENE_COORDINATES),
      road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .4, segments: [] },
      actors: [{ id: 'ego', role: 'ego', kind: 'vehicle', assetId: 'fixture-car', assetVersion: 1, blueprintId: 'vehicle.fixture', name: '协议主车', pose: { x: 0, y: 0, z: 0, yawDeg: 0 }, speedMps: 0, route: [], behaviors: [] }],
      environment: { weather: 'rain', clockTime: '07:30' }, durationS: 45, provenance: { source: '离线界面测试，不代表真实运行' } }
    restoreDocument(state, doc); const before = snapshot(state), count = state.undo.length
    const apply = vi.fn((value: SceneSettingsApply) => editScene(state, { fields: value.fields }))
    const root = mount(SceneSettingsDialog, { value: { name: state.name, environment: state.environment, durationS: state.durationS }, road: state.road, roadIds: [], onApply: apply })
    await fill(root); await click(root, '应用设置')
    expect(apply).toHaveBeenCalledOnce(); expect(state.undo).toHaveLength(count + 1)
    const after = snapshot(state); expect(after.environment.openScenario).toEqual(complete().openScenario); expect(after.environment.nativeWeather).toEqual(complete().nativeWeather)
    undo(state); expect(snapshot(state)).toEqual(before); redo(state); expect(snapshot(state)).toEqual(after)
    const reopened = createComposerState(); restoreDocument(reopened, normalizeSceneDocument(JSON.parse(JSON.stringify(after))))
    expect(snapshot(reopened)).toEqual(after)
  })
})
