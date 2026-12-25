import { createHash } from 'node:crypto'
import { effectScope } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as THREE from 'three'
import { AssetFailure, assetDocument, assetFilePath, assetRequest, byteSha256, getAssetVersion, inspectGlb, loadAssetBytes, loadProductionBundle,
  normalizeAsset, readAssetFile, retireAsset, saveAssetDocument, useActorAssets, validateAssetDocument } from './assetTypes'
import { applyAssetEditingPose, createAssetPreviewLoader, disposeAssetModel } from './assetPreviewModel'

const base = '/api/v1/scene-editor/assets', contract = 'aw-hil.actor-assets/1'
const scopes: ReturnType<typeof effectScope>[] = []
afterEach(() => { scopes.forEach(s => s.stop()); scopes.length = 0; vi.unstubAllGlobals(); vi.restoreAllMocks() })
it('static editing uses only the authored stand pose and never advances a walking clip', () => {
  const root = new THREE.Group(), joint = new THREE.Bone(); joint.name = 'hips'; root.add(joint)
  const stand = new THREE.AnimationClip('stand', 1, [new THREE.VectorKeyframeTrack('hips.position', [0,1], [0,1,0,0,2,0])])
  const walk = new THREE.AnimationClip('walk', 1, [new THREE.VectorKeyframeTrack('hips.position', [0,1], [5,0,0,10,0,0])])
  applyAssetEditingPose(root, [walk,stand])
  expect(joint.position.toArray()).toEqual([0,1,0])
  expect(root.userData.editingPose).toEqual({sourceClip:'stand',timeS:0,previewOnly:true})
  applyAssetEditingPose(root, [walk])
  expect(joint.position.toArray()).toEqual([0,1,0])
})
it('保留已验证建模包子契约，拒绝未知契约且不替旧包补契约', () => {
  const hash = 'f'.repeat(64), row = record('modeling-contract', 1)
  const bundle = { sha256: hash, previewSha256: row.source.sha256, fbxSha256: hash, manifestSha256: hash, profileSha256: hash,
    sourceSha256: hash, bytes: 1, available: true, availabilityError: null, url: `${base}/${row.assetId}/versions/1/bundles/${hash}` }
  expect(normalizeAsset({ ...row, productionBundle: { ...bundle, contract: 'aw-hil.modeling/1' } }).productionBundle?.contract).toBe('aw-hil.modeling/1')
  expect(normalizeAsset({ ...row, productionBundle: bundle }).productionBundle).not.toHaveProperty('contract')
  expect(() => normalizeAsset({ ...row, productionBundle: { ...bundle, contract: 'unverified' } })).toThrow('子契约')
})
function glb(extra = {}, binaryOverride?: Uint8Array) {
  const binary = binaryOverride ?? new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer)
  const document = { asset: { version: '2.0' }, buffers: [{ byteLength: binary.length }], bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: binary.length }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, 0, 0], max: [1, 1, 0] }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }], nodes: [{ mesh: 0 }], scenes: [{ nodes: [0] }], scene: 0, ...extra }
  const text = JSON.stringify(document), json = new TextEncoder().encode(text + ' '.repeat((4 - text.length % 4) % 4))
  const bytes = new Uint8Array(12 + 8 + json.length + 8 + binary.length), view = new DataView(bytes.buffer)
  view.setUint32(0, 0x46546c67, true); view.setUint32(4, 2, true); view.setUint32(8, bytes.length, true)
  view.setUint32(12, json.length, true); view.setUint32(16, 0x4e4f534a, true); bytes.set(json, 20)
  view.setUint32(20 + json.length, binary.length, true); view.setUint32(24 + json.length, 0x004e4942, true); bytes.set(binary, 28 + json.length)
  return bytes
}
const raw = glb(), digest = createHash('sha256').update(raw).digest('hex')
function textured(edit?: (document: any, binary: Uint8Array) => void) {
  const binary = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1]).buffer)
  const document: any = { extensionsRequired: ['KHR_texture_transform'], extensionsUsed: ['KHR_texture_transform'],
    buffers: [{ byteLength: binary.length }], bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: 36 }, { buffer: 0, byteOffset: 36, byteLength: 24 }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3' }, { bufferView: 1, componentType: 5126, count: 3, type: 'VEC2' }],
    textures: [{ source: 0 }], images: [{ bufferView: 1, mimeType: 'image/png' }],
    materials: [{ pbrMetallicRoughness: { baseColorTexture: { index: 0, texCoord: 0, extensions: { KHR_texture_transform: { offset: [-.1, .2], scale: [1, -1], rotation: Math.PI / 2, texCoord: 1 } } } } }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, TEXCOORD_1: 1 }, material: 0 }] }] }
  edit?.(document, binary); return glb(document, binary)
}
function doc(id = 'fixture-asset', version = 1): any {
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: id, version, kind: 'obstacle', name: '契约测试物件', blueprintId: 'static.prop.fixture',
    dimensions: { lengthM: 1, widthM: 1, heightM: .1 }, collision: { shape: 'box', dimensions: { lengthM: 1, widthM: 1, heightM: .1 }, center: { x: 0, y: 0, z: 0 } },
    physics: [], license: { name: '仅用于契约夹具', reference: 'fixture/LICENSE' }, source: { fileName: 'fixture.glb', sha256: digest, origin: 'offline-contract-fixture' } }
}
function record(id = 'fixture-asset', version = 1, extra = {}) { return { ...validateAssetDocument(doc(id, version)), available: true, status: 'active', versionNumbers: Array.from({ length: version }, (_, i) => i + 1), ...extra } }
it('preserves an independently typed non-colliding road marking instead of an obstacle', () => {
  const marking = doc('fixture-crosswalk'); marking.kind = 'road-marking'; marking.blueprintId = null; marking.collision.shape = 'none'
  const checked = validateAssetDocument(marking)
  expect(checked.kind).toBe('road-marking'); expect(checked.collision.shape).toBe('none')
  expect(checked.source.sha256).toBe(digest)
  for (const kind of ['obstacle', 'traffic-light', 'pedestrian', 'cyclist']) {
    expect(() => validateAssetDocument({ ...marking, kind })).toThrow('仅路面标线')
  }
  expect(() => validateAssetDocument({ ...marking, collision: { ...marking.collision, shape: 'box' } })).toThrow('明确声明无碰撞体')
  expect(() => validateAssetDocument({ ...marking, collision: { ...marking.collision, meshSha256: 'a'.repeat(64) } })).toThrow('其他形状不能填网格摘要')
})
function standardVehicle() {
  const vehicle = doc(); vehicle.kind = 'vehicle'; vehicle.blueprintId = 'vehicle.tesla.model3'
  vehicle.physics = ['wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio'].map(key => ({ key, value: null, unit: 'fixture', source: 'fixture', effect: 'unavailable', reason: '未接入' }))
  const source = { kind: 'design', reference: '离线登记回归，非实车参数' }
  vehicle.standardDefinition = { schemaVersion: 'aw-hil.standard-vehicle-definition/1', modelSha256: digest, vehicleCategory: 'car',
    referenceFrame: { unit: 'm', handedness: 'right', forward: '+X', left: '+Y', up: '+Z', origin: '夹具原点' },
    modelToVehicle: { translationM: { x: 0, y: 0, z: 0 }, rotationDeg: { x: 0, y: 0, z: 0 }, rotationOrder: 'XYZ' },
    boundingBox: { center: { x: 0, y: 0, z: .1 }, dimensions: { lengthM: 1, widthM: 1, heightM: .1 } },
    axles: { front: { positionX: .3, positionZ: .1, trackWidth: .5, wheelDiameter: .2, maxSteeringRad: .4 }, rear: { positionX: -.3, positionZ: .1, trackWidth: .5, wheelDiameter: .2, maxSteeringRad: 0 } },
    performance: { maxSpeedMps: 10, maxAccelerationMps2: 2, maxDecelerationMps2: 3 }, sources: { coordinates: source, boundingBox: source, axles: source, performance: source } }
  return validateAssetDocument(vehicle)
}
function json(data: unknown, status = 200, extra = {}) { return new Response(JSON.stringify({ contract, code: status === 200 ? 0 : status, data, ...extra }), { status, headers: { 'content-type': 'application/json' } }) }
function file(bytes = raw, etag = digest, type = 'model/gltf-binary') { return new Response(bytes, { status: 200, headers: { 'content-type': type, etag: `"${etag}"` } }) }
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(r => { resolve = r }); return { promise, resolve } }
function vehicleCatalog() {
  return { source: 'offline-contract-fixture，不代表真实车型参数',
    performance: { maxSpeedMps: 40, maxAccelerationMps2: 3, maxDecelerationMps2: 7 },
    frontAxle: { maxSteering: Math.PI / 2, wheelDiameter: .6, trackWidth: 1.6, positionX: 1.3, positionZ: -.2 },
    rearAxle: { maxSteering: 0, wheelDiameter: .6, trackWidth: 1.6, positionX: -1.3, positionZ: 0 } }
}
function vehicleDoc() {
  const vehicle = doc(); vehicle.kind = 'vehicle'; vehicle.blueprintId = 'vehicle.catalog.fixture'
  vehicle.physics = ['wheelWidthM', 'corneringStiffness', 'springRate', 'suspensionDampingRatio'].map(key =>
    ({ key, value: null, unit: 'fixture', source: 'fixture', effect: 'unavailable', reason: '未接入' }))
  return vehicle
}

describe('可选 OpenSCENARIO 车辆目录', () => {
  it('旧资产不新增目录字段或字节，已有标准化文档往返保持原摘要', () => {
    const before = validateAssetDocument(doc()), encoded = JSON.stringify(before)
    expect(Object.prototype.hasOwnProperty.call(before, 'openScenario')).toBe(false)
    const row = normalizeAsset({ ...before, available: true, status: 'active', versionNumbers: [1] })
    const after = JSON.stringify(assetDocument(row))
    expect(after).toBe(encoded)
    expect(createHash('sha256').update(after).digest('hex')).toBe(createHash('sha256').update(encoded).digest('hex'))
  })
  it('只保留明确填写的来源、性能和两轴，标准化回执再取文档不丢失也不共享输入对象', () => {
    const input = { ...vehicleDoc(), openScenario: vehicleCatalog() }, normalized = validateAssetDocument(input)
    const row = normalizeAsset({ config: normalized, available: true, status: 'active', versionNumbers: [1] })
    expect(assetDocument(row).openScenario).toEqual(input.openScenario)
    input.openScenario.frontAxle.positionX = 999
    expect(normalized.openScenario?.frontAxle.positionX).toBe(1.3)
    expect(row.openScenario?.frontAxle.positionX).toBe(1.3)
  })
  it.each(['pedestrian', 'cyclist', 'traffic-light', 'obstacle'])('非车辆%s不能携带车辆目录', kind => {
    expect(() => validateAssetDocument({ ...doc(), kind, openScenario: vehicleCatalog() })).toThrow('只有车辆')
  })
  it.each([
    ['performance', 'maxSpeedMps', 0], ['performance', 'maxAccelerationMps2', -1],
    ['performance', 'maxDecelerationMps2', Infinity], ['performance', 'maxSpeedMps', '40'],
    ['performance', 'maxSpeedMps', true], ['performance', 'maxAccelerationMps2', NaN],
    ['frontAxle', 'maxSteering', -.01], ['rearAxle', 'maxSteering', Math.PI / 2 + .001],
    ['frontAxle', 'wheelDiameter', 0], ['rearAxle', 'trackWidth', -1],
    ['frontAxle', 'positionX', Infinity], ['rearAxle', 'positionZ', NaN],
    ['frontAxle', 'positionZ', '0'], ['rearAxle', 'wheelDiameter', true],
  ])('拒绝%s.%s无效数值', (section, key, value) => {
    const input = { ...vehicleDoc(), openScenario: vehicleCatalog() }
    ;(input.openScenario as any)[section as string][key as string] = value
    expect(() => validateAssetDocument(input)).toThrow(`OpenSCENARIO ${section}.${key}`)
  })
  it.each(['source', 'performance', 'frontAxle', 'rearAxle'])('缺少%s整单拒绝', key => {
    const input = { ...vehicleDoc(), openScenario: vehicleCatalog() }
    delete (input.openScenario as any)[key]
    expect(() => validateAssetDocument(input)).toThrow('OpenSCENARIO')
  })
  it.each(['root', 'performance', 'frontAxle', 'rearAxle'])('目录%s未知字段拒绝', key => {
    const input = { ...vehicleDoc(), openScenario: vehicleCatalog() }
    const target = key === 'root' ? input.openScenario : (input.openScenario as any)[key]
    target.unrecognized = 1
    expect(() => validateAssetDocument(input)).toThrow('不支持的字段')
  })
  it('来源为空或过长时拒绝，不补参数来源或默认值', () => {
    for (const source of [' \t ', 'x'.repeat(257)]) {
      expect(() => validateAssetDocument({ ...vehicleDoc(), openScenario: { ...vehicleCatalog(), source } })).toThrow('来源')
    }
    const legacy = validateAssetDocument(vehicleDoc())
    expect(legacy.openScenario).toBeUndefined()
  })
})

describe('资产文档与可信回执', () => {
  it('标准车辆定义随上传登记精确读回，写后定义变化不能被当作保存成功', async () => {
    const vehicle = standardVehicle()
    const publicRow = () => ({ ...vehicle, available: true, status: 'active', versionNumbers: [1] })
    const transport = vi.fn().mockResolvedValueOnce(json({ sha256: digest, bytes: raw.length, storageVerified: true })).mockResolvedValueOnce(file())
      .mockResolvedValueOnce(json({ storageVerified: true })).mockResolvedValueOnce(json(publicRow())).mockResolvedValueOnce(file())
    vi.stubGlobal('fetch', transport)
    const saved = await saveAssetDocument(vehicle, new File([raw], 'fixture.glb'), undefined, new AbortController().signal)
    expect(saved.standardDefinition).toEqual(vehicle.standardDefinition)
    expect(JSON.parse(transport.mock.calls[2][1].body).asset.standardDefinition).toEqual(vehicle.standardDefinition)
    const changed = JSON.parse(JSON.stringify(publicRow())); changed.standardDefinition.performance.maxSpeedMps = 11
    const corrupt = vi.fn().mockResolvedValueOnce(json({ sha256: digest, bytes: raw.length, storageVerified: true })).mockResolvedValueOnce(file())
      .mockResolvedValueOnce(json({ storageVerified: true })).mockResolvedValueOnce(json(changed))
    vi.stubGlobal('fetch', corrupt)
    await expect(saveAssetDocument(vehicle, new File([raw], 'fixture.glb'), undefined, new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(corrupt).toHaveBeenCalledTimes(4)
  })
  it('完整标准车辆定义随资产独立版本保持，旧记录缺省不新增，非车辆禁止绑定', () => {
    const vehicle = doc(); vehicle.kind = 'vehicle'; vehicle.blueprintId = 'vehicle.tesla.model3'
    vehicle.physics = ['wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio'].map(key => ({ key, value: null, unit: 'fixture', source: 'fixture', effect: 'unavailable', reason: '未接入' }))
    expect(Object.prototype.hasOwnProperty.call(validateAssetDocument(vehicle), 'standardDefinition')).toBe(false)
    const source = { kind: 'design', reference: '离线夹具，非实车参数' }
    vehicle.standardDefinition = { schemaVersion: 'aw-hil.standard-vehicle-definition/1', modelSha256: digest, vehicleCategory: 'car',
      referenceFrame: { unit: 'm', handedness: 'right', forward: '+X', left: '+Y', up: '+Z', origin: '夹具原点' },
      modelToVehicle: { translationM: { x: 0, y: 0, z: 0 }, rotationDeg: { x: 0, y: 0, z: 0 }, rotationOrder: 'XYZ' },
      boundingBox: { center: { x: 0, y: 0, z: .1 }, dimensions: { lengthM: 1, widthM: 1, heightM: .1 } },
      axles: { front: { positionX: .3, positionZ: .1, trackWidth: .5, wheelDiameter: .2, maxSteeringRad: .4 }, rear: { positionX: -.3, positionZ: .1, trackWidth: .5, wheelDiameter: .2, maxSteeringRad: 0 } },
      performance: { maxSpeedMps: 10, maxAccelerationMps2: 2, maxDecelerationMps2: 3 }, sources: { coordinates: source, boundingBox: source, axles: source, performance: source } }
    const validated = validateAssetDocument(vehicle)
    const normalized = normalizeAsset({ ...validated, status: 'active', available: true, versionNumbers: [1] })
    expect(assetDocument(normalized).standardDefinition).toEqual(validated.standardDefinition)
    const obstacle = doc(); obstacle.standardDefinition = vehicle.standardDefinition
    expect(() => validateAssetDocument(obstacle)).toThrow('只有车辆')
    vehicle.standardDefinition.modelSha256 = 'c'.repeat(64)
    expect(() => validateAssetDocument(vehicle)).toThrow('原件摘要')
  })
  it('车辆精确动力学引用可保存，旧文档不增加字段，非车辆及非法引用拒绝', () => {
    const old = validateAssetDocument(doc())
    expect(Object.prototype.hasOwnProperty.call(old, 'dynamicsProfile')).toBe(false)
    const vehicle = doc(); vehicle.kind = 'vehicle'; vehicle.blueprintId = 'vehicle.tesla.model3'
    vehicle.physics = ['wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio'].map(key => ({ key, value: null, unit: 'fixture', source: 'fixture', effect: 'unavailable', reason: '未接入' }))
    vehicle.dynamicsProfile = { resourceId: 'vehicle-profile', resourceVersion: 3, resourceType: 'vehicle' }
    expect(validateAssetDocument(vehicle).dynamicsProfile).toEqual(vehicle.dynamicsProfile)
    const obstacle = doc(); obstacle.dynamicsProfile = vehicle.dynamicsProfile
    expect(() => validateAssetDocument(obstacle)).toThrow('只有车辆')
    vehicle.dynamicsProfile.resourceVersion = 0
    expect(() => validateAssetDocument(vehicle)).toThrow('精确')
  })
  it('拒绝缺许可、伪造物理可写、字符串尺寸和未知字段，不补猜测数值', () => {
    const a = doc(); a.license.reference = ''; expect(() => validateAssetDocument(a)).toThrow('许可')
    const b = doc(); b.dimensions.lengthM = '1'; expect(() => validateAssetDocument(b)).toThrow('长宽高')
    const c = doc(); c.unrecognized = true; expect(() => validateAssetDocument(c)).toThrow('不支持')
    const d = doc(); d.kind = 'vehicle'; expect(() => validateAssetDocument(d)).toThrow('四项')
    d.physics = [{ key: 'wheelWidthM', value: .2, unit: '米', source: 'fixture', effect: 'runtime' }]
    expect(() => validateAssetDocument(d)).toThrow('只读')
  })
  it('原件可用必须显式为真，任意返回网址被忽略，版本文件路径由身份和摘要生成', () => {
    const a = normalizeAsset(record('asset:1', 2, { available: undefined, versionNumbers: [1, 2], previewUrl: 'https://untrusted.invalid/model.glb' }))
    expect(a.available).toBe(false)
    expect(a.previewUrl).toBe(`${base}/asset%3A1/versions/2/files/${digest}`)
    expect(assetFilePath(a)).toContain('/versions/2/')
    expect(() => normalizeAsset(record('fixture-asset', 1, { versionNumbers: [] }))).toThrow('版本清单')
    expect(() => normalizeAsset(record('fixture-asset', 1, { versionNumbers: [1, 3] }))).toThrow('连续')
    expect(normalizeAsset(record('fixture-asset', 1, { status: 'retired' })).available).toBe(false)
  })
  it('契约错误与缺身份明确失败，未把空响应当空资产库', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: { assets: [] } }))))
    await expect(assetRequest('', new AbortController().signal)).rejects.toThrow('契约版本')
    vi.stubGlobal('fetch', vi.fn(async () => json(null, 401, { outcomeUnknown: false })))
    await expect(assetRequest('', new AbortController().signal)).rejects.toThrow('身份')
  })
  it('选择版本时拒绝错误资产或错误版本回执', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(record('other', 1))))
    await expect(getAssetVersion('fixture-asset', 1, new AbortController().signal)).rejects.toThrow('错误的资产或版本')
  })
})

describe('制作候选包随资产版本持久化', () => {
  // This fixture isolates transport ordering; ZIP structural admission is tested separately.
  const bytes = new TextEncoder().encode('opaque-bundle-transport-test-fixture'), bundleSha = createHash('sha256').update(bytes).digest('hex')
  const bundle = { bytes, sha256: bundleSha, previewSha256: digest, fbxSha256: '1'.repeat(64), manifestSha256: '2'.repeat(64), profileSha256: '3'.repeat(64), sourceSha256: '4'.repeat(64) }
  const metadata = (version = 1) => ({ ...bundle, bytes: bytes.length, url: `${base}/fixture-asset/versions/${version}/bundles/${bundleSha}`, available: true, availabilityError: null })
  function packet(content = bytes) { return new Response(content, { headers: { 'content-type': 'application/zip', etag: `"${bundleSha}"`, 'x-asset-sha256': bundleSha } }) }
  it('GLB和完整ZIP各自上传并读回，版本绑定后再次核元数据与完整包', async () => {
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit): Promise<Response> => json(null))
      .mockResolvedValueOnce(json({ sha256: digest, bytes: raw.length, storageVerified: true })).mockResolvedValueOnce(file())
      .mockResolvedValueOnce(json({ sha256: bundleSha, bytes: bytes.length, storageVerified: true })).mockResolvedValueOnce(packet())
      .mockResolvedValueOnce(json({ storageVerified: true })).mockResolvedValueOnce(json(record('fixture-asset', 1, { productionBundle: metadata() })))
      .mockResolvedValueOnce(file()).mockResolvedValueOnce(packet())
    vi.stubGlobal('fetch', transport)
    const result = await saveAssetDocument(doc(), new File([raw], 'fixture.glb'), undefined, new AbortController().signal, bundle)
    expect(result.productionBundle?.sha256).toBe(bundleSha)
    expect(transport.mock.calls.map(([url, init]) => `${init?.method ?? 'GET'} ${url}`)).toEqual([
      `POST ${base}/files`, `GET ${base}/files/${digest}`, `POST ${base}/bundles`, `GET ${base}/bundles/${bundleSha}`, `POST ${base}`,
      `GET ${base}/fixture-asset?version=1`, `GET ${base}/fixture-asset/versions/1/files/${digest}`, `GET ${base}/fixture-asset/versions/1/bundles/${bundleSha}`,
    ])
    expect(JSON.parse(transport.mock.calls[4][1]!.body as string).bundleSha256).toBe(bundleSha)
  })
  it('ZIP读回不一致时不登记资产，也不自动重发', async () => {
    const transport = vi.fn().mockResolvedValueOnce(json({ sha256: digest, bytes: raw.length, storageVerified: true })).mockResolvedValueOnce(file())
      .mockResolvedValueOnce(json({ sha256: bundleSha, bytes: bytes.length, storageVerified: true })).mockResolvedValueOnce(packet(new Uint8Array([1, 2, 3])))
    vi.stubGlobal('fetch', transport)
    await expect(saveAssetDocument(doc(), new File([raw], 'fixture.glb'), undefined, new AbortController().signal, bundle)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(transport).toHaveBeenCalledTimes(4)
  })
  it('登记后缺失候选包绑定不得报成功', async () => {
    const transport = vi.fn().mockResolvedValueOnce(json({ sha256: digest, bytes: raw.length, storageVerified: true })).mockResolvedValueOnce(file())
      .mockResolvedValueOnce(json({ sha256: bundleSha, bytes: bytes.length, storageVerified: true })).mockResolvedValueOnce(packet())
      .mockResolvedValueOnce(json({ storageVerified: true })).mockResolvedValueOnce(json(record())).mockResolvedValueOnce(file())
    vi.stubGlobal('fetch', transport)
    await expect(saveAssetDocument(doc(), new File([raw], 'fixture.glb'), undefined, new AbortController().signal, bundle)).rejects.toMatchObject({ outcomeUnknown: true })
  })
  it('包地址、原件绑定或可用状态不符时拒绝读取', async () => {
    expect(() => normalizeAsset(record('fixture-asset', 1, { productionBundle: { ...metadata(), url: 'https://untrusted.invalid/bundle.zip' } }))).toThrow('包地址')
    expect(() => normalizeAsset(record('fixture-asset', 1, { productionBundle: { ...metadata(), previewSha256: '9'.repeat(64) } }))).toThrow('元数据')
    const retired = normalizeAsset(record('fixture-asset', 1, { productionBundle: { ...metadata(), available: false, availabilityError: '候选包缺失' } }))
    await expect(loadProductionBundle(retired, new AbortController().signal)).rejects.toThrow('缺失')
  })
  it.each(['hash', 'etag', 'header', 'type', 'size', 'truncated', 'missing'])('制作包%s错误阻止下载并明确失败', async mode => {
    const asset = normalizeAsset(record('fixture-asset', 1, { productionBundle: metadata() }))
    vi.stubGlobal('fetch', vi.fn(async () => mode === 'missing' ? new Response('', { status: 410 }) : new Response(mode === 'hash' ? new Uint8Array([0]) : bytes, { headers: {
      'content-type': mode === 'type' ? 'text/html' : 'application/zip', etag: `"${mode === 'etag' ? '0'.repeat(64) : bundleSha}"`, 'x-asset-sha256': mode === 'header' ? '0'.repeat(64) : bundleSha,
      ...(mode === 'size' ? { 'content-length': String(256 * 1024 * 1024 + 1) } : {}),
      ...(mode === 'truncated' ? { 'content-length': String(bytes.length + 1) } : {}),
    } })))
    await expect(loadProductionBundle(asset, new AbortController().signal)).rejects.toBeInstanceOf(AssetFailure)
    expect(fetch).toHaveBeenCalledOnce()
  })
  it('候选原件切换或卸载时，迟到解析的模型也被释放', async () => {
    const parsed = deferred<object>(), release = vi.fn(), onModel = vi.fn()
    const loader = createAssetPreviewLoader({ parse: async () => parsed.promise, release, onModel, onStatus: vi.fn() })
    const pending = loader.selectBytes(raw); await Promise.resolve(); loader.close(); const model = {}; parsed.resolve(model); await pending
    expect(release).toHaveBeenCalledWith(model); expect(onModel).not.toHaveBeenCalledWith(model)
  })
})

describe('资产文件实际字节门禁', () => {
  it('支持官方纹理变换，用实际生效UV覆盖基础通道而不改原图或UV', () => {
    expect(inspectGlb(textured()).extensionsRequired).toEqual(['KHR_texture_transform'])
  })
  it.each(['unknown-required', 'undeclared', 'duplicate', 'offset', 'rotation', 'channel', 'unknown-field', 'placement'])('纹理扩展%s无效时拒绝，未知可选扩展沿用原行为', mode => {
    expect(() => inspectGlb(textured(document => {
      const t = document.materials[0].pbrMetallicRoughness.baseColorTexture.extensions.KHR_texture_transform
      if (mode === 'unknown-required') document.extensionsRequired.push('UNSUPPORTED_decoder')
      if (mode === 'undeclared') document.extensionsUsed = []
      if (mode === 'duplicate') document.extensionsRequired.push('KHR_texture_transform')
      if (mode === 'offset') t.offset = [true, 0]
      if (mode === 'rotation') t.rotation = '0'
      if (mode === 'channel') t.texCoord = -1
      if (mode === 'unknown-field') t.invented = true
      if (mode === 'placement') document.extensions = { KHR_texture_transform: {} }
    }))).toThrow('GLB')
    expect(inspectGlb(glb({ extensionsUsed: ['UNSUPPORTED_optional'] })).asset.version).toBe('2.0')
  })
  it.each(['missing', 'type', 'count', 'normalized', 'stride', 'bounds', 'nonfinite'])('实际UV%s错误被拒绝，不因其他网格有UV而接受', mode => {
    expect(() => inspectGlb(textured((document, binary) => {
      if (mode === 'missing') delete document.meshes[0].primitives[0].attributes.TEXCOORD_1
      if (mode === 'type') document.accessors[1].type = 'VEC3'
      if (mode === 'count') document.accessors[1].count = 2
      if (mode === 'normalized') document.accessors[1].normalized = true
      if (mode === 'stride') document.bufferViews[1].byteStride = 0
      if (mode === 'bounds') document.accessors[1].byteOffset = 20
      if (mode === 'nonfinite') new DataView(binary.buffer).setFloat32(36, NaN, true)
    }))).toThrow('GLB')
  })
  it('普通纹理与材质变体同样按每个primitive的生效UV验证', () => {
    expect(() => inspectGlb(textured(document => { delete document.materials[0].pbrMetallicRoughness.baseColorTexture.extensions }))).toThrow('实际生效纹理坐标')
    expect(() => inspectGlb(textured(document => {
      const alternate = structuredClone(document.materials[0]); alternate.pbrMetallicRoughness.baseColorTexture.extensions.KHR_texture_transform.texCoord = 2; document.materials.push(alternate)
      document.meshes[0].primitives[0].extensions = { KHR_materials_variants: { mappings: [{ material: 1, variants: [0] }] } }
    }))).toThrow('实际生效纹理坐标')
  })
  it('验证真实 GLB 分块、字节摘要，自包含模型不经过文本转换', async () => {
    const result = await readAssetFile(new File([raw], 'fixture.glb'))
    expect(result.bytes).toEqual(raw); expect(result.sha256).toBe(digest); expect(await byteSha256(raw)).toBe(digest)
    expect(inspectGlb(raw).meshes).toHaveLength(1)
  })
  it('外链、分块越界、缓冲越界和错误长度原件均被拒绝', () => {
    expect(() => inspectGlb(glb({ images: [{ uri: 'https://external.invalid/image.png' }] }))).toThrow('外部')
    expect(() => inspectGlb(glb({ extensions: { future: { uri: '../hidden.bin' } } }))).toThrow('外部')
    const broken = raw.slice(); new DataView(broken.buffer).setUint32(12, 0xfffffffc, true)
    expect(() => inspectGlb(broken)).toThrow('分块长度')
    expect(() => inspectGlb(glb({ bufferViews: [{ buffer: 0, byteLength: 99999 }] }))).toThrow('越界')
    expect(() => inspectGlb(raw.slice(0, -1))).toThrow('长度')
  })
  it.each(['hash', 'etag', 'type', 'size', 'missing'])('原件 %s 错误不交给模型解析器', async mode => {
    const a = normalizeAsset(record())
    vi.stubGlobal('fetch', vi.fn(async () => mode === 'missing' ? new Response('', { status: 410 })
      : mode === 'size' ? new Response('x', { headers: { 'content-type': 'model/gltf-binary', etag: `"${digest}"`, 'content-length': String(128 * 1024 * 1024 + 1) } })
      : file(mode === 'hash' ? glb({ generator: 'different-byte-fixture' }) : raw, mode === 'etag' ? '0'.repeat(64) : digest, mode === 'type' ? 'text/html' : 'model/gltf-binary')))
    await expect(loadAssetBytes(a, new AbortController().signal)).rejects.toBeInstanceOf(AssetFailure)
    expect(fetch).toHaveBeenCalledOnce()
  })
  it('只从本地绑定版本路径取原件，使用可取消且有时限的传输', async () => {
    const a = normalizeAsset(record('item', 3)); a.previewUrl = 'https://untrusted.invalid/model.glb'
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => file()); vi.stubGlobal('fetch', transport)
    expect(await loadAssetBytes(a, new AbortController().signal)).toEqual(raw)
    expect(transport.mock.calls[0][0]).toBe(`${base}/item/versions/3/files/${digest}`)
    expect(transport.mock.calls[0][1]).toEqual(expect.objectContaining({ credentials: 'same-origin', redirect: 'error', signal: expect.any(AbortSignal) }))
  })
})

describe('列表与模型选择生命周期', () => {
  it('旧查询迟到不能覆盖新分类，卸载后不回填资料', async () => {
    const first = deferred<Response>(), second = deferred<Response>(), third = deferred<Response>()
    vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise).mockReturnValueOnce(third.promise))
    const scope = effectScope(); scopes.push(scope); const state = scope.run(() => useActorAssets())!
    const old = state.load('vehicle'), next = state.load('obstacle')
    second.resolve(json({ assets: [record('new')], total: 1 })); await next
    first.resolve(json({ assets: [record('old')], total: 1 })); await old
    expect(state.assets.value.map(a => a.assetId)).toEqual(['new'])
    const pending = state.load(); scope.stop(); third.resolve(json({ assets: [record('after-close')], total: 1 })); await pending
    expect(state.assets.value).toEqual([])
  })
  it('模型解析迟到后释放，不插入新版本视口；关闭取消在途读取', async () => {
    const parsed = deferred<string>(), released: string[] = [], attached: (string | null)[] = [], signals: AbortSignal[] = []
    let count = 0
    const loader = createAssetPreviewLoader({ read: async (_a, signal) => { signals.push(signal); return raw },
      parse: async () => ++count === 1 ? parsed.promise : 'new-model', release: m => released.push(m), onModel: m => attached.push(m), onStatus: () => {} })
    const old = loader.select(normalizeAsset(record('old'))); await vi.waitFor(() => expect(count).toBe(1))
    await loader.select(normalizeAsset(record('new')))
    parsed.resolve('old-model'); await old
    expect(released).toContain('old-model'); expect(attached).not.toContain('old-model'); expect(attached).toContain('new-model')
    loader.close(); expect(released).toContain('new-model'); expect(signals.every(s => s.aborted)).toBe(true)
  })
  it('共用材质、几何、纹理和图像只释放一次', () => {
    const root = new THREE.Group(), geometry = new THREE.BoxGeometry(), material = new THREE.MeshStandardMaterial(), image = { close: vi.fn() }
    const texture = new THREE.Texture(); texture.source.data = image; material.map = texture
    root.add(new THREE.Mesh(geometry, material), new THREE.Mesh(geometry, material))
    const g = vi.spyOn(geometry, 'dispose'), m = vi.spyOn(material, 'dispose'), t = vi.spyOn(texture, 'dispose')
    disposeAssetModel(root); expect(g).toHaveBeenCalledOnce(); expect(m).toHaveBeenCalledOnce(); expect(t).toHaveBeenCalledOnce(); expect(image.close).toHaveBeenCalledOnce()
  })
})

describe('登记、独立读回与引用删除保护', () => {
  it('依次上传原字节、读回原件、登记文档、精确版本及原件复读', async () => {
    const methods: string[] = [], paths: string[] = [], a = validateAssetDocument(doc())
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      methods.push(init?.method || 'GET'); paths.push(String(url))
      if (init?.method === 'POST' && String(url).endsWith('/files')) { expect(new Uint8Array(init.body)).toEqual(raw); expect(init.headers['X-Asset-Sha256']).toBe(digest); return json({ storageVerified: true, sha256: digest, bytes: raw.length }) }
      if (String(url).endsWith(`/files/${digest}`)) return file()
      if (init?.method === 'POST') { expect(JSON.parse(init.body).asset).toEqual(a); return json({ storageVerified: true }) }
      return json(record())
    }))
    const back = await saveAssetDocument(a, new File([raw], 'fixture.glb'), undefined, new AbortController().signal)
    expect(assetDocument(back)).toEqual(a); expect(methods).toEqual(['POST', 'GET', 'POST', 'GET', 'GET'])
    expect(paths[3]).toBe(`${base}/fixture-asset?version=1`); expect(paths[4]).toContain('/versions/1/files/')
  })
  it('元数据写后断连只报结果未知，不自动重发', async () => {
    let posts = 0
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      if (String(url).includes('/files/')) return file()
      if (String(url).endsWith('/files')) return json({ storageVerified: true, sha256: digest, bytes: raw.length })
      if (init?.method === 'POST') { posts++; throw new TypeError('offline') }
      throw new Error('unexpected fixture request')
    }))
    await expect(saveAssetDocument(doc(), new File([raw], 'fixture.glb'), undefined, new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: true })
    expect(posts).toBe(1)
  })
  it('新版本复用原件须核对上一版，更新携带 expectedVersion', async () => {
    let changed = false
    vi.stubGlobal('fetch', vi.fn(async (url, init) => {
      if (String(url).includes('/files/')) return file()
      if (init?.method === 'PUT') { expect(JSON.parse(init.body).expectedVersion).toBe(1); changed = true; return json({ storageVerified: true }) }
      return json(record('fixture-asset', changed ? 2 : 1, { versionNumbers: changed ? [1, 2] : [1] }))
    }))
    expect((await saveAssetDocument(doc('fixture-asset', 2), null, 1, new AbortController().signal)).version).toBe(2)
  })
  it('引用保护拒绝删除，不覆盖或清除当前版本', async () => {
    const transport = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => json(null, 409, { message: '资产仍被历史场景引用，禁止删除', outcomeUnknown: false })); vi.stubGlobal('fetch', transport)
    await expect(retireAsset(normalizeAsset(record()), new AbortController().signal)).rejects.toMatchObject({ outcomeUnknown: false, status: 409 })
    expect(transport).toHaveBeenCalledOnce(); expect(transport.mock.calls[0][0]).toContain('expectedVersion=1')
  })
})
