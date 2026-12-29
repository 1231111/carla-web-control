import { afterEach, describe, expect, it, vi } from 'vitest'
import { isProxy, reactive } from 'vue'
import { buildDynamicsConfig, dynamicsDraftFromProfile, emptyDynamicsDraft, loadVehicleDynamics, readVehicleDynamics,
  saveVehicleDynamics, validateDynamicsProfileRef, type NativeDynamicsConfig, type VehicleDynamicsCapabilities, type VehicleDynamicsProfile } from './vehicleDynamics'

const contract = 'aw-hil.vehicle-dynamics/1', blueprint = 'vehicle.tesla.model3'
function matrix(): VehicleDynamicsCapabilities { return { schemaVersion: 'aw-hil.dynamics-capability-matrix/1', targetCarlaVersions: ['1.0', '0.9.16'], productionAccepted: false, note: '仅契约夹具', parameters: ['massKg','centerOfMassM','torqueCurve','forwardGearRatios','reverseGearRatios','useAutomaticGears','wheels.maxBrakeTorqueNm','wheels.absEnabled'].map(key => ({ key, labelZh: key, unit: '', versions: { '1.0': { status: 'supported', evidence: 'offline fixture' }, '0.9.16': { status: key === 'massKg' || key === 'useAutomaticGears' ? 'supported' : 'needs-verification', evidence: 'offline fixture' } } })) } }
function config(): NativeDynamicsConfig { return { model: 'tesla-model3', nativePhysics: { schemaVersion: 'aw-hil.native-dynamics/2', blueprintId: blueprint, targetCarlaVersion: '1.0', source: '用户填写 · 离线契约夹具', params: { massKg: 1800 } } } }
function row(version = 1): VehicleDynamicsProfile { return { resourceId: 'vehicle-fixture', resourceVersion: version, resourceType: 'vehicle', name: '测试动力学档案', blueprintId: blueprint, config: config(), sha256: 'a'.repeat(64) } }
function response(data: unknown, status = 200, extra = {}) { return new Response(JSON.stringify({ contract, code: status === 200 ? 0 : status, data, ...extra }), { status, headers: { 'content-type': 'application/json' } }) }
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('手动车辆动力学设计', () => {
  it('动力学回执超过1MiB时拒绝，不把超限载荷作为可用精确版本', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({ ...row(), unused: 'x'.repeat(1024 * 1024) })))
    await expect(readVehicleDynamics(row())).rejects.toThrow()
  })
  it('动力学正文停滞受原20秒总时限约束，写后不自动重试', async () => {
    vi.useFakeTimers(); const canceled = vi.fn()
    const stream = new ReadableStream<Uint8Array>({ cancel: canceled })
    const transport = vi.fn(async () => new Response(stream, { headers: { 'content-type': 'application/json' } })); vi.stubGlobal('fetch', transport)
    const pending = saveVehicleDynamics(row().name, config()), rejected = expect(pending).rejects.toMatchObject({ outcomeUnknown: true })
    await vi.advanceTimersByTimeAsync(20_001); await rejected
    expect(canceled).toHaveBeenCalledTimes(1); expect(stream.locked).toBe(false); expect(transport).toHaveBeenCalledTimes(1)
  })
  it.each(['{"code":0,"code":0,"contract":"aw-hil.vehicle-dynamics/1","data":{}}', '{"code":0,"data":{},"hidden":1e400}'])('严格回执拒绝重复键及隐藏非有限数值', async text => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(text, { headers: { 'content-type': 'application/json' } })))
    await expect(saveVehicleDynamics(row().name, config())).rejects.toMatchObject({ outcomeUnknown: true })
  })
  it('主平台明确拒绝保持确定结果，成功畸形或408仍保持未知', async () => {
    const transport = vi.fn().mockResolvedValueOnce(response(null,409,{ message:'版本冲突',outcomeUnknown:false }))
      .mockResolvedValueOnce(response(null,408)).mockResolvedValueOnce(response(null,200))
    vi.stubGlobal('fetch',transport)
    await expect(saveVehicleDynamics(row().name,config())).rejects.toMatchObject({outcomeUnknown:false})
    await expect(saveVehicleDynamics(row().name,config())).rejects.toMatchObject({outcomeUnknown:true})
    await expect(saveVehicleDynamics(row().name,config())).rejects.toMatchObject({outcomeUnknown:true})
    expect(transport).toHaveBeenCalledTimes(3)
  })
  it('未输入车辆参数时不生成质量、轮胎或悬架默认值，取消勾选即排除', () => {
    const draft = emptyDynamicsDraft(blueprint)
    draft.targetCarlaVersion = '1.0'; draft.source = '明确的工程设计记录'
    expect(buildDynamicsConfig(draft, matrix()).nativePhysics.params).toEqual({})
    draft.values.massKg = 1800; draft.enabled.massKg = true
    expect(buildDynamicsConfig(draft, matrix()).nativePhysics.params).toEqual({ massKg: 1800 })
    draft.enabled.massKg = false
    expect(buildDynamicsConfig(draft, matrix()).nativePhysics.params).toEqual({})
  })
  it('保留显式false、逐轮参数与局部质心轴，不补造其余轮或坐标', () => {
    const draft = emptyDynamicsDraft(blueprint)
    Object.assign(draft, { targetCarlaVersion: '1.0', source: '测试来源' })
    draft.enabled = { 'centerOfMassM.z': true, 'useAutomaticGears': true, 'wheels.FL.maxBrakeTorqueNm': true }
    draft.values = { 'centerOfMassM.z': -.1, useAutomaticGears: false, 'wheels.FL.maxBrakeTorqueNm': 2400 }
    expect(buildDynamicsConfig(draft, matrix()).nativePhysics.params).toEqual({ centerOfMassM: { z: -.1 }, useAutomaticGears: false, wheels: [{ position: 'FL', maxBrakeTorqueNm: 2400 }] })
  })
  it('真实Vue响应式表单中的曲线、齿比及逐轮字段可生成独立普通参数，不卡在Proxy克隆', () => {
    const draft = reactive(emptyDynamicsDraft(blueprint)); Object.assign(draft, { targetCarlaVersion: '1.0', source: '响应式表单回归夹具' })
    draft.enabled = { torqueCurve: true, forwardGearRatios: true, reverseGearRatios: true, 'wheels.FL.maxBrakeTorqueNm': true, 'wheels.FR.absEnabled': true }
    draft.values = { torqueCurve: [[0, 100], [1000, 200]], forwardGearRatios: [3, 2, 1], reverseGearRatios: [-2], 'wheels.FL.maxBrakeTorqueNm': 2400, 'wheels.FR.absEnabled': false }
    expect(isProxy(draft.values.torqueCurve)).toBe(true)
    const config = buildDynamicsConfig(draft, matrix())
    expect(config.nativePhysics.params).toEqual({ torqueCurve: [[0, 100], [1000, 200]], forwardGearRatios: [3, 2, 1], reverseGearRatios: [-2], wheels: [{ position: 'FL', maxBrakeTorqueNm: 2400 }, { position: 'FR', absEnabled: false }] })
    expect(isProxy(config.nativePhysics.params!.torqueCurve)).toBe(false)
    expect(() => structuredClone(config)).not.toThrow()
    draft.values.torqueCurve[1][1] = 999
    expect(config.nativePhysics.params!.torqueCurve[1][1]).toBe(200)
  })
  it('响应式历史档案导入新设计也复制曲线和齿比，编辑不会改动原档案', () => {
    const profile = reactive(row()); profile.config.nativePhysics.params!.torqueCurve = [[0, 100], [1000, 200]]; profile.config.nativePhysics.params!.forwardGearRatios = [3, 1]
    const draft = dynamicsDraftFromProfile(profile)
    expect(() => structuredClone(draft)).not.toThrow()
    draft.values.torqueCurve[0][1] = 300; draft.values.forwardGearRatios[0] = 4
    expect(profile.config.nativePhysics.params!.torqueCurve[0][1]).toBe(100)
    expect(profile.config.nativePhysics.params!.forwardGearRatios[0]).toBe(3)
  })
  it('能力来自主平台矩阵，旧版待验项保留输入但禁止保存，来源必填', () => {
    const draft = emptyDynamicsDraft(blueprint); Object.assign(draft, { targetCarlaVersion: '0.9.16', source: '测试来源' })
    draft.enabled['wheels.FL.absEnabled'] = true; draft.values['wheels.FL.absEnabled'] = false
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('待真机核验')
    expect(draft.values['wheels.FL.absEnabled']).toBe(false)
    draft.enabled['wheels.FL.absEnabled'] = false; draft.source = ''
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('来源')
    expect(() => buildDynamicsConfig(emptyDynamicsDraft('vehicle.unknown'), matrix())).toThrow('蓝图')
  })
  it('曲线和齿比需真实输入有效点，不接受空点、递减横坐标或错误倒挡符号', () => {
    const draft = emptyDynamicsDraft(blueprint); Object.assign(draft, { targetCarlaVersion: '1.0', source: '测试来源' })
    draft.enabled.torqueCurve = true; draft.values.torqueCurve = [[0, 100], [1000, null]]
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('曲线点')
    draft.values.torqueCurve = [[1000, 100], [0, 200]]
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('曲线点')
    draft.values.torqueCurve = [[0, 100], [1000, 200]]; draft.enabled.reverseGearRatios = true; draft.values.reverseGearRatios = [2]
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('负值')
    draft.values.reverseGearRatios = [-2]
    expect(buildDynamicsConfig(draft, matrix()).nativePhysics.params).toEqual({ torqueCurve: [[0, 100], [1000, 200]], reverseGearRatios: [-2] })
  })
  it('惯量缩放完整三轴按能力矩阵组装并可从档案重开，不借用质心的米单位', () => {
    const capabilities = matrix(); capabilities.parameters.push({ key: 'inertiaTensorScale', labelZh: '惯量缩放', unit: 'ratio', versions: { '1.0': { status: 'supported', evidence: 'software only' } } })
    const draft = emptyDynamicsDraft(blueprint); Object.assign(draft, { targetCarlaVersion: '1.0', source: '软件测试比例' })
    draft.enabled = { 'inertiaTensorScale.x': true }; draft.values = { 'inertiaTensorScale.x': 1.1 }
    expect(() => buildDynamicsConfig(draft, capabilities)).toThrow('完整')
    draft.enabled['inertiaTensorScale.y'] = true; draft.enabled['inertiaTensorScale.z'] = true
    draft.values['inertiaTensorScale.y'] = .9; draft.values['inertiaTensorScale.z'] = 1.2
    const built = buildDynamicsConfig(draft, capabilities)
    expect(built.nativePhysics.params).toEqual({ inertiaTensorScale: { x: 1.1, y: .9, z: 1.2 } })
    const reopened = dynamicsDraftFromProfile({ ...row(), config: built })
    expect(reopened.values).toEqual(draft.values); expect(reopened.enabled).toEqual(draft.enabled)
    draft.values['inertiaTensorScale.z'] = 0
    expect(() => buildDynamicsConfig(draft, capabilities)).toThrow('正无量纲比例')
  })
  it('精确绑定拒绝额外字段、空编号和零版本', () => {
    expect(validateDynamicsProfileRef({ resourceId: 'profile', resourceVersion: 2, resourceType: 'vehicle' })).toEqual({ resourceId: 'profile', resourceVersion: 2, resourceType: 'vehicle' })
    expect(() => validateDynamicsProfileRef({ resourceId: '', resourceVersion: 1, resourceType: 'vehicle' })).toThrow('精确')
    expect(() => validateDynamicsProfileRef({ resourceId: 'x', resourceVersion: 0, resourceType: 'vehicle' })).toThrow('精确')
    expect(() => validateDynamicsProfileRef({ resourceId: 'x', resourceVersion: 1, resourceType: 'vehicle', sha256: 'a'.repeat(64) })).toThrow('精确')
  })
  it('旧版mass档案原样可读，显式设计新版本时转为稀疏质量并要求选择目标版', async () => {
    const legacy = { ...row(), config: { model: 'tesla-model3', nativePhysics: { schemaVersion: 'aw-hil.native-mass/1', blueprintId: blueprint, source: '历史测试资料', massKg: 1700 } } }
    vi.stubGlobal('fetch', vi.fn(async () => response({ profiles: [legacy], total: 1 })))
    const profiles = await loadVehicleDynamics()
    expect(profiles[0]!.config.nativePhysics.schemaVersion).toBe('aw-hil.native-mass/1')
    const draft = dynamicsDraftFromProfile(profiles[0]!)
    expect(draft.values).toEqual({ massKg: 1700 }); expect(draft.enabled).toEqual({ massKg: true })
    expect(() => buildDynamicsConfig(draft, matrix())).toThrow('目标')
  })
  it('读取精确版拒绝返回其他版本', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response(row(2))))
    await expect(readVehicleDynamics(row(1))).rejects.toThrow('其他资源或版本')
  })
  it('动力学保存使用主平台资源并独立读回，升版携带expectedVersion', async () => {
    const nextConfig = config(); nextConfig.nativePhysics.params!.massKg = 1900
    const next = { ...row(2), config: nextConfig }
    const fetcher = vi.fn().mockResolvedValueOnce(response({ ...next, storageVerified: true })).mockResolvedValueOnce(response(next))
    vi.stubGlobal('fetch', fetcher)
    const saved = await saveVehicleDynamics(row().name, nextConfig, row(1))
    expect(saved.resourceVersion).toBe(2)
    expect(fetcher.mock.calls[0][0]).toBe('/api/v1/scene-editor/vehicle-dynamics/vehicle-fixture')
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ name: row().name, config: nextConfig, expectedVersion: 1 })
    expect(fetcher.mock.calls[1][0]).toBe('/api/v1/scene-editor/vehicle-dynamics/vehicle-fixture/versions/2')
  })
  it('空参数或未变化的设计在写入前拒绝，不产生无效版本', async () => {
    const fetcher = vi.fn(); vi.stubGlobal('fetch', fetcher)
    const empty = config(); empty.nativePhysics.params = {}
    await expect(saveVehicleDynamics(row().name, empty)).rejects.toThrow('至少勾选')
    await expect(saveVehicleDynamics(row().name, config(), row())).rejects.toThrow('未变化')
    expect(fetcher).not.toHaveBeenCalled()
  })
  it('写后内容不一致和断网明确结果未知，没有自动重试', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(response({ ...row(), storageVerified: true })).mockResolvedValueOnce(response({ ...row(), name: '其他名称' }))
    vi.stubGlobal('fetch', fetcher)
    await expect(saveVehicleDynamics(row().name, config())).rejects.toMatchObject({ outcomeUnknown: true })
    expect(fetcher).toHaveBeenCalledTimes(2)
    const disconnected = vi.fn(async () => { throw new TypeError('offline') }); vi.stubGlobal('fetch', disconnected)
    await expect(saveVehicleDynamics(row().name, config())).rejects.toMatchObject({ outcomeUnknown: true })
    expect(disconnected).toHaveBeenCalledTimes(1)
  })
})
