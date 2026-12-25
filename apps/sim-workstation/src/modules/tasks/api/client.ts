/** tasks: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { TestPlan, TestPlanCreateInput, TestPlanUpdateInput, TaskExecutionConfig, ExecutionPreflight, TestTask, TestTaskCreateInput, TestTaskUpdateInput } from '../contracts/types'
import type { TaskEvaluationSummary } from '../../evaluation/contracts/types'

export const api = registerModuleApi({
  listTestPlans: (params: { projectId?: string; status?: string } = {}) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ testPlans: TestPlan[] }>(`/api/v1/test-plans${suffix}`)
  },
  createTestPlan: (input: TestPlanCreateInput) =>
    request<TestPlan>('/api/v1/test-plans', { method: 'POST', body: JSON.stringify(input) }),
  updateTestPlan: (id: string, input: TestPlanUpdateInput) =>
    request<TestPlan>(`/api/v1/test-plans/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteTestPlan: (id: string) =>
    request<{ deleted: string }>(`/api/v1/test-plans/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  generateTasksFromPlan: (id: string, input: {
    algorithmVersionId?: string; executionConfig?: TaskExecutionConfig;
    evaluationConfig?: Record<string, unknown>; namePrefix?: string;
  } = {}) =>
    request<{ testPlanId: string; count: number; tasks: TestTask[] }>(
      `/api/v1/test-plans/${encodeURIComponent(id)}/generate-tasks`,
      { method: 'POST', body: JSON.stringify(input) }),
  listTestTasks: (params: { projectId?: string; status?: string } = {}, signal?: AbortSignal) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return boundedRequest<{ testTasks: TestTask[] }>(`/api/v1/test-tasks${suffix}`, {}, signal)
  },
  getTestTask: (id: string, signal?: AbortSignal) =>
    boundedRequest<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  getTestTaskPreflight: (id: string, signal?: AbortSignal) =>
    boundedRequest<ExecutionPreflight>(`/api/v1/test-tasks/${encodeURIComponent(id)}/preflight`, { method: 'GET', cache: 'no-store' }, signal),
  createTestTask: (input: TestTaskCreateInput, signal?: AbortSignal) =>
    boundedRequest<TestTask>('/api/v1/test-tasks', { method: 'POST', body: JSON.stringify(input) }, signal),
  updateTestTask: (id: string, input: TestTaskUpdateInput, signal?: AbortSignal) =>
    boundedRequest<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}`,
      { method: 'PUT', body: JSON.stringify(input) }, signal),
  submitTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/submit`, { method: 'POST', body: '{}' }),
  cancelTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/cancel`, { method: 'POST', body: '{}' }),
  retryTestTask: (id: string) =>
    request<TestTask>(`/api/v1/test-tasks/${encodeURIComponent(id)}/retry`, { method: 'POST', body: '{}' }),
  getTaskEvaluation: (id: string) =>
    request<TaskEvaluationSummary>(`/api/v1/test-tasks/${encodeURIComponent(id)}/evaluation`)
})
