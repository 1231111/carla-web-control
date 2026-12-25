import { describe, expect, it } from 'vitest'
import { cloneSceneValue, normalizeActor, normalizeBehaviorAction, normalizeBehaviorTrigger, normalizeEnvironment, normalizeSceneDocument, sameSceneValue,
  type SceneDocument, type SceneBehavior } from './sceneDocument'

function document(): SceneDocument {
  return { schemaVersion: 'aw-hil.scene-document/1', name: '完整制作文档', description: '',
    coordinateSystem: { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' },
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', fileSha256: 'a'.repeat(64), sourceFileId: 'a'.repeat(64), roadMu: .45,
      segments: [{ roadId: '1', startM: 10, endM: 20, roadMu: .3 }],
      parameters: { template: 'straight', lengthM: 100, lanesPerDirection: 2, laneWidthM: 3.5, shoulderWidthM: 1,
        sidewalkWidthM: 2, marking: 'broken', signals: [{ x: 1, y: 2, z: 3, yawDeg: 45 }] } },
    actors: [{ id: 'ego', name: '主车', role: 'ego', kind: 'vehicle', assetId: 'car', assetVersion: 3, blueprintId: 'vehicle.verified',
      pose: { x: 1.25, y: 2, z: .5, yawDeg: 90 }, speedMps: 5, route: [{ x: 1, y: 2, z: 3 }, { x: 20, y: 40, z: 5 }],
      behaviors: [{ action: 'cut-in', targetId: 'other', speedMps: 4, trigger: { type: 'distance', targetId: 'other', comparison: 'at-most', value: 4 } }] },
      { id: 'other', name: '其他车辆', role: 'traffic', kind: 'vehicle', assetId: 'car', assetVersion: 3, blueprintId: 'vehicle.verified',
        pose: { x: 20, y: 40, z: 5, yawDeg: -90 }, speedMps: 2, route: [], behaviors: [] }],
    environment: { weather: 'snow', timeOfDay: 'morning', clockTime: '07:30', rain: .1, snow: .8, fog: .4, roadState: 'snow-covered', lighting: 'dusk' },
    durationS: 400, provenance: { source: 'reviewed-file', sourceSha256: 'b'.repeat(64), tool: '编辑器', toolVersion: '1.0' } }
}

function environmentCatalog() {
  return { source: 'offline-contract-fixture，不代表实测气象', dateTime: '2024-02-29T07:30:05.125',
    cloudState: 'overcast' as const, sun: { azimuthRad: 0, elevationRad: -.2, intensity: 0 }, fogVisualRangeM: 500, roadFrictionScaleFactor: .7 }
}

it('keeps road markings static and exactly typed through scene normalization', () => {
  const source = document()
  const marking = { id: 'crosswalk', name: '已登记斑马线', role: 'static' as const, kind: 'road-marking' as const,
    assetId: 'fixture-crosswalk', assetVersion: 2, pose: { x: 8, y: 5, z: .02, yawDeg: 90 },
    speedMps: 0, route: [], behaviors: [] }
  source.actors.push(marking)
  expect(normalizeSceneDocument(source).actors.at(-1)).toEqual(marking)
  for (const patch of [{ role: 'traffic' }, { role: 'ego' }, { speedMps: 1 }, { route: [{ x: 0, y: 0 }, { x: 1, y: 1 }] }]) {
    expect(() => normalizeActor({ ...marking, ...patch }, 'actors.crosswalk')).toThrow()
  }
})

function nativeWeather() {
  return { source: '显式协议夹具，非实测天气', targetCarlaVersion: '1.0' as const, parameters: {
    precipitation: 40, fog_density: 20, sun_altitude_angle: 15, sun_azimuth_angle: 180,
    wetness: 50, cloudiness: 75, wind_intensity: 25 } as Record<string, number> }
}

describe('CARLA 原生天气目录', () => {
  it('可选目录按原值无损往返并深拷贝，旧文档保持没有新字段', () => {
    const old = document(), normalizedOld = normalizeSceneDocument(old)
    expect(normalizedOld).toEqual(old)
    expect(Object.prototype.hasOwnProperty.call(normalizedOld.environment, 'nativeWeather')).toBe(false)
    const complete = document()
    complete.environment = { weather: 'rain', rain: .4, fog: .2, roadState: 'wet', nativeWeather: nativeWeather() }
    const normalized = normalizeSceneDocument(complete)
    expect(normalized).toEqual(complete)
    complete.environment.nativeWeather!.parameters.precipitation = 99
    expect(normalized.environment.nativeWeather?.parameters.precipitation).toBe(40)
  })
  it('不从天气名、OSC日期或lux推算原生字段，两目录保留原来的显式值', () => {
    const native = nativeWeather()
    const normalized = normalizeEnvironment({ weather: 'rain', clockTime: '07:30', openScenario: environmentCatalog(), nativeWeather: native })
    expect(normalized.nativeWeather).toEqual(native)
    expect(normalized.openScenario).toEqual(environmentCatalog())
    expect(normalizeEnvironment({ weather: 'clear' })).toEqual({ weather: 'clear' })
  })
  it.each(['1.0', '0.9.16'])('保留已声明目标版本%s及所有可选原生字段', targetCarlaVersion => {
    const native = nativeWeather()
    Object.assign(native.parameters, { precipitation_deposits: 20, fog_distance: 500, fog_falloff: 1,
      scattering_intensity: 1, mie_scattering_scale: .03, rayleigh_scattering_scale: .03, dust_storm: 0 })
    expect(normalizeEnvironment({ weather: 'rain', nativeWeather: { ...native, targetCarlaVersion } }).nativeWeather)
      .toEqual({ ...native, targetCarlaVersion })
  })
  it.each(['precipitation', 'fog_density', 'sun_altitude_angle', 'sun_azimuth_angle', 'wetness', 'cloudiness', 'wind_intensity'])('缺少%s明确拒绝而不补原生默认值', field => {
    const native = nativeWeather(); delete native.parameters[field]
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: native })).toThrow(`parameters.${field}`)
  })
  it.each([
    ['precipitation', -.001], ['precipitation', 100.001], ['fog_density', NaN], ['wetness', Infinity],
    ['cloudiness', true], ['wind_intensity', '25'], ['sun_altitude_angle', -90.001], ['sun_altitude_angle', 90.001],
    ['sun_azimuth_angle', -.001], ['sun_azimuth_angle', 360.001], ['precipitation_deposits', 100.001],
    ['fog_distance', -1], ['fog_falloff', 1_000_001], ['scattering_intensity', Infinity],
    ['mie_scattering_scale', -1], ['rayleigh_scattering_scale', '1'], ['dust_storm', 100.001],
  ])('拒绝原生%s的非有限、非数值或越界值', (field, value) => {
    const native = nativeWeather(); Object.assign(native.parameters, { [field as string]: value })
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: native })).toThrow(`parameters.${field}`)
  })
  it.each([
    ['sun_altitude_angle', -90], ['sun_altitude_angle', 90], ['sun_azimuth_angle', 360],
    ['precipitation', 0], ['precipitation', 100], ['fog_distance', 0], ['fog_distance', 1_000_000],
  ])('原生字段%s保留已声明的数值边界', (field, value) => {
    const native = nativeWeather(); native.parameters[field as string] = value as number
    expect(normalizeEnvironment({ weather: 'rain', nativeWeather: native }).nativeWeather?.parameters[field as string]).toBe(value)
  })
  it.each(['source', 'targetCarlaVersion', 'parameters'])('原生目录缺少%s不能通过', field => {
    const native = nativeWeather(); delete (native as any)[field]
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: native })).toThrow('environment.nativeWeather')
  })
  it('未知字段、空来源、未知目标版本和非对象参数均拒绝', () => {
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: { ...nativeWeather(), injected: 1 } })).toThrow('不支持')
    const native = nativeWeather(); native.parameters.injected = 1
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: native })).toThrow('不支持')
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: { ...nativeWeather(), source: ' \t ' } })).toThrow('source')
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: { ...nativeWeather(), targetCarlaVersion: '0.9.15' } })).toThrow('targetCarlaVersion')
    expect(() => normalizeEnvironment({ weather: 'rain', nativeWeather: { ...nativeWeather(), parameters: [] } })).toThrow('parameters')
  })
})

describe('OpenSCENARIO 环境证据目录', () => {
  it('缺目录的历史场景不新增日期、太阳或雾能见度字段，含目录时文档无损往返', () => {
    const old = document()
    expect(normalizeSceneDocument(old)).toEqual(old)
    expect(Object.prototype.hasOwnProperty.call(normalizeSceneDocument(old).environment, 'openScenario')).toBe(false)
    const complete = document(); complete.environment.openScenario = environmentCatalog()
    const normalized = normalizeSceneDocument(complete)
    expect(normalized).toEqual(complete)
    complete.environment.openScenario.sun.intensity = 999
    expect(normalized.environment.openScenario?.sun.intensity).toBe(0)
  })
  it('显式clockTime必须与dateTime相同，不自动改写来源中的时分', () => {
    expect(() => normalizeEnvironment({ weather: 'clear', clockTime: '07:31', openScenario: environmentCatalog() })).toThrow('时分一致')
    expect(normalizeEnvironment({ weather: 'clear', clockTime: '07:30', openScenario: environmentCatalog() }).openScenario?.dateTime).toBe('2024-02-29T07:30:05.125')
  })
  it.each(['2023-02-29T07:30:00', '2024-04-31T07:30:00', '0000-01-01T00:00:00', '2024-02-29T24:00:00',
    '2024-02-29T07:30:00Z', '2024-02-29T07:30:00+08:00', '2024-02-29 07:30:00', '2024-02-29T07:30', 'not-a-date'])('拒绝无效或含时区日期%s', dateTime => {
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), dateTime } })).toThrow('dateTime')
  })
  it.each([
    ['azimuthRad', -.01], ['azimuthRad', Math.PI * 2 + .001], ['elevationRad', -Math.PI / 2 - .001],
    ['elevationRad', Math.PI / 2 + .001], ['intensity', -1], ['intensity', Infinity],
    ['azimuthRad', NaN], ['elevationRad', true], ['intensity', '0'],
  ])('拒绝太阳%s无效数值', (key, value) => {
    const catalog = environmentCatalog(); (catalog.sun as any)[key as string] = value
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: catalog })).toThrow(`sun.${key}`)
  })
  it.each([0, -1, Infinity, NaN, '500', true])('雾能见度须为有限正数%s', fogVisualRangeM => {
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), fogVisualRangeM } })).toThrow('fogVisualRangeM')
  })
  it.each([0, -1, Infinity, NaN, '.7', true])('路面无量纲缩放须为有限正数%s', roadFrictionScaleFactor => {
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), roadFrictionScaleFactor } })).toThrow('roadFrictionScaleFactor')
  })
  it.each(['source', 'cloudState', 'dateTime', 'sun', 'fogVisualRangeM', 'roadFrictionScaleFactor'])('缺少%s不补默认证据', key => {
    const catalog = environmentCatalog(); delete (catalog as any)[key]
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: catalog })).toThrow('environment.openScenario')
  })
  it('来源、根目录和太阳字段均严格校验', () => {
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), source: ' \t ' } })).toThrow('source')
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), unrecognized: 1 } })).toThrow('不支持')
    const catalog = environmentCatalog(); Object.assign(catalog.sun, { unrecognized: 1 })
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: catalog })).toThrow('不支持')
  })
  it.each(['skyOff', 'free', 'cloudy', 'overcast', 'rainy'])('显式云况%s按原值保留，不从天气名称猜测', cloudState => {
    expect(normalizeEnvironment({ weather: 'snow', openScenario: { ...environmentCatalog(), cloudState } }).openScenario?.cloudState).toBe(cloudState)
  })
  it.each(['clear', 'snow', true, null])('拒绝不支持的云况%s', cloudState => {
    expect(() => normalizeEnvironment({ weather: 'clear', openScenario: { ...environmentCatalog(), cloudState } })).toThrow('cloudState')
  })
})

describe('SceneDocument完整类型与既有契约', () => {
  it('所有环境、道路、来源及契约允许的行为字段无损往返', () => {
    const original = document(); expect(normalizeSceneDocument(original)).toEqual(original)
    const copy = cloneSceneValue(original); copy.actors[0]!.pose.x = 999
    expect(original.actors[0]!.pose.x).toBe(1.25)
    expect(normalizeSceneDocument({ ...original, description: undefined }).description).toBeUndefined()
    expect(normalizeSceneDocument({ ...original, description: '' }).description).toBe('')
  })
  it('只补合同明确默认值，绝不补道路、资产版本或时长', () => {
    const input: Record<string, unknown> = cloneSceneValue(document()) as unknown as Record<string, unknown>
    delete input.coordinateSystem
    const actors = input.actors as Record<string, unknown>[]; delete actors[1]!.route; delete actors[1]!.behaviors
    const normalized = normalizeSceneDocument(input)
    expect(normalized.coordinateSystem.type).toBe('ENU'); expect(normalized.actors[1]!.route).toEqual([])
    for (const key of ['road', 'durationS', 'provenance']) {
      const missing = { ...input }; delete missing[key]
      expect(() => normalizeSceneDocument(missing)).toThrow()
    }
    delete actors[0]!.assetVersion; expect(() => normalizeSceneDocument(input)).toThrow('资产')
  })
  it('内置地图与外部引用保持互斥，μ分段和道路参数严格验证', () => {
    const original = document(); original.road = { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: 'Town03', roadMu: .6, segments: [] }
    expect(normalizeSceneDocument(original).road).toEqual(original.road)
    expect(() => normalizeSceneDocument({ ...original, road: { ...original.road, fileSha256: 'a'.repeat(64) } })).toThrow('内置地图')
    const bad = document(); bad.road.segments.push({ roadId: '1', startM: 12, endM: 15, roadMu: .3 })
    expect(() => normalizeSceneDocument(bad)).toThrow('分段')
  })
  it.each(['NaN', 'boolean', 'extra', 'role', 'one-point', 'static', 'cyclist', 'self', 'follow-kind', 'late-time'])('拒绝非法文档：%s', mode => {
    const d = document()
    if (mode === 'NaN') d.actors[0]!.pose.y = Number.NaN
    if (mode === 'boolean') Object.assign(d.actors[0]!, { assetVersion: true })
    if (mode === 'extra') Object.assign(d.environment, { injected: 1 })
    if (mode === 'role') d.actors[0]!.kind = 'pedestrian'
    if (mode === 'one-point') d.actors[0]!.route.pop()
    if (mode === 'static') Object.assign(d.actors[1]!, { kind: 'traffic-light', role: 'static' })
    if (mode === 'cyclist') Object.assign(d.actors[1]!, { kind: 'cyclist', assetId: 'bike', blueprintId: 'vehicle.bike', speedMps: 11 })
    if (mode === 'self') d.actors[0]!.behaviors[0]!.trigger.targetId = 'ego'
    if (mode === 'follow-kind') { d.actors[0]!.behaviors[0]!.action = 'follow'; Object.assign(d.actors[1]!, { kind: 'pedestrian', assetId: 'person', blueprintId: 'walker.person' }) }
    if (mode === 'late-time') d.actors[0]!.behaviors[0]!.trigger = { type: 'time', value: 401, comparison: 'at-least' }
    expect(() => normalizeSceneDocument(d)).toThrow()
  })
  it('切换触发清除非法参照，动作保留契约允许字段但stop移除非零速度', () => {
    const original: SceneBehavior = { action: 'cut-in', targetId: 'other', speedMps: 4, trigger: { type: 'distance', value: 2, targetId: 'other', comparison: 'at-most' } }
    const changed = normalizeBehaviorTrigger(original, 'time')
    expect(changed.trigger.targetId).toBeUndefined(); expect(original.trigger.targetId).toBe('other')
    expect(normalizeBehaviorAction(original, 'wrong-way')).toEqual({ ...original, action: 'wrong-way' })
    expect(normalizeBehaviorAction(original, 'stop').speedMps).toBeUndefined()
    const follow = normalizeBehaviorAction({ action: 'stop', trigger: { type: 'time', value: 0, comparison: 'at-least' } }, 'follow')
    expect(() => normalizeActor({ ...document().actors[0], behaviors: [follow] })).toThrow('跟车')
  })
  it('车辆动力学引用按精确资源版本往返，旧文档不生成空字段', () => {
    const original = document(); const profile = { resourceId: 'vehicle-profile', resourceVersion: 7, resourceType: 'vehicle' as const }
    original.actors[0]!.dynamicsProfile = profile
    expect(normalizeSceneDocument(original).actors[0]!.dynamicsProfile).toEqual(profile)
    const old = normalizeSceneDocument(document()); expect(Object.prototype.hasOwnProperty.call(old.actors[0]!, 'dynamicsProfile')).toBe(false)
  })
  it('拒绝非车辆或非正整数动力学引用', () => {
    const bad = document(); Object.assign(bad.actors[1]!, { dynamicsProfile: { resourceId: 'profile', resourceVersion: 0, resourceType: 'vehicle' } })
    expect(() => normalizeSceneDocument(bad)).toThrow('动力学档案')
    const wrongKind = document(); Object.assign(wrongKind.actors[1]!, { kind: 'pedestrian', dynamicsProfile: { resourceId: 'profile', resourceVersion: 1, resourceType: 'vehicle' } })
    expect(() => normalizeSceneDocument(wrongKind)).toThrow('动力学档案')
  })
  it('比较忽略键顺序但不忽略数组顺序、缺字段与bool数值差异', () => {
    expect(sameSceneValue({ a: 1, b: 2 }, { b: 2, a: 1 })).toBe(true)
    expect(sameSceneValue({ a: undefined }, {})).toBe(false)
    expect(sameSceneValue([1, 2], [2, 1])).toBe(false)
    expect(sameSceneValue({ a: true }, { a: 1 })).toBe(false)
  })
})
