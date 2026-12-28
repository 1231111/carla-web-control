// @vitest-environment node
import { describe, expect, it, vi } from 'vitest'
import { managementProxy, managementProxyFailure } from '../dev-proxy'

function response(changes = {}) {
  return { headersSent: false, writableEnded: false, destroyed: false,
    writeHead: vi.fn(), end: vi.fn(), ...changes }
}

describe('management transport error proxy', () => {
  it('turns refused connections into an explicit unavailable JSON without fake data', () => {
    const outgoing = response()
    managementProxyFailure(Object.assign(new Error('connect refused'), { code: 'ECONNREFUSED' }), outgoing)
    expect(outgoing.writeHead).toHaveBeenCalledWith(503, expect.objectContaining({ 'Content-Type': 'application/json; charset=utf-8' }))
    expect(JSON.parse(outgoing.end.mock.calls[0][0])).toEqual({ code: 503, data: null,
      reason: 'management_service_unavailable', message: '管理服务未启动或暂时不可达，请检查服务状态。' })
  })

  it('keeps unexpected transport errors distinct and never overwrites started responses', () => {
    const outgoing = response()
    managementProxyFailure(new Error('unexpected transport failure'), outgoing)
    expect(outgoing.writeHead.mock.calls[0][0]).toBe(502)
    for (const changes of [{ headersSent: true }, { writableEnded: true }, { destroyed: true }]) {
      const started = response(changes)
      managementProxyFailure(Object.assign(new Error('refused'), { code: 'ECONNREFUSED' }), started)
      expect(started.writeHead).not.toHaveBeenCalled()
      expect(started.end).not.toHaveBeenCalled()
    }
    expect(() => managementProxyFailure(new Error(), null)).not.toThrow()
    const websocket = { end: vi.fn() }
    managementProxyFailure(new Error(), websocket)
    expect(websocket.end).not.toHaveBeenCalled()
  })

  it('handles transport errors without replacing actual upstream HTTP500 responses', () => {
    const listeners = new Map<string, (...args: any[]) => void>()
    const proxy = { on: vi.fn((event, listener) => listeners.set(event, listener)) }
    const options = managementProxy('http://127.0.0.1:8000')
    options.configure!(proxy as any, options)
    expect([...listeners.keys()]).toEqual(['error'])
    expect(options.target).toBe('http://127.0.0.1:8000')
    const outgoing = response()
    listeners.get('error')!(Object.assign(new Error('refused'), { code: 'ECONNREFUSED' }), {}, outgoing)
    expect(outgoing.writeHead.mock.calls[0][0]).toBe(503)
  })

  it('uses a finite per-route timeout while ordinary management stays at12seconds', () => {
    expect(managementProxy('http://127.0.0.1:8000').proxyTimeout).toBe(12000)
    expect(managementProxy('http://127.0.0.1:8000',180000).proxyTimeout).toBe(180000)
  })
})
