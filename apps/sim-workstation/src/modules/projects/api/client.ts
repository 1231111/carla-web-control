/** projects: implementations of this module's existing platform endpoints. */
import { request, boundedRequest, registerModuleApi } from '../../../shared/http'
import type { Project, ProjectDetail, ProjectCreateInput, ProjectUpdateInput } from '../contracts/types'


export const api = registerModuleApi({
  listProjects: (status?: string, signal?: AbortSignal) =>
    boundedRequest<{ projects: Project[] }>(`/api/v1/projects${status ? `?status=${encodeURIComponent(status)}` : ''}`, {}, signal),
  getProject: (id: string) =>
    request<ProjectDetail>(`/api/v1/projects/${encodeURIComponent(id)}`),
  createProject: (input: ProjectCreateInput) =>
    request<Project>('/api/v1/projects', { method: 'POST', body: JSON.stringify(input) }),
  updateProject: (id: string, input: ProjectUpdateInput) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  archiveProject: (id: string) =>
    request<Project>(`/api/v1/projects/${encodeURIComponent(id)}/archive`, { method: 'POST', body: '{}' }),
  deleteProject: (id: string) =>
    request<{ deleted: string }>(`/api/v1/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
})
