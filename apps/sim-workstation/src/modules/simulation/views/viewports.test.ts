import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useSimulationStore } from '../stores/simulation'
import { useWorkstationStore } from '../../workstation/stores/workstation'
import DriverViewport from './DriverViewport.vue'
import LidarViewport from './LidarViewport.vue'

// vi.mock 工厂被提升：工厂内不得引用顶层变量，只能就地构造 mock。
vi.mock('../../../api', () => ({
  api: {
    getEngineStatus: vi.fn(),
    connect: vi.fn(),
    startRun: vi.fn(),
    getRunState: vi.fn(),
    disconnect: vi.fn(),
    pauseRun: vi.fn(),
    resumeRun: vi.fn(),
    stopRun: vi.fn(),
    stepRun: vi.fn(),
    restartRun: vi.fn(),
    setEnvironment: vi.fn(),
    setVehicleControl: vi.fn(),
    listScenarios: vi.fn(),
    createScenario: vi.fn(),
    updateScenario: vi.fn(),
    validateScenario: vi.fn(),
  },
  RunWsClient: class {
    onSnapshot: unknown = null
    onStatus: unknown = null
    connect = vi.fn()
    close = vi.fn()
  },
}))

describe('DriverViewport / LidarViewport（无 WebGL 环境）', () => {
  it('WebGL 不可用时构造抛错被接住、写 webglError，组件不崩、控制条仍在', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const sim = useSimulationStore()
    const driver = mount(DriverViewport, { global: { plugins: [pinia] } })
    expect(sim.webglError).not.toBeNull()
    expect(driver.text()).toContain('Camera')
    const lidar = mount(LidarViewport, { global: { plugins: [pinia] } })
    expect(lidar.text()).toContain('DEMO LiDAR')
    driver.unmount()
    lidar.unmount()
  })

  it('P07：测量工具下视口显示测量徽章与提示；切回选择工具后消失', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const ws = useWorkstationStore()
    const driver = mount(DriverViewport, { global: { plugins: [pinia] } })
    expect(driver.find('[data-testid="measure-badge"]').exists()).toBe(false)
    ws.setTool('measure')
    await flushPromises()
    const badge = driver.find('[data-testid="measure-badge"]')
    expect(badge.exists()).toBe(true)
    expect(badge.text()).toContain('点击地面选择起点')
    ws.addMeasurePoint({ x: 0, y: 0 })
    ws.addMeasurePoint({ x: 3, y: 4 })
    await flushPromises()
    expect(driver.find('[data-testid="measure-badge"]').text()).toContain('5.00 m')
    ws.setTool('select')
    await flushPromises()
    expect(driver.find('[data-testid="measure-badge"]').exists()).toBe(false)
    driver.unmount()
  })
})
