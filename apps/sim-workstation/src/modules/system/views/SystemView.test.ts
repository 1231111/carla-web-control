import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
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
})

describe('系统页搜索、权限如实与空状态', () => {
  it('用户可搜索，行操作可设为当前身份；非 admin 身份禁用用户管理并说明下一步', async () => {
    vi.spyOn(api, 'listUsers').mockResolvedValue({
      users: [fakeAppUser({ id: 'admin', name: '管理员', role: 'admin' }), fakeAppUser()],
    })
    vi.spyOn(api, 'listAuditLogs').mockResolvedValue({ auditLogs: [fakeAuditLog()], total: 1 })
    const wrapper = await mountPage()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(2)

    await wrapper.get('input[placeholder="搜索名称、ID 或角色"]').setValue('操作员')
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(1)
    await wrapper.get('input[placeholder="搜索名称、ID 或角色"]').setValue('')

    const store = useSystemStore()
    const setActor = wrapper.findAll('[data-testid="user-row"]')[1]
      .findAll('button').find((b) => b.text() === '设为当前身份')!
    await setActor.trigger('click')
    await flushPromises()
    expect(store.actorId).toBe('user-1')
    expect(wrapper.get('[data-testid="system-no-manage"]').text()).toContain('切回默认（种子 admin）')
    expect(wrapper.get('[data-testid="users-new"]').attributes('disabled')).toBeDefined()
    store.setActor(null)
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
