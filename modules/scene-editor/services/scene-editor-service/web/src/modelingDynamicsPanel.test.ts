import { createRenderer, h, nextTick, ref, type Component } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ModelingDynamicsPanel from './ModelingDynamicsPanel.vue'
import { defaultVehicleDynamics, type ModelingDynamicsSpecs } from './modeling'

const calls = vi.hoisted(() => ({ profiles: vi.fn() }))
vi.mock('./vehicleDynamics', async original => ({ ...await original<typeof import('./vehicleDynamics')>(), loadVehicleDynamics: calls.profiles }))

type Node = { type: string; tagName: string; text: string; props: Record<string, any>; children: Node[]; parent?: Node; options: Node[]; value?: unknown; selected?: boolean; multiple?: boolean; addEventListener(): void; removeEventListener(): void }
const node = (type: string): Node => ({ type, tagName: type.toUpperCase(), text: '', props: {}, children: [],
  get options() { return this.children.filter(child => child.type === 'option') }, addEventListener() {}, removeEventListener() {} })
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
async function settle() { for (let i = 0; i < 5; i++) { await Promise.resolve(); await nextTick() } }
function specs(): ModelingDynamicsSpecs {
  const versions = { '1.0': 'supported' as const, '0.9.16': 'needs-verification' as const }
  return { schemaVersion: 'aw-hil.modeling-dynamics/1', paramsSchemaVersion: 'aw-hil.native-dynamics/2', targetCarlaVersions: ['1.0', '0.9.16'],
    fields: [
      { key: 'inertiaTensorScale', labelZh: '惯量张量缩放', unit: '', group: '车身与质心', kind: 'vector', max: 100, versions, detail: '须完整填写 X/Y/Z 正无量纲比例，不代表绝对惯量' },
      { key: 'differentialType', labelZh: '差速器类型', unit: '', group: '动力与传动', kind: 'enum', max: 3, versions,
        options: [{ value: 0, labelZh: '未定义（原生值）' }, { value: 1, labelZh: '四轮驱动' }, { value: 2, labelZh: '前轮驱动' }, { value: 3, labelZh: '后轮驱动' }] },
      { key: 'dragAreaM2', labelZh: '迎风面积', unit: 'm²', group: '气动', kind: 'number', max: 1000, versions },
      { key: 'torqueCurve', labelZh: '扭矩曲线', unit: 'r/min → N·m', group: '动力与传动', kind: 'curve', max: null, versions },
      { key: 'useAutomaticGears', labelZh: '自动换挡', unit: '', group: '动力与传动', kind: 'switch', max: null, versions },
    ], wheelPositions: [], readonlyFields: [], effectiveness: 'configured_not_applied', note: '仅配置，未生效', productionAccepted: false }
}
function mount(editable = true, target = '1.0') {
  const root = node('root'), update = vi.fn(), app = renderer.createApp(ModelingDynamicsPanel as Component, {
    specs: specs(), modelValue: { ...defaultVehicleDynamics(), targetCarlaVersion: target }, editable,
    geometry: { wheelRadius: .33 }, 'onUpdate:modelValue': update })
  app.mount(root); apps.push(app)
  return { root, update }
}
function block(root: Node, label: string) { return all(root).find(n => n.props.class === 'field-block' && text(n).includes(label))! }
function checkbox(root: Node, label: string, index = 0) { return all(block(root, label)).filter(n => n.props.type === 'checkbox')[index]! }
beforeEach(() => { calls.profiles.mockReset().mockResolvedValue([]) })
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('完整 XYZ 惯量缩放与迎风面积进入建模配置，始终展示冻结未生效边界', async () => {
  const { root, update } = mount()
  expect(text(root)).toContain('冻结未生效'); expect(text(root)).toContain('不代表绝对惯量')
  for (const [index, axis] of ['X', 'Y', 'Z'].entries()) {
    checkbox(root, '惯量张量缩放', index).props.onChange({ target: { checked: true } }); await settle()
    all(root).find(n => n.props['aria-label'] === `惯量张量缩放 ${axis} 轴`)!.props.onChange({ target: { value: String([1.1, 1.2, 1.3][index]) } })
    await settle()
  }
  checkbox(root, '迎风面积').props.onChange({ target: { checked: true } }); await settle()
  all(root).find(n => n.props['aria-label'] === '迎风面积')!.props.onChange({ target: { value: '2.6' } }); await settle()
  expect(update.mock.lastCall?.[0].params).toEqual({ inertiaTensorScale: { x: 1.1, y: 1.2, z: 1.3 }, dragAreaM2: 2.6 })
  expect(update.mock.lastCall?.[0]).not.toHaveProperty('engineVerified')
})

it('差速器枚举显示中文且保持数字零，非法或未勾选的陈旧事件不生成配置', async () => {
  const { root, update } = mount()
  const select = all(root).find(n => n.props['aria-label'] === '差速器类型')!
  expect(select.props.disabled).toBe(true)
  select.props.onChange({ target: { value: '2' } }); await settle(); expect(update).not.toHaveBeenCalled()
  checkbox(root, '差速器类型').props.onChange({ target: { checked: true } }); await settle()
  expect(all(select).filter(n => typeof n.props.value === 'number').map(n => text(n))).toEqual([
    '0 · 未定义（原生值）', '1 · 四轮驱动', '2 · 前轮驱动', '3 · 后轮驱动'])
  for (const value of [0, 1, 2, 3]) {
    select.props.onChange({ target: { value: String(value) } }); await settle()
    expect(update.mock.lastCall?.[0].params.differentialType).toBe(value)
  }
  const count = update.mock.calls.length
  select.props.onChange({ target: { value: '4' } }); await settle(); expect(update).toHaveBeenCalledTimes(count)
})

it.each([[false, '1.0'], [true, '0.9.16']] as const)('editable=%s / target=%s 时拒绝未授权或未支持的新字段事件', async (editable, target) => {
  const { root, update } = mount(editable, target)
  checkbox(root, '惯量张量缩放').props.onChange({ target: { checked: true } })
  checkbox(root, '差速器类型').props.onChange({ target: { checked: true } })
  all(root).find(n => n.props['aria-label'] === '差速器类型')!.props.onChange({ target: { value: '1' } })
  all(root).find(n => n.props['aria-label'] === '迎风面积')!.props.onChange({ target: { value: '2.6' } })
  await settle()
  expect(update).not.toHaveBeenCalled()
})

it.each(['迎风面积', '惯量张量缩放', '扭矩曲线', '自动换挡'])('取消%s后迟到的输入事件不能重新写入参数', async label => {
  const { root, update } = mount()
  checkbox(root, label).props.onChange({ target: { checked: true } }); await settle()
  const input = all(block(root, label)).find(n => n.type === 'select' || n.type === 'input' && n.props.type !== 'checkbox')!
  const change = input.props.onChange
  checkbox(root, label).props.onChange({ target: { checked: false } }); await settle()
  const count = update.mock.calls.length
  change({ target: { value: label === '扭矩曲线' ? '0,100; 1000,200' : label === '自动换挡' ? 'true' : '2.6' } }); await settle()
  expect(update).toHaveBeenCalledTimes(count)
  expect(update.mock.lastCall?.[0].params).toEqual({})
})

it('切换模型配置后不能复制上一模型尚未应用的参考选择', async () => {
  vi.stubGlobal('document', { activeElement: null })
  calls.profiles.mockResolvedValue([{ resourceId: 'previous-profile', resourceVersion: 1, name: '上一模型档案',
    blueprintId: 'vehicle.tesla.model3', sha256: 'a'.repeat(64), config: { model: 'tesla-model3',
      nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2', targetCarlaVersion: '1.0',
        blueprintId: 'vehicle.tesla.model3', source: '原模型来源', params: { massKg: 1800 } } } }])
  const root = node('root'), update = vi.fn(), value = ref(defaultVehicleDynamics())
  const app = renderer.createApp({ render: () => h(ModelingDynamicsPanel, { specs: specs(), modelValue: value.value,
    geometry: { wheelRadius: .33 }, editable: true, 'onUpdate:modelValue': update }) })
  app.mount(root); apps.push(app); await settle()
  const select = all(root).find(n => n.type === 'select' && n.children.some(child => child.props.value === 'previous-profile@1'))!
  select.props['onUpdate:modelValue']('previous-profile@1'); await settle()
  const copy = all(root).find(n => n.type === 'button' && text(n) === '复制参考档案参数')!
  expect(copy.props.disabled).toBe(false)
  value.value = { ...defaultVehicleDynamics(), source: '新模型来源' }; await settle()
  expect(copy.props.disabled).toBe(true)
  copy.props.onClick(); await settle()
  expect(update).not.toHaveBeenCalled()
  expect(text(root)).not.toContain('已引用 previous-profile')
})

