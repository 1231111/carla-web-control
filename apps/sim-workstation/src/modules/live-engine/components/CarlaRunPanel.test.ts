import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../api/index'
import { fetchEngineGateway } from '../services/engineGateway'
import CarlaRunPanel from './CarlaRunPanel.vue'
import CarlaReplayViewer from './CarlaReplayViewer.vue'
import { nativeDynamicsSettings } from '../../resource-library/nativeMass'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: { getReplay: vi.fn(), nativeCapture: vi.fn(), createGatewayRun: vi.fn(), initializeGatewayRun: vi.fn(),
  reconcileGatewayRun: vi.fn(), advanceGatewayRun: vi.fn(), releaseGatewayRun: vi.fn(), gatewayRunAction: vi.fn(),
  runBaselineLoop: vi.fn(), runSensorAlgorithmLoop: vi.fn(), getGatewayRun: vi.fn(), getGatewayEngineStatus: vi.fn(),
  listRunAlgorithms: vi.fn(), registerCarlaPidBaseline: vi.fn(), listResources: vi.fn() } }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
vi.mock('../services/engineGateway', async original => ({ ...await original<any>(), fetchEngineGateway: vi.fn() }))
const source = { worldId: '13359419336507122940', egoId: 34, cameraId: 42 }
const observation = () => ({ status: 'available', checkedAt: 100, roundTripMs: 2, executionReady: false,
  session: { schemaVersion: '1.0', gatewayId: 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', engine: 'carla', connected: true,
    observedAt: 100, source, clock: { frame: 100, simulationTime: 5, ageMs: 10 }, sensors: [],
    detector: { model: null, modelId: null, inputWidth: null, inputHeight: null, confidenceThreshold: null, inferenceMs: null, measuredHz: null },
    capabilities: { observe: true, runLifecycle: true, synchronousStep: true, pause: true, rawRecording: false, algorithmExecution: false }, limitations: [] } })
const props = () => ({ status: null, statusReceivedAtMs: 0, sensorFeed: { session: { world_id: source.worldId, ego_id: 34, camera_id: 42, active: true },
  engineHealth: { connected: true, world_id: source.worldId }, engineHealthReceivedAtMs: performance.now() } })
const algorithm = () => ({ id: 'pid', name: 'CARLA PID基准', version: 1, params: { runtime: 'carla-pid-baseline/v1' } })
const record = (state = 'CREATED', leased = false) => ({ id: 'record', runId: state === 'RUNNING' ? 'run' : null, executionTarget: 'carla-gateway', state,
  stateReason: 'actual confirmation', executionBinding: { algorithm: { snapshot: { params: { runtime: 'carla-pid-baseline/v1' } } } },
  gatewayExecution: { lease: leased ? { leaseId: 'lease', phase: state } : null, pending: null, clock: { frame: 123, simulationTime: 50.75 } } })
const finishedBatch = () => ({ ...record('STOPPED', true), runId: 'run',
  executionBinding: { algorithm: { snapshot: { params: { runtime: 'carla-sensor-rest/v1' } } } },
  lastSensorAlgorithmDecision: { state: 'applied', inputFrame: 122, outputFrame: 123 },
  algorithmLoop: { state: 'stopped', completedSteps: 20, maxSteps: 20, stepP95Ms: 40,
    stepWallMs: [...Array(19).fill(40), 50], totalWallMs: 1000, checkpointFailures: 0, lastError: null } })
const realtimeBatch = () => {
  const batch = finishedBatch()
  return { ...batch, algorithmLoop: { ...batch.algorithmLoop, archiveMode: 'realtime-wal',
    walStepWallMs: batch.algorithmLoop.stepWallMs, stepWallMs: [],
    wal: { accepted: 28, synced: 28, pending: 0, peakPending: 7, capacity: 32, syncBatches: 4, failed: false, published: true } } }
}
const stubs = {
  AwPanel: { template: '<section><slot /></section>' },
  AwButton: { props: ['disabled', 'loading'], template: '<button :disabled="disabled || loading"><slot /></button>' },
  AwInput: { props: ['modelValue'], emits: ['update:modelValue'], template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />' },
  AwSelect: { props: ['modelValue', 'options', 'disabled'], emits: ['update:modelValue'], template: '<select :value="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', $event.target.value)"><option value="">选择</option><option v-for="o in options" :value="o.value">{{o.label}}</option></select>' },
}
const wrappers: ReturnType<typeof mount>[] = []
async function setup(current: any = null) {
  vi.mocked(api.getGatewayEngineStatus).mockResolvedValue({ runRecord: current } as any)
  const wrapper = mount(CarlaRunPanel, { props: props(), global: { stubs } }); wrappers.push(wrapper)
  await flushPromises(); return wrapper
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(fetchEngineGateway).mockResolvedValue(observation() as any)
  vi.mocked(api.listRunAlgorithms).mockResolvedValue({ algorithms: [algorithm()] } as any)
  vi.mocked(api.listResources).mockResolvedValue({ resources: [{ id: 'dyn-1', type: 'vehicle',
    name: '动力学档案', version: 2, history: [],
    config: nativeDynamicsSettings('tesla-model3', { massKg: 1900 }, '用户填写 · 合成') }] } as any)
  vi.mocked(api.nativeCapture).mockResolvedValue({ id: 'scene', name: 'captured', currentVersionId: 'v1', snapshot: { schemaVersion: 'carla-native-bind-existing/1.0' } } as any)
})
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); vi.useRealTimers() })

describe('统一CARLA Run真实确认工作流', () => {
  it('专项制动只显示对账、停止和释放，通用算法菜单排除专用控制器', async () => {
    const params = { runtime: 'carla-emergency-stop/v1' }
    const active = { ...record('RUNNING', true), executionBinding: { algorithm: { snapshot: { params } } } }
    const panel = await setup(active)
    expect(panel.get('[data-testid=run-dedicated-brake] a').attributes('href')).toBe('/#brake-trial')
    for (const key of ['capture', 'create', 'initialize', 'start', 'pause', 'resume', 'step', 'advance', 'baseline-loop']) {
      expect(panel.find(`[data-testid=run-${key}]`).exists()).toBe(false)
    }
    expect(panel.get('[data-testid=run-stop]').attributes('disabled')).toBeUndefined()
    expect(panel.get('[data-testid=run-reconcile]').attributes('disabled')).toBeUndefined()
    expect(panel.get('[data-testid=run-release]').attributes('disabled')).toBeDefined()
    vi.mocked(api.listRunAlgorithms).mockResolvedValue({ algorithms: [algorithm(), { ...algorithm(), id: 'dedicated', params }] } as any)
    const fresh = await setup()
    expect(fresh.find('[value="dedicated@v1"]').exists()).toBe(false)
    expect(fresh.find('[value="pid@v1"]').exists()).toBe(true)
  })
  it('接管期间阻断初始化和常规推进，停止和只读对账仍可用', async () => {
    const panel = await setup(record('RUNNING', true))
    await panel.setProps({ locked: true })
    for (const key of ['pause', 'advance', 'baseline-loop']) {
      expect(panel.get(`[data-testid=run-${key}]`).attributes('disabled')).toBeDefined()
    }
    expect(panel.get('[data-testid=run-stop]').attributes('disabled')).toBeUndefined()
    expect(panel.get('[data-testid=run-reconcile]').attributes('disabled')).toBeUndefined()
    expect(api.gatewayRunAction).not.toHaveBeenCalled()
  })
  const faultPlan = { schemaVersion: 'aw-hil.sensor-fault/1', kind: 'lidar', effect: 'freeze', startStep: 2, length: 1 }
  const coverage = { plan: faultPlan, planSha256: '1'.repeat(64), evidenceSha256: '2'.repeat(64),
    status: 'verified', scheduledSteps: 1, reachedSteps: 1, observedSteps: 1, missingSteps: 0, changedSteps: 1,
    unchangedSteps: 0, interceptedSteps: 0, deliveredSteps: 1, safeStopSteps: 0 }
  const native = { frame: 122, sensorId: 34, bytes: 256, sha256: 'a'.repeat(64) }
  const receipt = { step: 2, kind: 'lidar', effect: 'freeze', planSha256: coverage.planSha256, original: native,
    source: { ...native, frame: 121, sha256: 'b'.repeat(64) }, injected: { ...native, sha256: 'b'.repeat(64) } }
  it('区分已配置、实际冻结来源和停止后汇总，不接受冲突的回执', async () => {
    const before = await setup({ ...record('RUNNING', true),
      simulationSnapshot: { components: { faults: { value: faultPlan, sha256: coverage.planSha256 } } } })
    expect(before.text()).toContain('完整覆盖情况待停止后核验')
    expect(before.text()).not.toContain('注入执行已核验')
    const batch = finishedBatch()
    const confirmed = { ...batch, sensorFaultCoverage: coverage,
      lastSensorAlgorithmDecision: { ...batch.lastSensorAlgorithmDecision, fault: receipt } }
    const panel = await setup(confirmed)
    const evidence = panel.get('[data-testid="sensor-fault-evidence"]').text()
    expect(evidence).toContain('冻结测量来源帧 121')
    expect(evidence).toContain('输入帧 122')
    expect(evidence).toContain('注入执行已核验')
    expect(evidence).toContain(receipt.source.sha256)
    const stale = await setup({ ...confirmed, sensorFaultCoverage: { ...coverage, missingSteps: 1 } })
    expect(stale.text()).toContain('统计不一致')
    expect(stale.text()).not.toContain('注入执行已核验')
  })
  it('回放延迟交付时单独展示实测时间和原始样本字节数', async () => {
    const schemaVersion = 'aw-hil.carla-run-frame/1'
    const plan = { ...faultPlan, effect: 'delay', delayMs: 5 }
    const fault = { ...receipt, effect: 'delay', actualDelayMs: 5.125, injected: native, source: undefined }
    vi.mocked(api.getReplay).mockResolvedValueOnce({
      runId: 'run', fromFrame: 0, totalFrames: 1,
      recording: { schemaVersion, source: 'carla-gateway', sensorFaultCoverage: { ...coverage, plan } },
      frames: [{ frameId: 123, recordedFrame: { schemaVersion, frame: 123, simulationTime: 50.75, ego: { actorId: 34 } },
        algorithmStep: { observation: { frame: 122, sensorAlgorithm: { state: 'applied', fault } } } }],
    } as any)
    const w = mount(CarlaReplayViewer, { props: { runId: 'run' }, global: { stubs } })
    wrappers.push(w)
    await flushPromises()
    const text = w.get('[data-testid="sensor-fault-evidence"]').text()
    expect(text).toContain('交付延迟生效 1')
    expect(text).toContain('实际延后 5.125 ms')
    expect(text).toContain('256 B → 256 B')
    expect(text).not.toContain('输入改变')
  })
  const bodyVelocityAngle = { frame: 123, simulationTime: 50.75, status: 'forward', angleDeg: -1.25,
    longitudinalMps: 10, lateralMps: -.2182, minimumAbsLongitudinalMps: 1, referencePoint: 'carla-actor-origin-estimate',
    centerOfMassSideslipDeg: null, centerOfMassMissingReason: 'actor-velocity-reference-unverified' }
  it('展示同一确认帧的车体夹角，时间不一致时不复用观测值', async () => {
    const w = await setup({ ...record('RUNNING', true), bodyVelocityAngle })
    const text = w.get('[data-testid="body-velocity-angle"]').text()
    expect(text).toContain('-1.250°')
    expect(text).toContain('10.000 / 横向 -0.218 m/s')
    expect(text).toContain('质心侧偏角缺测')
    const stale = await setup({ ...record('PAUSED', true), bodyVelocityAngle: { ...bodyVelocityAngle, simulationTime: 49 } })
    expect(stale.text()).toContain('帧或来源未核实')
    expect(stale.text()).not.toContain('-1.250°')
  })
  it('按页展示原生帧派生夹角，静止时无角度，逆向单独标记', async () => {
    const page = (index: number, status: string, angleDeg: number | null) => {
      const schemaVersion = 'aw-hil.carla-run-frame/1'
      const clock = { frame: 123 + index, simulationTime: 50.75 + index * .05 }
      return { runId: 'run', fromFrame: index, totalFrames: 2, recording: { schemaVersion, source: 'carla-gateway' },
        frames: [{ frameId: clock.frame, recordedFrame: { schemaVersion, ...clock, ego: { actorId: 34 } } }],
        bodyVelocityAngles: [{ ...bodyVelocityAngle, ...clock, status, angleDeg, longitudinalMps: index ? -10 : 0,
          lateralMps: 0 }] }
    }
    vi.mocked(api.getReplay).mockResolvedValueOnce(page(0, 'stationary', null) as any)
      .mockResolvedValueOnce(page(1, 'reverse', 180) as any)
    const w = mount(CarlaReplayViewer, { props: { runId: 'run' }, global: { stubs } })
    wrappers.push(w)
    await flushPromises()
    expect(w.text()).toContain('静止，夹角无定义')
    await w.findAll('button').find(b => b.text() === '下一帧')!.trigger('click')
    await flushPromises()
    expect(w.text()).toContain('逆向 · 180.000°')
    expect(w.text()).toContain('质心侧偏角缺测')
    expect(w.text()).not.toContain('静止，夹角无定义')
  })
  it('绑定历史制动版本和已导入同源场景，换源时禁止选入', async () => {
    const w = await setup()
    const identity = {gatewayId: observation().session.gatewayId, source, sensors: []}
    const imported = { id: 'imported', name: '导入版本', currentVersionId: 'import-v1',
      snapshot: {schemaVersion: 'carla-native-bind-existing/1.0', identity} }
    await w.setProps({configuredAlgorithm: {...algorithm(),version: 2,history: [{...algorithm(), contract: {}, environment: {}}]},
      importedScene: imported} as any)
    const pick = w.findAll('button').find(item => item.text() === '使用导入的原生版本')!
    expect(w.get('select').element.value).toBe('pid@v2')
    await pick.trigger('click')
    await w.get('select').setValue('pid@v1')
    expect(w.get('[data-testid="run-create"]').attributes('disabled')).toBeDefined()
    await w.get('[aria-label="动力学档案（直创 Run 必须绑定）"]').setValue('dyn-1@2')
    vi.mocked(api.createGatewayRun).mockResolvedValue(record() as any)
    await w.get('[data-testid="run-create"]').trigger('click')
    expect(api.createGatewayRun).toHaveBeenCalledWith(expect.objectContaining({
      scenarioId: 'imported', versionId: 'import-v1', algorithmVersionId: 'pid@v1'}), expect.any(AbortSignal))
    await w.setProps({importedScene: {...imported, snapshot:{...imported.snapshot, identity:{...identity, source:{...source,egoId:35}}}}} as any)
    expect(pick.attributes('disabled')).toBeDefined()
  })
  it('挂载仅观察；捕获和算法显式选择后才能创建真实目标Run', async () => {
    const w = await setup()
    expect(api.createGatewayRun).not.toHaveBeenCalled(); expect(api.nativeCapture).not.toHaveBeenCalled()
    expect(w.get('[data-testid="run-create"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="run-capture"]').trigger('click'); await flushPromises()
    expect(api.nativeCapture).toHaveBeenCalledWith(expect.objectContaining({ expectedGateway: { gatewayId: observation().session.gatewayId, source, sensors: [] } }), expect.any(AbortSignal))
    await w.get('select').setValue('pid@v1')
    expect(w.get('[data-testid="run-create"]').attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('未绑定动力学档案')
    await w.get('[aria-label="动力学档案（直创 Run 必须绑定）"]').setValue('dyn-1@2')
    vi.mocked(api.createGatewayRun).mockResolvedValue(record() as any)
    await w.get('[data-testid="run-create"]').trigger('click'); await flushPromises()
    expect(api.createGatewayRun).toHaveBeenCalledWith(expect.objectContaining({ scenarioId: 'scene', versionId: 'v1', algorithmVersionId: 'pid@v1',
      resourceVersions: [{ type: 'vehicle', id: 'dyn-1', version: 2 }] }), expect.any(AbortSignal))
    expect(w.get('[data-testid="run-initialize"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-start"]').attributes('disabled')).toBeDefined()
  })
  it('初始化/开始/暂停/单步只接受后台状态和真实时钟，不在浏览器tick', async () => {
    const w = await setup(record())
    vi.mocked(api.initializeGatewayRun).mockResolvedValue(record('READY', true) as any)
    await w.get('[data-testid="run-initialize"]').trigger('click'); await flushPromises()
    const emitted = w.emitted('ownership') ?? []
    expect(emitted[emitted.length - 1]).toEqual([true])
    vi.mocked(api.gatewayRunAction).mockResolvedValueOnce(record('RUNNING', true) as any).mockResolvedValueOnce(record('PAUSED', true) as any).mockResolvedValueOnce(record('PAUSED', true) as any)
    await w.get('[data-testid="run-start"]').trigger('click'); await flushPromises()
    expect(api.gatewayRunAction).toHaveBeenLastCalledWith('start', expect.any(AbortSignal))
    await w.get('[data-testid="run-pause"]').trigger('click'); await flushPromises()
    await w.get('[data-testid="run-step"]').trigger('click'); await flushPromises()
    expect(api.gatewayRunAction).toHaveBeenLastCalledWith('step', expect.any(AbortSignal))
    expect(w.get('[data-testid="carla-run-state"]').text()).toContain('123 / 50.75 s')
    expect(api.advanceGatewayRun).not.toHaveBeenCalled(); expect(api.runBaselineLoop).not.toHaveBeenCalled()
  })
  it('显示外部算法的输入和确认帧，故障后仍可停止并恢复设置', async () => {
    const w = await setup({ ...record('RUNNING', true),
      executionBinding: { algorithm: { snapshot: { params: { runtime: 'carla-sensor-rest/v1' } } } },
      lastSensorAlgorithmDecision: { state: 'safe-stop', inputFrame: 122, outputFrame: 123, reason: 'algorithm_timeout' } })
    const decision = w.get('[data-testid="carla-sensor-algorithm-decision"]')
    expect(decision.text()).toContain('122 → 123')
    expect(decision.text()).toContain('故障制动已确认')
    expect(w.get('[data-testid="run-advance"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
  })
  it('检测到受管碰撞时锁住推进和循环，保留停止归档', async () => {
    const w = await setup({ ...record('RUNNING', true), collisionStopRequired: true })
    expect(w.text()).toContain('CARLA 已检测到碰撞')
    expect(w.get('[data-testid="run-advance"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-baseline-loop"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
  })
  it('晚到碰撞只读确认停车状态，推进指令仅提交一次', async () => {
    const running = record('RUNNING', true)
    vi.mocked(api.advanceGatewayRun).mockRejectedValue(new Error('gateway rejected command: native_collision_stop_required'))
    vi.mocked(api.getGatewayRun).mockResolvedValue({ ...running, collisionStopRequired: true } as any)
    const w = await setup(running)
    await w.get('[data-testid="run-advance"]').trigger('click')
    await flushPromises()
    expect(api.advanceGatewayRun).toHaveBeenCalledTimes(1)
    expect(api.getGatewayRun).toHaveBeenCalledExactlyOnceWith('record', expect.any(AbortSignal))
    expect(w.get('[data-testid="run-advance"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    expect(w.text()).not.toContain('存在未确认的执行结果')
  })
  it('写响应未知时禁用重发，只读对账才解锁；并发点击不排队', async () => {
    const w = await setup(record('READY', true))
    let fail!: (value: unknown) => void
    vi.mocked(api.gatewayRunAction).mockReturnValue(new Promise((_, no) => { fail = no }))
    await w.get('[data-testid="run-start"]').trigger('click')
    await w.get('[data-testid="run-start"]').trigger('click')
    expect(api.gatewayRunAction).toHaveBeenCalledTimes(1)
    fail(new Error('结果未知')); await flushPromises()
    expect(w.emitted('ownership')?.slice(-1)[0]).toEqual([true])
    expect(w.text()).toContain('只允许读取对账')
    expect(w.get('[data-testid="run-start"]').attributes('disabled')).toBeDefined()
    vi.mocked(api.reconcileGatewayRun).mockResolvedValue(record('RUNNING', true) as any)
    await w.get('[data-testid="run-reconcile"]').trigger('click'); await flushPromises()
    expect(api.reconcileGatewayRun).toHaveBeenCalledWith('record', expect.any(AbortSignal))
    expect(w.get('[data-testid="run-pause"]').attributes('disabled')).toBeUndefined()
  })
  it('换源与卸载阻止迟到结果回写和重复动作', async () => {
    const w = await setup(record('READY', true))
    let finish!: (value: any) => void
    vi.mocked(api.gatewayRunAction).mockReturnValue(new Promise(yes => { finish = yes }))
    await w.get('[data-testid="run-start"]').trigger('click')
    await w.setProps({ sensorFeed: { ...props().sensorFeed, session: { ...props().sensorFeed.session, ego_id: 99 } } })
    const signal = vi.mocked(api.gatewayRunAction).mock.calls[0][1]!
    expect(signal.aborted).toBe(true)
    finish(record('RUNNING', true)); await flushPromises()
    expect(w.get('[data-testid="carla-run-state"]').text()).toContain('READY')
    expect(w.text()).toContain('来源已变化')
    w.unmount(); wrappers.splice(wrappers.indexOf(w), 1)
    expect(api.gatewayRunAction).toHaveBeenCalledTimes(1)
  })
  it('同源观测短暂失鲜时只停写，恢复后保留原会话与已捕获场景', async () => {
    vi.useFakeTimers()
    const w = await setup()
    await w.get('[data-testid="run-capture"]').trigger('click'); await flushPromises()
    const status = w.get('.run-source-status').element
    for (let attempt = 0; attempt < 2; attempt++) {
      await vi.advanceTimersByTimeAsync(3500)
      expect(w.get('[data-testid="run-capture"]').attributes('disabled')).toBeDefined()
      expect(w.get('.run-source-status').text()).toBe('等待当前来源与运行能力确认')
      expect(w.get('.run-source-status').element).toBe(status)
      expect(w.get('[data-testid="captured-scene"]').text()).toContain('captured')
      await w.setProps(props())
      expect(w.get('[data-testid="run-capture"]').attributes('disabled')).toBeUndefined()
    }
    expect(fetchEngineGateway).toHaveBeenCalledTimes(1)
  })
  it('经引擎报告确认断线时保留真实告警，经同源重新核验后才恢复', async () => {
    vi.useFakeTimers()
    const w = await setup(record('READY', true))
    const healthy = props().sensorFeed
    await w.setProps({ sensorFeed: { ...healthy, engineHealth: {
      ...healthy.engineHealth, connected: false, transport_open: false, status: 'disconnected',
    } } })
    expect(w.get('.run-source-status').text()).toContain('断线')
    expect(w.get('[data-testid="run-start"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="carla-run-state"]').text()).toContain('READY')
    await vi.advanceTimersByTimeAsync(500)
    expect(fetchEngineGateway).toHaveBeenCalledTimes(1)
    await w.setProps(props())
    expect(w.get('.run-source-status').text()).toContain('断线')
    await vi.advanceTimersByTimeAsync(500)
    expect(fetchEngineGateway).toHaveBeenCalledTimes(2)
    expect(w.get('.run-source-status').text()).toContain('已核对')
    expect(w.get('[data-testid="run-start"]').attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('只允许读取对账')
  })
  it('PID登记需点击，基准循环由后台执行；释放仅停止确认后开放', async () => {
    const w = await setup(record('RUNNING', true))
    expect(api.registerCarlaPidBaseline).not.toHaveBeenCalled()
    vi.mocked(api.runBaselineLoop).mockResolvedValue({ ...record('RUNNING', true), baselineLoop: { state: 'running', completedSteps: 0 } } as any)
    await w.get('[data-testid="run-baseline-loop"]').trigger('click'); await flushPromises()
    expect(api.runBaselineLoop).toHaveBeenCalledWith('record', 40, expect.any(AbortSignal))
    expect(w.get('[data-testid="run-release"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-pause"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-advance"]').attributes('disabled')).toBeDefined()
  })
  it('连续运行仅提交一次批次并读回确认进度和停止结果', async () => {
    vi.useFakeTimers()
    const running = { ...record('RUNNING', true),
      executionBinding: { algorithm: { snapshot: { params: { runtime: 'carla-sensor-rest/v1' } } } } }
    const admitted = { ...running, algorithmLoop: { state: 'running', completedSteps: 0, maxSteps: 24 } }
    const stopped = { ...admitted, state: 'STOPPED', algorithmLoop: { ...admitted.algorithmLoop,
      state: 'stopped', completedSteps: 24, stepP95Ms: 45.18 } }
    vi.mocked(api.runSensorAlgorithmLoop).mockResolvedValue(admitted as any)
    vi.mocked(api.getGatewayRun).mockResolvedValueOnce({ ...admitted,
      gatewayExecution: { ...admitted.gatewayExecution, pending: { kind: 'command', action: 'advance' } } } as any)
      .mockResolvedValueOnce(stopped as any)
    const w = await setup(running)
    const limit = w.get('input[aria-label="连续运行步数（1–60）"]')
    const begin = w.get('[data-testid="run-sensor-algorithm-loop"]')
    await limit.setValue('61')
    expect(begin.attributes('disabled')).toBeDefined()
    await limit.setValue('24')
    expect(begin.attributes('disabled')).toBeUndefined()
    await begin.trigger('click')
    await flushPromises()
    expect(api.runSensorAlgorithmLoop).toHaveBeenCalledExactlyOnceWith('record', 24, expect.any(AbortSignal))
    expect(w.get('[data-testid="carla-sensor-algorithm-loop"]').text()).not.toContain('含收尾吞吐')
    expect(w.get('[data-testid="run-advance"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(2000)
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-pause"]').attributes('disabled')).toBeUndefined()
    expect(w.text()).not.toContain('存在未确认的执行结果')
    await vi.advanceTimersByTimeAsync(2000)
    expect(w.get('[data-testid="carla-sensor-algorithm-loop"]').text()).toContain('24 / 24 步')
    expect(w.get('[data-testid="carla-sensor-algorithm-loop"]').text()).toContain('45.18 ms')
    expect(w.get('[data-testid="carla-sensor-algorithm-loop"]').text()).toContain('证据不足')
    expect(api.advanceGatewayRun).not.toHaveBeenCalled()
  })
  it('按本批已确认步数和含收尾总耗时计算吞吐，50 ms 整不算超期', async () => {
    const w = await setup(finishedBatch())
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('0 / 20 步')
    expect(panel.text()).toContain('20.00 Hz')
    expect(panel.text()).toContain('本批无超期且吞吐达到 20 Hz')
    expect(panel.text()).not.toMatch(/生产|HIL|验收/)
  })
  it('实时归档只在明确选择后提交，同一 Run 暂停恢复后仍按服务端锁定', async () => {
    const batch = realtimeBatch()
    const running = { ...record('RUNNING', true), executionBinding: batch.executionBinding }
    const admitted = { ...running, algorithmLoop: { state: 'starting', archiveMode: 'realtime-wal', completedSteps: 0, maxSteps: 40 } }
    vi.mocked(api.runSensorAlgorithmLoop).mockResolvedValue(admitted as any)
    const w = await setup(running)
    const selector = w.get<HTMLSelectElement>('select[aria-label="连续运行归档模式"]')
    expect(selector.element.value).toBe('strict')
    await selector.setValue('realtime-wal')
    expect(w.text()).toContain('断电')
    expect(api.runSensorAlgorithmLoop).not.toHaveBeenCalled()
    await w.get('[data-testid="run-sensor-algorithm-loop"]').trigger('click')
    await flushPromises()
    expect(api.runSensorAlgorithmLoop).toHaveBeenCalledExactlyOnceWith('record', 40, expect.any(AbortSignal), 'realtime-wal')
    expect(selector.attributes('disabled')).toBeDefined()
    const resumed = await setup({ ...running, algorithmLoop: { ...admitted.algorithmLoop, state: 'paused' } })
    const locked = resumed.get<HTMLSelectElement>('select[aria-label="连续运行归档模式"]')
    expect(locked.element.value).toBe('realtime-wal')
    expect(locked.attributes('disabled')).toBeDefined()
    await resumed.get('[data-testid="run-sensor-algorithm-loop"]').trigger('click')
    expect(api.runSensorAlgorithmLoop).toHaveBeenLastCalledWith('record', 40, expect.any(AbortSignal), 'realtime-wal')
  })
  it('已有传感器决策的旧 Run 锁定为逐步刷盘，下一 Run 默认仍为严格模式', async () => {
    const batch = finishedBatch()
    const running = { ...record('RUNNING', true), executionBinding: batch.executionBinding }
    const w = await setup({ ...running, lastSensorAlgorithmDecision: batch.lastSensorAlgorithmDecision })
    const selector = w.get<HTMLSelectElement>('select[aria-label="连续运行归档模式"]')
    expect(selector.element.value).toBe('strict')
    expect(selector.attributes('disabled')).toBeDefined()
    for (const id of ['new-run-1', 'new-run-2']) {
      vi.mocked(api.getGatewayEngineStatus).mockResolvedValue({ runRecord: { ...running, id } } as any)
      await w.get('[data-testid="run-refresh"]').trigger('click')
      await flushPromises()
      expect(selector.attributes('disabled')).toBeUndefined()
      expect(selector.element.value).toBe('strict')
      await selector.setValue('realtime-wal')
    }
  })
  it('实时确认按本批独立样本统计，展示整个 Run 同步进度和发布结果', async () => {
    const w = await setup(realtimeBatch())
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('40.5 ms / 50 ms')
    expect(panel.text()).toContain('28 / 28 条 · 已刷盘 4 批')
    expect(panel.text()).toContain('0 / 32 条 · 峰值 7 条')
    expect(panel.text()).toContain('0 / 20 步')
    expect(panel.text()).toContain('20.00 Hz')
    expect(panel.text()).toContain('本批预写确认无超期，回放已发布')
    expect(panel.text()).not.toMatch(/达到 20 Hz|验收通过/)
    expect(w.find('[data-testid="run-telemetry-replay"]').exists()).toBe(true)
  })
  it('实时 P99 使用最近秩，最大值超过 50 ms 仍计超期', async () => {
    const batch = realtimeBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop, completedSteps: 100, maxSteps: 100,
      walStepWallMs: [50.001, 49, ...Array(98).fill(40)], totalWallMs: 5000,
      wal: { ...batch.algorithmLoop.wal, accepted: 105, synced: 105 } } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('40.19 ms / 49 ms')
    expect(panel.text()).toContain('50.001 ms')
    expect(panel.text()).toContain('1 / 100 步')
    expect(panel.text()).toContain('存在超期步骤')
  })
  it.each([
    { pending: 4, synced: 24, published: false }, { published: false, failed: true },
    { pending: 1, synced: 27 }, { accepted: 18, synced: 18 }, { peakPending: 33 }, { capacity: -1 },
  ])('日志未发布、失败或计数矛盾时不开放回放 %j', async change => {
    const batch = realtimeBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop, wal: { ...batch.algorithmLoop.wal, ...change } } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).not.toMatch(/达到 20 Hz|回放已发布|预写确认无超期/)
    expect(w.find('[data-testid="run-telemetry-replay"]').exists()).toBe(false)
  })
  it.each([
    { wal: undefined }, { walStepWallMs: undefined }, { stepWallMs: finishedBatch().algorithmLoop.stepWallMs },
    { archiveMode: undefined, stepWallMs: finishedBatch().algorithmLoop.stepWallMs },
  ])('归档和样本口径冲突、证据缺失均不得给出正面结论 %j', async change => {
    const batch = realtimeBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop, ...change } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('证据不足')
    expect(panel.text()).not.toMatch(/达到 20 Hz|预写确认无超期/)
  })
  it('即使 P95 和平均速率均正常，也标出每一个超期步骤', async () => {
    const batch = finishedBatch()
    batch.algorithmLoop.stepWallMs[0] = 50.001
    batch.algorithmLoop.stepWallMs[19] = 40
    batch.algorithmLoop.totalWallMs = 900
    const w = await setup(batch)
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('40 ms')
    expect(panel.text()).toContain('50.001 ms')
    expect(panel.get('.warning').text()).toBe('1 / 20 步')
    expect(panel.text()).toContain('22.22 Hz')
    expect(panel.text()).toContain('存在超期步骤')
  })
  it.each([[1250, '16.00 Hz'], [1000.001, '< 20.00 Hz']] as const)('全部单步都在预算内，收尾仍可能拉低吞吐（%s ms）', async (total, rate) => {
    const batch = finishedBatch()
    batch.algorithmLoop.totalWallMs = total
    const w = await setup(batch)
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain(rate)
    expect(panel.text()).toContain('含收尾吞吐低于 20 Hz')
  })
  it('故障停车后仍能核查已确认步骤和整批耗时', async () => {
    const batch = finishedBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop,
      maxSteps: 40, totalWallMs: 2000, lastError: 'sensor-deadline-expired' },
      lastSensorAlgorithmDecision: { ...batch.lastSensorAlgorithmDecision, state: 'safe-stop' } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('10.00 Hz')
    expect(panel.text()).toContain('本批发生故障')
    expect(panel.text()).toContain('sensor-deadline-expired')
  })
  it.each([
    { stepWallMs: [30] }, { stepWallMs: Array(20).fill(-1) }, { stepWallMs: Array(20).fill(Number.NaN) },
    { stepP95Ms: 30 }, { stepP95Ms: '40' }, { totalWallMs: 0 }, { totalWallMs: 200 },
    { totalWallMs: Infinity }, { checkpointFailures: undefined }, { lastError: undefined },
  ])('缺失、截断或异常的时序证据不产生正面结论 %j', async change => {
    const batch = finishedBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop, ...change } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).toContain('证据不足')
    expect(panel.text()).not.toMatch(/NaN|Infinity|达到 20 Hz/)
  })
  it.each([
    { loop: { maxSteps: 21 } }, { loop: { checkpointFailures: 1 } }, { loop: { lastError: 'failed' } },
    { decision: { state: 'safe-stop' } }, { decision: { state: 'invalid-evidence' } },
    { decision: { state: 'priming' } }, { decision: { outputFrame: 127 } },
  ])('未执行完整批次、故障制动或缺少决策确认时不判达标 %j', async ({ loop, decision }) => {
    const batch = finishedBatch()
    const w = await setup({ ...batch, algorithmLoop: { ...batch.algorithmLoop, ...loop },
      lastSensorAlgorithmDecision: { ...batch.lastSensorAlgorithmDecision, ...decision } })
    const panel = w.get('[data-testid="carla-sensor-algorithm-loop"]')
    expect(panel.text()).not.toContain('达到 20 Hz')
  })
  it('按服务端声明的批次上限校验扩展步数', async () => {
    const running = { ...record('RUNNING', true), algorithmLoopMaxSteps: 240,
      executionBinding: { algorithm: { snapshot: { params: { runtime: 'carla-sensor-rest/v1' } } } } }
    const w = await setup(running)
    const limit = w.get('input[aria-label="连续运行步数（1–240）"]')
    const begin = w.get('[data-testid="run-sensor-algorithm-loop"]')
    await limit.setValue('241')
    expect(begin.attributes('disabled')).toBeDefined()
    await limit.setValue('240')
    expect(begin.attributes('disabled')).toBeUndefined()
    vi.mocked(api.runSensorAlgorithmLoop).mockResolvedValue(running as any)
    await begin.trigger('click')
    await flushPromises()
    expect(api.runSensorAlgorithmLoop).toHaveBeenCalledExactlyOnceWith('record', 240, expect.any(AbortSignal))
  })
  it('后台长循环超过10秒仍可暂停/停止，同源健康断线则禁止写入', async () => {
    vi.useFakeTimers()
    const running = { ...record('RUNNING', true), baselineLoop: { state: 'running', completedSteps: 4 } }
    vi.mocked(api.getGatewayRun).mockResolvedValue(running as any)
    const w = await setup(running)
    for (let elapsed = 0; elapsed < 12; elapsed++) {
      await w.setProps(props())
      await vi.advanceTimersByTimeAsync(1000)
    }
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-pause"]').attributes('disabled')).toBeUndefined()
    expect(api.gatewayRunAction).not.toHaveBeenCalled()
    await w.setProps({ sensorFeed: { ...props().sensorFeed, engineHealth: { connected: false, world_id: source.worldId } } })
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="run-pause"]').attributes('disabled')).toBeDefined()
  })
  it('暂停/停止不被慢只读轮询阻塞；终止读后迟到结果不能回滚停止确认', async () => {
    vi.useFakeTimers()
    let finishRead!: (value: any) => void
    vi.mocked(api.getGatewayRun).mockReturnValue(new Promise(yes => { finishRead = yes }))
    const running = { ...record('RUNNING', true), baselineLoop: { state: 'running', completedSteps: 4 } }
    const w = await setup(running)
    await vi.advanceTimersByTimeAsync(2000)
    expect(api.getGatewayRun).toHaveBeenCalledTimes(1)
    expect(w.get('[data-testid="run-stop"]').attributes('disabled')).toBeUndefined()
    vi.mocked(api.gatewayRunAction).mockResolvedValue(record('STOPPED', true) as any)
    await w.get('[data-testid="run-stop"]').trigger('click'); await flushPromises()
    expect(api.gatewayRunAction).toHaveBeenCalledWith('stop', expect.any(AbortSignal))
    expect(vi.mocked(api.getGatewayRun).mock.calls[0][1]?.aborted).toBe(true)
    finishRead(running); await flushPromises()
    expect(w.get('[data-testid="carla-run-state"]').text()).toContain('STOPPED')
  })
  it('停止后租约释放超过10秒仍可用，恢复/创建仍要求重新核验', async () => {
    vi.useFakeTimers()
    const w = await setup(record('STOPPED', true))
    for (let elapsed = 0; elapsed < 12; elapsed++) {
      await w.setProps(props())
      await vi.advanceTimersByTimeAsync(1000)
    }
    expect(w.get('[data-testid="run-release"]').attributes('disabled')).toBeUndefined()
    expect(w.get('[data-testid="run-capture"]').attributes('disabled')).toBeDefined()
    vi.mocked(api.releaseGatewayRun).mockResolvedValue(record('STOPPED') as any)
    await w.get('[data-testid="run-release"]').trigger('click'); await flushPromises()
    expect(api.releaseGatewayRun).toHaveBeenCalledWith('record', expect.any(AbortSignal))
  })
  it('初次管理观察失败不虚构租约，已确认持有租约后读取失败继续保锁', async () => {
    vi.mocked(fetchEngineGateway).mockRejectedValueOnce(new Error('管理服务不可用'))
    const empty = await setup()
    expect(empty.emitted('ownership')?.slice(-1)[0]).toEqual([false])
    const owned = await setup(record('RUNNING', true))
    vi.mocked(fetchEngineGateway).mockRejectedValueOnce(new Error('管理服务不可用'))
    await owned.get('[data-testid="run-refresh"]').trigger('click'); await flushPromises()
    expect(owned.emitted('ownership')?.slice(-1)[0]).toEqual([true])
    expect(owned.get('[data-testid="carla-run-state"]').text()).toContain('RUNNING')
  })
})
