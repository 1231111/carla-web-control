import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ScenarioMetadataForm from './ScenarioMetadataForm.vue'
import ResourceRecordActions from './ResourceRecordActions.vue'
import ResourceRegistrationForm from './ResourceRegistrationForm.vue'
import { sceneAssetManagement } from '../api/management'
import { ApiResponseError } from '../../../shared/http'

vi.mock('../api/management', () => ({ sceneAssetManagement: {
  scenario: vi.fn(), projects: vi.fn(), updateScenario: vi.fn(), resource: vi.fn(),
  updateResource: vi.fn(), deleteResource: vi.fn(), exportResource: vi.fn(),
  createResource: vi.fn(), importResource: vi.fn(),
} }))
const scenario = { id: 's-1', name: '软件场景', code: 'ROAD', projectId: 'p-1', status: 'active', resourceIds: ['r-1'], currentVersionId: 'v-2' }
const resource = { id: 'r-1', type: 'sensor', name: '软件传感器', version: 2, config: { sensorType: 'camera' },
  capabilities: {}, history: [{ version: 1, config: { sensorType: 'camera' } }], referenceCount: 1, referencedBy: [{ type: 'scenario', id: 's-1', name: '软件场景' }] }
const mounted: ReturnType<typeof mount>[] = []
function render(component: any, props: any) { const wrapper = mount(component, { props }); mounted.push(wrapper); return wrapper }
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(sceneAssetManagement.scenario).mockResolvedValue(structuredClone(scenario) as any)
  vi.mocked(sceneAssetManagement.projects).mockResolvedValue({ projects: [{ id: 'p-1', name: '项目一' }] } as any)
  vi.mocked(sceneAssetManagement.resource).mockResolvedValue(structuredClone(resource) as any)
})
afterEach(() => mounted.splice(0).forEach(wrapper => wrapper.unmount()))

it('场景项目、编码、状态和资源关联走原写API，未分配哨兵保持兼容', async () => {
  const wrapper = render(ScenarioMetadataForm, { reference: { source: 'scenario', id: 's-1', version: 'v-2' } })
  await flushPromises()
  await wrapper.get('[aria-label="所属项目"]').setValue('')
  await wrapper.get('[aria-label="场景编码"]').setValue(' NEW ')
  await wrapper.get('[aria-label="场景状态"]').setValue('archived')
  await wrapper.get('[aria-label="关联资源编号"]').setValue('r-2, r-3')
  vi.mocked(sceneAssetManagement.updateScenario).mockResolvedValue({ ...scenario, status: 'archived' } as any)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.updateScenario).toHaveBeenCalledWith('s-1', { projectId: '', code: 'NEW', status: 'archived', resourceIds: ['r-2', 'r-3'] })
  expect(wrapper.emitted('saved')).toHaveLength(1)
})

it('历史场景只读、不读错身份；后端明确拒绝时保留表单和错误', async () => {
  const wrapper = render(ScenarioMetadataForm, { reference: { source: 'scenario', id: 's-1', version: 'v-old' } })
  await flushPromises(); expect(wrapper.find('form').exists()).toBe(false)
  expect(wrapper.text()).toContain('历史版本只读')
  await wrapper.setProps({ reference: { source: 'scenario', id: 's-1', version: 'v-2' } }); await flushPromises()
  vi.mocked(sceneAssetManagement.updateScenario).mockRejectedValue(new ApiResponseError('项目内编码冲突', 409))
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('项目内编码冲突')
  expect(wrapper.find('form').exists()).toBe(true)
})

it('原件切换后迟到场景元数据不能覆盖新身份', async () => {
  let finish!: (value: any) => void
  vi.mocked(sceneAssetManagement.scenario).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const wrapper = render(ScenarioMetadataForm, { reference: { source: 'scenario', id: 's-1', version: 'v-2' } })
  await wrapper.setProps({ reference: { source: 'scenario', id: 's-2', version: 'v-2' } }); await flushPromises()
  finish(scenario); await flushPromises()
  expect(wrapper.find('form').exists()).toBe(false)
  expect(wrapper.text()).toContain('身份不一致')
})

it('资源保留引用、当前配置编辑升版、导出及删除引用失败反馈', async () => {
  const wrapper = render(ResourceRecordActions, { reference: { source: 'resource', id: 'r-1', version: 2 } })
  await flushPromises(); expect(wrapper.text()).toContain('软件场景')
  await wrapper.get('[aria-label="资源名称"]').setValue('新名称')
  await wrapper.get('[aria-label="资源配置 JSON"]').setValue('{"sensorType":"lidar"}')
  vi.mocked(sceneAssetManagement.updateResource).mockResolvedValue({ ...resource, version: 3 } as any)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.updateResource).toHaveBeenCalledWith('r-1', { name: '新名称', config: { sensorType: 'lidar' }, expectedVersion: 2 })
  await wrapper.get('[data-testid="resource-export"]').trigger('click'); await flushPromises()
  expect(sceneAssetManagement.exportResource).toHaveBeenCalledWith('r-1')
  await wrapper.get('[data-testid="resource-delete-request"]').trigger('click')
  vi.mocked(sceneAssetManagement.deleteResource).mockRejectedValue(new ApiResponseError('资源仍被引用', 409))
  await wrapper.get('[data-testid="resource-delete-confirm"]').trigger('click'); await flushPromises()
  expect(wrapper.text()).toContain('资源仍被引用')
})

it('资源历史配置和车辆档案只读，版本冲突及坏JSON不会绕过', async () => {
  const wrapper = render(ResourceRecordActions, { reference: { source: 'resource', id: 'r-1', version: 1 } })
  await flushPromises(); expect(wrapper.find('form').exists()).toBe(false)
  expect(wrapper.text()).toContain('历史版本只读')
  await wrapper.setProps({ reference: { source: 'resource', id: 'r-1', version: 2 } }); await flushPromises()
  await wrapper.get('[aria-label="资源配置 JSON"]').setValue('[]')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.updateResource).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('JSON 对象')
  await wrapper.get('[aria-label="资源配置 JSON"]').setValue('{"sensorType":"camera"}')
  vi.mocked(sceneAssetManagement.updateResource).mockRejectedValue(new ApiResponseError('expectedVersion不匹配', 409))
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.text()).toContain('expectedVersion不匹配')
  vi.mocked(sceneAssetManagement.resource).mockResolvedValue({ ...resource, type: 'vehicle' } as any)
  await wrapper.setProps({ reference: { source: 'resource', id: 'r-1', version: 2 } }); await flushPromises()
  expect(wrapper.find('form').exists()).toBe(false)
  expect(wrapper.find('[data-testid="resource-delete-request"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('车辆参数在任务配置')
})

it('资源晚到读回不覆盖切换身份，删除须明确确认且成功后通知目录', async () => {
  let finish!: (value: any) => void
  vi.mocked(sceneAssetManagement.resource).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const wrapper = render(ResourceRecordActions, { reference: { source: 'resource', id: 'r-old', version: 2 } })
  await wrapper.setProps({ reference: { source: 'resource', id: 'r-1', version: 2 } }); await flushPromises()
  finish({ ...resource, id: 'r-old', name: '迟到记录' }); await flushPromises()
  expect(wrapper.text()).not.toContain('迟到记录')
  expect(sceneAssetManagement.deleteResource).not.toHaveBeenCalled()
  await wrapper.get('[data-testid="resource-delete-request"]').trigger('click')
  expect(sceneAssetManagement.deleteResource).not.toHaveBeenCalled()
  vi.mocked(sceneAssetManagement.deleteResource).mockResolvedValue({ deleted: 'r-1' })
  await wrapper.get('[data-testid="resource-delete-confirm"]').trigger('click'); await flushPromises()
  expect(sceneAssetManagement.deleteResource).toHaveBeenCalledWith('r-1')
  expect(wrapper.emitted('deleted')).toHaveLength(1)
})

it('历史车辆物理详情只展示指定历史配置，不用当前记录替代', async () => {
  vi.mocked(sceneAssetManagement.resource).mockResolvedValue({ ...resource, type: 'vehicle',
    config: { physicsProfile: { schemaVersion: 'unknown', marker: 'current-only' } },
    history: [{ version: 1, config: { physicsProfile: { schemaVersion: 'unknown', marker: 'historical-only' } } }] } as any)
  const wrapper = render(ResourceRecordActions, { reference: { source: 'resource', id: 'r-1', version: 1 } })
  await flushPromises()
  expect(wrapper.get('[data-testid="vehicle-physics"]').text()).toContain('historical-only')
  expect(wrapper.get('[data-testid="vehicle-physics"]').text()).not.toContain('current-only')
  expect(wrapper.find('form').exists()).toBe(false)
  expect(wrapper.find('[data-testid="resource-delete-request"]').exists()).toBe(false)
})

it('未知写结果禁止重复发送，仅允许只读核对原资源', async () => {
  const wrapper = render(ResourceRecordActions, { reference: { source: 'resource', id: 'r-1', version: 2 } })
  await flushPromises()
  vi.mocked(sceneAssetManagement.updateResource).mockRejectedValue(new Error('连接断开'))
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.text()).toContain('结果未知')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.updateResource).toHaveBeenCalledTimes(1)
  await wrapper.get('[data-testid="reconcile-resource"]').trigger('click'); await flushPromises()
  expect(sceneAssetManagement.resource).toHaveBeenCalledTimes(2)
})

it('新建保留车辆/传感器/环境类型及原创建合同，不直接应用到引擎', async () => {
  const wrapper = render(ResourceRegistrationForm, { mode: 'create', resourceType: 'sensor' })
  await wrapper.get('[aria-label="新资源名称"]').setValue('新增传感器')
  await wrapper.get('[aria-label="新资源配置 JSON"]').setValue('{"sensorType":"camera"}')
  vi.mocked(sceneAssetManagement.createResource).mockResolvedValue(resource as any)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.createResource).toHaveBeenCalledWith({ type: 'sensor', name: '新增传感器', config: { sensorType: 'camera' } })
  expect(wrapper.text()).toContain('不会立即应用到引擎')
  expect(wrapper.emitted('saved')).toHaveLength(1)
})

it('资源JSON导入永远新建，固定类型拒绝其他类型，空和数组不提交', async () => {
  const wrapper = render(ResourceRegistrationForm, { mode: 'import', resourceType: 'sensor' })
  for (const content of ['', '[]', '{"resource":{"type":"vehicle"}}']) {
    await wrapper.get('[aria-label="导入资源 JSON"]').setValue(content)
    await wrapper.get('form').trigger('submit'); await flushPromises()
  }
  expect(sceneAssetManagement.importResource).not.toHaveBeenCalled()
  const body = { resource: { ...resource, config: { sensorType: 'camera' } } }
  await wrapper.get('[aria-label="导入资源 JSON"]').setValue(JSON.stringify(body))
  vi.mocked(sceneAssetManagement.importResource).mockResolvedValue(resource as any)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(sceneAssetManagement.importResource).toHaveBeenCalledWith(body)
})

it('文件大于2MiB、读取失败、取消后迟到不能沿用原导入内容', async () => {
  const wrapper = render(ResourceRegistrationForm, { mode: 'import' })
  async function read(size: number, content: () => Promise<string>) {
    const input = wrapper.get('input[type=file]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [{ size, text: content }] })
    await input.trigger('change'); await flushPromises()
  }
  await read(2 * 1024 * 1024 + 1, async () => JSON.stringify(resource))
  expect(wrapper.text()).toContain('2 MiB')
  await read(10, async () => { throw new Error('read failed') })
  expect(wrapper.text()).toContain('无法读取')
  let finish!: (value: string) => void
  await read(10, () => new Promise(resolve => { finish = resolve }))
  await wrapper.setProps({ mode: 'create' }); finish(JSON.stringify(resource)); await flushPromises()
  await wrapper.setProps({ mode: 'import' }); await flushPromises()
  expect((wrapper.get('[aria-label="导入资源 JSON"]').element as HTMLTextAreaElement).value).toBe('')
  expect(sceneAssetManagement.importResource).not.toHaveBeenCalled()
})
