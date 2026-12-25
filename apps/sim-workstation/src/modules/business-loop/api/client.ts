/** business-loop: implementations of this module's existing platform endpoints. */
import { request, registerModuleApi } from '../../../shared/http'
import type { RequirementStatus, RequirementRecord, DefectSeverity, DefectStatus, DefectRecord, AcceptanceRecord, RequirementTraceability } from '../contracts/types'


export const api = registerModuleApi({
  listRequirements: (projectId?: string) =>
    request<{ requirements: RequirementRecord[] }>(`/api/v1/requirements${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createRequirement: (input: { projectId: string; code?: string; title: string; description?: string; status?: RequirementStatus }) =>
    request<RequirementRecord>('/api/v1/requirements', { method: 'POST', body: JSON.stringify(input) }),
  updateRequirement: (id: string, input: Partial<{ code: string; title: string; description: string; status: RequirementStatus }>) =>
    request<RequirementRecord>(`/api/v1/requirements/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteRequirement: (id: string) =>
    request<{ deleted: string }>(`/api/v1/requirements/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  requirementTraceability: (id: string) =>
    request<RequirementTraceability>(`/api/v1/requirements/${encodeURIComponent(id)}/traceability`),
  listDefects: (projectId?: string) =>
    request<{ defects: DefectRecord[] }>(`/api/v1/defects${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createDefect: (input: { projectId: string; title: string; description?: string; severity?: DefectSeverity; requirementIds?: string[]; owner?: string }) =>
    request<DefectRecord>('/api/v1/defects', { method: 'POST', body: JSON.stringify(input) }),
  updateDefect: (id: string, input: Partial<{ title: string; description: string; severity: DefectSeverity; status: DefectStatus; owner: string; remediation: string; retestVerdict: 'passed' | 'failed'; reason: string }>) =>
    request<DefectRecord>(`/api/v1/defects/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  listAcceptances: (projectId?: string) =>
    request<{ acceptances: AcceptanceRecord[] }>(`/api/v1/acceptances${projectId ? `?projectId=${encodeURIComponent(projectId)}` : ''}`),
  createAcceptance: (input: { projectId: string; name?: string; signer: string; note?: string }) =>
    request<AcceptanceRecord>('/api/v1/acceptances', { method: 'POST', body: JSON.stringify(input) })
})
