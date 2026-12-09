import { ABI, MAX_INPUT_BYTES, MAX_MODULE_BYTES, instantiateBrakeModule, validateBrakeInput } from './brake-wasm.mjs'

let predict, sample, budget
self.onmessage = async ({ data }) => {
  try {
    if (data.kind === 'prepare' && !predict) {
      const { plugin, input } = data
      if (plugin?.transport !== 'wasm' || plugin.abi !== ABI || plugin.contractVersion !== 'aw-hil.braking/1.0'
          || typeof plugin.moduleBase64 !== 'string' || plugin.moduleBase64.length > Math.ceil(MAX_MODULE_BYTES / 3) * 4) {
        throw new Error('WASM 插件格式或大小不符合制动接口。')
      }
      const raw = Uint8Array.from(atob(plugin.moduleBase64), char => char.charCodeAt(0))
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', raw))
      if (Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('') !== plugin.sha256) {
        throw new Error('WASM 文件与所选版本的 SHA-256 不符。')
      }
      if (new TextEncoder().encode(JSON.stringify(input)).length > MAX_INPUT_BYTES) throw new Error('试运行输入超过 1 MiB。')
      // Replay an explicitly supplied example frame on a fresh wall clock with the same or shorter deadline.
      sample = validateBrakeInput(input, input?.observedAt)
      budget = Math.min(0.05, sample.deadlineAt - sample.observedAt)
      predict = instantiateBrakeModule(raw)
      self.postMessage({ kind: 'ready' })
    } else if (data.kind === 'run' && predict) {
      const now = Date.now() / 1000
      const output = predict({ ...sample, observedAt: now, deadlineAt: now + budget })
      self.postMessage({ kind: 'result', output })
    } else throw new Error('未知的插件试运行操作。')
  } catch (error) {
    self.postMessage({ kind: 'error', message: error instanceof Error ? error.message : String(error) })
  }
}
