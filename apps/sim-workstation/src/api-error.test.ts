import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { fakeExportJob } from './test-helpers'

const response = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status, headers: { 'Content-Type': 'application/json' },
})
const offline = () => response({ code: 503, reason: 'management_service_unavailable', message: 'proxy transport failed', data: null }, 503)
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('数据中心导出附件与作业信封', () => {
  const job = fakeExportJob({ format: 'json', fileName: 'fallback.json', mediaType: 'application/json' })

  it('成功 JSON 附件按原内容和响应文件名下载并释放对象 URL', async () => {
    const content = JSON.stringify({ format: 'aw-hil-data-export', runs: [] })
    const res = new Response(content, { headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Content-Disposition': 'Attachment; filename="data-export.json"',
    } })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res))
    const create = vi.fn((_blob: Blob) => 'blob:test-export'), revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = create
      static revokeObjectURL = revoke
    })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    await api.downloadExport(job)
    expect(create).toHaveBeenCalledTimes(1)
    expect(await create.mock.calls[0][0].text()).toBe(content)
    expect(click).toHaveBeenCalledTimes(1)
    const link = click.mock.instances[0] as unknown as HTMLAnchorElement
    expect(link.download).toBe('data-export.json')
    expect(link.href).toBe('blob:test-export')
    expect(link.isConnected).toBe(false)
    expect(revoke).toHaveBeenCalledWith('blob:test-export')
  })

  it.each([
    [200, '', { data: { reason: '缺少原始证据' } }, '导出失败：缺少原始证据'],
    [200, 'inline; filename="attachment.json"', { data: null }, '导出未就绪'],
    [403, 'attachment; filename="denied.json"', { message: '无权读取' }, '无权读取'],
  ] as const)('不下载作业信封或错误响应，保留提示 %s %s', async (status, disposition, body, message) => {
    const res = response(body, status)
    if (disposition) res.headers.set('Content-Disposition', disposition)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res))
    const blob = vi.spyOn(res, 'blob')
    await expect(api.downloadExport(job)).rejects.toThrow(message)
    expect(blob).not.toHaveBeenCalled()
  })
})

describe('管理API错误分类与显式恢复', () => {
  it.each([
    ['项目', '/api/v1/projects', () => api.listProjects()],
    ['场景', '/api/v1/scenarios', () => api.listScenarios()],
  ] as const)('%s服务离线明确拒绝，不生成列表或自动重试；错误体只读取一次', async (_label, path, load) => {
    const result = offline(), text = vi.spyOn(result, 'text'), json = vi.spyOn(result, 'json')
    const fetch = vi.fn().mockResolvedValue(result); vi.stubGlobal('fetch', fetch)
    await expect(load()).rejects.toThrow('管理业务服务暂不可用，请恢复服务后点击刷新。')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][0]).toBe(path)
    expect(text).toHaveBeenCalledTimes(1); expect(json).not.toHaveBeenCalled()
  })

  it('真实上游500透传业务错误，不能仅凭reason字段重分类为离线', async () => {
    const fetch = vi.fn().mockResolvedValue(response({ code: 500, reason: 'management_service_unavailable', message: '场景版本读取失败' }, 500))
    vi.stubGlobal('fetch', fetch)
    await expect(api.listScenarios()).rejects.toThrow('场景版本读取失败')
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it.each(['', '<html>Internal Server Error</html>'])('空或非JSON 500保留HTTP状态与路径，不误报服务离线：%s', async body => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { status: 500, headers: { 'Content-Type': 'text/plain' } })))
    await expect(api.listProjects()).rejects.toThrow('HTTP 500 /api/v1/projects')
  })

  it('无明确代理标记的503保留真实服务原因', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({ code: 503, message: '对象存储维护中' }, 503)))
    await expect(api.listScenarios()).rejects.toThrow('对象存储维护中')
  })

  it('409状态机原因继续透传，写命令只发一次', async () => {
    const fetch = vi.fn().mockResolvedValue(response({ code: 409, message: '当前Run结果未知，禁止重复开始' }, 409))
    vi.stubGlobal('fetch', fetch)
    await expect(api.startRun()).rejects.toThrow('当前Run结果未知，禁止重复开始')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][1].method).toBe('POST')
  })

  it('fetch网络失败明确管理服务，不尝试其它地址或演示回退', async () => {
    const fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch')); vi.stubGlobal('fetch', fetch)
    await expect(api.listScenarios()).rejects.toThrow('管理业务服务不可达，请恢复服务连接后点击刷新。')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][0]).toBe('/api/v1/scenarios')
  })

  it('服务恢复后只在调用方明确刷新时返回真实列表', async () => {
    const data = { projects: [{ id: 'persisted-project', name: '真实持久化项目' }] }
    const fetch = vi.fn().mockResolvedValueOnce(offline()).mockResolvedValueOnce(response({ code: 0, message: 'success', data }))
    vi.stubGlobal('fetch', fetch)
    await expect(api.listProjects()).rejects.toThrow('管理业务服务暂不可用')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(await api.listProjects()).toEqual(data)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/v1/projects', '/api/v1/projects'])
  })

  it('主动取消保留AbortError，不声称服务离线', async () => {
    const abort = new AbortController(); abort.abort()
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('Aborted', 'AbortError')))
    await expect(api.getGatewayRun('record', abort.signal)).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('首页及搜索只读请求的取消与超时', () => {
  function hangUntilAborted() {
    const fetch = vi.fn((_url: string, options: RequestInit) => new Promise<Response>((_resolve, reject) => {
      const signal = options.signal!
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    }))
    vi.stubGlobal('fetch', fetch)
    return fetch
  }

  it('调用方取消时同步终止所有在途查询，不重试', async () => {
    const fetch = hangUntilAborted()
    const owner = new AbortController()
    const { signal } = owner
    const pending = [
      api.getEngineStatus(signal), api.listProjects('active', signal), api.listScenarios({ status: 'draft' }, signal),
      api.listAlgorithms(signal), api.listTestTasks({ projectId: 'p1' }, signal), api.listResources('sensor', signal),
    ]
    owner.abort()
    await Promise.all(pending.map(request => expect(request).rejects.toMatchObject({ name: 'AbortError' })))
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      '/api/v1/engine/status', '/api/v1/projects?status=active', '/api/v1/scenarios?status=draft',
      '/api/v1/algorithms', '/api/v1/test-tasks?projectId=p1', '/api/v1/resources?type=sensor',
    ])
  })

  it('后端无响应时超过 12 秒自动终止', async () => {
    vi.useFakeTimers()
    try {
      const fetch = hangUntilAborted()
      const pending = expect(api.listProjects()).rejects.toMatchObject({ name: 'AbortError' })
      await vi.advanceTimersByTimeAsync(12_000)
      await pending
      expect(fetch).toHaveBeenCalledTimes(1)
      expect(vi.getTimerCount()).toBe(0)
    } finally { vi.useRealTimers() }
  })
})
