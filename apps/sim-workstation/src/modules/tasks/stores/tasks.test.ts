/**
 * src/modules/tasks/stores/tasks.test.ts — P16 管理业务：测试计划与测试任务 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../../../api'
import {
  useTasksStore, canCancelTask, canRetryTask, canSubmitTask, runResultLabel, taskStatusLabel,
} from './tasks'
import { fakeTestPlan, fakeTestTask } from '../../../test-helpers'

vi.mock('../../../api', () => ({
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
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))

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
})
