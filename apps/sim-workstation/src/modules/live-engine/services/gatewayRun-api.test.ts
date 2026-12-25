import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../api/index'

afterEach(() => vi.unstubAllGlobals())
it('显式指定实时预写日志时才附带归档模式', async () => {
  const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ code: 0, data: { id: 'record' } })))
  vi.stubGlobal('fetch', fetch)
  await api.runSensorAlgorithmLoop('record/1', 40, new AbortController().signal, 'realtime-wal')
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/engine/run/record%2F1/algorithm-loop')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ maxSteps: 40, archiveMode: 'realtime-wal' })
})
it('真实Run接口编码记录ID、只读对账、显式CARLA目标且不泄露执行凭证', async () => {
  const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ code: 0, data: { id: 'record', executionTarget: 'carla-gateway' } })))
  vi.stubGlobal('fetch', fetch)
  const abort = new AbortController()
  await api.nativeCapture({ name: 'saved world', expectedGateway: { gatewayId: 'gateway' } }, abort.signal)
  await api.createGatewayRun({ scenarioId: 'scene', versionId: 'v1', algorithmVersionId: 'algorithm@v1' }, abort.signal)
  await api.initializeGatewayRun('record/1', abort.signal)
  await api.reconcileGatewayRun('record/1', abort.signal)
  await api.advanceGatewayRun('record/1', undefined, abort.signal)
  await api.releaseGatewayRun('record/1', abort.signal)
  await api.runBaselineLoop('record/1', 40, abort.signal)
  await api.runSensorAlgorithmLoop('record/1', 24, abort.signal)
  expect(fetch.mock.calls.map(call => call[0])).toEqual(['/api/v1/scenarios/capture-existing', '/api/v1/engine/run',
    '/api/v1/engine/run/record%2F1/initialize', '/api/v1/engine/run/record%2F1/reconcile',
    '/api/v1/engine/run/record%2F1/advance', '/api/v1/engine/run/record%2F1/release', '/api/v1/engine/run/record%2F1/baseline-loop',
    '/api/v1/engine/run/record%2F1/algorithm-loop'])
  expect(JSON.parse(fetch.mock.calls[1][1].body).executionTarget).toBe('carla-gateway')
  expect(fetch.mock.calls[3][1]).toMatchObject({ cache: 'no-store' })
  expect(fetch.mock.calls[3][1].method).toBeUndefined()
  expect(JSON.parse(fetch.mock.calls[6][1].body)).toEqual({ maxSteps: 40 })
  expect(JSON.parse(fetch.mock.calls[7][1].body)).toEqual({ maxSteps: 24 })
  for (const [, init] of fetch.mock.calls) {
    expect(init.signal).toBeInstanceOf(AbortSignal)
    expect(init.headers).not.toHaveProperty('X-AIStar-Execution-Key')
  }
})
