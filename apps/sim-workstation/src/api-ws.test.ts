import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from './api'
import { fakeEngineStatus, fakeRunRecord } from './test-helpers'
import { useSimulationStore } from './modules/simulation/stores/simulation'
import { useWorkstationStore } from './modules/workstation/stores/workstation'
import type { LidarView } from './modules/simulation/views/lidarView'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('草稿编辑器只读观察 CARLA 网关', () => {
  it('挂载、刷新、编辑、撤销、重做仅使用状态接口，不再发起旧相机、点云和 Run 流请求', async () => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    const sim = useSimulationStore()
    const ws = useWorkstationStore()
    const run = fakeRunRecord({ engine: 'carla-gateway', runId: 'native-1', state: 'RUNNING' })
    const engine = fakeEngineStatus({ adapter: 'carla-gateway', connected: true, runRecord: run })
    const fetch = vi.fn(async (url: string) => {
      const data = url === '/api/v1/engine/status' ? engine : null
      return new Response(JSON.stringify({ code: 0, data }))
    })
    vi.stubGlobal('fetch', fetch)
    vi.stubGlobal('WebSocket', vi.fn())
    vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
    sim.registerLidar({ update: vi.fn() } as unknown as LidarView)
    try {
      sim.startRuntime()
      await vi.advanceTimersByTimeAsync(1000)
      expect(sim.runRecord?.runId).toBe('native-1')
      expect(sim.state).toBeNull()
      expect(ws.applyEnvironmentEdit({ friction: 0.4 }, '编辑草稿').ok).toBe(true)
      expect(ws.undo()).toBe(true)
      expect(ws.redo()).toBe(true)
      await sim.retryConnect()
      await vi.advanceTimersByTimeAsync(10_000)
      expect(sim.env.friction).toBe(0.4)
      expect(WebSocket).not.toHaveBeenCalled()
      expect([...new Set(fetch.mock.calls.map(([url]) => url))]).toEqual([
        '/api/v1/engine/status',
      ])
      sim.stopRuntime()
      const count = fetch.mock.calls.length
      await vi.advanceTimersByTimeAsync(10_000)
      expect(fetch).toHaveBeenCalledTimes(count)
    } finally {
      sim.stopRuntime()
      sim.$dispose()
      ws.$dispose()
    }
  })

  it('前端不导出退役接口或无调用的详情封装', () => {
    for (const key of ['restartRun', 'publishScenarioVersion', 'validateScenario', 'triggerParticipant', 'setEnvironment', 'setVehicleControl', 'getSensorConfig',
      'setSensorConfig', 'scanSensors', 'getTestPlan', 'getMetric', 'getEvaluationRule', 'getEvaluation', 'getUser']) {
      expect(api).not.toHaveProperty(key)
    }
  })
})
