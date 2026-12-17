import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
import { fakeMonitoring } from '../../../test-helpers'
import ResourcesView from './ResourcesView.vue'

const wrappers: VueWrapper[] = []
async function mountPage(): Promise<VueWrapper> {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:path(.*)*', component: { template: '<div />' } }],
  })
  await router.push('/resources')
  const wrapper = mount(ResourcesView, { global: { plugins: [pinia, router, ElementPlus] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount())
  vi.restoreAllMocks()
})

describe('资源监控空状态与下一步', () => {
  it('引擎未连接与无 GPU 如实说明并给下一步，不重复 GPU 摘要', async () => {
    vi.spyOn(api, 'getMonitoring').mockResolvedValue(fakeMonitoring())
    const wrapper = await mountPage()
    expect(wrapper.get('[data-testid="monitoring-engine-next"]').text()).toContain('引擎未连接')
    expect(wrapper.get('[data-testid="monitoring-gpu-next"]').text()).toContain('nvidia-smi')
    expect(wrapper.text()).not.toContain('GPU 摘要')
    expect(wrapper.findAll('a').some((a) => a.attributes('href') === '/tasks')).toBe(true)
  })

  it('查询失败时空状态给重新查询入口', async () => {
    vi.spyOn(api, 'getMonitoring').mockRejectedValue(new Error('后端未启动'))
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('暂无监控数据')
    expect(wrapper.get('[data-testid="monitoring-error"]').text()).toContain('后端未启动')
    expect(wrapper.find('[data-testid="monitoring-retry"]').exists()).toBe(true)
  })
})
