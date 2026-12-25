/** scenarios: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { ScenarioSummary, ScenarioCreateInput, ScenarioUpdateInput, ScenarioDetail, NativeScenarioCapture, StandardSceneFile, OpenDriveLoadReceipt } from '../contracts/types'
import type { ScenarioVersion } from '../../simulation/models/scene'

export const api = registerModuleApi({
  nativeCapture: (input: { name: string; expectedGateway: Record<string, unknown> }, signal?: AbortSignal) =>
    boundedRequest<NativeScenarioCapture>('/api/v1/scenarios/capture-existing', { method: 'POST', body: JSON.stringify(input) }, signal),
  listScenarios: (params: { projectId?: string; status?: string } = {}, signal?: AbortSignal) => {
    const q = new URLSearchParams()
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.status) q.set('status', params.status)
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return boundedRequest<{ scenarios: ScenarioSummary[] }>(`/api/v1/scenarios${suffix}`, {}, signal)
  },
  getScenario: (id: string) =>
    request<ScenarioDetail>(`/api/v1/scenarios/${encodeURIComponent(id)}`),
  createScenario: (input: ScenarioCreateInput) =>
    request<ScenarioDetail>('/api/v1/scenarios', { method: 'POST', body: JSON.stringify(input) }),
  updateScenario: (id: string, input: ScenarioUpdateInput) =>
    request<ScenarioDetail>(`/api/v1/scenarios/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  importScenario: (body: Record<string, unknown>, signal?: AbortSignal) =>
    boundedRequest<ScenarioDetail>('/api/v1/scenarios/import', { method: 'POST', body: JSON.stringify(body) }, signal),
  importStandardSceneFile: (file: File, signal?: AbortSignal) =>
    boundedRequest<StandardSceneFile>(`/api/v1/scenarios/source-files?name=${encodeURIComponent(file.name)}`, {
      method: 'POST', body: file, headers: { 'Content-Type': 'application/xml' },
    }, signal, 30000),
  listStandardSceneFiles: (signal?: AbortSignal) =>
    boundedRequest<{ files: StandardSceneFile[] }>('/api/v1/scenarios/source-files', {}, signal),
  downloadStandardSceneFile: async (id: string, fallbackName: string): Promise<void> => {
    const res = await fetch(`/api/v1/scenarios/source-files/${encodeURIComponent(id)}/original`, { signal: AbortSignal.timeout(20_000) })
    if (!res.ok) {
      let message = `原件下载失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch { /* 非 JSON 响应：保留默认提示。 */ }
      throw new Error(message)
    }
    const blob = await res.blob()
    const disposition = res.headers.get('content-disposition') ?? ''
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = nameMatch?.[1] ?? fallbackName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  loadOpenDrive: (sha256: string, input: { requestId: string; expectedGateway: Record<string, unknown> }, signal?: AbortSignal) =>
    boundedRequest<OpenDriveLoadReceipt>(`/api/v1/scenarios/source-files/${encodeURIComponent(sha256)}/load-opendrive`,
      { method: 'POST', body: JSON.stringify(input) }, signal),
  getOpenDriveLoad: (sha256: string, requestId: string, signal?: AbortSignal) =>
    boundedRequest<OpenDriveLoadReceipt>(`/api/v1/scenarios/source-files/${encodeURIComponent(sha256)}/load-opendrive/${encodeURIComponent(requestId)}`,
      { cache: 'no-store' }, signal),
  listScenarioVersions: (id: string, signal?: AbortSignal) =>
    boundedRequest<{ versions: ScenarioVersion[] }>(`/api/v1/scenarios/${encodeURIComponent(id)}/versions`, { cache: 'no-store' }, signal),
  getScenarioVersion: (id: string, versionId: string) =>
    request<ScenarioVersion>(`/api/v1/scenarios/${encodeURIComponent(id)}/versions/${encodeURIComponent(versionId)}`),
  exportScenario: async (id: string): Promise<void> => {
    const res = await fetch(`/api/v1/scenarios/${encodeURIComponent(id)}/export`)
    if (!res.ok) {
      let message = `导出失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch {
        // 非 JSON 响应：保留默认提示。
      }
      throw new Error(message)
    }
    const blob = await res.blob()
    const disposition = res.headers.get('content-disposition') ?? ''
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const fileName = nameMatch?.[1] ?? `${id}.json`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }
})
