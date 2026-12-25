/**
 * src/modules/system/stores/system.test.ts — P16 管理业务：系统 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { setApiActor } from '../../../shared/http/index'
import { useSystemStore, userRoleLabel } from './system'
import { fakeAppUser, fakeAuditLog } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listUsers: vi.fn(),
    createUser: vi.fn(),
    updateUser: vi.fn(),
    deleteUser: vi.fn(),
    listAuditLogs: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('userRoleLabel', () => {
  it('admin/operator/viewer 文案', () => {
    expect(userRoleLabel('admin')).toBe('管理员')
    expect(userRoleLabel('operator')).toBe('操作员')
    expect(userRoleLabel('viewer')).toBe('只读')
  })
})

describe('useSystemStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('loadUsers/loadAuditLogs：用户与审计列表，审计带总数', async () => {
    vi.mocked(api.listUsers).mockResolvedValueOnce({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' }), fakeAppUser()],
    })
    vi.mocked(api.listAuditLogs).mockResolvedValueOnce({ auditLogs: [fakeAuditLog()], total: 1 })
    const store = useSystemStore()
    await store.loadUsers()
    expect(store.users).toHaveLength(2)
    await store.loadAuditLogs({ actor: 'admin', entityType: 'project' })
    expect(api.listAuditLogs).toHaveBeenCalledWith({ actor: 'admin', entityType: 'project' })
    expect(store.auditLogs).toHaveLength(1)
    expect(store.auditTotal).toBe(1)
  })

  it('bindSessionActor：同步通过平台会话核验的身份，不提供用户选择语义', () => {
    const store = useSystemStore()
    store.bindSessionActor('user-1')
    expect(store.actorId).toBe('user-1')
    expect(setApiActor).toHaveBeenCalledWith('user-1')
    store.bindSessionActor(null)
    expect(store.actorId).toBeNull()
    expect(setApiActor).toHaveBeenCalledWith(null)
  })

  it('deleteUser：种子 admin 不可删（后端 400 透传）、列表不动', async () => {
    const store = useSystemStore()
    vi.mocked(api.listUsers).mockResolvedValueOnce({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' })],
    })
    await store.loadUsers()
    vi.mocked(api.deleteUser).mockRejectedValueOnce(new Error('the seed admin user cannot be deleted'))
    await expect(store.deleteUser('admin')).rejects.toThrow('seed admin user cannot be deleted')
    expect(store.users).toHaveLength(1)
  })

  it('updateUser：种子 admin 不可降级（后端 400 透传）', async () => {
    const store = useSystemStore()
    vi.mocked(api.updateUser).mockRejectedValueOnce(new Error('the seed admin user cannot be demoted'))
    await expect(store.updateUser('admin', { role: 'viewer' })).rejects.toThrow('cannot be demoted')
  })

  it('createUser：仅 admin（后端按 delete 权限校验），viewer 调用时 403 透传', async () => {
    const store = useSystemStore()
    vi.mocked(api.createUser).mockRejectedValueOnce(
      new Error("permission denied: role 'viewer' cannot 'delete'"),
    )
    await expect(store.createUser({ name: '新用户', role: 'viewer' }))
      .rejects.toThrow("permission denied: role 'viewer' cannot 'delete'")
    expect(store.users).toHaveLength(0)
  })
})
