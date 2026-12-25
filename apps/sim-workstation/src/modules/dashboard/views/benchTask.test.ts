import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../api/index'
import { type ExecutionPreflight, type RunSimulationSnapshot } from '../../tasks/contracts/index'
import { fakeEvaluationRule, fakeManagedResource, fakeRunRecord, fakeTestTask } from '../../../test-helpers'
import { useCatalogue } from '../../../app/stores/catalogue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { candidate, type TaskSelection } from '../models/benchTask'
import { readFault } from '../models/sensorFault'
import { type ScenarioVersion } from '../../simulation/models/scene'
import BenchDeck from './BenchDeck.vue'
import { trafficTemplate, type TrafficDraw } from '../../simulation/models/trafficPlan'
import { nativeDynamicsSettings, singleDynamicsBinding } from '../../resource-library/nativeMass'

const hash = 'a'.repeat(64)
const source = { worldId: '22', egoId: 12, cameraId: 21 }
const gateway = { gatewayId: '33090000-5231-4801-bdef-c18291982712', source, sensors: [] }
const input = {
  projectId: 'proj-1', name: '任务测试', scenarioVersionId: 'ver-1', algorithmVersionId: 'alg-1@v2',
  evaluationConfig: { ruleId: 'rule-1', ruleVersion: 'v1' },
  executionConfig: { executionTarget: 'carla-gateway' as const, mode: 'single-ai',
    dynamicsBinding: singleDynamicsBinding({ type: 'vehicle', id: 'res-1', version: 1 }),
    resourceVersions: [{ type: 'vehicle' as const, id: 'res-1', version: 1 }] },
}
const task = fakeTestTask({ ...input, scenarioId: 'scene' })
const selection: TaskSelection = { input, scenarioId: 'scene', registryHash: hash }
const registry = {
  version: 'v1', sha256: hash, productionAccepted: false, capabilities: [],
  modes: [{ id: 'single-ai', status: 'partial', reason: '支持原生场景' },
    { id: 'multi-vut', status: 'blocked', reason: '四车闭环待验证' },
    { id: 'hil', status: 'blocked', reason: '未接入物理控制器' }] as const,
}
const version = {
  id: 'ver-1', scenarioId: 'scene', validationStatus: 'valid', version: 'v1', mapId: 'Town',
  snapshot: { schemaVersion: 'carla-native-bind-existing/1.0', map: { opendriveSha256: hash },
    ego: { typeId: 'vehicle.tesla.model3', physics: { massKg: 2000 } } },
} as unknown as ScenarioVersion
function report(): ExecutionPreflight {
  const snapshot = { schemaVersion: 'aw-hil.run-simulation-snapshot/1', mode: 'single-ai', sha256: hash,
    productionAccepted: false, capabilityRegistry: registry, components: {
      scene: { id: 'ver-1', sha256: hash }, map: { value: { openDriveSha256: hash } },
      task: { id: task.id, value: { id: task.id, projectId: task.projectId, testPlanId: null, scenarioVersionId: task.scenarioVersionId,
        algorithmVersionId: task.algorithmVersionId, executionConfig: task.executionConfig, evaluationConfig: task.evaluationConfig } },
      evaluation: { id: 'rule-1', version: 'v1' },
      algorithm: { value: { reference: input.algorithmVersionId, snapshotHash: hash } },
      vehicle: { value: { typeId: 'vehicle.tesla.model3' } },
      resources: { value: [{ kind: 'vehicle', id: 'res-1', version: 1, sha256: hash,
        value: nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, '用户填写 · 合成工况') }] },
    } } as unknown as RunSimulationSnapshot
  return { checkedAt: 1, executionTarget: 'carla-gateway', executionReady: false,
    checks: ['execution_target', 'simulation_snapshot', 'scene_binding', 'algorithm_binding', 'algorithm_contract',
      'gateway_available', 'gateway_connected', 'gateway_identity', 'gateway_clock', 'gateway_run_lifecycle',
      'platform_execution_transport', 'algorithm_runtime'].map(name => ({ name, passed: name !== 'algorithm_runtime', detail: name })),
    binding: { gateway, scene: { scenarioId: 'scene', versionId: 'ver-1', snapshotHash: hash },
      algorithm: { reference: input.algorithmVersionId, snapshotHash: hash, snapshot: {} }, simulationSnapshot: snapshot } }
}
async function show(path = '/') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }] })
  await router.push(path)
  const pinia = createPinia()
  setActivePinia(pinia)
  const catalogue = useCatalogue()
  catalogue.projects.items = [{ id: 'proj-1', name: '测试项目', detail: 'p' }]
  catalogue.scenarios.items = [{ id: 'scene', name: '原生采集', detail: 't' }]
  catalogue.algorithms.items = [{ id: 'alg-1', name: '测试模型', detail: 'v2' }]
  const live = useLiveEngineStore()
  live.status = { connected: true, world_id: source.worldId, ego: { id: source.egoId },
    camera_geometry: { camera_id: source.cameraId }, status_freshness: { age_ms: 1 } }
  live.statusReceivedAtMs = performance.now()
  const wrapper = mount(BenchDeck, {
    props: { vehicle: '自车', map: '地图', model: '模型' },
    global: { plugins: [pinia, router], stubs: { ElDialog: { props: ['modelValue'],
      template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>' } } },
  })
  await flushPromises()
  const control = (name: string) => wrapper.get('[aria-label="' + name + '"]')
  const button = (title: string) => wrapper.findAll('button').find(row => row.text() === title)!
  const click = async (title: string) => { await button(title).trigger('click'); await flushPromises() }
  async function prepare() {
    await click('配置测试任务')
    await flushPromises()
    await control('任务名称').setValue(input.name)
    await control('所属项目').setValue(input.projectId)
    await control('场景').setValue('scene')
    await flushPromises()
    await control('已校验版本').setValue('ver-1')
    await click('算法模型')
    await control('算法版本').setValue(input.algorithmVersionId)
    await click('评价目标')
    await control('测评规则').setValue('rule-1')
    await click('动力学')
    await control('动力学档案').setValue('res-1@1')
  }
  return { wrapper, control, click, button, prepare }
}
beforeEach(() => {
  vi.spyOn(api, 'capabilityRegistry').mockResolvedValue({ ...registry, modes: [...registry.modes] })
  vi.spyOn(api, 'listScenarioVersions').mockResolvedValue({ versions: [version] })
  vi.spyOn(api, 'listResources').mockResolvedValue({ resources: [fakeManagedResource({
    config: nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, '用户填写 · 合成工况') as unknown as Record<string, unknown>,
  })] })
  vi.spyOn(api, 'listEvaluationRules').mockResolvedValue({ evaluationRules: [fakeEvaluationRule()] })
  vi.spyOn(api, 'listTestTasks').mockResolvedValue({ testTasks: [task] })
  vi.spyOn(api, 'createTestTask').mockResolvedValue(task)
  vi.spyOn(api, 'getTestTask').mockResolvedValue(task)
  vi.spyOn(api, 'getTestTaskPreflight').mockImplementation(async () => report())
  const run = fakeRunRecord({ id: 'run', taskId: task.id, state: 'CREATED', executionTarget: 'carla-gateway', scenarioId: 'scene',
    versionId: 'ver-1', algorithmVersionId: task.algorithmVersionId, simulationSnapshot: report().binding!.simulationSnapshot,
    executionBinding: { ...report().binding!, simulationSnapshotHash: hash } })
  vi.spyOn(api, 'createGatewayRun').mockResolvedValue(run)
  vi.spyOn(api, 'getGatewayRun').mockResolvedValue(run)
  vi.spyOn(api, 'initializeGatewayRun').mockRejectedValue(new Error('unexpected init'))
})
afterEach(() => vi.restoreAllMocks())

describe('工作台草稿、任务和 Run 绑定', () => {
  it('预览并取消后不写入，动力学在工作站弹层内配置且与车辆共享版本', async () => {
    const { wrapper, prepare, click, control } = await show()
    await prepare()
    await click('车辆')
    expect(wrapper.text()).toContain('冻结绑定')
    await control('动力学档案').setValue('res-1@1')
    await click('动力学')
    expect(wrapper.find('[data-testid="dynamics-config"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('车身/载荷')
    expect(wrapper.text()).toContain('运行时直接生效')
    expect(wrapper.text()).not.toContain('打开车辆档案')
    await click('预览草稿')
    expect(wrapper.text()).toContain('冻结 v1')
    expect(wrapper.text()).not.toContain('禁止创建 Run')
    await click('取消')
    await click('配置测试任务')
    expect((control('任务名称').element as HTMLInputElement).value).toBe('任务测试')
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('只在多车模式显示云控槽，硬件、云控和不可读能力禁止写入', async () => {
    const { wrapper, control, click } = await show()
    await control('测试模式').setValue('multi-vut')
    expect(wrapper.findAll('.deck > button')).toHaveLength(8)
    await control('配置云控').trigger('click')
    expect(wrapper.text()).toContain('四车闭环待验证')
    await click('取消')
    await control('测试模式').setValue('hil')
    expect(wrapper.findAll('.deck > button')).toHaveLength(7)
    await control('配置场景').trigger('click')
    expect(wrapper.text()).toContain('只能标记软件在环')
    wrapper.unmount()
    vi.mocked(api.capabilityRegistry).mockRejectedValueOnce(new Error('offline'))
    const blocked = await show()
    await blocked.prepare()
    expect(blocked.button('预览草稿').attributes('disabled')).toBeDefined()
    expect(api.createTestTask).not.toHaveBeenCalled()
    blocked.wrapper.unmount()
  })
  it('保存后回读任务并自动只读预检，再次校验版本后创建并回读 Run，不自动初始化', async () => {
    const { wrapper, prepare, click } = await show()
    await prepare()
    await click('预览草稿')
    await click('应用到新任务')
    expect(api.createTestTask).toHaveBeenCalledWith(input, expect.any(AbortSignal))
    expect(api.getTestTask).toHaveBeenCalledWith(task.id, expect.any(AbortSignal))
    expect(api.getTestTaskPreflight).toHaveBeenCalledOnce()
    expect(api.createGatewayRun).not.toHaveBeenCalled()
    await click('创建绑定 Run')
    expect(api.getTestTaskPreflight).toHaveBeenCalledTimes(2)
    expect(api.createGatewayRun).toHaveBeenCalledWith({ taskId: task.id, expectedGateway: gateway, expectedSimulationSnapshotHash: hash }, expect.any(AbortSignal))
    expect(api.getGatewayRun).toHaveBeenCalledOnce()
    expect(api.initializeGatewayRun).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('尚未初始化和启动')
    wrapper.unmount()
  })
  it('预检与创建之间的快照漂移阻塞写入，任务深链不会新建任务', async () => {
    const { wrapper, click } = await show('/?taskId=task-1')
    await click('只读预检')
    const changed = report()
    changed.binding!.simulationSnapshot!.sha256 = 'c'.repeat(64)
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce(changed)
    await click('创建绑定 Run')
    expect(wrapper.text()).toContain('预检后配置发生变化')
    expect(api.createGatewayRun).not.toHaveBeenCalled()
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('写入后任务内容不匹配时只读核对，不重发', async () => {
    vi.mocked(api.getTestTask).mockResolvedValueOnce({ ...task, algorithmVersionId: 'wrong' })
    const { wrapper, prepare, click } = await show()
    await prepare()
    await click('预览草稿')
    await click('应用到新任务')
    expect(wrapper.text()).toContain('已禁止再次提交')
    await click('只读核对')
    expect(wrapper.text()).toContain('已回读任务')
    expect(api.createTestTask).toHaveBeenCalledOnce()
    wrapper.unmount()
  })
  it('未知 Run 创建结果只读核对，禁止自动重发', async () => {
    vi.mocked(api.createGatewayRun).mockRejectedValueOnce(new Error('断连'))
    vi.spyOn(api, 'getGatewayEngineStatus').mockRejectedValueOnce(new Error('离线'))
    const { wrapper, click } = await show('/?taskId=task-1')
    await click('只读预检')
    await click('创建绑定 Run')
    await click('只读核对')
    expect(api.getGatewayEngineStatus).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('已禁止再次提交')
    expect(api.createGatewayRun).toHaveBeenCalledOnce()
    wrapper.unmount()
  })
  it('注册表、快照、网关、必需检查任一失配都拒绝创建', () => {
    expect(() => candidate(report(), task, selection, null)).toThrow('遥测过期')
    expect(() => candidate(report(), task, { ...selection, registryHash: 'b'.repeat(64) }, source)).toThrow('不一致')
    const result = report()
    result.binding!.simulationSnapshot!.components.task.id = 'other'
    expect(() => candidate(result, task, selection, source)).toThrow('不一致')
    result.checks[1].passed = false
    result.checks[1].detail = 'OpenDRIVE 摘要缺失'
    expect(() => candidate(result, task, selection, source)).toThrow('预检未通过：运行快照')
    result.checks.splice(1, 1)
    expect(() => candidate(result, task, selection, source)).toThrow('缺项')
  })
  it('缺少原生地图哈希或任务内嵌版本不一致时，即使返回检查成功也阻止绑定', () => {
    const result = report()
    const parts = result.binding!.simulationSnapshot!.components
    parts.map.value = { openDriveSha256: null }
    expect(() => candidate(result, task, selection, source)).toThrow('更新网关并重新采集')
    parts.task.value = { id: task.id, scenarioVersionId: 'other' }
    expect(() => candidate(result, task, selection, source)).toThrow('不一致')
  })
  it('切换场景时之前的版本响应无法覆盖新选项', async () => {
    let finish!: (result: { versions: ScenarioVersion[] }) => void
    vi.mocked(api.listScenarioVersions).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const { wrapper, control } = await show()
    const catalogue = useCatalogue()
    catalogue.scenarios.items!.push({ id: 'another', name: '其他场景', detail: 'B' })
    await control('配置场景').trigger('click')
    await control('场景').setValue('another')
    await control('场景').setValue('scene')
    await flushPromises()
    finish({ versions: [{ ...version, scenarioId: 'another', id: 'old', version: 'v0' }] })
    await flushPromises()
    expect(control('已校验版本').text()).toContain('v1')
    expect(control('已校验版本').text()).not.toContain('v0')
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('同场交通任务、预检和绑定', () => {
  function setupTraffic() {
    const plan = trafficTemplate('following')
    const executionConfig = { ...task.executionConfig, trafficPlan: plan }
    const saved = { ...task, executionConfig }
    vi.mocked(api.createTestTask).mockResolvedValue(saved)
    vi.mocked(api.getTestTask).mockResolvedValue(saved)
    const result = report(), binding = result.binding!, parts = binding.simulationSnapshot!.components
    parts.task.value = { ...(parts.task.value as object), executionConfig }
    const draw: TrafficDraw = { id: 'npc-1', behavior: 'lead-brake', triggerStep: 10, durationSteps: 8, probabilityPct: 100,
      draw: 76, selected: true }
    parts.traffic = { ...parts.scene, kind: 'traffic', value: structuredClone(plan), sha256: 'c'.repeat(64) }
    parts.behaviors = { ...parts.scene, kind: 'behaviors', value: [draw], sha256: 'd'.repeat(64) }
    vi.mocked(api.getTestTaskPreflight).mockResolvedValue(result)
    const run = fakeRunRecord({ id: 'run', taskId: saved.id, state: 'CREATED', executionTarget: 'carla-gateway',
      scenarioId: 'scene', versionId: 'ver-1', algorithmVersionId: saved.algorithmVersionId,
      simulationSnapshot: binding.simulationSnapshot, executionBinding: { ...binding, simulationSnapshotHash: hash } })
    vi.mocked(api.createGatewayRun).mockResolvedValue(run)
    vi.mocked(api.getGatewayRun).mockResolvedValue(run)
    return { executionConfig, draw, parts, run }
  }
  it('离线、未绑定也能只读预览全部模板，未配置不带交通计划', async () => {
    vi.mocked(api.capabilityRegistry).mockRejectedValueOnce(new Error('offline'))
    const { wrapper, control, click } = await show()
    await control('同场交通模板').trigger('click')
    expect(control('启用同场交通').attributes('disabled')).toBeDefined()
    for (const [name, blueprint] of [['逆行', 'vehicle.nissan.patrol'], ['行人横穿', 'walker.pedestrian.0015'],
      ['混合交通', 'vehicle.tesla.model3'], ['跟车制动', 'vehicle.tesla.model3']]) {
      await click(name)
      expect(wrapper.get('legend').text()).toContain(blueprint)
    }
    expect(wrapper.get('[value="electric-two-wheeler"]').attributes('disabled')).toBeDefined()
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('更新参与者、间距、概率及互斥资源，绑定后始终区分抽样和实测', async () => {
    const { executionConfig } = setupTraffic()
    const { wrapper, prepare, control, click, button } = await show()
    await prepare()
    await click('同场交通')
    await control('启用同场交通').setValue(true)
    await click('添加参与者')
    expect(wrapper.get('legend').text()).toContain('npc-2')
    await control('初始距离').setValue('20')
    expect(wrapper.text()).toContain('至少间隔 12')
    expect(button('预览草稿').attributes('disabled')).toBeDefined()
    await control('参与者类别').setValue('pedestrian')
    expect((control('参与者行为').element as HTMLSelectElement).value).toBe('cross')
    await click('移除所选')
    for (const key of ['目标速度', '触发概率', '交通随机种子']) {
      await control(key).setValue('')
      expect(button('预览草稿').attributes('disabled')).toBeDefined()
      await click('跟车制动')
    }
    // 动力学档案为正式任务必填绑定，与同场交通共存，不再互斥；同场交通入口只展示交通，
    // 关掉后从车辆入口核对，草稿跨入口保留
    await click('取消')
    await control('配置车辆').trigger('click')
    await flushPromises()
    expect((control('动力学档案').element as HTMLSelectElement).value).toBe('res-1@1')
    await click('预览草稿')
    expect(wrapper.get('[data-testid=traffic-evidence]').text()).toContain('尚无执行回执')
    await click('应用到新任务')
    expect(vi.mocked(api.createTestTask).mock.calls[0][0].executionConfig).toEqual(executionConfig)
    expect(wrapper.text()).toContain('抽样 76')
    expect(wrapper.text()).not.toContain('原生参与者已回读')
    await click('创建绑定 Run')
    expect(api.getGatewayRun).toHaveBeenCalledOnce()
    expect(api.initializeGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('还原已绑定交通计划，抽样不符或独立交通哈希改变时禁止创建', async () => {
    const { draw, parts } = setupTraffic()
    const { wrapper, click } = await show('/?taskId=task-1')
    expect(wrapper.text()).toContain('前车制动')
    draw.selected = false
    await click('只读预检')
    expect(wrapper.text()).toContain('抽样结果与任务计划不一致')
    draw.selected = true
    await click('只读预检')
    parts.traffic.sha256 = 'f'.repeat(64)
    await click('创建绑定 Run')
    expect(api.createGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('写入后回读行为哈希漂移，只读对账，不重复创建', async () => {
    const { run } = setupTraffic()
    const changed = structuredClone(run)
    changed.simulationSnapshot!.components.behaviors.sha256 = 'e'.repeat(64)
    vi.mocked(api.getGatewayRun).mockResolvedValueOnce(changed)
    const { wrapper, click } = await show('/?taskId=task-1')
    await click('只读预检')
    await click('创建绑定 Run')
    expect(wrapper.text()).toContain('Run 同场交通与预检结果不一致')
    expect(api.createGatewayRun).toHaveBeenCalledOnce()
    expect(api.initializeGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('工作台单车传感器故障', () => {
  const sensor = { kind: 'radar', sensorId: 37, parentId: source.egoId, generation: 2 }
  const plan = { schemaVersion: 'aw-hil.sensor-fault/1', kind: 'radar', effect: 'range',
    maxRangeM: 32.5, startStep: 7, length: 3 }
  function setupFault(requested: Record<string, unknown> & { kind: string } = plan) {
    const executionConfig = { ...task.executionConfig, faults: requested }
    const selected = { ...task, executionConfig }
    const channel = { ...sensor, kind: requested.kind }
    const native = { ...version, snapshot: { ...version.snapshot, ego: { actorId: source.egoId, typeId: 'vehicle.tesla.model3' }, nativeSensors: [channel] } }
    vi.mocked(api.listScenarioVersions).mockResolvedValue({ versions: [native as unknown as ScenarioVersion] })
    vi.mocked(api.createTestTask).mockResolvedValue(selected)
    vi.mocked(api.getTestTask).mockResolvedValue(selected)
    const result = report()
    const binding = result.binding!
    binding.algorithm!.snapshot = { params: { runtime: 'carla-sensor-rest/v1', sensors: [requested.kind] } }
    binding.gateway = { ...gateway, sensors: [channel] }
    result.checks.push({ name: 'gateway_algorithm_sensors', passed: true, detail: 'ok' })
    const parts = binding.simulationSnapshot!.components
    parts.task.value = { ...(parts.task.value as object), executionConfig }
    parts.faults = { ...parts.task, kind: 'faults', sha256: hash, value: requested }
    parts.execution = { ...parts.task, value: { sensorAlgorithmKinds: [requested.kind] } }
    parts.sensors = { ...parts.task, value: { nativeSensors: [channel] } }
    vi.mocked(api.getTestTaskPreflight).mockResolvedValue(result)
    const run = fakeRunRecord({ id: 'run', taskId: selected.id, state: 'CREATED', executionTarget: 'carla-gateway',
      scenarioId: 'scene', versionId: 'ver-1', algorithmVersionId: selected.algorithmVersionId,
      simulationSnapshot: binding.simulationSnapshot, executionBinding: { ...binding, simulationSnapshotHash: hash } })
    vi.mocked(api.createGatewayRun).mockResolvedValue(run)
    vi.mocked(api.getGatewayRun).mockResolvedValue(run)
    return { parts, result, binding, run, executionConfig }
  }
  it('原生通道与步数合规才可保存，确认任务和 Run 均保留同一故障计划', async () => {
    const { executionConfig } = setupFault()
    const { wrapper, prepare, control, click, button } = await show()
    await prepare()
    await click('传感器')
    await control('故障类型').setValue('range')
    await control('故障通道').setValue('lidar')
    await control('量程上限').setValue('32.5')
    expect(wrapper.text()).toContain('未绑定所选传感器')
    expect(button('预览草稿').attributes('disabled')).toBeDefined()
    await control('故障通道').setValue('radar')
    await control('起始步').setValue('239')
    await control('持续步数').setValue('3')
    expect(wrapper.text()).toContain('末步不可超过')
    await control('起始步').setValue('7')
    await click('预览草稿')
    expect(wrapper.text()).toContain('毫米波雷达 · 量程衰减 · 第 7 步起，持续 3 步 · 上限 32.5 m')
    await click('应用到新任务')
    expect(vi.mocked(api.createTestTask).mock.calls[0][0].executionConfig).toEqual(executionConfig)
    await click('创建绑定 Run')
    expect(api.getTestTaskPreflight).toHaveBeenCalledTimes(2)
    expect(api.getGatewayRun).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('已回读 Run')
    expect(api.initializeGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it.each([
    ['delay', 'radar', '交付延迟', 'delayMs', '40', '整组输入延后 40 ms，截止时间不变'],
    ['freeze', 'lidar', '', '', '', '使用当前步观测时钟'],
    ['distortion', 'radar', '径向距离倍率', 'rangeScale', '0.5', '径向距离 × 0.5'],
    ['soiling', 'lidar', '反射强度保留比例', 'transmission', '0', '全视场反射强度 × 0'],
  ])('隔离注入 %s 从工作台编辑到任务和 Run 回读，不带入上一种故障参数', async (effect, kind, field, key, value, expected) => {
    const { executionConfig } = setupFault({ schemaVersion: plan.schemaVersion, kind, effect, startStep: 2,
      length: 8, ...(key ? { [key]: Number(value) } : {}) })
    const { wrapper, prepare, control, click, button } = await show()
    await prepare()
    await click('传感器')
    await control('故障类型').setValue('range')
    await control('量程上限').setValue('10')
    await control('故障类型').setValue(effect)
    await control('故障通道').setValue(kind)
    if (effect === 'soiling') {
      expect(control('故障通道').get('option[value="radar"]').attributes('disabled')).toBeDefined()
    }
    if (effect === 'freeze') {
      expect((control('起始步').element as HTMLInputElement).value).toBe('2')
      await control('起始步').setValue('1')
    }
    expect(button('预览草稿').attributes('disabled')).toBeDefined()
    if (field) await control(field).setValue(value)
    await control('起始步').setValue('2')
    await control('持续步数').setValue('8')
    await click('预览草稿')
    expect(wrapper.text()).toContain('非传感器实测故障')
    expect(wrapper.text()).toContain(expected)
    await click('应用到新任务')
    expect(vi.mocked(api.createTestTask).mock.calls[0][0].executionConfig).toEqual(executionConfig)
    await click('创建绑定 Run')
    expect(wrapper.text()).toContain('已回读 Run')
    expect(api.getGatewayRun).toHaveBeenCalledOnce()
    expect(api.initializeGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('严格限制整组延迟、冻结起始步、畸变倍率和脏污适用通道', () => {
    const base = { schemaVersion: plan.schemaVersion, kind: 'lidar', startStep: 2, length: 2 }
    for (const changes of [
      ...[0, 41, 1.1, '1', null, NaN].map(delayMs => ({ effect: 'delay', delayMs })),
      ...[0.4999, 1, 1.51, '0.6', Infinity, NaN].map(rangeScale => ({ effect: 'distortion', rangeScale })),
      ...[-0.01, 1, '0', Infinity, NaN].map(transmission => ({ effect: 'soiling', transmission })),
      { effect: 'soiling', kind: 'radar', transmission: 0.3 }, { effect: 'freeze', startStep: 1 },
      { effect: 'freeze', maxRangeM: 10 }, { effect: 'delay', halfAngleDeg: 18 },
    ]) expect(() => readFault({ ...base, ...changes })).toThrow()
    expect(readFault({ ...base, effect: 'delay', delayMs: 1 }).effect).toBe('delay')
    expect(readFault({ ...base, effect: 'distortion', rangeScale: 1.5 }).effect).toBe('distortion')
    expect(readFault({ ...base, effect: 'soiling', transmission: 0.999 }).effect).toBe('soiling')
  })
  it('还原任务显示真实计划，隔离开关未开、注入配置或设备身份漂移阻断预检', async () => {
    const { parts, result, binding } = setupFault()
    const { wrapper, click } = await show('/?taskId=task-1')
    expect(wrapper.text()).toContain('量程衰减 · 第 7 步起')
    result.checks[1] = { name: 'simulation_snapshot', passed: false, detail: '仅允许在显式启用的隔离测试环境中执行' }
    await click('只读预检')
    expect(wrapper.text()).toContain('仅允许在显式启用')
    result.checks[1].passed = true
    parts.faults.value = { ...plan, startStep: 2 }
    await click('只读预检')
    expect(wrapper.text()).toContain('传感器故障计划、算法输入与原生传感器身份不一致')
    parts.faults.value = plan
    binding.gateway!.sensors = [{ ...sensor, generation: 3 }]
    await click('只读预检')
    expect(wrapper.text()).toContain('传感器故障计划、算法输入与原生传感器身份不一致')
    expect(api.createGatewayRun).not.toHaveBeenCalled()
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('写入后故障计划摘要变化，保留只读对账并禁止重发', async () => {
    const { run } = setupFault()
    const changed = structuredClone(run)
    changed.simulationSnapshot!.components.faults.sha256 = 'c'.repeat(64)
    vi.mocked(api.getGatewayRun).mockResolvedValueOnce(changed)
    const { wrapper, click } = await show('/?taskId=task-1')
    await click('只读预检')
    await click('创建绑定 Run')
    expect(wrapper.text()).toContain('Run 传感器故障计划或设备与预检结果不一致')
    await click('只读核对')
    expect(wrapper.text()).toContain('已回读 Run')
    expect(api.createGatewayRun).toHaveBeenCalledOnce()
    wrapper.unmount()
  })
  it('复检发现独立故障摘要变化，即使总摘要未更新也不发送创建请求', async () => {
    const { parts } = setupFault()
    const { wrapper, click } = await show('/?taskId=task-1')
    await click('只读预检')
    parts.faults.sha256 = 'd'.repeat(64)
    await click('创建绑定 Run')
    expect(wrapper.text()).toContain('预检后配置发生变化')
    expect(api.createGatewayRun).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('失灵和丢帧锁定单步，遮挡角度必填，取消后不继续携带故障', async () => {
    setupFault()
    const { wrapper, prepare, control, click, button } = await show()
    await prepare()
    await click('传感器')
    await control('故障类型').setValue('occlusion')
    await control('故障通道').setValue('radar')
    expect(button('预览草稿').attributes('disabled')).toBeDefined()
    await control('遮挡半角').setValue('30')
    await control('持续步数').setValue('10')
    await click('预览草稿')
    expect(wrapper.text()).toContain('前方 ±30°')
    await click('返回编辑')
    for (const effect of ['failure', 'drop']) {
      await control('故障类型').setValue(effect)
      expect(control('持续步数').attributes('disabled')).toBeDefined()
      expect((control('持续步数').element as HTMLInputElement).value).toBe('1')
      expect(wrapper.text()).toContain('全制动并锁停')
    }
    await click('取消')
    await control('配置传感器').trigger('click')
    expect((control('故障类型').element as HTMLSelectElement).value).toBe('')
    expect(api.createTestTask).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('严格拒绝单位或结构无效、未知故障、不适用参数与非法步数', () => {
    for (const changes of [{ effect: 'other' }, { effect: 'failure', length: 1 }, { kind: 'camera' },
      { maxRangeM: '3' }, { maxRangeM: NaN }, { maxRangeM: 1001 }, { maxRangeM: 0 },
      { startStep: 0 }, { startStep: 1.2 }, { length: 0 }, { startStep: 239, length: 2 }, { extra: 1 }]) {
      expect(() => readFault({ ...plan, ...changes })).toThrow()
    }
    const { maxRangeM: _, ...base } = plan
    expect(() => readFault({ ...base, effect: 'occlusion', halfAngleDeg: 181 })).toThrow()
    expect(() => readFault({ ...base, effect: 'drop' })).toThrow()
    expect(readFault({ ...base, effect: 'failure', startStep: 239, length: 1 }).length).toBe(1)
  })
})

describe('单功能入口只展示对应功能', () => {
  it('场景入口左侧场景演示、右侧只场景选择版本，无车辆算法等页签', async () => {
    const { wrapper, control, button } = await show()
    await control('配置场景').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="scene-demo"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('场景演示')
    expect(control('场景')).toBeTruthy()
    expect(control('已校验版本')).toBeTruthy()
    for (const title of ['车辆', '算法模型', '传感器', '环境', '动力学', '评价目标', '同场交通'])
      expect(wrapper.findAll('nav button').map(row => row.text())).not.toContain(title)
    expect(wrapper.find('[aria-label="任务名称"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="算法版本"]').exists()).toBe(false)
    await button('取消').trigger('click')
    await control('配置算法模型').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('算法模型：选被测算法注册版本')
    expect(wrapper.find('[aria-label="场景"]').exists()).toBe(false)
    for (const title of ['车辆', '场景', '传感器', '动力学'])
      expect(wrapper.findAll('nav button').map(row => row.text())).not.toContain(title)
    wrapper.unmount()
  })
  it('配置测试任务入口保留全页签，切换舞台与用途随之变化', async () => {
    const { wrapper, click } = await show()
    await click('配置测试任务')
    expect(wrapper.text()).toContain('场景：选测试场景与已校验版本')
    expect(wrapper.find('.stage-panel').attributes('data-tab')).toBe('scenarios')
    await click('算法模型')
    expect(wrapper.find('.stage-panel').attributes('data-tab')).toBe('algorithms')
    await click('评价目标')
    expect(wrapper.find('.stage-panel').attributes('data-tab')).toBe('evaluation-rules')
    await click('环境')
    expect(wrapper.find('.stage-panel').attributes('data-tab')).toBe('environments')
    await click('车辆')
    expect(wrapper.text()).toContain('车辆：选车型档案并核对几何')
    expect(wrapper.find('.stage-panel').exists()).toBe(false)
    wrapper.unmount()
  })
})
