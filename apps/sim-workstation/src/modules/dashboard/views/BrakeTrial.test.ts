// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import BrakeTrial from './BrakeTrial.vue'
import { api } from '../api/index'
import { type EngineStatus, type RunRecord } from '../../simulation/contracts/index'

vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }) }))

describe('制动专项异常控制权', () => {
  it('启动回读期间可主动停止且迟到的轮询不能恢复驾驶状态', async () => {
    const ready = { id: 'held', state: 'READY', emergencyStopPreparation: {},
      gatewayExecution: { lease: { phase: 'READY' } } } as unknown as RunRecord
    const running = { ...ready, state: 'RUNNING', gatewayExecution: { lease: { phase: 'RUNNING' } } } as RunRecord
    const stopped = { ...ready, state: 'STOPPED', gatewayExecution: { lease: { phase: 'STOPPED' } } } as RunRecord
    vi.spyOn(api, 'listProjects').mockResolvedValue({ projects: [] } as never)
    vi.spyOn(api, 'listResources').mockResolvedValue({ resources: [] } as never)
    vi.spyOn(api, 'listEvaluationRules').mockResolvedValue({ evaluationRules: [] } as never)
    vi.spyOn(api, 'getGatewayEngineStatus').mockResolvedValue({ runRecord: ready } as EngineStatus)
    const action = vi.spyOn(api, 'brakeTrialAction').mockResolvedValueOnce(running).mockResolvedValueOnce(stopped)
    let reply!: (value: RunRecord) => void
    vi.spyOn(api, 'getGatewayRun').mockReturnValue(new Promise(resolve => { reply = resolve }))
    vi.useFakeTimers({ toFake: ['setTimeout'] })
    const wrapper = mount(BrakeTrial, { global: { stubs: { BrakePad: true, DynamicsProfileSelect: true } } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(b => b.text() === '明确启动制动测试')!.trigger('click')
      await vi.advanceTimersByTimeAsync(500)
      await wrapper.get('[data-testid="trial-stop"]').trigger('click')
      await flushPromises()
      expect(action).toHaveBeenLastCalledWith('held', 'abort-stop-test')
      reply(running)
      await flushPromises()
      expect(wrapper.find('[data-testid="trial-release"]').exists()).toBe(true)
      expect(wrapper.get('[data-testid="trial-stop"]').attributes('disabled')).toBeDefined()
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
      vi.restoreAllMocks()
    }
  })

  it('只凭原冻结制动计划也能找回准备失败后未释放的租约', async () => {
    const record = { id: 'rollback', state: 'FAILED', simulationSnapshot: { components: { task: {
      value: { executionConfig: { brakeTest: { schemaVersion: 'aw-hil.stop-test/1' } } } } } },
      gatewayExecution: { lease: { phase: 'LEASED' } } } as unknown as RunRecord
    vi.spyOn(api, 'listProjects').mockResolvedValue({ projects: [] } as never)
    vi.spyOn(api, 'listResources').mockResolvedValue({ resources: [] } as never)
    vi.spyOn(api, 'listEvaluationRules').mockResolvedValue({ evaluationRules: [] } as never)
    vi.spyOn(api, 'getGatewayEngineStatus').mockResolvedValue({ runRecord: record } as EngineStatus)
    const wrapper = mount(BrakeTrial, { global: { stubs: { BrakePad: true, DynamicsProfileSelect: true } } })
    try {
      await flushPromises()
      expect(wrapper.find('[data-testid="trial-release"]').exists()).toBe(true)
      expect(wrapper.get('[data-testid="trial-stop"]').attributes('disabled')).toBeDefined()
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })

  it('未知续租仅能对账，确认后仅能恢复和释放，绝不重启驾驶', async () => {
    const state = { id: 'original', state: 'RUNNING', brakeLoop: { state: 'unknown' },
      gatewayOutcomeUnknown: true, gatewayError: { code: 'gateway_outcome_unknown', reason: '回执未知',
        requestId: 'lost', fence: 3, nextAction: '只读对账' },
      gatewayExecution: { lease: { phase: 'RUNNING' }, pending: { kind: 'renew' } } } as unknown as RunRecord
    const failed = { ...state, state: 'FAILED', gatewayOutcomeUnknown: false,
      gatewayExecution: { ...state.gatewayExecution, pending: null, recoveryOnly: true } } as RunRecord
    const stopped = { ...failed, gatewayExecution: { ...failed.gatewayExecution, lease: { phase: 'STOPPED' } } } as RunRecord
    vi.spyOn(api, 'listProjects').mockResolvedValue({ projects: [] } as never)
    vi.spyOn(api, 'listResources').mockResolvedValue({ resources: [] } as never)
    vi.spyOn(api, 'listEvaluationRules').mockResolvedValue({ evaluationRules: [] } as never)
    vi.spyOn(api, 'getGatewayEngineStatus').mockResolvedValue({ runRecord: state } as EngineStatus)
    const reconcile = vi.spyOn(api, 'reconcileGatewayRun').mockResolvedValue(failed)
    const action = vi.spyOn(api, 'brakeTrialAction').mockResolvedValue(stopped)
    const release = vi.spyOn(api, 'releaseGatewayRun').mockResolvedValue({
      ...stopped, gatewayExecution: { ...stopped.gatewayExecution, lease: null } } as RunRecord)
    const wrapper = mount(BrakeTrial, { global: { stubs: { BrakePad: true, DynamicsProfileSelect: true } } })
    await flushPromises()
    expect(wrapper.text()).toContain('lost')
    expect(wrapper.get('[data-testid="trial-stop"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid="trial-reconcile"]').trigger('click')
    await flushPromises()
    expect(reconcile).toHaveBeenCalledWith('original')
    expect(action).not.toHaveBeenCalled()
    await wrapper.get('[data-testid="trial-stop"]').trigger('click')
    await flushPromises()
    expect(action).toHaveBeenCalledExactlyOnceWith('original', 'abort-stop-test')
    await wrapper.get('[data-testid="trial-release"]').trigger('click')
    await flushPromises()
    expect(release).toHaveBeenCalledExactlyOnceWith('original')
    wrapper.unmount()
    vi.restoreAllMocks()
  })
})
