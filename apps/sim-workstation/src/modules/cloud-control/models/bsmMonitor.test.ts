import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../../api'
import { fakeEngineStatus, fakeRunRecord } from '../../../test-helpers'
import { coverageText, createBsmMonitor } from './bsmMonitor'
import type { BsmSample } from '../services/bsm'

function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }
function setup() {
  const status = fakeEngineStatus({ connected: true, adapter: 'demo', runRecord: fakeRunRecord({ state: 'RUNNING' }) })
  const sample: BsmSample = { vehicleIds: ['ego'], count: 1, records: [{ frameId: 1, simTime: .05, vehicleId: 'ego', x: 0, y: 0, headingDeg: 0, speed: 0, accel: 0 }] }
  const methods = { getEngineStatus: vi.fn().mockResolvedValue(status), connect: vi.fn(), startRun: vi.fn() }
  const readBsm = vi.fn().mockResolvedValue(sample), readBsmExport = vi.fn().mockResolvedValue(new Blob(['{}']))
  const monitor = createBsmMonitor({ api: methods as unknown as typeof api, readBsm, readBsmExport }); monitors.push(monitor)
  return { monitor, methods, sample, status, readBsm, readBsmExport }
}
const monitors: ReturnType<typeof createBsmMonitor>[] = []
beforeEach(() => vi.useFakeTimers())
afterEach(() => { monitors.splice(0).forEach(m => m.dispose()); vi.useRealTimers() })

describe('云控报文来源与导出保护', () => {
  it('mounted仅GET已有报文，三秒采样而不初始化引擎或生成假报文', async () => {
    const { monitor, methods, readBsm, sample } = setup(); await monitor.mount()
    expect(monitor.sample.value).toEqual(sample); expect(readBsm).toHaveBeenCalledWith(100, expect.any(AbortSignal))
    await vi.advanceTimersByTimeAsync(6100)
    expect(readBsm).toHaveBeenCalledTimes(3); expect(methods.connect).not.toHaveBeenCalled(); expect(methods.startRun).not.toHaveBeenCalled()
  })
  it('读取前后Run不同丢弃报文，不错标为新来源', async () => {
    const { monitor, methods, status } = setup()
    methods.getEngineStatus.mockResolvedValueOnce(status).mockResolvedValueOnce({ ...status, runRecord: fakeRunRecord({ id: 'new', runId: 'new' }) })
    await monitor.refresh(); expect(monitor.sample.value).toBeNull(); expect(monitor.error.value).toContain('切换')
  })
  it('接口失败清空列表并显式报错，不留假实时样本', async () => {
    const { monitor, readBsm } = setup(); await monitor.refresh()
    readBsm.mockRejectedValueOnce(new Error('BSM unavailable')); await monitor.refresh()
    expect(monitor.sample.value).toBeNull(); expect(monitor.error.value).toBe('BSM unavailable')
  })
  it('断开不调用BSM端点，也不能导出保留报文', async () => {
    const { monitor, methods, status, readBsm, readBsmExport } = setup()
    methods.getEngineStatus.mockResolvedValue({ ...status, connected: false }); await monitor.refresh()
    expect(readBsm).not.toHaveBeenCalled(); expect(await monitor.exportData('json')).toBeNull(); expect(readBsmExport).not.toHaveBeenCalled()
  })
  it('导出期间切Run取消下载且保留原因', async () => {
    const { monitor, methods, status, readBsmExport } = setup(); await monitor.refresh()
    methods.getEngineStatus.mockResolvedValueOnce(status).mockResolvedValueOnce({ ...status, runRecord: fakeRunRecord({ id: 'next' }) })
    expect(await monitor.exportData('csv')).toBeNull(); expect(readBsmExport).toHaveBeenCalledTimes(1)
    expect(monitor.error.value).toContain('取消下载')
  })
  it('导出以适配器缓冲区和读取时间命名，不把稳定上下文Run当归属', async () => {
    const { monitor } = setup(); await monitor.refresh()
    vi.setSystemTime(new Date('2026-12-03T14:30:22.123Z'))
    const result = await monitor.exportData('json'); expect(result?.blob).toBeInstanceOf(Blob)
    expect(result?.filename).toBe('bsm-demo-buffer-2026-12-03T14-30-22-123Z.json')
    expect(result?.filename).not.toContain('run-test')
  })
  it('缓冲区车辆ID去重不声明当前四车或Run覆盖', () => {
    const { sample } = setup()
    expect(coverageText(null)).toContain('尚无'); expect(coverageText(sample)).toContain('1个不同车辆ID')
    const many = { ...sample, records: ['a', 'a', 'b', 'c', 'd'].map(vehicleId => ({ ...sample.records[0], vehicleId })) }
    expect(coverageText(many)).toContain('4个不同车辆ID'); expect(coverageText(many)).toContain('四车同时运行均未验证')
  })
  it('没有活动Run也能查看适配器保留数据，不捏造归属', async () => {
    const { monitor, methods, status, sample, readBsm } = setup()
    methods.getEngineStatus.mockResolvedValue({ ...status, runRecord: null })
    await monitor.refresh(); expect(readBsm).toHaveBeenCalledTimes(1)
    expect(monitor.sample.value).toEqual(sample); expect(monitor.engine.value?.runRecord).toBeNull()
  })
  it('卸载中返回的请求不更新，不再轮询且中止可取消请求', async () => {
    const { monitor, readBsm } = setup(), pending = deferred<BsmSample>()
    readBsm.mockReturnValue(pending.promise); const mounted = monitor.mount(); await Promise.resolve()
    monitor.dispose(); pending.resolve({ vehicleIds: [], count: 0, records: [] }); await mounted
    expect(monitor.sample.value).toBeNull(); await vi.advanceTimersByTimeAsync(10000); expect(readBsm).toHaveBeenCalledTimes(1)
    expect(readBsm.mock.calls[0][1].aborted).toBe(true)
  })
})
