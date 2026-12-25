import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { setApiActor } from '../../../shared/http/index'
import { fakeAppUser, fakeAuditLog } from '../../../test-helpers'
import { useSystemStore } from '../stores/system'
import SystemView from './SystemView.vue'

const wrappers: VueWrapper[] = []
async function mountPage(): Promise<VueWrapper> {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }],
  })
  await router.push('/system')
  const wrapper = mount(SystemView, { global: { plugins: [pinia, router, ElementPlus] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount())
  vi.restoreAllMocks()
  setApiActor(null)
})

describe('系统页搜索、固定登录身份与空状态', () => {
  it('用户可搜索，但当前身份固定为登录会话；不显示 impersonation 或运行凭据控件', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' }), fakeAppUser()],
    })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [fakeAuditLog()], total: 1 })
    const wrapper = await mountPage()
    const store = useSystemStore()
    store.bindSessionActor('user-1')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(2)

    await wrapper.get('input[placeholder="搜索名称、ID 或角色"]').setValue('操作员')
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(1)
    await wrapper.get('input[placeholder="搜索名称、ID 或角色"]').setValue('')

    expect(store.actorId).toBe('user-1')
    expect(wrapper.get('[data-testid="system-actor"]').text()).toContain('当前登录身份')
    expect(wrapper.get('[data-testid="system-actor"]').text()).toContain('需要更换身份时，请先退出平台登录')
    expect(wrapper.find('[aria-label="切换当前身份"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('设为当前身份')
    expect(wrapper.find('[data-testid="run-credential-apply"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="run-credential-clear"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="users-new"]').attributes('disabled')).toBeDefined()
  })

  it('管理员登录会话仍可维护用户，行内只保留编辑和删除', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' }), fakeAppUser()],
    })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [], total: 0 })
    const wrapper = await mountPage()
    useSystemStore().bindSessionActor('admin')
    await flushPromises()
    expect(wrapper.get('[data-testid="users-new"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.findAll('[data-testid="user-row"]')[1].findAll('button').map(button => button.text()))
      .toEqual(['编辑', '删除'])
  })

  it('审计关键词过滤已加载记录，无匹配给清除筛选', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({ users: [] })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [fakeAuditLog()], total: 1 })
    const wrapper = await mountPage()
    await wrapper.get('input[placeholder="搜索动作、对象 ID 或详情"]').setValue('不存在')
    expect(wrapper.text()).toContain('没有符合筛选条件的审计日志')
    await wrapper.get('[data-testid="audit-clear-filters"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('演示项目')
  })

  it('无审计记录时空状态给下一步', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({ users: [] })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [], total: 0 })
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('暂无审计日志')
    expect(wrapper.text()).toContain('做一次管理写操作')
  })
})
