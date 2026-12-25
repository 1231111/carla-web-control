/** live-engine: implementations of this module's existing platform endpoints. */
import { boundedRequest, registerModuleApi } from '../../../shared/http'
import type { CarlaVersionFamily, CarlaVersionStatus, GatewayRunAction } from '../contracts/types'
import type { AlgorithmArchiveMode, RunRecord, RunCreateInput, EngineStatus } from '../../simulation/contracts/types'

export const api = registerModuleApi({
  getCarlaVersions: (signal?: AbortSignal) =>
    boundedRequest<CarlaVersionStatus>('/api/v1/engine/carla-versions', { cache: 'no-store' }, signal),
  selectCarlaVersion: (version: CarlaVersionFamily, signal?: AbortSignal) =>
    boundedRequest<CarlaVersionStatus>('/api/v1/engine/carla-versions/select', { method: 'POST', body: JSON.stringify({ version }) }, signal),
  createGatewayRun: (input: RunCreateInput, signal?: AbortSignal) =>
    boundedRequest<RunRecord>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify({ ...input, executionTarget: 'carla-gateway' }) }, signal),
  initializeGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/initialize`, { method: 'POST', body: '{}' }, signal),
  brakeTrialAction: (id: string, action: 'emergency-stop' | 'abort-stop-test', signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: '{}' }, signal, 30000),
  reconcileGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/reconcile`, { cache: 'no-store' }, signal),
  advanceGatewayRun: (id: string, control?: { throttle: number; steer: number; brake: number }, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/advance`, { method: 'POST', body: JSON.stringify(control ? { control } : {}) }, signal),
  releaseGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/release`, { method: 'POST', body: '{}' }, signal),
  gatewayRunAction: (action: GatewayRunAction, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${action}`, { method: 'POST', body: '{}' }, signal),
  runBaselineLoop: (id: string, maxSteps = 40, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/baseline-loop`, { method: 'POST', body: JSON.stringify({ maxSteps }) }, signal),
  runSensorAlgorithmLoop: (id: string, maxSteps: number, signal?: AbortSignal, archiveMode?: AlgorithmArchiveMode) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}/algorithm-loop`, {
      method: 'POST', body: JSON.stringify({ maxSteps, archiveMode }),
    }, signal),
  getGatewayRun: (id: string, signal?: AbortSignal) =>
    boundedRequest<RunRecord>(`/api/v1/engine/run/${encodeURIComponent(id)}`, { cache: 'no-store' }, signal),
  getGatewayEngineStatus: (signal?: AbortSignal) => boundedRequest<EngineStatus>('/api/v1/engine/status', { cache: 'no-store' }, signal)
})
