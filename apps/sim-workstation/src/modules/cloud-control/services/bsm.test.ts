import { afterEach, describe, expect, it, vi } from 'vitest'
import { readBsm, readBsmExport } from './bsm'

afterEach(() => vi.unstubAllGlobals())
describe('BSM现有接口适配', () => {
  it('拒绝接口错误信封，不把错误JSON下载成CSV', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 403, message: 'permission denied' }), { status: 403 })))
    await expect(readBsmExport('csv')).rejects.toThrow('permission denied')
  })
  it('成功HTTP但错误mime也不冒充CSV', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('error html', { headers: { 'content-type': 'text/html' } })))
    await expect(readBsmExport('csv')).rejects.toThrow('非CSV')
  })
  it('报文结构缺失和非法limit明确拒绝', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data: { records: [] } }))))
    await expect(readBsm(100)).rejects.toThrow('结构不完整')
    await expect(readBsm(100000)).rejects.toThrow('仅支持')
  })
  it('损坏的空报文不会让页面渲染崩溃或虚增覆盖数量', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, data: { records: [null], vehicleIds: ['x'], count: 1 } }))))
    await expect(readBsm(100)).rejects.toThrow('结构不完整')
  })
})
