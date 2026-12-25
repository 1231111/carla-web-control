import { afterEach, describe, expect, it, vi } from 'vitest'
import { setApiActor } from '../../../shared/http/index'
import { carlaParticipantsApi, parseParticipantObservation, ParticipantNotSubmitted, validateParticipantPlan,
  type ParticipantPlan } from './carlaParticipants'
const gatewayId = 'b3ee9f33-e440-454c-9e4a-630d2c04c15b', requestId = '7db8a3ce-af09-4569-bc77-9259d1635290'
const source = { worldId: '13359419336507122940', egoId: 34, cameraId: 42 }
const gateway = { gatewayId, source }
const plan: ParticipantPlan = { kind: 'traffic', count: 3, distanceM: 35, spacingM: 12, speedKmh: 20, blueprint: 'vehicle.audi.a2' }
const batch = (id = requestId) => ({ planId: id, requestId: id, lastRequestId: id, kind: 'traffic', state: 'running',
  actorIds: [101, 102, 103], spawned: 3, requested: 3, stepIndex: null, error: null })
const snapshot = (plans: any[] = []) => ({ ok: true, ...gateway, plans, capabilities: { traffic: true, pedestrians: true } })
const response = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status })
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

describe('真实交通与行人协议', () => {
  it('参与者应用使用 viewer 身份，禁止 403 后降级重试', async () => {
    const send = vi.fn().mockResolvedValueOnce(response(snapshot())).mockResolvedValueOnce(response({ message: '拒绝' }, 403))
    vi.stubGlobal('fetch', send)
    setApiActor('viewer')
    try {
      await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toThrow()
      expect(new Headers(send.mock.calls[1][1].headers).get('X-AW-User')).toBe('viewer')
      expect(send).toHaveBeenCalledTimes(2)
    } finally { setApiActor(null) }
  })
  it('世界ID严格保留十进制字符串，拒绝JS已失真的数字和虚假创建计数', () => {
    expect(parseParticipantObservation(snapshot()).source.worldId).toBe(source.worldId)
    expect(() => parseParticipantObservation({ ...snapshot(), source: { ...source, worldId: Number(source.worldId) } })).toThrow('来源')
    expect(() => parseParticipantObservation(snapshot([{ ...batch(), spawned: 0 }]))).toThrow('批次回执')
  })
  it('交通投放前GET核源，POST携带唯一请求身份且不切图/重建自车', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(snapshot())).mockResolvedValueOnce(response({ ...snapshot([batch()]), planId: requestId }))
    vi.stubGlobal('fetch', fetch)
    expect((await carlaParticipantsApi.apply(requestId, gateway, plan)).plans[0].actorIds).toEqual([101, 102, 103])
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/engine-api/scenario/participants', '/engine-api/scenario/participants/apply'])
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ requestId, expectedGateway: gateway, plan })
    expect(fetch.mock.calls[0][1].method).toBeUndefined()
    expect(fetch.mock.calls[1][1].method).toBe('POST')
  })
  it('行人发送显式等待/行走分段，速度单位不与交通km/h混淆', async () => {
    const pedestrian: ParticipantPlan = { kind: 'pedestrians', count: 1, distanceM: 35, spacingM: 3, lateralM: 3.2,
      blueprint: 'walker.pedestrian.0007', steps: [{ durationS: 2, speedMps: 0, headingDeg: 0 }, { durationS: 6, speedMps: 1.2, headingDeg: -90 }] }
    const actual = { ...batch(), kind: 'pedestrians', actorIds: [110], spawned: 1, requested: 1, stepIndex: 0 }
    const fetch = vi.fn().mockResolvedValueOnce(response(snapshot())).mockResolvedValueOnce(response({ ...snapshot([actual]), planId: requestId }))
    vi.stubGlobal('fetch', fetch)
    await carlaParticipantsApi.apply(requestId, gateway, pedestrian)
    expect(JSON.parse(fetch.mock.calls[1][1].body).plan).toEqual(pedestrian)
    expect(JSON.parse(fetch.mock.calls[1][1].body).plan).not.toHaveProperty('speedKmh')
  })
  it('非法计数/速度/蓝图/空剧本在任何网络调用前拒绝', async () => {
    const fetch = vi.fn(); vi.stubGlobal('fetch', fetch)
    await expect(carlaParticipantsApi.apply(requestId, gateway, { ...plan, count: 1.5, speedKmh: Number.NaN, blueprint: 'vehicle.*' })).rejects.toBeInstanceOf(ParticipantNotSubmitted)
    const issues = validateParticipantPlan({ kind: 'pedestrians', count: 13, distanceM: 35, spacingM: 3, lateralM: 16, blueprint: 'vehicle.audi.a2', steps: [] })
    expect(issues).toHaveLength(4)
    expect(fetch).not.toHaveBeenCalled()
  })
  it('预检网关/世界不符或能力未接入不发送POST', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response({ ...snapshot(), gatewayId: requestId }))
      .mockResolvedValueOnce(response({ ...snapshot(), capabilities: { traffic: false, pedestrians: true } }))
    vi.stubGlobal('fetch', fetch)
    await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toThrow('来源已变化')
    await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toThrow('尚未提供')
    expect(fetch.mock.calls.every(call => call[1].method !== 'POST')).toBe(true)
  })
  it('交通与行人共享单在途，取消预检后即使晚GET返回也不发送POST', async () => {
    let finish!: (value: Response) => void
    const fetch = vi.fn().mockReturnValue(new Promise<Response>(yes => { finish = yes })); vi.stubGlobal('fetch', fetch)
    const controller = new AbortController()
    const command = carlaParticipantsApi.apply(requestId, gateway, plan, controller.signal)
    await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toThrow('未排队')
    const rejection = expect(command).rejects.toBeInstanceOf(ParticipantNotSubmitted)
    controller.abort(); finish(response(snapshot())); await rejection
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('停止只带本批ID，回执必须对应最新stop请求；不接受其它批状态冒充成功', async () => {
    const stopId = '9c52ac6c-0bea-4fa6-96bc-04cf6fbd1230'
    const fetch = vi.fn().mockResolvedValueOnce(response(snapshot([batch()])))
      .mockResolvedValueOnce(response({ ...snapshot([{ ...batch(), actorIds: [], state: 'stopped', lastRequestId: stopId }]), planId: requestId }))
    vi.stubGlobal('fetch', fetch)
    await carlaParticipantsApi.stop(stopId, gateway, requestId)
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ requestId: stopId, expectedGateway: gateway, planId: requestId })
    expect(fetch.mock.calls[1][0]).toBe('/engine-api/scenario/participants/stop')
  })
  it('旧网关404明确需更新，无旧entity/Demo回退和自动重试', async () => {
    const fetch = vi.fn().mockResolvedValue(response({ detail: 'Not Found' }, 404)); vi.stubGlobal('fetch', fetch)
    await expect(carlaParticipantsApi.observe()).rejects.toThrow('请更新网关后刷新；草稿已保留')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
  it('已提交响应丢失只报告未知，不重发；无匹配请求的回执不接受', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(snapshot())).mockRejectedValueOnce(new Error('connection lost'))
    vi.stubGlobal('fetch', fetch)
    let error: unknown
    try { await carlaParticipantsApi.apply(requestId, gateway, plan) } catch (cause) { error = cause }
    expect(error).toBeInstanceOf(Error); expect(error).not.toBeInstanceOf(ParticipantNotSubmitted)
    expect(fetch).toHaveBeenCalledTimes(2)
    fetch.mockResolvedValueOnce(response(snapshot())).mockResolvedValueOnce(response({ ...snapshot(), planId: requestId }))
    await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toThrow('回执与请求不符')
  })
  it('后端写入门禁明确409拒绝属于未提交，不误锁成未知执行', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(snapshot()))
      .mockResolvedValueOnce(response({ ok: false, code: 'mutation_busy', error: '真实Run已持有世界控制权' }, 409))
    vi.stubGlobal('fetch', fetch)
    await expect(carlaParticipantsApi.apply(requestId, gateway, plan)).rejects.toBeInstanceOf(ParticipantNotSubmitted)
    expect(fetch).toHaveBeenCalledTimes(2)
  })
})
