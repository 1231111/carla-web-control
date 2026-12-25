import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { useCatalogue } from '../../../app/stores/catalogue'
import { fakeTestTask } from '../../../test-helpers'
import { useTasksStore } from '../../tasks/stores/tasks'
import BenchDeck from '../../dashboard/views/BenchDeck.vue'
import EvaluationView from '../../evaluation/views/EvaluationView.vue'
import FleetControl from './FleetControl.vue'
import { trafficTemplate } from '../../simulation/models/trafficPlan'
import { expandUnifiedDynamicsBinding } from '../models/fleet'
import { nativeDynamicsSettings, perVehicleDynamicsBinding } from '../../resource-library/nativeMass'
import { fakeManagedResource } from '../../../test-helpers'
import {
  checkConfig, checkPage, checkPreflight, checkReadiness, checkRun, cloudVersion, conditions, evaluationId, fleetStartBlocker, policyVersion, vehicles,
  type FleetConfig, type FleetFrame, type FleetReplay, type FleetRun, type FleetSnapshot, type Readiness,
} from '../models/fleet'

const digest = 'a'.repeat(64)
const ready: Readiness = { ready: true, reason: '', mode: 'isolated', cloudVersion, policyVersion, worldId: '123',
  gatewayId: 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', scenarioVersionId: 'fleet-map-' + digest,
  map: { nativeName: 'Town', opendriveSha256: digest } }
const config: FleetConfig = { mode: 'multi-vut', executionTarget: 'carla-gateway', cloudControl: {
  cloudVersion, policyVersion, steps: 12,
  blueprints: ['vehicle.tesla.model3', 'vehicle.nissan.patrol', 'vehicle.tesla.model3', 'vehicle.tesla.model3'],
}, bsm: { kind: 'positionY', value: 89.75, step: 3, vutId: 'V2' },
  dynamicsBinding: perVehicleDynamicsBinding([
    { vutId: 'V1', resourceVersion: { type: 'vehicle', id: 'dyn-tesla', version: 2 } },
    { vutId: 'V2', resourceVersion: { type: 'vehicle', id: 'dyn-patrol', version: 1 } },
    { vutId: 'V3', resourceVersion: { type: 'vehicle', id: 'dyn-tesla', version: 2 } },
    { vutId: 'V4', resourceVersion: { type: 'vehicle', id: 'dyn-tesla', version: 2 } },
  ]) }
const selection = { name: '四车回读', projectId: 'project', scenarioVersionId: ready.scenarioVersionId, executionConfig: config }
const task = fakeTestTask({ ...selection, algorithmVersionId: null, evaluationConfig: { id: evaluationId } })
const snapshot: FleetSnapshot = { schemaVersion: 'aw-hil.fleet-snapshot/1', mode: 'multi-vut', taskId: task.id,
  projectId: 'project', scenarioVersionId: ready.scenarioVersionId, worldId: ready.worldId, gatewayId: ready.gatewayId, map: ready.map,
  executionConfig: config, evaluation: { id: evaluationId }, productionAccepted: false, sha256: digest,
  capabilityRegistry: { version: 'test', sha256: digest, capabilities: [], modes: [
    { id: 'multi-vut', status: 'partial', reason: '必须预检' },
  ], productionAccepted: false } }
const preflight = { ready: true, reason: '', binding: { simulationSnapshot: snapshot } }
const created: FleetRun = { id: 'run', runId: 'run', taskId: task.id, state: 'CREATED', reason: '',
  simulationSnapshot: snapshot, completedSteps: 0, report: null }
const running: FleetRun = { ...created, state: 'RUNNING' }
const stopped: FleetRun = { ...created, state: 'STOPPED', completedSteps: 12, report: {
  steps: 12, commands: 48, acknowledged: 48, alerts: 1, complete: true, productionAccepted: false,
  restored: true, injectionChanged: true, anomalyDetected: true, recovered: true, framesSha256: 'b'.repeat(64),
  vehicles: vehicles.map((vutId, i) => ({ vutId, actorId: i + 17, distanceM: 1, speedRmseMps: 0.5 })),
} }
function frame(step: number): FleetFrame {
  const inputFrame = 50 + step
  const degraded = step === 3
  const rows: FleetFrame['vehicles'] = vehicles.map((vutId, i) => {
    const id = ['run', inputFrame, vutId].join('.')
    const speedMps = degraded ? 0 : 2
    return { vutId, actorId: i + 17, x: i, y: 2, speedMps, speedErrorMps: 0, acknowledged: true,
      command: { id, commandId: id, frame: inputFrame, vutId, priority: i + 1, targetSpeedMps: speedMps,
        action: degraded ? 'stop' : 'proceed', reason: degraded ? 'group_degraded' : 'clear', followingDistanceM: 10, routeOffsetM: 0 },
      control: { throttle: 0, brake: degraded ? 1 : 0, steer: 0 },
      bsm: { frame: inputFrame, seq: step, vutId, timestampMs: (step - 1) * 50, x: i, y: 2, speedMps, yawDeg: 0 } }
  })
  return { step, frame: inputFrame + 1, inputFrame, simulationTime: step * .05, status: degraded ? 'degraded' : 'normal',
    alerts: degraded ? ['V2.position'] : [], vehicles: rows, injection: degraded ? {
      ...config.bsm!, before: rows[1].bsm, after: { ...rows[1].bsm, y: 89.75 },
    } : null }
}
function replay(): FleetReplay {
  return { frames: Array.from({ length: 12 }, (_, i) => frame(i + 1)), total: 12, simulationSnapshot: snapshot,
    report: structuredClone(stopped.report) }
}
const wrappers: VueWrapper[] = []
const pinia = () => {
  const store = createPinia()
  setActivePinia(store)
  useCatalogue().projects.items = [{ id: 'project', name: '四车', detail: 'test' }]
  return store
}
const router = async (path: string) => {
  const result = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }] })
  await result.push(path)
  return result
}
beforeEach(() => {
  vi.spyOn(api, 'fleetReadiness').mockResolvedValue(ready)
  vi.spyOn(api, 'fleetPreflight').mockResolvedValue(preflight)
  vi.spyOn(api, 'fleetRuns').mockResolvedValue({ runs: [created] })
  vi.spyOn(api, 'fleetRun').mockResolvedValue(created)
  vi.spyOn(api, 'fleetAction').mockResolvedValue(running)
  vi.spyOn(api, 'fleetReplay').mockResolvedValue(replay())
  vi.spyOn(api, 'createFleetRun').mockResolvedValue(created)
  vi.spyOn(api, 'getTestTask').mockResolvedValue(task)
  vi.spyOn(api, 'createTestTask').mockResolvedValue(task)
  vi.spyOn(api, 'listTestTasks').mockResolvedValue({ testTasks: [task] })
  vi.spyOn(api, 'capabilityRegistry').mockResolvedValue(snapshot.capabilityRegistry)
  vi.spyOn(api, 'listResources').mockResolvedValue({ resources: [
    fakeManagedResource({ id: 'dyn-tesla', name: '纯电动力学', version: 2,
      config: nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, '用户填写 · 合成') as unknown as Record<string, unknown> }),
    fakeManagedResource({ id: 'dyn-patrol', name: '越野动力学', version: 1,
      config: nativeDynamicsSettings('nissan-patrol', { massKg: 2400 }, '用户填写 · 合成') as unknown as Record<string, unknown> }),
  ] })
})
afterEach(() => {
  wrappers.splice(0).forEach(w => w.unmount())
  vi.restoreAllMocks()
  vi.useRealTimers()
})
async function deck(path = '/?mode=multi-vut') {
  const w = mount(BenchDeck, { props: { vehicle: '', map: '', model: '' },
    global: { plugins: [pinia(), await router(path)], stubs: { ElDialog: { props: ['modelValue'],
      template: '<div v-if="modelValue"><slot/><slot name="footer"/></div>' } } } })
  wrappers.push(w)
  await flushPromises()
  function field(name: string) { return w.get('[aria-label="' + name + '"]') }
  async function click(label: string) {
    await w.findAll('button').find(b => b.text() === label)!.trigger('click')
    await flushPromises()
  }
  return { w, field, click }
}
async function bindPerVehicle(field: (name: string) => any) {
  await field('每车动力学档案').setValue(true)
  await field('V1 动力学档案').setValue('dyn-tesla@2')
  await field('V2 动力学档案').setValue('dyn-patrol@1')
  await field('V3 动力学档案').setValue('dyn-tesla@2')
  await field('V4 动力学档案').setValue('dyn-tesla@2')
}
async function panel() {
  const w = mount(FleetControl, { props: { runId: 'run' }, global: { plugins: [ElementPlus, await router('/cloud-control')] } })
  wrappers.push(w)
  await flushPromises()
  return w
}
describe('B1140 工作台任务和四车运行回执', () => {
  it('隔离云控断开时仍可从四车模式只读预览共用交通模板', async () => {
    vi.mocked(api.fleetReadiness).mockRejectedValueOnce(new Error('服务不可达'))
    const { w, field, click } = await deck()
    await field('同场交通模板').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('以 V1 为基准')
    expect(field('启用同场交通').attributes('disabled')).toBeDefined()
    await click('行人横穿')
    expect(w.text()).toContain('walker.pedestrian.0015')
    expect(api.createTestTask).not.toHaveBeenCalled()
  })
  it('同场交通按独立字段随 BSM 一起保存，四辆 VUT 保持不变，拒绝交通版本漂移', async () => {
    const trafficPlan = trafficTemplate('crossing')
    const executionConfig = { ...config, trafficPlan }
    const saved = { ...task, executionConfig }
    vi.mocked(api.createTestTask).mockResolvedValue(saved)
    vi.mocked(api.getTestTask).mockResolvedValue(saved)
    const { w, field, click } = await deck()
    await field('同场交通模板').trigger('click')
    await flushPromises()
    await click('行人横穿')
    await field('启用同场交通').setValue(true)
    await field('任务名称').setValue(selection.name)
    await field('所属项目').setValue('project')
    await field('闭环步数').setValue('12')
    await field('V2 车型').setValue('vehicle.nissan.patrol')
    await bindPerVehicle(field)
    await field('BSM 测试工况').setValue('positionY')
    await field('目标车辆').setValue('V2')
    await field('注入值').setValue('89.75')
    await click('预览草稿')
    expect(w.get('[data-testid=traffic-evidence]').text()).toContain('尚无执行回执')
    await click('应用到新任务')
    expect(api.createTestTask).toHaveBeenCalledWith({ ...selection, executionConfig }, expect.any(AbortSignal))
    expect(w.text()).toContain('预检快照与任务')
    expect(api.createFleetRun).not.toHaveBeenCalled()
    const changed = { ...snapshot, executionConfig }
    vi.mocked(api.fleetPreflight).mockResolvedValue({ ...preflight, binding: { simulationSnapshot: changed } })
    vi.mocked(api.createFleetRun).mockResolvedValue({ ...created, simulationSnapshot: changed })
    vi.mocked(api.fleetRun).mockResolvedValue({ ...created, simulationSnapshot: changed })
    await click('只读预检')
    await click('创建绑定 Run')
    expect(w.text()).toContain('已回读 Run 记录确认')
    expect(api.fleetAction).not.toHaveBeenCalled()
    expect(() => checkConfig({ ...config, trafficPlan: null })).toThrow()
    expect(() => checkConfig({ ...executionConfig, resourceVersions: [] })).toThrow()
    expect(() => checkConfig({ ...executionConfig, mode: 'single-ai' })).toThrow()
    const bad = replay()
    bad.frames[0].trafficFrame = { frame: 52, step: 1, actors: [] }
    expect(() => checkPage(bad, stopped, 0, 12)).toThrow('同场交通')
  })
  it('云控自检失败时禁止创建任务', async () => {
    vi.mocked(api.fleetReadiness).mockResolvedValue({ ready: false, reason: '独占世界不可用' })
    const { w, field } = await deck()
    await field('配置云控').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('独占世界不可用')
    expect(w.find('[aria-label="闭环步数"]').exists()).toBe(false)
    expect(api.createTestTask).not.toHaveBeenCalled()
  })
  it('无默认注入，保存后自动只读预检并重新校验快照才创建 Run，未隐式启动', async () => {
    const { w, field, click } = await deck()
    await field('配置云控').trigger('click')
    await flushPromises()
    expect((field('BSM 测试工况').element as HTMLSelectElement).value).toBe('')
    await field('任务名称').setValue(selection.name)
    await field('所属项目').setValue('project')
    await field('闭环步数').setValue('12')
    await field('V2 车型').setValue('vehicle.nissan.patrol')
    await bindPerVehicle(field)
    await field('BSM 测试工况').setValue('positionY')
    await field('目标车辆').setValue('V2')
    await field('注入值').setValue('89.75')
    await click('预览草稿')
    expect(w.text()).toContain('伪造 Y 坐标')
    expect(api.createTestTask).not.toHaveBeenCalled()
    await click('应用到新任务')
    expect(api.createTestTask).toHaveBeenCalledWith(selection, expect.any(AbortSignal))
    expect(api.getTestTask).toHaveBeenCalledTimes(2)
    expect(api.createFleetRun).not.toHaveBeenCalled()
    await click('创建绑定 Run')
    expect(api.fleetPreflight).toHaveBeenCalledTimes(2)
    expect(api.createFleetRun).toHaveBeenCalledWith(task.id, digest, expect.any(AbortSignal))
    expect(api.fleetRun).toHaveBeenCalledOnce()
    expect(api.fleetAction).not.toHaveBeenCalled()
    expect(w.text()).toContain('已回读 Run 记录确认')
  })
  it('从任务还原后拒绝快照漂移', async () => {
    const { w, click } = await deck('/?mode=multi-vut&taskId=' + task.id)
    await click('只读预检')
    vi.mocked(api.fleetPreflight).mockResolvedValueOnce({ ...preflight, binding: { simulationSnapshot: { ...snapshot, sha256: 'b'.repeat(64) } } })
    await click('创建绑定 Run')
    expect(w.text()).toContain('四车预检快照已变化')
    expect(api.createFleetRun).not.toHaveBeenCalled()
  })
  it('创建响应中断后仅按任务查找唯一的原 Run', async () => {
    vi.mocked(api.createFleetRun).mockRejectedValueOnce(new Error('超时'))
    const { w, click } = await deck('/?mode=multi-vut&taskId=' + task.id)
    await click('只读预检')
    await click('创建绑定 Run')
    expect(w.text()).toContain('禁止重复提交')
    await click('只读核对')
    expect(api.createFleetRun).toHaveBeenCalledOnce()
    expect(api.fleetRuns).toHaveBeenCalledOnce()
    expect(w.text()).toContain('已回读 Run 记录确认')
  })
  it('云控启动后读取原 Run，只有终态加载回放和报告', async () => {
    vi.mocked(api.fleetRun).mockResolvedValueOnce(created).mockResolvedValueOnce(stopped)
    const w = await panel()
    expect(api.fleetAction).not.toHaveBeenCalled()
    expect(api.fleetReplay).not.toHaveBeenCalled()
    await w.get('[data-testid="fleet-start"]').trigger('click')
    await flushPromises()
    expect(api.fleetAction).toHaveBeenCalledWith('run', 'start', expect.any(AbortSignal))
    expect(w.text()).toContain('归档记录完整')
    expect(w.text()).toContain('速度 RMSE 0.500 m/s')
    expect(w.findAll('tbody tr')).toHaveLength(4)
    await w.get('[aria-label="回放执行步"]').setValue('2')
    expect(w.text()).toContain('V2.position')
    expect(w.text()).toContain('合成注入回执')
    expect(w.text()).toContain('Y 89.75 m')
    expect(w.text()).toContain('run.53.V2')
  })
  it('停止未知仅查询，不重复请求停止', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const unknown = { ...running, state: 'UNKNOWN' as const, stopRequested: true }
    vi.mocked(api.fleetRun).mockResolvedValueOnce(running).mockResolvedValueOnce(unknown).mockResolvedValue(stopped)
    vi.mocked(api.fleetAction).mockResolvedValue(unknown)
    const w = await panel()
    await w.get('[data-testid="fleet-stop"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('执行结果未知')
    expect(w.get('[data-testid="fleet-stop"]').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(760)
    await flushPromises()
    expect(api.fleetAction).toHaveBeenCalledOnce()
    expect(w.text()).toContain('世界恢复已确认')
  })
  it('测评深链只读已选 Run，允许在线服务关闭后核对报告', async () => {
    vi.mocked(api.fleetRun).mockResolvedValueOnce(stopped)
    const w = mount(EvaluationView, { props: { reportMode: true }, global: {
      plugins: [pinia(), ElementPlus, await router('/reports?mode=multi-vut&runId=run')] } })
    wrappers.push(w)
    await flushPromises()
    expect(api.fleetReadiness).not.toHaveBeenCalled()
    expect(api.fleetReplay).toHaveBeenCalledWith('run', 0, 25, expect.any(AbortSignal))
    expect(w.text()).toContain('指令 48')
    expect(w.text()).toContain('后续恢复正常调度')
    expect(w.find('[data-testid="fleet-start"]').exists()).toBe(false)
  })
  it('任务管理预检切换使用四车快照契约', async () => {
    pinia()
    const store = useTasksStore()
    store.tasks = [task]
    store.selectTask(task.id)
    await store.preflightSelectedTask()
    expect(store.fleetSnapshot?.sha256).toBe(digest)
    store.selectTask(null)
    expect(store.fleetSnapshot).toBeUndefined()
  })
  it('拒绝示例世界、非法步数、非整数时间、越界注入和被偷换的任务', () => {
    expect(() => checkReadiness({ ...ready, mode: 'production' } as unknown as Readiness)).toThrow()
    expect(() => checkPreflight(preflight, { ...task, id: 'other' })).toThrow()
    expect(() => checkConfig({ ...config, cloudControl: { ...config.cloudControl, steps: 11 } })).toThrow()
    for (const invalid of [{ kind: 'timestamp', value: 10.1 }, { kind: 'delay', value: 0 },
      { kind: 'speed', value: 1001 }, { step: 10 }, { vutId: 'V5' }]) {
      expect(() => checkConfig({ ...config, bsm: { ...config.bsm, ...invalid } })).toThrow()
    }
    for (const kind of Object.keys(conditions)) {
      expect(() => checkConfig({ ...config, bsm: { ...config.bsm, kind, value: kind === 'delay' ? 1 : 0 } })).not.toThrow()
    }
  })
  it('拒绝回放中的跨车命令、缺失确认、错误误差、附加注入及篡改摘要', () => {
    for (const alter of [
      (f: FleetFrame) => { f.vehicles[0].command.vutId = 'V2' },
      (f: FleetFrame) => { f.vehicles[0].acknowledged = false },
      (f: FleetFrame) => { f.vehicles[0].speedErrorMps = 0.1 },
      (f: FleetFrame) => { f.vehicles[0].actorId = 18 },
      (f: FleetFrame) => { f.injection = frame(3).injection },
      (f: FleetFrame) => { f.frame += 1 },
    ]) {
      const bad = replay()
      alter(bad.frames[0])
      expect(() => checkPage(bad, stopped, 0, 25)).toThrow()
    }
    expect(() => checkRun({ ...stopped, report: { ...stopped.report!, acknowledged: 47 } })).toThrow()
    expect(() => checkRun({ ...stopped, runId: 'other' })).toThrow()
    const other = replay()
    other.report!.vehicles[0].speedRmseMps = 42
    expect(() => checkPage(other, stopped, 0, 25)).toThrow()
  })
})

describe('云控阻塞状态给下一步', () => {
  const base = { busy: false, uncertain: false, error: '', run: created, world: ready }
  it('就绪且世界一致时可启动，阻塞时逐项说明原因与下一步', () => {
    expect(fleetStartBlocker(base)).toBeNull()
    expect(fleetStartBlocker({ ...base, world: { ready: false, reason: '空世界未启动' } }))
      .toContain('刷新服务与记录')
    expect(fleetStartBlocker({ ...base, world: { ...ready, worldId: '999' } }))
      .toContain('重新配置四车任务并预检')
    expect(fleetStartBlocker({ ...base, run: stopped })).toContain('不能再次启动')
    expect(fleetStartBlocker({ ...base, uncertain: true })).toContain('只读对账')
    expect(fleetStartBlocker({ ...base, run: undefined })).toContain('配置四车任务')
  })
  it('隔离服务不可达时页面显示阻塞下一步且启动禁用', async () => {
    vi.mocked(api.fleetReadiness).mockRejectedValueOnce(new Error('服务不可达'))
    const w = await panel()
    expect(w.get('[data-testid="fleet-blocked-next"]').text()).toContain('启动隔离云控服务与空世界')
    expect(w.get('[data-testid="fleet-start-blocker"]').text()).toContain('隔离云控服务未就绪')
    expect(w.get('[data-testid="fleet-start"]').attributes('disabled')).toBeDefined()
  })
  it('无 Run 时空状态指向配置四车任务，Run 可按 ID 搜索', async () => {
    vi.mocked(api.fleetRuns).mockResolvedValueOnce({ runs: [] })
    const w = mount(FleetControl, { global: { plugins: [ElementPlus, await router('/cloud-control')] } })
    wrappers.push(w)
    await flushPromises()
    expect(w.get('[data-testid="fleet-no-runs"]').text()).toContain('配置四车任务')
    const w2 = await panel()
    await w2.get('[data-testid="fleet-run-search"]').setValue('不存在')
    expect(w2.text()).toContain('没有匹配的 Run')
  })
})
