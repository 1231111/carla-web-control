import { boundedRequest } from '../../../shared/http'
import { checkedNativeExamCatalog, type ExamAlgorithm, type ExamRun, type ExamTask, type InputDefinition, type NativeExamSource, type NativeExamAssetCatalog } from '../models/exam'
const BASE = '/api/v1/exam'
const json = (value: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(value) })
export interface SceneExecutionReadiness {
  contractVersion: 'aw-hil.scene-execution-readiness/1'; scenarioId: string; scenarioVersionId: string
  readyToFreeze: boolean; checks: Array<{ code: string; field: string; message: string; nextStep: string; blocking: true }>
  sourceKind?: string; closureSha256?: string; actorCount?: number; productionAccepted: false
  assetReferences?: Array<{ id: string; assetId: string; assetVersion: number; kind: string }>
}
export interface OfficialSceneRecord {
  id: string; scenarioId: string; versionId: string; name: string; sourceKind: string; sha256: string
  plan: Record<string, unknown>; productionAccepted: false
}
export interface ExamArchiveManifest {
  contractVersion: 'aw-hil.exam-archive-manifest/1'; runId: string; sealSha256: string; frameCount: number
  archive: Record<string, unknown>; productionAccepted: false
}
export interface ExamArchivePage {
  contractVersion: 'aw-hil.exam-archive-page/1'; runId: string; sealSha256: string; frameCount: number
  offset: number; nextOffset: number; done: boolean; timeline: Array<Record<string, unknown>>; productionAccepted: false
}
export const examApi = {
  nativeSource: (signal?: AbortSignal) => boundedRequest<NativeExamSource>(BASE + '/native-source', {}, signal),
  nativeAssets: async (signal?: AbortSignal) => checkedNativeExamCatalog(await boundedRequest<NativeExamAssetCatalog>('/api/v1/resources/actor-assets/native-source', {}, signal, 15000)),
  officialScenes: (signal?: AbortSignal) => boundedRequest<{ scenarios: Array<{ id: string; versionId: string; name: string }> }>(BASE + '/official-scenes', {}, signal),
  officialScene: (id: string, versionId: string, signal?: AbortSignal) => boundedRequest<OfficialSceneRecord>(BASE + '/official-scenes/' + encodeURIComponent(id) + '/versions/' + encodeURIComponent(versionId), {}, signal),
  publishOfficial: (document: unknown, signal?: AbortSignal, testedVehicleIds?: string[]) => boundedRequest<{ id: string; versionId: string; name: string; sha256: string }>(BASE + '/official-scenes', json({ document, ...(testedVehicleIds ? { testedVehicleIds } : {}) }), signal),
  metrics: (signal?: AbortSignal) => boundedRequest<{ metrics: Record<string, Record<string, { unit: string; operator: string }>> }>(BASE + '/metric-catalog', {}, signal),
  catalog: (signal?: AbortSignal) => boundedRequest<{ inputs: InputDefinition[] }>(BASE + '/input-catalog', {}, signal),
  algorithms: (signal?: AbortSignal) => boundedRequest<ExamAlgorithm[] | { algorithms: ExamAlgorithm[] }>(BASE + '/algorithms', {}, signal),
  register: (payload: unknown, signal?: AbortSignal) => boundedRequest<ExamAlgorithm>(BASE + '/algorithms', json(payload), signal),
  check: (id: string, signal?: AbortSignal) => boundedRequest<ExamAlgorithm>(BASE + '/algorithms/' + encodeURIComponent(id) + '/check', json({}), signal, 45000),
  scenarios: (signal?: AbortSignal) => boundedRequest<{ scenarios: Array<{ id: string; name: string }> }>('/api/v1/scenarios?summary=true', {}, signal),
  versions: (id: string, signal?: AbortSignal) => boundedRequest<{ versions: Array<{ id: string; version: string }> }>('/api/v1/scenarios/' + encodeURIComponent(id) + '/versions?summary=true', {}, signal),
  scenarioPreflight: (id: string, versionId: string, signal?: AbortSignal) => boundedRequest<SceneExecutionReadiness>(BASE + '/scenarios/' + encodeURIComponent(id) + '/versions/' + encodeURIComponent(versionId) + '/preflight', {}, signal),
  tasks: (signal?: AbortSignal) => boundedRequest<ExamTask[] | { tasks: ExamTask[] }>(BASE + '/tasks', {}, signal),
  freeze: (payload: unknown, signal?: AbortSignal) => boundedRequest<ExamTask>(BASE + '/tasks', json(payload), signal),
  start: (id: string, signal?: AbortSignal) => boundedRequest<ExamRun>(BASE + '/tasks/' + encodeURIComponent(id) + '/start', json({}), signal, 45000),
  run: (id: string, signal?: AbortSignal) => boundedRequest<ExamRun>(BASE + '/runs/' + encodeURIComponent(id), {}, signal),
  stop: (id: string, signal?: AbortSignal) => boundedRequest<ExamRun>(BASE + '/runs/' + encodeURIComponent(id) + '/stop', json({}), signal),
  shadow: (id: string, payload: unknown, signal?: AbortSignal) => boundedRequest<{ shadowId: string; state: string }>(BASE + '/runs/' + encodeURIComponent(id) + '/shadow', json(payload), signal, 45000),
  shadowAction: (id: string, shadowId: string, action: 'activate' | 'cancel', signal?: AbortSignal) => boundedRequest<Record<string, unknown>>(BASE + '/runs/' + encodeURIComponent(id) + '/shadow-' + action, json({ shadowId }), signal),
  evidence: (id: string, kind: 'archive' | 'evaluation' | 'replay', signal?: AbortSignal) => boundedRequest<Record<string, unknown>>(BASE + '/runs/' + encodeURIComponent(id) + '/' + kind, {}, signal, kind === 'evaluation' ? 180000 : 12000),
  archiveManifest: (id: string, signal?: AbortSignal) => boundedRequest<ExamArchiveManifest>(BASE + '/runs/' + encodeURIComponent(id) + '/archive/manifest', {}, signal, 30000),
  archivePage: (id: string, seal: string, offset: number, signal?: AbortSignal) => boundedRequest<ExamArchivePage>(BASE + '/runs/' + encodeURIComponent(id) + '/archive/frames?sealSha256=' + encodeURIComponent(seal) + '&offset=' + offset + '&limit=8', {}, signal, 30000),
  compare: (id: string, otherId: string, signal?: AbortSignal) => boundedRequest<Record<string, unknown>>(BASE + '/runs/' + encodeURIComponent(id) + '/comparison/' + encodeURIComponent(otherId), {}, signal),
}
