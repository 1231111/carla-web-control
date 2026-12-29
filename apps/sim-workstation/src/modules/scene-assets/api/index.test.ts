import { afterEach, expect, it, vi } from 'vitest'
import { sceneAssetsApi } from './index'
import { composeModuleApi } from '../../../shared/http'

afterEach(() => vi.unstubAllGlobals())
const respond = (data: unknown) => new Response(JSON.stringify({ code: 0, message: '', data }), { status: 200 })

it('目录使用同源只读传输、编码身份和分页，不注册到旧全局业务API', async () => {
  const data = { contractVersion: 'aw-hil.scene-assets-catalog/1', items: [], offset: 50,
    limit: 50, total: 50, hasMore: false, productionAccepted: false }
  const fetcher = vi.fn().mockResolvedValue(respond(data)); vi.stubGlobal('fetch', fetcher)
  await expect(sceneAssetsApi.catalog({ source: 'resource', kind: 'sensor', id: 'id/one?&', offset: 50 })).resolves.toEqual(data)
  const [path, init] = fetcher.mock.calls[0]!
  expect(path).toBe('/api/v1/scene-assets/catalog?offset=50&limit=50&source=resource&kind=sensor&id=id%2Fone%3F%26')
  expect(init).toMatchObject({ cache: 'no-store', credentials: 'omit', mode: 'same-origin', redirect: 'error' })
  expect(init.method).toBeUndefined()
  const legacy = composeModuleApi({})
  expect(legacy).not.toHaveProperty('catalog'); expect(legacy).not.toHaveProperty('resolve')
  expect(Object.isFrozen(sceneAssetsApi)).toBe(true)
})

it('精确读取编码来源身份和原始版本，错误响应不回退其他所有者或当前版本', async () => {
  const reference = { source: 'scenario' as const, id: 'id/one', version: 'version?two' }
  const data = { contractVersion: 'aw-hil.scene-assets-reference/1', ...reference, record: { snapshot: {} },
    readiness: { ready: false, reason: 'catalog-only-not-execution-preflight' }, engineVerified: false, productionAccepted: false }
  const fetcher = vi.fn().mockResolvedValue(respond(data)); vi.stubGlobal('fetch', fetcher)
  await expect(sceneAssetsApi.resolve(reference)).resolves.toEqual(data)
  expect(fetcher.mock.calls[0]![0]).toBe('/api/v1/scene-assets/resolve?source=scenario&id=id%2Fone&version=version%3Ftwo')
  fetcher.mockResolvedValueOnce(respond({ ...data, version: 'current-version' }))
  await expect(sceneAssetsApi.resolve(reference)).rejects.toThrow('所选原件或版本不一致')
  expect(fetcher).toHaveBeenCalledTimes(2)
  expect(fetcher.mock.calls.every(call => call[1].method === undefined)).toBe(true)
})
