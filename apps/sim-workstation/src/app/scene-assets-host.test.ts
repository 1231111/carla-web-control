import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import SceneAssetsView from '../modules/scene-assets/views/SceneAssetsView.vue'
import { sceneAssetsApi } from '../modules/scene-assets/api/index'
import { sceneAssetManagement } from '../modules/scene-assets/api/management'
import type { AssetCatalog, AssetCatalogItem } from '../modules/scene-assets/contracts/index'
import { fakeProject, fakeResourceDetail, fakeScenarioDetail } from '../test-helpers'

vi.mock('../modules/scene-assets/api/index', () => ({ sceneAssetsApi: { catalog: vi.fn(), resolve: vi.fn() } }))
vi.mock('../modules/scene-assets/api/management', () => ({ sceneAssetManagement: {
  scenario: vi.fn(), projects: vi.fn(), resource: vi.fn(), updateScenario: vi.fn(),
} }))
const readiness = { ready: false, reason: 'catalog-only-not-execution-preflight' } as const
const scenario = fakeScenarioDetail({ code: 'urban', projectId: 'proj-1', status: 'active' })
const resource = fakeResourceDetail()
const scene: AssetCatalogItem = { source: 'scenario', id: scenario.id, version: 'ver-1', versions: ['ver-1'],
  name: scenario.name, kind: 'scene', status: 'active', engineVerified: false, productionAccepted: false, readiness }
const vehicle: AssetCatalogItem = { ...scene, source: 'resource', id: resource.id, name: resource.name,
  version: 1, versions: [1], kind: 'vehicle' }
const page = (items: AssetCatalogItem[]): AssetCatalog => ({ contractVersion: 'aw-hil.scene-assets-catalog/1',
  items, offset: 0, limit: 50, total: items.length, hasMore: false, productionAccepted: false })
const mounted: ReturnType<typeof mount>[] = []

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(sceneAssetManagement.scenario).mockResolvedValue(scenario)
  vi.mocked(sceneAssetManagement.projects).mockResolvedValue({ projects: [fakeProject()] })
  vi.mocked(sceneAssetManagement.resource).mockResolvedValue(resource)
  vi.mocked(sceneAssetsApi.resolve).mockImplementation(async reference => ({
    ...reference, contractVersion: 'aw-hil.scene-assets-reference/1', readiness,
    record: (reference.source === 'scenario' ? scenario : resource) as unknown as Record<string, unknown>,
    engineVerified: false, productionAccepted: false,
  }))
})
afterEach(() => mounted.splice(0).forEach(wrapper => wrapper.unmount()))

async function render(items: AssetCatalogItem[] = [scene]) {
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(page(items))
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scene-assets', component: SceneAssetsView },
    { path: '/scenario-editor', component: { template: '<div />' } },
    { path: '/', component: { template: '<div />' } },
  ] })
  await router.push('/scene-assets'); await router.isReady()
  const wrapper = mount(SceneAssetsView, { global: { plugins: [router, ElementPlus] } })
  mounted.push(wrapper); await flushPromises()
  return wrapper
}

it('旧场景列表行为迁入中心：名称搜索、项目/编码/状态回读与精确制作链接', async () => {
  const wrapper = await render()
  expect(wrapper.text()).toContain('Urban Intersection')
  await wrapper.get('[aria-label="搜索当前页档案"]').setValue('missing')
  expect(wrapper.findAll('[data-testid="catalog-row"]')).toHaveLength(0)
  await wrapper.get('[aria-label="搜索当前页档案"]').setValue('Urban')
  await wrapper.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(wrapper.get('[aria-label="所属项目"]').element).toHaveProperty('value', 'proj-1')
  expect(wrapper.get('[aria-label="场景编码"]').element).toHaveProperty('value', 'urban')
  expect(wrapper.get('[aria-label="场景状态"]').element).toHaveProperty('value', 'active')
  expect(wrapper.text()).toContain('演示项目')
  expect(wrapper.get('[data-testid="reference-editor"]').attributes('href'))
    .toBe('/scenario-editor?scenarioId=sc-1&versionId=ver-1')
  expect(wrapper.get('[data-testid="reference-workstation"]').attributes('href')).toBe('/?panel=control')
  expect(wrapper.text()).toContain('手动选择并核对')
})

it('原生捕获场景迁移后仍禁止进入草稿编辑器', async () => {
  const native = fakeScenarioDetail({ snapshotSchemaVersion: 'carla-native-bind-existing/1.0' })
  vi.mocked(sceneAssetsApi.resolve).mockResolvedValue({ ...scene, contractVersion: 'aw-hil.scene-assets-reference/1',
    record: native as unknown as Record<string, unknown> })
  const wrapper = await render()
  await wrapper.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(wrapper.find('[data-testid="reference-editor"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('不进入草稿编辑器')
})

it('资源名称、真实模型能力与空态仍可核对，不生成示例资源', async () => {
  const wrapper = await render([vehicle])
  expect(wrapper.text()).toContain('演示车辆资源')
  await wrapper.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(wrapper.text()).toContain('轿车')
  expect(wrapper.text()).toContain('仅场景编辑预览')
  const empty = await render([])
  expect(empty.get('[data-testid="catalog-empty"]').text()).toContain('当前筛选尚无档案')
  expect(empty.findAll('[data-testid="catalog-row"]')).toHaveLength(0)
})
