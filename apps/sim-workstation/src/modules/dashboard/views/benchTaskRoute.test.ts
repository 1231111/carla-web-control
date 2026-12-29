import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import BenchTaskComposer from './BenchTaskComposer.vue'

vi.mock('../models/useBenchTransaction', async () => {
  const { ref } = await import('vue')
  return { useBenchTransaction: () => ({ task: ref(), taskId: ref('software-task'), run: ref({ id: 'software-run' }),
    active: ref(true), checked: ref(), error: ref(''), busy: ref(false), uncertain: ref(),
    reset: vi.fn(), persist: vi.fn(), restore: vi.fn(), preflight: vi.fn(), create: vi.fn(), reconcile: vi.fn() }) }
})
it('任务绑定成功后的运行控制动作使用当前工作站控制面板，点击后关闭配置', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: { template: '<div />' } }, { path: '/tasks', component: { template: '<div />' } },
  ] })
  await router.push('/'); await router.isReady()
  const wrapper = mount(BenchTaskComposer, { props: { mode: 'single-ai', cards: [
    { title: '场景', message: '版本', value: '待选择', to: 'scenarios' },
  ] }, global: { plugins: [createPinia(), router], stubs: {
    ElDialog: { props: ['modelValue'], template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>' },
    VehiclePreview3D: true, TrafficEvidence: true,
  } } })
  wrapper.vm.open(); await flushPromises()
  const control = wrapper.findAll('a').find(link => link.text() === '打开运行控制 →')!
  expect(control.attributes('href')).toBe('/?panel=control')
  await control.trigger('click'); await flushPromises()
  expect(router.currentRoute.value.fullPath).toBe('/?panel=control')
  expect(wrapper.find('[data-testid="bench-task"]').exists()).toBe(false)
  wrapper.unmount()
})
