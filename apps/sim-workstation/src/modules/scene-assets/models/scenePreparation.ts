import type { AssetReference, AssetResolution } from '../contracts/index'
import type { SceneExecutionReadiness } from '../../algorithms/api/index'
type Row = Record<string, unknown>
const object = (value: unknown): Row => value && typeof value === 'object' && !Array.isArray(value) ? value as Row : {}
const list = (value: unknown): Row[] => Array.isArray(value) ? value.map(object) : []
const text = (value: unknown, fallback = '原件未提供') => typeof value === 'string' && value ? value : fallback
const roles: Row = { ego: '主车', traffic: '交通参与者', static: '静态对象' }
const weather: Row = { clear: '晴天', rain: '雨天', cloudy: '多云', fog: '雾天', snow: '雪天', night: '夜间', dawn: '黎明', dusk: '黄昏', dust: '沙尘' }
const actions: Row = { 'set-speed': '设置速度', 'follow-route': '沿路线行驶', 'change-lane': '变道', 'signal-state': '设置信号灯', hold: '保持状态' }
const metrics: Row = { 'collision-count': '碰撞次数', 'red-light-violations': '闯红灯次数', 'stop-before-line': '停止线前停车距离',
  'minimum-gap': '最小净间距', 'maximum-deceleration': '最大减速度', 'overtaking-time': '超车完成时间' }
function environmentText(environment: Row, road: Row) {
  const values = [text(weather[String(environment.weather)], text(environment.weather))]
  for (const [key, label] of [['rain', '降雨强度'], ['fog', '雾强度'], ['snow', '降雪强度'], ['clockTime', '时刻']]) {
    if (typeof environment[key!] === 'number' || typeof environment[key!] === 'string') values.push(`${label} ${environment[key!]}`)
  }
  if (typeof road.roadMu === 'number') values.push(`记录附着系数 ${road.roadMu}`)
  if (environment.nativeWeather) values.push('含原生天气参数，生效另核验')
  return values.join(' · ')
}
function documentOf(detail: AssetResolution) {
  const record = detail.record, snapshot = object(record.snapshot), envelope = object(object(snapshot.metadata).authoringDocument)
  if (detail.source === 'official-scene' && record.sourceKind === 'carla-official'
    && record.scenarioId === detail.id && record.versionId === detail.version) return object(object(record.plan).document)
  if (detail.source === 'scenario' && record.scenarioId === detail.id && record.id === detail.version
    && envelope.contract === 'aw-hil.scene-document/1') return object(envelope.document)
  return {}
}
export function scenePreparation(detail: AssetResolution) {
  if (!['scenario', 'official-scene'].includes(detail.source)) return null
  const document = documentOf(detail), hasDocument = document.schemaVersion === 'aw-hil.scene-document/1'
  const snapshot = object(detail.record.snapshot), road = object(document.road), environment = object(document.environment)
  const script = object(document.script), events = list(script.events), rules = list(script.evaluations)
  const actors = list(document.actors).map((actor, index) => ({ name: text(actor.name, text(roles[String(actor.role)], '参与者') + ' ' + (index + 1)), role: text(roles[String(actor.role)], '角色未提供'),
    kind: text(actor.kind), version: actor.assetVersion, routeCount: Array.isArray(actor.route) ? actor.route.length : null,
    speed: typeof actor.speedMps === 'number' ? `${actor.speedMps} m/s` : '速度未提供',
    identity: `${text(actor.id)} · ${text(actor.assetId)} · ${String(actor.assetVersion ?? '版本未提供')}` }))
  const canInspect = hasDocument && (detail.source === 'official-scene' || detail.record.validationStatus === 'valid')
  const map = text(road.mapName, text(road.mapId, text(object(snapshot.map).mapId)))
  const roadKind = road.source === 'opendrive' ? 'OpenDRIVE 原件' : road.source === 'carla-map' ? 'CARLA 原生地图' : '道路原件待核对'
  const rows = [{ label: '地图 / 道路', value: `${map} · ${roadKind}` },
    { label: '环境', value: hasDocument ? environmentText(environment, road) : '未提供完整制作文档，不能从预览推定环境' },
    { label: '参与者', value: hasDocument && Array.isArray(document.actors) ? `${actors.length} 个原件对象（含静态对象）` : '未提供完整参与者清单' },
    { label: '剧本与规则', value: hasDocument && Array.isArray(script.events) && Array.isArray(script.evaluations)
      ? `${events.length} 个事件 · ${rules.length} 项判定规则` : '未提供完整剧本与判定规则；旧快照投影不能替代' },
    { label: '场景时长', value: typeof document.durationS === 'number' ? `${document.durationS} s` : '原件未提供' }]
  return { rows, actors, events: events.map(row => ({ name: text(row.name, '场景事件'), kind: text(actions[String(object(row.action).type)], '动作待核对'), identity: text(row.id) })),
    rules: rules.map(row => ({ name: text(metrics[String(row.metric)], '判定规则待核对'),
      metric: `${row.comparison === 'at-most' ? '至多' : row.comparison === 'at-least' ? '至少' : '比较方式未提供'} ${typeof row.threshold === 'number' ? row.threshold : '阈值未提供'}${row.required === true ? ' · 必须满足' : ''}`, identity: text(row.id) })),
    roadIdentity: text(road.fileSha256, text(road.sourceFileId)), canInspect,
    reason: canInspect ? '精确发布版本可申请只读资格检查' : '请在场景制作页完成保存并读回、发布不可变版本，再返回核对。旧原生捕获或普通快照不代替完整制作文档。',
    examTarget: canInspect ? { path: '/ai-exam', query: { sceneSource: detail.source, scenarioId: detail.id, versionId: String(detail.version) } } : undefined }
}
export function checkedSceneReadiness(value: unknown, reference: AssetReference): SceneExecutionReadiness {
  const record = object(value), checks = list(record.checks)
  if (record.contractVersion !== 'aw-hil.scene-execution-readiness/1' || record.scenarioId !== reference.id
    || record.scenarioVersionId !== reference.version || record.productionAccepted !== false
    || (reference.source === 'official-scene' ? record.sourceKind !== 'carla-official' : !['authored', 'editor-carla-official'].includes(String(record.sourceKind)))
    || typeof record.readyToFreeze !== 'boolean' || !Array.isArray(record.checks)
    || checks.some(row => row.blocking !== true || !['code', 'field', 'message', 'nextStep'].every(key => typeof row[key] === 'string'))
    || record.readyToFreeze && checks.length > 0) throw new Error('场景正式资格回执与精确版本或资格边界不符，未采用此结果')
  return value as SceneExecutionReadiness
}
