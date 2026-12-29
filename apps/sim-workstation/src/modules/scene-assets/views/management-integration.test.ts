import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import SceneAssetsView from './SceneAssetsView.vue'
import { sceneAssetsApi } from '../api/index'
import { sceneAssetManagement } from '../api/management'

vi.mock('../api/index', () => ({ sceneAssetsApi: { catalog: vi.fn(), resolve: vi.fn() } }))
vi.mock('../api/management', () => ({ sceneAssetManagement: {
  scenario: vi.fn(), projects: vi.fn(), updateScenario: vi.fn(), resource: vi.fn(),
  updateResource: vi.fn(), deleteResource: vi.fn(), exportResource: vi.fn(), createResource: vi.fn(), importResource: vi.fn(),
} }))
const boundary = { engineVerified: false, productionAccepted: false,
  readiness: { ready: false, reason: 'catalog-only-not-execution-preflight' } }
const item = { source: 'resource', id: 'software-sensor', name: '软件传感器', version: 2, versions: [1, 2],
  kind: 'sensor', status: 'active', ...boundary }
const catalog = { contractVersion: 'aw-hil.scene-assets-catalog/1', items: [item], offset: 0, limit: 50, total: 1, hasMore: false, productionAccepted: false }
const resource = { id: item.id, type: 'sensor', name: item.name, version: 2, config: { sensorType: 'camera' },
  capabilities: { sensorType: 'camera', carla: 'supported' }, history: [], referenceCount: 0, referencedBy: [] }
let wrapper: ReturnType<typeof mount> | undefined, currentRouter: ReturnType<typeof createRouter>
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(catalog as any)
  vi.mocked(sceneAssetsApi.resolve).mockResolvedValue({ contractVersion: 'aw-hil.scene-assets-reference/1',
    source: item.source, id: item.id, version: 2, record: resource, ...boundary } as any)
  vi.mocked(sceneAssetManagement.resource).mockResolvedValue(resource as any)
})
afterEach(() => { wrapper?.unmount(); wrapper = undefined })
async function setup() {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scene-assets', component: SceneAssetsView }, { path: '/', component: { template: '<div />' } },
    { path: '/scenario-editor', component: { template: '<div />' } },
  ] })
  currentRouter = router
  await router.push('/scene-assets'); await router.isReady()
  wrapper = mount(SceneAssetsView, { global: { plugins: [router] } }); await flushPromises()
  return wrapper
}

it('真实资源编辑成功后解除写入锁并刷新目录，不因busy事件次序跳过刷新', async () => {
  const view = await setup()
  await view.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(view.text()).toContain('CARLA 支持')
  let finish!: (value: any) => void
  vi.mocked(sceneAssetManagement.updateResource).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  await view.get('[aria-label="资源名称"]').setValue('新名称')
  await view.get('.record-form form').trigger('submit'); await flushPromises()
  expect((view.get('[aria-label="关闭档案详情"]').element as HTMLButtonElement).disabled).toBe(true)
  expect((view.get('[aria-label="档案来源"]').element as HTMLSelectElement).disabled).toBe(true)
  await currentRouter.push('/')
  expect(currentRouter.currentRoute.value.path).toBe('/scene-assets')
  finish({ ...resource, name: '新名称', version: 3 }); await flushPromises()
  expect(sceneAssetManagement.updateResource).toHaveBeenCalledWith(item.id,
    { name: '新名称', config: { sensorType: 'camera' }, expectedVersion: 2 })
  expect(sceneAssetsApi.catalog).toHaveBeenCalledTimes(2)
  expect(view.find('[data-testid="reference-detail"]').exists()).toBe(false)
})

it('真实新建登记成功后关闭表单并刷新统一目录，保留原创建API', async () => {
  const view = await setup()
  await view.get('[data-testid="new-resource"]').trigger('click'); await flushPromises()
  await view.get('[aria-label="新资源类型"]').setValue('sensor')
  await view.get('[aria-label="新资源名称"]').setValue('新增软件传感器')
  await view.get('[aria-label="新资源配置 JSON"]').setValue('{"sensorType":"camera"}')
  vi.mocked(sceneAssetManagement.createResource).mockResolvedValue(resource as any)
  await view.get('.record-form form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.createResource).toHaveBeenCalledWith({ type: 'sensor', name: '新增软件传感器', config: { sensorType: 'camera' } })
  expect(sceneAssetsApi.catalog).toHaveBeenCalledTimes(2)
  expect(view.find('[aria-label="资源档案登记"]').exists()).toBe(false)
})
