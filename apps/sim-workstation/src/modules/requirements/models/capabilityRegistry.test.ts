import { describe, expect, it, vi } from 'vitest'
import { api } from '../../../api'
import { parseRegistry } from './capabilityRegistry'

const item = {
  id: 'B1134', clause: 'B1134', status: 'partial', version: 'v1', engineApplication: '绑定地图',
  readback: 'OpenDRIVE', evidenceLevel: 'native-observation', limitations: ['缺四类路况验证'], productPath: '/scenarios',
}
const registry = {
  version: 'v1', productionAccepted: false, sha256: 'b'.repeat(64), capabilities: [item],
  modes: ['single-ai', 'multi-vut', 'hil'].map(id => ({ id, status: 'blocked', reason: '未就绪' })),
}
describe('能力注册表契约', () => {
  it('按需查询能力，绕过缓存，不写入引擎', async () => {
    const request = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ code: 0, data: registry }) })
    vi.stubGlobal('fetch', request)
    try {
      expect(await api.capabilityRegistry()).toEqual(registry)
      expect(request).toHaveBeenCalledOnce()
      expect(request.mock.calls[0][0]).toMatch(/\/api\/v1\/capability-registry$/)
      expect(request.mock.calls[0][1].cache).toBe('no-store')
      expect(request.mock.calls[0][1].method ?? 'GET').toBe('GET')
    } finally { vi.unstubAllGlobals() }
  })
  it('拒绝不完整、重复、外部路径或未知状态', () => {
    for (const delta of [{ modes: [] }, { productionAccepted: 'true' }, { sha256: 'invalid' },
      { capabilities: [item, item] }, { capabilities: [{ ...item, status: 'ready' }] },
      { capabilities: [{ ...item, productPath: '//invalid' }] }, { capabilities: [{ ...item, limitations: [] }] }]) {
      expect(() => parseRegistry({ ...registry, ...delta })).toThrow('不完整')
    }
  })
})
