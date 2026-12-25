/**
 * src/modules/resources/stores/monitoring.test.ts — P16 管理业务：资源监控 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useMonitoringStore, gpuLabel } from './monitoring'
import { fakeMonitoring } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: { getMonitoring: vi.fn() },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

describe('gpuLabel', () => {
  it('GPU 不可用时明确显示本机无 GPU（nvidia-smi 不可用），不编造数值', () => {
    expect(gpuLabel(fakeMonitoring())).toBe('本机无 GPU（nvidia-smi 不可用）')
    expect(gpuLabel(null)).toBe('未加载')
  })

  it('GPU 可用时显示真实名称/显存/利用率', () => {
    const label = gpuLabel(fakeMonitoring({
      gpu: { available: true, name: 'NVIDIA Test GPU', memoryTotalMB: 8192, memoryUsedMB: 1024, utilizationPct: 12 },
    }))
    expect(label).toContain('NVIDIA Test GPU')
    expect(label).toContain('1024/8192 MB')
    expect(label).toContain('12%')
  })
})

describe('useMonitoringStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('load：取回节点/引擎/队列/GPU 真实值', async () => {
    vi.mocked(api.getMonitoring).mockResolvedValueOnce(
      fakeMonitoring({
        engine: { adapter: 'DemoAdapter', status: 'running', connected: true, runState: 'RUNNING' },
        queue: { submittedTestTasks: 1, runningTestTasks: 1, totalTestTasks: 2, legacyTasks: 0 },
      }),
    )
    const store = useMonitoringStore()
    await store.load()
    expect(store.data?.node.cpuCount).toBe(4)
    expect(store.data?.engine.connected).toBe(true)
    expect(store.data?.engine.runState).toBe('RUNNING')
    expect(store.data?.queue.totalTestTasks).toBe(2)
    expect(store.updatedAt).not.toBeNull()
  })

  it('load 失败保留旧数据并记 error', async () => {
    const store = useMonitoringStore()
    vi.mocked(api.getMonitoring).mockResolvedValueOnce(fakeMonitoring())
    await store.load()
    vi.mocked(api.getMonitoring).mockRejectedValueOnce(new Error('后端不可达'))
    await expect(store.load()).rejects.toThrow('后端不可达')
    expect(store.data).not.toBeNull()
    expect(store.error).toBe('后端不可达')
  })
})
