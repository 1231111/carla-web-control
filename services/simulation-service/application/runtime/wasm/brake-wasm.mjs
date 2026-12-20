/** Portable, import-free WASM JSON ABI. Execute only in a supervised worker/process. */
export const ABI = 'aw-hil.brake-wasm/1'
export const MAX_MODULE_BYTES = 24 * 1024
export const MAX_INPUT_BYTES = 1024 * 1024
export const MAX_OUTPUT_BYTES = 16 * 1024
const VERSION = 'aw-hil.braking/1.0'
const textEncoder = new TextEncoder()
const textDecoder = new TextDecoder('utf-8', { fatal: true })
const fail = message => { throw new Error(message) }
const exact = (value, keys) => value && typeof value === 'object' && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key))
const num = (value, low = -Infinity, high = Infinity) => typeof value === 'number' && Number.isFinite(value) && value >= low && value <= high
const integer = (value, low = 0) => Number.isSafeInteger(value) && value >= low
const text = (value, max = 200) => typeof value === 'string' && value.length > 0 && value.length <= max && value === value.trim() && !/[\u0000-\u001f]/u.test(value)
const SOURCE = ['engine', 'gatewayId', 'worldId', 'egoId', 'cameraId', 'runRecordId', 'inputSource']
const COMMON = ['schemaVersion', 'requestId', 'algorithmVersionId', 'source', 'frame', 'simulationTime']
const INPUT = [...COMMON, 'observedAt', 'deadlineAt', 'vehicle', 'participants', 'trafficLightState', 'candidateControl', 'mandatoryBrake', 'braking']
const OUTPUT = [...COMMON, 'brake', 'reason']
const canonical = value => JSON.stringify(value, (_key, item) => item && typeof item === 'object' && !Array.isArray(item)
  ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item)
export function parseBrakeJson(encoded) {
  const parsed = JSON.parse(encoded)
  let offset = 0
  const space = () => { while (/[\t\n\r ]/.test(encoded[offset] ?? '\0')) offset++ }
  const stringEnd = () => {
    const start = offset++
    while (offset < encoded.length) {
      const char = encoded[offset++]
      if (char === '\\') offset++
      else if (char === '"') return JSON.parse(encoded.slice(start, offset))
    }
    fail('Truncated JSON string')
  }
  const value = depth => {
    if (depth > 64) fail('WASM JSON nesting exceeds limit')
    space()
    const char = encoded[offset]
    if (char === '"') { stringEnd(); return }
    if (char === '{') {
      offset++; space(); const keys = new Set()
      if (encoded[offset] === '}') { offset++; return }
      while (true) {
        space(); const key = stringEnd()
        if (keys.has(key)) fail('WASM JSON contains duplicate fields')
        keys.add(key); space(); offset++ // JSON.parse already verified colon.
        value(depth + 1); space()
        if (encoded[offset++] === '}') return
      }
    }
    if (char === '[') {
      offset++; space()
      if (encoded[offset] === ']') { offset++; return }
      while (true) { value(depth + 1); space(); if (encoded[offset++] === ']') return }
    }
    while (offset < encoded.length && !/[\s,}\]]/.test(encoded[offset])) offset++
  }
  value(0)
  return parsed
}
function source(value) {
  if (!exact(value, SOURCE) || value.engine !== 'carla' || value.inputSource !== 'native-map-and-actor-ground-truth'
    || !integer(value.egoId, 1) || value.cameraId !== null && !integer(value.cameraId, 1)) return false
  if (['gatewayId', 'runRecordId'].some(key => value[key] !== null && !text(value[key]))) return false
  const world = value.worldId
  return world === null || typeof world === 'string' && /^(?:0|[1-9][0-9]{0,19})$/.test(world)
    && (world.length < 20 || world <= '18446744073709551615')
}
export function validateBrakeInput(value, nowSeconds = Date.now() / 1000) {
  if (!exact(value, INPUT) || value.schemaVersion !== VERSION || !text(value.requestId)
    || value.algorithmVersionId !== null && !text(value.algorithmVersionId) || !source(value.source)
    || !integer(value.frame) || !num(value.simulationTime, 0) || typeof value.mandatoryBrake !== 'boolean') fail('Invalid braking input identity or fields')
  if (!num(value.observedAt, 0) || !num(value.deadlineAt, 0) || !(value.deadlineAt > value.observedAt)
    || value.deadlineAt - value.observedAt > 2.000001 || value.observedAt > nowSeconds + .05 || nowSeconds > value.deadlineAt) fail('Expired or invalid braking deadline')
  const vehicle = value.vehicle
  if (!exact(vehicle, ['speedMps', 'positionM', 'headingDeg']) || !num(vehicle.speedMps, 0, 150) || !num(vehicle.headingDeg, -360, 360)
    || !exact(vehicle.positionM, ['x', 'y', 'z']) || !Object.values(vehicle.positionM).every(v => num(v, -1e7, 1e7))) fail('Invalid braking vehicle units')
  if (!Array.isArray(value.participants) || value.participants.length > 4096) fail('Invalid braking participant capacity')
  const seen = new Set()
  for (const actor of value.participants) {
    if (!exact(actor, ['actorId', 'typeId', 'forwardM', 'lateralM', 'verticalM']) || !integer(actor.actorId, 1) || seen.has(actor.actorId)
      || actor.actorId === value.source.egoId || !text(actor.typeId) || !/^(vehicle\.|walker\.)/.test(actor.typeId)
      || !['forwardM', 'lateralM', 'verticalM'].every(key => num(actor[key], -1e7, 1e7))) fail('Invalid braking participant')
    seen.add(actor.actorId)
  }
  if (value.trafficLightState !== null && !text(value.trafficLightState, 80)) fail('Invalid traffic light state')
  const control = value.candidateControl
  if (!exact(control, ['throttle', 'steer', 'brake']) || !num(control.throttle, 0, 1) || !num(control.steer, -1, 1) || !num(control.brake, 0, 1)) fail('Invalid candidate control')
  if (value.braking !== null) {
    const limits = { minimumDistanceM: [6, 30], reactionTimeSec: [0, 3], comfortableDecelMps2: [1, 6], lateralMarginM: [.5, 5], brakeStrength: [.1, 1] }
    if (!exact(value.braking, ['enabled', ...Object.keys(limits)]) || typeof value.braking.enabled !== 'boolean'
      || !Object.entries(limits).every(([key, [low, high]]) => num(value.braking[key], low, high))) fail('Invalid local braking configuration')
  }
  return value
}
export function validateBrakeOutput(value, input, nowSeconds = Date.now() / 1000) {
  validateBrakeInput(input, nowSeconds)
  if (!exact(value, OUTPUT) || !num(value.brake, 0, 1) || !text(value.reason, 240) || !source(value.source)
    || !integer(value.frame) || !num(value.simulationTime, 0)) fail('Invalid braking output fields')
  for (const key of COMMON) if (canonical(value[key]) !== canonical(input[key])) fail(`Mismatched braking output ${key}`)
  return value
}

/** Binary inspection and compilation never instantiate or execute the module. */
export function inspectBrakeModule(bytes) {
  const raw = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
  if (raw.length < 8 || raw.length > MAX_MODULE_BYTES || ![0, 97, 115, 109, 1, 0, 0, 0].every((v, i) => raw[i] === v)) fail('Invalid WASM magic, version or size')
  let cursor = 8
  const uint = (end = raw.length) => {
    let value = 0, shift = 0
    for (let count = 0; count < 5; count++) {
      if (cursor >= end) fail('Truncated WASM integer')
      const byte = raw[cursor++]
      if (count === 4 && byte > 15) fail('Oversized WASM integer')
      value += (byte & 127) * 2 ** shift
      if (!(byte & 128)) return value
      shift += 7
    }
    fail('Oversized WASM integer')
  }
  const byte = end => { if (cursor >= end) fail('Truncated WASM section'); return raw[cursor++] }
  const name = end => { const size = uint(end); if (cursor + size > end) fail('Truncated WASM name'); const result = textDecoder.decode(raw.subarray(cursor, cursor + size)); cursor += size; return result }
  const types = [], functions = [], exports = new Map(), seen = new Set()
  let memory = null
  while (cursor < raw.length) {
    const id = byte(raw.length), size = uint(), end = cursor + size
    if (end > raw.length || id > 12) fail('Unsupported or truncated WASM section')
    if (id !== 0 && seen.has(id)) fail('Duplicate WASM section')
    if (id !== 0) seen.add(id)
    if (id === 1) {
      const count = uint(end); if (count > 256) fail('WASM type capacity exceeded')
      for (let i = 0; i < count; i++) {
        if (byte(end) !== 0x60) fail('Only plain WASM function types are supported')
        const params = [], results = [], p = uint(end); if (p > 16) fail('WASM signature too large')
        for (let j = 0; j < p; j++) params.push(byte(end))
        const r = uint(end); if (r > 1) fail('WASM multi-value results are unsupported')
        for (let j = 0; j < r; j++) results.push(byte(end))
        if (![...params, ...results].every(v => [0x7f, 0x7e, 0x7d, 0x7c].includes(v))) fail('WASM reference or vector signatures are unsupported')
        types.push({ params, results })
      }
    } else if (id === 2) { if (uint(end) !== 0) fail('WASM imports and WASI are forbidden') }
    else if (id === 3) { const count = uint(end); if (count > 256) fail('WASM function capacity exceeded'); for (let i = 0; i < count; i++) functions.push(uint(end)) }
    else if (id === 4) {
      const count = uint(end)
      if (count > 1) fail('Only one bounded internal WASM table is supported')
      if (count) {
        if (byte(end) !== 0x70 || uint(end) !== 1) fail('WASM table requires funcref and an explicit maximum')
        const initial = uint(end), maximum = uint(end)
        if (initial > maximum || maximum > 256) fail('WASM table exceeds its 256-element limit')
      }
    }
    else if (id === 5) {
      if (uint(end) !== 1 || uint(end) !== 1) fail('WASM requires exactly one unshared 32-bit memory with an explicit maximum')
      const initial = uint(end), maximum = uint(end)
      if (initial < 2 || initial > maximum || maximum > 16) fail('WASM memory must start at >=2 and never exceed 16 pages')
      memory = { initial, maximum }
    } else if (id === 7) {
      const count = uint(end); if (count > 256) fail('WASM export capacity exceeded')
      for (let i = 0; i < count; i++) {
        const key = name(end), kind = byte(end), index = uint(end)
        if (exports.has(key) || ![0, 2, 3].includes(kind)) fail('Unsupported or duplicate WASM export')
        exports.set(key, { kind, index })
      }
    } else if (id === 8) fail('WASM start sections are forbidden')
    else { cursor = end }
    if (cursor !== end) fail('Unexpected WASM section payload')
  }
  if (!memory || exports.get('memory')?.kind !== 2 || exports.get('memory')?.index !== 0) fail('WASM memory export is required')
  for (const [key, params, results] of [['alloc', [0x7f], [0x7f]], ['brake', [0x7f, 0x7f], [0x7e]]]) {
    const exported = exports.get(key), signature = exported?.kind === 0 ? types[functions[exported.index]] : null
    if (!signature || canonical(signature) !== canonical({ params, results })) fail(`Invalid WASM ${key} signature`)
  }
  if (!WebAssembly.validate(raw)) fail('WASM validation failed')
  const module = new WebAssembly.Module(raw)
  if (WebAssembly.Module.imports(module).length) fail('WASM imports are forbidden')
  return { abi: ABI, initialPages: memory.initial, maximumPages: memory.maximum, module }
}

export function instantiateBrakeModule(bytes) {
  const inspected = inspectBrakeModule(bytes)
  const instance = new WebAssembly.Instance(inspected.module, {})
  const { memory, alloc, brake } = instance.exports
  const bounds = (pointer, length) => Number.isInteger(pointer) && pointer >= 0 && Number.isInteger(length) && length >= 0 && pointer + length <= memory.buffer.byteLength
  return input => {
    validateBrakeInput(input)
    const encoded = textEncoder.encode(JSON.stringify(input))
    if (encoded.length > MAX_INPUT_BYTES) fail('WASM input exceeds 1 MiB')
    const pointer = alloc(encoded.length) >>> 0
    if (!bounds(pointer, encoded.length)) fail('WASM input allocation is out of bounds')
    new Uint8Array(memory.buffer, pointer, encoded.length).set(encoded)
    const packed = BigInt.asUintN(64, brake(pointer, encoded.length))
    const outputPointer = Number(packed >> 32n), outputLength = Number(packed & 0xffffffffn)
    if (!outputLength || outputLength > MAX_OUTPUT_BYTES || !bounds(outputPointer, outputLength)) fail('WASM output allocation is out of bounds')
    const result = parseBrakeJson(textDecoder.decode(new Uint8Array(memory.buffer, outputPointer, outputLength)))
    return validateBrakeOutput(result, input)
  }
}
