import { createHash } from 'node:crypto'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createExportJobSession, downloadExportBundle, EXPORT_CONTRACT, exportReference, ExportFailure,
  MAX_EXPORT_BUNDLE_BYTES, normalizeExportJob, submitExportJob, validateExport, verifyExportZip } from './exportClient'

const target = { scenarioId: 'scene-one', scenarioVersionId: 'version-one' }, sha = 'a'.repeat(64)
const id = '834f0229-1d75-44ed-82bd-e6fddf214f9c', now = '2026-12-22T12:00:00+00:00'
const bytes = (text: string) => new TextEncoder().encode(text)
const hash = (value: Uint8Array) => createHash('sha256').update(value).digest('hex')
const response = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
function validation(change: Record<string, unknown> = {}) {
  return { contract: EXPORT_CONTRACT, engineVerified: false, export: { sha256: sha }, validation: {
    contract: EXPORT_CONTRACT, structuralPassed: true, xsdPassed: true, passed: false, engineVerified: false, checks: [],
    structure: { status: 'passed', passed: true }, xsd: { status: 'passed', passed: true },
    esmini: { status: 'not-run', passed: null }, scenarioRunner: { status: 'not-run', passed: null }, ...change } }
}
function job(changes: Record<string, unknown> = {}) {
  return { jobId: id, status: 'QUEUED', inputSha256: sha, cleanupConfirmed: false, cancelRequested: false,
    createdAt: now, startedAt: null, finishedAt: null, result: null, toolEvidence: { tool: 'esmini', probeStatus: 'pending' },
    statusUrl: '/api/v1/scene-editor/tool-jobs/' + id, cancelUrl: '/api/v1/scene-editor/tool-jobs/' + id + '/cancel', ...changes }
}
function terminal(status = 'SUCCEEDED', cleanup = true) {
  return job({ status, cleanupConfirmed: cleanup, startedAt: now, finishedAt: now,
    result: { contract: EXPORT_CONTRACT, status: status === 'SUCCEEDED' ? 'ran' : status.toLowerCase(),
      passed: status === 'SUCCEEDED', cleanupConfirmed: cleanup, engineVerified: false, productionAccepted: false, xoscSha256: sha,
      roadSha256: 'b'.repeat(64), recordValidation: { passed: true, frames: 3, startTimeS: 0, endTimeS: .1, durationS: .1,
        scope: 'pinned-offline-record-structure-time-entities-and-speed-actions', routeTrackingVerified: false,
        nativeAssetsVerified: false, physicalAccuracyVerified: false, csv: { sha256: 'c'.repeat(64), bytes: 100 },
        record: { sha256: 'd'.repeat(64), bytes: 200 } } } })
}
let serial = 0
const session = () => createExportJobSession('export-client-test/' + ++serial)
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }
function crc32(value: Uint8Array) { let c = 0xffffffff; for (const byte of value) { c ^= byte; for (let bit = 0; bit < 8; bit++) c = c & 1 ? 0xedb88320 ^ c >>> 1 : c >>> 1 } return (c ^ 0xffffffff) >>> 0 }
function concat(parts: Uint8Array[]) { const result = new Uint8Array(parts.reduce((sum, value) => sum + value.length, 0)); let at = 0; for (const value of parts) { result.set(value, at); at += value.length } return result }
export function zip(entries: [string, Uint8Array][]) {
  const locals: Uint8Array[] = [], centrals: Uint8Array[] = []; let offset = 0
  for (const [name, raw] of entries) {
    const encoded = bytes(name), header = new Uint8Array(30), local = new DataView(header.buffer), crc = crc32(raw)
    local.setUint32(0, 0x04034b50, true); local.setUint16(4, 20, true); local.setUint32(14, crc, true)
    local.setUint32(18, raw.length, true); local.setUint32(22, raw.length, true); local.setUint16(26, encoded.length, true)
    const centralBytes = new Uint8Array(46), central = new DataView(centralBytes.buffer)
    central.setUint32(0, 0x02014b50, true); central.setUint16(4, 20, true); central.setUint16(6, 20, true)
    central.setUint32(16, crc, true); central.setUint32(20, raw.length, true); central.setUint32(24, raw.length, true)
    central.setUint16(28, encoded.length, true); central.setUint32(42, offset, true)
    locals.push(header, encoded, raw); centrals.push(centralBytes, encoded); offset += header.length + encoded.length + raw.length
  }
  const directory = concat(centrals), endBytes = new Uint8Array(22), end = new DataView(endBytes.buffer)
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, entries.length, true); end.setUint16(10, entries.length, true)
  end.setUint32(12, directory.length, true); end.setUint32(16, offset, true)
  return concat([...locals, directory, endBytes])
}
function bundle(change: Record<string, unknown> = {}, names = ['scene.xosc', 'road.xodr', 'manifest.json']) {
  const xosc = bytes('<OpenSCENARIO/>'), road = bytes('<OpenDRIVE/>'), xoscSha = hash(xosc)
  const manifest = { contract: EXPORT_CONTRACT, ...target, engineVerified: false, productionAccepted: false,
    members: { 'scene.xosc': xoscSha, 'road.xodr': hash(road) }, roadSha256: hash(road), ...change }
  const content = zip([[names[0], xosc], [names[1], road], [names[2], bytes(JSON.stringify(manifest))]])
  return { bytes: content, xoscSha, manifest }
}
function binaryResponse(content = bundle(), headers: Record<string, string> = {}) {
  return new Response(content.bytes, { headers: { 'Content-Type': 'application/zip', 'Content-Disposition': 'attachment; filename="scene-export.zip"',
    'X-Scene-Export': EXPORT_CONTRACT, 'X-Scene-Xosc-Sha256': content.xoscSha, ...headers } })
}
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('权威精确版本引用和分级校验', () => {
  it('只提交场景/版本/options，结构与XSD通过不把总passed=false或未执行层改为通过', async () => {
    const fetch = vi.fn(async (_path: string, _init?: RequestInit) => response(validation())); vi.stubGlobal('fetch', fetch)
    const result = await validateExport(target)
    expect(fetch).toHaveBeenCalledOnce(); expect(fetch.mock.calls[0][0]).toBe('/api/v1/scene-export/validate')
    const init = fetch.mock.calls[0][1] as RequestInit
    expect(JSON.parse(String(init.body))).toEqual({ ...target, options: {} }); expect(init.credentials).toBe('same-origin'); expect(init.redirect).toBe('error')
    expect(result.structure.passed).toBe(true); expect(result.xsd.passed).toBe(true)
    expect(result.esmini.passed).toBeNull(); expect(result.scenarioRunner.passed).toBeNull()
  })
  it.each([{ ...target, document: {} }, { ...target, assets: {} }, { ...target, scenarioVersionId: '' }, { ...target, scenarioId: '../escape' }])('客户端不能传doc或资产目录：%j', value => {
    expect(() => exportReference(value)).toThrow()
  })
  it.each([{ structure: { status: 'passed', passed: false } }, { esmini: { status: 'passed', passed: true } },
    { scenarioRunner: { status: 'passed', passed: true } }, { engineVerified: true }, { xsdPassed: false }])('矛盾或伪原生结果拒绝：%j', async change => {
    vi.stubGlobal('fetch', vi.fn(async () => response(validation(change))))
    await expect(validateExport(target)).rejects.toThrow()
  })
  it('错误展示中文原因与具体字段，不把HTTP200损坏回执当成功', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({ contract: EXPORT_CONTRACT, code: 'missing_asset_field', category: 'non-retryable',
      documentPath: 'actors[ego].asset.openScenario', messageZh: '车辆缺少性能目录' }, 422)))
    await expect(validateExport(target)).rejects.toThrow('车辆缺少性能目录（actors[ego].asset.openScenario）')
    vi.stubGlobal('fetch', vi.fn(async () => response({ engineVerified: false })))
    await expect(validateExport(target)).rejects.toThrow('契约')
  })
})

describe('离线作业身份、URL和未知提交', () => {
  it.each([{ statusUrl: 'https://other.invalid/' + id }, { cancelUrl: '//other.invalid/cancel' }, { inputSha256: 'b'.repeat(64) },
    { jobId: '../unsafe' }, { status: 'success' }, { cleanupConfirmed: true }, { createdAt: 'not-time' }])('拒绝作业错绑/任意URL：%j', change => {
    expect(() => normalizeExportJob(job(change), sha)).toThrow()
  })
  it('成功必须同时有产物复验和清理，未清理的失败不能解锁', () => {
    expect(normalizeExportJob(terminal(), sha).status).toBe('SUCCEEDED')
    expect(() => normalizeExportJob(terminal('SUCCEEDED', false), sha)).toThrow('清理')
    expect(normalizeExportJob(terminal('FAILED', false), sha).cleanupConfirmed).toBe(false)
    const wrong = terminal(); (wrong as unknown as { result: Record<string, unknown> }).result.engineVerified = true
    expect(() => normalizeExportJob(wrong, sha)).toThrow('原生')
  })
  it.each(['recordValidation', 'xoscSha256', 'roadSha256'])('成功缺真实产物摘要不能仅凭passed=true放行：%s', field => {
    const missing = terminal() as unknown as { result: Record<string, unknown> }
    delete missing.result[field]; expect(() => normalizeExportJob(missing, sha)).toThrow()
  })
  it('202受理后只GET固定原ID，未确认清理保持锁，terminal清理后才解锁', async () => {
    const results = [response(job(), 202), response(job({ status: 'RUNNING', startedAt: now })), response(terminal())]
    const fetch = vi.fn(async (_path: string, _init?: RequestInit) => results.shift()!); vi.stubGlobal('fetch', fetch)
    const task = session(); await task.submit(target, sha)
    expect(task.state.phase).toBe('unknown'); expect(task.state.target?.jobId).toBe(id)
    await expect(task.submit(target, sha)).rejects.toThrow('待确认')
    await task.read(); expect(task.blocked()).toBe(true)
    await task.read(); expect(task.blocked()).toBe(false); expect(task.state.phase).toBe('confirmed')
    expect(fetch.mock.calls.map(([path, init]) => [path, (init as RequestInit)?.method ?? 'GET'])).toEqual([
      ['/api/v1/scene-export/esmini', 'POST'], ['/api/v1/scene-editor/tool-jobs/' + id, 'GET'], ['/api/v1/scene-editor/tool-jobs/' + id, 'GET']])
  })
  it('POST断网无jobId跨窗口保锁；不得换版、自动重试或通过404解除', async () => {
    const fetch = vi.fn(async () => { throw new TypeError('lost response') }); vi.stubGlobal('fetch', fetch)
    const scope = 'export-client-test/' + ++serial, first = createExportJobSession(scope)
    await expect(first.submit(target, sha)).rejects.toMatchObject({ outcomeUnknown: true })
    first.interrupt(); const reopened = createExportJobSession(scope)
    expect(reopened.blocked()).toBe(true); expect(reopened.state.target?.jobId).toBeNull()
    await expect(reopened.submit({ ...target, scenarioVersionId: 'version-two' }, sha)).rejects.toThrow('待确认')
    await expect(reopened.read()).rejects.toThrow('禁止重发'); expect(fetch).toHaveBeenCalledOnce()
  })
  it('取消只请求一次；丢失取消回执之后只GET核对，cancelRequested不算结束', async () => {
    const task = session(); let step = 0
    const fetch = vi.fn(async (_path: string, init: RequestInit = {}) => {
      step++; if (step === 1) return response(job(), 202)
      if (init.method === 'POST') throw new TypeError('cancel response lost')
      return response(job({ status: 'RUNNING', startedAt: now, cancelRequested: true }))
    }); vi.stubGlobal('fetch', fetch)
    await task.submit(target, sha); await expect(task.read(undefined, true)).rejects.toThrow()
    await expect(task.read(undefined, true)).rejects.toThrow('取消请求已发出')
    await task.read(); expect(task.blocked()).toBe(true); expect(task.snapshot.value?.cancelRequested).toBe(true)
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(2)
  })
  it('明确的工具未配置拒绝不保未知锁，损坏202则保锁', async () => {
    const task = session(); vi.stubGlobal('fetch', vi.fn(async () => response({ contract: EXPORT_CONTRACT, code: 'tool_not_configured',
      category: 'non-retryable', documentPath: '', messageZh: '离线工具未配置' }, 501)))
    await expect(task.submit(target, sha)).rejects.toMatchObject({ outcomeUnknown: false, status: 501 })
    expect(task.state.phase).toBe('rejected')
    vi.stubGlobal('fetch', vi.fn(async () => response(job({ statusUrl: 'https://forged.invalid/' }), 202)))
    await expect(task.submit(target, sha)).rejects.toMatchObject({ outcomeUnknown: true }); expect(task.state.phase).toBe('unknown')
  })
  it('组件离开后迟到提交回执不能解锁或给另一个目标分配ID', async () => {
    const gate = deferred<Response>(), task = session(), controller = new AbortController()
    vi.stubGlobal('fetch', vi.fn(async () => gate.promise))
    const pending = task.submit(target, sha, controller.signal); task.interrupt(); controller.abort(); gate.resolve(response(job(), 202))
    await expect(pending).rejects.toThrow(); expect(task.state.phase).toBe('unknown'); expect(task.state.target?.jobId).toBeNull()
  })
  it('查询404不释放原作业，终止但清理未知也不释放', async () => {
    const task = session(); let step = 0
    vi.stubGlobal('fetch', vi.fn(async () => ++step === 1 ? response(job(), 202) : step === 2 ? response({ contract: EXPORT_CONTRACT,
      code: 'tool_job_not_found', category: 'non-retryable', documentPath: '', messageZh: '作业不存在' }, 404) : response(terminal('FAILED', false))))
    await task.submit(target, sha); await expect(task.read()).rejects.toThrow('不存在'); expect(task.blocked()).toBe(true)
    await task.read(); expect(task.blocked()).toBe(true); expect(task.state.target?.jobId).toBe(id)
  })
  it('请求和正文停滞均受总期限控制且只发送一次', async () => {
    vi.useFakeTimers(); const fetch = vi.fn(async () => new Response(new ReadableStream({ start() {} }), { status: 202, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetch); const pending = submitExportJob(target, sha), assertion = expect(pending).rejects.toMatchObject({ outcomeUnknown: true })
    await vi.advanceTimersByTimeAsync(15_001); await assertion; expect(fetch).toHaveBeenCalledOnce()
  })
})

describe('有限附件、ZIP成员和原件SHA核对', () => {
  it('真实ZIP结构与精确版本清单复核，下载只发引用不带客户端目录', async () => {
    const content = bundle(), fetch = vi.fn(async (_path: string, _init?: RequestInit) => binaryResponse(content)); vi.stubGlobal('fetch', fetch)
    const result = await downloadExportBundle(target, content.xoscSha)
    expect(result.bytes).toEqual(content.bytes); expect(result.manifest.scenarioVersionId).toBe(target.scenarioVersionId)
    expect(JSON.parse(String((fetch.mock.calls[0][1] as RequestInit).body))).toEqual({ ...target, options: {} })
  })
  it.each([{ scenarioVersionId: 'other-version' }, { productionAccepted: true }, { engineVerified: true }, { roadSha256: '0'.repeat(64) },
    { members: { 'scene.xosc': '0'.repeat(64), 'road.xodr': '0'.repeat(64) } }])('拒绝错版本或摘要/真假标记：%j', async change => {
    const content = bundle(change); await expect(verifyExportZip(content.bytes, target, content.xoscSha, new AbortController().signal)).rejects.toThrow()
  })
  it('CRC、附加成员、路径穿越、加密/压缩、目录偏移和尾随数据均拒绝', async () => {
    const good = bundle(), corrupt = good.bytes.slice(); corrupt[30 + 'scene.xosc'.length] ^= 1
    const bad = [corrupt, zip([['scene.xosc', bytes('x')]]), bundle({}, ['scene.xosc', '../road.xodr', 'manifest.json']).bytes,
      concat([good.bytes, new Uint8Array([1])])]
    for (const offset of [6, 8]) { const changed = good.bytes.slice(); changed[offset] = 1; bad.push(changed) }
    for (const value of bad) await expect(verifyExportZip(value, target, good.xoscSha, new AbortController().signal)).rejects.toThrow()
  })
  it.each([{ 'Content-Type': 'text/html' }, { 'Content-Encoding': 'gzip' }, { 'X-Scene-Export': 'other' },
    { 'X-Scene-Xosc-Sha256': '0'.repeat(64) }, { 'Content-Disposition': 'inline' }])('响应头不符拒绝并释放正文：%j', async headers => {
    vi.stubGlobal('fetch', vi.fn(async () => binaryResponse(bundle(), Object.fromEntries(Object.entries(headers).filter(([, value]) => value !== undefined)) as Record<string, string>)))
    await expect(downloadExportBundle(target, bundle().xoscSha)).rejects.toThrow('回执无效')
  })
  it('预声明超限和流式超限立即取消，不全量缓存', async () => {
    const cancelled = vi.fn(), content = bundle()
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream({ start(c) { c.enqueue(content.bytes) }, cancel: cancelled }), {
      headers: { 'Content-Type': 'application/zip', 'Content-Disposition': 'attachment', 'X-Scene-Export': EXPORT_CONTRACT,
        'X-Scene-Xosc-Sha256': content.xoscSha, 'Content-Length': String(MAX_EXPORT_BUNDLE_BYTES + 1) } })))
    await expect(downloadExportBundle(target, content.xoscSha)).rejects.toThrow('长度超限'); expect(cancelled).toHaveBeenCalledOnce()
    const cancelStream = vi.fn()
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream({ start(c) { c.enqueue(new Uint8Array(MAX_EXPORT_BUNDLE_BYTES + 1)) }, cancel: cancelStream }), {
      headers: { 'Content-Type': 'application/zip', 'Content-Disposition': 'attachment', 'X-Scene-Export': EXPORT_CONTRACT, 'X-Scene-Xosc-Sha256': content.xoscSha } })))
    await expect(downloadExportBundle(target, content.xoscSha)).rejects.toThrow('字节上限'); expect(cancelStream).toHaveBeenCalledOnce()
  })
  it('附件正文停滞也受15秒期限，取消读流', async () => {
    vi.useFakeTimers(); const cancelled = vi.fn(), content = bundle()
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new ReadableStream({ start() {}, cancel: cancelled }), { headers: {
      'Content-Type': 'application/zip', 'Content-Disposition': 'attachment', 'X-Scene-Export': EXPORT_CONTRACT, 'X-Scene-Xosc-Sha256': content.xoscSha } })))
    const pending = downloadExportBundle(target, content.xoscSha), assertion = expect(pending).rejects.toThrow()
    await vi.advanceTimersByTimeAsync(15_001); await assertion; expect(cancelled).toHaveBeenCalledOnce()
  })
})
