/** system: implementations of this module's existing platform endpoints. */
import { request, registerModuleApi } from '../../../shared/http'
import type { AppUser, UserCreateInput, UserUpdateInput, AuditLogEntry } from '../contracts/types'


export const api = registerModuleApi({
  listUsers: () => request<{ users: AppUser[] }>('/api/v1/users'),
  createUser: (input: UserCreateInput) =>
    request<AppUser>('/api/v1/users', { method: 'POST', body: JSON.stringify(input) }),
  updateUser: (id: string, input: UserUpdateInput) =>
    request<AppUser>(`/api/v1/users/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(input) }),
  deleteUser: (id: string) =>
    request<{ deleted: string }>(`/api/v1/users/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listAuditLogs: (params: { actor?: string; entityType?: string; limit?: number } = {}) => {
    const q = new URLSearchParams()
    if (params.actor) q.set('actor', params.actor)
    if (params.entityType) q.set('entityType', params.entityType)
    if (params.limit !== undefined) q.set('limit', String(params.limit))
    const suffix = q.toString() ? `?${q.toString()}` : ''
    return request<{ auditLogs: AuditLogEntry[]; total: number }>(`/api/v1/audit-logs${suffix}`)
  }
})
