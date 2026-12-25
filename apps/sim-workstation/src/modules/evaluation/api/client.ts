/** evaluation: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { MetricDefinition, MetricCreateInput, MetricUpdateInput, EvaluationRule, RuleCreateInput, Evaluation, EvaluateInput } from '../contracts/types'


export const api = registerModuleApi({
  listMetrics: () => request<{ metrics: MetricDefinition[] }>('/api/v1/metrics'),
  createMetric: (input: MetricCreateInput) =>
    request<MetricDefinition>('/api/v1/metrics', { method: 'POST', body: JSON.stringify(input) }),
  updateMetric: (id: string, input: MetricUpdateInput) =>
    request<MetricDefinition>(`/api/v1/metrics/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  listEvaluationRules: (signal?: AbortSignal) =>
    boundedRequest<{ evaluationRules: EvaluationRule[] }>('/api/v1/evaluation-rules', { cache: 'no-store' }, signal),
  createEvaluationRule: (input: RuleCreateInput) =>
    request<EvaluationRule>('/api/v1/evaluation-rules', { method: 'POST', body: JSON.stringify(input) }),
  evaluateRun: (runId: string, input: EvaluateInput = {}) =>
    request<Evaluation>(`/api/v1/runs/${encodeURIComponent(runId)}/evaluate`, { method: 'POST', body: JSON.stringify(input) }),
  listEvaluations: (params: { runId?: string; taskId?: string } = {}) => {
    const q = new URLSearchParams()
    if (params.runId) q.set('runId', params.runId)
    if (params.taskId) q.set('taskId', params.taskId)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ evaluations: Evaluation[] }>(`/api/v1/evaluations${suffix}`)
  }
})
