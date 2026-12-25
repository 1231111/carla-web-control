// @vitest-environment node
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { Worker as NodeWorker } from 'node:worker_threads'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { WasmBrakePlugin } from '../models/pidBraking'
import { makeBrakeTrialInput, runBrakeWasm } from './brakeWasm'

const publicFile = (name: string) => resolve('public/contracts', name)
const bytes = readFileSync(publicFile('example-brake.wasm'))
const plugin: WasmBrakePlugin = { abi: 'aw-hil.brake-wasm/1', transport: 'wasm', contractVersion: 'aw-hil.braking/1.0',
  moduleBase64: bytes.toString('base64'), sha256: createHash('sha256').update(bytes).digest('hex') }

// Adapt only the message API. Exercise the distributed worker and its real WASM module in a separate JS isolate.
class LocalWorker {
  static stopped = 0
  onmessage?: (event: { data: unknown }) => void
  onerror?: (event: Error) => void
  private engine: NodeWorker
  constructor(url: string) {
    const workerUrl = pathToFileURL(resolve('public', url.slice(1))).href
    const bootstrap = `import { parentPort } from 'node:worker_threads'
      globalThis.self = { postMessage: data => parentPort.postMessage(data) }
      await import(${JSON.stringify(workerUrl)})
      parentPort.on('message', data => self.onmessage({ data }))`
    this.engine = new NodeWorker(new URL('data:text/javascript,' + encodeURIComponent(bootstrap)))
    this.engine.on('message', data => this.onmessage?.({ data }))
    this.engine.on('error', error => this.onerror?.(error instanceof Error ? error : new Error(String(error))))
  }
  postMessage(value: unknown) { this.engine.postMessage(value) }
  terminate() { LocalWorker.stopped++; void this.engine.terminate() }
}

describe('portable file trial', () => {
  beforeEach(() => { LocalWorker.stopped = 0; vi.stubGlobal('Worker', LocalWorker) })
  afterEach(() => vi.unstubAllGlobals())

  it('ships the same WASM interpreter interface on the gateway and workstation', () => {
    const shared = readFileSync(resolve('../../modules/simulation/services/simulation-service/application/runtime/wasm/brake-wasm.mjs'), 'utf8')
    expect(readFileSync(publicFile('brake-wasm.mjs'), 'utf8').replace(/\r\n/g, '\n')).toBe(shared.replace(/\r\n/g, '\n'))
  })
  it('runs the compiled downloadable file against edited input and preserves frame identity', async () => {
    const input = makeBrakeTrialInput()
    for (const [speedMps, mandatoryBrake, expected] of [[2, false, .35], [1, false, 0], [1, true, 1]] as const) {
      const example = { ...input, vehicle: { ...(input.vehicle as object), speedMps }, mandatoryBrake }
      const { output, elapsedMs } = await runBrakeWasm(plugin, example)
      expect(output).toMatchObject({ brake: expected, requestId: input.requestId, frame: input.frame })
      expect(elapsedMs).toBeLessThanOrEqual(50)
    }
    expect(input.observedAt).toBe(1000)
    expect(LocalWorker.stopped).toBe(3)
  })
  it('rejects digest mismatch and invalid edited data before executing', async () => {
    const input = makeBrakeTrialInput()
    await expect(runBrakeWasm({ ...plugin, sha256: 'f'.repeat(64) }, input)).rejects.toThrow('SHA-256')
    await expect(runBrakeWasm(plugin, { ...input, deadlineAt: -1 })).rejects.toThrow(/deadline/i)
    expect(LocalWorker.stopped).toBe(2)
  })
  it('terminates a pending trial on cancellation', async () => {
    const controller = new AbortController()
    const result = runBrakeWasm(plugin, makeBrakeTrialInput(), controller.signal)
    controller.abort()
    await expect(result).rejects.toMatchObject({ name: 'AbortError' })
    expect(LocalWorker.stopped).toBe(1)
  })
  it('terminates a prepared worker if no result arrives within its deadline', async () => {
    let terminated = false
    vi.stubGlobal('Worker', class {
      onmessage?: (event: { data: unknown }) => void
      postMessage({ kind }: { kind: string }) {
        if (kind === 'prepare') queueMicrotask(() => this.onmessage?.({ data: { kind: 'ready' } }))
      }
      terminate() { terminated = true }
    })
    await expect(runBrakeWasm(plugin, makeBrakeTrialInput())).rejects.toThrow('50 ms')
    expect(terminated).toBe(true)
  })
})
