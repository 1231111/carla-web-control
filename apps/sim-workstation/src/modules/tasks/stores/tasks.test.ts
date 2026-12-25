/**
 * src/modules/tasks/stores/tasks.test.ts — P16 管理业务：测试计划与测试任务 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import {
  useTasksStore, canCancelTask, canRetryTask, canSubmitTask, runResultLabel, taskStatusLabel, executionTargetLabel,
} from './tasks'
import { fakeTestPlan, fakeTestTask } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listTestPlans: vi.fn(),
    createTestPlan: vi.fn(),
    updateTestPlan: vi.fn(),
    deleteTestPlan: vi.fn(),
    listTestTasks: vi.fn(),
    createTestTask: vi.fn(),
    getTestTask: vi.fn(),
    submitTestTask: vi.fn(),
    cancelTestTask: vi.fn(),
    retryTestTask: vi.fn(),
    getTestTaskPreflight: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('任务按钮门禁（与后端 409 规则一致）', () => {
  it('提交仅 draft/终态；取消仅 submitted/running/paused；重试仅终态', () => {
    expect(canSubmitTask('draft')).toBe(true)
    expect(canSubmitTask('completed')).toBe(true)
    expect(canSubmitTask('incomplete')).toBe(true)
    expect(canSubmitTask('submitted')).toBe(false)
    expect(canSubmitTask('running')).toBe(false)
    expect(canCancelTask('submitted')).toBe(true)
    expect(canCancelTask('running')).toBe(true)
    expect(canCancelTask('paused')).toBe(true)
    expect(canCancelTask('draft')).toBe(false)
    expect(canCancelTask('completed')).toBe(false)
    expect(canRetryTask('failed')).toBe(true)
    expect(canRetryTask('cancelled')).toBe(true)
    expect(canRetryTask('draft')).toBe(false)
    expect(canRetryTask('running')).toBe(false)
  })

  it('taskStatusLabel：incomplete 标数据不完整', () => {
    expect(taskStatusLabel('incomplete')).toBe('数据不完整')
    expect(taskStatusLabel('running')).toBe('运行中')
    expect(taskStatusLabel('completed')).toBe('已完成')
  })
  it('显式区分CARLA、DEMO和旧任务未声明，不由缺失目标推断真实', () => {
    expect(executionTargetLabel('carla-gateway')).toBe('CARLA 真实引擎网关')
    expect(executionTargetLabel('demo')).toBe('未知目标（不可确认）')
    expect(executionTargetLabel(undefined)).toBe('未声明（兼容旧管理引擎）')
  })
})

describe('runResultLabel', () => {
  it('只有 dataStatus=complete 的 Run 才展示真实数据；缺失标未完成/无法判定', () => {
    expect(runResultLabel({ runId: 'r1', state: 'COMPLETED', dataStatus: 'complete', frames: 120, simulationTime: 6, collisions: 0, nearMisses: 1 }))
      .toContain('帧 120')
    expect(runResultLabel({ runId: 'r1', state: 'COMPLETED', dataStatus: 'complete', frames: 120, simulationTime: 6, collisions: 0, nearMisses: 1 }))
      .toContain('碰撞 0')
    expect(runResultLabel({ runId: 'r2', state: 'RUNNING', dataStatus: 'incomplete' })).toBe('未完成/无法判定')
    expect(runResultLabel({ runId: 'r3', state: 'unknown', dataStatus: 'incomplete' })).toBe('未完成/无法判定')
  })
})

describe('useTasksStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('loadAll：计划与任务同时加载', async () => {
    vi.mocked(api.listTestPlans).mockResolvedValueOnce({ testPlans: [fakeTestPlan()] })
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [fakeTestTask()] })
    const store = useTasksStore()
    await store.loadAll('proj-1')
    expect(api.listTestPlans).toHaveBeenCalledWith({ projectId: 'proj-1' })
    expect(api.listTestTasks).toHaveBeenCalledWith({ projectId: 'proj-1' })
    expect(store.plans).toHaveLength(1)
    expect(store.tasks).toHaveLength(1)
  })

  it('快速切换项目后迟到的任务与计划响应不得覆盖新筛选', async () => {
    const store = useTasksStore()
    let resolveTasks!: (value: { testTasks: ReturnType<typeof fakeTestTask>[] }) => void
    let resolvePlans!: (value: { testPlans: ReturnType<typeof fakeTestPlan>[] }) => void
    vi.mocked(api.listTestTasks).mockImplementationOnce(() => new Promise(resolve => { resolveTasks = resolve }))
    vi.mocked(api.listTestPlans).mockImplementationOnce(() => new Promise(resolve => { resolvePlans = resolve }))
    const first = store.loadAll('proj-1')
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [fakeTestTask({ projectId: 'proj-2' })] })
    vi.mocked(api.listTestPlans).mockResolvedValueOnce({ testPlans: [fakeTestPlan({ projectId: 'proj-2' })] })
    await store.loadAll('proj-2')
    resolveTasks({ testTasks: [fakeTestTask()] })
    resolvePlans({ testPlans: [fakeTestPlan()] })
    await first
    expect(store.tasks.map(task => task.projectId)).toEqual(['proj-2'])
    expect(store.plans.map(plan => plan.projectId)).toEqual(['proj-2'])
  })

  it('createPlan：用例版本不存在时后端 400 透传', async () => {
    const store = useTasksStore()
    vi.mocked(api.createTestPlan).mockRejectedValueOnce(new Error('cases[0].scenarioVersionId: version ver-x not found'))
    await expect(store.createPlan({ projectId: 'proj-1', cases: [{ scenarioVersionId: 'ver-x' }] }))
      .rejects.toThrow('ver-x not found')
    expect(store.plans).toHaveLength(0)
  })

  it('updatePlan：已归档计划不可改（后端 400）', async () => {
    const store = useTasksStore()
    vi.mocked(api.listTestPlans).mockResolvedValueOnce({ testPlans: [fakeTestPlan({ status: 'archived' })] })
    await store.loadPlans()
    vi.mocked(api.updateTestPlan).mockRejectedValueOnce(new Error('test plan is archived and cannot be modified'))
    await expect(store.updatePlan('plan-1', { name: '改名' })).rejects.toThrow('archived and cannot be modified')
  })

  it('deletePlan 被任务引用时后端 400 透传、列表不动', async () => {
    const store = useTasksStore()
    vi.mocked(api.listTestPlans).mockResolvedValueOnce({ testPlans: [fakeTestPlan()] })
    await store.loadPlans()
    vi.mocked(api.deleteTestPlan).mockRejectedValueOnce(new Error("test plan is referenced by 1 task(s): '演示测试任务'"))
    await expect(store.deletePlan('plan-1')).rejects.toThrow('referenced by 1 task')
    expect(store.plans).toHaveLength(1)
  })

  it('submitTask：提交后派生状态变 running，聚合含真实 Run 数据', async () => {
    const store = useTasksStore()
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [fakeTestTask()] })
    await store.loadTasks()
    vi.mocked(api.submitTestTask).mockResolvedValueOnce(
      fakeTestTask({
        status: 'running', storedStatus: 'submitted', runIds: ['run-abc'],
        aggregation: {
          runs: [{ runId: 'run-abc', state: 'RUNNING', dataStatus: 'incomplete', frames: 10, simulationTime: 0.5, collisions: 0, nearMisses: 0 }],
          outcome: 'running',
          summary: { total: 1, completed: 0, failed: 0, running: 1, unknown: 0 },
        },
      }),
    )
    const updated = await store.submitTask('task-1')
    expect(updated.status).toBe('running')
    expect(store.tasks[0].aggregation.summary.running).toBe(1)
  })

  it('submitTask 非法状态时后端 409 透传', async () => {
    const store = useTasksStore()
    vi.mocked(api.submitTestTask).mockRejectedValueOnce(
      new Error('state: cannot submit a task in state submitted (expected draft or a terminal state)'),
    )
    await expect(store.submitTask('task-1')).rejects.toThrow('cannot submit a task in state submitted')
  })

  it('cancel/retry：终态门禁与状态更新', async () => {
    const store = useTasksStore()
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({
      testTasks: [fakeTestTask({ status: 'running', storedStatus: 'submitted', runIds: ['run-abc'] })],
    })
    await store.loadTasks()
    vi.mocked(api.cancelTestTask).mockResolvedValueOnce(
      fakeTestTask({ status: 'cancelled', storedStatus: 'cancelled', runIds: ['run-abc'] }),
    )
    const cancelled = await store.cancelTask('task-1')
    expect(cancelled.status).toBe('cancelled')
    vi.mocked(api.retryTestTask).mockResolvedValueOnce(
      fakeTestTask({ status: 'running', storedStatus: 'submitted', runIds: ['run-abc', 'run-def'] }),
    )
    const retried = await store.retryTask('task-1')
    expect(retried.status).toBe('running')
    expect(retried.runIds).toHaveLength(2)
  })

  it('refreshTask：取回含完成 Run 真实 frames 的聚合', async () => {
    const store = useTasksStore()
    vi.mocked(api.listTestTasks).mockResolvedValueOnce({ testTasks: [fakeTestTask()] })
    await store.loadTasks()
    vi.mocked(api.getTestTask).mockResolvedValueOnce(
      fakeTestTask({
        status: 'completed', storedStatus: 'submitted', runIds: ['run-abc'],
        aggregation: {
          runs: [{ runId: 'run-abc', state: 'COMPLETED', dataStatus: 'complete', frames: 120, simulationTime: 6, collisions: 0, nearMisses: 1 }],
          outcome: 'completed',
          summary: { total: 1, completed: 1, failed: 0, running: 0, unknown: 0 },
        },
      }),
    )
    const fresh = await store.refreshTask('task-1')
    expect(fresh.status).toBe('completed')
    expect(fresh.aggregation.runs[0].frames).toBe(120)
    expect(runResultLabel(fresh.aggregation.runs[0])).toContain('帧 120')
  })
  it('只读预检单在途，不创建/提交Run；切任务/卸载晚回拒收', async () => {
    const store = useTasksStore()
    store.tasks = [fakeTestTask({ executionConfig: { executionTarget: 'carla-gateway' } }), fakeTestTask({ id: 'task-2' })]
    store.selectTask('task-1')
    let resolve!: (value: any) => void
    vi.mocked(api.getTestTaskPreflight).mockImplementationOnce(() => new Promise(yes => { resolve = yes }))
    const pending = store.preflightSelectedTask(), same = store.preflightSelectedTask()
    await Promise.resolve(); expect(api.getTestTaskPreflight).toHaveBeenCalledTimes(1)
    store.selectTask('task-2')
    expect(vi.mocked(api.getTestTaskPreflight).mock.calls[0][1]?.aborted).toBe(true)
    resolve({ executionTarget: 'carla-gateway', executionReady: false, checks: [], binding: null, checkedAt: 100 })
    await Promise.all([pending, same])
    expect(store.preflight).toBeNull(); expect(api.submitTestTask).not.toHaveBeenCalled(); expect(api.createTestTask).not.toHaveBeenCalled()
    vi.mocked(api.getTestTaskPreflight).mockImplementationOnce(() => new Promise(yes => { resolve = yes }))
    const late = store.preflightSelectedTask(); await Promise.resolve(); store.clearPreflight()
    resolve({ executionTarget: null, executionReady: false, checks: [], binding: null, checkedAt: 100 }); await late
    expect(store.preflight).toBeNull()
  })
  it('预检成功仅展示未就绪，刷新失败清旧候选，错误/目标错配不伪成功', async () => {
    const store = useTasksStore(); store.tasks = [fakeTestTask()]; store.selectTask('task-1')
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce({ executionTarget: null, executionReady: false, checks: [{ name: 'target', passed: false, detail: '未声明目标' }], binding: null, checkedAt: 100 })
    await store.preflightSelectedTask(); expect(store.preflight?.executionReady).toBe(false)
    vi.mocked(api.getTestTaskPreflight).mockRejectedValueOnce(new Error('gateway_unavailable'))
    const retry = store.preflightSelectedTask(); expect(store.preflight).toBeNull(); await retry
    expect(store.preflightError).toBe('gateway_unavailable')
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce({ executionTarget: 'demo' as never, executionReady: false, checks: [], binding: null, checkedAt: 100 })
    await store.preflightSelectedTask(); expect(store.preflight).toBeNull(); expect(store.preflightError).toContain('目标不匹配')
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce({ executionTarget: null, executionReady: false, checks: [], binding: { gateway: {} }, checkedAt: 100 } as any)
    await store.preflightSelectedTask(); expect(store.preflight).toBeNull(); expect(store.preflightError).toContain('候选绑定格式无效')
  })
  it('预检截止取消请求，显示明确超时且不自动提交/重试', async () => {
    vi.useFakeTimers()
    try {
      const store = useTasksStore(); store.tasks = [fakeTestTask()]; store.selectTask('task-1')
      vi.mocked(api.getTestTaskPreflight).mockImplementationOnce((_id, signal) => new Promise((_resolve, reject) => signal?.addEventListener('abort', () => reject(new Error('aborted')))))
      const pending = store.preflightSelectedTask(); await vi.advanceTimersByTimeAsync(4000); await pending
      expect(store.preflightLoading).toBe(false); expect(store.preflight).toBeNull(); expect(store.preflightError).toContain('任务预检超时')
      expect(api.getTestTaskPreflight).toHaveBeenCalledTimes(1); expect(api.submitTestTask).not.toHaveBeenCalled()
    } finally { vi.useRealTimers() }
  })
  it('候选绑定须匹配任务场景/算法版本、SHA和无损网关身份，不能显示错绑定', async () => {
    const store = useTasksStore()
    store.tasks = [fakeTestTask({ algorithmVersionId: 'alg-1@v2', executionConfig: { executionTarget: 'carla-gateway' } })]
    store.selectTask('task-1')
    const result = () => ({ executionTarget: 'carla-gateway', executionReady: false, checks: [], checkedAt: 100,
      binding: { scene: { scenarioId: 'sc-1', versionId: 'ver-1', snapshotHash: 'a'.repeat(64) },
        algorithm: { reference: 'alg-1@v2', snapshotHash: 'b'.repeat(64), snapshot: {} },
        gateway: { gatewayId: '04ba173f-917f-4d69-9538-28045cbe5ac7', source: { worldId: '13359419336507122940', egoId: 34, cameraId: 42 } } } })
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce(result() as any)
    await store.preflightSelectedTask(); expect(store.preflight?.binding?.scene?.snapshotHash).toHaveLength(64)
    for (const mutate of [
      (v: any) => { v.binding.scene.versionId = 'ver-other' },
      (v: any) => { v.binding.scene.snapshotHash = 'short' },
      (v: any) => { v.binding.algorithm.reference = 'alg-1@v3' },
      (v: any) => { v.binding.gateway.gatewayId = 'not-uuid' },
      (v: any) => { v.binding.gateway.source.worldId = '18446744073709551616' },
      (v: any) => { v.binding.gateway.source.worldId = '013359419336507122940' },
      (v: any) => { v.binding.gateway.source.worldId = 13359419336507122940 },
    ]) {
      const value = result(); mutate(value); vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce(value as any)
      await store.preflightSelectedTask(); expect(store.preflight).toBeNull(); expect(store.preflightError).toContain('候选绑定格式无效')
    }
    store.tasks[0].algorithmVersionId = 'alg-1'
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce(result() as any)
    await store.preflightSelectedTask(); expect(store.preflight?.binding?.algorithm?.reference).toBe('alg-1@v2')
    const unrelated = result(); unrelated.binding.algorithm.reference = 'alg-2@v2'
    vi.mocked(api.getTestTaskPreflight).mockResolvedValueOnce(unrelated as any)
    await store.preflightSelectedTask(); expect(store.preflight).toBeNull()
  })
})
