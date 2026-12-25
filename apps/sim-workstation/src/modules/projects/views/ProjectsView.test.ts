import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeProject, fakeProjectDetail } from '../../../test-helpers'
import ProjectsView from './ProjectsView.vue'

const wrappers: VueWrapper[] = []
async function mountPage(): Promise<VueWrapper> {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }],
  })
  await router.push('/projects')
  const wrapper = mount(ProjectsView, { global: { plugins: [pinia, router, ElementPlus] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount())
  vi.restoreAllMocks()
})

describe('项目页搜索、空状态与行操作', () => {
  it('行操作带 projectId 跳任务/计划，搜索无结果给清除入口', async () => {
    vi.spyOn(api, 'listProjects').mockResolvedValue({
      projects: [fakeProject(), fakeProject({ id: 'proj-2', code: 'other', name: '另一项目' })],
    })
    const wrapper = await mountPage()
    expect(wrapper.findAll('[data-testid="project-row"]')).toHaveLength(2)
    expect(wrapper.get('[data-testid="project-row-tasks-proj-1"]').attributes('href'))
      .toBe('/tasks?projectId=proj-1')

    await wrapper.get('input[placeholder="搜索编码、名称或描述"]').setValue('不存在')
    expect(wrapper.findAll('[data-testid="project-row"]')).toHaveLength(0)
    expect(wrapper.text()).toContain('没有符合筛选条件的项目')
    await wrapper.get('[data-testid="projects-clear-filters"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="project-row"]')).toHaveLength(2)
  })

  it('无项目时空状态给下一步与新建入口', async () => {
    vi.spyOn(api, 'listProjects').mockResolvedValue({ projects: [] })
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('暂无项目')
    expect(wrapper.text()).toContain('新建项目后，才能在该项目下建场景、计划与任务')
    expect(wrapper.find('[data-testid="projects-empty-new"]').exists()).toBe(true)
  })

  it('已归档项目详情说明不能新建并给出历史任务入口', async () => {
    const archived = fakeProject({ status: 'archived' })
    vi.spyOn(api, 'listProjects').mockResolvedValue({ projects: [archived] })
    vi.spyOn(api, 'getProject').mockResolvedValue(fakeProjectDetail({ status: 'archived' }))
    const wrapper = await mountPage()
    await wrapper.get('[data-testid="project-row"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="project-archived-next"]').text()).toContain('不能再新建场景/计划/任务')
    expect(wrapper.get('[data-testid="project-tasks"]').attributes('href')).toBe('/tasks?projectId=proj-1')
  })
})
