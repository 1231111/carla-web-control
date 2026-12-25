/**
 * src/modules/resource-library/stores/resourceLibrary.test.ts — P16 管理业务：资源库 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useResourceLibraryStore, resourceCapabilitySummary, resourceTypeLabel } from './resourceLibrary'
import { fakeManagedResource, fakeResourceDetail } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listResources: vi.fn(),
    getResource: vi.fn(),
    createResource: vi.fn(),
    updateResource: vi.fn(),
    deleteResource: vi.fn(),
    exportResource: vi.fn(),
    importResource: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('resourceCapabilitySummary', () => {
  it('vehicle：模型名/尺寸/真实模型；bus 明确标程序化模型，无真实 GLB', () => {
    const bus = fakeManagedResource({
      type: 'vehicle',
      config: { model: 'bus' },
      capabilities: { model: 'bus', label: '公交车', lengthM: 9.2, widthM: 2.5, realModel: false, note: '程序化模型，无真实 GLB' },
    })
    expect(resourceCapabilitySummary(bus)).toContain('公交车')
    expect(resourceCapabilitySummary(bus)).toContain('9.2×2.5 m')
    expect(resourceCapabilitySummary(bus)).toContain('程序化模型，无真实 GLB')
    const sedan = fakeManagedResource()
    expect(resourceCapabilitySummary(sedan)).toContain('仅场景编辑预览')
    for (const [sourceKind, origin] of [['carla-native', '原生'], ['reference', '参考']]) {
      const car = fakeManagedResource({ capabilities: { engine: 'carla', physicsProfile: { sourceKind } } })
      expect(resourceCapabilitySummary(car)).toContain(origin + '参数记录（未标定）')
    }
  })

  it('sensor：IMU 有原生支撑，超声按近距射线标部分支持', () => {
    const imu = fakeManagedResource({
      type: 'sensor',
      config: { sensorType: 'imu' },
      capabilities: { sensorType: 'imu', carla: 'supported', note: '原生 IMU' },
    })
    expect(resourceCapabilitySummary(imu)).toContain('CARLA 支持')
    const proximity = fakeManagedResource({ type: 'sensor', capabilities: { sensorType: 'ultrasonic', carla: 'partial' } })
    expect(resourceCapabilitySummary(proximity)).toContain('CARLA 部分支持')
    const lidar = fakeManagedResource({
      type: 'sensor',
      config: { sensorType: 'lidar' },
      capabilities: { sensorType: 'lidar', demo: 'supported', carla: 'supported', note: 'x' },
    })
    expect(resourceCapabilitySummary(lidar)).toContain('CARLA 支持')
  })

  it('environment：天气与摩擦说明', () => {
    const env = fakeManagedResource({
      type: 'environment',
      config: { weather: 'rain', friction: 0.3 },
      capabilities: { weather: 'rain', supportsFriction: true, note: '摩擦系数仅 Demo 引擎生效（CARLA 无全局摩擦设置）' },
    })
    expect(resourceCapabilitySummary(env)).toContain('rain')
    expect(resourceCapabilitySummary(env)).toContain('摩擦系数仅保存配置')
  })

  it('resourceTypeLabel', () => {
    expect(resourceTypeLabel('vehicle')).toBe('车辆')
    expect(resourceTypeLabel('sensor')).toBe('传感器')
    expect(resourceTypeLabel('environment')).toBe('环境')
  })
})

describe('useResourceLibraryStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('load：按类型过滤；失败保留旧列表', async () => {
    vi.mocked(api.listResources).mockResolvedValueOnce({ resources: [fakeManagedResource()] })
    const store = useResourceLibraryStore()
    await store.load('vehicle')
    expect(api.listResources).toHaveBeenCalledWith('vehicle')
    expect(store.items).toHaveLength(1)
    vi.mocked(api.listResources).mockRejectedValueOnce(new Error('后端不可达'))
    await expect(store.load()).rejects.toThrow('后端不可达')
    expect(store.items).toHaveLength(1)
  })

  it('create 失败（config.model 非法）透传后端字段级原因', async () => {
    const store = useResourceLibraryStore()
    vi.mocked(api.createResource).mockRejectedValueOnce(
      new Error('config.model: must be one of ferrari-488, tesla-model3, sedan, suv, van, bus, carla-vehicle'),
    )
    await expect(store.create({ type: 'vehicle', config: { model: 'no-such-model' } }))
      .rejects.toThrow('config.model: must be one of')
    expect(store.items).toHaveLength(0)
  })

  it('update：改 config 后版本上升、history 留旧版（以后端返回为准）', async () => {
    const store = useResourceLibraryStore()
    vi.mocked(api.listResources).mockResolvedValueOnce({ resources: [fakeManagedResource()] })
    await store.load()
    vi.mocked(api.updateResource).mockResolvedValueOnce(
      fakeManagedResource({ version: 2, history: [{ version: 1, config: { model: 'sedan' } }] }),
    )
    const updated = await store.update('res-1', { config: { model: 'suv' } })
    expect(updated.version).toBe(2)
    expect(updated.history).toHaveLength(1)
    expect(store.items[0].version).toBe(2)
  })

  it('loadDetail：返回引用计数与引用方', async () => {
    const store = useResourceLibraryStore()
    vi.mocked(api.getResource).mockResolvedValueOnce(
      fakeResourceDetail({ referenceCount: 2, referencedBy: [{ type: 'scenario', id: 'sc-1', name: 'Urban Intersection' }] }),
    )
    const detail = await store.loadDetail('res-1')
    expect(detail.referenceCount).toBe(2)
    expect(detail.referencedBy[0].name).toBe('Urban Intersection')
  })

  it('remove 被引用时后端 400 透传、列表不动；import 永远新建', async () => {
    const store = useResourceLibraryStore()
    vi.mocked(api.listResources).mockResolvedValueOnce({ resources: [fakeManagedResource()] })
    await store.load()
    vi.mocked(api.deleteResource).mockRejectedValueOnce(new Error("resource is referenced by 1 item(s): scenario 'Urban Intersection'"))
    await expect(store.remove('res-1')).rejects.toThrow('referenced by 1 item')
    expect(store.items).toHaveLength(1)
    vi.mocked(api.importResource).mockResolvedValueOnce(fakeManagedResource({ id: 'res-2', name: 'Imported Resource', version: 1 }))
    const imported = await store.importOne({ type: 'vehicle', name: 'Imported Resource', config: { model: 'sedan' } })
    expect(imported.id).toBe('res-2')
    expect(store.items).toHaveLength(2)
  })
})
