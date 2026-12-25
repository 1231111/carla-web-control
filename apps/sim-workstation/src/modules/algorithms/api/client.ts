/** algorithms: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { Algorithm, AlgorithmCreateInput, AlgorithmUpdateInput } from '../contracts/types'


export const api = registerModuleApi({
  listRunAlgorithms: (signal?: AbortSignal) => boundedRequest<{ algorithms: Algorithm[] }>('/api/v1/algorithms', {}, signal),
  registerCarlaPidBaseline: (signal?: AbortSignal) => boundedRequest<Algorithm>('/api/v1/algorithms', {
    method: 'POST', body: JSON.stringify({ name: 'CARLA PID基准（非被测AI）', type: 'control', protocol: 'none',
      params: { runtime: 'carla-pid-baseline/v1', targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40 },
      environment: { runtime: 'carla-python-api', controlSource: 'map-ground-truth-baseline' },
      contract: { input: { vehicleState: { type: 'object' }, mapWaypoint: { type: 'object' } }, output: { control: { type: 'object' } } } }),
  }, signal),
  listAlgorithms: (signal?: AbortSignal) => boundedRequest<{ algorithms: Algorithm[] }>('/api/v1/algorithms', {}, signal),
  getAlgorithm: (id: string, signal?: AbortSignal) =>
    boundedRequest<Algorithm>(`/api/v1/algorithms/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  createAlgorithm: (input: AlgorithmCreateInput, signal?: AbortSignal) =>
    boundedRequest<Algorithm>('/api/v1/algorithms', { method: 'POST', body: JSON.stringify(input) }, signal),
  updateAlgorithm: (id: string, input: AlgorithmUpdateInput, signal?: AbortSignal) =>
    boundedRequest<Algorithm>(`/api/v1/algorithms/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }, signal),
  healthCheckAlgorithm: (id: string) =>
    request<{ algorithm: Algorithm; checks: Array<{ name: string; passed: boolean; detail: string }> }>(
      `/api/v1/algorithms/${encodeURIComponent(id)}/health-check`, { method: 'POST', body: '{}' })
})
