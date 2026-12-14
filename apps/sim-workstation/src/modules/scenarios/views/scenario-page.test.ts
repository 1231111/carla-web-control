import { beforeEach, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
import { AwSelect } from '../../../shared/components'
import { fakeProject, fakeScenario } from '../../../test-helpers'
import ScenariosView from './ScenariosView.vue'

vi.mock('../../../api', () => ({ api: { listProjects: vi.fn(), listScenarios: vi.fn(), updateScenario: vi.fn() } }))
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [fakeScenario({ id: 'sc-1', code: 'ROAD-01' })] })
})

it('搜索结果定位场景，变更筛选条件只拉场景列表，缺少记录不沿用旧详情', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scenarios', component: ScenariosView },
    { path: '/sim-workstation', component: { template: '<div />' } },
  ] })
  await router.push('/scenarios?select=sc-1')
  const wrapper = mount(ScenariosView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  expect(wrapper.get('.page-title').text()).toBe('场景库')
  expect(wrapper.get('[data-testid="scenarios-detail"]').text()).toContain('Urban Intersection')
  const editor = wrapper.get('[data-testid="scenarios-open-workstation"]')
  expect(editor.attributes('href')).toBe('/scenario-editor')
  expect(editor.attributes('target')).toBe('_blank')
  const search = wrapper.get('input[aria-label="搜索场景"]')
  await search.setValue('unknown')
  expect(wrapper.find('[data-testid="scenarios-detail"]').exists()).toBe(false)
  await search.setValue('road-01')
  expect(wrapper.get('[data-testid="scenarios-detail"]').text()).toContain('Urban Intersection')
  expect(api.listScenarios).toHaveBeenCalledTimes(1)
  const filter = wrapper.findAllComponents(AwSelect)[1]
  filter.vm.$emit('update:modelValue', 'active')
  filter.vm.$emit('change', 'active')
  await flushPromises()
  expect(api.listScenarios).toHaveBeenLastCalledWith({ status: 'active' })
  expect(api.listProjects).toHaveBeenCalledTimes(1)
  await router.push('/scenarios?select=missing')
  await flushPromises()
  expect(wrapper.text()).toContain('未找到对应的场景')
  expect(wrapper.find('[data-testid="scenarios-detail"]').exists()).toBe(false)
  expect(api.updateScenario).not.toHaveBeenCalled()
  wrapper.unmount()
})
