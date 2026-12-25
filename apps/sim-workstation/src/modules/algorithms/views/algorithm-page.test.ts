import { expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeAlgorithm } from '../../../test-helpers'
import AlgorithmsView from './AlgorithmsView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: { listAlgorithms: vi.fn(), healthCheckAlgorithm: vi.fn() } }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

it('搜索定位算法仅切换详情，不触发健康检查或重复加载', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/algorithms', component: AlgorithmsView }] })
  vi.mocked(api.listAlgorithms).mockResolvedValue({ algorithms: [fakeAlgorithm()] })
  await router.push('/algorithms?select=missing')
  const wrapper = mount(AlgorithmsView, { global: { plugins: [createPinia(), router, ElementPlus] } })
  await flushPromises()
  expect(wrapper.text()).toContain('未找到对应的算法模型')
  await router.push('/algorithms?select=alg-1')
  await flushPromises()
  expect(wrapper.get('[data-testid="algorithms-detail"]').text()).toContain('演示感知算法')
  expect(wrapper.text()).not.toContain('未找到对应的算法模型')
  expect(api.listAlgorithms).toHaveBeenCalledTimes(1)
  expect(api.healthCheckAlgorithm).not.toHaveBeenCalled()
  wrapper.unmount()
})
