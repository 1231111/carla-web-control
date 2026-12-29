export const examTypes = ['perception', 'localization', 'planning', 'control', 'end_to_end', 'cloud_control'] as const
export type ExamType = typeof examTypes[number]
export const cloudPolicyVersions = ['aw-hil.cooperative/1', 'aw-hil.shared-conflict-reservation/1'] as const
export const examLabels: Record<ExamType, string> = { perception: '感知', localization: '定位', planning: '决策规划', control: '控制', end_to_end: '端到端', cloud_control: '云控四车' }
export const perceptionCategories = ['vehicle', 'pedestrian', 'bicycle', 'motorcycle', 'bus', 'truck'] as const
export function makePerceptionRegion(min: Record<'x' | 'y' | 'z', number | string>, max: Record<'x' | 'y' | 'z', number | string>, categories: string[]) {
  for (const key of ['x', 'y', 'z'] as const) {
    const low = min[key], high = max[key]
    if (typeof low !== 'number' || typeof high !== 'number' || !Number.isFinite(low) || !Number.isFinite(high) || Math.abs(low) > 1e7 || Math.abs(high) > 1e7 || low >= high) throw new Error('请填写感知评价区域的真实 ENU 米制范围，每个上界须大于下界')
  }
  if (!categories.length || new Set(categories).size !== categories.length || categories.some(value => !perceptionCategories.some(kind => kind === value))) throw new Error('请选择感知评价区域中的目标类别')
  return { coordinate: 'world', min: { ...min }, max: { ...max }, categories: [...categories] }
}
export interface InputDefinition { inputId: string; name: string; type: string; unit: string; coordinate: string; frequencyHz: number; format: string; applicableTypes: string[]; isGroundTruth: boolean }
export interface SelectedInput { inputId: string; frequencyHz: number; required: boolean }
export interface ExamAlgorithm { id: string; type: ExamType; state: string; implementationVersion: string; policyVersion?: string; configurationHash: string; selectedInputs: SelectedInput[]; deadlineMs: number; outputMode: string; configuration: { name: string; type: ExamType; implementationVersion: string; policyVersion?: string; transport: { kind: string }; selectedInputs: SelectedInput[] }; check: { status: string; reason?: string; code?: string; fixtureOnly?: boolean } | null; productionAccepted: false }
export interface ExamObservationFault { kind: 'late' | 'drop' | 'duplicate'; participantId: string; participantIds?: string[]; occurrence?: 'first' | 'all'; delayFrames?: number; conflicting?: boolean }
export interface ExamTask { id: string; name?: string; status?: string; configurationHash?: string; frozen?: { observationFault?: ExamObservationFault; [key: string]: unknown }; [key: string]: unknown }
export interface ExamRun { id?: string; runId?: string; status: string; reason?: string; productionAccepted?: boolean; [key: string]: unknown }
export function checkedSelection(type: ExamType, selected: SelectedInput[], catalog: InputDefinition[]) {
  if (!selected.length) throw new Error('请勾选运行所需输入')
  const seen = new Set<string>()
  for (const row of selected) {
    const meta = catalog.find(item => item.inputId === row.inputId)
    if (!meta || meta.isGroundTruth || !meta.applicableTypes.includes(type)) throw new Error('输入不适用于所选对象，真值只进入评价')
    if (seen.has(row.inputId)) throw new Error('输入重复')
    seen.add(row.inputId)
    if (!Number.isFinite(row.frequencyHz) || row.frequencyHz <= 0 || row.frequencyHz > meta.frequencyHz) throw new Error('输入频率超出目录能力')
  }
  return selected.map(row => ({ ...row }))
}
export function makeRegistration(form: { name: string; type: ExamType; implementationVersion: string; policyVersion?: string; transport: string; command: string; target: string; image: string; caFile: string; certFile: string; keyFile: string; tokenFile: string; deviceId?: string; deviceConfigurationHash?: string; mappingVersion?: string; timeoutMs: number; cpuCores: number; memoryMb: number; outputMode: string }, selected: SelectedInput[], catalog: InputDefinition[]) {
  const inputs = checkedSelection(form.type, selected, catalog)
  if (!form.name.trim() || !form.implementationVersion.trim()) throw new Error('请填写名称和实现版本')
  if (!/^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,159}$/.test(form.implementationVersion.trim())) throw new Error('实现版本须为标识符，政策合同请在云控政策中选择')
  if (form.policyVersion && (form.type !== 'cloud_control' || !cloudPolicyVersions.some(value => value === form.policyVersion))) throw new Error('请选择明确支持的云控政策版本')
  let transport: Record<string, unknown>
  if (form.transport === 'process') {
    let command: unknown
    try { command = JSON.parse(form.command) } catch { throw new Error('进程命令须填写 JSON 参数数组') }
    if (!Array.isArray(command) || !command.length || command.some(item => typeof item !== 'string' || !item)) throw new Error('进程命令须为非空参数数组')
    transport = { kind: 'process', command }
  } else if (form.transport === 'container') transport = { kind: 'container', image: form.image }
  else if (form.transport === 'hil') transport = { kind: 'hil', url: form.target, caFile: form.caFile, certFile: form.certFile, keyFile: form.keyFile, tokenFile: form.tokenFile, deviceId: form.deviceId, deviceConfigurationHash: form.deviceConfigurationHash, mappingVersion: form.mappingVersion }
  else transport = { kind: form.transport, target: form.target, caFile: form.caFile, certFile: form.certFile, keyFile: form.keyFile, tokenFile: form.tokenFile }
  return { name: form.name.trim(), type: form.type, contractVersion: form.type + '/1', implementationVersion: form.implementationVersion.trim(), transport, selectedInputs: inputs, timeoutMs: form.timeoutMs,
    ...(form.policyVersion ? { policyVersion: form.policyVersion } : {}),
    resource: { cpuCores: form.cpuCores, memoryMb: form.memoryMb, gpuCount: 0 }, outputMode: form.outputMode }
}
export function evidenceGaps(value: unknown): string[] {
  if (!value || typeof value !== 'object') return ['尚无评价证据']
  const row = value as Record<string, unknown>
  const gaps = row.gaps ?? row.missingEvidence
  return Array.isArray(gaps) ? gaps.map(item => typeof item === 'string' ? item : JSON.stringify(item)) : []
}

function evidenceRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}
export function taskSafetySummary(task: ExamTask): string {
  const frozen = evidenceRecord(task.frozen), safety = evidenceRecord(frozen.safetyObservation), determinism = evidenceRecord(frozen.determinism)
  if (frozen.contractVersion !== 'aw-hil.exam-run/2' || safety.contractVersion !== 'aw-hil.safety-plan/2' || determinism.contractVersion !== 'aw-hil.determinism/2') return '历史冻结版本 · 无 v2 安全清单'
  const geometry = evidenceRecord(safety.geometry)
  if (!Array.isArray(safety.roster) || !Array.isArray(safety.expectedSources) || !Array.isArray(geometry.expectedPairs) || !Number.isInteger(determinism.seed)) return '安全冻结摘要不完整'
  const fault = evidenceRecord(frozen.observationFault)
  const eventDelivery = evidenceRecord(safety.eventDelivery)
  const graceText = eventDelivery.contractVersion === 'aw-hil.safety-event-delivery/1' && Number.isInteger(eventDelivery.graceFrames) ? ` · 事件宽限 ${eventDelivery.graceFrames} 帧` : ''
  const faultDetail = fault.kind === 'late' ? ` 延迟${fault.delayFrames ?? 1}帧` : fault.kind === 'duplicate' ? fault.conflicting === true ? ' 冲突重复' : ' 相同重复' : ''
  const participants = Array.isArray(fault.participantIds) && fault.participantIds.length && fault.participantIds.every(id => typeof id === 'string') ? fault.participantIds.join('、') : fault.participantId
  const occurrenceText = fault.occurrence === 'all' ? ' · 全部真实回调' : fault.occurrence === 'first' ? ' · 首个真实回调' : ''
  const faultText = typeof fault.kind === 'string' && typeof participants === 'string' ? ` · 人为观测故障 ${fault.kind}:${participants}${faultDetail}${occurrenceText}` : ''
  return `seed=${determinism.seed} · ${safety.roster.length} 个参与者 / ${safety.expectedSources.length} 个期望来源 / ${geometry.expectedPairs.length} 组几何核验${graceText}${faultText}`
}
export function checkedEventGraceFrames(value: unknown): number {
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 1 || value > 60) throw new Error('事件交付宽限须为1到60的整数帧')
  return value
}
export function makeObservationFault(kind: string, participantId: string, delayFrames: unknown = 1, conflicting: unknown = false, occurrence: unknown = 'first') {
  if (!kind) return undefined
  if (!['late', 'drop', 'duplicate'].includes(kind) || !/^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,159}$/.test(participantId.trim())) throw new Error('请填写观测故障类型和已发布碰撞参与者逻辑编号')
  if (kind === 'late' && (typeof delayFrames !== 'number' || !Number.isInteger(delayFrames) || delayFrames < 1 || delayFrames > 60)) throw new Error('迟到故障延迟须为1到60的整数帧')
  if (kind === 'duplicate' && typeof conflicting !== 'boolean') throw new Error('重复故障冲突标记须为布尔值')
  if (occurrence !== 'first' && occurrence !== 'all') throw new Error('故障作用次数须为首个或全部真实回调')
  return { kind, participantId: participantId.trim(), ...(kind === 'late' ? { delayFrames } : kind === 'duplicate' ? { conflicting } : {}), ...(occurrence === 'all' ? { occurrence: 'all' as const } : {}) }
}
export function examVerdictSummary(value: unknown, expectedRunId: string) {
  const row = evidenceRecord(value)
  if (!('verdict' in row || 'scriptEvaluation' in row || 'algorithmVerdict' in row)) return null
  const text = (value: unknown) => typeof value === 'string' && value ? value : '未取得'
  const runId = text(row.runId), script = evidenceRecord(row.scriptEvaluation)
  const metrics = Array.isArray(script.metrics) ? script.metrics.map(value => {
    const metric = evidenceRecord(value)
    const refs = Array.isArray(metric.sourceFrameRefs) ? metric.sourceFrameRefs : []
    const events = Array.isArray(metric.sourceEventRefs) ? metric.sourceEventRefs : []
    const frameNumbers = (values: unknown[]) => [...new Set(values.map(value => {
      const ref = evidenceRecord(value)
      return typeof value === 'number' ? value : ref.frameId ?? ref.frame
    }).filter((value): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0))].sort((a, b) => a - b)
    const sourceFrames = frameNumbers(refs), eventFrames = frameNumbers(events)
    const unique = [...new Set([...sourceFrames, ...eventFrames])].sort((a, b) => a - b)
    // Keep source range endpoints and bounded event endpoints, even when an
    // important event falls in the middle of a long continuous observation.
    const selected = new Set([...sourceFrames.slice(0, 1), ...sourceFrames.slice(-1),
      ...eventFrames.slice(0, 2), ...eventFrames.slice(-2)])
    for (const frame of [...unique.slice(0, 3), ...unique.slice(-3)]) if (selected.size < 6) selected.add(frame)
    const keyFrames = [...selected].sort((a, b) => a - b)
    return { id: text(metric.id), metric: text(metric.metric), status: text(metric.status),
      verdict: metric.passed === true ? 'passed' : metric.passed === false ? 'failed' : '未取得',
      actual: typeof metric.actual === 'number' && Number.isFinite(metric.actual) ? String(metric.actual) : '未取得',
      outcome: text(metric.outcome), reason: text(metric.reason), keyFrames: keyFrames.join('，') || '未取得',
      frameCount: unique.length }
  }) : []
  return { runId, matchesRun: runId === expectedRunId.trim(), verdict: text(row.verdict),
    sceneVerdict: text(row.sceneVerdict), algorithmVerdict: text(row.algorithmVerdict), metrics }
}

export const officialSceneFileLimit = 4 * 1024 * 1024
export interface OfficialDocumentImport {
  document: Record<string, unknown>
  name: string
  mapName: string
  actors: Array<{ id: string; blueprintId: string; asset: string; pose: string; routeCount: number; routePreview: string }>
  evaluationCount: number
  evaluations: string
}
// This is a bounded import preview, not an engine qualification or a second scene contract.
// Keep the parsed original unchanged; the official-scenes endpoint validates and binds it.
export function parseOfficialDocument(text: string): OfficialDocumentImport {
  const encoder = new TextEncoder()
  if (text.length > officialSceneFileLimit || encoder.encode(text).byteLength > officialSceneFileLimit) throw new Error('场景 JSON 文件不能超过 4 MiB')
  let value: unknown
  try { value = JSON.parse(text) } catch { throw new Error('场景文件不是有效 JSON') }
  if (encoder.encode(JSON.stringify(value)).byteLength > officialSceneFileLimit) throw new Error('场景文档发布内容不能超过 4 MiB')
  const isRecord = (item: unknown): item is Record<string, unknown> => item !== null && typeof item === 'object' && !Array.isArray(item)
  if (!isRecord(value) || value.schemaVersion !== 'aw-hil.scene-document/1') throw new Error('仅支持 aw-hil.scene-document/1 官方场景文档')
  if (typeof value.name !== 'string' || !value.name.trim()) throw new Error('场景文档缺少有效名称 name')
  const road = value.road
  if (!isRecord(road) || road.schemaVersion !== 'aw-hil.road-reference/1' || road.source !== 'carla-map' || typeof road.mapName !== 'string' || !road.mapName.trim()) throw new Error('官方场景须引用有效的 CARLA 地图 road.mapName')
  const remaining: unknown[] = [value]
  while (remaining.length) {
    const item = remaining.pop()
    if (typeof item === 'number' && !Number.isFinite(item)) throw new Error('场景文档包含非有限数值')
    if (Array.isArray(item)) for (const child of item) remaining.push(child)
    else if (isRecord(item)) for (const child of Object.values(item)) remaining.push(child)
  }
  if (!Array.isArray(value.actors) || !value.actors.length) throw new Error('场景文档须包含 actors')
  const ids = new Set<string>()
  const actors = value.actors.map((actor: unknown) => {
    if (!isRecord(actor) || typeof actor.id !== 'string' || !actor.id.trim() || ids.has(actor.id) || typeof actor.blueprintId !== 'string' || !actor.blueprintId.trim()) throw new Error('每个 Actor 须有唯一 ID 和明确的原生 blueprintId')
    ids.add(actor.id)
    const pose = actor.pose
    if (!isRecord(pose) || ['x', 'y', 'z', 'yawDeg'].some(key => typeof pose[key] !== 'number' || !Number.isFinite(pose[key]))) throw new Error(actor.id + ' 的 pose 须为有限 ENU 坐标和 yawDeg')
    const route = actor.route ?? []
    if (!Array.isArray(route) || route.some(point => !isRecord(point) || ['x', 'y', 'z'].some(key => typeof point[key] !== 'number' || !Number.isFinite(point[key])))) throw new Error(actor.id + ' 的路线须为有限 ENU 坐标点数组')
    const preview = route.length > 4 ? [...route.slice(0, 2), ...route.slice(-2)] : route
    return { id: actor.id, blueprintId: actor.blueprintId, asset: `${String(actor.assetId ?? '未声明')}@${String(actor.assetVersion ?? '未声明')}`,
      pose: `(${pose.x}, ${pose.y}, ${pose.z}) · yaw ${pose.yawDeg}°`, routeCount: route.length, routePreview: JSON.stringify(preview) }
  })
  const script = value.script
  if (script !== undefined && (!isRecord(script) || !Array.isArray(script.evaluations))) throw new Error('场景 script 须包含 evaluations 判定数组')
  const evaluations = isRecord(script) ? script.evaluations as unknown[] : []
  return { document: value, name: value.name, mapName: road.mapName, actors, evaluationCount: evaluations.length, evaluations: JSON.stringify(evaluations) }
}

export interface NativeExamSource { schemaVersion: string; serverVersion: string; worldId: string; mapName: string; opendriveSha256: string; blueprints: Array<{ id: string }>; blueprintsSha256: string; mapActors: Array<{ nativeActorId: number; blueprintId: string; poseENU: { x: number; y: number; z: number; yawDeg: number } }>; weather: Record<string, number>; spawnPoints?: Array<{ index: number; poseENU: { x: number; y: number; z: number; yawDeg: number } }> }
export interface NativeExamAssetRef {
  assetId: string; assetVersion: 1; assetDigest: string; blueprintId: string; name: string
  kind: 'vehicle' | 'pedestrian' | 'cyclist' | 'traffic-light' | 'obstacle'; sourceKind: 'blueprint' | 'map-actor'
  nativeBinding?: { schemaVersion: 'aw-hil.native-actor-binding/1'; nativeActorId: number; worldId: string; nativeMapName: string; opendriveSha256: string }
}
export interface NativeExamAssetCatalog { contractVersion: 'aw-hil.native-asset-catalog/1'; sourceSha256: string; source: NativeExamSource; assets: NativeExamAssetRef[]; productionAccepted: false }
export function nativeExamCarlaFamily(version: unknown): '1.0' | '0.9.16' {
  if (typeof version === 'string' && version.startsWith('0.9.16')) return '0.9.16'
  if (typeof version === 'string' && version.startsWith('1.0')) return '1.0'
  throw new Error('原生资产目录拒绝：当前CARLA版本未声明支持')
}
function sameNativeValue(first: unknown, second: unknown, depth = 0): boolean {
  if (first === second) return true
  if (depth > 64) return false
  if (Array.isArray(first) || Array.isArray(second)) return Array.isArray(first) && Array.isArray(second) && first.length === second.length && first.every((value, index) => sameNativeValue(value, second[index], depth + 1))
  if (!first || !second || typeof first !== 'object' || typeof second !== 'object') return false
  const a = first as Record<string, unknown>, b = second as Record<string, unknown>, keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every(key => Object.prototype.hasOwnProperty.call(b, key) && sameNativeValue(a[key], b[key], depth + 1))
}
export function checkedNativeExamCatalog(value: unknown, expectedSource?: NativeExamSource): NativeExamAssetCatalog {
  const isRecord = (item: unknown): item is Record<string, unknown> => item !== null && typeof item === 'object' && !Array.isArray(item)
  const sha = (item: unknown): item is string => typeof item === 'string' && /^[0-9a-f]{64}$/.test(item)
  const need = (valid: unknown, message: string) => { if (!valid) throw new Error('原生资产目录拒绝：' + message) }
  const pose = (item: unknown) => isRecord(item) && ['x', 'y', 'z', 'yawDeg'].every(key => typeof item[key] === 'number' && Number.isFinite(item[key]))
  need(isRecord(value) && value.contractVersion === 'aw-hil.native-asset-catalog/1' && value.productionAccepted === false && sha(value.sourceSha256), '请读取当前服务端规范目录，不能用旧蓝图来源或自制标签替代')
  const catalog = value as NativeExamAssetCatalog, source = catalog.source
  need(isRecord(source) && source.schemaVersion === 'aw-hil.official-native-source/1' && !!nativeExamCarlaFamily(source.serverVersion)
    && typeof source.worldId === 'string' && /^\d+$/.test(source.worldId) && typeof source.mapName === 'string' && !!source.mapName.trim()
    && sha(source.opendriveSha256) && sha(source.blueprintsSha256), '当前原生世界、地图或来源摘要无效')
  need(Array.isArray(source.blueprints) && source.blueprints.every(row => isRecord(row) && typeof row.id === 'string' && !!row.id)
    && Array.isArray(source.spawnPoints) && source.spawnPoints.every(row => isRecord(row) && Number.isSafeInteger(row.index) && row.index >= 0 && pose(row.poseENU))
    && Array.isArray(source.mapActors) && source.mapActors.every(row => isRecord(row) && Number.isSafeInteger(row.nativeActorId) && row.nativeActorId > 0 && typeof row.blueprintId === 'string' && pose(row.poseENU)), '蓝图库、实际出生点或地图对象无效')
  need(isRecord(source.weather) && Object.keys(source.weather).length > 0 && Object.values(source.weather).every(row => typeof row === 'number' && Number.isFinite(row)), '原生天气来源缺失或无效')
  need(!expectedSource || sameNativeValue(source, expectedSource), '目录与所选原生来源不符或已漂移，请重新读取并明确选择')
  need(Array.isArray(catalog.assets) && catalog.assets.length > 0 && catalog.assets.length <= 20000, '目录资产为空或超限')
  const ids = new Set<string>(), sources = new Set<string>()
  for (const asset of catalog.assets) {
    need(isRecord(asset) && sha(asset.assetDigest) && asset.assetId === 'carla-native-' + asset.assetDigest && asset.assetVersion === 1
      && !ids.has(asset.assetId) && typeof asset.name === 'string' && !!asset.name.trim() && typeof asset.blueprintId === 'string'
      && ['vehicle', 'pedestrian', 'cyclist', 'traffic-light', 'obstacle'].includes(asset.kind), '规范资产 ID、版本、摘要或种类无效')
    ids.add(asset.assetId)
    if (asset.sourceKind === 'blueprint') need(source.blueprints.some(row => row.id === asset.blueprintId) && asset.nativeBinding === undefined, '规范引用不属于当前原生蓝图')
    else {
      const binding = asset.nativeBinding
      need(asset.sourceKind === 'map-actor' && asset.kind === 'traffic-light' && binding?.schemaVersion === 'aw-hil.native-actor-binding/1'
        && binding.worldId === source.worldId && binding.nativeMapName === source.mapName && binding.opendriveSha256 === source.opendriveSha256
        && source.mapActors.some(row => row.nativeActorId === binding.nativeActorId && row.blueprintId === asset.blueprintId), '地图对象不属于当前原生世界')
    }
    const key = asset.sourceKind + ':' + (asset.sourceKind === 'map-actor' ? asset.nativeBinding!.nativeActorId : asset.blueprintId)
    need(!sources.has(key), '同一原生来源出现重复或歧义引用'); sources.add(key)
  }
  return catalog
}
export function officialDocument(source: NativeExamSource, name: string, blueprintId: string, spawn: { x: number; y: number; z: number; yawDeg: number }, route: Array<{ x: number; y: number; z: number }>, durationS: number, nativeCatalog?: NativeExamAssetCatalog) {
  const catalog = checkedNativeExamCatalog(nativeCatalog, source)
  if (!name.trim() || !source.blueprints.some(row => row.id === blueprintId && row.id.startsWith('vehicle.'))) throw new Error('请选择当前 CARLA 实际提供的车辆蓝图')
  const asset = catalog.assets.find(row => row.kind === 'vehicle' && row.sourceKind === 'blueprint' && row.blueprintId === blueprintId)
  if (!asset) throw new Error('当前蓝图缺少服务端规范资产引用，请重新读取原生资产目录')
  if (!route.length || !source.spawnPoints?.some(row => ['x','y','z','yawDeg'].every(key => row.poseENU[key as keyof typeof row.poseENU] === spawn[key as keyof typeof spawn]))) throw new Error('请选择当前地图提供的真实出生点')
  return { schemaVersion: 'aw-hil.scene-document/1', name: name.trim(), description: '官方 CARLA 资产 · 原生默认参数；roadMu仅兼容设计字段，原生材料未读回/未应用，保持NATIVE_DEFAULTS；未作自制 GLB 或内容包验收',
    coordinateSystem: { type: 'ENU', unit: 'm', yawConvention: 'ccw-from-east', yawUnit: 'deg', speedUnit: 'm/s', timeUnit: 's' },
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'carla-map', mapName: source.mapName, roadMu: 0.8, segments: [] },
    actors: [{ id: 'ego', role: 'ego', kind: 'vehicle', name: '被测主车', assetId: asset.assetId, assetVersion: asset.assetVersion, assetDigest: asset.assetDigest, blueprintId: asset.blueprintId, pose: { ...spawn }, speedMps: 0, route: [], behaviors: [] }],
    environment: { weather: 'clear', nativeWeather: { source: 'CARLA 只读原生天气回读', targetCarlaVersion: nativeExamCarlaFamily(source.serverVersion), parameters: { ...source.weather } } }, durationS,
    provenance: { source: 'carla-official-editor/1', sourceSha256: catalog.sourceSha256, tool: 'aw-hil-official-exam', toolVersion: '1' } }
}

export const fourVehicleIds = ['vut-1', 'vut-2', 'vut-3', 'vut-4']
export function officialFourDocument(source: NativeExamSource, name: string, blueprintId: string, spawnIndices: number[], route: Array<{ x: number; y: number; z: number }>, durationS: number, nativeCatalog?: NativeExamAssetCatalog) {
  checkedNativeExamCatalog(nativeCatalog, source)
  if (spawnIndices.length !== 4 || new Set(spawnIndices).size !== 4) throw new Error('请为四辆车分别选择不同的实际地图出生点')
  const points = spawnIndices.map(index => source.spawnPoints?.find(row => row.index === index)?.poseENU)
  if (points.some(point => !point)) throw new Error('四车出生点必须来自当前 CARLA 原生目录')
  const document = officialDocument(source, name, blueprintId, points[0]!, route, durationS, nativeCatalog)
  document.actors = points.map((pose, index) => ({ ...document.actors[0]!, id: fourVehicleIds[index]!, role: index === 0 ? 'ego' : 'traffic', name: '被测车辆 ' + (index + 1), pose: { ...pose! }, route: [] }))
  return { document, testedVehicleIds: [...fourVehicleIds] }
}
export function cloudConstraints(maxSpeedMps: number, priorityOrder: string[], conflictZones: Array<{ id: string; polygon: Array<{ x: number; y: number; z: number }> }>, testedVehicleIds = fourVehicleIds) {
  if (!Number.isFinite(maxSpeedMps) || maxSpeedMps < 0 || maxSpeedMps > 60) throw new Error('云控速度须为0到60 m/s')
  if (testedVehicleIds.length !== 4 || new Set(testedVehicleIds).size !== 4 || testedVehicleIds.some(id => !/^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,159}$/.test(id)) || priorityOrder.length !== 4 || new Set(priorityOrder).size !== 4 || priorityOrder.some(id => !testedVehicleIds.includes(id))) throw new Error('四车优先次序须包含每辆车且不重复')
  for (const zone of conflictZones) {
    if (!/^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,159}$/.test(zone.id) || zone.polygon.length < 3 || zone.polygon.length > 64 || zone.polygon.some(point => Object.values(point).some(value => !Number.isFinite(value)))) throw new Error('请填写冲突区编号和至少三个真实 ENU 米制坐标点')
    const area = zone.polygon.reduce((sum, point, index) => { const next = zone.polygon[(index + 1) % zone.polygon.length]!; return sum + point.x * next.y - next.x * point.y }, 0)
    if (Math.abs(area) < 1e-6) throw new Error('冲突区域面积不能为零')
  }
  return { maxSpeedMps, allowedLanes: [], priorityOrder: [...priorityOrder], conflictZones: conflictZones.map(zone => ({ id: zone.id, polygon: zone.polygon.map(point => ({ ...point })) })) }
}

export function cloudVehicleRoutes(routes: Array<{ vehicleId: string; waypoints: Array<{ x: number | string; y: number | string; z: number | string }> }>) {
  if (routes.length !== 4 || new Set(routes.map(row => row.vehicleId)).size !== 4 || routes.some(row => !row.vehicleId)) throw new Error('请明确填写四辆被测车各自的导航路线')
  for (const row of routes) {
    if (row.waypoints.length < 2 || row.waypoints.length > 2048) throw new Error(row.vehicleId + ' 路线需2到2048个ENU坐标点')
    for (const point of row.waypoints) for (const axis of ['x', 'y', 'z'] as const) if (typeof point[axis] !== 'number' || !Number.isFinite(point[axis]) || Math.abs(point[axis]) > 1e6) throw new Error(row.vehicleId + ' 请填写有限ENU米制坐标，不自动猜路线')
    if (row.waypoints.some((point, index) => index && (['x','y','z'] as const).every(axis => point[axis] === row.waypoints[index - 1]![axis]))) throw new Error(row.vehicleId + ' 相邻路线点不能相同')
  }
  return { contractVersion: 'aw-hil.cloud-vehicle-routes/1', routes: routes.map(row => ({ vehicleId: row.vehicleId, waypoints: row.waypoints.map(point => ({ x: Number(point.x), y: Number(point.y), z: Number(point.z) })) })) }
}
