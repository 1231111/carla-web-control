import { beforeEach, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeAlgorithm } from '../../../test-helpers'
import AlgorithmCenterView from './AlgorithmCenterView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: { listAlgorithms: vi.fn(), healthCheckAlgorithm: vi.fn(), createAlgorithm: vi.fn() },
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
beforeEach(() => vi.clearAllMocks())

async function mountCenter(path = '/algorithms') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/algorithms', component: AlgorithmCenterView },
      { path: '/tasks', component: { template: '<div />' } },
    ],
  })
  vi.mocked(api.listAlgorithms).mockResolvedValue({
    algorithms: [
      fakeAlgorithm(),
      fakeAlgorithm({ id: 'alg-2', name: '巡航控制算法', type: 'control', protocol: 'process' }),
    ],
  })
  await router.push(path)
  const wrapper = mount(AlgorithmCenterView, {
    global: { plugins: [createPinia(), router, ElementPlus] },
    attachTo: document.body,
  })
  await flushPromises()
  return { wrapper, router }
}

it('类型筛选条过滤列表，不再有静态卡片墙', async () => {
  const { wrapper } = await mountCenter()
  expect(wrapper.find('.type-card').exists()).toBe(false)
  expect(wrapper.text()).toContain('演示感知算法')
  expect(wrapper.text()).toContain('巡航控制算法')
  await wrapper.get('[data-testid="filter-control"]').trigger('click')
  expect(wrapper.text()).not.toContain('演示感知算法')
  expect(wrapper.text()).toContain('巡航控制算法')
  expect(wrapper.get('[data-testid="filter-control"]').text()).toContain('1')
  wrapper.unmount()
})

it('注册弹窗先选类型：未接入禁用，契约出入参随选择展示', async () => {
  const { wrapper } = await mountCenter()
  await wrapper.get('[data-testid="algorithms-new"]').trigger('click')
  await flushPromises()
  const perception = wrapper.get('[data-testid="pick-perception"]')
  expect((perception.element as HTMLButtonElement).disabled).toBe(true)
  expect(wrapper.get('[data-testid="contract-note"]').text()).toContain('油门 / 刹车 / 方向')
  wrapper.unmount()
})

it('绑定任务跳转任务页并预选算法版本', async () => {
  const { wrapper, router } = await mountCenter()
  await wrapper.get('[data-testid="bind-alg-2"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/tasks')
  expect(router.currentRoute.value.query.algorithmId).toBe('alg-2')
  wrapper.unmount()
})

it('搜索深链只定位详情，缺失身份明确提示，不自动试运行或重复加载', async () => {
  const { wrapper, router } = await mountCenter('/algorithms?select=missing')
  expect(wrapper.text()).toContain('未找到对应的算法模型')
  await router.push('/algorithms?select=alg-1'); await flushPromises()
  expect(document.body.querySelector('[data-testid="algorithms-detail"]')?.textContent).toContain('感知')
  expect(wrapper.text()).not.toContain('未找到对应的算法模型')
  expect(api.listAlgorithms).toHaveBeenCalledTimes(1)
  expect(api.healthCheckAlgorithm).not.toHaveBeenCalled()
  wrapper.unmount()
})
