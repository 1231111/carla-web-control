import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { CarlaRuntimeNotSubmitted, carlaRuntimeApi } from '../services/carlaRuntime'
import CarlaRuntimePanel from './CarlaRuntimePanel.vue'
vi.mock('../services/carlaRuntime', async original => ({ ...await original<any>(), carlaRuntimeApi: { getStatus: vi.fn(), start: vi.fn(), connect: vi.fn() } }))
const status = () => ({ connected: false, ego: null, camera_geometry: null, connected_at: null, phase: 'RPC可用' })
const runtime = (running = true, rpc = true) => ({ running, rpc_port_open: rpc })
const wrappers: ReturnType<typeof mount>[] = []
async function setup(props: Record<string, unknown> = {}) {
  const w = mount(CarlaRuntimePanel, { props: { status: status(), ...props }, global: { stubs: {
    AwPanel: { template: '<section><slot /></section>' },
    AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
  } } }); wrappers.push(w); await flushPromises(); return w
}
beforeEach(() => { vi.resetAllMocks(); vi.mocked(carlaRuntimeApi.getStatus).mockResolvedValue(runtime() as any) })
afterEach(() => wrappers.splice(0).forEach(w => w.unmount()))
describe('本页原生CARLA启动连接面板', () => {
  it('mount只读取运行状态；点击连接才提交，后台排队不显示连接成功或允许重复', async () => {
    const w = await setup()
    expect(carlaRuntimeApi.getStatus).toHaveBeenCalledTimes(1)
    expect(carlaRuntimeApi.start).not.toHaveBeenCalled(); expect(carlaRuntimeApi.connect).not.toHaveBeenCalled()
    vi.mocked(carlaRuntimeApi.connect).mockResolvedValue({ ok: true, accepted: true, operation: { id: 'op1' } })
    await w.get('[data-testid="runtime-connect"]').trigger('click'); await flushPromises()
    expect(carlaRuntimeApi.connect).toHaveBeenCalledWith(status(), expect.any(AbortSignal))
    expect(w.emitted('changed')).toHaveLength(1)
    expect(w.text()).toContain('已提交连接请求'); expect(w.text()).toContain('后台操作仍在排队')
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeDefined()
  })
  it('Run租约或已连接会话禁止启动和重新连接，刷新仅GET', async () => {
    const w = await setup({ locked: true })
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeDefined()
    await w.setProps({ locked: false, status: { ...status(), connected: true, ego: { id: 34 } } })
    await w.get('[data-testid="runtime-refresh"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('已连接 · 保留当前世界')
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="runtime-start"]').attributes('disabled')).toBeDefined()
    expect(carlaRuntimeApi.start).not.toHaveBeenCalled(); expect(carlaRuntimeApi.connect).not.toHaveBeenCalled()
  })
  it('后台未运行时仅点击启动，RPC未开放不能自动连接', async () => {
    vi.mocked(carlaRuntimeApi.getStatus).mockResolvedValue(runtime(false, false) as any)
    const w = await setup()
    vi.mocked(carlaRuntimeApi.start).mockResolvedValue({ ok: true, runtime: runtime(true, false) })
    expect(w.get('[data-testid="runtime-start"]').attributes('disabled')).toBeUndefined()
    await w.get('[data-testid="runtime-start"]').trigger('click'); await flushPromises()
    expect(carlaRuntimeApi.start).toHaveBeenCalledTimes(1); expect(carlaRuntimeApi.connect).not.toHaveBeenCalled()
    expect(w.get('[data-testid="runtime-start"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeDefined()
  })
  it('写响应失败保留未知态，不自动再次提交', async () => {
    vi.mocked(carlaRuntimeApi.connect).mockRejectedValue(new Error('请求超时'))
    const w = await setup()
    await w.get('[data-testid="runtime-connect"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('操作结果尚未确认')
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeDefined()
    expect(carlaRuntimeApi.connect).toHaveBeenCalledTimes(1)
  })
  it('只读预检拒绝不是已提交未知态，刷新后仍可显式操作', async () => {
    vi.mocked(carlaRuntimeApi.connect).mockRejectedValue(new CarlaRuntimeNotSubmitted('后台操作尚未完成'))
    const w = await setup()
    await w.get('[data-testid="runtime-connect"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('后台操作尚未完成')
    expect(w.text()).not.toContain('操作结果尚未确认')
    expect(w.get('[data-testid="runtime-connect"]').attributes('disabled')).toBeUndefined()
  })
  it('来源变化中止请求，迟到结果和卸载不能发布成功', async () => {
    let finish!: (value: any) => void
    vi.mocked(carlaRuntimeApi.connect).mockReturnValue(new Promise(yes => { finish = yes }))
    const w = await setup()
    await w.get('[data-testid="runtime-connect"]').trigger('click')
    const signal = vi.mocked(carlaRuntimeApi.connect).mock.calls[0][1]!
    await w.setProps({ status: { ...status(), connected: true, ego: { id: 34 } } })
    expect(signal.aborted).toBe(true)
    finish({ ok: true, accepted: true, operation: { id: 'late' } }); await flushPromises()
    expect(w.emitted('changed')).toBeUndefined(); expect(w.text()).not.toContain('已提交连接请求')
    w.unmount(); wrappers.splice(wrappers.indexOf(w), 1)
  })
})
