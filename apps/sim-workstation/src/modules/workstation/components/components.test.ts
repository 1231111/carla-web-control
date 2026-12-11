import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../../../api'
import { useWorkstationStore } from '../stores/workstation'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { fakeEngineStatus, fakeReplayFrame, fakeReplayRecord, fakeReplaySummary, fakeRunRecord, fakeRunState, fakeScenario, fakeScenarioDetail } from '../../../test-helpers'
import { AwSelect, AwTree } from '../../../shared/components'
import { confirmDialog } from '../../../shared/components/confirm'
import WorkstationTopBar from './WorkstationTopBar.vue'
import WorkstationToolbar from './WorkstationToolbar.vue'
import ObjectTreePanel from './ObjectTreePanel.vue'
import PropertiesPanel from './PropertiesPanel.vue'
import BottomPanel from './BottomPanel.vue'
import HistoryPanel from './HistoryPanel.vue'
import WorkstationStatusBar from './WorkstationStatusBar.vue'
import WsDivider from './WsDivider.vue'
import CurveChart from './CurveChart.vue'

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(),
    connect: vi.fn(),
    startRun: vi.fn(),
    createRun: vi.fn(),
    getRun: vi.fn(),
    retryRun: vi.fn(),
    triggerParticipant: vi.fn(),
    getRunState: vi.fn(),
    disconnect: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    restartRun: vi.fn(),
    setEnvironment: vi.fn(),
    setVehicleControl: vi.fn(),
    listScenarios: vi.fn(),
    getScenario: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
    listScenarioVersions: vi.fn(),
    getScenarioVersion: vi.fn(),
    publishScenarioVersion: vi.fn(),
    importScenario: vi.fn(),
    exportScenario: vi.fn(),
    getSensorConfig: vi.fn(),
    setSensorConfig: vi.fn(),
    scanSensors: vi.fn(),
    listReplays: vi.fn(),
    getReplay: vi.fn(),
    deleteReplay: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

vi.mock('../../../shared/components/confirm', () => ({
  confirmDialog: vi.fn(async () => true),
}))

const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/', component: { template: '<div>home</div>' } },
    { path: '/sim-workstation', component: { template: '<div>ws</div>' } },
  ],
})

let pinia: ReturnType<typeof createPinia>

beforeEach(async () => {
  pinia = createPinia()
  setActivePinia(pinia)
  vi.resetAllMocks()
  await router.push('/sim-workstation')
  await router.isReady()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('WorkstationTopBar', () => {
  it('渲染场景名/保存状态/引擎状态；退出（无未保存）直接回管理首页', async () => {
    const sim = useSimulationStore()
    sim.connected = true
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('Urban Intersection')
    expect(wrapper.text()).toContain('Town03 Demo')
    expect(wrapper.text()).toContain('已保存')
    expect(wrapper.text()).toContain('Engine:')
    expect(wrapper.text()).toContain('DEMO (demo)')
    await wrapper.find('[aria-label="退出工作站"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/')
    wrapper.unmount()
  })

  it('有未保存更改时退出先弹三选确认框（showExitDialog 置 true）', async () => {
    const ws = useWorkstationStore()
    ws.markDirty()
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('未保存更改')
    await wrapper.find('[aria-label="退出工作站"]').trigger('click')
    expect(ws.showExitDialog).toBe(true)
    wrapper.unmount()
  })
})

describe('WorkstationToolbar', () => {
  it('未实现的功能按钮禁用（新建/打开/另存/校验）；P07 已启用移动/旋转/测量，撤销/重做空栈时禁用；保存/选择/视角/运行配置可用；网格/坐标轴已由 P04 启用为开关', () => {
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const byLabel = (label: string) =>
      wrapper.findAll('button').find((b) => b.text().trim() === label)
    for (const label of ['新建', '打开', '另存', '校验']) {
      expect(byLabel(label)?.attributes('disabled'), label).toBeDefined()
    }
    // 撤销/重做：空栈时禁用（有命令后启用，见 P07 用例）。
    for (const label of ['撤销', '重做']) {
      expect(byLabel(label)?.attributes('disabled'), label).toBeDefined()
    }
    for (const label of ['保存', '选择', '移动', '旋转', '测量', '视角', '运行配置', '网格', '坐标轴']) {
      expect(byLabel(label)?.attributes('disabled'), label).toBeUndefined()
    }
    wrapper.unmount()
  })

  it('保存按钮调用 saveScene；成功后 dirty 清除', async () => {
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    const ws = useWorkstationStore()
    ws.markDirty()
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const save = wrapper.findAll('button').find((b) => b.text().trim() === '保存')
    await save?.trigger('click')
    await flushPromises()
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    expect(ws.dirty).toBe(false)
    wrapper.unmount()
  })

  it('运行配置切换到底部运行控制 Tab 并展开底部面板', async () => {
    const ws = useWorkstationStore()
    ws.bottomTab = 'logs'
    ws.bottomCollapsed = true
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const config = wrapper.findAll('button').find((b) => b.text().trim() === '运行配置')
    await config?.trigger('click')
    expect(ws.bottomTab).toBe('run')
    expect(ws.bottomCollapsed).toBe(false)
    wrapper.unmount()
  })

  it('选择工具按钮把 ws.tool 置为 select', async () => {
    const ws = useWorkstationStore()
    ws.tool = 'move'
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const select = wrapper.findAll('button').find((b) => b.text().trim() === '选择')
    await select?.trigger('click')
    expect(ws.tool).toBe('select')
    wrapper.unmount()
  })

  it('P07：工具按钮切换 ws.tool（移动/旋转/测量走 setTool）', async () => {
    const ws = useWorkstationStore()
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const byLabel = (label: string) =>
      wrapper.findAll('button').find((b) => b.text().trim() === label)
    await byLabel('移动')?.trigger('click')
    expect(ws.tool).toBe('move')
    await byLabel('旋转')?.trigger('click')
    expect(ws.tool).toBe('rotate')
    await byLabel('测量')?.trigger('click')
    expect(ws.tool).toBe('measure')
    wrapper.unmount()
  })

  it('P07：有命令后撤销/重做按钮启用，点击撤销恢复草稿、重做再应用', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    ws.executeMove('npc-1', { x: 20, y: 5, yawDeg: 10 })
    const wrapper = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    const byLabel = (label: string) =>
      wrapper.findAll('button').find((b) => b.text().trim() === label)
    expect(byLabel('撤销')?.attributes('disabled')).toBeUndefined()
    await byLabel('撤销')?.trigger('click')
    expect(ws.draftPoses.has('npc-1')).toBe(false)
    expect(byLabel('重做')?.attributes('disabled')).toBeUndefined()
    await byLabel('重做')?.trigger('click')
    expect(ws.draftPoses.get('npc-1')).toEqual({ x: 20, y: 5, yawDeg: 10 })
    wrapper.unmount()
  })
})

describe('ObjectTreePanel', () => {
  it('渲染真实实体树；点击 NPC 节点选中并同步选择状态', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.text()).toContain('npc-1')
    expect(wrapper.text()).toContain('Ego · Ferrari 488')
    const node = wrapper
      .findAll('.el-tree-node__content')
      .find((n) => n.text().includes('npc-1'))
    expect(node).toBeDefined()
    await node?.trigger('click')
    expect(ws.selectedNodeId).toBe('npc-npc-1')
    expect(ws.selectedEntityId).toBe('npc-1')
    wrapper.unmount()
  })

  it('搜索过滤保留命中分支', async () => {
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    const input = wrapper.find('input')
    await input.setValue('npc-2')
    await flushPromises()
    expect(wrapper.text()).toContain('npc-2')
    expect(wrapper.text()).not.toContain('npc-1')
    wrapper.unmount()
  })

  it('P06 Ctrl 多选两个 NPC：多选栏出现，批量隐藏生效', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const nodeByText = (text: string) =>
      wrapper.findAll('.el-tree-node__content').find((n) => n.text().includes(text))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Control', ctrlKey: true }))
    await nodeByText('npc-1')?.trigger('click')
    await nodeByText('npc-2')?.trigger('click')
    window.dispatchEvent(new KeyboardEvent('keyup', { key: 'Control', ctrlKey: false }))
    // 初始主选 ego 已在多选集合中（store 初始 selectedNodeIds = {'ego'}），Ctrl 是追加而非清空。
    expect([...ws.selectedNodeIds].sort()).toEqual(['ego', 'npc-npc-1', 'npc-npc-2'])
    expect(wrapper.text()).toContain('已选 3 个对象')
    const hide = wrapper
      .findAll('[data-testid="multi-select-bar"] button')
      .find((b) => b.text().trim() === '全部隐藏')
    await hide?.trigger('click')
    expect(ws.hiddenNpcIds.has('npc-1')).toBe(true)
    expect(ws.hiddenNpcIds.has('npc-2')).toBe(true)
    wrapper.unmount()
  })

  it('P06 右键菜单：重命名…打开弹窗，输入新名确认后进草稿', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const node = wrapper
      .findAll('.el-tree-node__content')
      .find((n) => n.text().includes('npc-1'))
    await node?.trigger('contextmenu', { clientX: 100, clientY: 80 })
    await flushPromises()
    const menuItem = wrapper
      .findAll('.aw-context-menu-item')
      .find((b) => b.text().trim() === '重命名…')
    expect(menuItem).toBeDefined()
    await menuItem?.trigger('click')
    await flushPromises()
    // ElDialog 的内容在 jsdom 下渲染在 wrapper 内（不在 document.body），直接在 wrapper 内查。
    const input = wrapper.find('input[aria-label="新名称"]')
    expect(input.exists()).toBe(true)
    await input.setValue('头车')
    await flushPromises()
    const confirmBtn = wrapper
      .findAll('button')
      .find((b) => b.text().trim() === '确定')
    await confirmBtn?.trigger('click')
    await flushPromises()
    expect(ws.draftNames.get('npc-npc-1')).toBe('头车')
    expect(ws.dirty).toBe(true)
    wrapper.unmount()
  })

  it('P06 重命名空名被拒绝并提示，草稿不变', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const node = wrapper
      .findAll('.el-tree-node__content')
      .find((n) => n.text().includes('npc-1'))
    await node?.trigger('click')
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'F2', bubbles: true }))
    await flushPromises()
    const input = wrapper.find('input[aria-label="新名称"]')
    expect(input.exists()).toBe(true)
    await input.setValue('   ')
    await flushPromises()
    const confirmBtn = wrapper
      .findAll('button')
      .find((b) => b.text().trim() === '确定')
    await confirmBtn?.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('名称不能为空')
    expect(ws.draftNames.has('npc-npc-1')).toBe(false)
    wrapper.unmount()
  })

  it('P06 Del 键删除：确认后进草稿、选中移到父节点；取消则不改', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(confirmDialog).mockResolvedValue(true)
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const node = wrapper
      .findAll('.el-tree-node__content')
      .find((n) => n.text().includes('npc-1'))
    await node?.trigger('click')
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Delete', bubbles: true }))
    await flushPromises()
    expect(ws.draftDeletedIds.has('npc-npc-1')).toBe(true)
    expect(ws.selectedNodeId).toBe('cat-npc')
    expect(ws.dirty).toBe(true)

    vi.mocked(confirmDialog).mockResolvedValueOnce(false)
    const node2 = wrapper
      .findAll('.el-tree-node__content')
      .find((n) => n.text().includes('npc-2'))
    await node2?.trigger('click')
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Delete', bubbles: true }))
    await flushPromises()
    expect(ws.draftDeletedIds.has('npc-npc-2')).toBe(false)
    wrapper.unmount()
  })

  it('P06 拖拽：NPC 换序写草稿；传感器拖到分类被拒绝', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    const wrapper = mount(ObjectTreePanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const awTree = wrapper.findComponent(AwTree)
    const allowDrag = awTree.vm.$attrs['allow-drag'] as (
      node: { data: unknown },
    ) => boolean
    const allowDrop = awTree.vm.$attrs['allow-drop'] as (
      drag: { data: unknown },
      drop: { data: unknown },
      type: string,
    ) => boolean
    const data = awTree.props('data') as Array<{ id: string; children?: Array<{ id: string }> }>
    const catNpc = data.find((n) => n.id === 'cat-npc')!
    const npc1 = catNpc.children!.find((n) => n.id === 'npc-npc-1')!
    const npc2 = catNpc.children!.find((n) => n.id === 'npc-npc-2')!
    expect(allowDrag({ data: npc1 })).toBe(true)
    expect(allowDrop({ data: npc2 }, { data: npc1 }, 'before')).toBe(true)
    awTree.vm.$emit('node-drop', { data: npc2 }, { data: npc1 }, 'before')
    await flushPromises()
    expect(ws.draftOrder.get('cat-npc')).toEqual(['npc-npc-2', 'npc-npc-1'])
    const catSensor = data.find((n) => n.id === 'cat-sensor')!
    const lidar = catSensor.children!.find((n) => n.id === 'sensor-lidar')!
    expect(allowDrop({ data: lidar }, { data: catNpc }, 'inner')).toBe(false)
    wrapper.unmount()
  })
})

describe('PropertiesPanel', () => {
  it('未选中实体显示场景属性（地图 + 摩擦系数）', () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('场景属性')
    expect(wrapper.text()).toContain('Town03')
    expect(wrapper.text()).toContain('摩擦系数')
    wrapper.unmount()
  })

  it('选中 NPC 显示交通车辆属性与显隐/锁定/定位操作', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNode({ id: 'npc-npc-1', label: 'sedan npc-1', kind: 'npc', entityId: 'npc-1' })
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.text()).toContain('交通车辆 · npc-1')
    expect(wrapper.text()).toContain('隐藏')
    expect(wrapper.text()).toContain('定位')
    wrapper.unmount()
  })

  it('P08：选中自车显示模型/位姿/动力学参数/行为/路线编辑表单', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectedNodeId = 'ego'
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('模型')
    expect(text).toContain('Ferrari 488')
    expect(text).toContain('位置 / 姿态')
    expect(text).toContain('动力学参数')
    expect(text).toContain('质量（kg）')
    expect(text).toContain('轴距（m）')
    expect(text).toContain('前轴距（m）')
    expect(text).toContain('动力学模型')
    expect(text).toContain('行为')
    expect(text).toContain('路线')
    wrapper.unmount()
  })

  it('P08：选中 NPC 显示模型选择与行为，动力学标不适用', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNode({ id: 'npc-npc-1', label: 'sedan npc-1', kind: 'npc', entityId: 'npc-1' })
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('模型')
    expect(text).toContain('行为')
    expect(text).toContain('动力学参数不适用')
    expect(text).toContain('删除')
    wrapper.unmount()
  })

  it('P08：自车质量输入非法值 → 字段错误出现，草稿值不变', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectedNodeId = 'ego'
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="质量"]')
    expect(input.exists()).toBe(true)
    await input.setValue('0')
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.text()).toContain('must be > 0 and <= 10000')
    expect(ws.vehicleEditFor('ego')?.dynamics?.massKg).toBe(1500)
    expect(ws.canUndo).toBe(false)
    wrapper.unmount()
  })

  it('P08：自车质量输入合法值 → 写入草稿，可撤销', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectedNodeId = 'ego'
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="质量"]')
    await input.setValue('2000')
    await input.trigger('change')
    await flushPromises()
    expect(ws.vehicleEditFor('ego')?.dynamics?.massKg).toBe(2000)
    expect(ws.canUndo).toBe(true)
    wrapper.unmount()
  })

  it('P10：场景属性显示完整环境配置（天气/光照/时刻/雾雨雪/道路状态/摩擦系数）', () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    const text = wrapper.text()
    for (const label of ['天气', '光照', '时刻', '雾浓度', '雨强度', '雪强度', '道路状态', '摩擦系数', '时段']) {
      expect(text).toContain(label)
    }
    wrapper.unmount()
  })

  it('P10：能力映射表渲染 8 行（Demo/CARLA 级别 + 说明）', () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    const table = wrapper.find('[data-testid="capability-table"]')
    expect(table.exists()).toBe(true)
    expect(table.findAll('tbody tr')).toHaveLength(8)
    const text = table.text()
    expect(text).toContain('附着系数')
    expect(text).toContain('支持')
    expect(text).toContain('部分支持')
    expect(text).toContain('不支持')
    wrapper.unmount()
  })

  it('P10：CARLA 模式禁用不支持项（光照/时刻/雾雨雪/道路状态/摩擦系数）并标明原因', () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    sim.engine = fakeEngineStatus({ adapter: 'carla', connected: true })
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    const text = wrapper.text()
    expect(text).toContain('CARLA 不支持光照配置')
    expect(text).toContain('CARLA 不支持时刻配置')
    expect(text).toContain('CARLA 不支持附着系数')
    const sliders = wrapper.findAllComponents({ name: 'AwSlider' })
    const frictionSlider = sliders.find((c) => c.props('ariaLabel') === '摩擦系数')
    expect(frictionSlider?.props('disabled')).toBe(true)
    const selects = wrapper.findAllComponents(AwSelect)
    const lightingSelect = selects.find((c) => c.props('ariaLabel') === '光照')
    expect(lightingSelect?.props('disabled')).toBe(true)
    wrapper.unmount()
  })

  it('P10：面板改天气走命令（可撤销），非法时刻标红且不改环境', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const weatherSelect = wrapper.findAllComponents(AwSelect).find((c) => c.props('ariaLabel') === '天气')
    expect(weatherSelect?.exists()).toBe(true)
    await (weatherSelect!.vm as unknown as { $emit: (e: string, v: unknown) => void }).$emit('change', 'rain')
    await flushPromises()
    expect(sim.env.weather).toBe('rain')
    expect(ws.canUndo).toBe(true)
    const clockInput = wrapper.find('[aria-label="时刻"]')
    expect(clockInput.exists()).toBe(true)
    await clockInput.setValue('25:00')
    await clockInput.trigger('change')
    await flushPromises()
    expect(wrapper.text()).toContain('clockTime must be HH:MM')
    expect(sim.env.clockTime).toBeNull()
    // 拒绝会使 formKey 自增、输入框重新挂载，须重新查找再输入。
    const clockInput2 = wrapper.find('[aria-label="时刻"]')
    await clockInput2.setValue('22:30')
    await clockInput2.trigger('change')
    await flushPromises()
    expect(sim.env.clockTime).toBe('22:30')
    expect(sim.env.timeOfDay).toBe('night')
    wrapper.unmount()
  })

  it('P09：选中行人显示模型/位姿/速度/行为/轨迹/触发编辑，模型标程序化', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState({
      participants: [
        {
          id: 'ped-1', kind: 'pedestrian', model: 'adult',
          x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing',
          active: false, finished: false, waypointIndex: 0, triggerType: 'time',
        },
      ],
    })
    ws.selectNode({ id: 'ped-ped-1', label: '行人 adult ped-1', kind: 'pedestrian', entityId: 'ped-1' })
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('行人 · ped-1')
    expect(text).toContain('等待触发')
    expect(text).toContain('模型')
    expect(text).toContain('程序化模型，非真实扫描')
    expect(text).toContain('位置 / 姿态')
    expect(text).toContain('速度 / 行为')
    expect(text).toContain('轨迹（航点）')
    expect(text).toContain('触发条件')
    expect(text).toContain('终点行为')
    expect(text).toContain('删除')
    wrapper.unmount()
  })

  it('P09：行人速度输入超范围 → 字段错误出现，草稿值不变，不可撤销', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState({
      participants: [
        {
          id: 'ped-1', kind: 'pedestrian', model: 'adult',
          x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing',
          active: false, finished: false, waypointIndex: 0, triggerType: 'time',
        },
      ],
    })
    ws.selectNode({ id: 'ped-ped-1', label: '行人 adult ped-1', kind: 'pedestrian', entityId: 'ped-1' })
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="参与者速度"]')
    expect(input.exists()).toBe(true)
    await input.setValue('5')
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.text()).toContain('行人速度不能超过 3 m/s')
    expect(ws.participantEditFor('ped-1')?.speedMps).toBe(1.2)
    expect(ws.canUndo).toBe(false)
    wrapper.unmount()
  })

  it('P09：行人速度输入合法值 → 写入草稿，可撤销', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState({
      participants: [
        {
          id: 'ped-1', kind: 'pedestrian', model: 'adult',
          x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing',
          active: false, finished: false, waypointIndex: 0, triggerType: 'time',
        },
      ],
    })
    ws.selectNode({ id: 'ped-ped-1', label: '行人 adult ped-1', kind: 'pedestrian', entityId: 'ped-1' })
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="参与者速度"]')
    await input.setValue('2')
    await input.trigger('change')
    await flushPromises()
    expect(ws.participantEditFor('ped-1')?.speedMps).toBe(2)
    expect(ws.canUndo).toBe(true)
    wrapper.unmount()
  })

  it('P09：场景分支可添加参与者；未选模型提示，选模型后创建草稿参与者并选中', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.text()).toContain('添加参与者')
    const addBtn = wrapper
      .findAll('button')
      .find((b) => b.text().includes('添加参与者'))
    expect(addBtn).toBeDefined()
    await addBtn?.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('请先选择模型')
    expect(ws.draftAddedParticipants.size).toBe(0)
    const select = wrapper
      .findAllComponents(AwSelect)
      .find((c) => c.props('ariaLabel') === '添加参与者模型')
    expect(select).toBeDefined()
    ;(select?.vm as unknown as { $emit: (e: string, v: unknown) => void }).$emit('change', 'adult')
    await flushPromises()
    await addBtn?.trigger('click')
    await flushPromises()
    expect(ws.draftAddedParticipants.size).toBe(1)
    const selectedId: string | null = ws.selectedNodeId
    expect(selectedId?.startsWith('draft-ped-')).toBe(true)
    expect(wrapper.text()).toContain('草稿行人')
    wrapper.unmount()
  })
})

describe('BottomPanel', () => {
  it('八个 Tab 齐全（含 P15 回放）；切换到日志显示 sim.logs', async () => {
    const sim = useSimulationStore()
    sim.logs.push({ time: new Date().toISOString(), level: 'info', message: 'hello-log' })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('时间轴')
    expect(wrapper.text()).toContain('回放')
    expect(wrapper.text()).toContain('实时曲线')
    expect(wrapper.text()).toContain('传感器数据')
    expect(wrapper.text()).toContain('编辑历史')
    const tabs = wrapper.findAll('.el-tabs__item')
    const logsTab = tabs.find((t) => t.text().includes('日志'))
    await logsTab?.trigger('click')
    const ws = useWorkstationStore()
    expect(ws.bottomTab).toBe('logs')
    expect(wrapper.text()).toContain('hello-log')
    wrapper.unmount()
  })

  it('折叠按钮把面板收起到 42px', async () => {
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    const collapse = wrapper.find('[aria-label="折叠底部面板"]')
    await collapse.trigger('click')
    const ws = useWorkstationStore()
    expect(ws.bottomCollapsed).toBe(true)
    expect(wrapper.attributes('style')).toContain('42px')
    wrapper.unmount()
  })

  it('高度拖动键盘 ↑/↓ 调整 bottomHeight（钳制 120–480）', async () => {
    const ws = useWorkstationStore()
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    const drag = wrapper.find('[data-testid="bottom-drag"]')
    await drag.trigger('keydown', { key: 'ArrowUp' })
    expect(ws.bottomHeight).toBe(230)
    await drag.trigger('keydown', { key: 'ArrowDown' })
    await drag.trigger('keydown', { key: 'ArrowDown' })
    expect(ws.bottomHeight).toBe(210)
    wrapper.unmount()
  })

  it('P14 实时曲线：RUNNING 采样（含加速度与演示标识），PAUSED 冻结，“暂停查看”只停曲线', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.runRecord = fakeRunRecord({ state: 'RUNNING', engine: 'demo' })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'curves'
    await flushPromises()
    sim.state = fakeRunState({ frameId: 100, simulationTime: 5.0 })
    await flushPromises()
    sim.state = fakeRunState({ frameId: 101, simulationTime: 5.1 })
    await flushPromises()
    expect(wrapper.text()).toContain('加速度')
    expect(wrapper.text()).toContain('演示')
    expect(wrapper.findAll('.curve-chart polyline')).toHaveLength(3)
    expect(wrapper.text()).toContain('最近 2 个采样')
    // PAUSED：帧号再变也不采样（曲线冻结）。
    sim.runRecord = fakeRunRecord({ state: 'PAUSED', engine: 'demo' })
    sim.state = fakeRunState({ frameId: 102, simulationTime: 5.2 })
    await flushPromises()
    expect(wrapper.text()).toContain('最近 2 个采样')
    expect(wrapper.text()).toContain('曲线冻结')
    // “暂停查看”：恢复 RUNNING 后仍不采样，且不影响仿真状态。
    sim.runRecord = fakeRunRecord({ state: 'RUNNING', engine: 'demo' })
    const pauseBtn = wrapper.findAll('button').find((b) => b.text() === '暂停查看')
    await pauseBtn?.trigger('click')
    expect(wrapper.text()).toContain('恢复采样')
    sim.state = fakeRunState({ frameId: 103, simulationTime: 5.3 })
    await flushPromises()
    expect(wrapper.text()).toContain('最近 2 个采样')
    expect(sim.runState).toBe('RUNNING')
    wrapper.unmount()
  })

  it('P14 事件时间轴：合并 feed 可按类型过滤，点击事件显示对应帧的曲线数据', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    // 直接置 feed（store 的合并逻辑已在 simulation.test.ts 覆盖）：
    // 仿真事件（近碰/红绿灯/碰撞）+ Run 状态转换。
    sim.monitorEvents = [
      { id: 'ev-1', kind: 'sim', time: 2.0, wallAt: null, frame: 40, type: 'near_miss', message: '近碰：npc-1' },
      { id: 'ev-2', kind: 'sim', time: 4.5, wallAt: null, frame: 90, type: 'traffic_light', message: '红绿灯切换' },
      { id: 'run:READY@2026-12-01T00:00:02Z', kind: 'run', time: null, wallAt: '2026-12-01T00:00:02Z', frame: null, type: 'run:READY', message: 'engine ready' },
      { id: 'ev-3', kind: 'sim', time: 5.5, wallAt: null, frame: 110, type: 'collision', message: '碰撞：npc-2' },
    ]
    ws.bottomTab = 'events'
    await flushPromises()
    expect(wrapper.text()).toContain('近碰：npc-1')
    expect(wrapper.text()).toContain('run:READY')
    // 按“碰撞”过滤：只剩碰撞事件。
    const collisionBtn = wrapper.findAll('button').find((b) => b.text() === '碰撞')
    await collisionBtn?.trigger('click')
    expect(wrapper.text()).toContain('碰撞：npc-2')
    expect(wrapper.text()).not.toContain('近碰：npc-1')
    expect(wrapper.text()).not.toContain('run:READY')
    // 点击事件：详情区显示对应帧数据（曲线缓存只有 0 点时提示超出窗口）。
    const row = wrapper.findAll('.event-row').find((r) => r.text().includes('碰撞：npc-2'))
    await row?.trigger('click')
    expect(sim.selectedMonitorEvent?.id).toBe('ev-3')
    expect(wrapper.find('[data-testid="event-detail"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('已超出曲线缓存窗口')
    wrapper.unmount()
  })

  it('P14 传感器面板：未运行显示“未运行”；运行时取真实扫描；失败显示“无数据”不编造', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'sensors'
    await flushPromises()
    expect(wrapper.find('[data-testid="sensor-status"]').text()).toContain('未运行')
    expect(api.scanSensors).not.toHaveBeenCalled()

    vi.mocked(api.scanSensors).mockResolvedValue({
      frameId: 100, simTime: 5.0, truth: [],
      lidar: { status: 'ok', points: [{ actorId: 'npc-1', angleDeg: 0, range: 6.6, x: 6.6, y: 0 }], channels: 32 },
      radar: { status: 'ok', detections: [{ actorId: 'npc-1', range: 6.6, bearingDeg: 0, radialVelocity: -1 }] },
      camera: { status: 'ok', detections: [{ actorId: 'npc-1', range: 6.6, bearingDeg: 0 }] },
      gnss: { status: 'ok', position: { x: 3.4, y: 1.3 }, positionTruth: { x: 3.4, y: 1.3 } },
      imu: { status: 'ok', accel: { x: 0.8, y: 0 }, gyro: { z: 0 }, accelTruth: { x: 0.8, y: 0 }, gyroTruth: { z: 0 } },
      ultrasonic: { status: 'ok', distance: 6.6, actorId: 'npc-1', truthDistance: 6.6 },
      errorStats: {},
    })
    sim.runRecord = fakeRunRecord({ state: 'RUNNING', engine: 'demo' })
    await sim.refreshSensorScan()
    await flushPromises()
    expect(api.scanSensors).toHaveBeenCalled()
    expect(wrapper.text()).toContain('1 点 · 32 线')
    expect(wrapper.text()).toContain('0–10 m')
    expect(wrapper.text()).toContain('npc-1 · 6.6 m')
    expect(wrapper.find('[data-testid="sensor-scan"]').exists()).toBe(true)

    vi.mocked(api.scanSensors).mockRejectedValue(new Error('scan boom'))
    await sim.refreshSensorScan()
    await flushPromises()
    expect(wrapper.text()).toContain('无数据')
    expect(wrapper.find('[data-testid="sensor-scan"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('P14 断线重连横幅：wsReconnecting 时显示“连接中断——重连中”与立即重连按钮', async () => {
    const sim = useSimulationStore()
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    expect(wrapper.find('[data-testid="reconnect-banner"]').exists()).toBe(false)
    sim.wsReconnecting = true
    sim.wsMissedFrames = 3
    await flushPromises()
    const banner = wrapper.find('[data-testid="reconnect-banner"]')
    expect(banner.exists()).toBe(true)
    expect(banner.text()).toContain('连接中断——重连中')
    expect(banner.text()).toContain('缺失 3 帧')
    expect(banner.text()).toContain('立即重连')
    wrapper.unmount()
  })

  it('P14 Run 页签：COMPLETED 显示完成原因；计划时长输入写入 store', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.runRecord = fakeRunRecord({
      state: 'COMPLETED',
      stateReason: 'planned duration 60s reached (simTime 60.0s)',
    })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'run'
    await flushPromises()
    expect(wrapper.text()).toContain('planned duration 60s reached')
    const input = wrapper.find('input[aria-label="计划时长（秒）"]')
    expect(input.exists()).toBe(true)
    await input.setValue('120')
    await input.trigger('change')
    expect(sim.durationSec).toBe(120)
    wrapper.unmount()
  })

  it('P15 回放页签：空列表显示“暂无可回放的 Run”', async () => {
    const ws = useWorkstationStore()
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [] })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'replay'
    await flushPromises()
    expect(api.listReplays).toHaveBeenCalled()
    expect(wrapper.text()).toContain('暂无可回放的 Run')
    wrapper.unmount()
  })

  it('P15 回放列表：加载后显示回放徽标与播放器，曲线页签标“回放数据”', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [fakeReplaySummary()] })
    const record = fakeReplayRecord([fakeReplayFrame(1, 0.05), fakeReplayFrame(2, 0.1), fakeReplayFrame(3, 0.15)])
    vi.mocked(api.getReplay).mockResolvedValue({ ...record })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'replay'
    await flushPromises()
    expect(wrapper.text()).toContain('Urban Intersection')
    expect(wrapper.text()).toContain('COMPLETED')
    const playBtn = wrapper.findAll('button').find((b) => b.text() === '回放')
    expect(playBtn).toBeDefined()
    await playBtn?.trigger('click')
    await flushPromises()
    expect(sim.replayActive).toBe(true)
    expect(wrapper.text()).toContain('回放数据，非实时')
    expect(wrapper.text()).toContain('退出回放')
    expect(wrapper.text()).toContain('播放')
    // 曲线页签：同一组件显示录制遥测，明确标“回放数据”。
    ws.bottomTab = 'curves'
    await flushPromises()
    expect(wrapper.text()).toContain('回放数据：录制遥测')
    expect(wrapper.text()).toContain('回放')
    wrapper.unmount()
  })

  it('CARLA 归档只显示原生遥测并按页读帧，不进入双视口回放', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    const recording = {
      schemaVersion: 'aw-hil.carla-run-frame/1', source: 'carla-gateway',
      scenarioVersionId: 'scene-v1', algorithmVersionId: 'algo-v3',
      observedFrames: 2, expectedFrames: 3, missingEgoFrames: 0,
      rawSensors: false, collisionEvents: true, participants: false,
      collisionEvidence: { schemaVersion: 'aw-hil.carla-collision-evidence/1', sensorId: 35,
        sampleCount: 1, droppedCount: 0, unverifiedCount: 0, coverage: 'sparse' },
      sensorAlgorithmCoverage: { primingFrames: 0, appliedFrames: 1, safeStopFrames: 0, missingFrames: 2 },
    } as const
    const summary = fakeReplaySummary({ runId: 'native-run', engine: 'carla', frameCount: 2, gapCount: 1, recording })
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [summary] })
    vi.mocked(api.getReplay).mockImplementation(async (runId, index = 0) => ({
      ...summary, runId, recording: index === 0 ? recording : {
        ...recording, rawSensors: true, rawSensorCoverage: 'partial',
        rawSensorArchive: { schemaVersion: 'aw-hil.carla-raw-sensors/1', status: 'partial',
          sensors: [{ kind: 'radar', sampleCount: 1, droppedCount: 0, missingCount: null }] },
      },
      gaps: [{ fromFrameId: 101, toFrameId: 101, fromSimTime: 0.05, toSimTime: 0.15 }],
      events: [{ type: 'collision', source: 'carla-collision-sensor', time: 0.15, frame: 102,
        simulationTime: 999.15, message: 'native collision', sensorId: 35, otherActorId: 82,
        otherActorType: 'vehicle.audi.tt', normalImpulse: { x: 20, y: -2, z: 0 } },
      { type: 'collision', source: 'carla-collision-sensor', time: 0.05, frame: 100,
        message: 'wrong source', sensorId: 64, otherActorId: 99, otherActorType: 'vehicle.unbound' }],
      totalFrames: 2, fromFrame: index, toFrame: index,
      frames: [{
        frameId: index === 0 ? 100 : 102, simTime: index === 0 ? 0.05 : 0.15,
        algorithmStep: index === 0 ? { observation: { frame: 99, simulationTime: 999,
          sensorAlgorithm: { state: 'applied', inputSensors: [{ kind: 'radar', frame: 99, sha256: 'a'.repeat(64) }],
            plan: [{ x: 1, y: 0, relativeTimeSec: 0.5 }] } } } : undefined,
        recordedFrame: {
          schemaVersion: recording.schemaVersion, frame: index === 0 ? 100 : 102,
          simulationTime: index === 0 ? 999.05 : 999.15, wallStepMs: 19,
          ego: { actorId: 27, x: 4, y: -5, z: 0, pitch: 0, yaw: 0, roll: 0,
            vx: 3, vy: 0, vz: 0, ax: 0, ay: 0, az: 0, wx: 0, wy: 0, wz: 0 },
          control: index === 0 ? { source: 'algorithm', throttle: 0, steer: 0, brake: 0.5 } : null,
        },
      }],
    }))
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'replay'
    await flushPromises()
    await wrapper.findAll('button').find(btn => btn.text() === '查看 CARLA 遥测')?.trigger('click')
    await flushPromises()
    const native = wrapper.get('[data-testid="carla-replay-viewer"]')
    expect(sim.replayActive).toBe(false)
    expect(api.getReplay).toHaveBeenCalledWith('native-run', 0, 0, expect.any(AbortSignal))
    expect(native.text()).toContain('未归档相机、LiDAR')
    expect(native.text()).toContain('4.000 / -5.000 / 0.000 m')
    expect(native.text()).toContain('制动 0.500')
    expect(native.text()).toContain('缺证 2')
    expect(native.text()).toContain('99 · 999.000 s')
    expect(native.text()).toContain('a'.repeat(64))
    expect(native.text()).toContain('1 个返回点')
    const collision = native.get('[data-testid="carla-collision-evidence"]')
    expect(collision.text()).toContain('碰撞传感器 35 · 已确认 1 条')
    expect(collision.text()).toContain('帧 102 · vehicle.audi.tt #82')
    expect(collision.text()).toContain('法向冲量 20.000 / -2.000 / 0.000 N·s')
    expect(collision.text()).not.toContain('vehicle.unbound')
    await native.findAll('button').find(btn => btn.text() === '下一帧')?.trigger('click')
    await flushPromises()
    expect(api.getReplay).toHaveBeenCalledWith('native-run', 1, 1, expect.any(AbortSignal))
    const rawSummary = native.get('[data-testid="carla-raw-sensor-summary"]')
    expect(rawSummary.text()).toContain('部分记录')
    expect(rawSummary.text()).toContain('毫米波雷达 · 1 个样本')
    expect(rawSummary.text()).toContain('采样完整性未核实')
    expect(native.text()).toContain('999.150 s')
    expect(native.text()).toContain('无本帧指令记录')
    expect(native.text()).not.toContain('制动 0.500')
    await native.findAll('button').find(btn => btn.text() === '关闭遥测回放')?.trigger('click')
    expect(wrapper.find('[data-testid="carla-replay-viewer"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('P15 回放事件：事件列表显示归档事件，点击定位到对应帧', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    const record = fakeReplayRecord([fakeReplayFrame(1, 0.05), fakeReplayFrame(2, 0.1), fakeReplayFrame(3, 0.15)])
    vi.mocked(api.getReplay).mockResolvedValue({ ...record })
    await sim.loadReplay('run-replay-1')
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'events'
    await flushPromises()
    expect(wrapper.text()).toContain('回放事件')
    expect(wrapper.text()).toContain('近碰')
    const row = wrapper.findAll('.event-row').find((r) => r.text().includes('近碰'))
    expect(row).toBeDefined()
    await row?.trigger('click')
    // ev-1 的 frame=3 → 下标 2。
    expect(sim.replayIndex).toBe(2)
    wrapper.unmount()
  })

  it('P15 互斥：实时 RUNNING 时回放按钮禁用，点击不进入回放', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.runRecord = fakeRunRecord({ state: 'RUNNING', engine: 'demo' })
    vi.mocked(api.listReplays).mockResolvedValue({ replays: [fakeReplaySummary()] })
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    ws.bottomTab = 'replay'
    await flushPromises()
    const playBtn = wrapper.findAll('button').find((b) => b.text() === '回放')
    expect(playBtn).toBeDefined()
    expect(playBtn?.attributes('disabled')).toBeDefined()
    await playBtn?.trigger('click')
    expect(sim.replayActive).toBe(false)
    expect(api.getReplay).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('CurveChart', () => {
  it('无数据时显示等待提示；有数据时绘制三条折线（速度/加速度/转向，P14）', () => {
    const empty = mount(CurveChart, { props: { points: [] } } )
    expect(empty.text()).toContain('等待运行数据')
    const filled = mount(CurveChart, {
      props: {
        points: [
          { t: 0, speed: 0, steer: 0, accel: 0 },
          { t: 0.1, speed: 5, steer: 0.1, accel: 1.2 },
          { t: 0.2, speed: 10, steer: -0.1, accel: 0.8 },
        ],
      },
    })
    expect(filled.findAll('polyline')).toHaveLength(3)
    expect(filled.text()).toContain('加速度 0.80 m/s²')
    empty.unmount()
    filled.unmount()
  })
})

describe('HistoryPanel（P07 编辑历史）', () => {
  it('空历史显示“暂无编辑操作”；有命令后列出记录，点击回退到该步', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const wrapper = mount(HistoryPanel, { global: { plugins: [pinia] } })
    expect(wrapper.text()).toContain('暂无编辑操作')
    ws.executeMove('npc-1', { x: 20, y: 5, yawDeg: 10 })
    ws.executeRotate('npc-2', 90)
    await flushPromises()
    expect(wrapper.text()).toContain('移动')
    expect(wrapper.text()).toContain('旋转')
    const rows = wrapper.findAll('.history-row')
    expect(rows).toHaveLength(2)
    // 点击第一条记录：回退到“前 1 条已执行”，旋转被撤销、移动保留。
    await rows[0].trigger('click')
    expect(ws.draftPoses.has('npc-2')).toBe(false)
    expect(ws.draftPoses.has('npc-1')).toBe(true)
    // 点击第二条记录：重做到 2 条，旋转恢复。
    await wrapper.findAll('.history-row')[1].trigger('click')
    expect(ws.draftPoses.has('npc-2')).toBe(true)
    wrapper.unmount()
  })

  it('撤销/重做按钮与栈状态同步', async () => {
    const ws = useWorkstationStore()
    const sim = useSimulationStore()
    sim.state = fakeRunState()
    const wrapper = mount(HistoryPanel, { global: { plugins: [pinia] } })
    const byLabel = (label: string) =>
      wrapper.findAll('button').find((b) => b.text().trim() === label)
    expect(byLabel('撤销')?.attributes('disabled')).toBeDefined()
    ws.executeMove('npc-1', { x: 20, y: 5, yawDeg: 10 })
    await flushPromises()
    expect(byLabel('撤销')?.attributes('disabled')).toBeUndefined()
    await byLabel('撤销')?.trigger('click')
    expect(ws.draftPoses.has('npc-1')).toBe(false)
    wrapper.unmount()
  })
})

describe('WorkstationStatusBar', () => {
  it('显示遥测与保存状态', () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    sim.fps = 60
    ws.markDirty()
    const wrapper = mount(WorkstationStatusBar, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('23 km/h')
    expect(wrapper.text()).toContain('FPS 60')
    expect(wrapper.text()).toContain('未保存更改')
    wrapper.unmount()
  })
})

describe('WsDivider', () => {
  it('键盘 ←/→ 发出 update:modelValue（钳制 min/max）', async () => {
    const wrapper = mount(WsDivider, {
      props: { modelValue: 20, min: 12, max: 30 },
    })
    await wrapper.trigger('keydown', { key: 'ArrowLeft' })
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([19])
    await wrapper.setProps({ modelValue: 30 })
    await wrapper.trigger('keydown', { key: 'ArrowRight' })
    expect(wrapper.emitted('update:modelValue')?.[1]).toEqual([30])
    wrapper.unmount()
  })
})

describe('PropertiesPanel P11 传感器', () => {
  const sensorConfig = {
    config: {
      lidar: { fault: 'none', channels: 32, rangeSigma: 0.05, dropout: 0, maxRange: 100 },
      camera: { fault: 'none' },
      radar: { fault: 'none' },
      gnss: { fault: 'none' },
      imu: { fault: 'none' },
      ultrasonic: { fault: 'none' },
    },
  }
  const sensorScan = {
    frameId: 100, simTime: 5.0, truth: [],
    lidar: { status: 'ok', points: [{ actorId: 'npc-1', angleDeg: 0, range: 12.3, x: 12.3, y: 0 }], channels: 32 },
    radar: { status: 'ok', detections: [] },
    camera: { status: 'ok', detections: [] },
    gnss: { status: 'ok', position: { x: 1, y: 2 }, positionTruth: { x: 1, y: 2 } },
    imu: { status: 'ok', accel: { x: 0.1, y: 0 }, gyro: { z: 1 }, accelTruth: { x: 0, y: 0 }, gyroTruth: { z: 0 } },
    ultrasonic: { status: 'ok', distance: null, actorId: null, truthDistance: null },
    errorStats: {},
  }

  it('选中 LiDAR 显示挂载/参数/标定/运行参数/故障/预览分支', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const text = wrapper.text()
    for (const label of ['传感器 · LiDAR', '挂载配置', '场景参数', '标定参数', '引擎运行参数', '故障注入', '传感器预览', '引擎能力']) {
      expect(text).toContain(label)
    }
    expect(text).toContain('挂载实体')
    wrapper.unmount()
  })

  it('场景分支显示传感器列表与添加控件', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('传感器')
    expect(text).toContain('添加传感器')
    for (const label of ['Camera', 'LiDAR', 'Radar', 'GNSS']) {
      expect(text).toContain(label)
    }
    wrapper.unmount()
  })

  it('预览未运行时显示“未运行”提示，不调用扫描接口、不编造读数', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState({ status: 'idle' })
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.text()).toContain('未运行——启动 Run 后可刷新预览')
    expect(api.scanSensors).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('预览运行时加载扫描结果并显示 LiDAR 点数与量程直方图', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    vi.mocked(api.scanSensors).mockResolvedValue(sensorScan)
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(api.scanSensors).toHaveBeenCalled()
    const text = wrapper.text()
    expect(text).toContain('最近一帧点数')
    expect(text).toContain('1 点')
    expect(text).toContain('10–20 m')
    wrapper.unmount()
  })

  it('预览接口失败显示“无数据”，不编造读数', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    vi.mocked(api.scanSensors).mockRejectedValue(new Error('HTTP 500 /api/v1/precision/sensors/scan'))
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(wrapper.text()).toContain('无数据')
    wrapper.unmount()
  })

  it('挂载位置 X 输入非法值 → 字段错误出现，草稿值不变', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="挂载位置 X"]')
    expect(input.exists()).toBe(true)
    await input.setValue('200')
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.text()).toContain('must be between -100 and 100')
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(0)
    expect(ws.canUndo).toBe(false)
    wrapper.unmount()
  })

  it('挂载位置 X 输入合法值 → 写入草稿，可撤销', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    vi.mocked(api.getSensorConfig).mockResolvedValue(sensorConfig)
    ws.selectNodeById('sensor-lidar')
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    const input = wrapper.find('[aria-label="挂载位置 X"]')
    await input.setValue('1.5')
    await input.trigger('change')
    await flushPromises()
    expect(ws.sensorEditFor('sensor-lidar-ego')?.position?.x).toBe(1.5)
    expect(ws.canUndo).toBe(true)
    wrapper.unmount()
  })

  it('添加传感器：选 IMU 后套件多一个 IMU 并自动选中', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    const wrapper = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    await flushPromises()
    expect(ws.sensorSuite().some((s) => s.type === 'imu')).toBe(false)
    const addBtn = wrapper.findAll('button').find((b) => b.text() === '添加传感器')
    expect(addBtn?.exists()).toBe(true)
    await addBtn!.trigger('click')
    await flushPromises()
    const added = ws.sensorSuite().find((s) => s.type === 'imu')
    expect(added).toBeTruthy()
    expect(ws.selectedNodeId).toBe(added!.id)
    expect(wrapper.text()).toContain('传感器 · IMU')
    wrapper.unmount()
  })
})

describe('P12 场景保存（WorkstationTopBar）', () => {
  it('顶栏有保存/另存为/打开/版本/导出/导入六个入口', () => {
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    for (const testid of ['topbar-save', 'topbar-save-as', 'topbar-open', 'topbar-versions', 'topbar-export', 'topbar-import']) {
      expect(wrapper.find(`[data-testid="${testid}"]`).exists(), testid).toBe(true)
    }
    wrapper.unmount()
  })

  it('打开：点“打开”列出场景，点场景项加载并关闭对话框', async () => {
    vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [fakeScenario({ id: 'sc-1' }), fakeScenario({ id: 'sc-2', name: '第二场景' })] })
    vi.mocked(api.getScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-2', name: '第二场景', version: 2 }))
    const ws = useWorkstationStore()
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    await wrapper.find('[data-testid="topbar-open"]').trigger('click')
    await flushPromises()
    expect(api.listScenarios).toHaveBeenCalledTimes(1)
    // ElDialog 的内容在 jsdom 下渲染在 wrapper 内（不在 document.body）。
    expect(wrapper.text()).toContain('第二场景')
    const items = wrapper.findAll('.scene-item')
    expect(items).toHaveLength(2)
    await items[1].trigger('click')
    await flushPromises()
    expect(api.getScenario).toHaveBeenCalledWith('sc-2')
    expect(ws.sceneName).toBe('第二场景')
    wrapper.unmount()
  })

  it('保存：点“保存”下发含快照的创建请求，成功后清脏', async () => {
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-1', version: 1 }))
    const ws = useWorkstationStore()
    ws.markDirty()
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    await wrapper.find('[data-testid="topbar-save"]').trigger('click')
    await flushPromises()
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    const input = vi.mocked(api.createScenario).mock.calls[0][0] as unknown as Record<string, unknown>
    expect((input.snapshot as { schemaVersion: string }).schemaVersion).toBe('1.0')
    expect(ws.dirty).toBe(false)
    expect(ws.savedScenarioId).toBe('sc-1')
    wrapper.unmount()
  })

  it('保存失败且有字段级问题：弹出校验失败对话框，列出字段', async () => {
    const ws = useWorkstationStore()
    ws.mapId = ''
    vi.mocked(api.createScenario).mockRejectedValue(new Error('unreachable'))
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    await wrapper.find('[data-testid="topbar-save"]').trigger('click')
    await flushPromises()
    // 前端校验在请求前拦截：后端未调用，校验对话框列出字段。
    expect(api.createScenario).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('map.mapId')
    expect(wrapper.text()).toContain('校验失败')
    wrapper.unmount()
  })

  it('另存为：点“另存为”弹输入框，确认后以新名称创建', async () => {
    vi.mocked(api.createScenario).mockResolvedValue(fakeScenarioDetail({ id: 'sc-2', version: 1 }))
    const ws = useWorkstationStore()
    const wrapper = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    await wrapper.find('[data-testid="topbar-save-as"]').trigger('click')
    await flushPromises()
    const input = wrapper.find('input[aria-label="新场景名称"]')
    expect(input.exists()).toBe(true)
    await input.setValue('另存的场景')
    await flushPromises()
    // 顶栏本身也有一个“保存”按钮：只在对话框页脚里找确认按钮。
    const confirmBtn = wrapper
      .find('.el-dialog__footer')
      .findAll('button')
      .find((b) => b.text().trim() === '保存')
    expect(confirmBtn?.exists()).toBe(true)
    await confirmBtn!.trigger('click')
    await flushPromises()
    expect(api.createScenario).toHaveBeenCalledTimes(1)
    expect((vi.mocked(api.createScenario).mock.calls[0][0] as { name: string }).name).toBe('另存的场景')
    expect(ws.sceneName).toBe('另存的场景')
    wrapper.unmount()
  })
})

describe('P13 Run 控制', () => {
  const byLabel = (wrapper: ReturnType<typeof mount>, label: string) =>
    wrapper.findAll('button').find((b) => b.text().trim() === label)

  it('WorkstationTopBar：无 Run 显示“未创建 Run”；RUNNING 显示状态 + 绑定版本 + 演示', async () => {
    const sim = useSimulationStore()
    sim.connected = true
    const empty = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    expect(empty.text()).toContain('未创建 Run')
    empty.unmount()

    sim.runRecord = fakeRunRecord({ state: 'RUNNING' })
    const running = mount(WorkstationTopBar, { global: { plugins: [pinia, router] } })
    expect(running.text()).toContain('运行中')
    expect(running.text()).toContain('Urban Intersection v2')
    expect(running.text()).toContain('演示')
    running.unmount()
  })

  it('WorkstationToolbar：RUNNING 时运行按钮禁用（显示“运行中”）、暂停/停止可用；READY 时运行可用', async () => {
    const sim = useSimulationStore()
    sim.connected = true
    sim.runRecord = fakeRunRecord({ state: 'RUNNING' })
    const running = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    expect(running.text()).toContain('运行中')
    expect(byLabel(running, '运行中')?.attributes('disabled')).toBeDefined()
    expect(byLabel(running, '暂停')?.attributes('disabled')).toBeUndefined()
    expect(byLabel(running, '停止')?.attributes('disabled')).toBeUndefined()
    running.unmount()

    sim.runRecord = fakeRunRecord({ state: 'READY' })
    const ready = mount(WorkstationToolbar, { global: { plugins: [pinia, router] } })
    expect(byLabel(ready, '运行')?.attributes('disabled')).toBeUndefined()
    expect(byLabel(ready, '暂停')?.attributes('disabled')).toBeDefined()
    ready.unmount()
  })

  it('BottomPanel 运行 Tab：按状态启用按钮；FAILED 显示原因与重试；手动触发列出等待参与者', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    ws.bottomTab = 'run'
    sim.connected = true
    sim.runRecord = fakeRunRecord({ state: 'PAUSED' })
    sim.state = fakeRunState({
      participants: [
        { id: 'ped-1', kind: 'pedestrian', model: 'adult', x: 12, y: 3.5, yaw: 180, speed: 1.2, behavior: 'crossing', active: false, finished: false, waypointIndex: 0, triggerType: 'manual' },
      ],
    })
    const paused = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    expect(paused.text()).toContain('已暂停')
    expect(paused.text()).toContain('Urban Intersection v2')
    expect(paused.text()).toContain('演示')
    expect(byLabel(paused, '恢复')?.attributes('disabled')).toBeUndefined()
    expect(byLabel(paused, '单步')?.attributes('disabled')).toBeUndefined()
    expect(byLabel(paused, '停止')?.attributes('disabled')).toBeUndefined()
    expect(byLabel(paused, '暂停')?.attributes('disabled')).toBeDefined()
    expect(paused.text()).toContain('等待手动触发')
    expect(paused.text()).toContain('手动触发')
    // 手动触发调用 api.triggerParticipant。
    vi.mocked(api.triggerParticipant).mockResolvedValue({
      participant: { id: 'ped-1' } as never,
      run: fakeRunRecord({ state: 'PAUSED' }),
    })
    vi.mocked(api.getRunState).mockResolvedValue(fakeRunState())
    await byLabel(paused, '手动触发')?.trigger('click')
    await flushPromises()
    expect(api.triggerParticipant).toHaveBeenCalledWith('ped-1')
    paused.unmount()

    sim.runRecord = fakeRunRecord({ state: 'FAILED', stateReason: 'engine disconnected' })
    const failed = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    expect(failed.text()).toContain('失败')
    expect(failed.text()).toContain('engine disconnected')
    expect(byLabel(failed, '重试')).toBeDefined()
    failed.unmount()
  })

  it('BottomPanel 运行 Tab：无 Run 时显示“未创建 Run”，运行按钮可创建新 Run', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    ws.bottomTab = 'run'
    sim.connected = true
    const wrapper = mount(BottomPanel, { global: { plugins: [pinia, router] } })
    expect(wrapper.text()).toContain('未创建 Run')
    expect(byLabel(wrapper, '运行')?.attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('PropertiesPanel：快照环境与引擎环境不同时显示待生效提示，相同后消失', async () => {
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    sim.state = fakeRunState()
    ws.selectNodeById(null)
    ws.loadedSnapshotEnv = {
      weather: 'rain', friction: 0.8, timeOfDay: 'day', rain: 0, fog: 0, snow: 0, roadState: 'dry',
    }
    expect(ws.snapshotEnvPending).toBe(true)
    const pending = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    expect(pending.text()).toContain('快照环境待生效——下次 Run 启动时应用')
    pending.unmount()

    // 引擎环境改成与快照一致（如下次 Run 启动应用后），提示消失。
    sim.env = { ...sim.env, weather: 'rain' }
    expect(ws.snapshotEnvPending).toBe(false)
    const synced = mount(PropertiesPanel, { global: { plugins: [pinia, router] } })
    expect(synced.text()).not.toContain('快照环境待生效')
    synced.unmount()
  })
})
