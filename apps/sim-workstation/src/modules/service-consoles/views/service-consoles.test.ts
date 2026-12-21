import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import ServiceConsoleView from './ServiceConsoleView.vue'
import { SERVICE_DEFINITIONS, servicePath } from '../models/services'
import { router } from '../../../router'

vi.mock('../../dashboard/views/VehiclePreview3D.vue', () => ({
  default: { template: '<div data-testid="vehicle-preview-stub" />' },
}))

function mountService(serviceId: (typeof SERVICE_DEFINITIONS)[number]['id']) {
  const memoryRouter = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/services/:id', component: ServiceConsoleView },
      { path: '/:pathMatch(.*)*', component: { template: '<div />' } },
    ],
  })
  return mount(ServiceConsoleView, {
    props: { serviceId },
    attachTo: document.body,
    global: { plugins: [memoryRouter, ElementPlus] },
  })
}

describe('工业级服务运行台', () => {
  it('七个服务均有独立路由、落位、通信与能力清单', () => {
    expect(SERVICE_DEFINITIONS.map(service => service.title)).toEqual([
      '管理服务', '场景编辑服务', '仿真运行服务', '算法运行服务',
      '云控调度服务', '数据存储归档服务', '资源监控服务',
    ])
    for (const service of SERVICE_DEFINITIONS) {
      const route = router.resolve(servicePath(service.id))
      expect(route.name).toBe(`service-${service.id}`)
      expect(route.meta.title).toBe(service.title)
      expect(service.node.length).toBeGreaterThan(0)
      expect(service.flows.length).toBeGreaterThan(1)
      expect(service.operations).toHaveLength(4)
      expect(service.currentState).not.toContain('生产验收通过')
    }
  })

  it.each(SERVICE_DEFINITIONS.map(service => [service.id, service.title] as const))(
    '%s 页面显示工具轨、主视口与检查器',
    (serviceId, title) => {
      const wrapper = mountService(serviceId)
      expect(wrapper.get(`[data-testid="service-console-${serviceId}"]`).text()).toContain(title)
      expect(wrapper.findAll('.rail-item')).toHaveLength(7)
      expect(wrapper.find('.viewport').exists()).toBe(true)
      expect(wrapper.find('.inspector').exists()).toBe(true)
      expect(wrapper.findAll('.operation-row')).toHaveLength(4)
      wrapper.unmount()
    },
  )

  it('能力筛选与详情弹窗可用，未接入状态如实显示', async () => {
    const wrapper = mountService('algorithm')
    const offline = wrapper.findAll('.state-filters button')
      .find(button => button.text() === '未接入')!
    await offline.trigger('click')
    expect(wrapper.findAll('.operation-row')).toHaveLength(3)
    await wrapper.findAll('.operation-row')[0].trigger('click')
    expect(document.body.textContent).toContain('感知与定位')
    expect(document.body.textContent).toContain('执行链未接入')
    wrapper.unmount()
  })
})
