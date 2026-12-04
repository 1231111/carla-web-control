/**
 * src/modules/system/stores/system.ts — P16 管理业务：系统 store（用户 / 角色 / 审计 + 身份切换）。
 * 权限由后端按 X-AW-User 请求头校验（admin 全部、operator 仅写、viewer 只读）；
 * 前端身份切换器只改请求头，不绕过任何校验。默认不设置即种子 admin。
 * 注意：切换身份后，工作站的场景保存也会按该身份校验——这是权限模型的
 * 正常行为，切换器旁有说明。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api, getApiActor, setApiActor } from '../../../api'
import type { AppUser, AuditLogEntry, UserCreateInput, UserRole, UserUpdateInput } from '../../../api'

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
  /** 当前身份 userId；null = 未设置（后端默认种子 admin）。 */
  const actorId = ref<string | null>(getApiActor())

  const selectedUser = computed(() => users.value.find((u) => u.id === selectedUserId.value) ?? null)
  const actor = computed(() => users.value.find((u) => u.id === actorId.value) ?? null)

  /** 切换当前身份：只改请求头；切换后管理写操作按该身份走后端校验。 */
  function setActor(userId: string | null): void {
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
    if (actorId.value === id) setActor(null)
  }

  return {
    users, auditLogs, auditTotal, loading, error, selectedUserId, actorId,
    selectedUser, actor, setActor,
    loadUsers, loadAuditLogs, selectUser, createUser, updateUser, deleteUser,
  }
})

export type { UserRole }
