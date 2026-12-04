import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../../../api'
import { fakeManagedResource, fakeResourceDetail } from '../../../test-helpers'
import { AwDialog, AwInput } from '../../../shared/components'
import { useResourceLibraryStore } from '../stores/resourceLibrary'
import ResourceLibraryView from './ResourceLibraryView.vue'

vi.mock('../../../api', () => ({ api: {
  listResources: vi.fn(), getResource: vi.fn(), createResource: vi.fn(),
  updateResource: vi.fn(), deleteResource: vi.fn(), exportResource: vi.fn(), importResource: vi.fn(),
} }))

const vehicle = fakeManagedResource({ id: 'vehicle-a', name: '车辆A' })
const sensor = fakeManagedResource({ id: 'sensor-b', name: '传感器B', type: 'sensor', config: { sensorType: 'camera' } })
function setup(resourceType?: 'vehicle' | 'sensor' | 'environment') {
  return mount(ResourceLibraryView, { props: { resourceType }, global: { plugins: [createPinia(), ElementPlus] } })
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.listResources).mockResolvedValue({ resources: [vehicle, sensor] })
})
afterEach(() => { document.body.innerHTML = '' })

describe('独立资源页面', () => {
  it('固定车辆页按类型查询并阻止混合返回数据跨页显示', async () => {
    const wrapper = setup('vehicle')
    await flushPromises()
    expect(api.listResources).toHaveBeenCalledWith('vehicle')
    expect(wrapper.find('.page-title').text()).toBe('车辆资源')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).toContain('车辆A')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).not.toContain('传感器B')
    expect(wrapper.find('.el-tabs').exists()).toBe(false)
    await wrapper.find('[data-testid="resources-new"]').trigger('click')
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建资源')!
    expect(dialog.find('[data-testid="resources-fixed-type"]').text()).toBe('车辆')
    wrapper.unmount()
  })

  it('类型切换清除旧选中及编辑表单，晚到的详情不能恢复旧车', async () => {
    const wrapper = setup('vehicle')
    await flushPromises()
    const store = useResourceLibraryStore()
    store.select('vehicle-a')
    await flushPromises()
    await wrapper.find('[data-testid="resources-edit"]').trigger('click')
    let resolveDetail!: (value: ReturnType<typeof fakeResourceDetail>) => void
    vi.mocked(api.getResource).mockReturnValueOnce(new Promise(resolve => { resolveDetail = resolve }))
    const pending = store.loadDetail('vehicle-a')
    await wrapper.setProps({ resourceType: 'sensor' })
    await flushPromises()
    resolveDetail(fakeResourceDetail({ ...vehicle }))
    await pending
    await flushPromises()
    expect(api.listResources).toHaveBeenLastCalledWith('sensor')
    expect(store.selectedId).toBeNull()
    expect(wrapper.find('[data-testid="resources-detail"]').exists()).toBe(false)
    expect(wrapper.findAllComponents(AwDialog).every(d => d.props('modelValue') === false)).toBe(true)
    expect(wrapper.find('[data-testid="resources-panel"]').text()).toContain('传感器B')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).not.toContain('车辆A')
    wrapper.unmount()
  })

  it('固定传感器页拒绝车辆JSON导入，避免在别的页面新建错误类型', async () => {
    const wrapper = setup('sensor')
    await flushPromises()
    await wrapper.find('[data-testid="resources-import-open"]').trigger('click')
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '导入资源')!
    const input = dialog.findComponent(AwInput)
    input.vm.$emit('update:modelValue', JSON.stringify({ resource: { type: 'vehicle', name: '错类型' } }))
    await flushPromises()
    dialog.vm.$emit('confirm')
    await flushPromises()
    expect(api.importResource).not.toHaveBeenCalled()
    expect(dialog.props('modelValue')).toBe(true)
    wrapper.unmount()
  })

  it('原资源库路由保留全部类型页签', async () => {
    const wrapper = setup()
    await flushPromises()
    expect(api.listResources).toHaveBeenCalledWith(undefined)
    expect(wrapper.find('.el-tabs').exists()).toBe(true)
    expect(wrapper.find('[data-testid="resources-panel"]').text()).toContain('车辆A')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).toContain('传感器B')
    wrapper.unmount()
  })

  it('资源页签进入同类型独立路由时仍关闭未提交表单', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.findAll('.el-tabs__item')[1].trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="resources-new"]').trigger('click')
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '新建资源')!
    expect(dialog.props('modelValue')).toBe(true)
    await wrapper.setProps({ resourceType: 'vehicle' })
    await flushPromises()
    expect(dialog.props('modelValue')).toBe(false)
    expect(wrapper.find('.el-tabs').exists()).toBe(false)
    expect(api.listResources).toHaveBeenLastCalledWith('vehicle')
    wrapper.unmount()
  })
})

describe('资源请求切页时序', () => {
  it('先发车辆请求后发传感器请求，旧列表晚到不能覆盖新页', async () => {
    const pinia = createPinia(); setActivePinia(pinia)
    const store = useResourceLibraryStore()
    let resolveVehicles!: (value: { resources: typeof vehicle[] }) => void
    vi.mocked(api.listResources).mockReturnValueOnce(new Promise(resolve => { resolveVehicles = resolve }))
    const pending = store.load('vehicle')
    vi.mocked(api.listResources).mockResolvedValueOnce({ resources: [sensor] })
    await store.load('sensor')
    resolveVehicles({ resources: [vehicle] })
    await pending
    expect(store.items.map(item => item.id)).toEqual(['sensor-b'])
    expect(store.typeFilter).toBe('sensor')
    expect(store.loading).toBe(false)
  })
})
