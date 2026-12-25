import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { webcrypto } from 'node:crypto'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { brakingAlgorithmInput, brakingContract, defaultBraking, parsePidBaselineParameters } from '../models/pidBraking'
import BrakeAlgorithmPanel from './BrakeAlgorithmPanel.vue'
import { makeBrakeTrialInput, runBrakeWasm } from '../services/brakeWasm'

vi.mock('../../../shared/http/index', async originalHttp => {
  const transport = await originalHttp<typeof import('../../../shared/http/index')>()
  const mocked = await (async original => ({ ...await original<any>(), api: { listRunAlgorithms: vi.fn(), getAlgorithm: vi.fn(), createAlgorithm: vi.fn(), updateAlgorithm: vi.fn() } }))((async <T = unknown>() => ({ ...transport, api: transport.composeModuleApi() }) as T))
  return { ...transport, ...mocked, registerModuleApi: () => mocked.api, composeModuleApi: () => mocked.api }
})
vi.mock('../services/brakeWasm', () => ({ makeBrakeTrialInput: vi.fn(() => ({ schemaVersion: 'aw-hil.braking/1.0', requestId: 'example' })), runBrakeWasm: vi.fn() }))
const params = () => ({ runtime: 'carla-pid-baseline/v1' as const, targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40, braking: defaultBraking() })
const algorithm = (version = 1) => ({ id: 'braking', version, name: '制动基准', type: 'control', protocol: 'none', params: params() })
const stubs = {
  AwPanel: { template: '<section><slot /></section>' },
  AwButton: { props: ['disabled'], template: '<button :disabled="disabled"><slot /></button>' },
  AwInput: { props: ['modelValue', 'disabled'], emits: ['update:modelValue'], template: '<input :value="modelValue" :disabled="disabled" @input="$emit(\'update:modelValue\', $event.target.value)" />' },
  AwSelect: { props: ['modelValue', 'options', 'disabled'], emits: ['update:modelValue'], template: '<select :value="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', $event.target.value)"><option v-for="o in options" :value="o.value">{{ o.label }}</option></select>' },
}
const wrappers: ReturnType<typeof mount>[] = []
async function setup(props: { sourceKey?: string; ownership?: boolean } = {}) {
  const wrapper = mount(BrakeAlgorithmPanel, { props, global: { stubs } }); wrappers.push(wrapper)
  await flushPromises(); return wrapper
}
beforeEach(() => { vi.resetAllMocks(); vi.mocked(makeBrakeTrialInput).mockReturnValue({ schemaVersion: 'aw-hil.braking/1.0', requestId: 'example' }); vi.stubGlobal('crypto', webcrypto); vi.mocked(api.listRunAlgorithms).mockResolvedValue({ algorithms: [algorithm()] } as any) })
afterEach(() => { wrappers.splice(0).forEach(value => value.unmount()); vi.unstubAllGlobals() })
const wasmBytes = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])
function wasmFile(name = 'brake.wasm', bytes = wasmBytes) {
  const file = new File([new Uint8Array(bytes).buffer], name, { type: 'application/wasm' })
  Object.defineProperty(file, 'arrayBuffer', { value: vi.fn().mockResolvedValue(new Uint8Array(bytes).buffer), configurable: true })
  return file
}
async function pick(w: ReturnType<typeof mount>, file: File) {
  const input = w.get('[data-testid="braking-wasm-file"]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change'); await flushPromises()
  await vi.waitFor(() => expect(w.text()).not.toContain('正在读取并核验文件SHA-256'))
}

describe('制动算法新Run版本配置', () => {
  it('挂载只读，显式保存完整版本后发出新Run选择事件', async () => {
    const w = await setup({ sourceKey: 'world/34/42' })
    expect(api.createAlgorithm).not.toHaveBeenCalled(); expect(api.updateAlgorithm).not.toHaveBeenCalled()
    expect(w.get('[data-testid="braking-schema-download"]').attributes('href')).toBe('/contracts/aw-hil-braking-1.0.schema.json')
    expect(w.get('[data-testid="braking-schema-download"]').attributes('download')).toBe('aw-hil-braking-1.0.schema.json')
    vi.mocked(api.createAlgorithm).mockImplementation(async input => ({ ...algorithm(), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.createAlgorithm).toHaveBeenCalledWith(expect.objectContaining({ type: 'control', protocol: 'none', params: params() }), expect.any(AbortSignal))
    expect(w.emitted('select')).toEqual([['braking@v1']])
    expect(w.emitted('saved')?.[0]?.[0]).toEqual(expect.objectContaining({ id: 'braking', version: 1 }))
    expect(w.text()).toContain('现有Run绑定不变')
  })
  it('输入缺值/越界阻止保存，外部URL无凭证/片段且不自动连接', async () => {
    const w = await setup()
    await w.get('[data-testid="braking-minimumDistanceM"]').setValue('5')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="braking-minimumDistanceM"]').setValue('12')
    await w.get('[data-testid="braking-maxSteps"]').setValue('')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="braking-maxSteps"]').setValue('40')
    await w.findAll('select')[1].setValue('rest')
    const endpoint = w.get('[aria-label="REST制动接口地址"]')
    await endpoint.setValue('http://secret:password@localhost:9000/brake')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await endpoint.setValue('http://localhost:9000/brake#fragment')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await endpoint.setValue('http://localhost:9000/brake')
    vi.mocked(api.createAlgorithm).mockImplementation(async input => ({ ...algorithm(), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.createAlgorithm).toHaveBeenCalledWith(expect.objectContaining({ params: expect.objectContaining({ brakePlugin: { contractVersion: 'aw-hil.braking/1.0', transport: 'rest', endpoint: 'http://localhost:9000/brake' } }) }), expect.any(AbortSignal))
  })
  it('修改现有算法更新参数/名称及真实制动契约，保留原环境', async () => {
    const w = await setup()
    await w.findAll('select')[0].setValue('braking')
    await w.get('[data-testid="braking-brakeStrength"]').setValue('0.7')
    vi.mocked(api.updateAlgorithm).mockImplementation(async (_id, input) => ({ ...algorithm(2), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenCalledWith('braking', { name: '制动基准', contract: brakingContract(), params: { ...params(), braking: { ...defaultBraking(), brakeStrength: .7 } }, expectedVersion: 1 }, expect.any(AbortSignal))
    expect(w.emitted('select')).toEqual([['braking@v2']])
  })
  it('载入v1草稿后刷新v2列表不推进编辑基线；列表消失也不退成新建', async () => {
    const w = await setup()
    await w.findAll('select')[0].setValue('braking')
    await w.get('[data-testid="braking-brakeStrength"]').setValue('0.7')
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [{ ...algorithm(2), params: { ...params(), braking: { ...defaultBraking(), brakeStrength: .9 } } }] } as any)
    await w.get('[data-testid="braking-refresh"]').trigger('click'); await flushPromises()
    vi.mocked(api.updateAlgorithm).mockRejectedValueOnce(new ApiResponseError('编辑版本冲突', 409))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenLastCalledWith('braking', expect.objectContaining({ expectedVersion: 1,
      params: expect.objectContaining({ braking: expect.objectContaining({ brakeStrength: .7 }) }) }), expect.any(AbortSignal))
    expect(api.createAlgorithm).not.toHaveBeenCalled()
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [] } as any)
    await w.get('[data-testid="braking-refresh"]').trigger('click'); await flushPromises()
    vi.mocked(api.updateAlgorithm).mockRejectedValueOnce(new ApiResponseError('记录已删除', 404))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenLastCalledWith('braking', expect.objectContaining({ expectedVersion: 1 }), expect.any(AbortSignal))
    expect(api.createAlgorithm).not.toHaveBeenCalled()
  })
  it('成功保存后才推进编辑基线，下次修改绑定确认回执中的版本', async () => {
    const w = await setup(); await w.findAll('select')[0].setValue('braking')
    vi.mocked(api.updateAlgorithm).mockImplementationOnce(async (_id, input) => ({ ...algorithm(2), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    await w.get('[data-testid="braking-brakeStrength"]').setValue('0.8')
    vi.mocked(api.updateAlgorithm).mockRejectedValueOnce(new ApiResponseError('权限不足', 403))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenLastCalledWith('braking', expect.objectContaining({ expectedVersion: 2 }), expect.any(AbortSignal))
  })
  it('明确权限/校验拒绝可修正后重试，不当作未知保存', async () => {
    const w = await setup()
    vi.mocked(api.createAlgorithm).mockRejectedValue(new ApiResponseError('没有写权限', 403))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('没有写权限')
    expect(w.text()).not.toContain('保存结果未确认')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeUndefined()
  })
  it('持有Run或未知结果时禁止配置选入；响应未知不自动重发', async () => {
    const w = await setup({ ownership: true })
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await w.setProps({ ownership: false })
    vi.mocked(api.createAlgorithm).mockRejectedValue(new Error('保存结果未知'))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('不会自动重发')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    expect(api.createAlgorithm).toHaveBeenCalledTimes(1)
    expect(w.emitted('select')).toBeUndefined()
    await w.get('[data-testid="braking-refresh"]').trigger('click'); await flushPromises()
    await w.findAll('select')[0].setValue('braking')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeUndefined()
  })
  it('换源或卸载中断请求并拒绝迟到版本选择', async () => {
    const w = await setup({ sourceKey: 'one' })
    let finish!: (value: any) => void
    vi.mocked(api.createAlgorithm).mockReturnValue(new Promise(yes => { finish = yes }))
    await w.get('[data-testid="braking-save"]').trigger('click')
    const signal = vi.mocked(api.createAlgorithm).mock.calls[0][1]!
    await w.setProps({ sourceKey: 'two' })
    expect(signal.aborted).toBe(true)
    finish(algorithm()); await flushPromises()
    expect(w.emitted('select')).toBeUndefined(); expect(w.emitted('saved')).toBeUndefined()
    const second = await setup()
    vi.mocked(api.createAlgorithm).mockReturnValue(new Promise(yes => { finish = yes }))
    await second.get('[data-testid="braking-save"]').trigger('click')
    const unmountSignal = vi.mocked(api.createAlgorithm).mock.calls[1][1]!
    second.unmount(); wrappers.splice(wrappers.indexOf(second), 1)
    expect(unmountSignal.aborted).toBe(true)
    finish(algorithm()); await flushPromises()
    expect(second.emitted('select')).toBeUndefined()
  })
})

describe('制动参数严格解析', () => {
  it('保留旧PID绑定，并拒绝未知、布尔、非有限或部分参数', () => {
    const legacy = { runtime: 'carla-pid-baseline/v1', targetSpeedKmh: 5, lookaheadM: 4, maxSteps: 40 }
    expect(parsePidBaselineParameters(legacy)).toEqual(legacy)
    for (const invalid of [{ ...params(), maxSteps: true }, { ...params(), extra: 1 }, { ...params(), braking: {} },
      { ...params(), braking: { ...defaultBraking(), brakeStrength: NaN } }]) expect(() => parsePidBaselineParameters(invalid)).toThrow()
    expect(() => brakingAlgorithmInput('', params())).toThrow()
  })
})

describe('文件制动插件本页加载与试运行', () => {
  it('管理读取仍挂起时文件选择和试运行可用，无需先连接或操作世界', async () => {
    vi.mocked(api.listRunAlgorithms).mockReturnValueOnce(new Promise(() => {}))
    const w = await setup()
    expect(w.findAll('select')[1].attributes('disabled')).toBeUndefined()
    await w.findAll('select')[1].setValue('wasm')
    expect(w.get('[data-testid="braking-wasm-file"]').attributes('disabled')).toBeUndefined()
    await pick(w, wasmFile())
    vi.mocked(runBrakeWasm).mockResolvedValueOnce({ output: { brake: .3, reason: 'offline' }, elapsedMs: 2 })
    await w.get('[data-testid="braking-trial-run"]').trigger('click'); await flushPromises()
    expect(w.get('[data-testid="braking-trial-result"]').text()).toContain('offline')
    expect(api.createAlgorithm).not.toHaveBeenCalled()
  })
  it('管理离线仍能选择文件和本地试跑，保存内嵌原字节及真实摘要，不发送CARLA指令', async () => {
    vi.mocked(api.listRunAlgorithms).mockRejectedValueOnce(new Error('管理业务服务暂不可用'))
    const w = await setup()
    await w.findAll('select')[1].setValue('wasm')
    expect(w.get('[data-testid="braking-wasm-example"]').attributes('href')).toBe('/contracts/example-brake.wasm')
    await pick(w, wasmFile())
    expect(w.text()).toContain('93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476')
    const output = { brake: .7, reason: '实际文件输出' }
    vi.mocked(runBrakeWasm).mockResolvedValue({ output, elapsedMs: 3.25 })
    await w.get('[data-testid="braking-trial-run"]').trigger('click'); await flushPromises()
    expect(runBrakeWasm).toHaveBeenCalledWith(expect.objectContaining({ transport: 'wasm', moduleBase64: 'AGFzbQEAAAA=', abi: 'aw-hil.brake-wasm/1' }), { schemaVersion: 'aw-hil.braking/1.0', requestId: 'example' }, expect.any(AbortSignal))
    expect(w.get('[data-testid="braking-trial-result"]').text()).toContain('实际文件输出')
    expect(w.text()).toContain('3.25 ms')
    vi.mocked(api.createAlgorithm).mockImplementation(async input => ({ ...algorithm(), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.createAlgorithm).toHaveBeenCalledWith(expect.objectContaining({ params: expect.objectContaining({ brakePlugin: {
      contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1',
      sha256: '93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476', moduleBase64: 'AGFzbQEAAAA=',
    } }) }), expect.any(AbortSignal))
  })
  it('替换无效或过大文件立即清旧插件，不能保存/试跑之前选中的字节', async () => {
    const w = await setup(); await w.findAll('select')[1].setValue('wasm'); await pick(w, wasmFile())
    await pick(w, wasmFile('wrong.txt'))
    expect(w.find('[data-testid="braking-wasm-identity"]').exists()).toBe(false)
    expect(w.get('[data-testid="braking-trial-run"]').attributes('disabled')).toBeDefined()
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    const huge = wasmFile('huge.wasm', new Uint8Array(24 * 1024 + 1))
    await pick(w, huge)
    expect(w.text()).toContain('不能超过24 KiB')
    expect(huge.arrayBuffer).not.toHaveBeenCalled()
    expect(runBrakeWasm).not.toHaveBeenCalled()
  })
  it('载入既有WASM版本重新核摘要，可替换后保存新版本；摘要不符保持阻断', async () => {
    const plugin = { contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1',
      sha256: '93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476', moduleBase64: 'AGFzbQEAAAA=' }
    const { moduleBase64: _bytes, ...metadata } = plugin
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [{ ...algorithm(), params: { ...params(), brakePlugin: metadata } }] } as any)
    vi.mocked(api.getAlgorithm).mockResolvedValueOnce({ ...algorithm(), params: { ...params(), brakePlugin: plugin } } as any)
    const w = await setup(); await w.findAll('select')[0].setValue('braking')
    await vi.waitFor(() => expect(w.text()).toContain('已保存版本内嵌WASM文件'))
    expect(api.getAlgorithm).toHaveBeenCalledWith('braking', expect.any(AbortSignal))
    await pick(w, wasmFile('replacement.wasm'))
    vi.mocked(api.updateAlgorithm).mockImplementation(async (_id, input) => ({ ...algorithm(2), ...input }) as any)
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenCalledWith('braking', expect.objectContaining({ params: expect.objectContaining({ brakePlugin: plugin }), expectedVersion: 1 }), expect.any(AbortSignal))
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [{ ...algorithm(), params: { ...params(), brakePlugin: { ...plugin, sha256: '0'.repeat(64) } } }] } as any)
    vi.mocked(api.getAlgorithm).mockResolvedValueOnce({ ...algorithm(), params: { ...params(), brakePlugin: { ...plugin, sha256: '0'.repeat(64) } } } as any)
    const bad = await setup(); await bad.findAll('select')[0].setValue('braking')
    await vi.waitFor(() => expect(bad.text()).toContain('SHA-256与内嵌文件不符'))
    expect(bad.get('[data-testid="braking-trial-run"]').attributes('disabled')).toBeDefined()
    expect(bad.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await pick(bad, wasmFile('repaired.wasm'))
    expect(bad.get('[data-testid="braking-save"]').attributes('disabled')).toBeUndefined()
    vi.mocked(api.updateAlgorithm).mockImplementation(async (_id, input) => ({ ...algorithm(2), ...input }) as any)
    await bad.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenLastCalledWith('braking', expect.objectContaining({ name: '制动基准', params: expect.objectContaining({ brakePlugin: plugin }) }), expect.any(AbortSignal))
  })
  it('慢文件旧选择、编辑测试输入或卸载使晚结果作废，保存失败仍允许本地试跑', async () => {
    const w = await setup(); await w.findAll('select')[1].setValue('wasm')
    let finishFile!: (value: ArrayBuffer) => void
    const file = wasmFile()
    Object.defineProperty(file, 'arrayBuffer', { value: () => new Promise<ArrayBuffer>(yes => { finishFile = yes }), configurable: true })
    const fileInput = w.get('[data-testid="braking-wasm-file"]')
    Object.defineProperty(fileInput.element, 'files', { value: [file], configurable: true }); await fileInput.trigger('change')
    await w.findAll('select')[0].setValue('braking')
    finishFile(new Uint8Array(wasmBytes).buffer); await flushPromises()
    expect(w.find('[data-testid="braking-wasm-identity"]').exists()).toBe(false)
    await w.findAll('select')[1].setValue('wasm'); await pick(w, wasmFile())
    vi.mocked(api.updateAlgorithm).mockRejectedValueOnce(new Error('保存结果未知'))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(w.get('[data-testid="braking-trial-run"]').attributes('disabled')).toBeUndefined()
    let finishTrial!: (value: any) => void
    vi.mocked(runBrakeWasm).mockReturnValueOnce(new Promise(yes => { finishTrial = yes }))
    await w.get('[data-testid="braking-trial-run"]').trigger('click')
    await w.get('[data-testid="braking-trial-input"]').setValue('{"modified":true}')
    expect(vi.mocked(runBrakeWasm).mock.calls[0][2]?.aborted).toBe(true)
    finishTrial({ output: { brake: 1, reason: 'late' }, elapsedMs: 3 }); await flushPromises()
    expect(w.find('[data-testid="braking-trial-result"]').exists()).toBe(false)
  })
  it('WASM完整版本读取迟到不能覆盖后选算法；输入JSON错误不进入Worker', async () => {
    const plugin = { contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1',
      sha256: '93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476', moduleBase64: 'AGFzbQEAAAA=' }
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [{ ...algorithm(), params: { ...params(), brakePlugin: plugin } }] } as any)
    let finish!: (value: any) => void
    vi.mocked(api.getAlgorithm).mockReturnValueOnce(new Promise(yes => { finish = yes }))
    const w = await setup(); await w.findAll('select')[0].setValue('braking')
    expect(w.get('[data-testid="braking-save"]').attributes('disabled')).toBeDefined()
    await w.findAll('select')[0].setValue('__new__')
    expect(vi.mocked(api.getAlgorithm).mock.calls[0][1]?.aborted).toBe(true)
    finish({ ...algorithm(), params: { ...params(), brakePlugin: plugin } }); await flushPromises()
    expect(w.findAll('select')[1].element.value).toBe('builtin')
    await w.findAll('select')[1].setValue('wasm'); await pick(w, wasmFile())
    await w.get('[data-testid="braking-trial-input"]').setValue('not-json')
    await w.get('[data-testid="braking-trial-run"]').trigger('click'); await flushPromises()
    expect(w.find('[data-testid="braking-trial-error"]').exists()).toBe(true)
    expect(runBrakeWasm).not.toHaveBeenCalled()
  })
  it('完整WASM详情比列表新时使用实际读取版本作原子前提，409不伪称保存成功', async () => {
    const plugin = { contractVersion: 'aw-hil.braking/1.0', transport: 'wasm', abi: 'aw-hil.brake-wasm/1',
      sha256: '93a44bbb96c751218e4c00d479e4c14358122a389acca16205b1e4d0dc5f9476', moduleBase64: 'AGFzbQEAAAA=' }
    vi.mocked(api.listRunAlgorithms).mockResolvedValueOnce({ algorithms: [{ ...algorithm(1), params: { ...params(), brakePlugin: plugin } }] } as any)
    vi.mocked(api.getAlgorithm).mockResolvedValueOnce({ ...algorithm(3), params: { ...params(), brakePlugin: plugin } } as any)
    const w = await setup(); await w.findAll('select')[0].setValue('braking')
    await vi.waitFor(() => expect(w.text()).toContain('braking@v3'))
    vi.mocked(api.updateAlgorithm).mockRejectedValueOnce(new ApiResponseError('算法版本已变化，请刷新后重试', 409))
    await w.get('[data-testid="braking-save"]').trigger('click'); await flushPromises()
    expect(api.updateAlgorithm).toHaveBeenCalledWith('braking', expect.objectContaining({ expectedVersion: 3 }), expect.any(AbortSignal))
    expect(w.text()).toContain('算法版本已变化')
    expect(w.emitted('saved')).toBeUndefined(); expect(w.emitted('select')).toBeUndefined()
    expect(w.text()).not.toContain('保存结果未确认')
    expect(w.get('[data-testid="braking-trial-run"]').attributes('disabled')).toBeUndefined()
  })
})
