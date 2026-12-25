import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { api } from '../api/index'
import {
  fakeArchiveRecord, fakeCatalogEntry, fakeDataCenterOverview, fakeExportJob, fakeLineage,
} from '../../../test-helpers'
import { AwInput } from '../../../shared/components'
import { useDataCenterStore } from '../stores/dataCenter'
import DataCenterView from './DataCenterView.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: {
  getDataCenterOverview: vi.fn(), listCatalog: vi.fn(), getLineage: vi.fn(),
  listArchivePolicies: vi.fn(), createArchivePolicy: vi.fn(), deleteArchivePolicy: vi.fn(),
  listArchives: vi.fn(), archiveRun: vi.fn(), deleteArchive: vi.fn(),
  listExports: vi.fn(), createExport: vi.fn(), downloadExport: vi.fn(), deleteExport: vi.fn(),
  cleanupDataCenter: vi.fn(),
} }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.getDataCenterOverview).mockResolvedValue(fakeDataCenterOverview())
  vi.mocked(api.listCatalog).mockResolvedValue({
    entries: [fakeCatalogEntry({ runId: 'run-A', taskId: 'task-9' })],
    total: 1, limit: 50, offset: 0,
  })
  vi.mocked(api.listArchivePolicies).mockResolvedValue({ archivePolicies: [], total: 0 })
  vi.mocked(api.listArchives).mockResolvedValue({
    archives: [fakeArchiveRecord({ runId: 'run-A', taskId: 'task-9' })],
    total: 1, limit: 50, offset: 0,
  })
  vi.mocked(api.listExports).mockResolvedValue({
    exports: [fakeExportJob({ scope: { runId: 'run-A' } })],
    total: 1, limit: 50, offset: 0,
  })
  vi.mocked(api.getLineage).mockResolvedValue(fakeLineage({ runId: 'run-A' }))
})
afterEach(() => { document.body.innerHTML = '' })

function dataRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: ['data-center', 'reports', 'tasks'].map((name) => ({
      path: '/' + name, component: DataCenterView, meta: { module: name },
    })),
  })
}

describe('05 查看成绩：数据中心上下文与空状态', () => {
  it('带 runId 进入：上下文条回报告/任务，导出与归档预填同一 Run，不自动导出或归档', async () => {
    const router = dataRouter()
    await router.push('/data-center?runId=run-A')
    const wrapper = mount(DataCenterView, {
      global: { plugins: [createPinia(), router, ElementPlus] },
    })
    await flushPromises()
    expect(api.listCatalog).toHaveBeenCalledWith({ runId: 'run-A', limit: 50 })
    expect(wrapper.get('[data-testid="data-next-report"]').attributes('href'))
      .toBe('/reports?runId=run-A')
    expect(wrapper.get('[data-testid="data-back-task"]').attributes('href'))
      .toBe('/tasks?select=task-9')
    expect(wrapper.get('[data-testid="data-show-all"]').attributes('href')).toBe('/data-center')
    const inputs = wrapper.findAllComponents(AwInput)
    const byPlaceholder = (text: string) =>
      inputs.find((i) => i.props('placeholder') === text)!
    expect(byPlaceholder('按 Run ID 过滤（可选）').props('modelValue')).toBe('run-A')
    expect(byPlaceholder('输入 Run ID').props('modelValue')).toBe('run-A')
    expect(byPlaceholder('Run ID（可选）').props('modelValue')).toBe('run-A')
    expect(byPlaceholder('输入终态 Run ID').props('modelValue')).toBe('run-A')
    expect(api.createExport).not.toHaveBeenCalled()
    expect(api.archiveRun).not.toHaveBeenCalled()
    expect(api.getLineage).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('选中编目条目可查关联链并跳报告/任务；选中归档与导出同样带上下文', async () => {
    const router = dataRouter()
    await router.push('/data-center?runId=run-A')
    const wrapper = mount(DataCenterView, {
      global: { plugins: [createPinia(), router, ElementPlus] },
    })
    await flushPromises()
    const store = useDataCenterStore()
    store.selectEntry(store.entries[0].id)
    store.selectArchive(store.archives[0].id)
    store.selectExport(store.exports[0].id)
    await flushPromises()
    const detail = wrapper.get('[data-testid="data-center-entry-detail"]')
    expect(detail.get('a[href="/reports?runId=run-A"]').text()).toContain('测评报告')
    expect(detail.get('a[href="/tasks?select=task-9"]').text()).toContain('回到测试任务')
    await wrapper.get('[data-testid="data-entry-lineage"]').trigger('click')
    await flushPromises()
    expect(api.getLineage).toHaveBeenCalledWith('run-A')
    const archiveLinks = wrapper.get('[data-testid="data-archive-links"]')
    expect(archiveLinks.find('a[href="/reports?runId=run-A"]').exists()).toBe(true)
    expect(archiveLinks.find('a[href="/tasks?select=task-9"]').exists()).toBe(true)
    expect(wrapper.findAll('a[href="/reports?runId=run-A"]').length).toBeGreaterThanOrEqual(3)
    wrapper.unmount()
  })

  it('加载失败在页首明示并可重新加载，不把失败伪装成暂无数据', async () => {
    vi.mocked(api.getDataCenterOverview).mockRejectedValueOnce(new Error('数据服务暂时不可用'))
    const wrapper = mount(DataCenterView, {
      global: { plugins: [createPinia(), ElementPlus] },
    })
    await flushPromises()
    expect(wrapper.get('[data-testid="data-center-error"]').text()).toContain('数据服务暂时不可用')
    expect(wrapper.text()).toContain('总览加载失败')
    expect(wrapper.text()).not.toContain('后端未连接或尚无编目记录')
    await wrapper.get('[data-testid="data-center-retry"]').trigger('click')
    await flushPromises()
    expect(api.getDataCenterOverview).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('筛选无记录时空状态给清除筛选下一步，清除后重新查询全部', async () => {
    const router = dataRouter()
    await router.push('/data-center?runId=run-none')
    vi.mocked(api.listCatalog)
      .mockResolvedValueOnce({ entries: [], total: 0, limit: 50, offset: 0 })
      .mockResolvedValueOnce({
        entries: [fakeCatalogEntry()], total: 1, limit: 50, offset: 0,
      })
    const wrapper = mount(DataCenterView, {
      global: { plugins: [createPinia(), router, ElementPlus] },
    })
    await flushPromises()
    expect(wrapper.get('[data-testid="data-center-catalog-empty"]').text()).toContain('该范围无记录')
    await wrapper.get('[data-testid="data-center-empty-clear"]').trigger('click')
    await flushPromises()
    expect(api.listCatalog).toHaveBeenLastCalledWith(expect.objectContaining({ limit: 50 }))
    expect(vi.mocked(api.listCatalog).mock.calls[vi.mocked(api.listCatalog).mock.calls.length - 1]?.[0]?.runId).toBeUndefined()
    expect(wrapper.find('[data-testid="data-center-catalog-empty"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
