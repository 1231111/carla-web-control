import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RunWsClient } from './api'
import type { RunState } from './api'
import { fakeRunState } from './test-helpers'

/** jsdom 没有 WebSocket：用可驱动的假实现测 RunWsClient 的序号/重连逻辑。 */
class FakeWebSocket {
  static OPEN = 1
  static CONNECTING = 0
  static CLOSING = 2
  static CLOSED = 3
  static instances: FakeWebSocket[] = []
  url: string
  readyState = 0
  sent: string[] = []
  onopen: ((ev: unknown) => void) | null = null
  onmessage: ((ev: { data: string }) => void) | null = null
  onclose: ((ev: unknown) => void) | null = null
  onerror: ((ev: unknown) => void) | null = null
  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {
    this.readyState = 3
    this.onclose?.({})
  }
  open() {
    this.readyState = 1
    this.onopen?.({})
  }
  receive(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) })
  }
}

function stateMsg(sequence: number, state: RunState) {
  return {
    type: 'state', runId: 'run-1', frameId: state.frameId,
    simulationTime: state.simulationTime, timestamp: '2026-12-01T07:00:00Z',
    sequence, payload: { state },
  }
}

describe('RunWsClient (P14)', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('snapshot/state 消息按 WsMessage 契约解析（payload.state），并跟踪 sequence', () => {
    const client = new RunWsClient('run-1')
    const snapshots: RunState[] = []
    const statuses: boolean[] = []
    client.onSnapshot = (s) => snapshots.push(s)
    client.onStatus = (open) => statuses.push(open)
    client.connect()
    const ws = FakeWebSocket.instances[0]
    expect(ws.url).toContain('/ws/v1/run/run-1')
    ws.open()
    expect(statuses).toEqual([true])
    ws.receive(stateMsg(1, fakeRunState()))
    ws.receive(stateMsg(2, fakeRunState({ frameId: 101 })))
    expect(snapshots.map((s) => s.frameId)).toEqual([100, 101])
    expect(client.lastSequence).toBe(2)
    client.close()
  })

  it('sequence 不连续时报缺口（只计数、不补造）；无 sequence 的旧后端消息不报缺口', () => {
    const client = new RunWsClient('run-1')
    const gaps: { from: number; to: number; count: number }[] = []
    client.onGap = (g) => gaps.push(g)
    client.connect()
    const ws = FakeWebSocket.instances[0]
    ws.open()
    ws.receive(stateMsg(1, fakeRunState()))
    ws.receive(stateMsg(2, fakeRunState()))
    ws.receive(stateMsg(4, fakeRunState({ frameId: 102 })))
    expect(gaps).toEqual([{ from: 3, to: 3, count: 1 }])
    expect(client.lastSequence).toBe(4)
    // 旧后端消息（无 sequence）不触发缺口判定。
    ws.receive({ type: 'state', runId: 'run-1', frameId: 103, simulationTime: 5.1, timestamp: 0, payload: { state: fakeRunState({ frameId: 103 }) } })
    expect(gaps).toHaveLength(1)
    client.close()
  })

  it('断线后进入 reconnecting 并按退避重连；重连时自动发 resync', async () => {
    vi.useFakeTimers()
    const client = new RunWsClient('run-1')
    const connStates: string[] = []
    client.onConnectionState = (s) => connStates.push(s)
    client.connect()
    const ws = FakeWebSocket.instances[0]
    ws.open()
    ws.receive(stateMsg(5, fakeRunState()))
    // 模拟断线（非主动 close）：进入 reconnecting，1 s 后重连。
    ws.close()
    expect(connStates).toEqual(['open', 'reconnecting'])
    await vi.advanceTimersByTimeAsync(1000)
    expect(FakeWebSocket.instances).toHaveLength(2)
    const ws2 = FakeWebSocket.instances[1]
    ws2.open()
    // 重连后立即发 resync（带断线前最后收到的序号）。
    expect(ws2.sent).toHaveLength(1)
    expect(JSON.parse(ws2.sent[0])).toEqual({ type: 'resync', lastSequence: 5, lastEventSeq: 0 })
    client.close()
  })

  it('收到 resync 回复时回调 onResync（带 missedCount 与 runRecord）', () => {
    const client = new RunWsClient('run-1')
    const resyncs: unknown[] = []
    client.onResync = (info) => resyncs.push(info)
    client.connect()
    const ws = FakeWebSocket.instances[0]
    ws.open()
    ws.receive(stateMsg(3, fakeRunState()))
    ws.receive({
      type: 'resync', sequence: 4, runId: 'run-1', frameId: 100, simulationTime: 5,
      timestamp: 0, runRecord: null, payload: { state: fakeRunState() },
      missedCount: 0, missedEvents: [],
    })
    expect(resyncs).toHaveLength(1)
    expect((resyncs[0] as { missedCount: number }).missedCount).toBe(0)
    expect(client.lastSequence).toBe(4)
    client.close()
  })

  it('事件消息回调 onEvent 并跟踪事件 seq；reconnectNow 立即重连', () => {
    const client = new RunWsClient('run-1')
    const events: unknown[] = []
    client.onEvent = (m) => events.push(m)
    client.connect()
    const ws = FakeWebSocket.instances[0]
    ws.open()
    ws.receive({
      type: 'event', runId: 'run-1', frameId: 90, simulationTime: 4.5, timestamp: 0,
      sequence: 7, payload: { id: 'ev-2', seq: 2, time: 4.5, frame: 90, type: 'traffic_light', message: '红绿灯切换' },
    })
    expect(events).toHaveLength(1)
    expect(client.lastEventSeq).toBe(2)
    client.reconnectNow()
    expect(FakeWebSocket.instances).toHaveLength(2)
    client.close()
  })
})
