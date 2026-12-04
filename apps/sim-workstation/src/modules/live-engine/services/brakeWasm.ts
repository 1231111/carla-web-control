import type { WasmBrakePlugin } from '../models/pidBraking'

export function makeBrakeTrialInput(): Record<string, unknown> {
  return {
    schemaVersion: 'aw-hil.braking/1.0', requestId: 'offline-example-1', algorithmVersionId: 'offline-example@v1',
    source: { engine: 'carla', gatewayId: 'offline-example', worldId: '1', egoId: 1, cameraId: null,
      runRecordId: 'offline-trial', inputSource: 'native-map-and-actor-ground-truth' },
    frame: 1, simulationTime: 0.05, observedAt: 1000, deadlineAt: 1000.05,
    vehicle: { speedMps: 2, positionM: { x: 0, y: 0, z: 0 }, headingDeg: 0 },
    participants: [], trafficLightState: null, candidateControl: { throttle: 0.1, steer: 0, brake: 0 },
    mandatoryBrake: false, braking: null,
  }
}

interface TrialResult { output: Record<string, unknown>; elapsedMs: number }

export function runBrakeWasm(plugin: WasmBrakePlugin, input: unknown, signal?: AbortSignal): Promise<TrialResult> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) { reject(new DOMException('试运行已取消', 'AbortError')); return }
    const worker = new Worker(`${import.meta.env.BASE_URL}contracts/brake-trial.worker.mjs`, { type: 'module' })
    let started: number | undefined
    let settled = false
    let timeout = setTimeout(() => finish(new Error('加载制动插件超时。')), 5000)
    function finish(error: Error | null, result?: TrialResult) {
      if (settled) return
      settled = true
      clearTimeout(timeout)
      signal?.removeEventListener('abort', abort)
      worker.terminate()
      if (error) reject(error)
      else resolve(result!)
    }
    function abort() { finish(new DOMException('试运行已取消', 'AbortError')) }
    signal?.addEventListener('abort', abort, { once: true })
    worker.onerror = event => finish(new Error(event.message || '浏览器未能运行制动插件。'))
    worker.onmessageerror = () => finish(new Error('无法读取插件的试运行回执。'))
    worker.onmessage = ({ data }) => {
      if (settled) return
      if (data?.kind === 'error') { finish(new Error(String(data.message))); return }
      if (started === undefined && data?.kind === 'ready') {
        clearTimeout(timeout)
        started = performance.now()
        timeout = setTimeout(() => finish(new Error('制动插件超过 50 ms 试运行时限。')), 50)
        worker.postMessage({ kind: 'run' })
        return
      }
      if (started === undefined || data?.kind !== 'result' || !data.output || typeof data.output !== 'object') {
        finish(new Error('插件未返回可识别的试运行回执。')); return
      }
      const elapsedMs = performance.now() - started
      if (elapsedMs > 50) finish(new Error('制动插件超过 50 ms 试运行时限。'))
      else finish(null, { output: data.output, elapsedMs })
    }
    try { worker.postMessage({ kind: 'prepare', plugin, input }) }
    catch (error) { finish(error instanceof Error ? error : new Error(String(error))) }
  })
}
