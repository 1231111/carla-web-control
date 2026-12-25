import type { AlgorithmCreateInput } from '../../algorithms/contracts/index'

export const PID_RUNTIME = 'carla-pid-baseline/v1'
export const BRAKE_WASM_ABI = 'aw-hil.brake-wasm/1'
export const BRAKE_WASM_MAX_BYTES = 24 * 1024
export interface RestBrakePlugin { contractVersion: 'aw-hil.braking/1.0'; transport: 'rest'; endpoint: string }
export interface WasmBrakePlugin { contractVersion: 'aw-hil.braking/1.0'; transport: 'wasm'; abi: typeof BRAKE_WASM_ABI; sha256: string; moduleBase64: string }
export type BrakePlugin = RestBrakePlugin | WasmBrakePlugin
export const BRAKING_LIMITS = {
  minimumDistanceM: [6, 30], reactionTimeSec: [0, 3], comfortableDecelMps2: [1, 6],
  lateralMarginM: [.5, 5], brakeStrength: [.1, 1],
} as const
export interface BrakingConfiguration {
  enabled: boolean
  minimumDistanceM: number
  reactionTimeSec: number
  comfortableDecelMps2: number
  lateralMarginM: number
  brakeStrength: number
}
export interface PidBaselineParameters {
  runtime: typeof PID_RUNTIME
  targetSpeedKmh: number
  lookaheadM: number
  maxSteps: number
  braking?: BrakingConfiguration
  brakePlugin?: BrakePlugin
}
export const defaultBraking = (): BrakingConfiguration => ({ enabled: true, minimumDistanceM: 12,
  reactionTimeSec: 1, comfortableDecelMps2: 3, lateralMarginM: 2, brakeStrength: .5 })
export function brakingContract(): AlgorithmCreateInput['contract'] {
  const common = () => ({ schemaVersion: { type: 'string', const: 'aw-hil.braking/1.0' }, requestId: { type: 'string' },
    algorithmVersionId: { type: 'string' }, source: { type: 'object', required: ['engine', 'gatewayId', 'worldId', 'egoId', 'cameraId', 'runRecordId', 'inputSource'] },
    frame: { type: 'integer', minimum: 0 }, simulationTime: { type: 'number', minimum: 0, unit: 's' } })
  return { input: { ...common(), observedAt: { type: 'number', unit: 'unix-s' }, deadlineAt: { type: 'number', unit: 'unix-s' },
    vehicle: { type: 'object', required: ['speedMps', 'positionM', 'headingDeg'], properties: {
      speedMps: { type: 'number', unit: 'm/s' }, positionM: { type: 'object', unit: 'm' }, headingDeg: { type: 'number', unit: 'deg' } } },
    participants: { type: 'array', maxItems: 4096, unit: 'm' }, trafficLightState: { type: 'string', nullable: true },
    candidateControl: { type: 'object', required: ['throttle', 'steer', 'brake'] }, mandatoryBrake: { type: 'boolean' }, braking: { type: 'object', nullable: true } },
  output: { ...common(), brake: { type: 'number', minimum: 0, maximum: 1, unit: 'normalized' }, reason: { type: 'string', minLength: 1, maxLength: 240 } } }
}
const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
const numeric = (value: unknown, low: number, high: number): value is number => typeof value === 'number' && Number.isFinite(value) && value >= low && value <= high
export function parsePidBaselineParameters(value: unknown): PidBaselineParameters {
  const allowed = ['runtime', 'targetSpeedKmh', 'lookaheadM', 'maxSteps', 'braking', 'brakePlugin']
  if (!object(value) || Object.keys(value).some(key => !allowed.includes(key)) || value.runtime !== PID_RUNTIME
    || !numeric(value.targetSpeedKmh, 0, 10) || !numeric(value.lookaheadM, 1, 15)
    || !numeric(value.maxSteps, 1, 60) || !Number.isInteger(value.maxSteps)) {
    throw new Error('PID参数要求：速度0–10 km/h、前视1–15 m、整数步数1–60；不接受缺项或未知字段。')
  }
  const result: PidBaselineParameters = { runtime: PID_RUNTIME, targetSpeedKmh: value.targetSpeedKmh,
    lookaheadM: value.lookaheadM, maxSteps: value.maxSteps }
  if ('braking' in value) {
    const braking = value.braking
    const keys = ['enabled', ...Object.keys(BRAKING_LIMITS)]
    if (!object(braking) || Object.keys(braking).length !== keys.length || Object.keys(braking).some(key => !keys.includes(key)) || typeof braking.enabled !== 'boolean') {
      throw new Error('提前制动配置必须包含启用开关和全部五项参数。')
    }
    for (const [key, [low, high]] of Object.entries(BRAKING_LIMITS)) {
      if (!numeric(braking[key], low, high)) throw new Error(`${key}必须是${low}–${high}范围内的有效数值。`)
    }
    result.braking = { enabled: braking.enabled, minimumDistanceM: braking.minimumDistanceM as number,
      reactionTimeSec: braking.reactionTimeSec as number, comfortableDecelMps2: braking.comfortableDecelMps2 as number,
      lateralMarginM: braking.lateralMarginM as number, brakeStrength: braking.brakeStrength as number }
  }
  if ('brakePlugin' in value) {
    const plugin = value.brakePlugin
    if (object(plugin) && plugin.transport === 'wasm') result.brakePlugin = parseWasmBrakePlugin(plugin)
    else {
      if (!object(plugin) || Object.keys(plugin).length !== 3 || plugin.contractVersion !== 'aw-hil.braking/1.0'
        || plugin.transport !== 'rest' || typeof plugin.endpoint !== 'string') throw new Error('外部制动插件必须使用aw-hil.braking/1.0 REST或WASM契约。')
      result.brakePlugin = { contractVersion: 'aw-hil.braking/1.0', transport: 'rest', endpoint: brakingEndpoint(plugin.endpoint) }
    }
  }
  return result
}
export function parseWasmBrakePlugin(value: unknown): WasmBrakePlugin {
  const fields = ['contractVersion', 'transport', 'abi', 'sha256', 'moduleBase64']
  if (!object(value) || Object.keys(value).length !== fields.length || Object.keys(value).some(key => !fields.includes(key))
    || value.contractVersion !== 'aw-hil.braking/1.0' || value.transport !== 'wasm' || value.abi !== BRAKE_WASM_ABI
    || typeof value.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(value.sha256) || typeof value.moduleBase64 !== 'string'
    || !value.moduleBase64.length || value.moduleBase64.length > Math.ceil(BRAKE_WASM_MAX_BYTES / 3) * 4
    || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value.moduleBase64)) {
    throw new Error('WASM插件要求正确ABI、SHA-256及不超过24 KiB的内嵌二进制。')
  }
  const bytes = decodeWasmModule(value.moduleBase64)
  if (btoa(String.fromCharCode(...bytes)) !== value.moduleBase64) throw new Error('WASM插件base64必须使用规范编码。')
  return { contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: BRAKE_WASM_ABI, sha256: value.sha256, moduleBase64: value.moduleBase64 }
}
export function decodeWasmModule(base64: string): Uint8Array {
  let binary: string
  try { binary = atob(base64) } catch { throw new Error('WASM插件base64编码无效。') }
  const bytes = Uint8Array.from(binary, char => char.charCodeAt(0))
  if (bytes.length < 8 || bytes.length > BRAKE_WASM_MAX_BYTES
    || ![0, 97, 115, 109, 1, 0, 0, 0].every((byte, index) => bytes[index] === byte)) throw new Error('文件不是有效WASM版本1二进制，或超过24 KiB。')
  return bytes
}
export async function makeWasmBrakePlugin(raw: ArrayBuffer): Promise<WasmBrakePlugin> {
  const bytes = new Uint8Array(raw)
  if (bytes.length > BRAKE_WASM_MAX_BYTES) throw new Error('WASM文件不能超过24 KiB。')
  const moduleBase64 = btoa(String.fromCharCode(...bytes))
  decodeWasmModule(moduleBase64)
  const digest = await crypto.subtle.digest('SHA-256', new Uint8Array(bytes).buffer)
  const sha256 = Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('')
  return parseWasmBrakePlugin({ contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: BRAKE_WASM_ABI, sha256, moduleBase64 })
}
export async function verifyWasmBrakePlugin(value: unknown): Promise<WasmBrakePlugin> {
  const plugin = parseWasmBrakePlugin(value)
  const actual = await makeWasmBrakePlugin(new Uint8Array(decodeWasmModule(plugin.moduleBase64)).buffer)
  if (actual.sha256 !== plugin.sha256) throw new Error('WASM插件SHA-256与内嵌文件不符，不能保存或试运行。')
  return actual
}
export function brakingEndpoint(value: string): string {
  let url: URL
  try { url = new URL(value) } catch { throw new Error('REST地址需要完整的http/https URL。') }
  if (value !== value.trim() || value.length > 2048 || !['http:', 'https:'].includes(url.protocol) || !url.hostname || url.username || url.password || url.hash || url.search
    || /[\u0000-\u0020\\]/.test(value)) throw new Error('REST地址需要http/https且不能含凭证、查询串、片段、空格或反斜线。')
  return value
}
export function brakingAlgorithmInput(name: string, parameters: PidBaselineParameters): AlgorithmCreateInput {
  if (!name.trim() || name.trim().length > 120) throw new Error('算法名称需要1–120个字符。')
  const params = parsePidBaselineParameters(parameters)
  if (!params.braking) throw new Error('保存制动配置需要完整的提前制动参数。')
  return { name: name.trim(), type: 'control', protocol: 'none', params: { ...params },
    environment: { runtime: 'carla-python-api', controlSource: 'map-ground-truth-baseline' },
    contract: brakingContract() }
}
