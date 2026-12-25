/** cloud-control: implementations of this module's existing platform endpoints. */
import { boundedRequest, registerModuleApi } from '../../../shared/http'
import type { FleetPreflight, FleetReplay, FleetRun, Readiness } from '../models/fleet'

export const api = registerModuleApi({
  fleetReadiness: (signal?: AbortSignal) =>
    boundedRequest<Readiness>('/api/v1/cloud-control/readiness', { cache: 'no-store' }, signal),
  fleetPreflight: (taskId: string, signal?: AbortSignal) =>
    boundedRequest<FleetPreflight>(`/api/v1/test-tasks/${encodeURIComponent(taskId)}/preflight`, { cache: 'no-store' }, signal),
  createFleetRun: (taskId: string, expectedSimulationSnapshotHash: string, signal?: AbortSignal) =>
    boundedRequest<FleetRun>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify({ taskId, expectedSimulationSnapshotHash }) }, signal),
  fleetRuns: (signal?: AbortSignal) =>
    boundedRequest<{ runs: FleetRun[] }>('/api/v1/cloud-control/runs', { cache: 'no-store' }, signal),
  fleetRun: (runId: string, signal?: AbortSignal) =>
    boundedRequest<FleetRun>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}`, { cache: 'no-store' }, signal),
  fleetAction: (runId: string, action: 'start' | 'stop', signal?: AbortSignal) =>
    boundedRequest<FleetRun>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}/${action}`,
      { method: 'POST', body: '{}' }, signal),
  fleetReplay: (runId: string, offset: number, limit: number, signal?: AbortSignal) =>
    boundedRequest<FleetReplay>(`/api/v1/cloud-control/runs/${encodeURIComponent(runId)}/replay?offset=${offset}&limit=${limit}`,
      { cache: 'no-store' }, signal)
})
