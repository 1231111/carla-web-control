/** Finite JSON transport for authoring tools. No retries and no inferred write success. */
export class EditorHttpFailure extends Error {
  constructor(message: string, public outcomeUnknown = false) { super(message); this.name = 'EditorHttpFailure' }
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)

/** Shared with the document client: reject escaped duplicate keys and unused non-finite values. */
export function parseEditorJson(text: string): unknown {
  const value: unknown = JSON.parse(text)
  const stack: { object: boolean; key: boolean; names: Set<string> }[] = []
  for (let i = 0; i < text.length; i++) {
    const token = text[i]
    if (token === '"') {
      const start = i++
      while (i < text.length && text[i] !== '"') { if (text[i] === '\\') i++; i++ }
      const top = stack.at(-1)
      if (top?.object && top.key) {
        const name: unknown = JSON.parse(text.slice(start, i + 1))
        if (typeof name !== 'string' || top.names.has(name)) throw new EditorHttpFailure('回执含重复JSON字段')
        top.names.add(name); top.key = false
      }
    } else if (token === '{' || token === '[') stack.push({ object: token === '{', key: token === '{', names: new Set() })
    else if (token === '}' || token === ']') stack.pop()
    else if (token === ',' && stack.at(-1)?.object) stack[stack.length - 1]!.key = true
  }
  function finite(item: unknown, depth: number) {
    if (depth > 64) throw new EditorHttpFailure('回执JSON嵌套超过64层')
    if (typeof item === 'number' && !Number.isFinite(item)) throw new EditorHttpFailure('回执JSON包含非有限数值')
    if (Array.isArray(item)) for (const entry of item) finite(entry, depth + 1)
    else if (object(item)) for (const entry of Object.values(item)) finite(entry, depth + 1)
  }
  finite(value, 0)
  return value
}

function abortReason(signal: AbortSignal) { return signal.reason ?? new DOMException('请求已取消', 'AbortError') }
async function untilAbort<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  signal.throwIfAborted()
  let abort!: () => void
  const interrupted = new Promise<never>((_, reject) => {
    abort = () => reject(abortReason(signal)); signal.addEventListener('abort', abort, { once: true })
  })
  try { return await Promise.race([promise, interrupted]) }
  finally { signal.removeEventListener('abort', abort) }
}

async function readJson(response: Response, maxBytes: number, signal: AbortSignal): Promise<unknown> {
  const body = response.body
  function cancelBody() { if (body && !body.locked) void body.cancel().catch(() => undefined) }
  if (response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json'
      || ![null, 'identity'].includes(response.headers.get('content-encoding')?.toLowerCase() ?? null)) {
    cancelBody(); throw new EditorHttpFailure('回执类型不是约定的JSON')
  }
  const declared = response.headers.get('content-length')
  if (declared !== null && (!/^\d+$/.test(declared) || Number(declared) > maxBytes)) {
    cancelBody(); throw new EditorHttpFailure('回执长度无效或超过上限')
  }
  const reader = body?.getReader()
  if (!reader) throw new EditorHttpFailure('回执没有正文')
  const chunks: Uint8Array[] = []; let length = 0, completed = false
  const cancel = () => { void reader.cancel().catch(() => undefined) }
  signal.addEventListener('abort', cancel, { once: true })
  if (signal.aborted) cancel()
  try {
    while (true) {
      signal.throwIfAborted()
      const part = await untilAbort(reader.read(), signal)
      signal.throwIfAborted()
      if (part.done) { completed = true; break }
      length += part.value.byteLength
      if (length > maxBytes) throw new EditorHttpFailure('回执超过长度上限')
      chunks.push(part.value)
    }
  } finally {
    if (!completed && !signal.aborted) cancel()
    signal.removeEventListener('abort', cancel); reader.releaseLock()
  }
  const bytes = new Uint8Array(length); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength }
  signal.throwIfAborted()
  return parseEditorJson(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
}

/** The timer covers fetch and every response-body read, including a stalled body. */
export async function editorJsonRequest(path: string, options: {
  timeoutMs: number; maxBytes: number; signal?: AbortSignal; init?: RequestInit; writing?: boolean
}): Promise<{ response: Response; envelope: unknown }> {
  if (!Number.isSafeInteger(options.timeoutMs) || options.timeoutMs <= 0
      || !Number.isSafeInteger(options.maxBytes) || options.maxBytes <= 0) throw new EditorHttpFailure('请求边界配置无效')
  const controller = new AbortController(), abort = () => controller.abort(options.signal?.reason)
  if (options.signal?.aborted) abort(); else options.signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(() => controller.abort(new DOMException('请求总时限已到', 'TimeoutError')), options.timeoutMs)
  let attempted = false
  try {
    controller.signal.throwIfAborted(); attempted = true
    const pending = fetch(path, { ...options.init, credentials: 'same-origin', redirect: 'error', signal: controller.signal })
    // A nonconforming transport may resolve after cancellation; release its late body too.
    void pending.then(response => { if (controller.signal.aborted && !response.body?.locked) void response.body?.cancel().catch(() => undefined) }, () => undefined)
    const response = await untilAbort(pending, controller.signal)
    const envelope = await readJson(response, options.maxBytes, controller.signal)
    return { response, envelope }
  } catch (error) {
    const detail = controller.signal.aborted ? '请求已取消或超过总时限' : error instanceof Error ? error.message : '请求或回执未完成'
    throw new EditorHttpFailure(detail, attempted && !!options.writing)
  } finally {
    clearTimeout(timer); options.signal?.removeEventListener('abort', abort)
  }
}
