/** Trusted stdio supervisor target. Uploaded code has no JS/host imports. */
import { instantiateBrakeModule } from './brake-wasm.mjs'
let predict = null, buffer = Buffer.alloc(0), busy = false
const MAX_LINE = 1100 * 1024
function reply(value) {
  const line = JSON.stringify(value) + '\n'
  if (Buffer.byteLength(line) > 20 * 1024) throw new Error('WASM reply exceeds limit')
  process.stdout.write(line)
}
function handle(line) {
  if (busy) throw new Error('WASM request already in progress')
  busy = true
  try {
    const message = JSON.parse(line)
    if (!predict) {
      if (message.kind !== 'init' || typeof message.moduleBase64 !== 'string' || Object.keys(message).length !== 2) throw new Error('WASM initialization required')
      predict = instantiateBrakeModule(Buffer.from(message.moduleBase64, 'base64'))
      reply({ kind: 'ready' })
    } else {
      if (message.kind !== 'predict' || Object.keys(message).length !== 2) throw new Error('One WASM prediction request required')
      reply({ kind: 'result', output: predict(message.input) })
    }
  } finally { busy = false }
}
process.stdin.on('data', chunk => {
  try {
    buffer = Buffer.concat([buffer, chunk])
    if (buffer.length > MAX_LINE) throw new Error('WASM stdio request exceeds limit')
    let newline
    while ((newline = buffer.indexOf(10)) >= 0) {
      const line = buffer.subarray(0, newline).toString('utf8')
      buffer = buffer.subarray(newline + 1)
      handle(line)
    }
  } catch {
    try { reply({ kind: 'error', message: 'WASM module or prediction was rejected' }) } finally { process.exitCode = 2; process.stdin.destroy() }
  }
})
process.stdin.on('end', () => { if (buffer.length) process.exitCode = 2 })
