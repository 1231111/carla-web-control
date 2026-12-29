import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SceneAssetsView from './SceneAssetsView.vue'
import { sceneAssetsApi } from '../api/index'
import { examApi } from '../../algorithms/api/index'

vi.mock('../api/index', () => ({ sceneAssetsApi: { catalog: vi.fn(), resolve: vi.fn() } }))
vi.mock('../../algorithms/api/index', () => ({ examApi: { scenarioPreflight: vi.fn() } }))
vi.mock('./ScenarioMetadataForm.vue', () => ({ default: { template: '<div data-testid="scenario-metadata" />' } }))
vi.mock('./ResourceRecordActions.vue', () => ({ default: { template: '<div data-testid="resource-actions" />' } }))
vi.mock('./ResourceRegistrationForm.vue', () => ({ default: { template: '<div data-testid="resource-registration" />' } }))
const readiness = { ready: false, reason: 'catalog-only-not-execution-preflight' }
const item = (source: string, id: string, kind: string, version: string | number, name: string) => ({
  source, id, kind, version, name, versions: [version], status: 'active', readiness,
  engineVerified: false, productionAccepted: false,
})
const scene = item('scenario', 'scene-original', 'scene', 'version-exact', '路口考题')
const vehicle = item('resource', 'vehicle-original', 'vehicle', 3, '车辆动力学档案')
const actor = item('actor-asset', 'asset-original', 'pedestrian', 2, '行人制作资产')
const page = (items = [scene, vehicle, actor]) => ({ contractVersion: 'aw-hil.scene-assets-catalog/1',
  items, offset: 0, limit: 50, total: items.length, hasMore: false, productionAccepted: false })
const resolution = (reference: { source: string; id: string; version: string | number }) => ({
  contractVersion: 'aw-hil.scene-assets-reference/1', ...reference, record: { name: '原件版本', snapshot: {} },
  engineVerified: false, productionAccepted: false, readiness,
})
const wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => {
  vi.clearAllMocks(); vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(page() as any)
  vi.mocked(sceneAssetsApi.resolve).mockImplementation(async reference => resolution(reference) as any)
})
afterEach(() => { wrappers.splice(0).forEach(wrapper => wrapper.unmount()) })
async function setup(path = '/scene-assets') {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/scene-assets', component: SceneAssetsView },
    { path: '/scenario-editor', component: { template: '<div />' } },
    { path: '/ai-exam', component: { template: '<div />' } },
    { path: '/', component: { template: '<div />' } },
  ] })
  await router.push(path); await router.isReady()
  const wrapper = mount(SceneAssetsView, { attachTo: document.body, global: { plugins: [router] } })
  wrappers.push(wrapper); await flushPromises()
  return { wrapper, router }
}

it('同一归档列表展示多来源，制作与执行入口分开且不会写业务数据', async () => {
  const { wrapper } = await setup()
  expect(wrapper.findAll('[data-testid="catalog-row"]')).toHaveLength(3)
  expect(wrapper.text()).toContain('路口考题'); expect(wrapper.text()).toContain('行人制作资产')
  expect(wrapper.get('[data-testid="make-scene"]').attributes('href')).toBe('/scenario-editor')
  expect(wrapper.get('[data-testid="make-road"]').attributes('href')).toContain('editorPage=roads')
  expect(wrapper.text()).toContain('配置保存不代表引擎已生效')
  expect(sceneAssetsApi.resolve).not.toHaveBeenCalled()
})

it('场景与资源管理在中心详情内接入，登记入口不再导航旧整页', async () => {
  const { wrapper } = await setup()
  await wrapper.findAll('[data-testid="catalog-row"]')[0].trigger('click'); await flushPromises()
  expect(wrapper.find('[data-testid="scenario-metadata"]').exists()).toBe(true)
  expect(wrapper.find('a[href*="/manage"]').exists()).toBe(false)
  await wrapper.get('[aria-label="关闭档案详情"]').trigger('click')
  await wrapper.findAll('[data-testid="catalog-row"]')[1].trigger('click'); await flushPromises()
  expect(wrapper.find('[data-testid="resource-actions"]').exists()).toBe(true)
  await wrapper.get('[aria-label="关闭档案详情"]').trigger('click')
  await wrapper.get('[data-testid="new-resource"]').trigger('click')
  expect(wrapper.find('[data-testid="resource-registration"]').exists()).toBe(true)
  await wrapper.get('[aria-label="关闭资源登记"]').trigger('click')
  await wrapper.get('[data-testid="import-resource"]').trigger('click')
  expect(wrapper.find('[data-testid="resource-registration"]').exists()).toBe(true)
})

it('原生capture场景不进草稿编辑器，归档场景不提供测试配置动作', async () => {
  vi.mocked(sceneAssetsApi.resolve).mockImplementation(async reference => ({ ...resolution(reference),
    record: { snapshotSchemaVersion: 'carla-native-bind-existing/1.0' } }) as any)
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(page([{ ...scene, status: 'archived' }]) as any)
  const { wrapper } = await setup()
  await wrapper.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(wrapper.find('[data-testid="reference-editor"]').exists()).toBe(false)
  expect(wrapper.find('[data-testid="reference-workstation"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('不进入草稿编辑器')
  expect(wrapper.text()).toContain('已归档场景不进入测试')
})

it('准备页明确制作保存发布流程，官方题资格通过后下一步携带同一来源和精确版本', async () => {
  const official = item('official-scene', 'official-software', 'scene', 'official-version', '软件官方考题')
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(page([official]) as any)
  vi.mocked(sceneAssetsApi.resolve).mockResolvedValue({ ...resolution(official), record: { scenarioId: official.id,
    versionId: official.version, sourceKind: 'carla-official', plan: { document: { schemaVersion: 'aw-hil.scene-document/1',
      road: { source: 'carla-map', mapName: 'SoftwareTown' }, actors: [], environment: { weather: 'clear' } } } } } as any)
  const { wrapper } = await setup()
  expect(wrapper.text()).toContain('保存并读回')
  expect(wrapper.text()).toContain('发布不可变版本')
  await wrapper.get('[data-testid="catalog-row"]').trigger('click'); await flushPromises()
  expect(wrapper.find('[aria-label="测试场景准备核对"]').exists()).toBe(true)
  expect(wrapper.find('[data-testid="prepare-exam"]').exists()).toBe(false)
  vi.mocked(examApi.scenarioPreflight).mockResolvedValueOnce({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: official.id,
    scenarioVersionId: String(official.version), sourceKind: 'carla-official', readyToFreeze: true, checks: [], productionAccepted: false })
  await wrapper.get('[data-testid="prepare-check"]').trigger('click'); await flushPromises()
  expect(wrapper.get('[data-testid="prepare-exam"]').attributes('href'))
    .toBe('/ai-exam?sceneSource=official-scene&scenarioId=official-software&versionId=official-version')
})

it('类型过滤与当前页搜索不切成多套页面，错误明确显示且不冒充空库', async () => {
  const { wrapper, router } = await setup('/scene-assets?projectId=p-1#keep')
  await wrapper.get('[aria-label="搜索当前页档案"]').setValue('行人')
  expect(wrapper.findAll('[data-testid="catalog-row"]')).toHaveLength(1)
  expect(wrapper.text()).toContain('行人制作资产')
  vi.mocked(sceneAssetsApi.catalog).mockRejectedValueOnce(new Error('原件目录不可用'))
  await wrapper.get('[aria-label="档案来源"]').setValue('actor-asset'); await flushPromises()
  expect(router.currentRoute.value.query.projectId).toBe('p-1')
  expect(router.currentRoute.value.hash).toBe('#keep')
  expect(wrapper.get('[role="alert"]').text()).toContain('原件目录不可用')
  expect(wrapper.find('[data-testid="catalog-empty"]').exists()).toBe(false)
})

it('只读取精确版本，制作入口携带原版本，任务入口说明需要手动选择', async () => {
  vi.mocked(sceneAssetsApi.resolve).mockResolvedValue({ contractVersion: 'aw-hil.scene-assets-reference/1',
    source: scene.source, id: scene.id, version: scene.version, record: { id: scene.id, snapshot: {} },
    engineVerified: false, productionAccepted: false, readiness } as any)
  const { wrapper } = await setup()
  await wrapper.findAll('[data-testid="catalog-row"]')[0].trigger('click'); await flushPromises()
  expect(sceneAssetsApi.resolve).toHaveBeenCalledWith(
    { source: 'scenario', id: 'scene-original', version: 'version-exact' }, expect.any(AbortSignal))
  expect(wrapper.get('[data-testid="reference-identity"]').attributes('title')).toContain('version-exact')
  expect(wrapper.get('[data-testid="reference-editor"]').attributes('href')).toContain('scenarioId=scene-original')
  expect(wrapper.get('[data-testid="reference-editor"]').attributes('href')).toContain('versionId=version-exact')
  expect(wrapper.get('[data-testid="reference-workstation"]').attributes('href')).toBe('/?panel=control')
  expect(wrapper.text()).toContain('当前入口不会自动绑定所选版本')
  expect(wrapper.text()).toContain('正式执行须另行预检')
})

it('旧链接按来源与原件读取指定历史版本，手动选择其他原件不沿用旧版本', async () => {
  const original = { ...scene, versions: ['version-exact', 'version-old'] }
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValue(page([original, vehicle]) as any)
  const { wrapper } = await setup('/scene-assets?source=scenario&select=scene-original&version=version-old')
  expect(sceneAssetsApi.catalog).toHaveBeenCalledWith(
    { source: 'scenario', id: 'scene-original', kind: undefined, offset: 0, limit: 50 }, expect.any(AbortSignal))
  expect(sceneAssetsApi.resolve).toHaveBeenLastCalledWith(
    { source: 'scenario', id: 'scene-original', version: 'version-old' }, expect.any(AbortSignal))
  await wrapper.get('[aria-label="关闭档案详情"]').trigger('click')
  await wrapper.findAll('[data-testid="catalog-row"]')[1].trigger('click'); await flushPromises()
  expect(sceneAssetsApi.resolve).toHaveBeenLastCalledWith(
    { source: 'resource', id: 'vehicle-original', version: 3 }, expect.any(AbortSignal))
})

it('原链接精确版本缺失时阻断，不悄悄替换成当前版', async () => {
  const { wrapper } = await setup('/scene-assets?source=scenario&select=scene-original&version=missing')
  expect(wrapper.get('[role="alert"]').text()).toContain('未使用当前版本替代')
  expect(sceneAssetsApi.resolve).not.toHaveBeenCalled()
  expect(wrapper.find('[data-testid="reference-editor"]').exists()).toBe(false)
  expect((wrapper.get('[aria-label="选择精确版本"]').element as HTMLSelectElement).value).toBe('-1')
})

it('身份不唯一或来源无效的深链不会当全部来源读取', async () => {
  for (const query of ['source=unknown', 'source=scenario&source=resource', 'select=scene-original',
    'version=some-version', 'source=scenario&select=scene-original&version=one&version=two']) {
    const { wrapper } = await setup('/scene-assets?' + query)
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  }
  expect(sceneAssetsApi.catalog).not.toHaveBeenCalled()
  expect(sceneAssetsApi.resolve).not.toHaveBeenCalled()
})

it('资产制作使用独立编辑器真实精确版本参数，不混用场景版本字段', async () => {
  const { wrapper } = await setup()
  await wrapper.findAll('[data-testid="catalog-row"]')[2].trigger('click'); await flushPromises()
  expect(wrapper.get('[data-testid="reference-editor"]').attributes('href'))
    .toBe('/scenario-editor?editorPage=assets&assetId=asset-original&version=2')
  expect(wrapper.find('[data-testid="reference-workstation"]').exists()).toBe(false)
})

it('分页向服务端请求下一页并保留来源，过期目录结果不覆盖最新筛选', async () => {
  vi.mocked(sceneAssetsApi.catalog).mockResolvedValueOnce({ ...page(), total: 51, hasMore: true } as any)
  const { wrapper, router } = await setup('/scene-assets?source=resource#keep')
  await wrapper.findAll('.pagination button')[1].trigger('click'); await flushPromises()
  expect(router.currentRoute.value.query.offset).toBe('50')
  expect(router.currentRoute.value.hash).toBe('#keep')
  expect(sceneAssetsApi.catalog).toHaveBeenLastCalledWith(
    { source: 'resource', kind: undefined, offset: 50, limit: 50 }, expect.any(AbortSignal))
  let finish!: (value: any) => void
  vi.mocked(sceneAssetsApi.catalog).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  await wrapper.get('[aria-label="档案来源"]').setValue('scenario'); await flushPromises()
  await wrapper.get('[aria-label="档案来源"]').setValue('actor-asset'); await flushPromises()
  finish(page([item('scenario', 'late', 'scene', 'late-version', '迟到目录')]))
  await flushPromises(); expect(wrapper.text()).not.toContain('迟到目录')
})

it('切换筛选后迟到详情不能带回上一来源，原始记录始终只读', async () => {
  let finish!: (value: any) => void
  vi.mocked(sceneAssetsApi.resolve).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { wrapper } = await setup()
  await wrapper.findAll('[data-testid="catalog-row"]')[0].trigger('click')
  await wrapper.get('[aria-label="档案来源"]').setValue('resource'); await flushPromises()
  finish({ contractVersion: 'aw-hil.scene-assets-reference/1', source: scene.source, id: scene.id,
    version: scene.version, record: { name: '迟到旧记录' }, readiness, engineVerified: false, productionAccepted: false })
  await flushPromises()
  expect(wrapper.find('[data-testid="reference-detail"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('迟到旧记录')
})

it('详情键盘焦点留在弹层，Esc关闭后回到原档案行', async () => {
  const { wrapper } = await setup()
  const row = wrapper.findAll('[data-testid="catalog-row"]')[0]!
  ;(row.element as HTMLElement).focus()
  await row.trigger('keydown', { key: 'Enter' }); await flushPromises()
  const close = wrapper.get('[aria-label="关闭档案详情"]')
  expect(document.activeElement).toBe(close.element)
  await close.trigger('keydown', { key: 'Tab', shiftKey: true })
  expect(document.activeElement).toBe(wrapper.get('details summary').element)
  await wrapper.get('details summary').trigger('keydown', { key: 'Tab' })
  expect(document.activeElement).toBe(close.element)
  await close.trigger('keydown', { key: 'Escape' }); await flushPromises()
  expect(wrapper.find('[data-testid="reference-detail"]').exists()).toBe(false)
  expect(document.activeElement).toBe(row.element)
})
