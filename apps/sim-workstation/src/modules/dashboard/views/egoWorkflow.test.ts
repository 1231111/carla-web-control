import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { useAppStore } from '../../../app/stores/app'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { liveEngineApi } from '../../live-engine/services/liveEngine'
import Dashboard from './DashboardView.vue'

vi.mock('../../live-engine/services/liveEngine', async original => ({ ...await original<any>(),
  liveEngineApi: { createEgoIfEmpty: vi.fn(), manualControl: vi.fn(), setAutopilot: vi.fn() },
}))
vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({ api: {
  listProjects: async () => ({ projects: [] }), listScenarios: async () => ({ scenarios: [] }),
  listAlgorithms: async () => ({ algorithms: [] }), listTestTasks: async () => ({ testTasks: [] }),
} }))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

const world = '18446744073709551615'
const empty = () => ({ connected: true, connected_at: 2, connection_health: { world_id: world },
  current_map: 'Town10HD_Opt', ego: null, safety: { emergency_stop: false }, ai_loop: { enabled: false } })
const car = () => ({ ...empty(), ego: { id: 17, type: 'vehicle.tesla.model3' } })
const mounted: ReturnType<typeof mount>[] = []
async function setup(url = '/', initial: any = empty()) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:path(.*)*', component: { template: '<main />' } }] })
  await router.push(url)
  const live = useLiveEngineStore()
  live.status = initial
  live.wsState = 'open'
  vi.spyOn(live, 'refresh').mockResolvedValue(undefined)
  vi.spyOn(live, 'acquire').mockReturnValue(vi.fn())
  const app = useAppStore()
  app.runState = 'idle'
  const wrapper = mount(Dashboard, { global: { plugins: [pinia, router, ElementPlus], stubs: {
    LiveDrivingViewport: { template: '<section><slot name="takeover" /></section>' },
    ManualTakeover: { props: ['locked'], template: '<button data-testid="manual" :disabled="locked" @click="$emit(\'active\', true)" />' },
    BenchDeck: true, BenchStatusPanel: true, ParticipantChain: true, LiveConnectionBadge: true,
    CarlaCameraStream: true, CarlaRuntimePanel: true, EngineGatewayPanel: true,
    BrakeTrial: { props: ['locked'], emits: ['busy'], template: '<section :data-locked="locked">制动</section>' },
    CarlaRunPanel: { props: ['locked'], template: '<div data-testid="native-run" :data-locked="locked" />' },
    CarlaReplayViewer: { props: ['runId'], template: '<div data-testid="replay">{{runId}}</div>' },
  } } })
  mounted.push(wrapper)
  await flushPromises()
  return { wrapper, live, router, app }
}
beforeEach(() => vi.resetAllMocks())
afterEach(() => {
  mounted.splice(0).forEach(wrapper => wrapper.unmount())
  sessionStorage.removeItem('aw-hil:ego-spawn:' + world)
})

describe('新工作站单车准备与运行入口', () => {
  it('旁观与运行控制共用一个创建事务，确认后只显示真实蓝图和 Actor', async () => {
    const { wrapper, live, router } = await setup()
    expect(wrapper.findAll('[data-testid=live-create-ego]')).toHaveLength(1)
    expect(wrapper.get('[data-testid=bench-viewport] [data-testid=live-create-ego]').isVisible()).toBe(true)
    await wrapper.get('button.observe').trigger('click')
    expect(wrapper.find('[data-testid=live-create-ego]').exists()).toBe(false)
    await wrapper.get('button.observe').trigger('click')
    await wrapper.get('[data-testid=live-ego-blueprint]').setValue('vehicle.nissan.patrol')
    await router.push('/?panel=control')
    await flushPromises()
    expect(wrapper.get('[data-testid=live-carla-controls] [data-testid=live-create-ego]').isVisible()).toBe(true)
    expect(wrapper.get('[data-testid=native-run]').isVisible()).toBe(true)
    await router.push('/')
    await flushPromises()
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
    let finish!: (id: number) => void
    vi.mocked(liveEngineApi.createEgoIfEmpty).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const create = wrapper.get('[data-testid=live-create-ego]')
    await create.trigger('click')
    await create.trigger('click')
    expect(liveEngineApi.createEgoIfEmpty).toHaveBeenCalledExactlyOnceWith(live.status, world, expect.any(AbortSignal), 'vehicle.nissan.patrol')
    live.status = { ...car(), ego: { id: 67, type: 'vehicle.nissan.patrol' } }
    await flushPromises()
    expect(wrapper.get('[data-testid=manual]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid=open-brake-trial]').trigger('click')
    expect(document.querySelector('#brake-trial section[data-locked]')?.getAttribute('data-locked')).toBe('true')
    finish(67)
    await flushPromises()
    expect(wrapper.find('[data-testid=live-create-ego]').exists()).toBe(false)
    expect(wrapper.get('[data-testid=bench-ego-readback]').text()).toContain('越野型多用途车 · 自车 #67')
    expect(wrapper.get('[data-testid=manual]').attributes('disabled')).toBeUndefined()
    expect(live.acquire).not.toHaveBeenCalled()
    expect(liveEngineApi.manualControl).not.toHaveBeenCalled()
    expect(liveEngineApi.setAutopilot).not.toHaveBeenCalled()
  })
  it('未决回执禁用接管和工况，核对失败不创建第二辆车', async () => {
    sessionStorage.setItem('aw-hil:ego-spawn:' + world, '{}')
    const { wrapper } = await setup('/', car())
    expect(wrapper.get('[data-testid=manual]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-testid=open-brake-trial]').trigger('click')
    expect(document.querySelector('#brake-trial section[data-locked]')?.getAttribute('data-locked')).toBe('true')
    await wrapper.get('[data-testid=live-reconcile-ego]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid=ego-preparation]').text()).toContain('缺少原始操作号')
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
  })
  it('无管理状态、运行中、安全停车和多车模式都禁止创建', async () => {
    const { wrapper, app, live } = await setup()
    for (const state of [null, 'RUNNING', 'idle'] as const) {
      app.runState = state
      if (state === 'idle') live.status = { ...empty(), safety: { emergency_stop: true } }
      await flushPromises()
      expect(wrapper.get('[data-testid=live-create-ego]').attributes('disabled')).toBeDefined()
    }
    const multi = await setup('/?mode=multi-vut')
    expect(multi.wrapper.find('[data-testid=live-create-ego]').exists()).toBe(false)
    expect(liveEngineApi.createEgoIfEmpty).not.toHaveBeenCalled()
  })
  it('制动入口展开，人工接管禁用专用工况与普通运行，回放始终锁定所选执行 ID', async () => {
    const { wrapper, router, app } = await setup('/', car())
    expect(document.querySelector('[data-testid=brake-dialog]')).toBeNull()
    await wrapper.get('[data-testid=open-brake-trial]').trigger('click')
    expect(document.querySelector('[data-testid=brake-dialog]')?.id).toBe('brake-trial')
    await wrapper.get('[data-testid=manual]').trigger('click')
    expect(document.querySelector('#brake-trial section[data-locked]')?.getAttribute('data-locked')).toBe('true')
    expect(wrapper.get('[data-testid=native-run]').attributes('data-locked')).toBe('true')
    app.run = { id: 'record-A', runId: 'run-A', engine: 'carla-gateway', dynamicsModel: 'native' }
    await flushPromises()
    expect(wrapper.get('a[href="/?panel=replay&runId=run-A"]').text()).toContain('回放分析')
    await router.push('/?panel=replay&runId=run-A')
    app.run.runId = 'run-B'
    await flushPromises()
    expect(wrapper.get('[data-testid=replay]').text()).toBe('run-A')
    expect(wrapper.get('a[href="/reports?runId=run-A"]').text()).toContain('报告与证据')
  })
})
