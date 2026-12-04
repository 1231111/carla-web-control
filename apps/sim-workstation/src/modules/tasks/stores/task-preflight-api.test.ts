import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../../../api'
afterEach(() => vi.unstubAllGlobals())
it('任务预检仅调用编码ID的GET端点并透传AbortSignal，不创建或执行Run', async () => {
  const value = { executionTarget: 'carla-gateway', executionReady: false, checkedAt: 100, checks: [], binding: null }
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 0, message: 'success', data: value }), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  const controller = new AbortController()
  expect(await api.getTestTaskPreflight('task/1', controller.signal)).toEqual(value)
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/test-tasks/task%2F1/preflight')
  expect(fetch.mock.calls[0][1]).toMatchObject({ method: 'GET', signal: controller.signal, cache: 'no-store' })
})
