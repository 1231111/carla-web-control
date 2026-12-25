import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import { fakeManagedResource, fakeResourceDetail } from '../../../test-helpers'
import { AwDialog, AwInput, AwSelect, AwTable } from '../../../shared/components'
import { useResourceLibraryStore } from '../stores/resourceLibrary'
import ResourceLibraryView from './ResourceLibraryView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: {
  listResources: vi.fn(), getResource: vi.fn(), createResource: vi.fn(),
  updateResource: vi.fn(), deleteResource: vi.fn(), exportResource: vi.fn(), importResource: vi.fn(),
} }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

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
    expect(wrapper.find('.page-title').text()).toBe('车辆档案（只读）')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).toContain('车辆A')
    expect(wrapper.find('[data-testid="resources-panel"]').text()).not.toContain('传感器B')
    expect(wrapper.find('.el-tabs').exists()).toBe(false)
    expect(wrapper.find('[data-testid="resources-new"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="resources-import-open"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="vehicle-readonly-note"]').text()).toContain('仿真工作站内配置')
    wrapper.unmount()
  })

  it('类型切换清除旧选中及编辑表单，晚到的详情不能恢复旧车', async () => {
    const wrapper = setup('vehicle')
    await flushPromises()
    const store = useResourceLibraryStore()
    store.select('vehicle-a')
    await flushPromises()
    expect(wrapper.find('[data-testid="resources-edit"]').exists()).toBe(false)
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
    await wrapper.findAll('.el-tabs__item')[2].trigger('click')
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

describe('车辆物理参数登记', () => {
  const native = {
    schemaVersion: 'aw-hil.vehicle-physics/1', sha256: 'a'.repeat(64),
    source: { kind: 'carla-native', engineVersion: '1.0', blueprintId: 'vehicle.test.fixture',
      gatewayId: 'e92927b1-c2b6-49f1-bdb9-10560c476e19', worldId: '18446744073709551615',
      actorId: 99, frameStart: 15, frameEnd: 16, observedAt: '2026-01-01T00:00:00Z' },
    massKg: 1590, wheelbaseM: 2.81, centerOfMassSettingM: { x: 0, y: 0, z: -0.1 },
    wheels: ['RR', 'RL', 'FL', 'FR'].map((position, i) => ({
      position, maxSteerAngleDeg: i < 2 ? 0 : 42, steeringEnabled: i >= 2,
      frictionMultiplier: i === 0 ? null : i,
    })),
  }
  const reference = {
    ...native, sha256: 'b'.repeat(64), centerOfMassSettingM: null, centerOfMassM: { x: 1.5, y: 0, z: 0.46 },
    wheels: native.wheels.map(wheel => ({ ...wheel, frictionMultiplier: null })),
    source: { kind: 'reference', documentId: 'test-report', documentSha256: 'c'.repeat(64),
      blueprintId: 'vehicle.test.fixture', tirePressureKPa: 230, tireTemperatureC: 0, escEnabled: false },
  }
  const config = { model: 'carla-vehicle', physicsProfile: native }
  const car = fakeManagedResource({ ...vehicle, version: 2, config,
    history: [{ version: 1, config: { ...config, physicsProfile: { ...native, massKg: 1500, sha256: 'd'.repeat(64) } } }] })
  async function selectCar(record = car) {
    vi.mocked(api.listResources).mockResolvedValueOnce({ resources: [record] })
    const wrapper = setup('vehicle')
    await flushPromises()
    useResourceLibraryStore().select(record.id)
    await flushPromises()
    return wrapper
  }

  it('按轮位对应四轮数据，区分零、关闭与缺测，切换历史版本保持当前资源不变', async () => {
    const wrapper = await selectCar()
    const section = wrapper.get('[data-testid="vehicle-physics"]')
    expect(section.text()).toContain('未应用到车辆，未完成实车标定')
    expect(section.text()).toContain('轴距（轮心几何估算）2.81 m')
    expect(section.text()).toContain('Z -0.1 m')
    expect(section.text()).toContain('15 – 16')
    expect(section.text()).toContain('世界 ID18446744073709551615')
    expect(section.get('.hash').text()).toContain(native.sha256)
    const rows = section.findComponent(AwTable).props('data')
    expect(rows).toContainEqual({ label: '轮胎摩擦倍率', FL: '2', FR: '3', RL: '1', RR: '缺测' })
    expect(rows).toContainEqual({ label: '最大转角 (°)', FL: '42', FR: '42', RL: '0', RR: '0' })
    expect(rows).toContainEqual({ label: '转向', FL: '启用', FR: '启用', RL: '关闭', RR: '关闭' })
    section.findComponent(AwSelect).vm.$emit('update:modelValue', 1)
    await flushPromises()
    expect(section.text()).toContain('历史版本仅供核对')
    expect(section.text()).toContain('1500 kg')
    expect(section.text()).not.toContain(native.sha256)
    expect(useResourceLibraryStore().selected?.config).toEqual(config)
    const carB = { ...car, id: 'vehicle-b', config: { ...config, physicsProfile: reference }, history: [] }
    useResourceLibraryStore().items.push(carB)
    useResourceLibraryStore().select(carB.id)
    await flushPromises()
    const refSection = wrapper.get('[data-testid="vehicle-physics"]')
    expect(refSection.text()).toContain('来源待核验')
    expect(refSection.text()).toContain('参考重心（后轴中心地面投影为原点）')
    expect(refSection.text()).toContain('胎压230 kPa')
    expect(refSection.text()).toContain('胎温0 °C')
    expect(refSection.get('.hash').text()).toContain(reference.source.documentSha256)
    expect(refSection.findComponent(AwTable).props('data')).toContainEqual(
      expect.objectContaining({ label: '轮胎摩擦倍率', RR: '不适用' }))
    wrapper.unmount()
  })

  it('无档案的旧资源保留原 JSON，缺失与未知格式不会被当作当前有效档案', async () => {
    const wrapper = await selectCar(vehicle)
    expect(wrapper.get('.p16-json').text()).toContain('sedan')
    expect(wrapper.find('[data-testid="vehicle-physics"]').exists()).toBe(false)
    const store = useResourceLibraryStore()
    store.items = [{ ...car, config: vehicle.config }]
    await flushPromises()
    expect(wrapper.get('[data-testid="vehicle-physics"]').text()).toContain('本版本未登记物理参数')
    store.items = [{ ...car, config: { physicsProfile: { ...native, schemaVersion: 'unknown' } } }]
    await flushPromises()
    expect(wrapper.get('[data-testid="vehicle-physics"]').text()).toContain('无法识别物理参数格式或来源')
    expect(wrapper.get('[data-testid="vehicle-physics"]').findComponent(AwTable).exists()).toBe(false)
    wrapper.unmount()
  })

  it('车辆档案只读：无新建/导入/编辑/删除入口，动力学配置在仿真工作站', async () => {
    const wrapper = await selectCar()
    expect(wrapper.find('[data-testid="resources-new"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="resources-import-open"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="resources-edit"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="resources-delete"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="vehicle-readonly-note"]').text()).toContain('仿真工作站内配置')
    wrapper.unmount()
  })

  async function openImport() {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('[data-testid="resources-import-open"]').trigger('click')
    const dialog = wrapper.findAllComponents(AwDialog).find(d => d.props('title') === '导入资源')!
    const file = dialog.get('[data-testid="resources-import-file"]')
    async function read(text: () => Promise<string>, size = 1024) {
      Object.defineProperty(file.element, 'files', { configurable: true, value: [{ size, text }] })
      await file.trigger('change')
      await flushPromises()
    }
    return { wrapper, dialog, read }
  }

  it('本地文件需核对确认后导入，保留封装和摘要，晚到的文件不覆盖新选择', async () => {
    const { wrapper, dialog, read } = await openImport()
    let resolve!: (value: string) => void
    await read(() => new Promise(done => { resolve = done }))
    dialog.vm.$emit('confirm')
    expect(api.importResource).not.toHaveBeenCalled()
    const body = { resource: { type: 'vehicle', name: car.name, config } }
    await read(async () => JSON.stringify(body))
    resolve(JSON.stringify(vehicle))
    await flushPromises()
    expect(dialog.findComponent(AwInput).props('modelValue')).toBe(JSON.stringify(body))
    expect(api.importResource).not.toHaveBeenCalled()
    vi.mocked(api.importResource).mockResolvedValueOnce(car)
    dialog.vm.$emit('confirm')
    await flushPromises()
    expect(api.importResource).toHaveBeenCalledWith(body)
    expect(dialog.props('modelValue')).toBe(false)
    wrapper.unmount()
  })

  it('文件过大、读取失败或关闭弹窗后才读完均不应提交旧内容', async () => {
    const { wrapper, dialog, read } = await openImport()
    const text = async () => JSON.stringify(vehicle)
    await read(text)
    await read(text, 2 * 1024 * 1024 + 1)
    dialog.vm.$emit('confirm')
    await read(text)
    await read(async () => { throw new Error('读取失败') })
    dialog.vm.$emit('confirm')
    let resolve!: (value: string) => void
    await read(() => new Promise(done => { resolve = done }))
    dialog.vm.$emit('update:modelValue', false)
    await flushPromises()
    await wrapper.get('[data-testid="resources-import-open"]').trigger('click')
    resolve(await text())
    await flushPromises()
    expect(dialog.findComponent(AwInput).props('modelValue')).toBe('')
    dialog.vm.$emit('confirm')
    await flushPromises()
    expect(api.importResource).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('搜索、空状态与跨页上下文', () => {
  async function setupRouted(url: string) {
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/resource-library', component: ResourceLibraryView },
      { path: '/', component: { template: '<div />' } },
    ] })
    await router.push(url)
    const wrapper = mount(ResourceLibraryView, {
      global: { plugins: [createPinia(), router, ElementPlus] },
    })
    await flushPromises()
    return { router, wrapper }
  }

  it('搜索过滤名称/能力，无结果给清除搜索下一步，计数如实', async () => {
    const { wrapper } = await setupRouted('/resource-library')
    const search = wrapper.get('input[aria-label="搜索资源"]')
    await search.setValue('传感器B')
    expect(wrapper.get('[data-testid="resources-panel"]').text()).toContain('筛选后 1 项')
    expect(wrapper.get('[data-testid="resources-panel"]').text()).not.toContain('车辆A')
    await search.setValue('不存在的东西')
    expect(wrapper.get('[data-testid="resources-empty"]').text()).toContain('没有匹配的资源')
    await wrapper.get('[data-testid="resources-empty-clear"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="resources-panel"]').text()).toContain('车辆A')
    expect(wrapper.get('[data-testid="resources-pick-hint"]').text()).toContain('点选一行')
    wrapper.unmount()
  })

  it('深链 select 定位资源，详情主操作带 resourceId 去工作站；页签写回 URL', async () => {
    vi.mocked(api.getResource).mockResolvedValue(fakeResourceDetail({ ...sensor }))
    const { router, wrapper } = await setupRouted('/resource-library?select=sensor-b')
    expect(wrapper.get('[data-testid="resources-detail"]').text()).toContain('传感器B')
    expect(wrapper.get('[data-testid="resources-detail-workstation"]').attributes('href'))
      .toBe('/?resourceId=sensor-b&resourceType=sensor')
    await wrapper.findAll('.el-tabs__item')[1].trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.tab).toBe('vehicle')
    expect(wrapper.get('[data-testid="resources-to-workstation"]').attributes('href'))
      .toBe('/?resourceType=vehicle')
    expect(wrapper.find('[data-testid="resources-new"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('深链 select 找不到资源如实提示，不沿用旧详情；空库给新建/导入', async () => {
    const { wrapper } = await setupRouted('/resource-library?select=missing')
    expect(wrapper.get('[data-testid="resources-select-notice"]').text()).toContain('未找到对应的资源')
    expect(wrapper.find('[data-testid="resources-detail"]').exists()).toBe(false)
    wrapper.unmount()
    vi.mocked(api.listResources).mockResolvedValue({ resources: [] })
    const empty = setup()
    await flushPromises()
    expect(empty.get('[data-testid="resources-empty"]').text()).toContain('暂无资源')
    expect(empty.find('[data-testid="resources-empty-new"]').exists()).toBe(true)
    expect(empty.find('[data-testid="resources-empty-import"]').exists()).toBe(true)
    empty.unmount()
  })
})
