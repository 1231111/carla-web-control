import { beforeEach, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { AwSelect } from '../../../shared/components'
import { fakeProject, fakeScenario } from '../../../test-helpers'
import ScenariosView from './ScenariosView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: { listProjects: vi.fn(), listScenarios: vi.fn(), updateScenario: vi.fn() } }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.listProjects).mockResolvedValue({ projects: [fakeProject()] })
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [fakeScenario({ id: 'sc-1', code: 'ROAD-01' })] })
})

it('搜索结果定位场景，变更筛选条件只拉场景列表，缺少记录不沿用旧详情', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scenarios', component: ScenariosView },
    { path: '/', component: { template: '<div />' } },
    { path: '/scenario-editor', component: { template: '<div />' } },
  ] })
  await router.push('/scenarios?select=sc-1')
  const wrapper = mount(ScenariosView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  expect(wrapper.get('.page-title').text()).toBe('场景库')
  expect(wrapper.get('[data-testid="scenarios-detail"]').text()).toContain('Urban Intersection')
  const editor = wrapper.get('[data-testid="scenarios-open-workstation"]')
  expect(editor.attributes('href')).toBe('/scenario-editor?scenarioId=sc-1')
  expect(wrapper.get('[data-testid="scenarios-to-workstation"]').attributes('href'))
    .toBe('/?scenarioId=sc-1')
  expect(wrapper.get('[data-testid="scenarios-new-editor"]').attributes('href')).toBe('/scenario-editor')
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

it('空库与筛选无结果都给下一步：去编辑出题 / 清除筛选；已归档不进工作站', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scenarios', component: ScenariosView },
    { path: '/', component: { template: '<div />' } },
    { path: '/scenario-editor', component: { template: '<div />' } },
  ] })
  await router.push('/scenarios')
  vi.mocked(api.listScenarios).mockResolvedValue({ scenarios: [] })
  const empty = mount(ScenariosView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  expect(empty.get('[data-testid="scenarios-empty"]').text()).toContain('场景库还是空的')
  expect(empty.get('[data-testid="scenarios-empty-editor"]').attributes('href')).toBe('/scenario-editor')
  empty.unmount()

  vi.mocked(api.listScenarios).mockResolvedValue({
    scenarios: [fakeScenario({ id: 'sc-old', name: '旧场景', status: 'archived', engine: 'DEMO' })],
  })
  const wrapper = mount(ScenariosView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  expect(wrapper.get('[data-testid="scenarios-pick-hint"]').text()).toContain('点选一行')
  expect(wrapper.text()).toContain('演示（未接引擎）')
  await wrapper.get('input[aria-label="搜索场景"]').setValue('不存在')
  expect(wrapper.get('[data-testid="scenarios-empty"]').text()).toContain('没有场景')
  await wrapper.get('[data-testid="scenarios-empty-clear"]').trigger('click')
  await flushPromises()
  expect(wrapper.find('[data-testid="scenarios-empty"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('旧场景')
  await router.push('/scenarios?select=sc-old')
  await flushPromises()
  expect(wrapper.find('[data-testid="scenarios-to-workstation"]').exists()).toBe(false)
  expect(wrapper.get('[data-testid="scenarios-archived-note"]').text()).toContain('已归档场景不进入测试')
  expect(wrapper.get('[data-testid="scenarios-open-workstation"]').attributes('href'))
    .toBe('/scenario-editor?scenarioId=sc-old')
  wrapper.unmount()
})
