/** resource-library: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, apiActor, registerModuleApi } from '../../../shared/http'
import type { ManagedResource, ResourceDetail, ResourceCreateInput, ResourceUpdateInput } from '../contracts/types'
import type { DynamicsCapabilityMatrix, DynamicsReport } from '../nativeMass'

export const api = registerModuleApi({
  listResources: (type?: string, signal?: AbortSignal) =>
    boundedRequest<{ resources: ManagedResource[] }>(`/api/v1/resources${type ? `?type=${encodeURIComponent(type)}` : ''}`, {}, signal),
  getResource: (id: string) =>
    request<ResourceDetail>(`/api/v1/resources/${encodeURIComponent(id)}`),
  createResource: (input: ResourceCreateInput) =>
    request<ManagedResource>('/api/v1/resources', { method: 'POST', body: JSON.stringify(input) }),
  updateResource: (id: string, input: ResourceUpdateInput) =>
    request<ManagedResource>(`/api/v1/resources/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteResource: (id: string) =>
    request<{ deleted: string }>(`/api/v1/resources/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  exportResource: async (id: string): Promise<void> => {
    const res = await fetch(`/api/v1/resources/${encodeURIComponent(id)}/export`, {
      headers: apiActor ? { 'X-AW-User': apiActor } : {},
    })
    if (!res.ok) {
      let message = `导出失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch { /* 非 JSON 响应：保留默认提示。 */ }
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
  },
  importResource: (body: Record<string, unknown>) =>
    request<ManagedResource>('/api/v1/resources/import', { method: 'POST', body: JSON.stringify(body) }),
  getDynamicsReport: (runId: string) =>
    request<{ runId: string; dynamicsReport: DynamicsReport }>(
      `/api/v1/dynamics/report/${encodeURIComponent(runId)}`),
  getDynamicsCapabilityMatrix: () =>
    request<DynamicsCapabilityMatrix>('/api/v1/dynamics/capability-matrix')
})
