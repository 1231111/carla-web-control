/**
 * src/modules/algorithms/stores/algorithms.test.ts — P16 管理业务：算法 store 测试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '../api/index'
import {
  useAlgorithmsStore, algorithmHealthLabel, validateContractShape,
} from './algorithms'
import { fakeAlgorithm } from '../../../test-helpers'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (() => ({
  api: {
    listAlgorithms: vi.fn(),
    createAlgorithm: vi.fn(),
    updateAlgorithm: vi.fn(),
    healthCheckAlgorithm: vi.fn(),
  },
  setApiActor: vi.fn(),
  getApiActor: vi.fn(() => null),
}))()
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})

const goodContract = {
  input: { image: { type: 'object' } },
  output: { detections: { type: 'array' } },
}

describe('algorithmHealthLabel', () => {
  it('只用四种诚实文案，绝不出现“已连接/正常”', () => {
    expect(algorithmHealthLabel('unverified')).toBe('未验证')
    expect(algorithmHealthLabel('not_connected')).toBe('未接入')
    expect(algorithmHealthLabel('contract_valid')).toBe('契约已验证，未接入')
    expect(algorithmHealthLabel('failed')).toBe('校验失败')
    for (const h of ['unverified', 'not_connected', 'contract_valid', 'failed'] as const) {
      expect(algorithmHealthLabel(h)).not.toMatch(/已连接|正常|在线/)
    }
  })
})

describe('validateContractShape', () => {
  it('空 input/output 拒绝；合法契约通过', () => {
    expect(validateContractShape(goodContract)).toBeNull()
    expect(validateContractShape({ input: {}, output: { a: { type: 'string' } } })).toContain('input')
    expect(validateContractShape({ input: { a: { type: 'string' } } })).toContain('output')
    expect(validateContractShape(null)).toContain('contract')
  })
})

describe('useAlgorithmsStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.resetAllMocks()
  })

  it('create：protocol=none 时 health 为未接入，其余为未验证', async () => {
    const store = useAlgorithmsStore()
    vi.mocked(api.createAlgorithm).mockResolvedValueOnce(fakeAlgorithm({ protocol: 'none', health: 'not_connected' }))
    const created = await store.create({ type: 'perception', protocol: 'none', contract: goodContract })
    expect(created.health).toBe('not_connected')
    expect(algorithmHealthLabel(created.health)).toBe('未接入')
    vi.mocked(api.createAlgorithm).mockResolvedValueOnce(fakeAlgorithm({ protocol: 'http', health: 'unverified' }))
    const created2 = await store.create({ type: 'perception', protocol: 'http', contract: goodContract })
    expect(created2.health).toBe('unverified')
  })

  it('create 失败（契约缺 output）透传后端原因', async () => {
    const store = useAlgorithmsStore()
    vi.mocked(api.createAlgorithm).mockRejectedValueOnce(
      new Error('contract: must declare non-empty input and output objects'),
    )
    await expect(store.create({ type: 'perception', protocol: 'http', contract: { input: { a: { type: 'string' } } } }))
      .rejects.toThrow('non-empty input and output')
    expect(store.items).toHaveLength(0)
  })

  it('healthCheck：契约通过后 health 变 contract_valid（仍未接入）', async () => {
    const store = useAlgorithmsStore()
    vi.mocked(api.listAlgorithms).mockResolvedValueOnce({ algorithms: [fakeAlgorithm()] })
    await store.load()
    vi.mocked(api.healthCheckAlgorithm).mockResolvedValueOnce({
      algorithm: fakeAlgorithm({ health: 'contract_valid', healthDetail: { checks: [{ name: 'contract.input', passed: true, detail: 'type object' }], checkedAt: '2026-12-01T00:00:00Z' } }),
      checks: [{ name: 'contract.input', passed: true, detail: 'type object' }],
    })
    const updated = await store.healthCheck('alg-1')
    expect(updated.health).toBe('contract_valid')
    expect(algorithmHealthLabel(updated.health)).toBe('契约已验证，未接入')
    expect(store.items[0].healthDetail?.checks[0].passed).toBe(true)
  })

  it('healthCheck：契约失败后 health 变 failed', async () => {
    const store = useAlgorithmsStore()
    vi.mocked(api.listAlgorithms).mockResolvedValueOnce({ algorithms: [fakeAlgorithm()] })
    await store.load()
    vi.mocked(api.healthCheckAlgorithm).mockResolvedValueOnce({
      algorithm: fakeAlgorithm({ health: 'failed', healthDetail: { checks: [{ name: 'contract.input.x', passed: false, detail: "field 'x' must declare type" }], checkedAt: '2026-12-01T00:00:00Z' } }),
      checks: [{ name: 'contract.input.x', passed: false, detail: "field 'x' must declare type" }],
    })
    const updated = await store.healthCheck('alg-1')
    expect(algorithmHealthLabel(updated.health)).toBe('校验失败')
  })

  it('update：改 contract 后版本上升、health 重置为未验证', async () => {
    const store = useAlgorithmsStore()
    vi.mocked(api.listAlgorithms).mockResolvedValueOnce({
      algorithms: [fakeAlgorithm({ health: 'contract_valid', version: 1 })],
    })
    await store.load()
    vi.mocked(api.updateAlgorithm).mockResolvedValueOnce(
      fakeAlgorithm({ version: 2, health: 'unverified', healthDetail: null }),
    )
    const updated = await store.update('alg-1', { contract: goodContract })
    expect(updated.version).toBe(2)
    expect(updated.health).toBe('unverified')
  })
})
