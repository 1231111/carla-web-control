import { webcrypto } from 'node:crypto'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import { useAppStore } from '../../../app/stores/app'
import { confirmDialog } from '../../../shared/components'
import { fetchEngineGateway } from '../../live-engine/services/engineGateway'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import BrakePad from './BrakePad.vue'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (async original => ({ ...await original<any>(),
  api: { importStandardSceneFile: vi.fn(), loadOpenDrive: vi.fn(), getOpenDriveLoad: vi.fn() } }))((async <T = unknown>() => ({ ...transport, api: transport.composeModuleApi() }) as T))
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
vi.mock('../../../shared/components', () => ({ confirmDialog: vi.fn(),
  AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' } }))
vi.mock('../../live-engine/services/engineGateway', () => ({ fetchEngineGateway: vi.fn() }))

const key = 'aistar.opendrive.pending.v1'
const sha256 = '956790bf351dd7c6266436371579c42dc8ae6cdba158f6ae86c351de21808914'
const worldBefore = '18446744073709551615'
const gatewayId = 'd8af4fa2-1e03-45cb-a500-f83bce00131f'
const session = (worldId = worldBefore) => ({ gatewayId, connected: false, source: { worldId, egoId: null, cameraId: 11 }, sensors: [] })
const complete = (requestId: string) => ({ sha256, requestId, operationId: 'op-1234567890', status: 'succeeded' as const,
  code: null, world: { worldId: '42', mapName: 'OpenDriveMap', opendriveSha256: sha256 } })
const wrappers: ReturnType<typeof mount>[] = []
function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const app = useAppStore()
  app.runState = 'idle'
  const live = useLiveEngineStore()
  live.status = { connected: true, ego: null, connection_health: { world_id: worldBefore } }
  vi.spyOn(live, 'refresh').mockResolvedValue(undefined)
  const wrapper = mount(BrakePad, { global: { plugins: [pinia] } })
  wrappers.push(wrapper)
  return { wrapper, app, live }
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('crypto', webcrypto)
  vi.mocked(confirmDialog).mockResolvedValue(true)
  vi.mocked(api.importStandardSceneFile).mockImplementation(async file => ({ id: sha256, bytes: file.size, format: 'OpenDRIVE' } as never))
  vi.mocked(fetchEngineGateway).mockResolvedValue({ session: session() } as never)
})
afterEach(() => {
  wrappers.splice(0).forEach(wrapper => wrapper.unmount())
  vi.useRealTimers()
  sessionStorage.removeItem(key)
  vi.unstubAllGlobals()
})

describe('专用制动试验场', () => {
  it('允许空车旁观世界，经确认生成新世界并核对散列、来源与挂载提示', async () => {
    vi.mocked(confirmDialog).mockResolvedValueOnce(false)
    vi.mocked(fetchEngineGateway).mockResolvedValueOnce({ session: session() } as never)
      .mockResolvedValueOnce({ session: session('42') } as never)
    vi.mocked(api.loadOpenDrive).mockImplementation(async (_, { requestId }) => complete(requestId))
    const { wrapper, live } = setup()
    const button = wrapper.get('[data-testid=brake-pad-load]')
    await button.trigger('click')
    await flushPromises()
    expect(confirmDialog).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining('无法原样恢复') }))
    expect(api.importStandardSceneFile).not.toHaveBeenCalled()
    await button.trigger('click')
    await button.trigger('click')
    await vi.waitFor(() => expect(wrapper.emitted('loaded')).toHaveLength(1))
    const { gatewayId, source, sensors } = session()
    expect(api.loadOpenDrive).toHaveBeenCalledExactlyOnceWith(sha256,
      { requestId: expect.any(String), expectedGateway: { gatewayId, source, sensors } }, expect.any(AbortSignal))
    expect(live.refresh).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('创建 Model 3')
    expect(sessionStorage.getItem(key)).toBeNull()
    expect(wrapper.emitted('busy')).toEqual([[false], [true], [false], [true], [false]])
  })
  it('接管、运行、安全停车锁与不一致的文件回执均不得生成地图', async () => {
    const { wrapper, app, live } = setup()
    const button = wrapper.get('button')
    await wrapper.setProps({ locked: true })
    expect(button.attributes('disabled')).toBeDefined()
    app.runState = 'RUNNING'
    await wrapper.setProps({ locked: false })
    expect(button.attributes('disabled')).toBeDefined()
    app.runState = 'idle'
    live.status = { ...live.status, safety: { emergency_stop: true } }
    await flushPromises()
    expect(button.attributes('disabled')).toBeDefined()
    live.status = { ...live.status, safety: { emergency_stop: false } }
    await flushPromises()
    vi.mocked(api.importStandardSceneFile).mockResolvedValue({ id: 'b'.repeat(64), format: 'OpenDRIVE' } as never)
    await button.trigger('click')
    await vi.waitFor(() => expect(wrapper.text()).toContain('摘要不符'))
    expect(api.loadOpenDrive).not.toHaveBeenCalled()
  })
  it('丢失响应并刷新后只读取同一请求，世界未确认时不能重发', async () => {
    vi.mocked(api.loadOpenDrive).mockRejectedValue(new Error('offline'))
    const first = setup()
    await first.wrapper.get('button').trigger('click')
    await vi.waitFor(() => expect(first.wrapper.text()).toContain('只读核对试验场'))
    const { requestId } = JSON.parse(sessionStorage.getItem(key)!)
    expect(requestId).toBe(vi.mocked(api.loadOpenDrive).mock.calls[0][1].requestId)
    wrappers.pop()!.unmount()
    vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
    vi.mocked(api.getOpenDriveLoad).mockResolvedValue(complete(requestId))
    const second = setup()
    await flushPromises()
    expect(second.wrapper.emitted('loaded')).toBeUndefined()
    expect(second.wrapper.text()).toContain('网关尚未确认')
    vi.mocked(fetchEngineGateway).mockResolvedValue({ session: session('42') } as never)
    await vi.advanceTimersByTimeAsync(1500)
    expect(second.wrapper.emitted('loaded')).toHaveLength(1)
    expect(vi.mocked(api.getOpenDriveLoad).mock.calls.map(args => args.slice(0, 2))).toEqual([[sha256, requestId], [sha256, requestId]])
    expect(api.loadOpenDrive).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem(key)).toBeNull()
  })
  it('回读地图摘要不符时保留未确认的原请求，拒绝标记加载成功', async () => {
    const requestId = crypto.randomUUID()
    sessionStorage.setItem(key, JSON.stringify({ sha256, requestId, worldBefore, gatewayId, exact: true }))
    const row = complete(requestId)
    row.world.opendriveSha256 = 'f'.repeat(64)
    vi.mocked(api.getOpenDriveLoad).mockResolvedValue(row)
    const { wrapper } = setup()
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('地图摘要与制动试验场不一致')
    expect(wrapper.emitted('loaded')).toBeUndefined()
    expect(sessionStorage.getItem(key)).not.toBeNull()
    expect(api.loadOpenDrive).not.toHaveBeenCalled()
  })
})
