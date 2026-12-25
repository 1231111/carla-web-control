/** data-center: implementations of this module's existing platform endpoints. */
import { request, apiActor, registerModuleApi, type Envelope } from '../../../shared/http'
import type { DataCatalogEntry, DataCenterOverview, Lineage, ArchivePolicy, ArchivePolicyCreateInput, ArchiveRecord, ExportJob, ExportCreateInput, CleanupResult, CatalogQuery } from '../contracts/types'


export const api = registerModuleApi({
  getDataCenterOverview: () => request<DataCenterOverview>('/api/v1/data-center/overview'),
  listCatalog: (params: CatalogQuery = {}) => {
    const q = new URLSearchParams()
    if (params.category) q.set('category', params.category)
    if (params.projectId) q.set('projectId', params.projectId)
    if (params.taskId) q.set('taskId', params.taskId)
    if (params.runId) q.set('runId', params.runId)
    if (params.from) q.set('from', params.from)
    if (params.to) q.set('to', params.to)
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ entries: DataCatalogEntry[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/catalog${suffix}`)
  },
  getLineage: (runId: string) =>
    request<Lineage>(`/api/v1/data-center/lineage/${encodeURIComponent(runId)}`),
  listArchivePolicies: () =>
    request<{ archivePolicies: ArchivePolicy[]; total: number }>('/api/v1/data-center/archive-policies'),
  createArchivePolicy: (input: ArchivePolicyCreateInput) =>
    request<ArchivePolicy>('/api/v1/data-center/archive-policies', { method: 'POST', body: JSON.stringify(input) }),
  deleteArchivePolicy: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/archive-policies/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listArchives: (params: { limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ archives: ArchiveRecord[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/archives${suffix}`)
  },
  archiveRun: (runId: string, policyId?: string) =>
    request<ArchiveRecord>('/api/v1/data-center/archive', {
      method: 'POST', body: JSON.stringify(policyId ? { runId, policyId } : { runId }),
    }),
  deleteArchive: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/archives/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listExports: (params: { limit?: number; offset?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    if (params.offset !== undefined) q.set('offset', String(params.offset))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ exports: ExportJob[]; total: number; limit: number; offset: number }>(`/api/v1/data-center/exports${suffix}`)
  },
  createExport: (input: ExportCreateInput) =>
    request<ExportJob>('/api/v1/data-center/exports', { method: 'POST', body: JSON.stringify(input) }),
  deleteExport: (id: string) =>
    request<{ deleted: string }>(`/api/v1/data-center/exports/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  downloadExport: async (job: ExportJob): Promise<void> => {
    const res = await fetch(`/api/v1/data-center/exports/${encodeURIComponent(job.id)}`, {
      headers: apiActor ? { 'X-AW-User': apiActor } : {},
    })
    if (!res.ok) {
      let message = `导出下载失败（HTTP ${res.status}）`
      try {
        const body = (await res.json()) as { message?: string }
        if (body.message) message = body.message
      } catch { /* 非 JSON 响应：保留默认提示。 */ }
      throw new Error(message)
    }
    // JSON is also an export format. Only the attachment header distinguishes it from a job envelope.
    const disposition = res.headers.get('content-disposition') ?? ''
    const isAttachment = disposition.split(';', 1)[0].trim().toLowerCase() === 'attachment'
    const ctype = res.headers.get('content-type') ?? ''
    if (!isAttachment && ctype.toLowerCase().includes('application/json')) {
      const body = (await res.json()) as Envelope<ExportJob>
      const failed = body.data
      throw new Error(failed?.reason ? `导出失败：${failed.reason}` : '导出未就绪')
    }
    const blob = await res.blob()
    const nameMatch = /filename="?([^";]+)"?/.exec(disposition)
    const fileName = nameMatch?.[1] ?? job.fileName ?? `${job.id}.bin`
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = fileName
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  cleanupDataCenter: (body: { dryRun?: boolean; confirm?: boolean } = {}) =>
    request<CleanupResult>('/api/v1/data-center/cleanup', { method: 'POST', body: JSON.stringify(body) })
})
