import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import EngineGatewayPanel from './EngineGatewayPanel.vue'

const envelope = () => ({ code: 0, data: { status: 'available', checkedAt: 100, roundTripMs: 2, executionReady: false,
  session: { schemaVersion: '1.0', gatewayId: 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', engine: 'carla', connected: true, observedAt: 100,
    source: { worldId: '13359419336507122940', egoId: 34, cameraId: 42 }, clock: { frame: 100, simulationTime: 5, ageMs: 10 }, sensors: [],
    detector: { model: 'YOLOX-S COCO', modelId: 'yolox_s', inputWidth: 640, inputHeight: 640, confidenceThreshold: .35, inferenceMs: 350, measuredHz: 2 },
    capabilities: { observe: true, runLifecycle: false, synchronousStep: false, pause: false, rawRecording: false, algorithmExecution: false }, limitations: ['真实运行生命周期尚未接通'] } } })
const props = () => ({ status: { connected: true, world_id: 'old', ego: { id: 99 } }, statusReceivedAtMs: 0,
  sensorFeed: { session: { world_id: '13359419336507122940', ego_id: 34, camera_id: 42, active: true },
    engineHealth: { connected: true, world_id: '13359419336507122940' }, engineHealthReceivedAtMs: 0 } })
const response = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status })
const stubs = { AwPanel: { template: '<section><slot /></section>' }, AwButton: { props: ['loading', 'disabled'], template: '<button :disabled="loading || disabled"><slot /></button>' }, RouterLink: { template: '<a><slot /></a>' } }
const wrappers: ReturnType<typeof mount>[] = []
function tracked(options = {}) { const w = mount(EngineGatewayPanel, { props: props(), global: { stubs }, ...options }); wrappers.push(w); return w }
beforeEach(() => { vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] }) })
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('车辆运行页统一网关面板', () => {
  it('初入仅GET一次，准确显示原世界和模型；明确Run/20Hz/归档未完成', async () => {
    const fetch = vi.fn().mockResolvedValue(response(envelope())); vi.stubGlobal('fetch', fetch)
    const w = tracked(); await flushPromises()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][0]).toBe('/api/v1/engine/gateway'); expect(fetch.mock.calls[0][1].method).toBe('GET')
    expect(w.get('[data-testid="gateway-world"]').text()).toBe('13359419336507122940')
    expect(w.get('[data-testid="engine-gateway-panel"]').attributes('data-confirmed')).toBe('true')
    expect(w.text()).toContain('YOLOX-S COCO'); expect(w.text()).toContain('20Hz未验证'); expect(w.text()).toContain('尚未接通')
    expect(w.text()).toContain('统一Run是否绑定')
    await vi.advanceTimersByTimeAsync(2000); expect(fetch).toHaveBeenCalledTimes(1)
    await w.get('[data-testid="gateway-refresh"]').trigger('click'); await flushPromises(); expect(fetch).toHaveBeenCalledTimes(2)
  })
  it('等待首个来源时不误确认，真实源到达可匹配，换源立即清确认而不自动写或重试', async () => {
    const fetch = vi.fn().mockResolvedValue(response(envelope())); vi.stubGlobal('fetch', fetch)
    const w = tracked({ props: { ...props(), sensorFeed: null, status: null } }); await flushPromises()
    expect(w.get('[data-testid="gateway-verdict"]').text()).toContain('等待当前真实来源')
    await w.setProps(props()); expect(w.get('[data-testid="engine-gateway-panel"]').attributes('data-confirmed')).toBe('true')
    await w.setProps({ sensorFeed: { ...props().sensorFeed, session: { ...props().sensorFeed.session, ego_id: 35 } } })
    expect(w.find('[data-testid="gateway-session"]').exists()).toBe(false)
    expect(w.get('[data-testid="engine-gateway-panel"]').attributes('data-confirmed')).toBe('false')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('旧服务503显示未加载原因，刷新失败清之前成功值，卸载后不显示晚响应', async () => {
    let resolve!: (value: Response) => void
    const fetch = vi.fn().mockResolvedValueOnce(response(envelope())).mockResolvedValueOnce(response({ message: '旧服务尚未加载引擎会话接口' }, 503))
      .mockReturnValueOnce(new Promise<Response>(yes => { resolve = yes }))
    vi.stubGlobal('fetch', fetch)
    const w = tracked(); await flushPromises()
    await w.get('[data-testid="gateway-refresh"]').trigger('click'); await flushPromises()
    expect(w.get('[data-testid="gateway-error"]').text()).toContain('旧服务尚未加载')
    expect(w.find('[data-testid="gateway-session"]').exists()).toBe(false)
    await w.get('[data-testid="gateway-refresh"]').trigger('click'); await flushPromises()
    w.unmount(); wrappers.splice(wrappers.indexOf(w), 1)
    expect(fetch.mock.calls[2][1].signal.aborted).toBe(true)
    resolve(response(envelope())); await flushPromises(); expect(fetch).toHaveBeenCalledTimes(3)
  })
})
