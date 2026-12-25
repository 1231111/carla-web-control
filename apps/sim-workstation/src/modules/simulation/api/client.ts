/** simulation: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { RunTimelinePage, RunRecord, RunCreateInput, EngineStatus, RunState } from '../contracts/types'
import { ReplayPage, ReplaySummary, REPLAY_PAGE_SIZE } from '../models/replay'

export const api = registerModuleApi({
  getEngineStatus: (signal?: AbortSignal) => boundedRequest<EngineStatus>('/api/v1/engine/status', {}, signal),
  startRun: (opts: RunCreateInput = {}) =>
    request<RunRecord>('/api/v1/engine/run/start', { method: 'POST', body: JSON.stringify(opts) }),
  createRun: (opts: RunCreateInput = {}) =>
    request<RunRecord>('/api/v1/engine/run', { method: 'POST', body: JSON.stringify(opts) }),
  runTimeline: (runId: string, offset: number, limit: number, signal?: AbortSignal) =>
    boundedRequest<RunTimelinePage>(`/api/v1/runs/${encodeURIComponent(runId)}/timeline?offset=${offset}&limit=${limit}`,
      { cache: 'no-store' }, signal),
  runFrame: (runId: string, frame: number, signal?: AbortSignal) =>
    boundedRequest<unknown>(`/api/v1/runs/${encodeURIComponent(runId)}/frames/${frame}`, { cache: 'no-store' }, signal),
  getRun: (runId: string) => request<RunRecord>(`/api/v1/engine/run/${runId}`),
  retryRun: (runId: string) =>
    request<RunRecord>(`/api/v1/engine/run/${runId}/retry`, { method: 'POST', body: '{}' }),
  pauseRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; run: RunRecord }>('/api/v1/engine/run/pause', { method: 'POST', body: '{}' }),
  resumeRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; run: RunRecord }>('/api/v1/engine/run/resume', { method: 'POST', body: '{}' }),
  stopRun: () => request<RunRecord>('/api/v1/engine/run/stop', { method: 'POST', body: '{}' }),
  stepRun: () => request<{ runId: string; status: string; frameId: number; simulationTime: number; state: RunState; run: RunRecord }>('/api/v1/engine/run/step', { method: 'POST', body: '{}' }),
  getRunState: (signal?: AbortSignal) => boundedRequest<RunState>('/api/v1/engine/run/state', { cache: 'no-store' }, signal),
  listReplays: () => request<{ replays: ReplaySummary[] }>('/api/v1/replays'),
  getReplay: (runId: string, fromFrame = 0, toFrame = REPLAY_PAGE_SIZE - 1, signal?: AbortSignal) => {
    const path = `/api/v1/replays/${encodeURIComponent(runId)}?fromFrame=${fromFrame}&toFrame=${toFrame}`
    return signal ? boundedRequest<ReplayPage>(path, { cache: 'no-store' }, signal) : request<ReplayPage>(path)
  },
  deleteReplay: (runId: string) =>
    request<{ deleted: string }>(`/api/v1/replays/${encodeURIComponent(runId)}`, { method: 'DELETE' })
})
