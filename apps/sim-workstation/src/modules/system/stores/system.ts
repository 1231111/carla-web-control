/**
 * src/modules/system/stores/system.ts — P16 管理业务：用户、角色与审计。
 * actorId 是已验证的平台会话主体，不提供管理页面身份模拟入口。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/index'
import { getApiActor, setApiActor } from '../../../shared/http/index'
import type { AppUser, AuditLogEntry, UserCreateInput, UserRole, UserUpdateInput } from '../contracts/index'

export function userRoleLabel(role: string): string {
  if (role === 'admin') return '管理员'
  if (role === 'operator') return '操作员'
  if (role === 'viewer') return '只读'
  return role || '未知'
}

export const useSystemStore = defineStore('system', () => {
  const users = ref<AppUser[]>([])
  const auditLogs = ref<AuditLogEntry[]>([])
  const auditTotal = ref(0)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const selectedUserId = ref<string | null>(null)
  /** 当前身份来自平台 Redis 会话；null 表示会话尚未绑定或已退出。 */
  const actorId = ref<string | null>(getApiActor())

  const selectedUser = computed(() => users.value.find((u) => u.id === selectedUserId.value) ?? null)
  const actor = computed(() => users.value.find((u) => u.id === actorId.value) ?? null)

  /** Bind or clear the user proven by the central platform session. */
  function bindSessionActor(userId: string | null): void {
    actorId.value = userId
    setApiActor(userId)
  }

  async function loadUsers(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listUsers()
      users.value = res.users ?? []
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  async function loadAuditLogs(params: { actor?: string; entityType?: string; limit?: number } = {}): Promise<void> {
    loading.value = true
    error.value = null
    try {
      const res = await api.listAuditLogs(params)
      auditLogs.value = res.auditLogs ?? []
      auditTotal.value = res.total
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
      throw e
    } finally {
      loading.value = false
    }
  }

  function selectUser(id: string | null): void {
    selectedUserId.value = id
  }

  async function createUser(input: UserCreateInput): Promise<AppUser> {
    const created = await api.createUser(input)
    users.value = [...users.value, created]
    return created
  }

  async function updateUser(id: string, input: UserUpdateInput): Promise<AppUser> {
    const updated = await api.updateUser(id, input)
    users.value = users.value.map((u) => (u.id === id ? updated : u))
    return updated
  }

  async function deleteUser(id: string): Promise<void> {
    await api.deleteUser(id)
    users.value = users.value.filter((u) => u.id !== id)
    if (selectedUserId.value === id) selectedUserId.value = null
  }

  return {
    users, auditLogs, auditTotal, loading, error, selectedUserId, actorId,
    selectedUser, actor, bindSessionActor,
    loadUsers, loadAuditLogs, selectUser, createUser, updateUser, deleteUser,
  }
})

export type { UserRole }
