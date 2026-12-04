import { afterEach, describe, expect, it, vi } from 'vitest'
import { webcrypto } from 'node:crypto'
import { BRAKE_WASM_MAX_BYTES, brakingAlgorithmInput, defaultBraking, makeWasmBrakePlugin,
  parsePidBaselineParameters, parseWasmBrakePlugin, verifyWasmBrakePlugin } from './pidBraking'
const binary = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])
const parameters = () => ({ runtime: 'carla-pid-baseline/v1' as const, targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40, braking: defaultBraking() })
afterEach(() => vi.unstubAllGlobals())
describe('版本化WASM制动文件参数', () => {
  it('以原始二进制计算SHA256，规范base64和ABI完整写入算法参数', async () => {
    vi.stubGlobal('crypto', webcrypto)
    const plugin = await makeWasmBrakePlugin(new Uint8Array(binary).buffer)
    expect(plugin).toEqual({ contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1',
      sha256: '93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476', moduleBase64: 'AGFzbQEAAAA=' })
    expect(await verifyWasmBrakePlugin(plugin)).toEqual(plugin)
    const input = brakingAlgorithmInput('文件制动算法', { ...parameters(), brakePlugin: plugin })
    expect(input.params!.brakePlugin).toEqual(plugin)
    expect(parsePidBaselineParameters(input.params).brakePlugin).toEqual(plugin)
  })
  it('24KiB按原始字节限制，非WASM/错误ABI/未知字段/缺byte/错digest拒绝', async () => {
    vi.stubGlobal('crypto', webcrypto)
    const plugin = await makeWasmBrakePlugin(new Uint8Array(binary).buffer)
    await expect(makeWasmBrakePlugin(new Uint8Array(BRAKE_WASM_MAX_BYTES + 1).buffer)).rejects.toThrow('24 KiB')
    await expect(makeWasmBrakePlugin(new Uint8Array([1, 2, 3]).buffer)).rejects.toThrow('WASM版本1')
    for (const invalid of [{ ...plugin, abi: 'other' }, { ...plugin, moduleBase64: '' }, { ...plugin, extra: 1 },
      { ...plugin, sha256: 'A'.repeat(64) }, { ...plugin, moduleBase64: ' AGFzbQEAAAA=' }]) expect(() => parseWasmBrakePlugin(invalid)).toThrow()
    await expect(verifyWasmBrakePlugin({ ...plugin, sha256: '0'.repeat(64) })).rejects.toThrow('SHA-256与内嵌文件不符')
  })
  it('保留已有内置/REST版本，metadata列表不能被误当完整可保存WASM', async () => {
    expect(parsePidBaselineParameters(parameters()).brakePlugin).toBeUndefined()
    const rest = { contractVersion: 'aw-hil.braking/1.0' as const, transport: 'rest' as const, endpoint: 'http://127.0.0.1:9000/brake' }
    expect(parsePidBaselineParameters({ ...parameters(), brakePlugin: rest }).brakePlugin).toEqual(rest)
    expect(() => parsePidBaselineParameters({ ...parameters(), brakePlugin: { contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1', sha256: '0'.repeat(64) } })).toThrow('内嵌二进制')
  })
})
