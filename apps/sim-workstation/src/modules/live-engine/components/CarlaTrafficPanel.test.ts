import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { carlaParticipantsApi, ParticipantNotSubmitted } from '../services/carlaParticipants'
import CarlaTrafficPanel from './CarlaTrafficPanel.vue'
import { participantOperations } from '../services/useCarlaParticipants'
vi.mock('../services/carlaParticipants', async original => ({ ...await original<any>(), carlaParticipantsApi: { observe: vi.fn(), blueprints: vi.fn(), apply: vi.fn(), stop: vi.fn() } }))
const gatewayId = 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', requestId = '7db8a3ce-af09-4569-bc77-9259d1635290'
const source = { worldId: '13359419336507122940', egoId: 34, cameraId: 42 }
const batch = (kind = 'traffic') => ({ planId: requestId, requestId, lastRequestId: requestId, kind, state: 'running', actorIds: [110], spawned: 1, requested: 1, stepIndex: kind === 'traffic' ? null : 0, error: null })
const snapshot = (plans: any[] = []) => ({ ok: true, gatewayId, source, plans, capabilities: { traffic: true, pedestrians: true } })
const props = (mode: 'traffic' | 'pedestrians' = 'traffic') => ({ mode, status: { connected: true }, locked: false,
  sensorFeed: { session: { world_id: source.worldId, ego_id: 34, camera_id: 42, active: true }, engineHealth: { connected: true, world_id: source.worldId }, engineHealthReceivedAtMs: performance.now() }, statusReceivedAtMs: performance.now() })
const stubs = {
  AwPanel: { props: ['title', 'subtitle'], template: '<section><h2>{{title}}</h2><p>{{subtitle}}</p><slot /></section>' },
  AwButton: { props: ['disabled', 'loading'], template: '<button :disabled="disabled || loading"><slot /></button>' },
  AwInput: { props: ['modelValue', 'disabled', 'ariaLabel'], emits: ['update:modelValue'], template: '<input :value="modelValue" :disabled="disabled" :aria-label="ariaLabel" @input="$emit(\'update:modelValue\', $event.target.value)" />' },
}
const wrappers: ReturnType<typeof mount>[] = []
async function setup(mode: 'traffic' | 'pedestrians' = 'traffic') {
  const w = mount(CarlaTrafficPanel, { props: props(mode), global: { stubs } }); wrappers.push(w); await flushPromises(); return w
}
beforeEach(() => {
  vi.resetAllMocks(); participantOperations.pending.value = null; vi.spyOn(crypto, 'randomUUID').mockReturnValue(requestId)
  vi.mocked(carlaParticipantsApi.observe).mockResolvedValue(snapshot() as any)
  vi.mocked(carlaParticipantsApi.blueprints).mockResolvedValue({ vehicle: ['vehicle.audi.a2'], pedestrian: ['walker.pedestrian.0007'] })
})
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); participantOperations.pending.value = null; vi.restoreAllMocks(); vi.useRealTimers() })

describe('CARLA页交通流与行人剧本分离', () => {
  it('挂载只读；交通参数显式应用后显示真实数量和Actor，不把提交当创建成功', async () => {
    const w = await setup()
    expect(carlaParticipantsApi.observe).toHaveBeenCalledTimes(1); expect(carlaParticipantsApi.apply).not.toHaveBeenCalled()
    await w.get('[data-testid="traffic-count"]').setValue('2')
    await w.get('[data-testid="traffic-speed"]').setValue('15')
    vi.mocked(carlaParticipantsApi.apply).mockResolvedValue({ ...snapshot([{ ...batch(), requested: 2 }]), planId: requestId } as any)
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(carlaParticipantsApi.apply).toHaveBeenCalledWith(requestId, { gatewayId, source }, { kind: 'traffic', count: 2, distanceM: 35, spacingM: 12, speedKmh: 15, blueprint: 'vehicle.audi.a2' }, expect.any(AbortSignal))
    expect(w.text()).toContain('实际创建 1 / 请求 2'); expect(w.text()).toContain('Actor ID：110')
    expect(w.emitted('changed')).toHaveLength(1)
  })
  it('默认蓝图按当前引擎实际清单校正：缺失时取同类首选，执行不再提交0.9.x旧ID', async () => {
    vi.mocked(carlaParticipantsApi.blueprints).mockResolvedValue({ vehicle: ['vehicle.ue4.audi.tt', 'vehicle.lincoln.mkz'], pedestrian: ['walker.pedestrian.0037'] })
    const w = await setup()
    expect(w.text()).toContain('引擎当前提供 2 个车辆蓝图，例如 vehicle.ue4.audi.tt / vehicle.lincoln.mkz')
    vi.mocked(carlaParticipantsApi.apply).mockResolvedValue({ ...snapshot([batch()]), planId: requestId } as any)
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(vi.mocked(carlaParticipantsApi.apply).mock.calls[0][2]).toMatchObject({ blueprint: 'vehicle.ue4.audi.tt' })
    const pedestrian = await setup('pedestrians')
    expect(pedestrian.text()).toContain('引擎当前提供 1 个行人蓝图，例如 walker.pedestrian.0037')
    expect((pedestrian.get('[aria-label="剧本行人蓝图"]').element as HTMLInputElement).value).toBe('walker.pedestrian.0037')
  })
  it('行人分段包含等待和横穿，新增停止段按仿真时间发送；交通表单不出现', async () => {
    const w = await setup('pedestrians')
    expect(w.find('[data-testid="traffic-speed"]').exists()).toBe(false)
    expect(w.findAll('[data-testid="pedestrian-step"]')).toHaveLength(2)
    await w.get('[data-testid="pedestrian-add-step"]').trigger('click')
    expect(w.findAll('[data-testid="pedestrian-step"]')).toHaveLength(3)
    vi.mocked(carlaParticipantsApi.apply).mockResolvedValue({ ...snapshot([batch('pedestrians')]), planId: requestId } as any)
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(vi.mocked(carlaParticipantsApi.apply).mock.calls[0][2]).toEqual({ kind: 'pedestrians', count: 1, distanceM: 35, spacingM: 3, lateralM: 3.2, blueprint: 'walker.pedestrian.0007',
      steps: [{ durationS: 2, speedMps: 0, headingDeg: 0 }, { durationS: 6, speedMps: 1.2, headingDeg: -90 }, { durationS: 2, speedMps: 0, headingDeg: 0 }] })
    expect(w.text()).toContain('90°右方、-90°左方')
  })
  it('无新网关仍可编辑草稿，非法输入或世界租约阻止任何执行', async () => {
    vi.mocked(carlaParticipantsApi.observe).mockRejectedValueOnce(new Error('请更新网关后刷新；草稿已保留。'))
    const w = await setup()
    await w.get('[data-testid="traffic-speed"]').setValue('22')
    expect((w.get('[data-testid="traffic-speed"]').element as HTMLInputElement).value).toBe('22')
    expect(w.get('[data-testid="participants-apply"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="participants-refresh"]').trigger('click'); await flushPromises()
    await w.get('[data-testid="traffic-count"]').setValue('21')
    expect(w.text()).toContain('数量需为1–20的整数')
    await w.get('[data-testid="traffic-count"]').setValue('2')
    await w.setProps({ locked: true })
    expect(w.get('[data-testid="participants-apply"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="traffic-speed"]').attributes('disabled')).toBeUndefined()
    expect(carlaParticipantsApi.apply).not.toHaveBeenCalled()
  })
  it('写响应未知不重发；GET未找到同请求继续锁，确认原请求才解锁', async () => {
    const w = await setup()
    vi.mocked(carlaParticipantsApi.apply).mockRejectedValueOnce(new Error('写回执丢失'))
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(true)
    expect(w.get('[data-testid="participants-apply"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="participants-refresh"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(true)
    vi.mocked(carlaParticipantsApi.observe).mockResolvedValueOnce(snapshot([batch()]) as any)
    await w.get('[data-testid="participants-refresh"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(false)
    expect(carlaParticipantsApi.apply).toHaveBeenCalledTimes(1)
  })
  it('预检明确拒绝不误锁成写未知，失败批次原因仍显示且允许清残留', async () => {
    const w = await setup()
    vi.mocked(carlaParticipantsApi.apply).mockRejectedValueOnce(new ParticipantNotSubmitted('来源不符，未提交'))
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(false)
    vi.mocked(carlaParticipantsApi.apply).mockResolvedValueOnce({ ...snapshot([{ ...batch(), state: 'failed', error: '第二辆蓝图生成点被占用' }]), planId: requestId } as any)
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('第二辆蓝图生成点被占用')
    expect(w.get('[data-testid="participants-stop"]').attributes('disabled')).toBeUndefined()
  })
  it('换源/断线取消在途请求且拒晚回，保留草稿和未确认身份', async () => {
    const w = await setup()
    let finish!: (value: any) => void
    vi.mocked(carlaParticipantsApi.apply).mockReturnValue(new Promise(yes => { finish = yes }))
    await w.get('[data-testid="traffic-count"]').setValue('4')
    await w.get('[data-testid="participants-apply"]').trigger('click')
    await w.setProps({ sensorFeed: { ...props().sensorFeed, session: { ...props().sensorFeed.session, ego_id: 99 } } })
    expect(vi.mocked(carlaParticipantsApi.apply).mock.calls[0][3]?.aborted).toBe(true)
    finish({ ...snapshot([batch()]), planId: requestId }); await flushPromises()
    expect(w.find('[data-testid="participant-batch"]').exists()).toBe(false)
    expect(w.emitted('changed')).toBeUndefined()
    expect((w.get('[data-testid="traffic-count"]').element as HTMLInputElement).value).toBe('4')
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(true)
    expect(w.get('[data-testid="participants-apply"]').attributes('disabled')).toBeDefined()
  })
  it('只展示当前类型批次，停止只提交目标批ID；卸载不会暗中停止其它参与者', async () => {
    vi.mocked(carlaParticipantsApi.observe).mockResolvedValueOnce(snapshot([batch(), { ...batch('pedestrians'), planId: gatewayId, requestId: gatewayId, lastRequestId: gatewayId }]) as any)
    const w = await setup()
    expect(w.findAll('[data-testid="participant-batch"]')).toHaveLength(1)
    vi.mocked(carlaParticipantsApi.stop).mockResolvedValueOnce({ ...snapshot([{ ...batch(), state: 'stopped', actorIds: [] }]), planId: requestId } as any)
    await w.get('[data-testid="participants-stop"]').trigger('click'); await flushPromises()
    expect(carlaParticipantsApi.stop).toHaveBeenCalledWith(requestId, { gatewayId, source }, requestId, expect.any(AbortSignal))
    expect(w.text()).toContain('已停止并清理')
    w.unmount(); wrappers.splice(wrappers.indexOf(w), 1)
    expect(carlaParticipantsApi.stop).toHaveBeenCalledTimes(1)
  })
  it('后台只读轮询不阻止停止，并且取消读的晚结果不能回滚停止状态', async () => {
    vi.useFakeTimers()
    vi.mocked(carlaParticipantsApi.observe).mockResolvedValueOnce(snapshot([batch()]) as any)
    const w = await setup()
    let finishRead!: (value: any) => void
    vi.mocked(carlaParticipantsApi.observe).mockReturnValueOnce(new Promise(yes => { finishRead = yes }))
    await vi.advanceTimersByTimeAsync(2000)
    expect(w.get('[data-testid="participants-stop"]').attributes('disabled')).toBeUndefined()
    vi.mocked(carlaParticipantsApi.stop).mockResolvedValueOnce({ ...snapshot([{ ...batch(), state: 'stopped', actorIds: [] }]), planId: requestId } as any)
    await w.get('[data-testid="participants-stop"]').trigger('click'); await flushPromises()
    expect(vi.mocked(carlaParticipantsApi.observe).mock.calls[1][0]?.aborted).toBe(true)
    finishRead(snapshot([batch()])); await flushPromises()
    expect(w.text()).toContain('已停止并清理')
  })
  it('交通未知写身份跨行人标签/卸载保留，切页不能开启另一条写路径', async () => {
    const traffic = await setup(), pedestrian = await setup('pedestrians')
    vi.mocked(carlaParticipantsApi.apply).mockRejectedValueOnce(new Error('回执丢失'))
    await traffic.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    expect(pedestrian.get('[data-testid="participants-apply"]').attributes('disabled')).toBeDefined()
    traffic.unmount(); wrappers.splice(wrappers.indexOf(traffic), 1)
    const later = await setup()
    expect(later.find('[data-testid="participants-pending"]').exists()).toBe(true)
    expect(carlaParticipantsApi.apply).toHaveBeenCalledTimes(1)
    vi.mocked(carlaParticipantsApi.observe).mockResolvedValueOnce(snapshot([batch()]) as any)
    await pedestrian.get('[data-testid="participants-refresh"]').trigger('click'); await flushPromises()
    expect(later.get('[data-testid="participants-apply"]').attributes('disabled')).toBeUndefined()
  })
  it('新世界GET明确旧请求source_changed可解除未知；旧Actor依然不可操作', async () => {
    const w = await setup()
    vi.mocked(carlaParticipantsApi.apply).mockRejectedValueOnce(new Error('回执丢失'))
    await w.get('[data-testid="participants-apply"]').trigger('click'); await flushPromises()
    await w.setProps({ sensorFeed: { ...props().sensorFeed, session: { ...props().sensorFeed.session, ego_id: 99 } } })
    vi.mocked(carlaParticipantsApi.observe).mockResolvedValueOnce({ ...snapshot([{ ...batch(), state: 'source_changed', error: '原世界已失效' }]), source: { ...source, egoId: 99 } } as any)
    await w.get('[data-testid="participants-refresh"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="participants-pending"]').exists()).toBe(false)
    expect(w.get('[data-testid="participants-stop"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="participants-apply"]').attributes('disabled')).toBeUndefined()
    expect(carlaParticipantsApi.stop).not.toHaveBeenCalled()
  })
})
