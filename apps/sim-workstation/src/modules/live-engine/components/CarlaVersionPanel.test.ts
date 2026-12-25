import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setApiActor } from '../../../shared/http/index'
import { type CarlaVersionStatus } from '../contracts/index'
import CarlaVersionPanel from './CarlaVersionPanel.vue'

const path = '/api/v1/engine/carla-versions'
const baseline: CarlaVersionStatus = {
  versions: [{ version: '1.0', installed: true }, { version: '0.9', installed: true }],
  selectedVersion: '1.0', runningVersion: '1.0', operation: null,
}
function reply(data: CarlaVersionStatus) {
  return new Response(JSON.stringify({ code: 0, data }), { status: 200 })
}
function setup(fetch: ReturnType<typeof vi.fn>, active = true) {
  vi.stubGlobal('fetch', fetch)
  return mount(CarlaVersionPanel, {
    props: { active, runLocked: false, controlBusy: false },
    global: { stubs: { AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' } } },
  })
}
afterEach(() => {
  setApiActor(null)
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
describe('工作站 CARLA 版本选择', () => {
  it('切换成功后若 RPC 正在重连，会继续读取直至显示实际版本', async () => {
    vi.useFakeTimers()
    const done: CarlaVersionStatus = {
      ...baseline, operation: { state: 'succeeded', message: '已切换', targetVersion: '1.0' },
    }
    const fetch = vi.fn().mockResolvedValueOnce(reply({ ...done, runningVersion: null }))
      .mockResolvedValueOnce(reply(done))
    const wrapper = setup(fetch)
    await flushPromises()
    expect(wrapper.get('[data-testid="carla-version-running"]').text()).toBe('尚未确认')
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-testid="carla-version-running"]').text()).toBe('CARLA 1.0')
    await vi.advanceTimersByTimeAsync(4000)
    expect(fetch).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it('打开和选择只读，显式提交 family 后轮询，保留 RPC 的实际补丁版本', async () => {
    vi.useFakeTimers()
    const switching: CarlaVersionStatus = { ...baseline, operation: { state: 'switching', message: '正在启动', targetVersion: '0.9' } }
    const fetch = vi.fn()
      .mockResolvedValueOnce(reply(baseline))
      .mockResolvedValueOnce(reply(switching))
      .mockResolvedValueOnce(reply({ ...baseline, selectedVersion: '0.9', runningVersion: '0.9.16' }))
    const wrapper = setup(fetch, false)
    expect(fetch).not.toHaveBeenCalled()
    await wrapper.setProps({ active: true })
    await flushPromises()
    await wrapper.get('input[value="0.9"]').setValue()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][0]).toBe(path)
    expect(wrapper.get('[data-testid="carla-version-running"]').text()).toBe('CARLA 1.0')
    setApiActor('operator')
    await wrapper.get('[data-testid="carla-version-apply"]').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls[1]).toEqual([path + '/select', expect.objectContaining({
      method: 'POST', body: JSON.stringify({ version: '0.9' }), headers: expect.objectContaining({ 'X-AW-User': 'operator' }),
    })])
    expect(wrapper.get('[data-testid="carla-version-apply"]').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()
    expect(wrapper.get('[data-testid="carla-version-running"]').text()).toBe('CARLA 0.9.16')
    expect(wrapper.get('[data-testid="carla-version-apply"]').text()).toBe('当前版本已运行')
    expect(fetch.mock.calls[2][0]).toBe(path)
    expect(wrapper.emitted('switching')?.slice(-1)).toEqual([[false]])
    wrapper.unmount()
  })
  it('已安装版本可冷启动，缺包和活动 Run 禁止切换', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({
      ...baseline, versions: [{ version: '1.0', installed: false }, { version: '0.9', installed: true }], runningVersion: null,
    }))
    const wrapper = setup(fetch)
    await flushPromises()
    expect(wrapper.get('input[value="1.0"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('未安装')
    expect(wrapper.get('[data-testid="carla-version-running"]').text()).toBe('尚未确认')
    await wrapper.get('input[value="0.9"]').setValue()
    const button = wrapper.get('[data-testid="carla-version-apply"]')
    expect(button.text()).toBe('启动所选版本')
    expect(button.attributes('disabled')).toBeUndefined()
    await wrapper.setProps({ runLocked: true })
    expect(button.attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('释放控制权')
    await button.trigger('click')
    expect(fetch).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
  it('被服务器拒绝时展示回执，刷新只读取状态', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(reply(baseline))
      .mockResolvedValueOnce(new Response(JSON.stringify({ message: '正在执行 Run，请先停止。' }), { status: 409 }))
      .mockResolvedValueOnce(reply(baseline))
    const wrapper = setup(fetch)
    await flushPromises()
    await wrapper.get('input[value="0.9"]').setValue()
    await wrapper.get('[data-testid="carla-version-apply"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('正在执行 Run')
    expect(wrapper.get('[data-testid="carla-version-apply"]').attributes('disabled')).toBeDefined()
    await wrapper.get('.observations button').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.map(([, init]) => init.method ?? 'GET')).toEqual(['GET', 'POST', 'GET'])
    wrapper.unmount()
  })
  it('卸载时取消正在读取的观察，停止后台轮询', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn().mockResolvedValueOnce(reply({
      ...baseline, operation: { state: 'switching', message: '启动中', targetVersion: '1.0' },
    })).mockImplementationOnce(() => new Promise(() => {}))
    const wrapper = setup(fetch)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(2000)
    const signal = fetch.mock.calls[1][1].signal
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(10000)
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
